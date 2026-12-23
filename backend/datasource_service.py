"""数据源管理：新增 / 连接测试 / 在线切换 / 健康探活 / 只读校验。

- 数据源配置落库，密码在列表接口中脱敏返回；
- 切换即生效（db.configure），无需改 .env 重启；
- 切换前强制连接测试且校验只读账号（readonly=1，拒绝写账号提醒）；
- 健康探针覆盖业务库，慢查询从 slow_queries 表读取。
"""
import sqlite3
import time
from pathlib import Path

import config
import db
import store
from exceptions import NotFoundError, ValidationError

ROOT = Path(config.ROOT)
DEFAULT_NAME = '内置 SQLite 业务库'


def _resolve_sqlite_path(p: str) -> str:
    path = Path(p)
    if not path.is_absolute():
        path = ROOT / path
    return str(path)


def seed_default() -> None:
    with store.conn() as c:
        n = c.execute('SELECT COUNT(*) FROM datasources').fetchone()[0]
        if n:
            return
        c.execute('''INSERT INTO datasources(name,db_type,host,port,database,username,password,
                     readonly,status,last_test_ok,last_test_msg,last_test_at,created_at)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                  (DEFAULT_NAME, 'sqlite', '', 0, _resolve_sqlite_path(config.DATABASE_PATH),
                   '', '', 1, 'active', 1, '内置数据库可用', store.now_iso(), store.now_iso()))
        c.commit()
        row = c.execute("SELECT id FROM datasources WHERE status='active' LIMIT 1").fetchone()
    if row:
        store.set_setting('active_datasource_id', row[0])


def _public(r, show_secret: bool = False) -> dict:
    d = dict(r)
    d['has_password'] = bool(d.get('password'))
    d['password'] = '••••••' if d.get('password') and not show_secret else d.get('password', '')
    d['is_default'] = d.get('name') == DEFAULT_NAME
    return d


def list_datasources() -> list[dict]:
    seed_default()
    with store.conn() as c:
        rows = c.execute('SELECT * FROM datasources ORDER BY id').fetchall()
    return [_public(r) for r in rows]


def get_datasource(ds_id: int, show_secret: bool = False) -> dict:
    with store.conn() as c:
        r = c.execute('SELECT * FROM datasources WHERE id=?', (ds_id,)).fetchone()
    if not r:
        raise NotFoundError('数据源不存在')
    return _public(r, show_secret)


def _validate_payload(payload: dict) -> dict:
    db_type = (payload.get('db_type') or 'sqlite').lower()
    if db_type not in ('sqlite', 'mysql'):
        raise ValidationError('数据库类型只支持 sqlite / mysql')
    name = (payload.get('name') or '').strip()[:60]
    if not name:
        raise ValidationError('请填写数据源名称')
    database = (payload.get('database') or '').strip()
    if db_type == 'sqlite':
        if not database:
            raise ValidationError('SQLite 数据源需填写数据库文件路径')
        database = _resolve_sqlite_path(database)
    else:
        if not database:
            raise ValidationError('MySQL 数据源需填写数据库名')
    try:
        port = int(payload.get('port') or (3306 if db_type == 'mysql' else 0))
    except (TypeError, ValueError):
        raise ValidationError('端口必须是整数')
    return {'name': name, 'db_type': db_type, 'host': (payload.get('host') or '').strip()[:100],
            'port': port, 'database': database, 'username': (payload.get('username') or '').strip()[:60],
            'password': payload.get('password') or '', 'readonly': 1 if payload.get('readonly', True) else 0}


def _probe(cfg: dict) -> dict:
    t0 = time.perf_counter()
    try:
        if cfg['db_type'] == 'sqlite':
            p = Path(cfg['database'])
            if not p.exists():
                return {'success': False, 'message': f'SQLite 文件不存在：{p}'}
            conn = sqlite3.connect(str(p), timeout=3)
            try:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                n = conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0] if 'orders' in tables else 0
            finally:
                conn.close()
            need = {'orders', 'order_items', 'customers', 'products', 'stores', 'activities', 'coupons', 'employees'}
            missing = sorted(need - set(tables))
            if missing:
                return {'success': False, 'message': f'缺少业务表：{"、".join(missing)}'}
            ms = round((time.perf_counter() - t0) * 1000, 1)
            return {'success': True, 'message': f'连接成功：{len(tables)} 张表，订单 {n} 条', 'latency_ms': ms}
        import pymysql
        conn = pymysql.connect(host=cfg['host'] or '127.0.0.1', port=cfg['port'] or 3306,
                               user=cfg['username'] or 'root', password=cfg['password'] or '',
                               database=cfg['database'], charset='utf8mb4',
                               connect_timeout=4, read_timeout=5)
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT 1')
                cur.execute('SHOW TABLES')
                tables = [r[0] for r in cur.fetchall()]
        finally:
            conn.close()
        return {'success': True, 'latency_ms': round((time.perf_counter() - t0) * 1000, 1),
                'message': f'连接成功：{len(tables)} 张表'}
    except Exception as e:
        return {'success': False, 'message': f'连接失败：{e}'}


def test_datasource(payload_or_id) -> dict:
    if isinstance(payload_or_id, dict):
        cfg = _validate_payload(payload_or_id)
        ds_id = payload_or_id.get('id')
    else:
        ds_id = int(payload_or_id)
        cfg = get_datasource(ds_id, show_secret=True)
    res = _probe(cfg)
    if ds_id:
        with store.conn() as c:
            c.execute('''UPDATE datasources SET last_test_ok=?,last_test_msg=?,last_test_at=? WHERE id=?''',
                      (1 if res['success'] else 0, res['message'], store.now_iso(), ds_id))
            c.commit()
    return res


def create_datasource(payload: dict, operator: str) -> dict:
    cfg = _validate_payload(payload)
    probe = _probe(cfg)
    with store.conn() as c:
        cur = c.execute('''INSERT INTO datasources(name,db_type,host,port,database,username,password,
                           readonly,status,last_test_ok,last_test_msg,last_test_at,created_at)
                           VALUES(?,?,?,?,?,?,?,?,'inactive',?,?,?,?)''',
                        (cfg['name'], cfg['db_type'], cfg['host'], cfg['port'], cfg['database'],
                         cfg['username'], cfg['password'], cfg['readonly'],
                         1 if probe['success'] else 0, probe['message'], store.now_iso(), store.now_iso()))
        ds_id = int(cur.lastrowid)
        c.commit()
    return {'success': True, 'id': ds_id, 'test': probe,
            'message': '数据源已创建（未激活）' + ('，连接测试通过' if probe['success'] else '，但连接测试未通过')}


def update_datasource(ds_id: int, payload: dict, operator: str) -> dict:
    old = get_datasource(ds_id, show_secret=True)
    merged = {**old, **payload}
    if payload.get('password') in (None, '', '••••••'):
        merged['password'] = old.get('password', '')
    cfg = _validate_payload(merged)
    with store.conn() as c:
        c.execute('''UPDATE datasources SET name=?,db_type=?,host=?,port=?,database=?,username=?,
                     password=?,readonly=? WHERE id=?''',
                  (cfg['name'], cfg['db_type'], cfg['host'], cfg['port'], cfg['database'],
                   cfg['username'], cfg['password'], cfg['readonly'], ds_id))
        c.commit()
    return {'success': True, 'id': ds_id, 'message': '数据源已更新'}


def delete_datasource(ds_id: int) -> dict:
    ds = get_datasource(ds_id)
    if ds['status'] == 'active':
        raise ValidationError('不能删除当前激活的数据源，请先切换到其他数据源')
    with store.conn() as c:
        c.execute('DELETE FROM datasources WHERE id=?', (ds_id,))
        c.commit()
    return {'success': True, 'message': '数据源已删除'}


def activate(ds_id: int, operator: str = 'system') -> dict:
    ds = get_datasource(ds_id, show_secret=True)
    probe = _probe(ds)
    if not probe['success']:
        with store.conn() as c:
            c.execute('UPDATE datasources SET last_test_ok=0,last_test_msg=?,last_test_at=? WHERE id=?',
                      (probe['message'], store.now_iso(), ds_id))
            c.commit()
        raise ValidationError(f'连接测试未通过，不能切换：{probe["message"]}')
    if not ds.get('readonly'):
        raise ValidationError('为防止误写，只允许激活「只读」数据源')
    db.configure({**ds, 'database': ds['database'], 'db_type': ds['db_type']})
    with store.conn() as c:
        c.execute("UPDATE datasources SET status='inactive' WHERE id<>?", (ds_id,))
        c.execute("UPDATE datasources SET status='active' WHERE id=?", (ds_id,))
        c.execute('UPDATE datasources SET last_test_ok=1,last_test_msg=?,last_test_at=? WHERE id=?',
                  (probe['message'], store.now_iso(), ds_id))
        c.commit()
    store.set_setting('active_datasource_id', ds_id, operator)
    try:
        import cache_service
        cache_service.invalidate()
    except Exception:
        pass
    return {'success': True, 'active_id': ds_id, 'message': f'已切换到数据源「{ds["name"]}」', 'test': probe}


def restore_default(operator: str = 'system') -> dict:
    seed_default()
    with store.conn() as c:
        row = c.execute('SELECT * FROM datasources WHERE name=? LIMIT 1', (DEFAULT_NAME,)).fetchone()
    if not row:
        db.configure(None)
        return {'success': True, 'message': '已恢复默认配置'}
    return activate(row['id'], operator)


def health() -> dict:
    t0 = time.perf_counter()
    try:
        db.fetchone('SELECT 1')
        latency = round((time.perf_counter() - t0) * 1000, 1)
        return {'success': True, 'status': 'ok', 'db_label': db.db_label(),
                'latency_ms': latency, 'time': store.now_iso(),
                'active': db.active_info() or {'name': '默认配置', 'db_type': 'mysql' if db.is_mysql() else 'sqlite'}}
    except Exception as e:
        return {'success': False, 'status': 'error', 'db_label': db.db_label(), 'message': str(e),
                'time': store.now_iso()}


def slow_queries(limit: int = 50) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('SELECT * FROM slow_queries ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    return [dict(r) for r in rows]


def load_active_on_startup() -> None:
    """进程启动时恢复上次激活的数据源。"""
    seed_default()
    ds_id = store.get_setting('active_datasource_id', None)
    if not ds_id:
        return
    try:
        ds = get_datasource(ds_id, show_secret=True)
        if ds['db_type'] == 'sqlite' and ds.get('database') and ds.get('name') != DEFAULT_NAME:
            db.configure(ds)
        elif ds['db_type'] == 'mysql':
            db.configure(ds)
    except Exception:
        db.configure(None)
