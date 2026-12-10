"""API 路由层：只做参数校验、鉴权声明、调用服务、封装响应。

大厂规范要点：
- 路由不含业务逻辑（统计、语义格式化、SQL 编排都在 service 层）
- 鉴权用 FastAPI Depends，不重复手写 Header 解析
- 业务异常由全局处理器统一转响应（exceptions.py）
- 每个请求带 request_id，日志可追踪
- 类型注解完整
"""
import json
import time
from typing import Any

from fastapi import FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

import auth
import cache_service
import feedback_service
import import_service
import query_service
import request_service
import stats_service
from config import settings
from dependencies import AdminUser, CurrentUser, LoggedInUser
from exceptions import AppError, NotFoundError, RateLimitError, ValidationError
from logging_config import get_logger, new_request_id, setup_logging
from labels import column_labels
from rate_limit import SlidingWindowLimiter
from schemas import (ApiResponse, ExecuteRequest, FeedbackRequest, ImportRequest,
                     LoginRequest, QueryRequest, ReviewRequest, SQLRequest)
from tools import (execute_sql, export_history_csv, get_statistics, list_history,
                   save_history)
from chart_service import build_chart

setup_logging()
logger = get_logger('api')

# ---------- 限流器（进程内） ----------
# 登录：同一 IP+账号连续失败、以及同一 IP 的总尝试次数
_login_fails = SlidingWindowLimiter(settings.login_max_failures, settings.login_window_seconds)
_login_probe = SlidingWindowLimiter(settings.login_max_failures * 4, settings.login_window_seconds)
# 模型调用：每用户每分钟上限，防止登录用户刷爆 API 额度
_llm_calls = SlidingWindowLimiter(settings.query_rate_limit, settings.query_rate_window)
# SQL 执行：不调模型，但可能压数据库，给 3 倍额度
_sql_execs = SlidingWindowLimiter(settings.query_rate_limit * 3, settings.query_rate_window)
# 反馈打点：轻量写库，额度放宽（用户可能连续评价多条）
_feedback_calls = SlidingWindowLimiter(settings.query_rate_limit * 6, settings.query_rate_window)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else 'unknown'


def _enforce(limiter: SlidingWindowLimiter, key: str, action: str) -> None:
    allowed, wait = limiter.hit(key)
    if not allowed:
        raise RateLimitError(f'{action}过于频繁，请 {wait} 秒后重试',
                             headers={'Retry-After': str(wait)})


MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def _read_upload(file: UploadFile) -> bytes:
    """限制单文件 10 MB：避免一个大文件把内存和磁盘占满。"""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationError('文件超过 10 MB 上限，请拆分后再上传')
    return data


app = FastAPI(title='企业数据智能查询系统 API', version='3.0')
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(',') if o.strip()],
    allow_methods=['*'],
    allow_headers=['*'],
)


# ---------- 中间件与异常处理 ----------
@app.middleware('http')
async def request_context(request, call_next):
    rid = new_request_id()
    response = await call_next(request)
    response.headers['X-Request-ID'] = rid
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


def ok(data: Any) -> ApiResponse:
    return ApiResponse(data=data)


auth.init_users()


# ---------- 健康检查 ----------
@app.get('/api/health')
def health() -> ApiResponse:
    return ok({'status': 'ok'})


# ---------- 认证 ----------
@app.post('/api/login')
def login(req: LoginRequest, request: Request) -> ApiResponse:
    ip = _client_ip(request)
    fail_key = f'{ip}|{req.username}'

    # 先看该账号是否已被锁，再限制同一 IP 的总尝试次数（防换账号撞库）
    allowed, wait = _login_fails.check(fail_key)
    if not allowed:
        raise RateLimitError(f'该账号连续登录失败次数过多，请 {wait} 秒后重试',
                             headers={'Retry-After': str(wait)})
    _enforce(_login_probe, ip, '登录尝试')

    result = auth.login(req.username, req.password)
    if result['success']:
        _login_fails.reset(fail_key)
        logger.info('登录成功: %s from %s', result['username'], ip)
    else:
        _login_fails.hit(fail_key)
        logger.warning('登录失败: %s from %s', req.username, ip)
    return ok(result)


@app.post('/api/logout')
def logout(authorization: str | None = Header(None)) -> ApiResponse:
    if authorization and authorization.startswith('Bearer '):
        auth.logout(authorization[7:].strip())
    return ok({'success': True})


@app.get('/api/me')
def me(user: CurrentUser) -> ApiResponse:
    return ok(user)


@app.get('/api/users')
def users(_admin: AdminUser) -> ApiResponse:
    return ok(auth.list_users())


# ---------- 查询 ----------
@app.post('/api/preview')
def preview(req: SQLRequest, user: CurrentUser) -> ApiResponse:
    """只生成 SQL，不执行（人工确认模式第一步）。"""
    _enforce(_llm_calls, user['username'], '查询')
    return ok(query_service.preview(req.question))


@app.post('/api/execute')
def execute(req: ExecuteRequest, user: CurrentUser) -> ApiResponse:
    """执行用户确认过的 SQL。

    「先确认 SQL」模式走的就是这条路径，必须与 /api/query 一样留痕，
    否则开了开关的查询在历史里查不到，审计链就断了。
    """
    _enforce(_sql_execs, user['username'], 'SQL 执行')
    t0 = time.perf_counter()
    result = execute_sql(req.sql)
    elapsed = round(time.perf_counter() - t0, 2)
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
        'elapsed': elapsed,
        'advice': '' if result['success'] else 'SQL 执行失败，请检查后重新预览。',
    }
    if result['success'] and result['data']:
        data_json = json.dumps(result['data'], ensure_ascii=False, default=str)
        payload['statistics'] = get_statistics(data_json).get('data', {})
        if req.want_chart:
            payload['chart'] = build_chart(result['data'], result['columns'],
                                           title=req.question[:40], hint=req.question)
    return ok(payload)


@app.post('/api/query')
def query(req: QueryRequest, user: CurrentUser) -> ApiResponse:
    _enforce(_llm_calls, user['username'], '查询')
    logger.info('query: %s by %s', req.question, user['username'])
    return ok(query_service.query(req.question, req.want_chart, req.want_export,
                                  username=user['username']))


@app.get('/api/history')
def history(user: CurrentUser, page: int = 1, page_size: int = 20,
            keyword: str = None, status: str = None, feedback: str = None) -> ApiResponse:
    """查询历史（分页 + 筛选）。

    分页放在服务端算：留痕会越攒越多，前端一次拉 50 条再切片，
    等于每次翻页都全量扫一遍，越用越慢。
    """
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    res = list_history(page_size, username=user['username'], role=user['role'],
                       offset=(page - 1) * page_size, keyword=keyword,
                       status=status, feedback=feedback)
    return ok({'items': res['data'], 'total': res['total'], 'page': page,
               'page_size': page_size, 'stats': res['stats']})


@app.get('/api/history/export')
def history_export(user: CurrentUser, keyword: str = None, status: str = None,
                   feedback: str = None) -> Response:
    """按当前筛选条件导出 CSV，供审计与复盘归档。"""
    res = export_history_csv(username=user['username'], role=user['role'],
                             keyword=keyword, status=status, feedback=feedback)
    return Response(content=res['text'], media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{res["filename"]}"'})


# ---------- 结果反馈（闭环） ----------
@app.post('/api/feedback')
def submit_feedback(req: FeedbackRequest, user: CurrentUser) -> ApiResponse:
    """用户对一条查询结果说「有用 / 没用」。

    落库后成为可回流的样本：没用的那条（问题 + SQL + 一句话原因）
    就是下一轮补充语义层、加入评测集的输入。
    """
    _enforce(_feedback_calls, user['username'], '提交反馈')
    return ok(feedback_service.rate(req.history_id, req.useful, req.note, user))


@app.get('/api/feedback/stats')
def feedback_stats(user: CurrentUser) -> ApiResponse:
    """反馈汇总：管理员看全量，普通用户看自己的。"""
    return ok(feedback_service.stats(user))


# ---------- 概览与语义层 ----------
@app.get('/api/tables')
def tables(_user: CurrentUser) -> ApiResponse:
    return ok(import_service.table_info())


@app.get('/api/stats')
def stats(_user: CurrentUser) -> ApiResponse:
    return ok(stats_service.overview())


@app.get('/api/semantics')
def semantics(_user: CurrentUser) -> ApiResponse:
    return ok(stats_service.semantics())


@app.get('/api/cache')
def cache_info(_admin: AdminUser) -> ApiResponse:
    """缓存命中统计（管理员可看，便于评测与优化）。"""
    return ok(cache_service.cache_info())


@app.post('/api/cache/clear')
def cache_clear(_admin: AdminUser) -> ApiResponse:
    cache_service.invalidate()
    return ok({'success': True, 'message': '缓存已清空'})


# ---------- 数据接入 ----------
@app.post('/api/import/preview')
async def import_preview(_user: CurrentUser, file: UploadFile = File(...)) -> ApiResponse:
    """解析上传文件、返回预览；只解析不入库，登录用户即可用。"""
    result = import_service.parse_upload(file.filename or '', await _read_upload(file))
    result.pop('_df', None)
    return ok(result)


@app.post('/api/import/commit')
async def import_commit(
    _admin: AdminUser,
    file: UploadFile = File(...),
    table: str = Form(...),
) -> ApiResponse:
    parsed = import_service.parse_upload(file.filename or '', await _read_upload(file))
    if not parsed['success']:
        return ok(parsed)
    result = import_service.import_rows(parsed['_df'], table, parsed['columns'])
    if result['success']:
        cache_service.invalidate()
    return ok(result)


@app.get('/api/import/history')
def import_log(_admin: AdminUser) -> ApiResponse:
    return ok(import_service.import_history())


# ---------- 导入申请与审批 ----------
@app.post('/api/requests')
async def submit_request(
    user: LoggedInUser,
    file: UploadFile = File(...),
    table: str = Form(...),
    reason: str = Form(''),
) -> ApiResponse:
    result = request_service.submit(user['username'], file.filename or '', table, reason,
                                   await _read_upload(file))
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
def review_request(request_id: int, req: ReviewRequest, admin: AdminUser) -> ApiResponse:
    return ok(request_service.review(request_id, admin['username'], req.approve, req.note))


@app.post('/api/requests/{request_id}/import')
def import_request_file(request_id: int, admin: AdminUser) -> ApiResponse:
    result = request_service.import_approved(request_id, admin['username'])
    if result['success']:
        cache_service.invalidate()
    return ok(result)


# ---------- 文件下载 ----------
@app.get('/api/file')
def download(path: str, _user: CurrentUser) -> FileResponse:
    """只允许下载 output 目录内的文件；必须登录。"""
    from pathlib import Path
    from config import ROOT
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p          # 相对路径按项目根解析，不受启动目录影响
    p = p.resolve()
    base = (ROOT / 'output').resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise NotFoundError('文件不存在或无权访问')
    return FileResponse(p, filename=p.name)


if __name__ == '__main__':
    import uvicorn
    from config import settings
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)
