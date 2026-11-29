"""Settings from env (and a local .env). Secrets are read here and never logged or sent to the browser."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, real env wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = field(repr=False)
    use_vertexai: bool
    gcp_location: str
    turn_location: str
    stt_location: str
    ask_location: str
    jwt_secret: str = field(repr=False)
    jwt_secret_is_ephemeral: bool
    demo_passcode: str = field(repr=False)
    qa_rta_token: str = field(repr=False)
    gcp_project: str
    gcs_bucket: str
    pubsub_topic: str
    qa_url: str
    campaign_file: Path
    stt_model: str
    turn_model: str
    ask_model: str
    stt_endpointing: str  # "server" (Gemini VAD only) or "hybrid" (local energy VAD sends audio_stream_end)
    allow_demo_mint: bool
    recordings_dir: Path
    on_cloud_run: bool
    turn_stub: bool = False  # TURN_STUB=1: deterministic rules-only turn engine, Gemini is never called (load test, CI)
    turn_stub_delay_ms: int = 300  # TURN_STUB_DELAY_MS: simulated model wait in stub mode
    audio_relay: bool = True  # RTA_AUDIO_RELAY=0 turns off agent<->customer audio relaying (demo feature)
    twilio_account_sid: str = ""
    twilio_auth_token: str = field(default="", repr=False)
    twilio_from_number: str = ""
    twilio_api_key_sid: str = ""  # optional: an API key (SK...) and its secret replace the auth token for REST calls
    twilio_api_key_secret: str = field(default="", repr=False)
    public_ws_url: str = ""  # RTA_PUBLIC_WS_URL: wss://host Twilio can reach (a tunnel locally, the gateway URL on Cloud Run)
    phone_allowlist: tuple[str, ...] = ()  # RTA_PHONE_ALLOWLIST: 10-digit numbers; empty = any
    max_phone_calls: int = 2  # RTA_MAX_PHONE_CALLS per gateway instance

    @property
    def phone_enabled(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_credentials[1] and self.twilio_from_number and self.public_ws_url)

    @property
    def twilio_credentials(self) -> tuple[str, str]:
        """Basic-auth pair for Twilio REST: the API key if set, else account SID + auth token."""
        if self.twilio_api_key_sid and self.twilio_api_key_secret:
            return self.twilio_api_key_sid, self.twilio_api_key_secret
        return self.twilio_account_sid, self.twilio_auth_token

    @property
    def has_llm_credentials(self) -> bool:
        if self.turn_stub:
            return False  # also skips the startup warmup call
        if self.use_vertexai:
            return bool(self.gcp_project or self.gemini_api_key)
        return bool(self.gemini_api_key)


@lru_cache
def get_settings() -> Settings:
    _load_dotenv(ROOT / ".env")
    env = os.environ.get
    creds = env("GOOGLE_APPLICATION_CREDENTIALS", "")
    if creds and not Path(creds).is_absolute():
        candidate = ROOT / creds
        if candidate.is_file():
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(candidate)
    on_cloud_run = bool(env("K_SERVICE"))
    jwt_secret = env("RTA_JWT_SECRET", "")
    ephemeral = not jwt_secret
    if ephemeral:
        if on_cloud_run:
            raise RuntimeError("RTA_JWT_SECRET must be set on Cloud Run")
        jwt_secret = secrets.token_urlsafe(32)
    campaign = Path(env("CAMPAIGN_FILE", "campaign/suraksha_health.yaml"))
    use_vertexai = (
        env("GEMINI_BACKEND", "").strip().lower() in ("vertex", "vertexai")
        or env("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in ("1", "true", "yes")
    )
    gcp_project = env("GCP_PROJECT", "") or env("GOOGLE_CLOUD_PROJECT", "")
    gcp_location = env("GCP_LOCATION", "") or env("GOOGLE_CLOUD_LOCATION", "global")
    turn_location = env("TURN_LOCATION", "") or ("asia-south1" if use_vertexai and gcp_location == "global" else gcp_location)
    # Each model can fall back to its own location when it is not served in the default region.
    stt_location = env("STT_LOCATION", "") or gcp_location
    ask_location = env("ASK_LOCATION", "") or gcp_location
    return Settings(
        gemini_api_key=env("GEMINI_API_KEY", ""),
        use_vertexai=use_vertexai,
        gcp_location=gcp_location,
        turn_location=turn_location,
        stt_location=stt_location,
        ask_location=ask_location,
        jwt_secret=jwt_secret,
        jwt_secret_is_ephemeral=ephemeral,
        demo_passcode=env("RTA_DEMO_PASSCODE", ""),
        qa_rta_token=env("QA_RTA_TOKEN", ""),
        gcp_project=gcp_project,
        gcs_bucket=env("GCS_BUCKET", ""),
        pubsub_topic=env("PUBSUB_TOPIC", "call-finished"),
        qa_url=env("QA_URL", "").rstrip("/"),
        campaign_file=campaign if campaign.is_absolute() else ROOT / campaign,
        stt_model=env("STT_MODEL", "gemini-3.5-transcribe-live"),
        turn_model=env("TURN_MODEL", "gemini-3.5-flash-lite"),
        ask_model=env("ASK_MODEL", "gemini-3.8-flash"),
        stt_endpointing=env("STT_ENDPOINTING", "server"),
        allow_demo_mint=env("RTA_ALLOW_DEMO_MINT", "0" if on_cloud_run else "1") == "1",
        recordings_dir=ROOT / "recordings",
        on_cloud_run=on_cloud_run,
        turn_stub=env("TURN_STUB", "0") == "1" and not on_cloud_run,  # never honoured on Cloud Run
        turn_stub_delay_ms=max(0, min(5000, int(env("TURN_STUB_DELAY_MS", "300") or 300))),
        audio_relay=env("RTA_AUDIO_RELAY", "1") != "0",
        twilio_account_sid=env("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=env("TWILIO_AUTH_TOKEN", ""),
        twilio_from_number=env("TWILIO_FROM_NUMBER", ""),
        twilio_api_key_sid=env("TWILIO_API_KEY_SID", ""),
        twilio_api_key_secret=env("TWILIO_API_KEY_SECRET", ""),
        public_ws_url=env("RTA_PUBLIC_WS_URL", "").rstrip("/"),
        phone_allowlist=tuple(n.strip() for n in env("RTA_PHONE_ALLOWLIST", "").split(",") if n.strip()),
        max_phone_calls=max(1, int(env("RTA_MAX_PHONE_CALLS", "2") or 2)),
    )
