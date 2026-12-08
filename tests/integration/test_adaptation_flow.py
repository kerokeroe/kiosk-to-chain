from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.game import adaptation
from app.game.catalog import PRODUCTS_BY_ID
from app.models import AdaptationLog, AdaptationParams
from app.services import game_service


def new_session():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)()


def params_of(game, product_id) -> AdaptationParams:
    return next(r for r in game.outlets[0].params if r.product_id == product_id)


def test_simulate_30_days_shows_before_after_and_reasons(client):
    r = client.post("/actions/simulate", data={"days": "30"})
    assert r.status_code == 200 and "Итог: дни 1–30" in r.text
    assert "class=\"num changed\"" in r.text  # at least one parameter differs from the start
    assert "Изменений по сигналам" in r.text and "порог был" in r.text


def test_reset_restores_initial_values_and_logs_it(client):
    client.post("/actions/simulate", data={"days": "30"})
    r = client.post("/actions/reset-adaptation")
    assert "Адаптация сброшена" in r.text
    assert "num changed" not in r.text.split("Адаптация автозаказа")[1].split("</table>")[0]
    assert "сброс адаптации" in r.text  # the Why panel shows the reset rows


def test_every_change_has_a_log_row_and_matches_current_values():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        game_service.simulate_days(session, game, 30)
        water = params_of(game, "water")
        logs = session.scalars(
            select(AdaptationLog).where(AdaptationLog.product_id == "water", AdaptationLog.param == "reorder_point")
            .order_by(AdaptationLog.id)
        ).all()
        assert logs, "water reorder point never adapted in 30 days"
        assert logs[0].old_value == PRODUCTS_BY_ID["water"].default_reorder_point
        assert logs[-1].new_value == water.reorder_point  # the log chain ends at the current value
        for a, b in zip(logs, logs[1:]):
            assert b.old_value == a.new_value  # no change without a log row
        assert all(log.reason.startswith("Вода 0,5 л: порог был") for log in logs)


def test_manual_purchase_moves_the_auto_order_quantity():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        game_service.buy_stock(session, game, game.outlets[0].id, "water", 50)
        game_service.next_day(session, game)
        assert params_of(game, "water").order_qty == 36  # 30 + 0.3 x (50 - 30)
        log = session.scalars(select(AdaptationLog).where(AdaptationLog.param == "order_qty")).one()
        assert log.signal == adaptation.Signal.MANUAL_OVERRIDE and "вручную докупили 50" in log.reason


def test_same_seed_same_adaptation_in_the_full_game():
    def history():
        with new_session() as session:
            game = game_service.create_game(session, "t", seed=9)
            game_service.simulate_days(session, game, 30)
            return session.scalars(select(AdaptationLog.reason).order_by(AdaptationLog.id)).all()

    assert history() == history()
