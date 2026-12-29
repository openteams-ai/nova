"""Making a record takes one path (UI 5.7): a type a workflow makes (the SBIR batch and submission, ``made_by``) is started only by that
workflow, so Start and a folder's "+" never offer it bare; Start lists only what can be started from there, with whole descriptions,
and is hidden when there is nothing; and the quality manual is never offered an SBIR batch. Built on the test organization of the SBIR module."""
import re

import pytest

from conftest import M
from nova import schema, specifications
from nova.drawings import DRAWING_SCHEME
from nova.hub import Denied
from nova.web.outline import adder
from nova.web.server import App
from test_sbir import firm, opened, web  # noqa: F401 - fixtures and a helper
from test_web import call, token


def test_the_sbir_types_name_the_workflow_that_makes_them(firm):
    assert firm.record_type("SbirBatch").made_by["workflow"] == "sbir-batch"
    assert firm.record_type("SbirPackage").made_by["workflow"] == "sbir-batch"
    assert schema.made_only_by_workflow(firm.record_type("SbirBatch")) == firm.record_type("SbirBatch").made_by["says"]
    assert firm.workflow("sbir-batch") and firm.workflow("sbir-batch")   # each names a workflow that is there
    assert firm.record_type("Document").made_by is None                                         # a document is made by hand


def test_a_made_by_that_is_not_a_workflow_and_some_words_is_refused():
    base = {"id": "Handout", "label": "Handout", "scheme": "documents", "field": [{"name": "note"}]}
    import json
    ok = schema.parse(json.dumps({**base, "made_by": {"workflow": "intake", "says": "the intake workflow makes one"}}))
    assert ok.made_by == {"workflow": "intake", "says": "the intake workflow makes one"}
    for bad in ("intake", {"workflow": "intake"}, {"says": "words"}, {"workflow": "", "says": "words"},
                {"workflow": "intake", "says": "words", "when": "never"}):
        with pytest.raises(schema.DefinitionError) as e:
            schema.parse(json.dumps({**base, "made_by": bad}))
        assert "made_by" in e.value.problems[0]


def test_start_offers_no_bare_sbir_batch_or_submission_and_nothing_made_by_hand_is_lost(firm, web):
    tok = token(firm, "priya")
    code, page = call(web, "GET", "/start", tok)
    assert code == 200
    assert "/records/SbirBatch/new" not in page and "/records/SbirPackage/new" not in page
    assert "/records/Document/new?from=start" in page and "/records/Space/new?from=start" in page
    priya = firm.member("priya")
    assert not firm.may_create(priya, "SbirBatch") and not firm.may_create(priya, "SbirPackage")
    assert firm.may_create(priya, "Document")
    # the form of one says who makes it, instead of an empty form
    code, page = call(web, "GET", "/records/SbirBatch/new", tok)
    assert code == 403 and "made by a workflow" in page and "Review a month&#x27;s new topics" in page
    # and nobody makes one by hand any other way
    space = firm.records.search("Space", limit=None)[0]
    with pytest.raises(Denied) as e:
        firm.create_record(priya, "SbirBatch", {"title": "By hand", "period": "2026-12", "owned_by": {"reference": f"Space/{space['id']}"}})
    assert "made by a workflow" in str(e.value)
    code, page = call(web, "POST", "/records/SbirPackage", tok, form={"title": "By hand"})
    assert code in (403, 422) and "made by a workflow" in page


def test_start_lists_only_what_can_be_started_from_it_with_each_description_whole(firm, web):
    tok = token(firm, "priya")
    page = call(web, "GET", "/start", tok)[1]
    wf = firm.workflow("sbir-batch")[0]
    said = " ".join(wf.summary.split())
    assert wf.title.replace("'", "&#x27;") in page and 0 < len(said) <= 200 and said.startswith("Opens a batch of new solicitation topics")   # short: says what it does
    shown = " ".join(" ".join(wf.summary.split()).split())
    text = re.sub(r"<[^>]+>", "", page).replace("&#x27;", "'").replace("&amp;", "&").replace("&quot;", '"')
    assert shown in " ".join(text.split())                                    # whole: no ellipsis
    # work about a record that is there is started on that record: its names make no sense in a list
    for title in ("Use this template", "Fill in its fields", "Make a template from this folder", "Take an SBIR submission to the agency&#x27;s answer"):
        assert title not in page, title
    for w in firm.workflows():
        if w["workflow"].record and not (w["workflow"].new_record or w["workflow"].makes):
            assert f'href="/start/{w["workflow"].id}"' not in page


def test_a_space_that_takes_no_sbir_batch_is_not_offered_one_by_its_folders_plus(firm, web):
    priya = firm.member("priya")
    manual = firm.create_record(priya, "Space", {**firm.space_defaults("Space"), "name": "Quality manual"})
    mref = f"Space/{manual['id']}"
    procedures = firm.create_record(priya, "DocumentFolder", {"title": "Procedures", "owned_by": {"reference": mref}})
    pref = f"DocumentFolder/{procedures['id']}"
    app = App(firm, dev=False)
    adds = adder(app, priya, firm.outline_kinds("Space"))
    for node in ({"ref": mref, "rec": manual}, {"ref": pref, "rec": procedures}):
        said = [words for words, _ in adds(node)]
        assert "New controlled document" in said and "New document folder" in said
        assert not any("SBIR" in words for words in said), said
    page = call(web, "GET", f"/records/{pref}", token(firm, "priya"))[1]
    assert "SbirBatch/new" not in page and "SbirPackage/new" not in page and "SBIR batch" not in page.split("Procedures", 1)[1][:3000]
    # the SBIR space's own folders (the batch made there by its workflow) offer none by hand either
    ref = opened(firm)
    page = call(web, "GET", f"/records/{ref}", token(firm, "priya"))[1]
    assert "/records/SbirBatch/new" not in page and "/records/SbirPackage/new" not in page


def test_start_is_hidden_when_there_is_nothing_to_start(firm, web):
    home = call(web, "GET", "/", token(firm, "priya"))[1]
    assert 'href="/start" data-modal accesskey="c"' in home
    jacob = firm.member("jacob")                                      # holds nothing of it: only what Nova lets everybody write, which an approval puts in use
    assert {t for t, rt in firm.record_types().items() if firm.may_create(jacob, t)} == {"Drawing", *specifications.KINDS}
    page = call(web, "GET", "/start", token(firm, "jacob"))[1]
    assert set(re.findall(r'href="/records/(\w+)/new\?from=start"', page)) == {"Drawing", *specifications.KINDS} and 'href="/start/' not in page
    everyone = "group:everyone#member"
    firm.authz.delete([(f"scheme:{s}", "creator", everyone) for s in (DRAWING_SCHEME, specifications.SCHEME)])   # and an organization may narrow that
    assert not App(firm, dev=False).has_start({"me": jacob})
    page = call(web, "GET", "/", token(firm, "jacob"))[1]
    assert 'href="/start"' not in page
    code, page = call(web, "GET", "/start", token(firm, "jacob"))      # reached by its address it says so
    assert code == 200 and "There is nothing you may create or start" in page


NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}


def _submission_in(firm, folder_ref, batch):
    """An SBIR submission as the organization's own automation makes one (outside any run), kept in a folder."""
    return firm.create_record(NOVA, "SbirPackage", {"title": "Sensor topic", "topic_number": "DEMO-1", "batch": {"reference": batch},
                                                    "parent": {"reference": folder_ref},
                                                    "owned_by": {"reference": folder_ref}, "keeper": "ethan"},
                              start_workflow=False)


def test_only_a_run_of_its_own_workflow_makes_a_record_that_names_one(firm):
    from conftest import snapshot_hub  # noqa: F401
    priya = firm.member("priya")
    space = firm.records.search("Space", limit=None)[0]
    folder = firm.create_record(priya, "DocumentFolder", {"title": "Submissions", "owned_by": {"reference": f"Space/{space['id']}"}})
    ref = opened(firm)                                                   # its own run made the batch
    other = next(r for r in firm.engine.runs(record=ref, limit=50) if r["workflow_id"] == "sbir-batch")
    fref = f"DocumentFolder/{folder['id']}"
    data = {"title": "Sensor topic", "topic_number": "DEMO-1", "batch": {"reference": ref}, "parent": {"reference": fref}, "owned_by": {"reference": fref}, "keeper": "ethan"}
    firm.create_record(NOVA, "SbirPackage", data, run_id=other["id"], start_workflow=False)          # its workflow's own run: fine
    copying = firm.engine.start(priya, "dms-folder-to-template", record=fref, inputs={"where": f"Space/{space['id']}", "title": "A template"})
    with pytest.raises(Denied):                                          # a run of any other workflow is not
        firm.create_record(NOVA, "SbirPackage", data, run_id=copying["id"], start_workflow=False)
    with pytest.raises(Denied):
        firm.create_record(NOVA, "SbirBatch", {"title": "Another", "period": "2027-01", "owned_by": {"reference": fref}}, run_id=copying["id"])


def test_a_template_made_from_a_folder_holding_a_batch_holds_a_plain_document_and_starts_no_batch_workflow(firm):
    """A record only its own workflow makes (the batch, ``made_by``) in a folder is copied into a template as a plain document,
    and copying it starts none of its workflows."""
    priya = firm.member("priya")
    ref = opened(firm)                                                   # the batch, kept in its month's folder
    batch = firm.records.read(*ref.split("/", 1))
    mref = batch["parent"]["reference"]
    sref = firm.owner_chain(batch)[-1]
    runs = lambda: sorted(r["id"] for r in firm.engine.runs(limit=500) if r["workflow_id"].startswith("sbir-"))   # noqa: E731
    before = runs()
    run = firm.engine.start(priya, "dms-folder-to-template", record=mref, inputs={"where": sref, "title": "December as a template"})
    assert firm.engine.run(run["id"])["status"] == "completed"
    tpl = next(t for t in firm.records.search("Template", limit=None) if t["title"] == "December as a template")
    made = [firm.records.read(*r.split("/", 1)) for r in firm.owned_below(f"Template/{tpl['id']}")]
    assert made and all(r["resourceType"] == "Document" for r in made) and batch["title"] in [r["title"] for r in made]
    assert len(firm.records.search("SbirBatch", limit=None)) == 1 and firm.records.read(*ref.split("/", 1))
    assert runs() == before                                              # no batch, monthly or submission workflow started


def test_a_current_place_outside_a_members_reach_is_not_named(firm):
    priya, jacob = firm.member("priya"), firm.member("jacob")
    space = next(x for x in firm.records.search("Space", limit=None) if x["name"] == "SBIR Documents")   # the private one
    secret = firm.create_record(priya, "DocumentFolder", {"title": "Hidden month", "owned_by": {"reference": f"Space/{space['id']}"}})
    sref = f"DocumentFolder/{secret['id']}"
    app = App(firm, dev=False)
    f = {"path": "where", "name": "where", "type": "reference", "target": ["Space", "DocumentFolder"], "label": "Location"}
    options, many = app._place_options(jacob, f, [sref], None)
    assert dict(options)[sref] == sref and not many                         # the address as it was, no title or path
    assert "Hidden month" not in str(options) and "SBIR Documents" not in str(options)
    idx = firm.places(jacob).load(["Space", "DocumentFolder"])
    assert not idx.reaches(sref) and "SBIR Documents" not in idx.label(sref).replace("…", "")


def test_a_folder_s_location_label_starts_with_its_space_for_a_member_who_reads_the_space_and_leaks_nothing_to_one_who_does_not(firm):
    priya, jacob = firm.member("priya"), firm.member("jacob")
    space = next(x for x in firm.records.search("Space", limit=None) if x["name"] == "SBIR Documents")   # the private one
    folder = firm.create_record(priya, "DocumentFolder", {"title": "Label month", "owned_by": {"reference": f"Space/{space['id']}"}})
    fref, sref = f"DocumentFolder/{folder['id']}", f"Space/{space['id']}"
    # a field that offers only folders loads only folders: the space above is another type, read as one record when it is asked for
    mine = firm.places(priya).load(["DocumentFolder"])
    assert mine.reaches(sref) and mine.label(fref).startswith("SBIR Documents › ") and not mine.label(fref).startswith("…")
    theirs = firm.places(jacob).load(["DocumentFolder"])
    assert not theirs.reaches(sref) and "SBIR Documents" not in theirs.label(fref)    # its title is not leaked


def test_whether_start_has_anything_stops_at_the_first_and_is_worked_once_for_a_request(firm, monkeypatch):
    app = App(firm, dev=False)
    calls = []
    real = app._may_create
    monkeypatch.setattr(app, "_may_create", lambda me, t: calls.append(t) or real(me, t))
    req = {"me": firm.member("priya")}
    assert app.has_start(req) is True and len(calls) <= 3
    seen = len(calls)
    assert app.has_start(req) is True and len(calls) == seen              # asked once for the request


def test_who_could_start_the_monthly_check_may_start_the_batch_s_own_workflow(firm):
    """Its own list named who starts sbir-monthly, which is gone: the module's upgrade carries it over, once, and leaves a list there is."""
    def starters():
        return firm.workflow_lists("sbir-batch")["start"]

    def upgrade():
        firm._defs_reset()
        firm.db.set_setting("pack_upgrades_done", [u for u in firm.db.get_setting("pack_upgrades_done") or [] if u != "sbir-6-batch-list"])
        firm.run_pack_upgrades()
    assert starters() == ["sbir-lead"]
    firm.authz.write([("workflow:sbir-monthly", "starter", "group:sbir-manager#member")])
    upgrade()
    assert starters() == ["sbir-lead"]
    firm.authz.delete([("workflow:sbir-batch", "starter", "group:sbir-lead#member")])
    upgrade()
    assert starters() == ["sbir-manager"]
    sbir = next(m for m in firm.pack.modules if m.id == "sbir")
    assert "sbir-monthly" in sbir.organization["replaces"] and "sbir-monthly" not in {w["workflow"].id for w in firm.workflows()}
