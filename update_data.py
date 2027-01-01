#!/usr/bin/env python3
"""Command-line entry point for the Dukascopy XAUUSD M1 data module."""

import sys
from pathlib import Path

# Support direct execution from a fresh checkout without requiring installation.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from strategytester.data.dukascopy import main


if __name__ == "__main__":
    raise SystemExit(main())
