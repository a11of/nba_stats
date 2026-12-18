-- 批量接口改造的增量迁移脚本（适用于已有数据、不希望重建库的场景）
--
-- 执行顺序：先跑本脚本，再跑 `python main.py schema`（创建新表与视图）。
-- 实际上 `python main.py schema` 本身就会完成下面所有 ALTER，二者等价；
-- 本脚本便于只用 SQL 客户端时操作。
--
-- 注意：本脚本只适用于 team_game_log 还是单表的旧库。执行 team_game_log_shard.sql
-- 迁移成「分表 + 汇总视图」后，team_game_log 不可 UPDATE，第 1、3 步会失败；
-- 分表化之前请先跑完本脚本。
--
-- 覆盖内容：
--   1. team_game_log 新增 blka / pfd / plus_minus / season_id / team_abbreviation / team_name
--   2. 全部 player_game_log_{年} 分表新增 team_id / blka / pfd / dd2 / td3 / nba_fantasy_pts
--   3. 历史数据回填：team_game_log.season_id、player_game_log.team_id
--
-- 说明：
--   * 新增列都允许 NULL，历史行保持空值，不影响既有查询；
--   * player_game_log.team_id 只能按 matchup 缩写关联当前 30 支球队，历史缩写
--     （如 NJN / SEA / VAN / NOH / WSB）无法匹配，会保持 NULL。

USE check_my_stats;
SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS add_column_if_missing;
DELIMITER $$
CREATE PROCEDURE add_column_if_missing(
  IN p_table VARCHAR(64),
  IN p_column VARCHAR(64),
  IN p_definition VARCHAR(200)
)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.COLUMNS
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = p_table
       AND COLUMN_NAME = p_column
  ) THEN
    SET @ddl = CONCAT('ALTER TABLE `', p_table, '` ADD COLUMN `', p_column, '` ', p_definition);
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

DROP PROCEDURE IF EXISTS add_index_if_missing;
DELIMITER $$
CREATE PROCEDURE add_index_if_missing(
  IN p_table VARCHAR(64),
  IN p_index VARCHAR(64),
  IN p_columns VARCHAR(200)
)
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.STATISTICS
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_NAME = p_table
       AND INDEX_NAME = p_index
  ) THEN
    SET @ddl = CONCAT('CREATE INDEX `', p_index, '` ON `', p_table, '` (', p_columns, ')');
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END IF;
END$$
DELIMITER ;

-- 1. team_game_log
CALL add_column_if_missing('team_game_log', 'blka', 'INT NULL');
CALL add_column_if_missing('team_game_log', 'pfd', 'INT NULL');
CALL add_column_if_missing('team_game_log', 'plus_minus', 'INT NULL');
CALL add_column_if_missing('team_game_log', 'season_id', 'VARCHAR(10) NULL');
CALL add_column_if_missing('team_game_log', 'team_abbreviation', 'VARCHAR(10) NULL');
CALL add_column_if_missing('team_game_log', 'team_name', 'VARCHAR(60) NULL');
CALL add_index_if_missing('team_game_log', 'idx_team_game_log_season_id', '`season_id`');

-- 2. player_game_log_{年} 分表
DROP PROCEDURE IF EXISTS add_batch_columns_to_player_shards;
DELIMITER $$
CREATE PROCEDURE add_batch_columns_to_player_shards()
BEGIN
  DECLARE v_done INT DEFAULT 0;
  DECLARE v_table VARCHAR(64);
  DECLARE cur CURSOR FOR
    SELECT TABLE_NAME
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$'
     ORDER BY TABLE_NAME;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  OPEN cur;
  shard_loop: LOOP
    FETCH cur INTO v_table;
    IF v_done = 1 THEN
      LEAVE shard_loop;
    END IF;
    CALL add_column_if_missing(v_table, 'team_id', 'BIGINT UNSIGNED NULL');
    CALL add_column_if_missing(v_table, 'blka', 'INT NULL');
    CALL add_column_if_missing(v_table, 'pfd', 'INT NULL');
    CALL add_column_if_missing(v_table, 'dd2', 'INT NULL');
    CALL add_column_if_missing(v_table, 'td3', 'INT NULL');
    CALL add_column_if_missing(v_table, 'nba_fantasy_pts', 'DECIMAL(8,2) NULL');
    CALL add_index_if_missing(v_table, 'idx_player_game_log_team_id', '`team_id`');
  END LOOP;
  CLOSE cur;
END$$
DELIMITER ;

CALL add_batch_columns_to_player_shards();

-- 3. 历史数据回填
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

DROP PROCEDURE IF EXISTS backfill_player_game_log_team_id;
DELIMITER $$
CREATE PROCEDURE backfill_player_game_log_team_id()
BEGIN
  DECLARE v_done INT DEFAULT 0;
  DECLARE v_table VARCHAR(64);
  DECLARE cur CURSOR FOR
    SELECT TABLE_NAME
      FROM information_schema.TABLES
     WHERE TABLE_SCHEMA = DATABASE()
       AND TABLE_TYPE = 'BASE TABLE'
       AND TABLE_NAME REGEXP '^player_game_log_[0-9]{4}$'
     ORDER BY TABLE_NAME;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  OPEN cur;
  shard_loop: LOOP
    FETCH cur INTO v_table;
    IF v_done = 1 THEN
      LEAVE shard_loop;
    END IF;
    SET @ddl = CONCAT(
      'UPDATE `', v_table, '` p ',
      'JOIN `team_background` b ON b.abbreviation = SUBSTRING_INDEX(p.matchup, '' '', 1) ',
      'SET p.team_id = b.team_id WHERE p.team_id IS NULL'
    );
    PREPARE stmt FROM @ddl;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;
  END LOOP;
  CLOSE cur;
END$$
DELIMITER ;

CALL backfill_player_game_log_team_id();

DROP PROCEDURE IF EXISTS add_column_if_missing;
DROP PROCEDURE IF EXISTS add_index_if_missing;
DROP PROCEDURE IF EXISTS add_batch_columns_to_player_shards;
DROP PROCEDURE IF EXISTS backfill_player_game_log_team_id;
