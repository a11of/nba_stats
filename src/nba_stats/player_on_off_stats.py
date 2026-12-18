"""player_on_off_stats 表：球员在场 / 不在场时球队的表现（TeamPlayerOnOffDetails）。

数据源：``TeamPlayerOnOffDetails(team_id=...)``，一次请求返回该队全部球员的
「在场」与「不在场」两套球队数据，因此用 :func:`api.fetch_datasets` 一次拿两个
结果集再拼成同一批行。

为什么用 ``TeamPlayerOnOffDetails`` 而不是 ``TeamPlayerOnOffSummary``：Summary
只有 ``GP / MIN / PLUS_MINUS / OFF_RATING / DEF_RATING / NET_RATING`` 六列，
逐列比对后确认它**完全被 Details 覆盖**（同参数下六列数值一致），Details 只是
额外少了 ``PLUS_MINUS``——而 ``PLUS_MINUS`` 由 Details 的 Base 口径提供。
所以 Summary 属于冗余接口，这里不再重复请求。

口径（两个 measure 的 ``MIN`` 含义不同，已按列名区分）：

* ``Base``：计数列与 ``min`` 都是**场均**（``min`` = 场均分钟）；
* ``Advanced``：``min_total`` 是**总分钟**（不随 PerMode 缩放），
  ``poss`` 是总回合数，``*_rating`` 是每百回合，``*_pct`` 是比率。

``court_status`` 取 ``On`` / ``Off``：``On`` 是「该球员在场时的球队数据」，
``Off`` 是「该球员下场后的球队数据」，两者之差就是在场净收益。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import teamplayeronoffdetails

from nba_stats import api, config, db
from nba_stats.db import col

KEY_NAMES = [
    "season_id",
    "season_type",
    "team_id",
    "team_abbreviation",
    "player_id",
    "player_name",
    "court_status",
]

# 同一张表容纳两个 measure 的列：按行 upsert，互不覆盖（见 MEASURE_COLUMNS）。
MEASURE_COLUMNS = {
    "Base": [
        "gp", "w", "l", "w_pct", "min",
        "fgm", "fga", "fg_pct", "fg3m", "fg3a", "fg3_pct",
        "ftm", "fta", "ft_pct", "oreb", "dreb", "reb",
        "ast", "tov", "stl", "blk", "blka", "pf", "pfd", "pts",
        "plus_minus",
    ],
    "Advanced": [
        "gp", "min_total",
        "e_off_rating", "off_rating", "e_def_rating", "def_rating",
        "e_net_rating", "net_rating",
        "ast_pct", "ast_to", "ast_ratio", "oreb_pct", "dreb_pct", "reb_pct",
        "tm_tov_pct", "efg_pct", "ts_pct", "e_pace", "pace", "pace_per40",
        "poss", "pie",
    ],
}
MEASURE_TYPES = tuple(MEASURE_COLUMNS)

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("court_status", "VARCHAR(3)"),
    # ---- Base ----
    col("gp", "INT"),
    col("w", "INT"),
    col("l", "INT"),
    col("w_pct", "DOUBLE"),
    col("min", "DOUBLE"),
    col("fgm", "DOUBLE"),
    col("fga", "DOUBLE"),
    col("fg_pct", "DOUBLE"),
    col("fg3m", "DOUBLE"),
    col("fg3a", "DOUBLE"),
    col("fg3_pct", "DOUBLE"),
    col("ftm", "DOUBLE"),
    col("fta", "DOUBLE"),
    col("ft_pct", "DOUBLE"),
    col("oreb", "DOUBLE"),
    col("dreb", "DOUBLE"),
    col("reb", "DOUBLE"),
    col("ast", "DOUBLE"),
    col("tov", "DOUBLE"),
    col("stl", "DOUBLE"),
    col("blk", "DOUBLE"),
    col("blka", "DOUBLE"),
    col("pf", "DOUBLE"),
    col("pfd", "DOUBLE"),
    col("pts", "DOUBLE"),
    col("plus_minus", "DOUBLE"),
    # ---- Advanced ----
    col("min_total", "DOUBLE"),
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
]
PRIMARY_KEYS = ["season_id", "team_id", "player_id", "court_status"]
INDEXES = [
    ("idx_player_on_off_player", ["player_id"]),
    ("idx_player_on_off_team", ["team_id"]),
]

TABLE = db.Table("player_on_off_stats", COLUMNS, PRIMARY_KEYS, INDEXES)

_COLUMN_BY_NAME = {column.name: column for column in COLUMNS}

# 接口列名 -> 数据库列名；其余列名小写后与数据库列名一致。
_RENAMES = {
    "VS_PLAYER_ID": "PLAYER_ID",
    "VS_PLAYER_NAME": "PLAYER_NAME",
}
# Advanced 口径的 MIN 是总分钟，改名避免与 Base 的场均 min 冲突。
_RENAMES_ADVANCED = {"MIN": "MIN_TOTAL"}
# 排名列与全联盟不可比（这里是队内排名），不入库。
_SKIP_SUFFIX = "_RANK"

DATASETS = (
    "players_on_court_team_player_on_off_details",
    "players_off_court_team_player_on_off_details",
)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def projection(measure: str) -> tuple[list[str], list[db.Column]]:
    """返回该 measure 要写入的列名与列定义（顺序一致，供部分 upsert 使用）。"""
    names = KEY_NAMES + MEASURE_COLUMNS[measure]
    return names, [_COLUMN_BY_NAME[name] for name in names]


def _clean_headers(headers: Sequence[str], measure: str) -> list[str]:
    renames = dict(_RENAMES)
    if measure == "Advanced":
        renames.update(_RENAMES_ADVANCED)
    cleaned = []
    for header in headers:
        name = str(header).upper()
        if _is_skipped(name):
            continue
        cleaned.append(renames.get(name, name))
    return cleaned


def _is_skipped(api_name: str) -> bool:
    return api_name.endswith(_SKIP_SUFFIX) or api_name in {"GROUP_SET", "TEAM_NAME"}


def fetch(
    season_year: str,
    season_type: str,
    measure: str,
    team_id: int,
) -> tuple[list[str], list[list]]:
    """一次请求取回 On / Off 两个结果集，拼成同一份 (headers, data)。

    ``TeamPlayerOnOffDetails`` 只接受 ``team_id``，没有联赛级入口，必须逐队调用。
    球员只出现在自己所属球队的结果里，因此换队球员会在两队各留一行（本就该如此）。
    """
    payload = api.fetch_datasets(
        lambda: teamplayeronoffdetails.TeamPlayerOnOffDetails(
            team_id=team_id,
            season=season_year,
            season_type_all_star=season_type,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense=measure,
            rank="N",
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
        ),
        DATASETS,
        label=f"TeamPlayerOnOffDetails({team_id},{measure})",
    )
    headers: list[str] | None = None
    positions: list[int] = []
    data: list[list] = []
    for attribute in DATASETS:
        payload_headers = payload[attribute].get("headers") or []
        payload_data = payload[attribute].get("data") or []
        if not payload_data:
            continue
        if headers is None:
            headers = _clean_headers(payload_headers, measure)
            # 跳过的列要在行里同步剔除，位置才对得上
            positions = [
                i
                for i, raw in enumerate(payload_headers)
                if not _is_skipped(str(raw).upper())
            ]
        data.extend([[row[i] for i in positions] for row in payload_data])
    return headers or [], data


def write_measure(conn, measure: str, headers, data, fixed: dict) -> int:
    """按 measure 的列子集写入，两个 measure 互不覆盖对方的列。"""
    names, columns = projection(measure)
    rows = db.build_rows_from_headers(headers, data, columns, fixed)
    rows = [row for row in rows if row[names.index("player_id")] is not None]
    return db.upsert(conn, TABLE.name, names, rows, PRIMARY_KEYS)


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    team_ids: Sequence[int] | None = None,
) -> int:
    """按球队逐队抓取（接口只接受 team_id，没有联赛级入口）。

    常规赛 + 季后赛各 ``队数 × 2`` 次请求（Base / Advanced 各一轮）。
    """
    from nba_stats import sync as _sync  # 延迟导入，避免循环依赖

    TABLE.ensure(conn)
    ids = list(team_ids) if team_ids else _sync.current_team_ids()
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        fixed = {"season_id": season_id, "season_type": season_type}
        for measure in MEASURE_TYPES:
            written = 0
            for team_id in ids:
                try:
                    headers, data = fetch(season_year, season_type, measure, team_id)
                except RuntimeError as exc:
                    print(f"[player_on_off_stats] {team_id} {measure}: 无数据（{exc}）")
                    continue
                if data:
                    written += write_measure(conn, measure, headers, data, fixed)
            total += written
            print(
                f"[player_on_off_stats] {season_year} {season_type} {measure}: "
                f"{written} 行（{len(ids)} 队）"
            )
    return total
