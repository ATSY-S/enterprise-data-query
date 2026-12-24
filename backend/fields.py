"""业务表字段级语义说明（表名限定，单一来源）。

同一列名在不同表含义不同（如 coupons.status 是券状态，orders.status 是订单状态；
customers.city 是客户所在城市，stores.city 是门店所在城市），所以这里一律用
``table.column`` 做键，避免按裸列名查表时张冠李戴。

三处消费：
- ``semantic._build_schema``：拼进提示词的「字段说明」，让模型识别未进入指标口径的字段；
- ``import_service.data_dictionary``：数据源管理的字段字典；
- ``import_service.template_tips``：导入模板表头的填写说明。
"""
from typing import Any

FIELD_NOTES: dict[str, dict[str, str]] = {
    'stores': {
        'id': '门店编号',
        'store_name': '门店名称',
        'region': '门店所在大区：华东/华南/华北/西南/华中',
        'city': '门店所在城市（与客户注册城市 customers.city 不同）',
        'store_level': '门店等级：旗舰/标准',
    },
    'employees': {
        'id': '员工编号',
        'name': '员工姓名',
        'store_id': '所属门店编号（stores.id）',
        'role': '岗位：店长/收银员/销售顾问',
    },
    'customers': {
        'id': '客户编号',
        'customer_name': '客户名称',
        'customer_type': '客户类型：个人客户/企业客户',
        'member_level': '会员等级：普通/银卡/金卡/白金',
        'city': '客户注册城市（不是下单门店所在城市）',
        'register_date': '注册日期 YYYY-MM-DD',
    },
    'products': {
        'id': '商品编号',
        'product_name': '商品名称',
        'category': '商品品类：家居/服装/电子产品/食品',
        'unit_price': '商品标价（元）',
        'cost_price': '商品成本价（元），毛利计算用',
    },
    'activities': {
        'id': '活动编号',
        'activity_name': '活动名称，形如「2024年1月夏日大促」（自带年月前缀，不是「夏日大促」）；同名活动可按不同渠道多次投放',
        'channel': '投放渠道：微信/抖音/小红书/支付宝小程序/线下门店',
        'start_date': '活动开始日期',
        'end_date': '活动结束日期',
        'budget': '活动预算（元）',
    },
    'coupons': {
        'id': '优惠券编号',
        'activity_id': '所属活动编号（activities.id，须已存在）',
        'customer_id': '领券客户编号（customers.id，须已存在）',
        'store_id': '领券 / 核销门店编号（stores.id，须已存在）',
        'receive_date': '领券日期 YYYY-MM-DD',
        'verify_date': '核销日期 YYYY-MM-DD，未核销时为空',
        'status': '券状态：已领取/已核销/已过期（注意不是订单状态）',
        'discount_amount': '券面额（元）',
    },
    'orders': {
        'id': '订单编号',
        'order_no': '订单号（业务单号，唯一）',
        'order_date': '下单日期 YYYY-MM-DD',
        'customer_id': '下单客户编号（customers.id，须已存在）',
        'store_id': '下单门店编号（stores.id，须已存在）',
        'employee_id': '经手员工编号（employees.id，须已存在）',
        'total_amount': '订单原价总额（折扣前，元）',
        'discount_amount': '订单优惠金额（元）',
        'actual_amount': '订单实付金额（折扣后，元；销售额、客单价用此字段）',
        'status': '订单状态：已完成/已取消/已退款',
        'payment_method': '支付方式：微信支付/支付宝/银行卡/现金',
    },
    'order_items': {
        'id': '明细编号',
        'order_id': '所属订单编号（orders.id，须已存在）',
        'product_id': '商品编号（products.id，须已存在）',
        'quantity': '购买件数（整数）',
        'unit_price': '成交单价（元/件，非商品标价）',
        'subtotal': '明细小计（quantity × unit_price，元）',
    },
}


def field_notes(table: str) -> dict[str, str]:
    """某张表的全部字段说明。"""
    return FIELD_NOTES.get(table, {})


def field_note(table: str, column: str) -> str:
    """取 ``table.column`` 的说明；未定义返回空串。"""
    return FIELD_NOTES.get(table, {}).get(column, '')


def inline_schema_line(table: str, columns: list[str]) -> str:
    """把字段说明拼进表结构行：``orders(id 订单编号, status 订单状态…)``。

    说明里的中文标点已压缩为全角括号备注，保持提示词紧凑。
    """
    notes = FIELD_NOTES.get(table, {})
    parts = []
    for col in columns:
        n = notes.get(col, '')
        parts.append(f'{col} {n}' if n else col)
    return f'{table}({", ".join(parts)})'


def notes_text(tables: list[str]) -> str:
    """调试 / 覆盖率接口用：逐表输出字段说明。"""
    out = []
    for t in tables:
        for col, note in FIELD_NOTES.get(t, {}).items():
            out.append(f'{t}.{col}：{note}')
    return '\n'.join(out)


def summary() -> dict[str, Any]:
    tables = {t: len(cols) for t, cols in FIELD_NOTES.items()}
    return {'tables': len(tables), 'columns': sum(tables.values())}
