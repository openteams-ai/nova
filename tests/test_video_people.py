"""The video pipeline adds the directions' people, sets their themes and gives them passphrases made for the recording
(#173): in a scratch_pipe_* database, the passphrases only ever in memory."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

VIDEOS = Path(__file__).resolve().parent.parent / "marketing" / "videos"
sys.path.insert(0, str(VIDEOS))

from conftest import TEST_URI  # noqa: E402
from pipeline import hub as H  # noqa: E402
from pipeline.org import people  # noqa: E402

DIRECTIONS = {"org": {"overlay": "openteams", "owner": {"id": "ana-ng", "name": "Ana Ng"}}, "theme": "light",
              "people": [{"id": "priya", "name": "Priya Rao", "groups": [], "theme": "dark"},
                         {"id": "sam", "name": "Sam Lee", "groups": []}]}


def test_directions_people_and_theme_are_read_and_checked():
    got = people(DIRECTIONS)
    assert [(p["id"], p["groups"], p["theme"]) for p in got] == [("priya", [], "dark"),
                                                                 ("sam", [], "light")]
    for bad in ({"theme": "blue"}, {"people": [{"id": "ana-ng", "name": "A"}]},
                {"people": [{"id": "x", "name": "X", "color": 1}]},
                {"people": [{"id": "x", "name": "X"}, {"id": "x", "name": "Y"}]},
                {"people": [{"id": "x", "name": "X", "theme": "pink"}]}):
        with pytest.raises(SystemExit):
            people({**DIRECTIONS, **bad})


def _run(hub, code, stdin=""):
    out = subprocess.run([hub.python, "-c", code, str(hub.state)], env=hub.env, cwd=H.ROOT, text=True, input=stdin,
                         stdout=subprocess.PIPE, check=True).stdout
    return json.loads(out.strip().splitlines()[-1])


SHOW = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));"
        "print(json.dumps({m['id']:[m['roles'],h.preferences(m['id'])['theme'],h.role_request(m['id'])] "
        "for m in h.members('person')}))")
SIGN_IN = ("import json,sys;from pathlib import Path;from nova.hub import Hub, Denied;h=Hub(Path(sys.argv[1]));"
           "who,words=json.load(sys.stdin)\n"
           "try:\n h.sign_in(who,words);print(json.dumps(True))\n"
           "except Denied:\n print(json.dumps(False))")


MARK = "&appName=nova-video-people"


def _database_text(hub) -> str:
    """Every document of every collection of the scratch database, as text (the plain passphrase words would show)."""
    code = ("import json,sys;from nova.db import open_database;s=open_database();"
            "print(json.dumps({n:[d for d in s.db[n].find()] for n in s.db.list_collection_names()},default=str))")
    out = subprocess.run([hub.python, "-c", code], env=hub.env, cwd=H.ROOT, text=True, stdout=subprocess.PIPE,
                         check=True).stdout
    return out


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("people")
    log, calls = [], []
    real = subprocess.run

    def spy(args, *a, **k):
        calls.append((list(args), dict(k.get("env") or {})))
        return real(args, *a, **k)
    # its own database per fixture instance, so CI's shards (which run at once on one Mongo) never drop each other's
    name = f"scratch_pipe_people_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    with pytest.MonkeyPatch.context() as mp:
        # the run's test Mongo (a module fixture is set up before conftest's); the marker makes it differ from the
        # pipeline's default even when NOVA_TEST_DATABASE is unset, so the check below needs this line
        mp.setenv("NOVA_DATABASE", TEST_URI + MARK)
        mp.setattr(H.subprocess, "run", spy)
        hub = H.ScratchHub("pipe", "openteams", tmp / "out", db=name, state=tmp / "state",
                           model="standin", owner="Ana Ng", owner_id="ana-ng", log=log.append)
        try:
            assert hub.env["NOVA_DATABASE"] == TEST_URI + MARK != H.DEFAULT_DB
            hub.init()
            hub.people(people(DIRECTIONS), DIRECTIONS["theme"])
            words = hub.passphrases(["priya", "sam"])
            yield hub, words, log, calls
        finally:
            mp.undo()
            hub.stop()


def test_members_and_groups_exist_and_each_themes_is_set(built):
    hub, *_ = built
    got = _run(hub, SHOW)
    assert set(got) >= {"ana-ng", "priya", "sam"}
    assert got["priya"][1] == "dark" and got["sam"][1] == "light" and got["ana-ng"][1] == "light"


def test_each_person_signs_in_with_the_passphrase_held_in_memory(built):
    hub, words, *_ = built
    assert set(words) == {"priya", "sam"} and words["priya"] != words["sam"]
    for who, w in words.items():
        assert _run(hub, SIGN_IN, json.dumps([who, w])) is True
        assert _run(hub, SIGN_IN, json.dumps([who, w + "x"])) is False


def test_no_passphrase_reaches_the_state_folder_the_database_the_log_stderr_or_a_child_process(built):
    # (the server is not started in this test, so hub.lines holds nothing to scan; the log the build writes is `log`)
    hub, words, log, calls = built
    stored = _database_text(hub)
    p = subprocess.run([hub.python, str(Path(H.__file__).with_name("hubctl.py")), "--state", str(hub.state),
                        "passphrases", "sam"], cwd=H.ROOT, env=hub.env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True)
    assert p.returncode == 0, p.stderr[-1500:]
    fresh = json.loads(p.stdout.strip().splitlines()[-1])["words"]["sam"]
    assert fresh and fresh != words["sam"] and p.stderr.count(fresh) == 0 and not p.stderr.strip()
    stored_after = _database_text(hub)
    for w in [*words.values(), fresh]:
        raw = w.encode()
        assert not [f for f in hub.state.rglob("*") if f.is_file() and raw in f.read_bytes()]
        assert not [f for f in hub.state.parent.rglob("*") if f.is_file() and raw in f.read_bytes()]
        assert w not in stored and w not in stored_after
        assert not any(w in line for line in log) and not any(w in line for line in hub.lines)
        assert not any(w in " ".join(map(str, argv)) for argv, _ in calls)
        assert not any(w in str(v) for _, env in calls for v in env.values())
    assert "passphrase" in stored_after  # the scan reads the real collections (hashes live there)


GROUP_AFTER = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));"
               "o=h.member('ana-ng');inst={'id':'installer:test','kind':'installer'}\n"
               "h.add_member(o,{'id':'lee','kind':'person','name':'Lee Tran','roles':[]})\n"
               "h._apply_roles(inst,'lee',set(),{'sbir-lead'})\n"
               "print(json.dumps({'roles':h.member('lee')['roles'],'beyond':sorted(h.beyond_roles(o))}))")
INBOX = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));"
         "print(json.dumps([i['title'] for i in h.engine.inbox(h.member('lee'))]))")


def test_a_person_in_a_group_the_owner_does_not_reach_gets_a_passphrase_and_no_setup_notice(built):
    hub, *_ = built
    got = _run(hub, GROUP_AFTER)
    assert "sbir-lead" in got["roles"] and "sbir-lead" in got["beyond"]  # a group the owner cannot issue a code for
    words = hub.passphrases(["lee"])["lee"]
    assert _run(hub, SIGN_IN, json.dumps(["lee", words])) is True
    assert not [t for t in _run(hub, INBOX) if "setup code" in t.lower()]


class AloneNotYet(Exception):
    """The people step's stop that names #121: the one failure this test expects."""


@pytest.mark.xfail(strict=True, raises=AloneNotYet, reason="the owner approves alone only once #121 Phase 2 gives "
                   "approve_roles alone=\"<reason>\" (hubctl passes it as soon as the parameter exists): today every "
                   "group of the openteams overlay is held back and needs a second policy owner")
def test_a_held_back_group_ends_approved_by_the_owner(built):
    hub, *_ = built
    try:
        hub.people([{"id": "kit", "name": "Kit Roy", "groups": ["director"], "theme": None}])
    except RuntimeError as e:  # a failure of the fixture or of anything else is a RuntimeError too: it must fail
        if "#121" not in str(e):
            raise
        raise AloneNotYet(str(e)) from e
    assert "director" in _run(hub, SHOW)["kit"][0]


RETRY = ("import sys,json\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[2])\nimport hubctl\n"
         "from nova.hub import Hub\nfrom nova import store\n"
         "h=Hub(Path(sys.argv[1]));real=store.Store._commit;n=[0]\n"
         "def once(self,s):\n n[0]+=1\n if n[0]==1: raise store.Transient('injected: the transaction was lost')\n return real(self,s)\n"
         "store.Store._commit=once\n"
         "hubctl.set_passphrase(h,'sam','three-fresh-words-here')\n"
         "print(json.dumps({'commits':n[0],'in':bool(h.sign_in('sam','three-fresh-words-here'))}))")


def test_hubctl_runs_a_passphrase_again_when_the_database_loses_the_transaction_once(built):
    hub, *_ = built
    got = subprocess.run([hub.python, "-c", RETRY, str(hub.state), str(Path(H.__file__).parent)], env=hub.env,
                         cwd=H.ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert got.returncode == 0, got.stderr[-1500:]
    out = json.loads(got.stdout.strip().splitlines()[-1])
    assert out["commits"] >= 2 and out["in"] is True


def test_a_held_back_group_waits_for_the_owners_approval_and_the_build_says_so(built):
    hub, *_ = built
    # a group that approves changes is only requested when an owner adds a person: approving it needs the owner's own
    # approval (#121), which Nova does not give yet, so the step stops and says why instead of recording without it
    with pytest.raises(RuntimeError) as e:
        hub.people([{"id": "dee", "name": "Dee Fox", "groups": ["director"], "theme": None}])
    assert "#121" in str(e.value)
    assert _run(hub, SHOW)["dee"][2]["roles"] == ["director"]


ACK = ("import sys,json\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[2])\nimport hubctl\n"
       "from nova.hub import Hub\nfrom nova import store\n"
       "h=Hub(Path(sys.argv[1]));m=h.member('sam');h.issue_setup_code(h.member('ana-ng'),'sam')\nids=[i['id'] for i in h.engine.inbox(m) if i['kind']=='notice']\n"
       "real=store.Store._commit;n=[0]\n"
       "def once(self,s):\n n[0]+=1\n if n[0]==1: raise store.Transient('injected: the transaction was lost')\n return real(self,s)\n"
       "store.Store._commit=once\n"
       "hubctl.acknowledge(h,m,ids[0])\n"
       "print(json.dumps({'commits':n[0],'left':len([i for i in h.engine.inbox(m) if i['id']==ids[0] and i['status'] in ('open','claimed')])}))")


def test_hubctl_acknowledges_a_notice_again_when_the_database_loses_the_transaction_once(built):
    hub, *_ = built
    # the script gives sam a notice (the owner issuing a setup code sends one), then acknowledges it
    got = subprocess.run([hub.python, "-c", ACK, str(hub.state), str(Path(H.__file__).parent)], env=hub.env,
                         cwd=H.ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert got.returncode == 0, got.stderr[-1500:]
    out = json.loads(got.stdout.strip().splitlines()[-1])
    assert out["commits"] >= 2 and out["left"] == 0


SEEDED = ("import sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));o=h.member('ana-ng')\n"
          "h.add_member(o,{'id':'rae','kind':'person','name':'Rae Wong','roles':[]})\n"
          "h.set_preferences(h.member('rae'),{'theme':'dark'});print('true')")


def test_a_person_already_stored_as_dark_comes_out_light_under_the_directions_theme(built):
    hub, *_ = built
    _run(hub, SEEDED)
    assert _run(hub, SHOW)["rae"][1] == "dark"
    hub.people([{"id": "priya", "name": "Priya Rao", "groups": [], "theme": "dark"}], "light")
    got = _run(hub, SHOW)
    assert got["rae"][1] == "light" and got["priya"][1] == "dark"  # her own entry still wins
