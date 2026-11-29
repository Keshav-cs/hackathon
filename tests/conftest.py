import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import os as _os

# Tests never read the developer's .env: its regions, project and keys would change results and could
# send real (billed) Gemini calls. Opt-in live tests (RTA_LIVE_TESTS=1) still load it.
if _os.environ.get("RTA_LIVE_TESTS") != "1":
    import gateway.config as _cfg

    _cfg._load_dotenv = lambda path: None


import json as _json
import logging as _logging

import pytest


class _ListHandler(_logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[dict] = []

    def emit(self, record):
        try:
            self.records.append(_json.loads(record.getMessage()))
        except ValueError:
            pass


@pytest.fixture
def rta_logs():
    """Structured gateway.obs log lines as dicts (capsys can't see them: the handler binds stdout at import)."""
    h = _ListHandler()
    lg = _logging.getLogger("rta")
    lg.addHandler(h)
    yield h.records
    lg.removeHandler(h)
