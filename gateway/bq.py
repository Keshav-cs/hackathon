"""Minimal BigQuery client over REST, for the ops page. No new dependency: google-auth and requests are already locked.

Only the fixed queries in gateway/ops.py are ever sent (nothing a caller types reaches the SQL), every query carries a byte
cap, and the service account is only granted read access to the analytics dataset plus permission to run jobs.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import threading
from typing import Any

SCOPE = "https://www.googleapis.com/auth/bigquery"
API = "https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries"


class BigQueryError(Exception):
    """A BigQuery request failed. `kind` is "not_found" when a table, view or column is missing, else "error"."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


def _cast(bq_type: str, v: Any) -> Any:
    if v is None:
        return None
    if bq_type in ("INTEGER", "INT64"):
        return int(v)
    if bq_type in ("FLOAT", "FLOAT64", "NUMERIC", "BIGNUMERIC"):
        return float(v)
    if bq_type in ("BOOLEAN", "BOOL"):
        return v is True or v == "true"
    if bq_type == "TIMESTAMP":
        return dt.datetime.fromtimestamp(float(v), dt.timezone.utc).isoformat(timespec="seconds")
    return v


def parse_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """BigQuery's {schema, rows:[{f:[{v}]}]} response as a list of plain dicts with real numbers and ISO timestamps."""
    fields = (data.get("schema") or {}).get("fields") or []
    out = []
    for row in data.get("rows") or []:
        out.append({f["name"]: _cast(f["type"], cell.get("v")) for f, cell in zip(fields, row["f"])})
    return out


class BigQueryRest:
    def __init__(self, project: str, location: str, *, max_bytes: int = 100_000_000, session: Any = None):
        self.project, self.location, self.max_bytes = project, location, max_bytes
        self._session, self._lock = session, threading.Lock()

    def _get_session(self):
        with self._lock:
            if self._session is None:
                import google.auth
                from google.auth.transport.requests import AuthorizedSession

                creds, _ = google.auth.default(scopes=[SCOPE])
                self._session = AuthorizedSession(creds)
            return self._session

    def _run(self, sql: str, params: dict[str, int] | None, timeout_s: float) -> list[dict[str, Any]]:
        body = {
            "query": sql, "useLegacySql": False, "location": self.location, "maximumBytesBilled": str(self.max_bytes),
            "timeoutMs": int(timeout_s * 1000), "parameterMode": "NAMED",
            "queryParameters": [{"name": k, "parameterType": {"type": "INT64"}, "parameterValue": {"value": str(v)}}
                                for k, v in (params or {}).items()],
        }
        try:
            r = self._get_session().post(API.format(project=self.project), json=body, timeout=timeout_s + 5)
        except Exception as e:  # noqa: BLE001 - network or credential problems
            raise BigQueryError(f"{type(e).__name__}: {str(e)[:120]}") from e
        if r.status_code != 200:
            try:
                msg = r.json().get("error", {}).get("message", "")
            except ValueError:
                msg = r.text
            low = msg.lower()
            kind = "not_found" if r.status_code == 404 or "not found" in low or "unrecognized name" in low else "error"
            raise BigQueryError(f"HTTP {r.status_code}: {' '.join(msg.split())[:160]}", kind)
        data = r.json()
        if not data.get("jobComplete"):
            raise BigQueryError("query did not finish in time")
        return parse_rows(data)

    async def query(self, sql: str, params: dict[str, int] | None = None, timeout_s: float = 20.0) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._run, sql, params, timeout_s)
