"""A running server takes up a definition that another process put into force: whatever changed it (the command line, a worker
of its own), the server works out anew what it keeps of the definitions before the next request, tick, job, round of an agent or
MCP call answers. It asks one small row set of the store, the counters every write raises (``CatalogMixin._definitions_followed``).

``served`` is the server, ``line`` the command line beside it: two hubs on one database. The organization is a copy of the
thin root (tests/packs/thin-root) with a crew's record type, open at first, for its members once it is changed."""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

import defs
from conftest import M, set_access
from nova import mcp
from nova import connectors as conn
from nova import pack as packmod
from nova.agents.runner import AgentRunner, Refused
from nova.hub import Denied, Hub
from nova.web.server import App
from test_store_batch import trips  # noqa: F401 - what reaches the database
from test_trial_apart import LONG

HERE = Path(__file__).parent / "packs"
OPEN = {"id": "Crew", "key": "CRW", "label": "Crew", "plural": "Crews", "scheme": "crews", "title": "{name}",
        "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True}]}
MEMBERS = {**OPEN, "members": {"field": "people"}}
AT_FIRST = {"Space": "people", "SpacePicture": "owned_by"}   # the types under a scope that every organization has
SHIFT = {"id": "Shift", "key": "SHF", "label": "Shift", "plural": "Shifts", "scheme": "crews", "title": "{name}",
         "field": [{"name": "name", "required": True}]}
SCHEME = {"schemes": [{"id": "crews", "name": "Crews", "record_types": []}]}
WHO = {a: ["kit-lead", "kit-desk"] for a in ("view", "create", "edit", "delete", "move")}


@pytest.fixture(autouse=True)
def places(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    shutil.copytree(HERE / "thin-modules", tmp_path / "modules")
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    monkeypatch.setattr(conn, "CONNECTORS_DIRS", [tmp_path / "connectors"])


def write(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))


def brings(where: Path, head: dict, *types) -> None:
    """A module or a connector with these types, in the scheme it declares."""
    [(what, _)] = head.items()
    write(where / f"{what}.json", {**head, **SCHEME})
    for t in types:
        write(where / "types" / f"{t['id']}.json", t)


def crew_module(tmp_path, version, *types):
    brings(tmp_path / "modules" / "crews", {"module": {"requires_core": "1", "id": "crews", "name": "Crews", "version": version,
                                                       "summary": "Crews.", "requires": []}}, *types)


def crew_connector(tmp_path, version, *types):
    brings(tmp_path / "connectors" / "crew", {"connector": {"requires_core": "1", "id": "crew", "name": "Crews from outside",
                                                            "version": version, "summary": "Crews.", "needs": ["kit"]}}, *types)


def organization(tmp_path, *own, requires=("kit",), **words):
    """``(where it is, its overlay's folder)``: installed, with ``own`` as the overlay's own types."""
    root = tmp_path / "overlays" / "marina"
    shutil.copytree(HERE / "thin-root", root)
    named = {**(SCHEME if own else {}), **words}
    defs.edit(root / "pack", lambda d: (d.update(named), d["organization"].update(requires=list(requires)),
                                        d["access"]["schemes"].update({"crews": WHO} if named or len(requires) > 1 else {})) and None)
    for t in own:
        write(root / "types" / f"{t['id']}.json", t)
    hub = Hub(tmp_path / "state", pack=str(root))
    hub.install(str(root))
    return tmp_path / "state", root


def overlay_upgraded(line, root, **words):
    defs.edit(root / "pack", lambda d: (d.update(words), d["organization"].update(version="2"), d["access"]["schemes"].update(crews=WHO)) and None)
    line.review_pack(M(line, "lee"), str(root))
    line.upgrade_pack(M(line, "kai"))


# ---- each way a definition comes into force: ``(the state, what the command line then does)``

def by_an_overlay_upgrade(tmp_path):
    state, root = organization(tmp_path)

    def change(line):
        write(root / "types" / "Crew.json", MEMBERS)
        overlay_upgraded(line, root, **SCHEME)
    return state, change


def by_a_module_upgrade(tmp_path):
    crew_module(tmp_path, "1", SHIFT)
    state, _ = organization(tmp_path, requires=("kit", "crews"))
    crew_module(tmp_path, "2", SHIFT, MEMBERS)

    def change(line):
        line.approve_module_code(M(line, "lee"), "crews")
        line.upgrade_module(M(line, "kai"), "crews")
    return state, change


def by_a_hand_over(tmp_path):
    """The overlay's type of a shift goes to a module, which has one of a crew too."""
    state, root = organization(tmp_path, SHIFT)
    crew_module(tmp_path, "1", SHIFT, MEMBERS)

    def change(line):
        line.approve_module_code(M(line, "lee"), "crews")
        (root / "types" / "Shift.json").unlink()
        defs.edit(root / "pack", lambda d: d.pop("schemes") and d["organization"].update(requires=["kit", "crews"]))
        overlay_upgraded(line, root, hand_over=[{"to": "crews", "types": ["Shift"], "schemes": ["crews"]}])
    return state, change


def by_a_connector_installed(tmp_path):
    state, root = organization(tmp_path)
    crew_connector(tmp_path, "1", MEMBERS)
    overlay_upgraded(Hub(state), root, connectors=["crew"])

    def change(line):
        line.approve_connector_code(M(line, "lee"), "crew")
        line.install_connector(M(line, "kai"), "crew")
    return state, change


def by_a_connector_upgrade(tmp_path):
    crew_connector(tmp_path, "1", {**SHIFT, "id": "CrewShift"})
    state, _ = organization(tmp_path, connectors=["crew"])
    crew_connector(tmp_path, "2", {**SHIFT, "id": "CrewShift"}, MEMBERS)

    def change(line):
        line.approve_connector_code(M(line, "lee"), "crew")
        line.upgrade_connector(M(line, "kai"), "crew")
    return state, change


def by_an_approval(tmp_path):
    state, _ = organization(tmp_path, OPEN)

    def change(line):
        line.approve(M(line, "kai"), "type", "Crew", line.propose("type", M(line, "lee"), json.dumps(MEMBERS))["version"])
    return state, change


# ---- what a member asks of a server: whether it names the night crew

def get(served, who, path):
    code, _, page = App(served, dev=True).handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
    return code == 200 and "Night crew" in page.decode()


def its_page(served, who, ref, tokens):
    return get(served, who, f"/records/{ref}")


def the_list(served, who, ref, tokens):
    return get(served, who, "/records/Crew")


def the_search(served, who, ref, tokens):
    return get(served, who, "/search?q=night")


def the_count(served, who, ref, tokens):
    served.sync_modules()   # what each request begins with
    return bool(served.count_records(M(served, who), "Crew"))


def over_mcp(served, who, ref, tokens):
    ask = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find_by_key", "arguments": {"key": served.key_of(ref)}}}
    code, _, got = App(served, dev=True).handle("POST", "/mcp/core", {
        "authorization": f"Bearer {tokens[who]}", "content-type": "application/json", "accept": "application/json, text/event-stream"},
        json.dumps(ask).encode())
    assert code == 200, got
    return "Night crew" in got.decode()


ASKED = [its_page, the_list, the_search, the_count, over_mcp]


def tokens_of(hub, *who) -> dict:
    mcp.ask_access(hub, M(hub, "lee"), "core", roles=["kit-lead", "kit-desk"], acknowledged=True, reason="the crews",
                   clients=[{"name": "a client", "runs_in": "Canada"}])
    mcp.approve_access(hub, M(hub, "kai"), "core")
    return {w: mcp.issue_token(hub, M(hub, w), w, servers_=["core"], client="a client", runs_in="Canada", label="test") for w in who}


def night_crew(hub) -> str:
    return "Crew/" + hub.create_record(M(hub, "lee"), "Crew", {"name": "Night crew", "people": ["lee"]})["id"]


@pytest.mark.parametrize("way", [by_an_overlay_upgrade, by_a_module_upgrade, by_a_hand_over, by_a_connector_installed,
                                 by_a_connector_upgrade, by_an_approval])
def test_a_running_server_takes_it_up_at_the_next_request(tmp_path, way):
    state, change = way(tmp_path)
    line = Hub(state)
    tokens = tokens_of(line, "lee", "dale")
    there = "Crew" in line.record_types()
    ref = night_crew(line) if there else None
    servers = [(asked, Hub(state)) for asked in ASKED]   # one for each, so that each is the first thing its server is asked
    for asked, served in servers:
        served.scoped_types()
        if there:
            assert asked(served, "lee", ref, tokens) and asked(served, "dale", ref, tokens)
    change(line)
    ref = ref or night_crew(line)
    for asked, served in servers:
        assert not asked(served, "dale", ref, tokens), asked.__name__
        assert asked(served, "lee", ref, tokens), asked.__name__


@pytest.fixture
def two(tmp_path):
    """``(the server, the command line)``, the crew's type open."""
    state, _ = organization(tmp_path, OPEN)
    served, line = Hub(state), Hub(state)
    assert served.scoped_types() == AT_FIRST
    return served, line


def for_its_members(line, crew=MEMBERS):
    line.approve(M(line, "kai"), "type", "Crew", line.propose("type", M(line, "lee"), json.dumps(crew))["version"])


@pytest.fixture
def other():
    with ThreadPoolExecutor(1) as pool:
        yield pool


def test_who_takes_a_way_out_of_a_workflow_is_what_another_process_approved(two):
    served, line = two
    assert served.exit_groups("kit-inspect", "inspected") == ["kit-worker"]
    set_access(line, "kit-inspect", exits={"inspected": ["kit-lead"]}, by="lee", approved_by="kai")
    served.sync_modules()
    assert served.exit_groups("kit-inspect", "inspected") == ["kit-lead"]


def test_a_write_goes_by_the_definitions_its_own_transaction_sees(two):
    served, line = two
    for_its_members(line)
    ref = night_crew(served)   # nothing asked the server to look: the request of this write began before the change, say
    assert served.scoped_types() == {**AT_FIRST, "Crew": "people"}
    for hub in (served, line):
        with pytest.raises(Denied):
            hub.read_record(M(hub, "dale"), ref)


def test_the_overlay_s_code_and_settings_wait_for_a_restart(tmp_path):
    state, root = organization(tmp_path)
    served, line = Hub(state), Hub(state)
    served.scoped_types()
    write(root / "types" / "Crew.json", MEMBERS)
    defs.edit(root / "pack", lambda d: d["calendar"].update(slot_minutes=15))
    (root / "scripts").mkdir()
    (root / "scripts" / "automate.py").write_text("ACTIONS = {'marina.hello': lambda *a: {'summary': 'Hello'}}\n")
    overlay_upgraded(line, root, **SCHEME)
    served.sync_modules()
    assert served.scoped_types() == {**AT_FIRST, "Crew": "people"}
    assert served.pack.calendar["slot_minutes"] == 30 and "marina.hello" not in served.pack.actions
    again = Hub(state)
    assert again.pack.calendar["slot_minutes"] == 15 and "marina.hello" in again.pack.actions


def test_nothing_changed_is_one_small_read(two, trips):  # noqa: F811
    served, line = two
    served.sync_modules()
    trips.log.clear()
    served.sync_modules()
    assert trips.log == [("find", "cache_gens")]
    line.db.set_setting("a-place-of-the-clock", 1)
    kept = served._defs
    trips.log.clear()
    served.sync_modules()
    assert trips.reads("settings") == 2 and served._defs is kept   # a setting was written: whether it is the modules'
    trips.log.clear()
    served.sync_modules()
    assert trips.log == [("find", "cache_gens")]


def test_the_process_that_makes_a_change_does_not_read_everything_anew(two):
    served, _ = two
    for_its_members(served)
    kept = served._defs
    served.sync_modules()
    night_crew(served)
    assert served._defs is kept and served.scoped_types() == {**AT_FIRST, "Crew": "people"}


def test_a_page_has_one_set_of_definitions_to_its_end(two, other):
    served, line = two
    with served.definitions_read_once():
        assert served.scoped_types() == AT_FIRST
        for_its_members(line)
        assert other.submit(served.sync_modules).result(LONG) is False
        assert other.submit(served.scoped_types).result(LONG) == {**AT_FIRST, "Crew": "people"}
        assert served.from_types() == [] and ("from types",) in served._defs   # worked out of its own rows ...
    assert served.scoped_types() == {**AT_FIRST, "Crew": "people"}
    assert ("from types",) not in served._defs                                 # ... and kept for nobody else


def test_a_page_that_notes_something_down_goes_on_with_its_set(two):
    served, line = two
    with served.db.reads_once(), served.definitions_read_once():
        for_its_members(line)
        with served.db:
            assert served.scoped_types() == AT_FIRST
    with served.db:
        assert served.scoped_types() == {**AT_FIRST, "Crew": "people"}


def test_what_is_worked_out_while_a_change_comes_into_force_is_not_kept_with_it(two, other):
    served, line = two

    def meanwhile():
        for_its_members(line)
        other.submit(served.sync_modules).result(LONG)
        return "by the ones before"
    assert served._worked_out(("a test's",), meanwhile) == "by the ones before"
    assert ("a test's",) not in served._defs


def test_an_agent_s_step_reads_them_anew(two, other):
    served, line = two
    with served.db.reads_once(cached_only=True):
        assert served.record_type("Crew").members is None
        for_its_members(line)
        assert served.record_type("Crew").members is None   # what it read is kept, until this process has seen the change
        other.submit(served.sync_modules).result(LONG)
        assert served.record_type("Crew").members


def test_a_round_of_an_agent_begins_with_what_another_process_changed():
    said = []
    client = SimpleNamespace(hub=SimpleNamespace(sync_modules=lambda: said.append("looked")),
                             alive=lambda: said.append("alive"), me=lambda: {"id": "a", "name": "An agent", "status": "gone"})
    with pytest.raises(Refused):
        AgentRunner(client, None, log=said.append).work_once()
    assert said == ["looked", "alive"]
