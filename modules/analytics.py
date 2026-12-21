"""Аналитика продаж и бронирований за выбранный период."""
from datetime import date, datetime, timezone
from decimal import Decimal
from .models import DomainError


def _parse_date(value):
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        raise DomainError('Дата должна иметь формат ГГГГ-ММ-ДД') from None


class Analytics:
    def __init__(self, db):
        self.db = db

    def summary(self, date_from=None, date_to=None):
        d_from = _parse_date(date_from)
        d_to = _parse_date(date_to)
        if d_from and d_to and d_from > d_to:
            raise DomainError('Начальная дата не может быть позже конечной')

        with self.db.transaction() as tx:
            rows = tx.all(
                '''
                SELECT b.id, b.screening_id, b.tariff_id, b.user_id,
                       b.total_price, b.status, b.created_at,
                       s.movie_id, m.title AS movie_title,
                       t.name AS tariff_name,
                       (SELECT COUNT(*) FROM booking_seats bs WHERE bs.booking_id = b.id) AS seats_count
                FROM bookings b
                JOIN screenings s ON s.id = b.screening_id
                JOIN movies m ON m.id = s.movie_id
                JOIN tariffs t ON t.id = b.tariff_id
                ORDER BY b.created_at DESC, b.id DESC
                '''
            )

        filtered = []
        for r in rows:
            dt = datetime.fromisoformat(r['created_at']).astimezone(timezone.utc).date()
            if d_from and dt < d_from:
                continue
            if d_to and dt > d_to:
                continue
            r['day'] = dt.isoformat()
            r['price_dec'] = Decimal(str(r['total_price']))
            filtered.append(r)

        total_bookings = len(filtered)
        active = [r for r in filtered if r['status'] == 'active']
        cancelled = [r for r in filtered if r['status'] == 'cancelled']
        total_revenue = sum((r['price_dec'] for r in active), Decimal('0.00'))
        total_seats = sum(r['seats_count'] for r in active)
        avg_order = (total_revenue / len(active)).quantize(Decimal('0.01')) if active else Decimal('0.00')

        by_movie = {}
        by_day = {}
        by_tariff = {}
        for r in active:
            by_movie[r['movie_title']] = by_movie.get(r['movie_title'], Decimal('0.00')) + r['price_dec']
            by_day[r['day']] = by_day.get(r['day'], Decimal('0.00')) + r['price_dec']
            by_tariff[r['tariff_name']] = by_tariff.get(r['tariff_name'], Decimal('0.00')) + r['price_dec']

        def _series(mapping):
            max_val = max(mapping.values(), default=Decimal('0'))
            items = []
            for label, val in sorted(mapping.items(), key=lambda kv: kv[1], reverse=True):
                pct = float((val / max_val) * 100) if max_val > 0 else 0.0
                items.append({'label': label, 'value': val, 'percent': round(pct, 1)})
            return items

        return {
            'date_from': d_from.isoformat() if d_from else '',
            'date_to': d_to.isoformat() if d_to else '',
            'total_bookings': total_bookings,
            'active_bookings': len(active),
            'cancelled_bookings': len(cancelled),
            'total_revenue': total_revenue,
            'total_seats': total_seats,
            'avg_order': avg_order,
            'by_movie': _series(by_movie),
            'by_day': sorted(
                [{'label': k, 'value': v, 'percent': round(float((v / max(by_day.values(), default=Decimal('1'))) * 100), 1)}
                 for k, v in by_day.items()],
                key=lambda x: x['label'],
            ),
            'by_tariff': _series(by_tariff),
            'bookings': filtered,
        }
