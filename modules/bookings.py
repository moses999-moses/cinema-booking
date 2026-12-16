from datetime import datetime, timezone
from .models import Booking, Screening, ScreeningSeat, Tariff, DomainError, Conflict, positive
from .movies import require


class Bookings:
    def __init__(self,db):
        self.db=db

    def create(self,screening_id,seat_ids,tariff_id):
        positive(screening_id,'ID сеанса'); positive(tariff_id,'ID тарифа')
        if not isinstance(seat_ids,(list,tuple)) or not seat_ids:
            raise DomainError('Выберите хотя бы одно место')
        for item in seat_ids: positive(item,'ID места')
        if len(set(seat_ids))!=len(seat_ids):
            raise DomainError('Места не должны повторяться')
        with self.db.transaction(write=True) as tx:
            s=require(tx,'screenings',Screening,screening_id)
            t=require(tx,'tariffs',Tariff,tariff_id)
            # Блокируем записи в одинаковом порядке, проверяем после получения блокировки.
            selected=[require(tx,'screening_seats',ScreeningSeat,i,True) for i in sorted(seat_ids)]
            if any(x.screening_id!=screening_id for x in selected):
                raise DomainError('Место относится к другому сеансу')
            if any(not x.is_free() for x in selected):
                raise Conflict('Одно из мест уже занято или недоступно')
            price=s.price_for(t,len(selected))
            now=datetime.now(timezone.utc).isoformat()
            bid=tx.insert("INSERT INTO bookings(screening_id,tariff_id,total_price,status,created_at) VALUES(?,?,?,'active',?)",(screening_id,tariff_id,price,now))
            for seat in selected:
                tx.execute("UPDATE screening_seats SET status='booked',booking_id=? WHERE id=?",(bid,seat.id))
            return require(tx,'bookings',Booking,bid)

    def get(self,booking_id):
        with self.db.transaction() as tx:
            return require(tx,'bookings',Booking,booking_id)

    def list(self):
        with self.db.transaction() as tx:
            return [Booking(**r) for r in tx.all('SELECT * FROM bookings ORDER BY id DESC')]

    def cancel(self,booking_id):
        with self.db.transaction(write=True) as tx:
            booking=require(tx,'bookings',Booking,booking_id,True)
            if not booking.is_active():
                raise Conflict('Бронирование уже отменено')
            tx.all('SELECT id FROM screening_seats WHERE booking_id=? ORDER BY id'+tx.lock,(booking_id,))
            tx.execute("UPDATE screening_seats SET status='free',booking_id=NULL WHERE booking_id=?",(booking_id,))
            tx.execute("UPDATE bookings SET status='cancelled' WHERE id=?",(booking_id,))
            return require(tx,'bookings',Booking,booking_id)
