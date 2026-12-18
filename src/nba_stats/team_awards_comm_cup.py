"""team_awards_comm_cup 表：球队季中锦标赛冠军（TeamDetails.TeamAwardsCommCup）。

NBA 目前多数球队该结果集为空，表结构保留以备后续数据。
"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("year_awarded", "SMALLINT"),
    col("opposite_team", "VARCHAR(100)"),
]
PRIMARY_KEYS = ["team_id", "year_awarded"]

TABLE = db.Table("team_awards_comm_cup", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamAwardsCommCup"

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
