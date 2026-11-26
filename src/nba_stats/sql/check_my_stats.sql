-- Active: 1795613038468@@192.168.5.85@3306@check_my_stats

CREATE DATABASE IF NOT EXISTS check_my_stats;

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
  PRIMARY KEY (`person_id`),
  KEY `idx_player_index_team_id` (`team_id`),
  CONSTRAINT `fk_player_index_team_background`
    FOREIGN KEY (`team_id`) REFERENCES `team_background` (`team_id`)
    ON UPDATE CASCADE ON DELETE SET NULL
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

-- 4. player_game_log
CREATE TABLE IF NOT EXISTS `player_game_log` (
  `season_id` VARCHAR(10) NOT NULL,
  `player_id` BIGINT UNSIGNED NOT NULL,
  `game_id` VARCHAR(20) NOT NULL,
  `game_date` DATE NOT NULL,
  `matchup` VARCHAR(20) NOT NULL,
  `wl` CHAR(1) DEFAULT NULL,
  `min` INT DEFAULT NULL,
  `fgm` INT DEFAULT NULL,
  `fga` INT DEFAULT NULL,
  `fg_pct` DECIMAL(5,3) DEFAULT NULL,
  `fg3m` INT DEFAULT NULL,
  `fg3a` INT DEFAULT NULL,
  `fg3_pct` DECIMAL(5,3) DEFAULT NULL,
  `ftm` INT DEFAULT NULL,
  `fta` INT DEFAULT NULL,
  `ft_pct` DECIMAL(5,3) DEFAULT NULL,
  `oreb` INT DEFAULT NULL,
  `dreb` INT DEFAULT NULL,
  `reb` INT DEFAULT NULL,
  `ast` INT DEFAULT NULL,
  `stl` INT DEFAULT NULL,
  `blk` INT DEFAULT NULL,
  `tov` INT DEFAULT NULL,
  `pf` INT DEFAULT NULL,
  `pts` INT DEFAULT NULL,
  `plus_minus` INT DEFAULT NULL,
  `video_available` TINYINT(1) DEFAULT NULL,
  PRIMARY KEY (`season_id`, `player_id`, `game_id`),
  KEY `idx_player_id` (`player_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4b. team_game_log
CREATE TABLE IF NOT EXISTS `team_game_log` (
  `team_id` BIGINT UNSIGNED NOT NULL,
  `game_id` VARCHAR(20) NOT NULL,
  `game_date` DATE NOT NULL,
  `matchup` VARCHAR(20) DEFAULT NULL,
  `wl` CHAR(1) DEFAULT NULL,
  `w` INT DEFAULT NULL,
  `l` INT DEFAULT NULL,
  `w_pct` DECIMAL(5,3) DEFAULT NULL,
  `min` INT DEFAULT NULL,
  `fgm` INT DEFAULT NULL,
  `fga` INT DEFAULT NULL,
  `fg_pct` DECIMAL(5,3) DEFAULT NULL,
  `fg3m` INT DEFAULT NULL,
  `fg3a` INT DEFAULT NULL,
  `fg3_pct` DECIMAL(5,3) DEFAULT NULL,
  `ftm` INT DEFAULT NULL,
  `fta` INT DEFAULT NULL,
  `ft_pct` DECIMAL(5,3) DEFAULT NULL,
  `oreb` INT DEFAULT NULL,
  `dreb` INT DEFAULT NULL,
  `reb` INT DEFAULT NULL,
  `ast` INT DEFAULT NULL,
  `stl` INT DEFAULT NULL,
  `blk` INT DEFAULT NULL,
  `tov` INT DEFAULT NULL,
  `pf` INT DEFAULT NULL,
  `pts` INT DEFAULT NULL,
  PRIMARY KEY (`team_id`, `game_id`),
  KEY `idx_team_game_log_team_id` (`team_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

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

