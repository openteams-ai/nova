"""A type whose records are reached only through the record they are kept in (#783): ``owner`` with ``hidden``, and the older
``part_of`` over a field of the type's own, whose records are there already. The code reads one thing of both, and what
anyone may see and do with the records is the same. The document tests' organization, with a box and two types kept in it."""
import urllib.parse

import access_records
import pytest

from conftest import M, dms_org, private
from nova import remarks
from nova.hub import MoveAsks
from nova.web.server import App

TITLE = [{"name": "title", "label": "Title", "type": "string", "required": True}]
SLIP = {"id": "Tin", "key": "TIN", "label": "Tin", "plural": "Tins", "scheme": "documents", "title": "{title}", "field": TITLE}
BOX = {**SLIP, "id": "Box", "key": "BOX", "label": "Box", "plural": "Boxes", "owner": "Space"}
OLD = {**SLIP, "id": "Old", "key": "OLD", "label": "Old slip", "plural": "Old slips", "part_of": "on", "field": TITLE + [
    {"name": "on", "label": "Box", "type": "reference", "target": ["Box"], "required": True}]}
NOW = {**SLIP, "id": "Now", "key": "NOW", "label": "Now slip", "plural": "Now slips", "owner": "Box", "hidden": True,
       "field": TITLE + [{"name": "owned_by", "label": "Box"}]}
LOOSE = SLIP
FIELD = {"Old": "on", "Now": "owned_by"}


@pytest.fixture
def yard(hub):
    dms_org(hub)
    rana, amara = M(hub, "rana"), M(hub, "amara")
    for doc in (BOX, OLD, NOW, LOOSE):
        hub.approve(amara, "type", doc["id"], hub.propose("type", rana, remarks.dumps(doc), "types")["version"])
    return hub


def _space(hub, name: str) -> str:
    return f"Space/{hub.create_record(M(hub, 'rana'), 'Space', {'name': name, **hub.space_defaults('Space')})['id']}"


def _made(hub, t: str, space: str) -> tuple[str, str]:
    """A box in ``space`` with one slip of ``t`` in it: their references."""
    una = M(hub, "rana")
    box = f"Box/{hub.create_record(una, 'Box', {'title': f'Box for {t}', 'owned_by': {'reference': space}})['id']}"
    slip = hub.create_record(una, t, {"title": "A slip", FIELD[t]: {"reference": box}})
    return box, f"{t}/{slip['id']}"


def test_the_two_are_read_as_one(yard):
    old, new = (yard.record_type(t) for t in ("Old", "Now"))
    assert old.owner == {"field": "on", "path": "on", "target": ["Box"], "hidden": True}
    assert new.owner == {"field": "owned_by", "path": "owned_by", "target": ["Box"], "hidden": True}
    for rt in (old, new):
        assert rt.part_of == {k: rt.owner[k] for k in ("field", "path", "target")}
    assert yard.record_type("Box").part_of is None


def _told(hub, t: str, box: str, slip: str) -> dict:
    """What everyone may do with a box, the slip in it and another slip made there, the slips' type named alike."""
    got = access_records.table(hub, {"box": box, "slip": slip},
                               {"another": (t, {"title": "Another", FIELD[t]: {"reference": box}})})
    for acts in got.values():
        for of in ("listed", "counted"):
            if t in acts.get(of, {}):
                acts[of]["slips"] = acts[of].pop(t)
    return got


def _who_opens(table: dict, name: str) -> set[str]:
    return {who for who, acts in table.items() if name in acts.get("view", {}).get("yes", [])}


def _move(hub, box: str, to: str) -> None:
    """The box goes to another space, agreeing to what the move asks first."""
    try:
        hub.update_record(M(hub, "rana"), box, {"owned_by": {"reference": to}})
    except MoveAsks as asks:
        hub.update_record(M(hub, "rana"), box, {"owned_by": {"reference": to}}, agreed=asks.ask["mark"])


def test_everyone_may_do_the_same_with_the_records_of_either(yard):
    """Also once their box is in a space that only one of them may see: both go with it."""
    open_, shut = _space(yard, "The open shed"), _space(yard, "The locked shed")
    private(yard, shut, ["rana"])
    made = {t: _made(yard, t, open_) for t in ("Old", "Now")}   # all first, so that both count the same boxes
    before = {t: _told(yard, t, *made[t]) for t in made}
    for box, _ in made.values():
        _move(yard, box, shut)
    after = {t: _told(yard, t, *made[t]) for t in made}
    for tables in (before, after):
        assert tables["Old"] == tables["Now"]
    assert _who_opens(after["Old"], "slip") < _who_opens(before["Old"], "slip")   # the move is felt


def test_their_pages_and_lists_answer_alike(yard):
    said, shed = {}, _space(yard, "The open shed")
    for t in ("Old", "Now"):
        box, slip = _made(yard, t, shed)
        app = App(yard, dev=True)
        got = []
        for m in yard.members():
            head = {"cookie": f"nova_as={m['id']}", "sec-fetch-site": "same-origin"}
            for what, path in (("list", f"/records/{t}"), ("new", f"/records/{t}/new"), ("record", f"/records/{slip}"), ("its box", f"/records/{box}")):
                code, _, body = app.handle("GET", path, head, b"")
                page = body.decode()
                got.append((m["id"], what, code, "A slip" in page, f'href="/records/{t}/new' in page))
        said[t] = got
    assert said["Old"] == said["Now"]
    assert {code for _, _, code, *_ in said["Old"]} >= {200, 403}
    assert any(shows for _, what, _, shows, _ in said["Old"] if what == "its box")   # a part is on its owner's page


def test_the_structure_page_keeps_a_type_in_another_without_part_of(yard):
    app = App(yard, dev=True)
    code, _, body = app.handle("POST", "/define/structure", {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin",
                                                             "content-type": "application/x-www-form-urlencoded"},
                               urllib.parse.urlencode([("type", "Tin"), ("op", "owner"), ("owner", "Box")]).encode())
    assert code == 303, body
    version = yard.definition_versions("type", "Tin")[0]
    doc = remarks.raw(version["source"])
    assert (doc["owner"], doc["hidden"], "part_of" in doc) == ("Box", True, False)
    yard.approve(M(yard, "amara"), "type", "Tin", version["version"])
    rt = yard.record_type("Tin")
    assert rt.part_of == {"field": "owned_by", "path": "owned_by", "target": ["Box"]}
    assert (rt.field("owned_by")["label"], rt.field("owned_by")["required"]) == ("Box", True)


def test_the_form_says_in_plain_words_how_an_older_type_is_kept(yard):
    head = {"cookie": "nova_as=rana", "sec-fetch-site": "same-origin"}
    code, _, body = App(yard, dev=True).handle("GET", "/define/types/Old/edit", head, b"")
    assert code == 200
    page = body.decode()
    assert "the record its field “Box” names" in page and "says this the older way" in page
