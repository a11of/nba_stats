"""player_awards 表：球员荣誉（PlayerAwards）。

只有逐球员接口，没有批量版；``sync`` 支持按人数上限与断点续拉。
表以自增 ``award_id`` 为主键、无自然唯一键，故按球员整体替换。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import playerawards

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("player_id", "BIGINT UNSIGNED"),
    col("first_name", "VARCHAR(100)"),
    col("last_name", "VARCHAR(100)"),
    col("team", "VARCHAR(100)"),
    col("description", "VARCHAR(150)"),
    col("all_nba_team_number", "VARCHAR(10)"),
    col("season", "VARCHAR(10)"),
    col("month", "VARCHAR(20)"),
    col("week", "DATETIME"),
    col("conference", "VARCHAR(20)"),
    col("type", "VARCHAR(20)"),
    col("subtype1", "VARCHAR(50)"),
    col("subtype2", "VARCHAR(50)"),
    col("subtype3", "VARCHAR(50)"),
]
PRIMARY_KEYS = ["player_id"]
INDEXES = [
    ("idx_player_id", ["player_id"]),
    ("idx_player_awards_description", ["description"]),
    ("idx_player_awards_season", ["season"]),
]

TABLE = db.Table("player_awards", COLUMNS, PRIMARY_KEYS, INDEXES)

MAP = [
    ("PERSON_ID", "player_id"),
    ("FIRST_NAME", "first_name"),
    ("LAST_NAME", "last_name"),
    ("TEAM", "team"),
    ("DESCRIPTION", "description"),
    ("ALL_NBA_TEAM_NUMBER", "all_nba_team_number"),
    ("SEASON", "season"),
    ("MONTH", "month"),
    ("WEEK", "week"),
    ("CONFERENCE", "conference"),
    ("TYPE", "type"),
    ("SUBTYPE1", "subtype1"),
    ("SUBTYPE2", "subtype2"),
    ("SUBTYPE3", "subtype3"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync_one(conn, player_id: int) -> int:
    headers, data = api.fetch_dataset(
        lambda: playerawards.PlayerAwards(
            player_id=player_id, timeout=config.REQUEST_TIMEOUT
        ),
        "player_awards",
        label=f"PlayerAwards({player_id})",
    )
    rows = db.build_rows(headers, data, COLUMNS, MAP)
    if not rows:
        # 接口异常返回空时不删除既有荣誉，避免误清数据
        return 0
    return TABLE.replace(conn, rows, "player_id = %s", (player_id,))


def sync(
    conn,
    player_ids: Sequence[int],
    *,
    limit: int | None = None,
    start: int = 0,
) -> int:
    ids = list(player_ids)[start:]
    if limit is not None:
        ids = ids[:limit]
    total = 0
    for position, player_id in enumerate(ids, start=1):
        total += sync_one(conn, player_id)
        if position % 50 == 0:
            conn.commit()
            print(f"[player_awards] {position}/{len(ids)}")
    return total
