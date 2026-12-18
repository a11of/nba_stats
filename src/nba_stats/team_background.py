"""team_background 表：球队基本档案（TeamDetails.TeamBackground）。"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("abbreviation", "VARCHAR(10)"),
    col("nickname", "VARCHAR(50)"),
    col("year_founded", "SMALLINT"),
    col("city", "VARCHAR(50)"),
    col("arena", "VARCHAR(100)"),
    col("arena_capacity", "INT"),
    col("owner", "VARCHAR(100)"),
    col("general_manager", "VARCHAR(100)"),
    col("head_coach", "VARCHAR(100)"),
    col("d_league_affiliation", "VARCHAR(100)"),
]
PRIMARY_KEYS = ["team_id"]

TABLE = db.Table("team_background", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamBackground"

MAP = [
    ("TEAM_ID", "team_id"),
    ("ABBREVIATION", "abbreviation"),
    ("NICKNAME", "nickname"),
    ("YEARFOUNDED", "year_founded"),
    ("CITY", "city"),
    ("ARENA", "arena"),
    ("ARENACAPACITY", "arena_capacity"),
    ("OWNER", "owner"),
    ("GENERALMANAGER", "general_manager"),
    ("HEADCOACH", "head_coach"),
    ("DLEAGUEAFFILIATION", "d_league_affiliation"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, payload: dict[str, list], team_id: int | None = None) -> int:
    rows = db.build_rows(payload["headers"], payload["data"], COLUMNS, MAP)
    return TABLE.write(conn, rows)
