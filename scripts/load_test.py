"""轻量并发压测：切分「查询链路」与「纯读接口」两类负载，输出 QPS / 延迟分位 / 错误率。

用法（先启动后端）：
    python scripts/load_test.py                 # 默认 8 并发，共 160 次请求
    python scripts/load_test.py --workers 16 --total 400 --port 8600

说明：
- 默认只压「不调用大模型」的只读接口（/api/stats、/api/semantics、/api/history），
  避免压测消耗模型 Token；加 --with-query 会压 /api/query（真实调用大模型，谨慎）。
- 结果写入 output/load_test_report.json，可直接作为性能测试材料。
"""
import argparse
import json
import random
import statistics
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READ_ENDPOINTS = ['/api/stats', '/api/semantics', '/api/history?page=1&page_size=20', '/api/tables', '/api/monitor/overview?days=7']


def call(base, path, method='GET', body=None, token=None, timeout=60):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return r.status, time.perf_counter() - t0
    except urllib.error.HTTPError as e:
        e.read()
        return e.code, time.perf_counter() - t0
    except Exception:
        return 0, time.perf_counter() - t0


def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(round((len(s) - 1) * p)))], 4)


def run_round(base, token, workers, total, with_query):
    lock = threading.Lock()
    results = []
    counter = {'i': 0}

    def worker():
        while True:
            with lock:
                if counter['i'] >= total:
                    return
                counter['i'] += 1
                idx = counter['i']
            if with_query and idx % 4 == 0:
                q = random.choice(['2025年各品类的销售额分别是多少？', '2025年各地区的销售额排名'])
                status, cost = call(base, '/api/query', 'POST', {'question': q, 'want_chart': True}, token, timeout=180)
            else:
                path = random.choice(READ_ENDPOINTS)
                status, cost = call(base, path, token=token)
            with lock:
                results.append((status, cost))

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    return results, wall


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8600)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--total', type=int, default=160)
    ap.add_argument('--with-query', action='store_true', help='包含 /api/query（会真实调用大模型）')
    args = ap.parse_args()
    base = f'http://{args.host}:{args.port}'

    status, _ = call(base, '/api/health')
    assert status == 200, '后端未启动'
    status, _ = call(base, '/api/login', 'POST', {'username': 'admin', 'password': 'admin123'})
    assert status == 200, '登录失败'
    req = urllib.request.Request(base + '/api/login', data=json.dumps({'username': 'admin', 'password': 'admin123'}).encode(),
                                 headers={'Content-Type': 'application/json'})
    token = json.loads(urllib.request.urlopen(req).read())['data']['token']

    results, wall = run_round(base, token, args.workers, args.total, args.with_query)
    ok = [c for st, c in results if 200 <= st < 400]
    lat = [c for _, c in results]
    report = {
        'base': base, 'workers': args.workers, 'total': len(results), 'with_query': args.with_query,
        'wall_seconds': round(wall, 2), 'qps': round(len(results) / wall, 2) if wall else 0,
        'success': len(ok), 'error_rate': round(1 - len(ok) / max(1, len(results)), 4),
        'latency_seconds': {'avg': round(statistics.mean(lat), 4) if lat else 0,
                            'p50': pct(lat, 0.5), 'p95': pct(lat, 0.95), 'p99': pct(lat, 0.99),
                            'max': round(max(lat), 4) if lat else 0},
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
    }
    out = ROOT / 'output' / 'load_test_report.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f'\n报告已写入 {out}')


if __name__ == '__main__':
    main()
