"""数据导入服务：Excel/CSV → 预览 → 质量校验 → 事务入库 → 批次可回滚。

安全默认：
- 只允许 INSERT 到白名单业务表，不接受用户 DDL/DML；
- 字段名必须在目标表已存在列中，自动剔除主键 id；
- 导入前逐行质量校验（类型/空值/重复/外键），可选择「跳过错误行」；
- 整批写入在一个事务里，中途失败全部回滚；
- 每次导入生成批次号，可按批次撤销（只删该批插入的行）。
"""
import csv
import io
import re
import sqlite3
from datetime import datetime

import pandas as pd

from config import DATABASE_PATH, HISTORY_DB
import db
import fields as field_semantic

ALLOWED_TABLES = {'orders', 'order_items', 'customers', 'products', 'stores', 'activities', 'coupons'}
AUTO_COLUMNS = {'id', 'order_no'}

TABLE_LABELS = {
    'orders': '订单表', 'order_items': '订单明细表', 'customers': '客户表',
    'products': '商品表', 'stores': '门店表', 'employees': '员工表', 'activities': '活动表', 'coupons': '优惠券表',
}

# 每张表的必填字段（导入文件缺少这些列或值为空都算错误）
REQUIRED = {
    'orders': ['order_date', 'customer_id', 'store_id', 'total_amount', 'actual_amount', 'status'],
    'order_items': ['order_id', 'product_id', 'quantity', 'unit_price', 'subtotal'],
    'customers': ['customer_name', 'customer_type', 'member_level'],
    'products': ['product_name', 'category', 'unit_price', 'cost_price'],
    'stores': ['store_name', 'region', 'city'],
    'activities': ['activity_name', 'channel', 'start_date', 'end_date'],
    'coupons': ['activity_id', 'customer_id', 'store_id', 'status'],
}

# 外键：子表字段 → (父表, 父表主键)
FOREIGN_KEYS = {
    'orders': {'customer_id': 'customers', 'store_id': 'stores', 'employee_id': 'employees'},
    'order_items': {'order_id': 'orders', 'product_id': 'products'},
    'coupons': {'activity_id': 'activities', 'customer_id': 'customers', 'store_id': 'stores'},
    'employees': {'store_id': 'stores'},
}

# 文件内业务主键去重列（id 自增不算）
UNIQUE_HINTS = {
    'orders': ['order_no'],
    'order_items': ['order_id', 'product_id'],
    'coupons': ['activity_id', 'customer_id', 'store_id', 'receive_date'],
}

# 历史遗留的按列名说明：仅作兜底，表限定说明（coupons.status 与 orders.status 含义不同）见 fields.py
COLUMN_NOTES = {
    'order_no': '订单号（唯一，可留空由系统生成）', 'order_date': '订单日期 YYYY-MM-DD',
    'customer_id': '客户编号（需已存在）', 'store_id': '门店编号（需已存在）',
    'employee_id': '员工编号（需已存在）', 'total_amount': '标价金额（数字）',
    'discount_amount': '优惠金额（数字）', 'actual_amount': '实付金额（数字）',
    'status': '订单状态：已完成/已取消/已退款', 'payment_method': '支付方式',
    'order_id': '订单编号（需已存在）', 'product_id': '商品编号（需已存在）',
    'quantity': '数量（整数）', 'unit_price': '单价（数字）', 'subtotal': '小计（数字）',
    'customer_name': '客户名称', 'customer_type': '个人客户/企业客户',
    'member_level': '普通/银卡/金卡/白金', 'city': '城市', 'register_date': '注册日期',
    'product_name': '商品名称', 'category': '品类', 'cost_price': '成本价（数字）',
    'store_name': '门店名称', 'region': '地区（如 华东）', 'store_level': '门店等级',
    'activity_name': '活动名称', 'channel': '渠道', 'start_date': '开始日期',
    'end_date': '结束日期', 'budget': '预算（数字）',
    'activity_id': '活动编号（需已存在）', 'receive_date': '领券日期',
    'verify_date': '核销日期', 'discount_amount_coupon': '优惠面额',
}


def _conn():
    """兼容旧调用：返回业务库连接（调用方负责 close）。"""
    if db.is_mysql():
        import pymysql
        from config import settings
        return pymysql.connect(host=settings.mysql_host, port=settings.mysql_port,
                               user=settings.mysql_user, password=settings.mysql_password,
                               database=settings.mysql_database, charset='utf8mb4')
    return sqlite3.connect(DATABASE_PATH)


def table_info() -> list:
    """概览页数据源区块用：列出各表规模（兼容双数据库）。"""
    out = []
    for name in db.list_tables():
        info = db.table_info(name)
        out.append({'name': name, 'rows': info['rows'], 'columns': len(info['columns'])})
    return out


def data_dictionary() -> dict:
    """数据字典：表字段类型、是否必填、中文说明、外键与示例值。"""
    out = []
    for table in db.list_tables():
        if table.startswith('sqlite_'):
            continue
        cols = []
        info = _table_columns(table)
        for c in info:
            sample = None
            try:
                row = db.fetchone(f'SELECT `{c["name"]}` FROM `{table}` WHERE `{c["name"]}` IS NOT NULL LIMIT 1')
                sample = row[0] if row else None
            except Exception:
                pass
            cols.append({
                'name': c['name'], 'type': c['type'] or 'TEXT',
                'required': c['name'] in REQUIRED.get(table, []) or bool(c['notnull'] and not c['pk']),
                'pk': bool(c['pk']), 'auto': c['name'] == 'id',
                # 字段说明优先取表限定语义（coupons.status 与 orders.status 含义不同）
                'note': field_semantic.field_note(table, c['name']) or COLUMN_NOTES.get(c['name'], ''),
                'sample': str(sample)[:40] if sample is not None else '',
                'fk': (FOREIGN_KEYS.get(table, {}).get(c['name']) or None),
            })
        out.append({'table': table, 'label': TABLE_LABELS.get(table, table),
                    'rows': db.table_info(table)['rows'] if table in db.list_tables() else 0,
                    'columns': cols})
    return {'tables': out}


def _table_columns(table: str) -> list[dict]:
    """返回列元数据：name / type / notnull / pk / default。"""
    if db.is_mysql():
        rows = db.fetchall(f'SHOW COLUMNS FROM `{table}`')
        return [{'name': r[0], 'type': str(r[1]).upper(), 'notnull': r[2] == 'NO',
                 'pk': r[3] == 'PRI', 'default': r[4]} for r in rows]
    with db.connect() as c:
        rows = c.execute(f'PRAGMA table_info("{table}")').fetchall()
        return [{'name': r[1], 'type': (r[2] or 'TEXT').upper(), 'notnull': bool(r[3]),
                 'pk': bool(r[5]), 'default': r[4]} for r in rows]


def parse_upload(filename: str, content: bytes) -> dict:
    """解析上传的 CSV / Excel，返回预览数据，不写库。"""
    try:
        if filename.lower().endswith('.csv'):
            for enc in ('utf-8-sig', 'gbk', 'utf-8'):
                try:
                    df = pd.read_csv(io.BytesIO(content), encoding=enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                return {'success': False, 'message': 'CSV 编码无法识别，请另存为 UTF-8'}
        elif filename.lower().endswith(('.xlsx', '.xls')):
            df = pd.read_excel(io.BytesIO(content))
        else:
            return {'success': False, 'message': '只支持 .csv / .xlsx / .xls 文件'}

        if df.empty:
            return {'success': False, 'message': '文件没有数据行'}
        return {
            'success': True,
            'columns': [str(c) for c in df.columns],
            'rows': len(df),
            'preview': df.head(5).astype(str).to_dict(orient='records'),
            '_df': df,
        }
    except Exception as e:
        return {'success': False, 'message': f'解析失败：{e}'}


def validate_target(table: str, columns: list) -> dict:
    """校验目标表是否合法、字段是否匹配（兼容双数据库）。"""
    if table not in ALLOWED_TABLES:
        return {'success': False, 'message': f'表 {table} 不在允许导入的白名单中'}
    if table not in db.list_tables():
        return {'success': False, 'message': f'目标表 {table} 不存在'}
    db_cols = db.table_info(table)['columns']
    unknown = [c for c in columns if c not in db_cols and c not in AUTO_COLUMNS]
    if unknown:
        return {'success': False, 'message': f'字段 {unknown} 在目标表中不存在'}
    usable = [c for c in columns if c in db_cols and c != 'id']
    if not usable:
        return {'success': False, 'message': '没有可导入的字段'}
    return {'success': True, 'columns': usable, 'all_columns': db_cols}


def _is_numeric_type(t: str) -> bool:
    t = (t or '').upper()
    return any(x in t for x in ('INT', 'REAL', 'FLOAT', 'DOUBLE', 'DECIMAL', 'NUMERIC', 'NUMBER'))


def validate_quality(df: pd.DataFrame, table: str) -> dict:
    """导入前质量校验：类型 / 空值 / 重复 / 外键，逐行给出原因。"""
    check = validate_target(table, [str(c) for c in df.columns])
    if not check['success']:
        return {'success': False, 'message': check['message'], 'errors': [], 'valid': 0, 'invalid': 0,
                'report': {'ok': False, 'errors': []}}
    usable = check['columns']
    meta = {c['name']: c for c in _table_columns(table)}
    errors: list[dict] = []

    # 必填列缺失（整列都没上传）
    for req in REQUIRED.get(table, []):
        if req not in usable:
            errors.append({'row': 0, 'column': req, 'reason': f'缺少必填列 {req}',
                           'level': 'file'})

    # 文件内重复键检查
    seen: dict[str, dict] = {}
    unique_cols = [c for c in UNIQUE_HINTS.get(table, []) if c in usable]
    existing_vals: dict[str, set] = {}
    for c in unique_cols:
        try:
            existing_vals[c] = {str(r[0]) for r in db.fetchall(f'SELECT `{c}` FROM `{table}`') if r[0] is not None}
        except Exception:
            existing_vals[c] = set()

    # 外键缓存
    fk_cache: dict[tuple[str, str], set] = {}

    def fk_values(parent: str) -> set:
        key = (parent, 'id')
        if key not in fk_cache:
            try:
                fk_cache[key] = {str(r[0]) for r in db.fetchall(f'SELECT `id` FROM `{parent}`')}
            except Exception:
                fk_cache[key] = set()
        return fk_cache[key]

    rows = []
    valid_count = 0
    for idx, row in df.iterrows():
        excel_row = int(idx) + 2          # 表头占第 1 行
        row_errors = []
        record = {}
        for col in usable:
            val = row.get(col)
            if pd.isna(val):
                val = None
            record[col] = val
        # 必填/空值
        for req in REQUIRED.get(table, []):
            if req in record and record[req] is None:
                row_errors.append((req, '必填字段为空'))
        for col in usable:
            val = record[col]
            if val is None:
                continue
            ctype = meta.get(col, {}).get('type', 'TEXT')
            if _is_numeric_type(ctype):
                try:
                    if isinstance(val, bool):
                        raise ValueError
                    float(val)
                except (TypeError, ValueError):
                    row_errors.append((col, f'类型不符：需要数值，实际 {str(val)[:20]!r}'))
        # 外键悬空
        for col, parent in FOREIGN_KEYS.get(table, {}).items():
            if col in record and record[col] is not None:
                if str(record[col]) not in fk_values(parent):
                    row_errors.append((col, f'外键悬空：{parent}.id 中不存在 {record[col]}'))
        # 重复：文件内
        if unique_cols:
            key_vals = [str(record.get(c)) for c in unique_cols]
            # order_no 允许为空（系统生成）
            if not (table == 'orders' and unique_cols == ['order_no'] and all(record.get(c) is None for c in unique_cols)):
                key_txt = '|'.join(key_vals)
                if key_txt in seen:
                    row_errors.append((','.join(unique_cols),
                                       f'重复：与第 {seen[key_txt]} 行业务键相同（{key_txt}）'))
                else:
                    seen[key_txt] = excel_row
                # 与库内重复（仅订单号唯一约束严格检查）
                if table == 'orders' and 'order_no' in unique_cols and record.get('order_no') is not None:
                    if str(record['order_no']) in existing_vals.get('order_no', set()):
                        row_errors.append(('order_no', '重复：订单号已存在于数据库'))
        if row_errors:
            for col, reason in row_errors:
                errors.append({'row': excel_row, 'column': col, 'reason': reason, 'level': 'row'})
        else:
            rows.append(tuple(record[c] for c in usable))
            valid_count += 1

    invalid = len(df) - valid_count
    report = {
        'ok': len(errors) == 0,
        'table': table,
        'total': len(df),
        'valid': valid_count,
        'invalid': invalid,
        'errors': errors[:200],
        'error_count': len(errors),
        'summary': (f'共 {len(df)} 行：通过 {valid_count} 行，问题 {invalid} 行（{len(errors)} 项问题）'
                    if errors else f'共 {len(df)} 行，全部通过质量校验'),
    }
    return {'success': True, 'valid': valid_count, 'invalid': invalid, 'errors': errors[:200],
            'usable_columns': usable, 'rows': rows, 'report': report, 'meta': meta}


def import_rows(df: pd.DataFrame, table: str, columns: list, username: str = 'system',
                source: str = 'upload', request_id: int | None = None,
                skip_invalid: bool = False) -> dict:
    """校验并事务化追加到目标表；返回质量报告、导入批次号。"""
    quality = validate_quality(df, table)
    if not quality['success']:
        return quality
    if quality['invalid'] and not skip_invalid:
        return {'success': False, 'message': quality['report']['summary'] + '；未写入任何数据',
                'report': quality['report'], 'errors': quality['errors'],
                'valid': quality['valid'], 'invalid': quality['invalid']}
    rows = quality['rows']
    if not rows:
        return {'success': False, 'message': '没有通过校验的数据行可导入',
                'report': quality['report'], 'errors': quality['errors']}
    usable = quality['usable_columns']
    before = db.fetchone(f'SELECT COUNT(*) FROM `{table}`')[0]
    try:
        before_max = 0
        try:
            r = db.fetchone(f'SELECT COALESCE(MAX(id),0) FROM `{table}`')
            before_max = int(r[0] or 0) if r else 0
        except Exception:
            pass
        placeholders = ','.join(['%s' if db.is_mysql() else '?'] * len(usable))
        quoted = [f'`{x}`' for x in usable]
        sql = f'INSERT INTO `{table}` ({",".join(quoted)}) VALUES ({placeholders})'
        # 事务化：整批成功才提交，中途异常回滚（避免半成功导入）
        with db.connect() as conn:
            try:
                cur = conn.cursor()
                cur.executemany(sql, rows)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        after = db.fetchone(f'SELECT COUNT(*) FROM `{table}`')[0]
        after_max = before_max
        try:
            r = db.fetchone(f'SELECT COALESCE(MAX(id),0) FROM `{table}`')
            after_max = int(r[0] or 0) if r else 0
        except Exception:
            pass
        inserted = after - before
        batch_id = _log_import(table, len(df), inserted, username, table,
                               before_max + 1, after_max, source, request_id)
        from cache_service import invalidate
        invalidate()
        return {
            'success': True, 'inserted': inserted, 'table': table, 'batch_id': batch_id,
            'skipped': quality['invalid'], 'report': quality['report'],
            'errors': quality['errors'],
            'message': (f'已导入 {inserted} 行到 {table}（批次 #{batch_id}'
                        + (f'，跳过 {quality["invalid"]} 行异常数据' if quality['invalid'] else '') + '）'),
        }
    except Exception as e:
        return {'success': False, 'message': f'写入失败，已全部回滚：{e}', 'report': quality['report']}


def _log_import(table: str, attempted: int, inserted: int, username: str = 'system',
                table_name: str | None = None, min_rowid: int | None = None,
                max_rowid: int | None = None, source: str = 'upload',
                request_id: int | None = None) -> int:
    c = sqlite3.connect(HISTORY_DB)
    try:
        c.execute('''CREATE TABLE IF NOT EXISTS import_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT, table_name TEXT, attempted INTEGER, inserted INTEGER, username TEXT)''')
        cols = {r[1] for r in c.execute('PRAGMA table_info(import_history)').fetchall()}
        for col, ddl in (('batch_id', 'INTEGER'), ('status', "TEXT DEFAULT 'active'")):
            if col not in cols:
                c.execute(f'ALTER TABLE import_history ADD COLUMN {col} {ddl}')
        c.execute('''CREATE TABLE IF NOT EXISTS import_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, table_name TEXT, row_count INTEGER,
            username TEXT, status TEXT DEFAULT 'active', rolled_back_at TEXT,
            rolled_back_by TEXT, source TEXT DEFAULT 'upload', request_id INTEGER,
            min_rowid INTEGER, max_rowid INTEGER)''')
        ts = datetime.now().isoformat(timespec='seconds')
        cur = c.execute('''INSERT INTO import_batches(ts,table_name,row_count,username,status,
                           source,request_id,min_rowid,max_rowid) VALUES(?,?,?,?, 'active', ?,?,?,?)''',
                        (ts, table, inserted, username, source, request_id, min_rowid, max_rowid))
        batch_id = int(cur.lastrowid)
        c.execute('''INSERT INTO import_history(ts,table_name,attempted,inserted,username,batch_id,status)
                     VALUES(?,?,?,?,?,?,'active')''',
                  (ts, table, attempted, inserted, username, batch_id))
        c.commit()
        return batch_id
    finally:
        c.close()


def import_history(limit: int = 20) -> list:
    c = sqlite3.connect(HISTORY_DB)
    try:
        c.execute('''CREATE TABLE IF NOT EXISTS import_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT, table_name TEXT, attempted INTEGER, inserted INTEGER, username TEXT)''')
        cols = {r[1] for r in c.execute('PRAGMA table_info(import_history)').fetchall()}
        for col, ddl in (('batch_id', 'INTEGER'), ('status', "TEXT DEFAULT 'active'")):
            if col not in cols:
                c.execute(f'ALTER TABLE import_history ADD COLUMN {col} {ddl}')
        rows = c.execute('''SELECT ts,table_name,attempted,inserted,username,batch_id,status
                            FROM import_history ORDER BY id DESC LIMIT ?''', (limit,)).fetchall()
        return [{'ts': r[0], 'table': r[1], 'attempted': r[2], 'inserted': r[3],
                 'username': r[4] or 'system', 'batch_id': r[5], 'status': r[6] or 'active'}
                for r in rows]
    finally:
        c.close()


def list_batches(limit: int = 50) -> list:
    c = sqlite3.connect(HISTORY_DB)
    c.row_factory = sqlite3.Row
    try:
        rows = c.execute('''SELECT * FROM import_batches ORDER BY id DESC LIMIT ?''', (limit,)).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        c.close()


def rollback_batch(batch_id: int, operator: str) -> dict:
    """按批次撤销：只删除该批插入的行（按 id 区间），不影响历史数据。"""
    c = sqlite3.connect(HISTORY_DB)
    c.row_factory = sqlite3.Row
    try:
        b = c.execute('SELECT * FROM import_batches WHERE id=?', (batch_id,)).fetchone()
    finally:
        c.close()
    if not b:
        return {'success': False, 'message': f'批次 #{batch_id} 不存在'}
    if b['status'] != 'active':
        return {'success': False, 'message': f'批次 #{batch_id} 已回滚，不能重复操作'}
    table = b['table_name']
    if table not in ALLOWED_TABLES:
        return {'success': False, 'message': '目标表不在白名单'}
    try:
        with db.connect() as conn:
            cur = conn.cursor()
            cur.execute(f'DELETE FROM `{table}` WHERE `id` BETWEEN ? AND ?',
                        (b['min_rowid'], b['max_rowid']))
            deleted = cur.rowcount
            conn.commit()
    except Exception as e:
        return {'success': False, 'message': f'回滚失败：{e}'}
    c = sqlite3.connect(HISTORY_DB)
    try:
        c.execute('''UPDATE import_batches SET status='rolled_back', rolled_back_at=?, rolled_back_by=?
                     WHERE id=?''', (datetime.now().isoformat(timespec='seconds'), operator, batch_id))
        c.execute("UPDATE import_history SET status='rolled_back' WHERE batch_id=?", (batch_id,))
        c.commit()
    finally:
        c.close()
    from cache_service import invalidate
    invalidate()
    return {'success': True, 'batch_id': batch_id, 'deleted': deleted,
            'message': f'批次 #{batch_id} 已回滚，删除 {deleted} 行'}


def template_csv(table: str) -> dict:
    """按目标表生成 CSV 导入模板（含表头与示例行）。"""
    if table not in ALLOWED_TABLES:
        return {'success': False, 'message': '表不在允许导入的白名单中'}
    cols = [c['name'] for c in _table_columns(table) if c['name'] != 'id']
    sample_map = {
        'orders': ['SO20251231001', '2025-12-31', '1', '1', '1', '100.00', '5.00', '95.00', '已完成', '微信'],
        'order_items': ['1', '1', '2', '45.00', '90.00'],
        'customers': ['示例客户', '个人客户', '银卡', '上海', '2025-01-01'],
        'products': ['示例商品', '家居', '59.90', '30.00'],
        'stores': ['示例门店', '华东', '上海', '旗舰店'],
        'activities': ['新年活动', '线上', '2025-12-01', '2025-12-31', '10000'],
        'coupons': ['1', '1', '1', '2025-12-01', '', '已核销', '10'],
    }
    samples = sample_map.get(table, [])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    if samples:
        w.writerow(samples[:len(cols)])
    tips = '# 填写说明：' + '；'.join(
        f'{c}={field_semantic.field_note(table, c) or COLUMN_NOTES.get(c, ("必填" if c in REQUIRED.get(table, []) else "可选"))}'
        for c in cols)
    text = '\ufeff' + buf.getvalue()
    return {'success': True, 'table': table, 'columns': cols,
            'required': REQUIRED.get(table, []),
            'tips': tips, 'filename': f'template_{table}.csv', 'text': text}
