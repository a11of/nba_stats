"""player_season_stats 表：球员赛季场均（LeagueDashPlayerStats）。

数据源：``LeagueDashPlayerStats(per_mode_detailed="PerGame")``，measure 覆盖
Advanced / Misc / Scoring / Usage；一次请求返回全联盟（约 500 行），无需按场累积。

写入策略：按 ``(season_id, measure_type)`` 先删后插。该接口每名球员只返回一行
（交易球员用其最后一支球队，GP 与场均都是整季口径），因此重跑只会刷新数据，
不会因球员换队留下旧球队的重复行。

``*_RANK`` 排名列不入库，需要排名时用 ``RANK() OVER (ORDER BY ...)`` 现算。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguedashplayerstats

from nba_stats import api, config, db
from nba_stats.db import col

MEASURE_TYPES = ("Advanced", "Misc", "Scoring", "Usage")

# 各 measure 特有的指标（列并集，PerGame 下均为小数，统一 DOUBLE）
ADVANCED = (
    "e_off_rating", "off_rating", "e_def_rating", "def_rating",
    "e_net_rating", "net_rating", "ast_pct", "ast_to", "ast_ratio",
    "oreb_pct", "dreb_pct", "reb_pct", "tm_tov_pct", "e_tov_pct",
    "efg_pct", "ts_pct", "usg_pct", "e_usg_pct", "e_pace", "pace",
    "pace_per40", "pie", "poss", "fgm", "fga", "fgm_pg", "fga_pg", "fg_pct",
)
MISC = (
    "pts_off_tov", "pts_2nd_chance", "pts_fb", "pts_paint",
    "opp_pts_off_tov", "opp_pts_2nd_chance", "opp_pts_fb", "opp_pts_paint",
    "blk", "blka", "pf", "pfd", "nba_fantasy_pts",
)
SCORING = (
    "pct_fga_2pt", "pct_fga_3pt", "pct_pts_2pt", "pct_pts_2pt_mr",
    "pct_pts_3pt", "pct_pts_fb", "pct_pts_ft", "pct_pts_off_tov",
    "pct_pts_paint", "pct_ast_2pm", "pct_uast_2pm", "pct_ast_3pm",
    "pct_uast_3pm", "pct_ast_fgm", "pct_uast_fgm",
)
USAGE = (
    "usg_pct", "pct_fgm", "pct_fga", "pct_fg3m", "pct_fg3a", "pct_ftm",
    "pct_fta", "pct_oreb", "pct_dreb", "pct_reb", "pct_ast", "pct_tov",
    "pct_stl", "pct_blk", "pct_blka", "pct_pf", "pct_pfd", "pct_pts",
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
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("age", "SMALLINT"),
    col("gp", "INT"),
    col("w", "INT"),
    col("l", "INT"),
    col("w_pct", "DOUBLE"),
    col("min", "DOUBLE"),
]

COLUMNS = COMMON_COLUMNS + _union(
    ADVANCED, MISC, SCORING, USAGE, skip=[c.name for c in COMMON_COLUMNS]
)
PRIMARY_KEYS = ["season_id", "measure_type", "player_id"]
INDEXES = [
    ("idx_player_season_stats_player", ["player_id"]),
    ("idx_player_season_stats_team", ["team_id"]),
]

TABLE = db.Table("player_season_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, measure_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguedashplayerstats.LeagueDashPlayerStats(
            season=season_year,
            season_type_all_star=season_type,
            measure_type_detailed_defense=measure_type,
            per_mode_detailed="PerGame",
            rank="N",
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_player_stats",
        label=f"LeagueDashPlayerStats({measure_type},{season_type},team={team_id or 0})",
    )


def _normalize_min(rows: list[tuple], measure_type: str) -> list[tuple]:
    """``LeagueDashPlayerStats`` 的 Usage 视图 MIN 返回赛季总分钟（不随 PerMode 缩放），
    其他 measure 返回场均分钟；这里统一为场均，避免同一列口径不一致。"""
    return db.per_game_minutes(rows, COLUMNS, measure_type)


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
            rows = _normalize_min(rows, measure_type)
            total += TABLE.replace(
                conn, rows,
                "season_id = %s AND measure_type = %s",
                (season_id, measure_type),
            )
            print(
                f"[player_season_stats] {season_year} {season_type} "
                f"{measure_type}: {len(rows)} 人"
            )
    return total
