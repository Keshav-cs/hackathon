"""Structured JSON logs (Cloud Logging reads `severity` and `message`). Never pass secrets here."""
from __future__ import annotations

import json
import logging
import sys
import time

_logger = logging.getLogger("rta")
if not _logger.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_h)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False

_REDACT = {"token", "api_key", "gemini_api_key", "secret", "authorization", "x-rta-token"}


def log(event: str, severity: str = "INFO", **fields) -> None:
    rec = {"severity": severity, "message": event, "ts": round(time.time(), 3)}
    for k, v in fields.items():
        rec[k] = "[redacted]" if k.lower() in _REDACT else v
    _logger.log(getattr(logging, severity, logging.INFO), json.dumps(rec, ensure_ascii=False, default=str))
