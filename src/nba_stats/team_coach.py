"""team_coach 表：球队赛季教练组（CommonTeamRoster.Coaches）。"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import commonteamroster

from nba_stats import api, config, db
from nba_stats.db import col
from nba_stats.team_roster import season_label

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("season_year", "VARCHAR(10)"),
    col("coach_id", "BIGINT UNSIGNED"),
    col("first_name", "VARCHAR(60)"),
    col("last_name", "VARCHAR(60)"),
    col("coach_name", "VARCHAR(120)"),
    col("is_assistant", "TINYINT"),
    col("coach_type", "VARCHAR(64)"),
    col("sort_sequence", "INT"),
    col("sub_sort_sequence", "INT"),
]
PRIMARY_KEYS = ["team_id", "season_year", "coach_id"]
INDEXES = [("idx_team_coach_coach_id", ["coach_id"])]

TABLE = db.Table("team_coach", COLUMNS, PRIMARY_KEYS, INDEXES)
DATASET = "Coaches"


def build_rows(
    headers: Sequence[str], data: Sequence[Sequence[Any]], team_id: int
) -> list[tuple]:
    index = {name: position for position, name in enumerate(headers)}
    rows = []
    for raw in data:
        record = {name: raw[position] for name, position in index.items()}
        rows.append((
            db.to_int(record.get("TEAM_ID")) or team_id,
            season_label(record.get("SEASON")),
            db.to_int(record.get("COACH_ID")),
            db.to_text(record.get("FIRST_NAME")),
            db.to_text(record.get("LAST_NAME")),
            db.to_text(record.get("COACH_NAME")),
            db.to_int(record.get("IS_ASSISTANT")),
            db.to_text(record.get("COACH_TYPE")),
            db.to_int(record.get("SORT_SEQUENCE")),
            db.to_int(record.get("SUB_SORT_SEQUENCE")),
        ))
    return rows


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(conn, team_id: int, season: str, payload: dict[str, list] | None = None) -> int:
    """``payload`` 可由调用方复用 CommonTeamRoster 的返回值，避免重复请求。"""
    if payload is None:
        endpoint = api.fetch(
            lambda: commonteamroster.CommonTeamRoster(
                team_id=team_id,
                season=season,
                league_id_nullable=config.LEAGUE_ID,
                timeout=config.REQUEST_TIMEOUT,
            ),
            label=f"CommonTeamRoster({team_id},{season})",
        )
        payload = api.dataset(endpoint, "coaches")
    rows = [row for row in build_rows(payload["headers"], payload["data"], team_id)
            if row[2] is not None]
    return TABLE.write(conn, rows)
