"""我的收藏：收藏高频问题，一键再问；按用户隔离。"""
import store
from exceptions import NotFoundError, PermissionDeniedError, ValidationError


def list_favorites(username: str) -> list[dict]:
    with store.conn() as c:
        rows = c.execute('SELECT * FROM favorites WHERE username=? ORDER BY id DESC', (username,)).fetchall()
    return [dict(r) for r in rows]


def add_favorite(username: str, question: str, note: str = '') -> dict:
    q = (question or '').strip()
    if not q:
        raise ValidationError('收藏的问题不能为空')
    with store.conn() as c:
        c.execute('''INSERT OR IGNORE INTO favorites(username,question,note,created_at)
                     VALUES(?,?,?,?)''',
                  (username, q[:300], (note or '')[:200], store.now_iso()))
        c.execute('UPDATE favorites SET note=? WHERE username=? AND question=?',
                  ((note or '')[:200], username, q[:300]))
        c.commit()
        r = c.execute('SELECT * FROM favorites WHERE username=? AND question=?', (username, q[:300])).fetchone()
    return {'success': True, 'favorite': dict(r), 'message': '已收藏'}


def remove_favorite(fav_id: int, user: dict) -> dict:
    with store.conn() as c:
        row = c.execute('SELECT username FROM favorites WHERE id=?', (fav_id,)).fetchone()
        if not row:
            raise NotFoundError('收藏不存在')
        if row[0] != user.get('username') and user.get('role') != 'admin':
            raise PermissionDeniedError('只能删除自己的收藏')
        c.execute('DELETE FROM favorites WHERE id=?', (fav_id,))
        c.commit()
    return {'success': True, 'message': '已取消收藏'}
