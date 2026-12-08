"""Starting values. "Reset adaptation" restores the adaptation values from here,
so the initial parameters never need to be stored in the database."""

START_CASH = 500_000  # 5 000 ₽ in kopecks
KIOSK_RENT_PER_DAY = 30_000  # 300 ₽

# Initial adaptation parameters (per outlet + product).
INITIAL_ALPHA = 0.3  # exponential smoothing weight of the newest day
INITIAL_SAFETY_STOCK = 2.0  # extra units the auto-order keeps on top of the forecast
INITIAL_OVERRIDE_WEIGHT = 0.3  # how far a manual purchase pulls the auto-order quantity (0..1)
INITIAL_ERROR_AVG = 0.25  # neutral start for the smoothed forecast error (between the alpha thresholds)
