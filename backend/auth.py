"""轻量认证：PBKDF2 密码哈希 + 随机 Token 会话 + 两种角色。

说明：这是功能级权限演示（本科毕设够用），不是企业级 RBAC。
- admin：可查询、看全部历史、导入数据
- user ：可查询、只看自己的历史
密码哈希用标准库 hashlib.pbkdf2_hmac，不额外装依赖。

会话安全：
- 令牌只存随机串，不存密码；有效期由配置 session_ttl_hours 控制（默认 12 小时）。
- 过期令牌在 verify 时直接判无效并删除，老库缺 expires_at 列时自动迁移回填。
"""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime

from config import HISTORY_DB, settings

ITERATIONS = 200_000
SESSION_TTL = settings.session_ttl_hours * 3600


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), ITERATIONS).hex()


def _epoch(iso: str | None) -> float:
    """把历史库里的 ISO 时间转成时间戳；无法解析视为早已过期。"""
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _conn():
    c = sqlite3.connect(HISTORY_DB)
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        salt TEXT NOT NULL, password_hash TEXT NOT NULL,
        role TEXT NOT NULL, created_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS sessions (
        token TEXT PRIMARY KEY, username TEXT NOT NULL,
        created_at TEXT, expires_at REAL)''')
    cols = [r[1] for r in c.execute('PRAGMA table_info(sessions)').fetchall()]
    if 'expires_at' not in cols:
        # 老库迁移：按“创建时间 + TTL”回填，历史令牌不会永久有效
        c.execute('ALTER TABLE sessions ADD COLUMN expires_at REAL')
        for token, created in c.execute('SELECT token, created_at FROM sessions').fetchall():
            c.execute('UPDATE sessions SET expires_at=? WHERE token=?',
                      (_epoch(created) + SESSION_TTL, token))
    c.commit()
    return c


def init_users():
    """首次运行写入两个演示账号（密码在论文/文档中说明）。"""
    c = _conn()
    for username, password, role in [('admin', 'admin123', 'admin'), ('user', 'user123', 'user')]:
        if not c.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            salt = secrets.token_hex(16)
            c.execute('INSERT INTO users(username,salt,password_hash,role,created_at) VALUES(?,?,?,?,?)',
                      (username, salt, _hash(password, salt), role, datetime.now().isoformat(timespec='seconds')))
    c.commit()
    c.close()


def login(username: str, password: str) -> dict:
    c = _conn()
    row = c.execute('SELECT salt,password_hash,role FROM users WHERE username=?', (username,)).fetchone()
    if not row:
        c.close()
        return {'success': False, 'message': '用户名或密码错误'}
    salt, expected, role = row
    if not hmac.compare_digest(_hash(password, salt), expected):
        c.close()
        return {'success': False, 'message': '用户名或密码错误'}

    now = datetime.now()
    token = secrets.token_urlsafe(32)
    expires_at = now.timestamp() + SESSION_TTL
    # 顺手清理过期会话，表不会无限增长
    c.execute('DELETE FROM sessions WHERE expires_at IS NOT NULL AND expires_at <= ?', (now.timestamp(),))
    c.execute('INSERT INTO sessions(token,username,created_at,expires_at) VALUES(?,?,?,?)',
              (token, username, now.isoformat(timespec='seconds'), expires_at))
    c.commit()
    c.close()
    return {'success': True, 'token': token, 'username': username, 'role': role,
            'expires_at': datetime.fromtimestamp(expires_at).isoformat(timespec='seconds')}


def verify(token: str) -> dict | None:
    if not token:
        return None
    c = _conn()
    row = c.execute('''SELECT u.username, u.role FROM sessions s
                       JOIN users u ON s.username=u.username
                       WHERE s.token=? AND s.expires_at > ?''',
                    (token, datetime.now().timestamp())).fetchone()
    if not row:
        # 过期或伪造的令牌，顺手删掉，避免残留
        c.execute('DELETE FROM sessions WHERE token=?', (token,))
        c.commit()
        c.close()
        return None
    c.close()
    return {'username': row[0], 'role': row[1]}


def logout(token: str):
    c = _conn()
    c.execute('DELETE FROM sessions WHERE token=?', (token,))
    c.commit()
    c.close()


def list_users() -> list:
    c = _conn()
    rows = c.execute('SELECT username,role,created_at FROM users ORDER BY id').fetchall()
    c.close()
    return [{'username': r[0], 'role': r[1], 'created_at': r[2]} for r in rows]


if __name__ == '__main__':
    init_users()
    r = login('admin', 'admin123')
    print(r)
    print(verify(r['token']))
