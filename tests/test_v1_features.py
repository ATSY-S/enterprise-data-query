"""v1.0 平台化能力回归：RBAC、语义层治理、审计、会话澄清、分享、评测、监控、设置、API Key。

只覆盖不调用大模型的路径（评测/查询只测确定性接口），保证离线可重复运行。
"""
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import api  # noqa: E402
import eval_service  # noqa: E402
import import_service  # noqa: E402
import report_service  # noqa: E402
import share_service  # noqa: E402


@pytest.fixture(scope='module')
def client():
    return TestClient(api.app)


@pytest.fixture(scope='module')
def admin(client):
    r = client.post('/api/login', json={'username': 'admin', 'password': 'admin123'})
    body = r.json()['data']
    assert body.get('token'), body
    return {'Authorization': 'Bearer ' + body['token']}


def _data(resp):
    assert resp.status_code == 200, resp.text[:300]
    j = resp.json()
    assert j.get('code', 0) == 0, j
    return j['data']


# ---------------- 认证与 RBAC ----------------

def test_login_returns_permissions(client):
    r = client.post('/api/login', json={'username': 'admin', 'password': 'admin123'})
    d = r.json()['data']
    assert d['success'] is True
    assert isinstance(d['permissions'], list) and len(d['permissions']) >= 20
    assert 'must_change_password' in d


def test_unauthenticated_is_rejected(client):
    for path in ('/api/semantics', '/api/audit', '/api/settings', '/api/eval/datasets'):
        assert client.get(path).status_code == 401


def test_permissions_and_roles(client, admin):
    perms = _data(client.get('/api/permissions', headers=admin))
    assert len(perms) >= 20 and any(p['value'] == 'metrics:manage' for p in perms)
    roles = _data(client.get('/api/roles', headers=admin))
    assert any(r['name'] == 'admin' for r in roles)

    name = 'tmp_role_' + uuid.uuid4().hex[:6]
    saved = _data(client.post(f'/api/roles/{name}', headers=admin, json={
        'label': '临时角色', 'permissions': ['query:ask', 'metrics:view'],
        'row_scope': {'region': '华东'}, 'mask_columns': ['phone'], 'allowed_tables': ['orders'],
    }))
    assert saved['permissions'] == ['query:ask', 'metrics:view']
    assert saved['row_scope'].get('region') == '华东'
    assert any(r['name'] == name for r in _data(client.get('/api/roles', headers=admin)))
    _data(client.delete(f'/api/roles/{name}', headers=admin))


def test_bad_role_permission_rejected(client, admin):
    name = 'tmp_bad_' + uuid.uuid4().hex[:6]
    r = client.post(f'/api/roles/{name}', headers=admin,
                    json={'label': '坏角色', 'permissions': ['not:exist']})
    assert r.status_code == 400


def test_user_list_has_status_fields(client, admin):
    users = _data(client.get('/api/users', headers=admin))
    admin_row = next(u for u in users if u['username'] == 'admin')
    assert admin_row['role'] == 'admin'
    assert 'status' in admin_row and 'must_change_password' in admin_row


# ---------------- 语义层治理 ----------------

def test_semantic_lifecycle(client, admin):
    name = '自测指标_' + uuid.uuid4().hex[:6]
    item = _data(client.post('/api/semantics', headers=admin, json={
        'kind': 'metric', 'name': name, 'expr': 'COUNT(*)', 'desc': '临时',
        'aliases': '自测别名,临时口径', 'status': 'draft',
    }))
    sid = item['id']
    assert item['status'] == 'draft' and item['version'] == 1
    try:
        # 草稿不进入默认语义层（published-only）
        pub = _data(client.get('/api/semantics', headers=admin))
        assert all(m['name'] != name for m in pub['metrics'])
        all_items = _data(client.get('/api/semantics', params={'all': 1}, headers=admin))
        assert any(m['name'] == name for m in all_items['metrics'])

        up = _data(client.put(f'/api/semantics/{sid}', headers=admin, json={'status': 'published', 'desc': '改过'}))
        assert up['status'] == 'published' and up['version'] == 2 and up['desc'] == '改过'

        vers = _data(client.get(f'/api/semantics/{sid}/versions', headers=admin))
        assert len(vers) >= 2 and vers[0]['version'] == 2
        rb = _data(client.post(f'/api/semantics/{sid}/rollback', headers=admin, json={'version': 1}))
        assert rb['desc'] == '临时' and rb['version'] >= 3

        trace = _data(client.get('/api/semantics/trace', params={'question': '各地区的销售额'}, headers=admin))
        assert isinstance(trace['metrics'], list) and 'tables' in trace
    finally:
        client.delete(f'/api/semantics/{sid}', headers=admin)
    after = _data(client.get('/api/semantics', params={'all': 1}, headers=admin))
    assert all(m['name'] != name for m in after['metrics'])


def test_semantic_requires_manage_perm(client):
    r = client.post('/api/semantics', json={'kind': 'metric', 'name': 'x', 'expr': '1'})
    assert r.status_code == 401


# ---------------- 会话、澄清、收藏、分享 ----------------

def test_clarify_returns_options(client, admin):
    d = _data(client.post('/api/query', headers=admin, json={'question': '看看数据', 'clarify': True}))
    assert d['success'] is False and d.get('clarify', {}).get('needed') is True
    assert len(d['clarify']['options']) >= 2


def test_conversation_crud(client, admin):
    conv = _data(client.post('/api/conversations', headers=admin, json={'title': '自测会话'}))
    cid = conv['id']
    try:
        listed = _data(client.get('/api/conversations', headers=admin))
        assert any(c['id'] == cid for c in listed)
        detail = _data(client.get(f'/api/conversations/{cid}', headers=admin))
        assert detail['conversation']['id'] == cid
        renamed = _data(client.put(f'/api/conversations/{cid}', headers=admin, json={'title': '改名'}))
        assert renamed['title'] == '改名'
    finally:
        _data(client.delete(f'/api/conversations/{cid}', headers=admin))


def test_favorite_crud(client, admin):
    q = '自测收藏问题_' + uuid.uuid4().hex[:6]
    added = _data(client.post('/api/favorites', headers=admin, json={'question': q, 'note': '备注'}))
    fid = added['favorite']['id']
    try:
        favs = _data(client.get('/api/favorites', headers=admin))
        assert any(f['question'] == q for f in favs)
    finally:
        _data(client.delete(f'/api/favorites/{fid}', headers=admin))


def test_share_snapshot_and_revoke(client, admin):
    payload = {'question': '自测分享问题', 'sql': 'SELECT 1', 'columns': ['a'], 'data': [{'a': 1}],
               'row_count': 1, 'chart': {}, 'insights': []}
    res = _data(client.post('/api/share', headers=admin, json={'payload': payload, 'history_id': None}))
    token = res['token']
    pub = _data(client.get(f'/api/share/{token}'))
    assert pub['success'] and pub['data']['question'] == '自测分享问题'
    mine = _data(client.get('/api/shares', headers=admin))
    assert any(s['token'] == token and s['active'] for s in mine)
    _data(client.delete(f'/api/shares/{token}', headers=admin))
    gone = client.get(f'/api/share/{token}')
    assert gone.status_code == 404


# ---------------- 审计、监控、设置、API Key ----------------

def test_audit_lists_and_exports(client, admin):
    d = _data(client.get('/api/audit', params={'page': 1, 'page_size': 5}, headers=admin))
    assert d['total'] >= 1 and len(d['items']) <= 5
    assert any(i['action'] == 'auth.login' for i in d['items']) or d['total'] > 5
    r = client.get('/api/audit/export', headers=admin)
    assert r.status_code == 200 and '时间' in r.content.decode('utf-8-sig')


def test_monitor_overview_and_alerts(client, admin):
    ov = _data(client.get('/api/monitor/overview', params={'days': 7}, headers=admin))
    for key in ('requests', 'trend', 'top_questions', 'per_user', 'cache', 'llm_usage', 'steps', 'slow_queries', 'alerts'):
        assert key in ov
    assert 'success_rate' in ov['requests']
    alerts = _data(client.get('/api/monitor/alerts', headers=admin))
    assert isinstance(alerts, list)


def test_settings_read_and_unknown_key_rejected(client, admin):
    s = _data(client.get('/api/settings', headers=admin))
    assert 'llm' in s and 'password_policy' in s and 'alert' in s and 'security' in s
    r = client.put('/api/settings', headers=admin, json={'not_a_key': 1})
    assert r.status_code == 400


def test_api_key_lifecycle_and_reject_bad_key(client, admin):
    created = _data(client.post('/api/apikeys', headers=admin, json={'name': '自测Key', 'rate_limit': 5}))
    key_id, raw = created['id'], created['key']
    try:
        assert raw.startswith('dq_')
        listed = _data(client.get('/api/apikeys', headers=admin))
        assert any(k['id'] == key_id and k['prefix'].endswith('…') for k in listed)
        bad = client.post('/api/v1/query', json={'question': 'x'}, headers={'X-API-Key': 'dq_invalid'})
        assert bad.status_code == 403
    finally:
        _data(client.delete(f'/api/apikeys/{key_id}', headers=admin))


def test_eval_datasets_and_dashboard(client, admin):
    ds = _data(client.get('/api/eval/datasets', headers=admin))
    keys = {d['key'] for d in ds}
    assert {'all', 'manual', 'extended'} <= keys
    total = next(d['count'] for d in ds if d['key'] == 'all')
    assert total >= 120
    board = _data(client.get('/api/eval/dashboard', headers=admin))
    assert 'runs' in board and 'trend' in board


# ---------------- 纯函数级回归 ----------------

def test_eval_match_value_scalar_and_rows():
    assert eval_service._match_value([1, 2, 123.45], 123.4) is True
    assert eval_service._match_value([1, 2], 99) is False
    rows = [{'category': 'A', 'v': 10}, {'category': 'B', 'v': 20}]
    assert eval_service._match_value(rows, [['A', 10], ['B', 20]]) is True
    assert eval_service._match_value(rows, [['A', 99]]) is False


def test_import_quality_detects_bad_rows():
    import pandas as pd
    good = pd.DataFrame([{'store_name': '自检测试店A', 'region': '华东', 'city': '上海', 'store_level': '标准'}])
    q = import_service.validate_quality(good, 'stores')
    assert q['success'] and q['valid'] == 1 and q['invalid'] == 0
    bad = pd.DataFrame([
        {'store_name': '', 'region': '华东', 'city': '上海', 'store_level': '标准'},
        {'store_name': '自检测试店B', 'region': None, 'city': '上海', 'store_level': '标准'},
    ])
    q2 = import_service.validate_quality(bad, 'stores')
    assert q2['success'] and q2['invalid'] >= 1 and q2['report']['errors']
    assert q2['report']['ok'] is False


def test_report_docx_and_pdf(tmp_path):
    data = [{'category': 'A', 'sales': 100.0}, {'category': 'B', 'sales': 200.0}]
    for fmt in ('docx', 'pdf'):
        res = report_service.generate_report('自测报告', 'SELECT 1', ['category', 'sales'], data,
                                             fmt=fmt, owner='pytest')
        assert res['success'], res
        p = Path(res['path'])
        assert p.exists() and p.stat().st_size > 500
        p.unlink(missing_ok=True)


def test_share_service_rejects_empty_payload():
    with pytest.raises(Exception):
        share_service.create_share({'username': 'x'}, {})


# ---------------- 配置项实际生效回归 ----------------

def test_agreement_version_setting_and_login_audit(client, admin):
    assert _data(client.get('/api/agreement'))['version']
    old = _data(client.get('/api/settings', headers=admin))['agreement_version']
    _data(client.put('/api/settings', headers=admin, json={'agreement_version': 'vtest'}))
    try:
        assert _data(client.get('/api/agreement'))['version'] == 'vtest'
        client.post('/api/login', json={'username': 'admin', 'password': 'admin123'})
        logs = _data(client.get('/api/audit?page=1&page_size=8&action=auth.login', headers=admin))['items']
        assert any('vtest' in (x.get('detail') or '') for x in logs)
        assert client.put('/api/settings', headers=admin, json={'agreement_version': ''}).status_code == 400
    finally:
        client.put('/api/settings', headers=admin, json={'agreement_version': old})


def test_create_user_and_force_change_setting(client, admin):
    uname = '_pytest_' + uuid.uuid4().hex[:6]
    pol = _data(client.get('/api/settings', headers=admin))['password_policy']
    off = dict(pol)
    off['force_change_default'] = False
    try:
        _data(client.put('/api/settings', headers=admin, json={'password_policy': off}))
        res = _data(client.post('/api/users', headers=admin,
                                json={'username': uname, 'display_name': '回归', 'role': 'user'}))
        assert res['user']['username'] == uname
        assert res['user']['must_change_password'] is False
        assert res.get('temp_password')
        _data(client.post(f'/api/users/{uname}/reset-password', headers=admin, json={}))
        users = _data(client.get('/api/users', headers=admin))
        assert next(u for u in users if u['username'] == uname)['must_change_password'] is False
    finally:
        client.delete(f'/api/users/{uname}', headers=admin)
        client.put('/api/settings', headers=admin, json={'password_policy': pol})


def test_prune_schema_setting_is_wired(admin):
    import sql_service
    from llm_client import build_messages
    q = '2025年各地区的销售额排名'
    full = build_messages(q, prune_schema=False)[0]['content']
    pruned = build_messages(q, prune_schema=True)[0]['content']
    assert len(pruned) < len(full)
    assert sql_service.want_prune() is True
    assert sql_service.want_prune(False) is False


def test_conversation_rename(client, admin):
    conv = _data(client.post('/api/conversations', headers=admin, json={'title': '原始标题'}))
    cid = conv['id']
    try:
        r = _data(client.put(f'/api/conversations/{cid}', headers=admin, json={'title': '  改后的标题  '}))
        assert r['title'] == '改后的标题'
        detail = _data(client.get(f'/api/conversations/{cid}', headers=admin))
        assert detail['conversation']['title'] == '改后的标题'
        assert client.put(f'/api/conversations/{cid}', headers=admin, json={'title': '   '}).status_code == 400
    finally:
        client.delete(f'/api/conversations/{cid}', headers=admin)


def test_query_request_accepts_refresh_flag(client, admin):
    from schemas import QueryRequest
    assert QueryRequest(question='看看数据', refresh=True).refresh is True
    assert QueryRequest(question='看看数据').refresh is False
    # 通过澄清分支验证接口接受 refresh 字段且不触发模型调用
    r = client.post('/api/query', headers=admin, json={'question': '看看数据', 'clarify': True, 'refresh': True})
    assert r.status_code == 200
    assert _data(r).get('clarify')


def test_slow_query_alert_generated():
    import monitor_service
    import store
    with store.conn() as c:
        c.execute("DELETE FROM alerts WHERE title='慢查询告警'")
        c.commit()
    try:
        created = monitor_service.evaluate_alerts({
            'days': 7, 'requests': {'total': 0, 'fail_rate': 0},
            'llm_usage': {'calls': 0, 'fail_calls': 0},
            'slow_queries': [{'ts': store.now_iso(), 'elapsed': 5.2, 'username': 'admin',
                              'sql': 'SELECT * FROM orders WHERE 1=1'}],
        })
        assert 'slow_query' in created
        alerts = [a for a in monitor_service.list_alerts(include_resolved=True) if a['title'] == '慢查询告警']
        assert alerts and alerts[0]['level'] == 'warning'
    finally:
        with store.conn() as c:
            c.execute("DELETE FROM alerts WHERE title='慢查询告警'")
            c.commit()


def test_auto_backup_policy_due_and_retention(client, admin, tmp_path, monkeypatch):
    import backup_service
    import settings_service
    from datetime import datetime

    old = settings_service.get('backup')
    monkeypatch.setattr(backup_service, 'BACKUP_DIR', tmp_path)
    try:
        # 参数校验
        assert client.put('/api/settings', headers=admin, json={'backup': {'interval_hours': 0}}).status_code == 400
        assert client.put('/api/settings', headers=admin, json={'backup': {'keep_count': 0}}).status_code == 400
        r = client.put('/api/settings', headers=admin,
                       json={'backup': {'enabled': True, 'interval_hours': 2, 'keep_count': 2}})
        assert r.status_code == 200
        assert settings_service.get('backup')['interval_hours'] == 2

        # 手动备份不影响自动备份判定与清理
        backup_service.create_backup('admin', note='手动')
        now = datetime.now()
        assert backup_service.run_auto_backup_if_due(now=now) is not None
        # 未到间隔不重复备份
        assert backup_service.run_auto_backup_if_due(now=datetime.now()) is None
        # 模拟到期，共生成 3 份自动备份：保留 2 份，最旧的被清理
        for i in range(2):
            res = backup_service.run_auto_backup_if_due(now=datetime.now() + __import__('datetime').timedelta(hours=3))
            assert res is not None
        autos = backup_service.auto_backups()
        assert len(autos) == 2
        assert all(a['auto'] for a in autos)
        assert all(a['filename'].startswith('backup_auto_') for a in autos)
        files = sorted(p.name for p in tmp_path.glob('backup_*.zip'))
        assert sum(1 for f in files if f.startswith('backup_auto_')) == 2
        assert any(f for f in files if f.startswith('backup_2'))  # 手动备份仍在

        # 关闭后不再触发
        client.put('/api/settings', headers=admin, json={'backup': {'enabled': False}})
        assert backup_service.run_auto_backup_if_due(now=datetime.now() + __import__('datetime').timedelta(days=5)) is None

        st = _data(client.get('/api/backups/auto', headers=admin))
        assert st['auto_count'] == 2 and st['last_at']
    finally:
        client.put('/api/settings', headers=admin, json={'backup': old})


def test_semantic_coverage_endpoint_and_dictionary_notes(client, admin):
    """语义覆盖率接口 + 字段说明按表限定（coupons.status 不是订单状态）。"""
    cov = _data(client.get('/api/semantics/coverage', headers=admin))
    s = cov['summary']
    assert s['columns_total'] == 51 and s['columns_gap'] == 0 and cov['gaps'] == []
    assert s['metrics'] >= 12 and s['columns_referenced'] >= 20
    assert len(cov['tables']) == 8
    assert client.get('/api/semantics/coverage').status_code == 401
    # 普通用户有 metrics:view，可以查看覆盖率
    login = _data(client.post('/api/login', json={'username': 'user', 'password': 'user123'}))
    user_hdr = {'Authorization': 'Bearer ' + login['token']}
    assert client.get('/api/semantics/coverage', headers=user_hdr).status_code == 200

    dic = _data(client.get('/api/dictionary', headers=admin))
    notes = {(t['table'], c['name']): c['note'] for t in dic['tables'] for c in t['columns']}
    assert '已核销' in notes[('coupons', 'status')] and '已完成/已取消/已退款' not in notes[('coupons', 'status')]
    assert '订单状态' in notes[('orders', 'status')]
    assert notes[('stores', 'city')] != notes[('customers', 'city')]
    assert '员工表' in [t['label'] for t in dic['tables']]
    # 导入模板表头说明同样用表限定语义
    r = client.get('/api/import/template', params={'table': 'coupons'}, headers=admin)
    assert r.status_code == 200 and 'status' in r.text
    tips = import_service.template_csv('coupons')['tips']
    assert 'status=券状态' in tips and 'verify_date=核销日期' in tips


def test_alias_trace_through_api(client, admin):
    trace = _data(client.get('/api/semantics/trace', params={'question': '营收最高的地区'}, headers=admin))
    m = next((x for x in trace['metrics'] if x['name'] == '销售额'), None)
    assert m and m['matched_by'] == 'alias'
    assert trace['tables'], '应能裁剪出相关表'


def test_eval_datasets_are_unambiguous():
    """每个评测集内问题必须唯一（同一句话对应两个答案无法判定对错），全集题数随数据动态计算。"""
    for key in ('random', 'seed7', 'extended', 'manual', 'questions'):
        items = eval_service.load_dataset(key)
        qs = [x['question'] for x in items]
        assert qs and len(qs) == len(set(qs)), f'{key} 存在重复问题'
    all_items = eval_service.load_dataset('all')
    assert len(all_items) == 147
    assert '147' in eval_service.dataset_label('all')
    # 同名活动按渠道多场投放：核销率题必须带渠道限定
    manual = eval_service.load_dataset('manual')
    act_qs = [x['question'] for x in manual if '大促' in x['question']]
    assert act_qs and all('渠道' in q for q in act_qs)
