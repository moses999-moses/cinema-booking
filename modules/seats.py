from collections import deque
from .models import Hall, Screening, ScreeningSeat, Tariff, SeatStatus, DomainError, Conflict, positive
from .movies import require


def adjacent_blocks(seats, count, row_length):
    """Все скользящие окна из N соседних свободных мест. Не соединяет ряды и разрывы."""
    positive(row_length,'Длина ряда')
    positive(count,'Количество мест')
    if count > row_length:
        raise DomainError('Запрошено больше мест, чем в одном ряду')
    result, window = [], deque(maxlen=count)
    previous = None
    for seat in sorted(seats,key=lambda s:(s.row_num,s.seat_num)):
        if previous is None or seat.row_num != previous.row_num or seat.seat_num != previous.seat_num+1:
            window.clear()
        if seat.is_free():
            window.append(seat)
            if len(window)==count:
                result.append(tuple(window))
        else:
            window.clear()
        previous = seat
    return result


class Seats:
    def __init__(self,db):
        self.db=db

    def get_grid(self,screening_id):
        with self.db.transaction() as tx:
            require(tx,'screenings',Screening,screening_id)
            return [ScreeningSeat(**r) for r in tx.all('SELECT * FROM screening_seats WHERE screening_id=? ORDER BY row_num,seat_num',(screening_id,))]

    def find_adjacent(self,screening_id,count):
        with self.db.transaction() as tx:
            s=require(tx,'screenings',Screening,screening_id)
            h=require(tx,'halls',Hall,s.hall_id)
            grid=[ScreeningSeat(**r) for r in tx.all('SELECT * FROM screening_seats WHERE screening_id=? ORDER BY row_num,seat_num',(screening_id,))]
            return adjacent_blocks(grid,count,h.seats_per_row)

    def add_tariff(self,name,multiplier):
        t=Tariff(1,name,multiplier)
        with self.db.transaction(write=True) as tx:
            return tx.insert('INSERT INTO tariffs(name,multiplier) VALUES(?,?)',(t.name,t.multiplier))

    def list_tariffs(self):
        with self.db.transaction() as tx:
            return [Tariff(**r) for r in tx.all('SELECT * FROM tariffs ORDER BY id')]

    def edit_tariff(self,tariff_id,name,multiplier):
        t=Tariff(tariff_id,name,multiplier)
        with self.db.transaction(write=True) as tx:
            require(tx,'tariffs',Tariff,tariff_id,True)
            tx.execute('UPDATE tariffs SET name=?,multiplier=? WHERE id=?',(t.name,t.multiplier,t.id))
        return t

    def calculate_price(self,screening_id,tariff_id,count):
        with self.db.transaction() as tx:
            s=require(tx,'screenings',Screening,screening_id)
            t=require(tx,'tariffs',Tariff,tariff_id)
            h=require(tx,'halls',Hall,s.hall_id)
            positive(count,'Количество мест')
            if count>h.capacity:
                raise DomainError('Количество превышает вместимость зала')
            return s.price_for(t,count)

    def occupancy(self,screening_id):
        with self.db.transaction() as tx:
            s=require(tx,'screenings',Screening,screening_id)
            h=require(tx,'halls',Hall,s.hall_id)
            booked=tx.one("SELECT count(*) AS n FROM screening_seats WHERE screening_id=? AND status='booked'",(screening_id,))['n']
            return {'booked':booked,'capacity':h.capacity,'percent':round(booked/h.capacity*100,2)}

    def set_unavailable(self,seat_id,unavailable=True):
        if type(unavailable) is not bool:
            raise DomainError('Ожидается логическое значение')
        with self.db.transaction(write=True) as tx:
            s=require(tx,'screening_seats',ScreeningSeat,seat_id,True)
            if s.status==SeatStatus.BOOKED:
                raise Conflict('Нельзя блокировать забронированное место')
            tx.execute('UPDATE screening_seats SET status=? WHERE id=?',('unavailable' if unavailable else 'free',seat_id))
