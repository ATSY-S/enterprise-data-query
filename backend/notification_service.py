"""站内通知：审批结果、导入完成、告警等消息中心，带未读角标。"""
import store
from exceptions import NotFoundError, PermissionDeniedError


def notify(username: str, title: str, content: str = '', kind: str = 'info') -> int:
    if not username:
        return 0
    with store.conn() as c:
        cur = c.execute('''INSERT INTO notifications(username,title,content,kind,is_read,created_at)
                           VALUES(?,?,?,?,0,?)''',
                        (username, title[:120], (content or '')[:1000], kind, store.now_iso()))
        c.commit()
        return int(cur.lastrowid)


def notify_admins(title: str, content: str = '', kind: str = 'warning') -> int:
    """给所有管理员发站内通知（告警/待审批提醒）。"""
    try:
        with store.conn() as c:
            admins = [r[0] for r in c.execute("SELECT username FROM users WHERE role='admin' AND status='active'").fetchall()]
    except Exception:
        admins = []
    n = 0
    for a in admins:
        notify(a, title, content, kind)
        n += 1
    return n


def list_notifications(username: str, unread_only: bool = False, limit: int = 50) -> list[dict]:
    sql = 'SELECT * FROM notifications WHERE username=?'
    args = [username]
    if unread_only:
        sql += ' AND is_read=0'
    sql += ' ORDER BY id DESC LIMIT ?'
    args.append(max(1, min(limit, 200)))
    with store.conn() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def unread_count(username: str) -> int:
    with store.conn() as c:
        return int(c.execute('SELECT COUNT(*) FROM notifications WHERE username=? AND is_read=0',
                             (username,)).fetchone()[0])


def mark_read(notif_id: int, user: dict) -> dict:
    with store.conn() as c:
        row = c.execute('SELECT username FROM notifications WHERE id=?', (notif_id,)).fetchone()
        if not row:
            raise NotFoundError('通知不存在')
        if row[0] != user.get('username') and user.get('role') != 'admin':
            raise PermissionDeniedError('只能操作自己的通知')
        c.execute('UPDATE notifications SET is_read=1 WHERE id=?', (notif_id,))
        c.commit()
    return {'success': True}


def mark_all_read(username: str) -> dict:
    with store.conn() as c:
        c.execute('UPDATE notifications SET is_read=1 WHERE username=?', (username,))
        c.commit()
    return {'success': True, 'message': '全部标为已读'}
