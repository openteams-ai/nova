"""What agents wrote in the records a package holds, said read with one press on the package's own page (#770, ``nova/web/unread_pages.py``):
each through the same ``mark_read`` as on its own page, so nobody may say more than before."""
import re
import urllib.parse

import pytest

from conftest import M, off_the_list
from dmstree import read
from nova import agent_writes
from nova.web import unread_pages
from nova.web.server import App
from test_dms_packages import a_package, dms  # noqa: F401 - dms is a fixture
from test_unread_in_package import AGENT_WROTE, fewer_may_open, in_review, unread, written

SENT = {"host": "127.0.0.1:8204", "content-type": "application/x-www-form-urlencoded"}


def signed_in(who: str) -> dict:
    return {**SENT, "cookie": f"nova_as={who}", "origin": "http://127.0.0.1:8204"}


def page(h, ref: str, who: str = "sam") -> str:
    code, _, body = App(h, dev=True).handle("GET", f"/records/{ref}", signed_in(who), b"")
    assert code == 200, body.decode()[:2000]
    return body.decode()


def part(h, ref: str, who: str = "sam") -> str:
    """The part of the package's page that says what nobody has read, or ""."""
    got = re.search(r'<section class="flash warning unread-held".*?</section>', page(h, ref, who), re.S)
    return got.group(0) if got else ""


def listed(said: str) -> list:
    """What the button would send, as it was drawn."""
    return re.findall(r'name="held" value="([^"]+)"', said)


def press(h, pkg: str, held: list, who: str = "sam", headers: dict | None = None):
    sent = urllib.parse.urlencode([("held", x) for x in held]).encode()
    code, _, body = App(h, dev=True).handle("POST", f"/records/{pkg}/read-held", headers or signed_in(who), sent)
    return code, body.decode()


def two(h) -> dict:
    p = a_package(h)
    written(h, p["one"])
    written(h, p["two"])
    return p


def test_one_press_covers_all_that_is_listed_and_the_part_goes_away(dms):
    h = dms
    p = a_package(h)
    assert part(h, p["package"]) == ""                                   # nothing to say
    written(h, p["one"])
    written(h, p["two"])
    said = part(h, p["package"])
    assert "I have read what agents wrote in these 2 controlled documents" in said, said
    for doc in (p["one"], p["two"]):
        assert h.key_of(doc) in said and f'href="/records/{doc}"' in said and "Writer wrote this" in said
    assert sorted(x.split("|")[:2] for x in listed(said)) == sorted([[p["one"], "1"], [p["two"], "1"]])
    assert press(h, p["package"], listed(said))[0] == 303
    assert not unread(h, p["one"]) and not unread(h, p["two"]) and part(h, p["package"]) == ""
    for doc in (p["one"], p["two"]):                                     # each its own line on the track
        assert [e["actor"] for e in h.db.events.find({"subject": doc, "action": "record.read"})] == ["sam"]
    assert not h.db.events.count({"subject": p["package"], "action": "record.read"})


def test_while_the_package_holds_them_locked_too_and_not_in_a_withdrawn_one(dms):
    h = dms
    p = in_review(h)
    said = part(h, p["package"])
    assert len(listed(said)) == 2, said
    h.update_record(M(h, "amara"), p["package"], {"status": "withdrawn", "withdrawn_because": "Not needed"})
    assert part(h, p["package"]) == ""
    code, body = press(h, p["package"], listed(said))
    assert code == 409 and unread(h, p["one"]) and unread(h, p["two"]), body


def test_one_an_agent_wrote_on_since_the_page_was_drawn_stays_unread_and_is_named(dms):
    h = dms
    p = two(h)
    held = listed(part(h, p["package"]))
    written(h, p["two"])
    code, body = press(h, p["package"], held)
    assert code == 409 and not unread(h, p["one"]) and unread(h, p["two"])
    assert h.key_of(p["two"]) in body and "wrote on it again" in body and h.key_of(p["one"]) not in body.split("<main")[1], body


def test_one_read_meanwhile_and_written_again_stays_unread(dms, monkeypatch):
    """The numbering of the writes begins again once somebody has read it: the press still says nothing of the new one."""
    h = dms
    p = two(h)
    held = listed(part(h, p["package"]))
    assert press(h, p["package"], held)[0] == 303
    monkeypatch.setattr(agent_writes, "utcnow", lambda: "2099-01-01T00:00:00Z")
    written(h, p["one"])
    code, body = press(h, p["package"], held)
    assert code == 409 and unread(h, p["one"]) and "wrote on it again" in body, body


def test_one_somebody_read_meanwhile_is_no_failure(dms):
    h = dms
    p = two(h)
    held = listed(part(h, p["package"]))
    assert press(h, p["package"], held[:1])[0] == 303
    assert press(h, p["package"], held)[0] == 303 and not unread(h, p["two"])


def test_a_token_says_nothing_of_it(dms):
    h = dms
    p = two(h)
    key = h.issue_token(M(h, "sam"), "sam", "test")
    code, body = press(h, p["package"], [f"{p['one']}|1"], headers={**SENT, "authorization": f"Bearer {key}"})
    assert code == 403 and "nly a person says they have read it" in body and h.key_of(p["one"]) not in body and unread(h, p["one"])


def test_who_may_open_but_not_edit_is_told_somebody_else_says_it(dms, monkeypatch):
    h = dms
    p = two(h)
    off_the_list(h, monkeypatch, ("Document",), "sam", act="edit")
    said = part(h, p["package"])
    assert "Somebody who may edit these says they have read them" in said and h.key_of(p["one"]) in said, said
    assert not listed(said) and "<button" not in said
    code, body = press(h, p["package"], [f"{p['one']}|1"])
    assert code == 409 and unread(h, p["one"]) and "may not write" in body, body


def test_what_may_not_be_opened_is_not_named(dms, monkeypatch):
    h = dms
    p = two(h)
    key = h.key_of(p["two"])
    fewer_may_open(h, monkeypatch, p["two"])
    said = part(h, p["package"], "amara")
    assert p["two"] not in said and key not in said, said
    assert h.key_of(p["one"]) in said, said
    assert "others you may not open" not in said, said                    # (a limit: it is not there for them)


def test_a_press_for_one_they_may_not_open_marks_nothing_and_names_nothing(dms, monkeypatch):
    h = dms
    p = two(h)
    key = h.key_of(p["two"])
    off_the_list(h, monkeypatch, ("Document",), "sam")
    off_the_list(h, monkeypatch, ("Document",), "sam", act="edit")
    assert not h.may_know_of(M(h, "sam"), p["two"])
    code, body = press(h, p["package"], [f"{p['two']}|1"])
    assert code == 409 and "One you may not open." in body and key not in body and "Detail" not in body and unread(h, p["two"]), body


def test_of_others_they_may_not_open_only_that_there_are_some(dms, monkeypatch):
    h = dms
    p = two(h)
    key, may = h.key_of(p["two"]), h.may_know_of
    monkeypatch.setattr(h, "may_know_of", lambda member, r, reach=None: r != p["two"] and may(member, r, reach))
    said = part(h, p["package"])
    assert "There are others you may not open." in said and key not in said and p["two"] not in said, said
    assert len(listed(said)) == 1


def test_past_thirty_the_keys_stay_in_sight_and_the_rest_is_folded(dms, monkeypatch):
    h = dms
    p = two(h)
    assert "<details>" not in part(h, p["package"])
    monkeypatch.setattr(unread_pages, "FOLDED_PAST", 1)
    said = part(h, p["package"])
    shown = said.split("<details>")[0]
    assert h.key_of(p["one"]) in shown and h.key_of(p["two"]) in shown and "Writer wrote this" not in shown and len(listed(said)) == 2, said


def test_the_fields_written_are_said(dms):
    h = dms
    p = a_package(h)
    agent_writes.mark(h, p["one"], **{**AGENT_WROTE, "fields": ["title"]})
    said = part(h, p["package"])
    assert "Written: Title." in said and "in this controlled document" in said, said
