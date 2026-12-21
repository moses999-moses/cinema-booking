from datetime import date, datetime, timedelta, timezone
from .models import Movie, Hall, Screening, DomainError, Conflict, positive


class Catalog:
    def __init__(self, db):
        self.db = db

    def add_movie(self, title, genre, description, duration_min, age_rating):
        movie = Movie(1, title, genre, description, duration_min, age_rating)
        with self.db.transaction(write=True) as tx:
            return tx.insert(
                'INSERT INTO movies(title, genre, description, duration_min, age_rating) VALUES(?,?,?,?,?)',
                (movie.title, movie.genre, movie.description, movie.duration_min, movie.age_rating),
            )

    def edit_movie(self, movie_id, title, genre, description, duration_min, age_rating):
        with self.db.transaction(write=True) as tx:
            existing = tx.require('movies', Movie, movie_id, lock=True)
            updated = Movie(movie_id, title, genre, description, duration_min, age_rating, existing.archived)
            tx.execute(
                'UPDATE movies SET title=?, genre=?, description=?, duration_min=?, age_rating=? WHERE id=?',
                (updated.title, updated.genre, updated.description, updated.duration_min, updated.age_rating, updated.id),
            )
        return updated

    def archive_movie(self, movie_id, archived=True):
        if type(archived) is not bool:
            raise DomainError('Ожидается логическое значение')
        with self.db.transaction(write=True) as tx:
            tx.require('movies', Movie, movie_id, lock=True)
            if archived:
                active = tx.one(
                    """
                    SELECT COUNT(*) AS n
                    FROM bookings b
                    JOIN screenings s ON s.id = b.screening_id
                    WHERE s.movie_id = ? AND b.status = 'active'
                    """,
                    (movie_id,),
                )['n']
                if active > 0:
                    raise Conflict('Нельзя архивировать фильм с активными бронированиями')
            tx.execute('UPDATE movies SET archived=? WHERE id=?', (archived, movie_id))
            return tx.require('movies', Movie, movie_id)

    def delete_movie(self, movie_id):
        with self.db.transaction(write=True) as tx:
            tx.require('movies', Movie, movie_id, lock=True)
            linked = tx.one('SELECT COUNT(*) AS n FROM screenings WHERE movie_id=?', (movie_id,))['n']
            if linked > 0:
                raise Conflict('Нельзя удалить фильм, для которого созданы сеансы; используйте архивирование')
            tx.execute('DELETE FROM movies WHERE id=?', (movie_id,))

    def get_movie(self, movie_id):
        with self.db.transaction() as tx:
            return tx.require('movies', Movie, movie_id)

    def list_movies(self, query='', include_archived=False, sort='id'):
        if not isinstance(query, str):
            raise DomainError('Поисковый запрос должен быть строкой')
        with self.db.transaction() as tx:
            movies = [Movie(**row) for row in tx.all('SELECT * FROM movies ORDER BY id')]
        term = query.casefold()
        result = [
            m for m in movies
            if (include_archived or not m.archived) and term in (m.title + ' ' + m.genre).casefold()
        ]
        if sort == 'title':
            result.sort(key=lambda m: m.title.casefold())
        elif sort == 'duration_asc':
            result.sort(key=lambda m: m.duration_min)
        elif sort == 'duration_desc':
            result.sort(key=lambda m: m.duration_min, reverse=True)
        elif sort == 'age_asc':
            result.sort(key=lambda m: m.age_rating)
        elif sort == 'age_desc':
            result.sort(key=lambda m: m.age_rating, reverse=True)
        return result

    def add_hall(self, name, rows_count, seats_per_row):
        hall = Hall(1, name, rows_count, seats_per_row)
        with self.db.transaction(write=True) as tx:
            return tx.insert(
                'INSERT INTO halls(name, rows_count, seats_per_row) VALUES(?,?,?)',
                (hall.name, hall.rows_count, hall.seats_per_row),
            )

    def list_halls(self):
        with self.db.transaction() as tx:
            return [Hall(**row) for row in tx.all('SELECT * FROM halls ORDER BY id')]

    def add_screening(self, movie_id, hall_id, start_time, base_price):
        screening = Screening(1, movie_id, hall_id, start_time, base_price)
        with self.db.transaction(write=True) as tx:
            movie = tx.require('movies', Movie, movie_id)
            if movie.archived:
                raise Conflict('Нельзя создать сеанс для архивного фильма')
            hall = tx.require('halls', Hall, hall_id, lock=True)

            new_start = screening.start_time.astimezone(timezone.utc)
            new_end = new_start + timedelta(minutes=movie.duration_min)
            existing_rows = tx.all(
                """
                SELECT s.id, s.start_time, m.duration_min
                FROM screenings s
                JOIN movies m ON m.id = s.movie_id
                WHERE s.hall_id = ?
                """,
                (hall_id,),
            )
            for row in existing_rows:
                raw_start = row['start_time']
                ex_start = (
                    datetime.fromisoformat(raw_start).astimezone(timezone.utc)
                    if isinstance(raw_start, str)
                    else raw_start.astimezone(timezone.utc)
                )
                ex_end = ex_start + timedelta(minutes=row['duration_min'])
                if new_start < ex_end and ex_start < new_end:
                    raise Conflict(f"Сеанс пересекается по времени с сеансом #{row['id']} в этом зале")

            sid = tx.insert(
                'INSERT INTO screenings(movie_id, hall_id, start_time, base_price) VALUES(?,?,?,?)',
                (movie_id, hall_id, new_start.isoformat(), screening.base_price),
            )
            for row in range(1, hall.rows_count + 1):
                for seat in range(1, hall.seats_per_row + 1):
                    tx.execute(
                        'INSERT INTO screening_seats(screening_id, row_num, seat_num) VALUES(?,?,?)',
                        (sid, row, seat),
                    )
            return sid

    def get_screening(self, screening_id):
        with self.db.transaction() as tx:
            return tx.require('screenings', Screening, screening_id)

    def list_screenings(self, movie_id=None, day=None, include_archived=True, sort='start_time'):
        if movie_id is not None:
            positive(movie_id, 'ID фильма')
        target_day = None
        if day is not None:
            try:
                target_day = date.fromisoformat(day)
            except (TypeError, ValueError):
                raise DomainError('Дата должна иметь формат ГГГГ-ММ-ДД') from None
        with self.db.transaction() as tx:
            if movie_id is not None:
                tx.require('movies', Movie, movie_id)
            rows = tx.all(
                """
                SELECT s.*, m.archived AS movie_archived
                FROM screenings s
                JOIN movies m ON m.id = s.movie_id
                ORDER BY s.start_time, s.id
                """
            )
        result = []
        for row in rows:
            is_archived = bool(row.pop('movie_archived'))
            if not include_archived and is_archived:
                continue
            s = Screening(**row)
            if (movie_id is None or s.movie_id == movie_id) and (
                target_day is None or s.start_time.astimezone(timezone.utc).date() == target_day
            ):
                result.append(s)

        if sort == 'price_asc':
            result.sort(key=lambda s: (s.base_price, s.start_time))
        elif sort == 'price_desc':
            result.sort(key=lambda s: (-s.base_price, s.start_time))
        elif sort == 'start_time_desc':
            result.sort(key=lambda s: s.start_time, reverse=True)
        return result

    def bulk_archive_movies(self, movie_ids, archived=True):
        if type(archived) is not bool:
            raise DomainError('Ожидается логическое значение')
        if not isinstance(movie_ids, (list, tuple)) or not movie_ids:
            raise DomainError('Выберите хотя бы один фильм')
        succeeded = []
        failed = []
        seen = set()
        for raw_id in movie_ids:
            try:
                mid = int(raw_id)
                if mid in seen:
                    continue
                seen.add(mid)
                m = self.archive_movie(mid, archived=archived)
                succeeded.append({'id': m.id, 'title': m.title})
            except (ValueError, TypeError, DomainError) as exc:
                failed.append({'id': raw_id, 'reason': str(exc)})
        return {'succeeded': succeeded, 'failed': failed}
