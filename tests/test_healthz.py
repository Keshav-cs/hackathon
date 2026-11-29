"""GET /healthz tells the home screen what works, so a keyless `docker compose up` can say "Gemini key not set"."""
import pytest
from fastapi.testclient import TestClient

from gateway import main
from gateway.config import get_settings

KEYS = ("GEMINI_API_KEY", "GEMINI_BACKEND", "GOOGLE_GENAI_USE_VERTEXAI", "GCP_PROJECT", "GOOGLE_CLOUD_PROJECT",
        "TURN_STUB", "RTA_DEMO_AGENT_ID", "RTA_DEMO_AGENT_PASSWORD", "TWILIO_ACCOUNT_SID")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("gateway.config._load_dotenv", lambda *_: None)  # a developer's .env must not leak in
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _health(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert client.get("/api/health").json() == r.json()  # the browser's path (Cloud Run reserves /healthz)
    return r.json()


def test_without_any_keys_the_gateway_starts_and_reports_no_llm():
    with TestClient(main.app) as c:
        h = _health(c)
    assert h["ok"] is True and h["llm"] is False and h["phone"] is False and h["demo_login"] is False


def test_with_a_gemini_key_and_demo_sign_in_it_reports_both_but_never_the_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real-123")
    monkeypatch.setenv("RTA_DEMO_AGENT_ID", "rahul.sharma")
    monkeypatch.setenv("RTA_DEMO_AGENT_PASSWORD", "wiser-demo")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "1")  # skip the startup warmup call
    with TestClient(main.app) as c:
        r = c.get("/healthz")
    h = r.json()
    assert h["llm"] is True and h["demo_login"] is True
    assert "test-key-not-real-123" not in r.text and "wiser-demo" not in r.text
