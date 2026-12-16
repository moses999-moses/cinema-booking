from datetime import timezone
from .models import Movie, Hall, Screening, NotFound, Conflict, positive


def require(tx, table, model, item_id, lock=False):
    positive(item_id, 'ID')
    row = tx.one(f'SELECT * FROM {table} WHERE id=?' + (tx.lock if lock else ''), (item_id,))
    if row is None:
        raise NotFound(f'Объект {table} #{item_id} не найден')
    return model(**row)


class Catalog:
    def __init__(self, db):
        self.db = db

    def add_movie(self, title, genre, description, duration_min, age_rating):
        m = Movie(1, title, genre, description, duration_min, age_rating)
        with self.db.transaction(write=True) as tx:
            return tx.insert('INSERT INTO movies(title,genre,description,duration_min,age_rating) VALUES(?,?,?,?,?)', (m.title,m.genre,m.description,m.duration_min,m.age_rating))

    def edit_movie(self, movie_id, title, genre, description, duration_min, age_rating):
        m = Movie(movie_id,title,genre,description,duration_min,age_rating)
        with self.db.transaction(write=True) as tx:
            require(tx,'movies',Movie,movie_id,True)
            tx.execute('UPDATE movies SET title=?,genre=?,description=?,duration_min=?,age_rating=? WHERE id=?',(m.title,m.genre,m.description,m.duration_min,m.age_rating,m.id))
        return m

    def get_movie(self, movie_id):
        with self.db.transaction() as tx:
            return require(tx,'movies',Movie,movie_id)

    def list_movies(self, query=''):
        if not isinstance(query,str):
            from .models import DomainError
            raise DomainError('Поисковый запрос должен быть строкой')
        with self.db.transaction() as tx:
            movies = [Movie(**r) for r in tx.all('SELECT * FROM movies ORDER BY id')]
        return [m for m in movies if query.casefold() in (m.title+' '+m.genre).casefold()]

    def add_hall(self,name,rows_count,seats_per_row):
        h = Hall(1,name,rows_count,seats_per_row)
        with self.db.transaction(write=True) as tx:
            return tx.insert('INSERT INTO halls(name,rows_count,seats_per_row) VALUES(?,?,?)',(h.name,h.rows_count,h.seats_per_row))

    def list_halls(self):
        with self.db.transaction() as tx:
            return [Hall(**r) for r in tx.all('SELECT * FROM halls ORDER BY id')]

    def add_screening(self,movie_id,hall_id,start_time,base_price):
        s = Screening(1,movie_id,hall_id,start_time,base_price)
        with self.db.transaction(write=True) as tx:
            require(tx,'movies',Movie,movie_id)
            hall = require(tx,'halls',Hall,hall_id,True)
            sid = tx.insert('INSERT INTO screenings(movie_id,hall_id,start_time,base_price) VALUES(?,?,?,?)',(movie_id,hall_id,s.start_time.astimezone(timezone.utc).isoformat(),s.base_price))
            for row in range(1,hall.rows_count+1):
                for seat in range(1,hall.seats_per_row+1):
                    tx.execute('INSERT INTO screening_seats(screening_id,row_num,seat_num) VALUES(?,?,?)',(sid,row,seat))
            return sid

    def get_screening(self,screening_id):
        with self.db.transaction() as tx:
            return require(tx,'screenings',Screening,screening_id)

    def list_screenings(self,movie_id=None,day=None):
        if movie_id is not None:
            positive(movie_id,'ID фильма')
        from datetime import date
        from .models import DomainError
        if day is not None:
            try:
                day = date.fromisoformat(day)
            except (TypeError,ValueError):
                raise DomainError('Дата должна иметь формат ГГГГ-ММ-ДД') from None
        with self.db.transaction() as tx:
            if movie_id is not None:
                require(tx,'movies',Movie,movie_id)
            all_s = [Screening(**r) for r in tx.all('SELECT * FROM screenings ORDER BY start_time,id')]
        return [s for s in all_s if (movie_id is None or s.movie_id==movie_id) and (day is None or s.start_time.astimezone(timezone.utc).date()==day)]
