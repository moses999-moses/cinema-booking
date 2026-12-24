from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
try:
    from enum import StrEnum
except ImportError:
    from enum import Enum
    class StrEnum(str, Enum):
        pass


class DomainError(ValueError):
    """Нарушение бизнес-правил или некорректный ввод."""


class NotFound(DomainError):
    pass


class Conflict(DomainError):
    pass


class Unauthorized(DomainError):
    pass


class Forbidden(DomainError):
    pass


def positive(value, name):
    if type(value) is not int or value <= 0 or value > 2**63 - 1:
        raise DomainError(f'{name}: требуется положительное целое число')
    return value


def text(value, name, limit=None):
    if not isinstance(value, str) or not value.strip() or (limit and len(value.strip()) > limit):
        raise DomainError(f'{name}: недопустимый текст')
    return value.strip()


def number(value, name, scale=2, maximum='99999999.99', strict=False):
    try:
        if isinstance(value, bool):
            raise ValueError
        d = Decimal(str(value))
        if not d.is_finite() or d < 0 or d > Decimal(maximum):
            raise ValueError
        d = d.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_UP)
        if strict and d <= 0:
            raise ValueError
        return d
    except (InvalidOperation, ValueError, TypeError):
        raise DomainError(f'{name}: недопустимое число') from None


def flag(value, name):
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    raise DomainError(f'{name}: требуется логическое значение')


def timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            raise DomainError('Некорректная дата') from None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise DomainError('Дата должна содержать часовой пояс')
    return value


class SeatStatus(StrEnum):
    FREE = 'free'
    BOOKED = 'booked'
    UNAVAILABLE = 'unavailable'


class BookingStatus(StrEnum):
    ACTIVE = 'active'
    CANCELLED = 'cancelled'


class UserRole(StrEnum):
    USER = 'user'
    CASHIER = 'cashier'
    VIEWER = 'viewer'
    ADMIN = 'admin'


@dataclass(frozen=True)
class User:
    id: int
    username: str
    password_hash: str
    role: UserRole = UserRole.USER
    created_at: datetime | None = None

    def __post_init__(self):
        positive(self.id, 'ID пользователя')
        object.__setattr__(self, 'username', text(self.username, 'Имя пользователя', 100))
        if len(self.username) < 3:
            raise DomainError('Имя пользователя должно содержать минимум 3 символа')
        object.__setattr__(self, 'password_hash', text(self.password_hash, 'Хеш пароля'))
        try:
            object.__setattr__(self, 'role', UserRole(self.role))
        except ValueError:
            raise DomainError('Неизвестная роль пользователя') from None
        if self.created_at is not None:
            object.__setattr__(self, 'created_at', timestamp(self.created_at))

    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    def is_cashier(self) -> bool:
        return self.role == UserRole.CASHIER

    def is_viewer(self) -> bool:
        return self.role == UserRole.VIEWER

    def can_manage_bookings(self) -> bool:
        return self.role in (UserRole.ADMIN, UserRole.CASHIER)

    def can_view_analytics(self) -> bool:
        return self.role in (UserRole.ADMIN, UserRole.VIEWER)


@dataclass(frozen=True)
class Movie:
    id: int
    title: str
    genre: str
    description: str
    duration_min: int
    age_rating: int
    archived: bool = False

    def __post_init__(self):
        positive(self.id, 'ID фильма')
        for field, limit in [('title', 200), ('genre', 100), ('description', None)]:
            object.__setattr__(self, field, text(getattr(self, field), field, limit))
        positive(self.duration_min, 'Длительность')
        if self.duration_min > 2147483647 or type(self.age_rating) is not int or self.age_rating not in (0, 6, 12, 16, 18):
            raise DomainError('Недопустимая длительность или возрастной рейтинг')
        object.__setattr__(self, 'archived', flag(self.archived, 'Архивный статус'))

    def suitable_for(self, age: int) -> bool:
        if type(age) is not int or age < 0:
            raise DomainError('Некорректный возраст')
        return age >= self.age_rating


@dataclass(frozen=True)
class Hall:
    id: int
    name: str
    rows_count: int
    seats_per_row: int

    def __post_init__(self):
        positive(self.id, 'ID зала')
        object.__setattr__(self, 'name', text(self.name, 'Название зала', 100))
        positive(self.rows_count, 'Ряды')
        positive(self.seats_per_row, 'Места в ряду')
        if self.capacity > 10000:
            raise DomainError('Учебный лимит: 10000 мест на зал')

    @property
    def capacity(self) -> int:
        return self.rows_count * self.seats_per_row

    def contains(self, row, seat):
        return 1 <= row <= self.rows_count and 1 <= seat <= self.seats_per_row


@dataclass(frozen=True)
class Screening:
    id: int
    movie_id: int
    hall_id: int
    start_time: datetime
    base_price: Decimal

    def __post_init__(self):
        for f in ('id', 'movie_id', 'hall_id'):
            positive(getattr(self, f), f)
        object.__setattr__(self, 'start_time', timestamp(self.start_time))
        object.__setattr__(self, 'base_price', number(self.base_price, 'Базовая цена'))

    def price_for(self, tariff, count):
        positive(count, 'Количество мест')
        return number(self.base_price * tariff.multiplier * count, 'Итог', maximum='9999999999.99')


@dataclass(frozen=True)
class Tariff:
    id: int
    name: str
    multiplier: Decimal
    archived: bool = False

    def __post_init__(self):
        positive(self.id, 'ID тарифа')
        object.__setattr__(self, 'name', text(self.name, 'Название тарифа', 100))
        object.__setattr__(self, 'multiplier', number(self.multiplier, 'Коэффициент', 3, '999.999', True))
        object.__setattr__(self, 'archived', flag(self.archived, 'Архивный статус'))

    def apply(self, price):
        return number(number(price, 'Цена') * self.multiplier, 'Итог', maximum='9999999999.99')


@dataclass(frozen=True)
class ScreeningSeat:
    id: int
    screening_id: int
    row_num: int
    seat_num: int
    status: SeatStatus = SeatStatus.FREE
    booking_id: int | None = None

    def __post_init__(self):
        for f in ('id', 'screening_id', 'row_num', 'seat_num'):
            positive(getattr(self, f), f)
        try:
            object.__setattr__(self, 'status', SeatStatus(self.status))
        except ValueError:
            raise DomainError('Неизвестный статус места') from None
        if (self.status == SeatStatus.BOOKED) != (self.booking_id is not None):
            raise DomainError('Несогласованный статус места и номер брони')
        if self.booking_id is not None:
            positive(self.booking_id, 'ID брони')

    def is_free(self):
        return self.status == SeatStatus.FREE


@dataclass(frozen=True)
class Booking:
    id: int
    screening_id: int
    tariff_id: int
    total_price: Decimal
    status: BookingStatus
    created_at: datetime
    user_id: int | None = None

    def __post_init__(self):
        for f in ('id', 'screening_id', 'tariff_id'):
            positive(getattr(self, f), f)
        if self.user_id is not None:
            positive(self.user_id, 'ID пользователя')
        object.__setattr__(self, 'total_price', number(self.total_price, 'Итог', maximum='9999999999.99'))
        object.__setattr__(self, 'created_at', timestamp(self.created_at))
        try:
            object.__setattr__(self, 'status', BookingStatus(self.status))
        except ValueError:
            raise DomainError('Неизвестный статус брони') from None

    def is_active(self):
        return self.status == BookingStatus.ACTIVE
