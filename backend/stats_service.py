"""统计与语义层展示服务：从数据库/语义定义生成概览页所需数据。"""
from typing import Any

import db
from semantic import DIMENSIONS, METRICS, TERMS

TRACKED_TABLES = ('orders', 'order_items', 'customers', 'products',
                  'coupons', 'activities', 'stores', 'employees')


def overview() -> dict[str, Any]:
    """业务库实时统计，避免前端写死数字。"""
    counts = {t: db.fetchone(f'SELECT COUNT(*) FROM `{t}`')[0] for t in TRACKED_TABLES}
    date_range = db.fetchone('SELECT MIN(order_date), MAX(order_date) FROM orders')
    result = {**counts, 'date_start': date_range[0], 'date_end': date_range[1]}
    result['db_label'] = db.db_label()
    # 经营核心指标：口径与语义层一致——销售额/客单价只统计已完成订单；核销率=已核销/已发放
    try:
        sales, paid = db.fetchone(
            "SELECT COALESCE(SUM(actual_amount), 0), COUNT(*) FROM orders WHERE status='已完成'")
        total_coupons, used = db.fetchone(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN status='已核销' THEN 1 ELSE 0 END), 0) FROM coupons")
        result['kpis'] = {
            'sales': round(float(sales or 0), 2),
            'paid_orders': int(paid or 0),
            'avg_order': round(float(sales) / paid, 2) if paid else 0,
            'coupon_rate': round(float(used) / total_coupons, 4) if total_coupons else 0,
            'coupon_total': int(total_coupons or 0),
            'coupon_used': int(used or 0),
        }
    except Exception:
        result['kpis'] = {}
    return result


def data_range() -> tuple[str, str]:
    """业务数据的实际时间范围（查空时给用户提示用）。"""
    row = db.fetchone('SELECT MIN(order_date), MAX(order_date) FROM orders')
    return (str(row[0] or ''), str(row[1] or ''))


def _metric_expr(meta: dict) -> str:
    """把指标定义转成可读表达式。"""
    if meta.get('formula'):
        return meta['formula']
    if meta.get('field') and meta.get('agg'):
        return f"{meta['agg']}({meta['field']})"
    return meta.get('field', '')


def semantics(include_unpublished: bool = False) -> dict[str, list[dict[str, str]]]:
    """语义层定义，供前端指标口径页展示与管理（数据库持久化，默认只返回已发布）。"""
    try:
        import semantic_store
        items = semantic_store.list_items(include_unpublished=include_unpublished)
        metrics, dims, terms = [], [], []
        for it in items:
            if it['kind'] == 'metric':
                metrics.append({'id': it['id'], 'name': it['name'],
                                'expr': it['expr'], 'filter': it['filter_sql'],
                                'desc': it['desc'], 'aliases': it['aliases'],
                                'status': it['status'], 'version': it['version'],
                                'updated_by': it['updated_by'], 'updated_at': it['updated_at']})
            elif it['kind'] == 'dimension':
                dims.append({'id': it['id'], 'name': it['name'], 'desc': it['desc'],
                             'aliases': it['aliases'], 'status': it['status'],
                             'version': it['version'], 'updated_by': it['updated_by'],
                             'updated_at': it['updated_at']})
            else:
                terms.append({'id': it['id'], 'name': it['name'], 'desc': it['desc'],
                              'aliases': it['aliases'], 'status': it['status'],
                              'version': it['version'], 'updated_by': it['updated_by'],
                              'updated_at': it['updated_at']})
        return {'metrics': metrics, 'dimensions': dims, 'terms': terms}
    except Exception:
        return {
            'metrics': [
                {'name': k, 'expr': _metric_expr(v), 'desc': v.get('desc', '')}
                for k, v in METRICS.items()
            ],
            'dimensions': [{'name': k, 'desc': v} for k, v in DIMENSIONS.items()],
            'terms': [{'name': k, 'desc': v} for k, v in TERMS.items()],
        }
