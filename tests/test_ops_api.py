"""The /api/ops/summary endpoint, the BigQuery REST client and the fixed queries. No network: BigQuery is faked."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from gateway import bq, main, ops
from gateway.bq import BigQueryError, BigQueryRest, parse_rows
from gateway.config import get_settings


class FakeBQ:
    """Answers each fixed query by its first word of intent; records every query."""

    def __init__(self, fail=None):
        self.sent, self.fail = [], fail or {}

    async def query(self, sql, params=None, timeout_s=20.0):
        self.sent.append((sql, params))
        for key, exc in self.fail.items():
            if key in sql:
                raise exc
        if "v_ops_llm_calls WHERE" in sql and "COUNT(*) AS calls, COUNTIF(llm_status = 'ok') AS ok" in sql:
            return [{"calls": 20, "ok": 17, "failed": 3, "rate_limited": 2, "deadline_cancelled": 1, "invalid_output": 0,
                     "truncated": 1, "p50_ms": 600, "p95_ms": 1500, "p99_ms": 2200, "prompt_tokens": 9000,
                     "cached_tokens": 1000, "output_tokens": 500}]
        if "GROUP BY service, model, purpose" in sql:
            return [{"service": "rta-gateway", "model": "gemini-3.5-flash-lite", "purpose": "router", "calls": 20, "success_pct": 85.0, "rate_limited": 2,
                     "deadline_cancelled": 1, "invalid_output": 0, "other_errors": 0, "truncated": 1, "p50_ms": 600, "p95_ms": 1500}]
        if "v_qa_scores" in sql:
            return [{"scored": 3, "avg_score": 71.5, "fatal_fails": 1, "avg_scoring_sec": 41.2}]
        if "v_ops_qa_pipeline" in sql:
            return [{"stage": "scoring", "done": 3, "failed": 0, "avg_sec": 41.2}]
        if "v_ops_qa_received" in sql:
            return [{"received": 4}]
        if "SUM(opens)" in sql or "SUM(saves)" in sql:
            return [{"opens": 3, "errors": 1}] if "opens" in sql else [{"saves": 2, "sent_to_qa": 2}]
        return []


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    ops._cache.clear(); ops._locks.clear(); ops.limiter.hits.clear()
    monkeypatch.setattr(ops, "_client", None)
    get_settings.cache_clear()
    monkeypatch.setenv("RTA_DEMO_PASSCODE", "ops-pass-123")
    monkeypatch.delenv("OPS_ENABLED", raising=False)
    yield
    get_settings.cache_clear()


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c


H = {"x-demo-passcode": "ops-pass-123"}


def test_endpoint_is_off_without_a_passcode_or_when_disabled(client, monkeypatch):
    monkeypatch.delenv("RTA_DEMO_PASSCODE"); get_settings.cache_clear()
    assert client.get("/api/ops/summary", headers=H).status_code == 404
    monkeypatch.setenv("RTA_DEMO_PASSCODE", "ops-pass-123"); monkeypatch.setenv("OPS_ENABLED", "0"); get_settings.cache_clear()
    assert client.get("/api/ops/summary", headers=H).status_code == 404


def test_endpoint_needs_the_right_passcode_in_the_header_only(client):
    assert client.get("/api/ops/summary").status_code == 401
    assert client.get("/api/ops/summary", headers={"x-demo-passcode": "nope"}).status_code == 401
    assert client.get("/api/ops/summary?passcode=ops-pass-123").status_code == 401     # a query string is not accepted


def test_unknown_window_is_rejected_before_any_query(client, monkeypatch):
    fake = FakeBQ(); monkeypatch.setattr(ops, "_client", fake)
    assert client.get("/api/ops/summary?window=1; DROP TABLE x", headers=H).status_code == 400
    assert fake.sent == []


def test_summary_returns_panels_and_never_cached_by_the_browser(client, monkeypatch):
    monkeypatch.setattr(ops, "_client", FakeBQ())
    r = client.get("/api/ops/summary?window=24h", headers=H)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["ready"] is True and d["window"] == "24h" and d["tiles"]["calls"] == 20 and d["tiles"]["rate_limited"] == 2
    assert d["models"][0]["purpose"] == "router" and d["models"][0]["service"] == "rta-gateway"
    assert d["stt"]["opens"] == 3 and d["handoff"]["sent_to_qa"] == 2
    assert d["qa"]["scored"] == 3 and d["qa"]["avg_score"] == 71.5 and d["qa_stages"][0]["stage"] == "scoring" and d["qa_received"]["received"] == 4
    assert d["failures"] == [] and "minute" in d["lag_note"] and d["dataset"] == "rta_analytics"


def test_results_are_cached_for_30_seconds_per_window(client, monkeypatch):
    fake = FakeBQ(); monkeypatch.setattr(ops, "_client", fake)
    clock = [1000.0]; monkeypatch.setattr(ops, "_now", lambda: clock[0])
    client.get("/api/ops/summary?window=1h", headers=H)
    n = len(fake.sent)
    client.get("/api/ops/summary?window=1h", headers=H)
    assert len(fake.sent) == n                              # served from cache
    client.get("/api/ops/summary?window=7d", headers=H)
    assert len(fake.sent) == 2 * n                          # another window is its own cache entry
    clock[0] += ops.CACHE_S + 1
    client.get("/api/ops/summary?window=1h", headers=H)
    assert len(fake.sent) == 3 * n                          # expired: queried again


def test_missing_views_give_a_clear_not_ready_answer_not_an_error(client, monkeypatch):
    monkeypatch.setattr(ops, "_client", FakeBQ(fail={"v_ops_llm_calls": BigQueryError("Not found: Table x", "not_found")}))
    d = client.get("/api/ops/summary", headers=H).json()
    assert d["ready"] is False and "setup_analytics.sh" in d["reason"] and "tiles" not in d


def test_one_failing_panel_does_not_hide_the_others(client, monkeypatch):
    monkeypatch.setattr(ops, "_client", FakeBQ(fail={"model_prices": BigQueryError("boom")}))
    d = client.get("/api/ops/summary", headers=H).json()
    assert d["ready"] is True and d["tiles"]["calls"] == 20 and d["cost"] == [] and "cost" in d["errors"]


def test_rate_limit_stops_a_flood(client, monkeypatch):
    monkeypatch.setattr(ops, "_client", FakeBQ())
    codes = [client.get("/api/ops/summary", headers=H).status_code for _ in range(ops.limiter.limit + 3)]
    assert codes.count(200) == ops.limiter.limit and codes[-1] == 429


def test_every_query_is_a_constant_read_only_select_with_a_window_filter():
    ds = ops.dataset()
    for window in ops.WINDOWS:
        for name, sql in ops.queries(window).items():
            flat = " ".join(sql.split())
            assert flat.upper().startswith("SELECT"), name
            assert "@hours" in flat, f"{name} has no window filter"
            assert not any(w in flat.upper() for w in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "CREATE ", "MERGE ")), name
            assert ds in flat


def test_dataset_name_must_be_a_plain_identifier(monkeypatch):
    monkeypatch.setenv("OPS_DATASET", "rta; DROP TABLE x")
    with pytest.raises(ValueError):
        ops.dataset()


# ---------------------------------------------------------------- the REST client
class FakeSession:
    def __init__(self, status=200, payload=None):
        self.calls, self.status, self.payload = [], status, payload or {}

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json, timeout))
        s, p = self.status, self.payload
        return type("R", (), {"status_code": s, "json": lambda self_: p, "text": str(p)})()


def test_parse_rows_casts_types_and_nulls():
    data = {"schema": {"fields": [{"name": "n", "type": "INTEGER"}, {"name": "f", "type": "FLOAT"}, {"name": "s", "type": "STRING"},
                                  {"name": "b", "type": "BOOLEAN"}, {"name": "t", "type": "TIMESTAMP"}]},
            "rows": [{"f": [{"v": "7"}, {"v": "1.5"}, {"v": None}, {"v": "true"}, {"v": "1.7e9"}]}]}
    assert parse_rows(data) == [{"n": 7, "f": 1.5, "s": None, "b": True, "t": "2023-11-14T22:13:20+00:00"}]


def test_rest_client_sends_a_byte_cap_named_parameters_and_the_location():
    sess = FakeSession(payload={"jobComplete": True, "schema": {"fields": [{"name": "n", "type": "INTEGER"}]}, "rows": [{"f": [{"v": "1"}]}]})
    c = BigQueryRest("proj", "asia-south1", max_bytes=5_000_000, session=sess)
    rows = asyncio.run(c.query("SELECT 1 AS n WHERE @hours > 0", {"hours": 24}))
    url, body, _ = sess.calls[0]
    assert rows == [{"n": 1}] and url.endswith("/projects/proj/queries")
    assert body["maximumBytesBilled"] == "5000000" and body["location"] == "asia-south1" and body["useLegacySql"] is False
    assert body["queryParameters"] == [{"name": "hours", "parameterType": {"type": "INT64"}, "parameterValue": {"value": "24"}}]


@pytest.mark.parametrize("status,msg,kind", [(404, "Not found: Dataset", "not_found"), (400, "Unrecognized name: http_code", "not_found"),
                                             (403, "Access Denied: bigquery.jobs.create", "error"), (400, "Query exceeded limit for bytes billed", "error")])
def test_rest_client_classifies_failures(status, msg, kind):
    c = BigQueryRest("p", "l", session=FakeSession(status=status, payload={"error": {"message": msg}}))
    with pytest.raises(BigQueryError) as e:
        asyncio.run(c.query("SELECT 1"))
    assert e.value.kind == kind and str(status) in str(e.value)
