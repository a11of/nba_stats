"""dailyTask.py：每日增量同步 —— 只更新当天有比赛的球队与球员。

设计目标
--------
1. **按美国日期取数**：NBA 的「比赛日」是美东日期。中国今天 2026-12-04 时美国还是
   2026-12-03，若按北京时间取数会取到「明天的比赛」（通常为空）。因此默认用
   ``America/New_York`` 的今天，并统一转成接口要求的 ``MM/DD/YYYY``。
2. **只碰当天相关的行**：
   * 单场明细（`player_game_log` / `team_game_log` / `boxscore_matchups` /
     `shot_chart_detail`）用日期或 ``game_id`` 过滤，只抓当天；
   * 赛季累计表（`player_season_stats`、`team_season_stats`、`league_dash_*`、
     `player_play_type_stats`、`team_play_type_stats`、`team_shot_defense_stats`、
     `player_clutch_stats`、`player_shot_defense_stats`、`player_shot_detail_stats`、
     `player_hustle_stats`、`team_hustle_stats`、`player_gravity_stats`）
     按当天出场的 ``team_id`` 逐队请求，且写入前再按「当天球队/球员」过滤一遍，
     不会覆盖其他球队的行；
   * `player_play_type_stats` / `team_play_type_stats` 的 ``SynergyPlayTypes`` 与
     `player_gravity_stats` 的 ``GravityLeaders`` **没有球队过滤参数**，只能联赛级抓取，
     取回后再按当天球队/球员过滤，只 upsert 相关行；`player_hustle_stats`、
     `team_hustle_stats`、`team_shot_defense_stats` 支持 ``TeamID``，
     因此可以真正逐队请求；
   * `shot_chart_league_average` 随当天出手一起刷新。
3. **当天没有比赛**：只做伤病快照（`team_injury_report` 是按日期累积的快照表），
   其余表不动。

用法::

    python dailyTask.py                        # 美东今天
    python dailyTask.py --us-date 2026-12-03   # 补/重跑指定比赛日
    python dailyTask.py --dry-run              # 只侦查当天赛程，不请求/不写库
    python dailyTask.py --scope league         # 联赛级抓取（同样只写当天相关行，请求更少）
    python dailyTask.py --skip-injuries --skip-shot-chart --skip-matchups
"""

from __future__ import annotations

import argparse
import inspect
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nba_stats import (  # noqa: E402
    boxscore_matchups,
    config,
    db,
    league_dash_player_stats,
    league_dash_team_stats,
    player_clutch_stats,
    player_game_log,
    player_gravity_stats,
    player_hustle_stats,
    player_on_off_stats,
    player_play_type_stats,
    player_season_stats,
    player_shot_defense_stats,
    player_shot_detail_stats,
    shot_chart_detail,
    team_game_log,
    team_hustle_stats,
    team_injury_report,
    team_lineup_stats,
    team_play_type_stats,
    team_season_stats,
    team_shot_defense_stats,
)

US_TZ = ZoneInfo("America/New_York")
CN_TZ = ZoneInfo("Asia/Shanghai")

# 自动探测赛事类型的顺序：常规赛最常见，其次季后赛 / 季前赛
SEASON_TYPE_ORDER = ("Regular Season", "Playoffs", "Preseason")

# 行内关键列的位置（避免魔法下标）
_TEAM_DATE_POS = [c.name for c in team_game_log.COLUMNS].index("game_date")
_PLAYER_DATE_POS = [c.name for c in player_game_log.COLUMNS].index("game_date")
_PLAYER_GAME_POS = [c.name for c in player_game_log.COLUMNS].index("game_id")
_PLAYER_ID_POS = [c.name for c in player_game_log.COLUMNS].index("player_id")


# ---------------------------------------------------------------------------
# 日期工具
# ---------------------------------------------------------------------------


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def us_date_of(moment: datetime | None = None) -> date:
    """某一时刻在美国东部对应的日期（NBA 的比赛日口径）。"""
    return (moment or now_utc()).astimezone(US_TZ).date()


def cn_date_of(moment: datetime | None = None) -> date:
    return (moment or now_utc()).astimezone(CN_TZ).date()


def season_year_of(day: date) -> str:
    """2026-12-03 -> '2026-27'；2027-05-01 -> '2026-27'。"""
    start = day.year if day.month >= 8 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def api_date(day: date) -> str:
    """NBA 接口要求的美国日期格式 MM/DD/YYYY。"""
    return day.strftime("%m/%d/%Y")


# ---------------------------------------------------------------------------
# 当天赛程侦察
# ---------------------------------------------------------------------------


@dataclass
class GameDay:
    """某一天的比赛上下文。"""

    us_date: date
    cn_date: date
    season_year: str
    season_type: str
    season_id: str
    teams: dict[int, str] = field(default_factory=dict)   # team_id -> 缩写
    players: set[int] = field(default_factory=set)
    game_ids: list[str] = field(default_factory=list)

    @property
    def team_ids(self) -> list[int]:
        return sorted(self.teams)

    def summary(self) -> str:
        names = ", ".join(f"{abbr}({tid})" for tid, abbr in sorted(self.teams.items()))
        return (
            f"美东 {self.us_date} / 北京 {self.cn_date} · {self.season_year} "
            f"{self.season_type}({self.season_id}) · {len(self.game_ids)} 场 · "
            f"{len(self.teams)} 队 · {len(self.players)} 名球员\n  {names}"
        )


def schedule_hint(conn, day: date) -> str | None:
    """从本地 ``game_schedule`` 推断当天赛事类型（避免多试一次接口）。"""
    for _, season_type in scheduled_games(conn, day):
        if season_type in config.SEASON_TYPE_CODES:
            return season_type
    return None


def scheduled_games(conn, day: date) -> list[tuple[str, str]]:
    """本地赛程里当天的 (game_id, season_type)。"""
    if not db.table_exists(conn, "game_schedule"):
        return []
    rows = db.select(
        conn,
        "game_schedule",
        ["game_id", "season_type"],
        "DATE(game_date_est) = %s",
        (day,),
    )
    return [(row[0], row[1]) for row in rows]


def fetch_team_games(
    season_year: str, season_type: str, day: date
) -> tuple[list[str], list[list]]:
    """按日期取当天全部球队单场数据（1 次请求）。

    若接口拒绝日期参数（不同版本对 ``DateFrom`` 格式敏感），退化为整季抓取 +
    本地按日期过滤，保证「当天有没有比赛」的判断不会因为参数问题失败。
    """
    try:
        return team_game_log.fetch_range(season_year, season_type, api_date(day))
    except RuntimeError as exc:
        print(f"[dailyTask] 日期过滤不可用（{exc}），改为整季抓取后本地筛选")
        return team_game_log.fetch_season(season_year, season_type)


def detect_game_day(
    conn,
    day: date,
    season_year: str,
    *,
    season_type: str | None = None,
) -> tuple[GameDay | None, tuple[list[str], list[list]]]:
    """确定当天是否有比赛，并返回单场数据（复用于 ``team_game_log``）。"""
    candidates: list[str] = []
    if season_type:
        candidates.append(season_type)
    else:
        hint = schedule_hint(conn, day)
        if hint:
            candidates.append(hint)
        candidates.extend(SEASON_TYPE_ORDER)

    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            headers, data = fetch_team_games(season_year, candidate, day)
        except RuntimeError as exc:
            # 该赛事类型在这一季没有任何数据（如季前赛已结束）时接口会返回空结果集
            print(f"[dailyTask] {candidate} 无数据，跳过（{exc}）")
            continue
        if data:
            season_id = db.season_id_for(season_year, candidate)
            context = GameDay(
                us_date=day,
                cn_date=cn_date_of(),
                season_year=season_year,
                season_type=candidate,
                season_id=season_id,
            )
            for raw in data:
                record = dict(zip(headers, raw))
                game_date = db.to_date(record.get("GAME_DATE"))
                if game_date != day:
                    continue
                context.teams[db.to_int(record.get("TEAM_ID"))] = db.to_text(
                    record.get("TEAM_ABBREVIATION")
                )
                game_id = db.to_text(record.get("GAME_ID"))
                if game_id and game_id not in context.game_ids:
                    context.game_ids.append(game_id)
            if context.teams:
                return context, (headers, data)

    scheduled = scheduled_games(conn, day)
    if scheduled:
        print(
            f"[dailyTask] 本地赛程显示 {day} 有 {len(scheduled)} 场比赛"
            f"（{', '.join(f'{gid}:{st}' for gid, st in scheduled)}），"
            "但接口尚未返回单场数据——多半是比赛还没打完或数据未生成"
        )
    return None, ([], [])


# ---------------------------------------------------------------------------
# 单场明细
# ---------------------------------------------------------------------------


def sync_team_game_log(
    conn, context: GameDay, headers: Sequence[str], data: Sequence[Sequence[Any]]
) -> int:
    rows = team_game_log.build_rows(
        headers, data, context.season_type, context.season_id
    )
    rows = [_row for _row in rows if _row[_TEAM_DATE_POS] == context.us_date]
    written = team_game_log.TABLE.write(conn, rows, refresh=False)
    updated = team_game_log.refresh_running_records(
        conn, context.team_ids, context.season_id
    )
    print(
        f"[team_game_log] 当天 {written} 行，重算 {updated} 行赛后战绩"
    )
    return written


def sync_player_game_log(conn, context: GameDay) -> int:
    try:
        headers, data = player_game_log.fetch_range(
            context.season_year, context.season_type, api_date(context.us_date)
        )
    except RuntimeError as exc:
        print(f"[player_game_log] 日期过滤不可用（{exc}），改为整季抓取后本地筛选")
        headers, data = player_game_log.fetch_season(
            context.season_year, context.season_type
        )
    rows = player_game_log.build_rows(headers, data, context.season_id)
    game_ids = set(context.game_ids)
    rows = [
        _row
        for _row in rows
        if _row[0] is not None
        and _row[_PLAYER_DATE_POS] == context.us_date
        and _row[_PLAYER_GAME_POS] in game_ids
    ]
    written = player_game_log.PLAYER_GAME_LOG.write(conn, rows, refresh=False)
    context.players = {_row[_PLAYER_ID_POS] for _row in rows if _row[_PLAYER_ID_POS]}
    print(f"[player_game_log] 当天 {written} 行 / {len(context.players)} 名球员")
    return written


def sync_matchups(conn, context: GameDay, limit: int | None = None) -> int:
    if not context.game_ids:
        return 0
    written = boxscore_matchups.sync(
        conn,
        context.game_ids,
        context.season_id,
        context.season_type,
        limit=limit,
    )
    print(f"[boxscore_matchups] 当天 {written} 行对位")
    return written


def sync_shot_chart(conn, context: GameDay) -> int:
    """先按日期抓（1 次请求）；返回空或接口拒绝日期参数时退化为逐场。"""
    day = api_date(context.us_date)
    try:
        endpoint = shot_chart_detail.fetch_endpoint(
            context.season_year,
            context.season_type,
            date_from=day,
            date_to=day,
        )
        written, averages = shot_chart_detail.write_endpoint(
            conn, endpoint, context.season_id
        )
        if written or not context.game_ids:
            print(
                f"[shot_chart_detail] 当天 {written} 次出手 / "
                f"{averages} 个区域基准（按日期）"
            )
            return written
    except RuntimeError as exc:
        print(f"[shot_chart_detail] 日期过滤不可用（{exc}），改按 game_id 逐场抓取")

    total = 0
    for game_id in context.game_ids:
        endpoint = shot_chart_detail.fetch_endpoint(
            context.season_year, context.season_type, game_id=game_id
        )
        written, _ = shot_chart_detail.write_endpoint(
            conn, endpoint, context.season_id, include_averages=False
        )
        total += written
    if total:
        shot_chart_detail.TABLE.refresh_view(conn)
    print(f"[shot_chart_detail] 当天 {total} 次出手（逐场 {len(context.game_ids)} 次请求）")
    return total


# ---------------------------------------------------------------------------
# 赛季累计表（只写当天相关行）
# ---------------------------------------------------------------------------


class RequestCounter:
    def __init__(self) -> None:
        self.count = 0

    def call(self, func: Callable[..., Any], *args, **kwargs) -> Any:
        self.count += 1
        return func(*args, **kwargs)


COUNTER = RequestCounter()


def _keep_predicate(
    columns: Sequence[db.Column],
    teams: set[int],
    players: set[int],
    *,
    team_level: bool,
) -> Callable[[tuple], bool]:
    names = [column.name for column in columns]
    team_pos = names.index("team_id") if "team_id" in names else None
    player_pos = names.index("player_id") if "player_id" in names else None

    def keep(row: tuple) -> bool:
        if team_level:
            return team_pos is not None and row[team_pos] in teams
        if player_pos is not None and row[player_pos] in players:
            return True
        return team_pos is not None and row[team_pos] in teams

    return keep


def _accepts_team_id(fetch: Callable[..., tuple[list[str], list[list]]]) -> bool:
    try:
        parameters = inspect.signature(fetch).parameters
    except (TypeError, ValueError):
        return False
    return "team_id" in parameters


def _batches(
    fetch: Callable[..., tuple[list[str], list[list]]],
    args: Sequence[Any],
    context: GameDay,
    *,
    team_filter: bool,
    scope: str,
):
    """按 scope 生成抓取批次：targeted 逐队，league 联赛级一次。

    只有 ``team_filter=True``（球队级表，口径与全联盟一致）且 ``fetch`` 支持
    ``team_id`` 时才逐队请求；其余情况一律联赛级抓取，取回后再按当天球队/球员筛选。

    为什么球员级表不逐队：``LeagueDash*`` 的 ``team_id_nullable`` 返回的是
    **该队分段落**而不是全季合计。实测 2025-26 Harden（LAC -> CLE）：全联盟口径
    GP 70，按 CLE 过滤 GP 26，按 LAC 过滤查不到本人。逐队抓取会把交易球员的
    全季行覆盖成单队行，静默污染数据。
    """
    target = partial(fetch, *args)
    if scope == "targeted" and team_filter and _accepts_team_id(target):
        for team_id in context.team_ids:
            yield COUNTER.call(target, team_id=team_id)
    else:
        yield COUNTER.call(target)


def _map_builder(module):
    """用模块自带的 ``MAP`` 构造行（接口列名与数据库列名不一致的表）。"""

    def build(headers, data, fixed):
        return db.build_rows(headers, data, module.COLUMNS, module.MAP, fixed)

    return build


def sync_static_table(
    conn,
    module,
    context: GameDay,
    measures: Sequence[str],
    *,
    team_level: bool,
    scope: str,
    team_filter: bool = True,
    post: Callable[[list[tuple], str], list[tuple]] | None = None,
    fixed_extra: dict[str, Any] | None = None,
    measure_field: str = "measure_type",
    build: Callable[[list, list, dict], list[tuple]] | None = None,
    label: str = "",
) -> int:
    """列结构固定的赛季累计表（player_season_stats 等）的部分写入。

    ``team_filter`` 只对**球队级**表设 True：球员级接口按 ``team_id`` 过滤返回的是
    单队分段落，会把赛季中有交易球员的全季行覆盖掉（见 :func:`_batches`）。
    """
    keep = _keep_predicate(module.COLUMNS, set(context.teams), context.players,
                           team_level=team_level)
    names = module.TABLE.column_names
    total = 0
    for measure in measures:
        fixed = {
            "season_id": context.season_id,
            "season_type": context.season_type,
            measure_field: measure,
            **(fixed_extra or {}),
        }
        collected: list[tuple] = []
        for headers, data in _batches(
            module.fetch,
            (context.season_year, context.season_type, measure),
            context,
            team_filter=team_filter,
            scope=scope,
        ):
            rows = (
                build(headers, data, fixed)
                if build is not None
                else db.build_rows_from_headers(headers, data, module.COLUMNS, fixed)
            )
            if post is not None:
                rows = post(rows, measure)
            collected.extend(row for row in rows if keep(row))
        if collected:
            total += db.upsert(
                conn, module.TABLE.name, names, collected, module.PRIMARY_KEYS
            )
    print(f"[{label or module.TABLE.name}] 当天相关行 {total}")
    return total


def sync_play_type_stats(conn, module, context: GameDay, *, team_level: bool) -> int:
    """球员/球队进攻与防守面对各打法：接口无球队过滤参数，联赛级抓取后只写当天相关行。"""
    module.ensure_schema(conn)
    keep = _keep_predicate(
        module.COLUMNS, set(context.teams), context.players, team_level=team_level
    )
    names = module.TABLE.column_names
    total = 0
    for type_grouping in module.TYPE_GROUPINGS:
        for play_type in module.PLAY_TYPES:
            headers, data = COUNTER.call(
                module.fetch,
                context.season_year,
                context.season_type,
                play_type,
                type_grouping,
            )
            rows = db.build_rows_from_headers(
                headers,
                data,
                module.COLUMNS,
                {
                    "season_id": context.season_id,
                    "season_type": context.season_type,
                    "type_grouping": type_grouping,
                    "play_type": play_type,
                },
            )
            collected = [row for row in rows if keep(row)]
            if collected:
                total += db.upsert(
                    conn, module.TABLE.name, names, collected, module.PRIMARY_KEYS
                )
    print(f"[{module.TABLE.name}] 当天相关行 {total}")
    return total


def sync_team_table(conn, module, context: GameDay, scope: str) -> int:
    """球队级单口径表（支持 TeamID 过滤）：按 scope 逐队或联赛级抓取后只写当天球队。"""
    module.ensure_schema(conn)
    keep = _keep_predicate(
        module.COLUMNS, set(context.teams), context.players, team_level=True
    )
    names = module.TABLE.column_names
    total = 0
    for headers, data in _batches(
        module.fetch,
        (context.season_year, context.season_type),
        context,
        team_filter=True,
        scope=scope,
    ):
        rows = db.build_rows_from_headers(
            headers,
            data,
            module.COLUMNS,
            {"season_id": context.season_id, "season_type": context.season_type},
        )
        kept = [row for row in rows if keep(row)]
        if kept:
            total += db.upsert(conn, module.TABLE.name, names, kept, module.PRIMARY_KEYS)
    print(f"[{module.TABLE.name}] 当天相关行 {total}")
    return total


def sync_dynamic_table(
    conn,
    module,
    context: GameDay,
    measures: Sequence[str],
    *,
    team_level: bool,
    scope: str,
    team_filter: bool = True,
) -> int:
    """列结构随 measure 变化的追踪表（league_dash_*）的部分写入。"""
    module.ensure_schema(conn)
    total = 0
    for measure in measures:
        payloads = list(
            _batches(
                module.fetch,
                (context.season_year, context.season_type, measure),
                context,
                team_filter=team_filter,
                scope=scope,
            )
        )
        headers_seen: list[str] = []
        for headers, _ in payloads:
            headers_seen.extend(headers)
        columns = module._columns(headers_seen)
        table = db.Table(module.TABLE_NAME, columns, module.PRIMARY_KEYS)

        existing = db.existing_columns(conn, module.TABLE_NAME)
        if existing and (
            db.primary_key_columns(conn, module.TABLE_NAME) != module.PRIMARY_KEYS
            or not set(table.column_names) <= existing
        ):
            print(
                f"[{module.TABLE_NAME}] 列集合变化，改为整表同步"
                f"（{len(module.MEASURE_TYPES)} 个 measure，联赛级）"
            )
            module.sync(conn, context.season_year, [context.season_type])
            return -1
        table.ensure(conn)

        names = [column.name for column in columns]
        keep = _keep_predicate(columns, set(context.teams), context.players,
                               team_level=team_level)
        collected: list[tuple] = []
        for headers, data in payloads:
            rows = db.build_rows_from_headers(
                headers,
                data,
                columns,
                {"season_id": context.season_id, "measure_type": measure},
            )
            rows = module._fill_core(rows, columns)
            collected.extend(row for row in rows if keep(row))
        if collected:
            total += db.upsert(
                conn, module.TABLE_NAME, names, collected, module.PRIMARY_KEYS
            )
    print(f"[{module.TABLE_NAME}] 当天相关行 {total}")
    return total


def sync_season_stats(conn, context: GameDay, scope: str, *, include_lineups: bool = True) -> dict[str, int]:
    counts: dict[str, int] = {}
    counts["player_season_stats"] = sync_static_table(
        conn,
        player_season_stats,
        context,
        player_season_stats.MEASURE_TYPES,
        team_level=False,
        scope=scope,
        team_filter=False,  # 球员级：按队过滤会返回单队分段落，见 _batches 说明
        post=player_season_stats._normalize_min,
    )
    counts["team_season_stats"] = sync_static_table(
        conn,
        team_season_stats,
        context,
        team_season_stats.MEASURE_TYPES,
        team_level=True,
        scope=scope,
    )
    counts["league_dash_player_stats"] = sync_dynamic_table(
        conn,
        league_dash_player_stats,
        context,
        league_dash_player_stats.MEASURE_TYPES,
        team_level=False,
        scope=scope,
        team_filter=False,  # 球员级：按队过滤会返回单队分段落
    )
    counts["league_dash_team_stats"] = sync_dynamic_table(
        conn,
        league_dash_team_stats,
        context,
        league_dash_team_stats.MEASURE_TYPES,
        team_level=True,
        scope=scope,
    )
    counts["player_clutch_stats"] = sync_static_table(
        conn,
        player_clutch_stats,
        context,
        player_clutch_stats.MEASURE_TYPES,
        team_level=False,
        scope=scope,
        team_filter=False,  # 球员级：按队过滤会返回单队分段落
        post=_clutch_post,
        fixed_extra={
            "clutch_time": player_clutch_stats.CLUTCH_TIME,
            "point_diff": player_clutch_stats.POINT_DIFF,
        },
    )
    counts["player_play_type_stats"] = sync_play_type_stats(
        conn, player_play_type_stats, context, team_level=False
    )
    counts["player_shot_defense_stats"] = sync_static_table(
        conn,
        player_shot_defense_stats,
        context,
        player_shot_defense_stats.DEFENSE_CATEGORIES,
        team_level=False,
        scope=scope,
        team_filter=False,  # 球员级：按队过滤会返回单队分段落
        measure_field="defense_category",
        build=_map_builder(player_shot_defense_stats),
    )
    counts["team_play_type_stats"] = sync_play_type_stats(
        conn, team_play_type_stats, context, team_level=True
    )
    counts["team_shot_defense_stats"] = sync_team_table(
        conn, team_shot_defense_stats, context, scope
    )
    counts["team_hustle_stats"] = sync_team_table(
        conn, team_hustle_stats, context, scope
    )
    counts["player_hustle_stats"] = sync_hustle(conn, context, scope)
    counts["player_gravity_stats"] = sync_gravity(conn, context, scope)
    counts["player_shot_detail_stats"] = sync_shot_detail(conn, context, scope)
    if include_lineups:
        counts["player_on_off_stats"] = sync_on_off(conn, context, scope)
        counts["team_lineup_stats"] = sync_lineups(conn, context, scope)
    return counts


def sync_hustle(conn, context: GameDay, scope: str) -> int:
    """拼抢/掩护表（球员级）：联赛级抓取后按当天球队/球员筛选。

    接口虽然支持 TeamID，但那是「该队分段落」口径，对赛季中换队的球员会覆盖成
    单队数据，因此这里不使用。
    """
    module = player_hustle_stats
    module.ensure_schema(conn)
    keep = _keep_predicate(module.COLUMNS, set(context.teams), context.players,
                           team_level=False)
    names = module.TABLE.column_names
    total = 0
    for headers, data in _batches(
        module.fetch,
        (context.season_year, context.season_type),
        context,
        team_filter=False,
        scope=scope,
    ):
        rows = db.build_rows_from_headers(
            headers, data, module.COLUMNS,
            {"season_id": context.season_id, "season_type": context.season_type},
        )
        kept = [row for row in rows if keep(row)]
        if kept:
            total += db.upsert(conn, module.TABLE.name, names, kept, module.PRIMARY_KEYS)
    print(f"[player_hustle_stats] 当天相关行 {total}")
    return total


def sync_gravity(conn, context: GameDay, scope: str) -> int:
    """引力表：接口无球队过滤参数，只能联赛级抓取后再按当天球队/球员筛选。"""
    module = player_gravity_stats
    module.ensure_schema(conn)
    keep = _keep_predicate(module.COLUMNS, set(context.teams), context.players,
                           team_level=False)
    headers, data = COUNTER.call(module.fetch, context.season_year, context.season_type)
    rows = db.build_rows(
        headers, data, module.COLUMNS, module.MAP,
        {"season_id": context.season_id, "season_type": context.season_type},
    )
    kept = [row for row in rows if row[2] is not None and keep(row)]
    total = 0
    if kept:
        total = db.upsert(
            conn, module.TABLE.name, module.TABLE.column_names, kept, module.PRIMARY_KEYS
        )
    print(f"[player_gravity_stats] 当天相关行 {total}")
    return total


def sync_on_off(conn, context: GameDay, scope: str) -> int:
    """在场 / 不在场拆分：``TeamPlayerOnOffDetails`` 只接受 ``team_id``，逐队请求。

    这里的 ``team_id`` 是接口的**原生参数**（不是 ``LeagueDash*`` 那种「单队分段落」
    过滤），所以逐队抓取是正确口径：换队球员会在两队各留一行。

    每天只需 ``当天球队数 × 2`` 次请求（Base / Advanced 各一轮）。
    """
    module = player_on_off_stats
    module.ensure_schema(conn)
    team_ids = sorted(context.teams)
    fixed = {"season_id": context.season_id, "season_type": context.season_type}
    total = 0
    for measure in module.MEASURE_TYPES:
        for team_id in team_ids:
            try:
                headers, data = COUNTER.call(
                    module.fetch, context.season_year, context.season_type,
                    measure, team_id,
                )
            except RuntimeError as exc:
                print(f"[player_on_off_stats] {team_id} {measure}: 无数据（{exc}）")
                continue
            if data:
                total += module.write_measure(conn, measure, headers, data, fixed)
    print(f"[player_on_off_stats] 当天 {len(team_ids)} 队 / {total} 行")
    return total


def sync_lineups(conn, context: GameDay, scope: str) -> int:
    """阵容组合：逐队抓完整数据，再用联赛级结果补联盟排名。

    每天 ``当天球队数 × len(GROUP_QUANTITIES) + len(GROUP_QUANTITIES)`` 次请求。
    联赛级那几轮虽会写入全部球队的行，但数值与逐队口径一致（已验证），不会污染。
    """
    module = team_lineup_stats
    module.ensure_schema(conn)
    team_ids = sorted(context.teams)
    total = 0
    for group_quantity in module.GROUP_QUANTITIES:
        for team_id in team_ids:
            try:
                headers, data = COUNTER.call(
                    module.fetch_team, context.season_year, context.season_type,
                    team_id, group_quantity,
                )
            except RuntimeError as exc:
                print(f"[team_lineup_stats] {team_id} {group_quantity}人: 无数据（{exc}）")
                continue
            if data:
                total += module.write_team(
                    conn, headers, data,
                    season_id=context.season_id,
                    season_type=context.season_type,
                    team_id=team_id,
                    group_quantity=group_quantity,
                )
        try:
            headers, data = COUNTER.call(
                module.fetch_league, context.season_year, context.season_type,
                group_quantity,
            )
        except RuntimeError as exc:
            print(f"[team_lineup_stats] 联盟 {group_quantity}人: 无数据（{exc}）")
            continue
        if data:
            module.write_league(
                conn, headers, data,
                season_id=context.season_id,
                season_type=context.season_type,
                group_quantity=group_quantity,
            )
    print(f"[team_lineup_stats] 当天 {len(team_ids)} 队 / {total} 行 + 联盟排名")
    return total


def _clutch_post(rows: list[tuple], measure: str) -> list[tuple]:
    rows = db.per_game_minutes(rows, player_clutch_stats.COLUMNS, measure)
    return player_clutch_stats._normalize_counts(rows, measure)


def sync_shot_detail(conn, context: GameDay, scope: str) -> int:
    """出手细化的参数是 (group, param, value)，无法直接复用 sync_static_table。"""
    module = player_shot_detail_stats
    keep = _keep_predicate(module.COLUMNS, set(context.teams), context.players,
                           team_level=False)
    names = module.TABLE.column_names
    total = 0
    for group, param, values in module.CATEGORY_GROUPS:
        for value in values:
            collected: list[tuple] = []
            for headers, data in _batches(
                module.fetch,
                (context.season_year, context.season_type, param, value),
                context,
                team_filter=False,  # 球员级：按队过滤会返回单队分段落
                scope=scope,
            ):
                rows = _map_builder(module)(
                    headers,
                    data,
                    {
                        "season_id": context.season_id,
                        "season_type": context.season_type,
                        "category_group": group,
                        "category": value,
                    },
                )
                collected.extend(row for row in rows if keep(row))
            if collected:
                total += db.upsert(
                    conn, module.TABLE.name, names, collected, module.PRIMARY_KEYS
                )
    print(f"[player_shot_detail_stats] 当天相关行 {total}")
    return total


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="每日增量同步：只更新当天（美东）有比赛的球队与球员"
    )
    parser.add_argument(
        "--us-date", default=None, help="美国日期 YYYY-MM-DD，默认美东今天"
    )
    parser.add_argument("--season", default=None, help="赛季，如 2026-27；默认由日期推导")
    parser.add_argument(
        "--season-type", default=None,
        help="Regular Season / Playoffs / Preseason；默认自动探测",
    )
    parser.add_argument(
        "--scope", choices=("targeted", "league"), default="targeted",
        help="targeted=球队级表按 team_id 逐队请求（默认，payload 更小，实测约 148 次请求）；"
             "league=赛事级一次请求（约 78 次请求，写入行完全相同）",
    )
    parser.add_argument("--skip-shot-chart", action="store_true")
    parser.add_argument("--skip-matchups", action="store_true")
    parser.add_argument("--skip-injuries", action="store_true")
    parser.add_argument(
        "--skip-lineups", action="store_true",
        help="跳过在场/不在场拆分与阵容组合（每天约 14-26 次请求）",
    )
    parser.add_argument(
        "--matchups-limit", type=int, default=None, help="只抓前 N 场对位（调试用）"
    )
    parser.add_argument("--dry-run", action="store_true", help="只侦查赛程，不写库")
    parser.add_argument(
        "--attempts", type=int, default=3,
        help="接口返回 HTML/限流时整轮重试次数（默认 3）",
    )
    parser.add_argument(
        "--retry-wait", type=int, default=90, help="两次整轮重试的间隔秒数（默认 90）"
    )
    return parser


def execute(args: argparse.Namespace, target: date, season_year: str) -> dict[str, Any]:
    """执行一次完整的每日同步。"""
    COUNTER.count = 0
    conn = db.connect_mysql()
    counts: dict[str, Any] = {}
    try:
        context, team_payload = detect_game_day(
            conn, target, season_year, season_type=args.season_type
        )
        if context is None or not context.teams:
            print(f"[dailyTask] 美东 {target} 没有比赛，只更新伤病快照")
            if not args.skip_injuries and not args.dry_run and target == us_date_of():
                counts["team_injury_report"] = team_injury_report.sync(
                    conn, snapshot_date=target
                )
                conn.commit()
            return counts

        print(f"[dailyTask] {context.summary()}")
        if args.dry_run:
            teams = len(context.teams)
            print(
                f"[dailyTask] --dry-run：{teams} 队 / {len(context.game_ids)} 场，"
                f"targeted 预计 {teams} 次/measure，league 预计 1 次/measure"
            )
            return counts

        counts["team_game_log"] = sync_team_game_log(conn, context, *team_payload)
        conn.commit()

        counts["player_game_log"] = sync_player_game_log(conn, context)
        conn.commit()

        if not args.skip_matchups:
            counts["boxscore_matchups"] = sync_matchups(
                conn, context, args.matchups_limit
            )
            conn.commit()

        if not args.skip_shot_chart:
            counts["shot_chart_detail"] = sync_shot_chart(conn, context)
            conn.commit()

        counts.update(
            sync_season_stats(
                conn, context, args.scope, include_lineups=not args.skip_lineups
            )
        )
        conn.commit()

        if not args.skip_injuries:
            if target == us_date_of():
                counts["team_injury_report"] = team_injury_report.sync(
                    conn, snapshot_date=target
                )
                conn.commit()
            else:
                print(
                    "[team_injury_report] 补跑历史比赛日，跳过伤病快照"
                    "（快照只能反映抓取当时的伤病状态）"
                )

        # 分表汇总视图（player_game_log / team_game_log / shot_chart_detail / boxscore_matchups）
        for module in (
            player_game_log,
            team_game_log,
            shot_chart_detail,
            boxscore_matchups,
        ):
            module.TABLE.refresh_view(conn)
        conn.commit()

        print(f"[dailyTask] 请求数 {COUNTER.count}，写入统计 {counts}")
        return counts
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run(argv: Sequence[str] | None = None) -> dict[str, Any]:
    args = build_parser().parse_args(argv)
    moment = now_utc()
    target = date.fromisoformat(args.us_date) if args.us_date else us_date_of(moment)
    season_year = args.season or season_year_of(target)

    print(
        f"[dailyTask] 北京时间 {moment.astimezone(CN_TZ):%Y-%m-%d %H:%M} / "
        f"美东时间 {moment.astimezone(US_TZ):%Y-%m-%d %H:%M} -> 同步比赛日 {target}"
    )

    last_error: Exception | None = None
    for attempt in range(1, max(1, args.attempts) + 1):
        try:
            return execute(args, target, season_year)
        except RuntimeError as exc:
            last_error = exc
            if attempt >= args.attempts:
                break
            print(
                f"[dailyTask] 第 {attempt} 轮失败（{exc}），"
                f"{args.retry_wait}s 后重试"
            )
            time.sleep(args.retry_wait)
    raise RuntimeError(f"[dailyTask] {args.attempts} 轮均失败: {last_error}")


def main() -> None:
    run()


if __name__ == "__main__":
    main()
