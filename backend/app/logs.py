"""Structured JSON logs that cannot carry transcripts, phone numbers or wages."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Only these ``extra=`` keys are ever written. A transcript, phone number or wage passed by
# mistake is dropped, because its key is not listed.
LOG_FIELDS = (
    "method", "route", "status", "duration_ms", "org_id", "user_id", "error_type", "frames",
    "check", "resource_type", "resource_id", "job", "queue", "count",
)
_PHONE = re.compile(r"(?<![\w-])\+?[0-9](?:[ -]?[0-9]){9,14}(?![\w-])")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _PHONE.sub("[redacted]", record.getMessage()),
            "request_id": request_id_var.get(),
        }
        for name in LOG_FIELDS:
            if name in record.__dict__:
                entry[name] = record.__dict__[name]
        if record.exc_info and record.exc_info[1] is not None:
            entry.update(describe_exception(record.exc_info[1]))
        return json.dumps(entry, default=str, ensure_ascii=False)


def describe_exception(exc: BaseException) -> dict[str, Any]:
    """Type and code locations only. Messages are dropped because database errors quote row
    values, for example ``Key (phone)=(+91...) already exists``."""
    frames = traceback.extract_tb(exc.__traceback__)[-12:]
    return {
        "error_type": f"{type(exc).__module__}.{type(exc).__qualname__}",
        "frames": [f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in frames],
    }


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    # Both of these write full URLs, whose query strings can hold the OAuth code.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
