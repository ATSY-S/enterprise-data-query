"""工具函数：只读 SQL 执行、统计、图表、导出，以及查询历史。
每个函数都以字符串进出，方便作为 LangChain 工具注册给大模型。
"""
import json
import sqlite3
import re
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from config import CHARTS_DIR, DATABASE_PATH, HISTORY_DB, REPORTS_DIR
import config
import db

plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

FORBIDDEN = re.compile(r'\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|ATTACH|DETACH)\b', re.I)
# REPLACE 既是写语句（REPLACE INTO）又是字符串函数 replace()，只拦前者
FORBIDDEN_REPLACE = re.compile(r'\bREPLACE\b(?!\s*\()', re.I)
FORBIDDEN_PRAGMA = re.compile(r'\bPRAGMA\b', re.I)

# 单次查询的保护阈值：超时中断、结果集截断
SQL_TIMEOUT_SECONDS = config.settings.sql_timeout_seconds
MAX_ROWS = 5000


def _strip_literals(sql: str) -> str:
    """把字符串字面量、引号标识符和注释替换成空格后再做关键字扫描。

    否则 `WHERE note = 'update'` 这类正常查询会被误判成写操作；
    `LIKE '%;%'` 会被误判成多语句。扫描串与原串长度无关紧要，
    因为只用于判断“语句结构”，不用于执行。
    """
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"', '`'):
            quote = ch
            i += 1
            while i < n:
                if sql[i] == quote:
                    # SQL 里两个连续引号表示转义
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                if sql[i] == '\\' and quote != '`':
                    i += 2
                    continue
                i += 1
            out.append(' ')
        elif sql.startswith('--', i):
            j = sql.find('\n', i)
            i = n if j < 0 else j
            out.append(' ')
        elif sql.startswith('/*', i):
            j = sql.find('*/', i + 2)
            i = n if j < 0 else j + 2
            out.append(' ')
        else:
            out.append(ch)
            i += 1
    return ''.join(out)


def _guard(sql: str):
    """只读守卫：拦截非 SELECT 语句、多语句注入与写操作关键字。"""
    s = sql.strip()
    if s.endswith(';'):
        s = s[:-1].rstrip()
    bare = _strip_literals(s)
    if ';' in bare:
        raise ValueError('不允许多条 SQL 语句')
    if not re.match(r'^(SELECT|WITH)\b', bare, re.I):
        raise ValueError('只允许 SELECT 查询')
    if (FORBIDDEN.search(bare) or FORBIDDEN_REPLACE.search(bare)
            or FORBIDDEN_PRAGMA.search(bare)):
        raise ValueError('检测到写操作关键字，已拒绝')
    return s


def _arm_timeout(conn) -> bool:
    """给 SQLite 装执行时限，超时后由 SQLite 自己中断查询。

    没有这道闸，一条 `WITH RECURSIVE` 写错终止条件就能把工作线程占死。
    每 5000 条虚拟机指令检查一次，正常查询开销可忽略。
    """
    if not isinstance(conn, sqlite3.Connection):
        return False   # MySQL 没有进度回调，超时由 db.MYSQL_CONFIG 的 read_timeout 兜住
    deadline = time.monotonic() + SQL_TIMEOUT_SECONDS
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 5000)
    return True


def execute_sql(sql_query: str) -> dict:
    try:
        sql = _guard(sql_query)
        with db.connect() as conn:
            armed = _arm_timeout(conn)
            try:
                df = pd.read_sql_query(sql, conn)
            finally:
                if armed:
                    conn.set_progress_handler(None, 0)
    except Exception as e:
        msg = str(e)
        low = msg.lower()
        # SQLite 走进度回调，MySQL 走驱动 read_timeout，两种都要翻成人话
        if 'interrupted' in low or 'timed out' in low or 'lost connection' in low:
            msg = (f'查询超过 {SQL_TIMEOUT_SECONDS:.0f} 秒已中止，'
                   '请缩小范围（加时间、门店条件或 LIMIT）')
        return {'success': False, 'data': [], 'columns': [], 'row_count': 0,
                'total_rows': 0, 'truncated': False, 'message': msg}

    total = len(df)
    truncated = total > MAX_ROWS
    if truncated:
        df = df.head(MAX_ROWS)
    return {
        'success': True,
        'data': df.to_dict(orient='records'),
        'columns': list(df.columns),
        'row_count': len(df),
        'total_rows': total,
        'truncated': truncated,
        'message': (f'查询成功，共 {total} 行；结果过多，仅返回前 {MAX_ROWS} 行'
                    if truncated else f'查询成功，共 {total} 行'),
    }


def get_statistics(data_json: str) -> dict:
    try:
        df = pd.DataFrame(json.loads(data_json))
        nums = df.select_dtypes(include='number')
        stats = {}
        for col in nums.columns:
            s = nums[col]
            stats[col] = {
                '总和': round(float(s.sum()), 2),
                '平均值': round(float(s.mean()), 2),
                '最大值': round(float(s.max()), 2),
                '最小值': round(float(s.min()), 2),
                '计数': int(s.count()),
            }
        return {'success': True, 'data': stats, 'message': '统计完成'}
    except Exception as e:
        return {'success': False, 'data': {}, 'message': str(e)}


def generate_chart(data_json: str, chart_type: str = 'bar', title: str = '数据分析图表') -> dict:
    try:
        df = pd.DataFrame(json.loads(data_json))
        if df.empty:
            return {'success': False, 'message': '没有可绘图的数据'}
        label_col = df.columns[0]
        value_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        if not value_cols:
            return {'success': False, 'message': '没有数值列可绘图'}
        value_col = value_cols[0]
        fig, ax = plt.subplots(figsize=(9, 5))
        if chart_type == 'pie':
            ax.pie(df[value_col], labels=df[label_col].astype(str), autopct='%1.1f%%', startangle=90)
        elif chart_type == 'line':
            ax.plot(df[label_col].astype(str), df[value_col], marker='o')
            ax.tick_params(axis='x', rotation=30)
        else:
            ax.bar(df[label_col].astype(str), df[value_col])
            ax.tick_params(axis='x', rotation=30)
        ax.set_title(title)
        fig.tight_layout()
        name = f'chart_{datetime.now():%Y%m%d_%H%M%S_%f}.png'
        path = CHARTS_DIR / name
        fig.savefig(path, dpi=120)
        plt.close(fig)
        return {'success': True, 'path': str(path), 'message': '图表已生成'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def export_to_excel(data_json: str, filename: str = None) -> dict:
    try:
        df = pd.DataFrame(json.loads(data_json))
        name = filename or f'result_{datetime.now():%Y%m%d_%H%M%S}.xlsx'
        path = REPORTS_DIR / name
        df.to_excel(path, index=False)
        return {'success': True, 'path': str(path), 'message': 'Excel 已导出'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def export_to_csv(data_json: str, filename: str = None) -> dict:
    try:
        df = pd.DataFrame(json.loads(data_json))
        name = filename or f'result_{datetime.now():%Y%m%d_%H%M%S}.csv'
        path = REPORTS_DIR / name
        df.to_csv(path, index=False, encoding='utf-8-sig')
        return {'success': True, 'path': str(path), 'message': 'CSV 已导出'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


def _ensure_history_table(conn):
    """建表并做向后兼容：老库没有 username 列时补上。"""
    conn.execute('''CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT, question TEXT, sql TEXT, success INTEGER, rows INTEGER, elapsed REAL,
        username TEXT DEFAULT 'anonymous')''')
    cols = [r[1] for r in conn.execute('PRAGMA table_info(history)').fetchall()]
    if 'username' not in cols:
        conn.execute("ALTER TABLE history ADD COLUMN username TEXT DEFAULT 'anonymous'")


def save_history(question: str, sql: str, success: bool, rows: int, elapsed: float,
                 username: str = 'anonymous'):
    """查询留痕，便于审计与复盘。按用户隔离。"""
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    conn.execute('''INSERT INTO history(ts,question,sql,success,rows,elapsed,username)
                    VALUES(?,?,?,?,?,?,?)''',
                 (datetime.now().isoformat(timespec='seconds'), question, sql,
                  int(success), rows, elapsed, username))
    conn.commit()
    conn.close()


def list_history(limit: int = 20, username: str = None, role: str = None) -> dict:
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    if role == 'admin' or not username:
        rows = conn.execute('SELECT ts,question,sql,success,rows,elapsed,username FROM history '
                            'ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    else:
        rows = conn.execute('SELECT ts,question,sql,success,rows,elapsed,username FROM history '
                            'WHERE username=? ORDER BY id DESC LIMIT ?', (username, limit)).fetchall()
    conn.close()
    return {'success': True, 'data': [
        {'ts': r[0], 'question': r[1], 'sql': r[2], 'success': bool(r[3]),
         'rows': r[4], 'elapsed': r[5], 'username': r[6]}
        for r in rows]}


if __name__ == '__main__':
    print(execute_sql('SELECT category, SUM(sales_amount) AS total FROM orders GROUP BY category ORDER BY total DESC'))
    print(list_history(3))
