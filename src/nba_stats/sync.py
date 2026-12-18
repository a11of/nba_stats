"""同步编排：把各表模块串成可复用的流程。

* ``ensure_schema``：建表/补列；
* ``sync_reference``：球队档案、球员档案、球队名单、赛程等「慢变」数据；
* ``sync_season``：一个赛季的批量比赛数据；
* ``sync_awards``：逐球员荣誉；
* ``import_from_sqlite``：离线 SQLite 导入。
"""

from __future__ import annotations

from typing import Iterable, Sequence

from nba_api.stats.static import teams

from nba_stats import (
    api,
    boxscore_matchups,
    config,
    db,
    game_schedule,
    league_dash_player_stats,
    league_dash_team_stats,
    player,
    player_awards,
    player_clutch_stats,
    player_contract,
    player_game_log,
    player_gravity_stats,
    player_hustle_stats,
    player_on_off_stats,
    player_play_type_stats,
    player_season_stats,
    player_shot_defense_stats,
    player_shot_detail_stats,
    salary_cap,
    shot_chart_detail,
    team_awards_championships,
    team_awards_comm_cup,
    team_background,
    team_coach,
    team_details,
    team_game_log,
    team_history,
    team_hof,
    team_hustle_stats,
    team_injury_report,
    team_lineup_stats,
    team_payroll,
    team_play_type_stats,
    team_retired,
    team_roster,
    team_season_stats,
    team_shot_defense_stats,
    team_social_sites,
    team_transaction,
    team_year,
)

TEAM_DETAIL_MODULES = (
    team_background,
    team_history,
    team_social_sites,
    team_awards_championships,
    team_awards_comm_cup,
    team_hof,
    team_retired,
)

# 单场明细（按赛季年份分表）
PLAYER_LOG_MODULES = (player_game_log,)
TEAM_LOG_MODULES = (team_game_log,)

# 赛季场均（每季覆盖）
SEASON_STATS_MODULES = (player_season_stats, team_season_stats)

# 赛季画像（每季覆盖）：球员打法分布 / 关键时刻 / 防守降准 + 球队打法（进攻与防守）
PROFILE_MODULES = (
    player_play_type_stats,
    player_clutch_stats,
    player_shot_defense_stats,
    team_play_type_stats,
    team_shot_defense_stats,
)

# 出手细化（每季覆盖）：运球次数 / 最近防守人 / 触球时长 / 进攻时限
SHOT_DETAIL_MODULES = (player_shot_detail_stats,)

# 拼抢 / 引力（每季覆盖，联赛级各 1 次请求）：掩护、卡位、干扰、无球牵制
EFFORT_MODULES = (
    player_hustle_stats,
      team_hustle_stats, 
      player_gravity_stats
      )

# 在场 / 不在场（每季覆盖，逐队 2 次请求）与阵容组合（逐队 + 1 次联赛级）
ON_OFF_MODULES = (player_on_off_stats,)
LINEUP_MODULES = (team_lineup_stats,)

# 球队运营数据（ESPN 源，非按赛季批量，单独调度）
FRONT_OFFICE_MODULES = (
    team_injury_report,
    player_contract,
    team_payroll,
    team_transaction,
    salary_cap,
)

# 赛季追踪数据（每季覆盖）
TRACKING_MODULES = (league_dash_player_stats, league_dash_team_stats)

ALL_MODULES = (
    player,
    player_awards,
    *PLAYER_LOG_MODULES,
    *TEAM_LOG_MODULES,
    *SEASON_STATS_MODULES,
    *PROFILE_MODULES,
    *SHOT_DETAIL_MODULES,
    *EFFORT_MODULES,
    *ON_OFF_MODULES,
    *LINEUP_MODULES,
    *TRACKING_MODULES,
    *FRONT_OFFICE_MODULES,
    *TEAM_DETAIL_MODULES,
    team_year,
    team_roster,
    team_coach,
    game_schedule,
    shot_chart_detail,
    boxscore_matchups,
)

# 需要维护汇总视图的分表模块
VIEW_MODULES = (*PLAYER_LOG_MODULES, *TEAM_LOG_MODULES, shot_chart_detail, boxscore_matchups)


def ensure_schema(conn) -> None:
    for module in ALL_MODULES:
        module.ensure_schema(conn)
    conn.commit()
    print("[schema] 表结构已就绪")


def refresh_views(conn) -> None:
    for module in VIEW_MODULES:
        module.TABLE.refresh_view(conn)
    conn.commit()
    print("[schema] 汇总视图已刷新")


def backfill_columns(conn) -> dict[str, int]:
    """补齐新列的历史数据（一次性）：

    * ``team_game_log.season_id``：由 season_type + game_date 推导（迁移前的单表）；
    * ``player_game_log_{年}.team_id``：由 matchup 首个缩写关联 team_background。

    分表化之后 ``team_game_log`` 是 UNION ALL 视图、不可 UPDATE，因此按分表逐个回填；
    若仍是迁移前的单表则直接更新该表。
    """
    counts: dict[str, int] = {}
    season_sql = """
        UPDATE `{table}`
           SET season_id = CONCAT(
                 CASE
                   WHEN season_type IN ('Preseason', 'Pre Season') THEN '1'
                   WHEN season_type IN ('Regular Season') THEN '2'
                   WHEN season_type IN ('All Star', 'All-Star') THEN '3'
                   WHEN season_type IN ('Playoffs') THEN '4'
                   ELSE '2'
                 END,
                 YEAR(game_date) - (MONTH(game_date) < 7)
               )
         WHERE season_id IS NULL
    """
    table_name = team_game_log.TABLE.name
    targets = (
        [table_name]
        if db.object_type(conn, table_name) == "BASE TABLE"
        else team_game_log.TABLE.shard_tables(conn)
    )
    team_total = 0
    for table in targets:
        with conn.cursor() as cursor:
            team_total += cursor.execute(season_sql.format(table=table))
        conn.commit()
    counts["team_game_log"] = team_total
    print(f"[backfill] team_game_log.season_id: {team_total} 行")

    player_total = 0
    for table in player_game_log.TABLE.shard_tables(conn):
        sql = (
            f"UPDATE `{table}` p "
            "JOIN `team_background` b "
            "  ON b.abbreviation = SUBSTRING_INDEX(p.matchup, ' ', 1) "
            "   SET p.team_id = b.team_id "
            " WHERE p.team_id IS NULL"
        )
        with conn.cursor() as cursor:
            player_total += cursor.execute(sql)
        conn.commit()
    counts["player_game_log"] = player_total
    print(f"[backfill] player_game_log.team_id: {player_total} 行")
    return counts


# ---------------------------------------------------------------------------
# 慢变数据
# ---------------------------------------------------------------------------


def current_team_ids() -> list[int]:
    """当前 30 支球队（静态数据，含最新球队）。"""
    return [team["id"] for team in teams.get_teams()]


def all_team_ids(conn) -> list[int]:
    """含历史球队，用于队史类数据；表不存在时退化为当前球队。"""
    if db.table_exists(conn, "team_year"):
        rows = db.select(conn, "team_year", ["team_id"])
        if rows:
            return [row[0] for row in rows]
    return current_team_ids()


def sync_team_details(conn, ids: Sequence[int] | None = None) -> dict[str, int]:
    """每支球队只请求一次 TeamDetails，再分发给 7 张表。

    部分历史球队 TeamDetails 不返回 JSON，单队失败不影响整体。
    """
    ids = list(ids) if ids is not None else all_team_ids(conn)
    counts = {module.TABLE.name: 0 for module in TEAM_DETAIL_MODULES}
    skipped: list[int] = []
    for position, team_id in enumerate(ids, start=1):
        try:
            payloads = team_details.fetch(team_id)
        except RuntimeError as exc:
            skipped.append(team_id)
            print(f"[warn] TeamDetails({team_id}) 无有效数据，跳过：{exc}")
            continue
        for module in TEAM_DETAIL_MODULES:
            counts[module.TABLE.name] += module.sync(
                conn, payloads[module.DATASET], team_id
            )
        if position % 10 == 0:
            conn.commit()
            print(f"[team_details] {position}/{len(ids)}")
    conn.commit()
    if skipped:
        print(f"[team_details] 跳过 {len(skipped)} 支球队：{skipped}")
    return counts


def sync_rosters(conn, season: str, ids: Sequence[int] | None = None) -> dict[str, int]:
    """每支球队一次 CommonTeamRoster，同时写入 team_roster 与 team_coach。"""
    from nba_api.stats.endpoints import commonteamroster

    ids = list(ids) if ids is not None else current_team_ids()
    counts = {"team_roster": 0, "team_coach": 0}
    for team_id in ids:
        try:
            endpoint = api.fetch(
                lambda tid=team_id: commonteamroster.CommonTeamRoster(
                    team_id=tid,
                    season=season,
                    league_id_nullable=config.LEAGUE_ID,
                    timeout=config.REQUEST_TIMEOUT,
                ),
                label=f"CommonTeamRoster({team_id},{season})",
            )
        except RuntimeError as exc:
            print(f"[warn] CommonTeamRoster({team_id},{season}) 失败，跳过：{exc}")
            continue
        roster = api.dataset(endpoint, "common_team_roster")
        coaches = api.dataset(endpoint, "coaches")
        counts["team_roster"] += team_roster.sync(conn, team_id, season, roster)
        counts["team_coach"] += team_coach.sync(conn, team_id, season, coaches)
    conn.commit()
    print(f"[team_roster] {counts}")
    return counts


def sync_reference(
    conn,
    *,
    season: str = config.DEFAULT_SEASON,
    # seasons: Iterable[str],
    include_team_details: bool = True,
    include_rosters: bool = True,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    counts["team_year"] = team_year.sync(conn)
    conn.commit()

    if include_team_details:
        counts.update(sync_team_details(conn))

    counts["player"] = player.sync(conn, active=None)
    # PlayerIndex 对刚完成的交易有延迟，重新套用交易流水里的球队变动
    applied = team_transaction.apply_team_updates(conn)
    if applied:
        print(f"[player] 按交易流水回写球队 {applied} 人")
    conn.commit()

    if include_rosters:
        print(f"===== {season} =====")
        counts.update(sync_rosters(conn, season))
        conn.commit()
    counts["game_schedule"] = game_schedule.sync(conn, season)
    return counts


def sync_awards(
    conn,
    *,
    limit: int | None = None,
    start: int = 0,
    player_ids: Sequence[int] | None = None,
) -> int:
    if player_ids is None:
        rows = db.select(conn, "player", ["person_id"], "person_id IS NOT NULL")
        player_ids = [row[0] for row in rows]
    total = player_awards.sync(conn, player_ids, limit=limit, start=start)
    conn.commit()
    return total


# ---------------------------------------------------------------------------
# 球队运营数据（ESPN：伤病 / 薪资 / 交易）
# ---------------------------------------------------------------------------


def sync_injuries(conn, *, snapshot_date=None) -> dict[str, int]:
    """当天伤病名单快照（ESPN，2 次请求）。"""
    counts = {"team_injury_report": team_injury_report.sync(conn, snapshot_date=snapshot_date)}
    conn.commit()
    return counts


def sync_salaries(conn) -> dict[str, int]:
    """球员合同（30 支球队名单，31 次请求）+ 球队薪资空间汇总。"""
    counts = {
        "player_contract": player_contract.sync(conn),
        "team_payroll": team_payroll.sync(conn),
    }
    conn.commit()
    return counts


def sync_transactions(conn) -> dict[str, int]:
    """交易 / 签约流水（ESPN，当前自然年，2 次请求）。

    同时生成球员级流水（``player_transaction``）并回写 ``player.team_id``。
    """
    counts = team_transaction.sync(conn)
    conn.commit()
    return counts


def sync_front_office(conn, *, snapshot_date=None) -> dict[str, dict[str, int]]:
    """一次跑完伤病、薪资、交易（约 35 次请求）。"""
    return {
        "injuries": sync_injuries(conn, snapshot_date=snapshot_date),
        "salaries": sync_salaries(conn),
        "transactions": sync_transactions(conn),
    }


# ---------------------------------------------------------------------------
# 单赛季比赛数据
# ---------------------------------------------------------------------------


def season_game_ids(conn, season_id: str) -> list[str]:
    rows = db.select(
        conn,
        "team_game_log",
        ["game_id"],
        "season_id = %s ORDER BY game_date, game_id",
        (season_id,),
    )
    return sorted({row[0] for row in rows})


def sync_profiles(
    conn,
    season_year: str = config.DEFAULT_SEASON,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    *,
    include_shot_detail: bool = True,
    include_effort: bool = True,
) -> dict[str, int]:
    """赛季画像：球员进攻/防守面对各打法（2 种分组 × 11 类）+ 关键时刻（5 类 measure）
    + 防守降准（6 类距离）+ 球队进攻/防守面对各打法（2 种分组 × 11 类）
    + 球队区域防守（1 次）+ 出手细化（21 个特征区间）+ 拼抢/引力（3 次联赛级请求）。

    每个赛事类型 56 次请求，常规赛 + 季后赛共 112 次。
    """
    counts: dict[str, int] = {}
    for module in PROFILE_MODULES:
        counts[module.TABLE.name] = module.sync(conn, season_year, season_types)
        conn.commit()
    if include_shot_detail:
        for module in SHOT_DETAIL_MODULES:
            counts[module.TABLE.name] = module.sync(conn, season_year, season_types)
            conn.commit()
    if include_effort:
        for module in EFFORT_MODULES:
            counts[module.TABLE.name] = module.sync(conn, season_year, season_types)
            conn.commit()
    return counts


def sync_on_off_lineups(
    conn,
    season_year: str = config.DEFAULT_SEASON,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    *,
    team_ids: Sequence[int] | None = None,
    group_quantities: Sequence[int] | None = None,
) -> dict[str, int]:
    """在场/不在场拆分（``TeamPlayerOnOffDetails``）+ 阵容组合（``TeamDashLineups``
    / ``LeagueDashLineups``）。

    两个接口都只接受 ``team_id``，必须逐队请求：

    * 在场/不在场：每队 2 次（Base + Advanced）；
    * 阵容组合：每队 ``len(GROUP_QUANTITIES)`` 次 + 每个组合规模 1 次联赛级。

    一个赛事类型、30 队、2 种组合规模时共 122 次请求。
    """
    ids = list(team_ids) if team_ids else None
    counts: dict[str, int] = {}
    for module in ON_OFF_MODULES:
        counts[module.TABLE.name] = module.sync(conn, season_year, season_types, ids)
        conn.commit()
    for module in LINEUP_MODULES:
        counts[module.TABLE.name] = module.sync(
            conn, season_year, season_types, ids, group_quantities
        )
        conn.commit()
    return counts


def sync_season(
    conn,
    season_year: str = config.DEFAULT_SEASON,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    *,
    include_regular:bool = False,
    include_playoffs:bool = False,
    include_season_stats: bool = False,
    include_profiles: bool = False,
    include_shot_detail: bool = False,
    include_effort: bool = False,
    include_shot_chart: bool = True,
    include_pt_stats: bool = False,
    include_lineups: bool = False,
    include_matchups: bool = True,
    matchups_limit: int | None = None,
    refresh: bool = True,
) -> dict[str, int]:
    """一个赛季的数据；常规赛 + 季后赛约 219 次请求（不含对位）。

    * 单场明细：``PlayerGameLogs(Base)`` / ``TeamGameLogs(Base)``；
    * 赛季场均：``LeagueDashPlayerStats`` / ``LeagueDashTeamStats``（按季覆盖）；
    * 球员画像：``SynergyPlayTypes`` / ``LeagueDashPlayerClutch`` / ``LeagueDashPtDefend``
      / ``LeagueDashPlayerPtShot``；
    * 追踪数据：``LeagueDashPtStats``（按季覆盖）；
    * 在场/不在场与阵容组合：``TeamPlayerOnOffDetails`` / ``TeamDashLineups``
      / ``LeagueDashLineups``（逐队，每季 122 次请求）；
    * 投篮明细：``ShotChartDetail``（按赛季分表）。

    注意：``include_matchups`` 会按场请求（一季 1200+ 次），请按需开启。
    """
    counts: dict[str, int] = {}
    if include_regular:
        for module in PLAYER_LOG_MODULES:
            counts[module.TABLE.name] = module.sync(
                conn, season_year, season_types, refresh=False
            )
        conn.commit()
    if include_playoffs:
        for module in TEAM_LOG_MODULES:
            counts[module.TABLE.name] = module.sync(
                conn, season_year, season_types, refresh=False
            )
        conn.commit()

    if include_season_stats:
        for module in SEASON_STATS_MODULES:
            counts[module.TABLE.name] = module.sync(
                conn, season_year, season_types
            )
        conn.commit()

    if include_profiles:
        counts.update(sync_profiles(conn, season_year, season_types,
                                    include_shot_detail=include_shot_detail,
                                    include_effort=include_effort))

    if include_pt_stats:
        for module in TRACKING_MODULES:
            counts[module.TABLE.name] = module.sync(conn, season_year)
        conn.commit()

    if include_lineups:
        counts.update(sync_on_off_lineups(conn, season_year, season_types))

    if include_shot_chart:
        counts["shot_chart_detail"] = shot_chart_detail.sync(
            conn, season_year, season_types
        )
        conn.commit()

    if include_matchups:
        for season_type in season_types:
            season_id = db.season_id_for(season_year, season_type)
            counts[f"boxscore_matchups:{season_id}"] = boxscore_matchups.sync(
                conn,
                season_game_ids(conn, season_id),
                season_id,
                season_type,
                limit=matchups_limit,
            )
        conn.commit()

    if refresh:
        refresh_views(conn)
    return counts


def season_range(from_season: str, to_season: str) -> list[str]:
    """'2024-25'..'2026-27' -> ['2024-25', '2025-26', '2026-27']。"""
    start = int(str(from_season)[:4])
    end = int(str(to_season)[:4])
    if end < start:
        raise ValueError("结束赛季不能早于起始赛季")
    return [f"{year}-{str(year + 1)[-2:]}" for year in range(start, end + 1)]


def sync_seasons(
    conn,
    seasons: Iterable[str],
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    **kwargs,
) -> dict[str, dict[str, int]]:
    results = {}
    for season in seasons:
        print(f"===== {season} =====")
        results[season] = sync_season(conn, season, season_types, **kwargs)
    return results


# ---------------------------------------------------------------------------
# SQLite -> MySQL
# ---------------------------------------------------------------------------


def import_from_sqlite(conn, sqlite_path: str = config.SQLITE_PATH) -> dict[str, int]:
    import sqlite3

    sqlite_conn = sqlite3.connect(sqlite_path)
    sqlite_conn.row_factory = sqlite3.Row
    counts: dict[str, int] = {}
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS=0")
        try:
            counts["player"] = player.import_from_sqlite(sqlite_conn, conn)
            conn.commit()
            counts["team_game_log"] = team_game_log.import_from_sqlite(
                sqlite_conn, conn
            )
        finally:
            with conn.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS=1")
    finally:
        sqlite_conn.close()
    print(f"[sqlite] {counts}")
    return counts
