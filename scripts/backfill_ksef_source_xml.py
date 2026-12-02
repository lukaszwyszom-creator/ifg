#!/usr/bin/env python3
"""CLI backfillu XML źródłowego KSeF. Nie importuje księgowości."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.ksef_source_backfill import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
