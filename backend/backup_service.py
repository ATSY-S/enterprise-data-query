"""数据库备份与恢复：zip 打包业务库 + 元数据库快照，可一键恢复业务库。

恢复只替换业务库 enterprise.db（用户、审计、语义层等元数据不受影响），
恢复前自动再备份一次当前库，避免恢复错文件。
"""
import json
import shutil
import sqlite3
import zipfile
from datetime import datetime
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
    for p in sorted(BACKUP_DIR.glob('backup_*.zip'), key=lambda x: x.stat().st_mtime, reverse=True):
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
                    'created_by': meta.get('created_by', '')})
    return out


def create_backup(operator: str = 'system', note: str = '') -> dict:
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    tmp = BACKUP_DIR / f'_tmp_{ts}'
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
                    'created_by': operator, 'tables': tables}
        (tmp / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        zip_path = BACKUP_DIR / f'backup_{ts}.zip'
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
            for f in tmp.iterdir():
                z.write(f, f.name)
        return {'success': True, 'filename': zip_path.name, 'path': str(zip_path),
                'size_kb': round(zip_path.stat().st_size / 1024, 1), 'tables': tables,
                'message': f'备份完成：{zip_path.name}（{round(zip_path.stat().st_size / 1024, 1)} KB）'}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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
