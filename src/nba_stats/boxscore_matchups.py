"""boxscore_matchups 表：球员对球员单场对位（BoxScoreMatchupsV3）。

该接口只有单场版本，一场约 150 行，因此按 ``game_id`` 逐个抓取，并默认跳过
已入库的比赛，便于中断后继续。
"""

from __future__ import annotations

from typing import Any, Sequence

from nba_api.stats.endpoints import boxscorematchupsv3

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("game_id", "VARCHAR(20)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_tricode", "VARCHAR(5)"),
    col("person_id_off", "BIGINT UNSIGNED"),
    col("first_name_off", "VARCHAR(60)"),
    col("family_name_off", "VARCHAR(60)"),
    col("name_i_off", "VARCHAR(60)"),
    col("player_slug_off", "VARCHAR(150)"),
    col("jersey_num_off", "VARCHAR(10)"),
    col("person_id_def", "BIGINT UNSIGNED"),
    col("first_name_def", "VARCHAR(60)"),
    col("family_name_def", "VARCHAR(60)"),
    col("name_i_def", "VARCHAR(60)"),
    col("player_slug_def", "VARCHAR(150)"),
    col("position_def", "VARCHAR(10)"),
    col("comment_def", "VARCHAR(60)"),
    col("jersey_num_def", "VARCHAR(10)"),
    col("matchup_minutes", "VARCHAR(10)"),
    col("matchup_seconds", "INT"),
    col("matchup_minutes_sort", "DOUBLE"),
    col("partial_possessions", "DOUBLE"),
    col("percentage_defender_total_time", "DOUBLE"),
    col("percentage_offensive_total_time", "DOUBLE"),
    col("percentage_total_time_both_on", "DOUBLE"),
    col("switches_on", "INT"),
    col("player_points", "INT"),
    col("team_points", "INT"),
    col("matchup_assists", "INT"),
    col("matchup_potential_assists", "INT"),
    col("matchup_turnovers", "INT"),
    col("matchup_blocks", "INT"),
    col("matchup_field_goals_made", "INT"),
    col("matchup_field_goals_attempted", "INT"),
    col("matchup_field_goals_percentage", "DOUBLE"),
    col("matchup_three_pointers_made", "INT"),
    col("matchup_three_pointers_attempted", "INT"),
    col("matchup_three_pointers_percentage", "DOUBLE"),
    col("help_blocks", "INT"),
    col("help_field_goals_made", "INT"),
    col("help_field_goals_attempted", "INT"),
    col("help_field_goals_percentage", "DOUBLE"),
    col("matchup_free_throws_made", "INT"),
    col("matchup_free_throws_attempted", "INT"),
    col("shooting_fouls", "INT"),
    col("home_team_id", "BIGINT UNSIGNED"),
    col("away_team_id", "BIGINT UNSIGNED"),
]
PRIMARY_KEYS = ["game_id", "team_id", "person_id_off", "person_id_def"]
# 分表后每张子表只有一个赛季，赛季索引由分表名承担
INDEXES = [
    ("idx_boxscore_matchups_off", ["person_id_off"]),
    ("idx_boxscore_matchups_def", ["person_id_def"]),
]

# 单场约 150 行，按赛季分表避免随赛季数膨胀：boxscore_matchups_2026 + 视图 boxscore_matchups
TABLE = db.ShardedTable("boxscore_matchups", COLUMNS, PRIMARY_KEYS, indexes=INDEXES)

MAP = [
    (None, "season_id"),
    (None, "season_type"),
    ("gameId", "game_id"),
    ("teamId", "team_id"),
    ("teamTricode", "team_tricode"),
    ("personIdOff", "person_id_off"),
    ("firstNameOff", "first_name_off"),
    ("familyNameOff", "family_name_off"),
    ("nameIOff", "name_i_off"),
    ("playerSlugOff", "player_slug_off"),
    ("jerseyNumOff", "jersey_num_off"),
    ("personIdDef", "person_id_def"),
    ("firstNameDef", "first_name_def"),
    ("familyNameDef", "family_name_def"),
    ("nameIDef", "name_i_def"),
    ("playerSlugDef", "player_slug_def"),
    ("positionDef", "position_def"),
    ("commentDef", "comment_def"),
    ("jerseyNumDef", "jersey_num_def"),
    ("matchupMinutes", "matchup_minutes"),
    (None, "matchup_seconds"),
    ("matchupMinutesSort", "matchup_minutes_sort"),
    ("partialPossessions", "partial_possessions"),
    ("percentageDefenderTotalTime", "percentage_defender_total_time"),
    ("percentageOffensiveTotalTime", "percentage_offensive_total_time"),
    ("percentageTotalTimeBothOn", "percentage_total_time_both_on"),
    ("switchesOn", "switches_on"),
    ("playerPoints", "player_points"),
    ("teamPoints", "team_points"),
    ("matchupAssists", "matchup_assists"),
    ("matchupPotentialAssists", "matchup_potential_assists"),
    ("matchupTurnovers", "matchup_turnovers"),
    ("matchupBlocks", "matchup_blocks"),
    ("matchupFieldGoalsMade", "matchup_field_goals_made"),
    ("matchupFieldGoalsAttempted", "matchup_field_goals_attempted"),
    ("matchupFieldGoalsPercentage", "matchup_field_goals_percentage"),
    ("matchupThreePointersMade", "matchup_three_pointers_made"),
    ("matchupThreePointersAttempted", "matchup_three_pointers_attempted"),
    ("matchupThreePointersPercentage", "matchup_three_pointers_percentage"),
    ("helpBlocks", "help_blocks"),
    ("helpFieldGoalsMade", "help_field_goals_made"),
    ("helpFieldGoalsAttempted", "help_field_goals_attempted"),
    ("helpFieldGoalsPercentage", "help_field_goals_percentage"),
    ("matchupFreeThrowsMade", "matchup_free_throws_made"),
    ("matchupFreeThrowsAttempted", "matchup_free_throws_attempted"),
    ("shootingFouls", "shooting_fouls"),
    ("homeTeamId", "home_team_id"),
    ("awayTeamId", "away_team_id"),
]
POS_MINUTES = [column.name for column in COLUMNS].index("matchup_minutes")
POS_SECONDS = [column.name for column in COLUMNS].index("matchup_seconds")


def ensure_schema(conn) -> None:
    # 分表结构：视图名不可 ALTER，只能逐张分表补列
    TABLE.ensure_all(conn)


def build_rows(
    headers: Sequence[str],
    data: Sequence[Sequence[Any]],
    season_id: str,
    season_type: str,
) -> list[tuple]:
    rows = db.build_rows(
        headers, data, COLUMNS, MAP,
        {"season_id": season_id, "season_type": season_type},
    )
    patched = []
    for row in rows:
        updated = list(row)
        updated[POS_SECONDS] = db.to_seconds(row[POS_MINUTES])
        patched.append(tuple(updated))
    return patched


def sync(
    conn,
    game_ids: Sequence[str],
    season_id: str,
    season_type: str,
    *,
    limit: int | None = None,
    only_missing: bool = True,
) -> int:
    table = TABLE.table_for(season_id)
    TABLE.ensure(conn, table)
    ids = [str(game_id) for game_id in game_ids]
    if only_missing:
        existing = {
            row[0]
            for row in db.select(conn, table, ["game_id"])
        }
        ids = [game_id for game_id in ids if game_id not in existing]
    if limit is not None:
        ids = ids[:limit]

    total = 0
    skipped: list[str] = []
    for position, game_id in enumerate(ids, start=1):
        try:
            headers, data = api.fetch_dataset(
                lambda gid=game_id: boxscorematchupsv3.BoxScoreMatchupsV3(
                    game_id=gid, timeout=config.REQUEST_TIMEOUT
                ),
                "player_stats",
                label=f"BoxScoreMatchupsV3({game_id})",
            )
        except RuntimeError as exc:
            # 比赛刚结束、对位数据还没生成时接口返回空结果集；下次运行会自动补
            skipped.append(game_id)
            print(f"[boxscore_matchups] {game_id} 暂无对位数据，跳过（{exc}）")
            continue
        if not data:
            skipped.append(game_id)
            continue
        rows = build_rows(headers, data, season_id, season_type)
        total += TABLE.write(conn, rows, refresh=False)
        if position % 25 == 0:
            conn.commit()
            print(f"[boxscore_matchups] {position}/{len(ids)} 场，{total} 行")
    if skipped:
        print(f"[boxscore_matchups] 跳过 {len(skipped)} 场（无对位数据）：{skipped}")
    if total:
        TABLE.refresh_view(conn)
    return total
