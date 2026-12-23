"""多轮会话：会话列表 / 重命名 / 删除 / 上下文记忆与指代改写 / 歧义澄清。

- 每轮问答落 conversation_messages，保存 history_id 与生成的 SQL；
- 追问时把最近若干轮作为上下文注入提示词，规则化识别指代（“那按地区拆开呢”）；
- 问题过于含糊（没有任何指标/维度/时间线索）时先反问澄清，避免硬查答非所问。
"""
from typing import Any

import store
from exceptions import NotFoundError, PermissionDeniedError, ValidationError

CONTEXT_TURNS = 3
# 判定「自带业务信息」的关键词：命中任意一个就不触发澄清反问
BUSINESS_WORDS = (
    '销售', '订单', '客户', '商品', '品类', '门店', '地区', '城市', '活动', '券', '核销',
    '预算', '员工', '毛利', '销量', '客单价', '金额', '折扣', '支付', '会员', '渠道',
    '排名', '排行', '趋势', '同比', '环比', '占比', 'top', 'TOP', '多少', '总数', '平均',
    '统计', '分布', '明细', '利润', '成本', '营收', '业绩', '数量',
)
FOLLOWUP_HINTS = ('那', '那么', '换成', '换按', '再按', '再看', '按', '其中', '它的', '这个',
                  '上面', '上述', '继续', '同样', '也按', '如果', '只', '只看')
VAGUE_WORDS = ('看看数据', '分析一下', '分析下', '怎么样', '情况如何', '帮我看看', '查一下',
               '看看', '数据怎么样', '有什么数据')


def _row_conv(r) -> dict:
    return {'id': r['id'], 'username': r['username'], 'title': r['title'],
            'created_at': r['created_at'], 'updated_at': r['updated_at'],
            'archived': bool(r['archived'])}


def list_conversations(username: str) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('''SELECT c.*, (SELECT COUNT(*) FROM conversation_messages m
                           WHERE m.conversation_id=c.id) AS message_count
                           FROM conversations c WHERE username=? AND archived=0
                           ORDER BY updated_at DESC, id DESC LIMIT 100''', (username,)).fetchall()
    out = []
    for r in rows:
        d = _row_conv(r)
        d['message_count'] = r['message_count']
        out.append(d)
    return out


def create(username: str, title: str = '') -> dict:
    with store.conn() as c:
        cur = c.execute('INSERT INTO conversations(username,title,created_at,updated_at) VALUES(?,?,?,?)',
                        (username, (title or '新会话')[:60], store.now_iso(), store.now_iso()))
        cid = cur.lastrowid
        c.commit()
        r = c.execute('SELECT * FROM conversations WHERE id=?', (cid,)).fetchone()
    return _row_conv(r)


def get(conv_id: int, user: dict) -> dict:
    with store.conn() as c:
        r = c.execute('SELECT * FROM conversations WHERE id=?', (conv_id,)).fetchone()
    if not r:
        raise NotFoundError('会话不存在')
    if r['username'] != user.get('username') and user.get('role') != 'admin':
        raise PermissionDeniedError('无权访问该会话')
    return _row_conv(r)


def rename(conv_id: int, title: str, user: dict) -> dict:
    get(conv_id, user)
    title = (title or '').strip()[:60]
    if not title:
        raise ValidationError('标题不能为空')
    with store.conn() as c:
        c.execute('UPDATE conversations SET title=?, updated_at=? WHERE id=?',
                  (title, store.now_iso(), conv_id))
        c.commit()
    return get(conv_id, user)


def delete(conv_id: int, user: dict) -> dict:
    get(conv_id, user)
    with store.conn() as c:
        c.execute('DELETE FROM conversation_messages WHERE conversation_id=?', (conv_id,))
        c.execute('DELETE FROM conversations WHERE id=?', (conv_id,))
        c.commit()
    return {'success': True, 'message': '会话已删除'}


def add_message(conv_id: int, role: str, content: str, history_id: int | None = None,
                sql: str = '', meta: dict | None = None) -> int:
    import json
    with store.conn() as c:
        cur = c.execute('''INSERT INTO conversation_messages(conversation_id,role,content,history_id,sql,meta,created_at)
                           VALUES(?,?,?,?,?,?,?)''',
                        (conv_id, role, content or '', history_id, sql or '',
                         json.dumps(meta or {}, ensure_ascii=False), store.now_iso()))
        c.execute('UPDATE conversations SET updated_at=? WHERE id=?', (store.now_iso(), conv_id))
        c.commit()
        return int(cur.lastrowid)


def messages(conv_id: int, user: dict) -> list[dict]:
    get(conv_id, user)
    import json
    with store.conn() as c:
        rows = c.execute('''SELECT id,role,content,history_id,sql,meta,created_at
                            FROM conversation_messages WHERE conversation_id=? ORDER BY id''',
                         (conv_id,)).fetchall()
    out = []
    for r in rows:
        try:
            meta = json.loads(r['meta'] or '{}')
        except (TypeError, ValueError):
            meta = {}
        out.append({'id': r['id'], 'role': r['role'], 'content': r['content'],
                    'history_id': r['history_id'], 'sql': r['sql'], 'meta': meta,
                    'created_at': r['created_at']})
    return out


def recent_context(conv_id: int | None, limit: int = CONTEXT_TURNS) -> list[dict]:
    """取最近 N 轮问答（user 问题 + assistant SQL），供提示词与指代改写使用。"""
    if not conv_id:
        return []
    with store.conn() as c:
        rows = c.execute('''SELECT role,content,sql,created_at FROM conversation_messages
                            WHERE conversation_id=? ORDER BY id DESC LIMIT ?''',
                         (conv_id, limit * 2)).fetchall()
    return [dict(r) for r in reversed(rows)]


def has_business_info(question: str) -> bool:
    q = (question or '').lower()
    return any(w.lower() in q for w in BUSINESS_WORDS)


def rewrite_question(question: str, conv_id: int | None, user: dict | None = None) -> dict:
    """多轮指代改写：把「那按地区拆开呢」补全成带上下文的自包含问题。

    返回值：{question, rewritten, context_used, previous_question, mode}
    """
    q = (question or '').strip()
    ctx = recent_context(conv_id) if conv_id else []
    prev_q, prev_sql = '', ''
    for m in reversed(ctx):
        if m['role'] == 'user' and m['content']:
            prev_q = m['content']
            break
    for m in reversed(ctx):
        if m['role'] == 'assistant' and m.get('sql'):
            prev_sql = m['sql']
            break
    if not prev_q:
        return {'question': q, 'rewritten': False, 'context_used': False,
                'previous_question': '', 'mode': 'none'}

    looks_followup = (
        len(q) <= 18 and (any(q.startswith(h) or h in q[:4] for h in FOLLOWUP_HINTS)
                          or not has_business_info(q))
    )
    if not looks_followup:
        return {'question': q, 'rewritten': False, 'context_used': True,
                'previous_question': prev_q, 'mode': 'followup_standalone'}

    enriched = (f'【多轮追问】上一轮问题：{prev_q}\n上一轮 SQL：{prev_sql[:600]}\n'
                f'本轮追问：{q}\n请沿用上一轮的指标口径、表关联、时间范围与筛选条件，'
                f'仅按本轮追问调整。只输出一条完整的 SELECT SQL。')
    return {'question': enriched, 'rewritten': True, 'context_used': True,
            'previous_question': prev_q, 'mode': 'followup_rewritten'}


def clarify_check(question: str, conv_id: int | None = None) -> dict:
    """歧义澄清：问题缺少指标/维度/时间线索且很短时，返回澄清选项而不硬查。"""
    q = (question or '').strip()
    if not q:
        return {'needed': False}
    # 追问有上下文，不做澄清
    if conv_id and recent_context(conv_id):
        return {'needed': False}
    vague = any(w in q for w in VAGUE_WORDS)
    no_info = not has_business_info(q)
    if no_info and (vague or len(q) <= 8):
        return {
            'needed': True,
            'question': q,
            'message': '这个问题还缺少明确的查询对象。您想了解哪个指标、哪段时间、按什么维度拆分？',
            'options': [
                '2025年各品类的销售额分别是多少？',
                '2025年月度销售额趋势，画折线图',
                '2025年各地区的销售额排名',
                '核销率最高的3个活动是哪几个？',
            ],
        }
    return {'needed': False}
