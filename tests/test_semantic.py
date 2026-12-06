"""语义层回归：口径必须写死状态过滤，方言必须跟随后端切换。

这三类断言对应答辩里最容易被追问的点：
- 销售额/客单价算不算取消单
- 按品类拆销售额该用明细金额还是订单实付
- 切到 MySQL 后日期函数写错
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

import semantic


@pytest.fixture()
def full_schema():
    return semantic.schema_text()


def test_money_metrics_filter_completed_orders(full_schema):
    for metric in ('销售额', '毛利', '品类销售额', '客单价', '销量'):
        line = next(l for l in full_schema.splitlines() if l.startswith(f'- {metric}：'))
        assert "orders.status = '已完成'" in line, f'{metric} 缺少状态过滤：{line}'


def test_category_sales_uses_line_amount(full_schema):
    """品类维度必须用 order_items.subtotal，并说明为什么不是 actual_amount。"""
    line = next(l for l in full_schema.splitlines() if l.startswith('- 品类销售额：'))
    assert 'SUM(order_items.subtotal)' in line
    assert 'fan-out' in line


def test_core_sales_metric_does_not_use_total_amount(full_schema):
    line = next(l for l in full_schema.splitlines() if l.startswith('- 销售额：'))
    assert 'actual_amount' in line
    assert '不要用 total_amount' in line


def test_sqlite_dialect_by_default(full_schema):
    assert '数据库为 SQLite' in full_schema
    assert 'strftime' in full_schema
    assert 'DATE_FORMAT' in full_schema  # 反向提醒也在，避免模型混用


def test_mysql_dialect_follows_backend(monkeypatch):
    monkeypatch.setattr(semantic.db, 'is_mysql', lambda: True)
    text = semantic.schema_text()
    assert '数据库为 MySQL 8.0' in text
    assert 'DATE_FORMAT' in text
    assert "不要用 SQLite 的 strftime" in text


def test_nothing_else_changed_in_schema_size():
    """提示词长度有上限：补齐口径后整体仍在 2.6k 字符以内。"""
    assert len(semantic.schema_text()) < 2600
