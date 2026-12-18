"""salary_cap 表：工资帽 / 奢侈税线 / 两道土豪线（按赛季手工维护）。

免费数据源都没有「工资帽金额」这一点：ESPN 给得出每名球员的精确薪资，但联盟的
工资帽、奢侈税线、first/second apron 只有官方新闻稿和 CBA 文档，HoopsHype /
Spotrac / Basketball-Reference 全部禁止抓取。因此本表作为**人工维护的阈值配置**：

    python main.py salary-cap --season 2026-27 --cap 165000000 --tax 200000000 \\
        --first-apron 195000000 --second-apron 208000000

``team_payroll`` 会用这里的阈值计算球队薪资空间（``cap_amount - payroll``）；
阈值没填时对应空间列为 NULL，但 ``team_payroll.payroll`` 仍然是精确值。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from nba_stats import db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_year", "VARCHAR(10)"),
    col("salary_cap", "BIGINT"),
    col("luxury_tax_line", "BIGINT"),
    col("first_apron", "BIGINT"),
    col("second_apron", "BIGINT"),
    col("note", "VARCHAR(200)"),
    col("updated_at", "DATETIME"),
]
PRIMARY_KEYS = ["season_id"]

TABLE = db.Table("salary_cap", COLUMNS, PRIMARY_KEYS)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn) -> int:
    """建表；阈值本身由 :func:`set_cap` 手工写入。"""
    TABLE.ensure(conn)
    return 0


def set_cap(
    conn,
    season: str,
    *,
    cap: int | None = None,
    tax: int | None = None,
    first_apron: int | None = None,
    second_apron: int | None = None,
    note: str | None = None,
) -> int:
    """写入/更新某个赛季的工资帽阈值（未传的字段保持原值）。"""
    TABLE.ensure(conn)
    season_id = db.season_id_for(season, "Regular Season")
    existing = {
        row[0]: row
        for row in db.select(
            conn,
            TABLE.name,
            TABLE.column_names,
            "season_id = %s",
            (season_id,),
        )
    }.get(season_id)

    current = dict(zip(TABLE.column_names, existing)) if existing else {}
    if (
        not existing
        and cap is None
        and tax is None
        and first_apron is None
        and second_apron is None
        and note is None
    ):
        print(f"[salary_cap] {season} 尚未维护工资帽阈值，未写入任何行")
        return 0
    row = (
        season_id,
        season,
        cap if cap is not None else current.get("salary_cap"),
        tax if tax is not None else current.get("luxury_tax_line"),
        first_apron if first_apron is not None else current.get("first_apron"),
        second_apron if second_apron is not None else current.get("second_apron"),
        note if note is not None else current.get("note"),
        datetime.now(),
    )
    written = TABLE.write(conn, [row])
    print(f"[salary_cap] {season}: {dict(zip(TABLE.column_names, row))}")
    return written


def get_cap(conn, season_id: str) -> dict[str, Any] | None:
    if not db.table_exists(conn, TABLE.name):
        return None
    rows = db.select(conn, TABLE.name, TABLE.column_names, "season_id = %s", (season_id,))
    if not rows:
        return None
    return dict(zip(TABLE.column_names, rows[0]))
