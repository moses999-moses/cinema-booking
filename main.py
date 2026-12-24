"""Точка входа: веб-приложение или автономная демонстрация."""
import argparse
import csv
import io
import json
import os
import uuid
from datetime import datetime, timezone
from functools import wraps

from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.auth import Auth
from modules.audit import AuditLog
from modules.analytics import Analytics
from modules.importer import MovieImporter
from modules.backup import BackupManager
from modules.models import DomainError, NotFound, Unauthorized, Forbidden
from demo import seed


def create_app(db=None, backup_dir=None):
    from flask import Flask, Response, render_template, request, redirect, url_for, flash, session as flask_session

    app = Flask(__name__)
    app.secret_key = os.getenv('SECRET_KEY', 'cinema-dev-secret-key-change-in-prod')
    db = db or Storage()
    db.initialize()
    catalog = Catalog(db)
    seats = Seats(db)
    bookings = Bookings(db)
    auth = Auth(db)
    audit = AuditLog(db)
    analytics = Analytics(db)
    importer = MovieImporter(db, catalog)
    backups = BackupManager(db, backup_dir=backup_dir)
    import_batches = {}

    def current_user():
        uid = flask_session.get('user_id')
        if not uid:
            return None
        try:
            return auth.get(uid)
        except NotFound:
            flask_session.pop('user_id', None)
            return None


    def add_notification(user_id, kind, title, message):
        with db.transaction(write=True) as tx:
            tx.execute(
                'INSERT INTO notifications (user_id, kind, title, message) VALUES (?, ?, ?, ?)',
                (user_id, kind, title, message),
            )

    def list_notifications(user_id, limit=25):
        with db.transaction(write=False) as tx:
            return tx.all(
                'SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?',
                (user_id, limit),
            )

    def unread_notifications_count(user_id):
        with db.transaction(write=False) as tx:
            row = tx.one(
                'SELECT COUNT(*) AS cnt FROM notifications WHERE user_id=? AND is_read=?',
                (user_id, False),
            )
            return int(row['cnt']) if row else 0

    @app.context_processor
    def inject_user():
        u = current_user()
        if not u:
            return {'current_user': None, 'notifications': [], 'unread_notifications': 0}
        return {
            'current_user': u,
            'notifications': list_notifications(u.id, limit=20),
            'unread_notifications': unread_notifications_count(u.id),
        }

    def login_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_user() is None:
                return redirect(url_for('login', next=request.path))
            return fn(*args, **kwargs)
        return wrapper

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect(url_for('login', next=request.path))
            if not user.is_admin():
                raise Forbidden('Доступ разрешён только администратору')
            return fn(*args, **kwargs)
        return wrapper

    @app.errorhandler(NotFound)
    def not_found(exc):
        return render_template('error.html', message=str(exc)), 404

    @app.errorhandler(Unauthorized)
    def unauthorized(exc):
        return render_template('error.html', message=str(exc)), 401

    @app.errorhandler(Forbidden)
    def forbidden(exc):
        return render_template('error.html', message=str(exc)), 403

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

    @app.get('/login')
    def login():
        return render_template('login.html', next_url=request.args.get('next', ''))

    @app.post('/login')
    def login_post():
        user = auth.authenticate(request.form.get('username', ''), request.form.get('password', ''))
        flask_session['user_id'] = user.id
        audit.log('login', 'users', user.id, f'Вход пользователя {user.username}', user_id=user.id)
        next_url = request.form.get('next', '')
        if next_url and next_url.startswith('/'):
            return redirect(next_url)
        if user.is_admin():
            return redirect(url_for('admin'))
        if user.is_cashier():
            return redirect(url_for('cashier_desk'))
        return redirect(url_for('index'))

    @app.get('/register')
    def register():
        return render_template('register.html')

    @app.post('/register')
    def register_post():
        user = auth.register(request.form.get('username', ''), request.form.get('password', ''), role='user')
        flask_session['user_id'] = user.id
        audit.log('register', 'users', user.id, f'Регистрация {user.username}', user_id=user.id)
        return redirect(url_for('index'))

    @app.post('/logout')
    def logout():
        user = current_user()
        if user:
            audit.log('logout', 'users', user.id, f'Выход {user.username}', user_id=user.id)
        flask_session.pop('user_id', None)
        return redirect(url_for('index'))


    @app.post('/notifications/read')
    @login_required
    def notifications_read():
        user = current_user()
        with db.transaction(write=True) as tx:
            tx.execute('UPDATE notifications SET is_read=? WHERE user_id=?', (True, user.id))
        return ('', 204)

    @app.post('/profile')
    @login_required
    def update_profile():
        user = current_user()
        username = request.form.get('username', '').strip()
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        updated = auth.update_profile(
            user.id,
            username=username,
            current_password=current_password,
            new_password=new_password,
        )
        audit.log(
            'update_profile',
            'users',
            updated.id,
            f'Обновлён профиль пользователя {updated.username}',
            user_id=user.id,
        )
        details = f'Имя пользователя: {updated.username}'
        if new_password:
            details += ' · Пароль изменён'
        add_notification(user.id, 'profile', 'Профиль обновлён', details)
        return redirect(request.referrer or url_for('index'))

    @app.get('/')
    def index():
        q = request.args.get('q', '')
        day = request.args.get('day') or None
        sort_movies = request.args.get('sort', 'id')
        sort_screenings = request.args.get('s_sort', 'start_time')
        movies = catalog.list_movies(q, sort=sort_movies)
        sessions = catalog.list_screenings(day=day, include_archived=False, sort=sort_screenings)
        halls = {h.id: h for h in catalog.list_halls()}
        occupancy = {s.id: seats.occupancy(s.id) for s in sessions}
        return render_template(
            'index.html',
            movies=movies,
            sessions=sessions,
            halls=halls,
            occupancy=occupancy,
            sort_movies=sort_movies,
            sort_screenings=sort_screenings,
        )

    @app.get('/screenings/<int:sid>')
    def screening(sid):
        session_obj = catalog.get_screening(sid)
        movie = catalog.get_movie(session_obj.movie_id)
        is_started = session_obj.start_time.astimezone(timezone.utc) <= datetime.now(timezone.utc)
        can_book = (not movie.archived) and (not is_started)
        block_reason = None
        if movie.archived:
            block_reason = 'Этот фильм находится в архиве. Бронирование недоступно.'
        elif is_started:
            block_reason = 'Сеанс уже начался. Бронирование недоступно.'

        grid = seats.get_grid(sid)
        count_raw = request.args.get('count', '').strip()
        groups = seats.find_adjacent(sid, parse_int(count_raw, 'количество мест')) if count_raw else None
        chosen = {x.id for x in groups[0]} if groups else set()
        return render_template(
            'screening.html',
            session=session_obj,
            movie=movie,
            grid=grid,
            groups=groups,
            chosen=chosen,
            tariffs=seats.list_tariffs(),
            occupancy=seats.occupancy(sid),
            can_book=can_book,
            block_reason=block_reason,
        )

    @app.post('/screenings/<int:sid>/book')
    @login_required
    def book(sid):
        user = current_user()
        if user.is_viewer():
            raise Forbidden('Роль наблюдателя не позволяет создавать бронирования')
        seat_ids = [parse_int(x, 'ID места') for x in request.form.getlist('seat_ids')]
        tariff_id = parse_int(request.form.get('tariff_id'), 'ID тарифа')
        created = bookings.create(sid, seat_ids, tariff_id, user_id=user.id)
        audit.log(
            'create_booking', 'bookings', created.id,
            f'Сеанс #{sid}, мест: {len(seat_ids)}, сумма: {created.total_price}',
            user_id=user.id,
        )
        try:
            s_obj = catalog.get_screening(sid)
            m_obj = catalog.get_movie(s_obj.movie_id)
            seat_rows = bookings.get_seats(created.id)
            def _seat_part(x, keys):
                if isinstance(x, dict):
                    for k in keys:
                        if k in x and x[k] is not None:
                            return x[k]
                    return '?'
                for k in keys:
                    v = getattr(x, k, None)
                    if v is not None:
                        return v
                return '?'

            seat_labels = ', '.join(
                f"ряд {_seat_part(x, ('row_num', 'row_number'))} место {_seat_part(x, ('seat_num', 'seat_number'))}"
                for x in seat_rows
            )
            dt_str = s_obj.start_time.strftime('%d.%m %H:%M') if hasattr(s_obj.start_time, 'strftime') else str(s_obj.start_time)
            msg = f"{m_obj.title} · {dt_str} · {seat_labels} · Стоимость: {created.total_price} ₽"
        except Exception:
            msg = f"Сеанс #{sid} · мест: {len(seat_ids)} · Стоимость: {created.total_price} ₽"
        add_notification(
            user.id,
            'receipt',
            f'Бронь #{created.id} · {created.total_price} ₽',
            msg,
        )
        return redirect(url_for('booking', bid=created.id))

    @app.get('/my-bookings')
    @login_required
    def my_bookings():
        user = current_user()
        items = bookings.list_by_user(user.id)
        seats_map = {b.id: bookings.get_seats(b.id) for b in items}
        screenings_map = {}
        movies_map = {}
        for b in items:
            if b.screening_id not in screenings_map:
                s = catalog.get_screening(b.screening_id)
                screenings_map[b.screening_id] = s
                movies_map[b.screening_id] = catalog.get_movie(s.movie_id)
        return render_template(
            'my_bookings.html',
            bookings=items,
            seats_map=seats_map,
            screenings_map=screenings_map,
            movies_map=movies_map,
        )

    @app.get('/bookings/<int:bid>')
    @login_required
    def booking(bid):
        user = current_user()
        item = bookings.get(bid)
        if not user.can_manage_bookings() and not user.is_viewer() and item.user_id != user.id:
            raise Forbidden('Вы можете просматривать только свои бронирования')
        s = catalog.get_screening(item.screening_id)
        m = catalog.get_movie(s.movie_id)
        return render_template(
            'booking.html',
            booking=item,
            seat_history=bookings.get_seats(bid),
            screening=s,
            movie=m,
        )

    @app.post('/bookings/<int:bid>/cancel')
    @login_required
    def cancel(bid):
        user = current_user()
        item = bookings.get(bid)
        if not user.can_manage_bookings() and item.user_id != user.id:
            raise Forbidden('Нельзя отменять чужое бронирование')
        bookings.cancel(bid)
        audit.log('cancel_booking', 'bookings', bid, 'Отмена бронирования', user_id=user.id)
        add_notification(
            item.user_id,
            'cancel',
            f'Бронь #{bid} отменена',
            f'Ваша бронь #{bid} была отменена.',
        )
        return redirect(url_for('booking', bid=bid))

    @app.get('/bookings')
    @login_required
    def lookup():
        return redirect(url_for('booking', bid=parse_int(request.args.get('id'), 'номер брони')))

    def render_admin(date_from=None, date_to=None, bulk_result=None):
        sessions = catalog.list_screenings()
        report = analytics.summary(date_from=date_from, date_to=date_to)
        logs = audit.list_recent(limit=50)
        all_bookings = bookings.list()
        return render_template(
            'admin.html',
            movies=catalog.list_movies(include_archived=True),
            halls=catalog.list_halls(),
            tariffs=seats.list_tariffs(include_archived=True),
            sessions=sessions,
            all_bookings=all_bookings,
            occupancy={s.id: seats.occupancy(s.id) for s in sessions},
            report=report,
            logs=logs,
            bulk_result=bulk_result,
            users=auth.list_users(),
        )


    @app.get('/cashier')
    @login_required
    def cashier_desk():
        user = current_user()
        if not user.can_manage_bookings():
            raise Forbidden('Рабочее место кассира доступно только кассиру и администратору')
        bid_query = request.args.get('bid', '').strip()
        status_filter = request.args.get('status', 'all').strip()
        all_items = bookings.list()
        users_map = {u.id: u for u in auth.list_users()}
        screenings_map = {}
        movies_map = {}
        seats_map = {}
        rows = []
        for b in all_items:
            if bid_query and str(b.id) != bid_query:
                continue
            if status_filter == 'active' and not b.is_active():
                continue
            if status_filter == 'cancelled' and b.is_active():
                continue
            if b.screening_id not in screenings_map:
                s = catalog.get_screening(b.screening_id)
                screenings_map[b.screening_id] = s
                movies_map[b.screening_id] = catalog.get_movie(s.movie_id)
            seats_map[b.id] = bookings.get_seats(b.id)
            rows.append(b)
        active_count = sum(1 for b in all_items if b.is_active())
        cancelled_count = sum(1 for b in all_items if not b.is_active())
        total_revenue = sum((b.total_price for b in all_items if b.is_active()), 0)
        sessions = catalog.list_screenings(include_archived=False, sort='start_time')
        halls = {h.id: h for h in catalog.list_halls()}
        return render_template(
            'cashier.html',
            bookings=rows,
            users_map=users_map,
            screenings_map=screenings_map,
            movies_map=movies_map,
            seats_map=seats_map,
            bid_query=bid_query,
            status_filter=status_filter,
            active_count=active_count,
            cancelled_count=cancelled_count,
            total_revenue=total_revenue,
            sessions=sessions,
            halls=halls,
        )

    @app.get('/admin')
    @login_required
    def admin():
        if not current_user().can_view_analytics():
            raise Forbidden('Доступ разрешён только администратору или наблюдателю')
        date_from = request.args.get('date_from', '').strip() or None
        date_to = request.args.get('date_to', '').strip() or None
        return render_admin(date_from=date_from, date_to=date_to)

    # --- Импорт данных ---
    @app.get('/admin/import')
    @admin_required
    def import_page():
        return render_template('import.html', preview=None, result=None)

    @app.post('/admin/import')
    @admin_required
    def import_preview():
        uploaded = request.files.get('file')
        if not uploaded or not uploaded.filename:
            raise DomainError('Выберите файл CSV или JSON для загрузки')
        preview = importer.preview_file(uploaded.filename, uploaded.read())
        token = uuid.uuid4().hex
        import_batches[token] = {
            'user_id': current_user().id,
            'filename': uploaded.filename,
            'valid_rows': preview['valid'],
        }
        flask_session['import_token'] = token
        return render_template('import.html', preview=preview, result=None, import_token=token)

    @app.post('/admin/import/confirm')
    @admin_required
    def import_confirm():
        user = current_user()
        token = request.form.get('import_token') or flask_session.get('import_token')
        batch = import_batches.pop(token, None) if token else None
        flask_session.pop('import_token', None)
        if not batch or batch.get('user_id') != user.id:
            raise DomainError('Сессия предварительной проверки импорта не найдена или истекла. Загрузите файл заново.')
        filename = batch['filename']
        result = importer.commit_valid(batch['valid_rows'])
        ok_titles = ', '.join(x['title'] for x in result['imported'][:5]) or 'нет'
        audit.log(
            'import_movies', 'movies', None,
            f"Файл: {filename}, импортировано: {len(result['imported'])} ({ok_titles}), отклонено: {len(result['failed'])}",
            user_id=user.id,
        )
        return render_template('import.html', preview=None, result=result, filename=filename)

    # --- Массовые операции ---
    @app.post('/admin/movies/bulk-archive')
    @admin_required
    def bulk_archive_movies():
        user = current_user()
        ids = request.form.getlist('movie_ids')
        archived = request.form.get('action') != 'restore'
        res = catalog.bulk_archive_movies(ids, archived=archived)
        label = 'Массовое архивирование фильмов' if archived else 'Массовое восстановление фильмов'
        ok_ids = ', '.join(str(x.get('id', x)) for x in res['succeeded']) or '—'
        err_ids = ', '.join(f"{x.get('id')}: {x.get('reason')}" for x in res['failed']) or '—'
        audit.log(
            'bulk_archive_movies' if archived else 'bulk_restore_movies', 'movies', None,
            f"Успешно ({len(res['succeeded'])}): [{ok_ids}]; ошибки ({len(res['failed'])}): [{err_ids}]",
            user_id=user.id,
        )
        return render_admin(bulk_result={'title': label, 'succeeded': res['succeeded'], 'failed': res['failed']})

    @app.post('/admin/bookings/bulk-cancel')
    @admin_required
    def bulk_cancel_bookings():
        user = current_user()
        ids = request.form.getlist('booking_ids')
        res = bookings.bulk_cancel(ids)
        ok_ids = ', '.join(f"#{x.get('id')}" for x in res['succeeded']) or '—'
        err_ids = ', '.join(f"#{x.get('id')}: {x.get('reason')}" for x in res['failed']) or '—'
        audit.log(
            'bulk_cancel_bookings', 'bookings', None,
            f"Успешно ({len(res['succeeded'])}): [{ok_ids}]; ошибки ({len(res['failed'])}): [{err_ids}]",
            user_id=user.id,
        )
        return render_admin(bulk_result={'title': 'Массовая отмена бронирований', 'succeeded': res['succeeded'], 'failed': res['failed']})

    # --- Резервное копирование ---
    @app.get('/admin/backups')
    @admin_required
    def backups_page():
        return render_template('backups.html', backups=backups.list_backups(), message=None)

    @app.post('/admin/backups/create')
    @admin_required
    def backups_create():
        user = current_user()
        info = backups.create_backup(prefix='manual')
        audit.log('create_backup', 'system', None, f"Создана копия {info['filename']}", user_id=user.id)
        return render_template('backups.html', backups=backups.list_backups(), message=f"Резервная копия создана: {info['filename']}")

    @app.post('/admin/backups/restore')
    @admin_required
    def backups_restore():
        user = current_user()
        filename = request.form.get('filename', '')
        res = backups.restore_backup(filename, create_safety_backup=True)
        audit.log(
            'restore_backup', 'system', None,
            f"Восстановлено из {res['restored_from']}, страховочная копия: {res['safety_backup']}",
            user_id=user.id,
        )
        return render_template(
            'backups.html',
            backups=backups.list_backups(),
            message=f"Данные восстановлены из {res['restored_from']}. Перед восстановлением сохранена копия {res['safety_backup']}.",
        )

    @app.get('/admin/export/bookings.csv')
    @admin_required
    def export_bookings_csv():
        date_from = request.args.get('date_from', '').strip() or None
        date_to = request.args.get('date_to', '').strip() or None
        report = analytics.summary(date_from=date_from, date_to=date_to)
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=';')
        writer.writerow(['ID', 'Сеанс', 'Фильм', 'Тариф', 'Мест', 'Сумма', 'Статус', 'Дата'])
        for r in report['bookings']:
            writer.writerow([
                r['id'], r['screening_id'], r['movie_title'], r['tariff_name'],
                r['seats_count'], str(r['price_dec']), r['status'], r['created_at'],
            ])
        return Response(
            '\ufeff' + buf.getvalue(),
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename=bookings.csv'},
        )

    @app.get('/admin/export/analytics.csv')
    @admin_required
    def export_analytics_csv():
        date_from = request.args.get('date_from', '').strip() or None
        date_to = request.args.get('date_to', '').strip() or None
        report = analytics.summary(date_from=date_from, date_to=date_to)
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=';')
        writer.writerow(['Показатель', 'Значение'])
        writer.writerow(['Период с', report['date_from'] or 'все'])
        writer.writerow(['Период по', report['date_to'] or 'все'])
        writer.writerow(['Всего броней', report['total_bookings']])
        writer.writerow(['Активных броней', report['active_bookings']])
        writer.writerow(['Отменённых броней', report['cancelled_bookings']])
        writer.writerow(['Продано мест', report['total_seats']])
        writer.writerow(['Выручка (руб.)', str(report['total_revenue'])])
        writer.writerow(['Средний чек (руб.)', str(report['avg_order'])])
        writer.writerow([])
        writer.writerow(['Фильм', 'Выручка (руб.)'])
        for item in report['by_movie']:
            writer.writerow([item['label'], str(item['value'])])
        return Response(
            '\ufeff' + buf.getvalue(),
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename=analytics.csv'},
        )

    @app.post('/admin/<kind>')
    @admin_required
    def admin_add(kind):
        user = current_user()
        f = request.form
        if kind == 'movie':
            mid = catalog.add_movie(
                f.get('title'), f.get('genre'), f.get('description'),
                parse_int(f.get('duration'), 'длительность'),
                parse_int(f.get('age'), 'возрастной рейтинг'),
            )
            audit.log('add_movie', 'movies', mid, f.get('title', ''), user_id=user.id)
        elif kind == 'hall':
            hid = catalog.add_hall(
                f.get('name'),
                parse_int(f.get('rows'), 'количество рядов'),
                parse_int(f.get('seats'), 'количество мест в ряду'),
            )
            audit.log('add_hall', 'halls', hid, f.get('name', ''), user_id=user.id)
        elif kind == 'tariff':
            tid = seats.add_tariff(f.get('name'), f.get('multiplier'))
            audit.log('add_tariff', 'tariffs', tid, f.get('name', ''), user_id=user.id)
        elif kind == 'screening':
            sid = catalog.add_screening(
                parse_int(f.get('movie_id'), 'ID фильма'),
                parse_int(f.get('hall_id'), 'ID зала'),
                f.get('start_time'), f.get('price'),
            )
            audit.log('add_screening', 'screenings', sid, f"Фильм #{f.get('movie_id')}, зал #{f.get('hall_id')}", user_id=user.id)
        else:
            raise DomainError('Неизвестный справочник')
        return redirect(url_for('admin'))

    @app.post('/admin/movie/<int:movie_id>/edit')
    @admin_required
    def admin_edit_movie(movie_id):
        user = current_user()
        f = request.form
        catalog.edit_movie(
            movie_id, f.get('title'), f.get('genre'), f.get('description'),
            parse_int(f.get('duration'), 'длительность'),
            parse_int(f.get('age'), 'возрастной рейтинг'),
        )
        audit.log('edit_movie', 'movies', movie_id, f.get('title', ''), user_id=user.id)
        return redirect(url_for('admin'))

    @app.post('/admin/movie/<int:movie_id>/archive')
    @admin_required
    def admin_archive_movie(movie_id):
        user = current_user()
        archived = request.form.get('archived') == '1'
        catalog.archive_movie(movie_id, archived=archived)
        audit.log('archive_movie' if archived else 'restore_movie', 'movies', movie_id, '', user_id=user.id)
        return redirect(url_for('admin'))

    @app.post('/admin/tariff/<int:tariff_id>/edit')
    @admin_required
    def admin_edit_tariff(tariff_id):
        user = current_user()
        f = request.form
        seats.edit_tariff(tariff_id, f.get('name'), f.get('multiplier'))
        audit.log('edit_tariff', 'tariffs', tariff_id, f.get('name', ''), user_id=user.id)
        return redirect(url_for('admin'))

    @app.post('/admin/tariff/<int:tariff_id>/archive')
    @admin_required
    def admin_archive_tariff(tariff_id):
        user = current_user()
        archived = request.form.get('archived') == '1'
        seats.archive_tariff(tariff_id, archived=archived)
        audit.log('archive_tariff' if archived else 'restore_tariff', 'tariffs', tariff_id, '', user_id=user.id)
        return redirect(url_for('admin'))


    @app.post('/admin/users/<int:user_id>/role')
    @admin_required
    def admin_set_user_role(user_id):
        actor = current_user()
        new_role = request.form.get('role', '').strip()
        updated = auth.set_role(user_id, new_role, actor_id=actor.id)
        audit.log(
            'set_role',
            'users',
            updated.id,
            f'Пользователю {updated.username} назначена роль {updated.role}',
            user_id=actor.id,
        )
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
