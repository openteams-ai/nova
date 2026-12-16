"""One Location for a record's place (the module's document control, UI 5.6): a space, or a folder shown by its path, offering only
the places the record may go; a start that would put a package where it cannot go is refused in its dialog, before anything runs,
so no failed run is left on the template; and a retried step that works clears the Stuck banner."""
import collections
import traceback
import re

import pytest

from conftest import M, snapshot_onto
from dmstree import build_dms, doc, folder, lib, proposal_template, read, ref, release, space, target, template, tree_of
from test_web import call, server, token  # noqa: F401 - server is a fixture


@pytest.fixture
def dms(hub):
    snapshot_onto(hub, "dmstree:dms", build_dms, modules=["dms"])
    return hub


def options(html: str, name: str) -> dict:
    """The choices of the form's select ``name``: {value: label}."""
    sel = html.split(f'<select name="{name}"', 1)[1].split("</select>", 1)[0]
    return {v: lbl for v, lbl in re.findall(r'<option value="([^"]+)"[^>]*>([^<]*)</option>', sel)}


def released_template(h):
    t = proposal_template(h)
    release(h, t["template"])
    return t


def test_a_new_documents_form_asks_one_location_and_not_in_folder_and_kept_in(dms, server):
    """(A document already made is moved, not edited: its edit form has no Location, tests/test_move_place.py.)"""
    h = dms
    rana = token(h, "rana")
    where = space(h, "Manual")
    inner = folder(h, "rana", "Procedures", where)
    code, html = call(server, "GET", "/records/Document/new", rana)
    assert code == 200
    assert html.count("Location") >= 1 and "In folder" not in html and "Kept in" not in html
    assert '<select name="owned_by"' in html and '<select name="parent"' not in html
    got = options(html, "owned_by")
    assert ref(inner) in got and ref(where) in got
    assert got[ref(inner)].startswith("Procedures (DFOLD-") and got[ref(inner)].endswith(", in Manual")   # a folder: itself first, then its path


def test_the_new_location_leaves_out_a_released_templates_folders(dms, server):
    h = dms
    rana = token(h, "rana")
    t = released_template(h)
    where = space(h, "Work")
    side = folder(h, "rana", "Side", where)
    # a new document, from nowhere in particular: every place that takes it, still none of the locked ones
    code, html = call(server, "GET", "/records/Document/new", rana)
    got = options(html, "owned_by")
    assert ref(side) in got and ref(where) in got
    assert t["vol1"] not in got and t["vol2"] not in got and t["template"] not in got and t["where"] in got


def test_a_new_document_made_from_a_folders_plus_starts_in_that_folder(dms, server):
    h = dms
    rana = token(h, "rana")
    where = space(h, "Manual")
    inner = folder(h, "rana", "Procedures", where)
    other = folder(h, "rana", "Elsewhere", where)
    code, html = call(server, "GET", f"/records/Document/new?owned_by={ref(inner)}", rana)
    assert code == 200
    got = options(html, "owned_by")
    assert ref(inner) in got and ref(other) not in got and ref(where) not in got      # that folder, and what is inside it
    assert re.search(rf'<option value="{re.escape(ref(inner))}" selected', html)
    assert '<select name="parent"' not in html


def test_use_this_template_offers_only_places_the_package_may_go(dms, server):
    h = dms
    sam = token(h, "sam")
    t = released_template(h)
    work = space(h, "Work")
    mine = folder(h, "sam", "Mine", work)
    code, html = call(server, "GET", f"/start/dms-use-template?record={t['template']}", sam)
    assert code == 200
    assert ">Location" in html or "Location<" in html or "Location " in html
    got = options(html, "where")
    assert ref(mine) in got and ref(work) in got
    assert t["vol1"] not in got and t["vol2"] not in got and t["deep"] not in got   # the template's own folders are locked
    assert t["template"] not in got                                                 # nor the source itself


def test_use_this_template_into_a_locked_folder_is_refused_in_the_dialog_and_makes_no_run(dms, server):
    h = dms
    sam = token(h, "sam")
    t = released_template(h)
    other = released_template(h)   # another released template: its folders are locked, and none of this one's own
    runs = len(h.engine.runs(record=t["template"], limit=100))
    packages = len(h.records.search("DocumentPackage", limit=None))
    code, html = call(server, "POST", "/start", sam, form={
        "_workflow": "dms-use-template", "_record": t["template"], "_fixed": "1",
        "where": other["vol1"], "title": "Into a locked folder", "keeper": "sam"})
    assert code == 422 and 'role="alert"' in html
    assert "Locked: part of the template" in html and "Pick another location" in html
    assert 'value="Into a locked folder"' in html                      # what was typed is kept
    assert len(h.engine.runs(record=t["template"], limit=100)) == runs   # no run, so nothing Stuck on the template
    assert len(h.records.search("DocumentPackage", limit=None)) == packages
    # nor its own folders
    code, html = call(server, "POST", "/start", sam, form={
        "_workflow": "dms-use-template", "_record": t["template"], "_fixed": "1",
        "where": t["vol1"], "title": "Inside itself", "keeper": "sam"})
    assert code == 422 and "cannot be kept in" in html and "inside it" in html
    # a place it may go still works
    work = space(h, "Work")
    code, _ = call(server, "POST", "/start", sam, form={
        "_workflow": "dms-use-template", "_record": t["template"], "_fixed": "1",
        "where": ref(work), "title": "Into a space", "keeper": "sam"})
    assert code == 303


def test_a_template_made_from_a_folder_is_refused_a_locked_place_in_words(dms):
    from nova.hub import Invalid
    h = dms
    t = released_template(h)
    src = folder(h, "rana", "Past proposal", space(h, "Past"))
    made = len(h.records.search("Template", limit=None))
    with pytest.raises(Invalid) as e:
        h.engine.start(M(h, "rana"), "dms-folder-to-template", record=ref(src),
                       inputs={"where": t["vol1"], "title": "Into a locked folder"})
    assert "Locked: part of the template" in " ".join(e.value.problems)
    assert len(h.records.search("Template", limit=None)) == made   # none made


def test_a_retried_step_that_works_clears_the_stuck_banner(dms, server, monkeypatch):
    h = dms
    t = released_template(h)
    work = space(h, "Work")
    real = lib(h).copy_tree
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the store was busy")
        return real(*args, **kwargs)
    monkeypatch.setattr(lib(h), "copy_tree", flaky)
    run = h.engine.start(M(h, "sam"), "dms-use-template", record=t["template"],
                         inputs={"where": ref(work), "title": "Flaky", "keeper": "sam"})
    owner = next(m["id"] for m in h.members("person") if h.is_policy_owner(h.member(m["id"])))
    page = call(server, "GET", f"/records/{t['template']}", token(h, owner))[1]
    assert "Stuck:" in page and "Try it again" in page
    h.engine.retry(h.member(owner), run["id"], "make", "it was the store")
    assert h.engine.run(run["id"])["status"] == "completed"
    page = call(server, "GET", f"/records/{t['template']}", token(h, owner))[1]
    assert "Stuck:" not in page


def test_use_this_template_lands_on_the_new_package_and_asks_little(dms, server):
    from nova.web.server import App
    from dmstree import output_of
    h = dms
    t = released_template(h)
    work = space(h, "Work")
    sam = M(h, "sam")
    html = call(server, "GET", f"/start/dms-use-template?record={t['template']}", token(h, "sam"))[1]
    form = html.split('<form method="post" action="/start"', 1)[1]
    assert 'name="title"' in form and 'value="Proposal pack"' in form            # named for the template, to change
    assert re.search(r'<select name="keeper"[^>]*>', form) and "required" not in re.search(r'<select name="keeper"[^>]*>', form).group(0)
    # started with only the place and the name: the package is held by whoever started it, and they land on it
    run = h.engine.start(sam, "dms-use-template", record=t["template"], inputs={"where": ref(work), "title": "Mine"})
    package = output_of(h, run)["package"]
    assert read(h, package)["keeper"] == "sam"
    app = App(h, dev=False)
    wf = h.workflow("dms-use-template")[0]
    assert app._opened_href(sam, wf, run) == app.record_href(package)
    assert app._opened_href(sam, wf, run) != app.record_href(t["template"])


def _offered(html: str, name: str = "where") -> dict:
    return options(html, name)


def test_a_record_stays_in_its_space_by_a_tool_and_by_an_update_and_may_move_within_it(dms):
    from nova import mcp
    from nova.hub import Invalid
    h = dms
    rana = M(h, "rana")
    mine, other = space(h, "Private"), space(h, "Elsewhere")
    here, inner = folder(h, "rana", "Here", mine), folder(h, "rana", "Inner", mine)
    away = folder(h, "rana", "Away", other)
    d = doc(h, "rana", "A document", here)
    with pytest.raises(Invalid) as e:
        h.update_record(rana, ref(d), {"owned_by": {"reference": ref(away)}})
    assert "is kept in Private: it moves only within it" in " ".join(e.value.problems)
    with pytest.raises(Invalid):
        h.update_record(rana, ref(d), {"owned_by": {"reference": ref(other)}})
    assert target(read(h, ref(d))["owned_by"]) == ref(here)
    sid = next(s["id"] for s in mcp.servers(h) if not s.get("unavailable")
               and "update_document" in {t["name"] for t in mcp.tools(h, s["id"], rana)})
    version = read(h, ref(d))["meta"]["versionId"]
    got = mcp.call_tool(h, sid, rana, "update_document", {"id": d["id"], "version": version, "owned_by": ref(away)})
    assert got.get("isError") and "owned_by: is not an argument of this tool" in str(got)   # a place is moved, not updated
    assert target(read(h, ref(d))["owned_by"]) == ref(here)
    h.update_record(rana, ref(d), {"owned_by": {"reference": ref(inner)}})                    # within its space: fine
    assert target(read(h, ref(d))["parent"]) == ref(inner)
    run = h.engine.start(M(h, "rana"), "dms-folder-to-template", record=ref(here), inputs={"where": ref(other), "title": "Elsewhere copy"})
    assert run                                                                              # a workflow makes things in another space


def test_a_place_inside_a_drafting_package_is_neither_offered_nor_accepted(dms, server):
    from nova.hub import Invalid
    h = dms
    sam = token(h, "sam")
    t = released_template(h)
    work = space(h, "Work")
    draft = template(h, "sam", "Draft template", work)
    section = folder(h, "sam", "Section", draft)                       # a folder in a template still being drafted
    plain = folder(h, "sam", "Plain", work)
    html = call(server, "GET", f"/start/dms-use-template?record={t['template']}", sam)[1]
    got = _offered(html)
    assert ref(plain) in got and ref(work) in got
    assert ref(section) not in got                                     # a package is never made inside a template
    code, html = call(server, "POST", "/start", sam, form={
        "_workflow": "dms-use-template", "_record": t["template"], "_fixed": "1",
        "where": ref(section), "title": "Into a draft", "keeper": "sam"})
    assert code == 422 and "never another" in html
    with pytest.raises(Invalid):                                       # and the server agrees
        h.create_record(M(h, "sam"), "DocumentPackage", {"title": "Into a draft", "owned_by": {"reference": ref(section)},
                                                          "parent": {"reference": ref(section)}, "keeper": "sam"})
    # what is offered is what the server accepts
    for place in (ref(plain), ref(work)):
        assert place in got
        made = h.create_record(M(h, "sam"), "DocumentPackage", {"title": f"In {place[-4:]}", "owned_by": {"reference": place},
                                                                **({"parent": {"reference": place}} if place == ref(plain) else {}),
                                                                "keeper": "sam"})
        assert made["id"]
    # the Template form says the same of its Location
    form = call(server, "GET", "/records/Template/new", sam)[1]
    assert ref(section) not in options(form, "owned_by") and ref(plain) in options(form, "owned_by")


def test_a_long_list_of_places_is_a_search_box_that_finds_any_place_by_its_path(dms, server, monkeypatch):
    from nova.web import records_pages
    monkeypatch.setattr(records_pages, "PICK", 2)
    h = dms
    sam = token(h, "sam")
    t = released_template(h)
    work = space(h, "Work")
    names = ["Alpha", "Beta", "Gamma", "Zulu"]
    made = {n: folder(h, "sam", n, work) for n in names}
    html = call(server, "GET", f"/start/dms-use-template?record={t['template']}", sam)[1]
    assert '<datalist' in html and 'name="where"' in html and "<select name=\"where\"" not in html
    key = h.records.read("DocumentFolder", made["Zulu"]["id"])["meta"]["key"]
    code, _ = call(server, "POST", "/start", sam, form={
        "_workflow": "dms-use-template", "_record": t["template"], "_fixed": "1",
        "where": f"Work › Zulu ({key})", "title": "Found by its path", "keeper": "sam"})
    assert code == 303                                                  # past the list's end, found by its path
    pkg = next(p for p in h.records.search("DocumentPackage", limit=None) if p["title"] == "Found by its path")
    assert target(pkg["owned_by"]) == ref(made["Zulu"])


def test_a_location_picker_costs_a_fixed_number_of_reads_however_many_places_there_are(dms, monkeypatch):
    from nova.web.server import App
    h = dms
    monkeypatch.setattr("nova.restrictions._TTL", 3600.0)   # the restrictions are read once a couple of seconds: a slow machine making the places must not read them again inside the count
    rana = M(h, "rana")
    top = space(h, "Many")
    app = App(h, dev=False)
    f = {"path": "owned_by", "name": "owned_by", "type": "reference", "label": "Location", "target": ["DocumentSpace", "DocumentFolder"]}

    def reads(n_more: int) -> tuple[int, int]:
        for i in range(n_more):
            inner = folder(h, "rana", f"Folder {i}", folder(h, "rana", f"Group {i}", top))
            folder(h, "rana", f"Leaf {i}", inner)
        d = doc(h, "rana", f"Doc {n_more}", top)
        h.restrictions.any()   # read before the count, as the page's own first read does
        count = {"n": 0}
        real = (h.records.read, h.records.search, h.records.read_many)

        def counting(fn):
            def inner_(*a, **k):
                count["n"] += 1
                where[" < ".join(f"{fr.name}:{fr.lineno}" for fr in traceback.extract_stack(limit=5)[-5:-1][::-1])
                      + f" {fn.__name__}{a[:1]}"] += 1
                return fn(*a, **k)
            return inner_
        where = collections.Counter()
        h.records.read, h.records.search, h.records.read_many = (counting(x) for x in real)
        try:
            options, _ = app._place_options(rana, f, [ref(top)], read(h, ref(d)))
        finally:
            h.records.read, h.records.search, h.records.read_many = real
        calls.append(where)
        return count["n"], len(options)
    calls: list = []
    (few, n_few), (many, n_many) = reads(2), reads(12)
    # nothing is read for each place or each ancestor; when it is, say which reads the second asking made that the first did not
    assert n_many > n_few + 20 and many == few, (few, many, dict(calls[1] - calls[0]), dict(calls[0] - calls[1]))


def test_a_location_choice_begins_with_what_tells_it_apart_and_keeps_its_path_as_title(dms, server):
    """A narrow select box cuts the end of a choice off: so a choice begins with its own title and key, the places
    above it come after (", in ..."), and the whole path stays as the option's title (F15, 2026-12-11)."""
    h = dms
    rana = token(h, "rana")
    where = space(h, "Manual")
    mid = folder(h, "rana", "December 2026", where)
    inner = folder(h, "rana", "Submissions", mid)
    code, html = call(server, "GET", "/records/Document/new", rana)
    assert code == 200
    sel = html.split('<select name="owned_by"', 1)[1].split("</select>", 1)[0]
    row = re.search(rf'<option value="{re.escape(ref(inner))}"[^>]*>', sel).group(0)
    shown = re.search(rf'<option value="{re.escape(ref(inner))}"[^>]*>([^<]*)</option>', sel).group(1)
    assert re.fullmatch(r"Submissions \(DFOLD-\d+\), in Manual › December 2026", shown), shown
    assert shown.startswith("Submissions") and len(shown.split(",")[0]) < 30   # the part that tells it apart is first
    assert re.search(r'title="Manual › December 2026 › Submissions \(DFOLD-\d+\)"', row), row   # the whole path stays
