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
    # Kiosk -> shop is the visible goal; shop -> chain is rendered hidden for the Simulate replay.
    visible, hidden = html.split('data-goal-from="kiosk"')[1].split('data-goal-from="shop"')
    assert not visible.split(">")[0].rstrip().endswith("hidden") and visible.count('role="progressbar"') == 2
    assert 'aria-label="Выручка"' in visible and 'aria-valuenow="33"' in visible  # cash 5 000 of 15 000
    assert hidden.split(">")[0].rstrip().endswith("hidden")


def test_onboarding_banner_guides_the_first_day_and_then_disappears(client):
    html = client.get("/").text
    assert "Шаг 1:</b> закупите товар" in html
    assert 'class="btn highlight" type="submit">Купить' in html

    html = client.post("/actions/buy", data={"target": "1:water", "qty": "10"}).text
    assert 'class="active"><b>Шаг 2:' in html
    assert "btn-big highlight" in html  # "Next day" is the button to press now

    html = client.post("/actions/next-day").text
    assert "С чего начать" not in html and "highlight" not in html


def test_auto_order_setting_is_findable(client):
    """#5: a visible "⚙ Автозаказ" button per product, mentioned in the first-day tip."""
    html = client.get("/").text
    assert html.count("⚙ Автозаказ: если &lt;") == 3  # water, bread, chips in the kiosk
    assert "кнопка «⚙ Автозаказ» в таблице" in html
    html = client.post("/actions/rule", data={"target": "1:water", "reorder_point": "8", "order_qty": "30"}).text
    assert "⚙ Автозаказ: выключен" in html


def test_title_screen_is_in_the_page_but_hidden_without_js(client):
    html = client.get("/").text
    assert '<div id="intro" class="intro" hidden' in html  # app.js shows it on the first visit only
    assert ">Начать</button>" in html and ">Пропустить</button>" in html
    assert "js/app.js" in html
    assert client.get("/static/js/app.js").status_code == 200


def test_next_day_button_tells_about_the_keyboard_shortcut(client):
    html = client.get("/").text
    assert "Клавиши: пробел или →" in html and "<kbd>␣</kbd>" in html
