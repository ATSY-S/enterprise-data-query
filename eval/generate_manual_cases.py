"""补充人工构造的确定性评测题（用于把评测集扩到 100 题以上）。

从业务库真实数据计算标准答案，覆盖按月份/品类/地区/支付方式/门店/活动等场景。
运行：python eval/generate_manual_cases.py
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'data' / 'enterprise.db'


def main():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    cases = []
    n = 0

    def add(cat, question, sql, params=()):
        nonlocal n
        row = cur.execute(sql, params).fetchall()
        if row:
            n += 1
            cases.append({
                'id': f'm{n:03d}', 'category': cat, 'question': question,
                'oracle_sql': sql, 'params': list(params),
                'expected': [list(r) for r in row],
            })

    # 1) 月份 × 品类销售额（12 题）
    for m in range(1, 13):
        ym = f'2025-{m:02d}'
        add('分组分析',
            f'2025年{m}月各品类的销售额从高到低分别是多少？',
            "SELECT p.category, ROUND(SUM(oi.subtotal),2) AS v FROM order_items oi "
            "JOIN products p ON oi.product_id=p.id JOIN orders o ON oi.order_id=o.id "
            "WHERE o.status='已完成' AND substr(o.order_date,1,7)=? "
            "GROUP BY p.category ORDER BY v DESC", (ym,))

    # 2) 月份 × 地区销售额（12 题）
    for m in range(1, 13):
        ym = f'2025-{m:02d}'
        add('多表关联',
            f'2025年{m}月各地区的销售额分别是多少？',
            "SELECT s.region, ROUND(SUM(o.actual_amount),2) AS v FROM orders o "
            "JOIN stores s ON o.store_id=s.id WHERE o.status='已完成' AND substr(o.order_date,1,7)=? "
            "GROUP BY s.region ORDER BY v DESC", (ym,))

    # 3) 支付方式订单量（4 题）
    for pay, in cur.execute("SELECT DISTINCT payment_method FROM orders WHERE payment_method IS NOT NULL ORDER BY payment_method").fetchall():
        add('基础筛选',
            f'2025年使用{pay}支付的已完成订单有多少笔？',
            "SELECT COUNT(*) FROM orders WHERE status='已完成' AND payment_method=? "
            "AND substr(order_date,1,4)='2025'", (pay,))

    # 4) 门店 2025 订单量（12 题）
    for sid, name in cur.execute("SELECT id, store_name FROM stores ORDER BY id LIMIT 12").fetchall():
        add('基础筛选',
            f'{name}2025年的已完成订单量是多少？',
            "SELECT COUNT(*) FROM orders WHERE store_id=? AND status='已完成' "
            "AND substr(order_date,1,4)='2025'", (sid,))

    # 5) 活动核销率（最多 12 题）。同名活动会按渠道投放多个（如 2024年1月夏日大促 有微信/抖音两场），
    #    问题必须带渠道限定，否则同一句话对应两个不同答案，评测无法判定对错。
    for aid, name, channel in cur.execute(
            "SELECT id, activity_name, channel FROM activities ORDER BY id LIMIT 12").fetchall():
        add('业务指标',
            f'{name}（{channel}渠道）的核销率是多少？',
            "SELECT ROUND(SUM(CASE WHEN status='已核销' THEN 1 ELSE 0 END)*1.0/COUNT(id), 4) "
            "FROM coupons WHERE activity_id=?", (aid,))

    # 6) 会员等级客户数（4 题）
    for level, in cur.execute("SELECT DISTINCT member_level FROM customers ORDER BY member_level").fetchall():
        add('分组分析',
            f'会员等级为{level}的客户有多少位？',
            'SELECT COUNT(*) FROM customers WHERE member_level=?', (level,))

    # 7) 年度总订单量（2 题）
    for y in (2024, 2025):
        add('聚合统计',
            f'{y}年的已完成订单总量是多少？',
            "SELECT COUNT(*) FROM orders WHERE status='已完成' AND substr(order_date,1,4)=?", (str(y),))

    conn.close()
    out = {'generated_at': '2026-12-23', 'count': len(cases), 'cases': cases}
    path = ROOT / 'eval' / 'cases_manual.json'
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'生成 {len(cases)} 题 -> {path}')


if __name__ == '__main__':
    main()
