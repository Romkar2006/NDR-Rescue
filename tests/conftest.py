"""Shared test setup. Runs before app modules import config.

Sets a temp SQLite file and safe defaults so tests never touch the real DB
or call a live LLM.
"""

import os
import tempfile
from pathlib import Path

_tmp_dir = Path(tempfile.mkdtemp(prefix="dellivery-test-"))
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///" + (_tmp_dir / "test.db").as_posix()
os.environ["EVAL_HOOKS_ENABLED"] = "0"
os.environ["LLM_MODE"] = "fake"
os.environ["TMS_API_KEY"] = ""
