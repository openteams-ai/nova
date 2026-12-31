"""Whoever may not have a document open any more is taken out of it where Collabora runs at an address of its own (#759,
connectors/collabora/lib/doorkeeper.py): by Nova's own view, which takes out theirs and no one else's. Collabora is a stand-in that keeps its rules
of who may take a view out; the real one is in tests/test_coedit_limits.py (all invented)."""
import json
import types
import urllib.parse

import pytest

from conftest import M
from dmslib import coedit, coolws, doorkeeper, office_pages
from nova.limits import CHANGE
from test_editor_access import OUT, READS, desk, info  # noqa: F401 - desk is a fixture
from test_limits import yard  # noqa: F401 - a fixture of desk's
from test_limits_open import keep_out
from test_office import _call, _odt, mock_cool  # noqa: F401 - a fixture of desk's

pytestmark = pytest.mark.usefixtures("at_a_page")
KEEPER = doorkeeper.KEEPER


class Room:
    """The document as that Collabora has it open: its views, by number, and what it says to Nova's own (``seats``) when one comes or goes."""

    def __init__(self, w, fid):
        self.w, self.fid, self.views, self.seats, self.owner, self.last, self.joined = w, fid, {}, [], "", 0, 0

    def comes(self, token: str) -> int:
        """A view of whoever has this token: its number, or 0. The first one brings the file, and says who its owner is."""
        said = info(self.w, self.fid, token)
        if "UserId" not in said or not self.views and _call(self.w, "GET", self.fid, token, contents=True)[0] != 200:
            return 0
        self.owner = self.owner if self.views else said["OwnerId"]
        self.last += 1
        self.views[self.last] = said
        self.tell()
        return self.last

    def tell(self) -> None:
        rows = [{"id": n, "userid": v["UserId"], "username": v["UserFriendlyName"], "readonly": str(int(v["ReadOnly"]))} for n, v in self.views.items()]
        for seat in self.seats:
            seat.log.append("viewinfo: " + json.dumps(rows))

    def goes(self, n: int, by: int | None = None) -> None:
        me = self.views[by or n]
        if by is None or not me["ReadOnly"] or me["UserId"] == self.owner:
            self.views.pop(n, None)
            self.tell()


@pytest.fixture
def room(desk, monkeypatch):  # noqa: F811
    """``(room, desk)``: the document of ``desk`` with nobody in it yet, and Nova's view joining this Collabora."""
    monkeypatch.delenv("NOVA_COLLABORA_LOCAL", raising=False)
    w, _, _, fid, *_ = desk
    there = Room(w, fid)

    class Seat(coedit.CoolSocket):
        def ask(self, docurl: str) -> int:
            there.joined += 1
            there.seats.append(self)
            self.sock = types.SimpleNamespace(recv=self._nothing, close=lambda: None)
            self.me = there.comes(dict(urllib.parse.parse_qsl(docurl.partition("?")[2]))["access_token"])
            if not self.me:
                self.log.append("error: cmd=storage kind=loadfailed")
            return 0

        def _nothing(self, timeout):   # (it has said all it had to say)
            raise coolws.Closed("closed")

        def send(self, line: str) -> int:
            word, n = line.split()
            assert word == "removesession"
            there.goes(int(n), by=self.me)
            return 0

        def leave(self) -> None:
            there.seats.remove(self)
            if self.me:
                there.goes(self.me)
    w.door.transport = Seat
    return there, desk


def who(there: Room) -> list[tuple[str, bool]]:
    return [(v["UserId"], v["ReadOnly"]) for v in there.views.values()]


@pytest.mark.parametrize("way", OUT)
def test_whoever_loses_the_document_is_taken_out_and_the_others_go_on(room, way):
    there, (w, h, r, fid, sams, jos, ask) = room
    to_read, _ = w.issue(M(h, "jo"), fid, write=False, origin="")   # Jo has it open in another tab too, to read
    assert all(map(there.comes, (sams, jos, to_read, sams)))
    going = OUT[way](h, r)
    next(going)
    w.door.look()
    assert who(there) == [("sam", False), ("jo", False), ("jo", True), ("sam", False)] and there.joined == 0   # nobody has to go
    next(going, None)
    w.door.look()
    assert who(there) == [("sam", False), ("sam", False)] and there.joined == 1   # Nova is out again too
    w.door.look()
    assert there.joined == 1 and not there.comes(jos)
    assert _call(w, "POST", fid, sams, _odt("By Sam"))[0] == 200


@pytest.mark.parametrize("way", READS)
def test_whoever_may_only_read_it_now_loses_the_views_they_write_by(room, way):
    there, (w, h, r, fid, sams, jos, ask) = room
    to_read, _ = w.issue(M(h, "jo"), fid, write=False, origin="")
    assert all(map(there.comes, (sams, jos, to_read)))
    going = READS[way](h, r)
    next(going), next(going, None)
    w.door.look()
    assert who(there) == [("sam", False), ("jo", True)] and there.joined == 1
    assert there.comes(jos) and who(there)[-1] == ("jo", True)   # they come back to read, and stay
    w.door.look()
    assert len(there.views) == 3 and there.joined == 1
    h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={})   # and leave altogether later
    w.door.look()
    assert who(there) == [("sam", False)]


def test_a_view_that_collabora_lets_only_read_stays_until_they_may_not_read_either(room):
    """Opened to write, and only read there all the same (somebody else holds the file, say)."""
    there, (w, h, r, fid, sams, jos, ask) = room
    there.comes(sams)
    there.views[there.comes(jos)]["ReadOnly"] = True
    keep_out(h, r, CHANGE)
    w.door.look()
    assert who(there) == [("sam", False), ("jo", True)]
    keep_out(h, r)
    w.door.look()
    assert who(there) == [("sam", False)]


def test_a_document_that_nobody_has_open_any_more_is_not_opened_for_it(room):
    there, (w, h, r, fid, sams, jos, ask) = room
    there.goes(there.comes(jos))
    h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={})
    w.door.look()
    assert not there.views and there.joined == 1
    w.door.look()
    assert there.joined == 1 and "open_edit" not in h.db.office_drafts.get(fid)


def test_what_did_not_work_is_tried_again_at_the_next_look(room):
    there, (w, h, r, fid, sams, jos, ask) = room
    assert all(map(there.comes, (sams, jos)))
    h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={})
    seat, goes = w.door.transport, there.goes
    there.goes = lambda n, by=None: goes(n) if by is None else None   # it takes nobody out
    w.door.look()
    assert ("jo", False) in who(there)
    there.goes = goes

    class Away(seat):
        def ask(self, docurl):
            there.seats.append(self)
            self.me = 0
            raise coedit.Stopped("socket", "Collabora could not be joined")

    class Closing(seat):   # as the file is being closed, from the last time it was open
        def ask(self, docurl):
            there.seats.append(self)
            self.me = 0
            self.log.append("error: cmd=load kind=docunloading")
            return 0
    for other in (Away, Closing):
        w.door.transport = other
        w.door.look()
    assert ("jo", False) in who(there)
    w.door.transport = seat
    w.door.look()
    assert who(there) == [("sam", False)]


def test_novas_own_view_is_given_nothing_but_what_every_view_is_told(room):
    there, (w, h, r, fid, sams, jos, ask) = room
    token, _ = w.issue({"id": KEEPER}, fid, write=False, origin="", door=True)
    said, sams_ = info(w, fid, token), info(w, fid, sams)
    assert (said["UserId"], said["OwnerId"], said["ReadOnly"], said["UserCanWrite"]) == (KEEPER, sams_["OwnerId"], True, False)
    assert {k for k in said if said[k] != sams_[k]} == {"UserId", "UserFriendlyName", "UserCanWrite", "ReadOnly", "PostMessageOrigin"}
    for method, body, headers in (("GET", b"", {"contents": True}), ("POST", _odt("By nobody"), {}), ("POST", b"", {"override": "LOCK", "x_wopi_lock": "L1"})):
        code, _, out = _call(w, method, fid, token, body, **headers)
        assert code == 403 and b"Zephyr" not in out
    assert not h.db.office_drafts.get(fid).get("lock") and ask(token) == {"code": 404}
    assert f"=== '{KEEPER}'" in office_pages.EDITOR_JS   # the page draws no such reader


def test_in_the_pod_the_connection_is_novas_own_and_nobody_is_looked_for(room, monkeypatch):
    there, (w, h, r, fid, sams, jos, ask) = room
    monkeypatch.setenv("NOVA_COLLABORA_LOCAL", "127.0.0.1:1")
    assert info(w, fid, jos)["OwnerId"] == "sam" and not h.db.office_drafts.get(fid).get("opened_at")


def test_nobody_is_looked_for_who_opened_it_long_ago_and_no_agent(room):
    there, (w, h, r, fid, sams, jos, ask) = room
    w.check_file_info(M(h, "amara"), {"a": "a mention", "w": 1}, h.db.office_drafts.get(fid), M(h, "sam"))   # an agent's view goes by the mention it is for
    assert "opened_at" not in h.db.office_drafts.get(fid)
    assert all(map(there.comes, (sams, jos))) and sorted(h.db.office_drafts.get(fid)["open_edit"]) == ["jo", "sam"]
    h.set_status(M(h, "rana"), "jo", "disabled", "Left", stop="all", work={})
    h.db.office_drafts.update({"_id": fid}, {"$set": {"opened_at": "2026-01-01T00:00:00.000Z"}})
    w.door.look()
    assert there.joined == 0
    there.comes(sams)   # it is open again
    w.door.look()
    assert there.joined == 1 and {who for who, _ in who(there)} == {"sam"}


def test_it_looks_while_nova_is_served_and_until_another_takes_its_place(room, monkeypatch):
    there, (w, h, r, fid, sams, jos, ask) = room
    begun, looks = [], []
    monkeypatch.setattr(doorkeeper, "threading", types.SimpleNamespace(
        Thread=lambda target, **_: types.SimpleNamespace(start=lambda: begun.append(target))))
    there.comes(sams)
    assert not begun   # (a command line, a test)
    monkeypatch.setattr(h, "jobs_async", True)
    ask(sams)   # a page that was open as Nova started
    assert len(begun) == 1
    there.comes(sams), ask(sams)
    assert len(begun) == 1   # one is enough
    w.door._on = False
    there.comes(jos)
    assert len(begun) == 2

    def look():
        looks.append(len(looks))
        if len(looks) == 1:
            raise OSError("the database is away")   # it goes on after that
        h.editor = None
    monkeypatch.setattr(w.door, "look", look)
    monkeypatch.setattr(doorkeeper, "time", types.SimpleNamespace(sleep=lambda s: looks.append(s) if s > 20 else None))
    begun[0]()
    assert looks == [0, 1]   # and none after 20 seconds or more


# ------------------------------------------------------------------------------------------------ what is left in it
def opens(h, w, r: str) -> str:
    """The id of the file Sam is given who opens it now."""
    return w.open(M(h, "sam"), r, "file", h.read_record(M(h, "sam"), r)["file"]["blob"])["_id"]


@pytest.mark.parametrize("who_writes", ["nobody else", "somebody else"])
def test_the_next_is_not_put_into_what_somebody_kept_out_left_unless_another_writes_in_it(room, who_writes):
    """It is given the file under another id, which Collabora reads from Nova."""
    there, (w, h, r, fid, sams, jos, ask) = room
    there.comes(jos)
    if who_writes == "somebody else":
        there.comes(sams)
    assert opens(h, w, r) == fid and there.joined == 0   # nobody has lost it
    keep_out(h, r)
    got = opens(h, w, r)
    assert opens(h, w, r) == got and there.joined == (1 if got != fid else 2)
    assert (got == fid) == (who_writes == "somebody else")
    if got != fid:
        sess = h.db.office_drafts.get(got)
        token, _ = w.issue(M(h, "sam"), got, write=True, origin="")
        assert _call(w, "GET", got, token, contents=True)[0] == 200 and sess["base"] == h.db.office_drafts.get(fid)["base"]
        assert info(w, fid, sams)["ReadOnly"] and _call(w, "POST", fid, sams, _odt("Left there"))[0] == 403   # nothing more is taken there


def test_of_two_who_open_it_at_the_same_moment_one_makes_the_new_session_and_both_are_given_it(room):
    there, (w, h, r, fid, sams, jos, ask) = room
    there.comes(jos)
    keep_out(h, r)
    read = h.db.office_drafts.get(fid)   # as each of the two read it, before either had marked it
    got = w._afresh(read, {"jo"})["_id"]
    token, _ = w.issue(M(h, "sam"), got, write=True, origin="")
    assert info(w, got, token)["UserCanWrite"] and _call(w, "POST", got, token, b"", override="LOCK", x_wopi_lock="L1")[0] == 200
    assert w._afresh(read, {"jo"})["_id"] == got
    sess = h.db.office_drafts.get(got)
    assert sess["lock"]["id"] == "L1" and sess["writers"] == ["sam"]


@pytest.mark.parametrize("saved_by, carried", [(("sam", "jo"), True), (("jo",), False)], ids=["sam-too", "jo-alone"])
def test_what_nova_accepted_goes_with_the_new_session_and_what_only_they_saved_is_set_aside(room, saved_by, carried):
    there, (w, h, r, fid, sams, jos, ask) = room
    there.comes(jos)
    for one in saved_by:
        assert _call(w, "POST", fid, {"sam": sams, "jo": jos}[one], _odt(f"By {one}"), x_cool_wopi_isautosave="true")[0] == 200
    working = h.db.office_drafts.get(fid)["working"]
    keep_out(h, r)
    sess = h.db.office_drafts.get(opens(h, w, r))
    assert working and sess["working"] == (working if carried else None)
    assert carried or sess["refused"]["blob"] == working
