"""Supabase access through its REST API (PostgREST), server side only.

Uses the service role key, so this module must never run in the browser and the
key must only come from the environment.
"""
import httpx

from .transform import iso, loads_from_rows, rows_to_map, utcnow


class StoreError(RuntimeError):
    pass


class Store:
    def __init__(self, url: str, key: str, client: httpx.Client | None = None):
        if not url or not key:
            raise StoreError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set")
        self.base = url.rstrip("/") + "/rest/v1"
        self.http = client or httpx.Client(timeout=20)
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    # -- low level -------------------------------------------------------
    def _req(self, method: str, path: str, *, params=None, json=None, prefer: str | None = None):
        h = dict(self.headers)
        if prefer:
            h["Prefer"] = prefer
        r = self.http.request(method, self.base + path, params=params, json=json, headers=h)
        if r.status_code >= 400:
            raise StoreError(f"{method} {path} failed: {r.status_code}")
        return r.json() if r.content else None

    # -- documents (status, edits, deleted, access, lists, lateclear, meta, admin, weeks)
    def list_docs(self, collection: str) -> dict:
        rows = self._req("GET", "/docs", params={"collection": f"eq.{collection}", "select": "id,data"})
        return rows_to_map(rows)

    def get_doc(self, collection: str, doc_id: str) -> dict | None:
        rows = self._req("GET", "/docs", params={
            "collection": f"eq.{collection}", "id": f"eq.{doc_id}", "select": "id,data"})
        return rows[0]["data"] if rows else None

    def put_doc(self, collection: str, doc_id: str, data: dict, by: str) -> None:
        self._req("POST", "/docs", params={"on_conflict": "collection,id"},
                  json=[{"collection": collection, "id": doc_id, "data": data, "updated_by": by}],
                  prefer="resolution=merge-duplicates,return=minimal")

    def delete_doc(self, collection: str, doc_id: str) -> None:
        self._req("DELETE", "/docs", params={"collection": f"eq.{collection}", "id": f"eq.{doc_id}"},
                  prefer="return=minimal")

    # -- trucks ---------------------------------------------------------------
    def get_loads(self) -> list[dict]:
        rows, start, page = [], 0, 1000
        while True:
            chunk = self._req("GET", "/loads", params={
                "select": "id,data", "order": "id", "offset": start, "limit": page})
            rows += chunk or []
            if not chunk or len(chunk) < page:
                break
            start += page
        return loads_from_rows(rows)

    def replace_loads(self, rows: list[dict]) -> int:
        """Swap the whole truck list in one transaction (database function replace_loads)."""
        return self._req("POST", "/rpc/replace_loads", json={"payload": [r["data"] for r in rows]})

    # -- sync log -------------------------------------------------------------
    def recent_sync_log(self, n: int = 5) -> list[dict]:
        """Last n data refresh runs, plus any health-check alarms (not web errors)."""
        return self._req("GET", "/sync_log", params={
            "select": "*", "order": "finished_at.desc", "limit": n,
            "or": "(source.eq.refresh,and(source.eq.health,ok.is.false))"}) or []

    def last_ok_sync(self, source: str | None = None) -> str | None:
        params = {"select": "finished_at", "ok": "eq.true", "order": "finished_at.desc", "limit": 1}
        if source:
            params["source"] = f"eq.{source}"
        rows = self._req("GET", "/sync_log", params=params)
        return rows[0]["finished_at"] if rows else None

    def add_sync_log(self, *, ok: bool, source: str, summary: str = "", error: str = "",
                     trucks: int | None = None, started_at: str | None = None) -> None:
        row = {"ok": ok, "source": source, "summary": summary[:2000], "error": error[:2000], "trucks": trucks}
        if started_at:
            row["started_at"] = started_at
        self._req("POST", "/sync_log", json=[row], prefer="return=minimal")

    def prune_sync_log(self, older_than_iso: str) -> None:
        self._req("DELETE", "/sync_log", params={"finished_at": f"lt.{older_than_iso}"}, prefer="return=minimal")

    # -- people ---------------------------------------------------------------
    def upsert_user(self, email: str, name: str, oid: str) -> None:
        self._req("POST", "/app_users", params={"on_conflict": "email"},
                  json=[{"email": email.lower(), "name": name, "oid": oid, "last_login": iso(utcnow())}],
                  prefer="resolution=merge-duplicates,return=minimal")

    def profiles(self, emails: list[str]) -> dict:
        if not emails:
            return {}
        quoted = ",".join('"' + e.lower().replace('"', "") + '"' for e in emails[:200])
        rows = self._req("GET", "/app_users", params={"email": f"in.({quoted})", "select": "email,name"})
        return {r["email"]: {"name": r.get("name") or r["email"], "email": r["email"]} for r in rows or []}

    def search_users(self, q: str, limit: int = 8) -> list[dict]:
        term = "".join(ch for ch in q if ch.isalnum() or ch in " .@-_")[:60]
        if not term:
            return []
        rows = self._req("GET", "/app_users", params={
            "or": f"(email.ilike.*{term}*,name.ilike.*{term}*)", "select": "email,name", "limit": limit})
        return [{"id": r["email"], "name": r.get("name") or r["email"], "email": r["email"]} for r in rows or []]
