"""TMS HTTP client: reads with retries, writes with idempotency and read-back.

Rules:
- 30 requests per minute per key (shared limiter).
- Reads retry up to 3 times on 5xx, timeout, 429 with backoff 0.5, 1, 2s.
- Writes use the SAME idempotency key on every retry, max 3 attempts,
  45s deadline. After a timeout or 5xx the client reads the shipment back.
  A write is "confirmed" only when the read-back shows the change.
- Never log the API key, request body, or raw response with PII.
"""

from __future__ import annotations

import logging
import random
import time
import uuid

import httpx

from app.config import get_settings
from app.policy.pii import safe_json_snippet
from app.tms.errors import (
    TmsError,
    TmsNotFound,
    TmsServerError,
    TmsUnavailable,
    TmsValidationError,
)
from app.tms.ratelimit import RATE_LIMIT_PER_MINUTE, RateLimiter, get_limiter

logger = logging.getLogger(__name__)

READ_MAX_RETRIES = 3
WRITE_MAX_ATTEMPTS = 3
WRITE_DEADLINE_SECONDS = 45.0
BACKOFF_SECONDS = (0.5, 1.0, 2.0)
MAX_RETRY_AFTER = 60.0
_RTO_STATUSES = {"RTO", "RTO_MARKED", "RTO_INITIATED", "RETURN_TO_ORIGIN"}


class NdrPage(dict):
    """{"items": [...], "page": int, "next_page": int | None} with attr access."""

    def __init__(self, items, page, next_page):
        super().__init__(items=list(items), page=int(page), next_page=next_page)

    @property
    def items(self):
        # "items" is also a dict method, so expose it as a property.
        return self["items"]

    def __getattr__(self, name):
        if name in ("items", "page", "next_page"):
            return self.get(name)
        raise AttributeError(name)


class TmsWriteResult(dict):
    """Contract keys plus safe response/readback for the action executor."""

    def __init__(
        self,
        status: str,
        *,
        http_status: int | None = None,
        detail: str = "",
        idempotency_key: str = "",
        response=None,
        readback=None,
        attempts: int = 0,
    ):
        super().__init__(
            ok=status == "confirmed",
            status=status,
            http_status=http_status,
            detail=detail,
            idempotency_key=idempotency_key,
            response=response,
            readback=readback,
            attempts=attempts,
        )


def _norm(value) -> str:
    return " ".join(str(value or "").split()).strip(" .!?,;").lower()


def _safe_error_detail(resp: httpx.Response) -> str:
    """Small safe error message from a TMS error body. Never raw PII."""
    try:
        data = resp.json()
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            code = str(err.get("code") or "error")[:40]
            message = str(err.get("message") or "")[:120]
            return f"{code}: {message}" if message else code
    except Exception:
        pass
    return f"http_{resp.status_code}"


def _retry_after_seconds(resp: httpx.Response) -> float:
    raw = resp.headers.get("Retry-After")
    try:
        value = float(raw) if raw is not None else 2.0
    except (TypeError, ValueError):
        value = 2.0
    return max(0.0, min(value, MAX_RETRY_AFTER))


# ------------------------------------------------------------ read-back signals


def _reattempt_applied(shipment: dict, body: dict) -> bool:
    na = shipment.get("next_attempt") or {}
    return (
        str(na.get("date")) == str(body.get("date"))
        and str(na.get("slot") or "").lower() == str(body.get("slot") or "").lower()
    )


def _address_applied(shipment: dict, body: dict) -> bool:
    addr = shipment.get("address") or {}
    return (
        str(addr.get("pincode")) == str(body.get("pincode"))
        and _norm(addr.get("line1")) == _norm(body.get("line1"))
    )


def _prepaid_applied(shipment: dict, body: dict) -> bool:
    return str(shipment.get("payment_mode") or "").lower() == "prepaid"


def _rto_applied(shipment: dict, body: dict) -> bool:
    if str(shipment.get("status") or "").upper() in _RTO_STATUSES:
        return True
    for event in shipment.get("timeline") or []:
        if isinstance(event, dict) and "RTO" in str(event.get("event") or "").upper():
            return True
    return False


def _opt_out_applied(shipment: dict, body: dict) -> bool:
    return bool(shipment.get("opted_out"))


class TmsClient:
    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        rate_limiter=None,
        *,
        transport=None,
        sleep_fn=time.sleep,
        time_fn=time.monotonic,
    ):
        settings = get_settings()
        self.api_key = api_key or ""
        self.base_url = (base_url or settings.TMS_BASE_URL).rstrip("/")
        self.sleep_fn = sleep_fn
        self.time_fn = time_fn
        self.limiter = rate_limiter or get_limiter(
            self.api_key, settings.RATE_LIMIT_PER_MINUTE or RATE_LIMIT_PER_MINUTE
        )
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0),
            transport=transport,
        )

    # ------------------------------------------------------------ helpers

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def _auth_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

    def _sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.sleep_fn(seconds)

    def _jitter(self) -> float:
        return random.uniform(0.0, 0.3)

    def _log_attempt(self, method, path_template, attempt, status, elapsed_ms, outcome):
        logger.info(
            "tms %s %s attempt=%d status=%s elapsed_ms=%d outcome=%s",
            method,
            path_template,
            attempt,
            status,
            int(elapsed_ms),
            outcome,
        )

    def _read(self, method: str, path: str, *, params=None, json_body=None, path_template=None):
        """GET (or config POST) with bounded retries. Raises TmsError subclasses."""
        template = path_template or path
        attempts = READ_MAX_RETRIES + 1
        last_status = None
        last_error = "no response"
        headers = self._auth_headers()
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(1, attempts + 1):
            self.limiter.wait()
            t0 = time.perf_counter()
            try:
                resp = self._client.request(
                    method, path, params=params, json=json_body, headers=headers
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self._log_attempt(method, template, attempt, "error", (time.perf_counter() - t0) * 1000, type(exc).__name__)
                last_error = type(exc).__name__
                if attempt < attempts:
                    self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)] + self._jitter())
                    continue
                break

            elapsed = (time.perf_counter() - t0) * 1000
            status = resp.status_code
            last_status = status

            if 200 <= status < 300:
                self._log_attempt(method, template, attempt, status, elapsed, "ok")
                try:
                    return resp.json()
                except Exception:
                    raise TmsUnavailable("invalid json from tms")

            if status == 429:
                retry_after = _retry_after_seconds(resp)
                self.limiter.on_429(retry_after)
                self._log_attempt(method, template, attempt, status, elapsed, "rate_limited")
                if attempt < attempts:
                    self._sleep(retry_after)
                    continue
                break

            if 500 <= status < 600:
                self._log_attempt(method, template, attempt, status, elapsed, "server_error")
                if attempt < attempts:
                    self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)] + self._jitter())
                    continue
                break

            if status == 404:
                self._log_attempt(method, template, attempt, status, elapsed, "not_found")
                raise TmsNotFound(_safe_error_detail(resp))

            # 400, 401, 403, 422 and other 4xx: no retry.
            self._log_attempt(method, template, attempt, status, elapsed, "validation")
            raise TmsValidationError(status, _safe_error_detail(resp))

        if last_status is not None and 500 <= last_status < 600:
            raise TmsServerError(last_status, "read failed after retries")
        raise TmsUnavailable(f"read failed after retries: {last_error}")

    # ------------------------------------------------------------ reads

    def list_ndr(self, status="open", page=1, per_page=50, awb=None) -> NdrPage:
        params = {
            "status": status,
            "page": max(1, int(page)),
            "per_page": max(1, min(int(per_page), 50)),
        }
        if awb:
            params["awb"] = awb
        data = self._read(
            "GET",
            "/v1/ndr",
            params=params,
            path_template="/v1/ndr",
        )
        items = data.get("data") or []
        next_page = data.get("next_page")
        return NdrPage(items=items, page=data.get("page", params["page"]), next_page=next_page)

    def get_shipment(self, awb: str) -> dict:
        return self._read(
            "GET",
            f"/v1/shipments/{awb}",
            path_template="/v1/shipments/{awb}",
        )

    def check_pincode(self, pincode: str) -> dict:
        data = self._read(
            "GET",
            f"/v1/pincodes/{pincode}",
            path_template="/v1/pincodes/{pincode}",
        )
        out = dict(data) if isinstance(data, dict) else {}
        out["serviceable"] = bool(out.get("serviceable"))
        return out

    def register_webhook(self, url: str) -> dict:
        return self._read(
            "POST",
            "/v1/webhooks",
            json_body={"url": url},
            path_template="/v1/webhooks",
        )

    # ------------------------------------------------------------ writes

    def _try_readback(self, awb: str) -> dict | None:
        try:
            return self.get_shipment(awb)
        except TmsError:
            return None

    def _write(
        self,
        awb: str,
        suffix: str,
        body: dict,
        check,
        idempotency_key: str | None,
    ) -> TmsWriteResult:
        key = idempotency_key or f"{awb}:{suffix}:{uuid.uuid4().hex}"
        path = f"/v1/shipments/{awb}/{suffix}"
        template = f"/v1/shipments/{{awb}}/{suffix}"
        deadline = self.time_fn() + WRITE_DEADLINE_SECONDS
        headers = {
            **self._auth_headers(),
            "Content-Type": "application/json",
            "Idempotency-Key": key,
        }
        last_detail = "no attempt"
        attempts_made = 0

        for attempt in range(1, WRITE_MAX_ATTEMPTS + 1):
            if self.time_fn() >= deadline:
                return TmsWriteResult(
                    "needs_check",
                    detail="deadline",
                    idempotency_key=key,
                    attempts=attempts_made,
                )
            self.limiter.wait()
            if self.time_fn() >= deadline:
                return TmsWriteResult(
                    "needs_check",
                    detail="deadline",
                    idempotency_key=key,
                    attempts=attempts_made,
                )
            attempts_made = attempt
            t0 = time.perf_counter()
            try:
                resp = self._client.post(path, json=body, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                self._log_attempt("POST", template, attempt, "error", (time.perf_counter() - t0) * 1000, type(exc).__name__)
                last_detail = type(exc).__name__
                # Lost response: read back before retrying with the same key.
                rb = self._try_readback(awb)
                if rb is not None and check(rb, body):
                    return TmsWriteResult(
                        "confirmed",
                        http_status=None,
                        detail="readback_confirmed",
                        idempotency_key=key,
                        response=None,
                        readback=safe_json_snippet(rb),
                        attempts=attempts_made,
                    )
                if attempt < WRITE_MAX_ATTEMPTS:
                    self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)])
                    continue
                break

            elapsed = (time.perf_counter() - t0) * 1000
            status = resp.status_code

            if 200 <= status < 300:
                self._log_attempt("POST", template, attempt, status, elapsed, "ok")
                try:
                    data = resp.json()
                except Exception:
                    data = {}
                # Confirm by read-back (hard rule 5).
                rb = self._try_readback(awb)
                if rb is not None and check(rb, body):
                    return TmsWriteResult(
                        "confirmed",
                        http_status=status,
                        detail="confirmed",
                        idempotency_key=key,
                        response=safe_json_snippet(data),
                        readback=safe_json_snippet(rb),
                        attempts=attempts_made,
                    )
                last_detail = "readback_unclear"
                if attempt < WRITE_MAX_ATTEMPTS:
                    self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)])
                    continue
                break

            if status == 429:
                retry_after = _retry_after_seconds(resp)
                self.limiter.on_429(retry_after)
                self._log_attempt("POST", template, attempt, status, elapsed, "rate_limited")
                last_detail = "rate_limited"
                if attempt < WRITE_MAX_ATTEMPTS and self.time_fn() + retry_after < deadline:
                    self._sleep(retry_after)
                    continue
                break

            if 400 <= status < 500:
                detail = _safe_error_detail(resp)
                self._log_attempt("POST", template, attempt, status, elapsed, "validation")
                return TmsWriteResult(
                    "failed",
                    http_status=status,
                    detail=detail,
                    idempotency_key=key,
                    attempts=attempts_made,
                )

            # 5xx: the write may have landed. Read back before retrying.
            self._log_attempt("POST", template, attempt, status, elapsed, "server_error")
            last_detail = f"server_{status}"
            rb = self._try_readback(awb)
            if rb is not None and check(rb, body):
                return TmsWriteResult(
                    "confirmed",
                    http_status=status,
                    detail="readback_confirmed",
                    idempotency_key=key,
                    response=None,
                    readback=safe_json_snippet(rb),
                    attempts=attempts_made,
                )
            if attempt < WRITE_MAX_ATTEMPTS:
                self._sleep(BACKOFF_SECONDS[min(attempt - 1, len(BACKOFF_SECONDS) - 1)])
                continue
            break

        return TmsWriteResult(
            "needs_check",
            detail=last_detail,
            idempotency_key=key,
            attempts=attempts_made,
        )

    def schedule_reattempt(
        self, awb, date, slot, note="", *, idempotency_key: str | None = None
    ) -> TmsWriteResult:
        body = {"date": date, "slot": slot, "note": note or ""}
        return self._write(awb, "reattempt", body, _reattempt_applied, idempotency_key)

    def update_address(
        self, awb, line1, landmark, city, pincode, *, idempotency_key: str | None = None
    ) -> TmsWriteResult:
        body = {
            "line1": line1,
            "landmark": landmark,
            "city": city,
            "pincode": pincode,
        }
        return self._write(awb, "address", body, _address_applied, idempotency_key)

    def change_payment_mode(
        self, awb, mode="prepaid", *, idempotency_key: str | None = None
    ) -> TmsWriteResult:
        return self._write(
            awb, "payment-mode", {"mode": mode}, _prepaid_applied, idempotency_key
        )

    def mark_rto(self, awb, reason, *, idempotency_key: str | None = None) -> TmsWriteResult:
        return self._write(
            awb, "rto", {"reason": reason}, _rto_applied, idempotency_key
        )

    def opt_out(self, awb, *, idempotency_key: str | None = None) -> TmsWriteResult:
        return self._write(awb, "opt-out", {}, _opt_out_applied, idempotency_key)
