"""Specialist agents for the split turn engine (TURN_ENGINE=split)."""
from __future__ import annotations

import contextvars

# Name of the agent whose model call is in flight ("router", "fields", "compliance", "stage"). Read by tracing code
# (the stt-demo debug page) and by tests that stub the model; it has no effect on behaviour.
CURRENT_AGENT: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_agent", default=None)
