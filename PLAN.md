# Kiosk to Chain: plan (CF test task, case 5)

Time box: 2 days (self-imposed target 2026-12-10; the task itself has no deadline). Goal: a working prototype the reviewer understands in 2 minutes.

## Task requirements (from CF)
- Working prototype, any stack, AI allowed at every stage; no paid keys needed to check it.
- Clear UI: the reviewer sees what happens after each action.
- Adaptation to data / user actions (factor weights, rules), no ML retraining.
  Show which data changed behaviour; persist adaptation params; provide a reset.
- Deliver: repo link, screenshots (live link optional), README, readable AI chat history
  (dialog order, note missing parts). Strip keys and personal data.
- Next stage may be a demo + questions about the code.
- README also explains key code/design decisions; if a service is unavailable, ship sample data.

## Case 5 specifics (from the case doc, 05_ОТ_ЛАРЬКА_ДО_СЕТИ.md)
- Products, store cash, customers, purchases (deliveries) and sales.
- Delivery: stock up, cash down. Sale: stock down, cash up. Can't sell what isn't in stock.
- Not enough cash for an order: manual order is rejected with a clear message;
  auto-order is cut to the affordable quantity (0 -> skipped) and the event feed says so.
- Owner withdrawal: the player takes money out. Shown separately ("owner's pocket"),
  is NOT an expense and never mixed with store cash. Totals must match the operations.
- Store qty and prices of products and the operation history per store (outlet).
- Each operation stores type, outlet, products, quantities, sums; the UI shows how it
  changed stock and cash (before -> after).
- Show revenue, expenses, stock, cash. Explain which expenses count and how the period result
  is computed (README + tooltip).
- Tables with search + filters for products and operations; reconciliation view
  ("totals from the journal" vs "current cash/stock", must match).
- Bulk operations: "simulate N days" generates a large flow of operations.
- Player-configurable automation rule (e.g. order when stock is low). Show when it fired and what it changed.
- Adaptation of one system from accumulated data; affects future actions only, never rewrites past
  operations. Persist params + reset.
- Progress survives a restart (SQLite). On startup with an empty DB, create a demo game with a fixed
  seed (so a wiped Render disk still shows something).
- Stages kiosk -> shop -> chain: show transition conditions and what each stage unlocks.
- Visual: a game screen, not only tables (shop, customers, world elements). Highlight key numbers
  and actions. Tables stay readable with many rows (pagination). Works on wide and narrow screens.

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
- `Game`: id, name, stage (kiosk/shop/chain), current_day, seed, owner_withdrawn (owner's pocket), created_at.
- `Outlet`: id, game_id, name, kind, cash, opened_day, rent_per_day. Cash is per outlet.
  Second outlet opens at stage "chain".
- `StockItem`: outlet_id, product_id (catalog key), quantity, sell_price.
- `Day`: game_id, day_number, customers, revenue, purchases, expenses, profit (stored for the report).
- `Operation` (journal header, append-only): game_id, outlet_id, day_number,
  type (delivery/sale/rent/salary/withdrawal/upgrade), source (manual/auto),
  amount (signed cash change), cash_before, cash_after, note, created_at.
- `OperationLine`: operation_id, product_id, quantity (signed stock change), unit_price,
  amount, stock_before, stock_after. One delivery or receipt can hold several products.
  Invariants for tests: cash == start cash + sum(amount) per outlet;
  stock == sum(line.quantity) per outlet+product.
- `GameEvent` (event feed): game_id, outlet_id, day_number, kind (automation/stage/warning/...), message.
- `AdaptationParams`: per outlet+product: player rule (reorder_point, order_qty, enabled, adaptive),
  forecast (level, alpha), safety_stock, manual-override weight.
  Initial values kept in code, so "reset" = restore them.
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
- Change rules must say: the stage transition is automatic at the end of the day once both goals
  (revenue and cash) are met, there is no button; the feed shows a "🎉 Новая стадия" event.

## AI chat history
- Work in 1-2 Claude Code sessions; export with `/export` at the end.
- Remove keys/personal data; note any missing parts honestly.

## Schedule
- Day 1: skeleton (FastAPI, models, templates, CSS) + engine (day, sales, accounting) + unit tests
  + simple UI with event log.
- Day 2 morning: adaptation, "Why" panel, reset, demo button, 2-3 integration tests.
- Day 2 evening: one-command run (Docker Compose / uv), optional Render deploy, README, screenshots,
  chat export, submit via the CF form.

## Work split
- Skeleton, templates, CSS: Claude writes them ("just do it").
- `app/game/` logic (demand, forecast, reorder, adaptation): I write it or review every line,
  because the code defense will ask about it.

## Out of scope
Auth, Alembic, product table, separate automation-rules table, fancy graphics,
more than 5 products. Clarity beats beauty.

## Hygiene
Small commits with clear messages from the start.
