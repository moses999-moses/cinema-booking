"""Учетные записи, аутентификация и разграничение прав доступа (RBAC)."""
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash
from .models import User, UserRole, DomainError, Conflict, Unauthorized, text


class Auth:
    def __init__(self, db):
        self.db = db

    def register(self, username, password, role='user'):
        clean_username = text(username, 'Имя пользователя', 100)
        if len(clean_username) < 3:
            raise DomainError('Имя пользователя должно содержать минимум 3 символа')
        if not isinstance(password, str) or len(password) < 4:
            raise DomainError('Пароль должен содержать минимум 4 символа')
        try:
            clean_role = UserRole(role)
        except ValueError:
            raise DomainError('Неизвестная роль пользователя') from None

        password_hash = generate_password_hash(password)
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction(write=True) as tx:
            existing = tx.one('SELECT id FROM users WHERE username=?', (clean_username,))
            if existing is not None:
                raise Conflict('Пользователь с таким именем уже существует')
            user_id = tx.insert(
                'INSERT INTO users(username, password_hash, role, created_at) VALUES(?,?,?,?)',
                (clean_username, password_hash, clean_role.value, now),
            )
            return tx.require('users', User, user_id)

    def authenticate(self, username, password):
        if not isinstance(username, str) or not isinstance(password, str):
            raise Unauthorized('Неверное имя пользователя или пароль')
        clean_username = username.strip()
        with self.db.transaction() as tx:
            row = tx.one('SELECT * FROM users WHERE username=?', (clean_username,))
        if row is None or not check_password_hash(row['password_hash'], password):
            raise Unauthorized('Неверное имя пользователя или пароль')
        return User(**row)

    def get(self, user_id):
        with self.db.transaction() as tx:
            return tx.require('users', User, user_id)

    def list_users(self):
        with self.db.transaction() as tx:
            return [User(**row) for row in tx.all('SELECT * FROM users ORDER BY id')]
