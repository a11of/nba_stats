"""team_year 表：球队存在的年份区间（CommonTeamYears）。

用于按历史赛季遍历球队，避免对不存在的球队发起请求。
"""

from __future__ import annotations

from nba_api.stats.endpoints import commonteamyears

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("abbreviation", "VARCHAR(10)"),
    col("min_year", "SMALLINT"),
    col("max_year", "SMALLINT"),
]
PRIMARY_KEYS = ["team_id"]

TABLE = db.Table("team_year", COLUMNS, PRIMARY_KEYS)

MAP = [
    ("TEAM_ID", "team_id"),
    ("ABBREVIATION", "abbreviation"),
    ("MIN_YEAR", "min_year"),
    ("MAX_YEAR", "max_year"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn) -> int:
    headers, data = api.fetch_dataset(
        lambda: commonteamyears.CommonTeamYears(
            league_id=config.LEAGUE_ID, timeout=config.REQUEST_TIMEOUT
        ),
        "team_years",
        label="CommonTeamYears",
    )
    rows = db.build_rows(headers, data, COLUMNS, MAP)
    return TABLE.write(conn, rows)
