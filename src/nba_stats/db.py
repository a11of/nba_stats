"""数据库连接、值转换、建表与写入的通用工具。

设计要点：
* ``Column`` 描述一列的名字、SQL 类型和取值转换函数；
* ``Table`` 负责单表的建表/补列/写入；
* ``ShardedTable`` 在此基础上按 ``season_id`` 年份水平分表，并维护 UNION ALL 汇总视图。
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, NamedTuple, Sequence

import pymysql

from nba_stats import config

SEASON_ID_PATTERN = re.compile(r"[1-4][0-9]{4}")
_MISSING_TEXT = {"", "-", " ", "Undrafted", "None", "null", "NULL"}
_FLOAT_SPECIAL = (float("inf"), float("-inf"))


class Column(NamedTuple):
    name: str
    sql_type: str
    convert: Callable[[Any], Any]


# ---------------------------------------------------------------------------
# 值转换
# ---------------------------------------------------------------------------


def to_int(value: Any) -> int | None:
    """数值转 int；小数四舍五入（NBA 的 MIN 以小数分钟返回）。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in _FLOAT_SPECIAL:
            return None
        return int(round(value))
    text = str(value).strip()
    if text in _MISSING_TEXT:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if number != number or number in _FLOAT_SPECIAL:
        return None
    return int(round(number))


def to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if text in _MISSING_TEXT:
            return None
        try:
            number = float(text)
        except (TypeError, ValueError):
            return None
    if number != number or number in _FLOAT_SPECIAL:
        return None
    return number


def to_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if text in _MISSING_TEXT else text


def to_date(value: Any) -> date | None:
    """支持 'YYYY-MM-DD…'、'YYYYMMDD'、'Nov 23, 2026'、'AUG 26, 1989'。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text[:10]):
        return date.fromisoformat(text[:10])
    if re.fullmatch(r"\d{8}", text):
        return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    for fmt in (
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y-%m-%dT%H:%M:%S",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def to_datetime(value: Any) -> datetime | None:
    """解析 ISO 8601（'Z' 视为 UTC）或 'YYYY-MM-DD HH:MM:SS'，返回无时区 datetime。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=None)


def to_beijing(value: Any) -> datetime | None:
    """UTC 转东八区（无时区 datetime）。"""
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)


def to_seconds(value: Any) -> int | None:
    """'1:32' -> 92；'37:59' -> 2279；'240:00' -> 14400。"""
    if value is None or value == "":
        return None
    text = str(value).strip()
    if ":" not in text:
        return to_int(text)
    parts = text.split(":")
    try:
        numbers = [int(p) for p in parts]
    except ValueError:
        return None
    seconds = 0
    for number in numbers:
        seconds = seconds * 60 + number
    return seconds


def _infer_convert(sql_type: str) -> Callable[[Any], Any]:
    upper = sql_type.upper()
    if "INT" in upper:
        return to_int
    if any(key in upper for key in ("DECIMAL", "DOUBLE", "FLOAT")):
        return to_float
    if upper.startswith("DATETIME") or upper.startswith("TIMESTAMP"):
        return to_datetime
    if upper.startswith("DATE"):
        return to_date
    return to_text


def col(name: str, sql_type: str, convert: Callable[[Any], Any] | None = None) -> Column:
    return Column(name, sql_type, convert or _infer_convert(sql_type))


def int_col(name: str) -> Column:
    return col(name, "INT")


def double_col(name: str) -> Column:
    return col(name, "DOUBLE")


def text_col(name: str, length: int = 100) -> Column:
    return col(name, f"VARCHAR({length})")


# ---------------------------------------------------------------------------
# 连接
# ---------------------------------------------------------------------------


def connect_mysql() -> pymysql.connections.Connection:
    return pymysql.connect(
        host=config.MYSQL_HOST,
        port=config.MYSQL_PORT,
        user=config.MYSQL_USER,
        password=config.MYSQL_PASSWORD,
        database=config.DATABASE,
        charset="utf8mb4",
        autocommit=False,
    )


# ---------------------------------------------------------------------------
# 行构造
# ---------------------------------------------------------------------------


def build_rows(
    headers: Sequence[str],
    data: Iterable[Sequence[Any]],
    columns: Sequence[Column],
    mapping: Sequence[tuple[str | None, str]],
    fixed: dict[str, Any] | None = None,
) -> list[tuple]:
    """按 ``mapping`` 把 API 行转成数据库行。

    ``mapping`` 的元素为 ``(API 字段, 数据库字段)``；API 字段为 ``None`` 时取 ``fixed``。
    """
    converters = {c.name: c.convert for c in columns}
    index = {name: pos for pos, name in enumerate(headers)}
    fixed = fixed or {}
    rows: list[tuple] = []
    for raw in data:
        row = []
        for api_name, db_name in mapping:
            if api_name is None:
                value = fixed.get(db_name)
            else:
                pos = index.get(api_name)
                value = raw[pos] if pos is not None else None
            row.append(converters[db_name](value))
        rows.append(tuple(row))
    return rows


def build_rows_from_headers(
    headers: Sequence[str],
    data: Iterable[Sequence[Any]],
    columns: Sequence[Column],
    fixed: dict[str, Any] | None = None,
) -> list[tuple]:
    """按「API 列名小写 = 数据库列名」的约定构造行。

    适用于 ``LeagueDash*`` 这类列名与表结构一一对应的汇总接口；
    ``fixed`` 用于补 ``season_id`` 等接口不返回的列。
    """
    fixed = fixed or {}
    converters = {c.name: c.convert for c in columns}
    index = {str(name).lower(): position for position, name in enumerate(headers)}
    rows: list[tuple] = []
    for raw in data:
        record = {name: raw[position] for name, position in index.items()}
        record.update(fixed)
        rows.append(tuple(converters[c.name](record.get(c.name)) for c in columns))
    return rows


def infer_columns(
    headers: Iterable[str],
    *,
    skip: Iterable[str] = (),
    text_columns: dict[str, str] | None = None,
    int_columns: Iterable[str] = (),
    default_type: str = "DOUBLE",
) -> list[Column]:
    """按 API 列名推导表结构，用于列集合随参数变化的接口（如 LeagueDashPtStats）。"""
    skip = {str(name).lower() for name in skip}
    text_columns = {k.lower(): v for k, v in (text_columns or {}).items()}
    int_columns = {str(name).lower() for name in int_columns}
    columns: list[Column] = []
    seen: set[str] = set()
    for header in headers:
        name = str(header).lower()
        if name in skip or name in seen:
            continue
        seen.add(name)
        if name in text_columns:
            columns.append(col(name, text_columns[name]))
        elif name in int_columns:
            columns.append(col(name, "INT"))
        else:
            columns.append(col(name, default_type))
    return columns


def per_game_minutes(
    rows: Sequence[tuple],
    columns: Sequence[Column],
    measure_type: str,
    total_measures: Iterable[str] = ("Usage",),
) -> list[tuple]:
    """部分 measure 的 ``MIN`` 是赛季总分钟（不随 PerMode 缩放），这里换算成场均。

    已知 ``Usage`` 视图有此行为（``player_season_stats`` 与 ``player_clutch_stats`` 都受影响），
    统一为场均可避免同一列在不同 measure 下口径不一致。
    """
    if measure_type not in set(total_measures):
        return list(rows)
    names = [c.name for c in columns]
    if "min" not in names or "gp" not in names:
        return list(rows)
    pos_min, pos_gp = names.index("min"), names.index("gp")
    fixed = []
    for row in rows:
        values = list(row)
        minutes, games = values[pos_min], values[pos_gp]
        if minutes is not None and games:
            values[pos_min] = round(minutes / games, 3)
        fixed.append(tuple(values))
    return fixed


def chunks(rows: Sequence[tuple], size: int) -> Iterable[Sequence[tuple]]:
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


# ---------------------------------------------------------------------------
# 通用 SQL 操作
# ---------------------------------------------------------------------------


def _identifier(name: str) -> str:
    return f"`{name}`"


def existing_columns(conn, table: str) -> set[str]:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
            (table,),
        )
        return {row[0] for row in cursor.fetchall()}


def object_type(conn, name: str) -> str | None:
    """返回 'BASE TABLE' / 'VIEW' / None。"""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT TABLE_TYPE FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
            (name,),
        )
        row = cursor.fetchone()
        return row[0] if row else None


def primary_key_columns(conn, table: str) -> list[str]:
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
            "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION",
            (table,),
        )
        return [row[0] for row in cursor.fetchall()]


def drop_table(conn, table: str) -> None:
    with conn.cursor() as cursor:
        cursor.execute(f"DROP TABLE IF EXISTS {_identifier(table)}")


def table_exists(conn, name: str) -> bool:
    return object_type(conn, name) is not None


def dedupe_rows(
    rows: Sequence[tuple],
    columns: Sequence[str],
    primary_keys: Sequence[str],
) -> tuple[list[tuple], int]:
    """按主键去重，保留最后出现的一行；返回 ``(行, 被丢弃的重复行数)``。

    接口本身会返回主键相同的多行，典型是 ``LeagueDashPtDefend``：赛季中被交易的球员
    会有两段球队区间，而两段的 ``PLAYER_LAST_TEAM_ID`` 都是「赛季最终球队」，没有任何
    列能区分它们（例：2013-14 Jordan Hamilton，GP 20 与 GP 37 两行同为 HOU）。

    这类行直接 INSERT 会触发 1062；MySQL 的多行 ``INSERT ... ON DUPLICATE KEY UPDATE``
    虽然能容忍同批重复键，但「哪一行最终生效」依赖行序，属于隐式行为。因此统一在写入前
    显式去重，让结果可预测。需要保留两段完整信息的表应把区分列放进主键。
    """
    if not primary_keys:
        return list(rows), 0
    try:
        positions = [list(columns).index(key) for key in primary_keys]
    except ValueError:
        return list(rows), 0
    index_of: dict[tuple, int] = {}
    kept: list[tuple] = []
    for row in rows:
        key = tuple(row[position] for position in positions)
        position = index_of.get(key)
        if position is None:
            index_of[key] = len(kept)
            kept.append(row)
        else:
            kept[position] = row
    return kept, len(rows) - len(kept)


def upsert(
    conn,
    table: str,
    columns: Sequence[str],
    rows: Sequence[tuple],
    primary_keys: Sequence[str],
    chunk_size: int = 1000,
) -> int:
    """INSERT ... ON DUPLICATE KEY UPDATE；写入前按主键去重。

    去重是必要的：接口偶尔对同一次查询返回主键相同的行（见 :func:`dedupe_rows`），
    若直接 INSERT 会抛 1062，而交给 MySQL 的 ``ON DUPLICATE KEY UPDATE`` 处理时
    「哪一行生效」又取决于行序。显式去重让写入结果确定、可重跑。
    """
    if not rows:
        return 0
    columns = list(columns)
    rows, dropped = dedupe_rows(rows, columns, primary_keys)
    if dropped:
        print(f"[{table}] 主键重复 {dropped} 行，已按「后一行覆盖」去重")
    col_sql = ", ".join(_identifier(c) for c in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    updates = [c for c in columns if c not in primary_keys]
    if updates:
        tail = "ON DUPLICATE KEY UPDATE " + ", ".join(
            f"{_identifier(c)} = VALUES({_identifier(c)})" for c in updates
        )
    else:
        tail = "ON DUPLICATE KEY UPDATE " + _identifier(columns[0]) + " = " + _identifier(columns[0])
    sql = f"INSERT INTO {_identifier(table)} ({col_sql}) VALUES ({placeholders}) {tail}"
    with conn.cursor() as cursor:
        for chunk in chunks(rows, chunk_size):
            cursor.executemany(sql, chunk)
    return len(rows)


def delete_where(conn, table: str, where: str, params: Sequence[Any] = ()) -> int:
    with conn.cursor() as cursor:
        return cursor.execute(f"DELETE FROM {_identifier(table)} WHERE {where}", params or ())


def select(
    conn,
    table: str,
    columns: Sequence[str],
    where_clause: str | None = None,
    where_params: Sequence[Any] = (),
) -> list[tuple]:
    col_sql = ", ".join(_identifier(c) for c in columns)
    sql = f"SELECT {col_sql} FROM {_identifier(table)}"
    if where_clause:
        sql += f" WHERE {where_clause}"
    with conn.cursor() as cursor:
        cursor.execute(sql, where_params or ())
        return list(cursor.fetchall())


# ---------------------------------------------------------------------------
# 表对象
# ---------------------------------------------------------------------------


class Table:
    """单表：负责建表、补齐新增列、建索引与写入。"""

    def __init__(
        self,
        name: str,
        columns: Sequence[Column],
        primary_keys: Sequence[str],
        indexes: Sequence[tuple[str, Sequence[str]]] = (),
    ) -> None:
        self.name = name
        self.columns = list(columns)
        self.primary_keys = list(primary_keys)
        self.indexes = [(index_name, list(cols)) for index_name, cols in indexes]
        # 同一进程内避免重复查询 information_schema
        self._ensured_tables: set[str] = set()

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    # -- DDL ---------------------------------------------------------------
    def create_sql(self, table: str | None = None) -> str:
        table = table or self.name
        definitions = []
        for column in self.columns:
            null_sql = "NOT NULL" if column.name in self.primary_keys else "NULL"
            definitions.append(f"{_identifier(column.name)} {column.sql_type} {null_sql}")
        definitions.append(
            "PRIMARY KEY (" + ", ".join(_identifier(c) for c in self.primary_keys) + ")"
        )
        for index_name, index_columns in self.indexes:
            definitions.append(
                f"KEY {_identifier(index_name)} ("
                + ", ".join(_identifier(c) for c in index_columns)
                + ")"
            )
        return (
            f"CREATE TABLE IF NOT EXISTS {_identifier(table)} (\n  "
            + ",\n  ".join(definitions)
            + "\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )

    def ensure(self, conn, table: str | None = None) -> None:
        table = table or self.name
        if table in self._ensured_tables:
            return
        if object_type(conn, table) is None:
            with conn.cursor() as cursor:
                cursor.execute(self.create_sql(table))
        self.add_missing_columns(conn, table)
        self.ensure_indexes(conn, table)
        self._ensured_tables.add(table)

    def add_missing_columns(self, conn, table: str) -> None:
        existing = existing_columns(conn, table)
        for column in self.columns:
            if column.name in existing:
                continue
            with conn.cursor() as cursor:
                cursor.execute(
                    f"ALTER TABLE {_identifier(table)} "
                    f"ADD COLUMN {_identifier(column.name)} {column.sql_type} NULL"
                )

    def ensure_indexes(self, conn, table: str) -> None:
        if not self.indexes:
            return
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
                (table,),
            )
            existing = {row[0] for row in cursor.fetchall()}
        for index_name, index_columns in self.indexes:
            if index_name in existing:
                continue
            with conn.cursor() as cursor:
                cursor.execute(
                    f"CREATE INDEX {_identifier(index_name)} ON {_identifier(table)} ("
                    + ", ".join(_identifier(c) for c in index_columns)
                    + ")"
                )

    # -- 写入 ---------------------------------------------------------------
    def write(self, conn, rows: Sequence[tuple]) -> int:
        if not rows:
            return 0
        self.ensure(conn)
        return upsert(conn, self.name, self.column_names, rows, self.primary_keys)

    def replace(self, conn, rows: Sequence[tuple], where: str, params: Sequence[Any]) -> int:
        """先按条件删除再 upsert：重跑即刷新，且不怕接口返回重复主键。

        删除用 ``where`` 限定本次抓取的范围（赛季 / 球队 / 快照日期），upsert 再逐行
        覆盖，因此即使同批数据里有重复主键、或与上一轮残留行冲突，也不会抛 1062。
        """
        self.ensure(conn)
        delete_where(conn, self.name, where, params)
        return upsert(conn, self.name, self.column_names, rows, self.primary_keys)


class ShardedTable(Table):
    """按 ``season_id`` 年份水平分表，并维护 ``{name}`` 汇总视图。"""

    def __init__(
        self,
        name: str,
        columns: Sequence[Column],
        primary_keys: Sequence[str],
        season_column: str = "season_id",
        indexes: Sequence[tuple[str, Sequence[str]]] = (),
    ) -> None:
        super().__init__(name, columns, primary_keys, indexes)
        self.season_index = self.column_names.index(season_column)

    def table_for(self, season_id: Any) -> str:
        text = "" if season_id is None else str(season_id).strip()
        if not SEASON_ID_PATTERN.fullmatch(text):
            raise ValueError(
                f"非法 season_id: {season_id!r}，应为 {{1-4}}{{4 位年份}}（如 22026）"
            )
        return f"{self.name}_{text[1:]}"

    def shard_tables(self, conn) -> list[str]:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT TABLE_NAME FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' "
                "AND TABLE_NAME REGEXP %s ORDER BY TABLE_NAME",
                (f"^{self.name}_[0-9]{{4}}$",),
            )
            return [row[0] for row in cursor.fetchall()]

    def ensure_all(self, conn) -> list[str]:
        tables = self.shard_tables(conn)
        for table in tables:
            self.ensure(conn, table)
        return tables

    def refresh_view(self, conn) -> None:
        if object_type(conn, self.name) == "BASE TABLE":
            raise RuntimeError(
                f"{self.name} 仍是实体表，无法创建汇总视图；请先执行迁移脚本"
            )
        tables = self.ensure_all(conn)
        if not tables:
            with conn.cursor() as cursor:
                cursor.execute(f"DROP VIEW IF EXISTS {_identifier(self.name)}")
            return
        column_sql = ", ".join(_identifier(c) for c in self.column_names)
        union_sql = " UNION ALL ".join(
            f"SELECT {column_sql} FROM {_identifier(t)}" for t in tables
        )
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE OR REPLACE VIEW {_identifier(self.name)} AS {union_sql}"
            )

    def write(self, conn, rows: Sequence[tuple], refresh: bool = True) -> int:
        if not rows:
            return 0
        grouped: dict[str, list[tuple]] = {}
        for row in rows:
            table = self.table_for(row[self.season_index])
            grouped.setdefault(table, []).append(row)
        for table, table_rows in grouped.items():
            self.ensure(conn, table)
            upsert(conn, table, self.column_names, table_rows, self.primary_keys)
        if refresh:
            self.refresh_view(conn)
        return len(rows)


def season_id_for(season_year: Any, season_type: str) -> str:
    """'2026-27' + 'Regular Season' -> '22026'。"""
    text = str(season_year or "").strip()
    if len(text) < 4 or not text[:4].isdigit():
        raise ValueError(f"非法赛季: {season_year!r}")
    code = config.SEASON_TYPE_CODES.get(season_type)
    if code is None:
        raise ValueError(f"未知赛事类型: {season_type!r}")
    return f"{code}{text[:4]}"
