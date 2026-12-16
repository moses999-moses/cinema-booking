"""Точка входа: веб-приложение или автономная демонстрация."""
import argparse
from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.models import DomainError
from demo import seed


def create_app(db=None):
    from flask import Flask, render_template, request, redirect, url_for
    app=Flask(__name__)
    db=db or Storage(); db.initialize()
    c,s,b=Catalog(db),Seats(db),Bookings(db)

    @app.errorhandler(DomainError)
    def domain_error(exc):
        return render_template('error.html',message=str(exc)),400

    def integer(value):
        try: return int(value)
        except (ValueError,TypeError): raise DomainError('Введите целое число') from None

    @app.get('/')
    def index():
        movies=c.list_movies(request.args.get('q',''))
        sessions=c.list_screenings(day=request.args.get('day') or None)
        halls={h.id:h for h in c.list_halls()}
        return render_template('index.html',movies=movies,sessions=sessions,halls=halls,occupancy={x.id:s.occupancy(x.id) for x in sessions})

    @app.get('/screenings/<int:sid>')
    def screening(sid):
        session=c.get_screening(sid); grid=s.get_grid(sid)
        groups=s.find_adjacent(sid,integer(request.args['count'])) if 'count' in request.args else None
        chosen={x.id for x in groups[0]} if groups else set()
        return render_template('screening.html',session=session,movie=c.get_movie(session.movie_id),grid=grid,groups=groups,chosen=chosen,tariffs=s.list_tariffs(),occupancy=s.occupancy(sid))

    @app.post('/screenings/<int:sid>/book')
    def book(sid):
        booking=b.create(sid,[integer(x) for x in request.form.getlist('seat_ids')],integer(request.form.get('tariff_id')))
        return redirect(url_for('booking',bid=booking.id))

    @app.get('/bookings/<int:bid>')
    def booking(bid):
        return render_template('booking.html',booking=b.get(bid))

    @app.post('/bookings/<int:bid>/cancel')
    def cancel(bid):
        b.cancel(bid); return redirect(url_for('booking',bid=bid))

    @app.get('/bookings')
    def lookup():
        return redirect(url_for('booking',bid=integer(request.args.get('id'))))

    @app.get('/admin')
    def admin():
        sessions=c.list_screenings()
        return render_template('admin.html',movies=c.list_movies(),halls=c.list_halls(),tariffs=s.list_tariffs(),sessions=sessions,occupancy={x.id:s.occupancy(x.id) for x in sessions})

    @app.post('/admin/<kind>')
    def admin_add(kind):
        f=request.form
        if kind=='movie': c.add_movie(f.get('title'),f.get('genre'),f.get('description'),integer(f.get('duration')),integer(f.get('age')))
        elif kind=='hall': c.add_hall(f.get('name'),integer(f.get('rows')),integer(f.get('seats')))
        elif kind=='tariff': s.add_tariff(f.get('name'),f.get('multiplier'))
        elif kind=='screening': c.add_screening(integer(f.get('movie_id')),integer(f.get('hall_id')),f.get('start_time'),f.get('price'))
        else: raise DomainError('Неизвестный справочник')
        return redirect(url_for('admin'))
    return app


def main():
    parser=argparse.ArgumentParser(description='Кинотеатр')
    parser.add_argument('--demo',action='store_true',help='Демонстрационные сценарии без Flask')
    parser.add_argument('--seed',action='store_true',help='Заполнить пустую БД')
    parser.add_argument('--port',type=int,default=8000)
    args=parser.parse_args()
    if args.demo:
        from demo import main as run_demo
        run_demo(); return
    db=Storage(); db.initialize()
    if args.seed: seed(db)
    create_app(db).run(host='127.0.0.1',port=args.port,debug=False)

if __name__=='__main__': main()
