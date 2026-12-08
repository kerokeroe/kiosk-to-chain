# kiosk-to-chain

Test task for a job application (case 5 "От ларька до торговой сети"). Deadline: submit by 2026-12-10.
Source of truth for scope, stack, data model and schedule: PLAN.md. Read it at the start of every session.

## Mode (overrides the global teaching rules for this project)
- Deadline first. No quiz questions, no term definitions, no "you write, I hint".
- Skeleton, config, models, templates, CSS, README, CI: write them directly, without asking first.
- `app/game/` logic (demand, forecast, reorder, adaptation, progression): write it, then give a short
  explanation (3-5 lines) of the formulas and why, so the owner can defend the code in a demo.
- Ask only when a decision changes scope or the reviewer-visible behaviour.
- After each step, report to the owner in Russian, short and plain (no jargon dumps):
  1) что сделано (1-2 строки), 2) какие файлы и зачем, 3) как проверить самой (команда или что нажать),
  4) что дальше. For `app/game/` also: формула простыми словами + пример с числами.
- Commit after each working step (tests green), small commits, Conventional Commits style
  (feat:, fix:, test:, docs:, chore:). Push to origin right after each commit
  (owner's standing OK). Never force-push, except the one-time trailer clean-up before the first push.
- Commit messages: no "Co-Authored-By" or "Generated with Claude" lines. Author = the owner's git config.

## Rules
- `app/game/` stays pure: no FastAPI, SQLAlchemy or I/O imports. Randomness only via a passed-in seeded RNG.
- Money is integer kopecks, never float.
- Every change to `app/game/` comes with unit tests in `tests/unit/`.
- `Operation` is append-only; invariant: cash == start cash + sum(amount).
- Every adaptation change writes an `AdaptationLog` row with signal + human-readable reason.
- Keep scope inside PLAN.md "Out of scope". If something is cut, note it in README "Limitations".
- No secrets, keys or personal data in the repo (the AI chat history is submitted too).

## Commands
- Run: `uv run uvicorn app.main:app --reload`
- Tests: `uv run pytest` (unit only: `uv run pytest tests/unit -q`)
