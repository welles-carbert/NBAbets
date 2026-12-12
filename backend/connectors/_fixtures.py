"""Loads sample data from backend/fixtures for offline demos and tests.

Fixture files use __TODAY__ / __TOMORROW__ placeholders so the sample slate
always lands on the current NBA date. The data is SAMPLE data, not real lines.
"""
import json
import re
from datetime import timedelta

from .. import config


def load(name: str):
    today = config.nba_today()
    text = (config.FIXTURE_DIR / name).read_text(encoding="utf-8")
    text = text.replace("__TODAY__", today.isoformat())
    text = text.replace("__TOMORROW__", (today + timedelta(days=1)).isoformat())
    text = text.replace("__TODAY_COMPACT__", today.strftime("%Y%m%d"))
    text = re.sub(r"__DAYS_AGO_(\d+)__", lambda m: (today - timedelta(days=int(m.group(1)))).isoformat(), text)
    return json.loads(text)
