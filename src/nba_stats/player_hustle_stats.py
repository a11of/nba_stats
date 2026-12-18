"""player_hustle_stats 表：拼抢与掩护数据（LeagueHustleStatsPlayer，赛季场均单表）。

数据源：``LeagueHustleStatsPlayer(per_mode_time="PerGame")``，一次请求返回全联盟
（约 500 行），支持 ``team_id_nullable`` 过滤，因此每日增量可以按球队单独请求。

这张表填补了两个此前完全没有数据的维度：

* **掩护**：``screen_assists``（掩护助攻次数）、``screen_ast_pts``（掩护助攻直接得分）；
* **篮板对抗**：``box_outs`` / ``off_boxouts`` / ``def_boxouts``（卡位次数）、
  ``box_out_player_rebs``（卡位后自己拿到篮板 = 把握几率）、
  ``box_out_player_team_rebs``（卡位后队友拿到篮板 = 卡位让板）。

另有 ``contested_shots``（干扰出手）、``deflections``（破坏球）、``charges_drawn``
（造进攻犯规）、``loose_balls_recovered``（抢到无主球）。

口径：``PerGame`` 下计数列全部是**场均**，``min`` 是场均分钟，``g`` 是出场数。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguehustlestatsplayer

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("age", "SMALLINT"),
    col("g", "INT"),
    col("min", "DOUBLE"),
    col("contested_shots", "DOUBLE"),
    col("contested_shots_2pt", "DOUBLE"),
    col("contested_shots_3pt", "DOUBLE"),
    col("deflections", "DOUBLE"),
    col("charges_drawn", "DOUBLE"),
    # 掩护
    col("screen_assists", "DOUBLE"),
    col("screen_ast_pts", "DOUBLE"),
    # 无主球
    col("off_loose_balls_recovered", "DOUBLE"),
    col("def_loose_balls_recovered", "DOUBLE"),
    col("loose_balls_recovered", "DOUBLE"),
    col("pct_loose_balls_recovered_off", "DOUBLE"),
    col("pct_loose_balls_recovered_def", "DOUBLE"),
    # 卡位 / 篮板对抗
    col("off_boxouts", "DOUBLE"),
    col("def_boxouts", "DOUBLE"),
    col("box_out_player_team_rebs", "DOUBLE"),
    col("box_out_player_rebs", "DOUBLE"),
    col("box_outs", "DOUBLE"),
    col("pct_box_outs_off", "DOUBLE"),
    col("pct_box_outs_def", "DOUBLE"),
    col("pct_box_outs_team_reb", "DOUBLE"),
    col("pct_box_outs_reb", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "player_id"]
INDEXES = [
    ("idx_player_hustle_team", ["team_id"]),
]

TABLE = db.Table("player_hustle_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguehustlestatsplayer.LeagueHustleStatsPlayer(
            season=season_year,
            season_type_all_star=season_type,
            per_mode_time="PerGame",
            league_id_nullable=config.LEAGUE_ID,
            # ISTRound 默认 None 会被序列化成字符串 "None"，显式传空
            ist_round_nullable="",
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "hustle_stats_player",
        label=f"LeagueHustleStatsPlayer({season_type},team={team_id})",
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
            print(f"[player_hustle_stats] {season_year} {season_type}: 无数据（{exc}）")
            continue
        if not data:
            print(f"[player_hustle_stats] {season_year} {season_type}: 无数据")
            continue
        rows = db.build_rows_from_headers(
            headers, data, COLUMNS,
            {"season_id": season_id, "season_type": season_type},
        )
        total += TABLE.replace(conn, rows, "season_id = %s", (season_id,))
        print(f"[player_hustle_stats] {season_year} {season_type}: {len(rows)} 人")
    return total
