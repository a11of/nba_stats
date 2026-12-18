"""team_transaction 表：球队交易 / 签约流水（ESPN transactions）。

数据源：``/transactions``，ESPN 只保留**当前自然年**（``requestedYear`` 不随参数变化），
本赛季约 450 条，每条含日期、球队、自然语言描述。

ESPN 不提供结构化的人员明细（只说「Acquired G Ryan Nembhard from Dallas … in a
three-team trade」），因此本表**原文存档**，另加一个按关键词推导的
``transaction_type``，便于按类型筛选：

===============  ==========================================================
Trade            含 trade / traded / acquired … from
Signing          含 sign / signed / agrees / agreed
Waiver           含 waived / released / claimed off waivers
Draft            含 draft / drafted / pick
Coach            含 coach / head coach / fired / hired（管理岗同理）
Suspension       含 suspend
Injury           含 injur / surgery / out for
Retirement       含 retired / retirement
Other            其余
===============  ==========================================================

``transaction_id`` 由「日期 + 球队 + 描述」做 MD5 生成，同一条流水重复抓取不会重号。

同一个描述还会被拆成**球员级流水**写入 ``player_transaction``：按动词判断球员是加入
（Acquired / Signed / Re-signed / Claimed …）还是离开（Waived / Traded / sent …），
``from_team_id`` / ``to_team_id`` 从「from <队>」「sent … to <队>」里提取。每次同步后
再用最新一条球队变动回写 ``player.team_id``——NBA 的 ``PlayerIndex`` 对刚完成的交易有
延迟（例：Jalen Green 已被交易到 NOP，``PlayerIndex`` 仍写 PHX）。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any

from nba_stats import db, espn
from nba_stats.db import col

COLUMNS = [
    col("transaction_id", "VARCHAR(32)"),
    col("season_id", "VARCHAR(10)"),
    col("season_year", "VARCHAR(10)"),
    col("calendar_year", "INT"),
    col("txn_at", "DATETIME"),
    col("txn_date", "DATE"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("transaction_type", "VARCHAR(20)"),
    col("description", "TEXT"),
    col("source", "VARCHAR(20)"),
    col("fetched_at", "DATETIME"),
]
PRIMARY_KEYS = ["transaction_id"]
INDEXES = [
    ("idx_team_transaction_date", ["txn_date"]),
    ("idx_team_transaction_team", ["team_id"]),
    ("idx_team_transaction_type", ["transaction_type"]),
]

TABLE = db.Table("team_transaction", COLUMNS, PRIMARY_KEYS, INDEXES)

# 球员级流水：把「Acquired G Jalen Green from ...」这类原文拆到人
PLAYER_COLUMNS = [
    col("transaction_id", "VARCHAR(32)"),
    col("person_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("event_type", "VARCHAR(20)"),
    col("direction", "VARCHAR(10)"),
    col("event_seq", "INT"),
    col("txn_date", "DATE"),
    col("season_id", "VARCHAR(10)"),
    col("season_year", "VARCHAR(10)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("from_team_id", "BIGINT UNSIGNED"),
    col("to_team_id", "BIGINT UNSIGNED"),
    col("transaction_type", "VARCHAR(20)"),
    col("description", "TEXT"),
    col("source", "VARCHAR(20)"),
    col("fetched_at", "DATETIME"),
]
PLAYER_PRIMARY_KEYS = ["transaction_id", "person_id", "event_type"]
PLAYER_INDEXES = [
    ("idx_player_transaction_person", ["person_id"]),
    ("idx_player_transaction_date", ["txn_date"]),
    ("idx_player_transaction_team", ["team_id"]),
]

PLAYER_TABLE = db.Table(
    "player_transaction", PLAYER_COLUMNS, PLAYER_PRIMARY_KEYS, PLAYER_INDEXES
)

SOURCE = "ESPN"

# 顺序即优先级：一条流水可能同时命中多个关键词（如「Waived A … Acquired B … trade」）
_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Trade", ("traded", "trade", "acquired", "acquire")),
    ("Waiver", ("waived", "released", "off waivers")),
    ("Signing", ("signed", "signs", "agreed", "agree to", "re-signed", "extension")),
    ("Draft", ("drafted", "draft pick", "draft consideration")),
    ("Suspension", ("suspend",)),
    ("Injury", ("injury", "injured", "surgery", "out for")),
    ("Retirement", ("retired", "retirement")),
    ("Coach", ("head coach", "coach", "fired", "hired", "general manager", "assistant")),
)


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)
    PLAYER_TABLE.ensure(conn)


def classify(description: Any) -> str:
    text = str(description or "").lower()
    for label, keywords in _KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return label
    return "Other"


def _transaction_id(txn_at: Any, team_id: Any, description: Any) -> str:
    raw = f"{txn_at}|{team_id}|{description}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 球员级流水：从自然语言描述里解析「谁去了哪支球队」
# ---------------------------------------------------------------------------

# ESPN 的流水以动词开头；括号内是 event_type / 球员相对该球队的 direction
_ROSTER_VERBS: dict[str, tuple[str, str]] = {
    "waived": ("waived", "out"),
    "released": ("released", "out"),
    "placed": ("waived", "out"),          # Placed G X on waivers
    "traded": ("traded", "out"),
    "sent": ("sent", "out"),
    "acquired": ("acquired", "in"),
    "signed": ("signed", "in"),
    "re-signed": ("re-signed", "in"),
    "resigned": ("resigned", "in"),
    "claimed": ("claimed", "in"),         # Claimed G X off waivers
    "converted": ("converted", "in"),     # 合同转正，球队不变
    "guaranteed": ("guaranteed", "in"),
    "exercised": ("exercised", "in"),
    "assigned": ("assigned", "in"),       # 下放 G-League，球队不变
}
_WAIVER_EVENTS = {"waived", "released"}

# 教练 / 管理岗流水也可能出现球员姓名（Doug Christie、Billy Donovan 等），整句跳过
_SKIP_TOKENS = {"coach", "executive", "president", "governor", "resignation", "manager"}

# 只在「下一个动词」处断句：M.J. / R.J. / Jr. 之类的缩写不会被误切
_SENTENCE_SPLIT = re.compile(
    r"(?<=\.)\s+(?=(?:Waived|Signed|Re-signed|Resigned|Acquired|Traded|Claimed|"
    r"Released|Placed|Converted|Guaranteed|Exercised|Assigned)\b)",
    re.IGNORECASE,
)


def _sentences(description: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(description) if part.strip()]


def _verb(tokens: list[str]) -> tuple[str, str] | None:
    if not tokens:
        return None
    if tokens[0] == "re" and len(tokens) > 1 and tokens[1] == "signed":
        return _ROSTER_VERBS["re-signed"]
    return _ROSTER_VERBS.get(tokens[0])


def _team_name_index(conn) -> dict[tuple[str, ...], Any]:
    """球队名 -> team_id：优先全名/队名，城市名只有在唯一时才用。"""
    rows = db.select(conn, "team_background", ["team_id", "city", "nickname"])
    index: dict[tuple[str, ...], Any] = {}
    cities: dict[tuple[str, ...], list[Any]] = {}
    for team_id, city, nickname in rows:
        nickname_tokens = tuple(espn.tokens(nickname))
        city_tokens = tuple(espn.tokens(city))
        if nickname_tokens:
            index[nickname_tokens] = team_id
            if city_tokens:
                index[city_tokens + nickname_tokens] = team_id
        if city_tokens:
            cities.setdefault(city_tokens, []).append(team_id)
    for city_tokens, team_ids in cities.items():
        if len(team_ids) == 1:
            index.setdefault(city_tokens, team_ids[0])
    return index


def _team_mentions(
    tokens: list[str], index: dict[tuple[str, ...], Any]
) -> list[tuple[int, int, Any]]:
    if not index:
        return []
    longest = max(len(key) for key in index)
    mentions: list[tuple[int, int, Any]] = []
    position = 0
    while position < len(tokens):
        for size in range(min(longest, len(tokens) - position), 0, -1):
            team_id = index.get(tuple(tokens[position:position + size]))
            if team_id is None:
                continue
            mentions.append((position, position + size, team_id))
            position += size
            break
        else:
            position += 1
    return mentions


def _first_team_after(mentions: list[tuple[int, int, Any]], position: int) -> Any:
    for start, _end, team_id in mentions:
        if start > position:
            return team_id
    return None


def _source_before(
    tokens: list[str], mentions: list[tuple[int, int, Any]], position: int
) -> Any:
    """``... from <team> ... <player>``：球员被送走时，对方球队就是去向。"""
    for marker in range(position - 1, -1, -1):
        if tokens[marker] != "from":
            continue
        for start, _end, team_id in mentions:
            if marker < start < position:
                return team_id
        return None
    return None


def _destination_after(
    tokens: list[str], mentions: list[tuple[int, int, Any]], position: int
) -> Any:
    """``sent G X to <team>`` / ``Traded G X to <team>`` 里的去向球队。"""
    for marker in range(position, len(tokens)):
        if tokens[marker] != "to":
            continue
        team_id = _first_team_after(mentions, marker)
        if team_id is not None:
            return team_id
    return _source_before(tokens, mentions, position)


def _inline_source(
    tokens: list[str],
    mentions: list[tuple[int, int, Any]],
    position: int,
    limit: int,
) -> Any:
    """``Acquired F Julius Randle from Minnesota``：姓名之后、下一个专名之前的 from 球队。"""
    for marker in range(position, min(limit, len(tokens))):
        if tokens[marker] == "from":
            return _first_team_after(mentions, marker)
    return None


def _sentence_events(
    tokens: list[str],
    matcher: espn.PlayerMatcher,
    mentions: list[tuple[int, int, Any]],
    team_id: Any,
    *,
    min_to_year: int | None = None,
) -> list[tuple[Any, str, str, str, Any, Any]]:
    """解析一句流水，返回 ``(person_id, 姓名, event_type, direction, from, to)``。"""
    verb = _verb(tokens)
    if verb is None or _SKIP_TOKENS.intersection(tokens):
        return []
    event_type, direction = verb

    # Acquired 句子里，for / sent / exchange 之后的球员是「被送走」的一方
    out_start = None
    if tokens[0] == "acquired":
        out_start = next(
            (
                index
                for index, token in enumerate(tokens)
                if token in ("for", "sent", "exchange")
            ),
            None,
        )

    events = []
    matches = matcher.scan(" ".join(tokens), min_to_year=min_to_year)
    for position, (start, end, person_id, player_name) in enumerate(matches):
        next_start = (
            matches[position + 1][0] if position + 1 < len(matches) else len(tokens)
        )
        name_direction = direction
        if out_start is not None and start >= out_start:
            name_direction = "out"

        if name_direction == "in":
            limit = min(next_start, out_start if out_start is not None else len(tokens))
            events.append(
                (
                    person_id,
                    player_name,
                    event_type,
                    "in",
                    _inline_source(tokens, mentions, end, limit),
                    team_id,
                )
            )
        else:
            event_type_out = event_type
            if event_type not in _WAIVER_EVENTS and tokens[0] == "acquired":
                event_type_out = "traded"
            to_team = (
                None
                if event_type_out in _WAIVER_EVENTS
                else _destination_after(tokens, mentions, end)
            )
            events.append(
                (person_id, player_name, event_type_out, "out", team_id, to_team)
            )
    return events


def _team_ids_by_espn(team_ids: dict[Any, Any]) -> dict[str, Any]:
    return {str(espn_id): nba_id for nba_id, espn_id in team_ids.items()}


def build_player_rows(
    payload: dict[str, Any],
    team_ids: dict[Any, Any],
    matcher: espn.PlayerMatcher,
    team_name_index: dict[tuple[str, ...], Any],
    fetched_at: datetime | None = None,
) -> list[tuple]:
    fetched_at = fetched_at or datetime.now()
    season = payload.get("season") or {}
    season_year_espn = db.to_int(season.get("year"))
    season_id = espn.season_id_from_espn(season_year_espn) if season_year_espn else None
    season_year = espn.season_year_from_espn(season_year_espn) if season_year_espn else None
    espn_to_nba = _team_ids_by_espn(team_ids)
    min_to_year = season_year_espn - 1 if season_year_espn else None

    rows: list[tuple] = []
    sequence = 0
    for entry in payload.get("transactions") or []:
        description = db.to_text(entry.get("description"))
        if not description:
            continue
        team = entry.get("team") or {}
        espn_team_id = db.to_text(team.get("id"))
        team_id = espn_to_nba.get(espn_team_id)
        txn_at = db.to_datetime(entry.get("date"))
        transaction_id = _transaction_id(txn_at, team_id or espn_team_id, description)
        transaction_type = classify(description)

        for sentence in _sentences(description):
            sentence_tokens = espn.tokens(sentence)
            mentions = _team_mentions(sentence_tokens, team_name_index)
            for person_id, player_name, event_type, direction, from_team, to_team in (
                _sentence_events(
                    sentence_tokens, matcher, mentions, team_id,
                    min_to_year=min_to_year,
                )
            ):
                sequence += 1
                rows.append(
                    (
                        transaction_id,
                        person_id,
                        player_name,
                        event_type,
                        direction,
                        sequence,
                        txn_at.date() if txn_at else None,
                        season_id,
                        season_year,
                        team_id,
                        from_team,
                        to_team,
                        transaction_type,
                        description,
                        SOURCE,
                        fetched_at,
                    )
                )
    return rows


def apply_team_updates(conn) -> int:
    """按球员流水回写 ``player.team_id``：最近的球队变动生效。

    同一天可能既有「被交易」又有「被认领」两条（如 Jalen Green：PHX 送出、NOP 收获），
    ``to_team_id`` 已知时直接采用。裁掉（waived/released）只有在球员当前确实属于该队时
    才写 0（与 ``PlayerIndex`` 对自由球员的取值一致）——否则说明流水与档案不一致
    （通常是之后又签约了别的队），保持原值更安全。
    """
    PLAYER_TABLE.ensure(conn)
    rows = db.select(
        conn,
        PLAYER_TABLE.name,
        ["person_id", "event_type", "from_team_id", "to_team_id", "txn_date", "event_seq"],
        "person_id IS NOT NULL AND txn_date IS NOT NULL",
    )
    if not rows:
        return 0

    by_person: dict[Any, list[tuple]] = {}
    for row in rows:
        by_person.setdefault(row[0], []).append(row)

    current: dict[Any, Any] = {}
    for chunk in db.chunks(list(by_person), 500):
        placeholders = ", ".join(["%s"] * len(chunk))
        for person_id, team_id in db.select(
            conn, "player", ["person_id", "team_id"],
            f"person_id IN ({placeholders})", chunk,
        ):
            current[person_id] = team_id

    updates: dict[Any, Any] = {}
    for person_id, events in by_person.items():
        events.sort(key=lambda item: (item[4], item[5]))
        state = None
        blocked = False
        position = 0
        while position < len(events):
            day = events[position][4]
            group = []
            while position < len(events) and events[position][4] == day:
                group.append(events[position])
                position += 1
            waivers = [event for event in group if event[1] in _WAIVER_EVENTS]
            transfers = [event for event in group if event[3] is not None]
            if waivers:
                waived_from = {event[2] for event in waivers if event[2] is not None}
                moved = [event for event in transfers if event[3] not in waived_from]
                if moved:
                    state = moved[-1][3]
                    blocked = False
                    continue
                current_team = current.get(person_id)
                if current_team in waived_from or (
                    current_team in (0, None)
                    and (state is None or state in waived_from)
                ):
                    state = 0
                    blocked = False
                else:
                    # 流水与档案对不上（通常是之后又签了别的队），不要清空球队
                    blocked = True
            elif transfers:
                state = transfers[-1][3]
                blocked = False
        if state is not None and not blocked:
            updates[person_id] = state

    if not updates:
        return 0

    changes = [
        (team_id, person_id)
        for person_id, team_id in updates.items()
        if current.get(person_id) != team_id
    ]
    if changes:
        with conn.cursor() as cursor:
            cursor.executemany(
                "UPDATE player SET team_id = %s WHERE person_id = %s", changes
            )
    return len(changes)


def build_rows(
    payload: dict[str, Any],
    team_ids: dict[Any, Any],
    fetched_at: datetime | None = None,
) -> list[tuple]:
    season = payload.get("season") or {}
    season_year_espn = db.to_int(season.get("year"))
    calendar_year = db.to_int((payload.get("requestedYear") or {}).get("year"))
    fetched_at = fetched_at or datetime.now()

    abbreviation_to_nba = _team_ids_by_espn(team_ids)

    rows: list[tuple] = []
    for entry in payload.get("transactions") or []:
        team = entry.get("team") or {}
        espn_team_id = db.to_text(team.get("id"))
        team_id = abbreviation_to_nba.get(espn_team_id)
        description = db.to_text(entry.get("description"))
        if not description:
            continue
        txn_at = db.to_datetime(entry.get("date"))
        rows.append(
            (
                _transaction_id(txn_at, team_id or espn_team_id, description),
                espn.season_id_from_espn(season_year_espn) if season_year_espn else None,
                espn.season_year_from_espn(season_year_espn) if season_year_espn else None,
                calendar_year,
                txn_at,
                txn_at.date() if txn_at else None,
                team_id,
                espn.nba_abbreviation(team.get("abbreviation")),
                db.to_text(team.get("displayName")),
                classify(description),
                description,
                SOURCE,
                fetched_at,
            )
        )
    return rows


def sync(conn, *, limit: int = 500) -> dict[str, int]:
    """抓取当前自然年的全部交易流水（ESPN 不支持按年回溯）。

    同时把描述拆成球员级流水（``player_transaction``），并按最新一条变动回写
    ``player.team_id``——NBA 的 ``PlayerIndex`` 对刚完成的交易有延迟。
    """
    ensure_schema(conn)
    payload = espn.transactions(limit=limit)
    team_ids = espn.team_id_map(conn)
    fetched_at = datetime.now()

    rows = build_rows(payload, team_ids, fetched_at=fetched_at)
    written = TABLE.write(conn, rows)

    matcher = espn.PlayerMatcher.from_db(conn)
    player_rows = build_player_rows(
        payload, team_ids, matcher, _team_name_index(conn), fetched_at=fetched_at
    )
    player_written = PLAYER_TABLE.write(conn, player_rows)
    updated = apply_team_updates(conn)

    counts: dict[str, int] = {}
    for row in rows:
        counts[row[9]] = counts.get(row[9], 0) + 1
    print(
        f"[team_transaction] {payload.get('requestedYear', {}).get('displayName')} "
        f"{written} 条，类型分布 {counts}"
    )
    print(
        f"[player_transaction] {player_written} 条，"
        f"回写 player.team_id {updated} 人"
    )
    return {
        "team_transaction": written,
        "player_transaction": player_written,
        "player": updated,
    }
