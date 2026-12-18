"""team_game_log 表（球队单场基础 box score），按赛季年份分表。

数据源：``TeamGameLogs(measure_type="Base")``，一次请求覆盖整个赛季；
``TeamGameLogs`` 不返回 W/L/W_PCT，这里按日期累加得到与旧接口一致的「赛后战绩」。
旧脚本的单队 ``TeamGameLog`` 行结构也兼容。SQLite ``game`` 表可按主客拆行导入。

分表规则与 ``player_game_log`` 一致：``season_id`` = {赛事类型}{4 位赛季年份}，
如 22026 / 42026 -> ``team_game_log_2026``；``team_game_log`` 是汇总视图。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Sequence

from nba_api.stats.endpoints import teamgamelogs

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("game_id", "VARCHAR(20)"),
    col("game_date", "DATE"),
    col("matchup", "VARCHAR(40)"),
    col("wl", "CHAR(1)"),
    col("w", "INT"),
    col("l", "INT"),
    col("w_pct", "DECIMAL(5,3)"),
    col("min", "INT"),
    col("fgm", "INT"),
    col("fga", "INT"),
    col("fg_pct", "DECIMAL(5,3)"),
    col("fg3m", "INT"),
    col("fg3a", "INT"),
    col("fg3_pct", "DECIMAL(5,3)"),
    col("ftm", "INT"),
    col("fta", "INT"),
    col("ft_pct", "DECIMAL(5,3)"),
    col("oreb", "INT"),
    col("dreb", "INT"),
    col("reb", "INT"),
    col("ast", "INT"),
    col("stl", "INT"),
    col("blk", "INT"),
    col("blka", "INT"),
    col("tov", "INT"),
    col("pf", "INT"),
    col("pfd", "INT"),
    col("pts", "INT"),
    col("plus_minus", "INT"),
    col("season_type", "VARCHAR(32)"),
    col("season_id", "VARCHAR(10)"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
]
PRIMARY_KEYS = ["season_id", "team_id", "game_id"]
INDEXES = [
    ("idx_team_game_log_team_id", ["team_id"]),
]

TABLE = db.ShardedTable("team_game_log", COLUMNS, PRIMARY_KEYS, indexes=INDEXES)

_COLUMN_POSITION = {column.name: position for position, column in enumerate(COLUMNS)}
POS_TEAM_ID = _COLUMN_POSITION["team_id"]
POS_GAME_DATE = _COLUMN_POSITION["game_date"]
POS_WL = _COLUMN_POSITION["wl"]
POS_W = _COLUMN_POSITION["w"]
POS_L = _COLUMN_POSITION["l"]
POS_W_PCT = _COLUMN_POSITION["w_pct"]
POS_SEASON_ID = _COLUMN_POSITION["season_id"]

MAP = [
    ("TEAM_ID", "team_id"),
    ("GAME_ID", "game_id"),
    ("GAME_DATE", "game_date"),
    ("MATCHUP", "matchup"),
    ("WL", "wl"),
    ("W", "w"),
    ("L", "l"),
    ("W_PCT", "w_pct"),
    ("MIN", "min"),
    ("FGM", "fgm"),
    ("FGA", "fga"),
    ("FG_PCT", "fg_pct"),
    ("FG3M", "fg3m"),
    ("FG3A", "fg3a"),
    ("FG3_PCT", "fg3_pct"),
    ("FTM", "ftm"),
    ("FTA", "fta"),
    ("FT_PCT", "ft_pct"),
    ("OREB", "oreb"),
    ("DREB", "dreb"),
    ("REB", "reb"),
    ("AST", "ast"),
    ("STL", "stl"),
    ("BLK", "blk"),
    ("BLKA", "blka"),
    ("TOV", "tov"),
    ("PF", "pf"),
    ("PFD", "pfd"),
    ("PTS", "pts"),
    ("PLUS_MINUS", "plus_minus"),
    (None, "season_type"),
    (None, "season_id"),
    ("TEAM_ABBREVIATION", "team_abbreviation"),
    ("TEAM_NAME", "team_name"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure_all(conn)


def season_id_from_date(game_date: date | None, season_type: str | None) -> str | None:
    """常规赛跨年：1-6 月属于上一年开始的赛季。"""
    if game_date is None:
        return None
    code = config.SEASON_TYPE_CODES.get(season_type or "")
    if code is None:
        return None
    year = game_date.year - (1 if game_date.month < 7 else 0)
    return f"{code}{year}"


def build_rows(
    headers: Sequence[str],
    data: Sequence[Sequence[Any]],
    season_type: str,
    season_id: str | None = None,
) -> list[tuple]:
    fixed = {"season_type": season_type, "season_id": season_id}
    rows = db.build_rows(headers, data, COLUMNS, MAP, fixed)
    if season_id is None:
        rows = [
            row[:POS_SEASON_ID]
            + (season_id_from_date(row[POS_GAME_DATE], season_type),)
            + row[POS_SEASON_ID + 1:]
            for row in rows
        ]
        # season_id 是分表键且主键非空，无法推导的行（日期非法）只能丢弃
        kept = [row for row in rows if row[POS_SEASON_ID] is not None]
        if len(kept) != len(rows):
            print(f"[team_game_log] 跳过 {len(rows) - len(kept)} 行：无法推导 season_id")
        rows = kept
    return rows


def _apply_running_record(rows: Sequence[tuple]) -> list[tuple]:
    """按日期为每支球队累加 W/L/W_PCT（与旧 TeamGameLog 语义一致）。"""
    order = sorted(
        range(len(rows)),
        key=lambda index: (
            rows[index][POS_TEAM_ID],
            rows[index][POS_GAME_DATE] or date.min,
        ),
    )
    wins: dict[int, int] = {}
    losses: dict[int, int] = {}
    result: list[tuple | None] = [None] * len(rows)
    for index in order:
        row = rows[index]
        team_id = row[POS_TEAM_ID]
        if row[POS_WL] == "W":
            wins[team_id] = wins.get(team_id, 0) + 1
        elif row[POS_WL] == "L":
            losses[team_id] = losses.get(team_id, 0) + 1
        won = wins.get(team_id, 0)
        lost = losses.get(team_id, 0)
        played = won + lost
        updated = list(row)
        updated[POS_W] = won
        updated[POS_L] = lost
        updated[POS_W_PCT] = round(won / played, 3) if played else None
        result[index] = tuple(updated)
    return [row for row in result if row is not None]


def fetch_dataset(
    season_year: str,
    season_type: str,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    team_id: int | None = None,
) -> tuple[list[str], list[list]]:
    """``TeamGameLogs(Base)`` 原始数据集，可按日期区间或球队裁剪。"""
    extra: dict[str, Any] = {}
    if date_from:
        extra["date_from_nullable"] = date_from
    if date_to:
        extra["date_to_nullable"] = date_to
    if team_id:
        extra["team_id_nullable"] = team_id
    scope = f"{date_from or 'season'}~{date_to or ''}" if date_from else "season"
    return api.fetch_dataset(
        lambda: teamgamelogs.TeamGameLogs(
            season_nullable=season_year,
            season_type_nullable=season_type,
            measure_type_player_game_logs_nullable="Base",
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "team_game_logs",
        label=f"TeamGameLogs(Base,{season_year},{season_type},{scope},team={team_id or 0})",
    )


def fetch_season(season_year: str, season_type: str) -> tuple[list[str], list[list]]:
    return fetch_dataset(season_year, season_type)


def fetch_range(
    season_year: str, season_type: str, day: str
) -> tuple[list[str], list[list]]:
    """取某一天（``MM/DD/YYYY``，美国日期）的比赛。

    接口若忽略日期参数会返回整季数据，调用方仍需按 ``GAME_DATE`` 本地过滤；
    因此这里把结果再筛一遍，避免下游误判。
    """
    headers, data = fetch_dataset(
        season_year, season_type, date_from=day, date_to=day
    )
    if not data:
        return headers, data
    index = {name: position for position, name in enumerate(headers)}
    date_pos = index.get("GAME_DATE")
    if date_pos is None:
        return headers, data
    target = db.to_date(day)
    filtered = [row for row in data if db.to_date(row[date_pos]) == target]
    return headers, filtered


def refresh_running_records(
    conn, team_ids: Sequence[int], season_id: str
) -> int:
    """重算指定球队该赛季的赛后战绩（W / L / W_PCT）。

    每日增量只写入当天几行，无法用 ``_apply_running_record``（那是按传入行累加）；
    这里读取库中该赛季完整赛程重新累加，只 UPDATE 发生变化的行。
    分表后必须直接操作 ``team_game_log_{年}``：同名对象是 ``UNION ALL`` 视图，不可更新。
    """
    ids = sorted({int(team_id) for team_id in team_ids if team_id})
    if not ids:
        return 0
    table = TABLE.table_for(season_id)
    if not db.table_exists(conn, table):
        return 0
    placeholders = ", ".join(["%s"] * len(ids))
    sql = (
        "SELECT team_id, game_id, game_date, wl, w, l, w_pct "
        f"FROM `{table}` WHERE season_id = %s AND team_id IN ({placeholders}) "
        "ORDER BY team_id, game_date, game_id"
    )
    with conn.cursor() as cursor:
        cursor.execute(sql, (season_id, *ids))
        rows = cursor.fetchall()

    wins: dict[int, int] = {}
    losses: dict[int, int] = {}
    updates: list[tuple] = []
    for team_id, game_id, _game_date, wl, old_w, old_l, old_pct in rows:
        if wl == "W":
            wins[team_id] = wins.get(team_id, 0) + 1
        elif wl == "L":
            losses[team_id] = losses.get(team_id, 0) + 1
        won = wins.get(team_id, 0)
        lost = losses.get(team_id, 0)
        played = won + lost
        pct = round(won / played, 3) if played else None
        # w_pct 是 DECIMAL(5,3)，读回来是 Decimal；直接与 float 比较会因精度永远不等，
        # 导致每次运行都「更新」一遍，先统一成 3 位小数的 float 再比。
        previous = None if old_pct is None else round(float(old_pct), 3)
        if (won, lost, pct) != (old_w, old_l, previous):
            updates.append((won, lost, pct, season_id, team_id, game_id))

    if updates:
        with conn.cursor() as cursor:
            cursor.executemany(
                f"UPDATE `{table}` SET w = %s, l = %s, w_pct = %s "
                "WHERE season_id = %s AND team_id = %s AND game_id = %s",
                updates,
            )
    return len(updates)


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    *,
    refresh: bool = True,
) -> int:
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        headers, data = fetch_season(season_year, season_type)
        rows = build_rows(headers, data, season_type, season_id)
        rows = _apply_running_record(rows)
        total += TABLE.write(conn, rows, refresh=False)
        print(f"[team_game_log] {season_year} {season_type}: {len(rows)} 行")
    if refresh:
        TABLE.refresh_view(conn)
    return total


# ---------------------------------------------------------------------------
# SQLite -> MySQL
# ---------------------------------------------------------------------------

STAT_FIELDS = [
    ("fgm", db.to_int),
    ("fga", db.to_int),
    ("fg_pct", db.to_float),
    ("fg3m", db.to_int),
    ("fg3a", db.to_int),
    ("fg3_pct", db.to_float),
    ("ftm", db.to_int),
    ("fta", db.to_int),
    ("ft_pct", db.to_float),
    ("oreb", db.to_int),
    ("dreb", db.to_int),
    ("reb", db.to_int),
    ("ast", db.to_int),
    ("stl", db.to_int),
    ("blk", db.to_int),
    ("tov", db.to_int),
    ("pf", db.to_int),
    ("pts", db.to_int),
]


def _row_get(record: Any, key: str) -> Any:
    """sqlite3.Row 没有 .get()，缺失列返回 None。"""
    try:
        return record[key]
    except (KeyError, IndexError):
        return None


def _sqlite_row(record: Any, side: str) -> tuple | None:
    suffix = "_home" if side == "home" else "_away"
    game_date = db.to_date(record["game_date"])
    season_type = db.to_text(record["season_type"])
    team_id = db.to_int(record[f"team_id{suffix}"])
    game_id = db.to_text(record["game_id"])
    # season_id 现在是主键（NOT NULL）且决定分表，无法推导的行直接跳过
    season_id = season_id_from_date(game_date, season_type)
    if game_date is None or team_id is None or game_id is None or season_id is None:
        return None
    values: dict[str, Any] = {
        "team_id": team_id,
        "game_id": game_id,
        "game_date": game_date,
        "matchup": db.to_text(record[f"matchup{suffix}"]),
        "wl": db.to_text(record[f"wl{suffix}"]),
        "min": db.to_int(record["min"]),
        "season_type": season_type,
        "season_id": season_id,
        "team_abbreviation": db.to_text(_row_get(record, f"team_abbreviation{suffix}")),
        "team_name": db.to_text(_row_get(record, f"team_name{suffix}")),
    }
    for field, convert in STAT_FIELDS:
        values[field] = convert(record[f"{field}{suffix}"])
    return tuple(values.get(column.name) for column in COLUMNS)


def import_from_sqlite(sqlite_conn, conn, batch_size: int = 2000) -> int:
    stat_columns = [f"{field}_{side}" for field, _ in STAT_FIELDS for side in ("home", "away")]
    source_columns = [
        "game_id", "game_date", "min", "season_type",
        "team_id_home", "matchup_home", "wl_home",
        "team_id_away", "matchup_away", "wl_away",
    ] + stat_columns
    with sqlite_conn.cursor() as cursor:
        cursor.execute(
            "SELECT " + ", ".join(f'"{c}"' for c in source_columns) + " FROM game"
        )
        total = 0
        while True:
            batch = cursor.fetchmany(batch_size)
            if not batch:
                break
            rows = []
            for record in batch:
                for side in ("home", "away"):
                    row = _sqlite_row(record, side)
                    if row is not None:
                        rows.append(row)
            total += TABLE.write(conn, rows, refresh=False)
            conn.commit()
    TABLE.refresh_view(conn)
    return total
