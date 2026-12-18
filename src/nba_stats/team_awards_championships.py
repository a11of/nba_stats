"""team_awards_championships 表：球队总冠军（TeamDetails.TeamAwardsChampionships）。"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("year_awarded", "SMALLINT"),
    col("opposite_team", "VARCHAR(100)"),
]
PRIMARY_KEYS = ["team_id", "year_awarded"]

TABLE = db.Table("team_awards_championships", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamAwardsChampionships"

MAP = [
    (None, "team_id"),
    ("YEARAWARDED", "year_awarded"),
    ("OPPOSITETEAM", "opposite_team"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, payload: dict[str, list], team_id: int | None = None) -> int:
    rows = db.build_rows(
        payload["headers"], payload["data"], COLUMNS, MAP, {"team_id": team_id}
    )
    return TABLE.write(conn, rows)
