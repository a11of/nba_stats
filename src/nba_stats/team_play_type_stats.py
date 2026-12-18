"""team_play_type_stats 表：球队进攻打法与防守面对各打法（SynergyPlayTypes，赛季场均单表）。

数据源：``SynergyPlayTypes(per_mode_simple="PerGame", player_or_team_abbreviation="T")``。

* ``type_grouping="Offensive"``：球队进攻时各种打法的表现；
* ``type_grouping="Defensive"``：球队防守时**面对对手各种打法**的表现
  （``play_type`` 仍是对手的进攻打法，``ppp`` / ``fg_pct`` 等是让对手打出的数据）。

该接口**不能**一次取全部打法——``play_type_nullable`` 留空会返回 0 行，因此按
``PLAY_TYPES`` 逐个请求；两种分组各 11 次，一个赛事类型共 22 次请求、每次 30 支球队。

字段口径：
* ``poss_pct`` 是该打法占球队全部回合的比例，与 PerMode 无关；
* ``ppp``（每回合得分）、``percentile``（联盟百分位）是赛季比率值；
* ``poss`` / ``pts`` / ``fgm`` / ``fga`` / ``fgmx`` 在 PerGame 下是**场均**值。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import synergyplaytypes

from nba_stats import api, config, db
from nba_stats.db import col

PLAY_TYPES = (
    "Transition",     # 转换进攻
    "Isolation",      # 单打
    "PRBallHandler",  # 挡拆持球人
    "PRRollman",      # 挡拆顺下
    "Postup",         # 低位背身
    "Spotup",         # 定点投篮
    "Handoff",        # 手递手
    "Cut",            # 空切
    "OffScreen",      # 无球掩护
    "OffRebound",     # 二次进攻
    "Misc",           # 杂项
)

TYPE_GROUPINGS = ("Offensive", "Defensive")

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("play_type", "VARCHAR(30)"),
    col("type_grouping", "VARCHAR(20)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("percentile", "DOUBLE"),
    col("gp", "INT"),
    col("poss_pct", "DOUBLE"),
    col("ppp", "DOUBLE"),
    col("fg_pct", "DOUBLE"),
    col("ft_poss_pct", "DOUBLE"),
    col("tov_poss_pct", "DOUBLE"),
    col("sf_poss_pct", "DOUBLE"),
    col("plusone_poss_pct", "DOUBLE"),
    col("score_poss_pct", "DOUBLE"),
    col("efg_pct", "DOUBLE"),
    col("poss", "DOUBLE"),
    col("pts", "DOUBLE"),
    col("fgm", "DOUBLE"),
    col("fga", "DOUBLE"),
    col("fgmx", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "type_grouping", "play_type", "team_id"]
INDEXES = [
    ("idx_team_play_type_team", ["team_id"]),
]

TABLE = db.Table("team_play_type_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(
    season_year: str,
    season_type: str,
    play_type: str,
    type_grouping: str = "Offensive",
):
    return api.fetch_dataset(
        lambda: synergyplaytypes.SynergyPlayTypes(
            season=season_year,
            season_type_all_star=season_type,
            play_type_nullable=play_type,
            type_grouping_nullable=type_grouping,
            player_or_team_abbreviation="T",
            per_mode_simple="PerGame",
            league_id=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
        ),
        "synergy_play_type",
        label=f"SynergyPlayTypes({type_grouping},{play_type},{season_type})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    play_types: Sequence[str] = PLAY_TYPES,
    type_groupings: Sequence[str] = TYPE_GROUPINGS,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        for type_grouping in type_groupings:
            for play_type in play_types:
                headers, data = fetch(season_year, season_type, play_type, type_grouping)
                if not data:
                    print(
                        f"[team_play_type_stats] {season_year} {season_type} "
                        f"{type_grouping} {play_type}: 无数据"
                    )
                    continue
                rows = db.build_rows_from_headers(
                    headers,
                    data,
                    COLUMNS,
                    {
                        "season_id": season_id,
                        "season_type": season_type,
                        "type_grouping": type_grouping,
                    },
                )
                total += TABLE.replace(
                    conn,
                    rows,
                    "season_id = %s AND type_grouping = %s AND play_type = %s",
                    (season_id, type_grouping, play_type),
                )
                print(
                    f"[team_play_type_stats] {season_year} {season_type} "
                    f"{type_grouping} {play_type}: {len(rows)} 队"
                )
    return total
