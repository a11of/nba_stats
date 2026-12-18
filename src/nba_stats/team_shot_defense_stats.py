"""team_shot_defense_stats 表：球队按投篮区域的防守数据（LeagueDashTeamShotLocations）。

数据源：``LeagueDashTeamShotLocations(distance_range="By Zone", measure_type_simple="Opponent",
per_mode_detailed="PerGame")``，返回每支球队**对手**在各投篮区域的场均
命中数 / 出手数 / 命中率，即球队的区域防守效率。

区域为投篮位置（非联防阵型）：
Restricted Area（篮下）、In The Paint (Non-RA)（油漆区非篮下）、Mid-Range（中距离）、
Left Corner 3 / Right Corner 3（左右底角三分）、Above the Break 3（弧顶及超远三分）、
Backcourt（后场）、Corner 3（左右底角三分合计，注意不要把 Corner 3 与左右底角重复相加）。
每个区域三列均带 ``_opp_`` 前缀，表示对手（防守方）口径。

接口结果集的 ``headers`` 是分组描述（``SHOT_CATEGORY`` + ``columns``），
本模块在 :func:`fetch` 中将其拍平成与数据行一一对应的列名列表。
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from nba_api.stats.endpoints import leaguedashteamshotlocations

from nba_stats import api, config, db
from nba_stats.db import col

# 接口区域名 -> 数据库列前缀
ZONE_PREFIXES = {
    "Restricted Area": "restricted_area",
    "In The Paint (Non-RA)": "paint_non_ra",
    "Mid-Range": "mid_range",
    "Left Corner 3": "left_corner_3",
    "Right Corner 3": "right_corner_3",
    "Above the Break 3": "above_the_break_3",
    "Backcourt": "backcourt",
    "Corner 3": "corner_3",
}
ZONE_METRICS = ("opp_fgm", "opp_fga", "opp_fg_pct")

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_name", "VARCHAR(60)"),
    *[
        col(f"{prefix}_{metric}", "DOUBLE")
        for prefix in ZONE_PREFIXES.values()
        for metric in ZONE_METRICS
    ],
]
PRIMARY_KEYS = ["season_id", "team_id"]
INDEXES = [
    ("idx_team_shot_defense_team", ["team_id"]),
]

TABLE = db.Table("team_shot_defense_stats", COLUMNS, PRIMARY_KEYS, INDEXES)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def _slug(name: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^0-9a-z]+", "_", str(name).lower())).strip("_")


def _flatten_headers(headers: Any, data: Sequence[Sequence[Any]]) -> list[str]:
    """把分组 headers（list[dict]）拍平成数据库列名列表。

    结构示例：``[{"name": "SHOT_CATEGORY", "columnsToSkip": 2, "columnSpan": 3,
    "columnNames": ["Restricted Area", ...]}, {"name": "columns", "columnNames":
    ["TEAM_ID", "TEAM_NAME", "OPP_FGM", ...]}]``。
    """
    if not headers or not isinstance(headers[0], dict):
        return [str(name).lower() for name in (headers or [])]
    categories = next(
        (h for h in headers if h.get("name") == "SHOT_CATEGORY"), headers[0]
    )
    columns = next(
        (h for h in headers if h.get("name") == "columns"), headers[-1]
    )
    zones = list(categories.get("columnNames") or [])
    col_names = [str(name).lower() for name in (columns.get("columnNames") or [])]
    skip = int(categories.get("columnsToSkip") or 2)
    if not zones or len(col_names) <= skip:
        return col_names
    metrics = col_names[skip:skip + len(ZONE_METRICS)]
    flat = col_names[:skip]
    for zone in zones:
        prefix = ZONE_PREFIXES.get(str(zone)) or _slug(str(zone))
        flat.extend(f"{prefix}_{metric}" for metric in metrics)
    if data and len(flat) != len(data[0]):
        return col_names
    return flat


def fetch(season_year: str, season_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    headers, data = api.fetch_dataset(
        lambda: leaguedashteamshotlocations.LeagueDashTeamShotLocations(
            season=season_year,
            season_type_all_star=season_type,
            distance_range="By Zone",
            measure_type_simple="Opponent",
            per_mode_detailed="PerGame",
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "shot_locations",
        label=f"LeagueDashTeamShotLocations({season_type},team={team_id})",
    )
    return _flatten_headers(headers, data), data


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
            print(
                f"[team_shot_defense_stats] {season_year} {season_type}: 无数据（{exc}）"
            )
            continue
        if not data:
            print(f"[team_shot_defense_stats] {season_year} {season_type}: 无数据")
            continue
        rows = db.build_rows_from_headers(
            headers, data, COLUMNS,
            {"season_id": season_id, "season_type": season_type},
        )
        total += TABLE.replace(conn, rows, "season_id = %s", (season_id,))
        print(
            f"[team_shot_defense_stats] {season_year} {season_type}: {len(rows)} 队"
        )
    return total
