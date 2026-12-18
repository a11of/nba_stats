"""player 表：球员档案。

在线数据源：
* ``PlayerIndex``：批量拉取（含球队、位置、身高体重、选秀、生涯年限）；
* ``CommonPlayerInfo``：单个球员的补充档案（生日、学校等）。
离线数据源：SQLite ``common_player_info``。
"""

from __future__ import annotations

from nba_api.stats.endpoints import commonplayerinfo, playerindex

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("person_id", "BIGINT UNSIGNED"),          # 主键，BIGINT 内含 INT
    col("player_last_name", "VARCHAR(100)"),
    col("player_first_name", "VARCHAR(100)"),
    col("player_slug", "VARCHAR(150)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("jersey_number", "VARCHAR(10)"),
    col("position", "VARCHAR(36)"),
    col("height", "VARCHAR(10)"),
    col("weight", "SMALLINT UNSIGNED"),
    col("college", "VARCHAR(100)"),
    col("country", "VARCHAR(50)"),
    col("draft_year", "SMALLINT UNSIGNED"),
    col("draft_round", "TINYINT UNSIGNED"),
    col("draft_number", "SMALLINT UNSIGNED"),
    col("from_year", "SMALLINT UNSIGNED"),
    col("to_year", "SMALLINT UNSIGNED"),
    col("stats_timeframe", "VARCHAR(20)"),
    col("supplemental_status", "TINYINT"),
    col("birthdate", "DATE"),
]
PRIMARY_KEYS = ["person_id"]
INDEXES = [("idx_player_team_id", ["team_id"])]

TABLE = db.Table("player", COLUMNS, PRIMARY_KEYS, INDEXES)

# PlayerIndex -> player
INDEX_MAP = [
    ("PERSON_ID", "person_id"),
    ("PLAYER_LAST_NAME", "player_last_name"),
    ("PLAYER_FIRST_NAME", "player_first_name"),
    ("PLAYER_SLUG", "player_slug"),
    ("TEAM_ID", "team_id"),
    ("JERSEY_NUMBER", "jersey_number"),
    ("POSITION", "position"),
    ("HEIGHT", "height"),
    ("WEIGHT", "weight"),
    ("COLLEGE", "college"),
    ("COUNTRY", "country"),
    ("DRAFT_YEAR", "draft_year"),
    ("DRAFT_ROUND", "draft_round"),
    ("DRAFT_NUMBER", "draft_number"),
    ("FROM_YEAR", "from_year"),
    ("TO_YEAR", "to_year"),
    ("STATS_TIMEFRAME", "stats_timeframe"),
    (None, "supplemental_status"),
    (None, "birthdate"),
]

# CommonPlayerInfo -> player（仅覆盖档案列，不写 stats_timeframe）
INFO_MAP = [
    ("PERSON_ID", "person_id"),
    ("LAST_NAME", "player_last_name"),
    ("FIRST_NAME", "player_first_name"),
    ("PLAYER_SLUG", "player_slug"),
    ("TEAM_ID", "team_id"),
    ("JERSEY", "jersey_number"),
    ("POSITION", "position"),
    ("HEIGHT", "height"),
    ("WEIGHT", "weight"),
    ("SCHOOL", "college"),
    ("COUNTRY", "country"),
    ("DRAFT_YEAR", "draft_year"),
    ("DRAFT_ROUND", "draft_round"),
    ("DRAFT_NUMBER", "draft_number"),
    ("FROM_YEAR", "from_year"),
    ("TO_YEAR", "to_year"),
    (None, "stats_timeframe"),
    (None, "supplemental_status"),
    ("BIRTHDATE", "birthdate"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def sync(
    conn,
    *,
    active: bool | None = True,
    historical: bool | None = None,
    season: str | None = None,
) -> int:
    """用 PlayerIndex 批量刷新球员档案。

    ``active=True`` 只拉现役；``active=None`` 表示不限制。
    """
    kwargs = {}
    if active is True:
        kwargs["active_nullable"] = "1"
    if historical is not None:
        kwargs["historical_nullable"] = "1" if historical else "0"
    if season:
        kwargs["season"] = season

    headers, data = api.fetch_dataset(
        lambda: playerindex.PlayerIndex(**kwargs, timeout=config.REQUEST_TIMEOUT),
        "player_index",
        label="PlayerIndex",
    )
    rows = db.build_rows(headers, data, COLUMNS, INDEX_MAP)
    if historical:
        # 历史球员可能属于已解散球队，其 team_id 不在 team_background，
        # 直接写入会触发外键错误，置空处理。
        known = {row[0] for row in db.select(conn, "team_background", ["team_id"])}
        rows = [
            row[:4] + (row[4] if row[4] in known else None,) + row[5:]
            for row in rows
        ]
    return TABLE.write(conn, rows)


def sync_details(conn, player_ids, *, limit: int | None = None) -> int:
    """逐球员调用 CommonPlayerInfo 补全生日等档案列（请求量大，慎用）。"""
    ids = list(player_ids)
    if limit is not None:
        ids = ids[:limit]
    total = 0
    for position, player_id in enumerate(ids, start=1):
        headers, data = api.fetch_dataset(
            lambda pid=player_id: commonplayerinfo.CommonPlayerInfo(
                player_id=pid, timeout=config.REQUEST_TIMEOUT
            ),
            "common_player_info",
            label=f"CommonPlayerInfo({player_id})",
        )
        rows = db.build_rows(headers, data, COLUMNS, INFO_MAP)
        total += TABLE.write(conn, rows)
        if position % 100 == 0:
            conn.commit()
            print(f"[player] 已补全 {position}/{len(ids)}")
    return total


def sync_one(conn, player_id: int) -> int:
    return sync_details(conn, [player_id])


# ---------------------------------------------------------------------------
# SQLite -> MySQL
# ---------------------------------------------------------------------------


def _position(value):
    """'Forward-Center' 之类的组合位置取主位置（首段）。"""
    text = db.to_text(value)
    if not text:
        return None
    return (text.split("-")[0].strip() or None)[:36]


SQLITE_MAP = [
    ("person_id", "person_id", db.to_int),
    ("last_name", "player_last_name", db.to_text),
    ("first_name", "player_first_name", db.to_text),
    ("player_slug", "player_slug", db.to_text),
    ("team_id", "team_id", db.to_int),
    ("jersey", "jersey_number", db.to_text),
    ("position", "position", _position),
    ("height", "height", db.to_text),
    ("weight", "weight", db.to_int),
    ("school", "college", db.to_text),
    ("country", "country", db.to_text),
    ("draft_year", "draft_year", db.to_int),
    ("draft_round", "draft_round", db.to_int),
    ("draft_number", "draft_number", db.to_int),
    ("from_year", "from_year", db.to_int),
    ("to_year", "to_year", db.to_int),
    ("birthdate", "birthdate", db.to_date),
]


def import_from_sqlite(sqlite_conn, conn) -> int:
    source_columns = [src for src, _, _ in SQLITE_MAP]
    with sqlite_conn.cursor() as cursor:
        cursor.execute(
            "SELECT " + ", ".join(f'"{c}"' for c in source_columns)
            + " FROM common_player_info"
        )
        fetched = cursor.fetchall()

    rows = []
    for record in fetched:
        row = tuple(convert(record[src]) for src, _, convert in SQLITE_MAP)
        if row[0] is None:
            continue
        rows.append(row)
    return TABLE.write(conn, rows)
