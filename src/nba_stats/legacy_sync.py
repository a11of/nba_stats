"""旧版逐球员/逐球队拉取流程（保留兼容，默认不执行）。

新流程请用 ``sync.sync_season``：一个赛季只需 5-15 次请求。本模块保留
``PlayerGameLog`` / ``TeamGameLog`` 的逐条拉取方式，便于补历史或缺漏，
数据写入的表与新版一致。
"""

from __future__ import annotations

import time
from datetime import datetime

from nba_api.stats.endpoints import (
    commonplayerinfo,
    playerawards,
    playergamelog,
    playerindex,
    teamgamelog,
)
from nba_api.stats.static import players, teams

from nba_stats import api, config, db
from nba_stats import player, player_awards, player_game_log, team_game_log

# player 表补全的判定阈值：数据池球员信息只更新到 2023
_PLAYER_INFO_REFRESH_YEAR = 2023


def _player_start_index(start_id: int) -> int:
    """players.players 按姓名排序，续传位置只能按下标计算。"""
    for index, record in enumerate(players.players):
        if record[0] == start_id:
            return index
    raise ValueError(f"players.players 中不存在 person_id={start_id}")


def fetch_player(conn, person_id: int) -> dict[str, int]:
    """单个球员：档案 + 逐赛季季后赛比赛日志 + 荣誉。"""
    counts: dict[str, int] = {}
    rows = db.select(
        conn, "player", ["person_id", "from_year", "to_year"],
        "person_id = %s", (person_id,),
    )
    if not rows or rows[0][2] is None or rows[0][2] < _PLAYER_INFO_REFRESH_YEAR:
        headers, data = api.fetch_dataset(
            lambda pid=person_id: commonplayerinfo.CommonPlayerInfo(
                player_id=pid, timeout=config.REQUEST_TIMEOUT
            ),
            "common_player_info",
            label=f"CommonPlayerInfo({person_id})",
        )
        player_rows = db.build_rows(headers, data, player.COLUMNS, player.INFO_MAP)
        counts["player"] = player.TABLE.write(conn, player_rows)
        print(f"{datetime.now()} player:{person_id} 更新档案")
        time.sleep(1)

    rows = db.select(
        conn, "player", ["person_id", "from_year", "to_year"],
        "person_id = %s", (person_id,),
    )
    if not rows or rows[0][1] is None or rows[0][2] is None:
        return counts

    from_year, to_year = rows[0][1], rows[0][2]
    total = 0
    for season_year in range(from_year, to_year + 1):
        season = f"{season_year}-{str(season_year + 1)[-2:]}"
        headers, data = api.fetch_dataset(
            lambda s=season: playergamelog.PlayerGameLog(
                player_id=person_id,
                season=s,
                season_type_all_star="Playoffs",
                timeout=config.REQUEST_TIMEOUT,
            ),
            "player_game_log",
            label=f"PlayerGameLog({person_id},{season})",
        )
        season_rows = player_game_log.build_rows(headers, data)
        total += player_game_log.write_rows(conn, season_rows, refresh=False)
        print(f"{datetime.now()} player {person_id} 导入 {season} 季后赛 {len(season_rows)} 条")
        time.sleep(1)
    counts["player_game_log"] = total

    headers, data = api.fetch_dataset(
        lambda pid=person_id: playerawards.PlayerAwards(
            player_id=pid, timeout=config.REQUEST_TIMEOUT
        ),
        "player_awards",
        label=f"PlayerAwards({person_id})",
    )
    award_rows = db.build_rows(headers, data, player_awards.COLUMNS, player_awards.MAP)
    counts["player_awards"] = player_awards.TABLE.replace(
        conn, award_rows, "player_id = %s", (person_id,)
    )
    conn.commit()
    return counts


def fetch_all_players(conn, start_id: int | None = None) -> None:
    """按 players.players 顺序逐球员拉取（慢，仅用于补数据）。"""
    start_id = config.ONLINE_PLAYER_START_ID if start_id is None else start_id
    start_index = _player_start_index(start_id)
    print(
        f"[legacy] 从 person_id={start_id} 开始（第 {start_index + 1}/"
        f"{len(players.players)} 个）"
    )
    for record in players.players[start_index:]:
        fetch_player(conn, record[0])
    player_game_log.PLAYER_GAME_LOG.refresh_view(conn)


def fetch_team(conn, team_id: int, season: str) -> dict[str, int]:
    """单支球队：比赛日志 + 现役球员 + 球员比赛日志。"""
    counts: dict[str, int] = {}
    headers, data = api.fetch_dataset(
        lambda: teamgamelog.TeamGameLog(
            team_id=team_id, season=season, timeout=config.REQUEST_TIMEOUT
        ),
        "team_game_log",
        label=f"TeamGameLog({team_id},{season})",
    )
    rows = team_game_log.build_rows(headers, data, "Regular Season")
    counts["team_game_log"] = team_game_log.TABLE.write(conn, rows, refresh=False)
    print(f"球队 {team_id} 已导入 {len(rows)} 场比赛")

    headers, data = api.fetch_dataset(
        lambda: playerindex.PlayerIndex(
            active_nullable="1", team_id_nullable=team_id,
            timeout=config.REQUEST_TIMEOUT,
        ),
        "player_index",
        label=f"PlayerIndex({team_id})",
    )
    player_rows = db.build_rows(headers, data, player.COLUMNS, player.INDEX_MAP)
    counts["player"] = player.TABLE.write(conn, player_rows)

    player_id_index = headers.index("PERSON_ID")
    player_ids = [raw[player_id_index] for raw in data]
    for player_id in player_ids:
        headers, data = api.fetch_dataset(
            lambda pid=player_id: playergamelog.PlayerGameLog(
                player_id=pid, timeout=config.REQUEST_TIMEOUT
            ),
            "player_game_log",
            label=f"PlayerGameLog({player_id})",
        )
        rows = player_game_log.build_rows(headers, data)
        player_game_log.write_rows(conn, rows, refresh=False)
        print(f"{datetime.now()} player {player_id} 导入 {season} 常规赛 {len(rows)} 条")
        time.sleep(1)
    conn.commit()
    return counts


def fetch_all_teams(conn, season: str = config.DEFAULT_SEASON) -> None:
    for team in teams.teams:
        fetch_team(conn, team["id"], season)
    team_game_log.TABLE.refresh_view(conn)
    player_game_log.PLAYER_GAME_LOG.refresh_view(conn)
