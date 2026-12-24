"""语义层持久化：指标口径 / 维度 / 术语落库，支持增删改、别名、版本与审批状态。

- 首次启动把 semantic.py 的默认定义灌入 semantic_items 表；
- 提示词与指标口径页统一从数据库读取，改完即时生效（不用改代码重启）；
- 每次修改写 semantic_versions 快照，可追溯谁改的、改前怎么算，并支持回滚；
- 状态机：draft（草稿）→ pending（待审核）→ published（已发布）/ disabled（已停用）。
"""
import json
from typing import Any

import store
from exceptions import NotFoundError, ValidationError

KINDS = {'metric': '指标', 'dimension': '维度', 'term': '术语'}
VALID_STATUS = ('draft', 'pending', 'published', 'disabled')


def _default_rows() -> list[tuple]:
    """内置口径清单：(kind, name, expr, filter_sql, desc, aliases, sort_order)。"""
    import semantic  # 延迟导入，避免循环依赖
    aliases = semantic.default_aliases()

    def _al(kind: str, name: str) -> str:
        return json.dumps(aliases.get((kind, name), []), ensure_ascii=False)

    rows: list[tuple] = []
    for name, meta in semantic.METRICS.items():
        expr = meta.get('formula') or (
            f"{meta['agg']}({meta['field']})" if meta.get('field') and meta.get('agg')
            else meta.get('field', ''))
        rows.append(('metric', name, expr, meta.get('filter', ''), meta.get('desc', ''),
                     _al('metric', name), 0))
    order = 0
    for name, desc in semantic.DIMENSIONS.items():
        order += 1
        rows.append(('dimension', name, '', '', desc, _al('dimension', name), order))
    order = 0
    for name, desc in semantic.TERMS.items():
        order += 1
        rows.append(('term', name, '', '', desc, _al('term', name), order))
    return rows


def _apply_default_aliases(c) -> None:
    """给别名仍为空的条目补上默认别名（只补空值，不覆盖用户已维护的别名）。"""
    import semantic
    defaults = semantic.default_aliases()
    rows = c.execute(
        "SELECT * FROM semantic_items WHERE aliases IS NULL OR aliases IN ('', '[]')").fetchall()
    changed = False
    for r in rows:
        al = defaults.get((r['kind'], r['name']))
        if not al:
            continue
        nv = (r['version'] or 1) + 1
        now = store.now_iso()
        c.execute('UPDATE semantic_items SET aliases=?, version=?, updated_by=?, updated_at=? WHERE id=?',
                  (json.dumps(al, ensure_ascii=False), nv, 'system', now, r['id']))
        snap = _row(c.execute('SELECT * FROM semantic_items WHERE id=?', (r['id'],)).fetchone())
        c.execute('''INSERT INTO semantic_versions(item_id,version,snapshot,changed_by,changed_at,change_note)
                     VALUES(?,?,?,?,?,?)''',
                  (r['id'], nv, json.dumps(snap, ensure_ascii=False), 'system', now, '补充默认别名'))
        changed = True
    if changed:
        c.commit()


# 内置口径同步版本：每次新增内置口径或默认别名时 +1；老库只同步一次，
# 之后用户在管理端删掉内置口径也不会被「复活」。
DEFAULTS_SYNC_VERSION = 3


def _seed_defaults(c) -> None:
    """灌入内置口径，并让老库一次性补齐新增条目与默认别名。

    - 空库：按 semantic.py 默认定义整批灌入；
    - 老库：同步版本落后时，用 INSERT OR IGNORE 补上新增的内置口径（如 发券量 / 核销数 / 券面额），
      已存在的条目（含用户改过的定义）一律不动；别名仍为空的条目补默认别名并记版本。
    """
    rows = _default_rows()
    now = store.now_iso()
    n = c.execute('SELECT COUNT(*) FROM semantic_items').fetchone()[0]
    synced = 0
    try:
        row = c.execute("SELECT value FROM app_settings WHERE key='semantic.defaults_sync'").fetchone()
        synced = int(json.loads(row[0])) if row and row[0] else 0
    except Exception:
        synced = 0
    if n and synced >= DEFAULTS_SYNC_VERSION:
        return
    for kind, name, expr, flt, desc, al, order in rows:
        c.execute('''INSERT OR IGNORE INTO semantic_items
            (kind,name,expr,filter_sql,desc,aliases,status,version,sort_order,updated_by,updated_at,created_at)
            VALUES(?,?,?,?,?,?,'published',1,?,'system',?,?)''',
                  (kind, name, expr, flt, desc, al, order, now, now))
    c.commit()
    if n:
        _apply_default_aliases(c)
    c.execute('''INSERT INTO app_settings(key,value,updated_by,updated_at) VALUES(?,?,?,?)
                 ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by,
                 updated_at=excluded.updated_at''',
              ('semantic.defaults_sync', json.dumps(DEFAULTS_SYNC_VERSION), 'system', now))
    c.commit()


def _row(r) -> dict:
    return {'id': r['id'], 'kind': r['kind'], 'kind_label': KINDS.get(r['kind'], r['kind']),
            'name': r['name'], 'expr': r['expr'], 'filter_sql': r['filter_sql'],
            'desc': r['desc'], 'aliases': json.loads(r['aliases'] or '[]'),
            'status': r['status'], 'version': r['version'], 'sort_order': r['sort_order'],
            'updated_by': r['updated_by'], 'updated_at': r['updated_at'],
            'created_at': r['created_at']}


def list_items(kind: str = None, include_unpublished: bool = False) -> list[dict]:
    with store.conn() as c:
        _seed_defaults(c)
        sql, args = 'SELECT * FROM semantic_items WHERE 1=1', []
        if kind:
            sql += ' AND kind=?'; args.append(kind)
        if not include_unpublished:
            sql += " AND status='published'"
        sql += ' ORDER BY kind, sort_order, id'
        rows = c.execute(sql, args).fetchall()
    return [_row(r) for r in rows]


def get_item(item_id: int) -> dict:
    with store.conn() as c:
        r = c.execute('SELECT * FROM semantic_items WHERE id=?', (item_id,)).fetchone()
    if not r:
        raise NotFoundError('口径条目不存在')
    return _row(r)


def _clean_aliases(aliases: Any) -> list[str]:
    if isinstance(aliases, str):
        aliases = [x.strip() for x in aliases.replace('，', ',').replace('、', ',').split(',')]
    if not isinstance(aliases, list):
        return []
    out, seen = [], set()
    for a in aliases:
        s = str(a).strip()[:30]
        if s and s not in seen:
            seen.add(s); out.append(s)
    return out[:20]


def _snapshot(c, item_id: int, version: int, changed_by: str, note: str) -> None:
    row = c.execute('SELECT * FROM semantic_items WHERE id=?', (item_id,)).fetchone()
    snap = _row(row) if row else {}
    c.execute('''INSERT INTO semantic_versions(item_id,version,snapshot,changed_by,changed_at,change_note)
                 VALUES(?,?,?,?,?,?)''',
              (item_id, version, json.dumps(snap, ensure_ascii=False), changed_by,
               store.now_iso(), note or ''))


def create_item(payload: dict, operator: str = 'system') -> dict:
    kind = payload.get('kind') or 'metric'
    if kind not in KINDS:
        raise ValidationError('kind 只能是 metric / dimension / term')
    name = str(payload.get('name') or '').strip()
    if not name or len(name) > 40:
        raise ValidationError('口径名称必填，且不超过 40 字')
    expr = str(payload.get('expr') or '').strip()[:500]
    desc = str(payload.get('desc') or '').strip()[:1000]
    filter_sql = str(payload.get('filter_sql') or '').strip()[:500]
    if kind == 'metric' and not expr:
        raise ValidationError('指标必须填写计算表达式')
    if kind != 'metric' and not desc:
        raise ValidationError('维度 / 术语必须填写说明')
    aliases = _clean_aliases(payload.get('aliases'))
    status = payload.get('status') or 'published'
    if status not in VALID_STATUS:
        status = 'published'
    with store.conn() as c:
        _seed_defaults(c)
        dup = c.execute('SELECT 1 FROM semantic_items WHERE kind=? AND name=?', (kind, name)).fetchone()
        if dup:
            raise ValidationError(f'已存在同名{KINDS[kind]}：{name}')
        cur = c.execute('''INSERT INTO semantic_items(kind,name,expr,filter_sql,desc,aliases,status,
                           version,sort_order,updated_by,updated_at,created_at)
                           VALUES(?,?,?,?,?,?,?,1,?,?,?,?)''',
                        (kind, name, expr, filter_sql, desc, json.dumps(aliases, ensure_ascii=False),
                         status, int(payload.get('sort_order') or 0), operator,
                         store.now_iso(), store.now_iso()))
        item_id = int(cur.lastrowid)
        c.commit()
        _snapshot(c, item_id, 1, operator, '初始创建')
        c.commit()
    return get_item(item_id)


def update_item(item_id: int, patch: dict, operator: str = 'system', note: str = '') -> dict:
    old = get_item(item_id)
    fields, args = [], []
    for key in ('name', 'expr', 'filter_sql', 'desc'):
        if key in patch and patch[key] is not None:
            val = str(patch[key]).strip()
            if key == 'name':
                if not val or len(val) > 40:
                    raise ValidationError('口径名称必填，且不超过 40 字')
            fields.append(f'{key}=?'); args.append(val)
    if 'aliases' in patch:
        fields.append('aliases=?'); args.append(json.dumps(_clean_aliases(patch['aliases']), ensure_ascii=False))
    if 'sort_order' in patch:
        fields.append('sort_order=?'); args.append(int(patch['sort_order'] or 0))
    if 'status' in patch:
        if patch['status'] not in VALID_STATUS:
            raise ValidationError('非法状态')
        fields.append('status=?'); args.append(patch['status'])
    if not fields:
        raise ValidationError('没有可更新字段')
    new_version = old['version'] + 1
    with store.conn() as c:
        if 'name' in patch:
            dup = c.execute('SELECT 1 FROM semantic_items WHERE kind=? AND name=? AND id<>?',
                            (old['kind'], patch['name'], item_id)).fetchone()
            if dup:
                raise ValidationError(f'已存在同名{KINDS[old["kind"]]}：{patch["name"]}')
        c.execute(f'UPDATE semantic_items SET {",".join(fields)}, version=?, updated_by=?, updated_at=? WHERE id=?',
                  args + [new_version, operator, store.now_iso(), item_id])
        c.commit()
        _snapshot(c, item_id, new_version, operator, note or '修改口径')
        c.commit()
    return get_item(item_id)


def delete_item(item_id: int, operator: str = 'system') -> dict:
    old = get_item(item_id)
    with store.conn() as c:
        c.execute('DELETE FROM semantic_items WHERE id=?', (item_id,))
        c.execute('DELETE FROM semantic_versions WHERE item_id=?', (item_id,))
        c.commit()
    return {'success': True, 'message': f'已删除{KINDS[old["kind"]]}「{old["name"]}」'}


def set_status(item_id: int, status: str, operator: str = 'system', note: str = '') -> dict:
    if status not in VALID_STATUS:
        raise ValidationError('非法状态')
    return update_item(item_id, {'status': status}, operator, note or f'状态变更为 {status}')


def versions(item_id: int) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('''SELECT id,item_id,version,changed_by,changed_at,change_note,snapshot
                            FROM semantic_versions WHERE item_id=? ORDER BY version DESC''',
                         (item_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['snapshot'] = json.loads(d['snapshot'])
        except (TypeError, ValueError):
            d['snapshot'] = {}
        out.append(d)
    return out


def rollback(item_id: int, version: int, operator: str = 'system') -> dict:
    with store.conn() as c:
        r = c.execute('SELECT * FROM semantic_versions WHERE item_id=? AND version=?',
                      (item_id, version)).fetchone()
    if not r:
        raise NotFoundError('目标版本不存在')
    snap = json.loads(r['snapshot'])
    cur = get_item(item_id)
    return update_item(item_id, {
        'name': snap.get('name', cur['name']), 'expr': snap.get('expr', ''),
        'filter_sql': snap.get('filter_sql', ''), 'desc': snap.get('desc', ''),
        'aliases': snap.get('aliases', []), 'status': snap.get('status', 'published'),
    }, operator, f'回滚到版本 v{version}')


def metrics_map() -> dict[str, dict]:
    """给提示词构建用：{指标名: {expr, filter, desc, aliases}}。"""
    out = {}
    for it in list_items('metric'):
        out[it['name']] = {'expr': it['expr'], 'filter': it['filter_sql'] or '',
                           'desc': it['desc'], 'aliases': it.get('aliases') or []}
    return out


def dimensions_map() -> dict[str, str]:
    return {it['name']: it['desc'] for it in list_items('dimension')}


def terms_map() -> dict[str, str]:
    return {it['name']: it['desc'] for it in list_items('term')}


def aliases_map() -> dict[str, str]:
    """别名 → 正式口径名（含指标/维度/术语）。"""
    out = {}
    for it in list_items():
        for a in it.get('aliases') or []:
            out[a] = it['name']
    return out
