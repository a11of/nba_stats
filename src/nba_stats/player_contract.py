"""player_contract 表：球员薪资合同（ESPN 球队名单）。

数据源：``/teams/{id}/roster``，每名球员对象自带

* ``contracts``：**完整合同历史**，形如 ``[{salary, season:{year}}, ...]``，
  ``season.year=2027`` 表示 2026-27 赛季；
* ``contract``：当前赛季合同的细节（剩余年限、trade kicker、交易限制、
  option type、bird status、incoming/outgoing trade value 等）。

一次请求拿到一支球队全部球员的合同，30 次请求即可覆盖全联盟，无需逐球员抓取。

``season_id`` 用项目统一口径（``'2' + 赛季起始年``，如 22026 表示 2026-27），
``salary`` 单位为美元（ESPN 给整数）。``contract`` 的细节字段只在该球员**当前赛季**
那一行有值，历史赛季行只保留 ``salary``。

该表每次同步做**全量快照**（先清空再写入）：名单接口只返回现役球员，历史赛季的
合同随之刷新，不需要按赛季增量维护。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Sequence

from nba_stats import db, espn
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_year", "VARCHAR(10)"),
    col("espn_athlete_id", "VARCHAR(20)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("salary", "BIGINT"),
    col("is_current_season", "TINYINT"),
    col("years_remaining", "INT"),
    col("salary_remaining", "BIGINT"),
    col("bird_status", "INT"),
    col("option_type", "INT"),
    col("minimum_salary_exception", "TINYINT"),
    col("trade_restriction", "TINYINT"),
    col("trade_kicker_active", "TINYINT"),
    col("trade_kicker_percentage", "DOUBLE"),
    col("trade_kicker_value", "BIGINT"),
    col("trade_kicker_trade_value", "BIGINT"),
    col("incoming_trade_value", "BIGINT"),
    col("outgoing_trade_value", "BIGINT"),
    col("contract_active", "TINYINT"),
    col("source", "VARCHAR(20)"),
    col("fetched_at", "DATETIME"),
]
PRIMARY_KEYS = ["season_id", "espn_athlete_id"]
INDEXES = [
    ("idx_player_contract_player", ["player_id"]),
    ("idx_player_contract_team", ["team_id"]),
]

TABLE = db.Table("player_contract", COLUMNS, PRIMARY_KEYS, INDEXES)

SOURCE = "ESPN"


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def _flag(value: Any) -> int | None:
    if value is None:
        return None
    return 1 if value else 0


def build_rows(
    roster: dict[str, Any],
    team_id: Any,
    matcher: espn.PlayerMatcher,
    fetched_at: datetime,
) -> list[tuple]:
    team = roster.get("team") or {}
    abbreviation = espn.nba_abbreviation(team.get("abbreviation"))
    team_name = db.to_text(team.get("displayName"))
    current_year = int((roster.get("season") or {}).get("year") or 0)

    rows: list[tuple] = []
    for athlete in roster.get("athletes") or []:
        player_name = db.to_text(athlete.get("displayName"))
        espn_id = db.to_text(athlete.get("id"))
        if not espn_id:
            continue
        player_id = matcher.match(player_name)
        contract = athlete.get("contract") or {}
        kicker = contract.get("tradeKicker") or {}

        history = athlete.get("contracts") or []
        if not history and contract.get("salary") is not None:
            history = [{"salary": contract.get("salary"),
                        "season": contract.get("season") or {}}]

        for entry in history:
            season = entry.get("season") or {}
            year = db.to_int(season.get("year"))
            salary = db.to_int(entry.get("salary"))
            if not year or salary is None:
                continue
            is_current = 1 if year == current_year else 0
            rows.append(
                (
                    espn.season_id_from_espn(year),
                    espn.season_year_from_espn(year),
                    espn_id,
                    player_id,
                    player_name,
                    team_id,
                    abbreviation,
                    team_name,
                    salary,
                    is_current,
                    db.to_int(contract.get("yearsRemaining")) if is_current else None,
                    db.to_int(contract.get("salaryRemaining")) if is_current else None,
                    db.to_int(contract.get("birdStatus")) if is_current else None,
                    db.to_int(contract.get("optionType")) if is_current else None,
                    _flag(contract.get("minimumSalaryException")) if is_current else None,
                    _flag(contract.get("tradeRestriction")) if is_current else None,
                    _flag(kicker.get("active")) if is_current else None,
                    db.to_float(kicker.get("percentage")) if is_current else None,
                    db.to_int(kicker.get("value")) if is_current else None,
                    db.to_int(kicker.get("tradeValue")) if is_current else None,
                    db.to_int(contract.get("incomingTradeValue")) if is_current else None,
                    db.to_int(contract.get("outgoingTradeValue")) if is_current else None,
                    _flag(contract.get("active")) if is_current else None,
                    SOURCE,
                    fetched_at,
                )
            )
    return rows


def dedupe(rows: Sequence[tuple]) -> list[tuple]:
    """同一球员若同时出现在两支球队名单里（刚交易），保留最后写入的那条。"""
    keyed: dict[tuple[str, Any], tuple] = {}
    for row in rows:
        keyed[(row[0], row[2])] = row
    return list(keyed.values())


def sync(
    conn,
    *,
    team_ids: dict[Any, Any] | None = None,
    full_refresh: bool = True,
) -> int:
    """抓取 30 支球队的名单与合同历史并整体刷新 ``player_contract``。"""
    TABLE.ensure(conn)
    team_ids = team_ids if team_ids is not None else espn.team_id_map(conn)
    matcher = espn.PlayerMatcher.from_db(conn)
    fetched_at = datetime.now()

    rows: list[tuple] = []
    for position, (nba_team_id, espn_team_id) in enumerate(sorted(team_ids.items()), 1):
        payload = espn.roster(espn_team_id)
        counted = build_rows(payload, nba_team_id, matcher, fetched_at)
        rows.extend(counted)
        print(
            f"[player_contract] {payload.get('team', {}).get('abbreviation')} "
            f"{len(counted)} 条合同（{position}/{len(team_ids)}）"
        )

    if matcher.unmatched:
        print(f"[player_contract] 未匹配球员：{sorted(set(matcher.unmatched))}")
    rows = dedupe(rows)
    if full_refresh:
        written = TABLE.replace(conn, rows, "1 = 1", ())
    else:
        written = TABLE.write(conn, rows)
    print(f"[player_contract] 写入 {written} 条")
    return written
