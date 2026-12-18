"""team_hustle_stats 表：球队拼抢与掩护数据（LeagueHustleStatsTeam，赛季场均单表）。

数据源：``LeagueHustleStatsTeam(per_mode_time="PerGame")``，一次请求返回全联盟
30 支球队，支持 ``team_id_nullable`` 过滤，因此每日增量可以按球队单独请求。

口径与 ``player_hustle_stats`` 一致：``PerGame`` 下计数列全部为**场均**，
``min`` 是场均分钟。球队级没有球员的 ``box_out_player_rebs`` 等个人卡位结果列，
只有 ``box_outs`` / ``off_boxouts`` / ``def_boxouts`` 与卡位比例。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguehustlestatsteam

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_name", "VARCHAR(60)"),
    col("min", "DOUBLE"),
    col("contested_shots", "DOUBLE"),
    col("contested_shots_2pt", "DOUBLE"),
    col("contested_shots_3pt", "DOUBLE"),
    col("deflections", "DOUBLE"),
    col("charges_drawn", "DOUBLE"),
    col("screen_assists", "DOUBLE"),
    col("screen_ast_pts", "DOUBLE"),
    col("off_loose_balls_recovered", "DOUBLE"),
    col("def_loose_balls_recovered", "DOUBLE"),
    col("loose_balls_recovered", "DOUBLE"),
    col("pct_loose_balls_recovered_off", "DOUBLE"),
    col("pct_loose_balls_recovered_def", "DOUBLE"),
    col("off_boxouts", "DOUBLE"),
    col("def_boxouts", "DOUBLE"),
    col("box_outs", "DOUBLE"),
    col("pct_box_outs_off", "DOUBLE"),
    col("pct_box_outs_def", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "team_id"]
INDEXES = [
    ("idx_team_hustle_team", ["team_id"]),
]

TABLE = db.Table("team_hustle_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguehustlestatsteam.LeagueHustleStatsTeam(
            season=season_year,
            season_type_all_star=season_type,
            per_mode_time="PerGame",
            league_id_nullable=config.LEAGUE_ID,
            # ISTRound 默认 None 会被序列化成字符串 "None"，与 player_hustle_stats 一致
            ist_round_nullable="",
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "hustle_stats_team",
        label=f"LeagueHustleStatsTeam({season_type},team={team_id})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        try:
            headers, data = fetch(season_year, season_type)
        except RuntimeError as exc:
            print(f"[team_hustle_stats] {season_year} {season_type}: 无数据（{exc}）")
            continue
        if not data:
            print(f"[team_hustle_stats] {season_year} {season_type}: 无数据")
            continue
        rows = db.build_rows_from_headers(
            headers, data, COLUMNS,
            {"season_id": season_id, "season_type": season_type},
        )
        total += TABLE.replace(conn, rows, "season_id = %s", (season_id,))
        print(f"[team_hustle_stats] {season_year} {season_type}: {len(rows)} 队")
    return total
