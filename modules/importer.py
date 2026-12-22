import csv
import io
import json
from .models import DomainError

REQUIRED_FIELDS = ('title', 'genre', 'description', 'duration_min', 'age_rating')
VALID_AGES = (0, 6, 12, 16, 18)
ALLOWED_EXTENSIONS = ('.csv', '.json')


def parse_uploaded_file(filename, raw_bytes):
    if not filename or not isinstance(filename, str):
        raise DomainError('Не указано имя файла')
    lower = filename.lower()
    if not any(lower.endswith(ext) for ext in ALLOWED_EXTENSIONS):
        raise DomainError('Неподдерживаемый формат файла. Разрешены только CSV и JSON.')
    try:
        text = raw_bytes.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise DomainError('Файл должен быть в кодировке UTF-8') from None

    if not text.strip():
        raise DomainError('Загруженный файл пуст')

    if lower.endswith('.csv'):
        first_line = text.splitlines()[0]
        delimiter = ';' if first_line.count(';') >= first_line.count(',') else ','
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        if not reader.fieldnames:
            raise DomainError('В CSV-файле отсутствует строка заголовков')
        headers = [h.strip() for h in reader.fieldnames if h]
        missing = [field for field in REQUIRED_FIELDS if field not in headers]
        if missing:
            raise DomainError(f"Отсутствуют обязательные колонки: {', '.join(missing)}")
        rows = []
        for idx, row in enumerate(reader, start=2):
            cleaned = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
            rows.append((idx, cleaned))
        return rows

    # JSON
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DomainError(f'Некорректный JSON: {exc.msg}') from None
    if not isinstance(data, list):
        raise DomainError('JSON-файл должен содержать массив объектов фильмов')
    rows = []
    for idx, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            rows.append((idx, {'__invalid_type__': True}))
        else:
            rows.append((idx, item))
    return rows


class MovieImporter:
    def __init__(self, db, catalog):
        self.db = db
        self.catalog = catalog

    def validate_rows(self, parsed_rows):
        existing_titles = {
            m.title.strip().casefold()
            for m in self.catalog.list_movies(include_archived=True)
        }
        seen_in_file = set()
        valid = []
        errors = []

        for row_num, raw in parsed_rows:
            if raw.get('__invalid_type__'):
                errors.append({'row': row_num, 'title': '', 'reason': 'Ожидается JSON-объект'})
                continue

            missing = [f for f in REQUIRED_FIELDS if f not in raw or str(raw.get(f, '')).strip() == '']
            if missing:
                errors.append({
                    'row': row_num,
                    'title': str(raw.get('title', '')).strip(),
                    'reason': f"Отсутствуют обязательные поля: {', '.join(missing)}",
                })
                continue

            title = str(raw['title']).strip()
            genre = str(raw['genre']).strip()
            description = str(raw['description']).strip()
            if len(title) > 200:
                errors.append({'row': row_num, 'title': title[:40], 'reason': 'Название длиннее 200 символов'})
                continue
            if len(genre) > 100:
                errors.append({'row': row_num, 'title': title, 'reason': 'Жанр длиннее 100 символов'})
                continue

            try:
                duration_min = int(str(raw['duration_min']).strip())
            except (ValueError, TypeError):
                errors.append({'row': row_num, 'title': title, 'reason': 'Длительность должна быть целым числом'})
                continue
            if duration_min <= 0 or duration_min > 600:
                errors.append({'row': row_num, 'title': title, 'reason': 'Длительность должна быть от 1 до 600 минут'})
                continue

            try:
                age_rating = int(str(raw['age_rating']).strip())
            except (ValueError, TypeError):
                errors.append({'row': row_num, 'title': title, 'reason': 'Возрастной рейтинг должен быть целым числом'})
                continue
            if age_rating not in VALID_AGES:
                errors.append({'row': row_num, 'title': title, 'reason': 'Возрастной рейтинг должен быть 0, 6, 12, 16 или 18'})
                continue

            key = title.casefold()
            if key in existing_titles:
                errors.append({'row': row_num, 'title': title, 'reason': 'Дубликат: фильм уже существует в базе'})
                continue
            if key in seen_in_file:
                errors.append({'row': row_num, 'title': title, 'reason': 'Дубликат: повторяется внутри файла'})
                continue

            seen_in_file.add(key)
            valid.append({
                'row': row_num,
                'title': title,
                'genre': genre,
                'description': description,
                'duration_min': duration_min,
                'age_rating': age_rating,
            })

        return {'valid': valid, 'errors': errors}

    def preview_file(self, filename, raw_bytes):
        parsed = parse_uploaded_file(filename, raw_bytes)
        result = self.validate_rows(parsed)
        result['filename'] = filename
        result['total'] = len(parsed)
        return result

    def commit_valid(self, valid_rows):
        if not isinstance(valid_rows, list):
            raise DomainError('Некорректный список записей для импорта')
        parsed_rows = []
        for idx, item in enumerate(valid_rows, start=1):
            if not isinstance(item, dict):
                parsed_rows.append((idx, {'__invalid_type__': True}))
            else:
                row_num = item.get('row', idx)
                parsed_rows.append((row_num, item))

        checked = self.validate_rows(parsed_rows)
        imported = []
        failed = list(checked['errors'])

        for item in checked['valid']:
            try:
                mid = self.catalog.add_movie(
                    item['title'],
                    item['genre'],
                    item['description'],
                    int(item['duration_min']),
                    int(item['age_rating']),
                )
                imported.append({'id': mid, 'title': item['title'], 'row': item['row']})
            except DomainError as exc:
                failed.append({'row': item.get('row', 0), 'title': item.get('title', ''), 'reason': str(exc)})
        return {'imported': imported, 'failed': failed}
