"""The retired /teal/ build: old links land on /ui/ with their query string."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_teal_links_redirect_to_ui():
    for path, to in (("/teal", "/ui/"), ("/teal/", "/ui/"), ("/teal/?mode=demo", "/ui/?mode=demo")):
        r = client.get(path, follow_redirects=False)
        assert r.status_code in (301, 302, 307, 308) and r.headers["location"] == to, (path, r.headers.get("location"))
