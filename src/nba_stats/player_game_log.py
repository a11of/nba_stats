"""player_game_log 表（基础 box score），按赛季年份分表。

数据源：``PlayerGameLogs(measure_type="Base")``，一次请求即可拿到整个赛季全部球员，
比逐球员调用 ``PlayerGameLog`` 少几个数量级。为兼容旧脚本，也支持
``PlayerGameLog`` 的行结构。

分表规则：``season_id`` = {赛事类型}{4 位赛季年份}，如 22026 / 42026 ->
``player_game_log_2026``；``player_game_log`` 是汇总视图。
"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import playergamelogs

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("player_id", "BIGINT UNSIGNED"),
    col("game_id", "VARCHAR(20)"),
    col("game_date", "DATE"),
    col("matchup", "VARCHAR(40)"),
    col("wl", "CHAR(1)"),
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
    col("dd2", "INT"),
    col("td3", "INT"),
    col("nba_fantasy_pts", "DECIMAL(8,2)"),
    col("video_available", "TINYINT"),
]
PRIMARY_KEYS = ["season_id", "player_id", "game_id"]
INDEXES = [("idx_player_game_log_team_id", ["team_id"])]

PLAYER_GAME_LOG = db.ShardedTable("player_game_log", COLUMNS, PRIMARY_KEYS, indexes=INDEXES)
# 与其他模块统一命名为 TABLE
TABLE = PLAYER_GAME_LOG


def ensure_schema(conn) -> None:
    PLAYER_GAME_LOG.ensure_all(conn)


def _first(record: dict[str, Any], *names: str) -> Any:
    for name in names:
        value = record.get(name)
        if value is not None and value != "":
            return value
    return None


def build_rows(
    headers: Sequence[str],
    data: Sequence[Sequence[Any]],
    season_id: str | None = None,
) -> list[tuple]:
    """同时兼容 ``PlayerGameLogs``（批量）与 ``PlayerGameLog``（单个）的列名。"""
    index = {name: position for position, name in enumerate(headers)}
    rows = []
    for raw in data:
        record = {name: raw[position] for name, position in index.items()}
        rows.append((
            db.to_text(_first(record, "SEASON_ID") or season_id),
            db.to_int(_first(record, "TEAM_ID")),
            db.to_int(_first(record, "PLAYER_ID", "Player_ID")),
            db.to_text(_first(record, "GAME_ID", "Game_ID")),
            db.to_date(_first(record, "GAME_DATE")),
            db.to_text(_first(record, "MATCHUP")),
            db.to_text(_first(record, "WL")),
            db.to_int(_first(record, "MIN")),
            db.to_int(_first(record, "FGM")),
            db.to_int(_first(record, "FGA")),
            db.to_float(_first(record, "FG_PCT")),
            db.to_int(_first(record, "FG3M")),
            db.to_int(_first(record, "FG3A")),
            db.to_float(_first(record, "FG3_PCT")),
            db.to_int(_first(record, "FTM")),
            db.to_int(_first(record, "FTA")),
            db.to_float(_first(record, "FT_PCT")),
            db.to_int(_first(record, "OREB")),
            db.to_int(_first(record, "DREB")),
            db.to_int(_first(record, "REB")),
            db.to_int(_first(record, "AST")),
            db.to_int(_first(record, "STL")),
            db.to_int(_first(record, "BLK")),
            db.to_int(_first(record, "BLKA")),
            db.to_int(_first(record, "TOV")),
            db.to_int(_first(record, "PF")),
            db.to_int(_first(record, "PFD")),
            db.to_int(_first(record, "PTS")),
            db.to_int(_first(record, "PLUS_MINUS")),
            db.to_int(_first(record, "DD2")),
            db.to_int(_first(record, "TD3")),
            db.to_float(_first(record, "NBA_FANTASY_PTS")),
            db.to_int(_first(record, "VIDEO_AVAILABLE")),
        ))
    return rows


def fetch_dataset(
    season_year: str,
    season_type: str,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    player_id: int | None = None,
) -> tuple[list[str], list[list]]:
    """``PlayerGameLogs(Base)`` 原始数据集，可按日期区间或球员裁剪。"""
    extra: dict[str, Any] = {}
    if date_from:
        extra["date_from_nullable"] = date_from
    if date_to:
        extra["date_to_nullable"] = date_to
    if player_id:
        extra["player_id_nullable"] = player_id
    scope = f"{date_from}~{date_to}" if date_from else "season"
    return api.fetch_dataset(
        lambda: playergamelogs.PlayerGameLogs(
            season_nullable=season_year,
            season_type_nullable=season_type,
            measure_type_player_game_logs_nullable="Base",
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "player_game_logs",
        label=f"PlayerGameLogs(Base,{season_year},{season_type},{scope},pid={player_id or 0})",
    )


def fetch_season(
    season_year: str,
    season_type: str,
) -> tuple[list[str], list[list]]:
    return fetch_dataset(season_year, season_type)


def fetch_range(
    season_year: str, season_type: str, day: str
) -> tuple[list[str], list[list]]:
    """取某一天（``MM/DD/YYYY``，美国日期）的球员单场数据。

    接口若忽略日期参数会返回整季，调用方仍按 ``GAME_DATE`` / ``GAME_ID`` 过滤；
    这里先筛一遍，避免下游误判。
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
        rows = build_rows(headers, data, season_id)
        total += PLAYER_GAME_LOG.write(conn, rows, refresh=False)
        print(f"[player_game_log] {season_year} {season_type}: {len(rows)} 行")
    if refresh:
        PLAYER_GAME_LOG.refresh_view(conn)
    return total


def write_rows(conn, rows: Sequence[tuple], *, refresh: bool = True) -> int:
    """供旧脚本（逐球员 PlayerGameLog）复用同一套分表与视图逻辑。"""
    return PLAYER_GAME_LOG.write(conn, rows, refresh=refresh)
