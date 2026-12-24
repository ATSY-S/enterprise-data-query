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
    """提示词长度有上限：表结构内联 51 个字段的中文含义后，完整提示词仍在 4.2k 字符以内。"""
    full = semantic.schema_text()
    assert len(full) < 4200
    # 按问题裁剪后应明显更短（典型问题只保留少量相关表）
    assert len(semantic.schema_text('2025年各地区的销售额排名')) < len(full) * 0.8


def test_schema_inlines_field_notes(full_schema):
    """字段说明必须内联进表结构，模型才看得到未进入指标口径的列（如表结构里只有英文列名）。"""
    assert 'stores(id 门店编号, store_name 门店名称' in full_schema
    assert 'coupons(id 优惠券编号' in full_schema
    assert 'status 券状态：已领取/已核销/已过期' in full_schema
    assert 'actual_amount 订单实付金额' in full_schema
    assert 'customer_type 客户类型：个人客户/企业客户' in full_schema


def test_uncertain_fields_have_unambiguous_notes():
    """同名列跨表含义不同，字段说明必须写明限定语，避免模型混用。"""
    assert '门店所在城市' in semantic.fields.field_note('stores', 'city')
    assert '客户注册城市' in semantic.fields.field_note('customers', 'city')
    assert '券状态' in semantic.fields.field_note('coupons', 'status')
    assert '订单状态' in semantic.fields.field_note('orders', 'status')
    assert '已核销' in semantic.fields.field_note('coupons', 'status')
    assert '已完成/已取消/已退款' not in semantic.fields.field_note('coupons', 'status')


def test_default_aliases_seeded_and_traceable():
    """默认别名要真正落库并参与命中溯源（营收 → 销售额）。"""
    assert '营收' in semantic.DEFAULT_ALIASES[('metric', '销售额')]
    tr = semantic.trace('营收最高的地区是哪些')
    hit = next((m for m in tr['metrics'] if m['name'] == '销售额'), None)
    assert hit and hit['matched_by'] == 'alias'
    assert any(d['name'] == '地区' for d in tr['dimensions'])


def test_coverage_reports_full_field_semantics():
    """语义覆盖率：51 个字段全部有说明或口径引用，无缺口；被引用字段不少于 20 个。"""
    cov = semantic.coverage()
    s = cov['summary']
    assert s['tables'] == 8
    assert s['columns_total'] == 51 == s['columns_documented'] == s['columns_covered']
    assert s['columns_gap'] == 0 and cov['gaps'] == []
    assert s['document_rate'] == 1.0 and s['cover_rate'] == 1.0
    assert s['columns_referenced'] >= 20
    assert s['metrics'] >= 12 and s['dimensions'] >= 11 and s['terms'] == 7
    assert s['items_aliased'] >= s['items_total'] - 1
    assert s['prompt_chars_pruned'] < s['prompt_chars']
    orders = next(t for t in cov['tables'] if t['table'] == 'orders')
    col = next(c for c in orders['columns'] if c['name'] == 'actual_amount')
    assert col['covered'] and col['documented'] and col['referenced']
    assert any(r['name'] == '销售额' for r in col['references'])
