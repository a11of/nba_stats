"""数据库连接、赛季与请求相关的常量。"""

# MySQL 连接参数
DATABASE = "check_my_stats"
MYSQL_HOST = "192.168.5.85"
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASSWORD = "123456"

# SQLite 数据源（Kaggle basketball 数据集）
SQLITE_PATH = (
    r"E:\resources\kagglehub\datasets\wyattowalsh\basketball\versions\238\nba.sqlite"
)

# 联赛与赛季
LEAGUE_ID = "00"
DEFAULT_SEASON = "2026-27"
# season_id = {赛事类型}{4 位赛季年份}，例：22026 表示 2026-27 常规赛
SEASON_TYPE_CODES = {
    "Preseason": "1",
    "Regular Season": "2",
    "All Star": "3",
    "Playoffs": "4",
    # 季中锦标赛（NBA Cup）小组赛与淘汰赛计入常规赛
    "NBA Cup": "2",
}
DEFAULT_SEASON_TYPES = ("Regular Season", "Playoffs")

# nba_api 请求
REQUEST_TIMEOUT = 60
# 每次请求后的固定间隔，避免触发 NBA 侧限流
REQUEST_INTERVAL = 0.6
RETRIES = 5

# 逐球员续传起点：players.players 按姓名排序，只能按该 person_id 在列表中的位置继续
ONLINE_PLAYER_START_ID = 1642262

# ESPN 公共 JSON（nba_api 不提供伤病 / 薪资 / 交易数据）
ESPN_SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ESPN_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
ESPN_TIMEOUT = 30
ESPN_RETRIES = 4
ESPN_REQUEST_INTERVAL = 0.3
