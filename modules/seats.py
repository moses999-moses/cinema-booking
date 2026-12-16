from collections import deque
from .models import Hall, Screening, ScreeningSeat, Tariff, SeatStatus, DomainError, Conflict, positive


def adjacent_blocks(seats, count, row_length):
    """Все скользящие окна из N соседних свободных мест. Не соединяет ряды и разрывы."""
    positive(row_length, 'Длина ряда')
    positive(count, 'Количество мест')
    if count > row_length:
        raise DomainError('Запрошено больше мест, чем в одном ряду')
    result, window = [], deque(maxlen=count)
    previous = None
    for seat in sorted(seats, key=lambda s: (s.row_num, s.seat_num)):
        if previous is None or seat.row_num != previous.row_num or seat.seat_num != previous.seat_num + 1:
            window.clear()
        if seat.is_free():
            window.append(seat)
            if len(window) == count:
                result.append(tuple(window))
        else:
            window.clear()
        previous = seat
    return result


class Seats:
    def __init__(self, db):
        self.db = db

    def get_grid(self, screening_id):
        with self.db.transaction() as tx:
            tx.require('screenings', Screening, screening_id)
            rows = tx.all(
                'SELECT * FROM screening_seats WHERE screening_id=? ORDER BY row_num, seat_num',
                (screening_id,),
            )
            return [ScreeningSeat(**row) for row in rows]

    def find_adjacent(self, screening_id, count):
        with self.db.transaction() as tx:
            screening = tx.require('screenings', Screening, screening_id)
            hall = tx.require('halls', Hall, screening.hall_id)
            rows = tx.all(
                'SELECT * FROM screening_seats WHERE screening_id=? ORDER BY row_num, seat_num',
                (screening_id,),
            )
            grid = [ScreeningSeat(**row) for row in rows]
            return adjacent_blocks(grid, count, hall.seats_per_row)

    def add_tariff(self, name, multiplier):
        tariff = Tariff(1, name, multiplier)
        with self.db.transaction(write=True) as tx:
            return tx.insert(
                'INSERT INTO tariffs(name, multiplier) VALUES(?,?)',
                (tariff.name, tariff.multiplier),
            )

    def list_tariffs(self, include_archived=False):
        with self.db.transaction() as tx:
            tariffs = [Tariff(**row) for row in tx.all('SELECT * FROM tariffs ORDER BY id')]
        return [t for t in tariffs if include_archived or not t.archived]

    def edit_tariff(self, tariff_id, name, multiplier):
        with self.db.transaction(write=True) as tx:
            existing = tx.require('tariffs', Tariff, tariff_id, lock=True)
            updated = Tariff(tariff_id, name, multiplier, existing.archived)
            tx.execute(
                'UPDATE tariffs SET name=?, multiplier=? WHERE id=?',
                (updated.name, updated.multiplier, updated.id),
            )
        return updated

    def archive_tariff(self, tariff_id, archived=True):
        if type(archived) is not bool:
            raise DomainError('Ожидается логическое значение')
        with self.db.transaction(write=True) as tx:
            tx.require('tariffs', Tariff, tariff_id, lock=True)
            tx.execute('UPDATE tariffs SET archived=? WHERE id=?', (archived, tariff_id))
            return tx.require('tariffs', Tariff, tariff_id)

    def delete_tariff(self, tariff_id):
        with self.db.transaction(write=True) as tx:
            tx.require('tariffs', Tariff, tariff_id, lock=True)
            used = tx.one('SELECT COUNT(*) AS n FROM bookings WHERE tariff_id=?', (tariff_id,))['n']
            if used > 0:
                raise Conflict('Нельзя удалить тариф, использованный в бронированиях; используйте архивирование')
            tx.execute('DELETE FROM tariffs WHERE id=?', (tariff_id,))

    def calculate_price(self, screening_id, tariff_id, count):
        with self.db.transaction() as tx:
            screening = tx.require('screenings', Screening, screening_id)
            tariff = tx.require('tariffs', Tariff, tariff_id)
            hall = tx.require('halls', Hall, screening.hall_id)
            positive(count, 'Количество мест')
            if count > hall.capacity:
                raise DomainError('Количество превышает вместимость зала')
            return screening.price_for(tariff, count)

    def occupancy(self, screening_id):
        with self.db.transaction() as tx:
            screening = tx.require('screenings', Screening, screening_id)
            hall = tx.require('halls', Hall, screening.hall_id)
            booked = tx.one(
                "SELECT count(*) AS n FROM screening_seats WHERE screening_id=? AND status='booked'",
                (screening_id,),
            )['n']
            return {'booked': booked, 'capacity': hall.capacity, 'percent': round(booked / hall.capacity * 100, 2)}

    def set_unavailable(self, seat_id, unavailable=True):
        if type(unavailable) is not bool:
            raise DomainError('Ожидается логическое значение')
        with self.db.transaction(write=True) as tx:
            seat = tx.require('screening_seats', ScreeningSeat, seat_id, lock=True)
            if seat.status == SeatStatus.BOOKED:
                raise Conflict('Нельзя блокировать забронированное место')
            tx.execute(
                'UPDATE screening_seats SET status=? WHERE id=?',
                ('unavailable' if unavailable else 'free', seat_id),
            )
