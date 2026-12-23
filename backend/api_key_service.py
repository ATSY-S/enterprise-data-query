"""开放 API Key：创建（仅返回一次明文）、哈希存储、按 Key 限流与调用日志。

用于把系统能力开放给脚本 / 其他系统调用，权限继承创建者当前账号。
"""
import hashlib
import secrets
from datetime import datetime

import store
from exceptions import AuthenticationError, NotFoundError, PermissionDeniedError, ValidationError


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def create_key(user: dict, name: str, rate_limit: int = 60, scopes: list[str] | None = None) -> dict:
    name = (name or '').strip()[:60]
    if not name:
        raise ValidationError('请填写 API Key 用途名称')
    try:
        limit = max(1, min(int(rate_limit), 6000))
    except (TypeError, ValueError):
        raise ValidationError('限流额度必须是整数（次/分钟）')
    raw = 'dq_' + secrets.token_urlsafe(24)
    prefix = raw[:10]
    scopes = scopes or ['query']
    with store.conn() as c:
        cur = c.execute('''INSERT INTO api_keys(name,prefix,key_hash,username,scopes,rate_limit,
                           created_at,revoked) VALUES(?,?,?,?,?,?,?,0)''',
                        (name, prefix, _hash(raw), user.get('username', ''), ','.join(scopes),
                         limit, store.now_iso()))
        kid = int(cur.lastrowid)
        c.commit()
    return {'success': True, 'id': kid, 'name': name, 'key': raw, 'prefix': prefix,
            'rate_limit': limit, 'scopes': scopes,
            'message': 'API Key 已创建，明文只显示这一次，请妥善保存'}


def list_keys(user: dict) -> list[dict]:
    with store.conn() as c:
        if user.get('role') == 'admin':
            rows = c.execute('SELECT * FROM api_keys ORDER BY id DESC').fetchall()
        else:
            rows = c.execute('SELECT * FROM api_keys WHERE username=? ORDER BY id DESC',
                             (user.get('username'),)).fetchall()
    return [{'id': r['id'], 'name': r['name'], 'prefix': r['prefix'] + '…',
             'username': r['username'], 'scopes': (r['scopes'] or '').split(','),
             'rate_limit': r['rate_limit'], 'created_at': r['created_at'],
             'last_used_at': r['last_used_at'], 'revoked': bool(r['revoked'])} for r in rows]


def revoke_key(key_id: int, user: dict) -> dict:
    with store.conn() as c:
        row = c.execute('SELECT username FROM api_keys WHERE id=?', (key_id,)).fetchone()
        if not row:
            raise NotFoundError('API Key 不存在')
        if row[0] != user.get('username') and user.get('role') != 'admin':
            raise PermissionDeniedError('只能撤销自己的 API Key')
        c.execute('UPDATE api_keys SET revoked=1 WHERE id=?', (key_id,))
        c.commit()
    return {'success': True, 'message': 'API Key 已撤销'}


def authenticate(raw_key: str) -> dict | None:
    if not raw_key:
        return None
    with store.conn() as c:
        row = c.execute('''SELECT k.*, u.role, u.display_name, u.status
                           FROM api_keys k JOIN users u ON k.username=u.username
                           WHERE k.key_hash=? AND k.revoked=0''', (_hash(raw_key),)).fetchone()
        if not row or row['status'] != 'active':
            return None
        c.execute('UPDATE api_keys SET last_used_at=? WHERE id=?', (store.now_iso(), row['id']))
        c.commit()
    return {'username': row['username'], 'role': row['role'],
            'display_name': row['display_name'] or row['username'],
            'key_id': row['id'], 'key_prefix': row['prefix'],
            'rate_limit': row['rate_limit'], 'scopes': (row['scopes'] or '').split(','),
            'via_api_key': True}


def log_call(key_id: int, path: str, status: int, elapsed: float, ip: str = '') -> None:
    try:
        with store.conn() as c:
            c.execute('INSERT INTO api_key_logs(key_id,ts,path,status,elapsed,ip) VALUES(?,?,?,?,?,?)',
                      (key_id, store.now_iso(), path, status, round(elapsed, 3), ip or ''))
            c.commit()
    except Exception:
        pass


def key_logs(key_id: int | None = None, limit: int = 100) -> list[dict]:
    with store.conn() as c:
        if key_id:
            rows = c.execute('''SELECT l.*, k.name FROM api_key_logs l LEFT JOIN api_keys k ON l.key_id=k.id
                                WHERE l.key_id=? ORDER BY l.id DESC LIMIT ?''', (key_id, limit)).fetchall()
        else:
            rows = c.execute('''SELECT l.*, k.name FROM api_key_logs l LEFT JOIN api_keys k ON l.key_id=k.id
                                ORDER BY l.id DESC LIMIT ?''', (limit,)).fetchall()
    return [dict(r) for r in rows]
