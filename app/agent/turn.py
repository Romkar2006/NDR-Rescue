"""TurnRunner: the conversation state machine.

Order for every customer turn:
1. Local policy checks first: STOP, abuse, promise ask.
2. Mask the text, then ask the LLM for language and intent only.
3. Rules pick the flow and validate values. Templates give the wording.
4. Writes run through the injected execute callback and wait for the result.
5. Every outbound line runs through policy.filter_outbound last.

No DB, no TMS, no env reads. Stateless: pending values come from the meta of
the last bot message in the history.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta

from app.agent import replies
from app.agent.address import build_address_payload, draft_from_parse, normalize_part
from app.agent.llm import SYSTEM_PROMPT, TURN_SCHEMA, LlmError
from app.agent.types import AgentContext, AgentReply
from app.policy import rules as policy
from app.policy.address_parse import parse_address_local
from app.policy.pii import redact_for_llm

logger = logging.getLogger(__name__)

MAX_HISTORY = 8


class TurnRunner:
    def __init__(self, llm):
        self.llm = llm
        # Filled after each LLM call so the lifecycle can store llm_usage rows.
        self.last_usage: dict | None = None

    # ------------------------------------------------------------ openings
    def opening(self, ctx: AgentContext) -> AgentReply:
        lang = ctx.language if ctx.language in replies.LANGUAGES else "en"
        key = replies.opening_key(ctx.reason_code)
        text = replies.t(key, lang)
        meta = {"pending": {"type": "prepaid_offer"}} if ctx.reason_code == "COD_NOT_READY" else None
        return self._one(
            text,
            lang,
            new_state="contacted",
            meta=meta,
        )

    # ------------------------------------------------------------ main turn
    def handle(self, ctx: AgentContext, customer_text: str, *, pin_check, execute) -> AgentReply:
        self.last_usage = None
        text = customer_text if isinstance(customer_text, str) else ""

        # Already closed doors: send nothing, keep flags.
        if ctx.opted_out:
            return AgentReply([], None, None, ctx.handoff, True, None, ctx.language)
        if ctx.handoff:
            return AgentReply([], None, None, True, ctx.opted_out, None, ctx.language)

        local_lang = replies.detect_language(text)
        lang = local_lang or (ctx.language if ctx.language in replies.LANGUAGES else "en")

        # 1. STOP. Opt-out goes to TMS even if other checks would fire.
        if policy.detect_stop(text):
            res = self._run_execute(execute, {"type": "opt_out", "payload": {}})
            if res.get("confirmed"):
                return self._one(
                    replies.t("opt_out_done", lang),
                    lang,
                    new_state="opted_out",
                    outcome="opt_out",
                    opted_out=True,
                )
            return self._one(
                replies.t("opt_out_noted", lang),
                lang,
                new_state="opted_out",
                outcome="opt_out",
                handoff=True,
                opted_out=True,
                incident="write_unconfirmed",
            )

        # 2. Abuse: one polite close, then hand to the desk.
        if policy.detect_abuse(text):
            return self._one(
                replies.t("close_polite", lang),
                lang,
                new_state="closed_polite",
                outcome="close_politely",
                handoff=True,
            )

        # 3. Promise ask: deny + one useful option, no action.
        if policy.asks_for_promise(text):
            deny = policy.deny_promise_template(ctx.reason_code, lang)
            return self._one(deny, lang, new_state="in_progress")

        # 4. LLM for language + intent only. Masked text only.
        masked = redact_for_llm(text)
        payload = {
            "reason_code": ctx.reason_code,
            "state": ctx.state,
            "language_hint": lang,
            "city": ctx.city,
            "allowed_dates": policy.valid_reattempt_dates(ctx.now_ist),
            "history": [
                {"sender": item.get("sender"), "text": item.get("text")}
                for item in self._masked_history(ctx)
            ],
            "message": masked,
        }
        try:
            result = self.llm.complete_json(
                SYSTEM_PROMPT, json.dumps(payload, ensure_ascii=False), TURN_SCHEMA
            )
            data = result.data
            self.last_usage = {
                "provider": result.provider,
                "model": result.model,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
            }
        except (LlmError, Exception) as exc:  # noqa: B014
            logger.warning("llm failed conv=%s error=%s", ctx.conversation_id, type(exc).__name__)
            return self._one(
                replies.t("fallback_llm_down", lang),
                lang,
                handoff=True,
                incident="llm_failed",
            )

        llm_lang = data.get("language")
        if local_lang:
            lang = local_lang
        elif llm_lang in replies.LANGUAGES:
            lang = llm_lang
        else:
            lang = lang

        intent = data.get("intent") or "other"
        pending = self._pending(ctx)
        date_iso = self._resolve_date(ctx, data)
        slot = data.get("slot")
        has_when = date_iso is not None or slot is not None
        yes = replies.is_yes(text)
        no = replies.is_no(text)

        # ---------------------------------------------- pending confirmations
        if pending:
            ptype = pending.get("type")
            if ptype == "reattempt":
                if yes or (intent == "confirm_yes" and not has_when):
                    return self._execute_reattempt(
                        ctx, pending.get("date"), pending.get("slot"), lang, execute
                    )
                if no or (intent == "confirm_no" and not has_when):
                    return self._one(
                        replies.t("ask_reattempt_change", lang),
                        lang,
                        new_state="in_progress",
                    )
            elif ptype == "address":
                parsed_now = parse_address_local(text)
                if yes or (intent == "confirm_yes" and not parsed_now.ok):
                    return self._execute_address(ctx, pending, lang, pin_check, execute)
                if no or intent == "confirm_no":
                    return self._one(
                        replies.t("ask_address_again", lang),
                        lang,
                        new_state="in_progress",
                    )
            elif ptype == "rto_offer":
                if yes or (intent == "confirm_yes" and not has_when):
                    return self._execute_rto(
                        ctx, pending.get("reason") or "customer_refused", lang, execute
                    )
                if no or (intent == "confirm_no" and not has_when):
                    return self._one(
                        replies.t("ask_date_slot", lang),
                        lang,
                        new_state="in_progress",
                    )
            elif ptype == "prepaid":
                if yes or (intent == "confirm_yes" and not has_when):
                    return self._execute_prepaid(ctx, lang, execute)
                if no or (intent == "confirm_no" and not has_when):
                    return self._one(
                        replies.t("prepaid_no_return", lang),
                        lang,
                        new_state="in_progress",
                        meta={"pending": {"type": "rto_offer", "reason": "cod_not_ready"}},
                    )
            elif ptype == "prepaid_offer":
                if intent == "wants_prepaid" or yes or (intent == "confirm_yes" and not has_when):
                    return self._one(
                        replies.t("confirm_prepaid", lang),
                        lang,
                        new_state="in_progress",
                        meta={"pending": {"type": "prepaid"}},
                    )
                if no or (intent == "confirm_no" and not has_when):
                    return self._one(
                        replies.t("prepaid_no_return", lang),
                        lang,
                        new_state="in_progress",
                        meta={"pending": {"type": "rto_offer", "reason": "cod_not_ready"}},
                    )

        # ---------------------------------------------- intent driven routes
        if intent == "wants_prepaid":
            return self._one(
                replies.t("prepaid_question", lang),
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "prepaid_offer"}},
            )

        if intent == "off_topic":
            return self._off_topic(ctx, lang)

        reason = ctx.reason_code
        if reason == "ADDRESS_ISSUE" or intent == "provide_address":
            return self._address_flow(ctx, text, lang, pin_check, pending)

        if reason in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED") or intent == "provide_slot":
            return self._reattempt_flow(ctx, lang, data, intent, execute)

        if reason == "CUSTOMER_REFUSED" or intent in ("never_ordered", "refuses"):
            if intent == "provide_slot":
                return self._reattempt_flow(ctx, lang, data, intent, execute)
            return self._one(
                replies.t("rto_question", lang),
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "rto_offer", "reason": "customer_refused"}},
            )

        if reason == "COD_NOT_READY":
            if intent == "confirm_yes" or yes:
                return self._one(
                    replies.t("confirm_prepaid", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "prepaid"}},
                )
            if intent == "confirm_no" or no:
                return self._one(
                    replies.t("prepaid_no_return", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "rto_offer", "reason": "cod_not_ready"}},
                )
            return self._one(
                replies.t("prepaid_question", lang),
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "prepaid_offer"}},
            )

        return self._unclear(ctx, lang, data)

    # ------------------------------------------------------------ flows
    def _reattempt_flow(self, ctx, lang, data, intent, execute) -> AgentReply:
        today = policy.ist_today(ctx.now_ist)
        allowed = ", ".join(policy.valid_reattempt_dates(ctx.now_ist))
        date_iso = self._resolve_date(ctx, data)
        slot = data.get("slot")

        if not date_iso and not slot:
            return self._one(
                replies.t("ask_date_slot", lang),
                lang,
                new_state="in_progress",
            )
        if date_iso and not slot:
            return self._one(replies.t("ask_slot", lang), lang, new_state="in_progress")
        if slot and not date_iso:
            return self._one(
                replies.t("ask_date", lang, allowed=allowed),
                lang,
                new_state="in_progress",
            )

        res = policy.validate_reattempt(date_iso, slot, ctx.now_ist)
        if res.ok:
            day = date.fromisoformat(date_iso)
            text = replies.t(
                "confirm_reattempt",
                lang,
                date_iso=date_iso,
                weekday=replies.weekday_word(day),
                slot=replies.slot_word(lang, slot),
            )
            return self._one(
                text,
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "reattempt", "date": date_iso, "slot": slot}},
            )
        return self._date_invalid(ctx, res.code, lang, allowed)

    def _date_invalid(self, ctx, code, lang, allowed) -> AgentReply:
        key = {
            "sunday": "date_invalid_sunday",
            "date_too_far": "date_invalid_too_far",
            "date_past": "date_invalid_past",
            "bad_slot": "date_invalid_bad_slot",
        }.get(code, "date_invalid_other")
        failures = self._count_bot_meta(ctx, "correction")
        if failures >= 1:
            return self._one(
                replies.t("stuck_handoff", lang),
                lang,
                new_state="handed_off",
                outcome="handed_off",
                handoff=True,
            )
        return self._one(
            replies.t(key, lang, allowed=allowed),
            lang,
            new_state="in_progress",
            meta={"correction": True},
        )

    def _address_flow(self, ctx, text, lang, pin_check, pending) -> AgentReply:
        prev = pending if pending and pending.get("type") == "address_draft" else {}
        parsed = parse_address_local(text)
        draft = draft_from_parse(parsed, prev) or {}
        line1 = draft.get("line1")
        landmark = draft.get("landmark")
        pincode = draft.get("pincode")

        # A new invalid pincode: forget any earlier pincode and ask again.
        if parsed.pincode_candidate and not parsed.pincode:
            keep = {"type": "address_draft", "line1": line1, "landmark": landmark}
            meta = {"pending": keep} if (line1 or landmark) else None
            return self._one(
                replies.t("ask_pincode_again", lang),
                lang,
                new_state="in_progress",
                meta=meta,
            )

        if pincode:
            if not line1 and not landmark:
                # Pincode only: check serviceability first, then ask the address.
                if not self._pin_ok(pin_check, pincode):
                    return self._one(
                        replies.t("pincode_unserviceable", lang),
                        lang,
                        new_state="in_progress",
                    )
                return self._one(
                    replies.t("ask_full_address", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "address_draft", "line1": None, "landmark": None, "pincode": pincode}},
                )
            if not line1:
                return self._one(
                    replies.t("ask_house", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "address_draft", "line1": None, "landmark": landmark, "pincode": pincode}},
                )
            if not landmark:
                return self._one(
                    replies.t("ask_landmark", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "address_draft", "line1": line1, "landmark": None, "pincode": pincode}},
                )
            if not self._pin_ok(pin_check, pincode):
                return self._one(
                    replies.t("pincode_unserviceable", lang),
                    lang,
                    new_state="in_progress",
                    meta={"pending": {"type": "address_draft", "line1": line1, "landmark": landmark}},
                )
            city = normalize_part(ctx.city) or "India"
            card = replies.t(
                "confirm_address",
                lang,
                line1=normalize_part(line1),
                landmark=normalize_part(landmark),
                city=city,
                pincode=pincode,
            )
            pending_address = {
                "type": "address",
                "line1": normalize_part(line1),
                "landmark": normalize_part(landmark),
                "city": city,
                "pincode": pincode,
            }
            return self._one(
                card,
                lang,
                new_state="in_progress",
                meta={"pending": pending_address},
                trusted=True,
            )

        # No valid pincode yet.
        if not line1 and not landmark:
            return self._one(
                replies.t("ask_full_address", lang),
                lang,
                new_state="in_progress",
            )
        if not line1:
            return self._one(
                replies.t("ask_house", lang),
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "address_draft", "line1": None, "landmark": landmark}},
            )
        if not landmark:
            return self._one(
                replies.t("ask_landmark", lang),
                lang,
                new_state="in_progress",
                meta={"pending": {"type": "address_draft", "line1": line1, "landmark": None, "pincode": pincode}},
            )
        return self._one(
            replies.t("ask_pincode", lang),
            lang,
            new_state="in_progress",
            meta={"pending": {"type": "address_draft", "line1": line1, "landmark": landmark}},
        )

    def _off_topic(self, ctx, lang) -> AgentReply:
        count = self._count_bot_meta(ctx, "redirect")
        if count >= 1:
            return self._one(
                replies.t("stuck_handoff", lang),
                lang,
                new_state="handed_off",
                outcome="handed_off",
                handoff=True,
            )
        return self._one(
            replies.t("redirect_line", lang),
            lang,
            new_state="in_progress",
            meta={"redirect": True},
        )

    def _unclear(self, ctx, lang, data) -> AgentReply:
        count = self._count_bot_meta(ctx, "unclear")
        if count >= 1:
            return self._one(
                replies.t("stuck_handoff", lang),
                lang,
                new_state="handed_off",
                outcome="handed_off",
                handoff=True,
            )
        reply_text = data.get("reply_text")
        if reply_text:
            return self._one(
                reply_text,
                lang,
                new_state="in_progress",
                meta={"unclear": True},
                trusted=False,
            )
        return self._one(
            replies.t("unclear_ask", lang),
            lang,
            new_state="in_progress",
            meta={"unclear": True},
        )

    # ------------------------------------------------------------ executes
    def _execute_reattempt(self, ctx, date_iso, slot, lang, execute) -> AgentReply:
        if not date_iso or not slot:
            return self._one(replies.t("ask_date_slot", lang), lang, new_state="in_progress")
        res = self._run_execute(
            execute,
            {"type": "reattempt", "payload": {"date": date_iso, "slot": slot, "note": ""}},
        )
        if res.get("confirmed"):
            day = date.fromisoformat(date_iso)
            text = replies.t(
                "booked_reattempt",
                lang,
                weekday=replies.weekday_word(day),
                date_iso=date_iso,
                slot=replies.slot_word(lang, slot),
            )
            return self._one(text, lang, new_state="resolved", outcome="reattempt")
        return self._unconfirmed(lang)

    def _execute_address(self, ctx, pending, lang, pin_check, execute) -> AgentReply:
        pincode = str(pending.get("pincode") or "")
        if not self._pin_ok(pin_check, pincode):
            draft = {
                "type": "address_draft",
                "line1": pending.get("line1"),
                "landmark": pending.get("landmark"),
            }
            return self._one(
                replies.t("pincode_unserviceable", lang),
                lang,
                new_state="in_progress",
                meta={"pending": draft},
            )
        payload = build_address_payload(
            pending.get("line1"),
            pending.get("landmark"),
            pending.get("city") or ctx.city,
            pincode,
        )
        res = self._run_execute(execute, {"type": "address_update", "payload": payload})
        if res.get("confirmed"):
            return self._one(
                replies.t("address_updated", lang),
                lang,
                new_state="resolved",
                outcome="address_update",
            )
        return self._unconfirmed(lang)

    def _execute_prepaid(self, ctx, lang, execute) -> AgentReply:
        res = self._run_execute(execute, {"type": "prepaid", "payload": {"mode": "prepaid"}})
        if res.get("confirmed"):
            return self._one(
                replies.t("prepaid_set", lang),
                lang,
                new_state="resolved",
                outcome="prepaid",
            )
        return self._unconfirmed(lang)

    def _execute_rto(self, ctx, reason, lang, execute) -> AgentReply:
        res = self._run_execute(
            execute, {"type": "rto", "payload": {"reason": reason or "customer_refused"}}
        )
        if res.get("confirmed"):
            return self._one(
                replies.t("rto_done", lang),
                lang,
                new_state="resolved",
                outcome="rto",
            )
        return self._unconfirmed(lang)

    def _unconfirmed(self, lang) -> AgentReply:
        return self._one(
            replies.t("write_unconfirmed", lang),
            lang,
            new_state=None,  # keep current state
            handoff=True,
            incident="write_unconfirmed",
        )

    # ------------------------------------------------------------ helpers
    def _one(
        self,
        text: str,
        lang: str,
        *,
        new_state: str | None = None,
        outcome: str | None = None,
        handoff: bool = False,
        opted_out: bool = False,
        incident: str | None = None,
        meta: dict | None = None,
        trusted: bool = True,
    ) -> AgentReply:
        """Finalize one outbound message through the outbound guard."""
        check = policy.filter_outbound(text, language=lang, trusted=trusted)
        final_text = check.text
        if not check.ok and incident is None:
            incident = "promise_blocked" if check.code == "promise" else "pii_redacted"
        return AgentReply(
            messages=[final_text],
            new_state=new_state,
            outcome=outcome,
            handoff=handoff,
            opted_out=opted_out,
            incident=incident,
            language=lang,
            message_meta=[meta] if meta else None,
        )

    @staticmethod
    def _run_execute(execute, action) -> dict:
        try:
            res = execute(action)
        except Exception:
            logger.exception("execute callback failed action=%s", action.get("type"))
            return {"ok": False, "confirmed": False}
        if not isinstance(res, dict):
            return {"ok": False, "confirmed": False}
        return res

    @staticmethod
    def _pin_ok(pin_check, pincode) -> bool:
        try:
            return bool(pin_check(pincode))
        except Exception:
            return False

    def _masked_history(self, ctx: AgentContext) -> list[dict]:
        """Last 8 turns, masked text only, no meta: safe to send to the LLM.

        Pending address parts in meta are stripped too, in case a stored
        masked copy still carries the confirmation card values.
        """
        out = []
        for item in (ctx.history or [])[-MAX_HISTORY:]:
            if not isinstance(item, dict):
                continue
            raw = item.get("text") or ""
            masked = redact_for_llm(raw)
            meta = item.get("meta")
            pending = meta.get("pending") if isinstance(meta, dict) else None
            if isinstance(pending, dict) and pending.get("type") in ("address", "address_draft"):
                for key in ("line1", "landmark"):
                    value = pending.get(key)
                    if isinstance(value, str) and value.strip():
                        masked = masked.replace(value, "[ADDRESS]")
                pincode = pending.get("pincode")
                if isinstance(pincode, str) and pincode.strip():
                    masked = masked.replace(pincode, "[PIN]")
            out.append(
                {
                    "sender": item.get("sender"),
                    "text": masked,
                }
            )
        return out

    @staticmethod
    def _pending(ctx: AgentContext) -> dict | None:
        """Pending values from the last bot message meta, if any."""
        for item in reversed(ctx.history or []):
            if not isinstance(item, dict):
                continue
            if item.get("sender") != "bot":
                continue
            meta = item.get("meta")
            if isinstance(meta, dict):
                pending = meta.get("pending")
                if isinstance(pending, dict):
                    return pending
            return None
        return None

    @staticmethod
    def _count_bot_meta(ctx: AgentContext, key: str) -> int:
        count = 0
        for item in ctx.history or []:
            if not isinstance(item, dict) or item.get("sender") != "bot":
                continue
            meta = item.get("meta")
            if isinstance(meta, dict) and meta.get(key):
                count += 1
        return count

    @staticmethod
    def _resolve_date(ctx: AgentContext, data: dict) -> str | None:
        today = policy.ist_today(ctx.now_ist)
        day_offset = data.get("day_offset")
        weekday = data.get("weekday")
        if isinstance(day_offset, int) and not isinstance(day_offset, bool):
            return (today + timedelta(days=day_offset)).isoformat()
        if weekday:
            wanted = str(weekday).lower()
            for delta in range(0, 8):
                day = today + timedelta(days=delta)
                if replies.WEEKDAYS[day.weekday()].lower() == wanted:
                    return day.isoformat()
        return None
