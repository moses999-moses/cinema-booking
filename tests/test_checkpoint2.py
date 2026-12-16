from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier
import pytest
from modules.bookings import Bookings
from modules.models import Conflict, DomainError, NotFound
from test_checkpoint1 import setup_cinema


def test_create_cancel_rebook(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db)
    ids=[x.id for x in s.find_adjacent(sid,3)[0]]
    booking=b.create(sid,ids,t)
    assert booking.total_price==Decimal('900.00') and booking.is_active()
    assert s.occupancy(sid)=={'booked':3,'capacity':10,'percent':30.0}
    assert not b.cancel(booking.id).is_active()
    assert s.occupancy(sid)['booked']==0
    assert b.create(sid,ids,t).id!=booking.id


@pytest.mark.parametrize('bad',[[],[1,1],[0],[True],None,'1'])
def test_bad_selection(setup_cinema,bad):
    db,c,s,sid,t=setup_cinema; b=Bookings(db)
    with pytest.raises(DomainError): b.create(sid,bad,t)
    assert not b.list() and s.occupancy(sid)['booked']==0


def test_atomic_unavailable(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db); ids=[x.id for x in s.get_grid(sid)[:2]]
    s.set_unavailable(ids[1]);
    with pytest.raises(Conflict): b.create(sid,ids,t)
    assert not b.list() and s.get_grid(sid)[0].is_free()


def test_wrong_session_and_missing(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db); session=c.get_screening(sid)
    other=c.add_screening(session.movie_id,session.hall_id,datetime(2030,1,2,tzinfo=timezone.utc),400)
    with pytest.raises(DomainError): b.create(sid,[s.get_grid(other)[0].id],t)
    with pytest.raises(NotFound): b.create(sid,[99999],t)
    with pytest.raises(NotFound): b.create(sid,[s.get_grid(sid)[0].id],99999)
    with pytest.raises(NotFound): b.cancel(99999)
    assert not b.list()


def test_double_cancel(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db)
    booking=b.create(sid,[s.get_grid(sid)[0].id],t); b.cancel(booking.id)
    with pytest.raises(Conflict): b.cancel(booking.id)


def test_all_seats(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db)
    b.create(sid,[x.id for x in s.get_grid(sid)],t)
    assert s.occupancy(sid)['percent']==100 and s.find_adjacent(sid,1)==[]


def test_zero_price_rounding(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db); session=c.get_screening(sid)
    other=c.add_screening(session.movie_id,session.hall_id,datetime(2030,1,2,tzinfo=timezone.utc),0)
    assert b.create(other,[s.get_grid(other)[0].id],t).total_price==0
    assert s.calculate_price(sid,s.add_tariff('Test','0.333'),1)==Decimal('133.20')


def test_concurrent_booking(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db); seat=s.get_grid(sid)[0].id; gate=Barrier(2)
    def attempt():
        gate.wait()
        try: b.create(sid,[seat],t); return 'ok'
        except Conflict: return 'conflict'
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:attempt(),range(2)))
    assert sorted(results)==['conflict','ok'] and len(b.list())==1


def test_no_block_booked(setup_cinema):
    db,c,s,sid,t=setup_cinema; b=Bookings(db); seat=s.get_grid(sid)[0].id
    b.create(sid,[seat],t)
    with pytest.raises(Conflict): s.set_unavailable(seat)
