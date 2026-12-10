"""字段名中文映射：一处定义，图表与表格共用。

模型生成的 SQL 常用英文别名（verify_rate、activity_name、v、cnt 等），
直接显示在图表/表格里对业务人员不友好。这里统一映射成中文。
"""
import re

FIELD_LABELS = {
    # 业务字段
    'id': '编号', 'order_id': '订单编号', 'customer_id': '客户编号',
    'product_id': '商品编号', 'store_id': '门店编号', 'activity_id': '活动编号',
    'employee_id': '员工编号', 'employee_name': '员工', 'order_no': '订单号',
    'order_date': '订单日期', 'receive_date': '领券日期', 'verify_date': '核销日期',
    'register_date': '注册日期', 'start_date': '开始日期', 'end_date': '结束日期',
    'store_name': '门店名称', 'store_level': '门店等级',
    'customer_name': '客户名称', 'customer_type': '客户类型', 'member_level': '会员等级',
    'product_name': '商品名称', 'category': '品类', 'unit_price': '单价',
    'cost_price': '成本价', 'subtotal': '小计', 'quantity': '销量',
    'activity_name': '活动名称', 'channel': '渠道', 'budget': '预算',
    'status': '状态', 'discount_amount': '优惠金额', 'total_amount': '标价金额',
    'actual_amount': '实付金额', 'payment_method': '支付方式',
    'role': '角色', 'name': '姓名', 'region': '地区', 'city': '城市',
    'gender': '性别', 'month': '月份', 'year': '年份', 'date': '日期',
    # 常见聚合别名
    'verify_rate': '核销率', 'sales_amount': '销售额', 'sales': '销售额',
    'total_sales': '销售总额', 'total_amount_sum': '销售总额',
    'avg_amount': '平均金额', 'avg_order': '平均订单金额', 'customer_price': '客单价',
    # 模型偏向自造语义化别名（avg_order_value 之类），这几个出现频率最高，直接给中文
    'avg_order_value': '客单价', 'avg_price': '均价', 'avg_quantity': '平均销量',
    'total_quantity': '销量', 'order_quantity': '销量', 'gmv': '成交总额',
    'verify_count': '核销数', 'receive_count': '发券数', 'coupon_count': '发券数',
    'gross_profit': '毛利', 'profit': '利润', 'cost': '成本',
    'order_count': '订单数', 'cnt': '数量', 'count': '数量', 'n': '数量',
    'total': '合计', 'value': '数值', 'v': '数值', 'num': '数量',
    'rate': '比率', 'ratio': '占比', 'avg': '平均值', 'sum': '合计',
    'max': '最大值', 'min': '最小值', 'revenue': '营收',
    'growth': '增长率', 'yoy': '同比增长', 'mom': '环比增长',
    'active_customers': '活跃客户数', 'customer_count': '客户数',
}

# 按优先级匹配的后缀（针对 SUM(x) AS x_sum 这类别名）
_SUFFIXES = [('_sum', '合计'), ('_count', '数量'), ('_avg', '平均'),
             ('_rate', '率'), ('_max', '最大'), ('_min', '最小')]

# 模型常直接写 SUM(orders.actual_amount) 而不加别名，这里按指标口径还原成业务名，
# 避免结果表头出现 "SUM(orders.actual_amount)" 这种函数表达式。
_MEASURES = {
    'orders.actual_amount': '销售额',
    'order_items.quantity': '销量',
    # 明细小计的合计就是销售额。写成「明细销售额」也能懂，但单值卡上只剩这一个词，
    # 「销售额」比「小计合计」更像业务口径
    'order_items.subtotal': '销售额',
    # 模型爱把 order_items 简写成 oi / o，别名不映射就会拼出「小计合计」这种
    # 同义反复的名字（FIELD_LABELS['subtotal'] = 小计，再 + AGG_NAMES['sum'] = 合计）
    'oi.subtotal': '销售额',
    'o.subtotal': '销售额',
    'orders.id': '订单量',
    'activities.budget': '预算',
    'orders.discount_amount': '折扣金额',
}
_AVG_MEASURES = {'orders.actual_amount': '客单价'}

AGG_NAMES = {'sum': '合计', 'avg': '平均值', 'count': '数量', 'max': '最大值', 'min': '最小值'}

# 模型自造的组合别名（sales_pct、category_sales、total_verify_count…）字典里没有，
# 逐词素翻译一遍总比把 snake_case 原样丢到界面上强。
_TOKENS = {
    'sales': '销售额', 'sale': '销售额', 'amount': '金额', 'amt': '金额',
    'pct': '占比', 'percent': '占比', 'ratio': '占比', 'rate': '率',
    'total': '总', 'sum': '合计', 'avg': '平均', 'mean': '平均',
    'count': '数量', 'cnt': '数量', 'qty': '数量', 'quantity': '数量',
    'num': '数量', 'max': '最大', 'min': '最小', 'diff': '差值',
    'category': '品类', 'cat': '品类', 'product': '商品', 'store': '门店',
    'customer': '客户', 'employee': '员工', 'activity': '活动',
    'month': '月份', 'year': '年份', 'day': '日期', 'date': '日期',
    'region': '地区', 'city': '城市', 'channel': '渠道', 'status': '状态',
    'revenue': '营收', 'profit': '利润', 'cost': '成本', 'price': '价格',
    'order': '订单', 'value': '值', 'level': '等级', 'name': '名称',
    'verify': '核销', 'receive': '发券', 'coupon': '优惠券', 'budget': '预算',
    'gmv': '成交总额', 'aov': '客单价', 'growth': '增长',
}
_TOKEN_RE = re.compile(r'^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$')


def _tokenize_label(key: str):
    """sales_pct → 销售额占比；任一词素不认识就放弃，避免拼出半中半英的怪名字。"""
    if not _TOKEN_RE.match(key):
        return None
    parts, unknown = [], 0
    for tok in key.split('_'):
        if tok.isdigit():
            continue
        zh = _TOKENS.get(tok) or FIELD_LABELS.get(tok)
        if zh is None:
            unknown += 1
            parts.append(tok)
        else:
            parts.append(zh)
    if unknown or not parts:
        return None
    return ''.join(parts)
_AGG_RE = re.compile(r'^(sum|avg|count|max|min)\s*\(\s*(?:(\w+)\.)?(\w+)\s*\)$')
_ROUND_RE = re.compile(r'^round\s*\(\s*(.+?)\s*(?:,\s*\d+\s*)?\)$')


def label_of(col: str) -> str:
    """把字段名转成中文显示名；未知字段原样返回，不强行翻译。"""
    if not isinstance(col, str):
        return str(col)
    key = col.strip().lower()
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    # ROUND(SUM(x), 2) 这类外壳直接剥掉，按里面的聚合表达式取名
    m = _ROUND_RE.match(key)
    if m:
        return label_of(m.group(1))
    # COUNT(DISTINCT x) 标出去重，避免和普通计数混淆
    m = re.match(r'^count\s*\(\s*distinct\s+(?:(\w+)\.)?(\w+)\s*\)$', key)
    if m:
        full = f'{m.group(1)}.{m.group(2)}' if m.group(1) else m.group(2)
        base = _MEASURES.get(full) or FIELD_LABELS.get(m.group(2), m.group(2)) + '数量'
        return base + '（去重）'
    m = _AGG_RE.match(key)
    if m:
        agg, table, col = m.group(1), m.group(2), m.group(3)
        full = f'{table}.{col}' if table else col
        if agg == 'avg' and full in _AVG_MEASURES:
            return _AVG_MEASURES[full]
        if agg in ('sum', 'count') and full in _MEASURES:
            return _MEASURES[full]
        inner = FIELD_LABELS.get(col, col)
        suffix = AGG_NAMES[agg]
        # 中文名已含该后缀（如「平均金额」+「平均」）就不重复拼接
        return inner if inner.endswith(suffix) else inner + suffix
    for suffix, name in _SUFFIXES:
        if key.endswith(suffix):
            stem = key[:-len(suffix)]
            base = FIELD_LABELS.get(stem) or _tokenize_label(stem) or stem
            return base + name
    # 字典里没有的自造组合别名（sales_pct / category_sales）逐词素翻译
    guess = _tokenize_label(key)
    if guess:
        return guess
    return col


def column_labels(columns: list) -> dict:
    """给前端表格表头用的映射：{原字段名: 中文名}。"""
    return {c: label_of(c) for c in columns}


if __name__ == '__main__':
    for c in ['verify_rate', 'activity_name', ' SUM(actual_amount) ', 'sales_sum', 'unknown_col']:
        print(c, '->', label_of(c))
