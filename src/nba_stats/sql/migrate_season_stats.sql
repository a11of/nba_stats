-- 赛季场均改造迁移脚本（适用于已有数据的库，不想重建整个 schema）
--
-- 改造要点：
--   1. 单场明细只保留 player_game_log / team_game_log（Base box score）；
--   2. Advanced / Misc / Scoring / Usage / Four Factors 改为赛季场均，
--      新建 player_season_stats / team_season_stats（PerGame，按季覆盖）；
--   3. 追踪数据从 league_dash_pt_stats 拆成 league_dash_player_stats /
--      league_dash_team_stats，并改为 PerGame；
--   4. shot_chart_detail 实体表改为按赛季分表 shot_chart_detail_{年份} + 汇总视图。
--
-- 执行顺序：
--   a. 运行本脚本；
--   b. 运行 `python main.py schema`（补齐新表、刷新视图）；
--   c. 运行 `python main.py season --season <当前赛季>`（回填赛季场均与出手明细）。
--
-- 说明：
--   * 被删除的高阶单场表可由赛季接口重新拉取，不再保留分表；
--   * shot_chart_detail 的历史数据会整体迁入 shot_chart_detail_2026。

USE check_my_stats;
SET NAMES utf8mb4;

-- ---------------------------------------------------------------------------
-- 工具：按「前缀_四位年份」删除分表
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `drop_table_shards`;
DELIMITER $$
CREATE PROCEDURE `drop_table_shards`(IN p_prefix VARCHAR(64))
BEGIN
  DECLARE v_done INT DEFAULT 0;
  DECLARE v_table VARCHAR(64);
  DECLARE cur CURSOR FOR
    SELECT TABLE_NAME
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP CONCAT('^', p_prefix, '_[0-9]{4}$')
     ORDER BY TABLE_NAME;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  OPEN cur;
  shard_loop: LOOP
    FETCH cur INTO v_table;
    IF v_done = 1 THEN
      LEAVE shard_loop;
    END IF;
    SET @ddl = CONCAT('DROP TABLE IF EXISTS `', v_table, '`');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END LOOP;
  CLOSE cur;
END$$
DELIMITER ;

-- ---------------------------------------------------------------------------
-- 1. 删除高阶单场表（含分表与视图）
-- ---------------------------------------------------------------------------
DROP VIEW IF EXISTS `player_game_log_advanced`;
DROP VIEW IF EXISTS `player_game_log_usage`;
DROP VIEW IF EXISTS `player_game_log_scoring`;
DROP VIEW IF EXISTS `player_game_log_misc`;

CALL drop_table_shards('player_game_log_advanced');
CALL drop_table_shards('player_game_log_usage');
CALL drop_table_shards('player_game_log_scoring');
CALL drop_table_shards('player_game_log_misc');

DROP TABLE IF EXISTS `team_game_log_advanced`;
DROP TABLE IF EXISTS `team_game_log_four_factors`;
DROP TABLE IF EXISTS `league_dash_pt_stats`;

-- ---------------------------------------------------------------------------
-- 2. shot_chart_detail：实体表 -> 按赛季分表 + 汇总视图
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `migrate_shot_chart_to_shards`;
DELIMITER $$
CREATE PROCEDURE `migrate_shot_chart_to_shards`()
BEGIN
  DECLARE v_is_base INT DEFAULT 0;
  DECLARE v_shard_exists INT DEFAULT 0;

  SELECT COUNT(*) INTO v_is_base
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = 'shot_chart_detail'
     AND TABLE_TYPE = 'BASE TABLE';

  IF v_is_base = 1 THEN
    SELECT COUNT(*) INTO v_shard_exists
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = 'shot_chart_detail_2026'
       AND TABLE_TYPE = 'BASE TABLE';

    IF v_shard_exists = 0 THEN
      RENAME TABLE `shot_chart_detail` TO `shot_chart_detail_2026`;
    ELSE
      INSERT INTO `shot_chart_detail_2026` SELECT * FROM `shot_chart_detail`;
      DROP TABLE `shot_chart_detail`;
    END IF;
  END IF;
END$$
DELIMITER ;

CALL migrate_shot_chart_to_shards();

-- ---------------------------------------------------------------------------
-- 2b. boxscore_matchups：实体表 -> 按赛季分表 + 汇总视图
--     对位数据只能由该接口整合得到，因此保留，但改为 boxscore_matchups_{年份}
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `migrate_matchups_to_shards`;
DELIMITER $$
CREATE PROCEDURE `migrate_matchups_to_shards`()
BEGIN
  DECLARE v_is_base INT DEFAULT 0;
  DECLARE v_shard_exists INT DEFAULT 0;
  DECLARE v_season VARCHAR(10);
  DECLARE v_target VARCHAR(64);

  SELECT COUNT(*) INTO v_is_base
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = 'boxscore_matchups'
     AND TABLE_TYPE = 'BASE TABLE';

  IF v_is_base = 1 THEN
    -- 按现有数据的 season_id 分流到对应年份分表
    CREATE TEMPORARY TABLE tmp_mu_seasons (season_id VARCHAR(10) PRIMARY KEY);
    INSERT IGNORE INTO tmp_mu_seasons (season_id)
      SELECT DISTINCT season_id FROM `boxscore_matchups` WHERE season_id IS NOT NULL;

    BEGIN
      DECLARE v_done INT DEFAULT 0;
      DECLARE cur CURSOR FOR SELECT season_id FROM tmp_mu_seasons;
      DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

      OPEN cur;
      mu_loop: LOOP
        FETCH cur INTO v_season;
        IF v_done = 1 THEN
          LEAVE mu_loop;
        END IF;
        SET v_target = CONCAT('boxscore_matchups_', SUBSTRING(v_season, 2));
        SET @ddl = CONCAT(
          'CREATE TABLE IF NOT EXISTS `', v_target,
          '` (', (
            SELECT GROUP_CONCAT(CONCAT('`', COLUMN_NAME, '` ', COLUMN_TYPE,
                                       IF(IS_NULLABLE = 'NO', ' NOT NULL', ' NULL'))
                                ORDER BY ORDINAL_POSITION SEPARATOR ', ')
              FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'boxscore_matchups'
               AND COLUMN_NAME NOT IN (
                 SELECT COLUMN_NAME FROM information_schema.STATISTICS
                  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'boxscore_matchups'
                    AND INDEX_NAME <> 'PRIMARY')
          ), ', PRIMARY KEY (`game_id`, `team_id`, `person_id_off`, `person_id_def`))'
        );
        PREPARE stmt FROM @ddl;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;

        SET @ins = CONCAT('INSERT IGNORE INTO `', v_target,
                          '` SELECT * FROM `boxscore_matchups` WHERE season_id = ?');
        SET @sid = v_season;
        PREPARE stmt FROM @ins;
        EXECUTE stmt USING @sid;
        DEALLOCATE PREPARE stmt;
      END LOOP;
      CLOSE cur;
    END;

    DROP TEMPORARY TABLE IF EXISTS tmp_mu_seasons;
    DROP TABLE `boxscore_matchups`;
  END IF;
END$$
DELIMITER ;

CALL migrate_matchups_to_shards();

-- ---------------------------------------------------------------------------
-- 3. 新建赛季场均 / 追踪数据表
-- ---------------------------------------------------------------------------
-- player_season_stats：球员赛季场均（Advanced / Misc / Scoring / Usage）
CREATE TABLE IF NOT EXISTS `player_season_stats` (
  `season_id` VARCHAR(10) NOT NULL,
  `measure_type` VARCHAR(20) NOT NULL,
  `season_type` VARCHAR(32) NULL,
  `player_id` BIGINT UNSIGNED NOT NULL,
  `player_name` VARCHAR(100) NULL,
  `team_id` BIGINT UNSIGNED NULL,
  `team_abbreviation` VARCHAR(10) NULL,
  `age` SMALLINT NULL,
  `gp` INT NULL,
  `w` INT NULL,
  `l` INT NULL,
  `w_pct` DOUBLE NULL,
  `min` DOUBLE NULL,
  `e_off_rating` DOUBLE NULL,
  `off_rating` DOUBLE NULL,
  `e_def_rating` DOUBLE NULL,
  `def_rating` DOUBLE NULL,
  `e_net_rating` DOUBLE NULL,
  `net_rating` DOUBLE NULL,
  `ast_pct` DOUBLE NULL,
  `ast_to` DOUBLE NULL,
  `ast_ratio` DOUBLE NULL,
  `oreb_pct` DOUBLE NULL,
  `dreb_pct` DOUBLE NULL,
  `reb_pct` DOUBLE NULL,
  `tm_tov_pct` DOUBLE NULL,
  `e_tov_pct` DOUBLE NULL,
  `efg_pct` DOUBLE NULL,
  `ts_pct` DOUBLE NULL,
  `usg_pct` DOUBLE NULL,
  `e_usg_pct` DOUBLE NULL,
  `e_pace` DOUBLE NULL,
  `pace` DOUBLE NULL,
  `pace_per40` DOUBLE NULL,
  `pie` DOUBLE NULL,
  `poss` DOUBLE NULL,
  `fgm` DOUBLE NULL,
  `fga` DOUBLE NULL,
  `fgm_pg` DOUBLE NULL,
  `fga_pg` DOUBLE NULL,
  `fg_pct` DOUBLE NULL,
  `pts_off_tov` DOUBLE NULL,
  `pts_2nd_chance` DOUBLE NULL,
  `pts_fb` DOUBLE NULL,
  `pts_paint` DOUBLE NULL,
  `opp_pts_off_tov` DOUBLE NULL,
  `opp_pts_2nd_chance` DOUBLE NULL,
  `opp_pts_fb` DOUBLE NULL,
  `opp_pts_paint` DOUBLE NULL,
  `blk` DOUBLE NULL,
  `blka` DOUBLE NULL,
  `pf` DOUBLE NULL,
  `pfd` DOUBLE NULL,
  `nba_fantasy_pts` DOUBLE NULL,
  `pct_fga_2pt` DOUBLE NULL,
  `pct_fga_3pt` DOUBLE NULL,
  `pct_pts_2pt` DOUBLE NULL,
  `pct_pts_2pt_mr` DOUBLE NULL,
  `pct_pts_3pt` DOUBLE NULL,
  `pct_pts_fb` DOUBLE NULL,
  `pct_pts_ft` DOUBLE NULL,
  `pct_pts_off_tov` DOUBLE NULL,
  `pct_pts_paint` DOUBLE NULL,
  `pct_ast_2pm` DOUBLE NULL,
  `pct_uast_2pm` DOUBLE NULL,
  `pct_ast_3pm` DOUBLE NULL,
  `pct_uast_3pm` DOUBLE NULL,
  `pct_ast_fgm` DOUBLE NULL,
  `pct_uast_fgm` DOUBLE NULL,
  `pct_fgm` DOUBLE NULL,
  `pct_fga` DOUBLE NULL,
  `pct_fg3m` DOUBLE NULL,
  `pct_fg3a` DOUBLE NULL,
  `pct_ftm` DOUBLE NULL,
  `pct_fta` DOUBLE NULL,
  `pct_oreb` DOUBLE NULL,
  `pct_dreb` DOUBLE NULL,
  `pct_reb` DOUBLE NULL,
  `pct_ast` DOUBLE NULL,
  `pct_tov` DOUBLE NULL,
  `pct_stl` DOUBLE NULL,
  `pct_blk` DOUBLE NULL,
  `pct_blka` DOUBLE NULL,
  `pct_pf` DOUBLE NULL,
  `pct_pfd` DOUBLE NULL,
  `pct_pts` DOUBLE NULL,
  PRIMARY KEY (`season_id`, `measure_type`, `player_id`),
  KEY `idx_player_season_stats_player` (`player_id`),
  KEY `idx_player_season_stats_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- team_season_stats：球队赛季场均（Advanced / Four Factors）
CREATE TABLE IF NOT EXISTS `team_season_stats` (
  `season_id` VARCHAR(10) NOT NULL,
  `measure_type` VARCHAR(20) NOT NULL,
  `season_type` VARCHAR(32) NULL,
  `team_id` BIGINT UNSIGNED NOT NULL,
  `team_name` VARCHAR(60) NULL,
  `gp` INT NULL,
  `w` INT NULL,
  `l` INT NULL,
  `w_pct` DOUBLE NULL,
  `min` DOUBLE NULL,
  `e_off_rating` DOUBLE NULL,
  `off_rating` DOUBLE NULL,
  `e_def_rating` DOUBLE NULL,
  `def_rating` DOUBLE NULL,
  `e_net_rating` DOUBLE NULL,
  `net_rating` DOUBLE NULL,
  `ast_pct` DOUBLE NULL,
  `ast_to` DOUBLE NULL,
  `ast_ratio` DOUBLE NULL,
  `oreb_pct` DOUBLE NULL,
  `dreb_pct` DOUBLE NULL,
  `reb_pct` DOUBLE NULL,
  `tm_tov_pct` DOUBLE NULL,
  `efg_pct` DOUBLE NULL,
  `ts_pct` DOUBLE NULL,
  `e_pace` DOUBLE NULL,
  `pace` DOUBLE NULL,
  `pace_per40` DOUBLE NULL,
  `poss` DOUBLE NULL,
  `pie` DOUBLE NULL,
  `fta_rate` DOUBLE NULL,
  `opp_efg_pct` DOUBLE NULL,
  `opp_fta_rate` DOUBLE NULL,
  `opp_tov_pct` DOUBLE NULL,
  `opp_oreb_pct` DOUBLE NULL,
  PRIMARY KEY (`season_id`, `measure_type`, `team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- league_dash_player_stats：球员赛季追踪（12 种 PtMeasureType，PerGame）
CREATE TABLE IF NOT EXISTS `league_dash_player_stats` (
  `season_id` VARCHAR(10) NOT NULL,
  `measure_type` VARCHAR(20) NOT NULL,
  `player_id` BIGINT UNSIGNED NOT NULL,
  `team_id` BIGINT UNSIGNED NULL,
  PRIMARY KEY (`season_id`, `measure_type`, `player_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- league_dash_team_stats：球队赛季追踪（列在首次同步时自动补齐）
CREATE TABLE IF NOT EXISTS `league_dash_team_stats` (
  `season_id` VARCHAR(10) NOT NULL,
  `measure_type` VARCHAR(20) NOT NULL,
  `team_id` BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (`season_id`, `measure_type`, `team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------------
-- 4. 清理临时过程并刷新视图
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS `drop_table_shards`;
DROP PROCEDURE IF EXISTS `migrate_shot_chart_to_shards`;
DROP PROCEDURE IF EXISTS `migrate_matchups_to_shards`;

-- shot_chart_detail 汇总视图（也可由 `python main.py schema` 刷新）
DROP VIEW IF EXISTS `shot_chart_detail`;
SET SESSION group_concat_max_len = 1048576;
SET @cols = '`season_id`, `grid_type`, `game_id`, `game_event_id`, `player_id`, `player_name`, `team_id`, `team_name`, `period`, `minutes_remaining`, `seconds_remaining`, `event_type`, `action_type`, `shot_type`, `shot_zone_basic`, `shot_zone_area`, `shot_zone_range`, `shot_distance`, `loc_x`, `loc_y`, `shot_attempted_flag`, `shot_made_flag`, `game_date`, `htm`, `vtm`';
SELECT GROUP_CONCAT(CONCAT('SELECT ', @cols, ' FROM `', TABLE_NAME, '`')
                    ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
  INTO @branches
  FROM information_schema.TABLES
 WHERE TABLE_SCHEMA = DATABASE()
   AND TABLE_TYPE = 'BASE TABLE'
   AND TABLE_NAME REGEXP '^shot_chart_detail_[0-9]{4}$';
SET @ddl = IF(@branches IS NULL, 'SELECT 1', CONCAT('CREATE VIEW `shot_chart_detail` AS ', @branches));
PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
