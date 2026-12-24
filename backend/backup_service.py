"""数据库备份与恢复：zip 打包业务库 + 元数据库快照，可一键恢复业务库。

恢复只替换业务库 enterprise.db（用户、审计、语义层等元数据不受影响），
恢复前自动再备份一次当前库，避免恢复错文件。
"""
import json
import shutil
import uuid
import sqlite3
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import config
from config import DATA_DIR, DATABASE_PATH, HISTORY_DB, OUTPUT_DIR
from exceptions import NotFoundError, ValidationError

BACKUP_DIR = OUTPUT_DIR / 'backups'
BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def _snapshot_sqlite(src_path: str, dst_path: Path) -> None:
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def list_backups() -> list[dict]:
    out = []
    for p in sorted(BACKUP_DIR.glob('backup_*.zip'), key=lambda x: (x.stat().st_mtime, x.name), reverse=True):
        size = p.stat().st_size
        meta = {}
        try:
            with zipfile.ZipFile(p) as z:
                if 'manifest.json' in z.namelist():
                    meta = json.loads(z.read('manifest.json').decode('utf-8'))
        except Exception:
            pass
        out.append({'filename': p.name, 'size_kb': round(size / 1024, 1),
                    'created_at': meta.get('created_at') or datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec='seconds'),
                    'note': meta.get('note', ''), 'tables': meta.get('tables', {}),
                    'auto': bool(meta.get('auto', False)),
                    'created_by': meta.get('created_by', '')})
    return out


def create_backup(operator: str = 'system', note: str = '', auto: bool = False) -> dict:
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    tmp = BACKUP_DIR / f'_tmp_{ts}_{"auto" if auto else "manual"}_{uuid.uuid4().hex[:6]}'
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        _snapshot_sqlite(DATABASE_PATH, tmp / 'enterprise.db')
        _snapshot_sqlite(HISTORY_DB, tmp / 'query_history.db')
        tables = {}
        conn = sqlite3.connect(str(tmp / 'enterprise.db'))
        try:
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                if not name.startswith('sqlite_'):
                    tables[name] = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        finally:
            conn.close()
        manifest = {'created_at': datetime.now().isoformat(timespec='seconds'), 'note': note,
                    'created_by': operator, 'auto': bool(auto), 'tables': tables}
        (tmp / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        zip_path = BACKUP_DIR / f'backup_{"auto_" if auto else ""}{ts}.zip'
        # 同一秒内连续备份（如自动备份与手动备份撞车）不覆盖，追加序号
        seq = 1
        while zip_path.exists():
            seq += 1
            zip_path = BACKUP_DIR / f'backup_{"auto_" if auto else ""}{ts}_{seq}.zip'
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
            for f in tmp.iterdir():
                z.write(f, f.name)
        return {'success': True, 'filename': zip_path.name, 'path': str(zip_path),
                'size_kb': round(zip_path.stat().st_size / 1024, 1), 'tables': tables,
                'message': f'备份完成：{zip_path.name}（{round(zip_path.stat().st_size / 1024, 1)} KB）'}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def auto_policy() -> dict:
    """自动备份策略（跟随系统设置，不重启生效）。"""
    try:
        import settings_service
        p = settings_service.get('backup') or {}
    except Exception:
        p = {}
    return {
        'enabled': bool(p.get('enabled', True)),
        'interval_hours': int(p.get('interval_hours', 24)),
        'keep_count': int(p.get('keep_count', 10)),
    }


def auto_backups() -> list[dict]:
    """仅自动备份，按时间倒序（最新在前）。"""
    return [b for b in list_backups() if b.get('auto')]


def prune_auto_backups(keep_count: int) -> list[str]:
    """只清理自动备份，保留最近 keep_count 份；手动备份与恢复前快照不动。"""
    keep = max(1, int(keep_count))
    removed: list[str] = []
    for b in auto_backups()[keep:]:
        try:
            (BACKUP_DIR / b['filename']).unlink()
            removed.append(b['filename'])
        except OSError:
            pass
    return removed


def auto_backup_status() -> dict:
    """给界面展示：策略 + 最近一次自动备份时间 + 下次预计时间。"""
    policy = auto_policy()
    autos = auto_backups()
    last = autos[0]['created_at'] if autos else ''
    next_at = ''
    if policy['enabled']:
        if last:
            try:
                next_at = (datetime.fromisoformat(last) + timedelta(hours=policy['interval_hours'])).isoformat(timespec='seconds')
            except ValueError:
                next_at = ''
        else:
            next_at = '尽快（下一次巡检）'
    return {**policy, 'last_at': last, 'next_at': next_at, 'auto_count': len(autos)}


def run_auto_backup_if_due(now: datetime | None = None) -> dict | None:
    """后台巡检调用：到了间隔就做一次自动备份并按保留份数清理旧自动备份。"""
    policy = auto_policy()
    if not policy['enabled']:
        return None
    now = now or datetime.now()
    autos = auto_backups()
    if autos:
        try:
            last = datetime.fromisoformat(autos[0]['created_at'])
            if now - last < timedelta(hours=policy['interval_hours']):
                return None
        except (ValueError, KeyError):
            pass
    res = create_backup('system', note=f"自动备份（每 {policy['interval_hours']} 小时，保留 {policy['keep_count']} 份）", auto=True)
    res['pruned'] = prune_auto_backups(policy['keep_count'])
    return res


def restore_backup(filename: str, operator: str = 'system') -> dict:
    name = Path(filename or '').name
    path = BACKUP_DIR / name
    if not path.exists() or not name.endswith('.zip'):
        raise NotFoundError('备份文件不存在')
    auto = create_backup(operator, note='恢复前自动备份')
    tmp = BACKUP_DIR / f'_restore_{datetime.now():%Y%m%d_%H%M%S}'
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if 'enterprise.db' not in names:
                raise ValidationError('备份包缺少 enterprise.db')
            # 防 zip slip
            for member in names:
                if '/' in member or '\\' in member or member.startswith('..'):
                    raise ValidationError('备份包目录结构不合法')
            z.extractall(tmp)
        src_db = tmp / 'enterprise.db'
        conn = sqlite3.connect(str(src_db))
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if 'orders' not in tables:
                raise ValidationError('备份中的业务库缺少 orders 表，拒绝恢复')
            n = conn.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
        finally:
            conn.close()
        # 用 sqlite backup API 覆盖业务库，避免文件占用/半写
        src = sqlite3.connect(str(src_db))
        dst = sqlite3.connect(DATABASE_PATH)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        try:
            import cache_service
            cache_service.invalidate()
        except Exception:
            pass
        return {'success': True, 'restored': name, 'auto_backup': auto.get('filename'),
                'orders': int(n), 'message': f'已从 {name} 恢复业务库（订单 {n} 条）；原库已自动备份为 {auto.get("filename")}'}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def backup_path(filename: str) -> Path:
    name = Path(filename or '').name
    path = BACKUP_DIR / name
    if not path.exists() or not name.endswith('.zip'):
        raise NotFoundError('备份文件不存在')
    return path


def backup_file_path(filename: str) -> Path:
    """已废弃别名，保留兼容。"""
    return backup_path(filename)
