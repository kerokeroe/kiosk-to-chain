"""Starting values. "Reset adaptation" restores the adaptation values from here,
so the initial parameters never need to be stored in the database."""

START_CASH = 500_000  # 5 000 ₽ in kopecks
KIOSK_RENT_PER_DAY = 30_000  # 300 ₽

# Initial adaptation parameters (per outlet + product).
INITIAL_ALPHA = 0.3  # exponential smoothing weight of the newest day
INITIAL_SAFETY_STOCK = 0.0  # extra units the auto-order keeps on top of the forecast
INITIAL_OVERRIDE_WEIGHT = 0.0  # 0 = trust the rule, 1 = copy the player's manual orders
