"""图表数据构造的边界测试：列序、单值、时间轴排序、截断。

这些场景都在真实问答里出现过：模型把聚合列写在前面时图表消失、
问“总销售额”返回单行时页面报“没有数值列”、月度趋势图按字符串乱序。
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / 'backend'
sys.path.insert(0, str(BACKEND))

from chart_service import MAX_CHART_ROWS, build_chart


def test_metric_column_first_still_charts():
    """指标列在前（SELECT SUM(..), 地区）也要能出图，标签取维度列。"""
    rows = [{'销售额': 9483912.5, '地区': '华东'}, {'销售额': 9242821.1, '地区': '华南'}]
    c = build_chart(rows, ['销售额', '地区'], '各地区销售额')
    assert c['available'] is True
    assert c['labels'] == ['华东', '华南']
    assert c['series'][0]['name'] == '销售额'
    assert c['x_name'] == '地区'
    assert c['y_name'] == '销售额'


def test_single_value_returns_kpi_not_missing_numeric():
    """单行结果按指标卡处理，不能谎报“结果中没有数值列”。"""
    c = build_chart([{'cnt': 19416}], ['cnt'], '总订单量')
    assert c['available'] is False
    assert '指标卡' in c['reason']
    assert c['kpi']['数量'] == 19416


def test_line_chart_sorts_time_labels():
    """月份乱序要按时间排，否则趋势线会来回折。"""
    rows = [{'月份': '2024-03', '销售额': 1500},
            {'月份': '2024-01', '销售额': 1200},
            {'月份': '2024-02', '销售额': 900}]
    c = build_chart(rows, ['月份', '销售额'], '月度趋势', hint='趋势')
    assert c['type'] == 'line'
    assert c['labels'] == ['2024-01', '2024-02', '2024-03']
    assert c['series'][0]['data'] == [1200, 900, 1500]


def test_all_numeric_columns_use_first_as_axis():
    """全是数值列时拿第一列当轴，其余作系列，不能把轴和系列混在一起。"""
    rows = [{'id': 1, '金额': 10}, {'id': 2, '金额': 20}]
    c = build_chart(rows, ['id', '金额'], '明细')
    assert c['available'] is True
    assert c['labels'] == ['1', '2']
    assert [s['name'] for s in c['series']] == ['金额']


def test_bar_is_default_and_pie_from_hint():
    rows = [{'地区': '华东', '量': 5}, {'地区': '华南', '量': 3}]
    assert build_chart(rows, ['地区', '量'], 'x')['type'] == 'bar'
    assert build_chart(rows, ['地区', '量'], 'x', hint='占比')['type'] == 'pie'
    assert build_chart(rows, ['地区', '量'], 'x', hint='折线')['type'] == 'line'


def test_no_rows_or_no_numeric():
    assert build_chart([], ['地区'])['available'] is False
    assert build_chart([{'地区': '华东'}], ['地区'])['available'] is False


def test_row_truncation_keeps_series_aligned():
    # 用有限个标签，避免被判成「明细数据」（明细数据现在不出图，见下一个用例）
    rows = [{'地区': f'S{i % 5}', '销售额': i} for i in range(MAX_CHART_ROWS + 50)]
    c = build_chart(rows, ['地区', '销售额'], '很多门店')
    assert c['available'] is True
    assert len(c['labels']) == MAX_CHART_ROWS
    assert len(c['series'][0]['data']) == MAX_CHART_ROWS
    assert c['total'] == MAX_CHART_ROWS + 50


def test_detail_rows_do_not_draw_chart():
    """订单号逐行不重复，柱状图会挤成一排针，应只留表格。"""
    rows = [{'order_no': f'SO2025{100000+i}', 'amount': i} for i in range(200)]
    c = build_chart(rows, ['order_no', 'amount'], '订单明细')
    assert c['available'] is False
    assert '明细数据' in c['reason']


def test_time_axis_still_draws_line():
    """按天/按月的时间轴即使标签不重复，也要能画折线。"""
    rows = [{'月份': f'2024-{m:02d}', '销售额': m * 100} for m in range(1, 13)]
    assert build_chart(rows, ['月份', '销售额'], '月度趋势', hint='趋势')['available'] is True


def test_three_series_cap():
    rows = [{'地区': '华东', 'a': 1, 'b': 2, 'c': 3, 'd': 4}]
    rows.append({'地区': '华南', 'a': 2, 'b': 3, 'c': 4, 'd': 5})
    c = build_chart(rows, ['地区', 'a', 'b', 'c', 'd'], 'x')
    assert len(c['series']) == 3


def test_aggregate_expression_labels():
    """模型常不加别名，表头不能出现 SUM(orders.actual_amount) 这种表达式。"""
    from labels import label_of
    assert label_of('SUM(orders.actual_amount)') == '销售额'
    assert label_of('ROUND(SUM(orders.actual_amount),2)') == '销售额'
    assert label_of('AVG(orders.actual_amount)') == '客单价'
    assert label_of('SUM(order_items.quantity)') == '销量'
    assert label_of('COUNT(DISTINCT orders.id)') == '订单量（去重）'
