import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

# Tests use their own empty data and model folders, never the real ones.
_tmp = tempfile.mkdtemp(prefix="tvs-test-")
os.environ["TVS_DATA_DIR"] = _tmp
os.environ["TVS_MODELS_DIR"] = str(Path(_tmp) / "models")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PASSWORD = "correct horse battery"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from tvs import config, create_app
    from tvs.web import auth
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    auth._failures.clear()
    return create_app(start_worker=False)


@pytest.fixture()
def client(app):
    return app.test_client()


def token(client, url="/login"):
    page = client.get(url, follow_redirects=True).get_data(as_text=True)
    return re.search(r'name="csrf" value="(\w+)"', page).group(1)


@pytest.fixture()
def admin(client):
    """A client that is signed in. Use admin.send(url, data) to submit forms."""
    client.post("/setup", data={"csrf": token(client, "/setup"), "username": "admin",
                                "password": PASSWORD, "repeat": PASSWORD})

    def send(url, data=None, **more):
        return client.post(url, data={"csrf": token(client, "/account"), **(data or {})}, **more)
    client.send = send
    return client
