"""Shared screens (issue #592): what a form shows, as a definition of its own that several record types use, each under a name of
theirs (``nova/screens.py``), and the one function that says which screen has a name on a record (``Hub.screen_for``).

Walked on a workshop that lends its tools and mends the ones that come back broken."""
import copy
import html
import json
import re
from pathlib import Path

import pytest

from conftest import M
from nova import approved
from nova import defaults, export, schema, screens, type_changes
from nova.hub import Hub, Invalid, NotFound
from nova.web.server import App
from nova.workflows import DefinitionError
from test_check_together import item
from test_seed_export import cookie, exported, restore, rows, target  # noqa: F401 - target is a fixture
from test_web import call, server, token  # noqa: F401 - server is a fixture

DESK = {"id": "desk-intake", "title": "Desk intake", "summary": "What the desk asks for",
        "tab": [{"label": "Tool", "fields": ["item", "borrower"]}, {"label": "Dates", "fields": ["due"]}]}
LOAN = {"id": "ToolLoan", "label": "Tool loan", "plural": "Tool loans", "scheme": "workshop-service", "title": "{item}",
        "field": [{"name": "item", "label": "Item", "type": "string", "required": True},
                  {"name": "borrower", "label": "Borrower", "type": "string"},
                  {"name": "due", "label": "Due back", "type": "date"},
                  {"name": "deposit", "label": "Deposit", "type": "decimal", "scale": 2},
                  {"name": "note", "label": "Note", "type": "text"}],
        "screens": {"create": "desk-intake", "edit": "desk-intake"}}
REPAIR = {**LOAN, "id": "ToolRepair", "label": "Tool repair", "plural": "Tool repairs",
          "field": [*(f for f in LOAN["field"] if f["name"] != "deposit"),
                    {"name": "fault", "label": "What is wrong", "type": "text"}],
          "screens": {"create": "desk-intake"}}


def but(doc, **keys):
    return {**copy.deepcopy(doc), **keys}


def without(doc, name):
    return but(doc, field=[f for f in doc["field"] if f["name"] != name])


def put(hub, kind, *docs):
    """Each proposed by one policy owner and approved by another, in the order given."""
    for doc in docs:
        hub.approve(M(hub, "amara"), kind, doc["id"], hub.propose(kind, M(hub, "rana"), json.dumps(doc))["version"])


def desk(hub):
    put(hub, "screen", DESK)
    put(hub, "type", LOAN, REPAIR)


def refused(hub, kind, doc) -> list[str]:
    with pytest.raises(Invalid) as err:
        hub.propose(kind, M(hub, "rana"), json.dumps(doc))
    return err.value.problems


def form(hub, server, rtype, who="amara"):  # noqa: F811
    code, page = call(server, "GET", f"/records/{rtype}/new", token(hub, who))
    assert code == 200, page
    return page[page.index("<main"):]


def asks(page) -> list[str]:
    """The names of the controls of a form, in its order, one for each field."""
    names = re.findall(r'<(?:input|select|textarea)\b[^>]*?\bname="([A-Za-z][\w.]*)"', page)
    return list(dict.fromkeys(n for n in names if not n.startswith("_")))


# ---------------------------------------------------------------------------------------------------------- one screen, two types
def test_two_types_share_a_screen_and_one_change_of_it_shows_on_both(hub, server):  # noqa: F811
    desk(hub)
    for rtype in ("ToolLoan", "ToolRepair"):
        page = form(hub, server, rtype)
        assert asks(page)[:3] == ["item", "borrower", "due"] and "note" not in asks(page)
        assert "<legend>Tool</legend>" in page and "<legend>Dates</legend>" in page
    put(hub, "screen", but(DESK, tab=[{"label": "Tool", "fields": ["item", "note", "borrower", "due"]}]))
    for rtype in ("ToolLoan", "ToolRepair"):
        assert asks(form(hub, server, rtype))[:4] == ["item", "note", "borrower", "due"]
        assert hub.definition_versions("type", rtype)[0]["version"] == 1   # neither type changed


def test_which_screen_has_a_name_on_a_record_is_one_question_with_one_answer(hub):
    put(hub, "screen", DESK, {"id": "sign-off", "title": "Sign off", "tab": [{"fields": ["note"]}]})
    own = {"id": "return", "tab": [{"label": "Back", "fields": ["due", "note"]}]}
    put(hub, "type", but(LOAN, screens={**LOAN["screens"], "sign-off": "sign-off"}, screen=[own]))
    rt = hub.record_type("ToolLoan")
    rec = hub.create_record(M(hub, "amara"), "ToolLoan", {"item": "Torque wrench"})
    got = {name: (sc.id, sc.title, sc.fields) for name, sc in hub.screens_of(rt, rec).items()}
    assert got == {"create": ("desk-intake", "Desk intake", ["item", "borrower", "due"]),
                   "edit": ("desk-intake", "Desk intake", ["item", "borrower", "due"]),
                   "return": ("return", "", ["due", "note"]), "sign-off": ("sign-off", "Sign off", ["note"])}
    assert list(got)[:2] == ["create", "edit"]   # the actions first
    assert hub.screen_for(rt, "view", rec) is None and hub.screen_for(rt, "triage", rec) is None


def test_the_name_may_be_the_value_of_a_field_of_the_record(hub):
    """The other way to read "the name is a field in the record": what is held there is asked for as any name is, a name no screen
    has is answered with none, and nothing had to know the names beforehand."""
    put(hub, "screen", DESK, {"id": "sign-off", "title": "Sign off", "tab": [{"fields": ["note"]}]})
    put(hub, "type", but(LOAN, field=[*LOAN["field"], {"name": "next_screen", "label": "Next screen", "type": "string"}],
                         screens={**LOAN["screens"], "sign-off": "sign-off"}))
    rt, amara = hub.record_type("ToolLoan"), M(hub, "amara")
    rec = hub.create_record(amara, "ToolLoan", {"item": "Torque wrench", "next_screen": "sign-off"})
    assert hub.screen_for(rt, rec["next_screen"], rec).fields == ["note"]
    rec = hub.update_record(amara, f"ToolLoan/{rec['id']}", {"next_screen": "elsewhere"})
    assert hub.screen_for(rt, rec["next_screen"], rec) is None


# ---------------------------------------------------------------------------------------------------------- what is refused
def test_a_screen_naming_a_field_one_of_its_types_lacks_is_refused_with_the_type_named(hub):
    desk(hub)
    says = ["Tool repair has no field 'deposit', which its create screen, Desk intake, shows"]
    more = but(DESK, tab=[*DESK["tab"], {"label": "Money", "fields": ["deposit"]}])
    assert refused(hub, "screen", more) == says   # the loan has one
    # proposed while both had it, and approved once one had lost it: refused at the approval too
    put(hub, "type", but(REPAIR, field=[*REPAIR["field"], LOAN["field"][3]]))
    version = hub.propose("screen", M(hub, "rana"), json.dumps(more))["version"]
    put(hub, "type", REPAIR)
    with pytest.raises(Invalid) as err:
        hub.approve(M(hub, "amara"), "screen", "desk-intake", version)
    assert err.value.problems == says
    assert hub.screen("desk-intake").fields == ["item", "borrower", "due"]


def test_a_type_that_cannot_show_a_screen_it_names_is_refused(hub):
    desk(hub)
    assert refused(hub, "type", without(REPAIR, "due")) == [
        "Tool repair has no field 'due', which its create screen, Desk intake, shows"]
    assert refused(hub, "type", but(REPAIR, screens={"create": "desk-intake", "triage": "front-desk"})) == [
        "screens: triage: there is no screen 'front-desk'"]
    must = but(REPAIR, field=[*REPAIR["field"][:-1], {**REPAIR["field"][-1], "required": True}])
    assert refused(hub, "type", must) == ["fault is required on Tool repair, so its create screen, Desk intake, shows it"]
    put(hub, "type", but(must, screens={"edit": "desk-intake"}))   # only a new record needs it asked for


def test_what_only_a_move_gives_is_not_on_a_shared_form_but_is_on_the_page(hub):
    put(hub, "screen", but(DESK, tab=[{"fields": ["item", "why"]}]))
    moved = but(LOAN, field=[*LOAN["field"], {"name": "why", "label": "Why", "type": "text", "by": "move"},
                             {"name": "status", "label": "Status", "type": "choice", "choices": ["out", "lost"]}],
                lifecycle={"field": "status", "initial": "out", "terminal": ["lost"],
                           "transition": [{"from": ["out"], "to": "lost", "asks": ["why"]}]})
    says = "why of Tool loan is \"by\": \"move\", given only by the move that asks for it, not on its {} screen, Desk intake"
    assert refused(hub, "type", moved) == [says.format("create"), says.format("edit")]
    put(hub, "type", but(moved, screens={"view": "desk-intake"}))
    assert hub.screen_for(hub.record_type("ToolLoan"), "view").fields == ["item", "why"]


@pytest.mark.parametrize("change,says", [
    ({"id": "Desk"}, "id: give the screen an id"),
    ({"id": "new"}, "id: give the screen an id"),
    ({"title": ""}, "title: give the screen a title"),
    ({"tab": []}, "tab: a list of the screen's tabs"),
    ({"tab": [{"label": "Tool", "fields": []}]}, "tab: a screen shows at least one field"),
    ({"tab": {"label": "Tool"}}, "tab: a list of the screen's tabs"),
    ({"tab": [{"label": "Tool", "feilds": ["item"]}]}, 'unknown key "feilds" (did you mean "fields"?)'),
    ({"tab": [{"label": "A", "fields": ["item"]}, {"label": "B", "fields": ["item"]}]}, "item is on two tabs"),
    ({"type": "ToolLoan"}, "unknown key 'type'"),
])
def test_a_screen_that_is_not_one_is_refused_in_words(change, says):
    with pytest.raises(DefinitionError, match=re.escape(says)):
        screens.parse(json.dumps({**DESK, **change}))


@pytest.mark.parametrize("change,says", [
    ({"screens": ["desk-intake"]}, "screens: each name its records have a shared screen under"),
    ({"screens": {"Sign off": "desk-intake"}}, "screens: 'Sign off' is not a name for a screen"),
    ({"screens": {"create": 1}}, "screens: create: the id of a shared screen, not 1"),
    ({"screen": [{"id": "intake", "on": ["create"], "fields": ["item"]}]},
     "screens: create is its own screen intake already: a name has one screen"),
    ({"screens": {"won": "desk-intake"}, "screen": [{"id": "won", "fields": ["item"]}]},
     "screens: won is its own screen won already: a name has one screen"),
])
def test_a_name_means_one_screen_and_is_written_one_way(change, says):
    with pytest.raises(DefinitionError, match=re.escape(says)):
        schema.parse(json.dumps({**LOAN, **change}))


def test_a_move_opens_a_screen_the_type_has_its_own_or_shared():
    doc = but(LOAN, field=[*LOAN["field"], {"name": "status", "type": "choice", "choices": ["out", "lost"]}],
              screens={"lost": "desk-intake"},
              lifecycle={"field": "status", "initial": "out", "terminal": ["lost"],
                         "transition": [{"from": ["out"], "to": "lost", "screen": "lost"}]})
    assert schema.parse(json.dumps(doc)).lifecycle["transition"][0]["screen"] == "lost"
    with pytest.raises(DefinitionError, match="there is no screen 'lost'"):
        schema.parse(json.dumps(but(doc, screens={})))


# ---------------------------------------------------------------------------------------------------------- change control
def test_a_new_type_and_its_new_screen_come_into_force_together(hub):
    """Neither can be approved before the other: the type needs the screen, and the screen shows what the type now requires."""
    pair = [item("type", LOAN), item("screen", DESK)]
    assert refused(hub, "type", LOAN)[0] == "screens: create: there is no screen 'desk-intake'"
    tid = hub.propose_together(M(hub, "rana"), pair)["together"]
    assert hub.names_together(tid) == "the Tool loan record type and the Desk intake screen"
    hub.approve_together(M(hub, "amara"), tid)
    must = but(LOAN, field=[*LOAN["field"][:-1], {**LOAN["field"][-1], "required": True}])
    shows = but(DESK, tab=[*DESK["tab"], {"label": "More", "fields": ["note"]}])
    assert refused(hub, "type", must) == ["note is required on Tool loan, so its create screen, Desk intake, shows it"]
    got = hub.check_together([item("type", must), item("screen", shows)])
    assert [g["problems"] for g in got] == [[], []]
    short = hub.check_together([item("type", must), item("screen", but(DESK, title="Desk"))])
    assert short[1]["problems"] == ["note is required on Tool loan, so its create screen, Desk, shows it"]


def test_a_screen_in_use_is_not_retired(hub):
    desk(hub)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    with pytest.raises(Invalid) as err:
        hub.retire(rana, "screen", "desk-intake", "not used")
    assert str(err.value) == ("it is still in use: the Tool loan record type has it as its create and edit screen: change the type "
                              "first; the Tool repair record type has it as its create screen: change the type first")
    put(hub, "type", but(LOAN, screens={}), but(REPAIR, screens={}))
    hub.retire(rana, "screen", "desk-intake", "not used")
    hub.approve_retirement(amara, "screen", "desk-intake")
    assert hub.screen("desk-intake") is None
    with pytest.raises(NotFound):
        hub.retire(rana, "screen", "desk-intake", "again")


def test_the_approver_reads_what_a_screen_changes_and_where(hub):
    put(hub, "screen", DESK)
    assert hub.impact("screen", "desk-intake", 1)[0].startswith("It is shown on") is False
    put(hub, "type", LOAN, REPAIR)
    new = but(DESK, tab=[{"label": "Tool", "fields": ["item", "borrower", "note"]}])
    version = hub.propose("screen", M(hub, "rana"), json.dumps(new))["version"]
    notes = hub.impact("screen", "desk-intake", version)
    assert notes[:3] == ["It is shown on Tool loan (create, edit), Tool repair (create).", "It shows note too.",
                         "It no longer shows due: a record keeps what it holds there."]
    old = hub.record_type("ToolLoan")
    later = hub.draft_type(json.dumps(but(LOAN, screens={"create": "desk-intake", "view": "desk-intake"})))
    notes = hub.impact_of("type", "ToolLoan", old, later)
    assert "Its view screen is Desk intake." in notes and "It has no edit screen of its own any more." in notes


# ---------------------------------------------------------------------------------------------------------- types under a type
def test_a_type_under_another_shows_its_parents_screen_and_the_fields_it_adds(hub):
    put(hub, "screen", DESK, {"id": "short", "title": "Short", "tab": [{"fields": ["item"]}]})
    put(hub, "type", LOAN)
    kind = {"id": "LongLoan", "label": "Long loan", "extends": "ToolLoan",
            "field": [{"name": "until", "label": "Until", "type": "date"}]}
    put(hub, "type", kind)
    of = lambda t, n: [(x["label"], x["fields"]) for x in hub.screen_for(hub.record_type(t), n).tabs]  # noqa: E731
    parent = [("Tool", ["item", "borrower"]), ("Dates", ["due"])]
    assert of("LongLoan", "create") == [*parent, ("Long loan", ["until"])] and of("ToolLoan", "create") == parent
    put(hub, "type", {"id": "YearLoan", "label": "Year loan", "extends": "LongLoan", "field": [{"name": "renewed", "type": "date"}]})
    assert of("YearLoan", "create")[-2:] == [("Long loan", ["until"]), ("Year loan", ["renewed"])]
    # what it says itself for a name stands in its parent's place, whichever way either says it
    put(hub, "type", but(kind, screens={"create": "short"}))
    assert of("LongLoan", "create") == [("", ["item"])] and of("LongLoan", "edit")[-1] == ("Long loan", ["until"])
    put(hub, "type", but(kind, screen=[{"id": "mine", "on": ["create"], "fields": ["item", "until"]}]))
    assert of("LongLoan", "create") == [("", ["item", "until"])] and of("LongLoan", "edit")[:2] == parent
    put(hub, "type", but(kind, screens={"create": "short"}))
    put(hub, "type", but(LOAN, screens={}, screen=[{"id": "both", "on": ["create", "edit"], "fields": ["item", "note"]}]))
    assert of("LongLoan", "create") == [("", ["item"])] and of("LongLoan", "edit") == [("", ["item", "note"]), ("Long loan", ["until"])]
    assert of("ToolLoan", "create") == [("", ["item", "note"])]


def test_a_parent_that_drops_a_field_its_kind_still_shows_is_refused(hub):
    put(hub, "screen", DESK, {"id": "money", "title": "Money", "tab": [{"fields": ["item", "deposit"]}]})
    put(hub, "type", LOAN, {"id": "LongLoan", "label": "Long loan", "extends": "ToolLoan", "screens": {"triage": "money"}})
    assert refused(hub, "type", without(LOAN, "deposit")) == [
        "LongLoan would no longer hold: Long loan has no field 'deposit', which its triage screen, Money, shows"]


def test_a_screen_says_a_base_field_by_its_name_whatever_each_type_calls_it(hub):
    """A visit keeps the booking's reason as ``reason_text``: a screen for bookings of any kind says ``reason``."""
    rt = hub.record_type("Visit")
    held = rt.base_map["reason"]["fields"][0]
    sc = screens.parse(json.dumps({"id": "booked", "title": "Booked", "tab": [{"fields": ["reason", "status"]}]}))
    assert held == "reason_text" and rt.field("reason") is None
    assert screens.as_shown(rt, "triage", sc).fields == [held, "status"] and screens.misfits(rt, "triage", sc) == []


# ---------------------------------------------------------------------------------------------------------- as before
def shown(hub, app, rtype) -> dict:
    """Everything that reads a type's screens, for one type: its forms, its page, an export, a list and a proposed change."""
    rt, me = hub.record_type(rtype), M(hub, "amara")
    plain = lambda s: re.sub(r"-\d+(?=[\"-])", "-N", s)  # noqa: E731 - a control's own number
    rec = next(iter(hub.records.search(rtype, limit=1)), None)
    out = {op: plain(app._inputs(rt, rec if op == "edit" else {}, me, op)) for op in ("create", "edit")}
    out["files"] = [f["name"] for f in app._new_files(rt, me)]
    out["in a list"] = [f["name"] for f in schema.in_place_fields(rt, hub.screen_for(rt, "edit"))]
    out["taken"] = {op: app._from_form(rt, {f["path"]: "2" for f in rt.fields if f["type"] in ("string", "text")}, partial=True, op=op)
                    for op in ("create", "edit")}
    out["compared"] = type_changes.compare(rt, rt, hub.screen_for).changed
    out["asked"] = type_changes._form(rt, hub.screen_for)
    if rec:
        page = app.page_record({"me": me, "query": {}, "path": f"/records/{rtype}/{rec['id']}", "headers": {}}, rtype, rec["id"])
        out["page"] = re.findall(r"<table class='kv rec-details'>.*?</table>", str(page), re.S)[:1]
        out["export"] = export.record_rows(hub, me, rt, rec)
    return out


def test_every_types_forms_and_page_are_the_same_whether_a_screen_is_its_own_or_shared(hub):
    """The screens the workshop's types draw themselves, made definitions of their own: nothing anyone sees differs."""
    app, seen = App(hub, dev=True), set()
    for rtype in sorted(hub.type_ids()):
        rt = hub.record_type(rtype)
        ops = {op: rt.own_screen(op) for op in schema.OPS if rt.own_screen(op)}
        if not ops:
            continue
        before = shown(hub, app, rtype)
        doc = json.loads(json.dumps(schema.remarks.raw(schema.own_text(hub._active_row("type", rtype)["source"]))))
        names = {}
        for op, sc in ops.items():
            sid = f"{rtype.lower()}-{sc.id}"
            if sid not in names.values():
                put(hub, "screen", {"id": sid, "title": f"{rtype} {sc.id}", "tab": sc.tabs})
            names[op] = sid
        moves = {t.get("screen") for t in (doc.get("lifecycle") or {}).get("transition", [])}
        doc["screen"] = [{**x, "on": []} for x in doc["screen"] if x["id"] in moves]
        put(hub, "type", {**doc, "screens": names})
        now = hub.record_type(rtype)
        assert not any(now.own_screen(op) for op in schema.OPS) and [n for n in now.screen_names if n in schema.OPS] == list(ops)
        assert shown(hub, app, rtype) == before, rtype
        seen |= set(ops)
    assert seen >= {"create", "edit"}


def test_a_shared_view_screen_is_the_records_page_and_its_export(hub):
    put(hub, "screen", {"id": "facts", "title": "Facts", "tab": [{"label": "Lent", "fields": ["borrower", "item"]},
                                                              {"label": "Money", "fields": ["deposit"]}]})
    put(hub, "type", but(LOAN, screens={"view": "facts"}))
    amara = M(hub, "amara")
    rec = hub.create_record(amara, "ToolLoan", {"item": "Torque wrench", "borrower": "Sam Lee", "deposit": "20", "note": "kept"})
    rt = hub.record_type("ToolLoan")
    assert [label for label, _ in export.record_rows(hub, amara, rt, rec)[:3]] == ["Borrower", "Item", "Deposit"]
    page = lambda **q: str(App(hub, dev=True).page_record({"me": amara, "query": q, "path": "/", "headers": {}}, "ToolLoan", rec["id"]))  # noqa: E731
    first, money = page(), page(tab="screen-money")
    nav = first[first.index('<nav class="tabs" id="tabs"'):]
    assert re.findall(r'#tabs"[^>]*>(.*?)</a>', nav)[:2] == ["Lent", "Money"]
    kv, every = re.findall(r"<table class='kv(?: rec-details)?'>.*?</table>", first, re.S)[:2]
    its = re.search(r"<table class='kv rec-details'>.*?</table>", money, re.S)[0]
    assert "Sam Lee" in kv and "Torque wrench" not in kv and every.index("Sam Lee") < every.index("Torque wrench")   # the title is said above
    assert "Deposit" not in kv + every
    assert "Deposit" in its and "Torque wrench" not in its and "kept" not in kv + its


def test_what_a_form_did_not_show_is_neither_taken_nor_offered_in_a_list(hub, server):  # noqa: F811
    desk(hub)
    amara, tok = M(hub, "amara"), token(hub, "amara")
    code, _ = call(server, "POST", "/records/ToolLoan", tok, form={"item": "Torque wrench", "note": "slipped in"})
    rec = hub.records.search("ToolLoan")[0]
    assert code == 303 and rec["item"] == "Torque wrench" and "note" not in rec
    rt = hub.record_type("ToolLoan")
    assert [f["name"] for f in schema.in_place_fields(rt, hub.screen_for(rt, "edit"))] == ["item", "borrower", "due"]
    assert call(server, "GET", f"/records/ToolLoan/{rec['id']}/field/due", tok)[0] == 200
    code, page = call(server, "GET", f"/records/ToolLoan/{rec['id']}/field/note", tok)
    assert code == 422 and "Note is not changed in a list" in html.unescape(page)
    view = {"id": "loans", "title": "Loans", "widget": [{"title": "Loans", "kind": "table", "source": "records", "type": "ToolLoan",
                                                         "columns": ["note"], "edit": True}]}
    with pytest.raises(Invalid) as err:
        hub.save_view(M(hub, "rana"), json.dumps(view))
    says = err.value.problems
    assert len(says) == 1 and says[0].endswith("(those are: item, borrower, due)")
    assert not hub.edit_refusal(amara, rt, f"ToolLoan/{rec['id']}", rec)   # the screen gives no access and takes none


def test_a_type_with_a_shared_screen_is_given_none_by_default():
    """The base organization tabs a long form of a type that says nothing of its screens, and only of such a type."""
    many = [{"name": f"f{n}", "type": "string"} for n in range(20)]
    says = schema.parse(json.dumps(but(LOAN, field=[*LOAN["field"], *many], screens={"view": "facts"})))
    silent = schema.parse(json.dumps(but(LOAN, field=[*LOAN["field"], *many], screens={})))
    on = type("Catalog", (), {"pack": type("Pack", (), {"on_base": True})()})()
    assert defaults.enabled(on)
    assert defaults.screen(on, silent, schema.form_fields(silent)) and defaults.screen(on, says, schema.form_fields(says)) is None


# ---------------------------------------------------------------------------------------------------------- the pages
def test_a_screen_is_read_written_and_approved_on_its_own_pages(hub, server):  # noqa: F811
    rana, amara = token(hub, "rana"), token(hub, "amara")
    assert 'href="/records/ScreenDefinition"' in call(server, "GET", "/records/Setup/setup", rana)[1]
    assert "How to write a screen" in call(server, "GET", "/define/screens/new?as=json", rana)[1]
    code, page = call(server, "POST", "/define/screens/propose", rana, form={"source": json.dumps({**DESK, "tab": []}), "note": "x"})
    assert code == 200 and "a list of the screen's tabs" in html.unescape(page)
    code, _ = call(server, "POST", "/define/screens/propose", rana, form={"source": json.dumps(DESK), "note": "for the desk"})
    assert code == 303
    page = html.unescape(call(server, "GET", "/define/screens/desk-intake", amara)[1])
    assert "No record type uses it yet" in page and "/define/screens/desk-intake/1/approve" in page
    assert call(server, "POST", "/define/screens/desk-intake/1/approve", amara, form={})[0] == 303
    put(hub, "type", LOAN, REPAIR)
    page = call(server, "GET", "/define/screens/desk-intake", amara)[1]
    used = page[page.index("Where it is used"):]
    assert '<a href="/define/types/ToolLoan">Tool loan</a>: create, edit' in used and "Tool repair</a>: create" in used
    assert "It cannot be retired while it is in use" in used
    assert "shown on Tool loan, Tool repair" in call(server, "GET", "/records/ScreenDefinition", amara)[1]
    page = call(server, "GET", "/define/types/ToolLoan", amara)[1]
    assert 'Create: <a href="/define/screens/desk-intake">Desk intake</a>' in page


def test_the_type_builder_says_nothing_of_the_screens_a_type_shares_and_keeps_them(hub, server):  # noqa: F811
    from test_type_form import _build, _BuilderForm, _own
    desk(hub)
    rana = token(hub, "rana")
    page = call(server, "GET", "/define/types/ToolLoan/edit", rana)[1]
    assert "b-screens" not in page and "desk-intake" not in page.partition('<form')[0]
    assert "Also written in this type" in page and "Screens shared with other record types" in page
    text = _own(_build(server, rana, _BuilderForm(page).pairs, "json"))
    assert text["screens"] == LOAN["screens"] and "screen" not in text


# ---------------------------------------------------------------------------------------------------------- export and import
def test_an_export_carries_the_screens_and_another_instance_shows_them(hub, tmp_path, monkeypatch, target):  # noqa: F811
    desk(hub)
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    # (beside those Nova made of what the workshop's types draw, which travel too, and are not made a second time)
    written = rows(path, "screen_versions")
    assert [r["_id"] for r in written if r["author"] != approved.HUB["id"]] == ["desk-intake@1"]
    again = restore(path, monkeypatch, tmp_path, target())
    assert sorted(r["_id"] for r in again.db.screen_versions.find({})) == sorted(r["_id"] for r in written)
    assert again.verify()["ok"], again.verify()["problems"]
    assert again.screen_for(again.record_type("ToolLoan"), "create").fields == ["item", "borrower", "due"]


def test_an_export_from_before_there_were_screens_loads_as_it_did(hub, tmp_path, monkeypatch, target):  # noqa: F811
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    assert [r for r in rows(path, "screen_versions") if r["author"] != approved.HUB["id"]] == []
    before = {t: {n: sc.tabs for n, sc in hub.screens_of(rt).items()} for t, rt in hub.record_types().items()}
    again: Hub = restore(path, monkeypatch, tmp_path, target())
    assert {t: {n: sc.tabs for n, sc in again.screens_of(rt).items()} for t, rt in again.record_types().items()} == before
    assert {d["row"]["author"] for d in again.definitions("screen")} == {approved.HUB["id"]}   # (only what Nova made)
    desk(again)
    assert again.screen_for(again.record_type("ToolRepair"), "create").id == "desk-intake"


# ---------------------------------------------------------------------------------------------------------- the rule
def test_only_the_hub_is_asked_which_screen_a_record_has():
    """A type answers for the screens it draws itself and for no other (``own_screen``), so a reader that asked it would show a
    record without the screen it shares. The pages of a specification also match: they say in words what a type's usual screen is, for the
    list of screens they edit, and show no record on it. ``web/screen_kind.py`` asks it to make a screen written in a type one of its own,
    ``origins.py`` to say which module a screen came with, ``screen_rows.py`` to carry what a type draws into a screen of its
    own, and the page of a specification's change to say whether a name would be left with none."""
    top = Path(schema.__file__).parent
    asks = re.compile(r"\.own_screen\b|\.screens(\.(get|items|values)\b|\[)|\.shared_screens\.get\b")
    found = {p.relative_to(top.parent).as_posix() for d in (top, top.parent / "modules") for p in d.rglob("*.py") if asks.search(p.read_text())}
    assert found == {"nova/schema.py", "nova/catalog.py", "nova/type_changes.py", "nova/specification_effects.py", "nova/web/specification_screens.py",
                     "nova/web/screen_kind.py", "nova/origins.py", "nova/screen_rows.py",
                     "nova/web/specification_changes.py"}
