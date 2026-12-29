"""Plain names in MCP calls (#510, to settle 18): a person or a record goes by its name; two that fit are both given back and
nothing is written; and one the caller may not see is answered as a name nobody has."""
import json

import pytest

import mcp_yard as y
from mcp_yard import call, ok, refused

PACK = y.overlay("names")


def _build(hub):
    una, olive = hub.member("una"), hub.member("olive")

    def make(t, who=una, **v):
        return f"{t}/{hub.create_record(who, t, v)['id']}"
    ids = {"kestrel": make("Vessel", name="Kestrel", hull="TW-12"), "kestrel2": make("Vessel", name="Kestrel Two", hull="TW-13"),
           "heron": make("Vessel", name="Grey Heron", hull="TW-14"),
           "dispute": make("Dispute", olive, what="Gannet mooring"),
           "open": make("Crew", olive, what="Slip crew", people=["bo", "sarah", "olive"]),
           "closed": make("Crew", olive, what="Night crew", people=["s-chen", "olive"], private=True)}
    ids["rope"] = make("Errand", what="Fetch rope", doer="bo")
    ids["paint"] = make("Errand", what="Fetch paint")
    ids["chore"] = make("Chore", what="Sweep the slip", crew={"reference": ids["open"]})
    return ids


@pytest.fixture
def hub_ids(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return y.yard("mcp_names", PACK, _build)


def read(hub, ref):
    return hub.records.read(*ref.split("/", 1))


def version(hub, ref):
    return str(read(hub, ref)["meta"]["versionId"])


def give(hub, mid, ref, to, field="doer", **kw):
    t, rid = ref.split("/", 1)
    return call(hub, mid, f"update_{t.lower()}", {"id": kw.pop("id", rid), "version": version(hub, ref), field: to}, **kw)


# ------------------------------------------------------------------------------------------ people
def test_a_record_by_its_key_goes_to_a_person_by_name(hub_ids):
    hub, ids = hub_ids
    key = hub.key_of(ids["rope"])
    ok(give(hub, "una", ids["rope"], "Emilie Roy", id=key.lower()))
    assert read(hub, ids["rope"])["doer"] == "e-roy"  # accents aside
    ok(give(hub, "una", ids["rope"], "tanner", id="Fetch rope"))
    assert read(hub, ids["rope"])["doer"] == "mel"
    ok(give(hub, "una", ids["rope"], "me", id=ids["rope"]))
    assert read(hub, ids["rope"])["doer"] == "una"
    ok(give(hub, "una", ids["rope"], ["Bo", "member:sarah"], "helpers"))
    assert read(hub, ids["rope"])["helpers"] == ["bo", "sarah"]


@pytest.mark.parametrize("model", [False, True])
def test_two_people_of_one_name_are_both_given_back_and_nothing_is_written(hub_ids, model):
    hub, ids = hub_ids
    before = version(hub, ids["rope"])
    for said in ("Sarah", "sarah"):  # one's id is the other's first name: still either
        res = give(hub, "una", ids["rope"], said, model=model)
        text = refused(res, "which")
        assert "Sarah Martin" in text and "Sarah Chen" in text
        [asked] = res["structuredContent"]["matches"]
        assert (asked["argument"], asked["said"]) == ("doer", said)
        assert {(m["id"], m["name"], *m["groups"]) for m in asked["matches"]} == {
            ("member:sarah", "Sarah Martin", "Shipwright"), ("member:s-chen", "Sarah Chen", "Dock office")}
    assert version(hub, ids["rope"]) == before
    ok(give(hub, "una", ids["rope"], asked["matches"][0]["id"], model=model))  # the id it was given means one
    assert read(hub, ids["rope"])["doer"] in ("sarah", "s-chen")


def test_a_part_of_a_word_is_asked_about_and_never_taken(hub_ids):
    hub, ids = hub_ids
    text = refused(give(hub, "una", ids["rope"], "Emi"), "which")
    assert "Émilie Roy" in text and read(hub, ids["rope"])["doer"] == "bo"


def test_who_is_offered_is_who_the_pages_picker_offers(hub_ids):
    hub, ids = hub_ids
    ok(give(hub, "una", ids["rope"], "Sarah", "mender"))  # one Sarah is a shipwright: the field takes no other
    assert read(hub, ids["rope"])["mender"] == "sarah"
    text = refused(give(hub, "una", ids["rope"], "Estimating agent"), "invalid")
    assert text.count("Estimating agent") == 1  # an agent is nobody here, and is not named back


def test_a_person_out_of_sight_is_never_named(hub_ids):
    hub, ids = hub_ids
    # the crew lists its people: someone who is not on it is answered as somebody there is not
    texts = [refused(give(hub, "bo", ids["chore"], said), "invalid") for said in ("Finn", "Nadia", "finn")]
    assert len({t.replace(s, "?") for t, s in zip(texts, ("Finn", "Nadia", "finn"))}) == 1
    assert "Corkum" not in "".join(texts) and "Bo Zwicker" in texts[0]
    ok(give(hub, "bo", ids["chore"], "Sarah"))  # and of the two, only the one on it is meant
    assert read(hub, ids["chore"])["doer"] == "sarah"
    # who is on a private crew is not told to one who is not
    for crew in (ids["closed"], hub.key_of(ids["closed"]), "Night crew"):
        for said in ("Sarah", "Nadia"):  # one on it, and one nobody is: neither is told who else might be meant
            res = call(hub, "bo", "create_chore", {"what": "Look", "crew": crew, "doer": said})
            assert res["isError"] and "Chen" not in json.dumps(res) and "Olive" not in json.dumps(res)


def test_a_change_to_a_record_out_of_reach_says_nothing_of_who_may_be_named(hub_ids):
    hub, ids = hub_ids
    olive = hub.member("olive")
    chore = hub.create_record(olive, "Chore", {"what": "Night round", "crew": {"reference": ids["closed"]}})
    for said in ("Sarah", "Nadia"):
        res = call(hub, "bo", "update_chore", {"id": chore["id"], "version": "1", "doer": said})
        said = json.dumps(res)
        assert res["isError"] and not [x for x in ("Chen", "Olive", "Night", ids["closed"]) if x in said]


# ------------------------------------------------------------------------------------------ records
def test_a_reference_is_a_key_a_name_or_an_id(hub_ids):
    hub, ids = hub_ids
    for said in ("Grey Heron", "heron", "TW-14", ids["heron"], ids["heron"].split("/")[1]):
        rec = ok(call(hub, "una", "create_errand", {"what": f"By {said}", "boat": said}))
        assert read(hub, rec["ref"])["boat"]["reference"] == ids["heron"], said


def test_two_records_of_one_name_are_both_given_back(hub_ids):
    hub, ids = hub_ids
    n = hub.count_records(hub.member("una"), "Errand")
    res = call(hub, "una", "create_errand", {"what": "Scrape", "boat": "kestrel", "doer": "Bo"})
    text = refused(res, "which")
    [asked] = res["structuredContent"]["matches"]
    assert {m["ref"] for m in asked["matches"]} == {ids["kestrel"], ids["kestrel2"]} and "TW-12" in text
    assert hub.count_records(hub.member("una"), "Errand") == n
    res = call(hub, "una", "read_errand", {"id": "fetch"})  # the record a call is about goes the same way
    assert {m["ref"] for m in res["structuredContent"]["matches"][0]["matches"]} == {ids["rope"], ids["paint"]}
    assert ok(call(hub, "una", "read_errand", {"id": "fetch paint"}))["ref"] == ids["paint"]


def test_every_name_that_is_not_clear_is_asked_about_at_once(hub_ids):
    hub, _ = hub_ids
    res = call(hub, "una", "create_errand", {"what": "Scrape", "boat": "Kestrel", "about": "Fetch"})
    assert [m["argument"] for m in res["structuredContent"]["matches"]] == ["boat", "about"]


def test_a_record_out_of_sight_is_answered_as_one_there_is_not(hub_ids):
    hub, ids = hub_ids
    key = hub.key_of(ids["dispute"])
    said = ["Gannet mooring", "Tern mooring", key, "DISP-99"]
    texts = [refused(call(hub, "bo", "create_errand", {"what": "Look", "about": s}), "invalid") for s in said]
    assert len({t.replace(s, "?") for t, s in zip(texts, said)}) == 1
    # a model holds nothing of a group for people only: what Olive reads on her page, it is not told of
    texts = [refused(call(hub, "olive", "create_errand", {"what": "Look", "about": s}, model=True), "invalid") for s in said]
    assert len({t.replace(s, "?") for t, s in zip(texts, said)}) == 1
    ok(call(hub, "olive", "create_errand", {"what": "Look", "about": "Gannet mooring"}))


@pytest.mark.parametrize("model", [False, True])
def test_the_name_of_a_record_kept_from_the_reader_does_not_say_there_is_one(hub_ids, model):
    hub, ids = hub_ids
    olive = hub.member("olive")
    hidden = hub.create_record(olive, "Chore", {"what": "Night watch", "crew": {"reference": ids["closed"]}})["id"]
    for tool, more in (("read_chore", {}), ("update_chore", {"version": "1", "what": "Mine"})):
        for there, none in (("Night watch", "Dawn watch"), (hub.key_of(f"Chore/{hidden}"), "CHOR-99")):
            texts = [refused(call(hub, "bo", tool, {"id": said, **more}, model=model), "invalid", "not_found").replace(said, "?")
                     for said in (there, none)]
            assert texts[0] == texts[1]
    # one he may read is called what the hidden one has as its id: it is found, as if the hidden one were not there
    mine = hub.create_record(olive, "Chore", {"what": hidden, "crew": {"reference": ids["open"]}})["id"]
    assert ok(call(hub, "bo", "read_chore", {"id": hidden}, model=model))["ref"] == f"Chore/{mine}"
    assert ok(call(hub, "olive", "read_chore", {"id": hidden}))["ref"] == f"Chore/{hidden}"  # who reads it means it


def test_a_deleted_record_is_no_ones_name(hub_ids):
    hub, ids = hub_ids
    hub.delete_record(hub.member("una"), ids["kestrel2"], "sold", expected_version=version(hub, ids["kestrel2"]))
    rec = ok(call(hub, "una", "create_errand", {"what": "Scrape", "boat": "Kestrel"}))
    assert read(hub, rec["ref"])["boat"]["reference"] == ids["kestrel"]


def test_a_key_of_another_type_says_which_it_is(hub_ids):
    hub, ids = hub_ids
    text = refused(call(hub, "una", "create_errand", {"what": "Look", "boat": hub.key_of(ids["rope"])}), "invalid")
    assert "is an errand, not a vessel" in text


def test_the_rows_of_a_table_take_names(hub_ids):
    hub, ids = hub_ids
    rows = [{"step": "Lift", "who": "Sarah", "boat": "Grey Heron"}, {"step": "Wash", "who": "Bo Zwicker"}]
    v = {"id": "Sweep the slip", "version": version(hub, ids["chore"]), "steps": rows}
    ok(call(hub, "bo", "update_chore", v))
    kept = read(hub, ids["chore"])["steps"]
    assert [r["who"] for r in kept] == ["sarah", "bo"] and kept[0]["boat"]["reference"] == ids["heron"]
    text = refused(call(hub, "bo", "update_chore", {**v, "steps": [{"step": "Lift", "who": "Finn"}]}), "invalid")
    assert "steps row 1, who" in text


# ------------------------------------------------------------------------------------------ work
def test_a_start_form_and_a_tasks_answer_take_names(hub_ids):
    hub, ids = hub_ids
    text = refused(call(hub, "bo", "start_fetch", {"record": "Fetch rope", "input": {"driver": "Sarah"}}), "which")
    assert "driver" in text and not list(hub.db.runs.find({"record": ids["rope"], "workflow_id": "fetch"}))
    run = ok(call(hub, "bo", "start_fetch", {"record": "Fetch rope", "input": {"driver": "Sarah Chen", "after": "Fetch paint"}}))
    run = hub.engine.run(run["run"]["id"])
    assert run["record"] == ids["rope"] and run["ctx"]["input"] == {"driver": "s-chen", "after": ids["paint"]}
    item = next(i for i in hub.db.items.find({"run_id": run["id"]}) if i["kind"] == "task")
    refused(call(hub, "bo", "complete_item", {"item": item["id"], "output": {"next_driver": "Sarah"}}, sid="core"), "which")
    ok(call(hub, "bo", "complete_item", {"item": item["id"], "output": {"next_driver": "Mel"}}, sid="core"))
    assert hub.engine.run(run["id"])["ctx"]["plan"]["next_driver"] == "mel"


# ------------------------------------------------------------------------------------------ what is said and kept
def test_the_words_a_name_was_looked_up_by_are_not_on_the_track(hub_ids):
    hub, ids = hub_ids
    after = y.last_seq(hub)
    give(hub, "una", ids["rope"], "Sarah")
    [no] = [e for e in y.events(hub, after) if e["action"] == "mcp.refused"]
    assert "Sarah" not in json.dumps(no["data"])


def test_a_service_still_sends_ids_and_is_answered_as_before(hub_ids):
    hub, ids = hub_ids
    who = hub.member("dock-portal")
    from nova import mcp
    res = mcp.call_tool(hub, y.ORG, who, "update_errand", {"id": ids["rope"].split("/")[1], "version": version(hub, ids["rope"]),
                                                          "doer": "sarah"})
    assert "matches" not in res["structuredContent"]
