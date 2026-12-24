"""指标口径与业务术语定义（语义层的简化实现）。
大模型看到这张表，才知道「核销率」「客单价」「毛利」在公司里怎么算。
对照 JimuChatBI / SuperSonic 的 semantic layer 思路，但保持轻量。
"""
import json
import re

import db
import fields

# 口径约定：除预算、核销率等与订单状态无关的指标外，金额类与订单数类指标
# 默认只统计 status='已完成' 的订单（取消/退款不计入经营结果）。
# filter 会被渲染进提示词，保证「标准答案、语义层、模型生成的 SQL」三者一致。
DONE = "orders.status = '已完成'"

METRICS = {
    "销售额": {
        "field": "orders.actual_amount",
        "agg": "SUM",
        "filter": DONE,
        "desc": ("订单实付金额之和（已扣折扣），单位元。默认只统计已完成订单，"
                 "不要用 total_amount；用户明确要求包含取消/退款时才去掉状态过滤"),
    },
    "订单量": {
        "field": "orders.id",
        "agg": "COUNT",
        "filter": DONE,
        "desc": "已完成订单的笔数；若用户要求按状态分布则不要加过滤",
    },
    "销量": {
        "field": "order_items.quantity",
        "agg": "SUM",
        "filter": DONE,
        "desc": "售出商品件数，需 JOIN orders 表并过滤已完成订单",
    },
    "客单价": {
        "field": "orders.actual_amount",
        "agg": "AVG",
        "filter": DONE,
        "desc": "已完成订单的平均实付金额，等于 销售额 / 订单量；分子分母必须是同一批订单",
    },
    "核销率": {
        "formula": "SUM(CASE WHEN coupons.status='已核销' THEN 1 ELSE 0 END)*1.0/COUNT(coupons.id)",
        "desc": "已核销券数 / 已发放券数。按渠道分析时需 JOIN activities 表",
    },
    "预算": {
        "field": "activities.budget",
        "agg": "SUM",
        "desc": "活动预算总和，单位元",
    },
    "毛利": {
        "formula": "SUM(order_items.subtotal - products.cost_price*order_items.quantity)",
        "filter": DONE,
        "desc": "销售额减成本，需 JOIN products 与 orders 表",
    },
    "品类销售额": {
        "formula": "SUM(order_items.subtotal)",
        "filter": DONE,
        "desc": ("按品类拆分销售额时用明细金额合计。订单级折扣无法分摊到单品，"
                 "所以各品类合计会略高于全公司实付销售额；不要用 orders.actual_amount "
                 "连明细，否则一笔订单会被多条明细重复累加（fan-out）"),
    },
    "折扣金额": {
        "field": "orders.discount_amount",
        "agg": "SUM",
        "filter": DONE,
        "desc": "订单优惠总额",
    },
    "发券量": {
        "field": "coupons.id",
        "agg": "COUNT",
        "desc": "已发放优惠券张数（含已领取、已核销、已过期三种状态）；核销率 = 核销数 / 发券量",
    },
    "核销数": {
        "formula": "SUM(CASE WHEN coupons.status='已核销' THEN 1 ELSE 0 END)",
        "desc": "已核销优惠券张数；可核销日期用 coupons.verify_date",
    },
    "券面额": {
        "field": "coupons.discount_amount",
        "agg": "SUM",
        "desc": "已发放优惠券的面额合计，单位元",
    },
}

DIMENSIONS = {
    "地区": "orders 无地区字段，用 stores.region（JOIN orders.store_id=stores.id）",
    "城市": "stores.city",
    "品类": "products.category，查询结果需 JOIN order_items → products",
    "商品": "products.product_name",
    "渠道": "activities.channel（分析核销率时用；取值 微信/抖音/小红书/支付宝小程序/线下门店）",
    "活动": "activities.activity_name（名称自带年月前缀，如「2024年1月夏日大促」；同名活动按渠道多次投放，需结合渠道定位到唯一一场）",
    "会员等级": "customers.member_level，取值普通/银卡/金卡/白金",
    "客户类型": "customers.customer_type，取值个人客户/企业客户",
    "门店": "stores.store_name",
    "支付方式": "orders.payment_method",
    "订单状态": "orders.status，取值已完成/已取消/已退款",
}

TERMS = {
    "近期/最近": "最近 30 天",
    "旺季": "11 月和 12 月",
    "淡季": "1 月和 2 月",
    "VIP客户": "customers.member_level IN ('金卡','白金')",
    "同比": "与去年同一时期对比",
    "环比": "与上一个相邻月份对比",
    "top": "按指标降序排列后取前 N 条",
}

# 默认别名：用户换一种说法提问时，口径溯源与提示词仍能命中同一口径。
# 只收录业务里常用、且不会把不相关词误判成该口径的说法；管理端可为每个口径继续增删。
DEFAULT_ALIASES = {
    ("metric", "销售额"): ["营收", "销售收入", "成交额", "销售金额", "GMV"],
    ("metric", "订单量"): ["订单数", "订单笔数"],
    ("metric", "销量"): ["销售数量", "售出件数", "商品销量"],
    ("metric", "客单价"): ["平均客单价", "AOV"],
    ("metric", "核销率"): ["核销比例", "券核销率"],
    ("metric", "预算"): ["活动预算"],
    ("metric", "毛利"): ["毛利润", "毛利额"],
    ("metric", "品类销售额"): ["品类销售", "分类销售额"],
    ("metric", "折扣金额"): ["优惠金额", "优惠总额", "折扣总额"],
    ("metric", "发券量"): ["发券数", "发券数量", "发券张数"],
    ("metric", "核销数"): ["核销张数", "已核销数"],
    ("metric", "券面额"): ["券面金额", "优惠券面额"],
    ("dimension", "地区"): ["大区", "区域"],
    ("dimension", "城市"): ["所在城市"],
    ("dimension", "品类"): ["商品品类", "商品分类", "产品类别"],
    ("dimension", "商品"): ["商品名称", "产品"],
    ("dimension", "渠道"): ["投放渠道"],
    ("dimension", "活动"): ["活动名称", "营销活动"],
    ("dimension", "会员等级"): ["会员级别"],
    ("dimension", "客户类型"): ["客户类别"],
    ("dimension", "门店"): ["门店名称", "店铺"],
    ("dimension", "支付方式"): ["付款方式", "支付渠道"],
    ("term", "近期/最近"): ["最近", "近期"],
    ("term", "旺季"): ["销售旺季"],
    ("term", "淡季"): ["销售淡季"],
    ("term", "VIP客户"): ["VIP", "高端客户"],
    ("term", "同比"): ["同比增长", "年同比"],
    ("term", "环比"): ["环比增长", "月环比"],
    ("term", "top"): ["前N", "前几", "TopN", "排名前"],
}


def default_aliases() -> dict[tuple[str, str], list[str]]:
    """内置口径的默认别名（seed 与老库补齐共用）。"""
    return {k: list(v) for k, v in DEFAULT_ALIASES.items()}


# 表结构定义（单一数据源）
TABLE_SCHEMAS = {
    'stores': 'stores(id, store_name, region, city, store_level)',
    'employees': 'employees(id, name, store_id, role)',
    'customers': 'customers(id, customer_name, customer_type, member_level, city, register_date)',
    'products': 'products(id, product_name, category, unit_price, cost_price)',
    'activities': 'activities(id, activity_name, channel, start_date, end_date, budget)',
    'coupons': 'coupons(id, activity_id, customer_id, store_id, receive_date, verify_date, status, discount_amount)',
    'orders': 'orders(id, order_no, order_date, customer_id, store_id, employee_id, total_amount, discount_amount, actual_amount, status, payment_method)',
    'order_items': 'order_items(id, order_id, product_id, quantity, unit_price, subtotal)',
}

JOINS = [
    '- orders.customer_id = customers.id',
    '- orders.store_id = stores.id',
    '- orders.employee_id = employees.id',
    '- order_items.order_id = orders.id',
    '- order_items.product_id = products.id',
    '- coupons.activity_id = activities.id',
    '- coupons.customer_id = customers.id',
    '- coupons.store_id = stores.id',
]

# 业务关键词 → 相关表（用于表结构裁剪）
TABLE_KEYWORDS = {
    'orders': ['订单', '销售额', '实付', '金额', '支付', '订单量', '客单价', '月', '日期', '趋势', '渠道销售'],
    'order_items': ['销量', '明细', '商品销售', '品类', '毛利', '成本', '件数'],
    'customers': ['客户', '会员', 'vip', '注册', '客户类型', '白金', '金卡'],
    'products': ['商品', '品类', '单价', '成本', '毛利', '产品'],
    'activities': ['活动', '预算', '渠道核销', '营销', '活动名称'],
    'coupons': ['券', '核销', '领券', '优惠'],
    'stores': ['门店', '地区', '城市', '区域'],
    'employees': ['员工', '店员', '医生', '职员'],
}

# 这些表几乎任何业务查询都可能用到，始终保留
CORE_TABLES = {'orders'}


def _dynamic_semantics():
    """优先读取数据库中的语义层（可在线维护）；未初始化时回退到内置默认值。"""
    try:
        import semantic_store
        metrics = semantic_store.metrics_map()
        dims = semantic_store.dimensions_map()
        terms = semantic_store.terms_map()
        if metrics or dims or terms:
            return metrics, dims, terms
    except Exception:
        pass
    metrics = {}
    for k, v in METRICS.items():
        metrics[k] = {
            'expr': (v.get('formula') or (f"{v['agg']}({v['field']})" if v.get('field') and v.get('agg')
                                          else v.get('field', ''))),
            'filter': v.get('filter', ''), 'desc': v.get('desc', ''),
            'aliases': list(DEFAULT_ALIASES.get(('metric', k), [])),
        }
    return metrics, dict(DIMENSIONS), dict(TERMS)


def _columns_of(table: str) -> list[str]:
    """从 TABLE_SCHEMAS 的 ``table(c1, c2)`` 形式解析列名。"""
    schema = TABLE_SCHEMAS.get(table, '')
    if '(' not in schema or ')' not in schema:
        return []
    return [c.strip() for c in schema[schema.index('(') + 1:schema.rindex(')')].split(',')]


def _select_tables(question: str, allowed_tables: list[str] | None = None) -> list[str]:
    """按问题关键词选表；命中不到时退回全部表，保证不漏。"""
    if allowed_tables is not None:
        allowed = set(allowed_tables)
    else:
        allowed = set(TABLE_SCHEMAS)
    if not question:
        return [t for t in TABLE_SCHEMAS if t in allowed]
    q = question.lower()
    selected = set(CORE_TABLES)
    for table, keywords in TABLE_KEYWORDS.items():
        if any(k in q for k in keywords):
            selected.add(table)
    # 核销率/品类等需要 JOIN，补上关联表
    if 'coupons' in selected or '活动' in q:
        selected.add('activities')
    if 'order_items' in selected or '毛利' in q:
        selected.add('products')
    if '地区' in q or '城市' in q or '门店' in q:
        selected.add('stores')
    return [t for t in TABLE_SCHEMAS if t in selected and t in allowed]


def _build_schema(tables: list[str]) -> str:
    # 方言提示必须跟着实际后端走：切到 MySQL 后模型仍写 strftime/date('now') 会直接报错
    mysql = db.is_mysql()
    if mysql:
        dialect = ("方言约定：日期用 DATE_FORMAT(col,'%Y-%m') / YEAR(col) / CURDATE()，"
                   "不要用 SQLite 的 strftime、date('now')；标识符如需引用用反引号。")
        backend = 'MySQL 8.0'
    else:
        dialect = ("方言约定：日期用 strftime('%Y-%m', col) / substr(col,1,7) / date('now')，"
                   "不要用 MySQL 的 DATE_FORMAT、CURDATE()。")
        backend = 'SQLite'
    metrics, dims, terms = _dynamic_semantics()
    lines = [
        f"数据库为 {backend}，当前问题相关表 {len(tables)} 张。只允许 SELECT，禁止任何 DML/DDL。",
        dialect,
        "",
        "表结构（括号内为字段中文含义）：",
    ]
    # 字段说明直接内联到表结构行，模型不必翻到别的段落对照
    lines.extend(fields.inline_schema_line(t, _columns_of(t)) for t in tables)
    lines.extend(["", "已验证的关联关系（只能使用这些 JOIN）："])
    table_set = set(tables)
    for join in JOINS:
        if any(join.find(f'{t}.') >= 0 for t in table_set):
            lines.append(join)
    lines.extend(["", "业务指标口径（用户提到这些词时严格按此计算）："])
    for name, meta in metrics.items():
        expr = meta.get('expr') or ''
        if meta.get('filter'):
            expr = f"{expr}，筛选条件 {meta['filter']}"
        alias_txt = ''
        if meta.get('aliases'):
            alias_txt = '（别名：' + '、'.join(meta['aliases']) + '）'
        lines.append(f"- {name}：{expr}。{meta.get('desc', '')}{alias_txt}")
    lines.append("")
    lines.append("业务维度与术语：")
    for name, desc in dims.items():
        lines.append(f"- {name}：{desc}")
    for name, desc in terms.items():
        lines.append(f"- {name}：{desc}")
    return '\n'.join(lines)


def schema_text(question: str | None = None,
                allowed_tables: list[str] | None = None) -> str:
    """生成给大模型看的库结构说明。

    question 为空时返回完整 8 张表（兼容旧调用与评测脚本）；
    传入问题时按关键词裁剪，减少提示词长度。
    """
    tables = _select_tables(question, allowed_tables) if question else list(TABLE_SCHEMAS)
    if allowed_tables is not None:
        tables = [t for t in tables if t in set(allowed_tables)]
    return _build_schema(tables)


def selected_tables(question: str) -> list[str]:
    """暴露给评测：查看裁剪结果。"""
    return _select_tables(question)


def trace(question: str, allowed_tables: list[str] | None = None) -> dict:
    """口径命中溯源：本次问题命中了哪些指标口径、维度、术语与数据表。"""
    metrics, dims, terms = _dynamic_semantics()
    q = question or ''
    hit_metrics, hit_dims, hit_terms = [], [], []
    for name, meta in metrics.items():
        aliases = meta.get('aliases') or []
        if name in q or any(a in q for a in aliases):
            hit_metrics.append({'name': name, 'expr': meta.get('expr', ''),
                                'filter': meta.get('filter', ''),
                                'matched_by': 'name' if name in q else 'alias'})
    for name in dims:
        if name in q or any(a in q for a in _aliases_of(name)):
            hit_dims.append({'name': name, 'desc': dims[name]})
    for name in terms:
        if name in q or any(a in q for a in _aliases_of(name)):
            hit_terms.append({'name': name, 'desc': terms[name]})
    return {'metrics': hit_metrics, 'dimensions': hit_dims, 'terms': hit_terms,
            'tables': _select_tables(question, allowed_tables) if question else []}


def _aliases_of(name: str) -> list[str]:
    try:
        import semantic_store
        return [a for a, target in semantic_store.aliases_map().items() if target == name]
    except Exception:
        return []


TABLE_LABELS = {
    'orders': '订单表', 'order_items': '订单明细表', 'customers': '客户表',
    'products': '商品表', 'stores': '门店表', 'employees': '员工表',
    'activities': '活动表', 'coupons': '优惠券表',
}


def coverage(include_unpublished: bool = False) -> dict:
    """语义层覆盖率：字段是否「有说明」「被口径引用」，以及口径条目本身的完整度。

    - 字段有说明：fields.FIELD_NOTES 为该表该列写了中文含义（会随表结构进入提示词）
    - 字段被引用：某个已发布的指标 / 维度 / 术语在表达式、筛选条件或说明里点名了 table.column
    - 字段已覆盖：以上二者满足其一；缺口 = 既没说明也没被引用
    """
    try:
        import semantic_store
        items = semantic_store.list_items(include_unpublished=include_unpublished)
        source = 'db'
    except Exception:
        # 元库不可用时退回内置定义，至少保证口径数量正确
        metrics, dims, terms = _dynamic_semantics()
        items = []
        for name, meta in metrics.items():
            items.append({'kind': 'metric', 'name': name, 'expr': meta.get('expr', ''),
                          'filter_sql': meta.get('filter', ''), 'desc': meta.get('desc', ''),
                          'aliases': meta.get('aliases') or [], 'status': 'published'})
        for name, desc in dims.items():
            items.append({'kind': 'dimension', 'name': name, 'expr': '', 'filter_sql': '',
                          'desc': desc, 'aliases': [], 'status': 'published'})
        for name, desc in terms.items():
            items.append({'kind': 'term', 'name': name, 'expr': '', 'filter_sql': '',
                          'desc': desc, 'aliases': [], 'status': 'published'})
        source = 'memory'
    kind_label = {'metric': '指标', 'dimension': '维度', 'term': '术语'}
    published = [it for it in items if it.get('status') == 'published']
    # 只有已发布的条目会进入提示词，这里也只按它们统计引用
    texts = []
    for it in published:
        blob = ' '.join([it.get('expr') or '', it.get('filter_sql') or '',
                         it.get('desc') or '', ' '.join(it.get('aliases') or [])])
        texts.append((it['kind'], it['name'], blob))

    tables = []
    gaps = []
    totals = {'total': 0, 'documented': 0, 'referenced': 0, 'covered': 0}
    for table in TABLE_SCHEMAS:
        cols = []
        for col in _columns_of(table):
            note = fields.field_note(table, col)
            pat = re.compile(rf'(?<![A-Za-z0-9_]){re.escape(table)}\.{re.escape(col)}(?![A-Za-z0-9_])')
            refs = [{'kind': k, 'kind_label': kind_label[k], 'name': nm}
                    for k, nm, blob in texts if pat.search(blob)]
            covered = bool(note) or bool(refs)
            cols.append({'name': col, 'note': note, 'documented': bool(note),
                         'referenced': bool(refs), 'references': refs, 'covered': covered})
            if not covered:
                gaps.append({'table': table, 'label': TABLE_LABELS.get(table, table),
                             'column': col})
        t_stat = {'table': table, 'label': TABLE_LABELS.get(table, table),
                  'total': len(cols),
                  'documented': sum(1 for c in cols if c['documented']),
                  'referenced': sum(1 for c in cols if c['referenced']),
                  'covered': sum(1 for c in cols if c['covered']),
                  'columns': cols}
        tables.append(t_stat)
        for k in totals:
            totals[k] += t_stat[k]

    def _rate(n: int, d: int) -> float:
        return round(n / d, 4) if d else 0.0

    by_kind = {k: sum(1 for it in published if it['kind'] == k) for k in kind_label}
    aliased = sum(1 for it in published if it.get('aliases'))
    summary = {
        'source': source,
        'tables': len(tables),
        'columns_total': totals['total'],
        'columns_documented': totals['documented'],
        'columns_referenced': totals['referenced'],
        'columns_covered': totals['covered'],
        'columns_gap': len(gaps),
        'document_rate': _rate(totals['documented'], totals['total']),
        'reference_rate': _rate(totals['referenced'], totals['total']),
        'cover_rate': _rate(totals['covered'], totals['total']),
        'items_total': len(published),
        'items_aliased': aliased,
        'alias_rate': _rate(aliased, len(published)),
        'metrics': by_kind.get('metric', 0),
        'dimensions': by_kind.get('dimension', 0),
        'terms': by_kind.get('term', 0),
        'prompt_chars': len(schema_text()),
        'prompt_chars_pruned': len(schema_text('2025年各地区的销售额排名')),
    }
    return {'summary': summary, 'tables': tables, 'gaps': gaps}


if __name__ == '__main__':
    print(schema_text())
