"""反馈闭环回归：留痕返回主键、评价落库、权限隔离、汇总口径。

运行：pytest tests/test_feedback.py -v
说明：用临时 history 库，不污染 data/query_history.db。
"""
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import feedback_service
import tools

ADMIN = {'username': 'admin', 'role': 'admin'}
USER = {'username': 'user', 'role': 'user'}
OTHER = {'username': 'guest', 'role': 'user'}


@pytest.fixture()
def temp_history(tmp_path, monkeypatch):
    """把 history 库指向临时文件（两个模块各存了一份常量，都要打）。"""
    db = str(tmp_path / 'history.db')
    monkeypatch.setattr(tools, 'HISTORY_DB', db)
    monkeypatch.setattr(feedback_service, 'HISTORY_DB', db)
    return db


def _seed(question='各品类销售额', sql='SELECT 1', username='user', success=True) -> int:
    return tools.save_history(question, sql, success, 4, 0.12, username=username)


@pytest.fixture(scope='module')
def client():
    from fastapi.testclient import TestClient
    import api
    return TestClient(api.app)


class TestHistorySchema:
    def test_save_history_returns_id(self, temp_history):
        hid = _seed()
        assert isinstance(hid, int) and hid >= 1

    def test_old_table_gets_feedback_columns(self, temp_history):
        """老库没有 feedback 列时，读取不能报错，且自动补列。"""
        conn = sqlite3.connect(temp_history)
        conn.execute('CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, '
                     'question TEXT, sql TEXT, success INTEGER, rows INTEGER, elapsed REAL)')
        conn.execute("INSERT INTO history(ts,question,sql,success,rows,elapsed) "
                     "VALUES('2026-01-01T00:00:00','老数据','SELECT 1',1,1,0.1)")
        conn.commit()
        conn.close()

        hid = _seed()                       # 会触发 _ensure_history_table 的补列
        rows = tools.list_history(10, username='admin', role='admin')['data']
        assert any(r['id'] == hid for r in rows)
        old = [r for r in rows if r['question'] == '老数据'][0]
        assert old['feedback'] is None and old['username'] == 'anonymous'


class TestRate:
    def test_rate_useful_and_note(self, temp_history):
        hid = _seed()
        r = feedback_service.rate(hid, False, '  口径不对，应按实际金额  ', USER)
        assert r['feedback'] is False
        assert r['feedback_note'] == '口径不对，应按实际金额'
        assert r['changed'] is False        # 首次评价不算「改」

    def test_rate_twice_counts_as_change(self, temp_history):
        hid = _seed()
        feedback_service.rate(hid, False, '错了', USER)
        r = feedback_service.rate(hid, True, '', USER)
        assert r['changed'] is True and r['feedback'] is True

    def test_note_is_trimmed(self, temp_history):
        hid = _seed()
        r = feedback_service.rate(hid, False, 'x' * 500, USER)
        assert len(r['feedback_note']) == 200

    def test_cannot_rate_others(self, temp_history):
        hid = _seed(username='user')
        from exceptions import PermissionDeniedError
        with pytest.raises(PermissionDeniedError):
            feedback_service.rate(hid, True, '', OTHER)

    def test_admin_can_rate_any(self, temp_history):
        hid = _seed(username='user')
        assert feedback_service.rate(hid, True, '', ADMIN)['feedback'] is True

    def test_missing_record(self, temp_history):
        from exceptions import NotFoundError
        with pytest.raises(NotFoundError):
            feedback_service.rate(999, True, '', USER)


class TestStats:
    def test_empty_is_null_rate_not_zero(self, temp_history):
        """没人评价时有用率是 None（前端显示「—」），不能报 0%。"""
        _seed()
        s = feedback_service.stats(USER)
        assert s['rated'] == 0 and s['useful_rate'] is None

    def test_counts_and_rate(self, temp_history):
        for _ in range(3):
            _seed()
        ids = [r['id'] for r in tools.list_history(10, username='user', role='user')['data']]
        feedback_service.rate(ids[0], True, '', USER)
        feedback_service.rate(ids[1], True, '', USER)
        feedback_service.rate(ids[2], False, '少了一个筛选条件', USER)
        s = feedback_service.stats(USER)
        assert (s['total_queries'], s['rated'], s['useful'], s['useless']) == (3, 3, 2, 1)
        assert s['useful_rate'] == pytest.approx(0.6667, abs=1e-4)
        assert s['coverage'] == 1.0
        assert s['negative_samples'][0]['note'] == '少了一个筛选条件'
        assert s['negative_samples'][0]['sql'] == 'SELECT 1'

    def test_scope_is_isolated(self, temp_history):
        mine = _seed(username='user')
        theirs = _seed(username='guest')
        feedback_service.rate(mine, True, '', USER)
        feedback_service.rate(theirs, False, '错', {'username': 'guest', 'role': 'user'})

        me = feedback_service.stats(USER)
        assert me['scope'] == 'mine' and me['useful'] == 1 and me['useless'] == 0
        glob = feedback_service.stats(ADMIN)
        assert glob['scope'] == 'all' and glob['rated'] == 2


class TestApi:
    """接口层：鉴权与参数校验（不写库，避免污染真实 history）。"""

    def test_feedback_requires_login(self, client):
        assert client.post('/api/feedback', json={'history_id': 1, 'useful': True}).status_code == 401

    def test_stats_requires_login(self, client):
        assert client.get('/api/feedback/stats').status_code == 401

    def test_history_id_must_be_positive(self, client):
        import auth
        token = auth.login('admin', 'admin123')['token']
        r = client.post('/api/feedback', json={'history_id': 0, 'useful': True},
                        headers={'Authorization': f'Bearer {token}'})
        assert r.status_code == 400
        assert r.json()['message'] == '参数校验失败'
