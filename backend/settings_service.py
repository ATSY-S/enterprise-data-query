"""系统配置中心：模型、提示词、密码策略、审计保留、告警阈值、示例问题等。

所有可调参数落库 app_settings，管理员在页面上修改后审计留痕；
不重启即可生效（模型/温度/重试上限在每次调用时读取）。
"""
from typing import Any

import store
from exceptions import ValidationError

DEFAULTS: dict[str, Any] = {
    'llm': {'model': '', 'temperature': 0.0, 'max_retries': 3, 'prune_schema': True},
    'password_policy': {
        'min_length': 8, 'require_letter': True, 'require_digit': True,
        'force_change_default': True, 'expire_days': 0,
    },
    'audit_retention_days': 90,
    'alert': {'enabled': True, 'error_rate': 0.3, 'slow_query_ms': 4000, 'model_fail': True},
    'examples': [
        {'category': '销售分析', 'question': '各品类的销售额分别是多少？'},
        {'category': '销售分析', 'question': '2025年月度销售额趋势，画折线图'},
        {'category': '销售分析', 'question': '2025年各地区的销售额排名'},
        {'category': '活动分析', 'question': '核销率最高的3个活动是哪几个？'},
        {'category': '客户分析', 'question': '各会员等级的客户数量是多少？'},
        {'category': '商品分析', 'question': '销量前5的商品是哪些？'},
    ],
    'share_default_hours': 24,
    'docs_access': 'admin',           # admin：仅管理员可访问接口文档；all：所有登录用户
    'security': {'max_scan_rows': 500000, 'max_result_rows': 5000},
    'backup': {'enabled': True, 'interval_hours': 24, 'keep_count': 10},
    'agreement_version': 'v1.0',
}

_KEYS = set(DEFAULTS)


def get(key: str) -> Any:
    default = DEFAULTS.get(key)
    val = store.get_setting(key, None)
    if val is None:
        return default
    if isinstance(default, dict) and isinstance(val, dict):
        merged = dict(default)
        merged.update(val)
        return merged
    return val


def all_settings() -> dict:
    return {k: get(k) for k in DEFAULTS}


def update(patch: dict, operator: str = 'system') -> dict:
    if not isinstance(patch, dict) or not patch:
        raise ValidationError('没有需要保存的配置项')
    updated = []
    for key, val in patch.items():
        if key not in _KEYS:
            raise ValidationError(f'未知配置项：{key}')
        if key == 'llm':
            val = _clean_llm(val)
        elif key == 'password_policy':
            val = _clean_password(val)
        elif key == 'alert':
            val = _clean_alert(val)
        elif key == 'backup':
            val = _clean_backup(val)
        elif key == 'examples':
            val = _clean_examples(val)
        elif key == 'audit_retention_days':
            try:
                val = int(val)
            except (TypeError, ValueError):
                raise ValidationError('审计保留天数必须为整数')
            if not 1 <= val <= 3650:
                raise ValidationError('审计保留天数范围 1~3650')
        elif key == 'share_default_hours':
            try:
                val = int(val)
            except (TypeError, ValueError):
                raise ValidationError('分享有效期必须为整数小时')
            if not 1 <= val <= 24 * 30:
                raise ValidationError('分享有效期范围 1~720 小时')
        elif key == 'docs_access':
            if val not in ('admin', 'all'):
                raise ValidationError('docs_access 只能是 admin 或 all')
        elif key == 'agreement_version':
            val = str(val or '').strip()
            if not val or len(val) > 20:
                raise ValidationError('协议版本号不能为空，且不超过 20 个字符')
        elif key == 'security':
            if not isinstance(val, dict):
                raise ValidationError('security 必须是对象')
            clean = get('security')
            for k in ('max_scan_rows', 'max_result_rows'):
                if k in val:
                    try:
                        n = int(val[k])
                    except (TypeError, ValueError):
                        raise ValidationError(f'{k} 必须为整数')
                    if n < 100:
                        raise ValidationError(f'{k} 不能小于 100')
                    clean[k] = n
            val = clean
        store.set_setting(key, val, operator)
        updated.append(key)
    return {'updated': updated, 'settings': all_settings()}


def _clean_llm(val: dict) -> dict:
    if not isinstance(val, dict):
        raise ValidationError('llm 配置必须是对象')
    cur = get('llm')
    model = str(val.get('model', cur['model']) or '').strip()[:80]
    try:
        temp = float(val.get('temperature', cur['temperature']))
        retries = int(val.get('max_retries', cur['max_retries']))
    except (TypeError, ValueError):
        raise ValidationError('temperature / max_retries 必须为数字')
    if not 0 <= temp <= 2:
        raise ValidationError('temperature 范围 0~2')
    if not 0 <= retries <= 10:
        raise ValidationError('max_retries 范围 0~10')
    return {'model': model, 'temperature': temp, 'max_retries': retries,
            'prune_schema': bool(val.get('prune_schema', cur.get('prune_schema', True)))}


def _clean_password(val: dict) -> dict:
    if not isinstance(val, dict):
        raise ValidationError('password_policy 必须是对象')
    cur = get('password_policy')
    try:
        min_len = int(val.get('min_length', cur['min_length']))
        expire = int(val.get('expire_days', cur['expire_days']))
    except (TypeError, ValueError):
        raise ValidationError('密码策略数值不合法')
    if not 6 <= min_len <= 64:
        raise ValidationError('最小密码长度范围 6~64')
    if not 0 <= expire <= 3650:
        raise ValidationError('密码过期天数范围 0~3650（0 表示不过期）')
    return {
        'min_length': min_len,
        'require_letter': bool(val.get('require_letter', cur['require_letter'])),
        'require_digit': bool(val.get('require_digit', cur['require_digit'])),
        'force_change_default': bool(val.get('force_change_default', cur['force_change_default'])),
        'expire_days': expire,
    }


def _clean_alert(val: dict) -> dict:
    if not isinstance(val, dict):
        raise ValidationError('alert 必须是对象')
    cur = get('alert')
    try:
        rate = float(val.get('error_rate', cur['error_rate']))
        slow = int(val.get('slow_query_ms', cur['slow_query_ms']))
    except (TypeError, ValueError):
        raise ValidationError('告警阈值必须为数字')
    if not 0 < rate <= 1:
        raise ValidationError('错误率阈值范围 (0, 1]')
    if not 100 <= slow <= 600000:
        raise ValidationError('慢查询阈值范围 100~600000 毫秒')
    return {'enabled': bool(val.get('enabled', cur['enabled'])),
            'error_rate': rate, 'slow_query_ms': slow,
            'model_fail': bool(val.get('model_fail', cur['model_fail']))}


def _clean_backup(val: dict) -> dict:
    if not isinstance(val, dict):
        raise ValidationError('backup 必须是对象')
    cur = get('backup')
    try:
        interval = int(val.get('interval_hours', cur['interval_hours']))
        keep = int(val.get('keep_count', cur['keep_count']))
    except (TypeError, ValueError):
        raise ValidationError('自动备份间隔 / 保留份数必须为整数')
    if not 1 <= interval <= 168:
        raise ValidationError('自动备份间隔范围 1~168 小时')
    if not 1 <= keep <= 100:
        raise ValidationError('自动备份保留份数范围 1~100')
    return {'enabled': bool(val.get('enabled', cur['enabled'])),
            'interval_hours': interval, 'keep_count': keep}


def _clean_examples(val: Any) -> list[dict]:
    if not isinstance(val, list):
        raise ValidationError('示例问题必须是数组')
    out = []
    for item in val[:60]:
        if isinstance(item, str):
            q, cat = item, '常用'
        else:
            q = str(item.get('question', '')).strip()
            cat = str(item.get('category', '常用')).strip() or '常用'
        if not q:
            continue
        out.append({'category': cat[:20], 'question': q[:120]})
    return out
