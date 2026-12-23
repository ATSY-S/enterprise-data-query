"""图表数据服务：把查询结果整理成前端可直接渲染的 ECharts 数据结构。

后端不生成图片，只返回结构化数据：
  {type, title, labels, series:[{name, data}], x_name, y_name, unit, total, ...}
前端拿到后自行渲染，支持悬停、切换类型、放大、导出。

三条判定原则（都是真实问答里踩出来的）：
  1. 只有「指标列」才能当系列。订单号、客户编号、年份、等级这类列哪怕存成数字，
     画成柱子也没有意义，必须先按语义排除。
  2. 两个维度 + 一个指标时做透视（月份 × 品类 → 每个品类一条线），
     否则长表会被压成一条锯齿线，看不出任何趋势。
  3. 标签逐行不重复的明细清单不出图，交回表格。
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
# 透视成多系列时，系列数上限；再多就不是“对比”而是“糊墙”了
MAX_SERIES = 8

# 不是指标的数字列：主键、编号、单号、年月日、时间、电话、层级。
# 与前端表格的 NOT_A_QUANTITY 保持同一口径，避免“表里不当数字、图里却画成柱子”。
NOT_A_MEASURE = re.compile(
    r'(^id$|_id$|_no$|_code$|_sn$|^year$|^month$|^day$|_date$|^date$|'
    r'_time$|^time$|phone|_level$|^level$)', re.I)

# 时间维度：按月份/日期分组出来的结果，每行一个月，本身就是汇总，
# 不能因为“逐行不重复”就当成明细清单退回表格（「各月份销售额」曾被这样判掉）
TIME_NAME = re.compile(
    r'(^year$|^month$|^day$|^quarter$|^week$|_date$|^date$|_time$|^time$|'
    r'月份|日期|年份|季度|年度|周次|年月)', re.I)

# 指标单位：x 轴名后面直接标出来，读者不用猜“这个 250 万是元还是件”
_UNIT_RULES = [
    ('%', ('率', '占比', '比例', '比率', 'pct', 'percent', 'ratio')),
    ('元', ('销售额', '金额', '营收', '收入', '单价', '价格', '成本', '利润', '预算', '客单价')),
]

_TITLE_NOISE = [
    re.compile(r'[，,、]?\s*(请|帮我|麻烦)?\s*(画|绘制|画出|生成|做个|作个|出)\s*'
               r'(一个|一张|一幅|个|张|幅)?\s*'
               r'(柱状图|柱形图|条形图|折线图|曲线图|饼图|饼状图|环形图|图表|图)'),
    re.compile(r'[，,、]?\s*(用|以)\s*(柱状图|柱形图|条形图|折线图|饼图|图表)\s*(表示|展示|显示)'),
    re.compile(r'[，,、]?\s*(画|绘制|生成)\s*(一下|下)?\s*$'),
]


def _label_key(col: str) -> str:
    """字段名统一中文（映射表在 labels.py，与表格共用）。"""
    return label_of(col)


def _clean_title(t: str, hint: str = '') -> str:
    """题干里的「，画折线图」是指令不是标题，附在图表头上很难看。"""
    s = t or ''
    for pat in _TITLE_NOISE:
        s = pat.sub('', s)
    s = s.strip(' ，,。.？?')
    return (s or hint or '查询结果')[:40]


def _unit_of(name: str):
    for unit, words in _UNIT_RULES:
        if any(w in name for w in words):
            return unit
    return None


def _fmt(v):
    if isinstance(v, (datetime, date)):
        return v.strftime('%Y-%m-%d')
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, 'item'):
        v = v.item()
    if isinstance(v, float):
        return round(v, 4)
    return v


def _is_time_labels(values: list) -> bool:
    return bool(values) and all(isinstance(v, str) and DATE_LIKE.match(v) for v in values)


def _split_columns(df: pd.DataFrame, columns: list) -> tuple:
    """拆出维度列与指标列。

    指标列 = 数值型 且 不是编号/时间/层级。模型输出的列序不固定
    （`SELECT 地区, SUM(..)` 与 `SELECT SUM(..), 地区` 都常见），
    所以按类型找，不按位置找。
    """
    numeric = [c for c in columns if pd.api.types.is_numeric_dtype(df[c])]
    dims = [c for c in columns if c not in numeric]
    measures = [c for c in numeric if not NOT_A_MEASURE.search(str(c))]
    ids = [c for c in numeric if NOT_A_MEASURE.search(str(c))]
    return dims, measures, ids


def _pick_axes(dims: list, df: pd.DataFrame) -> tuple:
    """两个维度时决定谁是 x 轴、谁当系列。

    有日期列就用它当 x（趋势天然沿时间走）；否则第一列当 x。
    """
    time_dims = [d for d in dims
                 if _is_time_labels([_fmt(v) for v in df[d]])]
    x = time_dims[0] if time_dims else dims[0]
    rest = [d for d in dims if d != x]
    return x, (rest[0] if rest else None)


def _series_from(df: pd.DataFrame, measures: list, cols: list | None = None) -> list:
    use = cols or measures
    return [{'name': _label_key(c), 'data': [_fmt(v) for v in df[c]]} for c in use]


def _looks_like_code(series) -> bool:
    """单号类取值：字母数字混排（SO20251230018415、SKU-001），不是可比较的类别。"""
    vals = [_fmt(v) for v in series if _fmt(v) is not None][:20]
    return bool(vals) and all(isinstance(v, str) and re.search(r'[A-Za-z]', v)
                              and re.search(r'\d', v) for v in vals)


def build_chart(rows: list, columns: list, title: str = '查询结果', hint: str = '') -> dict:
    """根据查询结果构造图表数据。"""
    if not rows or not columns:
        return {'available': False, 'reason': '没有可绘图的数据'}

    df = pd.DataFrame(rows, columns=columns)
    if df.empty:
        return {'available': False, 'reason': '没有可绘图的数据'}

    dims, measures, ids = _split_columns(df, columns)

    # ---- 单行：这是个数，不是一组数，交给指标卡 ----
    if len(df) == 1:
        keys = measures or ids or columns
        label = _label_key(keys[0])
        return {'available': False,
                'reason': '单值结果，用指标卡展示更合适',
                'kpi': {_label_key(c): _fmt(df.iloc[0][c]) for c in keys[:3]},
                # 指标卡也要带单位：671,433 后面不写「元」，读者判断不了是金额还是件数
                'kpi_label': label,
                'kpi_unit': _unit_of(label)}

    if not measures:
        only_ids = '只有编号、日期这类字段' if ids else '没有可汇总的指标列'
        return {'available': False,
                'reason': f'结果{only_ids}，逐行画图没有信息量；这类结果用表格看更清楚'}

    # ---- 明细数据：先看有没有「单号/编号」维度列，逐行不重复就交回表格 ----
    # 订单明细这类结果，哪怕 x 轴选到日期（同一天重复 10 次），画出来也是一排
    # 挤在一起的柱子，信息量为零。所以必须在选轴、透视之前就判掉。
    for d in dims:
        uniq = df[d].nunique(dropna=True)
        if len(df) < 5 or uniq < len(df) * 0.8:
            continue
        # 时间列作废这条判定：24 个月分组出来的 24 行，每行都是一个月度合计，
        # 拿它当“一笔一笔的记录”退成表格，就把最该出图的结果挡掉了
        if TIME_NAME.search(str(d)) or _is_time_labels([_fmt(v) for v in df[d]]):
            continue
        if NOT_A_MEASURE.search(str(d)) or _looks_like_code(df[d]):
            return {'available': False,
                    'reason': f'明细数据（{len(df)} 条，{_label_key(d)}逐条不重复），'
                              '每根柱子只代表一笔记录；建议先按地区、品类或月份汇总'}

    chart_type = _detect_type(hint)
    note = ''

    # ---- 两维一指标：透视成多系列 ----
    pivoted = False
    if len(dims) >= 2 and len(measures) == 1:
        x_col, s_col = _pick_axes(dims, df)
        s_uniq = df[s_col].nunique(dropna=True) if s_col is not None else 0
        if s_col is not None and 1 < s_uniq <= MAX_SERIES:
            try:
                piv = df.pivot_table(index=x_col, values=measures[0],
                                     columns=s_col, aggfunc='sum').fillna(0)
                if len(piv) >= 2:
                    labels = [str(_fmt(v)) if _fmt(v) is not None else '' for v in piv.index]
                    if chart_type == 'line' and _is_time_labels(labels):
                        piv = piv.sort_index()
                        labels = [str(_fmt(v)) if _fmt(v) is not None else '' for v in piv.index]
                    total = len(piv)
                    if total > MAX_CHART_ROWS:
                        piv = piv.head(MAX_CHART_ROWS)
                        labels = labels[:MAX_CHART_ROWS]
                    if len(labels) > MAX_CATEGORIES:
                        return {'available': False,
                                'reason': f'按「{_label_key(x_col)}」分组后有 {len(labels)} 个类别，'
                                          '图上看不清；建议先做 TOP N 或合并后再看'}
                    # raw 是透视列的原始取值：前端点柱子要按它回表里筛行，
                    # 而 name 是给图例看的中文，两者不能混用
                    series = [{'name': _label_key(c), 'raw': _fmt(c),
                               'data': [_fmt(v) for v in piv[c]]}
                              for c in piv.columns][:MAX_SERIES]
                    return _payload(chart_type, _clean_title(title, hint), labels, series,
                                    _label_key(x_col), _label_key(measures[0]),
                                    total, note, pivot_by=_label_key(s_col),
                                    x_col=str(x_col), series_col=str(s_col))
            except (ValueError, KeyError, TypeError):
                # 透视失败（重复索引、类型不可加）就退回普通画法，别让整条问答失败
                pass
        elif s_col is not None and s_uniq > MAX_SERIES:
            # 系列太多：按 x 汇总，至少给出“每个 x 的合计”，并说明做了什么
            grp = df.groupby(x_col, as_index=False)[measures[0]].sum()
            grp = grp.sort_values(measures[0], ascending=False).head(MAX_CHART_ROWS)
            note = f'「{_label_key(s_col)}」有 {s_uniq} 个取值，已按{_label_key(x_col)}汇总'
            return _payload(chart_type, _clean_title(title, hint),
                            [str(_fmt(v)) for v in grp[x_col]],
                            _series_from(grp, measures), _label_key(x_col),
                            _label_key(measures[0]), len(df), note,
                            x_col=str(x_col))

    # ---- 普通画法：一个维度当 x，指标当系列 ----
    if dims:
        label_col = _pick_axes(dims, df)[0]
    elif ids:
        label_col = ids[0]          # 全数字且无维度：拿编号占位，保住“编号 vs 指标”的对比
    else:
        label_col = columns[0]
        measures = [c for c in measures if c != label_col]
        if not measures:
            return {'available': False, 'reason': '结果中没有数值列，无法绘图'}

    labels_raw = [_fmt(v) for v in df[label_col]]
    labels_txt = [str(v) if v is not None else '' for v in labels_raw]
    is_time_axis = _is_time_labels(labels_raw)
    unique = df[label_col].nunique(dropna=True)

    # 明细清单：标签逐行不重复（或本身就是单号/编号），画出来是一排针
    id_like_label = bool(NOT_A_MEASURE.search(str(label_col)))
    if unique > MAX_CATEGORIES and not is_time_axis:
        detail = unique >= len(df) * 0.8 or len(df) > MAX_CHART_ROWS
        tip = (f'明细数据（{len(df)} 行，标签几乎不重复），逐行画图不可读'
               if detail else f'维度过多（{unique} 个不同取值），柱状图无法辨认')
        return {'available': False,
                'reason': tip + '；建议按地区、品类或月份汇总后再看'}
    if id_like_label and not is_time_axis and len(df) >= 5 and unique >= len(df) * 0.8:
        return {'available': False,
                'reason': f'这是明细清单（{len(df)} 条，{_label_key(label_col)}逐条不重复），'
                          '画图没有可比性；建议先按维度汇总'}
    # 标签几乎全一样（例如 10 笔订单都在同一天）：柱子挤在同一个刻度上，同样不可读
    if len(df) >= 8 and unique <= 2:
        return {'available': False,
                'reason': f'结果集中在 {unique} 个「{_label_key(label_col)}」取值上，'
                          '逐条画图会挤成一根；建议按更粗的维度汇总'}

    if chart_type == 'line' and is_time_axis:
        order = sorted(range(len(df)), key=lambda i: labels_txt[i])
        df = df.iloc[order].reset_index(drop=True)
        labels_txt = [labels_txt[i] for i in order]

    total = len(df)
    if total > MAX_CHART_ROWS:
        df = df.head(MAX_CHART_ROWS)
        labels_txt = labels_txt[:MAX_CHART_ROWS]
        note = f'共 {total} 行，图中展示前 {MAX_CHART_ROWS} 行'

    series = _series_from(df, measures, measures[:3])
    payload = _payload(chart_type, _clean_title(title, hint), labels_txt, series,
                       _label_key(label_col), _label_key(measures[0]), total, note,
                       x_col=str(label_col))
    # ---- 扩展图型：散点（双指标关系）与双轴（量级差异大） ----
    if len(measures) >= 2 and dims and len(df) >= 2:
        try:
            xs = pd.to_numeric(df[measures[0]], errors='coerce')
            ys = pd.to_numeric(df[measures[1]], errors='coerce')
            label_col2 = dims[0] if dims else label_col
            pts = []
            for i in range(min(len(df), 500)):
                x, y = xs.iloc[i], ys.iloc[i]
                if pd.notna(x) and pd.notna(y):
                    pts.append([float(x), float(y), str(df[label_col2].iloc[i])])
            if len(pts) >= 2:
                payload['scatter_points'] = pts
                payload['scatter_x_name'] = _label_key(measures[0])
                payload['scatter_y_name'] = _label_key(measures[1])
        except Exception:
            pass
    # 雷达图适合类别数 3~12 的少量多系列对比
    payload['radar_ok'] = 3 <= len(labels_txt) <= 12 and 1 <= len(series) <= 6
    return payload


def _payload(chart_type, title, labels, series, x_name, y_name, total, note, pivot_by=None,
             x_col=None, series_col=None):
    """统一的图表结构。

    x_col / series_col 是数据库原始列名，专供前端「点图元 → 筛表格」使用：
    图上显示的是中文标签，回表筛选必须用原始列名，否则对不上 key。
    """
    # 多指标量级差异 >= 50 倍时推荐双轴组合图
    suggest_dual = False
    if len(series) >= 2:
        def _mx(s):
            vals = [abs(float(v)) for v in (s.get('data') or []) if isinstance(v, (int, float)) and v is not None]
            return max(vals) if vals else 0
        maxes = sorted((_mx(s) for s in series), reverse=True)
        if maxes[0] > 0 and maxes[-1] > 0 and maxes[0] / maxes[-1] >= 50:
            suggest_dual = True
    return {
        'available': True,
        'type': chart_type,
        'title': title,
        'labels': labels,
        'series': series,
        'x_name': x_name,
        'y_name': y_name,
        'unit': _unit_of(y_name),
        'total': total,
        'note': note,
        'pivot_by': pivot_by,
        'x_col': x_col,
        'series_col': series_col,
        'types': ['bar', 'line', 'pie'] + (['dual'] if suggest_dual else []) + ['radar'],
        'suggest_dual': suggest_dual,
    }


def _detect_type(hint: str) -> str:
    h = (hint or '').lower()
    if '饼' in hint or '占比' in h or 'pie' in h:
        return 'pie'
    if '折线' in hint or '趋势' in h or '变化' in h or 'line' in h:
        return 'line'
    return 'bar'


if __name__ == '__main__':
    demo = [{'地区': '华东', '销售额': 9467172}, {'地区': '华南', '销售额': 9242821}]
    print(build_chart(demo, ['地区', '销售额'], '各地区销售额'))
    long_demo = [{'月份': f'2025-{m:02d}', '品类': c, '销售额': m * 1000 + i * 10}
                 for m in range(1, 13) for i, c in enumerate(['电子', '服装', '家居'])]
    print(build_chart(long_demo, ['月份', '品类', '销售额'], '各品类月度趋势，画折线图', hint='趋势'))
