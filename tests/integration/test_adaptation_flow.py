from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, make_engine
from app.game import adaptation
from app.game.catalog import PRODUCTS_BY_ID
from app.game.domain import EventKind, OperationType, Source
from app.models import AdaptationLog, AdaptationParams, GameEvent, Operation, OperationLine
from app.services import game_service, queries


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


def test_simulate_response_carries_one_replay_frame_per_day(client):
    r = client.post("/actions/simulate", data={"days": "30"})
    assert '<script type="application/json" id="sim-frames">' in r.text
    assert '"day": 30' in r.text and '"day": 31' not in r.text


def test_sim_frames_follow_the_journal_and_mark_the_stage_day():
    session = new_session()
    game = game_service.create_game(session, "t", seed=42)
    summary = game_service.simulate_days(session, game, 30)  # from day 1: the opening capital is in it
    frames = queries.sim_frames(session, game, summary.first_day, summary.last_day)

    end = queries.kpis(session, game)
    assert [f["day"] for f in frames] == list(range(1, 31))
    assert (frames[-1]["cash"], frames[-1]["revenue"], frames[-1]["result"]) == (end.store_cash, end.revenue, end.result)
    upgrades = session.scalars(select(Operation.day_number).where(Operation.type == OperationType.UPGRADE)).all()
    assert [f["day"] for f in frames if f["stage_up"]] == sorted(set(upgrades)) != []


def test_sim_frames_match_the_screen_after_every_day():
    """Each frame is what the KPI showed after that day, so the replay never jumps."""
    session = new_session()
    game = game_service.create_game(session, "t", seed=42)
    shown = []
    for _ in range(25):
        game_service.next_day(session, game)
        k = queries.kpis(session, game)
        shown.append((k.store_cash, k.revenue, k.result))
    frames = queries.sim_frames(session, game, 1, 25)
    assert [(f["cash"], f["revenue"], f["result"]) for f in frames] == shown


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


def test_rule_form_writes_manual_setting_to_the_log(client):
    r = client.post("/actions/rule", data={"target": "1:water", "enabled": "1", "reorder_point": "10", "order_qty": "30"})
    assert "flash-ok" in r.text and "игрок задал порог 10 (было 8)" in r.text  # flash + Why panel
    assert "ручная настройка" in r.text
    r = client.post("/actions/rule", data={"target": "1:water", "enabled": "1", "reorder_point": "2", "order_qty": "30"})
    assert "flash-error" in r.text and "Порог: от 5" in r.text


def test_disabled_rule_orders_nothing_and_does_not_adapt():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        outlet = game.outlets[0]
        game_service.configure_rule(session, game, outlet.id, "water", False, 8, 30)
        before = params_of(game, "water")
        rp, qty, forecast = before.reorder_point, before.order_qty, before.forecast_level
        for _ in range(10):
            game_service.next_day(session, game)

        auto_water = session.scalar(
            select(Operation.id).join(OperationLine)
            .where(Operation.source == Source.AUTO, OperationLine.product_id == "water")
        )
        assert auto_water is None  # never re-ordered, the shelf stays empty
        assert session.scalar(  # the other products' rules still work
            select(Operation.id).where(Operation.source == Source.AUTO, Operation.type == OperationType.DELIVERY)
        )
        water = params_of(game, "water")
        assert (water.reorder_point, water.order_qty) == (rp, qty)
        assert water.forecast_level == forecast  # empty shelf, no sales: nothing learned, no slide to zero
        logs = session.scalars(select(AdaptationLog.signal).where(AdaptationLog.product_id == "water")).all()
        assert logs == [adaptation.Signal.MANUAL_SETTING.value]  # only the switch-off itself


def test_adaptation_continues_from_the_players_value():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        game_service.configure_rule(session, game, game.outlets[0].id, "water", True, 40, 30)
        game_service.next_day(session, game)
        log = session.scalars(
            select(AdaptationLog)
            .where(AdaptationLog.param == "reorder_point", AdaptationLog.signal != adaptation.Signal.MANUAL_SETTING.value)
        ).first()
        assert (log.old_value, log.new_value) == (40, 32)  # from the player's 40, at most -20%


def test_why_panel_shows_forecast_accuracy_per_product(client):
    client.post("/actions/simulate", data={"days": "14"})
    r = client.get("/")
    assert "Точность прогноза" in r.text
    assert r.text.count("«как вчера» MAE") == 3  # one line per kiosk product


def test_accuracy_counts_only_days_without_stockout():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        for _ in range(14):
            game_service.next_day(session, game)
        stockout_days = set(
            session.scalars(
                select(GameEvent.day_number)
                .where(GameEvent.kind == EventKind.STOCK_OUT, GameEvent.message.contains("Вода"))
            )
        )
        water = params_of(game, "water")
        assert water.acc_days == 14 - len(stockout_days | {1})  # day 1 has no "yesterday" to compare with
        assert water.last_sales is not None


def test_reset_starts_a_new_accuracy_score():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        for _ in range(10):
            game_service.next_day(session, game)
        game_service.reset_adaptation(session, game)
        water = params_of(game, "water")
        assert (water.acc_days, water.acc_abs_err) == (0, 0.0) and water.last_sales is not None


def test_why_panel_breaks_down_last_evenings_order(client):
    client.post("/actions/next-day")
    r = client.get("/")
    assert "Автозаказ вечером дня 1" in r.text
    assert r.text.count("− остаток") == 3  # one breakdown per kiosk product


def test_order_note_matches_the_journal():
    with new_session() as session:
        game = game_service.create_game(session, "t", seed=42)
        for _ in range(5):
            game_service.next_day(session, game)
        day = game.current_day - 1
        water = params_of(game, "water")
        qty = session.scalar(
            select(OperationLine.quantity).join(Operation)
            .where(Operation.source == Source.AUTO, Operation.day_number == day, OperationLine.product_id == "water")
        )
        if qty:
            assert f"заказано {qty} " in water.order_note
        else:
            assert "не заказывали" in water.order_note or "пропущен" in water.order_note
