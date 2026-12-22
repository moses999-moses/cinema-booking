from datetime import datetime, timezone
from .models import Booking, Movie, Screening, ScreeningSeat, Tariff, DomainError, Conflict, positive


class Bookings:
    def __init__(self, db):
        self.db = db

    def create(self, screening_id, seat_ids, tariff_id, user_id=None):
        positive(screening_id, 'ID сеанса')
        positive(tariff_id, 'ID тарифа')
        if user_id is not None:
            positive(user_id, 'ID пользователя')
        if not isinstance(seat_ids, (list, tuple)) or not seat_ids:
            raise DomainError('Выберите хотя бы одно место')
        for item in seat_ids:
            positive(item, 'ID места')
        if len(set(seat_ids)) != len(seat_ids):
            raise DomainError('Места не должны повторяться')

        with self.db.transaction(write=True) as tx:
            screening = tx.require('screenings', Screening, screening_id)
            movie = tx.require('movies', Movie, screening.movie_id)
            if movie.archived:
                raise Conflict('Нельзя бронировать билеты на архивный фильм')

            now_dt = datetime.now(timezone.utc)
            if screening.start_time.astimezone(timezone.utc) <= now_dt:
                raise Conflict('Нельзя бронировать билеты на уже начавшийся сеанс')

            tariff = tx.require('tariffs', Tariff, tariff_id)
            if tariff.archived:
                raise Conflict('Нельзя оформить бронирование по архивному тарифу')

            selected = [tx.require('screening_seats', ScreeningSeat, seat_id, lock=True) for seat_id in sorted(seat_ids)]
            if any(seat.screening_id != screening_id for seat in selected):
                raise DomainError('Место относится к другому сеансу')
            if any(not seat.is_free() for seat in selected):
                raise Conflict('Одно из мест уже занято или недоступно')

            price = screening.price_for(tariff, len(selected))
            now = now_dt.isoformat()
            booking_id = tx.insert(
                "INSERT INTO bookings(screening_id, tariff_id, user_id, total_price, status, created_at) "
                "VALUES(?,?,?,?, 'active', ?)",
                (screening_id, tariff_id, user_id, price, now),
            )
            for seat in selected:
                tx.execute(
                    "UPDATE screening_seats SET status='booked', booking_id=? WHERE id=?",
                    (booking_id, seat.id),
                )
                tx.execute(
                    "INSERT INTO booking_seats(booking_id, seat_id, row_num, seat_num) VALUES(?,?,?,?)",
                    (booking_id, seat.id, seat.row_num, seat.seat_num),
                )
            return tx.require('bookings', Booking, booking_id)

    def get(self, booking_id):
        with self.db.transaction() as tx:
            return tx.require('bookings', Booking, booking_id)

    def get_seats(self, booking_id):
        positive(booking_id, 'ID брони')
        with self.db.transaction() as tx:
            tx.require('bookings', Booking, booking_id)
            return tx.all(
                'SELECT seat_id, row_num, seat_num FROM booking_seats WHERE booking_id=? ORDER BY row_num, seat_num',
                (booking_id,),
            )

    def list(self):
        with self.db.transaction() as tx:
            return [Booking(**row) for row in tx.all('SELECT * FROM bookings ORDER BY id DESC')]

    def list_by_user(self, user_id):
        positive(user_id, 'ID пользователя')
        with self.db.transaction() as tx:
            return [
                Booking(**row)
                for row in tx.all('SELECT * FROM bookings WHERE user_id=? ORDER BY id DESC', (user_id,))
            ]

    def cancel(self, booking_id):
        with self.db.transaction(write=True) as tx:
            booking = tx.require('bookings', Booking, booking_id, lock=True)
            if not booking.is_active():
                raise Conflict('Бронирование уже отменено')
            screening = tx.require('screenings', Screening, booking.screening_id)
            now_dt = datetime.now(timezone.utc)
            if screening.start_time.astimezone(timezone.utc) <= now_dt:
                raise Conflict('Нельзя отменить бронирование после начала сеанса')
            tx.all('SELECT id FROM screening_seats WHERE booking_id=? ORDER BY id' + tx.lock, (booking_id,))
            tx.execute("UPDATE screening_seats SET status='free', booking_id=NULL WHERE booking_id=?", (booking_id,))
            tx.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
            return tx.require('bookings', Booking, booking_id)

    def bulk_cancel(self, booking_ids):
        if not isinstance(booking_ids, (list, tuple)) or not booking_ids:
            raise DomainError('Выберите хотя бы одно бронирование')
        succeeded = []
        failed = []
        seen = set()
        for raw_id in booking_ids:
            try:
                bid = int(raw_id)
                if bid in seen:
                    continue
                seen.add(bid)
                b = self.cancel(bid)
                succeeded.append({'id': b.id, 'screening_id': b.screening_id})
            except (ValueError, TypeError, DomainError) as exc:
                failed.append({'id': raw_id, 'reason': str(exc)})
        return {'succeeded': succeeded, 'failed': failed}
