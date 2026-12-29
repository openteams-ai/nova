"""Links made by hand (``[[link]]``), on the neutral boatyard: the picker offers what a person may read (narrowed to the
same owner only when the link says so), a link may refuse records in some states, each side of a link shows it in the
link's own words with its state and an Unlink that asks first, a widget's ``via`` and a check's ``linked`` read hand
links, and a back section offers a New with the reference filled in, never on an ended owner."""
import re
import tomllib
import urllib.parse
from types import SimpleNamespace

import pytest

from conftest import snapshot_hub
from nova import views_query
from nova.hub import Invalid
from nova.web.records_pages import RecordPages
from nova.web.server import App
from test_core_is_neutral import NEUTRAL
from test_groups_access import a_yard, new_keys

UNA = {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}

REPAIR = '''
id = "Repair"
key = "REP"
label = "Repair"
plural = "Repairs"
scheme = "berths"
title = "{what}"
[[field]]
name = "what"
type = "string"
required = true
[[field]]
name = "vessel"
type = "reference"
target = ["Vessel"]
rel = "repair-of"
back = "Repairs"
[[field]]
name = "stage"
type = "choice"
choices = ["open", "waiting", "done"]
[lifecycle]
terminal = ["done"]
field = "stage"
initial = "open"
final = ["done"]
[[lifecycle.transition]]
from = ["open"]
to = "waiting"
[[lifecycle.transition]]
from = ["waiting"]
to = "open"
[[lifecycle.transition]]
from = ["open", "waiting"]
to = "done"
'''
INSPECTION = '''
id = "Inspection"
key = "INS"
label = "Inspection"
plural = "Inspections"
scheme = "berths"
title = "{what}"
[[field]]
name = "what"
type = "string"
required = true
[[field]]
name = "repair"
type = "reference"
target = ["Repair"]
rel = "inspects"
back = "Inspections"
'''
DEFECT = '''
id = "Defect"
key = "DEF"
label = "Defect"
plural = "Defects"
scheme = "berths"
part_of = "vessel"
title = "{what}"
[[field]]
name = "what"
type = "string"
required = true
[[field]]
name = "vessel"
type = "reference"
target = ["Vessel"]
rel = "subject"
required = true
[[link]]
rel = "same-vessel"
label = "Found in the survey"
to = ["Survey"]
same_owner = true
[[link]]
rel = "any-survey"
label = "Seen in the survey"
to = ["Survey"]
[[link]]
rel = "fixed-by"
label = "Fixed by"
to = ["Repair"]
back = "Defects it fixes"
refuse_states = ["done"]
'''
SNAG = '''
id = "Snag"
key = "SNG"
label = "Snag"
plural = "Snags"
scheme = "berths"
title = "{what}"
[[field]]
name = "what"
type = "string"
required = true
[[field]]
name = "stage"
type = "choice"
choices = ["open", "closed"]
[lifecycle]
terminal = ["closed"]
field = "stage"
initial = "open"
final = ["closed"]
[[lifecycle.transition]]
from = ["open"]
to = "closed"
[[link]]
rel = "fixed-by"
label = "Fixed by"
to = ["Repair"]
back = "Snags it fixes"
'''


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    for src in (REPAIR, INSPECTION, DEFECT, SNAG):
        tid = tomllib.loads(src)["id"]
        h.approve(finn, "type", tid, h.propose("type", una, src, "links")["version"])
    ref = lambda t, r: f"{t}/{r['id']}"  # noqa: E731
    wren = h.create_record(una, "Vessel", {"name": "Wren", "hull": "NS 1"})
    petrel = h.create_record(una, "Vessel", {"name": "Petrel", "hull": "NS 2"})
    on_wren = h.create_record(una, "Survey", {"vessel": {"reference": ref("Vessel", wren)}, "finding": "Worn rudder bearing"})
    on_petrel = h.create_record(una, "Survey", {"vessel": {"reference": ref("Vessel", petrel)}, "finding": "Soft keel"})
    bare = h.create_record(una, "Vessel", {"name": "Plover", "hull": "NS 3"})
    defect = h.create_record(una, "Defect", {"what": "Play in the rudder", "vessel": {"reference": ref("Vessel", wren)}})
    lone = h.create_record(una, "Defect", {"what": "A crack", "vessel": {"reference": ref("Vessel", bare)}})
    open_repair = h.create_record(una, "Repair", {"what": "Refit the bearing", "vessel": {"reference": ref("Vessel", wren)}})
    done_repair = h.create_record(una, "Repair", {"what": "Repack the stuffing box", "vessel": {"reference": ref("Vessel", wren)}})
    h.move_record(una, ref("Repair", done_repair), "done")
    return {"wren": ref("Vessel", wren), "bare": ref("Vessel", bare), "on_wren": ref("Survey", on_wren),
            "on_petrel": ref("Survey", on_petrel), "defect": ref("Defect", defect), "lone": ref("Defect", lone),
            "open": ref("Repair", open_repair), "done": ref("Repair", done_repair)}


@pytest.fixture
def boat(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h, ids = snapshot_hub("handlinks", NEUTRAL, _build, result=True)
    _Where.app = App(h, dev=True)
    return h, ids, _Where.app, h.member("una")


def get(app, path):
    code, _, body = app.handle("GET", path, UNA, b"")
    return code, body.decode()


def post(app, path, **form):
    code, head, body = app.handle("POST", path, {**UNA, "content-type": "application/x-www-form-urlencoded"},
                                  urllib.parse.urlencode(form).encode())
    return code, head, body.decode()


class _Where:
    app = None


def page_of(ref):
    return _Where.app.record_href(ref)


# ------------------------------------------------------------------------------------------------ the picker
def test_a_link_offers_every_record_of_its_types_the_person_may_read_unless_it_says_same_owner(boat):
    h, ids, app, una = boat
    code, page = get(app, f"{page_of(ids['defect'])}/link?rel=any-survey")
    assert code == 200 and ids["on_wren"] in page and ids["on_petrel"] in page   # another vessel's survey too
    code, page = get(app, f"{page_of(ids['defect'])}/link?rel=same-vessel")
    assert ids["on_wren"] in page and ids["on_petrel"] not in page                # the same vessel's only


def test_a_same_owner_link_refuses_a_record_of_another_owner_in_words(boat):
    h, ids, app, una = boat
    with pytest.raises(Invalid, match="same vessel"):
        h.link(una, ids["defect"], "same-vessel", ids["on_petrel"])
    assert h.link(una, ids["defect"], "same-vessel", ids["on_wren"])["changed"] is True
    assert h.link(una, ids["defect"], "any-survey", ids["on_petrel"])["changed"] is True  # no narrowing said
    h.unlink(una, ids["defect"], "same-vessel", ids["on_wren"])
    h.unlink(una, ids["defect"], "any-survey", ids["on_petrel"])


def test_the_picker_has_a_search_box_and_narrows_by_it(boat):
    h, ids, app, una = boat
    code, page = get(app, f"{page_of(ids['defect'])}/link?rel=any-survey&q=keel")
    assert 'type="search"' in page and ids["on_petrel"] in page and ids["on_wren"] not in page


def test_an_empty_picker_names_the_owner_type_and_its_address_pattern_is_valid_under_the_v_flag(boat):
    h, ids, app, una = boat
    code, page = get(app, f"{page_of(ids['lone'])}/link?rel=same-vessel")   # Plover has no survey
    assert "of the same vessel" in page and "person" not in page.split('data-modal-body')[1].split("<form")[1]
    pattern = page.split('pattern="', 1)[1].split('"', 1)[0].replace("&#x27;", "'")
    assert pattern == r"[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_.\-]+"                # no bare \w or an unescaped hyphen


def test_the_picker_finds_a_record_by_what_the_person_may_read_of_it(tmp_path, monkeypatch):
    """The words of a field with an access list of its own find a record for who is on that list, and for nobody else, and are in no
    title; and a type's records are offered once each, whatever kinds of it there are."""
    slip = {"id": "Slip", "label": "Slip", "plural": "Slips", "scheme": "logbooks", "title": "{note} {code}", "part_of": "vessel",
            "field": [{"name": "note", "type": "string", "required": True}, {"name": "code", "type": "string", "scheme": "private-logbooks"},
                      {"name": "vessel", "type": "reference", "target": ["Vessel"], "rel": "subject", "required": True}],
            "link": [{"rel": "beside", "label": "Beside", "to": ["Slip"]}, {"rel": "same-boat", "label": "Of the same boat", "to": ["Slip"], "same_owner": True}]}
    kind = {"id": "LongSlip", "extends": "Slip", "label": "Long slip", "plural": "Long slips"}

    def edit(doc):
        new_keys(doc)
        doc["members"] += [{"id": "sam", "name": "Sam Reid", "groups": ["can-all", "keepers", "shipwright"]}]
        next(m for m in doc["members"] if m["id"] == "ann")["groups"].append("shipwright")   # (who reads vessels)
    h, _ = a_yard(tmp_path, monkeypatch, edit, types=(slip, kind))
    app, sam = App(h, dev=True), h.member("sam")
    boat = f"Vessel/{h.create_record(h.member('una'), 'Vessel', {'name': 'Wren', 'hull': 'NS 1'})['id']}"
    made = {what: h.create_record(sam, t, {"note": what, "code": code, "vessel": {"reference": boat}})
            for t, what, code in (("Slip", "North wall", "alder"), ("Slip", "South wall", "birch"), ("LongSlip", "East wall", "birch"))}
    refs = {what: f"{r['resourceType']}/{r['id']}" for what, r in made.items()}

    def offered(who, rel, q=""):
        code, _, body = app.handle("GET", f"{app.record_href(refs['North wall'])}/link?rel={rel}&q={q}", {**UNA, "cookie": f"nova_as={who}"}, b"")
        assert code == 200
        return sorted(re.findall(r'<option value="([^"]+)">([^<]*)</option>', body.decode()))
    both = [refs["South wall"], refs["East wall"]]
    assert offered("ann", "beside", "birch") == [] and [r for r, _ in offered("sam", "beside", "birch")] == sorted(both)
    assert offered("sam", "same-boat", "birch") == []   # (those of the same owner are looked for by their titles)
    for who, rel in (("ann", "beside"), ("sam", "beside"), ("ann", "same-boat"), ("sam", "same-boat")):
        assert [r for r, _ in offered(who, rel, "wall")] == sorted(both) == [r for r, _ in offered(who, rel)]
        assert "birch" not in str(offered(who, rel))


# ------------------------------------------------------------------------------------ states a link refuses
def test_a_link_that_refuses_states_does_not_offer_or_make_a_link_to_a_record_in_one(boat):
    h, ids, app, una = boat
    code, page = get(app, f"{page_of(ids['defect'])}/link?rel=fixed-by")
    assert ids["open"] in page and ids["done"] not in page
    with pytest.raises(Invalid, match="done"):
        h.link(una, ids["defect"], "fixed-by", ids["done"])


def test_a_link_row_shows_the_target_s_state_and_unlink_asks_first(boat):
    h, ids, app, una = boat
    h.link(una, ids["defect"], "fixed-by", ids["open"])
    try:
        code, page = get(app, page_of(ids["defect"]))
        row = page.split('class="hand-link held"', 1)[1].split("</section>", 1)[0].split("Fixed by", 1)[1]
        assert "Refit the bearing" in row and "loz" in row.split('class="c-state"', 1)[1] and "data-confirm" in row and "Unlink" in row
    finally:
        h.unlink(una, ids["defect"], "fixed-by", ids["open"])


# ---------------------------------------------------------------------------------------- the other side
def test_the_target_names_a_link_in_its_own_words_includes_its_state_and_unlinks_from_that_side_with_a_confirm(boat):
    h, ids, app, una = boat
    h.link(una, ids["defect"], "fixed-by", ids["open"])
    try:
        code, page = get(app, f"{page_of(ids['open'])}?tab=links")
        assert "Linked records" in page and "defects it fixes" in page and "Play in the rudder" in page
        assert f'{page_of(ids["defect"])}/unlink' in page and "data-confirm" in page and "loz" in page
        here = page_of(ids["open"]) + "#links"
        code, head, _ = post(app, f"{page_of(ids['defect'])}/unlink", rel="fixed-by", to=ids["open"], _back=here)
        assert code == 303 and dict((k.lower(), v) for k, v in head.items())["location"] == here
        assert h.hand_links(una, ids["defect"]) == {}
    finally:
        if h.hand_links(una, ids["defect"]):
            h.unlink(una, ids["defect"], "fixed-by", ids["open"])


def test_this_record_points_at_lists_its_own_hand_links_in_the_links_words(boat):
    h, ids, app, una = boat
    h.link(una, ids["defect"], "fixed-by", ids["open"])
    try:
        code, page = get(app, f"{page_of(ids['defect'])}?tab=links")
        pointing = page.split("Linked records", 1)[1].split("</ul>", 1)[0]
        assert "Fixed by" in pointing and "Refit the bearing" in pointing
    finally:
        h.unlink(una, ids["defect"], "fixed-by", ids["open"])


def test_a_part_that_links_to_a_record_shows_under_linked_here_on_that_record(boat):
    """A Defect is part of its vessel, and links by hand to a Survey of it: the survey's page lists it, not only the
    vessel's parts."""
    h, ids, app, una = boat
    h.link(una, ids["defect"], "any-survey", ids["on_wren"])
    try:
        code, page = get(app, page_of(ids["on_wren"]))
        assert "Linked here" in page and "Play in the rudder" in page
    finally:
        h.unlink(una, ids["defect"], "any-survey", ids["on_wren"])


# ----------------------------------------------------------------------------------- via reads hand links
def test_via_in_a_view_and_linked_in_a_check_read_links_made_by_hand(boat):
    h, ids, app, una = boat
    h.link(una, ids["defect"], "fixed-by", ids["open"])
    try:
        rows, note = views_query.via_rows(h, una, {"type": "Defect", "via": "fixed-by"}, {"about": [ids["open"]]})
        assert note is None and [r["what"] for r in rows] == ["Play in the rudder"]
        rows, _ = views_query.via_rows(h, una, {"type": "Defect", "via": "fixed-by"}, {"about": [ids["done"]]})
        assert rows == []
        assert views_query.via_problem(h.record_type, h.record_type("Defect"), "fixed-by", "Repair") is None
        assert "not at a" in views_query.via_problem(h.record_type, h.record_type("Defect"), "fixed-by", "Vessel")
        assert "has no field" in views_query.via_problem(h.record_type, h.record_type("Defect"), "nope", "Repair")
        got = h._linked_for_check(ids["open"], "Defect", "fixed-by")
        assert [x["record"]["what"] for x in got] == ["Play in the rudder"]
    finally:
        h.unlink(una, ids["defect"], "fixed-by", ids["open"])


# --------------------------------------------------------------------------------- the structure form
def test_the_structure_form_sets_the_words_for_a_link_s_other_side(boat):
    h, ids, app, una = boat
    code, page = get(app, "/define/structure?type=Defect")
    assert 'name="back"' in page and 'read back as "Defects it fixes"' in page


# ----------------------------------------------------------------------------------------- a controlled document
def test_a_link_to_a_document_says_link_a_controlled_document():
    hub = SimpleNamespace(is_a=lambda t, base: t in ("Document", "SopDoc") and base == "Document",
                          concrete=lambda to: list(to), record_type=lambda t: SimpleNamespace(label=t))
    me = SimpleNamespace(hub=hub, _lower=lambda s: s.lower())
    assert RecordPages._link_noun(me, {"to": ["Document"]}) == "controlled document"
    assert RecordPages._link_noun(me, {"to": ["SopDoc"]}) == "controlled document"
    assert RecordPages._link_noun(me, {"to": ["Survey"]}) == "survey"


# ----------------------------------------------------------------------------------- + New on a back section
def test_a_back_section_offers_new_with_the_reference_filled_in_unless_its_owner_is_ended(boat):
    h, ids, app, una = boat
    code, page = get(app, page_of(ids["open"]))
    q = urllib.parse.quote(ids["open"])
    offers = r'href="/records/Inspection/new\?repair=[^"]*" data-modal[^>]*>(?:Add i|I)nspection</a>'   # in the header's "Add"
    assert re.search(offers, page) and f"/records/Inspection/new?repair={q}" in page
    code, page = get(app, page_of(ids["done"]))                                   # a repair that is done
    assert code == 200 and not re.search(offers, page) and "/records/Inspection/new" not in page


# ------------------------------------------------------------------------------------ the review's list fixes
def test_a_picker_leaves_the_refused_states_out_in_the_query_so_a_full_page_of_them_hides_nothing(boat, monkeypatch):
    """Newer records in a refused state used to fill the picker's page before the refusal was applied, so it could say
    there was nothing to link while a record that may be linked existed."""
    h, ids, app, una = boat
    from nova.web import records_pages
    monkeypatch.setattr(records_pages, "PICK", 2)
    for what in ("Caulk the seams", "Paint the keel", "Check the shaft"):
        r = h.create_record(una, "Repair", {"what": what})
        h.move_record(una, f"Repair/{r['id']}", "done")      # newer than the open one
    code, page = get(app, f"{page_of(ids['defect'])}/link?rel=fixed-by")
    assert code == 200 and ids["open"] in page and "nothing to link" not in page


def test_unlink_from_the_target_is_offered_only_where_the_hub_would_do_it_and_a_refusal_is_said_on_the_page(boat):
    h, ids, app, una = boat
    snag = h.create_record(una, "Snag", {"what": "Loose cleat"})
    sref = f"Snag/{snag['id']}"
    h.link(una, sref, "fixed-by", ids["open"])
    here = f"{page_of(ids['open'])}?tab=links"
    code, page = get(app, here)
    assert f"{page_of(sref)}/unlink" in page                      # open: it may be unlinked from here
    h.move_record(una, sref, "closed")                            # final: nothing links or unlinks it
    code, page = get(app, here)
    assert code == 200 and "Loose cleat" in page and f"{page_of(sref)}/unlink" not in page
    code, head, body = post(app, f"{page_of(sref)}/unlink", rel="fixed-by", to=ids["open"], _back=page_of(ids["open"]) + "#links")
    assert code == 422 and "nothing links or unlinks it" in body and "Linked records" in body
    assert h.hand_links(una, sref) == {"fixed-by": [ids["open"]]}   # and nothing was undone


def test_each_record_that_points_here_is_read_once_for_its_row(boat, monkeypatch):
    h, ids, app, una = boat
    refs = []
    for what in ("Loose cleat", "Cracked port", "Worn line"):
        r = h.create_record(una, "Snag", {"what": what})
        refs.append(f"Snag/{r['id']}")
        h.link(una, refs[-1], "fixed-by", ids["open"])
    reads, real = [], h.records.read
    monkeypatch.setattr(h.records, "read", lambda t, i: reads.append(f"{t}/{i}") or real(t, i))
    panel = app._links_panel(una, h.record_type("Repair"), h.records.read("Repair", ids["open"].split("/")[1]), ids["open"])
    assert all(r in panel for r in refs) or all(page_of(r) in panel for r in refs)
    assert {r: reads.count(r) for r in refs} == dict.fromkeys(refs, 1)
