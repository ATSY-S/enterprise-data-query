"""FastAPI 依赖注入：鉴权、权限点、首次登录改密拦截统一在此处理。"""
from typing import Annotated

from fastapi import Depends, Header, Request

import auth
from exceptions import AuthenticationError, PermissionDeniedError

# 首次登录强制改密期间仍允许访问的接口
_CHANGE_PWD_ALLOW = {'/api/me', '/api/auth/change-password', '/api/logout', '/api/notifications',
                     '/api/notifications/unread-count'}


def get_current_user(request: Request,
                     authorization: Annotated[str | None, Header()] = None) -> dict:
    """解析 Bearer Token；缺失、伪造或过期一律按未登录处理。"""
    if not authorization or not authorization.startswith('Bearer '):
        raise AuthenticationError()
    user = auth.verify(authorization[7:].strip())
    if not user:
        raise AuthenticationError('登录已过期，请重新登录')
    if user.get('must_change_password') and request.url.path not in _CHANGE_PWD_ALLOW:
        raise PermissionDeniedError('首次登录或密码被重置后需先修改密码')
    user['token'] = authorization[7:].strip()
    return user


def get_optional_user(authorization: Annotated[str | None, Header()] = None) -> dict | None:
    """可选身份：只用于健康检查、注销这类不强制登录的接口。"""
    if not authorization or not authorization.startswith('Bearer '):
        return None
    return auth.verify(authorization[7:].strip())


def require_login(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    """要求已登录（语义与 get_current_user 一致，保留别名便于路由自解释）。"""
    return user


def require_admin(user: Annotated[dict, Depends(get_current_user)]) -> dict:
    """要求管理员角色。"""
    if user['role'] != 'admin':
        raise PermissionDeniedError('仅管理员可执行此操作')
    return user


def require_permission(perm: str):
    """生成权限点依赖：require_permission('metrics:manage')。"""
    def _dep(user: Annotated[dict, Depends(get_current_user)]) -> dict:
        import rbac_service
        rbac_service.require_perm(user, perm)
        return user
    return _dep


# 常用依赖别名，减少路由层重复声明
CurrentUser = Annotated[dict, Depends(get_current_user)]
OptionalUser = Annotated[dict | None, Depends(get_optional_user)]
AdminUser = Annotated[dict, Depends(require_admin)]
LoggedInUser = Annotated[dict, Depends(require_login)]
