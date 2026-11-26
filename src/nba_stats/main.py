import time
from datetime import datetime

import pymysql
import requests
from nba_api.stats.endpoints import playerindex, playergamelog, teamdetails, teamgamelog
from nba_api.stats.static import teams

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


def main():
    conn = pymysql.connect(
        host="192.168.5.85",
        port=3306,
        user="root",
        password="123456",
        database=DATABASE,
        charset="utf8mb4",
    )

    try:
        for team in teams.teams:
            team_id = team[0]
            td = _fetch_with_retry(lambda: teamdetails.TeamDetails(team_id=team_id))
            raw_sets = td.nba_response.get_data_sets()

            # team_history 主键迁移（先于写入，容纳全部历史时期）
            _alter_team_history_pk(conn)

            counts = {}
            for table, set_key, column_map, int_columns, pk, inject_team_id in TEAM_DETAILS_SPECS:
                ds = raw_sets[set_key]
                fixed = {"team_id": team_id} if inject_team_id else None
                rows = _build_rows(ds["headers"], ds["data"], column_map, int_columns, fixed)
                _upsert(conn, table, [db for _, db in column_map], rows, pk)
                counts[table] = len(rows)
            time.sleep(1)

            # TeamGameLog -> team_game_log 表（球队比赛日志）
            tgl = _fetch_with_retry(
                lambda: teamgamelog.TeamGameLog(team_id=team_id)
            )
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
            counts["team_game_log"] = len(tgl_rows)

            # PlayerIndex -> player 表（沿用上一需求）
            # pi = _fetch_with_retry(
            #     lambda: playerindex.PlayerIndex(active_nullable=1, team_id_nullable=team_id)
            # )
            # p = pi.player_index.get_dict()
            # player_rows = _build_rows(p["headers"], p["data"], PLAYER_MAP, PLAYER_INT_COLUMNS)
            # _upsert(conn, "player", [db for _, db in PLAYER_MAP], player_rows, ["person_id"])
            # counts["player"] = len(player_rows)
            # time.sleep(1)
            # # PlayerGameLog -> player_game_log 表（逐球员拉取比赛日志）
            # person_id_idx = p["headers"].index("PERSON_ID")
            # person_ids = [row[person_id_idx] for row in p["data"]]
            # gl_count = 0
            # for person_id in person_ids:
            #     pg = _fetch_with_retry(
            #         lambda pid=person_id: playergamelog.PlayerGameLog(player_id=pid)
            #     )
            #     gl = pg.player_game_log.get_dict()
            #     gl_rows = _build_game_log_rows(
            #         gl["headers"], gl["data"], PLAYER_GAME_LOG_MAP, PLAYER_GAME_LOG_INT_COLUMNS
            #     )
            #     _upsert(
            #         conn,
            #         "player_game_log",
            #         [db for _, db in PLAYER_GAME_LOG_MAP],
            #         gl_rows,
            #         PLAYER_GAME_LOG_PRIMARY_KEYS,
            #     )
            #     gl_count += len(gl_rows)
            #     time.sleep(0.5)
            # counts["player_game_log"] = gl_count

            conn.commit()
            for table, count in counts.items():
                print(f"{table}: {count} row(s)")
            time.sleep(2)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()