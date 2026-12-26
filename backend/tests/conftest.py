import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Ensure backend/ is on sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import bcrypt  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services import ai  # noqa: E402
from app.ratelimit import ai_request_limiter, confirm_limiter, login_limiter, totp_limiter  # noqa: E402


# The real cost (12 rounds) would be most of the suite's time.
_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda: _gensalt(4)


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-pytest-with-32-plus-bytes")
    get_settings.cache_clear()
    for limiter in (login_limiter, confirm_limiter, totp_limiter, ai_request_limiter):
        limiter.reset()
    ai._outages.clear()
    init_db()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
