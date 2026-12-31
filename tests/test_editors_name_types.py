"""What an editor offers to write a definition about (``Hub.may_name_type``): a type in force, also while nobody may open its
records, for its definition page is open to every member. Naming it reads no record. Everything here is invented."""
import pytest

import test_lessons  # noqa: F401  (it puts the recorder's folder on the path)
import setup as world
from nova.hub import Denied, Hub, NotFound
from nova.web import screen_kind
from nova.web.server import App

from test_lessons_setup import secret  # noqa: F401  (fixture)

CUPBOARD = {"id": "Cupboard", "label": "Cupboard", "plural": "Cupboards", "title": "{what}", "owner": ["Space"],
            "field": [{"name": "what", "label": "What it holds", "type": "string", "required": True},
                      {"name": "code", "label": "Code of the lock", "type": "string", "scheme": "spaces"}]}


@pytest.fixture
def centre(secret):  # noqa: F811
    """The community centre with the type Repair in force and no permission specification that names it."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "make-a-workflow")
    return hub


def offered(app, me) -> dict[str, set]:
    """The types each editor offers ``me``."""
    out = {"workflow": {t["id"] for t in app._workflow_types(me)}, "block": {t.id for t in app._asked_types(me)},
           "screen": {t["id"] for t in screen_kind.ScreenKind(app, me, app.hub.record_types()["Space"], "", "").lists()},
           "action": set()}
    for name in app.hub.record_types():
        try:
            app._type_for(me, name)
            out["action"].add(name)
        except NotFound:
            pass
    return out


def test_a_type_nobody_may_open_yet_is_offered_to_whoever_writes_about_it(centre):
    app, me = App(centre, dev=True), centre.member(world.WRITER)
    assert not centre.may_read(me, "Repair")
    with pytest.raises(Denied):   # naming it reads nothing
        centre.search_records(me, "Repair")
    assert {editor for editor, types in offered(app, me).items() if "Repair" in types} == {"workflow", "block", "screen", "action"}
    assert [f["name"] for f in app._record_fields(me)["Repair"]][:2] == ["what", "where"]


def test_what_is_offered_beyond_what_may_be_read_has_a_definition_page_the_person_opens(centre):
    app = App(centre, dev=True)
    for member in centre.members():
        me = centre.member(member["id"])
        for name in {t for types in offered(app, me).values() for t in types if not centre.may_read(me, t)}:
            code, _, _ = app.handle("GET", f"/define/types/{name}", {"cookie": f"nova_as={me['id']}"}, b"")
            assert code == 200, (me["id"], name)


@pytest.mark.usefixtures("field_lists_of_old")   # a field with a list of its own, as a type approved before may have
def test_a_field_with_fewer_readers_than_its_type_is_not_offered_to_one_who_may_not_read_the_type(centre):
    world.Centre(centre).approve("type", CUPBOARD)
    app, me = App(centre, dev=True), centre.member(world.WRITER)
    rt = centre.record_type("Cupboard")
    assert not centre.may_read(me, "Cupboard")
    assert [f["name"] for f in app._record_fields(me)["Cupboard"] if f["name"] in ("what", "code")] == ["what"]
    assert "code" not in app._readable_fields(me, rt) and "what" in app._readable_fields(me, rt)
    assert [f[0] for f in app._asked_fields(me, rt) if f[0] in ("what", "code")] == ["what"]
    assert [f["name"] for f in app.api_block_fields({"me": me, "query": {"type": "Cupboard"}})["fields"] if f["name"] in ("what", "code")] == ["what"]
    assert "code" not in [f["name"] for f in app.gate_catalog(me, None)["fields"]["Cupboard"]]
    listed = next(t for t in screen_kind.ScreenKind(app, me, centre.record_type("Space"), "", "").lists() if t["id"] == "Cupboard")
    assert "code" not in [c[0] for c in listed["columns"]]


@pytest.mark.usefixtures("field_lists_of_old")   # a field with a list of its own, as a type approved before may have
def test_a_type_not_in_force_and_one_there_is_not_are_refused_in_the_same_words(centre):
    world.Centre(centre).propose("type", CUPBOARD)
    app, me = App(centre, dev=True), centre.member(world.WRITER)
    said = []
    for name in ("Cupboard", "Wardrobe"):
        assert not centre.may_name_type(me, name)
        for ask in (app._type_for, app._asked_type):
            with pytest.raises(NotFound) as refused:
                ask(me, name)
            said.append(str(refused.value).replace(name, "X"))
    assert len(set(said)) == 1
