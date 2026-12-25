"""Final gate before every TMS write. Pure function."""

from __future__ import annotations

from app.policy.rules import (
    GuardResult,
    validate_address_parts,
    validate_reattempt,
)

ACTION_TYPES = ("reattempt", "address_update", "prepaid", "rto", "opt_out")
MAX_NOTE_LEN = 200
MAX_REASON_LEN = 200


def _existing_types(existing_confirmed) -> set[str]:
    types: set[str] = set()
    if not existing_confirmed:
        return types
    for row in existing_confirmed:
        if isinstance(row, dict):
            t = row.get("type")
        else:
            t = getattr(row, "type", None)
        if t:
            types.add(str(t))
    return types


def validate_action(
    action_type,
    payload,
    ctx,
    *,
    pin_serviceable=None,
    existing_confirmed=None,
    now=None,
) -> GuardResult:
    """Check one TMS write. Rules run in a fixed order:

    1. unknown type
    2. opted_out blocks all except opt_out
    3. handoff / bot_paused blocks all except opt_out
    4. duplicate confirmed action of the same type
    5. per-type payload checks
    """
    # 1. unknown type
    if action_type not in ACTION_TYPES:
        return GuardResult(False, "unknown_action", f"unknown action type: {action_type!r}")

    ctx = ctx or {}
    payload = payload if isinstance(payload, dict) else {}

    # 2. opted out
    if ctx.get("opted_out") and action_type != "opt_out":
        return GuardResult(False, "opted_out", "customer opted out")
    # 3. handoff / bot paused
    if ctx.get("handoff") and action_type != "opt_out":
        return GuardResult(False, "handoff", "conversation is with the desk")
    if ctx.get("bot_paused") and action_type != "opt_out":
        return GuardResult(False, "bot_paused", "bot is paused")

    # 4. duplicate
    if action_type in _existing_types(existing_confirmed):
        return GuardResult(False, "duplicate_action", f"{action_type} already confirmed")

    # 5. per-type checks
    if action_type == "reattempt":
        note = payload.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE_LEN:
            return GuardResult(False, "bad_note", "note must be text up to 200 chars")
        res = validate_reattempt(payload.get("date"), payload.get("slot"), now)
        if not res.ok:
            return res
        return GuardResult(True, "ok", "")

    if action_type == "address_update":
        res = validate_address_parts(
            payload.get("line1"),
            payload.get("landmark"),
            payload.get("city"),
            payload.get("pincode"),
        )
        if not res.ok:
            return res
        if pin_serviceable is None:
            return GuardResult(False, "pincode_unknown", "pincode was not checked")
        if pin_serviceable is not True:
            return GuardResult(False, "pincode_unserviceable", "pincode is not serviceable")
        return GuardResult(True, "ok", "")

    if action_type == "prepaid":
        if payload.get("mode") != "prepaid":
            return GuardResult(False, "bad_prepaid_mode", "mode must be 'prepaid'")
        return GuardResult(True, "ok", "")

    if action_type == "rto":
        reason = payload.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            return GuardResult(False, "bad_reason", "reason is required")
        if len(reason.strip()) > MAX_REASON_LEN:
            return GuardResult(False, "bad_reason", "reason is longer than 200 chars")
        return GuardResult(True, "ok", "")

    if action_type == "opt_out":
        return GuardResult(True, "ok", "")

    return GuardResult(False, "unknown_action", f"unknown action type: {action_type!r}")
