# nba_stats

基于 [nba_api](https://github.com/swar/nba_api) 的 NBA 数据统计项目。

## 功能

- 球队/球员档案、球队名单、教练组、荣誉、赛程
- 每场基础 box score（得分/篮板/助攻/抢断/盖帽/失误/命中率等）
- 赛季场均高阶数据（进阶 / 杂项 / 得分构成 / 使用率 / 四要素）
- 球员赛季画像（进攻打法分布 / 关键时刻 / 防守降准 / 出手细化）
- 赛季追踪数据（速度距离、传球、突破、拼抢等 12 类）
- 投篮出手明细（散点图 / 热图）与逐场对位明细
- 球队运营数据：伤病名单（含预期复出）、球员薪资合同、球队薪资空间、交易/签约流水

## 数据分层

| 层级 | 表 | 粒度 | 写入方式 |
| --- | --- | --- | --- |
| 单场明细 | `player_game_log_{年}` / `team_game_log_{年}` | 球员/球队 × 单场 | 按赛季增量 upsert |
| 出手明细 | `shot_chart_detail_{年}` | 单次出手 | 按赛季分表 |
| 对位明细 | `boxscore_matchups_{年}` | 对位双方 × 单场 | 按赛季分表 |
| 赛季场均 | `player_season_stats` / `team_season_stats` | 球员/球队 × 赛季 × 指标类型 | 每次同步覆盖当前值 |
| 球员画像 | `player_play_type_stats` / `player_clutch_stats` / `player_shot_defense_stats` / `player_shot_detail_stats` / `player_hustle_stats` / `player_gravity_stats` | 球员 × 赛季 × 进攻/防守面对打法/关键时刻/防守距离/出手特征/拼抢掩护/引力 | 每次同步覆盖当前值 |
| 球队画像 | `team_play_type_stats` / `team_shot_defense_stats` / `team_hustle_stats` | 球队 × 赛季 × 进攻/防守面对打法、区域防守、拼抢掩护 | 每次同步覆盖当前值 |
| 赛季追踪 | `league_dash_player_stats` / `league_dash_team_stats` | 球员/球队 × 赛季 × 指标类型 | 每次同步覆盖当前值 |
| 在场/不在场 | `player_on_off_stats` | 球员 × 球队 × 在场状态 | 每次同步覆盖当前值 |
| 阵容组合 | `team_lineup_stats` | 组合 × 赛季 × 组合人数（2 人 / 5 人） | 每次同步覆盖当前值 |
| 球队运营 | `team_injury_report` / `player_contract` / `team_payroll` / `team_transaction` / `player_transaction` / `salary_cap` | 伤病快照 / 球员×赛季 / 球队×赛季 / 流水 / 球员级流水 | 快照与覆盖写，见下文 |

高阶指标不再按场保存，避免数据量随赛季数线性膨胀；需要单场粒度的基础数据用
`player_game_log` / `team_game_log` 即可。

## 目录结构

`src/nba_stats/` 按**数据库表**拆分模块，一个表一个文件：

| 文件 | 表 | 数据源 |
| --- | --- | --- |
| `player.py` | `player` | `PlayerIndex` / `CommonPlayerInfo` |
| `player_awards.py` | `player_awards` | `PlayerAwards` |
| `player_game_log.py` | `player_game_log_{年}` | `PlayerGameLogs(Base)` |
| `team_game_log.py` | `team_game_log_{年}` | `TeamGameLogs(Base)` |
| `player_season_stats.py` | `player_season_stats` | `LeagueDashPlayerStats(PerGame)` |
| `team_season_stats.py` | `team_season_stats` | `LeagueDashTeamStats(PerGame)` |
| `player_play_type_stats.py` | `player_play_type_stats` | `SynergyPlayTypes(PerGame, Player, Offensive + Defensive)` |
| `team_play_type_stats.py` | `team_play_type_stats` | `SynergyPlayTypes(PerGame, Team, Offensive + Defensive)` |
| `team_shot_defense_stats.py` | `team_shot_defense_stats` | `LeagueDashTeamShotLocations(Opponent, By Zone, PerGame)` |
| `team_hustle_stats.py` | `team_hustle_stats` | `LeagueHustleStatsTeam(PerGame)` |
| `player_clutch_stats.py` | `player_clutch_stats` | `LeagueDashPlayerClutch(PerGame)` |
| `player_shot_defense_stats.py` | `player_shot_defense_stats` | `LeagueDashPtDefend(PerGame)` |
| `player_shot_detail_stats.py` | `player_shot_detail_stats` | `LeagueDashPlayerPtShot(PerGame)` |
| `player_hustle_stats.py` | `player_hustle_stats` | `LeagueHustleStatsPlayer(PerGame)` |
| `player_gravity_stats.py` | `player_gravity_stats` | `GravityLeaders` |
| `player_on_off_stats.py` | `player_on_off_stats` | `TeamPlayerOnOffDetails`（Base + Advanced） |
| `team_lineup_stats.py` | `team_lineup_stats` | `TeamDashLineups` + `LeagueDashLineups` |
| `league_dash_player_stats.py` | `league_dash_player_stats` | `LeagueDashPtStats(PerGame, Player)` |
| `league_dash_team_stats.py` | `league_dash_team_stats` | `LeagueDashPtStats(PerGame, Team)` |
| `team_background.py` 等 7 个 | `team_*` | `TeamDetails` |
| `team_year.py` | `team_year` | `CommonTeamYears` |
| `team_roster.py` / `team_coach.py` | `team_roster` / `team_coach` | `CommonTeamRoster` |
| `game_schedule.py` | `game_schedule` | `ScheduleLeagueV2` |
| `shot_chart_detail.py` | `shot_chart_detail_{年}` / `shot_chart_league_average` | `ShotChartDetail` |
| `boxscore_matchups.py` | `boxscore_matchups_{年}` | `BoxScoreMatchupsV3` |
| `team_injury_report.py` | `team_injury_report` | ESPN `injuries` |
| `player_contract.py` | `player_contract` | ESPN `teams/{id}/roster`（contracts） |
| `team_payroll.py` | `team_payroll` | 由 `player_contract` + `salary_cap` 汇总 |
| `salary_cap.py` | `salary_cap` | 人工维护（CLI） |
| `team_transaction.py` | `team_transaction` / `player_transaction` | ESPN `transactions` |
| `espn.py` | — | ESPN JSON 封装 + 球队/球员映射 |

公共模块：`config.py`（连接与常量）、`db.py`（建表/补列/分表/写入）、`api.py`（nba_api 限速与重试）、
`espn.py`（ESPN JSON 请求 + 姓名匹配）、`sync.py`（编排）、`legacy_sync.py`（旧版逐球员/逐球队流程，默认不执行）。

## 为什么用批量接口

`PlayerGameLogs` / `TeamGameLogs` / `LeagueDash*` 一次请求即可返回**整个赛季全部球员/球队**
的数据，原逐球员 `PlayerGameLog` 需要上千次请求。一个赛季的常规 + 季后赛：

| 数据 | 请求数 |
| --- | --- |
| 单场明细（球员 + 球队） | 4 |
| 赛季场均（球员 4 类 + 球队 2 类） | 12 |
| 赛季画像（球员打法 2 × 11 + 关键时刻 5 + 降准 6 + 球队打法 2 × 11 + 球队区域防守 1） | 112 |
| 出手细化（6 组共 21 个区间） | 42 |
| 拼抢 / 引力（球员拼抢、球队拼抢、引力各 1 次 × 赛事类型） | 6 |
| 赛季追踪（12 类 × 球员/球队） | 24 |
| 在场/不在场 + 阵容组合（逐队：30 × 2 + 30 × 2 + 2） | 122 |
| 投篮明细 | 2 |

## 数据库分表

`player_game_log`、`team_game_log`、`shot_chart_detail`、`boxscore_matchups` 按 `season_id` 中的赛季年份水平分表：

- `season_id` = `{赛事类型}{4 位赛季年份}`，赛事类型：1 季前赛、2 常规赛、3 全明星赛、4 季后赛。
- 例：`22026`、`42026` 均存放在 `player_game_log_2026` / `team_game_log_2026`。
- `player_game_log` / `team_game_log` / `shot_chart_detail` / `boxscore_matchups` 是汇总全部分表的
  只读视图（`UNION ALL`）；写入由 `db.ShardedTable` 路由到对应分表，首次写入新年份时自动建表并刷新视图。
- 视图不可写：`UPDATE` / `DELETE` 必须直接针对 `team_game_log_{年}`（如赛后战绩重算）。
- 散点图与对位查询请直接查分表（`shot_chart_detail_{年}` / `boxscore_matchups_{年}`），
  避免视图 `UNION` 全部年份。
- 迁移脚本：[team_game_log_shard.sql](./src/nba_stats/sql/team_game_log_shard.sql)（球队单场日志分表）、
  [migrate_season_stats.sql](./src/nba_stats/sql/migrate_season_stats.sql)（赛季场均改造）、
  [migrate_profile_tables.sql](./src/nba_stats/sql/migrate_profile_tables.sql)（赛季画像九张表）、
  [migrate_front_office.sql](./src/nba_stats/sql/migrate_front_office.sql)（球队运营六张表）、
  [migrate_batch_tables.sql](./src/nba_stats/sql/migrate_batch_tables.sql)（补列/回填）；
  完整重建：[recreate_schema.sql](./src/nba_stats/sql/recreate_schema.sql)。
  该文件由 `_rebuild_schema_sql.py` 从线上库反向生成并校验（表结构、分表存储过程、
  视图），改表后重新跑一次即可保持同步：
  ```powershell
  cd src\nba_stats
  python _rebuild_schema_sql.py --check   # 只校验
  python _rebuild_schema_sql.py           # 重新生成
  ```

## 写入策略：一律 upsert

所有写库都走 `db.upsert()`（`INSERT ... ON DUPLICATE KEY UPDATE`），不再有裸 `INSERT`：

- `db.Table.write()` / `db.Table.replace()` / `db.ShardedTable.write()` 内部都是 upsert；
  `replace()` 保留「先按范围删除再写」的语义，用于重跑即刷新的表。
- `upsert()` 会先调用 `db.dedupe_rows()` 按主键去重（保留最后一行），并在丢弃重复行时
  打印 `[表名] 主键重复 N 行`。这样即使接口对同一次查询返回主键相同的行，也不会抛
  `1062 Duplicate entry`，且「哪一行生效」是确定的而不是取决于行序。
- 需要**保留**多条同主键行的表，必须把区分列放进主键（如 `player_play_type_stats` 把
  `team_id` 与 `type_grouping` 放进主键，交易球员按队各留一行、进攻/防守各留一行）；
  如果接口没有可区分列，则应由模块自己先合并（如 `player_shot_defense_stats.merge_segments()`）。

## 在场/不在场与阵容组合

这四张「组合类」接口里，实际只需要两个：

| 接口 | 处理方式 |
| --- | --- |
| `TeamPlayerOnOffDetails` | ✅ 入库（`player_on_off_stats`），Base + Advanced 各一次/队 |
| `TeamPlayerOnOffSummary` | ❌ 冗余。同参数下 `GP/MIN/PLUS_MINUS/OFF_RATING/DEF_RATING/NET_RATING` 与 Details 逐列一致，是 Details 的子集 |
| `TeamDashLineups` | ✅ 入库（`team_lineup_stats`），逐队完整口径 |
| `LeagueDashLineups` | ✅ 只用来补 `lg_*_rank`（联盟排名）。单次最多 2000 行，是逐队并集的**截断版**，不能当完整数据源 |

口径：

- `player_on_off_stats`：一行 = 某队某球员的 `On`（在场）或 `Off`（下场）球队数据。
  `Base` 给的 `min` 是**场均分钟**；`Advanced` 给的 `min_total` 是**总分钟**（Advanced
  口径下 MIN 不随 PerMode 缩放），两者都保留，避免混用。`On` 减 `Off` 就是在场净收益。
- `team_lineup_stats`：一行 = 一个阵容组合（`group_id` 是 `-球员ID-球员ID-...-` 串）。
  `group_quantity` 默认只抓 2（化学反应）和 5（完整阵容），3/4 人与这两者高度重叠却
  会让行数翻倍，需要时改 `GROUP_QUANTITIES`。
  `min_total` 是组合总分钟（场均用 `min_total / gp`），`poss` 是总回合，
  `sum_time_played` 单位是 **0.1 秒**。
- 接口自身有行数上限：`TeamDashLineups` 单队最多 250 行、`LeagueDashLineups` 最多
  2000 行，都按 `MIN` 倒序，所以只丢极低分钟的零星组合。但 `*_RANK` 是按**全联盟完整
  总体**算的（实测某 5 人组 `NET_RATING_RANK = 3972`，远超返回的 2000 行），因此
  `lg_*_rank` 是可信的联盟排名，只是行本身不一定被返回。

```powershell
python main.py lineups --season 2026-27                      # 常规赛 + 季后赛
python main.py lineups --season 2026-27 --season-type "Regular Season"
python main.py lineups --season 2026-27 --team-id 1610612744  # 单队调试
python main.py lineups --season 2026-27 --group-quantity 2 3 4 5
```

## 球队运营数据（ESPN 源）

`nba_api` 不提供伤病、薪资、交易数据，这几张表改走 ESPN 公开 JSON（`espn.py`）：

| 表 | 内容 | 关键列 | 请求数 |
| --- | --- | --- | --- |
| `team_injury_report` | 伤病名单每日快照 | `player_id`、`first_reported_date`（受伤日期）、`expected_return_date`（预期复出）、`days_out` | 2 |
| `player_contract` | 球员薪资（按赛季合同历史 + 当前合同细节） | `salary`、`years_remaining`、`trade_kicker_*`、`trade_restriction` | 31 |
| `team_payroll` | 球队薪资空间 | `payroll`、`cap_space`、`tax_space`、`first/second_apron_space` | 0（本地汇总） |
| `team_transaction` | 交易 / 签约流水 | `transaction_type`、`description`、`txn_date` | 2 |
| `player_transaction` | 球员级交易 / 签约流水（由描述解析） | `person_id`、`event_type`、`direction`、`from_team_id` / `to_team_id` | 0（本地解析） |
| `salary_cap` | 工资帽 / 奢侈税线 / 两道土豪线 | `salary_cap`、`luxury_tax_line`、`first_apron`、`second_apron` | 0（人工维护） |

- **伤病**用 ESPN 而不是 NBA 官方伤病报告：官方报告是每日一份 PDF，只有
  Out / Doubtful / Questionable 状态，**没有预期复出时间**；ESPN 的
  `details.returnDate` 才有。同一伤情的 `injury_id` 稳定，因此
  `first_reported_date` 由跨快照累计的最早 `report_date` 得到（即受伤日期）。
- **工资帽金额没有任何免费接口**（HoopsHype 402、Spotrac / Basketball-Reference /
  RealGM / Tankathon 全 403），所以 `salary_cap` 是人工维护表：
  ```powershell
  python main.py salary-cap --season 2026-27 --cap 165000000 --tax 200000000 `
      --first-apron 195000000 --second-apron 208000000
  ```
  阈值缺失时 `team_payroll.cap_space` 等为 NULL，但 `payroll` 仍是精确值。
- **交易流水** ESPN 只保留当前自然年（`requestedYear` 不随参数变化），且只给自然语言
  描述，因此原文入库 + 关键词分类（Trade / Waiver / Signing / Draft / Coach /
  Suspension / Injury / Retirement / Other）。
- **球员级流水**由 `team_transaction.build_player_rows()` 从描述里解析：按动词
  （Acquired / Signed / Waived / Traded / Claimed …）判断球员是加入还是离开，
  `from_team_id` / `to_team_id` 从「from <队>」「sent … to <队>」中提取；教练与管理岗
  流水（如 `Fired head coach Doug Christie`）整句跳过，避免把历史球员当成当事人。
- **`player.team_id` 会被交易流水回写**：`python main.py transactions` 按
  `(txn_date, event_seq)` 取每名球员最新一条球队变动，例如 Jalen Green 的
  PHX → NOP 交易会在同一次运行里更新 `player.team_id`。`reference` 在刷新
  `player` 后会再套用一次流水，抵消 `PlayerIndex` 对刚完成交易的延迟。裁掉
  （waived / released）只在流水与档案一致时置 0（自由球员），避免覆盖之后又签约的球队。
- **选秀权没有单独建表**：`player` 已有 `draft_year` / `draft_round` / `draft_number`，
  历史选秀直接从 `player` 筛选即可；未来选秀权归属无可用数据源。
- ESPN 与 NBA 的球队缩写有 6 处不一致（GS/GSW、NO/NOP、NY/NYK、SA/SAS、UTAH/UTA、
  WSH/WAS），`espn.nba_abbreviation()` 统一转换。
- ESPN 只给自家 athlete id，`player_id` 由 `espn.PlayerMatcher` 按姓名回查 `player`：
  实测全联盟 531 名球员 + 101 条伤病 100% 匹配（同名多行时优先在役且 `from_year` 最大者）。
- `team_payroll.player_count` / `payroll` 只统计 **ESPN 有当季薪资记录**的球员：当季合同
  到期、双向合同或尚未公布续约的球员在 ESPN `contracts` 里没有当季条目（如 2026-27 的
  LAL 只有 8 人、DEN 只有 10 人有记录），因此 payroll 是「已知合同的下限」，各队完整度
  不同。要补齐名单请对照 `team_roster`。

## 环境要求

- Python 3.13+

## 安装

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 运行

```powershell
cd src\nba_stats
python main.py schema                     # 建表 / 补列 / 刷新视图
python main.py reference --season 2026-27 # 球队档案、球员、名单、赛程
python main.py season --season 2026-27    # 单赛季比赛数据（默认常规赛+季后赛）
python main.py profiles --season 2026-27  # 只刷赛季画像（球员/球队打法、关键时刻、降准、出手细化等）
python main.py all --from-season 2024-25 --to-season 2026-27
python main.py awards --limit 100         # 逐球员荣誉（请求量大）
python main.py current                    # 伤病 + 薪资空间 + 交易流水（约 35 次请求）
python main.py injuries                   # 只抓当天伤病快照
python main.py salaries                   # 只抓球员合同并重算球队薪资空间
python main.py transactions               # 抓交易流水 + 解析球员级流水 + 回写 player.team_id
python main.py backfill                   # 一次性补齐历史 season_id / team_id
```

可选参数：

- `--no-season-stats`：跳过赛季场均（`player_season_stats` / `team_season_stats`）；
- `--no-profiles`：跳过赛季画像（球员/球队打法 / 球队区域防守 / 关键时刻 / 降准，一季 112 次请求）；
- `--no-shot-detail`：跳过出手细化（一季 42 次请求）；
- `--no-effort`：跳过拼抢/引力（`player_hustle_stats` / `team_hustle_stats` / `player_gravity_stats`）；
- `--no-shot-chart` / `--no-pt-stats`：跳过投篮明细 / 赛季追踪；
- `--matchups [--matchups-limit N]`：逐场抓取球员对位（一季 1200+ 次请求，默认关闭）；
- `legacy-players` / `legacy-teams`：旧版逐条拉取，仅用于补数据。

球队运营数据相关：

- `injuries [--date YYYY-MM-DD]`：抓伤病快照，同一天重跑会覆盖当天那批行；
- `salaries`：抓 30 支球队名单的合同历史，然后重算 `team_payroll`；
- `transactions`：抓当前自然年的交易 / 签约流水，同时生成 `player_transaction` 并回写
  `player.team_id`（刚完成的交易不必等 NBA 的 `PlayerIndex` 更新）；
- `current`：以上三个一起跑；
- `salary-cap --season 2026-27 --cap ... --tax ...`：维护工资帽阈值并立刻重算该赛季薪资空间。

## 每日增量同步（dailyTask.py）

`main.py` 是「按赛季重建」，`dailyTask.py` 是「按比赛日增量」，只更新当天有比赛的球队与球员。

```powershell
cd src\nba_stats
python dailyTask.py                          # 美东今天
python dailyTask.py --us-date 2026-12-03     # 补/重跑指定比赛日
python dailyTask.py --dry-run                # 只侦查赛程，不请求/不写库
python dailyTask.py --scope league           # 联赛级抓取（请求更少，写入行相同）
python dailyTask.py --skip-injuries --skip-shot-chart --skip-matchups
python dailyTask.py --skip-lineups            # 跳过在场/不在场与阵容组合（约 16 次请求）
python dailyTask.py --attempts 3 --retry-wait 90   # 接口限流时整轮重试
python ./src/nba_stats/main.py season --season 2018-19 --matchups
```

**日期口径**：NBA 的「比赛日」是美东日期。北京 2026-12-04 时美东仍是 2026-12-03，
若按北京时间取数会拿到「明天的比赛」（通常为空）。脚本默认用 `America/New_York`
的今天，并统一转成接口要求的 `MM/DD/YYYY`；`--us-date` 只接受美国日期。

**更新范围**（当天美东日期有比赛时）：

| 表 | 抓取方式 | 写入方式 |
| --- | --- | --- |
| `team_game_log_{年}` | `TeamGameLogs` 按 `DateFrom/DateTo` 取当天（1 次） | 只写当天行，再按库中完整赛程重算这几队的 `w`/`l`/`w_pct` |
| `player_game_log` | `PlayerGameLogs` 按日期取当天（1 次） | 只写当天 `game_id` 的行（分表 + 视图） |
| `boxscore_matchups` | 逐场 `BoxScoreMatchupsV3`（每场 1 次） | 尚无对位数据时跳过，下次运行自动补 |
| `shot_chart_detail` | `ShotChartDetail` 按当天日期（1 次） | 只写当天出手；`shot_chart_league_average` 随之刷新 |
| `team_season_stats` / `league_dash_team_stats` | 球队级，按 `team_id` 逐队 | 只 upsert 当天球队的行 |
| `player_season_stats` / `league_dash_player_stats` / `player_clutch_stats` / `player_shot_defense_stats` / `player_shot_detail_stats` / `player_hustle_stats` / `player_play_type_stats` / `player_gravity_stats` | 联赛级抓取（`player_play_type_stats` 为进攻/防守各 11 种打法），取回后按当天球员筛选 | 只 upsert 当天出场球员的行 |
| `team_play_type_stats` | 联赛级抓取（进攻/防守各 11 种打法），取回后按当天球队筛选 | 只 upsert 当天出场球队的行 |
| `team_shot_defense_stats` / `team_hustle_stats` | 球队级，按 `team_id` 逐队（`scope=league` 时联赛级 1 次） | 只 upsert 当天出场球队的行 |
| `player_on_off_stats` | 球队级，`TeamPlayerOnOffDetails` 逐队 × 2（Base + Advanced） | 只 upsert 当天球队的行（换队球员按队各一行） |
| `team_lineup_stats` | `TeamDashLineups` 逐队 × 组合人数 + `LeagueDashLineups` 每个组合人数 1 次 | 逐队写完整阵容，联赛级结果只补 `lg_*_rank` |
| `team_injury_report` | ESPN，仅在跑「美东今天」时抓 | 当天快照（同一天重跑覆盖） |

**为什么球员级表不按 `team_id` 逐队抓**：`LeagueDash*` 的 `team_id_nullable` 返回的是
**该队分段落**而不是全季合计。实测 2025-26 Harden（赛季中被 LAC 交易到 CLE）：
全联盟口径 `GP 70`，按 CLE 过滤 `GP 26`，按 LAC 过滤查不到本人。逐队抓取会把交易球员的
全季行静默覆盖成单队行，因此球员级表一律联赛级抓取（1 次请求即返回几百行），
再按当天球队/球员筛掉不需要的行。球队级表（`team_season_stats`、`league_dash_team_stats`）
一行就是该队自身，按 `team_id` 过滤口径不变，才走逐队。

**`--scope` 取舍**（2026-12-03 实测，3 场比赛 / 6 支球队，仅统计各表抓取请求）：

| scope | 请求数 | 写入行数 |
| --- | --- | --- |
| `targeted`（默认） | 148 | 完全相同 |
| `league` | 78 | 完全相同 |

差异来自球队级表：`league_dash_team_stats` 12 → 72 次（12 类 measure × 6 队）、
`team_season_stats` 2 → 12 次（2 类 × 6 队），以及 `team_shot_defense_stats` /
`team_hustle_stats`（联赛级各 1 次 → 每队各 1 次）；其余表两种 scope 请求数一致。
`targeted` 的收益是 payload 从「全联盟 30 行」降到「单队 1 行」，写入内容两者一致，按需选择。

**当天没有比赛**：只抓伤病快照（`team_injury_report` 是按日期累积的快照表），其余表不动。
本地 `game_schedule` 有赛程但接口还没数据时会明确提示「比赛还没打完或数据未生成」。
赛季类型未知时按 `Regular Season → Playoffs → Preseason` 依次试探，某一类型整季无数据
（如季前赛已结束）只打印提示并继续，不会中断整轮同步。

## 已知差异

- 球队 `TOV`：`team_game_log` 是球员失误之和，`LeagueDashTeamStats` 还包含球队失误，
  两者相差约 1-2%。
- 四要素的 `EFG_PCT`、`FTA_RATE` 可由基础数据精确算出，但 `TM_TOV_PCT`、`OREB_PCT`
  的官方口径与推算值有偏差，因此直接取官方赛季值（`team_season_stats`）。
- `player_game_log.team_id` 只能按 `matchup` 缩写匹配当前 30 支球队，历史缩写
  （NJN / SEA / VAN / NOH / WSB 等）保持 NULL。
- 赛季场均一律 `PerGame`：百分比与效率类（TS%、USG%、ORtg/DRtg）与官方一致；
  计数类（PTS、REB…）为小数，赛季总计请用 `player_game_log` 聚合。
- `team_season_stats.min` 是赛季总分钟（NBA 端不随 `PerGame` 缩放）；
  `player_season_stats.min` 已统一换算为场均分钟（`Usage` 类接口返回的总分钟也在
  `player_season_stats._normalize_min` 中折算）。
- `player_game_log.min` 按整分钟存储（INT），而官方赛季场均用真实秒数计算，
  两者可能相差 0.1-0.3 分钟。
- `to_date()` 现在同时接受 `MM/DD/YYYY`（NBA 接口的日期格式）与 ISO 格式；
  之前的格式列表只有 `%m/%d/%Y %H:%M:%S`，会让 `--us-date` 的本地过滤把行全丢掉。
- 「防守降准」在 `player_shot_defense_stats` 里：整体用 `d_fg_pct - normal_fg_pct`
  （即 `pct_plusminus`，负值表示比平均防得好），分距离分组用同类列与 `plusminus`；
  `boxscore_matchups` 只能给出「被对位者的命中率」原始值，缺少联盟平均对标。
- `LeagueDashPtDefend` 没有 `per_mode_detailed` 参数，只有 `defense_category` +
  `per_mode_simple`；各分组返回的列名不同（整体 `D_FG_*`，分距离 `FG2_*` / `LT_06_*` /
  `GT_15_*`），因此 `player_shot_defense_stats` 是它们的并集，一行只填本分组用到的列。
- **`LeagueDashPtDefend` 对赛季中被交易的球员返回两行**，而两行的 `PLAYER_LAST_TEAM_ID`
  都写成「赛季最终球队」，没有任何列能区分它们（实测 2013-14 Jordan Hamilton：GP 20 与
  GP 37 两行同为 HOU；同类还有 2014-15 Pondexter、2017-18 Brewer、2022-23 Bridges）。
  两段场次互不重叠，所以 `player_shot_defense_stats.merge_segments()` 按段还原总量再合成：
  `场均值 × GP` 求总量、累加后除以总 GP，命中率用出手总量重算、联盟期望命中率用出手量加权
  （直接相加或简单平均都会算错）。注意该接口自报的 GP 与 `player_game_log` 会有 1-3 场差异
  （如 Bridges 2022-23：26 + 56 = 82，实际 83 场），这是源数据本身的口径差异。
- `SynergyPlayTypes` 的 `play_type_nullable` 留空返回 0 行，必须按打法逐个请求；
  交易球员同一打法按球队各一行（主键含 `team_id`，如 2025-26 Harden：LAC + CLE），
  按球员汇总时计数列求和、比率列按 `poss` 加权。
- `player_play_type_stats` 与 `team_play_type_stats` 都同时保存
  `type_grouping="Offensive"`（己方进攻）与 `"Defensive"`（防守时面对对手各打法，
  `play_type` 仍是对手打法），覆盖全部 11 种打法；两张表主键均含 `type_grouping`，
  旧版 `player_play_type_stats` 会在 `ensure_schema` 时回填旧行并重建主键。
- `team_shot_defense_stats` 来自 `LeagueDashTeamShotLocations(Opponent, By Zone)`，
  区域是**投篮区域**而非联防阵型；每区域三列为对手（Opponent）口径，列名带 `_opp_`。
  `corner_3_opp_*` 是左右底角三分合计，与 `left_corner_3_*` / `right_corner_3_*`
  重复，汇总整体命中率时不要同时相加。
- `team_hustle_stats` 与 `player_hustle_stats` 同为 `PerGame` 口径，计数列是场均；
  球队级只有 `box_outs` / 卡位比例，没有球员级的 `box_out_player_rebs` 等列。
- `player_hustle_stats` 是本地唯一能给出「掩护」与「篮板对抗」的表：
  `screen_assists` / `screen_ast_pts`（掩护次数与掩护助攻得分）、
  `box_outs` / `box_out_player_rebs`（卡位次数与卡位后自己拿板 = 把握几率）、
  `box_out_player_team_rebs`（卡位让板）。`PerGame` 下全部计数列都是场均。
  注意列名是 `box_outs`（接口字段 `BOX_OUTS`），不是 `boxouts`。
- `player_gravity_stats` 的 `GravityLeaders` 没有 PerMode，但实测 `minutes` / `pts` /
  `reb` / `ast` 与 `player_season_stats` 的场均一致（东契奇 36.4 分钟 / 36.3 分），
  可按场均理解；`gravity_score` 是「每场累计引力」，`avg_gravity_score` 是「每帧平均引力」，
  两者量纲接近，比较球员建议用后者的同时看 `frames` 样本量。
  引力可以为负（防守人反而被拉离），全联盟区间约 −14 ~ +19。
- `FGM` / `FGA` 在 `Advanced` / `Scoring` 视图即使 `PerGame` 也返回**赛季总计**
  （`player_season_stats` 保留官方原值，`player_clutch_stats` 已折算成场均）；
  `POSS` 一律是赛季总回合，不随 `PerMode` 缩放。
- `player_clutch_stats` 固定「最后 5 分钟、分差 ≤5」，`clutch_time` / `point_diff`
  也作为列存储，便于将来并列保存多个窗口。
- 出手细化用的是联盟级 `LeagueDashPlayerPtShot`（21 次请求覆盖全联盟，数值与逐球员
  `PlayerDashPtShots` 完全一致），因此 `closest_defender10ft_plus`（10 英尺外出手按
  最近防守人拆分）和 `general` 的 `Other` 残差桶无法入库——前者没有联盟级参数，
  后者传 `"Other"` 返回空结果集。因此 `general` 与 `closest_defender` 各区间
  `fga` 之和比分组的 `overall` 少 0.1-0.2（场均）。
- **`tm_tov_pct` 的量纲随接口而变**：`player_season_stats`（`LeagueDashPlayerStats`）
  给的是 0-100 的数（如 19.6 表示 19.6%），而 `player_on_off_stats`（`TeamPlayerOnOffDetails`）
  给的是 0-1 的小数（如 0.163）。同一列名在两张表里含义不同，读取时不能直接比较。
- `player_shot_defense_stats.d_fga` 是 `PerGame` 口径的**场均被对位出手数**（如 10.5），
  不是赛季总出手；按「被对位出手数 ≥ 100」之类阈值筛样本会得到空集，应该用 `gp` 筛。
- 在场/不在场的 `min` / `min_total` 同样是两种口径（`Base` 的 `MIN` 是场均、
  `Advanced` 的 `MIN` 是总分钟），`TeamDashLineups` 的 `MIN` 也是总分钟：
  **Advanced 视图的 `MIN` 不随 `PerMode` 缩放**，只有 Base 会。
- `TeamDashLineups` 单队最多返回 250 行、`LeagueDashLineups` 最多 2000 行（都按
  `MIN` 倒序），所以极低分钟的零星组合会缺失；但 `*_RANK` 是按全联盟完整总体算的
  （实测某 5 人组 `NET_RATING_RANK = 3972`，远超返回的 2000 行），排名列仍然可信。
- **`ShotChartDetail` 不能整季一次抓**（2026-12 实测）：2021-22 / 2022-23 / 2023-24
  的整季请求返回 **HTTP 500 空 body**（`JSONDecodeError`）；2024-25 / 2025-26 有时返回
  200 但**只有 102400 行且中途截断**（按行数截断，不报错）。因此 `shot_chart_detail.sync`
  改为按日期窗口抓取，失败或「行数顶到上限且最晚一场早于窗口末端」时二分重试：
  整季 → 两半 → 四段，实测 2021-22 / 2022-23 各 4 次请求即可拿全 21.7 万次出手 /
  1230 场。连续失败 8 个窗口即熔断跳过，不会让 `main.py all` 整体中断。

