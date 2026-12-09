import re

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.game.domain import EventKind, OperationType, Stage
from app.models import Day, GameEvent, Operation
from app.services import game_service, queries


def first_outlet_id(client) -> int:
    return int(re.search(r'value="(\d+):water"', client.get("/").text).group(1))


def test_buy_then_next_day_updates_journal_and_screen(client):
    oid = first_outlet_id(client)
    r = client.post("/actions/buy", data={"target": f"{oid}:water", "qty": "20"})
    assert r.status_code == 200 and "flash-ok" in r.text and "склад 0 → 20" in r.text

    r = client.post("/actions/next-day")
    assert "День 1 закрыт" in r.text and 'data-key="day" data-format="day">002</b>' in r.text
    assert 'class="event event-sales"' in r.text and "💰" in r.text  # feed: icon + colour by kind
    assert "✅" in r.text and "❌" not in r.text  # reconciliation still matches


def test_manual_buy_without_cash_is_rejected_with_a_clear_message(client):
    oid = first_outlet_id(client)
    r = client.post("/actions/buy", data={"target": f"{oid}:chips", "qty": "1000"})
    assert "flash-error" in r.text and "Не хватает денег" in r.text
    assert "Стартовый капитал" in client.get("/partials/operations").text
    assert "Поставка" not in client.get("/partials/operations?type=delivery").text


def test_price_and_withdraw_forms(client):
    oid = first_outlet_id(client)
    assert "→ 60 ₽" in client.post("/actions/price", data={"target": f"{oid}:water", "price": "60"}).text
    assert "flash-error" in client.post("/actions/price", data={"target": f"{oid}:water", "price": "abc"}).text
    r = client.post("/actions/withdraw", data={"outlet": str(oid), "amount": "1000,50"})
    assert "Это не расход" in r.text
    assert "flash-error" in client.post("/actions/withdraw", data={"outlet": str(oid), "amount": "999999"}).text


def test_long_game_reaches_the_chain_and_the_books_always_match():
    """Service level: 120 days with only the default automation rules."""
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(engine, expire_on_commit=False)() as session:
        game = game_service.create_game(session, "test", seed=42)
        game_service.buy_stock(session, game, game.outlets[0].id, "water", 20)
        stages = []
        for _ in range(120):
            game_service.next_day(session, game)
            stages.append(game.stage)
            checks = queries.reconcile(session, game)
            assert all(c.ok for c in checks), f"books don't match on day {game.current_day - 1}"

        assert Stage.SHOP in stages and stages[-1] == Stage.CHAIN
        assert len(game.outlets) == 2
        # Transfers between own outlets add up to zero; upgrades were paid.
        transfers = session.scalar(
            select(func.sum(Operation.amount)).where(Operation.type == OperationType.TRANSFER)
        )
        assert transfers == 0
        assert session.scalar(select(func.count()).where(Operation.type == OperationType.UPGRADE)) == 2
        stage_events = session.scalars(select(GameEvent.message).where(GameEvent.kind == EventKind.STAGE)).all()
        assert len(stage_events) == 2 and "🎉" in stage_events[0]
        # One stored report per day, consistent with the KPI totals.
        days = session.scalars(select(Day)).all()
        assert len(days) == 120
        k = queries.kpis(session, game)
        assert sum(d.revenue for d in days) == k.revenue
        assert sum(d.profit for d in days) == k.result


def test_same_seed_same_game():
    def play() -> list[int]:
        engine = make_engine("sqlite://")
        Base.metadata.create_all(engine)
        with sessionmaker(engine, expire_on_commit=False)() as session:
            game = game_service.create_game(session, "t", seed=7)
            for _ in range(15):
                game_service.next_day(session, game)
            return list(session.scalars(select(Operation.amount).order_by(Operation.id)))

    assert play() == play()


def test_wrong_input_returns_a_visible_error_toast(client):
    """#1: the error text is in the response, in a toast pinned to the top (role=alert)."""
    r = client.post("/actions/buy", data={"target": "1:chips", "qty": "1000"})
    assert 'class="flash toast flash-error" role="alert"' in r.text
    assert "Не хватает денег: 1000 шт. «Чипсы»" in r.text
    r = client.post("/actions/rule", data={"target": "1:water", "enabled": "1", "reorder_point": "0", "order_qty": "30"})
    assert 'role="alert"' in r.text and "Порог: от 5 до 500 шт." in r.text
    r = client.post("/actions/buy", data={"target": "1:water", "qty": "5"})
    assert 'class="flash toast flash-ok" role="status"' in r.text


def test_withdraw_more_than_cash_is_rejected_with_a_visible_message(client):
    """#4: clear error, nothing changes; withdrawing exactly everything still works."""
    r = client.post("/actions/withdraw", data={"outlet": "1", "amount": "5001"})
    assert 'role="alert"' in r.text
    assert "Нельзя вывести 5 001 ₽: в кассе только 5 000 ₽" in r.text
    assert "Вывод" not in client.get("/partials/operations?type=withdrawal").text.split("<tbody>")[1]

    r = client.post("/actions/withdraw", data={"outlet": "1", "amount": "5000"})
    assert 'role="status"' in r.text and "касса 5 000 ₽ → 0 ₽" in r.text


def test_next_day_shows_the_day_result_as_a_receipt(client):
    client.post("/actions/buy", data={"target": "1:water", "qty": "20"})
    html = client.post("/actions/next-day").text
    assert 'class="flash toast flash-ok toast-receipt" role="status"' in html
    receipt = html.split('class="receipt"', 1)[1].split('<section class="onboarding"')[0]
    assert "ЧЕК ЗА ДЕНЬ 001" in receipt and "Итог дня" in receipt
    assert "Покупателей" in receipt and "В кассе" in receipt
    assert 'aria-label="Закрыть чек"' in receipt  # the close button is inside the receipt
    assert "стартовый товар" in receipt  # day 1 with a purchase explains the minus
    assert "стартовый товар" not in client.post("/actions/next-day").text  # only on day 1
    # Other actions keep the one-line toast.
    assert 'class="receipt"' not in client.post("/actions/buy", data={"target": "1:water", "qty": "1"}).text


def test_day_effects_read_sales_auto_order_and_empty_shelves_from_the_journal():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        game = game_service.create_game(session, "t", seed=42)  # shelves start empty
        oid = game.outlets[0].id
        game_service.buy_stock(session, game, oid, "water", 3)  # too little: sells out
        game_service.next_day(session, game)
        day1 = queries.day_effects(session, game, 1)[oid]
        game_service.next_day(session, game)
        day2 = queries.day_effects(session, game, 2)[oid]
        day2_sales = session.scalar(
            select(func.sum(Operation.amount)).where(Operation.type == OperationType.SALE, Operation.day_number == 2)
        )

    water, bread = day1.shelves["water"], day1.shelves["bread"]
    assert (water.sold, water.out) == (3, True)  # sold the 3 bought, then empty
    assert (bread.sold, bread.out) == (0, True)  # nothing to sell all day
    assert water.auto > 0 and bread.auto > 0  # the evening auto-order refilled them
    assert all(not s.out and s.auto == 0 for s in day2.shelves.values())  # day 2: stock lasted
    assert day2.revenue == day2_sales > 0
