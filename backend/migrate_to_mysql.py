"""数据迁移：SQLite → MySQL。

把 8 张业务表从 SQLite 迁到 MySQL，保留数据。
运行前需：
1. MySQL 服务已启动，且 .env 中的 MYSQL_USER/MYSQL_PASSWORD 可连接
2. pip install pymysql（已写入 requirements.txt）
3. 在 .env 中配置 DB_TYPE=mysql 及 MySQL 连接参数

用法：
    python backend/migrate_to_mysql.py             # 迁移全部表
    python backend/migrate_to_mysql.py --dry-run   # 只统计源库行数，不连 MySQL
    python backend/migrate_to_mysql.py --check     # 只检查连接与建库
"""
import argparse
import sqlite3
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backend'))
import config
from config import DATABASE_PATH

MYSQL = {
    'host': config.settings.mysql_host,
    'port': config.settings.mysql_port,
    'user': config.settings.mysql_user,
    'password': config.settings.mysql_password,
    'charset': 'utf8mb4',
}
DATABASE = config.settings.mysql_database

TABLES = ['stores', 'employees', 'customers', 'products', 'activities',
          'coupons', 'orders', 'order_items']

# MySQL 建表语句（对应 SQLite 结构，用 InnoDB + utf8mb4）
DDL = {
    'stores': '''CREATE TABLE IF NOT EXISTS stores (
        id INT PRIMARY KEY, store_name VARCHAR(100), region VARCHAR(50),
        city VARCHAR(50), store_level VARCHAR(20)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'employees': '''CREATE TABLE IF NOT EXISTS employees (
        id INT PRIMARY KEY, name VARCHAR(100), store_id INT, role VARCHAR(50)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'customers': '''CREATE TABLE IF NOT EXISTS customers (
        id INT PRIMARY KEY, customer_name VARCHAR(100), customer_type VARCHAR(50),
        member_level VARCHAR(20), city VARCHAR(50), register_date VARCHAR(20)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'products': '''CREATE TABLE IF NOT EXISTS products (
        id INT PRIMARY KEY, product_name VARCHAR(100), category VARCHAR(50),
        unit_price DECIMAL(12,2), cost_price DECIMAL(12,2)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'activities': '''CREATE TABLE IF NOT EXISTS activities (
        id INT PRIMARY KEY, activity_name VARCHAR(150), channel VARCHAR(50),
        start_date VARCHAR(20), end_date VARCHAR(20), budget DECIMAL(14,2)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'coupons': '''CREATE TABLE IF NOT EXISTS coupons (
        id INT PRIMARY KEY, activity_id INT, customer_id INT, store_id INT,
        receive_date VARCHAR(20), verify_date VARCHAR(20), status VARCHAR(20),
        discount_amount DECIMAL(12,2)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'orders': '''CREATE TABLE IF NOT EXISTS orders (
        id INT PRIMARY KEY, order_no VARCHAR(50), order_date VARCHAR(20),
        customer_id INT, store_id INT, employee_id INT,
        total_amount DECIMAL(14,2), discount_amount DECIMAL(14,2),
        actual_amount DECIMAL(14,2), status VARCHAR(20), payment_method VARCHAR(50)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
    'order_items': '''CREATE TABLE IF NOT EXISTS order_items (
        id INT PRIMARY KEY, order_id INT, product_id INT, quantity INT,
        unit_price DECIMAL(12,2), subtotal DECIMAL(14,2)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4''',
}


def connect_mysql(with_db=True):
    kw = dict(MYSQL)
    if with_db:
        kw['database'] = DATABASE
    return pymysql.connect(**kw)


def check() -> bool:
    try:
        conn = connect_mysql(with_db=False)
        with conn.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DATABASE}` DEFAULT CHARACTER SET utf8mb4")
        conn.close()
        conn = connect_mysql()
        with conn.cursor() as cur:
            cur.execute('SELECT VERSION()')
            print('MySQL 连接成功，版本:', cur.fetchone()[0])
        conn.close()
        return True
    except Exception as e:
        print('MySQL 连接失败:', e)
        return False


def dry_run() -> None:
    """只读源库，报告各表行数与目标库配置，不写入 MySQL。"""
    src = sqlite3.connect(DATABASE_PATH)
    print(f'源库：{DATABASE_PATH}')
    print(f'目标：MySQL {MYSQL["host"]}:{MYSQL["port"]}/{DATABASE}')
    total = 0
    try:
        for table in TABLES:
            try:
                n = src.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            except sqlite3.OperationalError:
                print(f'  {table:<12} 源库无此表，迁移时会跳过')
                continue
            total += n
            print(f'  {table:<12} {n:>7} 行  →  {len(DDL[table].splitlines())} 行 DDL')
    finally:
        src.close()
    print(f'\n合计 {total} 行；未连接 MySQL，未写入任何数据。加 --check 可先验证连接。')


def migrate():
    if not check():
        return
    src = sqlite3.connect(DATABASE_PATH)
    dst = connect_mysql()
    total = 0
    try:
        with dst.cursor() as cur:
            for table in TABLES:
                cur.execute(DDL[table])
                cur.execute(f'DELETE FROM `{table}`')  # 清空重灌，保证幂等
                rows = src.execute(f'SELECT * FROM {table}').fetchall()
                if not rows:
                    print(f'  {table}: 0 行（跳过）')
                    continue
                cols = [d[0] for d in src.execute(f'SELECT * FROM {table} LIMIT 1').description]
                placeholders = ','.join(['%s'] * len(cols))
                cur.executemany(
                    f'INSERT INTO `{table}` ({",".join(f"`{c}`" for c in cols)}) VALUES ({placeholders})',
                    rows)
                print(f'  {table}: {len(rows)} 行')
                total += len(rows)
        dst.commit()
        print(f'\n迁移完成，共 {total} 行。')
        print(f'数据库: `{DATABASE}`，请在 .env 设置 DB_TYPE=mysql 后重启服务。')
    finally:
        src.close()
        dst.close()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只检查连接与建库')
    ap.add_argument('--dry-run', action='store_true', help='只统计源库行数，不连 MySQL')
    args = ap.parse_args()
    if args.dry_run:
        dry_run()
    elif args.check:
        check()
    else:
        migrate()
