# Kiosk to Chain: plan (CF test task, case 5)

Deadline: submit by 2026-12-10 (time box 2 days). Goal: a working prototype the reviewer understands in 2 minutes.

## Task requirements (from CF)
- Working prototype, any stack, AI allowed at every stage; no paid keys needed to check it.
- Clear UI: the reviewer sees what happens after each action.
- Adaptation to data / user actions (factor weights, rules), no ML retraining.
  Show which data changed behaviour; persist adaptation params; provide a reset.
- Deliver: repo link, screenshots (live link optional), README, readable AI chat history
  (dialog order, note missing parts). Strip keys and personal data.
- Next stage may be a demo + questions about the code.

## Stack
- Python + FastAPI, SQLite via SQLAlchemy 2.0 (`create_all()`, no Alembic), Jinja2 + htmx for the UI.
- Run with one command (`docker compose up` or `uv run`); optional live demo on Render (free tier).
- Game logic as pure functions in `app/game/` (e.g. `simulate_day(state, params, rng) -> DayResult`),
  no FastAPI or DB imports there. `app/services/` loads from DB, calls `game/`, saves.
- Seeded random: the same actions give the same result (stable tests, repeatable demo).
- Money as integer kopecks, never float.
- Tests: pytest. Main focus on unit tests for `app/game/`; 2-3 integration tests (TestClient + in-memory SQLite).
  GitHub Actions CI.

## Project layout
```
app/
  main.py, config.py, db.py, models.py, schemas.py
  game/       catalog.py (product constants), simulation.py, demand.py,
              forecast.py, reorder.py, adaptation.py, progression.py
  services/   game_service.py
  routers/    pages.py (full pages), partials.py (htmx fragments)
  templates/  base.html, game.html, partials/
  static/
tests/unit/, tests/integration/
```

## Data model
- Product catalog: constants in `app/game/catalog.py` (max ~5 products), not a table.
- `Game`: id, name, stage (kiosk/shop/chain), current_day, cash, seed, created_at.
- `Outlet`: id, game_id, kind, opened_day, rent_per_day. Second outlet opens at stage "chain".
- `StockItem`: outlet_id, product_id (catalog key), quantity, sell_price.
- `Day`: game_id, day_number, revenue, purchases, expenses, write_offs, profit, cash_start, cash_end.
- `Operation` (journal, append-only): game_id, day_id, outlet_id, product_id|null,
  type (purchase/sale/write_off/expense/upgrade), quantity, unit_price, amount (signed), source (manual/auto).
  Invariant for tests: cash == start cash + sum(amount).
- `AdaptationParams`: per outlet+product: forecast (level, alpha), safety_stock, auto_order_enabled,
  manual-override weight. Initial values kept in code, so "reset" = restore them.
- `AdaptationLog` ("Why" panel): day_id, outlet_id, product_id, param, old_value, new_value,
  signal (stock-out / leftovers / forecast error / manual override), reason text.

## Core game (day 1)
- Loop: buy stock -> set prices -> "Next day" -> sales by demand model -> report.
- Accounting: operations journal (purchase, sale, rent, salary), stock, P&L, cash.
  Use POS terms: invoice, receipt, shift close.
- Growth: kiosk -> shop -> chain at revenue/capital thresholds; each level unlocks a mechanic
  (more products, staff, second location).
- Max ~5 products.

## Adaptation (main scoring point)
Not dynamic difficulty: the automation adapts to sales data and the player's manual edits.
Auto-order rules live inside `AdaptationParams` (no separate rules table).
- Demand forecast: exponential smoothing; alpha adjusts to forecast error.
- Auto-reorder: stock-outs before end of day -> raise safety stock; leftovers -> lower it.
- User actions: if the player often overrides auto-order, shift weights toward their decisions.
- "Why" panel for every change, e.g. "Milk order 12 -> 15: sold out 3 days in a row (signal: stock-out)".
- Params panel: current weights/rules vs initial values + "Reset adaptation" button.
- "Simulate 30 days" button / demo scenario so the reviewer sees adaptation in a minute.

## README (use the reviewer's headings)
How to run · How to check · Data · Logic · External services · Limitations ·
Adaptation signals · Initial params · Change rules · Where state lives · Reset.
Plus screenshots and the demo link.

## AI chat history
- Work in 1-2 Claude Code sessions; export with `/export` at the end.
- Remove keys/personal data; note any missing parts honestly.

## Schedule
- Day 1: skeleton (FastAPI, models, templates, CSS) + engine (day, sales, accounting) + unit tests
  + simple UI with event log.
- Day 2 morning: adaptation, "Why" panel, reset, demo button, 2-3 integration tests.
- Day 2 evening: one-command run (Docker Compose / uv), optional Render deploy, README, screenshots,
  chat export, submit (forms.gle/ijFdPz5aY7Q43fvD8).

## Work split
- Skeleton, templates, CSS: Claude writes them ("just do it").
- `app/game/` logic (demand, forecast, reorder, adaptation): I write it or review every line,
  because the code defense will ask about it.

## Out of scope
Auth, Alembic, product table, separate automation-rules table, fancy graphics,
more than 5 products. Clarity beats beauty.

## Hygiene
Small commits with clear messages from the start.
