"""命令行入口。

示例：
    python main.py schema
    python main.py reference --season 2026-27
    python main.py season --season 2026-27
    python main.py season --season 2026-27 --matchups --matchups-limit 50
    python main.py all --from-season 2024-25 --to-season 2026-27
    python main.py awards --limit 100
    python main.py legacy-players --start-id 2544
    python main.py sqlite
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nba_stats import (  # noqa: E402
    config,
    db,
    legacy_sync,
    salary_cap,
    sync,
    team_payroll,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="NBA 数据同步（nba_api -> MySQL）")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("schema", help="建表 / 补列 / 刷新汇总视图")
    sub.add_parser("backfill", help="补齐新列的历史数据（一次性）")

    reference = sub.add_parser("reference", help="球队档案、球员档案、名单、赛程")
    reference.add_argument("--season", default=config.DEFAULT_SEASON)
    reference.add_argument("--no-team-details", action="store_true")
    reference.add_argument("--no-rosters", action="store_true")
    # reference.add_argument("--from-season", required=True)
    # reference.add_argument("--to-season", required=True)

    season = sub.add_parser("season", help="单赛季比赛数据批量同步")
    season.add_argument("--season", default=config.DEFAULT_SEASON)
    season.add_argument(
        "--season-type", nargs="+", default=list(config.DEFAULT_SEASON_TYPES),
        help="默认：Regular Season Playoffs",
    )

    season.add_argument("--no-season-stats", action="store_true")
    season.add_argument(
        "--no-profiles", action="store_true",
        help="跳过赛季画像（球员/球队打法 / 球队区域防守 / 关键时刻 / 防守降准，每季 112 次请求）",
    )
    season.add_argument(
        "--no-shot-detail", action="store_true",
        help="跳过出手细化（每季 42 次请求）",
    )
    season.add_argument(
        "--no-effort", action="store_true",
        help="跳过拼抢/引力（掩护、卡位、无球牵制，每季 4 次请求）",
    )
    season.add_argument("--no-shot-chart", action="store_true")
    season.add_argument("--no-pt-stats", action="store_true")
    season.add_argument(
        "--no-lineups", action="store_true",
        help="跳过在场/不在场拆分与阵容组合（每季 122 次请求）",
    )
    season.add_argument("--matchups", action="store_true", help="逐场抓取球员对位（慢）")
    season.add_argument("--matchups-limit", type=int, default=None)

    every = sub.add_parser("all", help="连续多个赛季")
    every.add_argument("--from-season", required=True)
    every.add_argument("--to-season", required=True)
    every.add_argument(
        "--season-type", nargs="+", default=list(config.DEFAULT_SEASON_TYPES)
    )
    every.add_argument(
        "--no-regular",action="store_true",
        help= "跳过常规赛比赛数据"
    )
    every.add_argument(
        "--no-playoffs",action="store_true",
        help= "跳过常规赛比赛数据"
    )
    every.add_argument("--no-season-stats", action="store_true")
    every.add_argument("--no-profiles", action="store_true")
    every.add_argument("--no-shot-detail", action="store_true")
    every.add_argument("--no-effort", action="store_true")
    every.add_argument("--no-shot-chart", action="store_true")
    every.add_argument("--no-pt-stats", action="store_true")
    every.add_argument("--no-lineups", action="store_true")
    every.add_argument("--matchups", action="store_true")
    every.add_argument("--matchups-limit", type=int, default=None)

    profiles = sub.add_parser("profiles", help="球员/球队打法 / 关键时刻 / 防守降准 / 出手细化 / 拼抢引力")
    profiles.add_argument("--season", default=config.DEFAULT_SEASON)
    profiles.add_argument(
        "--season-type", nargs="+", default=list(config.DEFAULT_SEASON_TYPES)
    )
    profiles.add_argument(
        "--no-shot-detail", action="store_true", help="跳过出手细化"
    )
    profiles.add_argument(
        "--no-effort", action="store_true", help="跳过拼抢/引力"
    )

    lineups = sub.add_parser(
        "lineups", help="在场/不在场拆分 + 阵容组合（逐队，每季 122 次请求）"
    )
    lineups.add_argument("--season", default=config.DEFAULT_SEASON)
    lineups.add_argument(
        "--season-type", nargs="+", default=list(config.DEFAULT_SEASON_TYPES)
    )
    lineups.add_argument(
        "--group-quantity", nargs="+", type=int, default=None,
        help="阵容人数，默认 2 5（2 人=化学反应，5 人=完整阵容）",
    )
    lineups.add_argument(
        "--team-id", nargs="+", type=int, default=None,
        help="只同步指定球队（调试用）",
    )

    awards = sub.add_parser("awards", help="逐球员荣誉（请求量大）")
    awards.add_argument("--limit", type=int, default=None)
    awards.add_argument("--start", type=int, default=0)

    injuries = sub.add_parser("injuries", help="伤病名单快照（ESPN）")
    injuries.add_argument("--date", default=None, help="快照日期 YYYY-MM-DD，默认今天")

    sub.add_parser("salaries", help="球员合同 + 球队薪资空间（ESPN）")
    sub.add_parser("transactions", help="交易 / 签约流水（ESPN，含球员级流水与球员所属球队回写）")
    sub.add_parser("current", help="伤病 + 薪资 + 交易一次跑完")

    cap = sub.add_parser("salary-cap", help="维护工资帽 / 奢侈税线阈值")
    cap.add_argument("--season", default=config.DEFAULT_SEASON)
    cap.add_argument("--cap", type=int, default=None, help="工资帽（美元）")
    cap.add_argument("--tax", type=int, default=None, help="奢侈税线")
    cap.add_argument("--first-apron", type=int, default=None, help="第一土豪线")
    cap.add_argument("--second-apron", type=int, default=None, help="第二土豪线")
    cap.add_argument("--note", default=None)

    legacy_players = sub.add_parser("legacy-players", help="旧版逐球员拉取")
    legacy_players.add_argument("--start-id", type=int, default=None)

    legacy_teams = sub.add_parser("legacy-teams", help="旧版逐球队拉取")
    legacy_teams.add_argument("--season", default=config.DEFAULT_SEASON)

    sqlite = sub.add_parser("sqlite", help="SQLite 离线数据导入")
    sqlite.add_argument("--path", default=config.SQLITE_PATH)

    return parser


def run(args: argparse.Namespace) -> None:
    if args.command is None:
        build_parser().print_help()
        return

    conn = db.connect_mysql()
    try:
        if args.command == "schema":
            sync.ensure_schema(conn)
            sync.refresh_views(conn)

        elif args.command == "backfill":
            counts = sync.backfill_columns(conn)
            print(f"[backfill] {counts}")

        elif args.command == "reference":
            counts = sync.sync_reference(
                conn,
                season= args.season,
                # seasons=sync.season_range(args.from_season, args.to_season),
                include_team_details=not args.no_team_details,
                include_rosters=not args.no_rosters,
            )
            print(f"[reference] {counts}")

        elif args.command == "season":
            counts = sync.sync_season(
                conn,
                args.season,
                args.season_type,
                include_season_stats=not args.no_season_stats,
                include_profiles=not args.no_profiles,
                include_shot_detail=not args.no_shot_detail,
                include_effort=not args.no_effort,
                include_shot_chart=not args.no_shot_chart,
                include_pt_stats=not args.no_pt_stats,
                include_lineups=not args.no_lineups,
                include_matchups=args.matchups,
                matchups_limit=args.matchups_limit,
            )
            print(f"[season] {counts}")

        elif args.command == "profiles":
            counts = sync.sync_profiles(
                conn, args.season, args.season_type,
                include_shot_detail=not args.no_shot_detail,
                include_effort=not args.no_effort,
            )
            print(f"[profiles] {counts}")

        elif args.command == "all":
            results = sync.sync_seasons(
                conn,
                sync.season_range(args.from_season, args.to_season),
                args.season_type,
                include_regular=not args.no_regular,
                include_playoffs=not args.no_playoffs,
                include_season_stats=not args.no_season_stats,
                include_profiles=not args.no_profiles,
                include_shot_detail=not args.no_shot_detail,
                include_effort=not args.no_effort,
                include_shot_chart=not args.no_shot_chart,
                include_pt_stats=not args.no_pt_stats,
                include_lineups=not args.no_lineups,
                include_matchups=args.matchups,
                matchups_limit=args.matchups_limit,
            )
            for season, counts in results.items():
                print(f"[all] {season}: {counts}")

        elif args.command == "lineups":
            counts = sync.sync_on_off_lineups(
                conn, args.season, args.season_type,
                team_ids=args.team_id,
                group_quantities=args.group_quantity,
            )
            print(f"[lineups] {counts}")

        elif args.command == "awards":
            total = sync.sync_awards(conn, limit=args.limit, start=args.start)
            print(f"[awards] {total} 行")

        elif args.command == "injuries":
            snapshot = (
                date.fromisoformat(args.date) if args.date else None
            )
            print(f"[injuries] {sync.sync_injuries(conn, snapshot_date=snapshot)}")

        elif args.command == "salaries":
            print(f"[salaries] {sync.sync_salaries(conn)}")

        elif args.command == "transactions":
            print(f"[transactions] {sync.sync_transactions(conn)}")

        elif args.command == "current":
            print(f"[current] {sync.sync_front_office(conn)}")

        elif args.command == "salary-cap":
            updated = salary_cap.set_cap(
                conn,
                args.season,
                cap=args.cap,
                tax=args.tax,
                first_apron=args.first_apron,
                second_apron=args.second_apron,
                note=args.note,
            )
            if any(
                value is not None
                for value in (args.cap, args.tax, args.first_apron, args.second_apron)
            ):
                season_id = db.season_id_for(args.season, "Regular Season")
                team_payroll.sync(conn, [season_id])
            print(f"[salary-cap] {updated} 行")

        elif args.command == "legacy-players":
            legacy_sync.fetch_all_players(conn, args.start_id)

        elif args.command == "legacy-teams":
            legacy_sync.fetch_all_teams(conn, args.season)

        elif args.command == "sqlite":
            counts = sync.import_from_sqlite(conn, args.path)
            print(f"[sqlite] {counts}")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> None:
    run(build_parser().parse_args(argv))


if __name__ == "__main__":
    main()
