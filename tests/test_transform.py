from datetime import datetime, timezone

import pytest

from logistics.transform import (is_stale, loads_from_rows, loads_to_rows, log_row_to_run,
                                 merge_runs, removed_ids, rows_to_map)


def test_rows_to_map_skips_rows_without_id():
    assert rows_to_map([{"id": "F1", "data": {"done": True}}, {"data": {}}]) == {"F1": {"done": True}}


def test_loads_from_rows_sorts_by_date_then_id_and_fills_id():
    rows = [
        {"id": "B", "data": {"pickup_date": "2026-12-11"}},
        {"id": "A", "data": {"pickup_date": "2026-12-11"}},
        {"id": "C", "data": {"delivery_date": "2026-12-09"}},
    ]
    assert [l["id"] for l in loads_from_rows(rows)] == ["C", "A", "B"]


def test_loads_to_rows_keeps_dates_and_whole_record():
    rows = loads_to_rows([{"id": "F118", "pickup_date": "2026-12-11", "delivery_date": ""}])
    assert rows == [{"id": "F118", "pickup_date": "2026-12-11", "delivery_date": None,
                     "data": {"id": "F118", "pickup_date": "2026-12-11", "delivery_date": ""}}]


def test_loads_to_rows_refuses_duplicates_and_missing_ids():
    with pytest.raises(ValueError, match="duplicate"):
        loads_to_rows([{"id": "X"}, {"id": "X"}])
    with pytest.raises(ValueError, match="no id"):
        loads_to_rows([{"pickup_date": "2026-12-11"}])


def test_removed_ids_lists_only_dropped_trucks():
    assert removed_ids(["A", "B", "C"], [{"id": "A"}, {"id": "C"}, {"id": "D"}]) == ["B"]


def test_merge_runs_uses_sync_log_newest_first_and_caps_at_five():
    log = [{"finished_at": f"2026-12-10T2{i}:00:00Z", "ok": True, "trucks": 240 + i, "summary": "s"}
           for i in range(7)]
    m = merge_runs({"last_refresh": "x", "runs": [{"at": "old"}]}, log)
    assert m["last_refresh"] == "x"
    assert len(m["runs"]) == 5 and m["runs"][0]["at"] == "2026-12-10T20:00:00Z"


def test_merge_runs_keeps_meta_runs_when_log_is_empty():
    assert merge_runs({"runs": [{"at": "a"}]}, [])["runs"] == [{"at": "a"}]


def test_log_row_to_run_shows_error_when_no_summary():
    r = log_row_to_run({"finished_at": "t", "ok": False, "error": "boom", "source": "health"})
    assert r == {"at": "t", "ok": False, "trucks": None, "summary": "boom", "source": "health"}


NOON_TORONTO = datetime(2026, 12, 10, 17, 0, tzinfo=timezone.utc)   # 12:00 in Toronto
NIGHT_TORONTO = datetime(2026, 12, 11, 7, 0, tzinfo=timezone.utc)   # 02:00 in Toronto


def test_is_stale_during_the_day():
    assert is_stale("2026-12-10T14:00:00Z", NOON_TORONTO, 120, (6, 21)) is True
    assert is_stale("2026-12-10T16:10:00Z", NOON_TORONTO, 120, (6, 21)) is False
    assert is_stale(None, NOON_TORONTO, 120, (6, 21)) is True


def test_is_never_stale_at_night():
    assert is_stale("2026-12-10T01:00:00Z", NIGHT_TORONTO, 120, (6, 21)) is False
