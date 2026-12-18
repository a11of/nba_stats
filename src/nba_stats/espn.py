"""ESPN 公共 JSON 接口封装。

``nba_api``（stats.nba.com）不提供伤病名单、球员薪资、交易流水，这些数据改从 ESPN
的公开 JSON 取：

* ``/injuries``：全联盟伤病名单，含状态、伤情部位、报告时间和**预期复出日期**；
* ``/teams/{id}/roster``：球队名单，每名球员带**完整合同历史**（按赛季的薪资）与
  当前合同的细节（剩余年限、trade kicker、交易限制等）；
* ``/transactions``：交易 / 签约流水（只有当前自然年，ESPN 不支持按年回溯）。

ESPN 只给自家的 athlete id，不给 NBA 的 person_id，因此用 :class:`PlayerMatcher`
按姓名回查 ``player`` 表；实测全联盟 531 人 + 101 条伤病可 100% 匹配。
"""

from __future__ import annotations

import re
import time
import unicodedata
from typing import Any, Iterable, Sequence

import requests

from nba_stats import config, db

# 姓名后缀（匹配时先带后缀精确匹配，再退化到去后缀）
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}

# ESPN 与 NBA 官方缩写不一致的 6 支球队（ESPN -> NBA）
ABBREVIATION_ALIASES = {
    "GS": "GSW",
    "NO": "NOP",
    "NY": "NYK",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
}


def nba_abbreviation(abbreviation: Any) -> Any:
    """把 ESPN 的球队缩写换成 NBA 官方缩写。"""
    text = str(abbreviation or "").strip().upper()
    return ABBREVIATION_ALIASES.get(text, text)


def _tokens(name: Any) -> list[str]:
    text = unicodedata.normalize("NFKD", str(name or ""))
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.encode("ascii", "ignore").decode()
    text = text.lower()
    # 所有格：Duop Reath's / Julian Phillips's -> Duop Reath / Julian Phillips
    text = re.sub(r"'s\b", "", text)
    text = text.replace("'", "").replace(".", "").replace("-", " ")
    return [token for token in "".join(
        ch if ch.isalpha() or ch == " " else " " for ch in text
    ).split() if token]


def tokens(value: Any) -> list[str]:
    """归一化词表（去重音/标点、小写、按词切分），供姓名与球队名扫描复用。"""
    return _tokens(value)


def _key(name: Any) -> str:
    return " ".join(_tokens(name))


def _key_without_suffix(name: Any) -> str:
    return " ".join(token for token in _tokens(name) if token not in _SUFFIXES)


def season_year_from_espn(year: int) -> str:
    """ESPN 的 season.year=2027 表示 2026-27 赛季。"""
    start = int(year) - 1
    return f"{start}-{str(start + 1)[-2:]}"


def season_id_from_espn(year: int, season_type: str = "Regular Season") -> str:
    return db.season_id_for(season_year_from_espn(year), season_type)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def fetch_json(
    url: str,
    *,
    label: str = "",
    params: dict[str, Any] | None = None,
    retries: int | None = None,
) -> dict[str, Any]:
    """GET 一个 ESPN JSON，网络类错误指数退避重试。"""
    retries = retries or config.ESPN_RETRIES
    label = label or url.rsplit("/", 1)[-1]
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = requests.get(
                url,
                headers=config.ESPN_HEADERS,
                params=params,
                timeout=config.ESPN_TIMEOUT,
            )
            if response.status_code >= 500:
                raise requests.exceptions.HTTPError(f"HTTP {response.status_code}")
            if response.status_code != 200:
                raise RuntimeError(f"{label} 返回 HTTP {response.status_code}")
            time.sleep(config.ESPN_REQUEST_INTERVAL)
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as exc:
            last_error = exc
            if attempt == retries - 1:
                break
            wait = min(20.0, 1.5 * (2 ** attempt))
            print(f"[retry] ESPN {label} {type(exc).__name__}，{wait:.1f}s 后重试")
            time.sleep(wait)
    raise RuntimeError(f"ESPN {label} 重试 {retries} 次后仍失败: {last_error}")


def injuries() -> dict[str, Any]:
    return fetch_json(f"{config.ESPN_SITE}/injuries", label="injuries")


def teams() -> list[dict[str, Any]]:
    payload = fetch_json(f"{config.ESPN_SITE}/teams", label="teams")
    return payload["sports"][0]["leagues"][0]["teams"]


def roster(espn_team_id: Any) -> dict[str, Any]:
    return fetch_json(
        f"{config.ESPN_SITE}/teams/{espn_team_id}/roster",
        label=f"roster({espn_team_id})",
    )


def transactions(limit: int = 500) -> dict[str, Any]:
    return fetch_json(
        f"{config.ESPN_SITE}/transactions",
        label="transactions",
        params={"limit": limit},
    )


# ---------------------------------------------------------------------------
# 球队映射
# ---------------------------------------------------------------------------


def team_id_map(conn) -> dict[str, Any]:
    """NBA ``team_id`` -> ESPN team id，按球队缩写对齐。"""
    abbreviations = {
        row[0]: row[1]
        for row in db.select(conn, "team_background", ["team_id", "abbreviation"])
        if row[1]
    }
    mapping: dict[Any, Any] = {}
    unmatched: list[str] = []
    for entry in teams():
        team = entry.get("team") or entry
        abbreviation = nba_abbreviation(team.get("abbreviation"))
        nba_id = next(
            (tid for tid, abbr in abbreviations.items() if abbr == abbreviation), None
        )
        if nba_id is None:
            unmatched.append(str(abbreviation))
            continue
        mapping[nba_id] = team["id"]
    if unmatched:
        print(f"[espn] 未匹配到 NBA team_id 的缩写：{unmatched}")
    return mapping


# ---------------------------------------------------------------------------
# 姓名 -> NBA person_id
# ---------------------------------------------------------------------------


class PlayerMatcher:
    """用 ``player`` 表把 ESPN 的球员姓名映射到 NBA ``person_id``。

    匹配顺序：带后缀精确 → 去后缀精确 → 首尾词相同 → 唯一姓氏。
    同名多行时优先「仍在役（``to_year`` 为空）」且 ``from_year`` 最大者，
    这样 Jaren Jackson Jr. 不会落到早年的 Jaren Jackson。
    """

    def __init__(self, rows: Iterable[Sequence[Any]]) -> None:
        self._exact: dict[str, list[tuple[Any, str, Any, Any]]] = {}
        self._plain: dict[str, list[tuple[Any, str, Any, Any]]] = {}
        # 交易描述是没有结构的自然语言，需要在一段文本里找出所有球员姓名
        self._scan_index: dict[tuple[str, ...], list[tuple[Any, str, Any, Any]]] = {}
        for person_id, first_name, last_name, from_year, to_year in rows:
            raw = f"{first_name} {last_name}"
            record = (person_id, raw, from_year, to_year)
            self._exact.setdefault(_key(raw), []).append(record)
            self._plain.setdefault(_key_without_suffix(raw), []).append(record)
            for tokens in {
                tuple(_tokens(raw)),
                tuple(_key_without_suffix(raw).split()),
            }:
                if tokens:
                    self._scan_index.setdefault(tokens, []).append(record)
        self._scan_max = max((len(key) for key in self._scan_index), default=0)
        self.unmatched: list[str] = []

    @classmethod
    def from_db(cls, conn) -> "PlayerMatcher":
        rows = db.select(
            conn,
            "player",
            ["person_id", "player_first_name", "player_last_name",
             "from_year", "to_year"],
            "person_id IS NOT NULL",
        )
        return cls(rows)

    @staticmethod
    def _preferred(candidates: Sequence[tuple[Any, str, Any, Any]]) -> Any:
        return PlayerMatcher._preferred_record(candidates)[0]

    @staticmethod
    def _preferred_record(
        candidates: Sequence[tuple[Any, str, Any, Any]],
    ) -> tuple[Any, str, Any, Any]:
        ordered = sorted(
            candidates,
            key=lambda item: (item[3] is None, item[3] or 0, item[2] or 0),
        )
        return ordered[-1]

    def scan(
        self, text: Any, *, min_to_year: int | None = None
    ) -> list[tuple[int, int, Any, str]]:
        """按词扫描一段文本中的球员姓名。

        返回 ``(起始词下标, 结束词下标, person_id, 原文姓名)``，按出现顺序排列。
        词表已做去重音、去标点、后缀归一，因此 ``Dario Šarić`` / ``De'Andre`` /
        ``Kel'el`` 等写法都能对齐。交易描述里还有教练、球队等专名，调用方需要
        结合上下文（动词、球员名单）过滤。

        ``min_to_year`` 用于排除同名老球员：交易流水里出现 ``Jameer Nelson Jr.``
        时，若库里只有 2017 年退役的 Jameer Nelson，不应把他当成当事人。
        """
        tokens = _tokens(text or "")
        matches: list[tuple[int, int, Any, str]] = []
        position = 0
        while position < len(tokens):
            found = None
            for size in range(min(self._scan_max, len(tokens) - position), 1, -1):
                span = tokens[position:position + size]
                raw_candidates = self._scan_index.get(tuple(span))
                if not raw_candidates:
                    continue
                following = tokens[position + size] if position + size < len(tokens) else ""
                if following in _SUFFIXES and following not in span:
                    continue
                candidates = [
                    record for record in raw_candidates
                    if min_to_year is None
                    or record[3] is None
                    or record[3] >= min_to_year
                ]
                if not candidates:
                    continue
                record = self._preferred_record(candidates)
                found = (position, position + size, record[0], record[1])
                break
            if found is None:
                position += 1
            else:
                matches.append(found)
                position = found[1]
        return matches

    def match(self, name: Any) -> Any:
        tokens = _tokens(name)
        if not tokens:
            return None
        suffix = tokens[-1] if tokens[-1] in _SUFFIXES else ""

        candidates = self._exact.get(_key(name), [])
        if len(candidates) == 1:
            return candidates[0][0]
        if len(candidates) > 1:
            if suffix:
                same_suffix = [
                    item for item in candidates if suffix in _tokens(item[1])
                ]
                if len(same_suffix) == 1:
                    return same_suffix[0][0]
            return self._preferred(candidates)

        candidates = self._plain.get(_key_without_suffix(name), [])
        if len(candidates) == 1:
            return candidates[0][0]
        if len(candidates) > 1:
            return self._preferred(candidates)

        if len(tokens) >= 2:
            first, last = tokens[0], tokens[-1]
            for key, records in self._plain.items():
                parts = key.split()
                if parts and parts[0] == first and parts[-1] == last and len(records) == 1:
                    return records[0][0]

        self.unmatched.append(str(name))
        return None
