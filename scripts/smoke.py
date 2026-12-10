"""答辩前冒烟自检：一条命令确认后端、鉴权、主链路、导出都没坏。

用法（先启动后端，或同时启动前后端）：
    python scripts/smoke.py            # 走前端代理 8601，测完整链路
    python scripts/smoke.py 8600       # 只测后端

设计说明：
- 只用标准库 urllib，不额外装 requests，答辩机器上零准备。
- 会真调一次大模型（约 2~5 秒），用来证明 key、提示词、语义层都还活着。
- 反馈那一项必须写一条 history（反馈要挂在这行上），跑完自动删掉，不留脏数据；
- 除上面这一条外不写库、不改业务数据；鉴权用 admin 演示账号。
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PORT = sys.argv[1] if len(sys.argv) > 1 else '8601'
BASE = f'http://127.0.0.1:{PORT}'

GREEN, RED, DIM, END = '\033[32m', '\033[31m', '\033[2m', '\033[0m'
results = []


def call(path, method='GET', body=None, token=None, raw=False):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            payload = r.read()
            return r.status, (payload if raw else json.loads(payload))
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body


def check(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn()
        results.append((True, name, detail, time.perf_counter() - t0))
    except AssertionError as e:
        results.append((False, name, str(e), time.perf_counter() - t0))
    except Exception as e:  # 连不上、超时、JSON 解析失败都算失败
        results.append((False, name, f'{type(e).__name__}: {e}', time.perf_counter() - t0))


state = {}


def t_health():
    code, r = call('/api/health')
    assert code == 200 and r['data']['status'] == 'ok', f'HTTP {code} {r}'
    return '200 ok'


def t_unauth():
    code, _ = call('/api/stats')
    assert code == 401, f'未登录应 401，实际 {code}'
    return '401 已拦截'


def t_login():
    code, r = call('/api/login', 'POST', {'username': 'admin', 'password': 'admin123'})
    assert code == 200 and r['data'].get('token'), f'HTTP {code} {r}'
    state['token'] = r['data']['token']
    state['role'] = r['data'].get('role')
    return f"role={state['role']}"


def t_me():
    code, r = call('/api/me', token=state['token'])
    assert code == 200 and r['data']['username'] == 'admin', r
    return r['data']['username']


def t_tables():
    code, r = call('/api/tables', token=state['token'])
    assert code == 200 and len(r['data']) >= 8, f"表数量 {len(r.get('data', []))}"
    total = sum(t['rows'] for t in r['data'])
    return f"{len(r['data'])} 表 / {total:,} 行"


def t_preview():
    q = '2025年各品类的销售额分别是多少？'
    code, r = call('/api/preview', 'POST', {'question': q}, token=state['token'])
    d = r['data']
    assert code == 200 and d['success'], d.get('message')
    sql = d['sql'].lower()
    # 语义层三件套：品类口径走明细小计、状态过滤、SQLite 日期方言
    assert 'order_items' in sql and 'subtotal' in sql, f'未命中品类口径: {d["sql"][:80]}'
    assert "已完成" in d['sql'], '缺少 status 过滤'
    return f"{d['elapsed']}s → {d['sql'][:48]}…"


def t_execute_and_export():
    q = '2025年各品类的销售额分别是多少？'
    code, r = call('/api/query', 'POST',
                   {'question': q, 'want_chart': True, 'want_export': True},
                   token=state['token'])
    d = r['data']
    assert code == 200 and d['success'], d.get('message')
    assert d['row_count'] >= 3, f"行数 {d['row_count']}"
    assert d['column_labels'].get('sales_amount') == '销售额', d.get('column_labels')
    assert (d.get('chart') or {}).get('available'), '图表未生成'
    path = d.get('export_path')
    assert path, '未生成导出文件'
    code, blob = call('/api/file?path=' + urllib.parse.quote(path), token=state['token'], raw=True)
    assert code == 200 and len(blob) > 2000, f'下载失败 HTTP {code}'
    state['question'] = q
    return f"{d['row_count']} 行 / 图表 / Excel {len(blob) // 1024}KB"


def t_history():
    code, r = call('/api/history', token=state['token'])
    assert code == 200, r
    page = r['data']
    rows = page['items']
    assert rows and rows[0]['username'] == 'admin', '最新一条不是本次查询'
    assert rows[0]['question'] == state['question'], '留痕的问题对不上'
    assert page['total'] >= len(rows), '总数应不小于本页条数'
    return f"共 {page['total']} 条，本页 {len(rows)} 条，最新：{rows[0]['question'][:16]}…"


def t_semantics():
    code, r = call('/api/semantics', token=state['token'])
    d = r['data']
    metrics = d.get('metrics') or []
    assert code == 200 and len(metrics) >= 8, f"指标数 {len(metrics)}"
    # 抽查一条口径定义，确认语义层不是空壳
    sales = next((m for m in metrics if m['name'] == '销售额'), None)
    assert sales and 'actual_amount' in sales['expr'], '销售额口径缺失'
    return f"{len(metrics)} 指标 / {len(d.get('dimensions') or [])} 维度 / {len(d.get('terms') or [])} 术语"


def t_feedback():
    """反馈闭环：拿到 history_id → 打一次「没用」→ 统计里能看到这条负样本。"""
    q = '冒烟自检用的反馈问题'
    code, r = call('/api/execute', 'POST',
                   {'question': q, 'sql': 'SELECT 1 AS n', 'want_chart': False},
                   token=state['token'])
    d = r['data']
    assert code == 200 and d.get('history_id'), '执行结果没带 history_id'

    code, r = call('/api/feedback', 'POST',
                   {'history_id': d['history_id'], 'useful': False, 'note': '冒烟自检'},
                   token=state['token'])
    assert code == 200 and r['data']['feedback'] is False, r

    code, r = call('/api/feedback/stats', token=state['token'])
    s = r['data']
    assert code == 200 and s['rated'] >= 1, s
    assert any(x['history_id'] == d['history_id'] for x in s['negative_samples']), '负样本里找不到刚才那条'
    rate = '—' if s['useful_rate'] is None else f"{s['useful_rate'] * 100:.1f}%"
    return f"id={d['history_id']} / 已评价 {s['rated']} / 有用率 {rate}"


SMOKE_QUESTION = '冒烟自检用的反馈问题'


def cleanup():
    """删掉冒烟自己写的那条 history，保持历史与负样本干净。"""
    import sqlite3
    from pathlib import Path
    db = Path(__file__).resolve().parent.parent / 'data' / 'query_history.db'
    if not db.exists():
        return 0
    conn = sqlite3.connect(db)
    n = conn.execute('DELETE FROM history WHERE question=?', (SMOKE_QUESTION,)).rowcount
    conn.commit()
    conn.close()
    return n


CHECKS = [
    ('后端存活 /api/health', t_health),
    ('未登录被拦 401', t_unauth),
    ('登录 admin', t_login),
    ('身份 /api/me', t_me),
    ('表规模 /api/tables', t_tables),
    ('自然语言→SQL（语义层）', t_preview),
    ('执行+图表+导出', t_execute_and_export),
    ('查询留痕', t_history),
    ('指标词典', t_semantics),
    ('反馈打点与汇总', t_feedback),
]

if __name__ == '__main__':
    print(f'冒烟自检 → {BASE}\n')
    for name, fn in CHECKS:
        check(name, fn)
    for ok, name, detail, cost in results:
        mark = f'{GREEN}PASS{END}' if ok else f'{RED}FAIL{END}'
        print(f'  {mark}  {name:<24} {DIM}{cost:>5.2f}s{END}  {detail}')
    removed = cleanup()
    if removed:
        print(f'  {DIM}已清理冒烟写入的 {removed} 条历史{END}')
    bad = sum(1 for ok, *_ in results if not ok)
    print()
    if bad:
        print(f'{RED}{bad}/{len(results)} 项失败{END}')
        sys.exit(1)
    print(f'{GREEN}{len(results)}/{len(results)} 全通过{END}  可以演示')
