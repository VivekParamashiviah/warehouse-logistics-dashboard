"""Push one refresh's output into Supabase.

    python -m sync.ingest <run folder> <meta.json> [--allow-removed id1,id2]

<run folder>/data/loads.json is the merged truck list from pipeline/merge.py;
<meta.json> is the meta/sync document (last_refresh, changes, review, summary).
Stops, writing nothing, if a truck id would disappear (team ticks hang off ids)
unless that id is listed in --allow-removed. Always writes a sync_log row.
"""
import json
import sys
from pathlib import Path

from logistics.config import load_settings
from logistics.store import Store
from logistics.transform import loads_to_rows, removed_ids


def ingest(store: Store, loads: list[dict], meta: dict, allow_removed: set[str]) -> int:
    rows = loads_to_rows(loads)
    gone = [i for i in removed_ids([l["id"] for l in store.get_loads()], rows) if i not in allow_removed]
    if gone:
        raise ValueError("truck ids would be removed: " + ", ".join(gone))
    n = store.replace_loads(rows)
    store.put_doc("meta", "sync", meta, "refresh")
    return n


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    allow = set()
    if "--allow-removed" in argv:
        allow = set(argv[argv.index("--allow-removed") + 1].split(","))
    settings = load_settings()
    store = Store(settings.supabase_url, settings.supabase_service_role_key)
    meta = json.loads(Path(argv[1]).read_text())
    summary = ((meta.get("runs") or [{}])[0]).get("summary", "")
    try:
        loads = json.loads((Path(argv[0]) / "data" / "loads.json").read_text())
        n = ingest(store, loads, meta, allow)
    except Exception as e:
        store.add_sync_log(ok=False, source="refresh", error=f"{type(e).__name__}: {e}")
        print(f"ingest failed: {e}", file=sys.stderr)
        return 1
    store.add_sync_log(ok=True, source="refresh", trucks=n, summary=summary)
    print(f"{n} trucks saved")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
