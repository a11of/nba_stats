"""team_injury_report 表：球队伤病名单（ESPN injuries，每日快照）。

数据源：``https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries``
（一次请求返回全联盟 30 支球队的伤病名单，约 100 条）。

为什么用 ESPN 而不是 NBA 官方伤病报告：官方报告是「每日一份 PDF」，只有
Out / Doubtful / Questionable / Probable 这类状态，**没有预期复出时间**；
ESPN 的 ``details.returnDate`` 才有预期复出日期，其余字段（伤情部位、伤情类型、
左右侧、报告时间、RotoWire 说明）也更完整。

表结构按「每日快照 + 累计首次上报日期」设计：

* 每次同步写入 ``snapshot_date`` = 当天（北京时区）的一批行，同一天重跑会先删后插；
* ``injury_id`` 是 ESPN 的伤病记录 id，同一伤情在多次快照中保持不变，因此
  ``first_reported_date`` = 该 ``injury_id`` 在库中出现过的最早一次 ``report_at`` 日期，
  即「受伤日期」的近似值；``days_out`` = 预期复出日期 − 首次上报日期。

ESPN 只给自家 athlete id，``player_id`` 由 :class:`nba_stats.espn.PlayerMatcher`
按姓名回查 ``player`` 表；匹配不到的球员 ``player_id`` 为 NULL，``player_name`` 仍保留。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Sequence

from nba_stats import config, db, espn
from nba_stats.db import col

COLUMNS = [
    col("snapshot_date", "DATE"),
    col("injury_id", "VARCHAR(20)"),
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("espn_athlete_id", "VARCHAR(20)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("position", "VARCHAR(10)"),
    col("status", "VARCHAR(30)"),
    col("injury_type", "VARCHAR(40)"),
    col("injury_location", "VARCHAR(40)"),
    col("injury_side", "VARCHAR(20)"),
    col("injury_detail", "VARCHAR(60)"),
    col("report_at", "DATETIME"),
    col("first_reported_date", "DATE"),
    col("report_date", "DATE"),
    col("expected_return_date", "DATE"),
    col("days_out", "INT"),
    col("short_comment", "TEXT"),
    col("long_comment", "TEXT"),
    col("source", "VARCHAR(20)"),
    col("fetched_at", "DATETIME"),
]
PRIMARY_KEYS = ["snapshot_date", "injury_id"]
INDEXES = [
    ("idx_team_injury_player", ["player_id"]),
    ("idx_team_injury_team", ["team_id"]),
    ("idx_team_injury_status", ["status"]),
    ("idx_team_injury_return", ["expected_return_date"]),
]

TABLE = db.Table("team_injury_report", COLUMNS, PRIMARY_KEYS, INDEXES)

SOURCE = "ESPN"


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def _date_of(value: Any) -> date | None:
    moment = db.to_datetime(value)
    return moment.date() if moment else None


def _days_between(start: date | None, end: date | None) -> int | None:
    if not start or not end:
        return None
    return (end - start).days


def build_rows(
    payload: dict[str, Any],
    team_ids: dict[Any, Any],
    matcher: espn.PlayerMatcher,
    first_seen: dict[str, date],
    snapshot_date: date,
    fetched_at: datetime,
) -> list[tuple]:
    season = payload.get("season") or {}
    season_year = int(season.get("year") or 0)
    season_type = db.to_text(season.get("name")) or "Regular Season"
    season_id = (
        espn.season_id_from_espn(season_year, season_type)
        if season_year
        else None
    )

    # ESPN team id -> NBA team_id / 球队名
    nba_by_espn = {str(espn_id): nba_id for nba_id, espn_id in team_ids.items()}

    rows: list[tuple] = []
    for group in payload.get("injuries") or []:
        espn_team_id = str(group.get("id"))
        team_id = nba_by_espn.get(espn_team_id)
        team_name = db.to_text(group.get("displayName"))
        abbreviation = None
        for entry in group.get("injuries") or []:
            athlete = entry.get("athlete") or {}
            team = athlete.get("team") or {}
            abbreviation = abbreviation or espn.nba_abbreviation(team.get("abbreviation"))
            details = entry.get("details") or {}
            report_at = db.to_datetime(entry.get("date"))
            report_date = report_at.date() if report_at else None
            injury_id = db.to_text(entry.get("id"))
            if not injury_id:
                continue
            seen = first_seen.get(injury_id)
            first_reported = min(
                [value for value in (seen, report_date) if value], default=None
            )
            expected_return = db.to_date(details.get("returnDate"))
            player_name = db.to_text(athlete.get("displayName"))
            rows.append(
                (
                    snapshot_date,
                    injury_id,
                    season_id,
                    season_type,
                    matcher.match(player_name),
                    player_name,
                    db.to_text(athlete.get("id")),
                    team_id,
                    abbreviation,
                    team_name,
                    db.to_text((athlete.get("position") or {}).get("abbreviation")),
                    db.to_text(entry.get("status")),
                    db.to_text(details.get("type")),
                    db.to_text(details.get("location")),
                    db.to_text(details.get("side")),
                    db.to_text(details.get("detail")),
                    report_at,
                    first_reported,
                    report_date,
                    expected_return,
                    _days_between(first_reported, expected_return),
                    db.to_text(entry.get("shortComment")),
                    db.to_text(entry.get("longComment")),
                    SOURCE,
                    fetched_at,
                )
            )
    return rows


def first_seen_dates(conn) -> dict[str, date]:
    """每个 ``injury_id`` 在库中出现过的最早报告日期。"""
    sql = (
        "SELECT injury_id, MIN(COALESCE(report_date, DATE(report_at))) "
        f"FROM `{TABLE.name}` GROUP BY injury_id"
    )
    with conn.cursor() as cursor:
        cursor.execute(sql)
        return {
            row[0]: row[1] for row in cursor.fetchall() if row[0] and row[1]
        }


def sync(
    conn,
    *,
    snapshot_date: date | None = None,
    replace_snapshot: bool = True,
) -> int:
    """抓取当天的伤病名单快照。

    ``replace_snapshot=True``（默认）时先删掉 ``snapshot_date`` 当天的旧行再写入，
    因此同一天重复执行不会产生重复数据。
    """
    TABLE.ensure(conn)
    payload = espn.injuries()
    team_ids = espn.team_id_map(conn)
    matcher = espn.PlayerMatcher.from_db(conn)
    snapshot = snapshot_date or datetime.now().date()
    fetched_at = datetime.now()

    rows = build_rows(
        payload, team_ids, matcher, first_seen_dates(conn), snapshot, fetched_at
    )
    if matcher.unmatched:
        print(f"[team_injury_report] 未匹配球员：{sorted(set(matcher.unmatched))}")
    if replace_snapshot:
        written = TABLE.replace(conn, rows, "snapshot_date = %s", (snapshot,))
    else:
        written = TABLE.write(conn, rows)
    statuses: dict[str, int] = {}
    for row in rows:
        statuses[row[11]] = statuses.get(row[11], 0) + 1
    print(
        f"[team_injury_report] {snapshot} 快照 {written} 条，状态分布 {statuses}"
    )
    return written
