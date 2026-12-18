-- Active: 1795613038468@@192.168.5.85@3306@check_my_stats

CREATE DATABASE IF NOT EXISTS check_my_stats;
USE check_my_stats;

SET NAMES utf8mb4;

-- 1. team_background
CREATE TABLE IF NOT EXISTS `team_background` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `abbreviation` VARCHAR(10) DEFAULT NULL,
  `nickname` VARCHAR(50) DEFAULT NULL,
  `year_founded` SMALLINT DEFAULT NULL,
  `city` VARCHAR(50) DEFAULT NULL,
  `arena` VARCHAR(100) DEFAULT NULL,
  `arena_capacity` INT DEFAULT NULL,
  `owner` VARCHAR(100) DEFAULT NULL,
  `general_manager` VARCHAR(100) DEFAULT NULL,
  `head_coach` VARCHAR(100) DEFAULT NULL,
  `d_league_affiliation` VARCHAR(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 2. player
CREATE TABLE IF NOT EXISTS `player` (
  `person_id` BIGINT UNSIGNED NOT NULL,
  `player_last_name` VARCHAR(100) DEFAULT NULL,
  `player_first_name` VARCHAR(100) DEFAULT NULL,
  `player_slug` VARCHAR(150) DEFAULT NULL,
  `team_id` BIGINT UNSIGNED DEFAULT NULL,
  `jersey_number` VARCHAR(10) DEFAULT NULL,
  `position` VARCHAR(10) DEFAULT NULL,
  `height` VARCHAR(10) DEFAULT NULL,
  `weight` SMALLINT UNSIGNED DEFAULT NULL,
  `college` VARCHAR(100) DEFAULT NULL,
  `country` VARCHAR(50) DEFAULT NULL,
  `draft_year` SMALLINT UNSIGNED DEFAULT NULL,
  `draft_round` TINYINT UNSIGNED DEFAULT NULL,
  `draft_number` SMALLINT UNSIGNED DEFAULT NULL,
  `from_year` SMALLINT UNSIGNED DEFAULT NULL,
  `to_year` SMALLINT UNSIGNED DEFAULT NULL,
  `stats_timeframe` VARCHAR(20) DEFAULT NULL,
  `supplemental_status` TINYINT(1) DEFAULT NULL,
  `birthdate` DATE DEFAULT NULL,
  PRIMARY KEY (`person_id`),
  KEY `idx_player_index_team_id` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 3. player_awards
CREATE TABLE IF NOT EXISTS `player_awards` (
  `award_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `player_id` BIGINT UNSIGNED NOT NULL,
  `first_name` VARCHAR(100) DEFAULT NULL,
  `last_name` VARCHAR(100) DEFAULT NULL,
  `team` VARCHAR(100) DEFAULT NULL,
  `description` VARCHAR(150) DEFAULT NULL,
  `all_nba_team_number` VARCHAR(10) DEFAULT NULL,
  `season` VARCHAR(10) DEFAULT NULL,
  `month` VARCHAR(20) DEFAULT NULL,
  `week` DATETIME DEFAULT NULL,
  `conference` VARCHAR(20) DEFAULT NULL,
  `type` VARCHAR(20) DEFAULT NULL,
  `subtype1` VARCHAR(50) DEFAULT NULL,
  `subtype2` VARCHAR(50) DEFAULT NULL,
  `subtype3` VARCHAR(50) DEFAULT NULL,
  PRIMARY KEY (`award_id`),
  KEY `idx_player_id` (`player_id`),
  KEY `idx_player_awards_description` (`description`),
  KEY `idx_player_awards_season` (`season`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4. player_game_log（按赛季年份水平分表）
-- 分表规则：season_id = {赛事类型}{4 位赛季年份}
--   赛事类型：1 季前赛、2 常规赛、3 全明星赛、4 季后赛
--   例：22026、42026 均归入 player_game_log_2026
-- 分表结构与原单表一致，保留 season_id 列区分同一年的赛事类型。
-- player_game_log 是汇总全部分表的只读视图；写入必须落到 player_game_log_{年份} 分表。
-- 以下存储过程与 player_game_log_shard.sql 保持同步。

DROP PROCEDURE IF EXISTS `create_player_game_log_shard`;
DELIMITER $$
CREATE PROCEDURE `create_player_game_log_shard`(IN p_year SMALLINT)
BEGIN
  IF p_year IS NULL OR p_year < 1900 OR p_year > 2100 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'player_game_log 分表年份必须在 1900-2100 之间';
  END IF;

  SET @pgl_shard_ddl = CONCAT(
    'CREATE TABLE IF NOT EXISTS `player_game_log_', p_year, '` (',
    '  `season_id` VARCHAR(10) NOT NULL,',
    '  `player_id` BIGINT UNSIGNED NOT NULL,',
    '  `game_id` VARCHAR(20) NOT NULL,',
    '  `game_date` DATE NOT NULL,',
    '  `matchup` VARCHAR(20) NOT NULL,',
    '  `wl` CHAR(1) DEFAULT NULL,',
    '  `min` INT DEFAULT NULL,',
    '  `fgm` INT DEFAULT NULL,',
    '  `fga` INT DEFAULT NULL,',
    '  `fg_pct` DECIMAL(5,3) DEFAULT NULL,',
    '  `fg3m` INT DEFAULT NULL,',
    '  `fg3a` INT DEFAULT NULL,',
    '  `fg3_pct` DECIMAL(5,3) DEFAULT NULL,',
    '  `ftm` INT DEFAULT NULL,',
    '  `fta` INT DEFAULT NULL,',
    '  `ft_pct` DECIMAL(5,3) DEFAULT NULL,',
    '  `oreb` INT DEFAULT NULL,',
    '  `dreb` INT DEFAULT NULL,',
    '  `reb` INT DEFAULT NULL,',
    '  `ast` INT DEFAULT NULL,',
    '  `stl` INT DEFAULT NULL,',
    '  `blk` INT DEFAULT NULL,',
    '  `tov` INT DEFAULT NULL,',
    '  `pf` INT DEFAULT NULL,',
    '  `pts` INT DEFAULT NULL,',
    '  `plus_minus` INT DEFAULT NULL,',
    '  `video_available` TINYINT(1) DEFAULT NULL,',
    '  PRIMARY KEY (`season_id`, `player_id`, `game_id`),',
    '  KEY `idx_player_id` (`player_id`)',
    ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
  );
  PREPARE pgl_stmt FROM @pgl_shard_ddl;
  EXECUTE pgl_stmt;
  DEALLOCATE PREPARE pgl_stmt;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `create_player_game_log_shards`;
DELIMITER $$
CREATE PROCEDURE `create_player_game_log_shards`(IN p_from_year SMALLINT, IN p_to_year SMALLINT)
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

DROP PROCEDURE IF EXISTS `refresh_player_game_log_view`;
DELIMITER $$
CREATE PROCEDURE `refresh_player_game_log_view`()
BEGIN
  DECLARE v_columns TEXT DEFAULT '`season_id`, `player_id`, `game_id`, `game_date`, `matchup`, `wl`, `min`, `fgm`, `fga`, `fg_pct`, `fg3m`, `fg3a`, `fg3_pct`, `ftm`, `fta`, `ft_pct`, `oreb`, `dreb`, `reb`, `ast`, `stl`, `blk`, `tov`, `pf`, `pts`, `plus_minus`, `video_available`';
  DECLARE v_branches LONGTEXT DEFAULT NULL;
  DECLARE v_is_base_table INT DEFAULT 0;

  -- 81 个分表分支拼接会超过 group_concat_max_len 默认值 1024
  SET SESSION group_concat_max_len = 1048576;

  SELECT COUNT(*) INTO v_is_base_table
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = 'player_game_log'
     AND TABLE_TYPE = 'BASE TABLE';

  -- 原单表尚未迁移时不覆盖同名表，避免误删数据
  IF v_is_base_table = 0 THEN
    SELECT GROUP_CONCAT(
             CONCAT('SELECT ', v_columns, ' FROM `', TABLE_NAME, '`')
             ORDER BY TABLE_NAME SEPARATOR ' UNION ALL '
           )
      INTO v_branches
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$';

    IF v_branches IS NULL THEN
      DROP VIEW IF EXISTS `player_game_log`;
    ELSE
      SET @pgl_view_ddl = CONCAT('CREATE OR REPLACE VIEW `player_game_log` AS ', v_branches);
      PREPARE pgl_stmt FROM @pgl_view_ddl;
      EXECUTE pgl_stmt;
      DEALLOCATE PREPARE pgl_stmt;
    END IF;
  END IF;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `drop_player_game_log_shards`;
DELIMITER $$
CREATE PROCEDURE `drop_player_game_log_shards`()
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

-- 初始化/补建 1946 至明年的分表，并刷新汇总视图
CALL create_player_game_log_shards(1946, YEAR(CURDATE()) + 1);

-- 4b. team_game_log（按赛季年份水平分表）
-- 分表规则与 player_game_log 相同：season_id = {赛事类型}{4 位赛季年份}，
-- 例 22026 / 42026 均归入 team_game_log_2026；team_game_log 是汇总视图。
-- 分表、视图与迁移过程统一由 team_game_log_shard.sql 创建，本文件不再建同名单表，
-- 避免后续 db.ShardedTable 因同名实体表而拒绝建立汇总视图。
-- 首次部署请执行：
--   source team_game_log_shard.sql;
--   CALL create_team_game_log_shards(1946, YEAR(CURDATE()) + 1);

-- 5. team_history
CREATE TABLE IF NOT EXISTS `team_history` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `city` VARCHAR(50) DEFAULT NULL,
  `nickname` VARCHAR(50) DEFAULT NULL,
  `year_founded` SMALLINT DEFAULT NULL,
  `year_active_till` SMALLINT DEFAULT NULL,
  PRIMARY KEY (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 6. team_social_sites
CREATE TABLE IF NOT EXISTS `team_social_sites` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `account_type` VARCHAR(30) NOT NULL,
  `website_link` VARCHAR(255) DEFAULT NULL,
  PRIMARY KEY (`team_id`, `account_type`),
  CONSTRAINT `fk_team_social_sites_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 7. team_awards_championships
CREATE TABLE IF NOT EXISTS `team_awards_championships` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `year_awarded` SMALLINT NOT NULL,
  `opposite_team` VARCHAR(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`, `year_awarded`),
  CONSTRAINT `fk_team_awards_championships_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 8. team_hof
CREATE TABLE IF NOT EXISTS `team_hof` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `team_id` BIGINT UNSIGNED NOT NULL,
  `player_id` BIGINT UNSIGNED DEFAULT NULL,
  `player` VARCHAR(100) DEFAULT NULL,
  `position` VARCHAR(32) DEFAULT NULL,
  `jersey` VARCHAR(10) DEFAULT NULL,
  `seasons_with_team` VARCHAR(100) DEFAULT NULL,
  `year` SMALLINT DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_team_id` (`team_id`),
  CONSTRAINT `fk_team_hof_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 9. team_retired
CREATE TABLE IF NOT EXISTS `team_retired` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `team_id` BIGINT UNSIGNED NOT NULL,
  `player_id` BIGINT UNSIGNED DEFAULT NULL,
  `player` VARCHAR(100) DEFAULT NULL,
  `position` VARCHAR(32) DEFAULT NULL,
  `jersey` VARCHAR(10) DEFAULT NULL,
  `seasons_with_team` VARCHAR(100) DEFAULT NULL,
  `year` SMALLINT DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `idx_team_id` (`team_id`),
  CONSTRAINT `fk_team_retired_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 10. team_awards_comm_cup（空结果集表）
CREATE TABLE IF NOT EXISTS `team_awards_comm_cup` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `year_awarded` SMALLINT NOT NULL,
  `opposite_team` VARCHAR(100) DEFAULT NULL,
  PRIMARY KEY (`team_id`, `year_awarded`),
  CONSTRAINT `fk_team_awards_comm_cup_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
-- 11. game_schedule（SeasonGames 结果集）
-- 日期时间字段存 DATETIME；game_date_time_beijing 为东八区（UTC+8）时间，由 gameDateTimeUTC 转换。
CREATE TABLE IF NOT EXISTS `game_schedule` (
  `league_id` VARCHAR(10) DEFAULT NULL,
  `season_year` VARCHAR(10) NOT NULL,
  `game_id` VARCHAR(20) NOT NULL,
  `game_date_est` DATETIME DEFAULT NULL,
  `game_time_est` DATETIME DEFAULT NULL,
  `game_date_time_est` DATETIME DEFAULT NULL,
  `game_date_utc` DATETIME DEFAULT NULL,
  `game_time_utc` DATETIME DEFAULT NULL,
  `game_date_time_utc` DATETIME DEFAULT NULL,
  `away_team_time` DATETIME DEFAULT NULL,
  `home_team_time` DATETIME DEFAULT NULL,
  `game_date_time_beijing` DATETIME DEFAULT NULL,
  `week_number` INT DEFAULT NULL,
  `home_team_id` BIGINT UNSIGNED DEFAULT NULL,
  `away_team_id` BIGINT UNSIGNED DEFAULT NULL,
  PRIMARY KEY (`game_id`),
  KEY `idx_game_schedule_home_team_id` (`home_team_id`),
  KEY `idx_game_schedule_away_team_id` (`away_team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

