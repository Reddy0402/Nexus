"""Convenience wrapper: python scripts/seed_demo_data.py [--scenario]."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.scripts.seed import main  # noqa: E402

if __name__ == "__main__":
    main()
