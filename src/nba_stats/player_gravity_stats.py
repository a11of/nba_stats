"""player_gravity_stats 表：球员引力（GravityLeaders，赛季单表）。

Gravity 衡量「球员把防守人从预期位置拽走多少」——本质上是对空间牵制力的量化，
比单纯的 USG% 更贴近「无球威胁」。接口一次返回全联盟（约 300-500 行），
只接受 ``season`` + ``season_type``，没有球队过滤与 PerMode 参数。

四个象限由「持球/无球 × 外线/内线」组合：

=============  ============================  ==============================
              Perimeter（外线）              Interior（内线）
=============  ============================  ==============================
有球            ``onball_perimeter_*``        ``onball_interior_*``
无球            ``offball_perimeter_*``       ``offball_interior_*``
=============  ============================  ==============================

每个象限有 3 列：``frames``（追踪帧数，样本量）、``gravity_score``（每场累计引力）、
``avg_gravity_score``（每帧平均引力）。两者量纲接近（帧/场 ≈ 4000），跨球员比较建议用
``avg_gravity_score``；``frames`` 用来判断样本是否足够（帧数太少时均值噪声大）。

口径说明：接口不提供 PerMode，实测 ``minutes`` / ``pts`` / ``reb`` / ``ast`` 与
``player_season_stats`` 的场均一致（如 2026-27 东契奇 36.4 分钟 / 36.3 分），
``games_played`` 是出场数，因此这些列按**场均**理解。
"""

from __future__ import annotations

from typing import Sequence

from nba_api.stats.endpoints import gravityleaders

from nba_stats import api, config, db
from nba_stats.db import col

COLUMNS = [
    col("season_id", "VARCHAR(10)"),
    col("season_type", "VARCHAR(32)"),
    col("player_id", "BIGINT UNSIGNED"),
    col("first_name", "VARCHAR(60)"),
    col("last_name", "VARCHAR(60)"),
    col("team_id", "BIGINT UNSIGNED"),
    col("team_abbreviation", "VARCHAR(10)"),
    col("team_name", "VARCHAR(60)"),
    col("team_city", "VARCHAR(60)"),
    col("frames", "BIGINT"),
    col("gravity_score", "DOUBLE"),
    col("avg_gravity_score", "DOUBLE"),
    col("onball_perimeter_frames", "BIGINT"),
    col("onball_perimeter_gravity_score", "DOUBLE"),
    col("avg_onball_perimeter_gravity_score", "DOUBLE"),
    col("offball_perimeter_frames", "BIGINT"),
    col("offball_perimeter_gravity_score", "DOUBLE"),
    col("avg_offball_perimeter_gravity_score", "DOUBLE"),
    col("onball_interior_frames", "BIGINT"),
    col("onball_interior_gravity_score", "DOUBLE"),
    col("avg_onball_interior_gravity_score", "DOUBLE"),
    col("offball_interior_frames", "BIGINT"),
    col("offball_interior_gravity_score", "DOUBLE"),
    col("avg_offball_interior_gravity_score", "DOUBLE"),
    col("games_played", "INT"),
    col("minutes", "DOUBLE"),
    col("pts", "DOUBLE"),
    col("reb", "DOUBLE"),
    col("ast", "DOUBLE"),
]
PRIMARY_KEYS = ["season_id", "player_id"]
INDEXES = [
    ("idx_player_gravity_team", ["team_id"]),
]

TABLE = db.Table("player_gravity_stats", COLUMNS, PRIMARY_KEYS, INDEXES)

# 接口的列名是全大写且无下划线（PLAYERID / TEAMABBREVIATION / AVGGRAVITYSCORE），
# 无法用 build_rows_from_headers 的「列名小写即数据库列名」约定，因此显式映射。
MAP = [
    (None, "season_id"),
    (None, "season_type"),
    ("PLAYERID", "player_id"),
    ("FIRSTNAME", "first_name"),
    ("LASTNAME", "last_name"),
    ("TEAMID", "team_id"),
    ("TEAMABBREVIATION", "team_abbreviation"),
    ("TEAMNAME", "team_name"),
    ("TEAMCITY", "team_city"),
    ("FRAMES", "frames"),
    ("GRAVITYSCORE", "gravity_score"),
    ("AVGGRAVITYSCORE", "avg_gravity_score"),
    ("ONBALLPERIMETERFRAMES", "onball_perimeter_frames"),
    ("ONBALLPERIMETERGRAVITYSCORE", "onball_perimeter_gravity_score"),
    ("AVGONBALLPERIMETERGRAVITYSCORE", "avg_onball_perimeter_gravity_score"),
    ("OFFBALLPERIMETERFRAMES", "offball_perimeter_frames"),
    ("OFFBALLPERIMETERGRAVITYSCORE", "offball_perimeter_gravity_score"),
    ("AVGOFFBALLPERIMETERGRAVITYSCORE", "avg_offball_perimeter_gravity_score"),
    ("ONBALLINTERIORFRAMES", "onball_interior_frames"),
    ("ONBALLINTERIORGRAVITYSCORE", "onball_interior_gravity_score"),
    ("AVGONBALLINTERIORGRAVITYSCORE", "avg_onball_interior_gravity_score"),
    ("OFFBALLINTERIORFRAMES", "offball_interior_frames"),
    ("OFFBALLINTERIORGRAVITYSCORE", "offball_interior_gravity_score"),
    ("AVGOFFBALLINTERIORGRAVITYSCORE", "avg_offball_interior_gravity_score"),
    ("GAMESPLAYED", "games_played"),
    ("MINUTES", "minutes"),
    ("PTS", "pts"),
    ("REB", "reb"),
    ("AST", "ast"),
]


def ensure_schema(conn) -> None:
    TABLE.ensure(conn)


def fetch(season_year: str, season_type: str):
    return api.fetch_dataset(
        lambda: gravityleaders.GravityLeaders(
            season=season_year,
            season_type_all_star=season_type,
            league_id=config.LEAGUE_ID,
            timeout=config.REQUEST_TIMEOUT,
        ),
        "leaders",
        label=f"GravityLeaders({season_type})",
    )


def sync(
    conn,
    season_year: str,
    season_types: Sequence[str] = config.DEFAULT_SEASON_TYPES,
) -> int:
    TABLE.ensure(conn)
    total = 0
    for season_type in season_types:
        season_id = db.season_id_for(season_year, season_type)
        try:
            headers, data = fetch(season_year, season_type)
        except RuntimeError as exc:
            # 赛季还没有任何比赛时接口返回空响应（非 JSON），视为无数据
            print(f"[player_gravity_stats] {season_year} {season_type}: 无数据（{exc}）")
            continue
        if not data:
            print(f"[player_gravity_stats] {season_year} {season_type}: 无数据")
            continue
        rows = db.build_rows(
            headers, data, COLUMNS, MAP,
            {"season_id": season_id, "season_type": season_type},
        )
        rows = [row for row in rows if row[2] is not None]
        total += TABLE.replace(conn, rows, "season_id = %s", (season_id,))
        print(f"[player_gravity_stats] {season_year} {season_type}: {len(rows)} 人")
    return total
