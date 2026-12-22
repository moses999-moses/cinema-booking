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

    def _validate_structure_and_relations(self, data):
        required_cols = {
            'users': {'id', 'username', 'password_hash', 'role'},
            'movies': {'id', 'title', 'genre', 'description', 'duration_min', 'age_rating'},
            'halls': {'id', 'name', 'rows_count', 'seats_per_row'},
            'screenings': {'id', 'movie_id', 'hall_id', 'start_time', 'base_price'},
            'tariffs': {'id', 'name', 'multiplier'},
            'bookings': {'id', 'screening_id', 'tariff_id', 'total_price', 'status', 'created_at'},
            'screening_seats': {'id', 'screening_id', 'row_num', 'seat_num', 'status'},
            'booking_seats': {'booking_id', 'seat_id', 'row_num', 'seat_num'},
            'audit_logs': {'id', 'action', 'entity_type'},
        }
        ids_by_table = {}
        for table, req in required_cols.items():
            rows = data.get(table, [])
            if not isinstance(rows, list):
                raise DomainError(f'Таблица {table} должна быть списком записей')
            seen_ids = set()
            for idx, row in enumerate(rows, start=1):
                if not isinstance(row, dict):
                    raise DomainError(f'Запись #{idx} в таблице {table} должна быть объектом')
                missing = req - set(row.keys())
                if missing:
                    raise DomainError(f'В таблице {table} (запись #{idx}) отсутствуют поля: {", ".join(sorted(missing))}')
                if 'id' in req:
                    rid = row['id']
                    if not isinstance(rid, int) or isinstance(rid, bool) or rid <= 0:
                        raise DomainError(f'Некорректный ID в таблице {table} (запись #{idx})')
                    if rid in seen_ids:
                        raise DomainError(f'Дублирующийся ID {rid} в таблице {table}')
                    seen_ids.add(rid)
            ids_by_table[table] = seen_ids

        # Foreign key checks
        for row in data['screenings']:
            if row['movie_id'] not in ids_by_table['movies']:
                raise DomainError(f"Нарушение связи: сеанс #{row['id']} ссылается на несуществующий фильм #{row['movie_id']}")
            if row['hall_id'] not in ids_by_table['halls']:
                raise DomainError(f"Нарушение связи: сеанс #{row['id']} ссылается на несуществующий зал #{row['hall_id']}")

        for row in data['bookings']:
            if row['screening_id'] not in ids_by_table['screenings']:
                raise DomainError(f"Нарушение связи: бронь #{row['id']} ссылается на несуществующий сеанс #{row['screening_id']}")
            if row['tariff_id'] not in ids_by_table['tariffs']:
                raise DomainError(f"Нарушение связи: бронь #{row['id']} ссылается на несуществующий тариф #{row['tariff_id']}")
            if row.get('user_id') is not None and row['user_id'] not in ids_by_table['users']:
                raise DomainError(f"Нарушение связи: бронь #{row['id']} ссылается на несуществующего пользователя #{row['user_id']}")

        for row in data['screening_seats']:
            if row['screening_id'] not in ids_by_table['screenings']:
                raise DomainError(f"Нарушение связи: место #{row['id']} ссылается на несуществующий сеанс #{row['screening_id']}")
            if row.get('booking_id') is not None and row['booking_id'] not in ids_by_table['bookings']:
                raise DomainError(f"Нарушение связи: место #{row['id']} ссылается на несуществующую бронь #{row['booking_id']}")

        for row in data['booking_seats']:
            if row['booking_id'] not in ids_by_table['bookings']:
                raise DomainError(f"Нарушение связи: booking_seats ссылается на несуществующую бронь #{row['booking_id']}")
            if row['seat_id'] not in ids_by_table['screening_seats']:
                raise DomainError(f"Нарушение связи: booking_seats ссылается на несуществующее место #{row['seat_id']}")

    def restore_backup(self, filename, create_safety_backup=True):
        verified = self.verify_backup(filename)
        data = verified['data']
        self._validate_structure_and_relations(data)
        safety = self.create_backup(prefix='pre_restore') if create_safety_backup else None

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
