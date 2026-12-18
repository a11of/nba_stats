"""team_history 表：球队历史队名（TeamDetails.TeamHistory）。

同一球队可能有多段历史（改名/迁城），主键为 ``(team_id, year_founded)``。
"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("city", "VARCHAR(50)"),
    col("nickname", "VARCHAR(50)"),
    col("year_founded", "SMALLINT"),
    col("year_active_till", "SMALLINT"),
]
PRIMARY_KEYS = ["team_id", "year_founded"]

TABLE = db.Table("team_history", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamHistory"

MAP = [
    ("TEAM_ID", "team_id"),
    ("CITY", "city"),
    ("NICKNAME", "nickname"),
    ("YEARFOUNDED", "year_founded"),
    ("YEARACTIVETILL", "year_active_till"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, payload: dict[str, list], team_id: int | None = None) -> int:
    rows = db.build_rows(payload["headers"], payload["data"], COLUMNS, MAP)
    return TABLE.write(conn, rows)
