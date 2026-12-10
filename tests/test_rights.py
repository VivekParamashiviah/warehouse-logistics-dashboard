import pytest

from logistics.auth import user_from_claims
from logistics.config import load_settings
from logistics.rights import can_read, can_write, email_allowed, role_for, valid_doc_id

OWNERS = ["owner@greenhouse.ca"]
EDITORS = {"editor@greenhouse.ca": {"by": "owner@greenhouse.ca"}}


def test_roles():
    assert role_for("Owner@Greenhouse.ca", OWNERS, EDITORS) == "owner"
    assert role_for("editor@greenhouse.ca", OWNERS, EDITORS) == "editor"
    assert role_for("someone@greenhouse.ca", OWNERS, EDITORS) == "viewer"
    assert role_for("", OWNERS, EDITORS) == "none"


@pytest.mark.parametrize("coll", ["status", "edits", "lists"])
def test_editors_can_tick_and_edit(coll):
    assert can_write(coll, "editor") and not can_write(coll, "viewer")


@pytest.mark.parametrize("coll", ["deleted", "access", "lateclear", "meta", "admin", "weeks"])
def test_owner_only_writes(coll):
    assert can_write(coll, "owner")
    assert not can_write(coll, "editor") and not can_write(coll, "viewer")


def test_reads():
    assert can_read("status", "viewer") and can_read("meta", "viewer")
    assert not can_read("admin", "editor") and can_read("admin", "owner")
    assert not can_read("status", "none")
    assert not can_read("secrets", "owner") and not can_write("secrets", "owner")


def test_doc_ids():
    assert valid_doc_id("E-TR-40743-106679-2026-12-11") and valid_doc_id("sync")
    assert not valid_doc_id("") and not valid_doc_id("../x") and not valid_doc_id("a/b")


def test_email_domain():
    assert email_allowed("sean@greenhouse.ca", "greenhouse.ca")
    assert not email_allowed("sean@greenhouse.ca.evil.com", "greenhouse.ca")
    assert not email_allowed("sean@gmail.com", "greenhouse.ca")
    assert not email_allowed("@greenhouse.ca", "greenhouse.ca")


SETTINGS = load_settings({"AZURE_TENANT_ID": "tenant-1", "ALLOWED_EMAIL_DOMAIN": "greenhouse.ca"})


def test_claims_accepted():
    u = user_from_claims({"tid": "tenant-1", "preferred_username": "Sean@Greenhouse.ca",
                          "name": "Sean", "oid": "o1"}, SETTINGS)
    assert u == {"email": "sean@greenhouse.ca", "name": "Sean", "oid": "o1"}


def test_claims_from_other_tenant_or_domain_refused():
    with pytest.raises(PermissionError):
        user_from_claims({"tid": "other", "preferred_username": "a@greenhouse.ca"}, SETTINGS)
    with pytest.raises(PermissionError):
        user_from_claims({"tid": "tenant-1", "preferred_username": "a@partner.com"}, SETTINGS)
