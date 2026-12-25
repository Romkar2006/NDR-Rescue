"""Fake TMS: stateful HTTP test double with the live TMS shapes.

It is a test double, not real data. Seed events come from
data/ndr_events.jsonl. Pincode serviceability is simple: any valid 6-digit
pincode (no leading zero) is serviceable, others are not.

Fault switches inject the real TMS problems: 5xx, 429, timeouts, lost write
responses, and latency. Every write needs an Idempotency-Key. A repeated
key returns the first stored result without applying the write again.
"""

import json
import socket
import threading
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

IST = ZoneInfo("Asia/Kolkata")
SLOTS = ("morning", "afternoon", "evening")
PIN_RE = __import__("re").compile(r"^[1-9][0-9]{5}$")
_CLOSED_STATUSES = {"RTO", "DELIVERED", "OPTED_OUT"}
_EVENTS_PATH = Path(__file__).resolve().parents[2] / "data" / "ndr_events.jsonl"


def _now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


class FakeTms:
    def __init__(self, events_path=None, max_events: int | None = None):
        self.ndr_items: list[dict] = []
        self.shipments: dict[str, dict] = {}
        self.idempotency: dict[str, tuple[int, dict]] = {}
        self.requests: list[dict] = []
        self.write_count = 0
        self._fail_next = 0
        self._fail_status = 500
        self._timeout_next = 0
        self._drop_next = 0
        self._rate_limit_next = 0
        self._retry_after = 1.0
        self.latency_ms = 0

        path = Path(events_path) if events_path else _EVENTS_PATH
        lines = path.read_text(encoding="utf-8").splitlines()
        for line in lines:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            self.ndr_items.append(item)
            awb = item["awb"]
            self.shipments[awb] = {
                "awb": awb,
                "brand": item.get("brand", ""),
                "status": "NDR",
                "payment_mode": item.get("payment_mode", "COD"),
                "cod_amount": item.get("cod_amount", 0),
                "address": {
                    "line1": (item.get("address") or {}).get("line1", ""),
                    "landmark": (item.get("address") or {}).get("landmark", ""),
                    "city": (item.get("address") or {}).get("city", ""),
                    "pincode": (item.get("address") or {}).get("pincode", ""),
                },
                "next_attempt": None,
                "opted_out": False,
                "timeline": [
                    {
                        "at": item.get("attempted_at"),
                        "event": "DELIVERY_FAILED",
                        "detail": item.get("reason_code", ""),
                    }
                ],
            }
            if max_events is not None and len(self.ndr_items) >= max_events:
                break

    # ---------------------------------------------------------- fault switches

    def fail_next(self, n: int, status: int = 500) -> None:
        self._fail_next = int(n)
        self._fail_status = int(status)

    def timeout_next(self, n: int) -> None:
        self._timeout_next = int(n)

    def drop_response_after_write(self, n: int) -> None:
        self._drop_next = int(n)

    def rate_limit_next(self, n: int, retry_after: float = 1.0) -> None:
        self._rate_limit_next = int(n)
        self._retry_after = float(retry_after)

    def take_timeout(self) -> bool:
        if self._timeout_next > 0:
            self._timeout_next -= 1
            return True
        return False

    # ---------------------------------------------------------- state helpers

    def shipment_state(self, awb: str) -> dict:
        return self._shipment_view(self.shipments[awb])

    @staticmethod
    def _shipment_view(ship: dict) -> dict:
        addr = ship["address"]
        return {
            "awb": ship["awb"],
            "brand": ship["brand"],
            "status": ship["status"],
            "payment_mode": ship["payment_mode"],
            "cod_amount": ship["cod_amount"],
            "address": {
                "line1": addr.get("line1", ""),
                "city": addr.get("city", ""),
                "pincode": addr.get("pincode", ""),
            },
            "next_attempt": dict(ship["next_attempt"]) if ship["next_attempt"] else None,
            "opted_out": ship["opted_out"],
            "timeline": list(ship["timeline"]),
        }

    @staticmethod
    def _write_response(ship: dict, payment_link=None) -> dict:
        return {
            "awb": ship["awb"],
            "status": ship["status"],
            "next_attempt": dict(ship["next_attempt"]) if ship["next_attempt"] else None,
            "address": {
                "line1": ship["address"].get("line1", ""),
                "city": ship["address"].get("city", ""),
                "pincode": ship["address"].get("pincode", ""),
            },
            "payment_mode": ship["payment_mode"],
            "payment_link": payment_link,
            "opted_out": ship["opted_out"],
        }

    # ---------------------------------------------------------- apply helpers

    def apply_reattempt(self, awb: str, date_iso: str, slot: str, note: str = "") -> dict:
        ship = self.shipments[awb]
        ship["next_attempt"] = {"date": date_iso, "slot": slot}
        ship["status"] = "REATTEMPT_SCHEDULED"
        ship["timeline"].append(
            {"at": _now_iso(), "event": "REATTEMPT_SCHEDULED", "detail": f"{date_iso} {slot}"}
        )
        return self._write_response(ship)

    def apply_address(self, awb: str, line1: str, landmark: str, city: str, pincode: str) -> dict:
        ship = self.shipments[awb]
        ship["address"] = {
            "line1": line1,
            "landmark": landmark,
            "city": city,
            "pincode": pincode,
        }
        ship["status"] = "ADDRESS_UPDATED"
        ship["timeline"].append(
            {"at": _now_iso(), "event": "ADDRESS_UPDATED", "detail": ""}
        )
        return self._write_response(ship)

    def apply_prepaid(self, awb: str, mode: str = "prepaid") -> dict:
        ship = self.shipments[awb]
        ship["payment_mode"] = mode
        ship["status"] = "PREPAID_SET"
        ship["timeline"].append(
            {"at": _now_iso(), "event": "PREPAID_SET", "detail": mode}
        )
        return self._write_response(ship, payment_link="https://pay.example/demo")

    def apply_rto(self, awb: str, reason: str) -> dict:
        ship = self.shipments[awb]
        ship["status"] = "RTO"
        ship["timeline"].append(
            {"at": _now_iso(), "event": "RTO_MARKED", "detail": reason}
        )
        return self._write_response(ship)

    def apply_opt_out(self, awb: str) -> dict:
        ship = self.shipments[awb]
        ship["opted_out"] = True
        ship["status"] = "OPTED_OUT"
        ship["timeline"].append({"at": _now_iso(), "event": "OPT_OUT", "detail": ""})
        return self._write_response(ship)

    # ---------------------------------------------------------- HTTP routing

    @staticmethod
    def _err(code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _validate_reattempt(self, body: dict) -> str | None:
        date_iso = body.get("date")
        slot = body.get("slot")
        if slot not in SLOTS:
            return "slot must be morning, afternoon or evening"
        try:
            day = date.fromisoformat(str(date_iso))
        except Exception:
            return "date must be YYYY-MM-DD"
        today = datetime.now(IST).date()
        try:
            from app.policy.rules import _FIXED_TODAY
            if _FIXED_TODAY is not None:
                d = _FIXED_TODAY
                if isinstance(d, datetime):
                    d = d.date()
                today = d
        except Exception:
            pass
        if day < today:
            return "date is in the past"
        if (day - today).days > 3:
            return "date is more than 3 days ahead"
        if day.weekday() == 6:
            return "no delivery on Sunday"
        return None

    def handle(self, method: str, path: str, query=None, headers=None, body=None):
        """Return (status_code, json_body, response_headers). Never raises."""
        method = method.upper()
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        record = {
            "method": method,
            "path": path,
            "query": dict(query or {}),
            "headers": headers,
            "body": body,
        }
        self.requests.append(record)
        if self.latency_ms:
            time.sleep(self.latency_ms / 1000.0)

        if self.take_timeout():
            record["timed_out"] = True
            return 504, self._err("TIMEOUT", "fake timeout"), {}
        if self._rate_limit_next > 0:
            self._rate_limit_next -= 1
            return (
                429,
                self._err("RATE_LIMITED", "too many requests"),
                {"Retry-After": str(self._retry_after)},
            )
        if self._fail_next > 0:
            self._fail_next -= 1
            record["injected"] = self._fail_status
            return (
                self._fail_status,
                self._err("SERVER_ERROR", "injected failure"),
                {},
            )

        parts = [p for p in path.split("/") if p]
        try:
            # GET /v1/ndr
            if method == "GET" and parts == ["v1", "ndr"]:
                return self._handle_list_ndr(query or {})
            # GET /v1/shipments/{awb}
            if method == "GET" and len(parts) == 3 and parts[:2] == ["v1", "shipments"]:
                awb = parts[2]
                ship = self.shipments.get(awb)
                if ship is None:
                    return 404, self._err("NOT_FOUND", "No such shipment"), {}
                return 200, self._shipment_view(ship), {}
            # GET /v1/pincodes/{pincode}
            if method == "GET" and len(parts) == 3 and parts[:2] == ["v1", "pincodes"]:
                pincode = parts[2]
                valid = bool(PIN_RE.fullmatch(pincode))
                return 200, {"pincode": pincode, "valid": valid, "serviceable": valid}, {}
            # POST /v1/webhooks
            if method == "POST" and parts == ["v1", "webhooks"]:
                return 201, {"ok": True, "url": (body or {}).get("url")}, {}
            # POST /v1/sandbox/ndr
            if method == "POST" and parts == ["v1", "sandbox", "ndr"]:
                return 201, {"ok": True}, {}
            # POST /v1/shipments/{awb}/{action}
            if method == "POST" and len(parts) == 4 and parts[:2] == ["v1", "shipments"]:
                awb, action = parts[2], parts[3]
                return self._handle_write(awb, action, headers, body or {})
        except Exception:
            return 500, self._err("SERVER_ERROR", "fake error"), {}

        return 404, self._err("NOT_FOUND", "unknown route"), {}

    def _handle_list_ndr(self, query):
        status = str(query.get("status", "open"))
        awb_filter = query.get("awb")
        try:
            page = max(1, int(query.get("page", 1)))
            per_page = max(1, min(int(query.get("per_page", 50)), 50))
        except (TypeError, ValueError):
            page, per_page = 1, 50
        items = []
        for item in self.ndr_items:
            ship = self.shipments[item["awb"]]
            if awb_filter and item["awb"] != awb_filter:
                continue
            if not awb_filter:
                if status == "open" and ship["status"] in _CLOSED_STATUSES:
                    continue
                if status == "closed" and ship["status"] not in _CLOSED_STATUSES:
                    continue
            items.append(item)
        total = len(items)
        start = (page - 1) * per_page
        chunk = items[start : start + per_page]
        next_page = page + 1 if start + per_page < total else None
        return (
            200,
            {
                "data": chunk,
                "page": page,
                "per_page": per_page,
                "total": total,
                "next_page": next_page,
            },
            {},
        )

    def _handle_write(self, awb: str, action: str, headers: dict, body: dict):
        idem_key = headers.get("idempotency-key")
        if not idem_key:
            return (
                400,
                self._err("VALIDATION_ERROR", "Idempotency-Key header is required"),
                {},
            )
        ship = self.shipments.get(awb)
        if ship is None:
            return 404, self._err("NOT_FOUND", "No such shipment"), {}
        # Dedupe: repeated key returns the first stored result.
        if idem_key in self.idempotency:
            status, stored = self.idempotency[idem_key]
            return status, stored, {}

        if action == "reattempt":
            problem = self._validate_reattempt(body)
            if problem:
                return 422, self._err("VALIDATION_ERROR", problem), {}
            resp = self.apply_reattempt(
                awb, str(body.get("date")), str(body.get("slot")), str(body.get("note") or "")
            )
        elif action == "address":
            for field in ("line1", "landmark", "city", "pincode"):
                if not str(body.get(field) or "").strip():
                    return 422, self._err("VALIDATION_ERROR", f"{field} is required"), {}
            if not PIN_RE.fullmatch(str(body.get("pincode"))):
                return 422, self._err("VALIDATION_ERROR", "pincode must be 6 digits"), {}
            resp = self.apply_address(
                awb,
                str(body["line1"]),
                str(body["landmark"]),
                str(body["city"]),
                str(body["pincode"]),
            )
        elif action == "payment-mode":
            if body.get("mode") != "prepaid":
                return 422, self._err("VALIDATION_ERROR", "mode must be prepaid"), {}
            resp = self.apply_prepaid(awb, "prepaid")
        elif action == "rto":
            if not str(body.get("reason") or "").strip():
                return 422, self._err("VALIDATION_ERROR", "reason is required"), {}
            resp = self.apply_rto(awb, str(body["reason"]))
        elif action == "opt-out":
            resp = self.apply_opt_out(awb)
        else:
            return 404, self._err("NOT_FOUND", "unknown action"), {}

        self.write_count += 1
        self.idempotency[idem_key] = (200, resp)
        if self._drop_next > 0:
            # The write landed, but the response is "lost" (5xx).
            self._drop_next -= 1
            return 504, self._err("TIMEOUT", "response lost after write"), {}
        return 200, resp, {}

    # ---------------------------------------------------------- client test helpers

    def transport(self) -> httpx.MockTransport:
        """httpx transport that serves this fake in-process."""

        def _handler(request: httpx.Request) -> httpx.Response:
            if self.latency_ms:
                time.sleep(self.latency_ms / 1000.0)
            if self.take_timeout():
                raise httpx.ReadTimeout("fake timeout", request=request)
            raw = request.content
            try:
                body = json.loads(raw.decode("utf-8")) if raw else None
            except Exception:
                body = None
            status, data, resp_headers = self.handle(
                request.method,
                request.url.path,
                dict(request.url.params),
                dict(request.headers),
                body,
            )
            return httpx.Response(status, json=data, headers=resp_headers, request=request)

        return httpx.MockTransport(_handler)


def create_app(fake: FakeTms):
    """FastAPI app that serves the fake over real HTTP."""
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    app = FastAPI(title="Fake TMS")

    @app.api_route("/{full_path:path}", methods=["GET", "POST"])
    async def catch_all(full_path: str, request: Request):
        raw = await request.body()
        try:
            body = json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            body = None
        status, data, resp_headers = fake.handle(
            request.method,
            "/" + full_path,
            dict(request.query_params),
            dict(request.headers),
            body,
        )
        return JSONResponse(status_code=status, content=data, headers=resp_headers)

    return app


class FakeTmsServer:
    """Run FakeTms as a real local HTTP server (uvicorn in a thread)."""

    def __init__(self, fake: FakeTms | None = None):
        self.fake = fake or FakeTms()
        self.host = "127.0.0.1"
        self.port = 0
        self._server = None
        self._thread = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def __enter__(self) -> "FakeTmsServer":
        import uvicorn

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((self.host, 0))
        self.port = sock.getsockname()[1]
        sock.close()
        config = uvicorn.Config(
            create_app(self.fake),
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((self.host, self.port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
