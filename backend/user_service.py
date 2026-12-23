"""账号生命周期服务：列表 / 新建 / 禁用 / 改角色 / 重置密码 / 个人资料。"""
import secrets
import string

import auth
import rbac_service
import settings_service
from exceptions import NotFoundError, ValidationError


def _force_change_default() -> bool:
    """「新用户 / 重置后首次登录强制改密」开关：来自系统设置 password_policy。"""
    try:
        return bool((settings_service.get('password_policy') or {}).get('force_change_default', True))
    except Exception:
        return True


def _random_password(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pwd = 'Dq' + ''.join(secrets.choice(alphabet) for _ in range(length - 2))
        if any(c.isalpha() for c in pwd) and any(c.isdigit() for c in pwd) and any(c.islower() for c in pwd) \
                and any(c.isupper() for c in pwd):
            return pwd


def list_users_with_roles() -> list[dict]:
    roles = {r['name']: r['label'] for r in rbac_service.list_roles()}
    out = auth.list_users()
    for u in out:
        u['role_label'] = roles.get(u['role'], u['role'])
    return out


def create_user(payload: dict, admin: dict | None = None) -> dict:
    username = str(payload.get('username') or '').strip()
    password = payload.get('password') or ''
    role = str(payload.get('role') or 'user').strip()
    display = str(payload.get('display_name') or '').strip()
    if role not in {r['name'] for r in rbac_service.list_roles()}:
        raise ValidationError(f'角色不存在：{role}')
    if not password:
        password = _random_password()
        generated = True
    else:
        generated = False
    must_change = bool(payload.get('must_change_password', _force_change_default()))
    user = auth.create_user(username, password, role, display,
                            must_change_password=must_change)
    result = {'success': True, 'user': user, 'user_info': user,
              'message': f'用户 {username} 已创建'}
    if generated:
        result['temp_password'] = password
        result['message'] += f'，初始密码：{password}'
    return result


def update_user(username: str, payload: dict, admin: dict | None = None) -> dict:
    if not payload:
        raise ValidationError('没有可更新字段')
    patch = {}
    for k in ('display_name', 'role', 'status', 'must_change_password'):
        if k in payload:
            patch[k] = payload[k]
    if username == 'admin' and patch.get('role') and patch['role'] != 'admin':
        raise ValidationError('内置管理员角色不可降级')
    if username == (admin or {}).get('username') and patch.get('status') == 'disabled':
        raise ValidationError('不能禁用自己的账号')
    if patch.get('status') == 'disabled':
        auth.logout_all(username)
    user = auth.update_user(username, patch)
    return {'success': True, 'user': user, 'message': f'用户 {username} 已更新'}


def reset_password(username: str, new_password: str | None, admin: dict | None = None) -> dict:
    if not new_password:
        new_password = _random_password()
        generated = True
    else:
        generated = False
    auth.reset_password(username, new_password, must_change=_force_change_default())
    res = {'success': True, 'username': username, 'code': 'TEMP_PWD' if generated else 'OK',
           'message': f'用户 {username} 密码已重置，所有会话已下线'}
    if generated:
        res['temp_password'] = new_password
        res['message'] += f'，临时密码：{new_password}'
    return res


def delete_user(username: str, admin: dict | None = None) -> dict:
    return auth.delete_user(username)


def update_profile(user: dict, payload: dict) -> dict:
    patch = {}
    if 'display_name' in payload:
        name = str(payload['display_name']).strip()
        if not name or len(name) > 40:
            raise ValidationError('显示名称需为 1~40 个字符')
        patch['display_name'] = name
    if not patch:
        raise ValidationError('没有可更新字段')
    u = auth.update_user(user['username'], patch)
    return {'success': True, 'user': u, 'message': '个人资料已更新'}
