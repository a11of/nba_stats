"""team_retired 表：球队退役球衣（TeamDetails.TeamRetired）。

数据库表使用自增 ``id`` 主键且无自然唯一键，因此按球队整体替换写入。
"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player", "VARCHAR(100)"),
    col("position", "VARCHAR(128)"),
    col("jersey", "VARCHAR(10)"),
    col("seasons_with_team", "VARCHAR(100)"),
    col("year", "SMALLINT"),
]
PRIMARY_KEYS = ["team_id", "player_id"]

TABLE = db.Table("team_retired", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamRetired"

MAP = [
    (None, "team_id"),
    ("PLAYERID", "player_id"),
    ("PLAYER", "player"),
    ("POSITION", "position"),
    ("JERSEY", "jersey"),
    ("SEASONSWITHTEAM", "seasons_with_team"),
    ("YEAR", "year"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, payload: dict[str, list], team_id: int | None = None) -> int:
    rows = db.build_rows(
        payload["headers"], payload["data"], COLUMNS, MAP, {"team_id": team_id}
    )
    if team_id is None or not rows:
        return 0
    return TABLE.replace(conn, rows, "team_id = %s", (team_id,))
