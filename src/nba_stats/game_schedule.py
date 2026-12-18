"""game_schedule 表：全量赛程（ScheduleLeagueV2.SeasonGames）。

``ScheduleLeagueV2`` 返回 200+ 列，这里只落库分析常用的一部分；
``game_date_time_beijing`` 由 ``gameDateTimeUTC`` 换算为东八区。
赛事类型无法从字段直接读取时，按 gameId 前缀判定：001 季前赛、002 常规赛、
003 全明星、004 季后赛、005 附加赛。
"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import scheduleleaguev2

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("league_id", "VARCHAR(10)"),
    col("season_year", "VARCHAR(10)"),
    col("game_id", "VARCHAR(20)"),
    col("game_date_est", "DATETIME"),
    col("game_time_est", "DATETIME"),
    col("game_date_time_est", "DATETIME"),
    col("game_date_utc", "DATETIME"),
    col("game_time_utc", "DATETIME"),
    col("game_date_time_utc", "DATETIME"),
    col("away_team_time", "DATETIME"),
    col("home_team_time", "DATETIME"),
    col("game_date_time_beijing", "DATETIME"),
    col("week_number", "INT"),
    col("home_team_id", "BIGINT UNSIGNED"),
    col("away_team_id", "BIGINT UNSIGNED"),
    col("game_code", "VARCHAR(30)"),
    col("game_status", "INT"),
    col("game_status_text", "VARCHAR(40)"),
    col("game_label", "VARCHAR(40)"),
    col("arena_name", "VARCHAR(100)"),
    col("arena_city", "VARCHAR(60)"),
    col("arena_state", "VARCHAR(20)"),
    col("season_type", "VARCHAR(32)"),
    col("season_id", "VARCHAR(10)"),
    col("home_team_score", "INT"),
    col("away_team_score", "INT"),
    col("home_team_tricode", "VARCHAR(5)"),
    col("away_team_tricode", "VARCHAR(5)"),
]
PRIMARY_KEYS = ["game_id"]
INDEXES = [
    ("idx_game_schedule_season", ["season_id"]),
    ("idx_game_schedule_home_team", ["home_team_id"]),
    ("idx_game_schedule_away_team", ["away_team_id"]),
]

TABLE = db.Table("game_schedule", COLUMNS, PRIMARY_KEYS, INDEXES)

_GAME_ID_SEASON_TYPES = {
    "001": "Preseason",
    "002": "Regular Season",
    "003": "All Star",
    "004": "Playoffs",
    "005": "Play-In",
    "006": "NBA Cup",
}


def season_type_from_game_id(game_id: Any) -> str | None:
    text = db.to_text(game_id)
    if not text:
        return None
    return _GAME_ID_SEASON_TYPES.get(text[:3])


def build_rows(
    headers: Sequence[str], data: Sequence[Sequence[Any]]
) -> list[tuple]:
    index = {name: position for position, name in enumerate(headers)}
    rows = []
    for raw in data:
        record = {name: raw[position] for name, position in index.items()}
        game_id = db.to_text(record.get("gameId"))
        season_year = db.to_text(record.get("seasonYear"))
        season_type = season_type_from_game_id(game_id)
        season_id = None
        if season_year and season_type in config.SEASON_TYPE_CODES:
            season_id = db.season_id_for(season_year, season_type)
        rows.append((
            db.to_text(record.get("leagueId")),
            season_year,
            game_id,
            db.to_datetime(record.get("gameDateEst")),
            db.to_datetime(record.get("gameTimeEst")),
            db.to_datetime(record.get("gameDateTimeEst")),
            db.to_datetime(record.get("gameDateUTC")),
            db.to_datetime(record.get("gameTimeUTC")),
            db.to_datetime(record.get("gameDateTimeUTC")),
            db.to_datetime(record.get("awayTeamTime")),
            db.to_datetime(record.get("homeTeamTime")),
            db.to_beijing(record.get("gameDateTimeUTC")),
            db.to_int(record.get("weekNumber")),
            db.to_int(record.get("homeTeam_teamId")),
            db.to_int(record.get("awayTeam_teamId")),
            db.to_text(record.get("gameCode")),
            db.to_int(record.get("gameStatus")),
            db.to_text(record.get("gameStatusText")),
            db.to_text(record.get("gameLabel")),
            db.to_text(record.get("arenaName")),
            db.to_text(record.get("arenaCity")),
            db.to_text(record.get("arenaState")),
            season_type,
            season_id,
            db.to_int(record.get("homeTeam_score")),
            db.to_int(record.get("awayTeam_score")),
            db.to_text(record.get("homeTeam_teamTricode")),
            db.to_text(record.get("awayTeam_teamTricode")),
        ))
    return rows


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, season: str) -> int:
    headers, data = api.fetch_dataset(
        lambda: scheduleleaguev2.ScheduleLeagueV2(
            league_id=config.LEAGUE_ID,
            season=season,
            timeout=config.REQUEST_TIMEOUT,
        ),
        "season_games",
        label=f"ScheduleLeagueV2({season})",
    )
    rows = [row for row in build_rows(headers, data) if row[2] is not None]
    total = TABLE.write(conn, rows)
    print(f"[game_schedule] {season}: {total} 行")
    return total
