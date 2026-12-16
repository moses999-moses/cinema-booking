from datetime import datetime, timezone
from decimal import Decimal
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.models import Conflict, DomainError, NotFound


class TestCheckpoint3(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / 'test_cp3.sqlite3')
        self.db = Storage(self.db_path)
        self.db.initialize()
        self.catalog = Catalog(self.db)
        self.seats = Seats(self.db)
        self.bookings = Bookings(self.db)
        self.movie_id = self.catalog.add_movie('Космос', 'Фантастика', 'Экспедиция к Марсу', 100, 12)
        self.hall_id = self.catalog.add_hall('Зал 1', 2, 5)
        self.screening_id = self.catalog.add_screening(
            self.movie_id, self.hall_id, datetime(2030, 1, 1, 12, tzinfo=timezone.utc), 400
        )
        self.tariff_id = self.seats.add_tariff('Студент', '0.75')

    def tearDown(self):
        self._tmp.cleanup()

    def test_persistence_across_restart(self):
        seat_ids = [x.id for x in self.seats.find_adjacent(self.screening_id, 2)[0]]
        booking = self.bookings.create(self.screening_id, seat_ids, self.tariff_id)

        # Повторное подключение к тому же хранилищу (имитация перезапуска приложения)
        reopened_db = Storage(self.db_path)
        reopened_catalog = Catalog(reopened_db)
        reopened_seats = Seats(reopened_db)
        reopened_bookings = Bookings(reopened_db)

        self.assertEqual(reopened_catalog.get_movie(self.movie_id).title, 'Космос')
        self.assertEqual(reopened_bookings.get(booking.id).total_price, Decimal('600.00'))
        self.assertEqual(reopened_seats.occupancy(self.screening_id)['booked'], 2)

    def test_archive_and_delete_entities_with_integrity_rules(self):
        # Нельзя удалить фильм с созданными сеансами
        with self.assertRaises(Conflict):
            self.catalog.delete_movie(self.movie_id)

        # Нельзя архивировать фильм, пока есть активная бронь
        seat_id = self.seats.get_grid(self.screening_id)[0].id
        booking = self.bookings.create(self.screening_id, [seat_id], self.tariff_id)
        with self.assertRaises(Conflict):
            self.catalog.archive_movie(self.movie_id, True)

        # После отмены брони архивирование разрешено, фильм скрывается из активной афиши
        self.bookings.cancel(booking.id)
        archived_movie = self.catalog.archive_movie(self.movie_id, True)
        self.assertTrue(archived_movie.archived)
        self.assertEqual(self.catalog.list_movies(), [])
        self.assertEqual(len(self.catalog.list_movies(include_archived=True)), 1)

        # Нельзя создать новый сеанс на архивный фильм
        with self.assertRaises(Conflict):
            self.catalog.add_screening(
                self.movie_id, self.hall_id, datetime(2030, 1, 2, 12, tzinfo=timezone.utc), 450
            )

        # Фильм без сеансов можно удалить полностью
        extra_movie = self.catalog.add_movie('Короткий метр', 'Драма', 'Описание', 45, 0)
        self.catalog.delete_movie(extra_movie)
        with self.assertRaises(NotFound):
            self.catalog.get_movie(extra_movie)

    def test_archive_tariff_blocks_new_booking_but_keeps_history(self):
        seat_id = self.seats.get_grid(self.screening_id)[1].id
        booking = self.bookings.create(self.screening_id, [seat_id], self.tariff_id)

        # Использованный тариф нельзя удалить, но можно архивировать
        with self.assertRaises(Conflict):
            self.seats.delete_tariff(self.tariff_id)

        archived_tariff = self.seats.archive_tariff(self.tariff_id, True)
        self.assertTrue(archived_tariff.archived)
        self.assertEqual(self.seats.list_tariffs(), [])

        # По архивному тарифу нельзя оформить новую бронь
        another_seat = self.seats.get_grid(self.screening_id)[2].id
        with self.assertRaises(Conflict):
            self.bookings.create(self.screening_id, [another_seat], self.tariff_id)

        # Ранее оформленная бронь сохраняет корректные данные
        self.assertEqual(self.bookings.get(booking.id).total_price, Decimal('300.00'))

    def test_screening_filtering_by_movie_and_day(self):
        second_movie = self.catalog.add_movie('Второй фильм', 'Комедия', 'Описание', 90, 6)
        self.catalog.add_screening(
            second_movie, self.hall_id, datetime(2030, 1, 5, 18, tzinfo=timezone.utc), 350
        )
        self.assertEqual(len(self.catalog.list_screenings(movie_id=second_movie)), 1)
        self.assertEqual(len(self.catalog.list_screenings(day='2030-01-01')), 1)
        with self.assertRaises(DomainError):
            self.catalog.list_screenings(day='01-01-2030')


if __name__ == '__main__':
    unittest.main()
