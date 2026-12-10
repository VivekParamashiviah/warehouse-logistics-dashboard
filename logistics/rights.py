"""Who may read and write what. Same rules the original board used.

Roles:
  owner  - listed in OWNER_EMAILS (Vivek). Everything.
  editor - added in the "User rights" dialog (docs access/editors). Can tick
           trucks, edit times, keep the carrier list.
  viewer - any other signed-in @greenhouse.ca account. Read only.
"""
import re

COLLECTIONS = {"meta", "status", "edits", "deleted", "admin", "access", "lists", "lateclear", "weeks"}
OWNER_READ_ONLY = {"admin"}
EDITOR_WRITE = {"status", "edits", "lists"}
# everything else (meta, deleted, admin, access, lateclear, weeks) is owner-write only

_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,200}$")


def email_allowed(email: str | None, domain: str) -> bool:
    if not email or "@" not in email:
        return False
    local, _, host = email.strip().lower().rpartition("@")
    return bool(local) and host == domain.lower()


def role_for(email: str | None, owners: list[str], editors: dict | None) -> str:
    e = (email or "").lower()
    if not e:
        return "none"
    if e in [o.lower() for o in owners]:
        return "owner"
    if e in {k.lower() for k in (editors or {})}:
        return "editor"
    return "viewer"


def can_read(collection: str, role: str) -> bool:
    if collection not in COLLECTIONS or role == "none":
        return False
    if collection in OWNER_READ_ONLY:
        return role == "owner"
    return True


def can_write(collection: str, role: str) -> bool:
    if collection not in COLLECTIONS:
        return False
    if role == "owner":
        return True
    return role == "editor" and collection in EDITOR_WRITE


def valid_doc_id(doc_id: str | None) -> bool:
    return bool(doc_id) and bool(_ID.match(doc_id))
