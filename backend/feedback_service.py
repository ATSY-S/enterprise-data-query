"""用户反馈服务：把「这条结果有没有用」落库，并汇总成可回流评测的负样本。

为什么要做这一层：
- 语义层是人工维护的，模型答错时如果没人告诉系统哪里错，口径永远补不齐；
- 一条负样本 = 一句问题 + 生成的 SQL + 用户的一句话说明，可直接进评测集做回归；
- 反馈挂在 history 行上（history_id 就是那一行的主键），不额外建表、不丢关联。

权限：普通用户只能评价自己的查询，管理员可评价任意一条（便于演示与抽查）。
"""
import sqlite3
from datetime import datetime

from config import HISTORY_DB
from exceptions import NotFoundError, PermissionDeniedError
from tools import _ensure_history_table

# 负样本 / 正样本一次最多回多少条，避免大库把响应撑大
MAX_SAMPLES = 50


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(HISTORY_DB)
    _ensure_history_table(conn)
    return conn


def rate(history_id: int, useful: bool, note: str, user: dict) -> dict:
    """给一条查询结果打分。重复评价视为修改，以最后一次为准。"""
    conn = _connect()
    try:
        row = conn.execute('SELECT username, question, feedback FROM history WHERE id=?',
                           (history_id,)).fetchone()
        if not row:
            raise NotFoundError('这条查询记录不存在，可能已被清理，请重新查询后再评价')
        owner, question, prev = row
        if user.get('role') != 'admin' and owner and owner != user.get('username'):
            raise PermissionDeniedError('只能评价自己发起的查询')
        conn.execute('UPDATE history SET feedback=?, feedback_note=?, feedback_ts=? WHERE id=?',
                     (int(bool(useful)), (note or '').strip()[:200],
                      datetime.now().isoformat(timespec='seconds'), history_id))
        conn.commit()
        return {
            'history_id': history_id,
            'question': question,
            'feedback': bool(useful),
            'feedback_note': (note or '').strip()[:200],
            'changed': prev is not None and bool(prev) != bool(useful),
            'message': '已记录，感谢反馈',
        }
    finally:
        conn.close()


def stats(user: dict) -> dict:
    """反馈汇总。管理员看全量，普通用户看自己的。"""
    is_admin = user.get('role') == 'admin'
    # 条件统一用「前缀 + 追加」拼，避免管理员分支漏掉 WHERE 这种低级错误
    scope = ('', ()) if is_admin else ('username=? AND ', (user.get('username'),))
    conn = _connect()
    try:
        total_queries = conn.execute(
            f'SELECT COUNT(*) FROM history WHERE {scope[0]}1=1', scope[1]).fetchone()[0]
        rated, useful = conn.execute(
            'SELECT COUNT(feedback), COALESCE(SUM(feedback),0) FROM history '
            f'WHERE {scope[0]}feedback IS NOT NULL', scope[1]).fetchone()
        useless = rated - useful

        bad_rows = conn.execute(
            'SELECT id,ts,question,sql,feedback_note,username FROM history '
            f'WHERE {scope[0]}feedback=0 ORDER BY id DESC LIMIT ?',
            scope[1] + (MAX_SAMPLES,)).fetchall()
        good_rows = conn.execute(
            'SELECT id,ts,question,feedback_note FROM history '
            f'WHERE {scope[0]}feedback=1 ORDER BY id DESC LIMIT ?',
            scope[1] + (MAX_SAMPLES,)).fetchall()
    finally:
        conn.close()

    return {
        'scope': 'all' if is_admin else 'mine',
        'total_queries': total_queries,
        'rated': rated,
        'useful': useful,
        'useless': useless,
        # 评价率为 0 时不返回 0.0，返回 None，前端显示「暂无」而不是「0%」（还没人评价 ≠ 全都不满意）
        'useful_rate': round(useful / rated, 4) if rated else None,
        'coverage': round(rated / total_queries, 4) if total_queries else None,
        'negative_samples': [
            {'history_id': r[0], 'ts': r[1], 'question': r[2], 'sql': r[3],
             'note': r[4] or '', 'username': r[5]} for r in bad_rows
        ],
        'positive_samples': [
            {'history_id': r[0], 'ts': r[1], 'question': r[2], 'note': r[3] or ''}
            for r in good_rows
        ],
    }
