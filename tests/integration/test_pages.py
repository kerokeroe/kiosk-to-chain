from app.game.defaults import START_CASH
from app.web import rub


def test_game_screen_shows_demo_kiosk(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Ларёк у метро" in r.text
    assert rub(START_CASH) in r.text  # start capital in the cash KPI


def test_partials_render_and_filter(client):
    assert "Стартовый капитал" in client.get("/partials/operations").text
    assert "Операций не найдено" in client.get("/partials/operations?type=sale").text
    assert "Вода" in client.get("/partials/stock?q=вод").text
    assert "Хлеб" not in client.get("/partials/stock?q=вод").text
    assert "✅" in client.get("/partials/reconciliation").text


def test_next_stage_shows_progress_bars(client):
    html = client.get("/").text
    assert html.count('role="progressbar"') == 2
    assert 'aria-label="Выручка"' in html and 'aria-valuenow="33"' in html  # cash 5 000 of 15 000
