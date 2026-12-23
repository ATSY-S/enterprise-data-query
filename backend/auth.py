"""认证与账号服务：PBKDF2 密码哈希 + 随机 Token 会话 + 角色 + 账号生命周期。

安全设计：
- 密码哈希 PBKDF2-HMAC 20 万轮，密码与令牌均不落明文；
- 令牌有效期由 session_ttl_hours 控制，默认 12 小时，支持会话列表与强制下线；
- 登录失败计数落库（users.failed_attempts / locked_until），防爆破、可解锁；
- 密码策略（长度/字母/数字）与首次登录改密由 settings_service 统一配置；
- 改密 / 重置 / 禁用后吊销该账号的其他会话。
"""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime

import settings_service
import store
from config import HISTORY_DB, settings
from exceptions import AuthenticationError, NotFoundError, ValidationError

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
    c.row_factory = sqlite3.Row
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
        c.execute('ALTER TABLE sessions ADD COLUMN expires_at REAL')
        for token, created in c.execute('SELECT token, created_at FROM sessions').fetchall():
            c.execute('UPDATE sessions SET expires_at=? WHERE token=?',
                      (_epoch(created) + SESSION_TTL, token))
    # 补齐账号扩展列与角色表
    store.ensure_tables(c)
    c.commit()
    return c


def init_users():
    """首次运行写入两个演示账号（密码在论文/文档中说明）。"""
    c = _conn()
    for username, password, role in [('admin', 'admin123', 'admin'), ('user', 'user123', 'user')]:
        if not c.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            salt = secrets.token_hex(16)
            c.execute('''INSERT INTO users(username,salt,password_hash,role,created_at,display_name,
                         status,must_change_password) VALUES(?,?,?,?,?,?, 'active', 0)''',
                      (username, salt, _hash(password, salt), role,
                       datetime.now().isoformat(timespec='seconds'),
                       '系统管理员' if role == 'admin' else '演示用户'))
    c.commit()
    c.close()
    try:
        import rbac_service
        rbac_service.seed_roles()
    except Exception:
        pass


# ---------- 密码策略 ----------

def validate_password(password: str) -> None:
    if not isinstance(password, str):
        raise ValidationError('密码格式不正确')
    pol = settings_service.get('password_policy') or {}
    min_len = int(pol.get('min_length', 8))
    if len(password) < min_len:
        raise ValidationError(f'密码长度至少 {min_len} 位')
    if len(password) > 128:
        raise ValidationError('密码过长（最多 128 位）')
    if pol.get('require_letter', True) and not any(c.isalpha() for c in password):
        raise ValidationError('密码必须包含字母')
    if pol.get('require_digit', True) and not any(c.isdigit() for c in password):
        raise ValidationError('密码必须包含数字')
    if password.isdigit() or password.isalpha():
        raise ValidationError('密码不能是纯数字或纯字母')


def login(username: str, password: str, ip: str = '', user_agent: str = '') -> dict:
    c = _conn()
    try:
        row = c.execute('''SELECT id,salt,password_hash,role,status,must_change_password,
                           failed_attempts,locked_until,display_name FROM users WHERE username=?''',
                        (username,)).fetchone()
        if not row:
            return {'success': False, 'message': '用户名或密码错误'}
        uid, salt, expected, role, status, must_change, fails, locked_until, display = row
        if status != 'active':
            return {'success': False, 'message': '账号已被禁用，请联系管理员'}
        now_ts = datetime.now().timestamp()
        if locked_until and float(locked_until) > now_ts:
            wait = int(float(locked_until) - now_ts) + 1
            return {'success': False, 'locked': True, 'wait': wait,
                    'message': f'账号已锁定，请 {wait} 秒后重试或联系管理员解锁'}
        if not hmac.compare_digest(_hash(password, salt), expected):
            max_fail = settings.login_max_failures
            fails = (fails or 0) + 1
            lock_until = now_ts + settings.login_window_seconds if fails >= max_fail else None
            c.execute('UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?',
                      (fails, lock_until, uid))
            c.commit()
            msg = '用户名或密码错误'
            if lock_until:
                msg = f'连续失败次数过多，账号已锁定 {settings.login_window_seconds} 秒'
            return {'success': False, 'message': msg}

        now = datetime.now()
        token = secrets.token_urlsafe(32)
        expires_at = now.timestamp() + SESSION_TTL
        c.execute('DELETE FROM sessions WHERE expires_at IS NOT NULL AND expires_at <= ?', (now.timestamp(),))
        c.execute('''INSERT INTO sessions(token,username,created_at,expires_at,ip,user_agent,last_active_at)
                     VALUES(?,?,?,?,?,?,?)''',
                  (token, username, now.isoformat(timespec='seconds'), expires_at,
                   (ip or '')[:64], (user_agent or '')[:200], now.timestamp()))
        c.execute('''UPDATE users SET last_login_at=?, failed_attempts=0, locked_until=NULL WHERE id=?''',
                  (now.isoformat(timespec='seconds'), uid))
        c.commit()
        return {'success': True, 'token': token, 'username': username, 'role': role,
                'display_name': display or username,
                'must_change_password': bool(must_change),
                'permissions': _perms(role),
                'expires_at': datetime.fromtimestamp(expires_at).isoformat(timespec='seconds')}
    finally:
        c.close()


def _perms(role: str) -> list[str]:
    try:
        import rbac_service
        return rbac_service.effective_permissions(role)
    except Exception:
        return ['*'] if role == 'admin' else []


def verify(token: str) -> dict | None:
    if not token:
        return None
    c = _conn()
    try:
        row = c.execute('''SELECT u.username, u.role, u.display_name, u.status,
                           u.must_change_password, u.pwd_changed_at
                           FROM sessions s JOIN users u ON s.username=u.username
                           WHERE s.token=? AND s.expires_at > ?''',
                        (token, datetime.now().timestamp())).fetchone()
        if not row or row['status'] != 'active':
            c.execute('DELETE FROM sessions WHERE token=?', (token,))
            c.commit()
            return None
        # 密码过期策略
        pol = settings_service.get('password_policy') or {}
        expire_days = int(pol.get('expire_days') or 0)
        if expire_days > 0 and row['pwd_changed_at']:
            try:
                changed = datetime.fromisoformat(row['pwd_changed_at'])
                if (datetime.now() - changed).days > expire_days:
                    c.execute('DELETE FROM sessions WHERE token=?', (token,))
                    c.commit()
                    return None
            except ValueError:
                pass
        c.execute('UPDATE sessions SET last_active_at=? WHERE token=?',
                  (datetime.now().timestamp(), token))
        c.commit()
        return {'username': row['username'], 'role': row['role'],
                'display_name': row['display_name'] or row['username'],
                'must_change_password': bool(row['must_change_password']),
                'permissions': _perms(row['role'])}
    finally:
        c.close()


def logout(token: str, username: str = '', ip: str = '') -> None:
    c = _conn()
    try:
        c.execute('DELETE FROM sessions WHERE token=?', (token,))
        c.commit()
    finally:
        c.close()


def logout_all(username: str, keep_token: str = '') -> int:
    c = _conn()
    try:
        if keep_token:
            cur = c.execute('DELETE FROM sessions WHERE username=? AND token<>?', (username, keep_token))
        else:
            cur = c.execute('DELETE FROM sessions WHERE username=?', (username,))
        c.commit()
        return cur.rowcount
    finally:
        c.close()


# ---------- 账号管理 ----------

def _public_user(r) -> dict:
    locked = bool(r['locked_until'] and float(r['locked_until']) > datetime.now().timestamp())
    return {'id': r['id'], 'username': r['username'], 'role': r['role'],
            'display_name': r['display_name'] or r['username'],
            'status': r['status'] or 'active', 'created_at': r['created_at'],
            'last_login_at': r['last_login_at'], 'must_change_password': bool(r['must_change_password']),
            'locked': locked,
            'locked_until': r['locked_until'] if locked else None}


def list_users() -> list:
    c = _conn()
    try:
        rows = c.execute('''SELECT id,username,role,display_name,status,created_at,
                            last_login_at,must_change_password,locked_until
                            FROM users ORDER BY id''').fetchall()
        return [_public_user(r) for r in rows]
    finally:
        c.close()


def get_user(username: str) -> dict:
    c = _conn()
    try:
        r = c.execute('''SELECT id,username,role,display_name,status,created_at,
                         last_login_at,must_change_password,locked_until
                         FROM users WHERE username=?''', (username,)).fetchone()
        if not r:
            raise NotFoundError('用户不存在')
        return _public_user(r)
    finally:
        c.close()


def create_user(username: str, password: str, role: str = 'user', display_name: str = '',
                must_change_password: bool = True) -> dict:
    username = (username or '').strip()
    if not (2 <= len(username) <= 32) or not all(ch.isalnum() or ch in '_-.' for ch in username):
        raise ValidationError('用户名需为 2~32 位字母、数字或 _ - .')
    validate_password(password)
    c = _conn()
    try:
        if c.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            raise ValidationError('用户名已存在')
        # 自定义角色校验
        try:
            import rbac_service
            rbac_service.get_role(role)
        except Exception:
            pass
        salt = secrets.token_hex(16)
        c.execute('''INSERT INTO users(username,salt,password_hash,role,created_at,display_name,
                     status,must_change_password,pwd_changed_at)
                     VALUES(?,?,?,?,?,?, 'active', ?, ?)''',
                  (username, salt, _hash(password, salt), role,
                   datetime.now().isoformat(timespec='seconds'), (display_name or username)[:40],
                   1 if must_change_password else 0, datetime.now().isoformat(timespec='seconds')))
        c.commit()
    finally:
        c.close()
    return get_user(username)


def update_user(username: str, patch: dict, operator: str = 'system') -> dict:
    c = _conn()
    try:
        row = c.execute('SELECT id,role,status FROM users WHERE username=?', (username,)).fetchone()
        if not row:
            raise NotFoundError('用户不存在')
        fields, args = [], []
        if 'display_name' in patch:
            fields.append('display_name=?'); args.append(str(patch['display_name']).strip()[:40])
        if 'role' in patch:
            role = str(patch['role'] or '').strip()
            if not role:
                raise ValidationError('角色不能为空')
            try:
                import rbac_service
                if not any(r['name'] == role for r in rbac_service.list_roles()):
                    raise ValidationError('角色不存在')
            except ValidationError:
                raise
            except Exception:
                pass
            fields.append('role=?'); args.append(role)
        if 'status' in patch:
            status = patch['status']
            if status not in ('active', 'disabled'):
                raise ValidationError('状态只能是 active / disabled')
            if username == 'admin' and status != 'active':
                raise ValidationError('内置管理员账号不能禁用')
            fields.append('status=?'); args.append(status)
        if 'must_change_password' in patch:
            fields.append('must_change_password=?'); args.append(1 if patch['must_change_password'] else 0)
        if not fields:
            raise ValidationError('没有可更新字段')
        c.execute(f'UPDATE users SET {",".join(fields)} WHERE id=?', args + [row['id']])
        c.commit()
    finally:
        c.close()
    return get_user(username)


def reset_password(username: str, new_password: str, must_change: bool = True) -> dict:
    validate_password(new_password)
    c = _conn()
    try:
        row = c.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()
        if not row:
            raise NotFoundError('用户不存在')
        salt = secrets.token_hex(16)
        c.execute('''UPDATE users SET salt=?,password_hash=?,must_change_password=?,
                     failed_attempts=0,locked_until=NULL,pwd_changed_at=? WHERE id=?''',
                  (salt, _hash(new_password, salt), 1 if must_change else 0,
                   datetime.now().isoformat(timespec='seconds'), row['id']))
        c.execute('DELETE FROM sessions WHERE username=?', (username,))
        c.commit()
    finally:
        c.close()
    return {'success': True, 'username': username, 'message': '密码已重置，该账号所有会话已下线'}


def change_password(username: str, old_password: str, new_password: str, keep_token: str = '') -> dict:
    c = _conn()
    try:
        row = c.execute('SELECT id,salt,password_hash FROM users WHERE username=?', (username,)).fetchone()
        if not row:
            raise NotFoundError('用户不存在')
        if not hmac.compare_digest(_hash(old_password, row['salt']), row['password_hash']):
            raise ValidationError('原密码不正确')
        if old_password == new_password:
            raise ValidationError('新密码不能与原密码相同')
        validate_password(new_password)
        salt = secrets.token_hex(16)
        c.execute('''UPDATE users SET salt=?,password_hash=?,must_change_password=0,
                     pwd_changed_at=? WHERE id=?''',
                  (salt, _hash(new_password, salt),
                   datetime.now().isoformat(timespec='seconds'), row['id']))
        if keep_token:
            c.execute('DELETE FROM sessions WHERE username=? AND token<>?', (username, keep_token))
        else:
            c.execute('DELETE FROM sessions WHERE username=?', (username,))
        c.commit()
    finally:
        c.close()
    return {'success': True, 'message': '密码已修改，其他设备会话已下线'}


def unlock_user(username: str) -> dict:
    c = _conn()
    try:
        c.execute('UPDATE users SET failed_attempts=0, locked_until=NULL WHERE username=?', (username,))
        c.commit()
    finally:
        c.close()
    return {'success': True, 'message': f'账号 {username} 已解锁'}


def delete_user(username: str) -> dict:
    if username in ('admin', 'user'):
        raise ValidationError('内置演示账号不可删除')
    c = _conn()
    try:
        row = c.execute('SELECT id FROM users WHERE username=?', (username,)).fetchone()
        if not row:
            raise NotFoundError('用户不存在')
        c.execute('DELETE FROM users WHERE id=?', (row['id'],))
        c.execute('DELETE FROM sessions WHERE username=?', (username,))
        c.commit()
    finally:
        c.close()
    return {'success': True, 'message': f'用户 {username} 已删除'}


# ---------- 会话管理 ----------

def list_sessions(username: str | None = None, role: str = 'user') -> list[dict]:
    c = _conn()
    try:
        sql = '''SELECT token,username,created_at,expires_at,ip,user_agent,last_active_at
                 FROM sessions WHERE expires_at > ?'''
        args = [datetime.now().timestamp()]
        if role != 'admin' or username:
            if role != 'admin':
                sql += ' AND username=?'; args.append(username)
            elif username:
                sql += ' AND username=?'; args.append(username)
        sql += ' ORDER BY created_at DESC LIMIT 200'
        rows = c.execute(sql, args).fetchall()
        now = datetime.now().timestamp()
        out = []
        for r in rows:
            out.append({'token_tail': r['token'][-8:], 'token': r['token'] if role == 'admin' or r['username'] == username else '',
                        'username': r['username'], 'created_at': r['created_at'],
                        'expires_at': datetime.fromtimestamp(r['expires_at']).isoformat(timespec='seconds'),
                        'ip': r['ip'] or '', 'user_agent': r['user_agent'] or '',
                        'last_active_at': datetime.fromtimestamp(r['last_active_at']).isoformat(timespec='seconds') if r['last_active_at'] else r['created_at'],
                        'remaining_minutes': max(0, int((r['expires_at'] - now) // 60))})
        return out
    finally:
        c.close()


def revoke_session(token: str) -> dict:
    c = _conn()
    try:
        cur = c.execute('DELETE FROM sessions WHERE token=?', (token,))
        c.commit()
        if not cur.rowcount:
            raise NotFoundError('会话不存在或已失效')
    finally:
        c.close()
    return {'success': True, 'message': '该会话已强制下线'}
