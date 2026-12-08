---
name: adaptation-rule
description: Add or change an adaptation rule (forecast alpha, safety stock, reorder point/quantity, manual-purchase weighting). Use whenever a task touches app/game/adaptation.py, AdaptationParams or AdaptationLog.
---

# Adding an adaptation rule

Every rule follows the same shape, so the reviewer can read them as a set.

## 1. Define the rule (write it down before coding)
- **Signal**: what data triggers it (stock-out, leftovers, forecast error, manual purchase). Add to the signal enum if new.
- **Parameter**: which `AdaptationParams` field changes.
- **Direction and step**: up/down, by how much. Max ±20% per day per product.
- **Bounds**: min/max for the parameter (alpha in [0.1, 0.6]; stock values never below the initial minimum).
- **No signal = no change.**

## 2. Implement
- One pure function in `app/game/adaptation.py`: `(params, day_facts) -> (new_params, list[Change])`.
  No DB, no FastAPI, no randomness.
- `Change` carries: product, param, old, new, signal, reason.
- Reason is human-readable Russian with numbers, e.g.
  «Вода: порог 8 → 10, закончилась 2 дня подряд (дефицит)».
- Initial values stay in code (`catalog.py` / defaults), so reset = restore them.
- `game_service.py` writes one `AdaptationLog` row per `Change`.

## 3. Test (`tests/unit/test_adaptation.py`)
- Signal present → parameter moves in the right direction by the expected step.
- No signal → parameter unchanged, no `Change`.
- Bounds hold after many days of the same signal.
- Same seed → same adaptation history.
- Reset restores initial values (once per project, keep it green).

## 4. Document
- Add a row to README "Adaptation signals" / "Change rules": signal → parameter → step → bounds.

## 5. Report
- Formula in plain words + one numeric example, in the step report.
