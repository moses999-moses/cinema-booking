"""Автономная демонстрация первой контрольной точки."""
from tempfile import TemporaryDirectory
from pathlib import Path
from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from datetime import datetime, timezone


def main():
    with TemporaryDirectory() as tmp:
        db=Storage(str(Path(tmp)/'demo.sqlite3')); db.initialize()
        catalog=Catalog(db); seats=Seats(db)
        m=catalog.add_movie('Космос','Фантастика','Экспедиция на Марс',100,12)
        h=catalog.add_hall('Зал 1',2,5)
        sid=catalog.add_screening(m,h,datetime(2030,1,1,12,tzinfo=timezone.utc),400)
        tariff=seats.add_tariff('Льготный','0.75')
        print(catalog.get_movie(m)); print('Стоимость 3 мест:',seats.calculate_price(sid,tariff,3))
        seats.set_unavailable(seats.get_grid(sid)[2].id)
        for count in (1,3,5):
            blocks=seats.find_adjacent(sid,count)
            print(f'N={count}:', [[(s.row_num,s.seat_num) for s in b] for b in blocks])

if __name__=='__main__': main()
