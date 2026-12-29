"""The base organization's generated defaults (``nova/defaults.py``): a list view for every concrete type, an outline
for a type with a tree, one outline across every kind of page, a view of the records an owner owns, and a screen built
from the fields; all computed from the types present, replaced by a definition of the same id or by a
view that says it is the default."""

import re

import pytest

from nova import defaults
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_page_tree import pages  # noqa: F401  (two kinds of page in one tree)

MEL = {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}
UNA = {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def _get(app, path, who=MEL):
    code, _, body = app.handle("GET", path, who, b"")
    return code, body.decode()


def _own_view(hub, source):
    una, finn = hub.member("una"), hub.member("finn")
    vid = __import__("tomllib").loads(source)["id"]
    hub.approve(finn, "view", vid, hub.propose("view", una, source, "mine")["version"])


def test_every_concrete_type_has_a_list_view_computed_live(yard):  # noqa: F811
    hub, _ = yard
    made = defaults.generate(hub)
    for t in ("holder", "vessel", "survey", "job", "haulout"):
        v = made[f"base-{t}-list"]
        assert v.generated and v.nav and not v.of and [w["kind"] for w in v.widgets] == ["count", "table"]
        assert v.widgets[1]["columns"][0] == {"label": hub.record_type(t.capitalize()).label, "path": "title"}
    assert "Job" not in {w["type"] for w in made["base-survey-list"].widgets}
    assert not hub._def_ids("view") == [] and "base-job-list" not in hub._def_ids("view")   # none is stored
    assert hub.view("base-job-list").generated and hub.view("no-such-view") is None
    assert "base-job-list" in hub.view_ids() and "yard-board" in hub.view_ids()
    assert hub.view("base-job-list", 1) is None   # a version is a stored one


def test_a_generated_list_view_opens_on_the_web_with_its_count_and_rows(yard):  # noqa: F811
    hub, ids = yard
    app = _app(hub)
    code, page = _get(app, "/views/base-holder-list")
    assert code == 200 and "Ida Rafuse" in page and "Berth holders" in page
    assert "Change this view" not in _get(app, "/views/base-job-list", UNA)[1]   # nothing stored to change
    code, page = _get(app, "/views/base-job-list", UNA)
    assert code == 200 and "Replace the bilge pump" in page and "Antifoul the hull" in page
    assert _get(app, "/views/base-nothing-list")[0] == 404


def test_a_view_counts_and_searches_as_any_view_does(yard):  # noqa: F811
    from nova import views
    hub, _ = yard
    mel = hub.member("mel")
    v = hub.view("base-job-list")
    counted = views.compute(hub, mel, v)
    assert counted[0]["total"] == 2 and len(counted[1]["rows"]) == 2


def test_a_generated_list_is_in_the_sidebar_only_where_the_type_has_no_entry(yard):  # noqa: F811
    hub, _ = yard
    mel = hub.member("mel")
    ids = [v.id for v in hub.views_for(mel)]   # the organization stands on the base, so every type has its list
    assert ids[0] == "yard-board" and "base-job-list" in ids and "base-survey-list" in ids and "base-holder-list" in ids
    assert not any(i.startswith("base-survey-in") for i in ids)          # an owner's tab is no sidebar link
    side = [v.id for v in _app(hub)._sidebar_views(mel)]
    assert "base-holder-list" not in side and "base-vessel-list" not in side   # the subjects' own entries cover them
    assert {"yard-board", "base-survey-list"} <= set(side)
    assert "base-job-list" not in side                       # the yard board is written and shows Job: not listed twice
    page = _get(_app(hub), "/")[1]
    assert 'href="/views/base-survey-list"' in page and 'href="/views/base-job-list"' not in page and 'href="/views/base-holder-list"' not in page


def test_the_defaults_are_off_where_the_organization_is_not_on_the_base(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    mel = hub.member("mel")
    monkeypatch.setattr(defaults, "enabled", lambda c: False)
    assert [v.id for v in hub.views_for(mel)] == ["yard-board"]
    assert [x.id for x in hub.record_views(mel, "Vessel")] == []


def test_a_stored_view_of_the_same_id_wins(yard):  # noqa: F811
    hub, _ = yard
    _own_view(hub, 'id = "base-holder-list"\ntitle = "Our holders"\n[[widget]]\nkind = "count"\ntype = "Holder"\n')
    v = hub.view("base-holder-list")
    assert not v.generated and v.title == "Our holders"
    assert "base-holder-list" not in defaults.generate(hub) and hub.view_ids().count("base-holder-list") == 1
    assert "base-vessel-list" in defaults.generate(hub)


def test_a_view_that_declares_itself_the_default_replaces_the_generated_ones(yard):  # noqa: F811
    hub, _ = yard
    _own_view(hub, 'id = "yard-jobs"\ntitle = "Jobs"\ndefault_for = "Job"\n[[widget]]\nkind = "table"\ntype = "Job"\n')
    made = defaults.generate(hub)
    assert hub.view("yard-jobs").default_for == ["Job"]
    assert "base-job-list" not in made and "base-survey-list" in made
    assert hub.view("base-job-list") is None
    bad = 'id = "x"\ntitle = "x"\ndefault_for = 3\n[[widget]]\nkind = "count"\ntype = "Job"\n'
    from nova.workflows import DefinitionError
    with pytest.raises(DefinitionError):
        __import__("nova.views", fromlist=["parse"]).parse(bad)


def test_an_owned_type_gets_a_view_of_what_its_owner_owns_which_the_owner_s_page_lists_without_a_tab(yard):  # noqa: F811
    hub, ids = yard
    made = defaults.generate(hub)
    v = made["base-survey-in-vessel"]       # a survey is part of a vessel
    assert v.of == "Vessel" and not v.nav and v.widgets[0]["via"] == "vessel"
    assert made["base-job-in-holder"].of == "Holder"
    assert [x.id for x in hub.record_views(hub.member("mel"), "Vessel")] == ["base-survey-in-vessel"]
    app = _app(hub)
    code, page = _get(app, f"/vessels/{ids['Vessel']}")
    # they are a list of the page itself (#610), so the view is no tab of it; its address still opens
    assert code == 200 and "?view=base-survey-in-vessel" not in page
    listed = [s for s in re.findall(r'<section class="[^"]*held".*?</section>', page, re.S) if "Rudder bearing worn" in s]
    assert len(listed) == 1 and ">Surveys <" in listed[0]
    code, page = _get(app, f"/vessels/{ids['Vessel']}?view=base-survey-in-vessel")
    assert code == 200 and "Rudder bearing worn" in page
    code, page = _get(app, f"/views/base-survey-in-vessel?of=Vessel/{ids['Vessel']}")
    assert code == 200 and "Rudder bearing worn" in page


def test_an_owner_scopes_the_view_to_its_own_records(yard):  # noqa: F811
    from nova import views
    hub, ids = yard
    mel = hub.member("mel")
    other = hub.create_record(mel, "Vessel", {"name": "Petrel", "hull": "NS 0912"})
    hub.create_record(mel, "Survey", {"vessel": {"reference": f"Vessel/{other['id']}"}, "on": "2026-11-01",
                                      "finding": "Sound hull"})
    v = hub.view("base-survey-in-vessel")
    mine = views.compute(hub, mel, v, {"of": f"Vessel/{ids['Vessel']}"} if False else views.context(hub, mel, v, f"Vessel/{ids['Vessel']}"))
    findings = [r["finding"] for r in mine[0]["rows"]]
    assert findings == ["Rudder bearing worn"]


def test_one_outline_across_every_kind_of_page(pages, monkeypatch):  # noqa: F811
    hub, ids = pages
    made = defaults.generate(hub)
    assert "base-page-tree" in made and made["base-page-tree"].widgets[0]["every_kind"]
    assert "base-notice-tree" not in made and "base-bulletin-tree" not in made   # one tree, not one per kind
    assert "base-notice-list" in made and "base-bulletin-list" in made
    code, page = _get(_app(hub), "/views/base-page-tree", {"cookie": "nova_as=bo", "sec-fetch-site": "same-origin"})
    assert code == 200 and "Handbook" in page and "Haul-out schedule" in page and "Mooring rules" in page


def test_a_type_with_its_own_tree_gets_an_outline(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    src = ('id = "Berth"\nlabel = "Berth"\nplural = "Berths"\nscheme = "berths"\nparent = "under"\n'
           '[[field]]\nname = "name"\ntype = "string"\nrequired = true\n'
           '[[field]]\nname = "under"\ntype = "reference"\ntarget = ["Berth"]\nrel = "up"\n')
    hub.approve(finn, "type", "Berth", hub.propose("type", una, src, "tree")["version"])
    made = defaults.generate(hub)
    assert made["base-berth-tree"].widgets[0]["kind"] == "tree" and "base-berth-list" in made


def test_a_type_with_many_fields_and_no_screen_gets_one_built_from_them(yard):  # noqa: F811
    hub, _ = yard
    una, finn = hub.member("una"), hub.member("finn")
    fields = "".join(f'[[field]]\nname = "f{i}"\nlabel = "Field {i}"\ntype = "string"\n' +
                     ('required = true\n' if i < 2 else "") for i in range(9))
    src = f'id = "Mooring"\nlabel = "Mooring"\nplural = "Moorings"\nscheme = "berths"\n{fields}'
    hub.approve(finn, "type", "Mooring", hub.propose("type", una, src, "wide")["version"])
    rt = hub.record_type("Mooring")
    app = _app(hub)
    tabs = app._on_screen(rt, "create")
    assert [t["label"] for t in tabs] == ["Details", "More"]
    assert [f["name"] for f in tabs[0]["fields"]] == ["f0", "f1", "f2", "f3", "f4"]
    assert [f["name"] for f in tabs[1]["fields"]] == ["f5", "f6", "f7", "f8"]
    assert app._on_screen(rt, "view") is None
    job = hub.record_type("Job")
    assert app._on_screen(job, "create") is None                         # few fields: as they are
    code, page = _get(app, "/records/Mooring/new")
    assert code == 200 and "Details" in page and 'name="f8"' in page
    own = ('id = "Mooring"\nlabel = "Mooring"\nplural = "Moorings"\nscheme = "berths"\n' + fields +
           '[[screen]]\nid = "create"\nfields = ["f0", "f1"]\n')
    hub.approve(finn, "type", "Mooring", hub.propose("type", una, own, "screen")["version"])
    assert [t["label"] for t in app._on_screen(hub.record_type("Mooring"), "create")] == [""]   # its own wins


def test_the_defaults_are_kept_while_the_types_stand(yard):  # noqa: F811
    hub, _ = yard
    assert defaults.generate(hub) is defaults.generate(hub)


def test_a_generated_list_a_written_view_limits_to_other_roles_is_left_out_of_the_sidebar(yard):  # noqa: F811
    """Undo: drop ``roled_away`` from ``App._sidebar_views``: mel (dock office) is shown the survey list again, which
    the yard's own view (shipwrights only) is the organization's way of listing."""
    hub, _ = yard
    app = _app(hub)
    mel, bo, una = hub.member("mel"), hub.member("bo"), hub.member("una")
    for who in (mel, bo, una):      # no written view of Survey yet: everyone is given the generated list
        assert "base-survey-list" in {v.id for v in app._sidebar_views(who)}
    _own_view(hub, 'id = "yard-surveys"\ntitle = "Surveys"\nroles = ["shipwright"]\n'
                   '[[widget]]\nkind = "count"\ntype = "Survey"\n')
    side = lambda who: {v.id for v in app._sidebar_views(who)}  # noqa: E731
    assert "yard-surveys" in side(bo) and "base-survey-list" not in side(bo)      # held the role: the written view covers it
    assert "yard-surveys" not in side(mel) and "base-survey-list" not in side(mel)  # no role: the generated one is left out too
    assert "base-survey-list" in {v.id for v in hub.views_for(mel)}                 # it is still theirs by its address
    assert _get(app, "/views/base-survey-list")[0] == 200
    assert "base-holder-list" not in side(mel) and "yard-board" in side(mel) | side(bo) | side(una)   # other lists as before
    page = _get(app, "/")[1]
    assert 'href="/views/base-survey-list"' not in page


def test_start_offers_a_new_record_of_a_type_only_to_who_finds_it_in_the_sidebar(yard):  # noqa: F811
    """The same rule for both. Undo: ``and side.listed(t)`` in ``RecordPages._start_types``."""
    hub, _ = yard
    app, mel, una = _app(hub), hub.member("mel"), hub.member("una")
    start = lambda who: {t for t, _, _ in app._start_types(who)}   # noqa: E731
    assert start(mel) == start(una) == {"Haulout"}
    _own_view(hub, 'id = "yard-haulouts"\ntitle = "Haulouts"\nroles = ["yard-lead"]\n[[widget]]\nkind = "table"\ntype = "Haulout"\n')
    assert hub.may_create(mel, "Haulout") and start(mel) == set() and start(una) == {"Haulout"}
