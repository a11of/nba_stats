"""player_shot_detail_stats 表：出手细化（LeagueDashPlayerPtShot，赛季场均单表）。

一次请求返回整个联盟在某个「出手特征区间」下的全部球员，因此按区间批量抓取，
每个赛事类型约 21 次请求即可覆盖全联盟：

* ``overall``：整体（不传区间参数）；
* ``general``：接球即投 / 运球拔起 / 10 英尺内（3 个区间）；
* ``dribble``：出手前运球 0 / 1 / 2 / 3-6 / 7+ 次（5 个区间）；
* ``closest_defender``：最近防守人 0-2 / 2-4 / 4-6 / 6+ 英尺（4 个区间）；
* ``shot_clock``：进攻时限 22-18 / 18-15 / 15-7 / 7-4 / 4-0 秒（5 个区间）；
* ``touch_time``：出手前触球 <2 / 2-6 / 6+ 秒（3 个区间）。

同一球员各区间的数值与逐球员接口 ``PlayerDashPtShots`` 完全一致（已实测比对），
但省掉了每名球员一次请求（一季 500 次）。

口径：
* ``per_mode_simple="PerGame"`` → ``fgm``/``fga``/``fg3m``… 均为场均；
* ``fga_frequency`` 是该区间占球员全部出手的比例，与 PerMode 无关；
* ``g`` 是该区间内「有出手」的场次，``gp`` 是赛季出场数。

未覆盖：``PlayerDashPtShots`` 里的 ``closest_defender10ft_plus``（10 英尺外出手按
最近防守人距离拆分）没有对应的联盟级参数，需要逐球员请求才能拿到；
``general`` 分组的 ``Other`` 残差桶同样不被联盟接口接受（传 "Other" 返回空结果集）。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import leaguedashplayerptshot

from nba_stats import api, config, db
from nba_stats.db import col

# (category_group, 接口参数名, 区间值列表)
CATEGORY_GROUPS: tuple[tuple[str, str | None, tuple[str, ...]], ...] = (
    ("overall", None, ("Overall",)),
    ("general", "general_range_nullable", (
        "Catch and Shoot",
        "Pullups",
        "Less Than 10 ft",
    )),
    ("dribble", "dribble_range_nullable", (
        "0 Dribbles",
        "1 Dribble",
        "2 Dribbles",
        "3-6 Dribbles",
        "7+ Dribbles",
    )),
    ("closest_defender", "close_def_dist_range_nullable", (
        "0-2 Feet - Very Tight",
        "2-4 Feet - Tight",
        "4-6 Feet - Open",
        "6+ Feet - Wide Open",
    )),
    ("shot_clock", "shot_clock_range_nullable", (
        "22-18 Very Early",
        "18-15 Early",
        "15-7 Average",
        "7-4 Late",
        "4-0 Very Late",
    )),
    ("touch_time", "touch_time_range_nullable", (
        "Touch < 2 Seconds",
        "Touch 2-6 Seconds",
        "Touch 6+ Seconds",
    )),
)

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("category_group", "VARCHAR(30)"),
    col("category", "VARCHAR(40)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("player_name", "VARCHAR(100)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("age", "SMALLINT"),
    col("gp", "INT"),
    col("g", "INT"),
    col("fga_frequency", "DOUBLE"),
    col("fgm", "DOUBLE"),
    col("fga", "DOUBLE"),
    col("fg_pct", "DOUBLE"),
    col("efg_pct", "DOUBLE"),
    col("fg2a_frequency", "DOUBLE"),
    col("fg2m", "DOUBLE"),
    col("fg2a", "DOUBLE"),
    col("fg2_pct", "DOUBLE"),
    col("fg3a_frequency", "DOUBLE"),
    col("fg3m", "DOUBLE"),
    col("fg3a", "DOUBLE"),
    col("fg3_pct", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "category_group", "category", "player_id"]
INDEXES = [
    ("idx_player_shot_detail_player", ["player_id"]),
    ("idx_player_shot_detail_team", ["team_id"]),
]

TABLE = db.Table("player_shot_detail_stats", COLUMNS, PRIMARY_KEYS, INDEXES)

MAP = [
    (None, "season_id"),
    (None, "season_type"),
    (None, "category_group"),
    (None, "category"),
    ("PLAYER_ID", "player_id"),
    ("PLAYER_NAME", "player_name"),
    ("PLAYER_LAST_TEAM_ID", "team_id"),
    ("PLAYER_LAST_TEAM_ABBREVIATION", "team_abbreviation"),
    ("AGE", "age"),
    ("GP", "gp"),
    ("G", "g"),
    ("FGA_FREQUENCY", "fga_frequency"),
    ("FGM", "fgm"),
    ("FGA", "fga"),
    ("FG_PCT", "fg_pct"),
    ("EFG_PCT", "efg_pct"),
    ("FG2A_FREQUENCY", "fg2a_frequency"),
    ("FG2M", "fg2m"),
    ("FG2A", "fg2a"),
    ("FG2_PCT", "fg2_pct"),
    ("FG3A_FREQUENCY", "fg3a_frequency"),
    ("FG3M", "fg3m"),
    ("FG3A", "fg3a"),
    ("FG3_PCT", "fg3_pct"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(
    season_year: str,
    season_type: str,
    param: str | None,
    value: str,
    team_id: int | None = None,
):
    extra = {param: value} if param else {}
    if team_id:
        extra["team_id_nullable"] = team_id
    return api.fetch_dataset(
        lambda: leaguedashplayerptshot.LeagueDashPlayerPtShot(
            season=season_year,
            season_type_all_star=season_type,
            per_mode_simple="PerGame",
            league_id=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
            **extra,
        ),
        "league_dash_ptshots",
        label=f"LeagueDashPlayerPtShot({param}={value},{season_type},team={team_id or 0})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
    groups: Sequence[tuple[str, str | None, Sequence[str]]] = CATEGORY_GROUPS,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        for group, param, values in groups:
            for value in values:
                headers, data = fetch(season_year, season_type, param, value)
                if not data:
                    print(
                        f"[player_shot_detail_stats] {season_year} {season_type} "
                        f"{group}/{value}: 无数据"
                    )
                    continue
                rows = db.build_rows(
                    headers, data, COLUMNS, MAP,
                    {
                        "season_id": season_id,
                        "season_type": season_type,
                        "category_group": group,
                        "category": value,
                    },
                )
                total += TABLE.replace(
                    conn, rows,
                    "season_id = %s AND category_group = %s AND category = %s",
                    (season_id, group, value),
                )
                print(
                    f"[player_shot_detail_stats] {season_year} {season_type} "
                    f"{group}/{value}: {len(rows)} 人"
                )
    return total
