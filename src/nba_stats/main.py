import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pymysql
import requests
from nba_api.stats.endpoints import playerindex, playergamelog, teamdetails, teamgamelog,scheduleleaguev2,playerawards,commonplayerinfo
from nba_api.stats.static import teams,players

# ---------------------------------------------------------------------------
# 列映射：列表元素为 (API 字段, 数据库字段)。API 字段为 None 时，值取自 fixed。
# ---------------------------------------------------------------------------

# team_background（TeamBackground 结果集，含 TEAM_ID）
TEAM_BACKGROUND_MAP = [
    ("TEAM_ID", "team_id"),
    ("ABBREVIATION", "abbreviation"),
    ("NICKNAME", "nickname"),
    ("YEARFOUNDED", "year_founded"),
    ("CITY", "city"),
    ("ARENA", "arena"),
    ("ARENACAPACITY", "arena_capacity"),
    ("OWNER", "owner"),
    ("GENERALMANAGER", "general_manager"),
    ("HEADCOACH", "head_coach"),
    ("DLEAGUEAFFILIATION", "d_league_affiliation"),
]
TEAM_BACKGROUND_INT_COLUMNS = {"team_id", "year_founded", "arena_capacity"}

# team_history（TeamHistory 结果集，含 TEAM_ID）
TEAM_HISTORY_MAP = [
    ("TEAM_ID", "team_id"),
    ("CITY", "city"),
    ("NICKNAME", "nickname"),
    ("YEARFOUNDED", "year_founded"),
    ("YEARACTIVETILL", "year_active_till"),
]
TEAM_HISTORY_INT_COLUMNS = {"team_id", "year_founded", "year_active_till"}

# team_social_sites（TeamSocialSites 结果集，行内无 TEAM_ID，需注入）
TEAM_SOCIAL_SITES_MAP = [
    (None, "team_id"),
    ("ACCOUNTTYPE", "account_type"),
    ("WEBSITE_LINK", "website_link"),
]
TEAM_SOCIAL_SITES_INT_COLUMNS = {"team_id"}

# team_awards_championships（TeamAwardsChampionships 结果集，行内无 TEAM_ID）
TEAM_AWARDS_CHAMPIONSHIPS_MAP = [
    (None, "team_id"),
    ("YEARAWARDED", "year_awarded"),
    ("OPPOSITETEAM", "opposite_team"),
]
TEAM_AWARDS_CHAMPIONSHIPS_INT_COLUMNS = {"team_id", "year_awarded"}

# team_hof（TeamHof 结果集，行内无 TEAM_ID）
TEAM_HOF_MAP = [
    (None, "team_id"),
    ("PLAYERID", "player_id"),
    ("PLAYER", "player"),
    ("POSITION", "position"),
    ("JERSEY", "jersey"),
    ("SEASONSWITHTEAM", "seasons_with_team"),
    ("YEAR", "year"),
]
TEAM_HOF_INT_COLUMNS = {"team_id", "player_id", "year"}

# team_retired（TeamRetired 结果集，行内无 TEAM_ID）
TEAM_RETIRED_MAP = TEAM_HOF_MAP
TEAM_RETIRED_INT_COLUMNS = TEAM_HOF_INT_COLUMNS

# team_awards_comm_cup（TeamAwardsCommCup 结果集，行内无 TEAM_ID，空结果集）
TEAM_AWARDS_COMM_CUP_MAP = [
    (None, "team_id"),
    ("YEARAWARDED", "year_awarded"),
    ("OPPOSITETEAM", "opposite_team"),
]
TEAM_AWARDS_COMM_CUP_INT_COLUMNS = {"team_id", "year_awarded"}
# commonplayerinfo（CommonPlayerInfo 结果集，含 PLAYER_ID）
CommonPlayerInfo_MAP = [
    ("PERSON_ID", "person_id"),
    ("LAST_NAME", "player_last_name"),
    ("FIRST_NAME", "player_first_name"),
    ("PLAYER_SLUG", "player_slug"),
    ("BIRTHDATE", "birthdate"),
    ("TEAM_ID", "team_id"),
    ("JERSEY_NUMBER", "jersey_number"),
    ("POSITION", "position"),
    ("HEIGHT", "height"),
    ("WEIGHT", "weight"),
    ("SCHOOL", "college"),
    ("COUNTRY", "country"),
    ("DRAFT_YEAR", "draft_year"),
    ("DRAFT_ROUND", "draft_round"),
    ("DRAFT_NUMBER", "draft_number"),
    ("FROM_YEAR", "from_year"),
    ("TO_YEAR", "to_year"),
]
CommonPlayerInfo_INT_COLUMNS = {
    "person_id",
    "team_id",
    "weight",
    "from_year",
    "to_year",
}
# player（PlayerIndex 结果集）
PLAYER_MAP = [
    ("PERSON_ID", "person_id"),
    ("PLAYER_LAST_NAME", "player_last_name"),
    ("PLAYER_FIRST_NAME", "player_first_name"),
    ("PLAYER_SLUG", "player_slug"),
    ("TEAM_ID", "team_id"),
    ("JERSEY_NUMBER", "jersey_number"),
    ("POSITION", "position"),
    ("HEIGHT", "height"),
    ("WEIGHT", "weight"),
    ("COLLEGE", "college"),
    ("COUNTRY", "country"),
    ("DRAFT_YEAR", "draft_year"),
    ("DRAFT_ROUND", "draft_round"),
    ("DRAFT_NUMBER", "draft_number"),
    ("FROM_YEAR", "from_year"),
    ("TO_YEAR", "to_year"),
    ("STATS_TIMEFRAME", "stats_timeframe"),
    ("SUPPLEMENTAL_STATUS", "supplemental_status"),
]
PLAYER_INT_COLUMNS = {
    "person_id",
    "team_id",
    "weight",
    "draft_year",
    "draft_round",
    "draft_number",
    "from_year",
    "to_year",
    "supplemental_status",
}

# player_game_log（PlayerGameLog 结果集，行内含 Player_ID / Game_ID）
PLAYER_GAME_LOG_MAP = [
    ("SEASON_ID", "season_id"),
    ("Player_ID", "player_id"),
    ("Game_ID", "game_id"),
    ("GAME_DATE", "game_date"),
    ("MATCHUP", "matchup"),
    ("WL", "wl"),
    ("MIN", "min"),
    ("FGM", "fgm"),
    ("FGA", "fga"),
    ("FG_PCT", "fg_pct"),
    ("FG3M", "fg3m"),
    ("FG3A", "fg3a"),
    ("FG3_PCT", "fg3_pct"),
    ("FTM", "ftm"),
    ("FTA", "fta"),
    ("FT_PCT", "ft_pct"),
    ("OREB", "oreb"),
    ("DREB", "dreb"),
    ("REB", "reb"),
    ("AST", "ast"),
    ("STL", "stl"),
    ("BLK", "blk"),
    ("TOV", "tov"),
    ("PF", "pf"),
    ("PTS", "pts"),
    ("PLUS_MINUS", "plus_minus"),
    ("VIDEO_AVAILABLE", "video_available"),
]
PLAYER_GAME_LOG_INT_COLUMNS = {
    "player_id",
    "min",
    "fgm",
    "fga",
    "fg3m",
    "fg3a",
    "ftm",
    "fta",
    "oreb",
    "dreb",
    "reb",
    "ast",
    "stl",
    "blk",
    "tov",
    "pf",
    "pts",
    "plus_minus",
    "video_available",
}
PLAYER_GAME_LOG_PRIMARY_KEYS = ["season_id", "player_id", "game_id"]

# team_game_log（TeamGameLog 结果集，行内含 Team_ID / Game_ID）
TEAM_GAME_LOG_MAP = [
    ("Team_ID", "team_id"),
    ("Game_ID", "game_id"),
    ("GAME_DATE", "game_date"),
    ("MATCHUP", "matchup"),
    ("WL", "wl"),
    ("W", "w"),
    ("L", "l"),
    ("W_PCT", "w_pct"),
    ("MIN", "min"),
    ("FGM", "fgm"),
    ("FGA", "fga"),
    ("FG_PCT", "fg_pct"),
    ("FG3M", "fg3m"),
    ("FG3A", "fg3a"),
    ("FG3_PCT", "fg3_pct"),
    ("FTM", "ftm"),
    ("FTA", "fta"),
    ("FT_PCT", "ft_pct"),
    ("OREB", "oreb"),
    ("DREB", "dreb"),
    ("REB", "reb"),
    ("AST", "ast"),
    ("STL", "stl"),
    ("BLK", "blk"),
    ("TOV", "tov"),
    ("PF", "pf"),
    ("PTS", "pts"),
]
TEAM_GAME_LOG_INT_COLUMNS = {
    "team_id",
    "w",
    "l",
    "min",
    "fgm",
    "fga",
    "fg3m",
    "fg3a",
    "ftm",
    "fta",
    "oreb",
    "dreb",
    "reb",
    "ast",
    "stl",
    "blk",
    "tov",
    "pf",
    "pts",
}
TEAM_GAME_LOG_PRIMARY_KEYS = ["team_id", "game_id"]

# player_awards（PlayerAwards 结果集）
PLAYER_AWARDS_MAP = [
    ("PERSON_ID", "player_id"),
    ("FIRST_NAME", "first_name"),
    ("LAST_NAME", "last_name"),
    ("TEAM", "team"),
    ("DESCRIPTION", "description"),
    ("ALL_NBA_TEAM_NUMBER", "all_nba_team_number"),
    ("SEASON", "season"),
    ("MONTH", "month"),
    ("WEEK", "week"),
    ("CONFERENCE", "conference"),
    ("TYPE", "type"),
    ("SUBTYPE1", "subtype1"),
    ("SUBTYPE2", "subtype2"),
    ("SUBTYPE3", "subtype3"),
]
PLAYER_AWARDS_INT_COLUMNS = {"player_id"}

# game_schedule（SeasonGames 结果集）
GAME_SCHEDULE_MAP = [
    ("leagueId", "league_id"),
    ("seasonYear", "season_year"),
    ("gameId", "game_id"),
    ("gameDateEst", "game_date_est"),
    ("gameTimeEst", "game_time_est"),
    ("gameDateTimeEst", "game_date_time_est"),
    ("gameDateUTC", "game_date_utc"),
    ("gameTimeUTC", "game_time_utc"),
    ("gameDateTimeUTC", "game_date_time_utc"),
    ("awayTeamTime", "away_team_time"),
    ("homeTeamTime", "home_team_time"),
    ("weekNumber", "week_number"),
    ("homeTeam_teamId", "home_team_id"),
    ("awayTeam_teamId", "away_team_id"),
]
GAME_SCHEDULE_INT_COLUMNS = {"week_number", "home_team_id", "away_team_id"}
GAME_SCHEDULE_DATETIME_COLUMNS = {
    "game_date_est",
    "game_time_est",
    "game_date_time_est",
    "game_date_utc",
    "game_time_utc",
    "game_date_time_utc",
    "away_team_time",
    "home_team_time",
}
GAME_SCHEDULE_PRIMARY_KEYS = ["game_id"]
# game_date_time_beijing 为计算列（东八区时间），由 gameDateTimeUTC 转换而来
GAME_SCHEDULE_COLUMNS = [db for _, db in GAME_SCHEDULE_MAP] + [
    "game_date_time_beijing"
]

# TeamDetails 结果集 -> 数据库表（不含 TeamAwardsConf / TeamAwardsDiv）
# 每项：表名, 结果集名, 列映射, 整数列, 主键列, 是否注入 TEAM_ID
TEAM_DETAILS_SPECS = [
    ("team_background", "TeamBackground", TEAM_BACKGROUND_MAP,
     TEAM_BACKGROUND_INT_COLUMNS, ["team_id"], False),
    ("team_history", "TeamHistory", TEAM_HISTORY_MAP,
     TEAM_HISTORY_INT_COLUMNS, ["team_id", "year_founded"], False),
    ("team_social_sites", "TeamSocialSites", TEAM_SOCIAL_SITES_MAP,
     TEAM_SOCIAL_SITES_INT_COLUMNS, ["team_id", "account_type"], True),
    ("team_awards_championships", "TeamAwardsChampionships",
     TEAM_AWARDS_CHAMPIONSHIPS_MAP, TEAM_AWARDS_CHAMPIONSHIPS_INT_COLUMNS,
     ["team_id", "year_awarded"], True),
    ("team_hof", "TeamHof", TEAM_HOF_MAP,
     TEAM_HOF_INT_COLUMNS, ["team_id", "player_id"], True),
    ("team_retired", "TeamRetired", TEAM_RETIRED_MAP,
     TEAM_RETIRED_INT_COLUMNS, ["team_id", "player_id"], True),
    ("team_awards_comm_cup", "TeamAwardsCommCup", TEAM_AWARDS_COMM_CUP_MAP,
     TEAM_AWARDS_COMM_CUP_INT_COLUMNS, ["team_id", "year_awarded"], True),
]

DATABASE = "check_my_stats"

# MySQL 连接参数
MYSQL_HOST = "192.168.5.85"
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASSWORD = "123456"

# SQLite 数据源（Kaggle basketball 数据集）
SQLITE_PATH = r"E:\resources\kagglehub\datasets\wyattowalsh\basketball\versions\238\nba.sqlite"


def _clean(value, *, as_int=False):
    if value is None or value == "":
        return None
    return int(value) if as_int else value


def _build_rows(headers, data, column_map, int_columns, fixed=None):
    fixed = fixed or {}
    rows = []
    for raw in data:
        record = dict(zip(headers, raw))
        row = []
        for api_col, db_col in column_map:
            value = fixed[db_col] if api_col is None else record.get(api_col)
            if value == "Undrafted":
                value = None
            row.append(_clean(value, as_int=(db_col in int_columns)))
        rows.append(tuple(row))
    return rows


def _clean_date(value):
    """将 NBA API 的 'Mon DD, YYYY'（如 'Nov 23, 2026'）转为 'YYYY-MM-DD'。"""
    if value is None or value == "":
        return None
    return datetime.strptime(str(value).strip(), "%b %d, %Y").strftime("%Y-%m-%d")


def _build_game_log_rows(headers, data, column_map, int_columns):
    """构建比赛日志行；GAME_DATE 需额外转换，其余沿用 _clean。"""
    rows = []
    for raw in data:
        record = dict(zip(headers, raw))
        row = []
        for api_col, db_col in column_map:
            value = record.get(api_col)
            if db_col == "game_date":
                row.append(_clean_date(value))
            else:
                row.append(_clean(value, as_int=(db_col in int_columns)))
        rows.append(tuple(row))
    return rows


def _parse_datetime(value):
    """解析 ISO 8601 日期时间字符串（'Z' 结尾视为 UTC），返回带时区的 datetime。"""
    if value is None or value == "":
        return None
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _clean_datetime(value):
    """解析为 datetime 并以无时区形式保存（MySQL DATETIME 无时区）。"""
    dt = _parse_datetime(value)
    return dt.replace(tzinfo=None) if dt else None


def _to_beijing(value):
    """将 UTC 时间转换为东八区（UTC+8）的 naive datetime。"""
    dt = _parse_datetime(value)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)


def _build_schedule_rows(headers, data, column_map):
    """构建赛程行：日期时间字段解析为 datetime，并追加东八区时间字段。"""
    rows = []
    for raw in data:
        record = dict(zip(headers, raw))
        row = []
        for api_col, db_col in column_map:
            value = record.get(api_col)
            if db_col in GAME_SCHEDULE_DATETIME_COLUMNS:
                row.append(_clean_datetime(value))
            else:
                row.append(_clean(value, as_int=(db_col in GAME_SCHEDULE_INT_COLUMNS)))
        row.append(_to_beijing(record.get("gameDateTimeUTC")))
        rows.append(tuple(row))
    return rows


def _build_awards_rows(headers, data):
    """构建 player_awards 行；WEEK 需转为 datetime，其余沿用 _clean。"""
    rows = []
    for raw in data:
        record = dict(zip(headers, raw))
        row = []
        for api_col, db_col in PLAYER_AWARDS_MAP:
            value = record.get(api_col)
            if db_col == "week":
                row.append(_clean_datetime(value))
            else:
                row.append(_clean(value, as_int=(db_col in PLAYER_AWARDS_INT_COLUMNS)))
        rows.append(tuple(row))
    return rows


def _replace_awards(conn, player_id, rows):
    """player_awards 以自增 award_id 为主键、无自然唯一键，
    先删除该球员已有记录再整批插入，保证幂等。"""
    columns = [db for _, db in PLAYER_AWARDS_MAP]
    with conn.cursor() as cursor:
        cursor.execute(
            "DELETE FROM `player_awards` WHERE `player_id` = %s", (player_id,)
        )
        if rows:
            col_sql = "`, `".join(columns)
            placeholders = ", ".join(["%s"] * len(columns))
            sql = (
                f"INSERT INTO `player_awards` (`{col_sql}`) "
                f"VALUES ({placeholders})"
            )
            cursor.executemany(sql, rows)


def _upsert(conn, table, columns, rows, primary_keys):
    if not rows:
        return
    col_sql = "`, `".join(columns)
    placeholders = ", ".join(["%s"] * len(columns))
    updates = ", ".join(
        f"`{c}` = VALUES(`{c}`)" for c in columns if c not in primary_keys
    )
    sql = (
        f"INSERT INTO `{table}` (`{col_sql}`) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {updates}"
    )
    with conn.cursor() as cursor:
        cursor.executemany(sql, rows)

def _select(conn, table, columns, where_clause=None, where_params=None):
    col_sql = "`, `".join(columns)
    sql = f"SELECT `{col_sql}` FROM `{table}`"
    if where_clause:
        sql += f" WHERE {where_clause}"
    with conn.cursor() as cursor:
        cursor.execute(sql, where_params or ())
        return cursor.fetchall()

def _alter_team_history_pk(conn):
    """team_history 原主键仅 team_id，无法容纳同一球队的多段历史，
    将其改为复合主键 (team_id, year_founded)。"""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'team_history' "
            "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION",
            (DATABASE,),
        )
        pk_cols = [row[0] for row in cursor.fetchall()]

    if pk_cols == ["team_id", "year_founded"]:
        return

    with conn.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE `team_history` "
            "DROP PRIMARY KEY, "
            "MODIFY COLUMN `year_founded` SMALLINT NOT NULL, "
            "ADD PRIMARY KEY (`team_id`, `year_founded`)"
        )


def _fetch_with_retry(fn, *, retries=5, backoff=1.0):
    """调用 nba_api 拉取数据，遇瞬时网络/SSL/超时错误时退避重试。"""
    for attempt in range(retries):
        try:
            return fn()
        except requests.exceptions.RequestException as exc:
            if attempt == retries - 1:
                raise
            wait = backoff * (2 ** attempt)
            print(
                f"[retry] {type(exc).__name__}，{wait:.1f}s 后进行第 "
                f"{attempt + 1} 次重试（最多 {retries - 1} 次）"
            )
            time.sleep(wait)

def fetch_online_player_data(conn):
    """在线拉取 nba_api 球员数据并写入 MySQL（原 main() 中仍启用的逻辑）。"""
    counts = {}
    for player in players.players:
        person_id = player[0]
        #1. 先查询 player 表，若无记录或 to_year=2023因为数据池球员信息只更新到2023，
        # 则拉取球员最新的信息 common_player_info 并 upsert
        player_row = _select(
            conn,
            "player",
            ["person_id", "from_year", "to_year"],
            "person_id = %s",
            (person_id,),
        )
        if not player_row or player_row[0][2] == 2023:
            info = _fetch_with_retry(
                lambda pid=person_id: commonplayerinfo.CommonPlayerInfo(player_id=pid)
            )
            if info is None or info.nba_response is None:
                print(f"[warn] person_id={person_id} 无数据集，跳过")
                continue
            p = info.common_player_info.get_dict()
            player_rows = _build_rows(
                p["headers"], p["data"],
                CommonPlayerInfo_MAP, CommonPlayerInfo_INT_COLUMNS,
            )
            _upsert(
                conn,
                "player",
                [db for _, db in CommonPlayerInfo_MAP],
                player_rows,
                ["person_id"],
            )
            counts["player"] = counts.get("player", 0) + len(player_rows)
            time.sleep(1)
            player_row = _select(
                conn,
                "player",
                ["person_id", "from_year", "to_year"],
                "person_id = %s",
                (person_id,),
            )

        if (
            not player_row
            or player_row[0][1] is None
            or player_row[0][2] is None
            or player_row[0][1] <= 0
        ):
            print(f"[warn] person_id={person_id} 缺少生涯年份信息，跳过比赛日志")
            continue
        from_year = player_row[0][1]
        to_year = player_row[0][2]

        #2、根据球员的生涯长度拉取比赛日志 PlayerGameLog 并 upsert
        pgl_rows = []
        for season_year in range(from_year, to_year + 1):
            season = f"{season_year}-{str(season_year + 1)[2:]}"
            pgl = _fetch_with_retry(
                lambda pid=person_id, s=season: playergamelog.PlayerGameLog(
                    player_id=pid, season=s
                )
            )
            if pgl is None or pgl.nba_response is None:
                continue
            pgl_dict = pgl.player_game_log.get_dict()
            pgl_rows.extend(
                _build_game_log_rows(
                    pgl_dict["headers"], pgl_dict["data"],
                    PLAYER_GAME_LOG_MAP, PLAYER_GAME_LOG_INT_COLUMNS,
                )
            )
            time.sleep(1)

        _upsert(
            conn,
            "player_game_log",
            [db for _, db in PLAYER_GAME_LOG_MAP],
            pgl_rows,
            PLAYER_GAME_LOG_PRIMARY_KEYS,
        )
        counts["player_game_log"] = counts.get("player_game_log", 0) + len(pgl_rows)
        print(f"[info] person_id={person_id} 共拉取 {len(pgl_rows)} 条比赛日志")
        # PlayerAwards -> player_awards 表（逐球员拉取荣誉）
        pa = _fetch_with_retry(
            lambda pid=person_id: playerawards.PlayerAwards(player_id=pid)
        )
        if pa is None or pa.nba_response is None:
            print(f"[warn] person_id={person_id} 无荣誉数据，跳过")
            continue
        pa_dict = pa.player_awards.get_dict()
        award_rows = _build_awards_rows(pa_dict["headers"], pa_dict["data"])
        _replace_awards(conn, person_id, award_rows)
        award_rows_count = len(award_rows)
        counts["player_awards"] = counts.get("player_awards", 0) + award_rows_count
        time.sleep(1)
        conn.commit()
    for table, count in counts.items():
        print(f"{table}: {count} row(s)")
    

    
def fetch_online_team_data(conn):
    """在线拉取 nba_api 数据并写入 MySQL（原 main() 中仍启用的逻辑）。"""
    counts = {}
    try:
        for team in teams.teams:
            team_id = team[0]
            td = _fetch_with_retry(lambda: teamdetails.TeamDetails(team_id=team_id))
            if td is None or td.nba_response is None:
                print(f"[warn] team_id={team_id} 无数据集，跳过")
                continue
            raw_sets = td.nba_response.get_data_sets()
            # team_history 主键迁移（先于写入，容纳全部历史时期）
            # _alter_team_history_pk(conn)
            for table, set_key, column_map, int_columns, pk, inject_team_id in TEAM_DETAILS_SPECS:
                ds = raw_sets[set_key]
                fixed = {"team_id": team_id} if inject_team_id else None
                rows = _build_rows(ds["headers"], ds["data"], column_map, int_columns, fixed)
                _upsert(conn, table, [db for _, db in column_map], rows, pk)
                counts[table] = len(rows)
            time.sleep(1)

        #     # TeamGameLog -> team_game_log 表（球队比赛日志）
            tgl = _fetch_with_retry(
                lambda: teamgamelog.TeamGameLog(team_id=team_id,date_from_nullable="2023-10-01")
            )
            if tgl is None or tgl.team_game_log is None:
                print(f"[warn] team_id={team_id} 无比赛日志，跳过")
                continue
            tgl_dict = tgl.team_game_log.get_dict()
            tgl_rows = _build_game_log_rows(
                tgl_dict["headers"], tgl_dict["data"],
                TEAM_GAME_LOG_MAP, TEAM_GAME_LOG_INT_COLUMNS,
            )
            _upsert(
                conn,
                "team_game_log",
                [db for _, db in TEAM_GAME_LOG_MAP],
                tgl_rows,
                TEAM_GAME_LOG_PRIMARY_KEYS,
            )
            counts["team_game_log"] = counts.get("team_game_log", 0) + len(tgl_rows)
            time.sleep(1)
        # ScheduleLeagueV2 -> game_schedule 表（全量赛程）
        
        schedule = _fetch_with_retry(lambda: scheduleleaguev2.ScheduleLeagueV2())
        if schedule is None or schedule.season_games is None:
            print(f"[warn] 无赛程数据，跳过")
            return counts
        sg = schedule.season_games.get_dict()
        game_schedule_rows = _build_schedule_rows(
            sg["headers"], sg["data"], GAME_SCHEDULE_MAP,
        )
        _upsert(
            conn,
            "game_schedule",
            GAME_SCHEDULE_COLUMNS,
            game_schedule_rows,
            GAME_SCHEDULE_PRIMARY_KEYS,
        )
        counts["game_schedule"] = len(game_schedule_rows)
        conn.commit()
        for table, count in counts.items():
            print(f"{table}: {count} row(s)")
        return counts
    except Exception:
        conn.rollback()
        raise


# ---------------------------------------------------------------------------
# SQLite -> MySQL 导入
# ---------------------------------------------------------------------------

def _to_int_or_none(value):
    """SQLite 值转 int；空串/None/非数字（如 'Undrafted'）/NaN/Inf 返回 None。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value)
    text = str(value).strip()
    if text == "":
        return None
    try:
        number = float(text)
    except (ValueError, TypeError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return int(number)


def _to_float_or_none(value):
    """SQLite 值转 float；空串/None/NaN/Inf 返回 None。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if text == "":
            return None
        try:
            number = float(text)
        except (ValueError, TypeError):
            return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _to_text_or_none(value):
    """SQLite 值转字符串；空串/None 返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _to_position_or_none(value):
    """position 可能为 'Forward-Center' 等组合值，取主位置（首段）并限长 10。"""
    text = _to_text_or_none(value)
    if not text:
        return None
    primary = text.split("-")[0].strip()
    return primary[:10] or None


def _to_date_or_none(value):
    """SQLite TIMESTAMP/日期字符串转 'YYYY-MM-DD'；空/None 返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    # 兼容 "1998-01-15 00:00:00" / "1998-01-15" / "1998-01-15T00:00:00"
    date_part = text.split(" ")[0].split("T")[0]
    return date_part[:10] or None


def _connect_mysql():
    return pymysql.connect(
        host=MYSQL_HOST,
        port=MYSQL_PORT,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=DATABASE,
        charset="utf8mb4",
    )


def _connect_sqlite(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


# SQLite common_player_info -> MySQL player
SQLITE_PLAYER_MAP = [
    ("person_id", "person_id", _to_int_or_none),
    ("last_name", "player_last_name", _to_text_or_none),
    ("first_name", "player_first_name", _to_text_or_none),
    ("player_slug", "player_slug", _to_text_or_none),
    ("team_id", "team_id", _to_int_or_none),
    ("jersey", "jersey_number", _to_text_or_none),
    ("position", "position", _to_position_or_none),
    ("height", "height", _to_text_or_none),
    ("weight", "weight", _to_int_or_none),
    ("school", "college", _to_text_or_none),
    ("country", "country", _to_text_or_none),
    ("draft_year", "draft_year", _to_int_or_none),
    ("draft_round", "draft_round", _to_int_or_none),
    ("draft_number", "draft_number", _to_int_or_none),
    ("from_year", "from_year", _to_int_or_none),
    ("to_year", "to_year", _to_int_or_none),
    ("birthdate", "birthdate", _to_date_or_none),
]
PLAYER_SQLITE_COLUMNS = [db for _, db, _ in SQLITE_PLAYER_MAP]

# game 表除 min 外，其余统计字段按 _home / _away 分列
TEAM_GAME_LOG_STAT_FIELDS = [
    ("fgm", "int"), ("fga", "int"), ("fg_pct", "float"),
    ("fg3m", "int"), ("fg3a", "int"), ("fg3_pct", "float"),
    ("ftm", "int"), ("fta", "int"), ("ft_pct", "float"),
    ("oreb", "int"), ("dreb", "int"), ("reb", "int"),
    ("ast", "int"), ("stl", "int"), ("blk", "int"),
    ("tov", "int"), ("pf", "int"), ("pts", "int"),
]
# w / l / w_pct 在 SQLite game 表无对应源，不纳入导入列（保留默认 NULL）
TEAM_GAME_LOG_SQLITE_COLUMNS = [
    "team_id", "game_id", "game_date", "matchup", "wl", "min",
    "fgm", "fga", "fg_pct", "fg3m", "fg3a", "fg3_pct",
    "ftm", "fta", "ft_pct", "oreb", "dreb", "reb",
    "ast", "stl", "blk", "tov", "pf", "pts","season_type",
]


def _build_team_game_log_row(record, side):
    """把 game 表一行按主/客队拆成 team_game_log 的一行。"""
    suffix = "_home" if side == "home" else "_away"
    row = [
        _to_int_or_none(record[f"team_id{suffix}"]),
        _to_text_or_none(record["game_id"]),
        _to_date_or_none(record["game_date"]),
        _to_text_or_none(record[f"matchup{suffix}"]),
        _to_text_or_none(record[f"wl{suffix}"]),
        _to_int_or_none(record["min"]),
        _to_text_or_none(record["season_type"])
    ]
    for field, kind in TEAM_GAME_LOG_STAT_FIELDS:
        value = record[f"{field}{suffix}"]
        row.append(
            _to_int_or_none(value) if kind == "int" else _to_float_or_none(value)
        )
    return tuple(row)


def import_players_from_sqlite(sqlite_conn, conn):
    """common_player_info -> player。"""
    src_cols = [src for src, _, _ in SQLITE_PLAYER_MAP]
    cursor = sqlite_conn.cursor()
    cursor.execute(
        "SELECT " + ", ".join(f'"{c}"' for c in src_cols) + " FROM common_player_info"
    )
    rows = []
    for rec in cursor.fetchall():
        row = tuple(conv(rec[src]) for src, _, conv in SQLITE_PLAYER_MAP)
        if row[0] is None:  # person_id 主键为空则跳过
            continue
        rows.append(row)
    _upsert(conn, "player", PLAYER_SQLITE_COLUMNS, rows, ["person_id"])
    return len(rows)


def import_team_game_log_from_sqlite(sqlite_conn, conn, batch_size=2000):
    """game -> team_game_log（每行拆主/客两行，分批处理）。"""
    game_cols = [
        "game_id", "game_date", "min",
        "team_id_home", "matchup_home", "wl_home",
        "team_id_away", "matchup_away", "wl_away",
    ]
    for field, _ in TEAM_GAME_LOG_STAT_FIELDS:
        game_cols.append(f"{field}_home")
        game_cols.append(f"{field}_away")

    cursor = sqlite_conn.cursor()
    cursor.execute(
        "SELECT " + ", ".join(f'"{c}"' for c in game_cols) + " FROM game"
    )

    total = 0
    while True:
        batch = cursor.fetchmany(batch_size)
        if not batch:
            break
        rows = []
        for rec in batch:
            for side in ("home", "away"):
                row = _build_team_game_log_row(rec, side)
                # team_id / game_id / game_date 为 NOT NULL，缺失则跳过
                if row[0] is None or row[1] is None or row[2] is None:
                    continue
                rows.append(row)
        _upsert(
            conn,
            "team_game_log",
            TEAM_GAME_LOG_SQLITE_COLUMNS,
            rows,
            ["team_id", "game_id"],
        )
        conn.commit()
        total += len(rows)
    return total


def import_sqlite_to_mysql(conn, sqlite_path):
    """读取 SQLite 数据并写入 MySQL，返回各表写入行数。"""
    counts = {}
    sqlite_conn = _connect_sqlite(sqlite_path)
    try:
        # player.team_id 外键指向 team_background；导入期间关闭外键检查
        with conn.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS=0")
        try:
            counts["player"] = import_players_from_sqlite(sqlite_conn, conn)
            conn.commit()
            counts["team_game_log"] = import_team_game_log_from_sqlite(
                sqlite_conn, conn
            )
        finally:
            with conn.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS=1")
    finally:
        sqlite_conn.close()
    return counts


def main():
    conn = _connect_mysql()
    try:
        # 默认：SQLite -> MySQL 导入；在线拉取见 fetch_online_data(conn)
        # counts = import_sqlite_to_mysql(conn, SQLITE_PATH)
        fetch_online_player_data(conn)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()