"""API 路由层：只做参数校验、鉴权声明、调用服务、封装响应。

大厂规范要点：
- 路由不含业务逻辑（统计、语义格式化、SQL 编排、权限判断都在 service 层）
- 鉴权用 FastAPI Depends，不重复手写 Header 解析；敏感操作按权限点校验
- 业务异常由全局处理器统一转响应（exceptions.py）
- 每个请求带 request_id，响应注入安全头，日志可追踪
"""
import json
import queue
import threading
import time
from typing import Any

from fastapi import Body, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import api_key_service
import audit_service
import auth
import backup_service
import cache_service
import conversation_service
import datasource_service
import eval_service
import favorite_service
import feedback_service
import import_service
import monitor_service
import notification_service
import query_service
import rbac_service
import report_service
import request_service
import search_service
import semantic_store
import settings_service
import share_service
import stats_service
import store
import user_service
from chart_service import build_chart
from config import OUTPUT_DIR
from config import settings
from dependencies import AdminUser, CurrentUser, LoggedInUser, require_permission
from exceptions import (AppError, NotFoundError, PermissionDeniedError,
                        RateLimitError, ValidationError)
from labels import column_labels
from logging_config import get_logger, new_request_id, setup_logging
from rate_limit import SlidingWindowLimiter
from schemas import (ApiResponse, ExecuteRequest, FeedbackRequest, ImportRequest,
                     LoginRequest, QueryRequest, ReviewRequest, SQLRequest)
from tools import (execute_sql, export_history_csv, get_statistics, list_history,
                   save_history)

setup_logging()
logger = get_logger('api')

# ---------- 限流器（进程内） ----------
_login_fails = SlidingWindowLimiter(settings.login_max_failures, settings.login_window_seconds)
_login_probe = SlidingWindowLimiter(settings.login_max_failures * 4, settings.login_window_seconds)
_llm_calls = SlidingWindowLimiter(settings.query_rate_limit, settings.query_rate_window)
_sql_execs = SlidingWindowLimiter(settings.query_rate_limit * 3, settings.query_rate_window)
_feedback_calls = SlidingWindowLimiter(settings.query_rate_limit * 6, settings.query_rate_window)
_api_key_limiters: dict[int, SlidingWindowLimiter] = {}


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else 'unknown'


def _enforce(limiter: SlidingWindowLimiter, key: str, action: str) -> None:
    allowed, wait = limiter.hit(key)
    if not allowed:
        raise RateLimitError(f'{action}过于频繁，请 {wait} 秒后重试',
                             headers={'Retry-After': str(wait)})


def _audit(request: Request, user: dict | None, action: str, target: str = '',
           result: str = 'success', detail: Any = None) -> None:
    audit_service.log(username=(user or {}).get('username', ''), role=(user or {}).get('role', ''),
                      action=action, target=target, result=result, detail=detail,
                      ip=_client_ip(request),
                      request_id=getattr(request.state, 'rid', ''))


MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def _read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationError('文件超过 10 MB 上限，请拆分后再上传')
    return data


app = FastAPI(title='企业数据智能查询系统 API', version='1.0.0')
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(',') if o.strip()],
    allow_methods=['*'],
    allow_headers=['*'],
)


# ---------- 中间件：请求 ID、安全头、接口文档访问控制 ----------
@app.middleware('http')
async def request_context(request: Request, call_next):
    rid = new_request_id()
    request.state.rid = rid
    path = request.url.path
    # 接口文档保护：生产或配置为 admin 时仅管理员可访问
    if path in ('/docs', '/redoc', '/openapi.json'):
        access = settings_service.get('docs_access') or 'admin'
        if settings.app_env == 'prod' or access == 'admin':
            token = request.headers.get('authorization', '')
            token = token[7:].strip() if token.startswith('Bearer ') else request.query_params.get('token', '')
            user = auth.verify(token) if token else None
            if not user or user.get('role') != 'admin':
                return JSONResponse(status_code=403, content={
                    'code': 403, 'message': '接口文档仅管理员可访问（请携带管理员 Token）', 'data': None})
    response = await call_next(request)
    response.headers['X-Request-ID'] = rid
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "connect-src 'self' http://127.0.0.1:8600 http://localhost:8600 http://127.0.0.1:8601 http://localhost:8601; "
        "font-src 'self' data:; frame-ancestors 'self'")
    return response


@app.exception_handler(AppError)
async def app_error_handler(_request, exc: AppError):
    logger.warning('业务异常: %s | detail=%s', exc.message, exc.detail)
    return JSONResponse(
        status_code=exc.code,
        content={'code': exc.code, 'message': exc.message, 'data': exc.detail},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(_request, exc: RequestValidationError):
    return JSONResponse(
        status_code=400,
        content={'code': 400, 'message': '参数校验失败', 'data': exc.errors()},
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={'code': exc.status_code, 'message': str(exc.detail), 'data': None},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_request, exc: Exception):
    logger.exception('未处理异常: %s', exc)
    return JSONResponse(status_code=500, content={'code': 500, 'message': '服务器内部错误', 'data': None})


def ok(data: Any) -> ApiResponse:
    return ApiResponse(data=data)


# 启动初始化：建表、角色、默认数据源恢复（幂等）
store.ensure_tables()
auth.init_users()
rbac_service.seed_roles()
try:
    datasource_service.load_active_on_startup()
except Exception:
    logger.exception('恢复数据源配置失败')


def _start_alert_scheduler() -> None:
    """后台告警巡检：定时评估失败率 / 模型失败 / 慢查询，命中后写 alerts 并通知管理员。

    不依赖是否有人打开监控页；间隔由 ALERT_CHECK_SECONDS 控制，0 表示关闭。
    """
    interval = settings.alert_check_seconds
    if interval <= 0:
        logger.info('后台告警巡检已关闭（ALERT_CHECK_SECONDS=0）')
        return
    stop = threading.Event()

    def _loop():
        while not stop.wait(interval):
            try:
                monitor_service.evaluate_alerts()
            except Exception:
                logger.exception('后台告警巡检失败')

    threading.Thread(target=_loop, name='alert-scheduler', daemon=True).start()
    logger.info('后台告警巡检已启动，间隔 %s 秒', interval)


try:
    _start_alert_scheduler()
except Exception:
    logger.exception('启动后台告警巡检失败')


def _start_backup_scheduler() -> None:
    """后台自动备份：按系统设置中的 backup 策略到点做快照并清理过期自动备份。

    检查间隔由 BACKUP_CHECK_SECONDS 控制（默认 60 秒），0 表示关闭；是否启用、
    备份周期、保留份数都在「设置 → 告警与保留」里改，不重启即时生效。
    """
    interval = settings.backup_check_seconds
    if interval <= 0:
        logger.info('后台自动备份已关闭（BACKUP_CHECK_SECONDS=0）')
        return

    def _loop():
        stop = threading.Event()
        while not stop.wait(interval):
            try:
                res = backup_service.run_auto_backup_if_due()
                if res:
                    logger.info('自动备份完成：%s，清理旧备份 %s 份', res.get('filename'), len(res.get('pruned') or []))
            except Exception:
                logger.exception('自动备份失败')

    threading.Thread(target=_loop, name='backup-scheduler', daemon=True).start()
    logger.info('后台自动备份已启动，检查间隔 %s 秒', interval)


try:
    _start_backup_scheduler()
except Exception:
    logger.exception('启动后台自动备份失败')


# ---------- 健康检查 ----------
@app.get('/api/health')
def health() -> ApiResponse:
    return ok({'status': 'ok', 'version': '1.0.0'})


@app.get('/api/health/db')
def health_db(user: CurrentUser) -> ApiResponse:
    return ok(datasource_service.health())


@app.get('/api/agreement')
def agreement_info() -> ApiResponse:
    """当前生效的用户协议版本（公开只读；登录后查看协议页与登录审计均以此为准）。"""
    import settings_service
    return ok({'version': settings_service.get('agreement_version') or 'v1.0',
               'effective_date': '2026-01-01',
               'note': '登录并使用本系统即视为已阅读并同意当前版本协议'})


# ---------- 认证 ----------
@app.post('/api/login')
def login(req: LoginRequest, request: Request) -> ApiResponse:
    ip = _client_ip(request)
    fail_key = f'{ip}|{req.username}'
    allowed, wait = _login_fails.check(fail_key)
    if not allowed:
        raise RateLimitError(f'该账号连续登录失败次数过多，请 {wait} 秒后重试',
                             headers={'Retry-After': str(wait)})
    _enforce(_login_probe, ip, '登录尝试')
    ua = request.headers.get('user-agent', '')
    result = auth.login(req.username, req.password, ip=ip, user_agent=ua)
    if result['success']:
        _login_fails.reset(fail_key)
        logger.info('登录成功: %s from %s', result['username'], ip)
        audit_service.log(result['username'], 'auth.login', result['username'], 'success',
                          {'ip': ip, 'agreement_version': settings_service.get('agreement_version') or 'v1.0'},
                          ip=ip, role=result.get('role', ''))
    else:
        _login_fails.hit(fail_key)
        logger.warning('登录失败: %s from %s', req.username, ip)
        audit_service.log(req.username, 'auth.login_fail', req.username, 'fail',
                          {'reason': result.get('message', '')}, ip=ip)
    return ok(result)


@app.post('/api/logout')
def logout(request: Request, authorization: str | None = Header(None)) -> ApiResponse:
    token = authorization[7:].strip() if authorization and authorization.startswith('Bearer ') else ''
    user = auth.verify(token) if token else None
    if token:
        auth.logout(token)
        if user:
            audit_service.log(user['username'], 'auth.logout', user['username'], 'success',
                              ip=_client_ip(request), role=user.get('role', ''))
    return ok({'success': True})


@app.get('/api/me')
def me(user: CurrentUser) -> ApiResponse:
    role = rbac_service.get_role(user['role'])
    return ok({**user, 'role_label': role.get('label', user['role']),
               'permissions': rbac_service.effective_permissions(user['role']),
               'role_config': {k: role.get(k) for k in ('row_scope', 'mask_columns', 'allowed_tables')}})


@app.get('/api/users')
def users(_admin: AdminUser) -> ApiResponse:
    return ok(user_service.list_users_with_roles())


@app.post('/api/users')
def create_user(request: Request, payload: dict = Body(...), admin: AdminUser = None) -> ApiResponse:
    u = user_service.create_user(payload, admin)
    info = u.get('user') or u.get('user_info') or {}
    _audit(request, admin, 'user.create', info.get('username', payload.get('username', '')),
           detail={'role': info.get('role', payload.get('role', ''))})
    return ok(u)


@app.put('/api/users/{username}')
def update_user(username: str, request: Request, payload: dict = Body(...),
                admin: AdminUser = None) -> ApiResponse:
    u = user_service.update_user(username, payload, admin)
    action = 'user.update'
    if payload.get('status') == 'disabled':
        action = 'user.disable'
    elif payload.get('status') == 'active':
        action = 'user.enable'
    _audit(request, admin, action, username, detail=payload)
    return ok(u)


@app.post('/api/users/{username}/reset-password')
def reset_user_password(username: str, request: Request, payload: dict = Body(default={}),
                        admin: AdminUser = None) -> ApiResponse:
    res = user_service.reset_password(username, payload.get('new_password') if payload else None, admin)
    _audit(request, admin, 'auth.reset_password', username)
    return ok(res)


@app.post('/api/users/{username}/unlock')
def unlock_user(username: str, request: Request, admin: AdminUser = None) -> ApiResponse:
    res = auth.unlock_user(username)
    _audit(request, admin, 'auth.unlock', username)
    return ok(res)


@app.post('/api/users/{username}/force-logout')
def force_logout(username: str, request: Request, admin: AdminUser = None) -> ApiResponse:
    n = auth.logout_all(username)
    _audit(request, admin, 'auth.force_logout', username, detail={'sessions': n})
    return ok({'success': True, 'message': f'已强制下线 {n} 个会话'})


@app.delete('/api/users/{username}')
def delete_user(username: str, request: Request, admin: AdminUser = None) -> ApiResponse:
    res = user_service.delete_user(username, admin)
    _audit(request, admin, 'user.delete', username)
    return ok(res)


# ---------- 角色与权限 ----------
@app.get('/api/permissions')
def permissions(_user: CurrentUser) -> ApiResponse:
    return ok([{'value': p, 'label': rbac_service.PERM_LABELS.get(p, p)} for p in rbac_service.ALL_PERMS])


@app.get('/api/roles')
def list_roles(_user: CurrentUser) -> ApiResponse:
    return ok(rbac_service.list_roles())


@app.post('/api/roles/{name}')
def save_role(name: str, request: Request, payload: dict = Body(...),
              admin: AdminUser = None) -> ApiResponse:
    role = rbac_service.save_role(name, payload, admin['username'])
    _audit(request, admin, 'role.save', name, detail={'permissions': role['permissions']})
    return ok(role)


@app.delete('/api/roles/{name}')
def delete_role(name: str, request: Request, admin: AdminUser = None) -> ApiResponse:
    rbac_service.delete_role(name)
    _audit(request, admin, 'role.delete', name)
    return ok({'success': True, 'message': f'角色 {name} 已删除'})


# ---------- 个人账号与会话 ----------
@app.put('/api/auth/profile')
def update_profile(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    return ok(user_service.update_profile(user, payload))


@app.post('/api/auth/change-password')
def change_password(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    res = auth.change_password(user['username'], payload.get('old_password', ''),
                               payload.get('new_password', ''), keep_token=user.get('token', ''))
    _audit(request, user, 'auth.change_password', user['username'])
    return ok(res)


@app.get('/api/auth/sessions')
def my_sessions(user: CurrentUser, all: int = 0) -> ApiResponse:
    if all and user['role'] == 'admin':
        return ok(auth.list_sessions(role='admin'))
    return ok(auth.list_sessions(username=user['username'], role='user'))


@app.delete('/api/auth/sessions/{token}')
def revoke_session(token: str, request: Request, user: CurrentUser = None) -> ApiResponse:
    if user['role'] != 'admin':
        # 普通用户只能删自己的会话
        own = {s['token'] for s in auth.list_sessions(username=user['username'], role='user')}
        if token not in own:
            raise PermissionDeniedError('只能下线自己的会话')
    res = auth.revoke_session(token)
    _audit(request, user, 'auth.force_logout', token[-8:])
    return ok(res)


@app.post('/api/auth/logout-all')
def logout_all(request: Request, user: CurrentUser = None) -> ApiResponse:
    n = auth.logout_all(user['username'], keep_token=user.get('token', ''))
    _audit(request, user, 'auth.force_logout', user['username'], detail={'sessions': n})
    return ok({'success': True, 'message': f'已退出其他 {n} 个设备'})


# ---------- 操作审计 ----------
@app.get('/api/audit')
def audit_list(user: CurrentUser, page: int = 1, page_size: int = 20, username: str = None,
               action: str = None, result: str = None, keyword: str = None,
               start: str = None, end: str = None) -> ApiResponse:
    rbac_service.require_perm(user, 'audit:view')
    return ok(audit_service.list_logs(page, page_size, username, action, result, keyword, start, end))


@app.get('/api/audit/export')
def audit_export(request: Request, user: CurrentUser, username: str = None, action: str = None,
                 result: str = None, keyword: str = None, start: str = None,
                 end: str = None) -> Response:
    rbac_service.require_perm(user, 'audit:view')
    res = audit_service.export_csv(username, action, result, keyword, start, end)
    _audit(request, user, 'export.history', 'audit', detail={'count': res['count']})
    return Response(content=res['text'], media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{res["filename"]}"'})


@app.post('/api/audit/purge')
def audit_purge(request: Request, payload: dict = Body(default={}), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'audit:view')
    days = int(payload.get('days') or settings_service.get('audit_retention_days') or 90)
    res = audit_service.purge(days, user['username'])
    _audit(request, user, 'audit.purge', f'{days} 天', detail={'archived': res.get('archived')})
    return ok(res)


# ---------- 查询 ----------
@app.post('/api/preview')
def preview(req: SQLRequest, user: CurrentUser) -> ApiResponse:
    """只生成 SQL，不执行（人工确认模式第一步）。"""
    _enforce(_llm_calls, user['username'], '查询')
    return ok(query_service.preview(req.question, user=user, username=user['username']))


@app.post('/api/execute')
def execute(req: ExecuteRequest, request: Request, user: CurrentUser) -> ApiResponse:
    """执行用户确认过的 SQL（权限校验 + 行级范围 + 留痕）。"""
    rbac_service.require_perm(user, 'query:sql')
    _enforce(_sql_execs, user['username'], 'SQL 执行')
    rbac_service.check_allowed_tables(req.sql, user)
    scoped_sql = rbac_service.apply_row_scope(req.sql, user)
    t0 = time.perf_counter()
    result = execute_sql(scoped_sql, username=user['username'])
    elapsed = round(time.perf_counter() - t0, 2)
    data, masked_cols = rbac_service.mask_rows(result['data'], user)
    result = {**result, 'data': data}
    history_id = save_history(req.question or '(人工确认模式)', req.sql, result['success'],
                              result['row_count'], elapsed, username=user['username'],
                              error=result['message'])
    payload: dict[str, Any] = {
        'history_id': history_id,
        'question': req.question, 'sql': req.sql,
        'success': result['success'], 'columns': result['columns'],
        'column_labels': column_labels(result['columns']),
        'data': result['data'], 'row_count': result['row_count'],
        'total_rows': result.get('total_rows', result['row_count']),
        'truncated': result.get('truncated', False),
        'message': result['message'], 'retries': 0, 'error_type': None,
        'elapsed': elapsed, 'masked_columns': masked_cols,
        'advice': '' if result['success'] else 'SQL 执行失败，请检查后重新预览。',
    }
    if result['success'] and result['data']:
        data_json = json.dumps(result['data'], ensure_ascii=False, default=str)
        payload['statistics'] = get_statistics(data_json).get('data', {})
        if req.want_chart:
            payload['chart'] = build_chart(result['data'], result['columns'],
                                           title=req.question[:40], hint=req.question)
        try:
            import insight_service
            payload['insights'] = insight_service.generate_insights(result['columns'], result['data'], req.question)
        except Exception:
            payload['insights'] = []
    return ok(payload)


@app.post('/api/query')
def query(req: QueryRequest, request: Request, user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'query:ask')
    _enforce(_llm_calls, user['username'], '查询')
    logger.info('query: %s by %s', req.question, user['username'])
    res = query_service.query(req.question, req.want_chart, req.want_export,
                              username=user['username'], user=user,
                              conversation_id=req.conversation_id,
                              want_insights=req.want_insights, clarify=req.clarify,
                              refresh=req.refresh)
    if res.get('export_path'):
        _audit(request, user, 'export.excel', res['export_path'], detail={'question': req.question})
    return ok(res)


@app.post('/api/query/stream')
def query_stream(req: QueryRequest, request: Request, user: CurrentUser):
    """SSE 流式进度：step 事件（正在生成/执行/纠错）+ 最终 result 事件。"""
    rbac_service.require_perm(user, 'query:ask')
    _enforce(_llm_calls, user['username'], '查询')
    q: 'queue.Queue' = queue.Queue()
    holder: dict[str, Any] = {}

    def on_step(step):
        q.put({'event': 'step', 'data': step})

    def worker():
        try:
            res = query_service.query(req.question, req.want_chart, req.want_export,
                                      username=user['username'], user=user,
                                      conversation_id=req.conversation_id,
                                      want_insights=req.want_insights, clarify=req.clarify,
                                      on_step=on_step, refresh=req.refresh)
            holder['result'] = res
            q.put({'event': 'result', 'data': res})
        except Exception as e:
            q.put({'event': 'error', 'data': {'message': str(e)}})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        yield 'event: start\ndata: ' + json.dumps({'message': '开始处理'}, ensure_ascii=False) + '\n\n'
        while True:
            item = q.get()
            if item is None:
                break
            yield f"event: {item['event']}\ndata: " + json.dumps(item['data'], ensure_ascii=False, default=str) + '\n\n'
        if holder.get('result', {}).get('export_path'):
            _audit(request, user, 'export.excel', holder['result']['export_path'], detail={'question': req.question})

    return StreamingResponse(gen(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.get('/api/history')
def history(user: CurrentUser, page: int = 1, page_size: int = 20,
            keyword: str = None, status: str = None, feedback: str = None) -> ApiResponse:
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    role = 'admin' if rbac_service.has_perm(user, 'history:view_all') else user['role']
    res = list_history(page_size, username=user['username'], role=role,
                       offset=(page - 1) * page_size, keyword=keyword,
                       status=status, feedback=feedback)
    return ok({'items': res['data'], 'total': res['total'], 'page': page,
               'page_size': page_size, 'stats': res['stats']})


@app.get('/api/history/export')
def history_export(request: Request, user: CurrentUser, keyword: str = None, status: str = None,
                   feedback: str = None) -> Response:
    rbac_service.require_perm(user, 'history:export')
    role = 'admin' if rbac_service.has_perm(user, 'history:view_all') else user['role']
    res = export_history_csv(username=user['username'], role=role,
                             keyword=keyword, status=status, feedback=feedback)
    _audit(request, user, 'export.history', 'history', detail={'count': res['count']})
    return Response(content=res['text'], media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{res["filename"]}"'})


# ---------- 结果反馈 ----------
@app.post('/api/feedback')
def submit_feedback(req: FeedbackRequest, user: CurrentUser) -> ApiResponse:
    _enforce(_feedback_calls, user['username'], '提交反馈')
    return ok(feedback_service.rate(req.history_id, req.useful, req.note, user))


@app.get('/api/feedback/stats')
def feedback_stats(user: CurrentUser) -> ApiResponse:
    return ok(feedback_service.stats(user))


# ---------- 概览与语义层 ----------
@app.get('/api/tables')
def tables(_user: CurrentUser) -> ApiResponse:
    return ok(import_service.table_info())


@app.get('/api/stats')
def stats(_user: CurrentUser) -> ApiResponse:
    return ok(stats_service.overview())


@app.get('/api/semantics')
def semantics(user: CurrentUser, all: int = 0) -> ApiResponse:
    include = bool(all) and rbac_service.has_perm(user, 'metrics:manage')
    data = stats_service.semantics(include_unpublished=include)
    data['can_manage'] = rbac_service.has_perm(user, 'metrics:manage')
    return ok(data)


@app.post('/api/semantics')
def create_semantic(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:manage')
    item = semantic_store.create_item(payload, user['username'])
    _audit(request, user, 'semantic.create', f"{item['kind']}:{item['name']}", detail=item)
    return ok(item)


@app.put('/api/semantics/{item_id}')
def update_semantic(item_id: int, request: Request, payload: dict = Body(...),
                    user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:manage')
    item = semantic_store.update_item(item_id, payload, user['username'], payload.get('note', ''))
    _audit(request, user, 'semantic.update', f"{item['kind']}:{item['name']}", detail=payload)
    return ok(item)


@app.delete('/api/semantics/{item_id}')
def delete_semantic(item_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:manage')
    res = semantic_store.delete_item(item_id, user['username'])
    _audit(request, user, 'semantic.delete', str(item_id))
    return ok(res)


@app.post('/api/semantics/{item_id}/status')
def semantic_status(item_id: int, request: Request, payload: dict = Body(...),
                    user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:manage')
    item = semantic_store.set_status(item_id, payload.get('status', ''), user['username'],
                                     payload.get('note', ''))
    _audit(request, user, 'semantic.status', f"{item['kind']}:{item['name']}",
           detail={'status': item['status']})
    return ok(item)


@app.get('/api/semantics/{item_id}/versions')
def semantic_versions(item_id: int, user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:view')
    return ok(semantic_store.versions(item_id))


@app.post('/api/semantics/{item_id}/rollback')
def semantic_rollback(item_id: int, request: Request, payload: dict = Body(...),
                      user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'metrics:manage')
    item = semantic_store.rollback(item_id, int(payload.get('version') or 1), user['username'])
    _audit(request, user, 'semantic.rollback', f"{item['kind']}:{item['name']}",
           detail={'version': payload.get('version')})
    return ok(item)


@app.get('/api/semantics/trace')
def semantic_trace_api(question: str, user: CurrentUser) -> ApiResponse:
    import semantic
    allowed = rbac_service.allowed_tables(user)
    return ok(semantic.trace(question, allowed))


@app.get('/api/semantics/coverage')
def semantic_coverage_api(user: CurrentUser, all: int = 0) -> ApiResponse:
    """语义层覆盖率：字段说明 + 口径引用 + 口径完整度，供指标口径页展示缺口。"""
    import semantic
    rbac_service.require_perm(user, 'metrics:view')
    include = bool(all) and rbac_service.has_perm(user, 'metrics:manage')
    return ok(semantic.coverage(include_unpublished=include))


@app.get('/api/cache')
def cache_info(_admin: AdminUser) -> ApiResponse:
    return ok(cache_service.cache_info())


@app.post('/api/cache/clear')
def cache_clear(request: Request, admin: AdminUser = None) -> ApiResponse:
    cache_service.invalidate()
    _audit(request, admin, 'cache.clear', 'cache')
    return ok({'success': True, 'message': '缓存已清空'})


# ---------- 数据源 / 数据字典 / 备份 ----------
@app.get('/api/datasources')
def datasources(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    return ok({'items': datasource_service.list_datasources(),
               'health': datasource_service.health()})


@app.post('/api/datasources')
def create_datasource(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.create_datasource(payload, user['username'])
    _audit(request, user, 'datasource.create', res.get('id'), detail={'name': payload.get('name')})
    return ok(res)


@app.post('/api/datasources/test')
def test_datasource_new(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    return ok(datasource_service.test_datasource(payload))


@app.put('/api/datasources/{ds_id}')
def update_datasource(ds_id: int, request: Request, payload: dict = Body(...),
                      user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.update_datasource(ds_id, payload, user['username'])
    _audit(request, user, 'datasource.update', str(ds_id), detail={'name': payload.get('name')})
    return ok(res)


@app.delete('/api/datasources/{ds_id}')
def delete_datasource(ds_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.delete_datasource(ds_id)
    _audit(request, user, 'datasource.delete', str(ds_id))
    return ok(res)


@app.post('/api/datasources/{ds_id}/test')
def test_datasource(ds_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.test_datasource(ds_id)
    _audit(request, user, 'datasource.test', str(ds_id), result='success' if res['success'] else 'fail')
    return ok(res)


@app.post('/api/datasources/{ds_id}/activate')
def activate_datasource(ds_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.activate(ds_id, user['username'])
    _audit(request, user, 'datasource.activate', str(ds_id))
    return ok(res)


@app.post('/api/datasources/restore-default')
def restore_default_datasource(request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = datasource_service.restore_default(user['username'])
    _audit(request, user, 'datasource.activate', 'default')
    return ok(res)


@app.get('/api/slow-queries')
def slow_queries(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'monitor:view')
    return ok(datasource_service.slow_queries())


@app.get('/api/dictionary')
def dictionary(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    return ok(import_service.data_dictionary())


@app.get('/api/backups')
def backups(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    return ok(backup_service.list_backups())


@app.get('/api/backups/auto')
def backup_auto_status(user: CurrentUser) -> ApiResponse:
    """自动备份策略与最近一次执行情况（页面展示用）。"""
    rbac_service.require_perm(user, 'datasource:manage')
    return ok(backup_service.auto_backup_status())


@app.post('/api/backups')
def create_backup(request: Request, payload: dict = Body(default={}), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = backup_service.create_backup(user['username'], (payload or {}).get('note', ''))
    _audit(request, user, 'backup.create', res.get('filename'), detail={'size_kb': res.get('size_kb')})
    return ok(res)


@app.post('/api/backups/restore')
def restore_backup(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    res = backup_service.restore_backup(payload.get('filename', ''), user['username'])
    _audit(request, user, 'backup.restore', payload.get('filename', ''), detail=res)
    return ok(res)


@app.get('/api/backups/{filename}/download')
def download_backup(filename: str, request: Request, user: CurrentUser) -> FileResponse:
    rbac_service.require_perm(user, 'datasource:manage')
    p = backup_service.backup_path(filename)
    _audit(request, user, 'backup.download', filename)
    return FileResponse(p, filename=p.name)


# ---------- 数据接入 ----------
@app.post('/api/import/preview')
async def import_preview(_user: CurrentUser, file: UploadFile = File(...)) -> ApiResponse:
    result = import_service.parse_upload(file.filename or '', await _read_upload(file))
    result.pop('_df', None)
    return ok(result)


@app.post('/api/import/validate')
async def import_validate(_user: CurrentUser, file: UploadFile = File(...),
                          table: str = Form(...)) -> ApiResponse:
    parsed = import_service.parse_upload(file.filename or '', await _read_upload(file))
    if not parsed['success']:
        return ok(parsed)
    quality = import_service.validate_quality(parsed['_df'], table)
    return ok({k: v for k, v in quality.items() if k not in ('rows', 'metadata')})


@app.post('/api/import/commit')
async def import_commit(request: Request, admin: AdminUser = None, file: UploadFile = File(...),
                        table: str = Form(...), skip_invalid: bool = Form(False)) -> ApiResponse:
    parsed = import_service.parse_upload(file.filename or '', await _read_upload(file))
    if not parsed['success']:
        return ok(parsed)
    result = import_service.import_rows(parsed['_df'], table, parsed['columns'],
                                        username=admin['username'], source='upload',
                                        skip_invalid=skip_invalid)
    if result.get('success'):
        cache_service.invalidate()
        _audit(request, admin, 'import.commit', table, detail={'inserted': result.get('inserted'),
                                                                'batch_id': result.get('batch_id'),
                                                                'skipped': result.get('skipped', 0)})
    return ok(result)


@app.get('/api/import/history')
def import_log(_admin: AdminUser) -> ApiResponse:
    return ok(import_service.import_history())


@app.get('/api/import/batches')
def import_batches(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'import:manage')
    return ok(import_service.list_batches())


@app.post('/api/import/batches/{batch_id}/rollback')
def rollback_batch(batch_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'import:manage')
    res = import_service.rollback_batch(batch_id, user['username'])
    if res.get('success'):
        _audit(request, user, 'import.rollback', str(batch_id), detail={'deleted': res.get('deleted')})
    return ok(res)


@app.get('/api/import/template')
def import_template(table: str, _user: CurrentUser) -> Response:
    res = import_service.template_csv(table)
    if not res['success']:
        raise ValidationError(res['message'])
    return Response(content=res['text'], media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{res["filename"]}"'})


# ---------- 导入申请与审批 ----------
@app.post('/api/requests')
async def submit_request(request: Request, user: LoggedInUser = None, file: UploadFile = File(...),
                         table: str = Form(...), reason: str = Form('')) -> ApiResponse:
    rbac_service.require_perm(user, 'import:submit')
    result = request_service.submit(user['username'], file.filename or '', table, reason,
                                    await _read_upload(file))
    if result.get('success'):
        _audit(request, user, 'import.submit', str(result.get('id')), detail={'table': table})
        try:
            notification_service.notify_admins('新的导入申请待审批',
                                               f'{user["username"]} 提交了导入申请 #{result["id"]}（{table}）',
                                               kind='info')
        except Exception:
            pass
    return ok(result)


@app.get('/api/requests')
def list_requests(user: CurrentUser, status: str | None = None) -> ApiResponse:
    return ok(request_service.list_requests(applicant=user['username'],
                                            role=user['role'], status=status))


@app.get('/api/requests/pending-count')
def pending_count(user: CurrentUser) -> ApiResponse:
    count = request_service.pending_count() if user['role'] == 'admin' else 0
    return ok({'count': count})


@app.get('/api/requests/{request_id}/preview')
def preview_request_file(request_id: int, _admin: AdminUser) -> ApiResponse:
    return ok(request_service.preview_file(request_id))


@app.post('/api/requests/{request_id}/review')
def review_request(request_id: int, req: ReviewRequest, request: Request, admin: AdminUser = None) -> ApiResponse:
    res = request_service.review(request_id, admin['username'], req.approve, req.note)
    _audit(request, admin, 'import.review', str(request_id),
           result='success' if req.approve else 'rejected', detail={'note': req.note})
    return ok(res)


@app.post('/api/requests/{request_id}/import')
def import_request_file(request_id: int, request: Request, skip_invalid: bool = False,
                        admin: AdminUser = None) -> ApiResponse:
    result = request_service.import_approved(request_id, admin['username'], skip_invalid=skip_invalid)
    if result.get('success'):
        cache_service.invalidate()
        _audit(request, admin, 'import.approve_import', str(request_id),
               detail={'inserted': result.get('inserted'), 'batch_id': result.get('batch_id')})
    return ok(result)


# ---------- 文件下载（按归属鉴权） ----------
@app.get('/api/file')
def download(path: str, request: Request, user: CurrentUser) -> FileResponse:
    """output 目录白名单 + 归属校验：管理员可下任意，普通用户仅本人生成的文件。"""
    from pathlib import Path
    from config import ROOT
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    p = p.resolve()
    base = (OUTPUT_DIR).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise NotFoundError('文件不存在或无权访问')
    if user['role'] != 'admin':
        with store.conn() as c:
            row = c.execute('SELECT username FROM file_owners WHERE path=?', (str(p),)).fetchone()
        if not row or row[0] != user['username']:
            raise PermissionDeniedError('无权下载他人生成的文件')
    return FileResponse(p, filename=p.name)


# ---------- 洞察 / 报告 / 分享 / 收藏 ----------
@app.post('/api/report')
def export_report(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'report:export')
    res = report_service.generate_report(payload.get('question', ''), payload.get('sql', ''),
                                         payload.get('columns') or [], payload.get('data') or [],
                                         fmt=payload.get('format', 'docx'),
                                         owner=user['username'],
                                         insights=payload.get('insights'))
    if res.get('success'):
        _audit(request, user, 'export.report', res.get('filename'),
               detail={'format': res.get('format'), 'question': payload.get('question', '')[:80]})
    return ok(res)


@app.get('/api/favorites')
def list_favorites(user: CurrentUser) -> ApiResponse:
    return ok(favorite_service.list_favorites(user['username']))


@app.post('/api/favorites')
def add_favorite(payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'favorite:manage')
    return ok(favorite_service.add_favorite(user['username'], payload.get('question', ''),
                                            payload.get('note', '')))


@app.delete('/api/favorites/{fav_id}')
def remove_favorite(fav_id: int, user: CurrentUser) -> ApiResponse:
    return ok(favorite_service.remove_favorite(fav_id, user))


@app.post('/api/share')
def create_share(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'share:create')
    res = share_service.create_share(user, payload.get('payload') or {}, payload.get('hours'),
                                     payload.get('history_id'))
    _audit(request, user, 'share.create', res['token'], detail={'hours': res.get('expires_hours')})
    return ok(res)


@app.get('/api/share/{token}')
def get_share(token: str) -> ApiResponse:
    """公开只读分享（无需登录），带过期与撤销校验。"""
    return ok(share_service.get_share(token))


@app.get('/api/shares')
def list_shares(user: CurrentUser) -> ApiResponse:
    return ok(share_service.list_mine(user))


@app.delete('/api/shares/{token}')
def revoke_share(token: str, request: Request, user: CurrentUser = None) -> ApiResponse:
    res = share_service.revoke(token, user)
    _audit(request, user, 'share.revoke', token)
    return ok(res)


# ---------- 会话 ----------
@app.get('/api/conversations')
def list_conversations(user: CurrentUser) -> ApiResponse:
    return ok(conversation_service.list_conversations(user['username']))


@app.post('/api/conversations')
def create_conversation(payload: dict = Body(default={}), user: CurrentUser = None) -> ApiResponse:
    return ok(conversation_service.create(user['username'], (payload or {}).get('title', '')))


@app.get('/api/conversations/{conv_id}')
def get_conversation(conv_id: int, user: CurrentUser) -> ApiResponse:
    conv = conversation_service.get(conv_id, user)
    return ok({'conversation': conv, 'messages': conversation_service.messages(conv_id, user)})


@app.put('/api/conversations/{conv_id}')
def rename_conversation(conv_id: int, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    return ok(conversation_service.rename(conv_id, payload.get('title', ''), user))


@app.delete('/api/conversations/{conv_id}')
def delete_conversation(conv_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    res = conversation_service.delete(conv_id, user)
    _audit(request, user, 'conversation.delete', str(conv_id))
    return ok(res)


# ---------- 通知 ----------
@app.get('/api/notifications')
def notifications(user: CurrentUser, unread_only: int = 0) -> ApiResponse:
    return ok({'items': notification_service.list_notifications(user['username'], bool(unread_only)),
               'unread': notification_service.unread_count(user['username'])})


@app.get('/api/notifications/unread-count')
def notifications_unread(user: CurrentUser) -> ApiResponse:
    return ok({'count': notification_service.unread_count(user['username'])})


@app.post('/api/notifications/{notif_id}/read')
def notification_read(notif_id: int, user: CurrentUser) -> ApiResponse:
    return ok(notification_service.mark_read(notif_id, user))


@app.post('/api/notifications/read-all')
def notifications_read_all(user: CurrentUser) -> ApiResponse:
    return ok(notification_service.mark_all_read(user['username']))


# ---------- 全局搜索 ----------
@app.get('/api/search')
def global_search(q: str, user: CurrentUser) -> ApiResponse:
    return ok(search_service.search(q, user))


# ---------- 评测平台 ----------
@app.get('/api/eval/datasets')
def eval_datasets(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.dataset_overview())


@app.post('/api/eval/run')
def eval_run(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:manage')
    dataset = payload.get('dataset', 'random')
    limit = payload.get('limit')
    res = eval_service.run_eval(dataset, limit, user)
    _audit(request, user, 'eval.run', dataset,
           detail={'total': res['total'], 'passed': res['passed'], 'accuracy': res['accuracy']})
    return ok(res)


@app.get('/api/eval/runs')
def eval_runs(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.list_runs())


@app.get('/api/eval/runs/{run_id}')
def eval_run_detail(run_id: int, user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.get_run(run_id))


@app.get('/api/eval/cases')
def eval_cases(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.list_cases())


@app.post('/api/eval/cases')
def add_eval_case(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:manage')
    res = eval_service.add_case(payload.get('question', ''), payload.get('expected_sql', ''),
                                payload.get('expected_value'), payload.get('category', 'badcase'),
                                payload.get('source', 'manual'), payload.get('note', ''),
                                user['username'])
    _audit(request, user, 'eval.case_add', payload.get('question', '')[:60])
    return ok(res)


@app.delete('/api/eval/cases/{case_id}')
def delete_eval_case(case_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:manage')
    res = eval_service.delete_case(case_id)
    _audit(request, user, 'eval.case_delete', str(case_id))
    return ok(res)


@app.get('/api/eval/badcases')
def eval_badcases(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.badcases())


@app.get('/api/eval/dashboard')
def eval_dashboard(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'eval:view')
    return ok(eval_service.quality_dashboard())


# ---------- 系统监控 ----------
@app.get('/api/monitor/overview')
def monitor_overview(user: CurrentUser, days: int = 7) -> ApiResponse:
    rbac_service.require_perm(user, 'monitor:view')
    return ok(monitor_service.overview(days))


@app.get('/api/monitor/alerts')
def monitor_alerts(user: CurrentUser, include_resolved: int = 0) -> ApiResponse:
    rbac_service.require_perm(user, 'monitor:view')
    return ok(monitor_service.list_alerts(include_resolved=bool(include_resolved)))


@app.post('/api/monitor/alerts/{alert_id}/resolve')
def monitor_resolve(alert_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'monitor:view')
    return ok(monitor_service.resolve_alert(alert_id))


@app.get('/api/monitor/llm-usage')
def monitor_llm_usage(user: CurrentUser, days: int = 7) -> ApiResponse:
    rbac_service.require_perm(user, 'monitor:view')
    import usage_service
    return ok(usage_service.summary(days))


# ---------- 系统设置 ----------
@app.get('/api/settings')
def get_settings(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'settings:manage')
    return ok(settings_service.all_settings())


@app.put('/api/settings')
def put_settings(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'settings:manage')
    res = settings_service.update(payload, user['username'])
    _audit(request, user, 'settings.update', ','.join(res['updated']), detail=payload)
    return ok(res)


@app.get('/api/examples')
def examples(_user: CurrentUser) -> ApiResponse:
    return ok(settings_service.get('examples') or [])


# ---------- API Key 与开放 API ----------
@app.get('/api/apikeys')
def list_api_keys(user: CurrentUser) -> ApiResponse:
    rbac_service.require_perm(user, 'apikey:manage')
    return ok(api_key_service.list_keys(user))


@app.post('/api/apikeys')
def create_api_key(request: Request, payload: dict = Body(...), user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'apikey:manage')
    res = api_key_service.create_key(user, payload.get('name', ''), payload.get('rate_limit', 60),
                                     payload.get('scopes'))
    _audit(request, user, 'apikey.create', res.get('prefix'))
    return ok(res)


@app.delete('/api/apikeys/{key_id}')
def revoke_api_key(key_id: int, request: Request, user: CurrentUser = None) -> ApiResponse:
    rbac_service.require_perm(user, 'apikey:manage')
    res = api_key_service.revoke_key(key_id, user)
    _audit(request, user, 'apikey.revoke', str(key_id))
    return ok(res)


@app.get('/api/apikeys/logs')
def api_key_logs(user: CurrentUser, key_id: int = None) -> ApiResponse:
    rbac_service.require_perm(user, 'apikey:manage')
    return ok(api_key_service.key_logs(key_id))


@app.post('/api/v1/query')
def open_query(request: Request, payload: dict = Body(...)) -> ApiResponse:
    """开放 API：X-API-Key 鉴权，按 Key 限流，权限继承创建者。"""
    raw = request.headers.get('x-api-key', '')
    if not raw:
        authz = request.headers.get('authorization', '')
        if authz.startswith('Bearer '):
            raw = authz[7:].strip()
    key_user = api_key_service.authenticate(raw)
    if not key_user:
        raise PermissionDeniedError('无效或已撤销的 API Key')
    limiter = _api_key_limiters.setdefault(key_user['key_id'],
                                           SlidingWindowLimiter(key_user['rate_limit'], 60))
    t0 = time.perf_counter()
    status = 200
    try:
        allowed, wait = limiter.hit('k')
        if not allowed:
            status = 429
            raise RateLimitError(f'API Key 调用过于频繁，请 {wait} 秒后重试')
        question = str(payload.get('question') or '').strip()
        if not question:
            raise ValidationError('缺少 question')
        res = query_service.query(question, bool(payload.get('want_chart', True)),
                                  bool(payload.get('want_export', False)),
                                  username=key_user['username'], user=key_user,
                                  want_insights=bool(payload.get('want_insights', True)),
                                  clarify=False)
        return ok({'conversation_id': res.get('conversation_id'), 'result': res})
    except AppError as e:
        status = e.code
        raise
    finally:
        api_key_service.log_call(key_user['key_id'], '/api/v1/query', status,
                                 time.perf_counter() - t0, _client_ip(request))


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)
