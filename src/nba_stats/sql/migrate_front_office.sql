-- 球队运营数据六张表（ESPN 公开 JSON 源，nba_api 不提供）
--
--   * team_injury_report  : 伤病名单每日快照（含预期复出日期）
--   * player_contract     : 球员薪资（按赛季的合同历史 + 当前合同细节）
--   * team_payroll        : 球队薪资空间（由 player_contract 汇总 + salary_cap 阈值）
--   * salary_cap          : 工资帽 / 奢侈税线 / 两道土豪线（人工维护）
--   * team_transaction    : 交易 / 签约流水（原文 + 关键词分类）
--   * player_transaction  : 球员级流水（从 team_transaction 描述解析，并用于回写 player.team_id）
--
-- 运行时由 `python main.py schema` 建表，数据由 `python main.py current` /
-- `injuries` / `salaries` / `transactions` 写入，本文件用于手工建库时对齐结构。

CREATE TABLE IF NOT EXISTS `salary_cap` (
  `season_id` VARCHAR(10) NOT NULL,
  `season_year` VARCHAR(10) NULL,
  `salary_cap` BIGINT NULL,
  `luxury_tax_line` BIGINT NULL,
  `first_apron` BIGINT NULL,
  `second_apron` BIGINT NULL,
  `note` VARCHAR(200) NULL,
  `updated_at` DATETIME NULL,
  PRIMARY KEY (`season_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `team_injury_report` (
  `snapshot_date` DATE NOT NULL,
  `injury_id` VARCHAR(20) NOT NULL,
  `season_id` VARCHAR(10) NULL,
  `season_type` VARCHAR(32) NULL,
  `player_id` BIGINT UNSIGNED NULL,
  `player_name` VARCHAR(100) NULL,
  `espn_athlete_id` VARCHAR(20) NULL,
  `team_id` BIGINT UNSIGNED NULL,
  `team_abbreviation` VARCHAR(10) NULL,
  `team_name` VARCHAR(60) NULL,
  `position` VARCHAR(10) NULL,
  `status` VARCHAR(30) NULL,
  `injury_type` VARCHAR(40) NULL,
  `injury_location` VARCHAR(40) NULL,
  `injury_side` VARCHAR(20) NULL,
  `injury_detail` VARCHAR(60) NULL,
  `report_at` DATETIME NULL,
  `first_reported_date` DATE NULL,
  `report_date` DATE NULL,
  `expected_return_date` DATE NULL,
  `days_out` INT NULL,
  `short_comment` TEXT NULL,
  `long_comment` TEXT NULL,
  `source` VARCHAR(20) NULL,
  `fetched_at` DATETIME NULL,
  PRIMARY KEY (`snapshot_date`, `injury_id`),
  KEY `idx_team_injury_player` (`player_id`),
  KEY `idx_team_injury_team` (`team_id`),
  KEY `idx_team_injury_status` (`status`),
  KEY `idx_team_injury_return` (`expected_return_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `player_contract` (
  `season_id` VARCHAR(10) NOT NULL,
  `season_year` VARCHAR(10) NULL,
  `espn_athlete_id` VARCHAR(20) NOT NULL,
  `player_id` BIGINT UNSIGNED NULL,
  `player_name` VARCHAR(100) NULL,
  `team_id` BIGINT UNSIGNED NULL,
  `team_abbreviation` VARCHAR(10) NULL,
  `team_name` VARCHAR(60) NULL,
  `salary` BIGINT NULL,
  `is_current_season` TINYINT NULL,
  `years_remaining` INT NULL,
  `salary_remaining` BIGINT NULL,
  `bird_status` INT NULL,
  `option_type` INT NULL,
  `minimum_salary_exception` TINYINT NULL,
  `trade_restriction` TINYINT NULL,
  `trade_kicker_active` TINYINT NULL,
  `trade_kicker_percentage` DOUBLE NULL,
  `trade_kicker_value` BIGINT NULL,
  `trade_kicker_trade_value` BIGINT NULL,
  `incoming_trade_value` BIGINT NULL,
  `outgoing_trade_value` BIGINT NULL,
  `contract_active` TINYINT NULL,
  `source` VARCHAR(20) NULL,
  `fetched_at` DATETIME NULL,
  PRIMARY KEY (`season_id`, `espn_athlete_id`),
  KEY `idx_player_contract_player` (`player_id`),
  KEY `idx_player_contract_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `team_payroll` (
  `season_id` VARCHAR(10) NOT NULL,
  `team_id` BIGINT UNSIGNED NOT NULL,
  `team_abbreviation` VARCHAR(10) NULL,
  `team_name` VARCHAR(60) NULL,
  `player_count` INT NULL,
  `payroll` BIGINT NULL,
  `salary_cap` BIGINT NULL,
  `cap_space` BIGINT NULL,
  `luxury_tax_line` BIGINT NULL,
  `tax_space` BIGINT NULL,
  `first_apron` BIGINT NULL,
  `first_apron_space` BIGINT NULL,
  `second_apron` BIGINT NULL,
  `second_apron_space` BIGINT NULL,
  `updated_at` DATETIME NULL,
  PRIMARY KEY (`season_id`, `team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `team_transaction` (
  `transaction_id` VARCHAR(32) NOT NULL,
  `season_id` VARCHAR(10) NULL,
  `season_year` VARCHAR(10) NULL,
  `calendar_year` INT NULL,
  `txn_at` DATETIME NULL,
  `txn_date` DATE NULL,
  `team_id` BIGINT UNSIGNED NULL,
  `team_abbreviation` VARCHAR(10) NULL,
  `team_name` VARCHAR(60) NULL,
  `transaction_type` VARCHAR(20) NULL,
  `description` TEXT NULL,
  `source` VARCHAR(20) NULL,
  `fetched_at` DATETIME NULL,
  PRIMARY KEY (`transaction_id`),
  KEY `idx_team_transaction_date` (`txn_date`),
  KEY `idx_team_transaction_team` (`team_id`),
  KEY `idx_team_transaction_type` (`transaction_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `player_transaction` (
  `transaction_id` VARCHAR(32) NOT NULL,
  `person_id` BIGINT UNSIGNED NOT NULL,
  `player_name` VARCHAR(100) NULL,
  `event_type` VARCHAR(20) NOT NULL,
  `direction` VARCHAR(10) NULL,
  `event_seq` INT NULL,
  `txn_date` DATE NULL,
  `season_id` VARCHAR(10) NULL,
  `season_year` VARCHAR(10) NULL,
  `team_id` BIGINT UNSIGNED NULL,
  `from_team_id` BIGINT UNSIGNED NULL,
  `to_team_id` BIGINT UNSIGNED NULL,
  `transaction_type` VARCHAR(20) NULL,
  `description` TEXT NULL,
  `source` VARCHAR(20) NULL,
  `fetched_at` DATETIME NULL,
  PRIMARY KEY (`transaction_id`, `person_id`, `event_type`),
  KEY `idx_player_transaction_person` (`person_id`),
  KEY `idx_player_transaction_date` (`txn_date`),
  KEY `idx_player_transaction_team` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
