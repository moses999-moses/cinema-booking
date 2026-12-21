import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.auth import Auth
from modules.importer import MovieImporter
from modules.backup import BackupManager
from modules.models import DomainError
from main import create_app


class Checkpoint4Tests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, 'test.sqlite3')
        self.backup_dir = os.path.join(self.tmpdir.name, 'backups')
        self.db = Storage(url=f'sqlite:///{self.db_path}')
        self.db.initialize()
        self.catalog = Catalog(self.db)
        self.seats = Seats(self.db)
        self.bookings = Bookings(self.db)
        self.auth = Auth(self.db)
        self.importer = MovieImporter(self.db, self.catalog)
        self.backups = BackupManager(self.db, backup_dir=self.backup_dir)

        self.admin = self.auth.register('admin', 'admin123', role='admin')
        self.user = self.auth.register('user', 'user123', role='user')
        self.m1 = self.catalog.add_movie('Звёздный маршрут', 'Фантастика', 'Описание 1', 110, 12)
        self.m2 = self.catalog.add_movie('Письма из лета', 'Драма', 'Описание 2', 95, 6)
        self.h1 = self.catalog.add_hall('Зал 1', 2, 4)
        self.t1 = self.seats.add_tariff('Стандарт', '1.000')
        future_time = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        self.s1 = self.catalog.add_screening(self.m1, self.h1, future_time, '300.00')
        self.app = create_app(db=self.db, backup_dir=self.backup_dir)
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def login(self, username, password):
        return self.client.post('/login', data={'username': username, 'password': password}, follow_redirects=False)

    # 1. Импорт корректного файла
    def test_01_import_valid_csv(self):
        raw = "title;genre;description;duration_min;age_rating\nНовый фильм;Комедия;Описание.;100;12\n".encode('utf-8')
        preview = self.importer.preview_file('ok.csv', raw)
        self.assertEqual(len(preview['valid']), 1)
        self.assertEqual(len(preview['errors']), 0)
        res = self.importer.commit_valid(preview['valid'])
        self.assertEqual(len(res['imported']), 1)
        self.assertEqual(len(res['failed']), 0)

    # 2. Импорт файла некорректного формата
    def test_02_import_invalid_format(self):
        with self.assertRaises(DomainError):
            self.importer.preview_file('movies.txt', b'hello')

    # 3. Отсутствие обязательных полей
    def test_03_import_missing_required_fields(self):
        raw = "title;genre\nБез полей;Драма\n".encode('utf-8')
        with self.assertRaises(DomainError):
            self.importer.preview_file('bad.csv', raw)

    # 4. Повторный импорт (дубликат не создаётся)
    def test_04_import_duplicate_rejected(self):
        raw = json.dumps([
            {'title': 'Уникальный', 'genre': 'Драма', 'description': 'Тест', 'duration_min': 90, 'age_rating': 6}
        ], ensure_ascii=False).encode('utf-8')
        p1 = self.importer.preview_file('m.json', raw)
        self.assertEqual(len(p1['valid']), 1)
        self.importer.commit_valid(p1['valid'])
        p2 = self.importer.preview_file('m.json', raw)
        self.assertEqual(len(p2['valid']), 0)
        self.assertEqual(len(p2['errors']), 1)

    # 5. Нарушение бизнес-правил при импорте
    def test_05_import_business_rules(self):
        raw = json.dumps([
            {'title': 'Долгий', 'genre': 'Драма', 'description': 'Тест', 'duration_min': 999, 'age_rating': 12},
            {'title': 'Рейтинг', 'genre': 'Драма', 'description': 'Тест', 'duration_min': 90, 'age_rating': 15},
        ], ensure_ascii=False).encode('utf-8')
        p = self.importer.preview_file('rules.json', raw)
        self.assertEqual(len(p['valid']), 0)
        self.assertEqual(len(p['errors']), 2)

    # 6. Успешная массовая операция (архивирование фильмов без активных броней)
    def test_06_bulk_archive_movies_success(self):
        res = self.catalog.bulk_archive_movies([self.m1, self.m2], archived=True)
        self.assertEqual(len(res['succeeded']), 2)
        self.assertEqual(len(res['failed']), 0)
        self.assertTrue(self.catalog.get_movie(self.m1).archived)

    # 7. Массовая операция с недопустимыми данными (фильм с активной бронью + несуществующий ID)
    def test_07_bulk_archive_movies_with_errors(self):
        seat = self.seats.get_grid(self.s1)[0][0]
        self.bookings.create(self.s1, [seat.id], self.t1, user_id=self.user.id)
        res = self.catalog.bulk_archive_movies([self.m1, self.m2, 99999], archived=True)
        self.assertEqual(len(res['succeeded']), 1)
        self.assertEqual(len(res['failed']), 2)

    # 8. Успешная массовая отмена бронирований
    def test_08_bulk_cancel_bookings(self):
        grid = self.seats.get_grid(self.s1)
        b1 = self.bookings.create(self.s1, [grid[0][0].id], self.t1, user_id=self.user.id)
        b2 = self.bookings.create(self.s1, [grid[0][1].id], self.t1, user_id=self.user.id)
        res = self.bookings.bulk_cancel([b1.id, b2.id])
        self.assertEqual(len(res['succeeded']), 2)
        self.assertFalse(self.bookings.get(b1.id).is_active())

    # 9. Попытка выполнения операций без прав администратора
    def test_09_admin_endpoints_forbidden_for_user(self):
        self.login('user', 'user123')
        self.assertEqual(self.client.get('/admin/import').status_code, 403)
        self.assertEqual(self.client.get('/admin/backups').status_code, 403)
        self.assertEqual(self.client.post('/admin/movies/bulk-archive', data={'movie_ids': [str(self.m1)]}).status_code, 403)

    # 10. Создание резервной копии
    def test_10_backup_create_and_verify(self):
        info = self.backups.create_backup()
        listed = self.backups.list_backups()
        self.assertTrue(any(b['filename'] == info['filename'] and b['valid'] for b in listed))

    # 11. Восстановление данных из резервной копии (+ страховочная копия)
    def test_11_backup_restore(self):
        info = self.backups.create_backup()
        m3 = self.catalog.add_movie('Временный фильм', 'Триллер', 'Должен исчезнуть', 88, 16)
        self.assertEqual(len(self.catalog.list_movies(include_archived=True)), 3)
        res = self.backups.restore_backup(info['filename'], create_safety_backup=True)
        self.assertIsNotNone(res['safety_backup'])
        self.assertEqual(len(self.catalog.list_movies(include_archived=True)), 2)


if __name__ == '__main__':
    unittest.main()
