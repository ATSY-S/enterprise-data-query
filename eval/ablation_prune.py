"""表裁剪消融：完整 8 表 vs 按关键词裁剪，同一批题、同一模型。

对应论文里「省提示词还是保正确率」那一节，也是系统默认关闭裁剪的依据。
与 eval_with_oracle 使用同一套判定（逐格比对，数值容差 1%），
只是生成侧换成 prune_schema=True。

用法：
  python eval/ablation_prune.py eval/cases_random.json
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))

import eval_with_oracle as eo  # noqa: E402
from semantic import schema_text, selected_tables  # noqa: E402
from sql_service import generate_and_execute  # noqa: E402

MODES = (('full', False), ('pruned', True))


def run(case_file, limit=None):
    data = json.load(open(case_file, encoding='utf-8'))
    cases = data['cases'][:limit] if limit else data['cases']
    results = {'full': [], 'pruned': []}
    print(f'表裁剪消融：{len(cases)} 题，两组只差表结构是否裁剪')

    for i, c in enumerate(cases, 1):
        for mode, prune in MODES:
            r = generate_and_execute(c['question'], enable_retry=True, prune_schema=prune)
            match, detail = (eo.compare(r['data'], c['expected'])
                             if r['success'] else (False, 'SQL 执行失败'))
            rec = {
                'id': c['id'], 'question': c['question'],
                'sql': r['sql'], 'success': r['success'], 'match': match,
                'detail': detail, 'retries': r['retries'],
                'elapsed': r['elapsed'],
                'tables': selected_tables(c['question']) if prune else list(selected_tables('')),
                'prompt_len': len(schema_text(c['question'])) if prune else len(schema_text()),
            }
            results[mode].append(rec)
            print(f"[{i:02d}/{len(cases)}] {c['id']} {mode:<6} "
                  f"{'PASS' if match else 'FAIL':<4} {detail[:30]:<30} 重试{r['retries']}")

    summary = {}
    for mode, rs in results.items():
        n = len(rs)
        summary[mode] = {
            'total': n,
            'exec_rate': round(sum(x['success'] for x in rs) / n * 100, 1),
            'accuracy': round(sum(x['match'] for x in rs) / n * 100, 1),
            'avg_retries': round(sum(x['retries'] for x in rs) / n, 2),
            'avg_elapsed': round(sum(x['elapsed'] for x in rs) / n, 2),
            'avg_prompt_len': round(sum(x['prompt_len'] for x in rs) / n),
        }

    print('\n=== 汇总 ===')
    for k, v in summary.items():
        print(k, v)
    out = ROOT / 'output' / 'eval'
    out.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    (out / f'ablation_prune_{ts}.json').write_text(
        json.dumps({'time': datetime.now().isoformat(timespec='seconds'),
                    'case_file': str(case_file), 'summary': summary,
                    'details': results}, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary


if __name__ == '__main__':
    f = sys.argv[1] if len(sys.argv) > 1 else 'eval/cases_random.json'
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    run(ROOT / f, limit)
