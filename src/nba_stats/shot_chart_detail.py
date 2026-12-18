"""shot_chart_detail / shot_chart_league_average 表：每次出手明细与联盟区域基准。

数据源：``ShotChartDetail(team_id=0, player_id=0)``，一次请求返回该时段全联盟出手，
无需逐球员调用。

**不能一次抓整个赛季**（实测 2026-12）：

* 旧赛季（2021-22 / 2022-23 / 2023-24）整季请求直接返回 **HTTP 500 空 body**，
  nba_api 解析时抛 ``JSONDecodeError``；
* 新赛季（2024-25 / 2025-26）整季请求有时会 **静默截断**：返回 200 但只有 102400 行，
  且 ``GAME_DATE`` 在赛季中段就断了（2025-26 曾只到 2026-01-14）——服务端按行数截断，
  不报错，是最危险的一类数据丢失。

因此这里按日期窗口抓取，并对「请求失败」与「疑似被截断」两种情况都做二分重试
（:func:`_sync_window`）：整季 → 两半 → 四段……直到拿到完整数据。判定截断不只看行数
（整季本来就有 20 万行），而是看返回的最晚一场是否覆盖到窗口末端。
按 6 周左右的窗口实测各赛季都能正常返回（3.6-5.6 万行）。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Sequence

from nba_api.stats.endpoints import shotchartdetail

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("grid_type", "VARCHAR(20)"),
    col("game_id", "VARCHAR(20)"),
    col("game_event_id", "INT"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_name", "VARCHAR(60)"),
    col("period", "SMALLINT"),
    col("minutes_remaining", "SMALLINT"),
    col("seconds_remaining", "SMALLINT"),
    col("event_type", "VARCHAR(30)"),
    col("action_type", "VARCHAR(60)"),
    col("shot_type", "VARCHAR(30)"),
    col("shot_zone_basic", "VARCHAR(40)"),
    col("shot_zone_area", "VARCHAR(40)"),
    col("shot_zone_range", "VARCHAR(40)"),
    col("shot_distance", "SMALLINT"),
    col("loc_x", "SMALLINT"),
    col("loc_y", "SMALLINT"),
    col("shot_attempted_flag", "TINYINT"),
    col("shot_made_flag", "TINYINT"),
    col("game_date", "DATE"),
    col("htm", "VARCHAR(5)"),
    col("vtm", "VARCHAR(5)"),
]
PRIMARY_KEYS = ["game_id", "game_event_id", "player_id"]
# 分表后每张子表只有一个赛季，season_id 不再需要单独索引
INDEXES = [
    ("idx_shot_chart_player", ["player_id"]),
    ("idx_shot_chart_team", ["team_id"]),
]

# 单赛季约 20 万次出手，按赛季年份分表：shot_chart_detail_2026 + 汇总视图 shot_chart_detail
TABLE = db.ShardedTable("shot_chart_detail", COLUMNS, PRIMARY_KEYS, indexes=INDEXES)

MAP = [
    (None, "season_id"),
    ("GRID_TYPE", "grid_type"),
    ("GAME_ID", "game_id"),
    ("GAME_EVENT_ID", "game_event_id"),
    ("PLAYER_ID", "player_id"),
    ("PLAYER_NAME", "player_name"),
    ("TEAM_ID", "team_id"),
    ("TEAM_NAME", "team_name"),
    ("PERIOD", "period"),
    ("MINUTES_REMAINING", "minutes_remaining"),
    ("SECONDS_REMAINING", "seconds_remaining"),
    ("EVENT_TYPE", "event_type"),
    ("ACTION_TYPE", "action_type"),
    ("SHOT_TYPE", "shot_type"),
    ("SHOT_ZONE_BASIC", "shot_zone_basic"),
    ("SHOT_ZONE_AREA", "shot_zone_area"),
    ("SHOT_ZONE_RANGE", "shot_zone_range"),
    ("SHOT_DISTANCE", "shot_distance"),
    ("LOC_X", "loc_x"),
    ("LOC_Y", "loc_y"),
    ("SHOT_ATTEMPTED_FLAG", "shot_attempted_flag"),
    ("SHOT_MADE_FLAG", "shot_made_flag"),
    ("GAME_DATE", "game_date"),
    ("HTM", "htm"),
    ("VTM", "vtm"),
]

AVERAGE_COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("grid_type", "VARCHAR(20)"),
    col("shot_zone_basic", "VARCHAR(40)"),
    col("shot_zone_area", "VARCHAR(40)"),
    col("shot_zone_range", "VARCHAR(40)"),
    col("fga", "INT"),
    col("fgm", "INT"),
    col("fg_pct", "DOUBLE"),
]
AVERAGE_PRIMARY_KEYS = [
    "season_id",
    "grid_type",
    "shot_zone_basic",
    "shot_zone_area",
    "shot_zone_range",
]

AVERAGE_TABLE = db.Table(
    "shot_chart_league_average", AVERAGE_COLUMNS, AVERAGE_PRIMARY_KEYS
)

AVERAGE_MAP = [
    (None, "season_id"),
    ("GRID_TYPE", "grid_type"),
    ("SHOT_ZONE_BASIC", "shot_zone_basic"),
    ("SHOT_ZONE_AREA", "shot_zone_area"),
    ("SHOT_ZONE_RANGE", "shot_zone_range"),
    ("FGA", "fga"),
    ("FGM", "fgm"),
    ("FG_PCT", "fg_pct"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure_all(conn)
    AVERAGE_TABLE.ensure(conn)


def fetch_endpoint(
    season_year: str,
    season_type: str,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    game_id: str | None = None,
):
    """返回 ``ShotChartDetail`` 端点对象（含 ShotChartDetail 与 LeagueAverages 两个数据集）。

    优先级：``game_id``（逐场）> ``date_from/date_to``（按日）> 整季。
    """
    extra: dict[str, Any] = {}
    if game_id:
        extra["game_id_nullable"] = game_id
        scope = f"game={game_id}"
    else:
        if date_from:
            extra["date_from_nullable"] = date_from
        if date_to:
            extra["date_to_nullable"] = date_to
        scope = f"{date_from}~{date_to}" if date_from else "season"
    return api.fetch(
        lambda: shotchartdetail.ShotChartDetail(
            team_id=0,
            player_id=0,
            season_nullable=season_year,
            season_type_all_star=season_type,
            context_measure_simple="FGA",
            league_id=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        label=f"ShotChartDetail({season_year},{season_type},{scope})",
    )


def write_endpoint(
    conn, endpoint: Any, season_id: str, *, include_averages: bool = True
) -> tuple[int, int]:
    """把端点结果写入分表（以及可选的联盟区域基准）。

    ``include_averages=False`` 用于逐场抓取：此时 ``LeagueAverages`` 不再是整季口径，
    写进去会污染 ``shot_chart_league_average``。
    """
    detail = api.dataset(endpoint, "shot_chart_detail")
    rows = db.build_rows(
        detail["headers"], detail["data"], COLUMNS, MAP, {"season_id": season_id}
    )
    rows = [row for row in rows if row[2] is not None]
    written = TABLE.write(conn, rows, refresh=False) if rows else 0

    average_count = 0
    if include_averages:
        averages = api.dataset(endpoint, "league_averages")
        if averages.get("data"):
            average_rows = db.build_rows(
                averages["headers"], averages["data"], AVERAGE_COLUMNS, AVERAGE_MAP,
                {"season_id": season_id},
            )
            # 结果集首行是全联盟汇总（grid_type=League Averages，三个 zone 字段为空），
            # 主键列是 NOT NULL，写入会报 IntegrityError，需过滤掉。
            average_rows = [
                row for row in average_rows
                if row[1] is not None and all(value is not None for value in row[2:5])
            ]
            average_count = AVERAGE_TABLE.write(conn, average_rows) if average_rows else 0
    return written, average_count


# ---------------------------------------------------------------------------
# 按日期窗口抓取（绕开服务端整季请求 500 / 截断）
# ---------------------------------------------------------------------------

# 服务端单次返回的行数上限：整季全联盟请求实测会被截断到 102400 行，且按 GAME_DATE
# 截断（2025-26 曾只到 2026-01-14）。截断**不是每次必现**，所以判定不能只看行数：
# 只有「行数达到上限」且「最晚一场比赛早于窗口末端」才认定为截断。
MAX_ROWS_PER_REQUEST = 102400
# 递归深度上限：整季 ~250 天，切到单日最多 8 层，留 2 层余量
MAX_SPLIT_DEPTH = 10
# 熔断：连续失败这么多个窗口就放弃该赛季（接口整体不可用时不必把整季拆到单日）
MAX_FAILURES = 8


def _api_date(day: date) -> str:
    """NBA 接口要求的 ``MM/DD/YYYY``。"""
    return f"{day.month:02d}/{day.day:02d}/{day.year}"


def season_span(conn, season_id: str, season_year: str, season_type: str) -> tuple[date, date]:
    """该赛季该赛事类型的日期跨度。

    优先用本地 ``team_game_log``（``sync`` 里它在 shot chart 之前就写好了，跨年份、
    停摆赛季都准确）；没有数据时回退到日历推断，故意放宽以便覆盖 1999 / 2012
    停摆与 2020 延长赛季。
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT MIN(game_date), MAX(game_date) FROM team_game_log WHERE season_id = %s",
            (season_id,),
        )
        first, last = cursor.fetchone() or (None, None)
    if first and last:
        return first, last
    year = int(str(season_year)[:4])
    if season_type == "Playoffs":
        return date(year + 1, 4, 1), date(year + 1, 8, 31)
    if season_type == "Preseason":
        return date(year, 9, 1), date(year, 10, 31)
    return date(year, 10, 1), date(year + 1, 6, 30)


def _split(
    conn, season_id: str, season_year: str, season_type: str,
    start: date | None, end: date | None,
) -> list[tuple[date, date]] | None:
    """把一个窗口二分；无法再分（单日）时返回 ``None``。"""
    if start is None or end is None:
        first, last = season_span(conn, season_id, season_year, season_type)
        return _split(conn, season_id, season_year, season_type, first, last)
    if (end - start).days < 1:
        return None
    middle = start + timedelta(days=(end - start).days // 2)
    return [(start, middle), (middle + timedelta(days=1), end)]


def _last_game_date(detail: dict[str, list]) -> date | None:
    """返回结果集里最晚的 ``GAME_DATE``。

    ``GAME_DATE`` 是 ``YYYYMMDD``（也见过 ISO），两种格式按字符串排序都等价于按日期
    排序，因此取字符串最大值再解析一次即可，不必逐行转换 20 万次。
    """
    headers = detail.get("headers") or []
    data = detail.get("data") or []
    try:
        position = [str(h).upper() for h in headers].index("GAME_DATE")
    except ValueError:
        return None
    raw = [str(row[position]) for row in data if row[position]]
    if not raw:
        return None
    return db.to_date(max(raw))


def _sync_window(
    conn,
    season_year: str,
    season_type: str,
    season_id: str,
    start: date | None,
    end: date | None,
    stats: dict[str, Any],
    *,
    depth: int = 0,
) -> None:
    """抓一个日期窗口并写入；失败或疑似被截断时二分重抓。"""
    if stats.get("aborted"):
        return
    if stats["failures"] >= MAX_FAILURES:
        stats["aborted"] = True
        print(
            f"[shot_chart_detail] {season_year} {season_type}: "
            f"已连续失败 {stats['failures']} 个窗口，放弃本赛事类型（接口可能整体不可用）"
        )
        return

    label = "整季" if start is None else f"{start}~{end}"
    try:
        endpoint = fetch_endpoint(
            season_year,
            season_type,
            date_from=_api_date(start) if start else None,
            date_to=_api_date(end) if end else None,
        )
    except RuntimeError as exc:
        stats["failures"] += 1
        pieces = _split(conn, season_id, season_year, season_type, start, end)
        if pieces is None or depth >= MAX_SPLIT_DEPTH:
            stats["skipped"].append(label)
            print(f"[shot_chart_detail] {label} 抓取失败，跳过：{exc}")
            return
        print(f"[shot_chart_detail] {label} 抓取失败（{str(exc).split(':')[0]}），二分重试")
        for piece_start, piece_end in pieces:
            _sync_window(conn, season_year, season_type, season_id,
                         piece_start, piece_end, stats, depth=depth + 1)
        return

    stats["failures"] = 0

    detail = api.dataset(endpoint, "shot_chart_detail")
    count = len(detail.get("data") or [])
    expected_end = end
    if expected_end is None:
        expected_end = season_span(conn, season_id, season_year, season_type)[1]
    last = _last_game_date(detail)
    # 只有「行数顶到上限」且「最晚一场早于窗口末端」才是被截断；整季本来就有 20 万行，
    # 单看行数会把完整数据误判成截断。
    truncated = (
        count >= MAX_ROWS_PER_REQUEST
        and last is not None
        and expected_end is not None
        and last < expected_end
    )
    if truncated:
        pieces = _split(conn, season_id, season_year, season_type, start, end)
        if pieces is not None and depth < MAX_SPLIT_DEPTH:
            print(
                f"[shot_chart_detail] {label} 返回 {count} 行且只到 {last}"
                f"（窗口末端 {expected_end}），判定截断，二分重抓"
            )
            for piece_start, piece_end in pieces:
                _sync_window(conn, season_year, season_type, season_id,
                             piece_start, piece_end, stats, depth=depth + 1)
            return
        print(f"[shot_chart_detail] {label} 已达 {count} 行且无法再细分，可能不完整")

    written, averages = write_endpoint(
        conn, endpoint, season_id, include_averages=not stats["averages_done"]
    )
    stats["written"] += written
    stats["windows"] += 1
    if averages:
        stats["averages_done"] = True
        stats["averages"] = averages


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
) -> int:
    """按赛季抓全联盟出手，失败/截断的窗口自动二分。

    一次就能拿全的赛季只需 1 次请求；整季请求被服务端拒绝（HTTP 500）或判定为截断时
    按 2 的幂次增加。实测 2026-12 的接口表现：2025-26 需 1-4 次，2021-22 需 4 次。
    """
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        stats: dict[str, Any] = {
            "written": 0, "windows": 0, "averages": 0,
            "averages_done": False, "skipped": [], "failures": 0, "aborted": False,
        }
        _sync_window(conn, season_year, season_type, season_id, None, None, stats)
        total += stats["written"]
        print(
            f"[shot_chart_detail] {season_year} {season_type}: "
            f"{stats['written']} 次出手 / {stats['averages']} 个区域基准"
            f"（{stats['windows']} 个窗口）"
        )
        if stats["skipped"]:
            print(
                f"[shot_chart_detail] {season_year} {season_type}: "
                f"{len(stats['skipped'])} 个窗口抓取失败，数据不完整 -> "
                f"{stats['skipped'][:5]}{'…' if len(stats['skipped']) > 5 else ''}"
            )
    if total:
        TABLE.refresh_view(conn)
    return total
