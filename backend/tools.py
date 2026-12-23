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
import openpyxl
from openpyxl.utils import get_column_letter

from config import DATABASE_PATH, HISTORY_DB, REPORTS_DIR
from labels import label_of
import config
import db

FORBIDDEN = re.compile(
    r'\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|ATTACH|DETACH|VACUUM|REINDEX|'
    r'ANALYZE|PRAGMA|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE|EXPLAIN)\b', re.I)
# REPLACE 既是写语句（REPLACE INTO）又是字符串函数 replace()，只拦前者
FORBIDDEN_REPLACE = re.compile(r'\bREPLACE\b(?!\s*\()', re.I)
FORBIDDEN_PRAGMA = re.compile(r'\bPRAGMA\b', re.I)
# 危险函数 / 出站文件 / 延时函数黑名单（SQLite 与 MySQL 都覆盖）
DANGEROUS_FUNCS = re.compile(
    r'\b(load_extension|readfile|writefile|edit|fts3_tokenizer|randomblob|zeroblob|'
    r'sleep|benchmark|load_file|get_lock|release_lock|sys_eval|pg_sleep|into\s+(outfile|dumpfile))\b',
    re.I)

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
    """只读守卫：拦截非 SELECT 语句、多语句注入、写操作关键字与危险函数。

    第一层：去字面量/注释后的关键字白名单 + 单语句检查（兼容旧行为）；
    第二层：sqlglot AST 校验，确认顶层为只读查询且不含 INTO / 危险函数；
    第三层：执行前 EXPLAIN QUERY PLAN 预检 + 全表扫描行数阈值（见 _precheck）。
    """
    if not isinstance(sql, str):
        raise ValueError('SQL 必须是字符串')
    s = sql.strip()
    if not s:
        raise ValueError('SQL 不能为空')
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
    if DANGEROUS_FUNCS.search(bare):
        raise ValueError('检测到危险函数或文件写出操作，已拒绝')
    if re.search(r'\bINTO\s+(OUTFILE|DUMPFILE)\b', bare, re.I) or re.search(r'\bINTO\s+@', bare, re.I):
        raise ValueError('不允许导出文件或写入变量')
    # AST 级校验（sqlglot 可选依赖，未安装或方言不兼容时退回正则结论）
    try:
        import sqlglot
        from sqlglot import exp
        statements = [st for st in sqlglot.parse(s, dialect='sqlite') if st is not None]
        if len(statements) != 1:
            raise ValueError('不允许多条 SQL 语句')
        tree = statements[0]
        if not isinstance(tree, (exp.Select, exp.Union, exp.Subquery, exp.With)):
            raise ValueError('只允许 SELECT 查询')
        if list(tree.find_all(exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Alter, exp.Create,
                              exp.Command)):
            raise ValueError('检测到写操作关键字，已拒绝')
        for fn in tree.find_all(exp.Func):
            name = (fn.sql_name() or '').lower()
            if name in {'load_extension', 'readfile', 'writefile', 'edit', 'fts3_tokenizer',
                        'randomblob', 'zeroblob', 'sleep', 'benchmark', 'load_file',
                        'get_lock', 'release_lock', 'sys_eval', 'pg_sleep'}:
                raise ValueError('检测到危险函数或文件写出操作，已拒绝')
    except ValueError:
        raise
    except Exception:
        pass
    return s


def _precheck(sql: str) -> dict:
    """执行前预检：EXPLAIN QUERY PLAN 验证语句并识别全表扫描；超阈值直接拦截。

    阈值来自系统配置 security.max_scan_rows（默认 50 万行，演示库 6 万行不会误伤；
    生产可调低到 1 万行，防止一条无过滤条件的大表全扫把库拖死）。
    """
    info = {'scanned_tables': [], 'full_scan': [], 'blocked': False}
    try:
        import settings_service
        limit = int((settings_service.get('security') or {}).get('max_scan_rows', 500000))
    except Exception:
        limit = 500000
    try:
        from tools import _strip_literals as _sl
        with db.connect() as conn:
            cur = conn.cursor()
            cur.execute(f'EXPLAIN QUERY PLAN {sql}')
            plans = cur.fetchall()
        scanned = []
        for row in plans:
            text = ' '.join(str(x) for x in row[1:]) if len(row) > 1 else str(row)
            m = re.search(r'\bSCAN\s+(?:TABLE\s+)?[`"]?(\w+)', text, re.I)
            if m:
                scanned.append(m.group(1))
        scanned = list(dict.fromkeys(scanned))
        info['scanned_tables'] = scanned
        for table in scanned:
            try:
                rows = db.fetchone(f'SELECT COUNT(*) FROM `{table}`')[0]
            except Exception:
                continue
            if rows > limit:
                info['blocked'] = True
                info['full_scan'].append({'table': table, 'rows': int(rows)})
        if info['blocked']:
            tables = '、'.join(x['table'] for x in info['full_scan'])
            raise ValueError(f'查询需要全表扫描大表（{tables}）且超过安全阈值 {limit} 行，'
                             '请增加时间/门店等过滤条件或 LIMIT 后重试')
    except ValueError:
        raise
    except Exception:
        # EXPLAIN 在某些方言/语句上不支持时，不因预检失败阻断正常查询
        pass
    return info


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


def execute_sql(sql_query: str, username: str = '', history_id: int | None = None) -> dict:
    try:
        sql = _guard(sql_query)
        _precheck(sql)
        t_exec = time.perf_counter()
        with db.connect() as conn:
            armed = _arm_timeout(conn)
            try:
                df = pd.read_sql_query(sql, conn)
            finally:
                if armed:
                    conn.set_progress_handler(None, 0)
        exec_elapsed = time.perf_counter() - t_exec
        _record_slow(sql, exec_elapsed, username, history_id)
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
    limit_rows = MAX_ROWS
    try:
        import settings_service
        limit_rows = min(MAX_ROWS, int((settings_service.get('security') or {}).get('max_result_rows', MAX_ROWS)))
    except Exception:
        pass
    truncated = total > limit_rows
    if truncated:
        df = df.head(limit_rows)
    return {
        'success': True,
        'data': df.to_dict(orient='records'),
        'columns': list(df.columns),
        'row_count': len(df),
        'total_rows': total,
        'truncated': truncated,
        'message': (f'查询成功，共 {total} 行；结果过多，仅返回前 {limit_rows} 行'
                    if truncated else f'查询成功，共 {total} 行'),
    }


def _record_slow(sql: str, elapsed: float, username: str = '', history_id: int | None = None) -> None:
    """慢查询识别：超过阈值写入 slow_queries，供监控页与告警使用。"""
    try:
        import settings_service
        import store
        threshold_ms = int((settings_service.get('alert') or {}).get('slow_query_ms', 4000))
        if elapsed * 1000 < threshold_ms:
            return
        with store.conn() as c:
            c.execute('''INSERT INTO slow_queries(ts,username,sql,elapsed,history_id)
                         VALUES(?,?,?,?,?)''',
                      (store.now_iso(), username or '', sql[:2000], round(elapsed, 3), history_id))
            c.execute('''INSERT INTO alerts(ts,level,title,detail) VALUES(?,?,?,?)''',
                      (store.now_iso(), 'warning', '慢查询',
                       f'{elapsed*1000:.0f}ms：{sql[:160]}'))
            c.commit()
    except Exception:
        pass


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


def _cn_columns(columns) -> list:
    """导出表头用中文，与界面表格一致；重名时追加序号，避免两列同名。"""
    seen, out = {}, []
    for c in columns:
        name = label_of(c)
        if name in seen:
            seen[name] += 1
            name = f'{name}({seen[name]})'
        else:
            seen[name] = 1
        out.append(name)
    return out


# 导出格式与界面用同一套判断：量加千分位、比率转百分比、编号与年份原样。
# 注意这是「单元格数字格式」，值本身仍是数，能直接求和排序，不会变成文本。
_NOT_A_QUANTITY = re.compile(
    r'(^id$|_id$|_no$|_code$|_sn$|year|month|day|date|time|phone|level)', re.I)
_PERCENT_HINT = re.compile(r'率|占比|比例')
NUMBER_FMT = '#,##0.##'   # 13,054,219 / 1,899.55，小数最多两位且不留多余的 0
PERCENT_FMT = '0.#%'      # 0.583 → 58.3%，值仍是 0.583，Excel 自己乘 100


def _column_kinds(df) -> list:
    """逐列判定导出格式：'number' / 'percent' / None（保持常规）。"""
    kinds = []
    for c in df.columns:
        kind = None
        if not _NOT_A_QUANTITY.search(str(c)):
            nums = pd.to_numeric(df[c], errors='coerce')
            # 整列都是数字才处理；有空值或文字就整列不动，避免半列格式化
            if len(nums) and nums.notna().all():
                if _PERCENT_HINT.search(label_of(str(c))):
                    # 比率语义的列：要么 0~1 转百分比，要么原样；
                    # 不套千分位，否则已乘过 100 的增长率会变成「1,234.5」
                    if nums.abs().max() <= 1:
                        kind = 'percent'
                else:
                    kind = 'number'
        kinds.append(kind)
    return kinds


def _approx_text(v, kind) -> str:
    """估算单元格显示出来的文字宽度，用来定列宽。"""
    if isinstance(v, bool) or v is None:
        return '' if v is None else str(v)
    if kind == 'percent' and isinstance(v, (int, float)):
        return f'{v * 100:.1f}'.rstrip('0').rstrip('.') + '%'
    if kind == 'number' and isinstance(v, (int, float)):
        # 与 NUMBER_FMT 一致：千分位 + 最多两位小数
        return f'{v:,.2f}'.rstrip('0').rstrip('.')
    return str(v)


def _disp_width(text) -> int:
    """中文按两个字符宽算。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in str(text))


def _apply_formats(path, kinds) -> None:
    """写数字格式（第 2 行起）并估算列宽，表头保持原样。

    列宽必须一起算：只写 #,##0.## 而不给宽度，13,054,219 打开就是一堆 ####。
    """
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    for col, kind in enumerate(kinds, start=1):
        if not kind:
            continue
        fmt = PERCENT_FMT if kind == 'percent' else NUMBER_FMT
        for row in range(2, ws.max_row + 1):
            ws.cell(row=row, column=col).number_format = fmt
    for col, kind in enumerate(kinds, start=1):
        widest = _disp_width(ws.cell(row=1, column=col).value)
        for row in range(2, ws.max_row + 1):
            widest = max(widest, _disp_width(_approx_text(ws.cell(row=row, column=col).value, kind)))
        ws.column_dimensions[get_column_letter(col)].width = min(max(widest + 2, 10), 42)
    wb.save(path)


def export_to_excel(data_json: str, filename: str = None, owner: str = '') -> dict:
    try:
        df = pd.DataFrame(json.loads(data_json))
        kinds = _column_kinds(df)
        df.columns = _cn_columns(list(df.columns))
        name = filename or f'result_{datetime.now():%Y%m%d_%H%M%S}.xlsx'
        path = REPORTS_DIR / name
        df.to_excel(path, index=False)
        _apply_formats(path, kinds)
        if owner:
            try:
                import store
                with store.conn() as c:
                    c.execute('''INSERT OR REPLACE INTO file_owners(path,username,kind,created_at)
                                 VALUES(?,?,?,?)''',
                              (str(path.resolve()), owner, 'excel', store.now_iso()))
                    c.commit()
            except Exception:
                pass
        return {'success': True, 'path': str(path), 'message': 'Excel 已导出'}
    except Exception as e:
        return {'success': False, 'message': str(e)}


# 老库升级：只加列，不重建表，避免动到已有留痕
_HISTORY_EXTRA_COLUMNS = (
    ('username', "TEXT DEFAULT 'anonymous'"),
    ('feedback', 'INTEGER'),        # 1=有用 0=没用 NULL=未评价
    ('feedback_note', 'TEXT'),
    ('feedback_ts', 'TEXT'),
    ('error', 'TEXT'),              # 失败原因：失败那条只有空 SQL，没有原因就复盘不了
)


def _ensure_history_table(conn):
    """建表并做向后兼容：老库缺哪列就补哪列。"""
    conn.execute('''CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT, question TEXT, sql TEXT, success INTEGER, rows INTEGER, elapsed REAL,
        username TEXT DEFAULT 'anonymous')''')
    cols = {r[1] for r in conn.execute('PRAGMA table_info(history)').fetchall()}
    for name, ddl in _HISTORY_EXTRA_COLUMNS:
        if name not in cols:
            conn.execute(f'ALTER TABLE history ADD COLUMN {name} {ddl}')


def save_history(question: str, sql: str, success: bool, rows: int, elapsed: float,
                 username: str = 'anonymous', error: str = None) -> int:
    """查询留痕，便于审计与复盘。按用户隔离。

    返回自增主键：前端拿它给「有用/没用」打点，反馈才能落回具体这条查询。
    `error` 只在失败时写：失败的行 sql 往往是空的，不带原因等于没留痕。
    """
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    cur = conn.execute('''INSERT INTO history(ts,question,sql,success,rows,elapsed,username,error)
                          VALUES(?,?,?,?,?,?,?,?)''',
                       (datetime.now().isoformat(timespec='seconds'), question, sql or '',
                        int(success), rows or 0, elapsed, username,
                        None if success else (error or '')[:500]))
    history_id = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return history_id


_HISTORY_COLS = ('id,ts,question,sql,success,rows,elapsed,username,feedback,'
                 'feedback_note,error,feedback_ts')

# 历史筛选值 → SQL 条件。非法值直接忽略，不做白名单报错（筛选器不该让页面 500）
_FEEDBACK_FILTERS = {
    'useful': 'feedback=1',
    'useless': 'feedback=0',
    'none': 'feedback IS NULL',
    'rated': 'feedback IS NOT NULL',
}


def _history_filters(username: str = None, role: str = None, keyword: str = None,
                     status: str = None, feedback: str = None):
    """拼 WHERE。普通用户永远只看自己的，管理员看全量——这一点不交给前端。"""
    clauses, args = [], []
    if role != 'admin' and username:
        clauses.append('username=?')
        args.append(username)
    if keyword:
        kw = f'%{keyword.strip()}%'
        clauses.append('(question LIKE ? OR sql LIKE ? OR IFNULL(error,\'\') LIKE ?)')
        args += [kw, kw, kw]
    if status in ('success', 'fail'):
        clauses.append('success=?')
        args.append(1 if status == 'success' else 0)
    if feedback in _FEEDBACK_FILTERS:
        clauses.append(_FEEDBACK_FILTERS[feedback])
    return (' WHERE ' + ' AND '.join(clauses)) if clauses else '', args


def list_history(limit: int = 20, username: str = None, role: str = None,
                 offset: int = 0, keyword: str = None, status: str = None,
                 feedback: str = None) -> dict:
    """历史分页查询。

    返回 `data`（当前页）同时返回 `total`/`stats`：前端要画「共 N 条、成功 M 条」，
    只给一页数据的话分页器和统计条都得靠猜。
    """
    limit = max(1, min(int(limit or 20), 200))
    offset = max(0, int(offset or 0))
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    where, args = _history_filters(username, role, keyword, status, feedback)
    total, ok_cnt, useful, useless = conn.execute(
        f'SELECT COUNT(*), COALESCE(SUM(success),0), COALESCE(SUM(feedback=1),0), '
        f'COALESCE(SUM(feedback=0),0) FROM history{where}', args).fetchone()
    rows = conn.execute(f'SELECT {_HISTORY_COLS} FROM history{where} '
                        'ORDER BY id DESC LIMIT ? OFFSET ?', args + [limit, offset]).fetchall()
    conn.close()
    return {'success': True,
            'total': int(total), 'limit': limit, 'offset': offset,
            'page': offset // limit + 1,
            'stats': {'total': int(total), 'success': int(ok_cnt),
                      'fail': int(total) - int(ok_cnt),
                      'useful': int(useful), 'useless': int(useless),
                      'rated': int(useful) + int(useless)},
            'data': [
                {'id': r[0], 'ts': r[1], 'question': r[2], 'sql': r[3], 'success': bool(r[4]),
                 'rows': r[5], 'elapsed': r[6], 'username': r[7],
                 'feedback': None if r[8] is None else bool(r[8]), 'feedback_note': r[9],
                 'error': r[10], 'feedback_ts': r[11]}
                for r in rows]}


def export_history_csv(username: str = None, role: str = None, keyword: str = None,
                       status: str = None, feedback: str = None, limit: int = 5000) -> dict:
    """审计导出：按当前筛选条件导出，最多 limit 行。

    带 UTF-8 BOM —— 不带的话 Excel 打开中文全是乱码，这类导出等于白做。
    """
    import csv
    import io
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    where, args = _history_filters(username, role, keyword, status, feedback)
    rows = conn.execute(f'SELECT {_HISTORY_COLS} FROM history{where} '
                        'ORDER BY id DESC LIMIT ?', args + [max(1, int(limit))]).fetchall()
    conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['时间', '用户', '问题', '状态', '行数', '耗时(s)', '反馈', '用户说明', '失败原因', 'SQL'])
    for r in rows:
        fb = '未评价' if r[8] is None else ('有用' if r[8] else '没用')
        w.writerow([r[1], r[7], r[2], '成功' if r[4] else '失败', r[5], r[6], fb,
                    r[9] or '', r[10] or '', r[3] or ''])
    return {'success': True, 'count': len(rows), 'text': '\ufeff' + buf.getvalue(),
            'filename': f'query_history_{datetime.now():%Y%m%d_%H%M%S}.csv'}


if __name__ == '__main__':
    print(execute_sql('SELECT category, SUM(sales_amount) AS total FROM orders GROUP BY category ORDER BY total DESC'))
    print(list_history(3))
