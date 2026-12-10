"""Pure data shaping between the database rows and what the page expects."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def rows_to_map(rows: list[dict]) -> dict:
    """[{id, data}, ...] -> {id: data}"""
    return {r["id"]: (r.get("data") or {}) for r in rows or [] if r.get("id")}


def _sort_key(load: dict):
    return (load.get("pickup_date") or load.get("delivery_date") or "", load.get("id") or "")


def loads_from_rows(rows: list[dict]) -> list[dict]:
    """Rows of the loads table -> the truck list the page reads (sorted, ids filled in)."""
    out = []
    for r in rows or []:
        d = dict(r.get("data") or {})
        d["id"] = r.get("id") or d.get("id")
        if d["id"]:
            out.append(d)
    return sorted(out, key=_sort_key)


def loads_to_rows(loads: list[dict]) -> list[dict]:
    """The merged truck list -> rows for the loads table. Refuses duplicate or missing ids."""
    rows, seen = [], set()
    for l in loads or []:
        lid = (l or {}).get("id")
        if not lid:
            raise ValueError("a truck has no id")
        if lid in seen:
            raise ValueError(f"duplicate truck id {lid}")
        seen.add(lid)
        rows.append({
            "id": lid,
            "pickup_date": l.get("pickup_date") or None,
            "delivery_date": l.get("delivery_date") or None,
            "data": l,
        })
    return rows


def removed_ids(old_ids, new_rows) -> list[str]:
    """Truck ids that a new upload would drop (status and edits hang off these ids)."""
    new = {r["id"] for r in new_rows}
    return sorted(set(old_ids) - new)


def log_row_to_run(row: dict) -> dict:
    return {
        "at": row.get("finished_at") or row.get("started_at"),
        "ok": bool(row.get("ok")),
        "trucks": row.get("trucks"),
        "summary": row.get("summary") or row.get("error") or "",
        "source": row.get("source") or "",
    }


def merge_runs(meta: dict | None, log_rows: list[dict], n: int = 5) -> dict:
    """meta/sync as the page expects it, with `runs` taken from the sync_log table."""
    m = dict(meta or {})
    if log_rows:
        m["runs"] = [log_row_to_run(r) for r in log_rows[:n]]
    else:
        m["runs"] = list(m.get("runs") or [])[:n]
    return m


def _parse(ts: str | None):
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def is_stale(last_ok_at: str | None, now: datetime, max_age_minutes: int,
             active_hours: tuple[int, int], tz: str = "America/Toronto") -> bool:
    """True when the data should have been refreshed but was not.

    Only during active hours (local time), so the overnight gap is not an alarm.
    """
    local = now.astimezone(ZoneInfo(tz))
    start, end = active_hours
    if not (start <= local.hour < end):
        return False
    last = _parse(last_ok_at)
    if last is None:
        return True
    return now - last > timedelta(minutes=max_age_minutes)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
