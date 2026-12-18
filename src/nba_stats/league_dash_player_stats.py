"""league_dash_player_stats 表：球员赛季追踪数据（LeagueDashPtStats，Player 视角）。

12 种 ``PtMeasureType`` 的列集合不同，这里取并集建一张宽表，用 ``measure_type``
区分；``per_mode="PerGame"`` 与赛季场均表口径一致。

写入策略：按 ``(season_id, measure_type)`` 先删后插，重跑即刷新。
"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import leaguedashptstats

from nba_stats import api, config, db
from nba_stats.db import col

TABLE_NAME = "league_dash_player_stats"

MEASURE_TYPES = (
    "SpeedDistance",
    "Rebounding",
    "Possessions",
    "CatchShoot",
    "PullUpShot",
    "Defense",
    "Drives",
    "Passing",
    "ElbowTouch",
    "PostTouch",
    "PaintTouch",
    "Efficiency",
)

CORE_COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("measure_type", "VARCHAR(20)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("team_id", "BIGINT UNSIGNED"),
]
PRIMARY_KEYS = ["season_id", "measure_type", "player_id"]
TEXT_COLUMNS = {
    "player_name": "VARCHAR(100)",
    "team_abbreviation": "VARCHAR(10)",
    "team_name": "VARCHAR(60)",
}
INT_COLUMNS = {"gp", "w", "l"}

TABLE = db.Table(TABLE_NAME, CORE_COLUMNS, PRIMARY_KEYS)


def ensure_schema(conn) -> None:
    """先建核心列；其余指标列在首次 ``sync`` 时按 API 返回自动补齐。"""
    if not db.table_exists(conn, TABLE_NAME):
        TABLE.ensure(conn)


def fetch(season_year: str, season_type: str, measure_type: str, team_id: int | None = None):
    extra = {"team_id_nullable": team_id} if team_id else {}
    return api.fetch_dataset(
        lambda: leaguedashptstats.LeagueDashPtStats(
            pt_measure_type=measure_type,
            per_mode_simple="PerGame",
            player_or_team="Player",
            season=season_year,
            season_type_all_star=season_type,
            league_id_nullable=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_pt_stats",
        label=f"LeagueDashPtStats(Player,{measure_type},{season_type},team={team_id or 0})",
    )


def _columns(all_headers: Sequence[str]) -> list[db.Column]:
    return CORE_COLUMNS + db.infer_columns(
        all_headers,
        skip=[c.name for c in CORE_COLUMNS],
        text_columns=TEXT_COLUMNS,
        int_columns=INT_COLUMNS,
    )


def _fill_core(rows: Sequence[tuple], columns: Sequence[db.Column]) -> list[tuple]:
    """主键列不能为 NULL：无球队的球员行 team_id 记 0。"""
    names = [c.name for c in columns]
    indexes = [names.index(key) for key in PRIMARY_KEYS if key in names]
    filled = []
    for row in rows:
        values = list(row)
        for index in indexes:
            if values[index] is None:
                values[index] = 0
        filled.append(tuple(values))
    return filled


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    measure_types: Sequence[str] = MEASURE_TYPES,
) -> int:
    payloads: list[tuple[str, str, list[Any], list[Any]]] = []
    headers_seen: list[str] = []
    for season_type in season_types:
        for measure_type in measure_types:
            headers, data = fetch(season_year, season_type, measure_type)
            payloads.append((season_type, measure_type, headers, data))
            headers_seen.extend(headers)

    columns = _columns(headers_seen)
    table = db.Table(TABLE_NAME, columns, PRIMARY_KEYS)

    # 结构变化（主键或列集合）时重建：这两张表是纯缓存，重建后立即重新写入
    existing = db.existing_columns(conn, TABLE_NAME)
    if existing and (
        db.primary_key_columns(conn, TABLE_NAME) != PRIMARY_KEYS
        or not set(table.column_names) <= existing
    ):
        print(f"[{TABLE_NAME}] 结构不匹配，重建表")
        db.drop_table(conn, TABLE_NAME)
    table.ensure(conn)

    total = 0
    for season_type, measure_type, headers, data in payloads:
        season_id = db.season_id_for(season_year, season_type)
        rows = db.build_rows_from_headers(
            headers, data, columns, {"season_id": season_id, "measure_type": measure_type}
        )
        rows = _fill_core(rows, columns)
        db.delete_where(
            conn, TABLE_NAME,
            "season_id = %s AND measure_type = %s",
            (season_id, measure_type),
        )
        total += db.upsert(
            conn, TABLE_NAME, table.column_names, rows, PRIMARY_KEYS
        )
    print(f"[{TABLE_NAME}] {season_year}: {total} 行")
    return total
