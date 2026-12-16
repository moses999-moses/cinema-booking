from datetime import datetime, timezone
from decimal import Decimal
import pytest
from modules.models import Movie, Hall, DomainError, NotFound
from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats, adjacent_blocks

@pytest.fixture
def setup_cinema(tmp_path):
    db=Storage(str(tmp_path/'test.sqlite3')); db.initialize()
    c=Catalog(db); s=Seats(db)
    m=c.add_movie('Космос','Фантастика','Экспедиция',100,12)
    h=c.add_hall('Зал 1',2,5)
    sid=c.add_screening(m,h,datetime(2030,1,1,12,tzinfo=timezone.utc),400)
    t=s.add_tariff('Студент','0.75')
    return db,c,s,sid,t


def test_catalog(setup_cinema):
    _,c,_,sid,_=setup_cinema
    assert c.list_movies('фантастика')[0].title=='Космос'
    assert c.get_screening(sid).base_price==Decimal('400.00')


def test_models():
    assert Movie(1,'Фильм','Драма','Описание',90,16).suitable_for(18)
    assert Hall(1,'Зал',2,5).capacity==10
    with pytest.raises(DomainError): Movie(1,'','Драма','Описание',90,16)


def test_find_three(setup_cinema):
    _,_,s,sid,_=setup_cinema
    assert len(s.find_adjacent(sid,3))==6


def test_blocked_and_full_row(setup_cinema):
    _,_,s,sid,_=setup_cinema
    s.set_unavailable(s.get_grid(sid)[2].id)
    groups=s.find_adjacent(sid,5)
    assert len(groups)==1 and groups[0][0].row_num==2


def test_no_result(setup_cinema):
    _,_,s,sid,_=setup_cinema
    for seat in s.get_grid(sid): s.set_unavailable(seat.id)
    assert s.find_adjacent(sid,1)==[]
    assert adjacent_blocks([],1,5)==[]

@pytest.mark.parametrize('count',[0,-1,6,1.5,True])
def test_invalid_count(setup_cinema,count):
    _,_,s,sid,_=setup_cinema
    with pytest.raises(DomainError): s.find_adjacent(sid,count)


def test_missing(setup_cinema):
    _,_,s,_,_=setup_cinema
    with pytest.raises(NotFound): s.find_adjacent(999,2)


def test_price(setup_cinema):
    _,_,s,sid,t=setup_cinema
    assert s.calculate_price(sid,t,3)==Decimal('900.00')
