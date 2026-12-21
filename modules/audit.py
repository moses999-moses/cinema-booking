"""Журнал действий пользователей и администраторов."""
from datetime import datetime, timezone


class AuditLog:
    def __init__(self, db):
        self.db = db

    def log(self, action, entity_type, entity_id=None, details='', user_id=None, tx=None):
        now = datetime.now(timezone.utc).isoformat()
        sql = (
            'INSERT INTO audit_logs(user_id, action, entity_type, entity_id, details, created_at) '
            'VALUES(?,?,?,?,?,?)'
        )
        args = (user_id, str(action)[:60], str(entity_type)[:60], entity_id, str(details), now)
        if tx is not None:
            tx.execute(sql, args)
        else:
            with self.db.transaction(write=True) as t:
                t.execute(sql, args)

    def list_recent(self, limit=50):
        with self.db.transaction() as tx:
            return tx.all(
                '''
                SELECT a.id, a.user_id, u.username, a.action, a.entity_type,
                       a.entity_id, a.details, a.created_at
                FROM audit_logs a
                LEFT JOIN users u ON u.id = a.user_id
                ORDER BY a.id DESC
                LIMIT ?
                ''',
                (limit,),
            )
