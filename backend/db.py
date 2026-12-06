"""数据库适配层：业务库支持 SQLite / MySQL 双后端，上层代码零感知。

设计要点：
- 默认 SQLite（零配置、开箱即用）；配置 DB_TYPE=mysql 后切换 MySQL
- 历史库（查询留痕、用户、申请）始终用 SQLite，不参与迁移
- 统一接口：connect() / fetchall() / fetchone() / execute() / table_info() / list_tables()
- MySQL 使用 pymysql，占位符统一转成 %s
"""
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

import config

DB_TYPE = config.settings.db_type
# 查询上限由 app 层配置；MySQL 没有进度回调，只能靠驱动 read_timeout 兜住，
# 留 2 秒余量，让“读取超时”先于连接被判定为死连接
QUERY_TIMEOUT = config.settings.sql_timeout_seconds
MYSQL_CONFIG = {
    'host': config.settings.mysql_host,
    'port': config.settings.mysql_port,
    'user': config.settings.mysql_user,
    'password': config.settings.mysql_password,
    'database': config.settings.mysql_database,
    'charset': 'utf8mb4',
    'connect_timeout': 5,
    'read_timeout': int(QUERY_TIMEOUT + 2),
    'write_timeout': 10,
}


def is_mysql() -> bool:
    return DB_TYPE == 'mysql'


@contextmanager
def connect() -> Iterator[Any]:
    """获取业务库连接，用完自动关闭。"""
    if is_mysql():
        import pymysql
        conn = pymysql.connect(**MYSQL_CONFIG)
        try:
            yield conn
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(config.DATABASE_PATH)
        try:
            yield conn
        finally:
            conn.close()


def _adapt(sql: str) -> str:
    """SQLite 的 ? 占位符转 MySQL 的 %s。"""
    if is_mysql():
        return sql.replace('?', '%s')
    return sql


def fetchall(sql: str, params: tuple = ()) -> list:
    with connect() as c:
        cur = c.cursor()
        cur.execute(_adapt(sql), params)
        return cur.fetchall()


def fetchone(sql: str, params: tuple = ()) -> Any:
    with connect() as c:
        cur = c.cursor()
        cur.execute(_adapt(sql), params)
        return cur.fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    """执行写操作，返回影响行数，自动提交。"""
    with connect() as c:
        cur = c.cursor()
        cur.execute(_adapt(sql), params)
        c.commit()
        return cur.rowcount


def executemany(sql: str, seq: list) -> int:
    with connect() as c:
        cur = c.cursor()
        cur.executemany(_adapt(sql), seq)
        c.commit()
        return cur.rowcount


def list_tables() -> list[str]:
    """列出业务表名。"""
    if is_mysql():
        rows = fetchall('SHOW TABLES')
        return [r[0] for r in rows]
    rows = fetchall("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    return [r[0] for r in rows]


def table_info(table: str) -> dict:
    """返回表的列名与行数。"""
    cols = [r[1] for r in fetchall(f'PRAGMA table_info("{table}")')] if not is_mysql() else \
           [r[0] for r in fetchall(f'SHOW COLUMNS FROM `{table}`')]
    q = f'`{table}`' if is_mysql() else f'"{table}"'
    n = fetchone(f'SELECT COUNT(*) FROM {q}')[0]
    return {'name': table, 'columns': cols, 'rows': n}


def db_label() -> str:
    """给前端显示的数据库标签。"""
    if is_mysql():
        return f"MySQL {MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']}/{MYSQL_CONFIG['database']}"
    return 'SQLite (enterprise.db)'
