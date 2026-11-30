"""Loads the repo-root .env into the environment at start-up, if it exists.

Values already set in the environment win. No extra dependency needed.
"""
import os
from pathlib import Path


def load_env() -> None:
    path = Path(__file__).resolve().parents[3] / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.split("#", 1)[0].strip())
