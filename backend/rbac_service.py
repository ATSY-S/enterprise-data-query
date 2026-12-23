"""轻量 RBAC 与数据权限：角色-权限点、行级范围、字段脱敏、表级授权。

设计原则（生产系统第一道底线）：
- 权限点集中定义，角色可配置；服务端依赖强制校验，前端按钮指令只是体验优化；
- 行级数据权限在 SQL 层改写，不依赖前端过滤；
- 脱敏在服务端结果返回前完成，导出/图表同样生效；
- 保留 admin/user 两个内置角色，老代码 role == 'admin' 仍然成立。
"""
import json
import re
from typing import Any

import store
from exceptions import PermissionDeniedError, ValidationError

PERMISSIONS = [
    ('query:ask', '发起智能查询'),
    ('query:sql', '人工确认执行 SQL'),
    ('query:export', '导出查询结果'),
    ('report:export', '导出分析报告'),
    ('share:create', '生成只读分享链接'),
    ('favorite:manage', '管理我的收藏'),
    ('history:view_all', '查看全量查询历史'),
    ('history:export', '导出查询历史'),
    ('import:submit', '提交数据导入申请'),
    ('import:manage', '直接导入数据'),
    ('import:approve', '审批数据导入'),
    ('metrics:view', '查看指标口径'),
    ('metrics:manage', '维护指标口径'),
    ('user:manage', '管理账号与角色'),
    ('audit:view', '查看操作审计'),
    ('eval:view', '查看评测结果'),
    ('eval:manage', '执行评测与维护用例'),
    ('monitor:view', '查看系统监控'),
    ('datasource:manage', '管理数据源与备份'),
    ('settings:manage', '修改系统配置'),
    ('apikey:manage', '管理 API Key'),
]

ALL_PERMS = [p for p, _ in PERMISSIONS]
PERM_LABELS = dict(PERMISSIONS)

DEFAULT_ROLES = {
    'admin': {
        'label': '系统管理员',
        'permissions': ['*'],
        'row_scope': {},
        'mask_columns': [],
        'allowed_tables': [],
    },
    'user': {
        'label': '业务用户',
        'permissions': [
            'query:ask', 'query:sql', 'query:export', 'report:export', 'share:create',
            'favorite:manage', 'import:submit', 'metrics:view', 'eval:view', 'history:export',
        ],
        'row_scope': {},
        'mask_columns': [],
        'allowed_tables': [],
    },
    'analyst': {
        'label': '数据分析师',
        'permissions': [
            'query:ask', 'query:sql', 'query:export', 'report:export', 'share:create',
            'favorite:manage', 'history:view_all', 'history:export', 'import:submit',
            'metrics:view', 'metrics:manage', 'eval:view', 'eval:manage', 'monitor:view',
        ],
        'row_scope': {},
        'mask_columns': [],
        'allowed_tables': [],
    },
}

# 敏感字段默认掩码规则：未显式配置时也可按字段名识别（仅对普通用户生效）
SENSITIVE_FIELDS = {'customer_name': 'name', 'name': 'name', 'phone': 'phone',
                    'customer_phone': 'phone', 'mobile': 'phone', 'contact': 'phone'}


def _decode(text: str, default: Any) -> Any:
    try:
        v = json.loads(text) if text else default
        return v if v is not None else default
    except (TypeError, ValueError):
        return default


def seed_roles() -> None:
    with store.conn() as c:
        for name, meta in DEFAULT_ROLES.items():
            r = c.execute('SELECT 1 FROM roles WHERE name=?', (name,)).fetchone()
            if not r:
                c.execute('''INSERT INTO roles(name,label,permissions,row_scope,mask_columns,
                             allowed_tables,builtin,created_at,updated_at)
                             VALUES(?,?,?,?,?,?,1,?,?)''',
                          (name, meta['label'], json.dumps(meta['permissions']),
                           json.dumps(meta['row_scope']), json.dumps(meta['mask_columns']),
                           json.dumps(meta['allowed_tables']), store.now_iso(), store.now_iso()))
        # 管理员永远保留全权限（防止误删锁死系统）
        c.execute("UPDATE roles SET permissions='[\"*\"]' WHERE name='admin'")
        c.commit()


def _role_row(c, name: str) -> dict | None:
    r = c.execute('SELECT * FROM roles WHERE name=?', (name,)).fetchone()
    if not r:
        return None
    return {
        'name': r['name'], 'label': r['label'],
        'permissions': _decode(r['permissions'], []),
        'row_scope': _decode(r['row_scope'], {}),
        'mask_columns': _decode(r['mask_columns'], []),
        'allowed_tables': _decode(r['allowed_tables'], []),
        'builtin': bool(r['builtin']),
        'created_at': r['created_at'], 'updated_at': r['updated_at'],
    }


def get_role(name: str) -> dict:
    with store.conn() as c:
        role = _role_row(c, name)
    if role:
        return role
    # 未知角色按最小权限兜底，避免历史脏数据把人抬成管理员
    return {'name': name, 'label': name, 'permissions': ['query:ask'],
            'row_scope': {}, 'mask_columns': [], 'allowed_tables': [], 'builtin': False}


def list_roles() -> list[dict]:
    with store.conn() as c:
        names = [r[0] for r in c.execute('SELECT name FROM roles ORDER BY builtin DESC, name').fetchall()]
    return [get_role(n) for n in names]


def effective_permissions(role_name: str) -> list[str]:
    perms = get_role(role_name).get('permissions') or []
    return list(ALL_PERMS) if '*' in perms else [p for p in perms if p in ALL_PERMS]


def has_perm(user: dict | None, perm: str) -> bool:
    if not user:
        return False
    if user.get('role') == 'admin':
        return True
    return perm in effective_permissions(user.get('role', ''))


def require_perm(user: dict, perm: str) -> None:
    if not has_perm(user, perm):
        raise PermissionDeniedError(f'缺少权限：{PERM_LABELS.get(perm, perm)}')


def save_role(name: str, payload: dict, operator: str = 'system') -> dict:
    name = (name or '').strip()
    if not re.match(r'^[a-zA-Z][a-zA-Z0-9_]{1,29}$', name):
        raise ValidationError('角色标识需为 2~30 位字母/数字/下划线，且以字母开头')
    if name == 'admin':
        raise ValidationError('内置管理员角色不可修改')
    perms = payload.get('permissions') or []
    bad = [p for p in perms if p not in ALL_PERMS]
    if bad:
        raise ValidationError(f'未知权限点：{bad}')
    scope = payload.get('row_scope') or {}
    if not isinstance(scope, dict):
        raise ValidationError('数据范围必须是对象，如 {"region": "华东"}')
    mask = payload.get('mask_columns') or []
    tables = payload.get('allowed_tables') or []
    label = (payload.get('label') or name).strip()[:40]
    with store.conn() as c:
        exists = c.execute('SELECT 1 FROM roles WHERE name=?', (name,)).fetchone()
        if exists:
            c.execute('''UPDATE roles SET label=?,permissions=?,row_scope=?,mask_columns=?,
                         allowed_tables=?,updated_at=? WHERE name=?''',
                      (label, json.dumps(perms), json.dumps(scope), json.dumps(mask),
                       json.dumps(tables), store.now_iso(), name))
        else:
            c.execute('''INSERT INTO roles(name,label,permissions,row_scope,mask_columns,
                         allowed_tables,builtin,created_at,updated_at) VALUES(?,?,?,?,?,?,0,?,?)''',
                      (name, label, json.dumps(perms), json.dumps(scope), json.dumps(mask),
                       json.dumps(tables), store.now_iso(), store.now_iso()))
        c.commit()
    return get_role(name)


def delete_role(name: str) -> None:
    if name in DEFAULT_ROLES:
        raise ValidationError('内置角色不可删除')
    with store.conn() as c:
        used = c.execute('SELECT COUNT(*) FROM users WHERE role=?', (name,)).fetchone()[0]
        if used:
            raise ValidationError(f'仍有 {used} 个账号使用该角色，不能删除')
        c.execute('DELETE FROM roles WHERE name=?', (name,))
        c.commit()


# ---------- 数据权限：行级过滤 / 字段脱敏 / 表级访问 ----------

def allowed_tables(user: dict | None) -> list[str] | None:
    """None 表示不限制（全部表）；[] 表示任何表都不能查。"""
    if not user or user.get('role') == 'admin':
        return None
    tables = get_role(user['role']).get('allowed_tables') or []
    return tables or None


def apply_row_scope(sql: str, user: dict | None) -> str:
    """把行级数据范围改写进 SQL（不依赖前端过滤）。

    当前支持 region（按门店地区）与 store_id 两种范围，覆盖 orders / stores /
    coupons / employees 四张带门店归属的表。
    """
    if not user or user.get('role') == 'admin':
        return sql
    scope = get_role(user['role']).get('row_scope') or {}
    if not scope:
        return sql
    region = scope.get('region')
    store_ids = scope.get('store_ids')
    if not region and not store_ids:
        return sql
    try:
        import sqlglot
        from sqlglot import exp
    except Exception:
        return sql
    try:
        tree = sqlglot.parse_one(sql, dialect='sqlite')
    except Exception:
        return sql
    target_tables = {'orders', 'stores', 'coupons', 'employees'}
    if region:
        region_lit = region.replace("'", "''")
        cond = f"region = '{region_lit}'"
    else:
        ids = ','.join(str(int(x)) for x in store_ids)
        cond = f'id IN ({ids})'
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if name not in target_tables:
            continue
        if name == 'stores':
            sub_sql = f'SELECT * FROM stores WHERE {cond}'
        elif name == 'orders':
            sub_sql = (f'SELECT * FROM orders WHERE store_id IN '
                       f'(SELECT id FROM stores WHERE {cond})')
        elif name == 'coupons':
            sub_sql = (f'SELECT * FROM coupons WHERE store_id IN '
                       f'(SELECT id FROM stores WHERE {cond})')
        else:  # employees
            sub_sql = (f'SELECT * FROM employees WHERE store_id IN '
                       f'(SELECT id FROM stores WHERE {cond})')
        alias = table.alias or name
        sub = exp.Subquery(this=sqlglot.parse_one(sub_sql, dialect='sqlite'),
                           alias=exp.TableAlias(this=exp.to_identifier(alias)))
        table.replace(sub)
    return tree.sql(dialect='sqlite')


def referenced_tables(sql: str) -> set[str]:
    try:
        import sqlglot
        from sqlglot import exp
        tree = sqlglot.parse_one(sql, dialect='sqlite')
        return {t.name.lower() for t in tree.find_all(exp.Table)}
    except Exception:
        return set(re.findall(r'\b(?:FROM|JOIN)\s+[`"]?(\w+)', sql, re.I))


def check_allowed_tables(sql: str, user: dict | None) -> None:
    allowed = allowed_tables(user)
    if allowed is None:
        return
    used = referenced_tables(sql)
    denied = sorted(t for t in used if t not in allowed)
    if denied:
        raise PermissionDeniedError(f'当前角色无权访问数据表：{"、".join(denied)}')


def _mask_value(v: Any, kind: str) -> Any:
    if v is None or isinstance(v, (int, float, bool)):
        return v
    s = str(v)
    if len(s) <= 1:
        return '***'
    if kind == 'phone':
        if len(s) >= 7:
            return s[:3] + '****' + s[-4:]
        return s[0] + '***'
    # 姓名/通用：保留首字符
    if len(s) <= 2:
        return s[0] + '*'
    return s[0] + '*' * min(len(s) - 2, 4) + s[-1]


def mask_columns_for(user: dict | None, columns: list[str]) -> list[str]:
    if not user:
        return []
    configured = get_role(user['role']).get('mask_columns') or []
    if user.get('role') == 'admin' and not configured:
        return []
    out = []
    for c in columns:
        if c in configured or (user.get('role') != 'admin' and c.lower() in SENSITIVE_FIELDS):
            out.append(c)
    return out


def mask_rows(data: list[dict], user: dict | None) -> tuple[list[dict], list[str]]:
    """返回脱敏后的数据与被脱敏的列名。"""
    if not data:
        return data, []
    cols = mask_columns_for(user, list(data[0].keys()))
    if not cols:
        return data, []
    masked = []
    for row in data:
        new = dict(row)
        for c in cols:
            if c in new:
                kind = SENSITIVE_FIELDS.get(c.lower(), 'name')
                new[c] = _mask_value(new[c], kind)
        masked.append(new)
    return masked, cols
