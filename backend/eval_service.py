"""在线评测平台：题集管理、在线跑批、通过率/失败分类、历史对比、Badcase 回流。

数据集来源：
- eval/cases_random.json（随机生成 30 题，带标准答案）
- eval/cases_seed7.json
- eval/cases_extended.json（扩展 100+ 题）
- eval/questions.json（30 题）
- eval_cases 表（人工新增 / 负反馈回流 / Badcase 转用例）
"""
import json
import math
import time
from datetime import datetime
from pathlib import Path

import store
from config import ROOT
from exceptions import NotFoundError, ValidationError

EVAL_DIR = ROOT / 'eval'
DATASETS = {
    'all': {'label': '全部评测集（去重）', 'file': None},
    'random': {'label': '随机 30 题（seed=42）', 'file': 'cases_random.json'},
    'seed7': {'label': '种子 7（5 题）', 'file': 'cases_seed7.json'},
    'extended': {'label': '扩展评测集（seed=2026）', 'file': 'cases_extended.json'},
    'manual': {'label': '人工补充评测集（58 题）', 'file': 'cases_manual.json'},
    'questions': {'label': '业务题库 30 题', 'file': 'questions.json'},
    'custom': {'label': '自定义 / Badcase 用例', 'file': None},
}
_FILE_KEYS = ('random', 'seed7', 'extended', 'manual', 'questions')


def _load_file(name: str) -> list[dict]:
    meta = DATASETS.get(name)
    if not meta or not meta.get('file'):
        return []
    p = EVAL_DIR / meta['file']
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding='utf-8'))
    except Exception:
        return []
    if isinstance(raw, dict):
        raw = raw.get('cases', [])
    out = []
    for i, c in enumerate(raw):
        out.append({'id': c.get('id', f'{name}-{i + 1}'), 'question': c.get('question', ''),
                    'category': c.get('category', '未分类'), 'expected': c.get('expected'),
                    'oracle_sql': c.get('oracle_sql', ''), 'params': c.get('params', [])})
    return out


def _load_custom() -> list[dict]:
    with store.conn() as c:
        rows = c.execute('SELECT * FROM eval_cases ORDER BY id').fetchall()
    return [{'id': f'case-{r["id"]}', 'db_id': r['id'], 'question': r['question'],
             'category': r['category'] or '自定义', 'expected': r['expected_value'],
             'oracle_sql': r['expected_sql'] or '', 'params': [],
             'source': r['source'], 'note': r['note'], 'created_by': r['created_by']}
            for r in rows]


def load_dataset(name: str) -> list[dict]:
    if name == 'custom':
        return _load_custom()
    if name == 'all':
        seen, merged = set(), []
        for key in _FILE_KEYS + ('custom',):
            for it in load_dataset(key):
                if it['question'] in seen:
                    continue
                seen.add(it['question'])
                merged.append(it)
        return merged
    return _load_file(name)


def dataset_label(name: str) -> str:
    """评测集展示名：all 的题数随文件去重结果动态计算，避免写死数字与数据不一致。"""
    if name == 'all':
        return f'全部评测集（去重 {len(load_dataset("all"))} 题）'
    return DATASETS.get(name, {}).get('label', name)


def dataset_overview() -> list[dict]:
    out = []
    for key, meta in DATASETS.items():
        items = load_dataset(key)
        cats = {}
        for it in items:
            cats[it['category']] = cats.get(it['category'], 0) + 1
        out.append({'key': key, 'label': dataset_label(key), 'count': len(items),
                    'categories': cats})
    return out


def _num_close(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.02, abs(b) * 0.005)


def _match_value(got, expected) -> bool:
    if expected is None:
        return True
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        for v in got:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and _num_close(float(v), float(expected)):
                return True
        # 字符串数字也尝试一次
        for v in got:
            try:
                if v is not None and _num_close(float(v), float(expected)):
                    return True
            except (TypeError, ValueError):
                continue
        return False
    if isinstance(expected, list):
        # expected 为行列表，如 [["蓝牙耳机", 4932], ...]
        rows = got
        for exp in expected:
            if isinstance(exp, list):
                found = False
                for row in rows:
                    vals = list(row.values())
                    ok = True
                    for item in exp:
                        if isinstance(item, (int, float)) and not isinstance(item, bool):
                            if not any(isinstance(v, (int, float)) and _num_close(float(v), float(item)) for v in vals):
                                ok = False; break
                        else:
                            if not any(str(item) == str(v) or str(item) in str(v) for v in vals):
                                ok = False; break
                    if ok:
                        found = True; break
                if not found:
                    return False
            else:
                if not any(str(exp) in str(r) for r in got):
                    return False
        return True
    return any(str(expected) == str(v) for v in got)


def evaluate_item(item: dict, user: dict, use_llm: bool = True) -> dict:
    import sql_service
    q = item['question']
    t0 = time.time()
    try:
        r = sql_service.generate_and_execute(q, user=user, username=user.get('username'),
                                             source='eval', use_cache=True)
    except Exception as e:
        return {'id': item.get('id'), 'question': q, 'category': item.get('category'),
                'success': False, 'passed': False, 'sql': '', 'retries': 0,
                'elapsed': round(time.time() - t0, 2), 'error': str(e)[:300],
                'expected': item.get('expected'), 'got': None, 'error_type': 'exception'}
    success = bool(r.get('success'))
    passed = success
    error_type = r.get('error_type') or (None if success else 'execution')
    got = None
    expected = item.get('expected')
    if success and expected is not None:
        rows = r.get('data') or []
        try:
            if isinstance(expected, list) and expected and not isinstance(expected[0], list):
                got = [next(iter(row.values()), None) for row in rows[:50]]
            elif isinstance(expected, list) and isinstance(expected[0], list):
                got = rows[:30]
            else:
                got = next(iter(rows[0].values()), None) if rows and rows[0] else None
        except Exception:
            got = None
        # 标量：取结果中所有数值/值比对；期望为「行列表」时传原始行（_match_value 需按行取 values）
        if isinstance(expected, list) and any(isinstance(x, list) for x in expected):
            passed = _match_value(rows[:30], expected)
        else:
            flat = []
            for row in rows[:50]:
                flat.extend(row.values())
            passed = _match_value(flat, expected)
        if not passed:
            error_type = 'wrong_result'
    elif success and expected is None:
        passed = bool(r.get('row_count'))
        if not passed:
            error_type = 'empty_result'
    return {'id': item.get('id'), 'question': q, 'category': item.get('category'),
            'success': success, 'passed': passed, 'sql': r.get('sql', ''),
            'retries': r.get('retries', 0), 'elapsed': r.get('elapsed', round(time.time() - t0, 2)),
            'error': None if success else (r.get('message') or '')[:300],
            'error_type': error_type, 'expected': expected if not isinstance(expected, list) else f'[列表 {len(expected)} 项]',
            'got': got if not isinstance(got, list) else f'[列表 {len(got)} 行]'}


def run_eval(dataset: str, limit: int | None = None, user: dict | None = None) -> dict:
    if dataset not in DATASETS:
        raise ValidationError('未知评测集')
    items = load_dataset(dataset)
    if not items:
        raise ValidationError('评测集为空')
    if limit:
        items = items[:max(1, min(int(limit), len(items)))]
    user = user or {'username': 'eval', 'role': 'admin'}
    t0 = time.time()
    results = []
    for it in items:
        results.append(evaluate_item(it, user))
    total = len(results)
    passed = sum(1 for x in results if x['passed'])
    accuracy = round(passed / total, 4) if total else 0.0
    by_cat = {}
    fail_reasons = {}
    for x in results:
        cat = by_cat.setdefault(x['category'], {'total': 0, 'passed': 0})
        cat['total'] += 1
        cat['passed'] += 1 if x['passed'] else 0
        if not x['passed']:
            key = x.get('error_type') or 'unknown'
            fail_reasons[key] = fail_reasons.get(key, 0) + 1
    duration = round(time.time() - t0, 2)
    summary = {
        'dataset': dataset, 'dataset_label': dataset_label(dataset),
        'total': total, 'passed': passed, 'accuracy': accuracy,
        'avg_elapsed': round(sum(x['elapsed'] for x in results) / total, 2) if total else 0,
        'total_retries': sum(x['retries'] for x in results),
        'by_category': [{'category': k, **v, 'rate': round(v['passed'] / v['total'], 4) if v['total'] else 0}
                        for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]['total'])],
        'fail_reasons': fail_reasons, 'duration': duration,
        'time': store.now_iso(), 'username': user.get('username', ''),
        'results': results,
    }
    with store.conn() as c:
        cur = c.execute('''INSERT INTO eval_runs(ts,username,dataset,total,passed,accuracy,avg_elapsed,
                           total_retries,details,duration) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                        (summary['time'], summary['username'], dataset, total, passed, accuracy,
                         summary['avg_elapsed'], summary['total_retries'],
                         json.dumps(summary, ensure_ascii=False), duration))
        run_id = int(cur.lastrowid)
        c.commit()
    summary['run_id'] = run_id
    return summary


def _run_label(dataset: str, total: int | None = None) -> str:
    """历史记录展示名：all 按该次实际执行的题数标注（历史运行题数可能不同），其余取静态标签。"""
    if dataset == 'all' and total:
        return f'全部评测集（去重 {int(total)} 题）'
    return DATASETS.get(dataset, {}).get('label', dataset)


def list_runs(limit: int = 30) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('''SELECT id,ts,username,dataset,total,passed,accuracy,avg_elapsed,
                            total_retries,duration FROM eval_runs ORDER BY id DESC LIMIT ?''',
                         (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d['dataset_label'] = _run_label(d['dataset'], d.get('total'))
        out.append(d)
    return out


def get_run(run_id: int) -> dict:
    with store.conn() as c:
        r = c.execute('SELECT * FROM eval_runs WHERE id=?', (run_id,)).fetchone()
    if not r:
        raise NotFoundError('评测记录不存在')
    d = dict(r)
    d['dataset_label'] = _run_label(d['dataset'], d.get('total'))
    try:
        d['details'] = json.loads(d['details'] or '{}')
    except Exception:
        d['details'] = {}
    return d


# ---------- 用例维护 / Badcase 回流 ----------

def list_cases() -> list[dict]:
    with store.conn() as c:
        rows = c.execute('SELECT * FROM eval_cases ORDER BY id DESC').fetchall()
    return [dict(r) for r in rows]


def add_case(question: str, expected_sql: str = '', expected_value=None, category: str = 'badcase',
             source: str = 'manual', note: str = '', username: str = '') -> dict:
    q = (question or '').strip()
    if not q:
        raise ValidationError('问题不能为空')
    try:
        val = float(expected_value) if expected_value not in (None, '') else None
    except (TypeError, ValueError):
        raise ValidationError('标准答案必须是数字（或留空表示只检查有结果）')
    with store.conn() as c:
        exists = c.execute('SELECT id FROM eval_cases WHERE question=?', (q,)).fetchone()
        if exists:
            return {'success': True, 'id': exists[0], 'message': '该问题已在用例集中'}
        cur = c.execute('''INSERT INTO eval_cases(question,expected_sql,expected_value,category,
                           source,note,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)''',
                        (q[:300], (expected_sql or '')[:2000], val, category or 'badcase',
                         source, (note or '')[:300], store.now_iso(), username))
        cid = int(cur.lastrowid)
        c.commit()
    return {'success': True, 'id': cid, 'message': '已加入评测用例集'}


def delete_case(case_id: int) -> dict:
    with store.conn() as c:
        r = c.execute('SELECT 1 FROM eval_cases WHERE id=?', (case_id,)).fetchone()
        if not r:
            raise NotFoundError('用例不存在')
        c.execute('DELETE FROM eval_cases WHERE id=?', (case_id,))
        c.commit()
    return {'success': True, 'message': '用例已删除'}


def badcases() -> list[dict]:
    """从负反馈与失败查询中汇总待转化 Badcase。"""
    try:
        import feedback_service
        stats = feedback_service.stats({'role': 'admin', 'username': 'admin'})
        bad = stats.get('negative_samples', [])
    except Exception:
        bad = []
    with store.conn() as c:
        existing = {r[0] for r in c.execute('SELECT question FROM eval_cases').fetchall()}
    out = []
    for b in bad:
        out.append({'history_id': b['history_id'], 'question': b['question'], 'sql': b.get('sql', ''),
                    'note': b.get('note', ''), 'ts': b.get('ts'), 'username': b.get('username', ''),
                    'in_eval_set': b['question'] in existing,
                    'expected_sql': b.get('sql', '')})
    return out


def quality_dashboard() -> dict:
    """质量看板：准确率 / 重试率 / 延迟趋势（按评测批次与按日）。"""
    with store.conn() as c:
        runs = c.execute('''SELECT id,ts,dataset,total,passed,accuracy,avg_elapsed,total_retries
                            FROM eval_runs ORDER BY id DESC LIMIT 30''').fetchall()
        days = c.execute('''SELECT substr(ts,1,10) d, COUNT(*) runs, AVG(accuracy) acc,
                            AVG(avg_elapsed) elapsed, SUM(total_retries) retries, SUM(total) total
                            FROM eval_runs GROUP BY d ORDER BY d DESC LIMIT 14''').fetchall()
    return {
        'runs': [dict(r) for r in runs],
        'trend': [{'date': r['d'], 'runs': r['runs'], 'accuracy': round(r['acc'] or 0, 4),
                   'avg_elapsed': round(r['elapsed'] or 0, 2), 'retries': r['retries'] or 0,
                   'total': r['total'] or 0,
                   'retry_rate': round((r['retries'] or 0) / (r['total'] or 1), 4)}
                  for r in reversed(days)],
        'latest': dict(runs[0]) if runs else None,
    }
