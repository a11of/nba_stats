"""player_shot_defense_stats 表：球员作为最近防守人的被投篮数据（LeagueDashPtDefend）。

这是「降准」的官方口径：``d_fg_pct``（实际被命中率）对比 ``normal_fg_pct``（联盟平均
期望命中率），差值即 ``pct_plusminus``（负值代表比平均防得更好）。

按 ``defense_category`` 分 6 组（整体 / 三分 / 两分 / 6 英尺内 / 10 英尺内 / 15 英尺外），
一组一次请求，全联盟约 480 行。注意各分组返回的列名不同（整体用 ``D_FG_*``，
分距离用 ``FG2_*`` / ``LT_06_*`` / ``GT_15_*``），因此表结构是它们的并集。
"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import leaguedashptdefend

from nba_stats import api, config, db
from nba_stats.db import col

DEFENSE_CATEGORIES = (
    "Overall",         # 整体
    "3 Pointers",      # 三分
    "2 Pointers",      # 两分
    "Less Than 6Ft",   # 6 英尺内
    "Less Than 10Ft",  # 10 英尺内
    "Greater Than 15Ft",  # 15 英尺外
)

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("defense_category", "VARCHAR(20)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("position", "VARCHAR(10)"),
    col("age", "SMALLINT"),
    col("gp", "INT"),
    col("g", "INT"),
    col("freq", "DOUBLE"),
    # Overall
    col("d_fgm", "DOUBLE"),
    col("d_fga", "DOUBLE"),
    col("d_fg_pct", "DOUBLE"),
    col("normal_fg_pct", "DOUBLE"),
    col("pct_plusminus", "DOUBLE"),
    # 3 Pointers
    col("fg3m", "DOUBLE"),
    col("fg3a", "DOUBLE"),
    col("fg3_pct", "DOUBLE"),
    col("ns_fg3_pct", "DOUBLE"),
    # 2 Pointers
    col("fg2m", "DOUBLE"),
    col("fg2a", "DOUBLE"),
    col("fg2_pct", "DOUBLE"),
    col("ns_fg2_pct", "DOUBLE"),
    # Less Than 6Ft
    col("fgm_lt_06", "DOUBLE"),
    col("fga_lt_06", "DOUBLE"),
    col("lt_06_pct", "DOUBLE"),
    col("ns_lt_06_pct", "DOUBLE"),
    # Less Than 10Ft
    col("fgm_lt_10", "DOUBLE"),
    col("fga_lt_10", "DOUBLE"),
    col("lt_10_pct", "DOUBLE"),
    col("ns_lt_10_pct", "DOUBLE"),
    # Greater Than 15Ft
    col("fgm_gt_15", "DOUBLE"),
    col("fga_gt_15", "DOUBLE"),
    col("gt_15_pct", "DOUBLE"),
    col("ns_gt_15_pct", "DOUBLE"),
    # 分距离分组的降准差值（整体用的是 pct_plusminus）
    col("plusminus", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "defense_category", "player_id"]
INDEXES = [
    ("idx_player_shot_defense_player", ["player_id"]),
    ("idx_player_shot_defense_team", ["team_id"]),
]

TABLE = db.Table("player_shot_defense_stats", COLUMNS, PRIMARY_KEYS, INDEXES)

MAP = [
    (None, "season_id"),
    (None, "season_type"),
    (None, "defense_category"),
    ("CLOSE_DEF_PERSON_ID", "player_id"),
    ("PLAYER_NAME", "player_name"),
    ("PLAYER_LAST_TEAM_ID", "team_id"),
    ("PLAYER_LAST_TEAM_ABBREVIATION", "team_abbreviation"),
    ("PLAYER_POSITION", "position"),
    ("AGE", "age"),
    ("GP", "gp"),
    ("G", "g"),
    ("FREQ", "freq"),
    ("D_FGM", "d_fgm"),
    ("D_FGA", "d_fga"),
    ("D_FG_PCT", "d_fg_pct"),
    ("NORMAL_FG_PCT", "normal_fg_pct"),
    ("PCT_PLUSMINUS", "pct_plusminus"),
    ("FG3M", "fg3m"),
    ("FG3A", "fg3a"),
    ("FG3_PCT", "fg3_pct"),
    ("NS_FG3_PCT", "ns_fg3_pct"),
    ("FG2M", "fg2m"),
    ("FG2A", "fg2a"),
    ("FG2_PCT", "fg2_pct"),
    ("NS_FG2_PCT", "ns_fg2_pct"),
    ("FGM_LT_06", "fgm_lt_06"),
    ("FGA_LT_06", "fga_lt_06"),
    ("LT_06_PCT", "lt_06_pct"),
    ("NS_LT_06_PCT", "ns_lt_06_pct"),
    ("FGM_LT_10", "fgm_lt_10"),
    ("FGA_LT_10", "fga_lt_10"),
    ("LT_10_PCT", "lt_10_pct"),
    ("NS_LT_10_PCT", "ns_lt_10_pct"),
    ("FGM_GT_15", "fgm_gt_15"),
    ("FGA_GT_15", "fga_gt_15"),
    ("GT_15_PCT", "gt_15_pct"),
    ("NS_GT_15_PCT", "ns_gt_15_pct"),
    ("PLUSMINUS", "plusminus"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


# 每组的「命中数 / 出手数 / 实际命中率 / 联盟期望命中率」四列。分段合并时计数直接相加、
# 命中率用出手数加权、降准差值重新相减。
CATEGORY_FIELDS = {
    "Overall": ("d_fgm", "d_fga", "d_fg_pct", "normal_fg_pct"),
    "3 Pointers": ("fg3m", "fg3a", "fg3_pct", "ns_fg3_pct"),
    "2 Pointers": ("fg2m", "fg2a", "fg2_pct", "ns_fg2_pct"),
    "Less Than 6Ft": ("fgm_lt_06", "fga_lt_06", "lt_06_pct", "ns_lt_06_pct"),
    "Less Than 10Ft": ("fgm_lt_10", "fga_lt_10", "lt_10_pct", "ns_lt_10_pct"),
    "Greater Than 15Ft": ("fgm_gt_15", "fga_gt_15", "gt_15_pct", "ns_gt_15_pct"),
}
# 分段合并时的「场均计数列」：按各段 GP 加权，不能直接相加
PER_GAME_FIELDS = (
    "freq",
    "d_fgm", "d_fga", "fg3m", "fg3a", "fg2m", "fg2a",
    "fgm_lt_06", "fga_lt_06", "fgm_lt_10", "fga_lt_10", "fgm_gt_15", "fga_gt_15",
)


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def merge_segments(
    rows: Sequence[tuple], columns: Sequence[db.Column], category: str
) -> tuple[list[tuple], int]:
    """合并同一球员的多条球队分段，返回 ``(行, 被合并掉的条数)``。

    联盟级 ``LeagueDashPtDefend`` 对赛季中被交易的球员会返回两段球队区间，但
    ``PLAYER_LAST_TEAM_ID`` 都写成「赛季最终球队」，没有列能区分两段，因此主键
    ``(season_id, defense_category, player_id)`` 必然冲突。

    两段的场次互不重叠，所以要按段还原总量再合成：
    ``场均值 × GP`` 得到该段总量，累加后除以总 GP。命中率同理用出手总量重算，
    联盟期望命中率用出手量加权——直接相加或简单平均都会算错。
    """
    names = [column.name for column in columns]
    positions = {name: index for index, name in enumerate(names)}
    made_col, att_col, pct_col, ns_col = CATEGORY_FIELDS[category]

    groups: dict[Any, list[tuple]] = {}
    order: list[Any] = []
    for row in rows:
        player_id = row[positions["player_id"]]
        if player_id not in groups:
            groups[player_id] = []
            order.append(player_id)
        groups[player_id].append(row)

    merged: list[tuple] = []
    merged_away = 0
    for player_id in order:
        group = groups[player_id]
        if len(group) == 1:
            merged.append(group[0])
            continue
        merged_away += len(group) - 1
        last = group[-1]            # 描述性列（姓名 / 球队 / 位置 / 年龄）取最后一段
        values = list(last)

        games = [_num(row[positions["gp"]]) if "gp" in positions else 0.0 for row in group]
        total_games = sum(games)

        if "gp" in positions:
            values[positions["gp"]] = int(total_games)
        if "g" in positions:
            values[positions["g"]] = int(sum(
                _num(row[positions["g"]]) for row in group
            ))

        weights = games if total_games else [1.0] * len(group)
        for field in PER_GAME_FIELDS:
            position = positions.get(field)
            if position is None:
                continue
            present = [
                (row, weight)
                for row, weight in zip(group, weights)
                if row[position] is not None
            ]
            if not present:
                # 该列不属于本分组（如「2 Pointers」不返回 D_FGA），保持 NULL 而不是 0，
                # 否则下游 SUM/AVG 会把「不适用」当成「零」
                values[position] = None
                continue
            present_weight = sum(weight for _, weight in present) or 1.0
            values[position] = sum(
                _num(row[position]) * weight for row, weight in present
            ) / present_weight

        # 命中率与降准：用出手总量重算（等价于按出手数加权）
        made = sum(
            _num(row[positions[made_col]]) * weight
            for row, weight in zip(group, weights)
        ) if made_col in positions else 0.0
        att = sum(
            _num(row[positions[att_col]]) * weight
            for row, weight in zip(group, weights)
        ) if att_col in positions else 0.0
        expected = sum(
            _num(row[positions[att_col]]) * weight * _num(row[positions[ns_col]])
            for row, weight in zip(group, weights)
        ) if att_col in positions and ns_col in positions else 0.0
        actual = made / att if att else None
        normal = expected / att if att else None
        if pct_col in positions:
            values[positions[pct_col]] = actual
        if ns_col in positions:
            values[positions[ns_col]] = normal

        diff = actual - normal if actual is not None and normal is not None else None
        target = "pct_plusminus" if category == "Overall" else "plusminus"
        if target in positions:
            values[positions[target]] = diff
        merged.append(tuple(values))
    return merged, merged_away


def fetch(season_year: str, season_type: str, defense_category: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguedashptdefend.LeagueDashPtDefend(
            season=season_year,
            season_type_all_star=season_type,
            defense_category=defense_category,
            per_mode_simple="PerGame",
            league_id=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_p_tdefend",
        label=f"LeagueDashPtDefend({defense_category},{season_type},team={team_id or 0})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    categories: Sequence[str] = DEFENSE_CATEGORIES,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        for category in categories:
            headers, data = fetch(season_year, season_type, category)
            if not data:
                print(
                    f"[player_shot_defense_stats] {season_year} {season_type} "
                    f"{category}: 无数据"
                )
                continue
            rows = db.build_rows(
                headers, data, COLUMNS, MAP,
                {
                    "season_id": season_id,
                    "season_type": season_type,
                    "defense_category": category,
                },
            )
            rows, merged = merge_segments(rows, COLUMNS, category)
            if merged:
                print(
                    f"[player_shot_defense_stats] {season_year} {season_type} "
                    f"{category}: {merged} 条交易球员的球队分段已合并"
                )
            total += TABLE.replace(
                conn, rows,
                "season_id = %s AND defense_category = %s",
                (season_id, category),
            )
            print(
                f"[player_shot_defense_stats] {season_year} {season_type} "
                f"{category}: {len(rows)} 人"
            )
    return total
