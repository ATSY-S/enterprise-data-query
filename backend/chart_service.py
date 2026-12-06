"""图表数据服务：把查询结果整理成前端可直接渲染的 ECharts 数据结构。

后端不再生成 PNG 图片，只返回结构化数据：
  {type, title, labels, series:[{name, data}], x_name, y_name}
前端拿到后自行渲染，支持悬停、切换类型、放大、导出。
"""
import re
from datetime import date, datetime

import pandas as pd

from labels import label_of

# 日期/月份类标签：折线图需要按时间轴排序，否则趋势会画成锯齿
DATE_LIKE = re.compile(r'^\d{4}([-/]\d{1,2}){0,2}$')
MAX_CHART_ROWS = 200
# 柱状/饼图的类别上限：超过这个数量，标签会糊成一片
MAX_CATEGORIES = 50


def _label_key(col: str) -> str:
    """字段名统一中文（映射表在 labels.py，与表格共用）。"""
    return label_of(col)


def _fmt(v):
    if isinstance(v, (datetime, date)):
        return v.strftime('%Y-%m-%d')
    if pd.isna(v):
        return None
    if hasattr(v, 'item'):
        v = v.item()
    if isinstance(v, float):
        return round(v, 4)
    return v


def _split_columns(df: pd.DataFrame, columns: list) -> tuple:
    """拆出「标签列」与「数值列」。

    模型输出的列序不固定：`SELECT 地区, SUM(...)` 和 `SELECT SUM(...), 地区`
    都常见。之前固定把第一列当标签，指标在前时会误判成“没有数值列”而不出图。
    """
    numeric = [c for c in columns if pd.api.types.is_numeric_dtype(df[c])]
    others = [c for c in columns if c not in numeric]
    label_col = others[0] if others else None
    return label_col, numeric


def _detect_type(hint: str) -> str:
    h = (hint or '').lower()
    if '饼' in hint or '占比' in h or 'pie' in h:
        return 'pie'
    if '折线' in hint or '趋势' in h or '变化' in h or 'line' in h:
        return 'line'
    return 'bar'


def build_chart(rows: list, columns: list, title: str = '查询结果', hint: str = '') -> dict:
    """根据查询结果构造图表数据。数据行数过多时截断，避免前端卡死。"""
    if not rows or not columns:
        return {'available': False, 'reason': '没有可绘图的数据'}

    df = pd.DataFrame(rows, columns=columns)
    if df.empty:
        return {'available': False, 'reason': '没有可绘图的数据'}

    label_col, numeric_cols = _split_columns(df, columns)
    if not numeric_cols:
        return {'available': False, 'reason': '结果中没有数值列，无法绘图'}

    if len(df) == 1:
        # 单行结果（如“总销售额是多少”）画不出有意义的坐标，交给指标卡
        return {'available': False,
                'reason': '单值结果，用指标卡展示更合适',
                'kpi': {_label_key(c): _fmt(df.iloc[0][c]) for c in numeric_cols[:3]}}

    if label_col is None:
        # 全是数值列：拿第一列当标签（多为 id/序号），其余作系列
        label_col = columns[0]
        numeric_cols = [c for c in numeric_cols if c != label_col]
    if not numeric_cols:
        return {'available': False, 'reason': '结果中没有数值列，无法绘图'}

    chart_type = _detect_type(hint)

    # 明细类结果（订单号、客户名逐行排列）标签几乎不重复，画出来是一排针，
    # 既看不清也没有信息量。维度基数超过 50 时柱状图同样不可读，
    # 这类结果只留表格，提示用户先做汇总。
    labels_raw = [str(_fmt(v)) if _fmt(v) is not None else '' for v in df[label_col]]
    is_time_axis = bool(labels_raw) and all(DATE_LIKE.match(x) for x in labels_raw)
    unique = df[label_col].nunique(dropna=True)
    if unique > MAX_CATEGORIES and not is_time_axis:
        detail = unique >= len(df) * 0.8 or len(df) > MAX_CHART_ROWS
        tip = (f'明细数据（{len(df)} 行，标签几乎不重复），逐行画图不可读'
               if detail else f'维度过多（{unique} 个不同取值），柱状图无法辨认')
        return {'available': False,
                'reason': tip + '；建议按地区、品类或月份汇总后再看'}

    # 折线图：时间类标签按时间排序，否则趋势图会乱序
    if chart_type == 'line' and is_time_axis:
        df = df.assign(_sort_key=labels_raw).sort_values('_sort_key').drop(columns='_sort_key')

    total = len(df)
    if total > MAX_CHART_ROWS:
        df = df.head(MAX_CHART_ROWS)

    labels = []
    for v in df[label_col]:
        f = _fmt(v)
        labels.append(str(f) if f is not None else '')
    series = [{'name': _label_key(c), 'data': [_fmt(v) for v in df[c]]}
              for c in numeric_cols[:3]]

    return {
        'available': True,
        'type': chart_type,
        'title': title[:40],
        'labels': labels,
        'series': series,
        'x_name': _label_key(label_col),
        'y_name': _label_key(numeric_cols[0]),
        'total': total,
    }


if __name__ == '__main__':
    demo = [{'地区': '华东', '销售额': 9467172}, {'地区': '华南', '销售额': 9242821}]
    print(build_chart(demo, ['地区', '销售额'], '各地区销售额'))
