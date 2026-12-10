"""查询历史分页 / 筛选 / 失败原因 / CSV 导出回归。

运行：pytest tests/test_history_query.py -v
说明：临时 history 库，不污染 data/query_history.db。
"""
import csv
import io
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import feedback_service
import tools


@pytest.fixture()
def temp_history(tmp_path, monkeypatch):
    db = str(tmp_path / 'history.db')
    monkeypatch.setattr(tools, 'HISTORY_DB', db)
    monkeypatch.setattr(feedback_service, 'HISTORY_DB', db)
    return db


def _seed(**kw):
    args = {'question': '各品类销售额', 'sql': 'SELECT 1', 'success': True,
            'rows': 4, 'elapsed': 0.12, 'username': 'user'}
    args.update(kw)
    return tools.save_history(args['question'], args['sql'], args['success'],
                              args['rows'], args['elapsed'],
                              username=args['username'], error=args.get('error'))


class TestFailureReason:
    def test_failed_row_keeps_error(self, temp_history):
        hid = _seed(success=False, sql='', error="no such column: foo")
        row = tools.list_history(10, username='admin', role='admin')['data'][0]
        assert row['id'] == hid
        assert row['success'] is False
        assert row['error'] == "no such column: foo"

    def test_success_row_has_no_error(self, temp_history):
        _seed(error='不该写入的失败原因')
        assert tools.list_history(10)['data'][0]['error'] is None

    def test_error_is_truncated(self, temp_history):
        _seed(success=False, error='x' * 900)
        assert len(tools.list_history(10)['data'][0]['error']) == 500


class TestFilterAndPage:
    def test_total_and_stats(self, temp_history):
        _seed()
        _seed(success=False, error='boom')
        _seed(question='核销率最高的活动')
        res = tools.list_history(10)
        assert res['total'] == 3
        assert res['stats'] == {'total': 3, 'success': 2, 'fail': 1,
                                'useful': 0, 'useless': 0, 'rated': 0}

    def test_offset_returns_second_page(self, temp_history):
        for i in range(5):
            _seed(question=f'问题{i}')
        p1 = tools.list_history(2, offset=0)
        p2 = tools.list_history(2, offset=2)
        ids1 = [r['id'] for r in p1['data']]
        ids2 = [r['id'] for r in p2['data']]
        assert len(ids1) == 2 and len(ids2) == 2
        assert not set(ids1) & set(ids2)
        assert p2['page'] == 2 and p2['total'] == 5

    def test_status_filter(self, temp_history):
        _seed()
        _seed(success=False, error='boom')
        assert tools.list_history(10, status='fail')['total'] == 1
        assert tools.list_history(10, status='success')['total'] == 1
        # 非法值忽略，不报错也不筛掉数据
        assert tools.list_history(10, status='whatever')['total'] == 2

    def test_keyword_hits_question_sql_and_error(self, temp_history):
        _seed(question='各品类的销售额')
        _seed(question='别的', sql='SELECT SUM(amount) FROM orders')
        _seed(question='第三', success=False, sql='', error='timeout on orders')
        assert tools.list_history(10, keyword='品类')['total'] == 1
        assert tools.list_history(10, keyword='SUM(amount)')['total'] == 1
        assert tools.list_history(10, keyword='timeout')['total'] == 1

    def test_feedback_filter(self, temp_history):
        a = _seed()
        b = _seed()
        _seed()
        tools_rate = feedback_service.rate
        tools_rate(a, True, '', {'username': 'user', 'role': 'user'})
        tools_rate(b, False, '口径不对', {'username': 'user', 'role': 'user'})
        assert tools.list_history(10, feedback='useful')['total'] == 1
        assert tools.list_history(10, feedback='useless')['total'] == 1
        assert tools.list_history(10, feedback='none')['total'] == 1
        assert tools.list_history(10, feedback='rated')['total'] == 2

    def test_plain_user_sees_only_own_rows(self, temp_history):
        _seed(username='user')
        _seed(username='guest')
        assert tools.list_history(10, username='user', role='user')['total'] == 1
        assert tools.list_history(10, username='admin', role='admin')['total'] == 2

    def test_page_size_is_clamped(self, temp_history):
        _seed()
        assert tools.list_history(9999)['limit'] == 200   # 上限，防止一次拖走全表
        assert tools.list_history(-5)['limit'] == 1        # 下限，负值不该变成全表
        assert tools.list_history(0)['limit'] == 20        # 0 当作没传，走默认值


class TestCsvExport:
    def test_csv_has_bom_and_header(self, temp_history):
        _seed(question='各品类销售额', sql='SELECT 1')
        res = tools.export_history_csv()
        assert res['success'] and res['count'] == 1
        assert res['text'].startswith('\ufeff')
        rows = list(csv.reader(io.StringIO(res['text'][1:])))
        assert rows[0][:4] == ['时间', '用户', '问题', '状态']
        assert rows[1][2] == '各品类销售额'
        assert rows[1][8] == ''            # 成功那条失败原因为空

    def test_csv_respects_filters_and_scope(self, temp_history):
        _seed(username='user')
        _seed(username='guest', success=False, error='boom')
        assert tools.export_history_csv(username='user', role='user')['count'] == 1
        fail = tools.export_history_csv(username='admin', role='admin', status='fail')
        assert fail['count'] == 1
        assert 'boom' in fail['text']
