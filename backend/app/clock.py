"""One clock for the app. In demo mode the date is fixed to BEONTRACK_TODAY (the demo is set on Monday 21 December 2026)
and the time of day is real, so new links, evidence and audit entries line up with the seeded demo calendar."""
from datetime import datetime

from .config import settings


def now() -> datetime:
    real = datetime.utcnow()
    s = settings()
    return datetime.combine(s.today, real.time()) if s.demo_mode else real
