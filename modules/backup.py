import hashlib
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from .models import DomainError

BACKUP_TABLES = (
    'users',
    'movies',
    'halls',
    'screenings',
    'tariffs',
    'bookings',
    'screening_seats',
    'booking_seats',
    'audit_logs',
)


def _json_default(obj):
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def _compute_checksum(data_dict):
    canonical = json.dumps(data_dict, ensure_ascii=False, sort_keys=True, default=_json_default).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


class BackupManager:
    def __init__(self, db, backup_dir=None):
        self.db = db
        self.backup_dir = backup_dir or os.path.join('instance', 'backups')
        os.makedirs(self.backup_dir, exist_ok=True)

    def create_backup(self, prefix='backup'):
        now = datetime.now(timezone.utc)
        timestamp = now.strftime('%Y%m%d_%H%M%S_%f')
        filename = f'{prefix}_{timestamp}.json'
        path = os.path.join(self.backup_dir, filename)

        data = {}
        with self.db.transaction() as tx:
            for table in BACKUP_TABLES:
                data[table] = tx.all(f'SELECT * FROM {table}')

        payload = {
            'created_at': now.isoformat(),
            'version': 1,
            'tables': list(BACKUP_TABLES),
            'checksum': _compute_checksum(data),
            'data': data,
        }
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=_json_default)
        return {
            'filename': filename,
            'created_at': payload['created_at'],
            'size_bytes': os.path.getsize(path),
            'counts': {t: len(data[t]) for t in BACKUP_TABLES},
        }

    def list_backups(self):
        items = []
        if not os.path.isdir(self.backup_dir):
            return items
        for name in sorted(os.listdir(self.backup_dir), reverse=True):
            if not name.endswith('.json'):
                continue
            path = os.path.join(self.backup_dir, name)
            try:
                info = self.verify_backup(name)
                items.append({
                    'filename': name,
                    'created_at': info['created_at'],
                    'size_bytes': os.path.getsize(path),
                    'valid': True,
                    'counts': info['counts'],
                })
            except DomainError as exc:
                items.append({
                    'filename': name,
                    'created_at': '—',
                    'size_bytes': os.path.getsize(path),
                    'valid': False,
                    'error': str(exc),
                    'counts': {},
                })
        return items

    def _safe_path(self, filename):
        if not filename or os.path.basename(filename) != filename or not filename.endswith('.json'):
            raise DomainError('Недопустимое имя файла резервной копии')
        path = os.path.join(self.backup_dir, filename)
        if not os.path.isfile(path):
            raise DomainError(f'Резервная копия не найдена: {filename}')
        return path

    def verify_backup(self, filename):
        path = self._safe_path(filename)
        try:
            with open(path, 'r', encoding='utf-8') as f:
                payload = json.load(f)
        except (OSError, json.JSONDecodeError):
            raise DomainError('Файл резервной копии повреждён или не является корректным JSON') from None

        if not isinstance(payload, dict) or 'data' not in payload or 'checksum' not in payload:
            raise DomainError('Неверная структура файла резервной копии')
        data = payload['data']
        if not isinstance(data, dict):
            raise DomainError('Поле data резервной копии повреждено')
        for table in BACKUP_TABLES:
            if table not in data or not isinstance(data[table], list):
                raise DomainError(f'В резервной копии отсутствует таблица {table}')
        if _compute_checksum(data) != payload['checksum']:
            raise DomainError('Контрольная сумма резервной копии не совпадает')
        return {
            'filename': filename,
            'created_at': payload.get('created_at', ''),
            'counts': {t: len(data[t]) for t in BACKUP_TABLES},
            'data': data,
        }

    def restore_backup(self, filename, create_safety_backup=True):
        verified = self.verify_backup(filename)
        safety = self.create_backup(prefix='pre_restore') if create_safety_backup else None
        data = verified['data']

        with self.db.transaction(write=True) as tx:
            for table in reversed(BACKUP_TABLES):
                tx.execute(f'DELETE FROM {table}')
            for table in BACKUP_TABLES:
                rows = data[table]
                if not rows:
                    continue
                cols = list(rows[0].keys())
                placeholders = ','.join('?' for _ in cols)
                col_list = ','.join(cols)
                sql = f'INSERT INTO {table}({col_list}) VALUES({placeholders})'
                for row in rows:
                    tx.execute(sql, tuple(row.get(c) for c in cols))
        return {
            'restored_from': filename,
            'safety_backup': safety['filename'] if safety else None,
            'counts': verified['counts'],
        }
