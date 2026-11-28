import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.graph.workflow import build_graph
from app.security.access import RateLimiter, load_access_key, load_limiter

KEY = "example-only-access-key"
client = TestClient(main.app)


@pytest.fixture(autouse=True)
def fresh_app(monkeypatch):
    monkeypatch.setattr(main, "graph", build_graph())
    monkeypatch.setattr(main, "limiter", RateLimiter(100))
    monkeypatch.setattr(main, "access_key", KEY)


def analyze(key: str | None = KEY):
    headers = {"X-Access-Key": key} if key else {}
    return client.post("/analyses", json={"content": "ERROR boom"}, headers=headers)


@pytest.mark.parametrize("key", [None, "wrong", KEY + "x", KEY[:-1]])
def test_wrong_or_missing_key_is_refused_everywhere(key):
    report = analyze().json()
    headers = {"X-Access-Key": key} if key else {}
    path = f"/analyses/{report['analysis_id']}"
    assert analyze(key).status_code == 401
    assert client.get("/session", headers=headers).status_code == 401
    assert client.get(path, headers=headers).status_code == 401
    body = {"approved": True, "risks_acknowledged": True}
    assert client.post(f"{path}/decision", json=body, headers=headers).status_code == 401
    # Nothing was approved by the refused request.
    current = client.get(path, headers={"X-Access-Key": KEY}).json()
    assert current["status"] == "awaiting_approval"


def test_right_key_is_accepted_and_health_stays_open():
    assert client.get("/session", headers={"X-Access-Key": KEY}).status_code == 200
    assert analyze().status_code == 200
    assert client.get("/health").status_code == 200


def test_every_route_but_health_needs_the_key():
    open_paths = {"/health"}
    for path, operations in main.app.openapi()["paths"].items():
        if path in open_paths:
            continue
        for method in operations:
            url = path.replace("{analysis_id}", "any")
            assert client.request(method, url, json={}).status_code == 401, (method, path)


def test_usage_limit_stops_new_analyses(monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter(2))
    assert [analyze().status_code for _ in range(3)] == [200, 200, 429]
    assert int(analyze().headers["Retry-After"]) > 0


def test_refused_requests_do_not_use_up_the_limit(monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter(1))
    analyze("wrong")
    client.post("/analyses", json={"content": ""}, headers={"X-Access-Key": KEY})
    assert analyze().status_code == 200


def test_limit_frees_up_after_the_window():
    now = [0.0]
    limit = RateLimiter(1, window_seconds=60, clock=lambda: now[0])
    assert limit.seconds_to_wait() == 0
    now[0] = 59.0
    assert limit.seconds_to_wait() == 2
    now[0] = 60.0
    assert limit.seconds_to_wait() == 0


def test_old_analyses_are_deleted(monkeypatch):
    monkeypatch.setattr(main, "MAX_STORED_ANALYSES", 2)
    main.stored_ids.clear()
    ids = [analyze().json()["analysis_id"] for _ in range(3)]
    headers = {"X-Access-Key": KEY}
    codes = [client.get(f"/analyses/{i}", headers=headers).status_code for i in ids]
    assert codes == [404, 200, 200]


def test_open_access_is_allowed_only_when_not_required(monkeypatch):
    assert load_access_key() is None
    monkeypatch.setenv("REQUIRE_ACCESS_KEY", "on")
    with pytest.raises(RuntimeError, match="APP_ACCESS_KEY"):
        load_access_key()
    monkeypatch.setenv("APP_ACCESS_KEY", KEY)
    assert load_access_key() == KEY


@pytest.mark.parametrize("bad", ["short-secret", "é" * 20])
def test_weak_keys_are_rejected_without_showing_them(monkeypatch, bad):
    monkeypatch.setenv("APP_ACCESS_KEY", bad)
    with pytest.raises(RuntimeError) as error:
        load_access_key()
    assert bad not in str(error.value)


@pytest.mark.parametrize("bad", ["0", "-1", "many"])
def test_bad_usage_limit_is_rejected(monkeypatch, bad):
    monkeypatch.setenv("ANALYSES_PER_HOUR", bad)
    with pytest.raises(RuntimeError, match="ANALYSES_PER_HOUR"):
        load_limiter()
