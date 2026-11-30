"""Short links to the two versions of the web app: /demo (guided pitch) and /app (real app)."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_demo_link_opens_the_guided_demo():
    r = client.get("/demo", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == "/ui/?mode=demo"


def test_app_link_opens_the_real_app():
    r = client.get("/app", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == "/ui/?mode=real"


def test_mode_links_stay_out_of_the_api_docs():
    paths = client.get("/openapi.json").json()["paths"]
    assert "/demo" not in paths and "/app" not in paths
