import os
import sys
import tempfile
from pathlib import Path

# Must happen before the app is imported: the app reads the log path from the environment.
os.environ["ACTIONS_LOG_PATH"] = str(Path(tempfile.mkdtemp(prefix="alcovia-tests-")) / "actions_log.jsonl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset(client):
    resp = client.post("/reset")
    assert resp.status_code == 200, resp.text


@pytest.fixture
def call(client):
    """POST /tools/<tool> with a well-formed envelope."""

    def _call(tool, caller_id, role, args=None):
        body = {"caller_id": caller_id, "role": role, "args": {} if args is None else args}
        return client.post(f"/tools/{tool}", json=body)

    return _call
