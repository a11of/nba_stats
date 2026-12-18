"""team_season_stats 表：球队赛季场均（LeagueDashTeamStats）。

数据源：``LeagueDashTeamStats(per_mode_detailed="PerGame")``，measure 覆盖
Advanced / Four Factors；一次请求返回 30 支球队，一年只有 4 次请求。

写入策略：按 ``(season_id, measure_type)`` 先删后插，重跑即刷新。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguedashteamstats

from nba_stats import api, config, db
from nba_stats.db import col

MEASURE_TYPES = ("Advanced", "Four Factors")

ADVANCED = (
    "e_off_rating", "off_rating", "e_def_rating", "def_rating",
    "e_net_rating", "net_rating", "ast_pct", "ast_to", "ast_ratio",
    "oreb_pct", "dreb_pct", "reb_pct", "tm_tov_pct", "efg_pct", "ts_pct",
    "e_pace", "pace", "pace_per40", "poss", "pie",
)
FOUR_FACTORS = (
    "efg_pct", "fta_rate", "tm_tov_pct", "oreb_pct",
    "opp_efg_pct", "opp_fta_rate", "opp_tov_pct", "opp_oreb_pct",
)


def _union(*groups: Sequence[str], skip: Sequence[str] = ()) -> list[db.Column]:
    seen = set(skip)
    columns = []
    for group in groups:
        for name in group:
            if name in seen:
                continue
            seen.add(name)
            columns.append(col(name, "DOUBLE"))
    return columns


COMMON_COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("measure_type", "VARCHAR(20)"),
    col("season_type", "VARCHAR(32)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_name", "VARCHAR(60)"),
    col("gp", "INT"),
    col("w", "INT"),
    col("l", "INT"),
    col("w_pct", "DOUBLE"),
    col("min", "DOUBLE"),
]

COLUMNS = COMMON_COLUMNS + _union(
    ADVANCED, FOUR_FACTORS, skip=[c.name for c in COMMON_COLUMNS]
)
PRIMARY_KEYS = ["season_id", "measure_type", "team_id"]

TABLE = db.Table("team_season_stats", COLUMNS, PRIMARY_KEYS)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, measure_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguedashteamstats.LeagueDashTeamStats(
            season=season_year,
            season_type_all_star=season_type,
            measure_type_detailed_defense=measure_type,
            per_mode_detailed="PerGame",
            rank="N",
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_team_stats",
        label=f"LeagueDashTeamStats({measure_type},{season_type},team={team_id or 0})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    measure_types: Sequence[str] = MEASURE_TYPES,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        for measure_type in measure_types:
            headers, data = fetch(season_year, season_type, measure_type)
            rows = db.build_rows_from_headers(
                headers,
                data,
                COLUMNS,
                {"season_id": season_id, "measure_type": measure_type,
                 "season_type": season_type},
            )
            total += TABLE.replace(
                conn, rows,
                "season_id = %s AND measure_type = %s",
                (season_id, measure_type),
            )
            print(
                f"[team_season_stats] {season_year} {season_type} "
                f"{measure_type}: {len(rows)} 队"
            )
    return total
