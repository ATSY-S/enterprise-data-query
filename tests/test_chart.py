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


def test_single_value_carries_unit_and_clean_label():
    """单值卡要带单位；SUM(oi.subtotal) 也不能拼成同义反复的「小计合计」。"""
    c = build_chart([{'SUM(oi.subtotal)': 671433.0}], ['SUM(oi.subtotal)'], '销售额')
    assert c['kpi'] == {'销售额': 671433.0}
    assert c['kpi_label'] == '销售额'
    assert c['kpi_unit'] == '元'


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


def test_month_alias_not_treated_as_detail():
    """SQL 别名是 month 的月度汇总：24 行、月份逐行不重复，但每行是一个月合计，
    不是“一笔记录”，不能按明细退回表格（问「各月份销售额」曾被这样挡掉）。"""
    rows = [{'month': f'2024-{m:02d}', 'sales': 100 + m} for m in range(1, 13)]
    rows += [{'month': f'2025-{m:02d}', 'sales': 200 + m} for m in range(1, 13)]
    c = build_chart(rows, ['month', 'sales'], '各月份的销售额分别是多少')
    assert c['available'] is True, c.get('reason')
    assert len(c['labels']) == 24
    assert c['x_col'] == 'month'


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


# ---------------------------------------------------------------------------
# 语义判定：这三条是真实截图里发现的「图看着有、但毫无意义」的场景
# ---------------------------------------------------------------------------

def test_id_columns_are_not_measures():
    """订单号/客户编号存成数字也不能当指标画柱状图（明细清单不出图）。"""
    rows = [{'order_id': 18604 + i, 'customer_id': 445 + i, 'store_id': 10 + i,
             'order_no': f'SO20251230{i:06d}', 'actual_amount': 2652 - i * 10}
            for i in range(10)]
    c = build_chart(rows, ['order_id', 'customer_id', 'store_id', 'order_no', 'actual_amount'],
                    '列出最近的10笔订单')
    assert c['available'] is False
    assert '明细数据' in c['reason'] or '只有编号' in c['reason']


def test_only_id_columns_no_chart():
    rows = [{'order_id': 1, 'customer_id': 2}, {'order_id': 3, 'customer_id': 4}]
    c = build_chart(rows, ['order_id', 'customer_id'], '明细')
    assert c['available'] is False
    assert '编号' in c['reason']


def test_two_dimensions_pivot_into_series():
    """月份 × 品类 × 销售额 的长表要透视成多系列，否则趋势全糊成一条线。"""
    rows = [{'月份': f'2025-{m:02d}', '品类': cat, '销售额': m * 1000 + i * 100}
            for m in range(1, 13) for i, cat in enumerate(['电子', '服装', '家居'])]
    c = build_chart(rows, ['月份', '品类', '销售额'], '2025年各品类月度销售额趋势，画折线图', hint='趋势')
    assert c['available'] is True
    assert c['type'] == 'line'
    assert len(c['series']) == 3
    assert len(c['labels']) == 12
    assert c['pivot_by'] == '品类'
    assert c['x_name'] == '月份'
    assert c['labels'] == sorted(c['labels'])


def test_too_many_series_falls_back_to_aggregate():
    """系列超过上限时按 x 汇总，并在 note 里说明做了什么，不能悄悄改语义。"""
    rows = [{'地区': f'R{i % 3}', '门店': f'S{j}', '销售额': j * 10}
            for i in range(10) for j in range(12)]
    c = build_chart(rows, ['地区', '门店', '销售额'], '各门店销售额')
    assert c['available'] is True
    assert len(c['series']) == 1
    assert '汇总' in c['note']


def test_title_drops_chart_instruction():
    c = build_chart([{'地区': '华东', '销售额': 2}, {'地区': '华南', '销售额': 1}],
                    ['地区', '销售额'], '2025年月度销售额趋势，画折线图', hint='趋势')
    assert '画' not in c['title']
    assert c['title'].startswith('2025年月度销售额趋势')


def test_unit_inferred():
    assert build_chart([{'地区': 'A', '销售额': 2}, {'地区': 'B', '销售额': 1}],
                       ['地区', '销售额'], 'x')['unit'] == '元'
    assert build_chart([{'活动': 'A', '核销率': 0.8}, {'活动': 'B', '核销率': 0.6}],
                       ['活动', '核销率'], 'x')['unit'] == '%'
    assert build_chart([{'地区': 'A', '数量': 2}, {'地区': 'B', '数量': 1}],
                       ['地区', '数量'], 'x')['unit'] is None


def test_unknown_english_alias_gets_chinese():
    from labels import label_of
    assert label_of('sales_pct') == '销售额占比'
    assert label_of('category_sales') == '品类销售额'
    assert label_of('unknown_col') == 'unknown_col'


# ---------------------------------------------------------------------------
# 下钻：图上显示中文标签，回表筛行必须用数据库原始列名，所以后端要把它带出来
# ---------------------------------------------------------------------------

def _pivot_rows():
    return [{'月份': f'2025-{m:02d}', '品类': cat, '销售额': m * 1000 + i * 10}
            for m in range(1, 5) for i, cat in enumerate(['电子', '服装', '家居'])]


def test_drill_keys_for_pivot():
    c = build_chart(_pivot_rows(), ['月份', '品类', '销售额'], '各品类月度趋势', hint='趋势')
    assert c['x_col'] == '月份' and c['series_col'] == '品类'
    # 图例给人看的是中文名，raw 是回表匹配用的原始值，两者都要在
    assert {s['name'] for s in c['series']} == {'电子', '服装', '家居'}
    assert {s['raw'] for s in c['series']} == {'电子', '服装', '家居'}


def test_drill_keys_for_single_series():
    c = build_chart([{'品类': '电子', '销售额': 2}, {'品类': '服装', '销售额': 1}],
                    ['品类', '销售额'], '各品类销售额')
    assert c['x_col'] == '品类'
    assert c['series_col'] is None


def test_drill_keys_for_pie():
    c = build_chart([{'品类': '电子', '销售额占比': 0.6}, {'品类': '服装', '销售额占比': 0.4}],
                    ['品类', '销售额占比'], '各品类销售额占比，画饼图', hint='饼图')
    assert c['type'] == 'pie'
    assert c['x_col'] == '品类'


def test_drill_keys_when_series_too_many_aggregated():
    """系列超限被汇总成单系列时，仍要能点柱子回到 x 那一组行。"""
    rows = [{'地区': f'R{i % 3}', '门店': f'S{j}', '销售额': j * 10}
            for i in range(10) for j in range(12)]
    c = build_chart(rows, ['地区', '门店', '销售额'], '各门店销售额')
    assert c['x_col'] == '地区'
    assert '汇总' in c['note']
