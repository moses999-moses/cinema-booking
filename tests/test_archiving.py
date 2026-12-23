import os
import tempfile
import pytest
from datetime import datetime, timedelta
from db import CinemaRepository


@pytest.fixture
def repo(tmp_path):
    db_file = tmp_path / "test_data.json"
    return CinemaRepository(str(db_file))


def test_successful_archive_movie(repo):
    admin = repo.get_user_by_username("admin")
    m = repo.create_movie("Фильм без сеансов", "Комедия", 95)
    ok, msg = repo.archive_movie(m.id, admin)
    assert ok is True
    archived = repo.get_movie(m.id)
    assert archived.is_archived is True
    assert archived.archived_at is not None
    active_ids = [x.id for x in repo.list_movies(status="active")]
    assert m.id not in active_ids
    archived_ids = [x.id for x in repo.list_movies(status="archived")]
    assert m.id in archived_ids


def test_successful_restore_movie(repo):
    admin = repo.get_user_by_username("admin")
    # id=3 ("Ночной экспресс") изначально в архиве
    ok, msg = repo.restore_movie(3, admin)
    assert ok is True
    restored = repo.get_movie(3)
    assert restored.is_archived is False
    assert restored.archived_at is None


def test_archive_blocked_with_active_future_screening(repo):
    admin = repo.get_user_by_username("admin")
    # id=1 ("Звёздный маршрут") имеет активный будущий сеанс
    ok, msg = repo.archive_movie(1, admin)
    assert ok is False
    assert "активных предстоящих сеансов" in msg
    assert repo.get_movie(1).is_archived is False


def test_double_archive_rejected(repo):
    admin = repo.get_user_by_username("admin")
    m = repo.create_movie("Одноразовый фильм", "Документальный", 60)
    ok1, _ = repo.archive_movie(m.id, admin)
    ok2, msg2 = repo.archive_movie(m.id, admin)
    assert ok1 is True
    assert ok2 is False
    assert "уже находится в архиве" in msg2


def test_restore_conflict_duplicate_active_title(repo):
    admin = repo.get_user_by_username("admin")
    # Создаём активный фильм с тем же названием, что и архивный id=3 ("Ночной экспресс")
    repo.create_movie("Ночной экспресс", "Триллер", 115)
    ok, msg = repo.restore_movie(3, admin)
    assert ok is False
    assert "Конфликт восстановления" in msg
    assert repo.get_movie(3).is_archived is True


def test_archive_persists_after_restart(tmp_path):
    db_file = str(tmp_path / "persist.json")
    repo1 = CinemaRepository(db_file)
    admin = repo1.get_user_by_username("admin")
    m = repo1.create_movie("Для проверки сохранения", "Драма", 100)
    ok, _ = repo1.archive_movie(m.id, admin)
    assert ok is True

    # «Перезапуск» приложения: создаём новый экземпляр репозитория на том же файле
    repo2 = CinemaRepository(db_file)
    reloaded = repo2.get_movie(m.id)
    assert reloaded is not None
    assert reloaded.is_archived is True
    assert reloaded.archived_at is not None


def test_history_and_analytics_preserved_for_archived_movie(repo):
    # У архивного фильма id=3 ("Ночной экспресс") есть бронирование на 315.0 ₽
    analytics = repo.get_analytics()
    titles = {row["title"]: row for row in analytics["by_movie"]}
    assert "Ночной экспресс" in titles
    assert titles["Ночной экспресс"]["is_archived"] is True
    assert titles["Ночной экспресс"]["revenue"] == 315.0


def test_archive_denied_without_admin_role(repo):
    cashier = repo.get_user_by_username("cashier")
    m = repo.create_movie("Фильм для проверки прав", "Боевик", 110)
    ok, msg = repo.archive_movie(m.id, cashier)
    assert ok is False
    assert "Недостаточно прав" in msg
    logs = repo.list_audit_logs()
    assert any(l.username == "cashier" and l.action == "archive" and l.result == "denied" for l in logs)
