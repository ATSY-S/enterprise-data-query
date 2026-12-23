"""操作审计：登录、权限、口径、审批、导入、导出等敏感操作统一留痕。

生产要点：
- 审计写入失败不影响主流程（吞异常记日志），但不能悄悄不写；
- 查询接口支持操作人/动作/时间/关键字筛选与分页，可导出 CSV 归档；
- 支持保留天数与到期归档（先导出归档文件，再删除库内记录）。
"""
import csv
import io
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import store
from config import OUTPUT_DIR

logger = logging.getLogger('audit')

# 统一动作命名，便于筛选与统计
ACTIONS = {
    'auth.login': '登录', 'auth.login_fail': '登录失败', 'auth.logout': '退出登录',
    'auth.change_password': '修改密码', 'auth.reset_password': '重置密码',
    'auth.force_logout': '强制下线', 'auth.unlock': '解锁账号',
    'user.create': '新建用户', 'user.update': '修改用户', 'user.disable': '禁用用户',
    'user.enable': '启用用户', 'user.delete': '删除用户',
    'role.save': '保存角色', 'role.delete': '删除角色',
    'semantic.create': '新建口径', 'semantic.update': '修改口径', 'semantic.delete': '删除口径',
    'semantic.status': '口径状态变更', 'semantic.rollback': '口径版本回滚',
    'import.commit': '导入数据', 'import.rollback': '回滚导入批次', 'import.submit': '提交导入申请',
    'import.review': '审批导入申请', 'import.approve_import': '批准后入库',
    'datasource.create': '新建数据源', 'datasource.update': '修改数据源', 'datasource.delete': '删除数据源',
    'datasource.test': '测试数据源', 'datasource.activate': '切换数据源',
    'backup.create': '创建备份', 'backup.restore': '恢复备份',
    'settings.update': '修改系统配置', 'cache.clear': '清空缓存',
    'share.create': '生成分享链接', 'share.revoke': '撤销分享链接',
    'apikey.create': '创建 API Key', 'apikey.revoke': '撤销 API Key',
    'export.excel': '导出 Excel', 'export.report': '导出报告', 'export.history': '导出历史',
    'eval.run': '执行评测', 'eval.case_add': '新增评测用例', 'eval.case_delete': '删除评测用例',
    'audit.purge': '归档清理审计日志', 'conversation.delete': '删除会话',
    'backup.download': '下载备份',
}


def log(username: str = '', action: str = '', target: str = '', result: str = 'success',
        detail: Any = None, ip: str = '', request_id: str = '', role: str = '') -> None:
    try:
        text = json.dumps(detail, ensure_ascii=False, default=str) if detail is not None else ''
        with store.conn() as c:
            c.execute('''INSERT INTO audit_logs(ts,username,role,ip,action,target,result,detail,request_id)
                         VALUES(?,?,?,?,?,?,?,?,?)''',
                      (store.now_iso(), username or 'anonymous', role or '', ip or '',
                       action, str(target)[:160], result, text[:4000], request_id or ''))
            c.commit()
    except Exception:                      # 审计异常不能拖垮业务
        logger.exception('写入审计日志失败 action=%s user=%s', action, username)


def _filters(username: str, action: str, result: str, keyword: str, start: str, end: str):
    where, args = [], []
    if username:
        where.append('username=?'); args.append(username)
    if action:
        where.append('action=?'); args.append(action)
    if result:
        where.append('result=?'); args.append(result)
    if keyword:
        kw = f'%{keyword.strip()}%'
        where.append('(username LIKE ? OR action LIKE ? OR target LIKE ? OR detail LIKE ? OR ip LIKE ?)')
        args += [kw, kw, kw, kw, kw]
    if start:
        where.append('ts >= ?'); args.append(start)
    if end:
        where.append('ts <= ?'); args.append(end + 'T23:59:59' if len(end) == 10 else end)
    return (' WHERE ' + ' AND '.join(where)) if where else '', args


def list_logs(page: int = 1, page_size: int = 20, username: str = None, action: str = None,
              result: str = None, keyword: str = None, start: str = None, end: str = None) -> dict:
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    where, args = _filters(username, action, result, keyword, start, end)
    with store.conn() as c:
        total = c.execute(f'SELECT COUNT(*) FROM audit_logs{where}', args).fetchone()[0]
        rows = c.execute(f'SELECT * FROM audit_logs{where} ORDER BY id DESC LIMIT ? OFFSET ?',
                         args + [page_size, (page - 1) * page_size]).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d['action_label'] = ACTIONS.get(d['action'], d['action'])
        items.append(d)
    return {'items': items, 'total': int(total), 'page': page, 'page_size': page_size,
            'actions': [{'value': k, 'label': v} for k, v in ACTIONS.items()]}


def export_csv(username: str = None, action: str = None, result: str = None,
               keyword: str = None, start: str = None, end: str = None, limit: int = 10000) -> dict:
    where, args = _filters(username, action, result, keyword, start, end)
    with store.conn() as c:
        rows = c.execute(f'SELECT * FROM audit_logs{where} ORDER BY id DESC LIMIT ?',
                         args + [limit]).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['时间', '操作人', '角色', 'IP', '动作', '动作说明', '对象', '结果', '详情', '请求ID'])
    for r in rows:
        w.writerow([r['ts'], r['username'], r['role'], r['ip'], r['action'],
                    ACTIONS.get(r['action'], r['action']), r['target'], r['result'],
                    r['detail'], r['request_id']])
    return {'text': '\ufeff' + buf.getvalue(), 'count': len(rows),
            'filename': f'audit_logs_{datetime.now():%Y%m%d_%H%M%S}.csv'}


def month_ago(days: int) -> str:
    return (datetime.now() - timedelta(days=days)).isoformat(timespec='seconds')


def purge(days: int, operator: str) -> dict:
    """到期归档清理：先落 CSV 归档，再删除库内记录。"""
    cutoff = month_ago(days)
    with store.conn() as c:
        rows = c.execute('SELECT * FROM audit_logs WHERE ts < ? ORDER BY id', (cutoff,)).fetchall()
    if not rows:
        return {'success': True, 'archived': 0, 'message': f'没有超过 {days} 天的审计日志'}
    archive_dir = OUTPUT_DIR / 'audit_archive'
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / f'audit_archive_{datetime.now():%Y%m%d_%H%M%S}.csv'
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', '时间', '操作人', '角色', 'IP', '动作', '对象', '结果', '详情', '请求ID'])
        for r in rows:
            w.writerow([r['id'], r['ts'], r['username'], r['role'], r['ip'], r['action'],
                        r['target'], r['result'], r['detail'], r['request_id']])
    with store.conn() as c:
        c.execute('DELETE FROM audit_logs WHERE ts < ?', (cutoff,))
        c.commit()
    log(operator, 'audit.purge', f'{len(rows)} 条 / {days} 天', detail={'archive': str(path)})
    return {'success': True, 'archived': len(rows), 'path': str(path),
            'message': f'已归档 {len(rows)} 条到 {path.name} 并清理库内记录'}


def recent_actions_count(operator: str = None) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('SELECT action, COUNT(*) n FROM audit_logs GROUP BY action ORDER BY n DESC LIMIT 12').fetchall()
    return [{'action': r[0], 'label': ACTIONS.get(r[0], r[0]), 'count': r[1]} for r in rows]
