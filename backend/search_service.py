"""全局搜索：指标口径 / 示例问题 / 查询历史 / 会话 / 页面命令，一次检索。"""
import settings_service
import store

PAGES = [
    ('数据概览', 'dashboard', '数据规模与运行状态'),
    ('智能查询', 'chat', '自然语言问数、图表、洞察、报告'),
    ('我的收藏', 'favorites', '收藏的高频问题'),
    ('查询历史', 'history', '查询留痕与复盘'),
    ('指标口径', 'metrics', '指标、维度、术语、别名与版本'),
    ('数据导入', 'import', '上传表格并质量校验入库'),
    ('我的申请', 'requests', '提交导入申请与进度'),
    ('导入审批', 'approvals', '审核普通用户的导入申请'),
    ('数据源管理', 'datasources', '数据源切换、数据字典、健康探活'),
    ('评测平台', 'eval', '评测集、跑批、Badcase 回流'),
    ('系统监控', 'monitor', '请求量、延迟、Token 成本、慢查询与告警'),
    ('系统设置', 'settings', '模型、密码策略、示例问题、标注配置'),
    ('用户与角色', 'users', '账号生命周期、角色与权限点'),
    ('操作审计', 'audit', '登录、配置、审批、导入等操作留痕'),
    ('我的账号', 'profile', '个人信息、修改密码、在线会话'),
    ('系统说明', 'about', '技术架构与功能边界'),
    ('用户协议与隐私说明', 'agreement', '使用条款与数据说明'),
]


def search(q: str, user: dict, limit: int = 8) -> dict:
    kw = (q or '').strip()
    if not kw:
        return {'pages': [], 'metrics': [], 'examples': [], 'history': [], 'conversations': []}
    like = f'%{kw}%'
    pages = [{'title': t, 'key': k, 'desc': d} for t, k, d in PAGES
             if kw.lower() in t.lower() or kw.lower() in d.lower() or kw.lower() in k.lower()][:limit]
    metrics = []
    try:
        import semantic_store
        for it in semantic_store.list_items(include_unpublished=(user.get('role') == 'admin')):
            hay = ' '.join([it['name'], it['desc'], it['expr'], ' '.join(it.get('aliases') or [])])
            if kw.lower() in hay.lower():
                metrics.append({'id': it['id'], 'kind': it['kind'], 'kind_label': it['kind_label'],
                                'name': it['name'], 'desc': it['desc'][:120]})
    except Exception:
        pass
    examples = []
    try:
        grouped = settings_service.get('examples') or []
        for ex in grouped:
            if kw.lower() in ex['question'].lower() or kw.lower() in ex['category'].lower():
                examples.append(ex)
    except Exception:
        pass
    # 历史：管理员全量、普通用户仅本人
    history = []
    try:
        import sqlite3
        from config import HISTORY_DB
        c = sqlite3.connect(HISTORY_DB)
        c.row_factory = sqlite3.Row
        if user.get('role') == 'admin':
            rows = c.execute('SELECT id,ts,question,sql,success,username FROM history WHERE question LIKE ? OR sql LIKE ? ORDER BY id DESC LIMIT ?',
                             (like, like, limit)).fetchall()
        else:
            rows = c.execute('SELECT id,ts,question,sql,success,username FROM history WHERE username=? AND (question LIKE ? OR sql LIKE ?) ORDER BY id DESC LIMIT ?',
                             (user.get('username'), like, like, limit)).fetchall()
        c.close()
        history = [{'id': r['id'], 'ts': r['ts'], 'question': r['question'], 'sql': r['sql'],
                    'success': bool(r['success']), 'username': r['username']} for r in rows]
    except Exception:
        pass
    conversations = []
    try:
        with store.conn() as c:
            rows = c.execute('SELECT id,title,updated_at FROM conversations WHERE username=? AND (title LIKE ? OR id IN (SELECT conversation_id FROM conversation_messages WHERE content LIKE ?)) ORDER BY updated_at DESC LIMIT ?',
                             (user.get('username'), like, like, limit)).fetchall()
        conversations = [dict(r) for r in rows]
    except Exception:
        pass
    return {'pages': pages, 'metrics': metrics[:limit], 'examples': examples[:limit],
            'history': history, 'conversations': conversations[:limit]}
