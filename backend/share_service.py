"""只读分享链接：带有效期、可随时撤销、无需登录查看。

分享内容是生成时刻的结果快照（已脱敏），不是实时查询入口，避免越权取数。
"""
import json
import secrets
from datetime import datetime

import settings_service
import store
from exceptions import NotFoundError, PermissionDeniedError, ValidationError


def create_share(user: dict, payload: dict, hours: int | None = None, history_id: int | None = None) -> dict:
    if not payload or not payload.get('question'):
        raise ValidationError('缺少要分享的结果内容')
    if hours is None:
        try:
            hours = int(settings_service.get('share_default_hours') or 24)
        except Exception:
            hours = 24
    hours = max(1, min(int(hours), 24 * 30))
    token = secrets.token_urlsafe(16)
    now_ts = datetime.now().timestamp()
    expires = now_ts + hours * 3600
    snapshot = {
        'question': payload.get('question', ''),
        'sql': payload.get('sql', ''),
        'columns': payload.get('columns', []),
        'column_labels': payload.get('column_labels', {}),
        'data': (payload.get('data') or [])[:2000],
        'row_count': payload.get('row_count', len(payload.get('data') or [])),
        'chart': payload.get('chart'),
        'insights': payload.get('insights') or [],
        'semantic_trace': payload.get('semantic_trace') or {},
        'masked_columns': payload.get('masked_columns') or [],
        'shared_by': user.get('display_name') or user.get('username'),
        'created_at': store.now_iso(),
        'expires_at': datetime.fromtimestamp(expires).isoformat(timespec='seconds'),
    }
    with store.conn() as c:
        c.execute('''INSERT INTO shares(token,username,history_id,question,payload,created_at,expires_at)
                     VALUES(?,?,?,?,?,?,?)''',
                  (token, user.get('username', ''), history_id, snapshot['question'][:200],
                   json.dumps(snapshot, ensure_ascii=False, default=str), store.now_iso(), expires))
        c.commit()
    return {'success': True, 'token': token, 'url': f'/api/share/{token}',
            'page_url': f'?share={token}', 'expires_at': snapshot['expires_at'],
            'expires_hours': hours}


def get_share(token: str) -> dict:
    with store.conn() as c:
        row = c.execute('SELECT * FROM shares WHERE token=?', (token,)).fetchone()
        if not row:
            raise NotFoundError('分享链接不存在')
        if row['revoked']:
            raise NotFoundError('分享链接已被撤销')
        if float(row['expires_at']) <= datetime.now().timestamp():
            raise NotFoundError('分享链接已过期')
        c.execute('UPDATE shares SET view_count=view_count+1 WHERE token=?', (token,))
        c.commit()
        payload = json.loads(row['payload'] or '{}')
    return {'success': True, 'data': payload, 'view_count': row['view_count'] + 1,
            'expires_at': datetime.fromtimestamp(float(row['expires_at'])).isoformat(timespec='seconds')}


def list_mine(user: dict) -> list[dict]:
    with store.conn() as c:
        if user.get('role') == 'admin':
            rows = c.execute('SELECT * FROM shares ORDER BY created_at DESC LIMIT 100').fetchall()
        else:
            rows = c.execute('SELECT * FROM shares WHERE username=? ORDER BY created_at DESC LIMIT 100',
                             (user.get('username'),)).fetchall()
    now = datetime.now().timestamp()
    out = []
    for r in rows:
        expired = float(r['expires_at']) <= now
        out.append({'token': r['token'], 'username': r['username'], 'question': r['question'],
                    'created_at': r['created_at'],
                    'expires_at': datetime.fromtimestamp(float(r['expires_at'])).isoformat(timespec='seconds'),
                    'revoked': bool(r['revoked']), 'expired': expired,
                    'view_count': r['view_count'], 'active': not r['revoked'] and not expired})
    return out


def revoke(token: str, user: dict) -> dict:
    with store.conn() as c:
        row = c.execute('SELECT username FROM shares WHERE token=?', (token,)).fetchone()
        if not row:
            raise NotFoundError('分享链接不存在')
        if row[0] != user.get('username') and user.get('role') != 'admin':
            raise PermissionDeniedError('只能撤销自己的分享')
        c.execute('UPDATE shares SET revoked=1 WHERE token=?', (token,))
        c.commit()
    return {'success': True, 'message': '分享链接已撤销'}
