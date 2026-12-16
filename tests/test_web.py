import pytest
pytest.importorskip('flask')
from main import create_app
from test_checkpoint1 import setup_cinema


def test_web_flow(setup_cinema):
    db, c, s, sid, t = setup_cinema
    app = create_app(db)
    client = app.test_client()

    assert client.get('/').status_code == 200
    assert client.get(f'/screenings/{sid}?count=3').status_code == 200

    ids = [str(x.id) for x in s.find_adjacent(sid, 3)[0]]
    result = client.post(
        f'/screenings/{sid}/book',
        data={'seat_ids': ids, 'tariff_id': str(t)},
        follow_redirects=True,
    )
    assert result.status_code == 200 and '900.00'.encode() in result.data

    assert client.post('/bookings/1/cancel', follow_redirects=True).status_code == 200
    assert client.get('/admin').status_code == 200
    assert client.get('/screenings/999999').status_code == 404
    assert client.get('/bookings?id=abc').status_code == 400

    # Проверка редактирования и архивирования в админ-панели
    assert client.post(
        '/admin/tariff/1/edit',
        data={'name': 'Студент+', 'multiplier': '0.700'},
        follow_redirects=True,
    ).status_code == 200
    assert client.post(
        '/admin/movie/1/archive',
        data={'archived': '1'},
        follow_redirects=True,
    ).status_code == 200
