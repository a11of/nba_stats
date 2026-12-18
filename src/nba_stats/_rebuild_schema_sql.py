"""一次性工具：从线上库重新生成 recreate_schema.sql（生成后即可删除）。

用法：
    python _rebuild_schema_sql.py            # 生成到 sql/recreate_schema.sql
    python _rebuild_schema_sql.py --check    # 只打印将要写入的统计信息
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pymysql

HOST, PORT, USER, PASSWORD, DB = "192.168.5.85", 3306, "root", "123456", "check_my_stats"
TARGET = Path(__file__).resolve().parent / "sql" / "recreate_schema.sql"

SHARD = re.compile(
    r"^(player_game_log|team_game_log|shot_chart_detail|boxscore_matchups)_[0-9]{4}$"
)
# player_game_log / team_game_log 的分表由存储过程批量创建，不逐个写进脚本；
# shot_chart_detail_2026 / boxscore_matchups_2026 作为「模板表」显式建表

# 线上库中由其它系统维护、不属于本项目 schema 的表
IGNORED_TABLES = {"access_log", "team_game_log_legacy"}

# 表头注释（按顺序输出，未列出的表放到最后）
SECTION_NOTES = {
    "team_background": "1. 球队档案",
    "player": "2. 球员档案",
    "player_awards": "3. 球员荣誉",
    "team_history": "5. 球队历史",
    "team_social_sites": "6. 球队社媒",
    "team_awards_championships": "7. 球队冠军",
    "team_hof": "8. 球队名人堂",
    "team_retired": "9. 球队退役球衣",
    "team_awards_comm_cup": "10. 球队季中锦标赛",
    "player_season_stats": "11. 球员赛季场均（LeagueDashPlayerStats，PerGame）",
    "team_season_stats": "12. 球队赛季场均（LeagueDashTeamStats，PerGame）",
    "player_play_type_stats": "13. 球员打法（SynergyPlayTypes 进攻 / 防守面对各打法，PerGame，赛季单表）",
    "team_play_type_stats": "13b. 球队打法（SynergyPlayTypes 进攻 / 防守面对各打法，PerGame，赛季单表）",
    "team_shot_defense_stats": "13c. 球队区域防守（LeagueDashTeamShotLocations Opponent/By Zone，PerGame）",
    "team_hustle_stats": "13d. 球队拼抢与掩护（LeagueHustleStatsTeam，PerGame）",
    "player_clutch_stats": "14. 球员关键时刻（LeagueDashPlayerClutch，PerGame）",
    "player_shot_defense_stats": "15. 防守降准（LeagueDashPtDefend，PerGame）",
    "player_shot_detail_stats": "16. 出手细化（LeagueDashPlayerPtShot，PerGame）",
    "player_hustle_stats": "17. 拼抢与掩护（LeagueHustleStatsPlayer，PerGame）",
    "player_gravity_stats": "18. 球员引力（GravityLeaders）",
    "player_on_off_stats": "19. 在场 / 不在场拆分（TeamPlayerOnOffDetails，逐队）",
    "team_lineup_stats": "20. 阵容组合（TeamDashLineups + LeagueDashLineups）",
    "team_year": "21. 球队存在年份",
    "team_roster": "22. 球队名单",
    "team_coach": "23. 球队教练组",
    "shot_chart_detail_2026": "24. 出手明细模板（按赛季分表，视图 shot_chart_detail 汇总）",
    "shot_chart_league_average": "25. 联盟各区域命中基准",
    "boxscore_matchups_2026": "26. 球员对位模板（按赛季分表，视图 boxscore_matchups 汇总）",
    "game_schedule": "27. 全量赛程（ScheduleLeagueV2）",
    "league_dash_player_stats": "28. 追踪数据（球员，列随 PtMeasureType 动态生成）",
    "league_dash_team_stats": "29. 追踪数据（球队，列随 PtMeasureType 动态生成）",
    "salary_cap": "30. 工资帽阈值（人工维护）",
    "team_injury_report": "31. 伤病名单每日快照（ESPN）",
    "player_contract": "32. 球员薪资合同（ESPN）",
    "team_payroll": "33. 球队薪资空间（由 player_contract 汇总）",
    "team_transaction": "34. 交易 / 签约流水（ESPN）",
    "player_transaction": "35. 球员级交易 / 签约流水（由 team_transaction 解析）",
    "basketball_player_stats": "36. 历史遗留表（Kaggle 数据集导入）",
    "nba_season": "37. 历史遗留表（赛季元数据）",
}

# 显式建表顺序（外键依赖：team_background 必须最先）
CREATE_ORDER = [
    "team_background", "player", "player_awards", "team_history",
    "team_social_sites", "team_awards_championships", "team_hof", "team_retired",
    "team_awards_comm_cup", "player_season_stats", "team_season_stats",
    "player_play_type_stats", "team_play_type_stats", "team_shot_defense_stats",
    "team_hustle_stats", "player_clutch_stats", "player_shot_defense_stats",
    "player_shot_detail_stats", "player_hustle_stats", "player_gravity_stats",
    "player_on_off_stats", "team_lineup_stats",
    "team_year", "team_roster", "team_coach", "shot_chart_detail_2026",
    "shot_chart_league_average", "boxscore_matchups_2026", "game_schedule",
    "league_dash_player_stats", "league_dash_team_stats", "salary_cap",
    "team_injury_report", "player_contract", "team_payroll", "team_transaction",
    "player_transaction", "basketball_player_stats", "nba_season",
]


def existing_shard_procedures(cur) -> dict[str, str]:
    cur.execute(
        "SELECT ROUTINE_NAME FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA = %s AND ROUTINE_TYPE = 'PROCEDURE'",
        (DB,),
    )
    names = [row[0] for row in cur.fetchall()]
    out: dict[str, str] = {}
    for name in names:
        cur.execute(f"SHOW CREATE PROCEDURE `{name}`")
        out[name] = cur.fetchone()[2]
    return out


def show_create_table(cur, table: str) -> str:
    cur.execute(f"SHOW CREATE TABLE `{table}`")
    return cur.fetchone()[1]


def build_shard_procedure(
    cur, base_table: str, procedure: str, statement: str = "stmt"
) -> str:
    """用线上分表的真实结构生成 create_*_shard，避免模板与表结构漂移。"""
    cur.execute(f"SHOW CREATE TABLE `{base_table}_2026`")
    ddl = cur.fetchone()[1]
    body = ddl.split("\n", 1)[1].rsplit("ENGINE=", 1)[0].rstrip()
    if body.endswith(")"):
        body = body[: -1].rstrip()
    definitions = [line.rstrip() for line in body.split("\n") if line.strip()]
    quoted = "\n".join(
        f"    '{line.replace(chr(39), chr(39) * 2)}'" for line in definitions
    )
    return f"""CREATE DEFINER=`root`@`%` PROCEDURE `{procedure}`(IN p_year SMALLINT)
BEGIN
  IF p_year IS NULL OR p_year < 1900 OR p_year > 2100 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = '{base_table} 分表年份必须在 1900-2100 之间';
  END IF;

  SET @{statement}_shard_ddl = CONCAT(
    'CREATE TABLE IF NOT EXISTS `{base_table}_', p_year, '` (',
{quoted},
    ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
  );
  PREPARE stmt FROM @{statement}_shard_ddl;
  EXECUTE stmt;
  DEALLOCATE PREPARE stmt;
END"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    conn = pymysql.connect(
        host=HOST, port=PORT, user=USER, password=PASSWORD, database=DB, charset="utf8mb4"
    )
    cur = conn.cursor()
    cur.execute(
        "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
        (DB,),
    )
    rows = cur.fetchall()
    base = [r[0] for r in rows if r[1] == "BASE TABLE"]
    views = [r[0] for r in rows if r[1] == "VIEW"]
    explicit = [
        t for t in base
        if t not in IGNORED_TABLES
        and (
            not SHARD.match(t)
            or t in ("shot_chart_detail_2026", "boxscore_matchups_2026")
        )
    ]
    missing = [t for t in CREATE_ORDER if t not in explicit]
    extra = [t for t in explicit if t not in CREATE_ORDER]
    assert not missing, f"CREATE_ORDER 缺少：{missing}"
    assert not extra, f"CREATE_ORDER 未覆盖：{extra}"

    procedures = existing_shard_procedures(cur)

    lines: list[str] = []
    add = lines.append
    add("-- 重建脚本：删除旧表并用 snake_case 命名重建")
    add("-- 注意：会清空这些表的数据；数据可由 main.py / dailyTask.py 从 nba_api 重新拉取")
    add("-- 在 check_my_stats 库上执行即可")
    add("--")
    add("-- 结构说明：")
    add("--   * 单场明细 player_game_log / team_game_log / shot_chart_detail /")
    add("--     boxscore_matchups 按赛季年份分表，同名对象是 UNION ALL 汇总视图；")
    add("--   * 其余表为「赛季单表」，每次同步覆盖当前值，不随赛季数膨胀。")
    add("--   * 分表由末尾的 CALL 初始化：player_game_log / team_game_log 会补齐 1946 起的全部年份；")
    add("--     shot_chart_detail / boxscore_matchups 只建模板年份（2026），")
    add("--     其它年份在首次写入时由 db.ShardedTable 自动建表，历史数据需重新同步。")
    add("")
    add("USE check_my_stats;")
    add("")
    add("SET NAMES utf8mb4;")
    add("")
    add("-- ---------------------------------------------------------------------------")
    add("-- 分表维护存储过程")
    add("-- ---------------------------------------------------------------------------")
    add("")
    order = [
        "create_player_game_log_shards",
        "drop_player_game_log_shards",
        "create_team_game_log_shards",
        "drop_team_game_log_shards",
    ]
    for base_table, statement in (
        ("player_game_log", "pgl"),
        ("team_game_log", "tgl"),
    ):
        procedure = f"create_{base_table}_shard"
        add(f"DROP PROCEDURE IF EXISTS `{procedure}`;")
        add("DELIMITER $$")
        add(build_shard_procedure(cur, base_table, procedure, statement) + "$$")
        add("DELIMITER ;")
        add("")
    for name in order:
        body = procedures.get(name)
        if body is None:
            continue
        add(f"DROP PROCEDURE IF EXISTS `{name}`;")
        add("DELIMITER $$")
        add(body.rstrip() + "$$")
        add("DELIMITER ;")
        add("")

    add("DROP PROCEDURE IF EXISTS `refresh_player_game_log_view`;")
    add("DELIMITER $$")
    add(_refresh_procedure("refresh_player_game_log_view", "player_game_log"))
    add("$$")
    add("DELIMITER ;")
    add("")
    add("DROP PROCEDURE IF EXISTS `refresh_team_game_log_view`;")
    add("DELIMITER $$")
    add(_refresh_procedure("refresh_team_game_log_view", "team_game_log"))
    add("$$")
    add("DELIMITER ;")
    add("")
    add("DROP PROCEDURE IF EXISTS `refresh_shot_chart_detail_view`;")
    add("DELIMITER $$")
    add(_refresh_procedure("refresh_shot_chart_detail_view", "shot_chart_detail"))
    add("$$")
    add("DELIMITER ;")
    add("")
    add("DROP PROCEDURE IF EXISTS `refresh_boxscore_matchups_view`;")
    add("DELIMITER $$")
    add(_refresh_procedure("refresh_boxscore_matchups_view", "boxscore_matchups"))
    add("$$")
    add("DELIMITER ;")
    add("")

    add("SET FOREIGN_KEY_CHECKS = 0;")
    add("")
    for view in views:
        add(f"DROP VIEW IF EXISTS `{view}`;")
    add("")
    add("-- 全部年份的 player_game_log / team_game_log 分表由存储过程统一清理")
    add("CALL drop_player_game_log_shards();")
    add("CALL drop_team_game_log_shards();")
    add("")
    for table in reversed(CREATE_ORDER):
        add(f"DROP TABLE IF EXISTS `{table}`;")
    add("DROP TABLE IF EXISTS `shot_chart_detail_2025`;")
    add("DROP TABLE IF EXISTS `shot_chart_detail_2026`;")
    add("DROP TABLE IF EXISTS `boxscore_matchups_2026`;")
    add("")
    add("SET FOREIGN_KEY_CHECKS = 1;")
    add("")

    for table in CREATE_ORDER:
        if table == "team_history":
            add("-- 4. 球队单场日志：按赛季分表，视图 team_game_log 由 refresh_team_game_log_view 建立")
            add("")
        note = SECTION_NOTES.get(table)
        if note:
            add(f"-- {note}")
        ddl = show_create_table(cur, table).rstrip()
        add(ddl + ";")
        add("")

    add("-- 初始化：补齐 1946 至明年的 player_game_log / team_game_log 分表，并刷新汇总视图")
    add("CALL create_player_game_log_shards(1946, YEAR(CURDATE()) + 1);")
    add("CALL create_team_game_log_shards(1946, YEAR(CURDATE()) + 1);")
    add("CALL refresh_player_game_log_view();")
    add("CALL refresh_team_game_log_view();")
    add("CALL refresh_shot_chart_detail_view();")
    add("CALL refresh_boxscore_matchups_view();")
    add("")

    text = "\n".join(lines)
    print(f"生成 {len(lines)} 行，{len(text)} 字符；表 {len(CREATE_ORDER)} 张，视图 {views}")
    if args.check:
        return
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print(f"已写入 {TARGET}")


def _refresh_procedure(name: str, base_name: str) -> str:
    return f"""CREATE DEFINER=`root`@`%` PROCEDURE `{name}`()
BEGIN
  DECLARE v_columns TEXT DEFAULT NULL;
  DECLARE v_branches LONGTEXT DEFAULT NULL;

  SET SESSION group_concat_max_len = 1048576;

  -- 以「当前最新的分表」作为列模板，避免把列名硬编码在存储过程里
  SELECT GROUP_CONCAT(CONCAT('`', COLUMN_NAME, '`') ORDER BY ORDINAL_POSITION)
    INTO v_columns
    FROM information_schema.COLUMNS
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = (SELECT MAX(TABLE_NAME) FROM information_schema.TABLES
                        WHERE TABLE_SCHEMA = DATABASE()
                          AND TABLE_TYPE = 'BASE TABLE'
                          AND TABLE_NAME REGEXP '^{base_name}_[0-9]{{4}}$');

  SELECT GROUP_CONCAT(CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
                      ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
    INTO v_branches
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_TYPE = 'BASE TABLE'
     AND TABLE_NAME REGEXP '^{base_name}_[0-9]{{4}}$';

  IF v_columns IS NULL OR v_branches IS NULL THEN
    DROP VIEW IF EXISTS `{base_name}`;
  ELSE
    SET @view_ddl = CONCAT('CREATE OR REPLACE VIEW `{base_name}` AS ', v_branches);
    PREPARE stmt FROM @view_ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END"""


if __name__ == "__main__":
    main()
