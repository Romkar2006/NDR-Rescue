"""FastAPI entry point. Wiring only; logic lives in the modules.

Optional routers owned by other agents (console, webhooks, chat demo) are
included when their modules exist, so startup works from S0 onward.
"""

import importlib
import json
import logging
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import eval_hooks
from app.config import get_settings, workers_enabled
from app.db import init_db
from app.policy.pii import redact_for_log
from app.workflow.lifecycle import run_worker_loop
from app.workflow.poller import run_poll_loop

logger = logging.getLogger("dellivery.main")


class PiiFilter(logging.Filter):
    """Redact log messages and args before they reach a handler.

    Every message and arg passes app.policy.pii.redact_for_log before it
    reaches a handler. No secret or PII leaves through the logs.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_for_log(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: redact_for_log(v) for k, v in record.args.items()}
            else:
                record.args = tuple(redact_for_log(a) for a in record.args)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
                "exc": self.formatException(record.exc_info)
                if record.exc_info
                else None,
            },
            ensure_ascii=False,
        )


def setup_logging() -> None:
    settings = get_settings()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(PiiFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.LOG_LEVEL.upper())


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    init_db()
    stop_event = threading.Event()
    workers: list[threading.Thread] = []
    if workers_enabled():
        for target, name in (
            (run_worker_loop, "sweep-worker"),
            (run_poll_loop, "ndr-poller"),
        ):
            worker = threading.Thread(
                target=target,
                args=(stop_event,),
                name=name,
                daemon=True,
            )
            worker.start()
            workers.append(worker)
    logger.info("app started")
    yield
    stop_event.set()
    for worker in workers:
        worker.join(timeout=5)
    logger.info("app stopped")


app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)

app.include_router(eval_hooks.router)


def _include_optional(module_name: str) -> None:
    """Include a router owned by another agent if its module exists yet."""
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        return
    router = getattr(module, "router", None)
    if router is not None:
        app.include_router(router)


_include_optional("app.api.console")
_include_optional("app.api.webhooks")
_include_optional("app.api.chat_demo")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


_CONSOLE_DIST = Path(__file__).resolve().parent.parent / "console" / "dist"
if _CONSOLE_DIST.is_dir():
    app.mount(
        "/console",
        StaticFiles(directory=str(_CONSOLE_DIST), html=True),
        name="console",
    )
