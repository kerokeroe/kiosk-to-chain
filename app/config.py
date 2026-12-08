"""Settings from environment variables, with defaults that work out of the box."""

import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/game.db")

# Seed of the demo game created on an empty database. Fixed, so a wiped disk
# (e.g. Render free tier restart) always brings back the same demo.
DEMO_SEED = int(os.getenv("DEMO_SEED", "42"))
