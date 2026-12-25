"""CLI wrapper: python scripts/run_eval.py [options]

Uses .venv in development. Run from the repo root.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.eval.runner import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
