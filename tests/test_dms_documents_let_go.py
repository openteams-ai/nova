"""Controlled documents say no states; their workflows do (#768). In every state, an organization from before has the same people
editing, the same lock, the same signature and the same ways, for documents and for kinds of document it made itself, with the
module's workflow and with one of its own."""
import ast
import html
import json
import re
import shutil
from pathlib import Path

import pytest

from conftest import M, item_for
from dmstree import decide, doc, open_run, package, pdf, MIME, read, ref, release_document, space
from nova import pack as packmod
from nova.hub import Invalid
from nova.web.server import App
from states_let_go import table
from test_dms_packages_let_go import everybody, same, shown
from test_dms_states_let_go import module_files
from builders import org as orgs

BEFORE = Path(__file__).parent / "data" / "dms_before_documents"
MEMO = {"id": "Memo", "extends": "Document", "label": "Memo", "plural": "Memos", "key": "MEMO", "title": "{title}", "scheme": "documents"}
REPORT = {"id": "Report", "extends": "Document", "label": "Report", "plural": "Reports", "key": "RPT", "title": "{title}",
          "scheme": "documents", "workflow": {"id": "report-flow"}}
# a report's own workflow, with fewer states than a document has
FLOW = {"id": "report-flow", "title": "How a report moves", "record": "Report",
        "start": {"to": "draft"},
        "state": [
            {"id": "draft", "label": "Draft", "work": [{"id": "write", "title": "Write the report", "kind": "task", "default_to": ["mover"],
                                                        "fields": [{"name": "change_summary", "label": "What changed", "type": "text"}]}]},
            {"id": "review", "label": "In review", "locked": True,
             "work": [{"id": "approve", "title": "Approve the report", "kind": "gate", "signer": "person", "meaning": "I approve this report",
                       "say_why": ["return"], "unsigned": ["return"]}]},
            {"id": "released", "label": "Released", "in_force": True, "locked": True, "terminal": True}],
        "edge": [{"id": "send", "label": "Send for review", "from": "draft", "to": "review", "gates": [{"gate": "dms-has-file"}]},
                 {"id": "approve", "label": "Approve", "from": "review", "to": "released"},
                 {"id": "return", "label": "Return to the author", "from": "review", "to": "draft"}]}
DOCUMENT_STATES = ("draft", "revision", "review", "released", "retiring", "superseded", "discarded", "packaged")
REPORT_STATES = ("draft", "review", "released")


def old_org(hub, tmp_path, monkeypatch, own: bool):
    """``hub`` as document control left it, with a kind of document that follows the module's workflow and one with a workflow of its
    own; ``own``: the organization has a version of its own of the module's workflow too."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", BEFORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    for kind in (MEMO, REPORT):
        hub.approve(M(hub, "amara"), "type", kind["id"], hub.propose("type", M(hub, "rana"), json.dumps(kind), "ours")["version"])
    hub.approve_workflow(M(hub, "amara"), "report-flow", hub.propose_workflow(M(hub, "rana"), json.dumps(FLOW))["version"])
    if own:
        mine = json.loads((BEFORE / "workflows" / "dms-document.json").read_text())
        mine["title"] += " (ours)"
        hub.approve_workflow(M(hub, "amara"), "dms-document", hub.propose_workflow(M(hub, "rana"), json.dumps(mine))["version"])
    return now


def upgrade(hub, tmp_path, now) -> None:
    module_files(tmp_path / "modules" / "dms", now / "dms")
    for f in ("dms-not-numbered", "dms-was-released"):
        shutil.copy(now / "dms" / "gates" / f"{f}.json", tmp_path / "modules" / "dms" / "gates")
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.approve_module_code(M(hub, owners[0]), "dms")
    try:
        hub.upgrade_module(M(hub, owners[-1]), "dms")
    except Invalid as e:
        raise AssertionError(e.problems) from None


def made(hub, kind: str, title: str, where) -> str:
    att = hub.add_file(M(hub, "sam"), kind, pdf(), f"{title}.pdf", MIME["pdf"])
    return f"{kind}/" + hub.create_record(M(hub, "sam"), kind, {"title": title, "keeper": "sam", "file": att,
                                                                 "owned_by": {"reference": ref(where)}})["id"]


def a_report(hub, state: str, where) -> str:
    r = made(hub, "Report", f"{state.capitalize()} report", where)
    if state != "draft":
        hub.move_record(M(hub, "sam"), r, "review")
    if state == "released":
        decide(hub, r, "approve", "amara", workflow="report-flow")
    return r


def a_document(hub, kind: str, state: str, where) -> str:
    if state == "packaged":
        p = package(hub, f"{kind} filing", where)
        return ref(doc(hub, "sam", f"{kind} in a package", p)) if kind == "Document" else made(hub, kind, f"{kind} in a package", p)
    r = made(hub, kind, f"{state.capitalize()} {kind.lower()}", where)
    if state == "draft":
        return r
    if state == "discarded":
        hub.update_record(M(hub, "sam"), r, {"status": "discarded", "discarded_because": "Not wanted"})
        return r
    if state == "review":
        hub.update_record(M(hub, "sam"), r, {"status": "review", "change_summary": "Written"})
        return r
    release_document(hub, r)
    if state == "revision":
        hub.update_record(M(hub, "sam"), r, {"status": "draft", "revision_reason": "Something to change"})
    if state in ("retiring", "superseded"):
        hub.update_record(M(hub, "sam"), r, {"status": "retiring", "obsolete_reason": "Replaced"})
    if state == "superseded":
        decide(hub, r, "supersede", "amara", workflow="dms-document", step="retire")
    return r


def in_every_state(hub, shelf: str = "Shelf") -> dict:
    where = space(hub, shelf)
    out = {(kind, state): a_document(hub, kind, state, where) for kind in ("Document", "Memo") for state in DOCUMENT_STATES}
    out.update({("Report", state): a_report(hub, state, where) for state in REPORT_STATES})
    return out


def said(hub, refs: dict) -> dict:
    """Every state of every kind of document as it is: ``{(kind, state, what): …}``."""
    out, people = {}, everybody(hub)
    moves = table(hub, list(refs.values()), people)
    for (kind, state), r in refs.items():
        rec = read(hub, r)
        rt = hub.type_for(hub.record_type(kind), rec)
        st, lc = rt.state_of(rec), rt.lifecycle
        out[kind, state, "state"] = (st, rec.get("revision"))
        out[kind, state, "marks"] = (lc.get("in_use") == st, *(st in (lc.get(k) or []) for k in ("locked", "terminal", "gone", "final")),
                                     st in (lc.get("revising") or []), st in ((lc.get("obsolete") or {}).get("states") or []))
        out[kind, state, "asked"] = sorted(
            (t["to"], t["label"], sorted(t["asks"]), sorted(t["requires"])) for t in lc["transition"]
            if t["by"] != "workflow" and st in t["from"] and not t.get("abandon"))
        drop = lc.get("drop_revision") or {}
        out[kind, state, "drop"] = (st in drop.get("from", ()), drop.get("label") if st in drop.get("from", ()) else None)
        out[kind, state, "abandoned"] = lc.get("abandoned", {}).get(st)
        lock = hub.package_lock(rec)
        out[kind, state, "package"] = lock and lock.hold
        out[kind, state, "signatures"] = [g["meaning"] for g in rt.signatures if not g["states"] or st in g["states"]]
        for who in people:
            head, _, ways = moves[r, who]
            out[kind, state, "means", who] = head
            # (the eleventh is how a check is written, a row's ``check`` before and a gate since: what it says is the words, the fourth)
            out[kind, state, "moves", who] = [tuple(v for i, v in enumerate(ast.literal_eval(w) if isinstance(w, str) else w) if i != 10) for w in ways]
            member = M(hub, who)
            out[kind, state, "edits", who] = (hub.may(member, "edit", rec), hub.edit_refusal(member, rt, r, rec))
    return out


def may(rows: dict) -> dict:
    """The rows with a refusal as only that: whether there is one."""
    out = {}
    for k, v in rows.items():
        if k[2] == "moves":
            out[k] = sorted(((*w[:3], w[3] is None, *w[4:]) for w in v if w[2] != "workflow" or w[3] is None), key=repr)
        elif k[2] == "edits":
            out[k] = (v[0], v[1] is None)
        else:
            out[k] = v
    return out


def keyless(rows: dict) -> dict:
    return {k: re.sub(r"\b(DOC|MEMO|RPT|DPKG)-\d+", r"\1-#", v) if isinstance(v, str) else
            [tuple(x) if isinstance(x, tuple) else re.sub(r"\b(DOC|MEMO|RPT|DPKG)-\d+", r"\1-#", str(x)) for x in v] if isinstance(v, list) else v for k, v in rows.items()}


@pytest.mark.parametrize("own", [False, True], ids=["as-shipped", "with-a-workflow-of-its-own"])
def test_every_state_of_every_kind_of_document_is_as_before(hub, tmp_path, monkeypatch, own):
    now = old_org(hub, tmp_path, monkeypatch, own)
    refs = in_every_state(hub)
    was = said(hub, refs)
    upgrade(hub, tmp_path, now)
    assert own or hub.record_type("Document").written is not None
    after = said(hub, refs)
    print(shown(was))
    same(was, after)
    # and whoever revises one made since the upgrade ends its run as before: the writing starts in a new one
    r = a_document(hub, "Document", "released", space(hub, "Revised since"))
    hub.update_record(M(hub, "sam"), r, {"status": "draft", "revision_reason": "Something to change"})
    ran = sorted(x["status"] for x in hub.db.runs.find({"record": r}))
    assert ran == ["completed", "completed", "running"] or ran == ["completed", "running"], ran
    # and those made since the upgrade: the same ways for the same people. The words of a refusal may differ, where the workflow
    # asks in another order, and what only a workflow moves along is not listed to those it refuses
    same(may(keyless(was)), may(keyless(said(hub, in_every_state(hub, "Made since")))))


STAYS = ("It no longer says states or moves: its workflow says them. Each record keeps the state it is in, and it goes on being "
         "shown.")
NOT_SO = ("follow no workflow", "Field Status is removed", "lifecycle changes")


def read_by(hub, who: str, path: str) -> str:
    page = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")[2]
    return html.unescape(page.decode())


def test_the_approver_is_told_that_the_state_stays_and_is_shown(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch, False)
    module_files(tmp_path / "modules" / "dms", now / "dms")
    notes = hub.upgrade_impact(hub.module_looked_at("dms"), ["type Document"])["type Document"]
    assert STAYS in notes and not [n for n in notes if any(x in n for x in NOT_SO)], notes
    page = read_by(hub, "amara", "/modules/dms")   # the review of the version, as its page has it
    assert STAYS in page and not [x for x in NOT_SO if x in page]
    # and a type of the module that goes into force along with another's upgrade
    src = (now / "dms" / "types" / "Document.json").read_text(encoding="utf-8")
    monkeypatch.setattr(hub, "held_beneath", lambda p: [("dms", "type", "Document", src)])
    (along,) = hub.held_along(None)
    assert STAYS in along[2] and not [n for n in along[2] if any(x in n for x in NOT_SO)], along


def test_so_is_whoever_approves_the_modules_version_of_a_type_that_waits(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch, True)   # its own version of the module's workflow too, which says no usual
    mine = json.loads((BEFORE / "types" / "Document.json").read_text())
    mine["label"] = "Controlled paper"
    hub.approve(M(hub, "amara"), "type", "Document", hub.propose("type", M(hub, "rana"), json.dumps(mine))["version"])
    upgrade(hub, tmp_path, now)
    waits = hub.db.type_versions.find_one({"type_id": "Document", "status": "proposed"})
    assert waits and waits["module"] == "dms"
    notes = hub.impact("type", "Document", waits["version"])
    assert not [n for n in notes if "follow no workflow" in n], notes
    assert "follow no workflow" not in read_by(hub, "amara", "/definitions/types/Document")


def test_a_kind_with_moves_of_its_own_is_told_what_to_do(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch, False)
    letter = {**MEMO, "id": "Letter", "label": "Letter", "plural": "Letters", "key": "LTR",
              "lifecycle": {"transition": [{"label": "Revise", "by": "workflow"}]}}
    hub.approve(M(hub, "amara"), "type", "Letter", hub.propose("type", M(hub, "rana"), json.dumps(letter), "ours")["version"])
    said_why = []
    try:
        upgrade(hub, tmp_path, now)
    except AssertionError as e:
        said_why.append(str(e))
    said_why += [row["note"] for row in hub.db.type_versions.find({"type_id": "Document", "status": "proposed"})]
    print(said_why)
    assert any("take lifecycle and package out of Letter (a workflow of its own says its states and moves), have that approved, then "
               "upgrade again" in w for w in said_why), said_why
    assert hub.record_type("Document").written is None and hub.record_type("Letter")   # and nothing is left unread


def test_a_kind_that_drops_a_signature_shares_the_workflow_that_gives_it(hub):
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    read_it = "I have read and understood this document"
    notice = {**MEMO, "id": "Notice", "label": "Notice", "plural": "Notices", "key": "NOT", "signature": [{"meaning": read_it, "drop": True}]}
    for kind in (notice, {**MEMO, "id": "ShortNotice", "extends": "Notice", "label": "Short notice", "plural": "Short notices", "key": "SNT"}):
        hub.approve(M(hub, "amara"), "type", kind["id"], hub.propose("type", M(hub, "rana"), json.dumps(kind), "ours")["version"])
        r = a_document(hub, kind["id"], "released", space(hub, kind["plural"]))
        rt = hub.type_for(hub.record_type(kind["id"]), read(hub, r))
        assert (rt.workflow["id"], rt.state_of(read(hub, r)), rt.signatures) == ("dms-document", "released", [])
    # a meaning no type above it has is a mistake still
    with pytest.raises(Invalid) as no:
        hub.propose("type", M(hub, "rana"), json.dumps({**MEMO, "signature": [{"meaning": "I have read this", "drop": True}]}), "ours")
    assert any("no signature of that meaning to drop" in p for p in no.value.problems)
    flow = json.loads((packmod.MODULES_DIR / "dms" / "workflows" / "dms-document.json").read_text())
    next(s for s in flow["state"] if s["id"] == "released")["signatures"] = ["I have read this"]
    with pytest.raises(Invalid) as no:
        hub.propose_workflow(M(hub, "rana"), json.dumps(flow))
    assert any("has no signature 'I have read this'" in p for p in no.value.problems)
