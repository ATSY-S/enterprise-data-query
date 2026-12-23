"""统一元数据存储：权限、审计、语义层、会话、分享、评测、用量等治理表。

生产实践：业务库与元数据库分离。业务库（enterprise.db / MySQL）只读查询，
所有用户、权限、审计、语义层配置、会话历史落在 SQLite 元数据库 query_history.db。
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from config import HISTORY_DB


def now_iso() -> str:
    return datetime.now().isoformat(timespec='seconds')


DDL = [
    '''CREATE TABLE IF NOT EXISTS roles (
        name TEXT PRIMARY KEY, label TEXT NOT NULL, permissions TEXT NOT NULL DEFAULT '[]',
        row_scope TEXT NOT NULL DEFAULT '{}', mask_columns TEXT NOT NULL DEFAULT '[]',
        allowed_tables TEXT NOT NULL DEFAULT '[]', builtin INTEGER DEFAULT 0,
        created_at TEXT, updated_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, role TEXT,
        ip TEXT, action TEXT, target TEXT, result TEXT, detail TEXT, request_id TEXT)''',
    '''CREATE TABLE IF NOT EXISTS semantic_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL, name TEXT NOT NULL, expr TEXT DEFAULT '',
        filter_sql TEXT DEFAULT '', desc TEXT DEFAULT '', aliases TEXT DEFAULT '[]',
        status TEXT DEFAULT 'published', version INTEGER DEFAULT 1,
        sort_order INTEGER DEFAULT 0, updated_by TEXT DEFAULT 'system',
        updated_at TEXT, created_at TEXT, UNIQUE(kind, name))''',
    '''CREATE TABLE IF NOT EXISTS semantic_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER, version INTEGER,
        snapshot TEXT, changed_by TEXT, changed_at TEXT, change_note TEXT)''',
    '''CREATE TABLE IF NOT EXISTS datasources (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, db_type TEXT DEFAULT 'sqlite',
        host TEXT DEFAULT '', port INTEGER DEFAULT 3306, database TEXT DEFAULT '',
        username TEXT DEFAULT '', password TEXT DEFAULT '', readonly INTEGER DEFAULT 1,
        status TEXT DEFAULT 'inactive', last_test_ok INTEGER, last_test_msg TEXT,
        last_test_at TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY, value TEXT, updated_by TEXT, updated_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS import_batches (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, table_name TEXT, row_count INTEGER,
        username TEXT, status TEXT DEFAULT 'active', rolled_back_at TEXT,
        rolled_back_by TEXT, source TEXT DEFAULT 'upload', request_id INTEGER,
        min_rowid INTEGER, max_rowid INTEGER)''',
    '''CREATE TABLE IF NOT EXISTS conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, title TEXT,
        created_at TEXT, updated_at TEXT, archived INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS conversation_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL,
        role TEXT NOT NULL, content TEXT, history_id INTEGER, sql TEXT,
        meta TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, title TEXT,
        content TEXT, kind TEXT DEFAULT 'info', is_read INTEGER DEFAULT 0,
        created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS favorites (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, question TEXT NOT NULL,
        note TEXT DEFAULT '', created_at TEXT, UNIQUE(username, question))''',
    '''CREATE TABLE IF NOT EXISTS shares (
        token TEXT PRIMARY KEY, username TEXT, history_id INTEGER, question TEXT,
        payload TEXT, created_at TEXT, expires_at REAL, revoked INTEGER DEFAULT 0,
        view_count INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS api_keys (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, prefix TEXT UNIQUE,
        key_hash TEXT NOT NULL, username TEXT NOT NULL, scopes TEXT DEFAULT '["query"]',
        rate_limit INTEGER DEFAULT 60, created_at TEXT, last_used_at TEXT,
        revoked INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS api_key_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, key_id INTEGER, ts TEXT, path TEXT,
        status INTEGER, elapsed REAL, ip TEXT)''',
    '''CREATE TABLE IF NOT EXISTS llm_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, model TEXT,
        prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0,
        total_tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0, elapsed REAL DEFAULT 0,
        success INTEGER DEFAULT 1, source TEXT DEFAULT 'query')''',
    '''CREATE TABLE IF NOT EXISTS eval_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, dataset TEXT,
        total INTEGER, passed INTEGER, accuracy REAL, avg_elapsed REAL,
        total_retries INTEGER DEFAULT 0, details TEXT, duration REAL)''',
    '''CREATE TABLE IF NOT EXISTS eval_cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, expected_sql TEXT DEFAULT '',
        expected_value REAL, category TEXT DEFAULT 'badcase', source TEXT DEFAULT 'manual',
        note TEXT DEFAULT '', created_at TEXT, created_by TEXT, UNIQUE(question))''',
    '''CREATE TABLE IF NOT EXISTS query_traces (
        id INTEGER PRIMARY KEY AUTOINCREMENT, history_id INTEGER, ts TEXT,
        step TEXT, elapsed_ms INTEGER, detail TEXT)''',
    '''CREATE TABLE IF NOT EXISTS slow_queries (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, username TEXT, sql TEXT,
        elapsed REAL, history_id INTEGER)''',
    '''CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, level TEXT, title TEXT,
        detail TEXT, resolved INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS file_owners (
        path TEXT PRIMARY KEY, username TEXT, kind TEXT DEFAULT 'export', created_at TEXT)''',
]

# 老表补列（users / sessions 由 auth.py 创建）
USER_EXTRA = [
    ('display_name', "TEXT DEFAULT ''"),
    ('status', "TEXT DEFAULT 'active'"),
    ('must_change_password', 'INTEGER DEFAULT 0'),
    ('failed_attempts', 'INTEGER DEFAULT 0'),
    ('locked_until', 'REAL'),
    ('last_login_at', 'TEXT'),
    ('pwd_changed_at', 'TEXT'),
]
SESSION_EXTRA = [
    ('ip', "TEXT DEFAULT ''"),
    ('user_agent', "TEXT DEFAULT ''"),
    ('last_active_at', 'REAL'),
]


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(HISTORY_DB, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def ensure_tables(c: sqlite3.Connection | None = None) -> None:
    """幂等建表 + 老库补列，每次进程内只需成功一次。"""
    own = c is None
    c = c or connect()
    for sql in DDL:
        c.execute(sql)
    # users / sessions 可能尚未建（测试会直接调用 auth），这里兜底
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
        salt TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY, username TEXT NOT NULL, created_at TEXT, expires_at REAL)''')
    for table, extra in (('users', USER_EXTRA), ('sessions', SESSION_EXTRA)):
        cols = {r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
        for name, ddl in extra:
            if name not in cols:
                c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {ddl}')
    c.commit()
    if own:
        c.close()


@contextmanager
def conn() -> Iterator[sqlite3.Connection]:
    c = connect()
    ensure_tables(c)
    try:
        yield c
    finally:
        c.close()


def rows_to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]


def get_setting(key: str, default: Any = None) -> Any:
    with conn() as c:
        r = c.execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()
    if not r:
        return default
    try:
        return json.loads(r[0])
    except (TypeError, ValueError):
        return r[0]


def set_setting(key: str, value: Any, by: str = 'system') -> None:
    with conn() as c:
        c.execute('''INSERT INTO app_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                     ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                     updated_by=excluded.updated_by, updated_at=excluded.updated_at''',
                  (key, json.dumps(value, ensure_ascii=False), by, now_iso()))
        c.commit()


def all_settings() -> dict:
    with conn() as c:
        rows = c.execute('SELECT key, value FROM app_settings').fetchall()
    out = {}
    for r in rows:
        try:
            out[r[0]] = json.loads(r[1])
        except (TypeError, ValueError):
            out[r[0]] = r[1]
    return out
