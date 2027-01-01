"""A record type's page opens on a preview (``nova/web/type_preview.py``): the states of its workflow and its create form, as
controls nobody can fill in, with what the form does not ask for in groups below it. It is the create form's own code, so it
says the same; it names no person and no record, and hides nothing from a reader who may not fill a field in.

Walked on an equipment loan added to the test-only sailing school (tests/packs/sailing-school)."""

import copy
import re
import shutil
import threading
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import defs
from measure_page import _measure
from nova import remarks
from nova.hub import Hub
from nova.web.server import App, make_handler
from nova.workflows import DefinitionError
from station import firm  # noqa: F401  (the field station, with the document module it is built on)
from test_narrow_a11y import _ratio
from test_web import call, token

SRC = Path(__file__).parent / "packs" / "sailing-school"

EQUIPMENT = {"id": "Equipment", "label": "Equipment", "plural": "Equipment", "scheme": "sail-requests", "title": "{name}",
             "field": [{"name": "name", "label": "Name", "type": "string", "required": True},
                       {"name": "status", "label": "Status", "type": "choice", "choices": ["ready", "mending"], "required": True}],
             "lifecycle": {"field": "status", "initial": "ready", "transition": [
                 {"from": ["ready"], "to": "mending", "label": "Mend it"}, {"from": ["mending"], "to": "ready", "label": "Mended"}]}}
LOAN = {
    "id": "Loan", "label": "Equipment loan", "plural": "Equipment loans", "scheme": "sail-requests",
    "summary": "Something the school lends.", "workflow": {"id": "lend"},
    "field": [
        {"name": "title", "label": "What for", "type": "string", "required": True, "help": "in a few words"},
        {"name": "status", "label": "Status", "type": "choice", "choices": ["asked", "lent", "returned", "lost"], "required": True},
        {"name": "item", "label": "Item", "type": "reference", "target": ["Equipment"], "required": True},
        {"name": "borrower", "label": "Borrower", "type": "member", "required": True},
        {"name": "helpers", "label": "Helpers", "type": "member", "list": True},
        {"name": "days", "label": "Days", "type": "number", "unit": "d"},
        {"name": "deposit", "label": "Deposit", "type": "decimal", "scale": 2, "scheme": "sailors"},
        {"name": "size", "label": "Size", "type": "choice", "choices": ["small", "large"], "default": "large"},
        {"name": "kept_at", "label": "Kept at", "type": "choice",
         "choices": ["dock", "loft", "shed", "van", "office", "locker"], "labels": {"van": "The van"}},
        {"name": "insured", "label": "Insured", "type": "boolean"},
        {"name": "asked_on", "label": "Asked on", "type": "date", "default": "today"},
        {"name": "terms", "label": "Terms", "type": "markdown"},
        {"name": "form", "label": "Signed form", "type": "attachment"},
        {"name": "parts", "label": "Parts", "type": "table", "column": [
            {"name": "part", "label": "Part", "type": "string"},
            {"name": "packed_by", "label": "Packed by", "type": "member"},
            {"name": "back", "label": "Came back", "type": "boolean", "by": "workflow"}]},
        {"name": "returned_on", "label": "Returned on", "type": "date", "by": "workflow"},
        {"name": "received_by", "label": "Received by", "type": "member", "by": "workflow"},
        {"name": "damage", "label": "Damage", "type": "table", "by": "workflow", "column": [
            {"name": "what", "label": "What broke", "type": "string"}]},
        {"name": "why_lost", "label": "Why it is lost", "type": "text", "by": "move"},
        {"name": "place", "label": "Place in line", "type": "string", "show": False}],
    "lifecycle": {"field": "status", "initial": "asked", "final": ["returned", "lost"], "terminal": ["lost"],
                  "abandoned": {"asked": "asked", "lent": "lent"}, "transition": [
        {"from": ["lent"], "to": "lost", "label": "Write it off", "asks": ["why_lost"]}]}}
LEND = {
    "id": "lend", "title": "Lend equipment", "record": "Loan", "summary": "A coach lends it and takes it back.",
    "start": {"to": "asked"},
    "state": [
        {"id": "asked", "label": "Asked for", "work": [{
            "id": "hand", "title": "Hand it over", "kind": "task", "persons_only": True,
            "fields": [{"name": "checked", "label": "What you checked", "type": "text"}]}]},
        {"id": "lent", "label": "Out on loan", "work": [{
            "id": "take", "title": "Take it back", "kind": "task", "persons_only": True,
            "fields": [{"name": "found", "label": "How it came back", "type": "text"}]}]},
        {"id": "returned", "label": "Back", "tone": "done", "terminal": True}],
    "edge": [{"id": "handed", "label": "Handed over", "from": "asked", "to": "lent"},
             {"id": "taken", "label": "Taken back", "from": "lent", "to": "returned"}]}
PEOPLE = ("Ruth MacLeod", "Gus Fraser", "Nell Landry")


@pytest.fixture
def school(tmp_path, monkeypatch):
    """The sailing school lending its equipment. Ruth leads it; Gus, a coach, may not edit what the deposit is filed under."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    root = tmp_path / "saltmarsh"
    shutil.copytree(SRC, root)
    for t in (EQUIPMENT, LOAN):
        defs.write(root / "types" / t["id"], t)
    defs.write(root / "workflows" / "lend", LEND)

    def lists(d):
        next(s for s in d["schemes"] if s["id"] == "sail-requests")["record_types"].extend(["Equipment", "Loan"])
        d["access"]["workflows"]["lend"] = {"start": ["sail-lead"], "exits": {"handed": ["sail-coach"], "taken": ["sail-coach"]}}
    defs.edit(root / "pack", lists)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    h.create_record(h.member("ruth"), "Equipment", {"name": "Spare jib"})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=False)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield h, f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


class _Controls(HTMLParser):
    """The controls of a form: each with its words, whether it is required, what it offers, whether a disabled group holds
    it, and the headings of the groups it is in. Hidden inputs, which nobody meets, are left out."""

    def __init__(self):
        super().__init__()
        self.found: list[dict] = []
        self._sets: list[dict] = []     # the fieldsets open here
        self._label = self._words = self._ctl = None
        self._unit = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "fieldset":
            self._sets.append({"legend": "", "disabled": "disabled" in a})
        elif tag == "legend":
            self._words = "legend"
        elif tag == "label":
            self._label = {"text": ""}
        elif tag == "span" and "unit" in a.get("class", ""):
            self._unit = True
        elif tag == "option" and self._ctl:
            self._ctl["options"].append("")
        elif tag in ("input", "select", "textarea") and a.get("type") != "hidden":
            self._ctl = {"name": a.get("name", ""), "kind": a.get("type", "text") if tag == "input" else tag, "label": self._label,
                         "aria": a.get("aria-label", ""), "required": "required" in a, "options": [], "unit": "",
                         "checked": "checked" in a, "value": a.get("value", ""),
                         "disabled": "disabled" in a or any(s["disabled"] for s in self._sets), "sets": list(self._sets)}
            self.found.append(self._ctl)
            if tag == "input":
                self._last, self._ctl = self._ctl, None

    def handle_endtag(self, tag):
        if tag == "fieldset":
            self._sets.pop()
        elif tag == "legend":
            self._words = None
        elif tag == "label":
            self._label = None
        elif tag in ("select", "textarea"):
            self._ctl = None
        elif tag == "span":
            self._unit = False

    def handle_data(self, data):
        if self._ctl:
            if self._ctl["options"]:
                self._ctl["options"][-1] += data
        elif self._words:
            self._sets[-1]["legend"] += data
        elif self._unit and self.found:
            self.found[-1]["unit"] += data
        elif self._label is not None:
            self._label["text"] += data


def _controls(html: str) -> list[dict]:
    p = _Controls()
    p.feed(html)
    return p.found


def _page(school, who: str = "ruth", tid: str = "Loan") -> str:
    hub, srv = school
    code, page = call(srv, "GET", f"/define/types/{tid}", token(hub, who))[:2]
    assert code == 200
    return page


def _preview(page: str) -> str:
    return page[page.index('<section class="type-preview">'):page.index("</section>", page.index('<section class="type-preview">'))]


def _group(c: dict) -> str:
    """The group of the preview a control is in: the fieldset inside the one that holds it all."""
    return c["sets"][1]["legend"]


BELOW = ("Written by the workflow", "Asked for in a move", "Kept, not shown")


def _says(c: dict, looked_up: bool) -> tuple:
    """What a control says of its field. Whom and which records a field offers is not compared (``looked_up``)."""
    own = [s["legend"] for s in c["sets"] if s["legend"].rstrip(" *") in ("Size", "Parts")]
    return (c["name"], (c["label"] or {}).get("text", ""), c["aria"], *own, c["kind"], c["required"], c["unit"], c["checked"],
            c["value"] if c["kind"] in ("radio", "checkbox") else "", None if looked_up else tuple(c["options"]))


def test_the_preview_asks_what_the_create_form_asks_in_the_same_order(school):
    """Order, labels, required, choices, units and starting choice, for each field the form has."""
    hub, srv = school
    create = call(srv, "GET", "/records/Loan/new", token(hub, "ruth"))[1]
    create = create[create.index("data-modal-body"):create.index('<div class="filters"><button class="primary">')]
    people = lambda c: c["name"] in ("item", "borrower", "helpers") or c["name"].endswith(".packed_by")  # noqa: E731
    real = [_says(c, people(c)) for c in _controls(create) if c["name"] != "helpers"]
    shown = [_says(c, people(c)) for c in _controls(_preview(_page(school))) if _group(c) not in BELOW and c["name"] != "helpers"]
    assert shown == real
    names = list(dict.fromkeys(n.split(".")[0] for n, *_ in real))
    assert set(names) == {"title", "item", "borrower", "days", "deposit", "size", "kept_at", "insured", "asked_on", "terms",
                          "form", "parts"}
    by_name = {c["name"]: c for c in _controls(_preview(_page(school)))}
    assert by_name["days"]["unit"] == "d" and "The van" in by_name["kept_at"]["options"]
    assert by_name["title"]["required"] and by_name["borrower"]["required"] and not by_name["days"]["required"]
    assert by_name["helpers"]["label"]["text"] == "Helpers" and _group(by_name["helpers"]) not in BELOW


def test_what_the_form_does_not_ask_for_is_in_its_own_group(school):
    preview = _preview(_page(school))
    got = {g: [] for g in BELOW}
    for c in _controls(preview):
        if _group(c) in BELOW:
            got[_group(c)].append(c["name"])
    assert got == {"Written by the workflow": ["returned_on", "received_by", "damage.0.what"],
                   "Asked for in a move": ["why_lost"], "Kept, not shown": ["place"]}
    assert "Asked for in: Write it off" in preview          # the move is named
    assert "The workflow writes: Came back." in preview     # a column of a table the form asks for
    assert not any(c["name"] == "status" for c in _controls(preview))   # the states say it


def test_the_preview_names_nobody_and_no_record_and_says_what_a_field_takes(school):
    preview = _preview(_page(school))
    for name in (*PEOPLE, "Spare jib"):
        assert name not in preview, name
    for c in _controls(preview):
        if c["name"] in ("item", "borrower", "helpers", "received_by") or c["name"].endswith(".packed_by"):
            assert c["kind"] == "select" and c["options"] == [""], c
    assert "Links to Equipment</small>" in preview and "A person</small>" in preview and "A person (several)</small>" in preview
    assert "Starts as today</small>" in preview


def test_every_control_of_the_preview_is_labelled_and_disabled(school):
    preview = _preview(_page(school))
    found = _controls(preview)
    assert len(found) > 20
    for c in found:
        assert c["disabled"], c
        assert (c["label"] or {}).get("text", "").strip(" *") or c["aria"], c
    assert list(dict.fromkeys(c["sets"][0]["legend"] for c in found)) == [
        "Preview: create an equipment loan", "Preview: what the form does not ask for"]
    ids = re.findall(r'\bid="([^"]+)"', preview)
    assert len(ids) == len(set(ids)) and set(re.findall(r'aria-describedby="([^"]+)"', preview)) <= set(ids)
    assert 'class="markdown"' not in preview and "data-grid" not in preview   # nothing the page's script would make live


def test_a_second_preview_on_the_page_repeats_no_id(school):
    hub, _ = school
    app = App(hub, dev=False)
    two = app.type_preview(hub.record_type("Loan")) + app.type_preview(hub.record_type("Loan"))
    ids = re.findall(r'\bid="([^"]+)"', two)
    assert ids and len(ids) == len(set(ids))


def test_a_reader_who_may_not_fill_a_field_in_sees_it_in_the_preview(school):
    hub, srv = school
    assert 'name="deposit"' not in call(srv, "GET", "/records/Loan/new", token(hub, "gus"))[1]
    plain = lambda who: re.sub(r"(f-[A-Za-z0-9_-]+?)-\d+(?=[-\"])", r"\1", _preview(_page(school, who)))  # noqa: E731
    assert 'name="deposit"' in plain("gus") and plain("gus") == plain("ruth")


def test_the_states_are_the_workflow_s_with_none_marked_as_current(school):
    preview = _preview(_page(school))
    strip = preview[preview.index('<ol class="wfs'):preview.index("</ol>")]
    assert re.findall(r'<li class="([\w-]+)">', strip) == ["wfs-any"] * 3
    assert "aria-current" not in strip and "not yet" not in strip and "(done)" not in strip
    assert [strip.index(w) for w in ("Asked for", "Out on loan", "Back")] == sorted(
        strip.index(w) for w in ("Asked for", "Out on loan", "Back"))
    assert 'The states of its workflow, <a href="/workflows/lend">Lend equipment</a>.' in preview
    assert "It can also be: Lost." in preview
    # a type with no workflow says the states are its own; one with no states has none
    assert "The type's own states: it names no workflow." in _preview(_page(school, tid="Equipment"))
    assert "<ol" not in _preview(_page(school, tid="Craft"))


def test_the_preview_comes_first_with_the_table_and_the_text_folded_under_it(school):
    page = _page(school)
    places = [page.index(w) for w in ('<section class="type-preview">', "<summary>What it keeps</summary>",
                                      "<h3>Who decides</h3>", "<summary>The text of v1 (JSON)</summary>")]
    assert places == sorted(places)


READ = """
const probe = document.createElement('canvas').getContext('2d');
const hex = (c) => { probe.fillStyle = c; return probe.fillStyle; };
const back = (n) => { while (n) { const c = getComputedStyle(n).backgroundColor; if (c !== 'rgba(0, 0, 0, 0)') return hex(c); n = n.parentElement; } return '#ffffff'; };
const faded = (n) => { let o = 1; while (n) { o *= Number(getComputedStyle(n).opacity); n = n.parentElement; } return o; };
return {page: document.documentElement.scrollWidth,
        read: [...document.querySelectorAll('.preview-form :is(input:not([type=hidden]),select,textarea)')].map(c => {
          const n = c.matches('.opt-input') ? c.closest('label') : c;
          return {name: c.name, off: c.matches(':disabled'), fg: hex(getComputedStyle(n).color), bg: back(n), shown: faded(n)}; })};
"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [390, 1280])
def test_the_preview_s_disabled_controls_read_and_fit(school, width):
    """Drawn with Nova's own style sheet: nothing dimmed, 4.5:1, and nothing wider than a phone."""
    page = ('<!doctype html><meta charset=utf-8><link rel="stylesheet" href="/static/app.css"><body><main>'
            f'{_preview(_page(school))}</section></main></body>')
    got = _measure(page, width, READ)
    assert got["page"] <= width and len(got["read"]) > 20
    for c in got["read"]:
        assert c["off"] and c["shown"] == 1 and _ratio(c["fg"], c["bg"]) >= 4.5, c


def test_every_type_of_a_larger_organization_is_previewed_with_each_of_its_fields(firm):  # noqa: F811
    """The document module's types and the test-only field station's: tables, files, parts of other records, stamps."""
    app = App(firm, dev=False)
    for tid, rt in firm.record_types().items():
        preview = app.type_preview(rt)
        found = _controls(preview)
        assert all(c["disabled"] and ((c["label"] or {}).get("text", "").strip(" *") or c["aria"]) for c in found), tid
        drawn = {c["name"] for c in found}
        for f in rt.fields:
            path = f["path"].removesuffix(".*")
            said = (rt.lifecycle and f["path"] == rt.lifecycle["path"]          # the states
                    or rt.part_of and f["name"] == rt.part_of["field"]          # "Part of a ..."
                    or any(g["path"].startswith(f["path"] + ".") for g in rt.fields))   # its parts are fields
            assert said or path in drawn or any(n.startswith(path + ".") for n in drawn), f"{tid}.{f['name']}"
        ids = re.findall(r'\bid="([^"]+)"', preview)
        assert len(ids) == len(set(ids)), tid
    # a stop its workflow keeps ("Being drafted") is inside a status, which is not said again as another state
    assert firm.record_type("Briefing").states() == ["draft", "released"]
    preview = app.type_preview(firm.record_type("Briefing"))
    assert "It can also be" not in preview and preview.count(">Being drafted<") == 1
    assert "Follows from where the record is kept · Links to " in app.type_preview(firm.record_type("Template"))


@pytest.mark.parametrize("where, at", [("title", lambda d: d["field"][0]),
                                       ("parts.part", lambda d: next(f for f in d["field"] if f["name"] == "parts")["column"][0])])
def test_a_type_cannot_mark_its_own_field_as_a_preview(school, where, at):
    """``_preview`` draws a field whoever reads it, so it is the preview's to set: a type whose text gives it to a field, or to
    a table's column, is refused."""
    hub, _ = school
    doc = copy.deepcopy(LOAN)
    hub.check_definition("type", remarks.dumps(doc))          # the type itself is accepted
    at(doc)["_preview"] = "form"
    with pytest.raises(DefinitionError) as refused:
        hub.check_definition("type", remarks.dumps(doc))
    assert any('unknown key "_preview"' in p for p in refused.value.problems), (where, refused.value.problems)


def test_a_preview_leaves_the_real_forms_hiding_what_a_member_may_not_write(school):
    """The preview marks copies: after one is drawn the type's own fields are as they were, and the create and edit forms,
    drawn from them, still leave out the field Gus may not write."""
    hub, srv = school
    ruth, gus = hub.member("ruth"), hub.member("gus")
    item = hub.records.search("Equipment")[0]["id"]
    loan = hub.create_record(ruth, "Loan", {"title": "Regatta", "status": "asked", "borrower": "gus",
                                            "item": {"reference": f"Equipment/{item}"}})["id"]
    app, rt = App(hub, dev=False), hub.record_type("Loan")
    before = copy.deepcopy(rt.fields)
    assert 'name="deposit"' in app.type_preview(rt)
    for op, rec in (("create", None), ("edit", hub.records.read("Loan", loan))):
        for me, sees in ((gus, False), (ruth, True)):
            form = app._inputs(rt, rec, me, op)
            assert 'name="title"' in form and ('name="deposit"' in form) is sees, (op, me["id"])
    assert rt.fields == before
    # and as the pages serve them, once the server has drawn the preview
    _page(school)
    for path in ("/records/Loan/new", f"/records/Loan/{loan}?edit=1"):
        for who, sees in (("gus", False), ("ruth", True)):
            code, page = call(srv, "GET", path, token(hub, who))
            assert code == 200 and 'name="title"' in page and ('name="deposit"' in page) is sees, (path, who)
