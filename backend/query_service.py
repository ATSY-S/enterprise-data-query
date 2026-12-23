"""查询编排层：语义层/多轮上下文 → SQL 服务 → 脱敏/统计/图表/洞察/导出/留痕。"""
import json
from typing import Any

import config
from chart_service import build_chart
from labels import column_labels
from semantic import trace as semantic_trace
from sql_service import generate as sql_generate, generate_and_execute
from stats_service import data_range
from tools import export_to_excel, get_statistics, save_history


def _record_traces(history_id: int, steps: list[dict]) -> None:
    try:
        import store
        with store.conn() as c:
            for s in steps or []:
                c.execute('''INSERT INTO query_traces(history_id,ts,step,elapsed_ms,detail)
                             VALUES(?,?,?,?,?)''',
                          (history_id, store.now_iso(), s.get('step', ''),
                           int(s.get('elapsed_ms', 0)), str(s.get('detail', ''))[:500]))
            c.commit()
    except Exception:
        pass


def query(question: str, want_chart: bool = True, want_export: bool = False,
          username: str = 'anonymous', user: dict | None = None,
          conversation_id: int | None = None, want_insights: bool = True,
          clarify: bool = True, on_step=None, refresh: bool = False) -> dict:
    import conversation_service
    import insight_service
    import rbac_service

    # 1) 歧义澄清：仅在页面发起且无上下文时生效（评测/脚本调用 user=None 不触发）
    if user is not None and clarify:
        info = conversation_service.clarify_check(question, conversation_id)
        if info.get('needed'):
            return {'question': question, 'sql': '', 'success': False, 'clarify': info,
                    'message': info['message'], 'advice': '', 'history_id': None,
                    'conversation_id': conversation_id, 'columns': [], 'data': [],
                    'row_count': 0, 'retries': 0, 'elapsed': 0.0, 'elapsed_time': 0.0,
                    'error_type': None, 'steps': [], 'insights': []}

    # 2) 会话与多轮指代改写
    conv_id = conversation_id
    if user is not None:
        if conv_id:
            conversation_service.get(conv_id, user)          # 越权校验
        else:
            conv = conversation_service.create(username, question[:40])
            conv_id = conv['id']
    rw = conversation_service.rewrite_question(question, conv_id, user) if conv_id else \
        {'question': question, 'rewritten': False, 'context_used': False}
    effective_question = rw['question'] if rw.get('rewritten') else question

    steps: list[dict] = []
    r = generate_and_execute(effective_question, user=user, username=username,
                             source='query', steps=steps, on_step=on_step,
                             use_cache=not refresh)
    out: dict[str, Any] = {'question': question, **r}
    out['steps'] = steps
    out['conversation_id'] = conv_id
    out['context_used'] = bool(rw.get('rewritten') or rw.get('context_used'))
    out['rewritten_question'] = rw.get('rewritten', False)
    out['effective_question'] = question if not rw.get('rewritten') else rw.get('previous_question', '')
    if r.get('columns'):
        out['column_labels'] = column_labels(r['columns'])

    # 3) 字段级脱敏（管理员/无 user 不脱敏）
    masked_cols: list[str] = []
    if user is not None and r.get('data'):
        data, masked_cols = rbac_service.mask_rows(r['data'], user)
        out['data'] = data
        r = {**r, 'data': data}
    out['masked_columns'] = masked_cols

    # 4) 后处理：统计 / 图表 / 洞察 / 导出
    if r['success'] and r['data']:
        data_json = json.dumps(r['data'], ensure_ascii=False, default=str)
        out['statistics'] = get_statistics(data_json).get('data', {})
        if want_chart:
            out['chart'] = build_chart(r['data'], r['columns'], title=question[:40], hint=question)
        if want_insights:
            out['insights'] = insight_service.generate_insights(r['columns'], r['data'], question)
        if want_export:
            allow_export = True
            if user is not None:
                allow_export = rbac_service.has_perm(user, 'query:export')
            if allow_export:
                exp = export_to_excel(data_json, owner=username)
                if exp['success']:
                    out['export_path'] = exp['path']

    # 5) 空结果数据范围提示
    empty = r['success'] and (r['row_count'] == 0 or not any(
        v is not None for row in r['data'] for v in row.values()))
    if empty:
        start, end = data_range()
        reason = '0 行结果' if r['row_count'] == 0 else '结果为空值（NULL）'
        out['message'] = (f'查询已执行，{reason}。数据范围为 {start} 至 {end}；'
                          '问“最近 / 本月 / 上个月”这类相对时间时，请换成具体年月。')

    # 6) 语义层命中溯源
    try:
        allowed = rbac_service.allowed_tables(user) if user else None
        out['semantic_trace'] = semantic_trace(question, allowed)
    except Exception:
        out['semantic_trace'] = {'metrics': [], 'dimensions': [], 'terms': [], 'tables': []}

    # 7) 留痕 + 步骤追踪
    history_id = save_history(question, r.get('sql', ''), r['success'], r['row_count'],
                              r['elapsed'], username=username,
                              error=r.get('message') if not r['success'] else None)
    out['history_id'] = history_id
    _record_traces(history_id, steps)

    # 8) 会话消息
    if conv_id:
        try:
            answer = out.get('message', '')
            if r['success']:
                answer = '查询完成，共 ' + str(r['row_count']) + ' 行结果。'
            conversation_service.add_message(conv_id, 'user', question)
            conversation_service.add_message(conv_id, 'assistant', answer, history_id=history_id,
                                             sql=r.get('sql', ''),
                                             meta={'success': r['success'],
                                                   'row_count': r['row_count'],
                                                   'masked_columns': masked_cols,
                                                   'insight_count': len(out.get('insights') or [])})
        except Exception:
            pass
    return out


def preview(question: str, user: dict | None = None, username: str = '') -> dict:
    return sql_generate(question, user=user, username=username or None)
