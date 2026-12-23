"""自动洞察：根据查询结果自动生成同比 / 环比 / 占比 / TopN / 异常点文字结论。

原则：规则为主（可复现、可测试），模型润色只在显式开启时补充；
每条结论都能追溯到具体数值，避免编造。
"""
import math
import re
from statistics import mean, pstdev

from labels import label_of

_ID_LIKE = re.compile(r'(^id$|_id$|_no$|_code$|^year$|^month$|^day$)', re.I)
_TIME_LIKE = re.compile(r'(month|date|year|day|时间|月份|日期|年|月)', re.I)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fmt(v) -> str:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if abs(v) < 1 and v != 0:
            return f'{v * 100:.1f}%'
        if float(v).is_integer():
            return f'{int(v):,}'
        return f'{v:,.2f}'
    return str(v)


def _pick_cols(columns: list[str], data: list[dict]):
    measures, dims, time_col = [], [], None
    for c in columns:
        vals = [r.get(c) for r in data if r.get(c) is not None]
        if not vals:
            continue
        if any(_TIME_LIKE.search(str(c)) for _ in (c,)) and all(isinstance(v, str) and
               re.match(r'^\d{4}(-\d{2})?', str(v)) for v in vals):
            time_col = c
            continue
        if _ID_LIKE.search(str(c)):
            continue
        if all(_is_num(v) for v in vals[:50]):
            measures.append(c)
        else:
            dims.append(c)
    return measures, dims, time_col


def _month_key(v):
    s = str(v)
    m = re.match(r'^(\d{4})[-/]?(\d{1,2})?', s)
    if not m:
        return None
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else 0
    return year, month


def generate_insights(columns: list[str], data: list[dict], question: str = '') -> list[dict]:
    if not data or not columns:
        return []
    insights: list[dict] = []
    metrics, dims, time_col = _pick_cols(columns, data)
    measure = metrics[0] if metrics else None
    m_label = label_of(measure) if measure else '数值'

    if measure:
        vals = [r.get(measure) for r in data if _is_num(r.get(measure))]
        if vals:
            total = sum(vals)
            mx, mn = max(vals), min(vals)
            insights.append({
                'kind': 'summary', 'title': '总体概览',
                'text': f'共 {len(data)} 条结果，{m_label}合计 {_fmt(total)}，'
                        f'最大 {_fmt(mx)}，最小 {_fmt(mn)}，平均 {_fmt(total / len(vals))}。',
            })
            # TopN / 占比
            if len(vals) >= 2 and total > 0:
                dim = time_col or (dims[0] if dims else None)
                order = sorted(data, key=lambda r: r.get(measure) if _is_num(r.get(measure)) else -math.inf,
                               reverse=True)
                top = order[0]
                top_v = top.get(measure)
                if _is_num(top_v) and top_v > 0:
                    share = top_v / total * 100
                    key_txt = f'{label_of(dim)}「{top.get(dim)}」' if dim else '最高项'
                    insights.append({
                        'kind': 'top', 'title': 'TopN 与占比',
                        'text': f'{key_txt}最高，{m_label}为 {_fmt(top_v)}，占总量的 {share:.1f}%。',
                    })
                if len(order) >= 3 and total > 0:
                    top3 = sum(r.get(measure) or 0 for r in order[:3] if _is_num(r.get(measure)))
                    insights.append({
                        'kind': 'share', 'title': '集中度',
                        'text': f'前 3 项合计占比 {top3 / total * 100:.1f}%，'
                                f'共 {len(order)} 项参与对比。',
                    })
            # 异常点（z-score）
            if len(vals) >= 5:
                mu, sigma = mean(vals), pstdev(vals)
                if sigma > 0:
                    outliers = [(i, v) for i, v in enumerate(vals) if abs(v - mu) > 2 * sigma]
                    if outliers:
                        idx, v = max(outliers, key=lambda x: abs(x[1] - mu))
                        row = data[idx]
                        dim = time_col or (dims[0] if dims else None)
                        key_txt = f'{label_of(dim)}「{row.get(dim)}」' if dim else f'第 {idx + 1} 项'
                        insights.append({
                            'kind': 'anomaly', 'title': '异常点',
                            'text': f'{key_txt}的{m_label}为 {_fmt(v)}，明显偏离整体均值 {_fmt(mu)}，建议重点核查。',
                        })
    # 时间趋势：环比 / 同比
    tcol = time_col
    if tcol and measure:
        rows = sorted(data, key=lambda r: _month_key(r.get(tcol)) or (0, 0))
        if len(rows) >= 2:
            changes = []
            for a, b in zip(rows, rows[1:]):
                va, vb = a.get(measure), b.get(measure)
                if _is_num(va) and _is_num(vb) and va != 0:
                    changes.append(((vb - va) / abs(va), a, b))
            if changes:
                best = max(changes, key=lambda x: x[0])
                worst = min(changes, key=lambda x: x[0])
                insights.append({
                    'kind': 'mom', 'title': '环比变化',
                    'text': f'{rows[0].get(tcol)} 至 {rows[-1].get(tcol)} 中，'
                            f'{best[1].get(tcol)}→{best[2].get(tcol)} 增幅最大（{best[0] * 100:+.1f}%），'
                            f'{worst[1].get(tcol)}→{worst[2].get(tcol)} 降幅最大（{worst[0] * 100:+.1f}%）。',
                })
        # 同比：同月跨年对比
        by_month: dict[int, dict[int, float]] = {}
        for r in rows:
            mk = _month_key(r.get(tcol))
            val = r.get(measure)
            if mk and mk[1] and _is_num(val):
                by_month.setdefault(mk[1], {})[mk[0]] = val
        yoy_parts = []
        for month, values in sorted(by_month.items()):
            years = sorted(values)
            if len(years) >= 2:
                cur, prev = values[years[-1]], values[years[-2]]
                if prev != 0:
                    yoy_parts.append(f'{month} 月同比 {(cur - prev) / abs(prev) * 100:+.1f}%')
        if yoy_parts:
            insights.append({'kind': 'yoy', 'title': '同比变化',
                             'text': '；'.join(yoy_parts[:4]) + '。'})
    return insights


def insights_text(insights: list[dict]) -> str:
    return '\n'.join(f'· {x["title"]}：{x["text"]}' for x in insights)
