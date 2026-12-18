"""Точка входа: веб-приложение или автономная демонстрация."""
import argparse
from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.models import DomainError, NotFound
from demo import seed


def create_app(db=None):
    from flask import Flask, render_template, request, redirect, url_for

    app = Flask(__name__)
    db = db or Storage()
    db.initialize()
    catalog, seats, bookings = Catalog(db), Seats(db), Bookings(db)

    @app.errorhandler(NotFound)
    def not_found(exc):
        return render_template('error.html', message=str(exc)), 404

    @app.errorhandler(DomainError)
    def domain_error(exc):
        return render_template('error.html', message=str(exc)), 400

    def parse_int(value, label='число'):
        try:
            if value is None or str(value).strip() == '':
                raise ValueError
            return int(value)
        except (ValueError, TypeError):
            raise DomainError(f'Введите корректное целое {label}') from None

    @app.get('/')
    def index():
        movies = catalog.list_movies(request.args.get('q', ''))
        sessions = catalog.list_screenings(day=request.args.get('day') or None)
        halls = {h.id: h for h in catalog.list_halls()}
        occupancy = {s.id: seats.occupancy(s.id) for s in sessions}
        return render_template('index.html', movies=movies, sessions=sessions, halls=halls, occupancy=occupancy)

    @app.get('/screenings/<int:sid>')
    def screening(sid):
        session = catalog.get_screening(sid)
        grid = seats.get_grid(sid)
        count_raw = request.args.get('count', '').strip()
        groups = seats.find_adjacent(sid, parse_int(count_raw, 'количество мест')) if count_raw else None
        chosen = {x.id for x in groups[0]} if groups else set()
        return render_template(
            'screening.html',
            session=session,
            movie=catalog.get_movie(session.movie_id),
            grid=grid,
            groups=groups,
            chosen=chosen,
            tariffs=seats.list_tariffs(),
            occupancy=seats.occupancy(sid),
        )

    @app.post('/screenings/<int:sid>/book')
    def book(sid):
        seat_ids = [parse_int(x, 'ID места') for x in request.form.getlist('seat_ids')]
        tariff_id = parse_int(request.form.get('tariff_id'), 'ID тарифа')
        booking = bookings.create(sid, seat_ids, tariff_id)
        return redirect(url_for('booking', bid=booking.id))

    @app.get('/bookings/<int:bid>')
    def booking(bid):
        return render_template('booking.html', booking=bookings.get(bid))

    @app.post('/bookings/<int:bid>/cancel')
    def cancel(bid):
        bookings.cancel(bid)
        return redirect(url_for('booking', bid=bid))

    @app.get('/bookings')
    def lookup():
        return redirect(url_for('booking', bid=parse_int(request.args.get('id'), 'номер брони')))

    @app.get('/admin')
    def admin():
        sessions = catalog.list_screenings()
        return render_template(
            'admin.html',
            movies=catalog.list_movies(include_archived=True),
            halls=catalog.list_halls(),
            tariffs=seats.list_tariffs(include_archived=True),
            sessions=sessions,
            occupancy={s.id: seats.occupancy(s.id) for s in sessions},
        )

    @app.post('/admin/<kind>')
    def admin_add(kind):
        f = request.form
        if kind == 'movie':
            catalog.add_movie(
                f.get('title'),
                f.get('genre'),
                f.get('description'),
                parse_int(f.get('duration'), 'длительность'),
                parse_int(f.get('age'), 'возрастной рейтинг'),
            )
        elif kind == 'hall':
            catalog.add_hall(
                f.get('name'),
                parse_int(f.get('rows'), 'количество рядов'),
                parse_int(f.get('seats'), 'количество мест в ряду'),
            )
        elif kind == 'tariff':
            seats.add_tariff(f.get('name'), f.get('multiplier'))
        elif kind == 'screening':
            catalog.add_screening(
                parse_int(f.get('movie_id'), 'ID фильма'),
                parse_int(f.get('hall_id'), 'ID зала'),
                f.get('start_time'),
                f.get('price'),
            )
        else:
            raise DomainError('Неизвестный справочник')
        return redirect(url_for('admin'))

    @app.post('/admin/movie/<int:movie_id>/edit')
    def admin_edit_movie(movie_id):
        f = request.form
        catalog.edit_movie(
            movie_id,
            f.get('title'),
            f.get('genre'),
            f.get('description'),
            parse_int(f.get('duration'), 'длительность'),
            parse_int(f.get('age'), 'возрастной рейтинг'),
        )
        return redirect(url_for('admin'))

    @app.post('/admin/movie/<int:movie_id>/archive')
    def admin_archive_movie(movie_id):
        archived = request.form.get('archived') == '1'
        catalog.archive_movie(movie_id, archived=archived)
        return redirect(url_for('admin'))

    @app.post('/admin/tariff/<int:tariff_id>/edit')
    def admin_edit_tariff(tariff_id):
        f = request.form
        seats.edit_tariff(tariff_id, f.get('name'), f.get('multiplier'))
        return redirect(url_for('admin'))

    @app.post('/admin/tariff/<int:tariff_id>/archive')
    def admin_archive_tariff(tariff_id):
        archived = request.form.get('archived') == '1'
        seats.archive_tariff(tariff_id, archived=archived)
        return redirect(url_for('admin'))

    return app


def main():
    parser = argparse.ArgumentParser(description='Кинотеатр')
    parser.add_argument('--demo', action='store_true', help='Демонстрационные сценарии без Flask')
    parser.add_argument('--seed', action='store_true', help='Заполнить пустую БД')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if args.demo:
        from demo import main as run_demo
        run_demo()
        return
    db = Storage()
    db.initialize()
    if args.seed:
        seed(db)
    create_app(db).run(host='127.0.0.1', port=args.port, debug=False)


if __name__ == '__main__':
    main()
