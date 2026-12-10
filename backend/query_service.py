"""查询编排层：把 SQL 服务与后处理（统计/图表/导出/留痕）串起来。"""
import json
from tools import get_statistics, export_to_excel, save_history
from chart_service import build_chart
from labels import column_labels
from sql_service import generate as sql_generate, generate_and_execute
from stats_service import data_range


def query(question: str, want_chart: bool = True, want_export: bool = False,
          username: str = 'anonymous') -> dict:
    r = generate_and_execute(question)
    out = {'question': question, **r}
    if r.get('columns'):
        out['column_labels'] = column_labels(r['columns'])

    if r['success'] and r['data']:
        data_json = json.dumps(r['data'], ensure_ascii=False, default=str)
        out['statistics'] = get_statistics(data_json).get('data', {})
        if want_chart:
            out['chart'] = build_chart(r['data'], r['columns'], title=question[:40], hint=question)
        if want_export:
            exp = export_to_excel(data_json)
            if exp['success']:
                out['export_path'] = exp['path']

    # 查空时给出数据范围：相对时间（最近/本月）在演示数据上必然落空，
    # 不提示的话用户会以为系统坏了。
    empty = r['success'] and (r['row_count'] == 0 or not any(
        v is not None for row in r['data'] for v in row.values()))
    if empty:
        start, end = data_range()
        reason = '0 行结果' if r['row_count'] == 0 else '结果为空值（NULL）'
        out['message'] = (f'查询已执行，{reason}。数据范围为 {start} 至 {end}；'
                          '问“最近 / 本月 / 上个月”这类相对时间时，请换成具体年月。')

    history_id = save_history(question, r['sql'], r['success'], r['row_count'],
                              r['elapsed'], username=username,
                              error=r.get('message') if not r['success'] else None)
    out['history_id'] = history_id      # 前端「有用/没用」按这个 id 回写
    return out


def preview(question: str) -> dict:
    return sql_generate(question)
