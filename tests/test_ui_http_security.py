import re
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from evidence_council.config import load_config
from evidence_council.ui import Dashboard, LocalDashboardServer, handler_for


@pytest.fixture
def local_dashboard(tmp_path):
    app = Dashboard(tmp_path, load_config(tmp_path))
    server = LocalDashboardServer(("127.0.0.1", 0), handler_for(app))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield app, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_read_api_requires_page_token(local_dashboard):
    app, base = local_dashboard
    with urlopen(base + "/") as response:
        page = response.read().decode()
        assert response.headers["Cache-Control"] == "no-store"
    assert re.search(r'<meta name="ec-token" content="[^"]+">', page)

    with pytest.raises(HTTPError) as denied:
        urlopen(base + "/api/state")
    assert denied.value.code == 403

    request = Request(base + "/api/state", headers={"X-Evidence-Token": app.token})
    with urlopen(request) as response:
        assert response.status == 200


def test_post_rejects_cross_origin_even_with_token(local_dashboard):
    app, base = local_dashboard
    request = Request(
        base + "/api/scan",
        data=b'{"text":"safe"}',
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Evidence-Token": app.token,
            "Origin": "https://attacker.example",
        },
    )
    with pytest.raises(HTTPError) as denied:
        urlopen(request)
    assert denied.value.code == 403
