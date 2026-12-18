"""team_payroll 表：球队薪资空间（由 player_contract 汇总）。

``payroll`` = 该队所有球员在当季的薪资之和（数据来自 ESPN，精确到美元）；
其余空间列由 ``salary_cap`` 的阈值算出：

* ``cap_space`` = ``salary_cap - payroll``（负数表示超帽）；
* ``tax_space`` = ``luxury_tax_line - payroll``；
* ``first_apron_space`` / ``second_apron_space`` 同理。

阈值没维护时空间列为 NULL，``payroll`` 仍然可用。

注意：``player_count`` / ``payroll`` 只统计 **ESPN 有当季薪资记录**的球员。ESPN 的
``contracts`` 对部分球员（当季合同到期、双向合同、尚未公布续约）没有当季条目，
这类球员不计入，因此 payroll 可能是「已知合同的下限」，球队之间的完整度也不同。
需要完整名单时结合 ``team_roster`` 比对。
"""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

from nba_stats import config, db, salary_cap
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("player_count", "INT"),
    col("payroll", "BIGINT"),
    col("salary_cap", "BIGINT"),
    col("cap_space", "BIGINT"),
    col("luxury_tax_line", "BIGINT"),
    col("tax_space", "BIGINT"),
    col("first_apron", "BIGINT"),
    col("first_apron_space", "BIGINT"),
    col("second_apron", "BIGINT"),
    col("second_apron_space", "BIGINT"),
    col("updated_at", "DATETIME"),
]
PRIMARY_KEYS = ["season_id", "team_id"]

TABLE = db.Table("team_payroll", COLUMNS, PRIMARY_KEYS)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def _space(limit: int | None, payroll: int | None) -> int | None:
    if limit is None or payroll is None:
        return None
    return int(limit) - int(payroll)


def _distinct_season_ids(conn) -> list[str]:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT DISTINCT season_id FROM `player_contract` "
            "WHERE season_id IS NOT NULL ORDER BY season_id"
        )
        return [row[0] for row in cursor.fetchall()]


def _aggregate(conn, season_id: str) -> list[tuple]:
    """按球队汇总 payroll（不用 db.select，避免聚合表达式被反引号包成列名）。"""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT team_id, MAX(team_abbreviation), MAX(team_name), "
            "COUNT(*), SUM(salary) FROM `player_contract` "
            "WHERE season_id = %s AND salary IS NOT NULL "
            "GROUP BY team_id ORDER BY SUM(salary) DESC",
            (season_id,),
        )
        return list(cursor.fetchall())


def sync(conn, season_ids: Sequence[str] | None = None) -> int:
    """按 ``player_contract`` 汇总球队 payroll，再套用 ``salary_cap`` 阈值。"""
    ensure_schema(conn)
    if season_ids is None:
        season_ids = _distinct_season_ids(conn)

    total = 0
    missing: list[str] = []
    for season_id in season_ids:
        thresholds = salary_cap.get_cap(conn, season_id) or {}
        if not thresholds or thresholds.get("salary_cap") is None:
            missing.append(_season_year(season_id))
        now = datetime.now()
        cap = thresholds.get("salary_cap")
        tax = thresholds.get("luxury_tax_line")
        apron1 = thresholds.get("first_apron")
        apron2 = thresholds.get("second_apron")
        rows = [
            (
                season_id,
                team_id,
                abbreviation,
                team_name,
                count,
                payroll,
                cap,
                _space(cap, payroll),
                tax,
                _space(tax, payroll),
                apron1,
                _space(apron1, payroll),
                apron2,
                _space(apron2, payroll),
                now,
            )
            for team_id, abbreviation, team_name, count, payroll
            in _aggregate(conn, season_id)
        ]
        total += TABLE.replace(conn, rows, "season_id = %s", (season_id,))
        print(f"[team_payroll] {season_id}: {len(rows)} 支球队")
    if missing:
        print(
            "[team_payroll] 以下赛季未维护工资帽，cap_space 等列留空："
            f"{', '.join(missing)}；可用 python main.py salary-cap --season <赛季> "
            "--cap <金额> --tax <金额> 补充后重算"
        )
    return total


def _season_year(season_id: str) -> str:
    """'22026' -> '2026-27'。"""
    start = int(str(season_id)[1:])
    return f"{start}-{str(start + 1)[-2:]}"


def current_payroll(conn, season: str = config.DEFAULT_SEASON) -> dict[str, int]:
    """便捷查询：{球队缩写: payroll}。"""
    season_id = db.season_id_for(season, "Regular Season")
    return {
        row[0]: row[1]
        for row in db.select(
            conn, TABLE.name, ["team_abbreviation", "payroll"], "season_id = %s", (season_id,)
        )
        if row[0]
    }
