"""POST /api/demo/login: the pre-filled demo sign-in. It mints a room like the launcher but uses its own credentials."""
import pytest
from fastapi.testclient import TestClient

from gateway import auth, main
from gateway.config import get_settings


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    main._demo_start_hits.clear()
    get_settings.cache_clear()
    monkeypatch.setenv("RTA_DEMO_AGENT_ID", "priya.sharma")
    monkeypatch.setenv("RTA_DEMO_AGENT_PASSWORD", "demo-agent-pass")
    monkeypatch.setenv("RTA_DEMO_PASSCODE", "presenter-passcode-xyz")
    yield
    main._demo_start_hits.clear()
    get_settings.cache_clear()


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c


def _login(client, agent_id="priya.sharma", password="demo-agent-pass"):
    return client.post("/api/demo/login", json={"agent_id": agent_id, "password": password})


def test_login_is_off_unless_both_credentials_are_set(client, monkeypatch):
    monkeypatch.delenv("RTA_DEMO_AGENT_PASSWORD")
    assert _login(client).status_code == 404
    monkeypatch.setenv("RTA_DEMO_AGENT_PASSWORD", "demo-agent-pass"); monkeypatch.delenv("RTA_DEMO_AGENT_ID")
    assert _login(client).status_code == 404


def test_wrong_id_or_password_is_refused_and_a_missing_body_is_invalid(client):
    assert _login(client, agent_id="someone.else").status_code == 401
    assert _login(client, password="nope").status_code == 401
    assert _login(client, agent_id="", password="").status_code == 401
    assert client.post("/api/demo/login", json={}).status_code == 422


def test_login_returns_a_fresh_room_with_working_agent_and_customer_tokens(client):
    r = _login(client)
    assert r.status_code == 200
    d = r.json()
    assert d["room"].startswith("demo-") and d["expires_in"] == auth.MAX_TTL_S
    secret = get_settings().jwt_secret
    auth.verify(secret, d["agent_token"], d["room"], "agent")
    auth.verify(secret, d["customer_token"], d["room"], "customer")
    assert _login(client).json()["room"] != d["room"]                          # every sign-in is a new room


def test_the_presenter_passcode_is_not_a_login_and_is_never_returned(client):
    assert _login(client, password="presenter-passcode-xyz").status_code == 401
    assert "presenter-passcode-xyz" not in _login(client).text


def test_sign_in_shares_the_launchers_rate_limit(client):
    codes = [_login(client, password="wrong").status_code for _ in range(main.DEMO_START_RATE_LIMIT + 2)]
    assert codes[:main.DEMO_START_RATE_LIMIT] == [401] * main.DEMO_START_RATE_LIMIT and codes[-1] == 429
    assert _login(client).status_code == 429                                    # even the right password waits while limited


def test_the_launcher_still_needs_its_own_passcode(client):
    assert client.post("/api/demo/start", headers={"X-Demo-Passcode": "demo-agent-pass"}).status_code == 401
