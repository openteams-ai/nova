"""A settings page an organization makes of its own in the browser (#770, ``nova/settings_forms.py``): a definition like a screen, approved by a
second policy owner; in force it is a page under Settings. rana and amara own policy, jo does not."""

import json
import urllib.parse

import pytest

from conftest import M
from nova import actions, settings_forms
from nova.hub import Denied, Invalid
from nova.web.server import App
from nova.workflows import DefinitionError
from test_module_kept import _put_in, mods  # noqa: F401 - mods is a fixture
from test_own_actions import action, approved
from test_screens_shipped import hub as loans_hub  # noqa: F401
from test_seed_export import cookie, exported, restore, rows, target  # noqa: F401 - target is a fixture

FORM = {"id": "purchasing", "title": "Purchasing", "summary": "How we buy.", "field": [
    {"name": "limit", "label": "Order limit", "kind": "amount", "default": "500"},
    {"name": "buyer", "label": "Buyer", "kind": "person"},
    {"name": "since", "label": "Buying since", "kind": "date"}]}


def text(**over) -> str:
    return json.dumps({**FORM, **over})


def make(hub, source=None, author="rana", approver="amara") -> int:
    source = source or text()
    did = json.loads(source)["id"]
    v = hub.propose("settings", M(hub, author), source)["version"]
    hub.approve(M(hub, approver), "settings", did, v)
    return v


def get(app, mid, path):
    return app.handle("GET", path, cookie(mid), b"")


def page(app, mid, path) -> str:
    status, _, body = get(app, mid, path)
    assert status == 200, body[:400]
    return body.decode()


def post(app, mid, path, pairs):
    head = {"content-type": "application/x-www-form-urlencoded", **cookie(mid)}
    return app.handle("POST", path, head, urllib.parse.urlencode(pairs).encode())


def propose_value(hub, who, **values):
    return hub.propose_setting(M(hub, who), "purchasing", values)


# ------------------------------------------------------------------------------------------------ made and approved
def test_it_is_in_force_only_once_a_second_policy_owner_approves_it(hub):
    v = hub.propose("settings", M(hub, "rana"), text())["version"]
    assert "purchasing" not in hub.declared_groups()
    with pytest.raises(Denied):
        hub.approve(M(hub, "rana"), "settings", "purchasing", v)
    with pytest.raises(Denied):
        hub.approve(M(hub, "jo"), "settings", "purchasing", v)
    notes = hub.impact("settings", "purchasing", v)
    assert any("Everybody here can read these settings" in n for n in notes), notes
    hub.approve(M(hub, "amara"), "settings", "purchasing", v)
    assert hub.declared_groups()["purchasing"]["label"] == "Purchasing"
    assert hub.group_values("purchasing") == {"limit": "500.00"}
    assert hub.definition_ref("settings", "purchasing") == "SettingsDefinition/purchasing"


def test_only_a_policy_owner_writes_one(hub):
    agent = hub.members("agent")[0]["id"]
    for who in ("jo", agent):
        with pytest.raises(Denied, match="made by a policy owner"):
            hub.propose("settings", M(hub, who), text())
        with pytest.raises(Denied, match="made by a policy owner"):
            hub.keep_draft(M(hub, who), "settings", text())
    status, _, _ = get(App(hub, dev=True), "jo", "/define/settings/new")
    assert status == 403


def test_it_stands_under_settings_and_its_values_change_as_an_overlays_do(hub):
    make(hub)
    app = App(hub, dev=True)
    assert "/settings/declared/purchasing" in page(app, "jo", "/settings")
    assert "Order limit" in page(app, "jo", "/settings/search?q=order+limit")
    seen = page(app, "jo", "/settings/declared/purchasing")
    assert "500.00" in seen and "to begin with" in seen and "Propose the change" not in seen
    with pytest.raises(Denied):
        propose_value(hub, "jo", limit="900")
    for bad, says in ((dict(limit="lots"), "give an amount"), (dict(since="soon"), "give a date"), (dict(buyer="nobody"), "not a person")):
        with pytest.raises(Invalid, match=says):
            propose_value(hub, "rana", **bad)
    row = propose_value(hub, "rana", limit="900", buyer="jo", since="2027-01-31")
    name = hub.member_name_of("jo")
    assert any(f"Buyer: {name}" in x for x in hub.policy_words(row)["lines"])
    with pytest.raises(Denied):
        hub.approve_policy(M(hub, "rana"), "setting", "purchasing", row["version"])
    hub.approve_policy(M(hub, "amara"), "setting", "purchasing", row["version"])
    assert hub.organization["purchasing"] == {"limit": "900.00", "buyer": "jo", "since": "2027-01-31"}
    assert name in page(app, "jo", "/settings/declared/purchasing")


@pytest.mark.parametrize("field", [{"name": "pw", "label": "Mail password"}, {"name": "api_key", "label": "Supplier"},
                                   {"name": "x", "label": "Access tokens"}, {"name": "apiKey", "label": "Supplier"},
                                   {"name": "x", "label": "Passphrase"}, {"name": "x", "label": "Private key"},
                                   {"name": "x", "label": "Client credentials"}, {"name": "secret", "label": "Word"}])
def test_no_field_is_named_for_a_password_or_a_key(field):
    with pytest.raises(DefinitionError) as e:
        settings_forms.parse(text(field=[field]))
    assert any(settings_forms.NOT_KEPT in p for p in e.value.problems), e.value.problems


def test_there_is_no_kind_for_one_and_no_name_is_taken_for_one_by_accident():
    for over in ({"kind": "password"}, {"secret": True}):
        with pytest.raises(DefinitionError):
            settings_forms.parse(text(field=[{"name": "a", "label": "A", **over}]))
    assert settings_forms.parse(text(field=[{"name": "secretary", "label": "Secretary"}, {"name": "key_contact", "label": "Key contact"}]))


@pytest.mark.parametrize("taken", ["name", "jurisdiction", "logo", "search_seconds"])
def test_an_id_that_is_used_already_is_refused(hub, taken):
    with pytest.raises(Invalid) as e:
        hub.propose("settings", M(hub, "rana"), text(id=taken))
    assert any("used already" in p for p in e.value.problems)


def test_an_id_the_overlay_declares_or_keeps_is_refused(hub):
    hub.db.set_setting("organization", {**hub.db.get_setting("organization"), "kept_here": {"a": 1}})
    hub.pack.settings = [{"key": "dock", "label": "Dock", "description": "", "fields": [
        {"name": "a", "label": "A", "kind": "text", "help": "", "required": False}]}]
    for fid, says in (("dock", "declares these settings"), ("kept_here", "the overlay keeps")):
        with pytest.raises(Invalid) as e:
            hub.propose("settings", M(hub, "rana"), text(id=fid))
        assert any(says in p for p in e.value.problems), e.value.problems


# ------------------------------------------------------------------------------------------------ changed and retired
def test_a_field_that_is_dropped_keeps_its_value(hub):
    make(hub)
    row = propose_value(hub, "rana", since="2027-01-31")
    hub.approve_policy(M(hub, "amara"), "setting", "purchasing", row["version"])
    make(hub, text(field=FORM["field"][:2]))
    assert "since" not in [f["name"] for f in hub.declared_groups()["purchasing"]["fields"]]
    assert hub.organization["purchasing"]["since"] == "2027-01-31"
    assert "2027-01-31" not in page(App(hub, dev=True), "jo", "/settings/declared/purchasing")


def retire(hub):
    hub.retire(M(hub, "rana"), "settings", "purchasing", "no longer")
    hub.approve_retirement(M(hub, "amara"), "settings", "purchasing")


def test_an_action_names_a_field_and_holds_up_the_retirement(hub):
    make(hub)
    approved(hub, action(organization=["purchasing.limit"]))
    assert actions.organization_values(hub, hub.action("tidy-note")[0]) == {"purchasing": {"limit": "500.00"}}
    with pytest.raises(Invalid, match="is given purchasing.limit"):
        hub.retire(M(hub, "rana"), "settings", "purchasing", "no longer")
    v = hub.propose("settings", M(hub, "rana"), text(field=FORM["field"][1:]))["version"]
    assert any("is given purchasing.limit" in n for n in hub.impact("settings", "purchasing", v))


def test_a_retired_one_leaves_its_values_and_its_page(hub):
    make(hub)
    row = propose_value(hub, "rana", since="2027-01-31")
    hub.approve_policy(M(hub, "amara"), "setting", "purchasing", row["version"])
    waiting = propose_value(hub, "rana", since="2027-02-01")
    retire(hub)
    assert "purchasing" not in hub.declared_groups()
    assert hub.organization["purchasing"]["since"] == "2027-01-31"
    assert get(App(hub, dev=True), "jo", "/settings/declared/purchasing")[0] == 404
    assert hub.policy_words(waiting)["lines"] == []
    with pytest.raises(Invalid):
        hub.approve_policy(M(hub, "amara"), "setting", "purchasing", waiting["version"])
    make(hub)   # made again under its id, what was kept is there
    assert hub.organization["purchasing"]["since"] == "2027-01-31"


# ------------------------------------------------------------------------------------------------ the form
def test_the_form_makes_one_with_no_text_written(hub):
    app = App(hub, dev=True)
    assert "Add a field" in page(app, "rana", "/define/settings/new")
    pairs = [("title", "Room booking"), ("f.0.label", "Hours a week"), ("f.0.kind", "number"), ("f.0.default_number", "12")]
    status, _, body = post(app, "rana", "/define/settings/build", [*pairs, ("op", "add")])
    assert status == 200 and b'name="f.1.label"' in body
    pairs += [("f.1.label", "Where"), ("f.1.kind", "choice"), ("f.1.choices", "upstairs\r\ndownstairs"), ("f.1.required", "1"),
              ("f.0.default_text", "not of this kind"), ("note", "rooms")]
    status, headers, body = post(app, "rana", "/define/settings/propose", pairs)
    assert status == 303, body[:600]
    row = hub.db.settings_versions.find_one({"settings_id": "room_booking"})
    assert json.loads(row["source"])["field"] == [
        {"name": "hours_a_week", "label": "Hours a week", "kind": "number", "default": "12"},
        {"name": "where", "label": "Where", "kind": "choice", "required": True, "choices": ["upstairs", "downstairs"]}]
    hub.approve(M(hub, "amara"), "settings", "room_booking", row["version"])
    assert hub.group_values("room_booking") == {"hours_a_week": 12}
    assert "Hours a week" in page(app, "rana", "/define/settings/room_booking")


# ------------------------------------------------------------------------------------------------ elsewhere
def test_an_export_carries_it_and_its_values(hub, tmp_path, monkeypatch, target):  # noqa: F811
    make(hub)
    row = propose_value(hub, "rana", since="2027-01-31")
    hub.approve_policy(M(hub, "amara"), "setting", "purchasing", row["version"])
    path, _ = exported(App(hub, dev=True), cookie("rana"), tmp_path)
    assert [r["_id"] for r in rows(path, "settings_versions")] == ["purchasing@1"]
    again = restore(path, monkeypatch, tmp_path, target())
    assert again.verify()["ok"], again.verify()["problems"]
    assert again.declared_groups()["purchasing"]["label"] == "Purchasing"
    assert again.group_values("purchasing") == {"limit": "500.00", "since": "2027-01-31"}


def test_a_module_ships_one_in_its_settings_folder(loans_hub, mods):  # noqa: F811
    d = mods / "loans"
    (d / "settings").mkdir(exist_ok=True)
    (d / "settings" / "loans.json").write_text(json.dumps({**FORM, "id": "loans", "title": "Lending"}))
    manifest = json.loads((d / "module.json").read_text())
    manifest["module"]["version"] = "2"
    (d / "module.json").write_text(json.dumps(manifest))
    _put_in(loans_hub, "loans")
    assert loans_hub.declared_groups()["loans"]["label"] == "Lending"
    assert loans_hub._owner_of("settings", "loans") == "loans"


LISTS = {"id": "hunting", "title": "What we look for", "field": [
    {"name": "keywords", "label": "Words a topic names", "kind": "words", "default": ["buoy", "tide"]},
    {"name": "programs", "label": "Programs", "kind": "words", "choices": ["Surveys", "Grants"], "required": True},
    {"name": "most", "label": "Most topics", "kind": "number", "min": 1, "max": 20, "default": 10}]}


def test_a_list_of_short_texts_and_a_number_with_its_bounds_are_held_as_a_modules_settings_are(hub):
    form = settings_forms.parse(json.dumps(LISTS), hub)
    assert [f.get("choices") for f in form.fields] == [None, ["Surveys", "Grants"], None]
    assert form.fields[0]["default"] == ["buoy", "tide"] and (form.fields[2]["min"], form.fields[2]["max"]) == (1, 20)
    kept = {f["name"]: f for f in form.fields}
    assert hub.clean_field(kept["keywords"], "a b, c\n\nd  e") == ["a b", "c", "d e"]
    for field, value, said in ((kept["programs"], ["OTHER"], "is not one of Surveys, Grants"), (kept["programs"], [], "give at least one"),
                               (kept["most"], "21", "a number from 1 to 20"), (kept["most"], "0", "a number from 1 to 20")):
        with pytest.raises(Invalid, match=said):
            hub.clean_field(field, value)


@pytest.mark.parametrize("field, said", [
    ({"name": "a", "label": "A", "kind": "text", "min": 1}, "only a number says min"),
    ({"name": "a", "label": "A", "kind": "number", "max": "ten"}, "max is a number"),
    ({"name": "a", "label": "A", "kind": "number", "min": 5, "max": 4}, "min is no more than max"),
    ({"name": "a", "label": "A", "kind": "number", "max": float("inf")}, "max is a number"),
    ({"name": "a", "label": "A", "kind": "number", "min": 5, "default": 4}, "a number from 5 to any"),
    ({"name": "a", "label": "A", "kind": "words", "default": "one"}, "give a list of words"),
    ({"name": "a", "label": "A", "kind": "words", "choices": []}, "a choice names its choices"),
    ({"name": "a", "label": "A", "kind": "words", "choices": ["x"], "default": ["y"]}, "is not one of x"),
])
def test_what_a_list_or_a_bound_may_not_say(hub, field, said):
    with pytest.raises(DefinitionError) as no:
        settings_forms.parse(json.dumps({"id": "hunting", "title": "What we look for", "field": [field]}), hub)
    assert said in " ".join(no.value.problems)


def test_the_form_makes_a_list_and_a_bounded_number_and_their_values_are_changed_on_their_page(hub):
    app = App(hub, dev=True)
    pairs = [("title", "Hunting"), ("f.0.label", "Keywords"), ("f.0.kind", "words"), ("f.0.default_words", "buoy\r\ntide"),
             ("f.1.label", "Most"), ("f.1.kind", "number"), ("f.1.min", "1"), ("f.1.max", "20"), ("f.1.choices", "not of this kind")]
    status, _, body = post(app, "rana", "/define/settings/build", [*pairs, ("op", "add")])
    assert status == 200 and b'name="f.1.max" type="number" step="any" value="20"' in body and b">buoy\ntide</textarea>" in body
    status, _, body = post(app, "rana", "/define/settings/propose", [*pairs, ("note", "what we look for")])
    assert status == 303, body[:600]
    row = hub.db.settings_versions.find_one({"settings_id": "hunting"})
    assert json.loads(row["source"])["field"] == [{"name": "keywords", "label": "Keywords", "kind": "words", "default": ["buoy", "tide"]},
                                                  {"name": "most", "label": "Most", "kind": "number", "min": 1, "max": 20}]
    hub.approve(M(hub, "amara"), "settings", "hunting", row["version"])
    assert hub.group_values("hunting") == {"keywords": ["buoy", "tide"]}
    seen = page(app, "rana", "/settings/declared/hunting")
    assert "one on each line" in seen and 'min="1" max="20"' in seen
    status, _, body = post(app, "rana", "/settings/declared/hunting", [("keywords", "quay\r\nlamp"), ("most", "21")])
    assert status == 422 and b"a number from 1 to 20" in body
    assert post(app, "rana", "/settings/declared/hunting", [("keywords", "quay\r\nlamp"), ("most", "5")])[0] == 200
    waiting = hub.policy_pending("setting", "hunting")
    hub.approve_policy(M(hub, "amara"), "setting", "hunting", waiting["version"])
    assert hub.organization["hunting"] == {"keywords": ["quay", "lamp"], "most": 5}
