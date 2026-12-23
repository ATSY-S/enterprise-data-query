"""系统监控与告警：请求量、成功率、P95、缓存命中、Top 提问、分阶段耗时、LLM 成本。

- 只读聚合 history / query_traces / llm_usage / slow_queries / alerts；
- 告警阈值来自 settings_service.alert，命中后写 alerts 并站内通知管理员；
- 用于监控页、质量看板与答辩演示可观测性。
"""
import sqlite3
from datetime import datetime, timedelta

import store
from config import HISTORY_DB
from typing import Any


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    vals = sorted(values)
    k = max(0, min(len(vals) - 1, int(round((len(vals) - 1) * p))))
    return round(vals[k], 3)


def _since(days: int) -> str:
    return (datetime.now() - timedelta(days=days)).isoformat(timespec='seconds')


def overview(days: int = 7) -> dict:
    days = max(1, min(int(days), 90))
    since = _since(days)
    conn = sqlite3.connect(HISTORY_DB)
    try:
        rows = conn.execute('''SELECT ts,question,success,rows,elapsed,username,feedback
                               FROM history WHERE ts >= ? ORDER BY id DESC LIMIT 5000''',
                            (since,)).fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        conn.close()

    total = len(rows)
    success = sum(1 for r in rows if r[2])
    elapsed = [float(r[4] or 0) for r in rows]
    fail_rate = round((total - success) / total, 4) if total else 0.0
    daily: dict[str, dict] = {}
    questions: dict[str, int] = {}
    users: dict[str, dict] = {}
    for ts, q, ok, n, el, uname, fb in rows:
        d = (ts or '')[:10]
        slot = daily.setdefault(d, {'date': d, 'total': 0, 'success': 0, 'fail': 0, 'elapsed': [], 'fail_rate': 0})
        slot['total'] += 1
        slot['success' if ok else 'fail'] += 1
        slot['elapsed'].append(float(el or 0))
        questions[q] = questions.get(q, 0) + 1
        u = users.setdefault(uname or 'anonymous', {'username': uname or 'anonymous', 'total': 0, 'success': 0})
        u['total'] += 1; u['success'] += 1 if ok else 0
    trend = []
    for d in sorted(daily):
        s = daily[d]
        trend.append({'date': d, 'total': s['total'], 'success': s['success'], 'fail': s['fail'],
                      'fail_rate': round(s['fail'] / s['total'], 4) if s['total'] else 0,
                      'avg_elapsed': round(sum(s['elapsed']) / len(s['elapsed']), 2) if s['elapsed'] else 0,
                      'p95': _pct(s['elapsed'], 0.95)})
    try:
        import cache_service
        cache = cache_service.cache_info()
    except Exception:
        cache = {}
    try:
        import usage_service
        usage = usage_service.summary(days)
    except Exception:
        usage = {}

    # 分阶段耗时（query_traces）
    steps = []
    try:
        with store.conn() as c:
            srows = c.execute('''SELECT step, COUNT(*) n, AVG(elapsed_ms) avg_ms, MAX(elapsed_ms) max_ms,
                                 SUM(CASE WHEN detail LIKE '执行 SQL' THEN 0 ELSE 0 END)
                                 FROM query_traces WHERE ts >= ? GROUP BY step ORDER BY n DESC''',
                              (since,)).fetchall()
            steps = [{'step': r['step'], 'count': r['n'], 'avg_ms': round(r['avg_ms'] or 0, 1),
                      'max_ms': round(r['max_ms'] or 0, 1)} for r in srows]
            slow = c.execute('SELECT * FROM slow_queries ORDER BY id DESC LIMIT 20').fetchall()
            slow_list = [dict(r) for r in slow]
            alerts = c.execute('SELECT * FROM alerts WHERE resolved=0 ORDER BY id DESC LIMIT 30').fetchall()
            alert_list = [dict(r) for r in alerts]
    except Exception:
        slow_list, alert_list = [], []

    result = {
        'days': days,
        'requests': {'total': total, 'success': success, 'fail': total - success,
                     'success_rate': round(success / total, 4) if total else None,
                     'fail_rate': fail_rate,
                     'avg_elapsed': round(sum(elapsed) / total, 2) if total else 0,
                     'p50': _pct(elapsed, 0.5), 'p95': _pct(elapsed, 0.95)},
        'trend': trend,
        'top_questions': [{'question': q, 'count': n} for q, n in
                          sorted(questions.items(), key=lambda x: -x[1])[:10]],
        'per_user': sorted(users.values(), key=lambda x: -x['total'])[:20],
        'cache': cache,
        'llm_usage': usage,
        'steps': steps,
        'slow_queries': slow_list,
        'alerts': alert_list,
        'generated_at': store.now_iso(),
    }
    try:
        evaluate_alerts(result)
    except Exception:
        pass
    return result


def _create_alert(level: str, title: str, detail: str) -> bool:
    recent = (datetime.now() - timedelta(minutes=30)).isoformat(timespec='seconds')
    with store.conn() as c:
        dup = c.execute('SELECT 1 FROM alerts WHERE title=? AND ts >= ? AND resolved=0',
                        (title, recent)).fetchone()
        if dup:
            return False
        c.execute('INSERT INTO alerts(ts,level,title,detail,resolved) VALUES(?,?,?,?,0)',
                  (store.now_iso(), level, title, detail[:1000]))
        c.commit()
    try:
        import notification_service
        notification_service.notify_admins(f'告警：{title}', detail, kind='error')
    except Exception:
        pass
    return True


def evaluate_alerts(data: dict | None = None) -> list[dict]:
    import settings_service
    conf = settings_service.get('alert') or {}
    created = []
    if not conf.get('enabled', True):
        return created
    data = data or overview(7)
    req = data.get('requests', {})
    threshold = float(conf.get('error_rate', 0.3))
    if req.get('total', 0) >= 5 and (req.get('fail_rate') or 0) > threshold:
        if _create_alert('error', '查询失败率过高',
                         f"近 {data.get('days', 7)} 天查询失败率 {req['fail_rate'] * 100:.1f}%，超过阈值 {threshold * 100:.0f}%"):
            created.append('error_rate')
    usage = data.get('llm_usage', {})
    if conf.get('model_fail', True) and usage.get('calls', 0) >= 5:
        fail_ratio = usage.get('fail_calls', 0) / max(usage.get('calls', 1), 1)
        if fail_ratio > 0.5:
            if _create_alert('error', '模型调用失败率偏高',
                             f"模型调用 {usage['calls']} 次，失败 {usage['fail_calls']} 次（{fail_ratio * 100:.0f}%）"):
                created.append('model_fail')
    if conf.get('slow_query', True):
        cutoff = (datetime.now() - timedelta(minutes=30)).isoformat(timespec='seconds')
        recent = [s for s in (data.get('slow_queries') or [])
                  if str(s.get('ts') or '') >= cutoff]
        if recent:
            s0 = recent[0]
            ms = int(conf.get('slow_query_ms', 4000))
            if _create_alert('warning', '慢查询告警',
                             f"近 30 分钟出现 {len(recent)} 条超过 {ms}ms 的慢查询，"
                             f"最近一条耗时 {s0.get('elapsed')}s（{s0.get('username') or '-'}）："
                             f"{str(s0.get('sql', ''))[:160]}"):
                created.append('slow_query')
    return created


def list_alerts(limit: int = 50, include_resolved: bool = False) -> list[dict]:
    sql = 'SELECT * FROM alerts'
    if not include_resolved:
        sql += ' WHERE resolved=0'
    sql += ' ORDER BY id DESC LIMIT ?'
    with store.conn() as c:
        rows = c.execute(sql, (limit,)).fetchall()
    return [dict(r) for r in rows]


def resolve_alert(alert_id: int) -> dict:
    with store.conn() as c:
        cur = c.execute('UPDATE alerts SET resolved=1 WHERE id=?', (alert_id,))
        c.commit()
        if not cur.rowcount:
            from exceptions import NotFoundError
            raise NotFoundError('告警不存在')
    return {'success': True, 'message': '告警已标记为已处理'}
