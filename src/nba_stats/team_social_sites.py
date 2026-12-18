"""team_social_sites 表：球队社交媒体链接（TeamDetails.TeamSocialSites）。"""

from __future__ import annotations

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("account_type", "VARCHAR(30)"),
    col("website_link", "VARCHAR(255)"),
]
PRIMARY_KEYS = ["team_id", "account_type"]

TABLE = db.Table("team_social_sites", COLUMNS, PRIMARY_KEYS)

DATASET = "TeamSocialSites"

MAP = [
    (None, "team_id"),
    ("ACCOUNTTYPE", "account_type"),
    ("WEBSITE_LINK", "website_link"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, payload: dict[str, list], team_id: int | None = None) -> int:
    rows = db.build_rows(
        payload["headers"], payload["data"], COLUMNS, MAP, {"team_id": team_id}
    )
    return TABLE.write(conn, rows)
