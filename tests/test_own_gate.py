"""An organization's own version of a gate a module ships as code (#769): it stands in wherever a workflow asks the module's. The
organization and the module are test_own_version.py's."""
import html
import json
import re

import pytest

from conftest import M, say_line, set_access
from nova import remarks, visibility
from nova.hub import Denied, Invalid
from test_module_actions import FLOW, greeted, hub  # noqa: F401 - hub is a fixture
from test_module_kept import AUTOMATION, _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture
from test_own_version import GREET, TABLES, finish, get, pump, waiting

SHIPPED = {"id": "pump-ready", "title": "The pump is ready", "summary": "A pump with a name of its own is not.", "about": "record",
           "types": ["Pump"], "code": "pump.ready", "message": "The pump is not ready."}
SCRIPT = '''
def ready(record, settings):
    """True when the pump has no name of its own."""
    return record.get("name") == "spare" or "the module says no"


GATES = {{"pump.ready": ready}}
'''
NO = 'def run(input):\n    return {"ok": False, "message": "ours says no"}\n'
YES = 'def run(input):\n    return {"ok": True}\n'


def module_gate(tmp_path, mods, more=()):  # noqa: F811
    flow = waiting()
    flow["edge"][0]["gates"] = [{"gate": "pump-ready"}]
    _, hub = _organization(tmp_path, mods)
    d = _pump(mods, "2")
    (d / "pack.py").write_text((GREET + TABLES + SCRIPT).format(mid="pump"))
    kind = json.loads((d / "types" / "Pump.json").read_text())
    (d / "types" / "Pump.json").write_text(json.dumps({**kind, "field": [*kind["field"], *more]}))
    for folder, doc in (("workflows", flow), ("gates", SHIPPED)):
        (d / folder).mkdir(exist_ok=True)
        (d / folder / f"{doc['id']}.json").write_text(remarks.dumps(doc))
    _put_in(hub, "pump")
    return hub


def answering(hub, code):
    source = remarks.dumps({"id": "ready", "title": "Ready by our rule", "record": "Pump", "reads": ["name"], "code": code})
    n = hub.propose_action(M(hub, "lee"), source, "ours")["version"]
    hub.approve_action(M(hub, "kai"), "ready", n)


def ours(**over):
    doc = {k: v for k, v in SHIPPED.items() if k != "code"}
    return remarks.dumps({k: v for k, v in {**doc, "action": "ready", **over}.items() if v is not None})


def proposed(hub, source=None):
    return hub.propose("gate", M(hub, "lee"), source or ours(), "ours")["version"]


def text(hub, path, who="kai"):
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", html.unescape(get(hub, path, who))))


def test_the_page_of_a_module_s_gate_shows_its_code_and_offers_one_s_own(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    page = get(hub, "/define/gates/pump-ready", "kai")
    assert "def ready(record, settings):" in html.unescape(page) and "Make your own version" in page
    form = html.unescape(get(hub, "/define/gates/pump-ready/edit", "lee"))
    assert 'name="message" value="The pump is not ready."' in form and "pump.ready" not in form


def test_its_approver_reads_what_the_module_s_refuses_what_ours_sees_and_every_way_it_guards(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, NO)
    proposed(hub)
    page = text(hub, "/define/gates/pump-ready")
    assert "This stands in for the module’s own gate “The pump is ready”" in page
    assert "refuses with: “The pump is not ready.” A pump with a name of its own is not." in page
    assert "True when the pump has no name of its own." in page and "it is given only Name" in page
    assert "From then on yours guards: Greet a pump: On" in page


def test_approved_as_one_with_another_change_it_says_the_same(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, NO)
    other = remarks.dumps({"id": "other", "title": "Another", "record": "Pump", "reads": ["name"], "code": YES})
    tid = hub.propose_together(M(hub, "lee"), [{"kind": "gate", "id": "pump-ready", "source": ours()},
                                               {"kind": "action", "id": "other", "source": other}])["together"]
    assert "This stands in for the module’s own gate “The pump is ready”" in text(hub, f"/define/together/{tid}")


def test_a_way_in_a_shut_workflow_is_only_counted(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, NO)
    proposed(hub)
    monkeypatch.setattr(hub, "definition_shut", lambda actor, kind, did: True)
    said = text(hub, "/define/gates/pump-ready")
    assert "1 workflow you may not open" in said and "From then on yours guards: Greet a pump" not in said


def test_the_approver_tries_both_on_a_record_they_may_open(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, YES)
    n = proposed(hub)
    ref = pump(hub)
    with pytest.raises(Invalid, match="you may open"):
        hub.try_gate(M(hub, "kai"), "pump-ready", n, ref)   # (no list lets a policy owner open a pump)
    say_line(hub, "Pump", view=["kit-lead"], create=["kit-lead"])
    assert hub.try_gate(M(hub, "kai"), "pump-ready", n, ref) == {"ref": ref, "theirs": "the module says no", "yours": None}
    nobody = next(m for m in hub.members("person") if not hub.is_policy_owner(m) and m["status"] == "active")
    with pytest.raises(Denied):
        hub.try_gate(nobody, "pump-ready", n, ref)
    page = text(hub, f"/define/gates/pump-ready?try={n}&record={ref}")
    assert "The module’s gate refuses: “the module says no”" in page and f"Version {n} lets it" in page
    assert "Try it" not in get(hub, "/define/gates/pump-ready", nobody["id"])


def left_open(hub):
    """A new pump's run, with the task done or refused: the words it was refused with, or None."""
    run = greeted(hub)[1]
    try:
        finish(hub, run)
    except (Invalid, Denied) as exc:
        return str(exc)
    return None


def test_ours_is_asked_wherever_the_module_s_was_and_the_module_s_comes_back(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    set_access(hub, "pump-greet", exits={"on": ["kit-lead"]}, by="lee", approved_by="kai")
    assert "the module says no" in left_open(hub)
    answering(hub, NO)
    hub.approve(M(hub, "kai"), "gate", "pump-ready", proposed(hub))
    assert "ours says no" in left_open(hub)
    mine = get(hub, "/define/gates/pump-ready")
    assert "This is your version, standing in for the module’s." in mine and "Back to the default" in mine and "Make your own version" not in mine
    n = hub.propose_default(M(hub, "lee"), "gate", "pump-ready")["version"]
    hub.approve(M(hub, "kai"), "gate", "pump-ready", n)
    assert "the module says no" in left_open(hub)


def test_a_check_the_module_s_gate_stood_for_is_not_asked_beside_ours(tmp_path, mods, monkeypatch):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, NO)
    hub.approve(M(hub, "kai"), "gate", "pump-ready", proposed(hub))
    monkeypatch.setattr(hub, "former_checks", lambda rt: [({"code": "pump.ready"}, None)])
    rt = hub.record_type("Pump")
    assert hub.checks_unasked(rt, [{"gate": "pump-ready"}], {}, {}, True) == []
    assert [g.code for g, _ in hub.checks_unasked(rt, [], {}, {}, True)] == ["pump.ready"]


PRICED = ({"name": "price", "type": "number"},)


@pytest.mark.parametrize("asks", ["condition", "action", "followed"])
def test_a_version_that_asks_about_what_its_trier_may_not_read_is_not_tried_for_them(tmp_path, mods, asks):  # noqa: F811
    hub = module_gate(tmp_path, mods, PRICED)
    hub.authz.write([("group:agent-sponsor", "member", "member:lee")])
    hub.authz.delete([("group:agent-sponsor", "member", "member:kai")])
    limit = {"view": ["agent-sponsor"], "change": ["agent-sponsor"]}
    say_line(hub, "Pump", view=["kit-lead"], create=["kit-lead"], fields={"Pump": {"price": limit}})
    ref = f"Pump/{hub.create_record(AUTOMATION, 'Pump', {'name': 'spare', 'price': 7})['id']}"
    if asks == "action":
        source = remarks.dumps({"id": "ready", "title": "Cheap", "record": "Pump", "reads": ["price"], "code": NO})
        hub.approve_action(M(hub, "kai"), "ready", hub.propose_action(M(hub, "lee"), source, "ours")["version"])
        n = proposed(hub)
    else:
        must = "record.price < 5" if asks == "condition" else "record.assignee.name != 'x'"
        n = proposed(hub, ours(action=None, must=must))
    if asks == "followed":   # (the name of a person is for the sponsors alone, said after it was proposed)
        say_line(hub, "Member", fields={"Member": {"name": limit}})
    said = "a field you may not read"   # (a field the line limits: Nova offers its name to nobody outside the list)
    got = hub.try_gate(M(hub, "kai"), "pump-ready", n, ref)
    assert got == {"ref": ref, "theirs": None, "unseen": "It asks about a field you may not read here: somebody who may read it can try it."}
    page = text(hub, f"/define/gates/pump-ready?try={n}&record={ref}")
    assert f"It asks about {said} here" in page and f"Version {n} lets it" not in page and f"Version {n} refuses" not in page
    assert "yours" in hub.try_gate(M(hub, "lee"), "pump-ready", n, ref)


@pytest.mark.parametrize("must, said", [("record.price < 5", "the price"), ("record.assignee.name != 'x'", "the assignee's name")])
def test_a_field_whose_name_they_may_be_told_is_named_with_none_of_its_value(tmp_path, mods, monkeypatch, must, said):  # noqa: F811
    hub = module_gate(tmp_path, mods, PRICED)
    say_line(hub, "Pump", view=["kit-lead"], create=["kit-lead"])
    ref = f"Pump/{hub.create_record(AUTOMATION, 'Pump', {'name': 'spare', 'price': 7})['id']}"
    n = proposed(hub, ours(action=None, must=must))
    closed = [f for t in ("Pump", "Member") for f in hub.record_type(t).fields if f["name"] == ("price" if t == "Pump" else "name")]
    monkeypatch.setattr(visibility, "sees", lambda hub, member, rt, where=None: lambda f: f not in closed)
    got = hub.try_gate(M(hub, "kai"), "pump-ready", n, ref)
    assert got["unseen"] == f"It asks about {said}, which you may not read here: somebody who may read it can try it."
