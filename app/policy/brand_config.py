"""Small optional brand config. Default: every action is allowed."""

from __future__ import annotations

import json
from pathlib import Path

from app.policy.guards import ACTION_TYPES

_DEFAULTS = {action: True for action in ACTION_TYPES}


def load_brand_config(path=None) -> dict:
    """Load data/brands.json if it exists. No file = all allowed."""
    if path is None:
        path = Path(__file__).resolve().parents[2] / "data" / "brands.json"
    path = Path(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_allowed(brand, action_type, config=None) -> bool:
    if action_type not in ACTION_TYPES:
        return False
    if config is None:
        config = load_brand_config()
    brand_rules = config.get(brand) if isinstance(config, dict) else None
    if not isinstance(brand_rules, dict):
        return True
    return bool(brand_rules.get(action_type, _DEFAULTS.get(action_type, True)))
