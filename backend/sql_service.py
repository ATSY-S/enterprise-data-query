"""SQL 服务层：生成、纠错、错误分类、失败建议、步骤追踪、权限改写。

对外接口保持兼容（generate / generate_and_execute / classify_error / failure_advice），
新增参数均有默认值，不影响既有调用方和评测脚本。
"""
import logging
import re
import time
from typing import Any

import config
from cache_service import get_cached, set_cached
from llm_client import chat, build_messages, clean_sql
from tools import execute_sql

logger = logging.getLogger('sql_service')

RETRYABLE = ('no such column', 'no such table', 'ambiguous column', 'near ', 'syntax error',
             'no such function', 'wrong number of arguments', 'misuse of aggregate')
FATAL = ('only select', 'not allowed', '不允许多条', '只允许 select', '检测到写操作', '无权访问',
         '安全阈值', '危险函数')
SQL_START = re.compile(r'^(SELECT|WITH)\b', re.I)


def looks_like_sql(text: str) -> bool:
    """模型有时会拒绝作答（"抱歉，我不能……"），那不是 SQL。"""
    return bool(SQL_START.match((text or '').strip()))


def classify_error(msg: str) -> str:
    """错误分类：安全类立即拒绝，语法/字段类可重试。"""
    low = msg.lower()
    if any(k in low or k in msg for k in FATAL):
        return 'security'
    if any(k in low for k in RETRYABLE):
        return 'syntax_or_schema'
    return 'unknown'


def failure_advice(question: str, error_type: str, message: str) -> str:
    """给用户可操作的失败建议，不扔裸报错。"""
    if error_type == 'refused':
        return f'模型没有生成可执行的 SQL：{message} 建议换个问法，把指标、维度、时间范围说清楚。'
    if error_type == 'security':
        return ('系统拒绝了这条查询：包含写操作、多条语句、危险函数，或超出你的数据权限。'
                '本系统只允许读取授权范围内的数据，请换一个查询类问题。')
    if error_type == 'syntax_or_schema':
        return (f'模型生成的 SQL 多次执行失败（{message}）。建议：'
                '①把问题说得更具体，例如指明"按地区"或"按月份"；'
                '②在「指标口径」页面确认字段名；③打开"先确认 SQL"开关手动核对。')
    return f'查询未能完成：{message}。建议换一种问法，或联系管理员确认数据源配置。'


def _max_retries(enable_retry: bool) -> int:
    if not enable_retry:
        return 0
    try:
        import settings_service
        n = int((settings_service.get('llm') or {}).get('max_retries', config.MAX_SQL_RETRIES))
        return max(0, min(n, 10))
    except Exception:
        return config.MAX_SQL_RETRIES


def _emit(steps, on_step, name: str, elapsed_ms: int, status: str = 'ok', detail: str = '') -> None:
    item = {'step': name, 'elapsed_ms': int(elapsed_ms), 'status': status, 'detail': detail}
    if steps is not None:
        steps.append(item)
    if on_step:
        try:
            on_step(item)
        except Exception:
            pass


def _scope_key(user: dict | None) -> str:
    """缓存作用域：角色 + 行级范围 + 可见表 + 脱敏列。"""
    if not user:
        return ''
    try:
        import rbac_service
        role = rbac_service.get_role(user.get('role', ''))
        return repr((user.get('role'), role.get('row_scope'), role.get('allowed_tables'),
                     role.get('mask_columns')))
    except Exception:
        return str(user.get('role', ''))


def _allowed(user: dict | None):
    if not user:
        return None
    try:
        import rbac_service
        return rbac_service.allowed_tables(user)
    except Exception:
        return None


def want_prune(prune_schema: bool | None = None) -> bool:
    """是否按问题裁剪表结构：显式传参优先，否则读取系统设置 llm.prune_schema（默认开）。"""
    if prune_schema is not None:
        return bool(prune_schema)
    try:
        import settings_service
        return bool((settings_service.get('llm') or {}).get('prune_schema', True))
    except Exception:
        return True


def generate(question: str, prune_schema: bool | None = None, user: dict | None = None,
             username: str | None = None) -> dict[str, Any]:
    """只生成 SQL，不执行。"""
    t0 = time.time()
    prune_schema = want_prune(prune_schema)
    text = chat(build_messages(question, prune_schema=prune_schema,
                               allowed_tables=_allowed(user)),
                username=username or (user or {}).get('username'), source='preview')
    if not looks_like_sql(text):
        return {'question': question, 'sql': '', 'success': False,
                'message': text.strip().rstrip(';'),
                'elapsed': round(time.time() - t0, 2)}
    return {'question': question, 'sql': clean_sql(text), 'success': True, 'message': '',
            'elapsed': round(time.time() - t0, 2)}


def execute_sql_cached(sql: str, scope: str = '', username: str = '') -> dict[str, Any]:
    """先查缓存，未命中再执行并回填。缓存键带权限作用域，避免跨用户串结果。"""
    hit = get_cached(sql, scope)
    if hit is not None:
        return {**hit, 'from_cache': True}
    result = execute_sql(sql, username=username)
    if result['success']:
        set_cached(sql, result, scope)
    return {**result, 'from_cache': False}


def generate_and_execute(
    question: str,
    enable_retry: bool = True,
    prune_schema: bool | None = None,
    use_cache: bool = True,
    user: dict | None = None,
    username: str | None = None,
    source: str = 'query',
    steps: list | None = None,
    on_step=None,
) -> dict[str, Any]:
    """完整闭环：生成 → 权限校验/行级改写 → 执行 → 分类重试。"""
    t0 = time.time()
    uname = username or (user or {}).get('username')
    allowed = _allowed(user)
    prune_schema = want_prune(prune_schema)
    messages = build_messages(question, prune_schema=prune_schema, allowed_tables=allowed)
    max_retries = _max_retries(enable_retry)
    sql = ''
    result: dict[str, Any] = {
        'success': False, 'data': [], 'columns': [], 'row_count': 0, 'message': ''
    }
    retries = 0
    error_type = None
    used_cache = False
    executed_sql = ''
    scope = _scope_key(user)

    for attempt in range(max_retries + 1):
        tg = time.perf_counter()
        raw = chat(messages, username=uname, source=source)
        gen_ms = (time.perf_counter() - tg) * 1000
        sql = clean_sql(raw)
        _emit(steps, on_step, '生成 SQL' if attempt == 0 else f'修正 SQL（第 {attempt} 次）',
              gen_ms, 'ok', sql[:300])
        if not looks_like_sql(sql):
            result = {'success': False, 'data': [], 'columns': [], 'row_count': 0,
                      'message': sql.rstrip(';')}
            error_type = 'refused'
            _emit(steps, on_step, '模型拒答', 0, 'fail', result['message'][:120])
            break
        # 权限校验：表级访问控制（模型生成、人工确认 SQL 都走这里）
        if user:
            try:
                import rbac_service
                rbac_service.check_allowed_tables(sql, user)
            except Exception as e:
                result = {'success': False, 'data': [], 'columns': [], 'row_count': 0,
                          'message': str(e)}
                error_type = 'security'
                _emit(steps, on_step, '权限校验', 0, 'blocked', str(e)[:160])
                break
            try:
                import rbac_service
                executed_sql = rbac_service.apply_row_scope(sql, user)
            except Exception:
                executed_sql = sql
        else:
            executed_sql = sql

        te = time.perf_counter()
        if use_cache:
            result = execute_sql_cached(executed_sql, scope, uname or '')
            used_cache = result.get('from_cache', False)
        else:
            result = execute_sql(executed_sql, username=uname or '')
            used_cache = False
        exec_ms = (time.perf_counter() - te) * 1000
        if result['success']:
            _emit(steps, on_step, '执行 SQL', exec_ms, 'ok',
                  f"{result['row_count']} 行" + ('（缓存命中）' if used_cache else ''))
            break
        _emit(steps, on_step, '执行 SQL', exec_ms, 'fail', result['message'][:200])
        error_type = classify_error(result['message'])
        if error_type == 'security' or not enable_retry:
            break
        if attempt == max_retries:
            break
        # 只有真正要回灌模型重试时才计数
        retries = attempt + 1
        messages.append({'role': 'assistant', 'content': sql})
        messages.append({
            'role': 'user',
            'content': f'上一条 SQL 执行失败：{result["message"]}。请根据错误修正 SQL，只输出修正后的 SQL。',
        })

    return {
        'sql': sql,
        'executed_sql': executed_sql,
        'success': result['success'],
        'columns': result['columns'],
        'data': result['data'],
        'row_count': result['row_count'],
        'total_rows': result.get('total_rows', result['row_count']),
        'truncated': result.get('truncated', False),
        'retries': retries,
        'error_type': error_type,
        'elapsed': round(time.time() - t0, 2),
        'message': result['message'],
        'advice': '' if result['success'] else failure_advice(question, error_type, result['message']),
        'from_cache': used_cache,
        'steps': steps if steps is not None else [],
        'from_cache_used': used_cache,
    }
