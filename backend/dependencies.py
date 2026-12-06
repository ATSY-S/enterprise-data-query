"""FastAPI 依赖注入：鉴权、用户上下文统一在此处理。

路由层只需声明 Depends(get_current_user) / Depends(require_admin)，
不再每个接口手写 Header 解析和角色判断。
"""
from typing import Annotated

from fastapi import Depends, Header

import auth
from exceptions import AuthenticationError, PermissionDeniedError


def get_current_user(authorization: Annotated[str | None, Header()] = None) -> dict:
    """解析 Bearer Token；缺失、伪造或过期一律按未登录处理。"""
    if not authorization or not authorization.startswith('Bearer '):
        raise AuthenticationError()
    user = auth.verify(authorization[7:].strip())
    if not user:
        raise AuthenticationError('登录已过期，请重新登录')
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


# 常用依赖别名，减少路由层重复声明
CurrentUser = Annotated[dict, Depends(get_current_user)]
OptionalUser = Annotated[dict | None, Depends(get_optional_user)]
AdminUser = Annotated[dict, Depends(require_admin)]
LoggedInUser = Annotated[dict, Depends(require_login)]
