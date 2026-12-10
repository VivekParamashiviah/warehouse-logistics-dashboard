"""API behaviour with a fake store and a faked Microsoft sign-in."""
import pytest
from fastapi.testclient import TestClient

import logistics.app as appmod


class MemStore:
    def __init__(self):
        self.docs = {("access", "editors"): {"people": {"ed@greenhouse.ca": {}}},
                     ("meta", "sync"): {"last_refresh": "t"}}
        self.users, self.log = {}, []

    def get_doc(self, c, i):
        return self.docs.get((c, i))

    def list_docs(self, c):
        return {i: d for (cc, i), d in self.docs.items() if cc == c}

    def put_doc(self, c, i, data, by):
        self.docs[(c, i)] = data

    def delete_doc(self, c, i):
        self.docs.pop((c, i), None)

    def get_loads(self):
        return [{"id": "F118"}]

    def recent_sync_log(self, n=5):
        return [{"finished_at": "2026-12-10T23:14:00Z", "ok": True, "trucks": 242, "summary": "ok"}]

    def add_sync_log(self, **kw):
        self.log.append(kw)

    def upsert_user(self, email, name, oid):
        self.users[email] = name

    def profiles(self, emails):
        return {e: {"name": self.users.get(e, e), "email": e} for e in emails}

    def search_users(self, q):
        return []


@pytest.fixture
def mem(monkeypatch):
    s = MemStore()
    monkeypatch.setattr(appmod, "_store", s)
    monkeypatch.setattr(appmod, "settings", appmod.settings.__class__(
        **{**appmod.settings.__dict__, "owner_emails": ["boss@greenhouse.ca"]}))
    return s


def signed_in(monkeypatch, email):
    monkeypatch.setattr(appmod.auth, "finish_flow", lambda s, f, q: {"email": email, "name": "N", "oid": "o"})
    c = TestClient(appmod.app, base_url="https://testserver")
    # put a flow in the session the way /auth/start would
    monkeypatch.setattr(appmod.auth, "start_flow", lambda s: {"auth_uri": "https://login.example/"})
    monkeypatch.setattr(appmod.settings.__class__, "missing", lambda self: [])
    c.get("/auth/start", follow_redirects=False)
    r = c.get("/auth/callback?code=x&state=y", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"
    return c


def test_everything_needs_sign_in(mem):
    c = TestClient(appmod.app, base_url="https://testserver")
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"
    for url in ["/api/me", "/api/loads", "/data/loads.json", "/api/docs/status", "/api/sync_log", "/gh-runtime.js"]:
        assert c.get(url).status_code == 401, url
    assert c.put("/api/docs/status/F118", json={"done": True}).status_code == 401
    assert c.get("/login").status_code == 200


def test_viewer_reads_but_cannot_write(mem, monkeypatch):
    c = signed_in(monkeypatch, "viewer@greenhouse.ca")
    assert c.get("/api/me").json()["role"] == "viewer"
    assert c.get("/data/loads.json").json() == [{"id": "F118"}]
    assert c.put("/api/docs/status/F118", json={"done": True}).status_code == 403
    assert c.get("/api/docs/admin/owner").status_code == 403
    assert mem.users == {"viewer@greenhouse.ca": "N"}


def test_editor_ticks_but_cannot_delete_trucks(mem, monkeypatch):
    c = signed_in(monkeypatch, "ed@greenhouse.ca")
    assert c.put("/api/docs/status/F118", json={"done": True}).status_code == 200
    assert mem.docs[("status", "F118")] == {"done": True}
    assert c.put("/api/docs/deleted/F118", json={"by": "x"}).status_code == 403
    assert c.put("/api/docs/lateclear/F118", json={}).status_code == 403


def test_owner_can_do_owner_things(mem, monkeypatch):
    c = signed_in(monkeypatch, "boss@greenhouse.ca")
    assert c.get("/api/me").json()["role"] == "owner"
    assert c.put("/api/docs/lateclear/F118", json={"by": "boss"}).status_code == 200
    assert c.delete("/api/docs/lateclear/F118").status_code == 200
    assert c.put("/api/docs/status/..%2Fx", json={}).status_code in (403, 404)


def test_meta_sync_carries_sync_log_runs(mem, monkeypatch):
    c = signed_in(monkeypatch, "viewer@greenhouse.ca")
    d = c.get("/api/docs/meta/sync").json()
    assert d["exists"] and d["data"]["runs"][0]["trucks"] == 242


def test_bad_bodies_refused(mem, monkeypatch):
    c = signed_in(monkeypatch, "ed@greenhouse.ca")
    assert c.put("/api/docs/status/F118", content=b"[1,2]",
                 headers={"Content-Type": "application/json"}).status_code == 400
