"""Entirely generated scheduling examples. No case data or server required."""
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from types import SimpleNamespace

import pytest

from medrag.mcp_record_review_queue import get_record_review_queue


def item(number, *, dated=True):
    token = f"demo-envelope-{number:03}"
    grant = dict(source_id=token, topic="follow_up", scope="patient_report_metadata",
                 original_sha256=sha256(token.encode("ascii")).hexdigest())
    if dated:
        grant["report_date"] = (date(2084, 1, 1) + timedelta(days=number * 3)).isoformat()
    return grant


def sample(grants):
    return {g["source_id"]: dict(source_id=g["source_id"], original_state="available",
             eligible=True, has_other_person_assertion=False, sha256=g["original_sha256"],
             relative_path="unpublished-demo-location", note="operator-only-field")
             for g in grants}


def query(tmp_path, grants, *, scopes=None, revoke=False, **kwargs):
    location = tmp_path / "fixture.json"
    def save(rows):
        location.write_text(json.dumps(dict(release_id="sample-v1", grants=rows)), encoding="utf8")
        location.chmod(0o600)
    if grants is not None:
        save(grants)
    def lookup(keys):
        assert grants is not None
        if revoke:
            save([])
        return scopes if scopes is not None else sample(grants)
    view = SimpleNamespace(rows=[{"source_id": item(7)["source_id"]}], coverage={})
    return get_record_review_queue(SimpleNamespace(get_source_scopes=lookup), view,
                                   private_root=tmp_path, grant_path=location if grants is not None else None,
                                   release_id="sample-v1", **kwargs)


def test_no_grant_no_metadata(tmp_path):
    result = query(tmp_path, None)
    assert not result["items"]
    assert result["coverage"]["grant_status"] == "not_configured"


posix = pytest.mark.skipif(os.name != "posix", reason="Profile permissions require POSIX")


@posix
def test_generated_followup_ticket_order_and_minimisation(tmp_path):
    rows = [item(2), item(7), item(4), item(1, dated=False), item(3)]
    results = query(tmp_path, rows, topic="follow up", limit=2)
    assert results["truncated"] and results["coverage"]["matching_review_tickets"] == 4
    assert [row["report_date"] for row in results["items"]] == [item(n)["report_date"] for n in [4, 3]]
    full = query(tmp_path, rows, topic="follow-up")
    assert full["items"][:2] == results["items"]
    assert set(full["items"][-1]) == {"ticket_id", "topic"}
    assert len({row["ticket_id"] for row in full["items"]}) == 4
    for row in full["items"]:
        assert set(row) <= {"ticket_id", "topic", "report_date"}
        assert row["topic"] == "follow_up" and row["ticket_id"].startswith("review-")
    for forbidden in ["demo-envelope-", "unpublished-demo-location", "operator-only-field"]:
        assert forbidden not in json.dumps(full)
    assert not query(tmp_path, rows, topic="other")["items"]


@posix
@pytest.mark.parametrize("change", [
    {"effective_subject_guard": "relative"}, {"effective_subject_guard": "mixed"},
    {"original_state": "missing"}, {"sha256": "0" * 64}, {"eligible": False},
    {"has_other_person_assertion": True},
])
def test_invalid_scope_stays_out(tmp_path, change):
    rows = [item(1)]
    scope = sample(rows)
    scope[rows[0]["source_id"]].update(change)
    assert not query(tmp_path, rows, scopes=scope)["items"]


@posix
@pytest.mark.parametrize("field,value", [
    ("topic", "unknown_field"), ("scope", "entire_text"), ("report_date", "2084-02-31"),
    ("debug", True), ("original_sha256", "invalid")
])
def test_invalid_ticket_rejected(tmp_path, field, value):
    with pytest.raises(ValueError, match="unavailable or invalid"):
        query(tmp_path, [dict(item(1), **{field: value})])


@posix
def test_snapshot_change_requires_new_request(tmp_path):
    with pytest.raises(LookupError, match="grant changed"):
        query(tmp_path, [item(1)], revoke=True)
