"""team_roster 表：球队赛季名单（CommonTeamRoster.CommonTeamRoster）。"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import commonteamroster

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("team_id", "BIGINT UNSIGNED"),
    col("season_year", "VARCHAR(10)"),
    col("league_id", "VARCHAR(10)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player", "VARCHAR(100)"),
    col("nickname", "VARCHAR(60)"),
    col("player_slug", "VARCHAR(150)"),
    col("num", "VARCHAR(10)"),
    col("position", "VARCHAR(20)"),
    col("height", "VARCHAR(10)"),
    col("weight", "SMALLINT UNSIGNED"),
    col("birth_date", "DATE"),
    col("age", "SMALLINT"),
    col("exp", "VARCHAR(10)"),
    col("school", "VARCHAR(100)"),
    col("how_acquired", "VARCHAR(120)"),
    col("supplemental_status", "TINYINT"),
]
PRIMARY_KEYS = ["team_id", "season_year", "player_id"]
INDEXES = [("idx_team_roster_player_id", ["player_id"])]

TABLE = db.Table("team_roster", COLUMNS, PRIMARY_KEYS, INDEXES)
DATASET = "CommonTeamRoster"


def season_label(value: Any) -> str | None:
    """API 返回 '2026'，统一为 '2026-27'。"""
    text = db.to_text(value)
    if not text:
        return None
    if len(text) == 4 and text.isdigit():
        return f"{text}-{str(int(text) + 1)[-2:]}"
    return text


def build_rows(
    headers: Sequence[str], data: Sequence[Sequence[Any]], team_id: int
) -> list[tuple]:
    index = {name: position for position, name in enumerate(headers)}
    rows = []
    for raw in data:
        record = {name: raw[position] for name, position in index.items()}
        rows.append((
            db.to_int(record.get("TeamID")) or team_id,
            season_label(record.get("SEASON")),
            db.to_text(record.get("LeagueID")),
            db.to_int(record.get("PLAYER_ID")),
            db.to_text(record.get("PLAYER")),
            db.to_text(record.get("NICKNAME")),
            db.to_text(record.get("PLAYER_SLUG")),
            db.to_text(record.get("NUM")),
            db.to_text(record.get("POSITION")),
            db.to_text(record.get("HEIGHT")),
            db.to_int(record.get("WEIGHT")),
            db.to_date(record.get("BIRTH_DATE")),
            db.to_int(record.get("AGE")),
            db.to_text(record.get("EXP")),
            db.to_text(record.get("SCHOOL")),
            db.to_text(record.get("HOW_ACQUIRED")),
            db.to_int(record.get("SUPPLEMENTAL_STATUS")),
        ))
    return rows


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(
    conn,
    team_id: int,
    season: str,
    payload: dict[str, list] | None = None,
) -> int:
    """``payload`` 可由调用方复用 CommonTeamRoster 的返回值，避免重复请求。"""
    if payload is None:
        headers, data = api.fetch_dataset(
            lambda: commonteamroster.CommonTeamRoster(
                team_id=team_id,
                season=season,
                league_id_nullable=config.LEAGUE_ID,
                timeout=config.REQUEST_TIMEOUT,
            ),
            "common_team_roster",
            label=f"CommonTeamRoster({team_id},{season})",
        )
    else:
        headers, data = payload["headers"], payload["data"]
    rows = [row for row in build_rows(headers, data, team_id) if row[3] is not None]
    return TABLE.write(conn, rows)
