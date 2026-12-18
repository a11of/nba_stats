-- 重建脚本：删除旧表并用 snake_case 命名重建
-- 注意：会清空这些表的数据；数据可由 main.py / dailyTask.py 从 nba_api 重新拉取
-- 在 check_my_stats 库上执行即可
--
-- 结构说明：
--   * 单场明细 player_game_log / team_game_log / shot_chart_detail /
--     boxscore_matchups 按赛季年份分表，同名对象是 UNION ALL 汇总视图；
--   * 其余表为「赛季单表」，每次同步覆盖当前值，不随赛季数膨胀。
--   * 分表由末尾的 CALL 初始化：player_game_log / team_game_log 会补齐 1946 起的全部年份；
--     shot_chart_detail / boxscore_matchups 只建模板年份（2026），
--     其它年份在首次写入时由 db.ShardedTable 自动建表，历史数据需重新同步。

USE check_my_stats;

SET NAMES utf8mb4;

-- ---------------------------------------------------------------------------
-- 分表维护存储过程
-- ---------------------------------------------------------------------------

DROP PROCEDURE IF EXISTS `create_player_game_log_shard`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `create_player_game_log_shard`(IN p_year SMALLINT)
BEGIN
  IF p_year IS NULL OR p_year < 1900 OR p_year > 2100 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'player_game_log 分表年份必须在 1900-2100 之间';
  END IF;

  SET @pgl_shard_ddl = CONCAT(
    'CREATE TABLE IF NOT EXISTS `player_game_log_', p_year, '` (',
    '  `season_id` varchar(10) NOT NULL,'
    '  `player_id` bigint unsigned NOT NULL,'
    '  `game_id` varchar(20) NOT NULL,'
    '  `game_date` date NOT NULL,'
    '  `matchup` varchar(20) NOT NULL,'
    '  `wl` char(1) DEFAULT NULL,'
    '  `min` int DEFAULT NULL,'
    '  `fgm` int DEFAULT NULL,'
    '  `fga` int DEFAULT NULL,'
    '  `fg_pct` decimal(5,3) DEFAULT NULL,'
    '  `fg3m` int DEFAULT NULL,'
    '  `fg3a` int DEFAULT NULL,'
    '  `fg3_pct` decimal(5,3) DEFAULT NULL,'
    '  `ftm` int DEFAULT NULL,'
    '  `fta` int DEFAULT NULL,'
    '  `ft_pct` decimal(5,3) DEFAULT NULL,'
    '  `oreb` int DEFAULT NULL,'
    '  `dreb` int DEFAULT NULL,'
    '  `reb` int DEFAULT NULL,'
    '  `ast` int DEFAULT NULL,'
    '  `stl` int DEFAULT NULL,'
    '  `blk` int DEFAULT NULL,'
    '  `tov` int DEFAULT NULL,'
    '  `pf` int DEFAULT NULL,'
    '  `pts` int DEFAULT NULL,'
    '  `plus_minus` int DEFAULT NULL,'
    '  `video_available` tinyint(1) DEFAULT NULL,'
    '  `team_id` bigint unsigned DEFAULT NULL,'
    '  `blka` int DEFAULT NULL,'
    '  `pfd` int DEFAULT NULL,'
    '  `dd2` int DEFAULT NULL,'
    '  `td3` int DEFAULT NULL,'
    '  `nba_fantasy_pts` decimal(8,2) DEFAULT NULL,'
    '  PRIMARY KEY (`season_id`,`player_id`,`game_id`),'
    '  KEY `idx_player_id` (`player_id`),'
    '  KEY `idx_player_game_log_team_id` (`team_id`)',
    ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
  );
  PREPARE stmt FROM @pgl_shard_ddl;
  EXECUTE stmt;
  DEALLOCATE PREPARE stmt;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `create_team_game_log_shard`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `create_team_game_log_shard`(IN p_year SMALLINT)
BEGIN
  IF p_year IS NULL OR p_year < 1900 OR p_year > 2100 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'team_game_log 分表年份必须在 1900-2100 之间';
  END IF;

  SET @tgl_shard_ddl = CONCAT(
    'CREATE TABLE IF NOT EXISTS `team_game_log_', p_year, '` (',
    '  `team_id` bigint unsigned NOT NULL,'
    '  `game_id` varchar(20) NOT NULL,'
    '  `game_date` date NOT NULL,'
    '  `matchup` varchar(40) DEFAULT NULL,'
    '  `wl` char(1) DEFAULT NULL,'
    '  `w` int DEFAULT NULL,'
    '  `l` int DEFAULT NULL,'
    '  `w_pct` decimal(5,3) DEFAULT NULL,'
    '  `min` int DEFAULT NULL,'
    '  `fgm` int DEFAULT NULL,'
    '  `fga` int DEFAULT NULL,'
    '  `fg_pct` decimal(5,3) DEFAULT NULL,'
    '  `fg3m` int DEFAULT NULL,'
    '  `fg3a` int DEFAULT NULL,'
    '  `fg3_pct` decimal(5,3) DEFAULT NULL,'
    '  `ftm` int DEFAULT NULL,'
    '  `fta` int DEFAULT NULL,'
    '  `ft_pct` decimal(5,3) DEFAULT NULL,'
    '  `oreb` int DEFAULT NULL,'
    '  `dreb` int DEFAULT NULL,'
    '  `reb` int DEFAULT NULL,'
    '  `ast` int DEFAULT NULL,'
    '  `stl` int DEFAULT NULL,'
    '  `blk` int DEFAULT NULL,'
    '  `blka` int DEFAULT NULL,'
    '  `tov` int DEFAULT NULL,'
    '  `pf` int DEFAULT NULL,'
    '  `pfd` int DEFAULT NULL,'
    '  `pts` int DEFAULT NULL,'
    '  `plus_minus` int DEFAULT NULL,'
    '  `season_type` varchar(32) DEFAULT NULL,'
    '  `season_id` varchar(10) NOT NULL,'
    '  `team_abbreviation` varchar(10) DEFAULT NULL,'
    '  `team_name` varchar(60) DEFAULT NULL,'
    '  PRIMARY KEY (`season_id`,`team_id`,`game_id`),'
    '  KEY `idx_team_game_log_team_id` (`team_id`)',
    ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
  );
  PREPARE stmt FROM @tgl_shard_ddl;
  EXECUTE stmt;
  DEALLOCATE PREPARE stmt;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `create_player_game_log_shards`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `create_player_game_log_shards`(IN p_from_year SMALLINT, IN p_to_year SMALLINT)
BEGIN
  DECLARE v_year SMALLINT;

  IF p_from_year IS NULL OR p_to_year IS NULL OR p_from_year > p_to_year THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = '分表年份区间非法：要求 p_from_year <= p_to_year';
  END IF;

  SET v_year = p_from_year;
  WHILE v_year <= p_to_year DO
    CALL create_player_game_log_shard(v_year);
    SET v_year = v_year + 1;
  END WHILE;

  CALL refresh_player_game_log_view();
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `drop_player_game_log_shards`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `drop_player_game_log_shards`()
BEGIN
  DECLARE v_table VARCHAR(64);
  DECLARE v_is_view INT DEFAULT 0;
  DECLARE v_is_base_table INT DEFAULT 0;
  DECLARE v_done INT DEFAULT 0;

  DECLARE cur CURSOR FOR
    SELECT TABLE_NAME
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$'
     ORDER BY TABLE_NAME;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  SELECT COUNT(*) INTO v_is_view
    FROM information_schema.VIEWS
   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'player_game_log';
  IF v_is_view > 0 THEN
    DROP VIEW `player_game_log`;
  ELSE
    -- 兼容尚未迁移的旧版单表
    SELECT COUNT(*) INTO v_is_base_table
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = 'player_game_log'
       AND TABLE_TYPE = 'BASE TABLE';
    IF v_is_base_table > 0 THEN
      DROP TABLE `player_game_log`;
    END IF;
  END IF;

  OPEN cur;
  pgl_drop_loop: LOOP
    FETCH cur INTO v_table;
    IF v_done = 1 THEN
      LEAVE pgl_drop_loop;
    END IF;

    SET @pgl_drop_ddl = CONCAT('DROP TABLE IF EXISTS `', v_table, '`');
    PREPARE pgl_stmt FROM @pgl_drop_ddl;
    EXECUTE pgl_stmt;
    DEALLOCATE PREPARE pgl_stmt;
  END LOOP;
  CLOSE cur;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `create_team_game_log_shards`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `create_team_game_log_shards`(IN p_from_year SMALLINT, IN p_to_year SMALLINT)
BEGIN
  DECLARE v_year SMALLINT;

  IF p_from_year IS NULL OR p_to_year IS NULL OR p_from_year > p_to_year THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = '分表年份区间非法：要求 p_from_year <= p_to_year';
  END IF;

  SET v_year = p_from_year;
  WHILE v_year <= p_to_year DO
    CALL create_team_game_log_shard(v_year);
    SET v_year = v_year + 1;
  END WHILE;

  CALL refresh_team_game_log_view();
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `drop_team_game_log_shards`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `drop_team_game_log_shards`()
BEGIN
  DECLARE v_table VARCHAR(64);
  DECLARE v_is_view INT DEFAULT 0;
  DECLARE v_is_base_table INT DEFAULT 0;
  DECLARE v_done INT DEFAULT 0;

  DECLARE cur CURSOR FOR
    SELECT TABLE_NAME
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP '^team_game_log_[0-9]{4}$'
     ORDER BY TABLE_NAME;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  SELECT COUNT(*) INTO v_is_view
    FROM information_schema.VIEWS
   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'team_game_log';
  IF v_is_view > 0 THEN
    DROP VIEW `team_game_log`;
  ELSE
    -- 兼容尚未迁移的旧版单表
    SELECT COUNT(*) INTO v_is_base_table
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = 'team_game_log'
       AND TABLE_TYPE = 'BASE TABLE';
    IF v_is_base_table > 0 THEN
      DROP TABLE `team_game_log`;
    END IF;
  END IF;

  OPEN cur;
  tgl_drop_loop: LOOP
    FETCH cur INTO v_table;
    IF v_done = 1 THEN
      LEAVE tgl_drop_loop;
    END IF;

    SET @tgl_drop_ddl = CONCAT('DROP TABLE IF EXISTS `', v_table, '`');
    PREPARE tgl_stmt FROM @tgl_drop_ddl;
    EXECUTE tgl_stmt;
    DEALLOCATE PREPARE tgl_stmt;
  END LOOP;
  CLOSE cur;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `refresh_player_game_log_view`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `refresh_player_game_log_view`()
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
                          AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$');

  SELECT GROUP_CONCAT(CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
                      ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
    INTO v_branches
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_TYPE = 'BASE TABLE'
     AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$';

  IF v_columns IS NULL OR v_branches IS NULL THEN
    DROP VIEW IF EXISTS `player_game_log`;
  ELSE
    SET @view_ddl = CONCAT('CREATE OR REPLACE VIEW `player_game_log` AS ', v_branches);
    PREPARE stmt FROM @view_ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END
$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `refresh_team_game_log_view`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `refresh_team_game_log_view`()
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
                          AND TABLE_NAME REGEXP '^team_game_log_[0-9]{4}$');

  SELECT GROUP_CONCAT(CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
                      ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
    INTO v_branches
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_TYPE = 'BASE TABLE'
     AND TABLE_NAME REGEXP '^team_game_log_[0-9]{4}$';

  IF v_columns IS NULL OR v_branches IS NULL THEN
    DROP VIEW IF EXISTS `team_game_log`;
  ELSE
    SET @view_ddl = CONCAT('CREATE OR REPLACE VIEW `team_game_log` AS ', v_branches);
    PREPARE stmt FROM @view_ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END
$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `refresh_shot_chart_detail_view`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `refresh_shot_chart_detail_view`()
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
                          AND TABLE_NAME REGEXP '^shot_chart_detail_[0-9]{4}$');

  SELECT GROUP_CONCAT(CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
                      ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
    INTO v_branches
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_TYPE = 'BASE TABLE'
     AND TABLE_NAME REGEXP '^shot_chart_detail_[0-9]{4}$';

  IF v_columns IS NULL OR v_branches IS NULL THEN
    DROP VIEW IF EXISTS `shot_chart_detail`;
  ELSE
    SET @view_ddl = CONCAT('CREATE OR REPLACE VIEW `shot_chart_detail` AS ', v_branches);
    PREPARE stmt FROM @view_ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END
$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `refresh_boxscore_matchups_view`;
DELIMITER $$
CREATE DEFINER=`root`@`%` PROCEDURE `refresh_boxscore_matchups_view`()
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
                          AND TABLE_NAME REGEXP '^boxscore_matchups_[0-9]{4}$');

  SELECT GROUP_CONCAT(CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
                      ORDER BY TABLE_NAME SEPARATOR ' UNION ALL ')
    INTO v_branches
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_TYPE = 'BASE TABLE'
     AND TABLE_NAME REGEXP '^boxscore_matchups_[0-9]{4}$';

  IF v_columns IS NULL OR v_branches IS NULL THEN
    DROP VIEW IF EXISTS `boxscore_matchups`;
  ELSE
    SET @view_ddl = CONCAT('CREATE OR REPLACE VIEW `boxscore_matchups` AS ', v_branches);
    PREPARE stmt FROM @view_ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END
$$
DELIMITER ;

SET FOREIGN_KEY_CHECKS = 0;

DROP VIEW IF EXISTS `boxscore_matchups`;
DROP VIEW IF EXISTS `player_game_log`;
DROP VIEW IF EXISTS `shot_chart_detail`;
DROP VIEW IF EXISTS `team_game_log`;

-- 全部年份的 player_game_log / team_game_log 分表由存储过程统一清理
CALL drop_player_game_log_shards();
CALL drop_team_game_log_shards();

DROP TABLE IF EXISTS `nba_season`;
DROP TABLE IF EXISTS `basketball_player_stats`;
DROP TABLE IF EXISTS `player_transaction`;
DROP TABLE IF EXISTS `team_transaction`;
DROP TABLE IF EXISTS `team_payroll`;
DROP TABLE IF EXISTS `player_contract`;
DROP TABLE IF EXISTS `team_injury_report`;
DROP TABLE IF EXISTS `salary_cap`;
DROP TABLE IF EXISTS `league_dash_team_stats`;
DROP TABLE IF EXISTS `league_dash_player_stats`;
DROP TABLE IF EXISTS `game_schedule`;
DROP TABLE IF EXISTS `boxscore_matchups_2026`;
DROP TABLE IF EXISTS `shot_chart_league_average`;
DROP TABLE IF EXISTS `shot_chart_detail_2026`;
DROP TABLE IF EXISTS `team_coach`;
DROP TABLE IF EXISTS `team_roster`;
DROP TABLE IF EXISTS `team_year`;
DROP TABLE IF EXISTS `team_lineup_stats`;
DROP TABLE IF EXISTS `player_on_off_stats`;
DROP TABLE IF EXISTS `player_gravity_stats`;
DROP TABLE IF EXISTS `player_hustle_stats`;
DROP TABLE IF EXISTS `player_shot_detail_stats`;
DROP TABLE IF EXISTS `player_shot_defense_stats`;
DROP TABLE IF EXISTS `player_clutch_stats`;
DROP TABLE IF EXISTS `team_hustle_stats`;
DROP TABLE IF EXISTS `team_shot_defense_stats`;
DROP TABLE IF EXISTS `team_play_type_stats`;
DROP TABLE IF EXISTS `player_play_type_stats`;
DROP TABLE IF EXISTS `team_season_stats`;
DROP TABLE IF EXISTS `player_season_stats`;
DROP TABLE IF EXISTS `team_awards_comm_cup`;
DROP TABLE IF EXISTS `team_retired`;
DROP TABLE IF EXISTS `team_hof`;
DROP TABLE IF EXISTS `team_awards_championships`;
DROP TABLE IF EXISTS `team_social_sites`;
DROP TABLE IF EXISTS `team_history`;
DROP TABLE IF EXISTS `player_awards`;
DROP TABLE IF EXISTS `player`;
DROP TABLE IF EXISTS `team_background`;
DROP TABLE IF EXISTS `shot_chart_detail_2025`;
DROP TABLE IF EXISTS `shot_chart_detail_2026`;
DROP TABLE IF EXISTS `boxscore_matchups_2026`;

SET FOREIGN_KEY_CHECKS = 1;

-- 1. 球队档案
CREATE TABLE `team_background` (
  `team_id` bigint unsigned NOT NULL,
  `abbreviation` varchar(10) DEFAULT NULL,
  `nickname` varchar(50) DEFAULT NULL,
  `year_founded` smallint DEFAULT NULL,
  `city` varchar(50) DEFAULT NULL,
  `arena` varchar(100) DEFAULT NULL,
  `arena_capacity` int DEFAULT NULL,
  `owner` varchar(100) DEFAULT NULL,
  `general_manager` varchar(100) DEFAULT NULL,
  `head_coach` varchar(100) DEFAULT NULL,
  `d_league_affiliation` varchar(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 2. 球员档案
CREATE TABLE `player` (
  `person_id` bigint unsigned NOT NULL,
  `player_last_name` varchar(100) DEFAULT NULL,
  `player_first_name` varchar(100) DEFAULT NULL,
  `player_slug` varchar(150) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `jersey_number` varchar(10) DEFAULT NULL,
  `position` varchar(36) DEFAULT NULL,
  `height` varchar(10) DEFAULT NULL,
  `weight` smallint unsigned DEFAULT NULL,
  `college` varchar(100) DEFAULT NULL,
  `country` varchar(50) DEFAULT NULL,
  `draft_year` smallint unsigned DEFAULT NULL,
  `draft_round` tinyint unsigned DEFAULT NULL,
  `draft_number` smallint unsigned DEFAULT NULL,
  `from_year` smallint unsigned DEFAULT NULL,
  `to_year` smallint unsigned DEFAULT NULL,
  `stats_timeframe` varchar(20) DEFAULT NULL,
  `supplemental_status` tinyint(1) DEFAULT NULL,
  `birthdate` date DEFAULT NULL,
  PRIMARY KEY (`person_id`),
  KEY `idx_player_index_team_id` (`team_id`),
  KEY `idx_player_team_id` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 3. 球员荣誉
CREATE TABLE `player_awards` (
  `award_id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `player_id` bigint unsigned NOT NULL,
  `first_name` varchar(100) DEFAULT NULL,
  `last_name` varchar(100) DEFAULT NULL,
  `team` varchar(100) DEFAULT NULL,
  `description` varchar(150) DEFAULT NULL,
  `all_nba_team_number` varchar(10) DEFAULT NULL,
  `season` varchar(10) DEFAULT NULL,
  `month` varchar(20) DEFAULT NULL,
  `week` datetime DEFAULT NULL,
  `conference` varchar(20) DEFAULT NULL,
  `type` varchar(20) DEFAULT NULL,
  `subtype1` varchar(50) DEFAULT NULL,
  `subtype2` varchar(50) DEFAULT NULL,
  `subtype3` varchar(50) DEFAULT NULL,
  PRIMARY KEY (`award_id`),
  KEY `idx_player_id` (`player_id`),
  KEY `idx_player_awards_description` (`description`),
  KEY `idx_player_awards_season` (`season`)
) ENGINE=InnoDB AUTO_INCREMENT=16239 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 4. 球队单场日志：按赛季分表，视图 team_game_log 由 refresh_team_game_log_view 建立

-- 5. 球队历史
CREATE TABLE `team_history` (
  `team_id` bigint unsigned NOT NULL,
  `city` varchar(50) DEFAULT NULL,
  `nickname` varchar(50) DEFAULT NULL,
  `year_founded` smallint NOT NULL,
  `year_active_till` smallint DEFAULT NULL,
  PRIMARY KEY (`team_id`,`year_founded`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 6. 球队社媒
CREATE TABLE `team_social_sites` (
  `team_id` bigint unsigned NOT NULL,
  `account_type` varchar(30) NOT NULL,
  `website_link` varchar(255) DEFAULT NULL,
  PRIMARY KEY (`team_id`,`account_type`),
  CONSTRAINT `fk_team_social_sites_team_background` FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 7. 球队冠军
CREATE TABLE `team_awards_championships` (
  `team_id` bigint unsigned NOT NULL,
  `year_awarded` smallint NOT NULL,
  `opposite_team` varchar(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`,`year_awarded`),
  CONSTRAINT `fk_team_awards_championships_team_background` FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 8. 球队名人堂
CREATE TABLE `team_hof` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `team_id` bigint unsigned NOT NULL,
  `player_id` bigint unsigned DEFAULT NULL,
  `player` varchar(100) DEFAULT NULL,
  `position` varchar(128) DEFAULT NULL,
  `jersey` varchar(10) DEFAULT NULL,
  `seasons_with_team` varchar(100) DEFAULT NULL,
  `year` smallint DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_team_id` (`team_id`),
  CONSTRAINT `fk_team_hof_team_background` FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=1606 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 9. 球队退役球衣
CREATE TABLE `team_retired` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `team_id` bigint unsigned NOT NULL,
  `player_id` bigint unsigned DEFAULT NULL,
  `player` varchar(100) DEFAULT NULL,
  `position` varchar(128) DEFAULT NULL,
  `jersey` varchar(10) DEFAULT NULL,
  `seasons_with_team` varchar(100) DEFAULT NULL,
  `year` smallint DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_team_id` (`team_id`),
  CONSTRAINT `fk_team_retired_team_background` FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB AUTO_INCREMENT=941 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 10. 球队季中锦标赛
CREATE TABLE `team_awards_comm_cup` (
  `team_id` bigint unsigned NOT NULL,
  `year_awarded` smallint NOT NULL,
  `opposite_team` varchar(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`,`year_awarded`),
  CONSTRAINT `fk_team_awards_comm_cup_team_background` FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 11. 球员赛季场均（LeagueDashPlayerStats，PerGame）
CREATE TABLE `player_season_stats` (
  `season_id` varchar(10) NOT NULL,
  `measure_type` varchar(20) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `w_pct` double DEFAULT NULL,
  `min` double DEFAULT NULL,
  `e_off_rating` double DEFAULT NULL,
  `off_rating` double DEFAULT NULL,
  `e_def_rating` double DEFAULT NULL,
  `def_rating` double DEFAULT NULL,
  `e_net_rating` double DEFAULT NULL,
  `net_rating` double DEFAULT NULL,
  `ast_pct` double DEFAULT NULL,
  `ast_to` double DEFAULT NULL,
  `ast_ratio` double DEFAULT NULL,
  `oreb_pct` double DEFAULT NULL,
  `dreb_pct` double DEFAULT NULL,
  `reb_pct` double DEFAULT NULL,
  `tm_tov_pct` double DEFAULT NULL,
  `e_tov_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `ts_pct` double DEFAULT NULL,
  `usg_pct` double DEFAULT NULL,
  `e_usg_pct` double DEFAULT NULL,
  `e_pace` double DEFAULT NULL,
  `pace` double DEFAULT NULL,
  `pace_per40` double DEFAULT NULL,
  `pie` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fgm_pg` double DEFAULT NULL,
  `fga_pg` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `pts_off_tov` double DEFAULT NULL,
  `pts_2nd_chance` double DEFAULT NULL,
  `pts_fb` double DEFAULT NULL,
  `pts_paint` double DEFAULT NULL,
  `opp_pts_off_tov` double DEFAULT NULL,
  `opp_pts_2nd_chance` double DEFAULT NULL,
  `opp_pts_fb` double DEFAULT NULL,
  `opp_pts_paint` double DEFAULT NULL,
  `blk` double DEFAULT NULL,
  `blka` double DEFAULT NULL,
  `pf` double DEFAULT NULL,
  `pfd` double DEFAULT NULL,
  `nba_fantasy_pts` double DEFAULT NULL,
  `pct_fga_2pt` double DEFAULT NULL,
  `pct_fga_3pt` double DEFAULT NULL,
  `pct_pts_2pt` double DEFAULT NULL,
  `pct_pts_2pt_mr` double DEFAULT NULL,
  `pct_pts_3pt` double DEFAULT NULL,
  `pct_pts_fb` double DEFAULT NULL,
  `pct_pts_ft` double DEFAULT NULL,
  `pct_pts_off_tov` double DEFAULT NULL,
  `pct_pts_paint` double DEFAULT NULL,
  `pct_ast_2pm` double DEFAULT NULL,
  `pct_uast_2pm` double DEFAULT NULL,
  `pct_ast_3pm` double DEFAULT NULL,
  `pct_uast_3pm` double DEFAULT NULL,
  `pct_ast_fgm` double DEFAULT NULL,
  `pct_uast_fgm` double DEFAULT NULL,
  `pct_fgm` double DEFAULT NULL,
  `pct_fga` double DEFAULT NULL,
  `pct_fg3m` double DEFAULT NULL,
  `pct_fg3a` double DEFAULT NULL,
  `pct_ftm` double DEFAULT NULL,
  `pct_fta` double DEFAULT NULL,
  `pct_oreb` double DEFAULT NULL,
  `pct_dreb` double DEFAULT NULL,
  `pct_reb` double DEFAULT NULL,
  `pct_ast` double DEFAULT NULL,
  `pct_tov` double DEFAULT NULL,
  `pct_stl` double DEFAULT NULL,
  `pct_blk` double DEFAULT NULL,
  `pct_blka` double DEFAULT NULL,
  `pct_pf` double DEFAULT NULL,
  `pct_pfd` double DEFAULT NULL,
  `pct_pts` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`measure_type`,`player_id`),
  KEY `idx_player_season_stats_player` (`player_id`),
  KEY `idx_player_season_stats_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 12. 球队赛季场均（LeagueDashTeamStats，PerGame）
CREATE TABLE `team_season_stats` (
  `season_id` varchar(10) NOT NULL,
  `measure_type` varchar(20) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `w_pct` double DEFAULT NULL,
  `min` double DEFAULT NULL,
  `e_off_rating` double DEFAULT NULL,
  `off_rating` double DEFAULT NULL,
  `e_def_rating` double DEFAULT NULL,
  `def_rating` double DEFAULT NULL,
  `e_net_rating` double DEFAULT NULL,
  `net_rating` double DEFAULT NULL,
  `ast_pct` double DEFAULT NULL,
  `ast_to` double DEFAULT NULL,
  `ast_ratio` double DEFAULT NULL,
  `oreb_pct` double DEFAULT NULL,
  `dreb_pct` double DEFAULT NULL,
  `reb_pct` double DEFAULT NULL,
  `tm_tov_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `ts_pct` double DEFAULT NULL,
  `e_pace` double DEFAULT NULL,
  `pace` double DEFAULT NULL,
  `pace_per40` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `pie` double DEFAULT NULL,
  `fta_rate` double DEFAULT NULL,
  `opp_efg_pct` double DEFAULT NULL,
  `opp_fta_rate` double DEFAULT NULL,
  `opp_tov_pct` double DEFAULT NULL,
  `opp_oreb_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`measure_type`,`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 13. 球员打法（SynergyPlayTypes 进攻 / 防守面对各打法，PerGame，赛季单表）
CREATE TABLE `player_play_type_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `play_type` varchar(30) NOT NULL,
  `type_grouping` varchar(20) NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `percentile` double DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `poss_pct` double DEFAULT NULL,
  `ppp` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `ft_poss_pct` double DEFAULT NULL,
  `tov_poss_pct` double DEFAULT NULL,
  `sf_poss_pct` double DEFAULT NULL,
  `plusone_poss_pct` double DEFAULT NULL,
  `score_poss_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `pts` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fgmx` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`type_grouping`,`play_type`,`player_id`,`team_id`),
  KEY `idx_player_play_type_player` (`player_id`),
  KEY `idx_player_play_type_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 13b. 球队打法（SynergyPlayTypes 进攻 / 防守面对各打法，PerGame，赛季单表）
CREATE TABLE `team_play_type_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `play_type` varchar(30) NOT NULL,
  `type_grouping` varchar(20) NOT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `percentile` double DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `poss_pct` double DEFAULT NULL,
  `ppp` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `ft_poss_pct` double DEFAULT NULL,
  `tov_poss_pct` double DEFAULT NULL,
  `sf_poss_pct` double DEFAULT NULL,
  `plusone_poss_pct` double DEFAULT NULL,
  `score_poss_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `pts` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fgmx` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`type_grouping`,`play_type`,`team_id`),
  KEY `idx_team_play_type_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 13c. 球队区域防守（LeagueDashTeamShotLocations Opponent/By Zone，PerGame）
CREATE TABLE `team_shot_defense_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `restricted_area_opp_fgm` double DEFAULT NULL,
  `restricted_area_opp_fga` double DEFAULT NULL,
  `restricted_area_opp_fg_pct` double DEFAULT NULL,
  `paint_non_ra_opp_fgm` double DEFAULT NULL,
  `paint_non_ra_opp_fga` double DEFAULT NULL,
  `paint_non_ra_opp_fg_pct` double DEFAULT NULL,
  `mid_range_opp_fgm` double DEFAULT NULL,
  `mid_range_opp_fga` double DEFAULT NULL,
  `mid_range_opp_fg_pct` double DEFAULT NULL,
  `left_corner_3_opp_fgm` double DEFAULT NULL,
  `left_corner_3_opp_fga` double DEFAULT NULL,
  `left_corner_3_opp_fg_pct` double DEFAULT NULL,
  `right_corner_3_opp_fgm` double DEFAULT NULL,
  `right_corner_3_opp_fga` double DEFAULT NULL,
  `right_corner_3_opp_fg_pct` double DEFAULT NULL,
  `above_the_break_3_opp_fgm` double DEFAULT NULL,
  `above_the_break_3_opp_fga` double DEFAULT NULL,
  `above_the_break_3_opp_fg_pct` double DEFAULT NULL,
  `backcourt_opp_fgm` double DEFAULT NULL,
  `backcourt_opp_fga` double DEFAULT NULL,
  `backcourt_opp_fg_pct` double DEFAULT NULL,
  `corner_3_opp_fgm` double DEFAULT NULL,
  `corner_3_opp_fga` double DEFAULT NULL,
  `corner_3_opp_fg_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`team_id`),
  KEY `idx_team_shot_defense_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 13d. 球队拼抢与掩护（LeagueHustleStatsTeam，PerGame）
CREATE TABLE `team_hustle_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `min` double DEFAULT NULL,
  `contested_shots` double DEFAULT NULL,
  `contested_shots_2pt` double DEFAULT NULL,
  `contested_shots_3pt` double DEFAULT NULL,
  `deflections` double DEFAULT NULL,
  `charges_drawn` double DEFAULT NULL,
  `screen_assists` double DEFAULT NULL,
  `screen_ast_pts` double DEFAULT NULL,
  `off_loose_balls_recovered` double DEFAULT NULL,
  `def_loose_balls_recovered` double DEFAULT NULL,
  `loose_balls_recovered` double DEFAULT NULL,
  `pct_loose_balls_recovered_off` double DEFAULT NULL,
  `pct_loose_balls_recovered_def` double DEFAULT NULL,
  `off_boxouts` double DEFAULT NULL,
  `def_boxouts` double DEFAULT NULL,
  `box_outs` double DEFAULT NULL,
  `pct_box_outs_off` double DEFAULT NULL,
  `pct_box_outs_def` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`team_id`),
  KEY `idx_team_hustle_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 14. 球员关键时刻（LeagueDashPlayerClutch，PerGame）
CREATE TABLE `player_clutch_stats` (
  `season_id` varchar(10) NOT NULL,
  `measure_type` varchar(20) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `clutch_time` varchar(30) NOT NULL,
  `point_diff` varchar(10) NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `w_pct` double DEFAULT NULL,
  `min` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `fg3m` double DEFAULT NULL,
  `fg3a` double DEFAULT NULL,
  `fg3_pct` double DEFAULT NULL,
  `ftm` double DEFAULT NULL,
  `fta` double DEFAULT NULL,
  `ft_pct` double DEFAULT NULL,
  `oreb` double DEFAULT NULL,
  `dreb` double DEFAULT NULL,
  `reb` double DEFAULT NULL,
  `ast` double DEFAULT NULL,
  `tov` double DEFAULT NULL,
  `stl` double DEFAULT NULL,
  `blk` double DEFAULT NULL,
  `blka` double DEFAULT NULL,
  `pf` double DEFAULT NULL,
  `pfd` double DEFAULT NULL,
  `pts` double DEFAULT NULL,
  `plus_minus` double DEFAULT NULL,
  `nba_fantasy_pts` double DEFAULT NULL,
  `dd2` double DEFAULT NULL,
  `td3` double DEFAULT NULL,
  `off_rating` double DEFAULT NULL,
  `def_rating` double DEFAULT NULL,
  `net_rating` double DEFAULT NULL,
  `e_off_rating` double DEFAULT NULL,
  `e_def_rating` double DEFAULT NULL,
  `e_net_rating` double DEFAULT NULL,
  `ast_pct` double DEFAULT NULL,
  `ast_to` double DEFAULT NULL,
  `ast_ratio` double DEFAULT NULL,
  `oreb_pct` double DEFAULT NULL,
  `dreb_pct` double DEFAULT NULL,
  `reb_pct` double DEFAULT NULL,
  `tm_tov_pct` double DEFAULT NULL,
  `e_tov_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `ts_pct` double DEFAULT NULL,
  `usg_pct` double DEFAULT NULL,
  `e_usg_pct` double DEFAULT NULL,
  `e_pace` double DEFAULT NULL,
  `pace` double DEFAULT NULL,
  `pace_per40` double DEFAULT NULL,
  `pie` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `fgm_pg` double DEFAULT NULL,
  `fga_pg` double DEFAULT NULL,
  `pts_off_tov` double DEFAULT NULL,
  `pts_2nd_chance` double DEFAULT NULL,
  `pts_fb` double DEFAULT NULL,
  `pts_paint` double DEFAULT NULL,
  `opp_pts_off_tov` double DEFAULT NULL,
  `opp_pts_2nd_chance` double DEFAULT NULL,
  `opp_pts_fb` double DEFAULT NULL,
  `opp_pts_paint` double DEFAULT NULL,
  `pct_fga_2pt` double DEFAULT NULL,
  `pct_fga_3pt` double DEFAULT NULL,
  `pct_pts_2pt` double DEFAULT NULL,
  `pct_pts_2pt_mr` double DEFAULT NULL,
  `pct_pts_3pt` double DEFAULT NULL,
  `pct_pts_fb` double DEFAULT NULL,
  `pct_pts_ft` double DEFAULT NULL,
  `pct_pts_off_tov` double DEFAULT NULL,
  `pct_pts_paint` double DEFAULT NULL,
  `pct_ast_2pm` double DEFAULT NULL,
  `pct_uast_2pm` double DEFAULT NULL,
  `pct_ast_3pm` double DEFAULT NULL,
  `pct_uast_3pm` double DEFAULT NULL,
  `pct_ast_fgm` double DEFAULT NULL,
  `pct_uast_fgm` double DEFAULT NULL,
  `pct_fgm` double DEFAULT NULL,
  `pct_fga` double DEFAULT NULL,
  `pct_fg3m` double DEFAULT NULL,
  `pct_fg3a` double DEFAULT NULL,
  `pct_ftm` double DEFAULT NULL,
  `pct_fta` double DEFAULT NULL,
  `pct_oreb` double DEFAULT NULL,
  `pct_dreb` double DEFAULT NULL,
  `pct_reb` double DEFAULT NULL,
  `pct_ast` double DEFAULT NULL,
  `pct_tov` double DEFAULT NULL,
  `pct_stl` double DEFAULT NULL,
  `pct_blk` double DEFAULT NULL,
  `pct_blka` double DEFAULT NULL,
  `pct_pf` double DEFAULT NULL,
  `pct_pfd` double DEFAULT NULL,
  `pct_pts` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`measure_type`,`clutch_time`,`point_diff`,`player_id`),
  KEY `idx_player_clutch_player` (`player_id`),
  KEY `idx_player_clutch_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 15. 防守降准（LeagueDashPtDefend，PerGame）
CREATE TABLE `player_shot_defense_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `defense_category` varchar(20) NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `position` varchar(10) DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `g` int DEFAULT NULL,
  `freq` double DEFAULT NULL,
  `d_fgm` double DEFAULT NULL,
  `d_fga` double DEFAULT NULL,
  `d_fg_pct` double DEFAULT NULL,
  `normal_fg_pct` double DEFAULT NULL,
  `pct_plusminus` double DEFAULT NULL,
  `fg3m` double DEFAULT NULL,
  `fg3a` double DEFAULT NULL,
  `fg3_pct` double DEFAULT NULL,
  `ns_fg3_pct` double DEFAULT NULL,
  `fg2m` double DEFAULT NULL,
  `fg2a` double DEFAULT NULL,
  `fg2_pct` double DEFAULT NULL,
  `ns_fg2_pct` double DEFAULT NULL,
  `fgm_lt_06` double DEFAULT NULL,
  `fga_lt_06` double DEFAULT NULL,
  `lt_06_pct` double DEFAULT NULL,
  `ns_lt_06_pct` double DEFAULT NULL,
  `fgm_lt_10` double DEFAULT NULL,
  `fga_lt_10` double DEFAULT NULL,
  `lt_10_pct` double DEFAULT NULL,
  `ns_lt_10_pct` double DEFAULT NULL,
  `fgm_gt_15` double DEFAULT NULL,
  `fga_gt_15` double DEFAULT NULL,
  `gt_15_pct` double DEFAULT NULL,
  `ns_gt_15_pct` double DEFAULT NULL,
  `plusminus` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`defense_category`,`player_id`),
  KEY `idx_player_shot_defense_player` (`player_id`),
  KEY `idx_player_shot_defense_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 16. 出手细化（LeagueDashPlayerPtShot，PerGame）
CREATE TABLE `player_shot_detail_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `category_group` varchar(30) NOT NULL,
  `category` varchar(40) NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `g` int DEFAULT NULL,
  `fga_frequency` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `fg2a_frequency` double DEFAULT NULL,
  `fg2m` double DEFAULT NULL,
  `fg2a` double DEFAULT NULL,
  `fg2_pct` double DEFAULT NULL,
  `fg3a_frequency` double DEFAULT NULL,
  `fg3m` double DEFAULT NULL,
  `fg3a` double DEFAULT NULL,
  `fg3_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`category_group`,`category`,`player_id`),
  KEY `idx_player_shot_detail_player` (`player_id`),
  KEY `idx_player_shot_detail_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 17. 拼抢与掩护（LeagueHustleStatsPlayer，PerGame）
CREATE TABLE `player_hustle_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `g` int DEFAULT NULL,
  `min` double DEFAULT NULL,
  `contested_shots` double DEFAULT NULL,
  `contested_shots_2pt` double DEFAULT NULL,
  `contested_shots_3pt` double DEFAULT NULL,
  `deflections` double DEFAULT NULL,
  `charges_drawn` double DEFAULT NULL,
  `screen_assists` double DEFAULT NULL,
  `screen_ast_pts` double DEFAULT NULL,
  `off_loose_balls_recovered` double DEFAULT NULL,
  `def_loose_balls_recovered` double DEFAULT NULL,
  `loose_balls_recovered` double DEFAULT NULL,
  `pct_loose_balls_recovered_off` double DEFAULT NULL,
  `pct_loose_balls_recovered_def` double DEFAULT NULL,
  `off_boxouts` double DEFAULT NULL,
  `def_boxouts` double DEFAULT NULL,
  `box_out_player_team_rebs` double DEFAULT NULL,
  `box_out_player_rebs` double DEFAULT NULL,
  `box_outs` double DEFAULT NULL,
  `pct_box_outs_off` double DEFAULT NULL,
  `pct_box_outs_def` double DEFAULT NULL,
  `pct_box_outs_team_reb` double DEFAULT NULL,
  `pct_box_outs_reb` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`player_id`),
  KEY `idx_player_hustle_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 18. 球员引力（GravityLeaders）
CREATE TABLE `player_gravity_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `player_id` bigint unsigned NOT NULL,
  `first_name` varchar(60) DEFAULT NULL,
  `last_name` varchar(60) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `team_city` varchar(60) DEFAULT NULL,
  `frames` bigint DEFAULT NULL,
  `gravity_score` double DEFAULT NULL,
  `avg_gravity_score` double DEFAULT NULL,
  `onball_perimeter_frames` bigint DEFAULT NULL,
  `onball_perimeter_gravity_score` double DEFAULT NULL,
  `avg_onball_perimeter_gravity_score` double DEFAULT NULL,
  `offball_perimeter_frames` bigint DEFAULT NULL,
  `offball_perimeter_gravity_score` double DEFAULT NULL,
  `avg_offball_perimeter_gravity_score` double DEFAULT NULL,
  `onball_interior_frames` bigint DEFAULT NULL,
  `onball_interior_gravity_score` double DEFAULT NULL,
  `avg_onball_interior_gravity_score` double DEFAULT NULL,
  `offball_interior_frames` bigint DEFAULT NULL,
  `offball_interior_gravity_score` double DEFAULT NULL,
  `avg_offball_interior_gravity_score` double DEFAULT NULL,
  `games_played` int DEFAULT NULL,
  `minutes` double DEFAULT NULL,
  `pts` double DEFAULT NULL,
  `reb` double DEFAULT NULL,
  `ast` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`player_id`),
  KEY `idx_player_gravity_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 19. 在场 / 不在场拆分（TeamPlayerOnOffDetails，逐队）
CREATE TABLE `player_on_off_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `court_status` varchar(3) NOT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `w_pct` double DEFAULT NULL,
  `min` double DEFAULT NULL,
  `fgm` double DEFAULT NULL,
  `fga` double DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  `fg3m` double DEFAULT NULL,
  `fg3a` double DEFAULT NULL,
  `fg3_pct` double DEFAULT NULL,
  `ftm` double DEFAULT NULL,
  `fta` double DEFAULT NULL,
  `ft_pct` double DEFAULT NULL,
  `oreb` double DEFAULT NULL,
  `dreb` double DEFAULT NULL,
  `reb` double DEFAULT NULL,
  `ast` double DEFAULT NULL,
  `tov` double DEFAULT NULL,
  `stl` double DEFAULT NULL,
  `blk` double DEFAULT NULL,
  `blka` double DEFAULT NULL,
  `pf` double DEFAULT NULL,
  `pfd` double DEFAULT NULL,
  `pts` double DEFAULT NULL,
  `plus_minus` double DEFAULT NULL,
  `min_total` double DEFAULT NULL,
  `e_off_rating` double DEFAULT NULL,
  `off_rating` double DEFAULT NULL,
  `e_def_rating` double DEFAULT NULL,
  `def_rating` double DEFAULT NULL,
  `e_net_rating` double DEFAULT NULL,
  `net_rating` double DEFAULT NULL,
  `ast_pct` double DEFAULT NULL,
  `ast_to` double DEFAULT NULL,
  `ast_ratio` double DEFAULT NULL,
  `oreb_pct` double DEFAULT NULL,
  `dreb_pct` double DEFAULT NULL,
  `reb_pct` double DEFAULT NULL,
  `tm_tov_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `ts_pct` double DEFAULT NULL,
  `e_pace` double DEFAULT NULL,
  `pace` double DEFAULT NULL,
  `pace_per40` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `pie` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`team_id`,`player_id`,`court_status`),
  KEY `idx_player_on_off_player` (`player_id`),
  KEY `idx_player_on_off_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 20. 阵容组合（TeamDashLineups + LeagueDashLineups）
CREATE TABLE `team_lineup_stats` (
  `season_id` varchar(10) NOT NULL,
  `season_type` varchar(32) NOT NULL,
  `group_quantity` smallint unsigned NOT NULL,
  `group_id` varchar(120) NOT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `group_name` varchar(300) DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `w_pct` double DEFAULT NULL,
  `min_total` double DEFAULT NULL,
  `sum_time_played` bigint DEFAULT NULL,
  `e_off_rating` double DEFAULT NULL,
  `off_rating` double DEFAULT NULL,
  `e_def_rating` double DEFAULT NULL,
  `def_rating` double DEFAULT NULL,
  `e_net_rating` double DEFAULT NULL,
  `net_rating` double DEFAULT NULL,
  `ast_pct` double DEFAULT NULL,
  `ast_to` double DEFAULT NULL,
  `ast_ratio` double DEFAULT NULL,
  `oreb_pct` double DEFAULT NULL,
  `dreb_pct` double DEFAULT NULL,
  `reb_pct` double DEFAULT NULL,
  `tm_tov_pct` double DEFAULT NULL,
  `efg_pct` double DEFAULT NULL,
  `ts_pct` double DEFAULT NULL,
  `e_pace` double DEFAULT NULL,
  `pace` double DEFAULT NULL,
  `pace_per40` double DEFAULT NULL,
  `poss` double DEFAULT NULL,
  `pie` double DEFAULT NULL,
  `lg_gp_rank` int DEFAULT NULL,
  `lg_w_rank` int DEFAULT NULL,
  `lg_l_rank` int DEFAULT NULL,
  `lg_w_pct_rank` int DEFAULT NULL,
  `lg_min_rank` int DEFAULT NULL,
  `lg_off_rating_rank` int DEFAULT NULL,
  `lg_def_rating_rank` int DEFAULT NULL,
  `lg_net_rating_rank` int DEFAULT NULL,
  `lg_ast_pct_rank` int DEFAULT NULL,
  `lg_ast_to_rank` int DEFAULT NULL,
  `lg_ast_ratio_rank` int DEFAULT NULL,
  `lg_oreb_pct_rank` int DEFAULT NULL,
  `lg_dreb_pct_rank` int DEFAULT NULL,
  `lg_reb_pct_rank` int DEFAULT NULL,
  `lg_tm_tov_pct_rank` int DEFAULT NULL,
  `lg_efg_pct_rank` int DEFAULT NULL,
  `lg_ts_pct_rank` int DEFAULT NULL,
  `lg_pace_rank` int DEFAULT NULL,
  `lg_pie_rank` int DEFAULT NULL,
  PRIMARY KEY (`season_id`,`season_type`,`group_quantity`,`group_id`),
  KEY `idx_lineup_team` (`team_id`,`group_quantity`),
  KEY `idx_lineup_net` (`net_rating`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 21. 球队存在年份
CREATE TABLE `team_year` (
  `team_id` bigint unsigned NOT NULL,
  `abbreviation` varchar(10) DEFAULT NULL,
  `min_year` smallint DEFAULT NULL,
  `max_year` smallint DEFAULT NULL,
  PRIMARY KEY (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 22. 球队名单
CREATE TABLE `team_roster` (
  `team_id` bigint unsigned NOT NULL,
  `season_year` varchar(10) NOT NULL,
  `league_id` varchar(10) DEFAULT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player` varchar(100) DEFAULT NULL,
  `nickname` varchar(60) DEFAULT NULL,
  `player_slug` varchar(150) DEFAULT NULL,
  `num` varchar(10) DEFAULT NULL,
  `position` varchar(20) DEFAULT NULL,
  `height` varchar(10) DEFAULT NULL,
  `weight` smallint unsigned DEFAULT NULL,
  `birth_date` date DEFAULT NULL,
  `age` smallint DEFAULT NULL,
  `exp` varchar(10) DEFAULT NULL,
  `school` varchar(100) DEFAULT NULL,
  `how_acquired` varchar(120) DEFAULT NULL,
  `supplemental_status` tinyint DEFAULT NULL,
  PRIMARY KEY (`team_id`,`season_year`,`player_id`),
  KEY `idx_team_roster_player_id` (`player_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 23. 球队教练组
CREATE TABLE `team_coach` (
  `team_id` bigint unsigned NOT NULL,
  `season_year` varchar(10) NOT NULL,
  `coach_id` bigint unsigned NOT NULL,
  `first_name` varchar(60) DEFAULT NULL,
  `last_name` varchar(60) DEFAULT NULL,
  `coach_name` varchar(120) DEFAULT NULL,
  `is_assistant` tinyint DEFAULT NULL,
  `coach_type` varchar(64) DEFAULT NULL,
  `sort_sequence` int DEFAULT NULL,
  `sub_sort_sequence` int DEFAULT NULL,
  PRIMARY KEY (`team_id`,`season_year`,`coach_id`),
  KEY `idx_team_coach_coach_id` (`coach_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 24. 出手明细模板（按赛季分表，视图 shot_chart_detail 汇总）
CREATE TABLE `shot_chart_detail_2026` (
  `season_id` varchar(10) DEFAULT NULL,
  `grid_type` varchar(20) DEFAULT NULL,
  `game_id` varchar(20) NOT NULL,
  `game_event_id` int NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `period` smallint DEFAULT NULL,
  `minutes_remaining` smallint DEFAULT NULL,
  `seconds_remaining` smallint DEFAULT NULL,
  `event_type` varchar(30) DEFAULT NULL,
  `action_type` varchar(60) DEFAULT NULL,
  `shot_type` varchar(30) DEFAULT NULL,
  `shot_zone_basic` varchar(40) DEFAULT NULL,
  `shot_zone_area` varchar(40) DEFAULT NULL,
  `shot_zone_range` varchar(40) DEFAULT NULL,
  `shot_distance` smallint DEFAULT NULL,
  `loc_x` smallint DEFAULT NULL,
  `loc_y` smallint DEFAULT NULL,
  `shot_attempted_flag` tinyint DEFAULT NULL,
  `shot_made_flag` tinyint DEFAULT NULL,
  `game_date` date DEFAULT NULL,
  `htm` varchar(5) DEFAULT NULL,
  `vtm` varchar(5) DEFAULT NULL,
  PRIMARY KEY (`game_id`,`game_event_id`,`player_id`),
  KEY `idx_shot_chart_season` (`season_id`),
  KEY `idx_shot_chart_player` (`player_id`),
  KEY `idx_shot_chart_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 25. 联盟各区域命中基准
CREATE TABLE `shot_chart_league_average` (
  `season_id` varchar(10) NOT NULL,
  `grid_type` varchar(20) NOT NULL,
  `shot_zone_basic` varchar(40) NOT NULL,
  `shot_zone_area` varchar(40) NOT NULL,
  `shot_zone_range` varchar(40) NOT NULL,
  `fga` int DEFAULT NULL,
  `fgm` int DEFAULT NULL,
  `fg_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`grid_type`,`shot_zone_basic`,`shot_zone_area`,`shot_zone_range`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 26. 球员对位模板（按赛季分表，视图 boxscore_matchups 汇总）
CREATE TABLE `boxscore_matchups_2026` (
  `season_id` varchar(10) DEFAULT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `game_id` varchar(20) NOT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_tricode` varchar(5) DEFAULT NULL,
  `person_id_off` bigint unsigned NOT NULL,
  `first_name_off` varchar(60) DEFAULT NULL,
  `family_name_off` varchar(60) DEFAULT NULL,
  `name_i_off` varchar(60) DEFAULT NULL,
  `player_slug_off` varchar(150) DEFAULT NULL,
  `jersey_num_off` varchar(10) DEFAULT NULL,
  `person_id_def` bigint unsigned NOT NULL,
  `first_name_def` varchar(60) DEFAULT NULL,
  `family_name_def` varchar(60) DEFAULT NULL,
  `name_i_def` varchar(60) DEFAULT NULL,
  `player_slug_def` varchar(150) DEFAULT NULL,
  `position_def` varchar(10) DEFAULT NULL,
  `comment_def` varchar(60) DEFAULT NULL,
  `jersey_num_def` varchar(10) DEFAULT NULL,
  `matchup_minutes` varchar(10) DEFAULT NULL,
  `matchup_seconds` int DEFAULT NULL,
  `matchup_minutes_sort` double DEFAULT NULL,
  `partial_possessions` double DEFAULT NULL,
  `percentage_defender_total_time` double DEFAULT NULL,
  `percentage_offensive_total_time` double DEFAULT NULL,
  `percentage_total_time_both_on` double DEFAULT NULL,
  `switches_on` int DEFAULT NULL,
  `player_points` int DEFAULT NULL,
  `team_points` int DEFAULT NULL,
  `matchup_assists` int DEFAULT NULL,
  `matchup_potential_assists` int DEFAULT NULL,
  `matchup_turnovers` int DEFAULT NULL,
  `matchup_blocks` int DEFAULT NULL,
  `matchup_field_goals_made` int DEFAULT NULL,
  `matchup_field_goals_attempted` int DEFAULT NULL,
  `matchup_field_goals_percentage` double DEFAULT NULL,
  `matchup_three_pointers_made` int DEFAULT NULL,
  `matchup_three_pointers_attempted` int DEFAULT NULL,
  `matchup_three_pointers_percentage` double DEFAULT NULL,
  `help_blocks` int DEFAULT NULL,
  `help_field_goals_made` int DEFAULT NULL,
  `help_field_goals_attempted` int DEFAULT NULL,
  `help_field_goals_percentage` double DEFAULT NULL,
  `matchup_free_throws_made` int DEFAULT NULL,
  `matchup_free_throws_attempted` int DEFAULT NULL,
  `shooting_fouls` int DEFAULT NULL,
  `home_team_id` bigint unsigned DEFAULT NULL,
  `away_team_id` bigint unsigned DEFAULT NULL,
  PRIMARY KEY (`game_id`,`team_id`,`person_id_off`,`person_id_def`),
  KEY `idx_boxscore_matchups_season` (`season_id`),
  KEY `idx_boxscore_matchups_off` (`person_id_off`),
  KEY `idx_boxscore_matchups_def` (`person_id_def`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 27. 全量赛程（ScheduleLeagueV2）
CREATE TABLE `game_schedule` (
  `league_id` varchar(10) DEFAULT NULL,
  `season_year` varchar(10) NOT NULL,
  `game_id` varchar(20) NOT NULL,
  `game_date_est` datetime DEFAULT NULL,
  `game_time_est` datetime DEFAULT NULL,
  `game_date_time_est` datetime DEFAULT NULL,
  `game_date_utc` datetime DEFAULT NULL,
  `game_time_utc` datetime DEFAULT NULL,
  `game_date_time_utc` datetime DEFAULT NULL,
  `away_team_time` datetime DEFAULT NULL,
  `home_team_time` datetime DEFAULT NULL,
  `game_date_time_beijing` datetime DEFAULT NULL,
  `week_number` int DEFAULT NULL,
  `home_team_id` bigint unsigned DEFAULT NULL,
  `away_team_id` bigint unsigned DEFAULT NULL,
  `game_code` varchar(30) DEFAULT NULL,
  `game_status` int DEFAULT NULL,
  `game_status_text` varchar(40) DEFAULT NULL,
  `game_label` varchar(40) DEFAULT NULL,
  `arena_name` varchar(100) DEFAULT NULL,
  `arena_city` varchar(60) DEFAULT NULL,
  `arena_state` varchar(20) DEFAULT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `season_id` varchar(10) DEFAULT NULL,
  `home_team_score` int DEFAULT NULL,
  `away_team_score` int DEFAULT NULL,
  `home_team_tricode` varchar(5) DEFAULT NULL,
  `away_team_tricode` varchar(5) DEFAULT NULL,
  PRIMARY KEY (`game_id`),
  KEY `idx_game_schedule_home_team_id` (`home_team_id`),
  KEY `idx_game_schedule_away_team_id` (`away_team_id`),
  KEY `idx_game_schedule_season` (`season_id`),
  KEY `idx_game_schedule_home_team` (`home_team_id`),
  KEY `idx_game_schedule_away_team` (`away_team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 28. 追踪数据（球员，列随 PtMeasureType 动态生成）
CREATE TABLE `league_dash_player_stats` (
  `season_id` varchar(10) NOT NULL,
  `measure_type` varchar(20) NOT NULL,
  `player_id` bigint unsigned NOT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `min` double DEFAULT NULL,
  `dist_feet` double DEFAULT NULL,
  `dist_miles` double DEFAULT NULL,
  `dist_miles_off` double DEFAULT NULL,
  `dist_miles_def` double DEFAULT NULL,
  `avg_speed` double DEFAULT NULL,
  `avg_speed_off` double DEFAULT NULL,
  `avg_speed_def` double DEFAULT NULL,
  `oreb` double DEFAULT NULL,
  `oreb_contest` double DEFAULT NULL,
  `oreb_uncontest` double DEFAULT NULL,
  `oreb_contest_pct` double DEFAULT NULL,
  `oreb_chances` double DEFAULT NULL,
  `oreb_chance_pct` double DEFAULT NULL,
  `oreb_chance_defer` double DEFAULT NULL,
  `oreb_chance_pct_adj` double DEFAULT NULL,
  `avg_oreb_dist` double DEFAULT NULL,
  `dreb` double DEFAULT NULL,
  `dreb_contest` double DEFAULT NULL,
  `dreb_uncontest` double DEFAULT NULL,
  `dreb_contest_pct` double DEFAULT NULL,
  `dreb_chances` double DEFAULT NULL,
  `dreb_chance_pct` double DEFAULT NULL,
  `dreb_chance_defer` double DEFAULT NULL,
  `dreb_chance_pct_adj` double DEFAULT NULL,
  `avg_dreb_dist` double DEFAULT NULL,
  `reb` double DEFAULT NULL,
  `reb_contest` double DEFAULT NULL,
  `reb_uncontest` double DEFAULT NULL,
  `reb_contest_pct` double DEFAULT NULL,
  `reb_chances` double DEFAULT NULL,
  `reb_chance_pct` double DEFAULT NULL,
  `reb_chance_defer` double DEFAULT NULL,
  `reb_chance_pct_adj` double DEFAULT NULL,
  `avg_reb_dist` double DEFAULT NULL,
  `points` double DEFAULT NULL,
  `touches` double DEFAULT NULL,
  `front_ct_touches` double DEFAULT NULL,
  `time_of_poss` double DEFAULT NULL,
  `avg_sec_per_touch` double DEFAULT NULL,
  `avg_drib_per_touch` double DEFAULT NULL,
  `pts_per_touch` double DEFAULT NULL,
  `elbow_touches` double DEFAULT NULL,
  `post_touches` double DEFAULT NULL,
  `paint_touches` double DEFAULT NULL,
  `pts_per_elbow_touch` double DEFAULT NULL,
  `pts_per_post_touch` double DEFAULT NULL,
  `pts_per_paint_touch` double DEFAULT NULL,
  `catch_shoot_fgm` double DEFAULT NULL,
  `catch_shoot_fga` double DEFAULT NULL,
  `catch_shoot_fg_pct` double DEFAULT NULL,
  `catch_shoot_pts` double DEFAULT NULL,
  `catch_shoot_fg3m` double DEFAULT NULL,
  `catch_shoot_fg3a` double DEFAULT NULL,
  `catch_shoot_fg3_pct` double DEFAULT NULL,
  `catch_shoot_efg_pct` double DEFAULT NULL,
  `pull_up_fgm` double DEFAULT NULL,
  `pull_up_fga` double DEFAULT NULL,
  `pull_up_fg_pct` double DEFAULT NULL,
  `pull_up_pts` double DEFAULT NULL,
  `pull_up_fg3m` double DEFAULT NULL,
  `pull_up_fg3a` double DEFAULT NULL,
  `pull_up_fg3_pct` double DEFAULT NULL,
  `pull_up_efg_pct` double DEFAULT NULL,
  `stl` double DEFAULT NULL,
  `blk` double DEFAULT NULL,
  `def_rim_fgm` double DEFAULT NULL,
  `def_rim_fga` double DEFAULT NULL,
  `def_rim_fg_pct` double DEFAULT NULL,
  `drives` double DEFAULT NULL,
  `drive_fgm` double DEFAULT NULL,
  `drive_fga` double DEFAULT NULL,
  `drive_fg_pct` double DEFAULT NULL,
  `drive_ftm` double DEFAULT NULL,
  `drive_fta` double DEFAULT NULL,
  `drive_ft_pct` double DEFAULT NULL,
  `drive_pts` double DEFAULT NULL,
  `drive_pts_pct` double DEFAULT NULL,
  `drive_passes` double DEFAULT NULL,
  `drive_passes_pct` double DEFAULT NULL,
  `drive_ast` double DEFAULT NULL,
  `drive_ast_pct` double DEFAULT NULL,
  `drive_tov` double DEFAULT NULL,
  `drive_tov_pct` double DEFAULT NULL,
  `drive_pf` double DEFAULT NULL,
  `drive_pf_pct` double DEFAULT NULL,
  `passes_made` double DEFAULT NULL,
  `passes_received` double DEFAULT NULL,
  `ast` double DEFAULT NULL,
  `ft_ast` double DEFAULT NULL,
  `secondary_ast` double DEFAULT NULL,
  `potential_ast` double DEFAULT NULL,
  `ast_points_created` double DEFAULT NULL,
  `ast_adj` double DEFAULT NULL,
  `ast_to_pass_pct` double DEFAULT NULL,
  `ast_to_pass_pct_adj` double DEFAULT NULL,
  `elbow_touch_fgm` double DEFAULT NULL,
  `elbow_touch_fga` double DEFAULT NULL,
  `elbow_touch_fg_pct` double DEFAULT NULL,
  `elbow_touch_ftm` double DEFAULT NULL,
  `elbow_touch_fta` double DEFAULT NULL,
  `elbow_touch_ft_pct` double DEFAULT NULL,
  `elbow_touch_pts` double DEFAULT NULL,
  `elbow_touch_passes` double DEFAULT NULL,
  `elbow_touch_ast` double DEFAULT NULL,
  `elbow_touch_ast_pct` double DEFAULT NULL,
  `elbow_touch_tov` double DEFAULT NULL,
  `elbow_touch_tov_pct` double DEFAULT NULL,
  `elbow_touch_fouls` double DEFAULT NULL,
  `elbow_touch_passes_pct` double DEFAULT NULL,
  `elbow_touch_fouls_pct` double DEFAULT NULL,
  `elbow_touch_pts_pct` double DEFAULT NULL,
  `post_touch_fgm` double DEFAULT NULL,
  `post_touch_fga` double DEFAULT NULL,
  `post_touch_fg_pct` double DEFAULT NULL,
  `post_touch_ftm` double DEFAULT NULL,
  `post_touch_fta` double DEFAULT NULL,
  `post_touch_ft_pct` double DEFAULT NULL,
  `post_touch_pts` double DEFAULT NULL,
  `post_touch_pts_pct` double DEFAULT NULL,
  `post_touch_passes` double DEFAULT NULL,
  `post_touch_passes_pct` double DEFAULT NULL,
  `post_touch_ast` double DEFAULT NULL,
  `post_touch_ast_pct` double DEFAULT NULL,
  `post_touch_tov` double DEFAULT NULL,
  `post_touch_tov_pct` double DEFAULT NULL,
  `post_touch_fouls` double DEFAULT NULL,
  `post_touch_fouls_pct` double DEFAULT NULL,
  `paint_touch_fgm` double DEFAULT NULL,
  `paint_touch_fga` double DEFAULT NULL,
  `paint_touch_fg_pct` double DEFAULT NULL,
  `paint_touch_ftm` double DEFAULT NULL,
  `paint_touch_fta` double DEFAULT NULL,
  `paint_touch_ft_pct` double DEFAULT NULL,
  `paint_touch_pts` double DEFAULT NULL,
  `paint_touch_pts_pct` double DEFAULT NULL,
  `paint_touch_passes` double DEFAULT NULL,
  `paint_touch_passes_pct` double DEFAULT NULL,
  `paint_touch_ast` double DEFAULT NULL,
  `paint_touch_ast_pct` double DEFAULT NULL,
  `paint_touch_tov` double DEFAULT NULL,
  `paint_touch_tov_pct` double DEFAULT NULL,
  `paint_touch_fouls` double DEFAULT NULL,
  `paint_touch_fouls_pct` double DEFAULT NULL,
  `eff_fg_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`measure_type`,`player_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 29. 追踪数据（球队，列随 PtMeasureType 动态生成）
CREATE TABLE `league_dash_team_stats` (
  `season_id` varchar(10) NOT NULL,
  `measure_type` varchar(20) NOT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `gp` int DEFAULT NULL,
  `w` int DEFAULT NULL,
  `l` int DEFAULT NULL,
  `min` double DEFAULT NULL,
  `dist_feet` double DEFAULT NULL,
  `dist_miles` double DEFAULT NULL,
  `dist_miles_off` double DEFAULT NULL,
  `dist_miles_def` double DEFAULT NULL,
  `avg_speed` double DEFAULT NULL,
  `avg_speed_off` double DEFAULT NULL,
  `avg_speed_def` double DEFAULT NULL,
  `oreb` double DEFAULT NULL,
  `oreb_contest` double DEFAULT NULL,
  `oreb_uncontest` double DEFAULT NULL,
  `oreb_contest_pct` double DEFAULT NULL,
  `oreb_chances` double DEFAULT NULL,
  `oreb_chance_pct` double DEFAULT NULL,
  `oreb_chance_defer` double DEFAULT NULL,
  `oreb_chance_pct_adj` double DEFAULT NULL,
  `avg_oreb_dist` double DEFAULT NULL,
  `dreb` double DEFAULT NULL,
  `dreb_contest` double DEFAULT NULL,
  `dreb_uncontest` double DEFAULT NULL,
  `dreb_contest_pct` double DEFAULT NULL,
  `dreb_chances` double DEFAULT NULL,
  `dreb_chance_pct` double DEFAULT NULL,
  `dreb_chance_defer` double DEFAULT NULL,
  `dreb_chance_pct_adj` double DEFAULT NULL,
  `avg_dreb_dist` double DEFAULT NULL,
  `reb` double DEFAULT NULL,
  `reb_contest` double DEFAULT NULL,
  `reb_uncontest` double DEFAULT NULL,
  `reb_contest_pct` double DEFAULT NULL,
  `reb_chances` double DEFAULT NULL,
  `reb_chance_pct` double DEFAULT NULL,
  `reb_chance_defer` double DEFAULT NULL,
  `reb_chance_pct_adj` double DEFAULT NULL,
  `avg_reb_dist` double DEFAULT NULL,
  `points` double DEFAULT NULL,
  `touches` double DEFAULT NULL,
  `front_ct_touches` double DEFAULT NULL,
  `time_of_poss` double DEFAULT NULL,
  `avg_sec_per_touch` double DEFAULT NULL,
  `avg_drib_per_touch` double DEFAULT NULL,
  `pts_per_touch` double DEFAULT NULL,
  `elbow_touches` double DEFAULT NULL,
  `post_touches` double DEFAULT NULL,
  `paint_touches` double DEFAULT NULL,
  `pts_per_elbow_touch` double DEFAULT NULL,
  `pts_per_post_touch` double DEFAULT NULL,
  `pts_per_paint_touch` double DEFAULT NULL,
  `catch_shoot_fgm` double DEFAULT NULL,
  `catch_shoot_fga` double DEFAULT NULL,
  `catch_shoot_fg_pct` double DEFAULT NULL,
  `catch_shoot_pts` double DEFAULT NULL,
  `catch_shoot_fg3m` double DEFAULT NULL,
  `catch_shoot_fg3a` double DEFAULT NULL,
  `catch_shoot_fg3_pct` double DEFAULT NULL,
  `catch_shoot_efg_pct` double DEFAULT NULL,
  `pull_up_fgm` double DEFAULT NULL,
  `pull_up_fga` double DEFAULT NULL,
  `pull_up_fg_pct` double DEFAULT NULL,
  `pull_up_pts` double DEFAULT NULL,
  `pull_up_fg3m` double DEFAULT NULL,
  `pull_up_fg3a` double DEFAULT NULL,
  `pull_up_fg3_pct` double DEFAULT NULL,
  `pull_up_efg_pct` double DEFAULT NULL,
  `stl` double DEFAULT NULL,
  `blk` double DEFAULT NULL,
  `def_rim_fgm` double DEFAULT NULL,
  `def_rim_fga` double DEFAULT NULL,
  `def_rim_fg_pct` double DEFAULT NULL,
  `drives` double DEFAULT NULL,
  `drive_fgm` double DEFAULT NULL,
  `drive_fga` double DEFAULT NULL,
  `drive_fg_pct` double DEFAULT NULL,
  `drive_ftm` double DEFAULT NULL,
  `drive_fta` double DEFAULT NULL,
  `drive_ft_pct` double DEFAULT NULL,
  `drive_pts` double DEFAULT NULL,
  `drive_pts_pct` double DEFAULT NULL,
  `drive_passes` double DEFAULT NULL,
  `drive_passes_pct` double DEFAULT NULL,
  `drive_ast` double DEFAULT NULL,
  `drive_ast_pct` double DEFAULT NULL,
  `drive_tov` double DEFAULT NULL,
  `drive_tov_pct` double DEFAULT NULL,
  `drive_pf` double DEFAULT NULL,
  `drive_pf_pct` double DEFAULT NULL,
  `passes_made` double DEFAULT NULL,
  `passes_received` double DEFAULT NULL,
  `ast` double DEFAULT NULL,
  `ft_ast` double DEFAULT NULL,
  `secondary_ast` double DEFAULT NULL,
  `potential_ast` double DEFAULT NULL,
  `ast_points_created` double DEFAULT NULL,
  `ast_adj` double DEFAULT NULL,
  `ast_to_pass_pct` double DEFAULT NULL,
  `ast_to_pass_pct_adj` double DEFAULT NULL,
  `elbow_touch_fgm` double DEFAULT NULL,
  `elbow_touch_fga` double DEFAULT NULL,
  `elbow_touch_fg_pct` double DEFAULT NULL,
  `elbow_touch_ftm` double DEFAULT NULL,
  `elbow_touch_fta` double DEFAULT NULL,
  `elbow_touch_ft_pct` double DEFAULT NULL,
  `elbow_touch_pts` double DEFAULT NULL,
  `elbow_touch_passes` double DEFAULT NULL,
  `elbow_touch_ast` double DEFAULT NULL,
  `elbow_touch_ast_pct` double DEFAULT NULL,
  `elbow_touch_tov` double DEFAULT NULL,
  `elbow_touch_tov_pct` double DEFAULT NULL,
  `elbow_touch_fouls` double DEFAULT NULL,
  `elbow_touch_passes_pct` double DEFAULT NULL,
  `elbow_touch_fouls_pct` double DEFAULT NULL,
  `elbow_touch_pts_pct` double DEFAULT NULL,
  `post_touch_fgm` double DEFAULT NULL,
  `post_touch_fga` double DEFAULT NULL,
  `post_touch_fg_pct` double DEFAULT NULL,
  `post_touch_ftm` double DEFAULT NULL,
  `post_touch_fta` double DEFAULT NULL,
  `post_touch_ft_pct` double DEFAULT NULL,
  `post_touch_pts` double DEFAULT NULL,
  `post_touch_pts_pct` double DEFAULT NULL,
  `post_touch_passes` double DEFAULT NULL,
  `post_touch_passes_pct` double DEFAULT NULL,
  `post_touch_ast` double DEFAULT NULL,
  `post_touch_ast_pct` double DEFAULT NULL,
  `post_touch_tov` double DEFAULT NULL,
  `post_touch_tov_pct` double DEFAULT NULL,
  `post_touch_fouls` double DEFAULT NULL,
  `post_touch_fouls_pct` double DEFAULT NULL,
  `paint_touch_fgm` double DEFAULT NULL,
  `paint_touch_fga` double DEFAULT NULL,
  `paint_touch_fg_pct` double DEFAULT NULL,
  `paint_touch_ftm` double DEFAULT NULL,
  `paint_touch_fta` double DEFAULT NULL,
  `paint_touch_ft_pct` double DEFAULT NULL,
  `paint_touch_pts` double DEFAULT NULL,
  `paint_touch_pts_pct` double DEFAULT NULL,
  `paint_touch_passes` double DEFAULT NULL,
  `paint_touch_passes_pct` double DEFAULT NULL,
  `paint_touch_ast` double DEFAULT NULL,
  `paint_touch_ast_pct` double DEFAULT NULL,
  `paint_touch_tov` double DEFAULT NULL,
  `paint_touch_tov_pct` double DEFAULT NULL,
  `paint_touch_fouls` double DEFAULT NULL,
  `paint_touch_fouls_pct` double DEFAULT NULL,
  `eff_fg_pct` double DEFAULT NULL,
  PRIMARY KEY (`season_id`,`measure_type`,`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 30. 工资帽阈值（人工维护）
CREATE TABLE `salary_cap` (
  `season_id` varchar(10) NOT NULL,
  `season_year` varchar(10) DEFAULT NULL,
  `salary_cap` bigint DEFAULT NULL,
  `luxury_tax_line` bigint DEFAULT NULL,
  `first_apron` bigint DEFAULT NULL,
  `second_apron` bigint DEFAULT NULL,
  `note` varchar(200) DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`season_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 31. 伤病名单每日快照（ESPN）
CREATE TABLE `team_injury_report` (
  `snapshot_date` date NOT NULL,
  `injury_id` varchar(20) NOT NULL,
  `season_id` varchar(10) DEFAULT NULL,
  `season_type` varchar(32) DEFAULT NULL,
  `player_id` bigint unsigned DEFAULT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `espn_athlete_id` varchar(20) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `position` varchar(10) DEFAULT NULL,
  `status` varchar(30) DEFAULT NULL,
  `injury_type` varchar(40) DEFAULT NULL,
  `injury_location` varchar(40) DEFAULT NULL,
  `injury_side` varchar(20) DEFAULT NULL,
  `injury_detail` varchar(60) DEFAULT NULL,
  `report_at` datetime DEFAULT NULL,
  `first_reported_date` date DEFAULT NULL,
  `report_date` date DEFAULT NULL,
  `expected_return_date` date DEFAULT NULL,
  `days_out` int DEFAULT NULL,
  `short_comment` text,
  `long_comment` text,
  `source` varchar(20) DEFAULT NULL,
  `fetched_at` datetime DEFAULT NULL,
  PRIMARY KEY (`snapshot_date`,`injury_id`),
  KEY `idx_team_injury_player` (`player_id`),
  KEY `idx_team_injury_team` (`team_id`),
  KEY `idx_team_injury_status` (`status`),
  KEY `idx_team_injury_return` (`expected_return_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 32. 球员薪资合同（ESPN）
CREATE TABLE `player_contract` (
  `season_id` varchar(10) NOT NULL,
  `season_year` varchar(10) DEFAULT NULL,
  `espn_athlete_id` varchar(20) NOT NULL,
  `player_id` bigint unsigned DEFAULT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `salary` bigint DEFAULT NULL,
  `is_current_season` tinyint DEFAULT NULL,
  `years_remaining` int DEFAULT NULL,
  `salary_remaining` bigint DEFAULT NULL,
  `bird_status` int DEFAULT NULL,
  `option_type` int DEFAULT NULL,
  `minimum_salary_exception` tinyint DEFAULT NULL,
  `trade_restriction` tinyint DEFAULT NULL,
  `trade_kicker_active` tinyint DEFAULT NULL,
  `trade_kicker_percentage` double DEFAULT NULL,
  `trade_kicker_value` bigint DEFAULT NULL,
  `trade_kicker_trade_value` bigint DEFAULT NULL,
  `incoming_trade_value` bigint DEFAULT NULL,
  `outgoing_trade_value` bigint DEFAULT NULL,
  `contract_active` tinyint DEFAULT NULL,
  `source` varchar(20) DEFAULT NULL,
  `fetched_at` datetime DEFAULT NULL,
  PRIMARY KEY (`season_id`,`espn_athlete_id`),
  KEY `idx_player_contract_player` (`player_id`),
  KEY `idx_player_contract_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 33. 球队薪资空间（由 player_contract 汇总）
CREATE TABLE `team_payroll` (
  `season_id` varchar(10) NOT NULL,
  `team_id` bigint unsigned NOT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `player_count` int DEFAULT NULL,
  `payroll` bigint DEFAULT NULL,
  `salary_cap` bigint DEFAULT NULL,
  `cap_space` bigint DEFAULT NULL,
  `luxury_tax_line` bigint DEFAULT NULL,
  `tax_space` bigint DEFAULT NULL,
  `first_apron` bigint DEFAULT NULL,
  `first_apron_space` bigint DEFAULT NULL,
  `second_apron` bigint DEFAULT NULL,
  `second_apron_space` bigint DEFAULT NULL,
  `updated_at` datetime DEFAULT NULL,
  PRIMARY KEY (`season_id`,`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 34. 交易 / 签约流水（ESPN）
CREATE TABLE `team_transaction` (
  `transaction_id` varchar(32) NOT NULL,
  `season_id` varchar(10) DEFAULT NULL,
  `season_year` varchar(10) DEFAULT NULL,
  `calendar_year` int DEFAULT NULL,
  `txn_at` datetime DEFAULT NULL,
  `txn_date` date DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `team_abbreviation` varchar(10) DEFAULT NULL,
  `team_name` varchar(60) DEFAULT NULL,
  `transaction_type` varchar(20) DEFAULT NULL,
  `description` text,
  `source` varchar(20) DEFAULT NULL,
  `fetched_at` datetime DEFAULT NULL,
  PRIMARY KEY (`transaction_id`),
  KEY `idx_team_transaction_date` (`txn_date`),
  KEY `idx_team_transaction_team` (`team_id`),
  KEY `idx_team_transaction_type` (`transaction_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 35. 球员级交易 / 签约流水（由 team_transaction 解析）
CREATE TABLE `player_transaction` (
  `transaction_id` varchar(32) NOT NULL,
  `person_id` bigint unsigned NOT NULL,
  `player_name` varchar(100) DEFAULT NULL,
  `event_type` varchar(20) NOT NULL,
  `direction` varchar(10) DEFAULT NULL,
  `event_seq` int DEFAULT NULL,
  `txn_date` date DEFAULT NULL,
  `season_id` varchar(10) DEFAULT NULL,
  `season_year` varchar(10) DEFAULT NULL,
  `team_id` bigint unsigned DEFAULT NULL,
  `from_team_id` bigint unsigned DEFAULT NULL,
  `to_team_id` bigint unsigned DEFAULT NULL,
  `transaction_type` varchar(20) DEFAULT NULL,
  `description` text,
  `source` varchar(20) DEFAULT NULL,
  `fetched_at` datetime DEFAULT NULL,
  PRIMARY KEY (`transaction_id`,`person_id`,`event_type`),
  KEY `idx_player_transaction_person` (`person_id`),
  KEY `idx_player_transaction_date` (`txn_date`),
  KEY `idx_player_transaction_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- 36. 历史遗留表（Kaggle 数据集导入）
CREATE TABLE `basketball_player_stats` (
  `ft_poss` int DEFAULT NULL,
  `pts` int DEFAULT NULL,
  `ftm` int DEFAULT NULL,
  `fta` int DEFAULT NULL,
  `stl` int DEFAULT NULL,
  `blk` int DEFAULT NULL,
  `tov` int DEFAULT NULL,
  `pf` int DEFAULT NULL,
  `drb` int DEFAULT NULL,
  `orb` int DEFAULT NULL,
  `blk_0_6` int DEFAULT NULL,
  `blk_to` int DEFAULT NULL,
  `tov_pass` int DEFAULT NULL,
  `tov_lost` int DEFAULT NULL,
  `stl_pass` int DEFAULT NULL,
  `astd_2p` int DEFAULT NULL,
  `astd_3p` int DEFAULT NULL,
  `astd_0_4` int DEFAULT NULL,
  `ast_0_4` int DEFAULT NULL,
  `ast_4_3p` int DEFAULT NULL,
  `ast_3p` int DEFAULT NULL,
  `and1` int DEFAULT NULL,
  `and1_0_4` int DEFAULT NULL,
  `and1_2p` int DEFAULT NULL,
  `blkd_0_4` int DEFAULT NULL,
  `blkd_4_3p` int DEFAULT NULL,
  `sf_c` int DEFAULT NULL,
  `pf_c` int DEFAULT NULL,
  `of_c` int DEFAULT NULL,
  `tf_c` int DEFAULT NULL,
  `of_flagrant` int DEFAULT NULL,
  `sf_d` int DEFAULT NULL,
  `fga_3p_dist` double DEFAULT NULL,
  `fga_4_3p_dist` double DEFAULT NULL,
  `fgm_0_4` int DEFAULT NULL,
  `fga_0_4` int DEFAULT NULL,
  `fgm_4_14` int DEFAULT NULL,
  `fga_4_14` int DEFAULT NULL,
  `fgm_14_3p` int DEFAULT NULL,
  `fga_14_3p` int DEFAULT NULL,
  `fgm_3p` int DEFAULT NULL,
  `fga_3p` int DEFAULT NULL,
  `fgm_c3` int DEFAULT NULL,
  `fga_c3` int DEFAULT NULL,
  `fgm_sb3` int DEFAULT NULL,
  `fga_sb3` int DEFAULT NULL,
  `fgm_dunk` int DEFAULT NULL,
  `fga_dunk` int DEFAULT NULL,
  `astd_dunk` int DEFAULT NULL,
  `fgm_alley` int DEFAULT NULL,
  `fga_alley` int DEFAULT NULL,
  `fgm_floating` int DEFAULT NULL,
  `fga_floating` int DEFAULT NULL,
  `astd_floating` int DEFAULT NULL,
  `nid` int NOT NULL,
  `gp` int DEFAULT NULL,
  `pid` varchar(28) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `tid` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `mp` int DEFAULT NULL,
  `ast` int DEFAULT NULL,
  `pbp_06_pf_d` int DEFAULT NULL,
  `p_m` int DEFAULT NULL,
  `oc_poss` int DEFAULT NULL,
  `sz` int DEFAULT NULL,
  `st` int DEFAULT NULL,
  `ldt` int DEFAULT NULL,
  `gpr` double DEFAULT NULL,
  `team_gp` int DEFAULT NULL,
  `clu_gp` int DEFAULT NULL,
  `clu_mp` int DEFAULT NULL,
  `clu_pts` int DEFAULT NULL,
  `clu_fgm` int DEFAULT NULL,
  `clu_fga` int DEFAULT NULL,
  `clu_fgm_1p` int DEFAULT NULL,
  `clu_fga_1p` int DEFAULT NULL,
  `clu_fgm_3p` int DEFAULT NULL,
  `clu_fga_3p` int DEFAULT NULL,
  `clu_oc_poss` int DEFAULT NULL,
  `age` int DEFAULT NULL,
  `ht` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `wt` int DEFAULT NULL,
  `pos` varchar(11) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `salary` int DEFAULT NULL,
  `tvs` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `pbp_06_of_d` int DEFAULT NULL,
  `tk_gp` int DEFAULT NULL,
  `tk_mp` int DEFAULT NULL,
  `tk_oc_poss` int DEFAULT NULL,
  `tk_poss` int DEFAULT NULL,
  `tk_tsa` int DEFAULT NULL,
  `tk_tov` int DEFAULT NULL,
  `tk_tov_pass` int DEFAULT NULL,
  `tk_ast_potential` int DEFAULT NULL,
  `tk_all_pts` int DEFAULT NULL,
  `tk_ast_potential_pts` int DEFAULT NULL,
  `tk_orb` int DEFAULT NULL,
  `tk_drb` int DEFAULT NULL,
  `tk_fga` int DEFAULT NULL,
  `tk_fgm_3p_0_2` int DEFAULT NULL,
  `tk_fga_3p_0_2` int DEFAULT NULL,
  `tk_fgm_3p_2_4` int DEFAULT NULL,
  `tk_fga_3p_2_4` int DEFAULT NULL,
  `tk_fgm_3p_4_6` int DEFAULT NULL,
  `tk_fga_3p_4_6` int DEFAULT NULL,
  `tk_fgm_3p_6` int DEFAULT NULL,
  `tk_fga_3p_6` int DEFAULT NULL,
  `tk_fgp_3p_expect` double DEFAULT NULL,
  `tk_fgp_3p_expect_diff` double DEFAULT NULL,
  `tk_fgm_2p_pu` int DEFAULT NULL,
  `tk_fga_2p_pu` int DEFAULT NULL,
  `tk_fgm_2p_cu` int DEFAULT NULL,
  `tk_fga_2p_cu` int DEFAULT NULL,
  `tk_fgm_3p_pu` int DEFAULT NULL,
  `tk_fga_3p_pu` int DEFAULT NULL,
  `tk_fgm_3p_cu` int DEFAULT NULL,
  `tk_fga_3p_cu` int DEFAULT NULL,
  `tk_front_ct_touches` int DEFAULT NULL,
  `tk_time_of_poss` double DEFAULT NULL,
  `tk_fga_dr` int DEFAULT NULL,
  `tk_orb_co` int DEFAULT NULL,
  `tk_orb_ch` int DEFAULT NULL,
  `tk_drb_co` int DEFAULT NULL,
  `tk_trb_co` int DEFAULT NULL,
  `tk_drb_ch` int DEFAULT NULL,
  `tk_orb_dist` double DEFAULT NULL,
  `tk_drb_dist` double DEFAULT NULL,
  `tk_trb_dist` double DEFAULT NULL,
  `tk_dd_fga_6` int DEFAULT NULL,
  `tk_dd_fgp_diff_6` double DEFAULT NULL,
  `tk_dd_fga_2p` int DEFAULT NULL,
  `tk_dd_fga_3p` int DEFAULT NULL,
  `tk_dd_fgp_diff_3p` double DEFAULT NULL,
  `tk_dd_fga_overall` int DEFAULT NULL,
  `tk_dd_fgp_diff_overall` double DEFAULT NULL,
  `tk_overall_r_ppp_p` double DEFAULT NULL,
  `tk_playmaking_r_ppp_p` double DEFAULT NULL,
  `tk_threat` double DEFAULT NULL,
  `tk_17_gp` int DEFAULT NULL,
  `tk_17_mp` int DEFAULT NULL,
  `tk_17_oc_poss` int DEFAULT NULL,
  `tk_17_sf_c` int DEFAULT NULL,
  `tk_17_deflection` int DEFAULT NULL,
  `tk_17_screen_ast` int DEFAULT NULL,
  `tk_17_loose_ball_rcv` int DEFAULT NULL,
  `tk_17_contested_shots` int DEFAULT NULL,
  `tk_17_ast_potential` int DEFAULT NULL,
  `tk_17_pt_pr_rm_poss` int DEFAULT NULL,
  `tk_18_gp` int DEFAULT NULL,
  `tk_18_mp` int DEFAULT NULL,
  `tk_18_oc_poss` int DEFAULT NULL,
  `tk_18_match_versatility` double DEFAULT NULL,
  `tk_18_match_difficulty` double DEFAULT NULL,
  `tk_18_match_defensive_player_difficulty` double DEFAULT NULL,
  `tk_18_match_defensive_player_versatility` double DEFAULT NULL,
  `tk_18_match_center` double DEFAULT NULL,
  `tk_18_match_big` double DEFAULT NULL,
  `tk_18_match_forward` double DEFAULT NULL,
  `tk_18_match_wing` double DEFAULT NULL,
  `tk_18_match_combo` double DEFAULT NULL,
  `tk_18_match_point` double DEFAULT NULL,
  `pt_gp` int DEFAULT NULL,
  `pt_mp` int DEFAULT NULL,
  `pt_oc_poss` int DEFAULT NULL,
  `pt_iso_poss` int DEFAULT NULL,
  `pt_iso_pts` int DEFAULT NULL,
  `pt_pu_poss` int DEFAULT NULL,
  `pt_pu_pts` int DEFAULT NULL,
  `pt_pr_bh_poss` int DEFAULT NULL,
  `pt_pr_bh_pts` int DEFAULT NULL,
  `pt_cut_poss` int DEFAULT NULL,
  `pt_cut_pts` int DEFAULT NULL,
  `pt_ho_poss` int DEFAULT NULL,
  `pt_ho_pts` int DEFAULT NULL,
  `pt_os_poss` int DEFAULT NULL,
  `pt_os_pts` int DEFAULT NULL,
  `pt_pr_rm_poss` int DEFAULT NULL,
  `pt_pr_rm_pts` int DEFAULT NULL,
  `pt_su_poss` int DEFAULT NULL,
  `pt_su_pts` int DEFAULT NULL,
  `pt_pb_poss` int DEFAULT NULL,
  `pt_pb_pts` int DEFAULT NULL,
  `pt_tr_poss` int DEFAULT NULL,
  `pt_tr_pts` int DEFAULT NULL,
  `pt_misc_poss` int DEFAULT NULL,
  `pt_misc_pts` int DEFAULT NULL,
  `pt_difficulty` double DEFAULT NULL,
  `pt_versatility` double DEFAULT NULL,
  `pt_volume` double DEFAULT NULL,
  `pt_efficiency` double DEFAULT NULL,
  `itg_26_gravity_p` double DEFAULT NULL,
  `itg_26_gravity_mp` int DEFAULT NULL,
  `itg_26_offball_perimeter_gravity_mp` int DEFAULT NULL,
  `itg_26_onball_perimeter_gravity_mp` int DEFAULT NULL,
  `itg_26_onball_interior_gravity_mp` int DEFAULT NULL,
  `itg_26_offball_interior_gravity_mp` int DEFAULT NULL,
  `itg_26_onball_gravity_mp` int DEFAULT NULL,
  `itg_26_offball_gravity_mp` int DEFAULT NULL,
  `itg_26_perimeter_gravity_mp` int DEFAULT NULL,
  `itg_26_interior_gravity_mp` int DEFAULT NULL,
  `itg_26_onball_perimeter_gravity_p` double DEFAULT NULL,
  `itg_26_offball_perimeter_gravity_p` double DEFAULT NULL,
  `itg_26_onball_interior_gravity_p` double DEFAULT NULL,
  `itg_26_offball_interior_gravity_p` double DEFAULT NULL,
  `itg_26_onball_gravity_p` double DEFAULT NULL,
  `itg_26_offball_gravity_p` double DEFAULT NULL,
  `itg_26_perimeter_gravity_p` double DEFAULT NULL,
  `itg_26_interior_gravity_p` double DEFAULT NULL,
  `itg_26_leverage_offense_p` double DEFAULT NULL,
  `itg_26_leverage_defense_p` double DEFAULT NULL,
  `itg_26_leverage_total_p` double DEFAULT NULL,
  `itg_26_leverage_shooting_p` double DEFAULT NULL,
  `itg_26_leverage_tov_p` double DEFAULT NULL,
  `itg_26_leverage_reb_p` double DEFAULT NULL,
  `itg_26_leverage_creation_p` double DEFAULT NULL,
  `itg_26_leverage_onballdef_p` double DEFAULT NULL,
  `me_o_epm` double DEFAULT NULL,
  `me_d_epm` double DEFAULT NULL,
  `me_epm` double DEFAULT NULL,
  `me_wins_epm` double DEFAULT NULL,
  `me_o_p_epm` double DEFAULT NULL,
  `me_d_p_epm` double DEFAULT NULL,
  `me_p_epm` double DEFAULT NULL,
  `me_o_dpm` double DEFAULT NULL,
  `me_d_dpm` double DEFAULT NULL,
  `me_dpm` double DEFAULT NULL,
  `me_o_rapm` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_d_rapm` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_rapm` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_o_lebron` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_d_lebron` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_lebron` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_wins_lebron` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `me_o_bpm` double DEFAULT NULL,
  `me_d_bpm` double DEFAULT NULL,
  `me_bpm` double DEFAULT NULL,
  `me_wins_bpm` double DEFAULT NULL,
  `epm_mp` int DEFAULT NULL,
  `lebron_mp` int DEFAULT NULL,
  `pbp_01_gp` int DEFAULT NULL,
  `pbp_01_oc_poss` int DEFAULT NULL,
  `pbp_01_mp` int DEFAULT NULL,
  `pbp_06_gp` int DEFAULT NULL,
  `pbp_06_oc_poss` int DEFAULT NULL,
  `pbp_06_mp` int DEFAULT NULL,
  `pbp_06_blk` int DEFAULT NULL,
  `pbp_06_blk_to` int DEFAULT NULL,
  `pbp_06_stl` int DEFAULT NULL,
  `pbp_06_pf_c` int DEFAULT NULL,
  `pbp_06_sf_c` int DEFAULT NULL,
  `pbp_08_gp` int DEFAULT NULL,
  `pbp_08_oc_poss` int DEFAULT NULL,
  `pbp_08_mp` int DEFAULT NULL,
  `pbp_19_gp` int DEFAULT NULL,
  `pbp_19_oc_poss` int DEFAULT NULL,
  `pbp_19_mp` int DEFAULT NULL,
  `pos_1_p` double DEFAULT NULL,
  `pos_2_p` double DEFAULT NULL,
  `pos_3_p` double DEFAULT NULL,
  `pos_4_p` double DEFAULT NULL,
  `pos_5_p` double DEFAULT NULL,
  `sal_market_fixed` int DEFAULT NULL,
  `surplus_value` int DEFAULT NULL,
  `spotrac_pid` int DEFAULT NULL,
  `rts_p` double DEFAULT NULL,
  `finishing_r_ppp_p` double DEFAULT NULL,
  `cty` varchar(26) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `d_y` int DEFAULT NULL,
  `d_n` int DEFAULT NULL,
  `b_y` int DEFAULT NULL,
  `nm` varchar(28) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `ws` varchar(11) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `f_y` int DEFAULT NULL,
  `t_y` int DEFAULT NULL,
  `atv` varchar(8) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `bbr_pid` varchar(13) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  `rapm` double DEFAULT NULL,
  `o_rapm` double DEFAULT NULL,
  `d_rapm` double DEFAULT NULL,
  `dpm` double DEFAULT NULL,
  `o_dpm` double DEFAULT NULL,
  `d_dpm` double DEFAULT NULL,
  `epm` double DEFAULT NULL,
  `o_epm` double DEFAULT NULL,
  `d_epm` double DEFAULT NULL,
  `awd_all_def_1` int DEFAULT NULL,
  `awd_all_def_2` int DEFAULT NULL,
  `awd_all_nba_1` int DEFAULT NULL,
  `awd_all_nba_2` int DEFAULT NULL,
  `awd_all_nba_3` int DEFAULT NULL,
  `awd_mvp` int DEFAULT NULL,
  `awd_dpoy` int DEFAULT NULL,
  `awd_fmvp` int DEFAULT NULL,
  PRIMARY KEY (`nid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 37. 历史遗留表（赛季元数据）
CREATE TABLE `nba_season` (
  `id` int NOT NULL COMMENT '赛季起始年份',
  `label` varchar(32) COLLATE utf8mb4_general_ci NOT NULL COMMENT '赛季显示名称',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='NBA赛季枚举';

-- 初始化：补齐 1946 至明年的 player_game_log / team_game_log 分表，并刷新汇总视图
CALL create_player_game_log_shards(1946, YEAR(CURDATE()) + 1);
CALL create_team_game_log_shards(1946, YEAR(CURDATE()) + 1);
CALL refresh_player_game_log_view();
CALL refresh_team_game_log_view();
CALL refresh_shot_chart_detail_view();
CALL refresh_boxscore_matchups_view();
