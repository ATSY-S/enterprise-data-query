"""LLM 用量与成本统计：按用户 / 按日汇总 Token 与估算费用。

DeepSeek 定价（人民币，估算口径，可在 constants 调整）：
- 输入（缓存未命中）：约 ¥2 / 百万 tokens
- 输出：约 ¥8 / 百万 tokens
"""
import contextvars
from datetime import datetime, timedelta

import store

PRICE_INPUT_PER_M = 2.0
PRICE_OUTPUT_PER_M = 8.0

_ctx_user: contextvars.ContextVar[str] = contextvars.ContextVar('llm_user', default='anonymous')
_ctx_source: contextvars.ContextVar[str] = contextvars.ContextVar('llm_source', default='query')


def set_context(username: str = 'anonymous', source: str = 'query') -> None:
    _ctx_user.set(username or 'anonymous')
    _ctx_source.set(source)


def current_user() -> str:
    return _ctx_user.get()


def current_source() -> str:
    return _ctx_source.get()


def estimate_cost(prompt_tokens: int, completion_tokens: int) -> float:
    return round(prompt_tokens / 1_000_000 * PRICE_INPUT_PER_M
                 + completion_tokens / 1_000_000 * PRICE_OUTPUT_PER_M, 6)


def record(model: str, prompt_tokens: int, completion_tokens: int, elapsed: float,
           success: bool = True, username: str | None = None, source: str | None = None) -> None:
    try:
        total = int(prompt_tokens or 0) + int(completion_tokens or 0)
        cost = estimate_cost(int(prompt_tokens or 0), int(completion_tokens or 0))
        with store.conn() as c:
            c.execute('''INSERT INTO llm_usage(ts,username,model,prompt_tokens,completion_tokens,
                         total_tokens,cost,elapsed,success,source) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                      (store.now_iso(), username or current_user(), model,
                       int(prompt_tokens or 0), int(completion_tokens or 0), total, cost,
                       round(float(elapsed or 0), 2), int(bool(success)),
                       source or current_source()))
            c.commit()
    except Exception:
        pass


def summary(days: int = 7) -> dict:
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec='seconds')
    with store.conn() as c:
        total = c.execute('''SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0),
                             COALESCE(SUM(completion_tokens),0), COALESCE(SUM(total_tokens),0),
                             COALESCE(SUM(cost),0), COALESCE(AVG(elapsed),0),
                             COALESCE(SUM(CASE WHEN success=0 THEN 1 ELSE 0 END),0)
                             FROM llm_usage WHERE ts >= ?''', (since,)).fetchone()
        by_user = c.execute('''SELECT username, COUNT(*) calls, COALESCE(SUM(total_tokens),0) tokens,
                               COALESCE(SUM(cost),0) cost FROM llm_usage WHERE ts >= ?
                               GROUP BY username ORDER BY calls DESC LIMIT 20''', (since,)).fetchall()
        by_day = c.execute('''SELECT substr(ts,1,10) d, COUNT(*) calls,
                              COALESCE(SUM(total_tokens),0) tokens, COALESCE(SUM(cost),0) cost,
                              COALESCE(SUM(CASE WHEN success=0 THEN 1 ELSE 0 END),0) fails
                              FROM llm_usage WHERE ts >= ? GROUP BY d ORDER BY d''', (since,)).fetchall()
    calls = int(total[0] or 0)
    return {
        'days': days,
        'calls': calls,
        'prompt_tokens': int(total[1] or 0),
        'completion_tokens': int(total[2] or 0),
        'total_tokens': int(total[3] or 0),
        'cost': round(float(total[4] or 0), 4),
        'avg_elapsed': round(float(total[5] or 0), 2),
        'fail_calls': int(total[6] or 0),
        'by_user': [{'username': r[0], 'calls': r[1], 'tokens': r[2], 'cost': round(r[3], 4)}
                    for r in by_user],
        'by_day': [{'date': r[0], 'calls': r[1], 'tokens': r[2],
                    'cost': round(r[3], 4), 'fails': r[4]} for r in by_day],
        'price_note': f'按输入 ¥{PRICE_INPUT_PER_M}/百万、输出 ¥{PRICE_OUTPUT_PER_M}/百万估算',
    }
