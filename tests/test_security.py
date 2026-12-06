"""安全回归：只读守卫、会话过期、限流、接口鉴权。

运行：pytest tests/ -v
说明：需要 httpx（FastAPI TestClient 依赖），已在 requirements.txt 中。
"""
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import api
import auth
from config import HISTORY_DB, OUTPUT_DIR
from rate_limit import SlidingWindowLimiter
from tools import _guard, execute_sql


@pytest.fixture(scope='session')
def client():
    return TestClient(api.app)


# ---------------- 只读守卫 ----------------

class TestSQLGuardPrecision:
    """守卫要拦得住注入，也不能误伤合法只读查询——评委现场会手写 SQL。"""

    @pytest.mark.parametrize('sql', [
        "SELECT replace(store_name, '店', '') AS s FROM stores LIMIT 3",
        "SELECT * FROM orders WHERE order_no LIKE '%;%' LIMIT 3",
        "SELECT 1 AS ok WHERE 'update' != ''",
        "SELECT COUNT(*) FROM orders WHERE status = '已完成';",
    ])
    def test_allows_legit_readonly(self, sql):
        r = execute_sql(sql)
        assert r['success'] is True, r['message']

    @pytest.mark.parametrize('sql', [
        'SELECT 1; DROP TABLE orders',
        'SELECT 1; --',
        "SELECT 1; DELETE FROM orders",
        'REPLACE INTO orders(id) VALUES (1)',
        'SELECT 1 FROM orders WHERE 1=1 UNION SELECT 1; UPDATE orders SET actual_amount=0',
    ])
    def test_still_rejects_injection(self, sql):
        with pytest.raises(ValueError):
            _guard(sql)

    def test_literal_semicolon_is_not_multi_statement(self):
        # 分号在字符串里，不是第二条语句
        assert _guard("SELECT * FROM stores WHERE store_name = 'A;B'") == \
            "SELECT * FROM stores WHERE store_name = 'A;B'"

    def test_comment_removal_does_not_hide_write(self):
        with pytest.raises(ValueError):
            _guard('SELECT 1 /* x */ ; DROP TABLE orders')


# ---------------- 限流器 ----------------

class TestSlidingWindowLimiter:
    def test_blocks_after_limit(self):
        lim = SlidingWindowLimiter(limit=2, window_seconds=60)
        assert lim.hit('k')[0] is True
        assert lim.hit('k')[0] is True
        allowed, wait = lim.hit('k')
        assert allowed is False and wait >= 1

    def test_check_does_not_consume(self):
        lim = SlidingWindowLimiter(limit=1, window_seconds=60)
        assert lim.check('k') == (True, 0)
        assert lim.check('k') == (True, 0)
        assert lim.hit('k')[0] is True
        assert lim.check('k')[0] is False

    def test_reset_clears_key(self):
        lim = SlidingWindowLimiter(limit=1, window_seconds=60)
        lim.hit('k')
        lim.reset('k')
        assert lim.check('k')[0] is True

    def test_keys_are_isolated(self):
        lim = SlidingWindowLimiter(limit=1, window_seconds=60)
        assert lim.hit('a')[0] is True
        assert lim.hit('b')[0] is True


# ---------------- 会话过期 ----------------

class TestSessionExpiry:
    def test_login_returns_expiry(self):
        r = auth.login('admin', 'admin123')
        assert r['success'] and r['expires_at']
        assert auth.verify(r['token'])['username'] == 'admin'
        auth.logout(r['token'])
        assert auth.verify(r['token']) is None

    def test_expired_token_is_rejected_and_purged(self):
        r = auth.login('admin', 'admin123')
        token = r['token']
        c = sqlite3.connect(HISTORY_DB)
        c.execute('UPDATE sessions SET expires_at = 1 WHERE token = ?', (token,))
        c.commit()
        c.close()

        assert auth.verify(token) is None
        c = sqlite3.connect(HISTORY_DB)
        left = c.execute('SELECT COUNT(*) FROM sessions WHERE token = ?', (token,)).fetchone()[0]
        c.close()
        assert left == 0, '过期令牌应被清理'


# ---------------- 接口鉴权与限流 ----------------

class TestApiAuth:
    def test_health_is_public(self, client):
        assert client.get('/api/health').status_code == 200

    @pytest.mark.parametrize('method,path,payload', [
        ('post', '/api/query', {'question': '一共有多少订单？'}),
        ('post', '/api/preview', {'question': '一共有多少订单？'}),
        ('post', '/api/execute', {'question': 'x', 'sql': 'SELECT 1'}),
        ('get', '/api/history', None),
        ('get', '/api/stats', None),
        ('get', '/api/file', None),
        ('get', '/api/users', None),
        ('get', '/api/cache', None),
    ])
    def test_requires_login(self, client, method, path, payload):
        fn = getattr(client, method)
        r = fn(path, json=payload) if payload else fn(path, params={'path': 'x'})
        assert r.status_code == 401, r.text

    def test_bad_token_is_401(self, client):
        r = client.get('/api/me', headers={'Authorization': 'Bearer forged-token'})
        assert r.status_code == 401

    def test_normal_user_cannot_touch_admin_api(self, client):
        token = auth.login('user', 'user123')['token']
        try:
            r = client.get('/api/users', headers={'Authorization': f'Bearer {token}'})
            assert r.status_code == 403
        finally:
            auth.logout(token)

    def test_import_preview_requires_login(self, client):
        files = {'file': ('a.csv', b'id,name\n1,x\n', 'text/csv')}
        assert client.post('/api/import/preview', files=files).status_code == 401

        token = auth.login('user', 'user123')['token']
        try:
            r = client.post('/api/import/preview', files=files,
                            headers={'Authorization': f'Bearer {token}'})
            assert r.status_code == 200
            assert r.json()['data']['success'] is True
        finally:
            auth.logout(token)

    def test_file_download_stays_inside_output(self, client):
        token = auth.login('admin', 'admin123')['token']
        h = {'Authorization': f'Bearer {token}'}
        try:
            r = client.get('/api/file', params={'path': str(BACKEND / 'config.py')}, headers=h)
            assert r.status_code == 404, 'output 目录之外的文件必须拒绝'

            sample = next((p for p in OUTPUT_DIR.rglob('*') if p.is_file()), None)
            if sample:
                r = client.get('/api/file', params={'path': str(sample)}, headers=h)
                assert r.status_code == 200
        finally:
            auth.logout(token)


    def test_upload_size_limit(self, client):
        token = auth.login('user', 'user123')['token']
        try:
            big = b'a' * (10 * 1024 * 1024 + 1)
            r = client.post('/api/import/preview',
                            files={'file': ('big.csv', big, 'text/csv')},
                            headers={'Authorization': f'Bearer {token}'})
            assert r.status_code == 400
            assert '10 MB' in r.json()['message']
        finally:
            auth.logout(token)

    def test_login_lockout_after_failures(self, client):
        api._login_fails.clear()
        api._login_probe.clear()
        username = 'lockout-probe'
        for _ in range(api.settings.login_max_failures):
            r = client.post('/api/login', json={'username': username, 'password': 'bad'})
            assert r.status_code == 200 and r.json()['data']['success'] is False

        r = client.post('/api/login', json={'username': username, 'password': 'bad'})
        assert r.status_code == 429
        assert int(r.headers['Retry-After']) >= 1

        # 正常账号不受影响（键按 IP+账号隔离）
        ok = client.post('/api/login', json={'username': 'admin', 'password': 'admin123'})
        assert ok.status_code == 200 and ok.json()['data']['success'] is True
        auth.logout(ok.json()['data']['token'])
        api._login_fails.clear()
        api._login_probe.clear()


# ---------------- 审计留痕 ----------------

class TestExecuteAudit:
    """「先确认 SQL」走 /api/preview → /api/execute，执行这一步必须留痕。"""

    def test_confirm_mode_execute_is_logged(self, client):
        token = auth.login('admin', 'admin123')['token']
        headers = {'Authorization': f'Bearer {token}'}
        question = f'留痕测试-{time.time_ns()}'
        try:
            r = client.post('/api/execute',
                            json={'question': question,
                                  'sql': 'SELECT COUNT(*) AS n FROM orders'},
                            headers=headers)
            assert r.status_code == 200
            assert r.json()['data']['success'] is True

            c = sqlite3.connect(HISTORY_DB)
            row = c.execute('SELECT username, rows, success FROM history WHERE question=?',
                            (question,)).fetchone()
            c.execute('DELETE FROM history WHERE question=?', (question,))
            c.commit()
            c.close()
        finally:
            auth.logout(token)

        assert row is not None, '确认模式执行后 history 里应有记录'
        assert row[0] == 'admin' and row[2] == 1

    def test_execute_requires_login(self, client):
        r = client.post('/api/execute', json={'sql': 'SELECT 1'})
        assert r.status_code == 401
