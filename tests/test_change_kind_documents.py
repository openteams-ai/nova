"""Changing the kind of a controlled document (a Document to a Policy, a kind of it): only its keeper or a document controller
does it (``change_kind_by``), never while a workflow run is open on it, and the record is whole afterwards: given the new
kind's key (the old key still opens it), with its comments, followers, history and links.

The test-only field station is the organization (Priya leads and is a document controller, Chloe is a station member and
holds the documents she keeps, Ethan is a station member and a document controller, Daniel and Sophie are directors).
Policy is a kind of Document made here."""
import json

import pytest

from conftest import make_doc
from nova.hub import Denied, Invalid
from nova.live import live_of
from station import firm, web  # noqa: F401 - fixtures
from test_web import call, token

POLICY = {"id": "Policy", "extends": "Document", "key": "POL", "label": "Policy", "plural": "Policies"}
SPACE = "Company documents"


def _policy_in_force(h):
    p = h.propose("type", h.member("daniel"), json.dumps(POLICY), "a kind of document")
    h.approve(h.member("sophie"), "type", "Policy", p["version"])


def _document(h, keeper="chloe", title="Travel policy"):
    space = next(r for r in h.records.search("DocumentSpace", limit=None) if r["name"] == SPACE)
    rec = make_doc(h, h.member(keeper), {"title": title, "keeper": keeper, "words": "How we travel.",
                                         "owned_by": {"reference": f"DocumentSpace/{space['id']}"}})
    return f"Document/{rec['id']}"


def _stop_its_work(h, ref):
    """What a document being drafted has under way is a run of its workflow: cancelled, as a person would."""
    for run in h.engine.runs(record=ref, status="running", limit=50):
        h.engine.cancel(h.member("sophie"), run["id"], "test")
    assert not h.db.runs.exists({"record": ref, "status": "running"})


def test_a_member_who_is_not_its_keeper_is_refused_and_the_record_stays_as_it_was(firm):
    _policy_in_force(firm)
    ref = _document(firm, keeper="priya")
    _stop_its_work(firm, ref)
    with pytest.raises(Denied, match="only the owner or the Document controller group may"):
        firm.change_kind(firm.member("chloe"), ref, "Policy", {})
    assert firm.records.read("Document", ref.split("/")[1]) and not firm.records.read("Policy", ref.split("/")[1])
    assert firm.kinds_for_change(firm.member("chloe"), ref)  # her write access is not what refuses her
    assert not isinstance(firm.kind_change_refusal(firm.member("priya"), firm.record_type("Document"), ref,
                                                  firm.records.read(*ref.split("/", 1))), Denied)
    made = firm.change_kind(firm.member("ethan"), ref, "Policy", {})  # a document controller is not its keeper
    assert made["resourceType"] == "Policy"


def test_a_document_with_a_run_open_on_it_keeps_its_kind_in_words(firm):
    _policy_in_force(firm)
    ref = _document(firm)
    assert firm.db.runs.exists({"record": ref, "status": "running"})
    with pytest.raises(Invalid, match="with work still under way .* keeps its kind: finish or stop that work first"):
        firm.change_kind(firm.member("chloe"), ref, "Policy", {})
    assert firm.records.read("Document", ref.split("/")[1]) and not firm.records.read("Policy", ref.split("/")[1])
    _stop_its_work(firm, ref)
    assert firm.change_kind(firm.member("chloe"), ref, "Policy", {})["resourceType"] == "Policy"


def test_a_kind_with_other_stages_is_refused_in_words(firm, monkeypatch):
    _policy_in_force(firm)
    ref = _document(firm)
    _stop_its_work(firm, ref)
    chloe = firm.member("chloe")
    assert firm._same_lifecycle(firm.record_type("Document"), firm.record_type("Policy"))
    assert "Policy" in [k["id"] for k in firm.kinds_for_change(chloe, ref)]
    # as if the two kinds' stages were not the same
    monkeypatch.setattr(type(firm), "_same_lifecycle", staticmethod(lambda a, b: False))
    assert firm.kinds_for_change(chloe, ref) == []
    with pytest.raises(Invalid, match="go through different stages .* a record does not change between them"):
        firm.change_kind(chloe, ref, "Policy", {})
    assert firm.records.read("Document", ref.split("/")[1])


def test_a_changed_kind_keeps_the_comments_followers_history_and_links_and_the_old_key_opens_it(firm):
    _policy_in_force(firm)
    chloe, ethan, priya = firm.member("chloe"), firm.member("ethan"), firm.member("priya")
    ref = _document(firm)
    rid = ref.split("/", 1)[1]
    other = _document(firm, keeper="priya", title="Expenses policy")
    old_key = firm.key_of(ref)
    assert old_key.startswith("DOC-")
    firm.update_record(chloe, ref, {"title": "Travel and expenses policy"})  # one more version of its own
    versions = [v["version"] for v in firm.record_history(chloe, ref)]
    live_of(firm).comment(ethan, ref, "Is the mileage rate still right?")
    firm.following.follow(ethan, ref)
    firm.db.links.insert({"_id": f"{ref}|related|{other}", "from_ref": ref, "rel": "related", "to_ref": other, "hand": True})
    firm.db.links.insert({"_id": f"{other}|related|{ref}", "from_ref": other, "rel": "related", "to_ref": ref, "hand": True})
    _stop_its_work(firm, ref)

    made = firm.change_kind(chloe, ref, "Policy", {}, comment="it is a policy, not a plain document")
    new = f"Policy/{rid}"

    assert made["resourceType"] == "Policy" and made["title"] == "Travel and expenses policy"
    assert firm.records.read("Document", rid) is None
    new_key = firm.key_of(new)  # the new kind's key, not the old one
    assert new_key.startswith("POL-") and new_key != old_key
    # the old key still opens it
    assert firm.find_key(chloe, old_key) == {"key": new_key, "ref": new, "was": old_key}
    assert firm.find_key(chloe, new_key)["ref"] == new
    # comments
    assert [c["body"] for c in live_of(firm).comments(ethan, new)] == ["Is the mileage rate still right?"]
    assert live_of(firm).comments(ethan, ref) == []
    # followers
    assert firm.following.is_following(ethan, new) and not firm.db.follows.exists({"ref": ref})
    assert "ethan" in {m["id"] for m in firm.following.followers(new)}
    # history: every earlier version, in order, then the change
    assert [v["version"] for v in firm.record_history(chloe, new)] == [*reversed(range(1, len(versions) + 2))]
    assert not firm.db.record_versions.exists({"type": "Document", "id": rid})
    said = " ".join(row["text"] for row in firm.record_timeline(chloe, new))
    assert "its kind (from controlled document to policy)" in said and "it is a policy, not a plain document" in said
    # links, to it and from it
    assert firm.db.links.exists({"from_ref": new, "rel": "related", "to_ref": other, "hand": True})
    assert firm.db.links.exists({"from_ref": other, "rel": "related", "to_ref": new, "hand": True})
    assert not firm.db.links.exists({"$or": [{"from_ref": ref}, {"to_ref": ref}]})
    assert firm.track.verify()["ok"]


def test_the_header_offers_change_kind_to_its_keeper_only_and_the_dialog_names_the_new_key(firm, web):
    _policy_in_force(firm)
    ref = _document(firm, keeper="priya")
    old_key = firm.key_of(ref)
    _stop_its_work(firm, ref)
    seen_by = {who: call(web, "GET", f"/records/{ref}", token(firm, who)) for who in ("priya", "chloe")}
    code, page = seen_by["priya"]
    assert code == 200 and f'href="/records/{ref}/kind"' in page and 'aria-label="More actions"' in page
    assert f'href="/records/{ref}/kind"' not in seen_by["chloe"][1]
    code, dialog = call(web, "GET", f"/records/{ref}/kind", token(firm, "priya"))
    assert code == 200 and "keeps its comments, followers, history and links" in dialog
    assert f"Policy: it gets a new key (POL-…). The old key, {old_key}, still opens it." in dialog
    code, refused = call(web, "GET", f"/records/{ref}/kind", token(firm, "chloe"))
    assert "only the owner or the Document controller group may" in refused and 'name="to"' not in refused
    code, _ = call(web, "POST", f"/records/{ref}/kind", token(firm, "chloe"), form={"to": "Policy"})
    assert code == 422 and firm.records.read("Document", ref.split("/")[1])
    code, _ = call(web, "POST", f"/records/{ref}/kind", token(firm, "priya"), form={"to": "Policy"})
    assert code in (200, 303) and firm.records.read("Policy", ref.split("/")[1])


# ---------------------------------------------------------------------------------------- one history, one count
def _changed(h, keeper="chloe", edits=1):
    """A document edited ``edits`` times, with none of its work under way, then changed to a policy: (old ref, new ref)."""
    _policy_in_force(h)
    ref = _document(h, keeper=keeper)
    for n in range(edits):
        h.update_record(h.member(keeper), ref, {"title": f"Travel policy {n + 1}"})
    _stop_its_work(h, ref)
    new = f"Policy/{ref.split('/', 1)[1]}"
    h.change_kind(h.member(keeper), ref, "Policy", {})
    return ref, new


def test_a_changed_kind_goes_on_counting_from_its_history_and_every_carried_version_reads_as_the_new_kind(firm):
    chloe = firm.member("chloe")
    ref, new = _changed(firm, edits=2)
    history = firm.record_history(chloe, new)
    top = max(v["version"] for v in history)
    assert [v["version"] for v in history] == list(range(top, 0, -1))        # one run of numbers, none repeated
    assert firm.record_version(new) == top                                      # and the record is at the last
    assert {v["data"]["resourceType"] for v in history} == {"Policy"}           # no version still says the old kind
    firm.update_record(chloe, new, {"title": "Travel policy, again"})
    assert firm.record_version(new) == top + 1 == max(v["version"] for v in firm.record_history(chloe, new))


def test_an_edit_started_after_a_kind_change_is_merged_against_the_version_it_started_from(firm, web):
    ref, new = _changed(firm)
    started = str(firm.record_version(new))
    firm.update_record(firm.member("priya"), new, {"title": "Priya's title"})   # someone saves while chloe has it open
    code, page = call(web, "POST", f"/records/{new}/edit", token(firm, "chloe"),
                      form={"_version": started, "title": "Chloe's title"})
    assert code == 409 and "changed title while you were editing it" in page     # a conflict to choose, not "unknown"
    assert firm.records.read(*new.split("/", 1))["title"] == "Priya's title"     # nothing of hers overwrote it


def test_a_kind_change_looks_up_the_track_once_for_every_record_asked_about_not_once_each(firm, monkeypatch):
    from nova import store
    asked = []
    real = store.Collection.find
    monkeypatch.setattr(store.Collection, "find",
                        lambda self, *a, **k: (asked.append(self.name), real(self, *a, **k))[1])
    firm._forget_kind_changes()
    refs = [_document(firm, title=f"Policy number {n}") for n in range(5)]
    asked.clear()
    with firm.kind_changes_kept():                                               # one request, or one batch of records
        assert [firm.refs_of(r) for r in refs] == [[r] for r in refs]            # none was ever changed: nothing found
        assert asked.count("events") <= 1                                        # one look, not one for each record
        asked.clear()
        assert all(firm.refs_of(r) == [r] for r in refs) and asked.count("events") == 0   # and none the next time in it
    monkeypatch.setattr(store.Collection, "find", real)
    old, new = _changed(firm, keeper="priya")
    assert firm.refs_of(new) == [new, old]                                       # a change is seen at once


def test_a_kind_change_another_process_made_is_seen_at_once_and_a_request_s_memo_is_never_kept_past_it(firm):
    ref = _document(firm)
    assert firm.refs_of(ref) == [ref]
    with firm.kind_changes_kept():
        assert firm.refs_of(ref) == [ref]
        # another process (a second hub on this database) changes a kind: its event is on the track, this hub never heard
        firm.db.events.insert({"_id": "kind-change-elsewhere", "seq": 10 ** 9, "action": "record.converted", "subject": ref,
                               "data": {"kind_change": True, "from": "Policy/" + ref.split("/")[1]}})
        assert firm.refs_of(ref) == [ref]                                         # the request in progress keeps its one look
    assert firm.refs_of(ref) == [ref, "Policy/" + ref.split("/")[1]]              # the next ask, outside it, sees the change
    with firm.kind_changes_kept():
        assert firm.refs_of(ref)[1] == "Policy/" + ref.split("/")[1]              # and so does the next request


def test_work_that_is_not_finished_in_any_stage_keeps_the_kind_and_goes_with_the_record(firm):
    _policy_in_force(firm)
    ref = _document(firm)
    _stop_its_work(firm, ref)
    chloe = firm.member("chloe")
    firm.db.runs.insert({"_id": "run-held", "id": "run-held", "workflow_id": "x", "version": 1, "title": "Review: it",
                                "record": ref, "status": "waiting", "ctx": {}, "steps": {}, "refs": [ref]})
    for stage in ("waiting", "held", "running"):
        firm.db.runs.set("run-held", {"status": stage})
        with pytest.raises(Invalid, match="work still under way"):
            firm.change_kind(chloe, ref, "Policy", {})
    firm.db.items.insert({"_id": "item-w", "id": "item-w", "status": "waiting", "run_id": "run-held",
                          "output": {"about": ref}})
    new = f"Policy/{ref.split('/', 1)[1]}"
    firm.repoint_work({ref: new})                                               # waiting work follows the record too
    assert firm.db.runs.get("run-held")["record"] == new
    assert firm.db.items.get("item-w")["output"] == {"about": new}
