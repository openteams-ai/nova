"""The video pipeline adds the directions' people, sets their themes and gives them passphrases made for the recording
(#173): in a scratch_pipe_* database, the passphrases only ever in memory."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

VIDEOS = Path(__file__).resolve().parent.parent / "marketing" / "videos"
sys.path.insert(0, str(VIDEOS))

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
SIGN_IN = ("import json,sys;from pathlib import Path;from nova.hub import Hub;h=Hub(Path(sys.argv[1]));"
           "who,words=json.load(sys.stdin)\n"
           "try:\n h.sign_in(who,words);print(json.dumps(True))\n"
           "except Exception:\n print(json.dumps(False))")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("people")
    log, calls = [], []
    real = subprocess.run

    def spy(args, *a, **k):
        calls.append((list(args), dict(k.get("env") or {})))
        return real(args, *a, **k)
    H.subprocess.run = spy
    hub = H.ScratchHub("pipe", "openteams", tmp / "out", db="scratch_pipe_people", state=tmp / "state",
                       model="standin", owner="Ana Ng", owner_id="ana-ng", log=log.append)
    try:
        hub.init()
        hub.people(people(DIRECTIONS), DIRECTIONS["theme"])
        words = hub.passphrases(["priya", "sam"])
        yield hub, words, log, calls
    finally:
        H.subprocess.run = real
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


def test_no_passphrase_reaches_the_state_folder_the_log_or_a_child_process(built):
    hub, words, log, calls = built
    for w in words.values():
        raw = w.encode()
        assert not [f for f in hub.state.rglob("*") if f.is_file() and raw in f.read_bytes()]
        assert not [f for f in hub.state.parent.rglob("*") if f.is_file() and raw in f.read_bytes()]
        assert not any(w in line for line in log) and not any(w in line for line in hub.lines)
        assert not any(w in " ".join(map(str, argv)) for argv, _ in calls)
        assert not any(w in str(v) for _, env in calls for v in env.values())


@pytest.mark.xfail(strict=True, reason="the owner approves alone only once #121 is built: today every group of the "
                   "openteams overlay is held back and needs a second policy owner")
def test_a_held_back_group_ends_approved_by_the_owner(built):
    hub, *_ = built
    hub.people([{"id": "kit", "name": "Kit Roy", "groups": ["director"], "theme": None}])
    assert "director" in _run(hub, SHOW)["kit"][0]


def test_a_held_back_group_waits_for_the_owners_approval_and_the_build_says_so(built):
    hub, *_ = built
    # a group that approves changes is only requested when an owner adds a person: approving it needs the owner's own
    # approval (#121), which Nova does not give yet, so the step stops and says why instead of recording without it
    with pytest.raises(RuntimeError) as e:
        hub.people([{"id": "dee", "name": "Dee Fox", "groups": ["director"], "theme": None}])
    assert "#121" in str(e.value)
    assert _run(hub, SHOW)["dee"][2]["roles"] == ["director"]
