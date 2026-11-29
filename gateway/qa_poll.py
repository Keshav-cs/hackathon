"""After a call is handed to QA, poll QA's score status and push the result to the agent screen.

Server-to-server: the QA token (X-RTA-Token) stays in the gateway. The browser only receives a qa_result
event. QA's answer is validated into EvQaResult (strings capped), and exactly one event is emitted:
done, failed, or timeout.
"""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

import httpx
from pydantic import ValidationError

from gateway.config import Settings
from gateway.obs import log
from gateway.schemas import EvQaResult

POLL_EVERY_S = 5.0
POLL_TIMEOUT_S = 120.0


async def poll_qa(
    settings: Settings,
    call_id: str,
    emit: Callable[[EvQaResult], Awaitable[None]],
    *,
    every_s: float = POLL_EVERY_S,
    timeout_s: float = POLL_TIMEOUT_S,
    http: httpx.AsyncClient | None = None,
) -> EvQaResult:
    url = f"{settings.qa_url}/api/rta/score/{call_id}"
    headers = {"X-RTA-Token": settings.qa_rta_token} if settings.qa_rta_token else {}
    own = http is None
    http = http or httpx.AsyncClient(timeout=10)
    deadline = time.monotonic() + timeout_s
    result = EvQaResult(call_id=call_id, status="timeout")
    try:
        while True:
            try:
                r = await http.get(url, headers=headers)
                if r.status_code == 200:
                    body = r.json()
                    status = body.get("status")
                    if status == "done":
                        result = EvQaResult.model_validate({**body, "call_id": call_id, "status": "done"})
                        break
                    if status == "failed":
                        result = EvQaResult(call_id=call_id, status="failed")
                        break
                elif r.status_code in (401, 403, 503):
                    log("qa_poll_rejected", "ERROR", call_id=call_id, status=r.status_code)
                    result = EvQaResult(call_id=call_id, status="failed")
                    break
            except (httpx.HTTPError, ValueError, ValidationError) as e:
                log("qa_poll_error", "WARNING", call_id=call_id, error=f"{type(e).__name__}: {str(e)[:200]}")
            if time.monotonic() + every_s > deadline:
                break
            await asyncio.sleep(every_s)
    finally:
        if own:
            await http.aclose()
    log("qa_result", call_id=call_id, status=result.status, qa_score=result.qa_score, fatal=result.fatal,
        breaches=len(result.breaches))
    await emit(result)
    return result
