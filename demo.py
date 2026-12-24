"""Два законченных сценария на изолированной временной БД."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from modules.storage import Storage
from modules.movies import Catalog
from modules.seats import Seats
from modules.bookings import Bookings
from modules.auth import Auth
from modules.audit import AuditLog
from modules.models import Conflict


def seed(db):
    c = Catalog(db)
    s = Seats(db)
    auth = Auth(db)
    audit = AuditLog(db)

    if not auth.list_users():
        admin = auth.register('admin', 'admin123', role='admin')
        auth.register('user', 'user123', role='user')
        auth.register('cashier', 'cashier123', role='cashier')
        auth.register('viewer', 'viewer123', role='viewer')
        audit.log('seed_users', 'users', details='Созданы тестовые учётные записи admin, user, cashier и viewer', user_id=admin.id)

    if c.list_movies():
        return
    movie = c.add_movie('Звёздный маршрут', 'Фантастика', 'Экипаж отправляется к далёкой планете.', 110, 12)
    other = c.add_movie('Письма из лета', 'Драма', 'История о дружбе и новых начинаниях.', 95, 6)
    m3 = c.add_movie('Тень маяка', 'Триллер', 'Расследование на отдалённом острове во время шторма.', 124, 16)
    m4 = c.add_movie('Город фонарей', 'Комедия', 'Ночное приключение двух архитекторов в старом квартале.', 102, 12)
    m5 = c.add_movie('Хроники ветра', 'Приключения', 'Экспедиция через горные перевалы к древней обсерватории.', 118, 6)
    m6 = c.add_movie('Тихий сигнал', 'Детектив', 'Радиоинженер расшифровывает странный сигнал со спутника.', 108, 16)
    m7 = c.add_movie('Северный экспресс', 'Приключения', 'Поездка через заснеженные перевалы с неожиданной развязкой.', 114, 12)
    m8 = c.add_movie('Красная комета', 'Фантастика', 'Учёные успевают перехватить редкий объект на границе системы.', 128, 16)
    m9 = c.add_movie('Дом у реки', 'Драма', 'Три поколения семьи встречаются в старой усадьбе.', 104, 12)
    m10 = c.add_movie('Вечерний джаз', 'Комедия', 'Молодой музыкант пытается спасти закрывающийся клуб.', 98, 6)
    m11 = c.add_movie('Код тишины', 'Триллер', 'Киберспециалист распутывает сбой в системе безопасности.', 121, 18)
    m12 = c.add_movie('Берег туманов', 'Детектив', 'В портовом городе пропадает старинный морской журнал.', 112, 16)
    hall = c.add_hall('Большой зал', 4, 8)
    hall2 = c.add_hall('Малый зал', 3, 6)
    base_dt = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    sid = c.add_screening(movie, hall, base_dt, 400)
    c.add_screening(other, hall, base_dt + timedelta(hours=3), 350)
    c.add_screening(m3, hall, base_dt + timedelta(days=1, hours=1), 450)
    c.add_screening(m4, hall, base_dt + timedelta(days=2, hours=1), 320)
    c.add_screening(m5, hall, base_dt + timedelta(days=3, hours=1), 380)
    c.add_screening(m6, hall, base_dt + timedelta(days=4, hours=1), 420)
    c.add_screening(m7, hall2, base_dt + timedelta(days=1, hours=4), 360)
    c.add_screening(m8, hall2, base_dt + timedelta(days=2, hours=4), 460)
    c.add_screening(m9, hall2, base_dt + timedelta(days=3, hours=4), 340)
    c.add_screening(m10, hall2, base_dt + timedelta(days=4, hours=4), 310)
    c.add_screening(m11, hall2, base_dt + timedelta(days=5, hours=2), 480)
    c.add_screening(m12, hall2, datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc), 390)
    s.add_tariff('Стандарт', 1)
    s.add_tariff('Льготный', '0.75')
    s.add_tariff('VIP', '1.5')
    s.set_unavailable(s.get_grid(sid)[3].id)


def main():
    with TemporaryDirectory() as temp:
        db = Storage(str(Path(temp) / 'demo.sqlite3'))
        db.initialize()
        seed(db)
        c, s, b = Catalog(db), Seats(db), Bookings(db)
        auth = Auth(db)
        user = auth.authenticate('user', 'user123')
        movie = c.list_movies('фантастика')[0]
        session = c.list_screenings(movie.id)[0]
        tariff = s.list_tariffs()[1]
        group = s.find_adjacent(session.id, 3)[0]
        ids = [x.id for x in group]
        print('Сценарий 1: поиск фильма → сеанс → 3 соседних места → тариф → бронь')
        print('Фильм:', movie.title, 'Места:', [(x.row_num, x.seat_num) for x in group])
        print('Предварительная цена:', s.calculate_price(session.id, tariff.id, 3))
        booking = b.create(session.id, ids, tariff.id, user_id=user.id)
        print('Бронь:', booking.id, 'Стоимость:', booking.total_price, 'Заполняемость:', s.occupancy(session.id))
        print('История мест:', [(x['row_num'], x['seat_num']) for x in b.get_seats(booking.id)])
        print('\nСценарий 2: конфликт → проверка состояния → отмена → повторная бронь')
        try:
            b.create(session.id, ids, tariff.id, user_id=user.id)
        except Conflict as exc:
            print('Ожидаемый отказ:', exc)
        assert len(b.list()) == 1
        b.cancel(booking.id)
        print('После отмены:', s.occupancy(session.id))
        print('История мест после отмены сохранена:', [(x['row_num'], x['seat_num']) for x in b.get_seats(booking.id)])
        assert all(x.is_free() for x in s.get_grid(session.id) if x.id in ids)
        new = b.create(session.id, ids, tariff.id, user_id=user.id)
        print('Повторная бронь:', new.id, 'Заполняемость:', s.occupancy(session.id))


if __name__ == '__main__':
    main()
