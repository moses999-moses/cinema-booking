from datetime import datetime, timezone
from .models import Booking, Screening, ScreeningSeat, Tariff, DomainError, Conflict, positive


class Bookings:
    def __init__(self, db):
        self.db = db

    def create(self, screening_id, seat_ids, tariff_id):
        positive(screening_id, 'ID сеанса')
        positive(tariff_id, 'ID тарифа')
        if not isinstance(seat_ids, (list, tuple)) or not seat_ids:
            raise DomainError('Выберите хотя бы одно место')
        for item in seat_ids:
            positive(item, 'ID места')
        if len(set(seat_ids)) != len(seat_ids):
            raise DomainError('Места не должны повторяться')

        with self.db.transaction(write=True) as tx:
            screening = tx.require('screenings', Screening, screening_id)
            tariff = tx.require('tariffs', Tariff, tariff_id)
            if tariff.archived:
                raise Conflict('Нельзя оформить бронирование по архивному тарифу')

            # Блокируем записи мест в порядке возрастания ID для предотвращения взаимоблокировок.
            selected = [tx.require('screening_seats', ScreeningSeat, seat_id, lock=True) for seat_id in sorted(seat_ids)]
            if any(seat.screening_id != screening_id for seat in selected):
                raise DomainError('Место относится к другому сеансу')
            if any(not seat.is_free() for seat in selected):
                raise Conflict('Одно из мест уже занято или недоступно')

            price = screening.price_for(tariff, len(selected))
            now = datetime.now(timezone.utc).isoformat()
            booking_id = tx.insert(
                "INSERT INTO bookings(screening_id, tariff_id, total_price, status, created_at) VALUES(?,?,?,'active',?)",
                (screening_id, tariff_id, price, now),
            )
            for seat in selected:
                tx.execute(
                    "UPDATE screening_seats SET status='booked', booking_id=? WHERE id=?",
                    (booking_id, seat.id),
                )
            return tx.require('bookings', Booking, booking_id)

    def get(self, booking_id):
        with self.db.transaction() as tx:
            return tx.require('bookings', Booking, booking_id)

    def list(self):
        with self.db.transaction() as tx:
            return [Booking(**row) for row in tx.all('SELECT * FROM bookings ORDER BY id DESC')]

    def cancel(self, booking_id):
        with self.db.transaction(write=True) as tx:
            booking = tx.require('bookings', Booking, booking_id, lock=True)
            if not booking.is_active():
                raise Conflict('Бронирование уже отменено')
            tx.all('SELECT id FROM screening_seats WHERE booking_id=? ORDER BY id' + tx.lock, (booking_id,))
            tx.execute("UPDATE screening_seats SET status='free', booking_id=NULL WHERE booking_id=?", (booking_id,))
            tx.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
            return tx.require('bookings', Booking, booking_id)
