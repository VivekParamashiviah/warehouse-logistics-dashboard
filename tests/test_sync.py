from datetime import datetime, timezone

import pytest

from logistics.config import load_settings
from sync.health_check import run
from sync.ingest import ingest


class FakeStore:
    def __init__(self, loads=None, last_ok=None):
        self.loads, self.last_ok, self.log, self.docs, self.pruned = loads or [], last_ok, [], {}, None

    def last_ok_sync(self, source=None):
        return self.last_ok

    def add_sync_log(self, **kw):
        self.log.append(kw)

    def prune_sync_log(self, before):
        self.pruned = before

    def get_loads(self):
        return self.loads

    def replace_loads(self, rows):
        self.loads = [r["data"] for r in rows]
        return len(rows)

    def put_doc(self, c, i, data, by):
        self.docs[(c, i)] = data


SETTINGS = load_settings({})
NOON = datetime(2026, 12, 10, 17, 0, tzinfo=timezone.utc)


def test_health_check_flags_a_missed_refresh():
    s = FakeStore(last_ok="2026-12-10T13:00:00Z")
    assert run(s, SETTINGS, NOON)["stale"] is True
    assert s.log[-1]["ok"] is False and s.log[-1]["source"] == "health"
    assert s.pruned.startswith("2026-09-11")


def test_health_check_ok_when_recent():
    s = FakeStore(last_ok="2026-12-10T16:30:00Z")
    assert run(s, SETTINGS, NOON)["stale"] is False and s.log[-1]["ok"] is True


def test_ingest_replaces_trucks_and_meta():
    s = FakeStore(loads=[{"id": "A"}])
    assert ingest(s, [{"id": "A"}, {"id": "B"}], {"last_refresh": "t"}, set()) == 2
    assert s.docs[("meta", "sync")] == {"last_refresh": "t"}


def test_ingest_stops_when_a_truck_would_vanish():
    s = FakeStore(loads=[{"id": "A"}, {"id": "B"}])
    with pytest.raises(ValueError, match="B"):
        ingest(s, [{"id": "A"}], {}, set())
    assert [l["id"] for l in s.loads] == ["A", "B"]


def test_ingest_allows_a_listed_removal():
    s = FakeStore(loads=[{"id": "A"}, {"id": "B"}])
    assert ingest(s, [{"id": "A"}], {}, {"B"}) == 1
