"""player_clutch_stats 表：球员关键时刻数据（LeagueDashPlayerClutch，赛季场均单表）。

口径固定为「最后 5 分钟、分差 ≤5 分」（``clutch_time`` / ``point_diff`` 也作为列存储，
便于将来同时保存多个窗口）。measure 覆盖 Base / Advanced / Misc / Scoring / Usage，
每次请求返回全联盟（约 370 人），一季 5 个 measure × 赛事类型数次请求。

``Usage`` 视图的 ``MIN`` 是关键时刻总分钟（不随 PerMode 缩放），已统一换算为场均；
``Advanced`` / ``Scoring`` 视图的 ``FGM`` / ``FGA`` 也是赛季总计，同样折算成场均；
``*_RANK`` 排名列不入库，需要排名时用 ``RANK() OVER (...)`` 现算。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguedashplayerclutch

from nba_stats import api, config, db
from nba_stats.db import col

MEASURE_TYPES = ("Base", "Advanced", "Misc", "Scoring", "Usage")
CLUTCH_TIME = "Last 5 Minutes"
POINT_DIFF = "5"

ADVANCED = (
    "off_rating", "def_rating", "net_rating",
    "e_off_rating", "e_def_rating", "e_net_rating",
    "ast_pct", "ast_to", "ast_ratio", "oreb_pct", "dreb_pct", "reb_pct",
    "tm_tov_pct", "e_tov_pct", "efg_pct", "ts_pct", "usg_pct", "e_usg_pct",
    "e_pace", "pace", "pace_per40", "pie", "poss", "fgm_pg", "fga_pg",
)
BASE = (
    "fgm", "fga", "fg_pct", "fg3m", "fg3a", "fg3_pct", "ftm", "fta", "ft_pct",
    "oreb", "dreb", "reb", "ast", "tov", "stl", "blk", "blka", "pf", "pfd",
    "pts", "plus_minus", "nba_fantasy_pts", "dd2", "td3",
)
MISC = (
    "pts_off_tov", "pts_2nd_chance", "pts_fb", "pts_paint",
    "opp_pts_off_tov", "opp_pts_2nd_chance", "opp_pts_fb", "opp_pts_paint",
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

COMMON_COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("measure_type", "VARCHAR(20)"),
    col("season_type", "VARCHAR(32)"),
    col("clutch_time", "VARCHAR(30)"),
    col("point_diff", "VARCHAR(10)"),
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


COLUMNS = COMMON_COLUMNS + _union(
    BASE, ADVANCED, MISC, SCORING, USAGE, skip=[c.name for c in COMMON_COLUMNS]
)
PRIMARY_KEYS = ["season_id", "measure_type", "clutch_time", "point_diff", "player_id"]
INDEXES = [
    ("idx_player_clutch_player", ["player_id"]),
    ("idx_player_clutch_team", ["team_id"]),
]

TABLE = db.Table("player_clutch_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, measure_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguedashplayerclutch.LeagueDashPlayerClutch(
            season=season_year,
            season_type_all_star=season_type,
            measure_type_detailed_defense=measure_type,
            per_mode_detailed="PerGame",
            clutch_time=CLUTCH_TIME,
            point_diff=POINT_DIFF,
            rank="N",
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_player_clutch",
        label=f"LeagueDashPlayerClutch({measure_type},{season_type},team={team_id or 0})",
    )


def _normalize_counts(rows: list[tuple], measure_type: str) -> list[tuple]:
    """``Advanced`` / ``Scoring`` 视图的 ``FGM`` / ``FGA`` 即使 PerGame 也返回赛季总计，
    而 ``Base`` 返回场均；同一张表里同一列不能有两种口径，这里统一折算成场均。

    ``POSS`` 属于官方不随 PerMode 缩放的字段，保持赛季总计（与 ``player_season_stats`` 一致）。
    """
    if measure_type == "Base":
        return rows
    names = [c.name for c in COLUMNS]
    pos_gp = names.index("gp")
    positions = [names.index(name) for name in ("fgm", "fga")]
    fixed = []
    for row in rows:
        values = list(row)
        games = values[pos_gp]
        for position in positions:
            if values[position] is not None and games:
                values[position] = round(values[position] / games, 3)
        fixed.append(tuple(values))
    return fixed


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
            if not data:
                print(
                    f"[player_clutch_stats] {season_year} {season_type} "
                    f"{measure_type}: 无数据"
                )
                continue
            rows = db.build_rows_from_headers(
                headers,
                data,
                COLUMNS,
                {
                    "season_id": season_id,
                    "measure_type": measure_type,
                    "season_type": season_type,
                    "clutch_time": CLUTCH_TIME,
                    "point_diff": POINT_DIFF,
                },
            )
            rows = db.per_game_minutes(rows, COLUMNS, measure_type)
            rows = _normalize_counts(rows, measure_type)
            total += TABLE.replace(
                conn, rows,
                "season_id = %s AND measure_type = %s "
                "AND clutch_time = %s AND point_diff = %s",
                (season_id, measure_type, CLUTCH_TIME, POINT_DIFF),
            )
            print(
                f"[player_clutch_stats] {season_year} {season_type} "
                f"{measure_type}: {len(rows)} 人"
            )
    return total
