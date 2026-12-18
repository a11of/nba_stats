-- team_game_log 按赛季年份水平分表（存储过程 + 迁移）
--
-- 分表规则与 player_game_log 一致：season_id = {赛事类型}{4 位赛季年份}
--   赛事类型：1 季前赛、2 常规赛、3 全明星赛、4 季后赛
--   例：22026、42026 均归入 team_game_log_2026
-- 分表结构与原 team_game_log 一致，保留 season_id 列以区分同一年的赛事类型；
-- 主键为 (season_id, team_id, game_id)。
--
-- 本脚本只创建/重建存储过程，不会自动建表或迁移数据。按需执行：
--   1. 初始化或补建分表（区间含两端）：
--        CALL create_team_game_log_shards(1946, YEAR(CURDATE()) + 1);
--   2. 迁移原单表（校验行数后重命名为 team_game_log_legacy，并建立汇总视图）：
--        CALL migrate_team_game_log_to_shards();
--   3. 手动新增某年分表：
--        CALL create_team_game_log_shard(2028);
--        CALL refresh_team_game_log_view();
--   db.ShardedTable 首次写入新年份时会自动执行第 3 步的两个过程。
--
-- 注意：
--   * team_game_log 同名对象在迁移完成后是只读汇总视图（UNION ALL 全部分表），
--     写入必须落到 team_game_log_{年份} 分表；UPDATE 也要直接针对分表。
--   * 迁移复制使用显式列清单：历史库中 blka / pfd / plus_minus / season_id 等列是
--     后来 ALTER TABLE 追加的，物理列序与新分表不同，不能用 SELECT *。

USE check_my_stats;

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS `create_team_game_log_shard`;
DELIMITER $$
CREATE PROCEDURE `create_team_game_log_shard`(IN p_year SMALLINT)
BEGIN
  IF p_year IS NULL OR p_year < 1900 OR p_year > 2100 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'team_game_log 分表年份必须在 1900-2100 之间';
  END IF;

  SET @tgl_shard_ddl = CONCAT(
    'CREATE TABLE IF NOT EXISTS `team_game_log_', p_year, '` (',
    '  `team_id` BIGINT UNSIGNED NOT NULL,',
    '  `game_id` VARCHAR(20) NOT NULL,',
    '  `game_date` DATE NOT NULL,',
    '  `matchup` VARCHAR(40) DEFAULT NULL,',
    '  `wl` CHAR(1) DEFAULT NULL,',
    '  `w` INT DEFAULT NULL,',
    '  `l` INT DEFAULT NULL,',
    '  `w_pct` DECIMAL(5,3) DEFAULT NULL,',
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
    '  `blka` INT DEFAULT NULL,',
    '  `tov` INT DEFAULT NULL,',
    '  `pf` INT DEFAULT NULL,',
    '  `pfd` INT DEFAULT NULL,',
    '  `pts` INT DEFAULT NULL,',
    '  `plus_minus` INT DEFAULT NULL,',
    '  `season_type` VARCHAR(32) DEFAULT NULL,',
    '  `season_id` VARCHAR(10) NOT NULL,',
    '  `team_abbreviation` VARCHAR(10) DEFAULT NULL,',
    '  `team_name` VARCHAR(60) DEFAULT NULL,',
    '  PRIMARY KEY (`season_id`, `team_id`, `game_id`),',
    '  KEY `idx_team_game_log_team_id` (`team_id`)',
    ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4'
  );
  PREPARE tgl_stmt FROM @tgl_shard_ddl;
  EXECUTE tgl_stmt;
  DEALLOCATE PREPARE tgl_stmt;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `create_team_game_log_shards`;
DELIMITER $$
CREATE PROCEDURE `create_team_game_log_shards`(IN p_from_year SMALLINT, IN p_to_year SMALLINT)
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

DROP PROCEDURE IF EXISTS `refresh_team_game_log_view`;
DELIMITER $$
CREATE PROCEDURE `refresh_team_game_log_view`()
BEGIN
  DECLARE v_columns TEXT DEFAULT '`team_id`, `game_id`, `game_date`, `matchup`, `wl`, `w`, `l`, `w_pct`, `min`, `fgm`, `fga`, `fg_pct`, `fg3m`, `fg3a`, `fg3_pct`, `ftm`, `fta`, `ft_pct`, `oreb`, `dreb`, `reb`, `ast`, `stl`, `blk`, `blka`, `tov`, `pf`, `pfd`, `pts`, `plus_minus`, `season_type`, `season_id`, `team_abbreviation`, `team_name`';
  DECLARE v_branches LONGTEXT DEFAULT NULL;
  DECLARE v_is_base_table INT DEFAULT 0;

  SET SESSION group_concat_max_len = 1048576;

  SELECT COUNT(*) INTO v_is_base_table
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = 'team_game_log'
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
       AND TABLE_NAME REGEXP '^team_game_log_[0-9]{4}$';

    IF v_branches IS NULL THEN
      DROP VIEW IF EXISTS `team_game_log`;
    ELSE
      SET @tgl_view_ddl = CONCAT('CREATE OR REPLACE VIEW `team_game_log` AS ', v_branches);
      PREPARE tgl_stmt FROM @tgl_view_ddl;
      EXECUTE tgl_stmt;
      DEALLOCATE PREPARE tgl_stmt;
    END IF;
  END IF;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS `drop_team_game_log_shards`;
DELIMITER $$
CREATE PROCEDURE `drop_team_game_log_shards`()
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

DROP PROCEDURE IF EXISTS `migrate_team_game_log_to_shards`;
DELIMITER $$
CREATE PROCEDURE `migrate_team_game_log_to_shards`()
BEGIN
  DECLARE v_columns TEXT DEFAULT '`team_id`, `game_id`, `game_date`, `matchup`, `wl`, `w`, `l`, `w_pct`, `min`, `fgm`, `fga`, `fg_pct`, `fg3m`, `fg3a`, `fg3_pct`, `ftm`, `fta`, `ft_pct`, `oreb`, `dreb`, `reb`, `ast`, `stl`, `blk`, `blka`, `tov`, `pf`, `pfd`, `pts`, `plus_minus`, `season_type`, `season_id`, `team_abbreviation`, `team_name`';
  DECLARE v_season VARCHAR(10);
  DECLARE v_year SMALLINT;
  DECLARE v_src_count BIGINT DEFAULT 0;
  DECLARE v_dst_count BIGINT DEFAULT 0;
  DECLARE v_is_base_table INT DEFAULT 0;
  DECLARE v_legacy_exists INT DEFAULT 0;
  DECLARE v_done INT DEFAULT 0;

  -- 游标基于临时表，避免循环内 DDL 影响对原表的游标读取
  DECLARE cur CURSOR FOR
    SELECT season_id, src_count FROM tmp_tgl_seasons ORDER BY season_id;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  SELECT COUNT(*) INTO v_is_base_table
    FROM information_schema.TABLES
   WHERE TABLE_SCHEMA = DATABASE()
     AND TABLE_NAME = 'team_game_log'
     AND TABLE_TYPE = 'BASE TABLE';

  IF v_is_base_table = 0 THEN
    -- 已迁移或全新库，只刷新汇总视图
    CALL refresh_team_game_log_view();
  ELSE
    SELECT COUNT(*) INTO v_legacy_exists
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = 'team_game_log_legacy'
       AND TABLE_TYPE = 'BASE TABLE';
    IF v_legacy_exists > 0 THEN
      SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'team_game_log_legacy 已存在，无法重命名，请先确认备份表';
    END IF;

    -- season_id 既是分表键又是主键，迁移前必须先补齐
    UPDATE team_game_log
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
     WHERE season_id IS NULL;

    DROP TEMPORARY TABLE IF EXISTS tmp_tgl_seasons;
    CREATE TEMPORARY TABLE tmp_tgl_seasons (
      season_id VARCHAR(10) NOT NULL,
      src_count BIGINT NOT NULL,
      PRIMARY KEY (season_id)
    ) ENGINE=InnoDB;
    INSERT INTO tmp_tgl_seasons (season_id, src_count)
      SELECT season_id, COUNT(*) FROM team_game_log GROUP BY season_id;

    OPEN cur;
    tgl_migrate_loop: LOOP
      FETCH cur INTO v_season, v_src_count;
      IF v_done = 1 THEN
        LEAVE tgl_migrate_loop;
      END IF;

      IF v_season IS NULL OR v_season NOT REGEXP '^[1-4][0-9]{4}$' THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'team_game_log 中存在非法 season_id（应为 {1-4}{4 位年份}）';
      END IF;

      SET v_year = CAST(SUBSTRING(v_season, 2) AS UNSIGNED);
      CALL create_team_game_log_shard(v_year);

      SET @tgl_season = v_season;
      SET @tgl_copy_ddl = CONCAT(
        'INSERT IGNORE INTO `team_game_log_', v_year, '` (', v_columns, ') ',
        'SELECT ', v_columns, ' FROM `team_game_log` WHERE `season_id` = ?'
      );
      PREPARE tgl_stmt FROM @tgl_copy_ddl;
      EXECUTE tgl_stmt USING @tgl_season;
      DEALLOCATE PREPARE tgl_stmt;

      SET @tgl_count_ddl = CONCAT(
        'SELECT COUNT(*) INTO @tgl_dst FROM `team_game_log_', v_year,
        '` WHERE `season_id` = ?'
      );
      PREPARE tgl_stmt FROM @tgl_count_ddl;
      EXECUTE tgl_stmt USING @tgl_season;
      DEALLOCATE PREPARE tgl_stmt;
      SET v_dst_count = @tgl_dst;

      IF v_dst_count <> v_src_count THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'team_game_log 分表迁移行数校验失败';
      END IF;
    END LOOP;
    CLOSE cur;

    SET @tgl_rename_ddl = 'RENAME TABLE `team_game_log` TO `team_game_log_legacy`';
    PREPARE tgl_stmt FROM @tgl_rename_ddl;
    EXECUTE tgl_stmt;
    DEALLOCATE PREPARE tgl_stmt;

    SELECT COUNT(*) INTO v_src_count FROM team_game_log_legacy;
    CALL refresh_team_game_log_view();
    SELECT COUNT(*) INTO v_dst_count FROM team_game_log;
    IF v_dst_count <> v_src_count THEN
      SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'team_game_log 汇总视图行数与迁移前不一致';
    END IF;
  END IF;
END$$
DELIMITER ;

-- ---------------------------------------------------------------------------
-- 一次性执行示例（按需取消注释）
-- ---------------------------------------------------------------------------
-- CALL create_team_game_log_shards(1946, YEAR(CURDATE()) + 1);
-- CALL migrate_team_game_log_to_shards();
