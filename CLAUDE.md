# kiosk-to-chain: instructions for AI coding agents

Prototype for case 5 "От ларька до торговой сети": a shop game with accounting and adaptive automation.
Scope, stack, data model and schedule: PLAN.md. Read it at the start of every session.

## Workflow
- Infrastructure (config, models, templates, CSS, CI, README): implement directly.
- Domain logic in `app/game/` (demand, forecast, reorder, adaptation, progression): implement, then explain
  the formulas in plain words with a numeric example, so every rule is easy to review.
- Ask before decisions that change scope or reviewer-visible behaviour.
- After each step, report in Russian, short and plain:
  1) что сделано, 2) какие файлы и зачем, 3) как проверить (команда или что нажать), 4) что дальше.
- Commit after each working step with tests green. Small commits, Conventional Commits
  (feat:, fix:, test:, docs:, chore:). Subject + body only, no trailers.
- Push to origin after each commit. Never force-push.

## Code rules
- `app/game/` stays pure: no FastAPI, SQLAlchemy or I/O imports. Randomness only via a passed-in seeded RNG.
- Money is integer kopecks, never float.
- Every change to `app/game/` comes with unit tests in `tests/unit/`.
- `Operation` is append-only; invariant: cash == start cash + sum(amount).
- Every adaptation change writes an `AdaptationLog` row with signal + human-readable reason.
- Keep scope inside PLAN.md "Out of scope". Anything cut goes to README "Limitations".
- No secrets, keys or personal data in the repo.

## Commands
- Run: `uv run uvicorn app.main:app --reload`
- Tests: `uv run pytest` (unit only: `uv run pytest tests/unit -q`)
