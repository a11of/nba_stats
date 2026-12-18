"""team_lineup_stats 表：阵容组合（2 人 / 5 人）的赛季累计效率。

同一张表整合两个接口：

* ``TeamDashLineups(team_id=...)`` —— 逐队请求，是该队阵容的**完整**口径
  （接口单次最多返回 250 行，按 ``MIN`` 倒序，所以只丢极低分钟的零星组合）；
* ``LeagueDashLineups(...)`` —— 联赛级一次请求，单次最多返回 2000 行（同样按
  ``MIN`` 倒序）。实测 2026-27 常规赛 5 人组合里，勇士 250 条只有 77 条出现在这
  2000 行里，所以它**不能**当作完整数据源；但它的 ``*_RANK`` 是按**全联盟**该
  组合规模的完整总体算出来的（实测勇士某 5 人组 ``NET_RATING_RANK`` = 3972，
  远超返回的 2000 行），因此非常适合补 ``lg_*_rank``。

两者对同一组合的数值逐列一致（已验证 MIN / GP / OFF_RATING / DEF_RATING /
NET_RATING / PIE / POSS 完全相同），因此按 ``group_id`` 合并是安全的：
先逐队写入完整数据，再用联赛级结果补排名列。

口径（``measure_type=Advanced``）：

* ``min_total`` 是组合的**总分钟**（Advanced 口径下 MIN 不随 PerMode 缩放，55.0
  即该 5 人组本季一共打了 55 分钟），场均分钟可用 ``min_total / gp``；
* ``poss`` 是总回合数，``*_rating`` 是每百回合，``*_pct`` 是比率；
* ``sum_time_played`` 为接口原值，单位是**0.1 秒**，等于该组合 5 人各自在场时长之和；
* ``lg_*_rank`` 是该组合在**全联盟同规模组合**中的排名（1 = 最好），
  由 ``LeagueDashLineups`` 提供；未出现在那 2000 行内的组合为 NULL。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguedashlineups, teamdashlineups
from nba_api.stats.static import teams as static_teams

from nba_stats import api, config, db
from nba_stats.db import col

# 只保留分析真正会用到的组合维度：2 人（化学反应）与 5 人（完整阵容）。
# 3 / 4 人组合与这两者高度重叠，却会让行数翻倍，需要时改这里即可。
GROUP_QUANTITIES = (2,3,4,5)

KEY_NAMES = [
    "season_id",
    "season_type",
    "group_quantity",
    "group_id",
    "team_id",
    "team_abbreviation",
]
STAT_NAMES = [
    "group_name",
    "gp", "w", "l", "w_pct", "min_total", "sum_time_played",
    "e_off_rating", "off_rating", "e_def_rating", "def_rating",
    "e_net_rating", "net_rating",
    "ast_pct", "ast_to", "ast_ratio", "oreb_pct", "dreb_pct", "reb_pct",
    "tm_tov_pct", "efg_pct", "ts_pct", "e_pace", "pace", "pace_per40",
    "poss", "pie",
]
RANK_NAMES = [
    "lg_gp_rank", "lg_w_rank", "lg_l_rank", "lg_w_pct_rank", "lg_min_rank",
    "lg_off_rating_rank", "lg_def_rating_rank", "lg_net_rating_rank",
    "lg_ast_pct_rank", "lg_ast_to_rank", "lg_ast_ratio_rank",
    "lg_oreb_pct_rank", "lg_dreb_pct_rank", "lg_reb_pct_rank",
    "lg_tm_tov_pct_rank", "lg_efg_pct_rank", "lg_ts_pct_rank",
    "lg_pace_rank", "lg_pie_rank",
]

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("group_quantity", "SMALLINT UNSIGNED"),
    col("group_id", "VARCHAR(120)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("group_name", "VARCHAR(300)"),
    col("gp", "INT"),
    col("w", "INT"),
    col("l", "INT"),
    col("w_pct", "DOUBLE"),
    col("min_total", "DOUBLE"),
    col("sum_time_played", "BIGINT"),
    col("e_off_rating", "DOUBLE"),
    col("off_rating", "DOUBLE"),
    col("e_def_rating", "DOUBLE"),
    col("def_rating", "DOUBLE"),
    col("e_net_rating", "DOUBLE"),
    col("net_rating", "DOUBLE"),
    col("ast_pct", "DOUBLE"),
    col("ast_to", "DOUBLE"),
    col("ast_ratio", "DOUBLE"),
    col("oreb_pct", "DOUBLE"),
    col("dreb_pct", "DOUBLE"),
    col("reb_pct", "DOUBLE"),
    col("tm_tov_pct", "DOUBLE"),
    col("efg_pct", "DOUBLE"),
    col("ts_pct", "DOUBLE"),
    col("e_pace", "DOUBLE"),
    col("pace", "DOUBLE"),
    col("pace_per40", "DOUBLE"),
    col("poss", "DOUBLE"),
    col("pie", "DOUBLE"),
    # 联盟内相对排名（仅 LeagueDashLineups 提供，前 2000 组合内）
    *[col(name, "INT") for name in RANK_NAMES],
]
PRIMARY_KEYS = ["season_id", "season_type", "group_quantity", "group_id"]
INDEXES = [
    ("idx_lineup_team", ["team_id", "group_quantity"]),
    ("idx_lineup_net", ["net_rating"]),
]

TABLE = db.Table("team_lineup_stats", COLUMNS, PRIMARY_KEYS, INDEXES)

_COLUMN_BY_NAME = {column.name: column for column in COLUMNS}

# 接口列名 -> 数据库列名，其余列名小写后即数据库列名。
_RENAMES = {"MIN": "MIN_TOTAL"}
# 队内排名（TeamDashLineups 的 *_RANK 是队内口径）与联盟不可比，不入库；
# LeagueDashLineups 的同名列改为 lg_* 前缀后再入库。
_SKIP_SUFFIX = "_RANK"
_DROP = {"GROUP_SET"}
TEAM_DATASET = "lineups"


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def projection(*, with_ranks: bool) -> tuple[list[str], list[db.Column]]:
    names = KEY_NAMES + STAT_NAMES + (RANK_NAMES if with_ranks else [])
    return names, [_COLUMN_BY_NAME[name] for name in names]


_ABBREVIATION_CACHE: dict[int, str] = {}


def team_abbreviation(team_id: int) -> str | None:
    """取自 nba_api 的本地静态球队表，不产生请求。"""
    if not _ABBREVIATION_CACHE:
        _ABBREVIATION_CACHE.update(
            {team["id"]: team["abbreviation"] for team in static_teams.get_teams()}
        )
    return _ABBREVIATION_CACHE.get(team_id)


def _select(
    headers: Sequence[str],
    data: Sequence[Sequence],
    *,
    league: bool,
) -> tuple[list[str], list[list]]:
    """剔除不入库的列，并把联盟排名列改名为 ``lg_*``。"""
    positions: list[int] = []
    names: list[str] = []
    for index, header in enumerate(headers):
        name = str(header).upper()
        if name in _DROP:
            continue
        if name.endswith(_SKIP_SUFFIX):
            if not league:
                continue
            name = "LG_" + name
            if name.lower() not in _COLUMN_BY_NAME:
                continue
        else:
            name = _RENAMES.get(name, name)
        positions.append(index)
        names.append(name)
    return names, [[row[index] for index in positions] for row in data]


def fetch_team(
    season_year: str,
    season_type: str,
    team_id: int,
    group_quantity: int,
) -> tuple[list[str], list[list]]:
    """单队阵容（完整口径）。接口列名不含 TEAM_ID，球队信息由调用方补齐。"""
    return api.fetch_dataset(
        lambda: teamdashlineups.TeamDashLineups(
            team_id=team_id,
            season=season_year,
            season_type_all_star=season_type,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Advanced",
            rank="N",
            group_quantity=group_quantity,
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
        ),
        TEAM_DATASET,
        label=f"TeamDashLineups({team_id},{group_quantity})",
    )


def fetch_league(
    season_year: str,
    season_type: str,
    group_quantity: int,
) -> tuple[list[str], list[list]]:
    """联赛级阵容（单次最多 2000 行，按 MIN 倒序），只用来补联盟排名。"""
    return api.fetch_dataset(
        lambda: leaguedashlineups.LeagueDashLineups(
            season=season_year,
            season_type_all_star=season_type,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Advanced",
            rank="N",
            group_quantity=group_quantity,
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
        ),
        TEAM_DATASET,
        label=f"LeagueDashLineups({group_quantity})",
    )


def write_team(
    conn,
    headers: Sequence[str],
    data: Sequence[Sequence],
    *,
    season_id: str,
    season_type: str,
    team_id: int,
    group_quantity: int,
) -> int:
    names, columns = projection(with_ranks=False)
    fixed = {
        "season_id": season_id,
        "season_type": season_type,
        "group_quantity": group_quantity,
        "team_id": team_id,
        "team_abbreviation": team_abbreviation(team_id),
    }
    payload_headers, payload_data = _select(headers, data, league=False)
    rows = db.build_rows_from_headers(payload_headers, payload_data, columns, fixed)
    return db.upsert(conn, TABLE.name, names, rows, PRIMARY_KEYS)


def write_league(
    conn,
    headers: Sequence[str],
    data: Sequence[Sequence],
    *,
    season_id: str,
    season_type: str,
    group_quantity: int,
) -> int:
    names, columns = projection(with_ranks=True)
    fixed = {
        "season_id": season_id,
        "season_type": season_type,
        "group_quantity": group_quantity,
    }
    payload_headers, payload_data = _select(headers, data, league=True)
    rows = db.build_rows_from_headers(payload_headers, payload_data, columns, fixed)
    rows = [row for row in rows if row[names.index("team_id")] is not None]
    return db.upsert(conn, TABLE.name, names, rows, PRIMARY_KEYS)


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    team_ids: Sequence[int] | None = None,
    group_quantities: Sequence[int] | None = None,
) -> int:
    """逐队抓完整阵容，再用联赛级结果补联盟排名。

    每个赛事类型 ``len(group_quantities) × (队数 + 1)`` 次请求。
    """
    from nba_stats import sync as _sync  # 延迟导入，避免循环依赖

    group_quantities = list(group_quantities or GROUP_QUANTITIES)
    TABLE.ensure(conn)
    ids = list(team_ids) if team_ids else _sync.current_team_ids()
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        for group_quantity in group_quantities:
            written = 0
            for team_id in ids:
                try:
                    headers, data = fetch_team(
                        season_year, season_type, team_id, group_quantity
                    )
                except RuntimeError as exc:
                    print(f"[team_lineup_stats] {team_id} {group_quantity}人: 无数据（{exc}）")
                    continue
                if data:
                    written += write_team(
                        conn, headers, data,
                        season_id=season_id, season_type=season_type,
                        team_id=team_id, group_quantity=group_quantity,
                    )
            try:
                headers, data = fetch_league(season_year, season_type, group_quantity)
            except RuntimeError as exc:
                print(f"[team_lineup_stats] 联盟 {group_quantity}人: 无数据（{exc}）")
            else:
                if data:
                    write_league(
                        conn, headers, data,
                        season_id=season_id, season_type=season_type,
                        group_quantity=group_quantity,
                    )
            total += written
            print(
                f"[team_lineup_stats] {season_year} {season_type} {group_quantity} 人组合: "
                f"{written} 行（{len(ids)} 队）+ 联盟排名"
            )
    return total

