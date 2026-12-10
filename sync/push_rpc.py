"""Push one refresh into Supabase through the token-protected functions (supabase/ingest.sql).

    python -m sync.push_rpc <run folder> <meta.json> [--allow-removed id1,id2] [--state <state folder>]

Needs SUPABASE_URL, SUPABASE_ANON_KEY and INGEST_TOKEN in the environment (or
INGEST_TOKEN_FILE pointing at a file holding the token). Records a failed run in
sync_log when the save itself is refused.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def rpc(fn: str, **args):
    token = os.environ.get("INGEST_TOKEN") or Path(os.environ["INGEST_TOKEN_FILE"]).read_text().strip()
    key = os.environ["SUPABASE_ANON_KEY"]
    url = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/rpc/" + fn
    req = urllib.request.Request(url, data=json.dumps({**args, "token": token}).encode(), method="POST",
                                 headers={"apikey": key, "Authorization": "Bearer " + key,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{fn}: HTTP {e.code} {e.read().decode()[:300]}") from None


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    run, meta = Path(argv[0]), json.loads(Path(argv[1]).read_text())
    allow = argv[argv.index("--allow-removed") + 1].split(",") if "--allow-removed" in argv else []
    summary = ((meta.get("runs") or [{}])[0]).get("summary", "")
    try:
        loads = json.loads((run / "data" / "loads.json").read_text())
        n = rpc("ingest_refresh", loads=loads, meta=meta, summary=summary, allow_removed=allow)
        if "--state" in argv:
            folder = Path(argv[argv.index("--state") + 1])
            rpc("ingest_state", files={p.stem: json.loads(p.read_text()) for p in folder.glob("*.json")})
    except Exception as e:
        try:
            rpc("ingest_failure", error=str(e))
        finally:
            print(f"push failed: {e}", file=sys.stderr)
        return 1
    print(f"{n} trucks saved to Supabase")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
