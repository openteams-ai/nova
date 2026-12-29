"""A view somebody may not open answers them as an id that is nobody's does, at every address and whatever is asked of it: its id is made of its
title, so another answer would tell them that there is one. A record whose id is random still says whom to ask. The spaces are those of
tests/test_view_records.py: Liam is in "Manual" and not in the private "Hidden plans" (all invented)."""
import html
import json
import re
from collections import defaultdict

import pytest

from conftest import M
from nova import limits, mcp, schema
from nova.hub import Denied, HubError
from nova.mentions import Mentions
from nova.web.server import App
from test_view_records import get, page, spaces, workshop  # noqa: F401 - fixtures

NOBODYS = "docs-7"
GROUP = re.compile(r"\(\?P<(\w+)>((?:[^()\[\]]|\[[^\]]*\]|\((?:[^()\[\]]|\[[^\]]*\])*\))*)\)")
ASKED = {"to": "review", "body": "And this?", "title": "Another", "name": "Another", "version": "1", "reason": "Because", "how": "asked", "assignee": "liam"}


@pytest.fixture(params=["of a private space", "limited to somebody else"])
def closed(spaces, request):  # noqa: F811
    """``(hub, the id of a view that Liam may not open)``."""
    h, _, _ = spaces
    if request.param == "of a private space":
        return h, "docs-1"
    h.write_limit(M(h, "rana"), "View/docs-0", limits.SEE, ["rana"], [])
    return h, "docs-0"


def said(app, method: str, path: str, rid: str, sent: dict) -> tuple:
    api = path.startswith("/api/")
    body = (json.dumps(sent) if api else "&".join(f"{k}={v}" for k, v in sent.items())).encode() if method != "GET" else b""
    code, _, got = app.handle(method, path, {"cookie": "nova_as=liam", "sec-fetch-site": "same-origin",
                                             "content-type": "application/json" if api else "application/x-www-form-urlencoded"}, body)
    return code, got.decode("utf-8", "replace").replace(rid, "ID")


@pytest.mark.parametrize("rtype", ["View", schema.VIEW_BASE, schema.ROOT])   # by its own type, and by those above it
def test_every_address_of_one_answers_as_an_id_that_is_nobodys(closed, monkeypatch, rtype):
    h, shut = closed
    app, odd, n = App(h, dev=True), {}, 0
    monkeypatch.setattr(App, "layout", lambda self, req, title, body, **_: f"{title}: {body}")
    for method, rx, _, _ in app.routes:
        if not {"rtype", "rid"} <= set(rx.groupindex):
            continue
        verbs = re.search(r"P<verb>([a-z|-]+)\)", rx.pattern)
        for verb in verbs[1].split("|") if verbs else [""]:
            two = []
            for rid in (shut, NOBODYS):
                part = defaultdict(lambda: "r-0", rtype=rtype, rid=rid, field="name", blob="0" * 64, cid="c-0", verb=verb, stype=rtype, version="1")
                path = GROUP.sub(lambda m: part[m[1]], rx.pattern).replace(r"(?:\$|%24)", "$").replace("/?$", "").replace("\\", "")  # noqa: B023
                two.append(said(app, method, path, rid, ASKED))
            n += 1
            if two[0] != two[1] or two[0][0] != 404 or "ID" not in two[0][1]:
                odd[f"{method} {path}"] = two
    assert n > 60 and not odd, odd


def test_whatever_is_asked_of_one_is_refused_as_of_an_id_that_is_nobodys(closed):
    h, shut = closed
    liam, live = M(h, "liam"), App(h, dev=True).live
    asks = {
        "read": lambda r: h.read_record(liam, r), "history": lambda r: h.record_history(liam, r), "change": lambda r: h.update_record(liam, r, {"name": "Mine"}),
        "delete": lambda r: h.delete_record(liam, r, "no use"), "follow": lambda r: h.following.follow(liam, r), "comments": lambda r: live.comments(liam, r),
        "comment": lambda r: live.comment(liam, r, "Hello"), "put back": lambda r: live.restore(liam, r, 1), "mention": lambda r: Mentions(h).candidates(liam, r, "r"),
        "link": lambda r: h.link(liam, r, "related", r), "journey": lambda r: h.record_journey(liam, r), "limit": lambda r: h.set_limit(liam, r, limits.SEE, people=["liam"])}
    told = {}
    for name, ask in asks.items():
        two = []
        for rid in (shut, NOBODYS):
            with pytest.raises(HubError) as no:
                ask(f"View/{rid}")
            two.append((type(no.value).__name__, str(no.value).replace(rid, "ID"), [p.replace(rid, "ID") for p in no.value.problems or []] if hasattr(no.value, "problems") else []))
        if two[0] != two[1] or two[0][0] != "NotFound":
            told[name] = two
    assert not told, told
    called = [mcp.call_tool(h, "organization", liam, "read_view", {"id": rid}) for rid in (shut, NOBODYS)]
    assert called[0]["isError"] and json.dumps(called[0]).replace(shut, "ID") == json.dumps(called[1]).replace(NOBODYS, "ID")


def test_a_record_with_a_random_id_still_says_whom_to_ask(spaces):  # noqa: F811
    h, _, hidden = spaces
    liam, inside = M(h, "liam"), next(iter(h.owned_below(hidden)))
    for ref in (hidden, inside):
        with pytest.raises(Denied, match="limited to other people. Ask someone who can open it"):
            h.read_record(liam, ref)
        code, body = get(App(h, dev=True), f"/records/{ref}", "liam")
        assert code == 403 and "Ask someone who can open it" in body


# ------------------------------------------------------------------------------------------------ a list's filter, as a query
@pytest.mark.parametrize("limited", [False, True])
def test_a_filter_by_a_record_is_a_query_by_its_key_only_for_who_may_open_it(spaces, limited):  # noqa: F811
    h, manual, hidden = spaces
    at = hidden
    if limited:
        at = manual
        h.write_limit(M(h, "rana"), manual, limits.SEE, ["rana"], [])
    app, key = App(h, dev=True), h.key_of(at)
    asked = lambda ref, who: html.unescape(page(app, f"/records/View?f.space={ref}", who))  # noqa: E731
    query = lambda text: re.search(r'href="/search/advanced\?q=([^"]+)">Open as a query', text)[1]  # noqa: E731
    assert query(asked(at, "rana")).endswith(f"space+%3D+{key}")
    nobodys = f"{at[:-3]}zzz"
    mine, none = asked(at, "liam"), asked(nobodys, "liam")
    assert key not in mine and f"no space has the address '{at}'" in mine
    assert query(mine).replace(at.partition("/")[2], "ID") == query(none).replace(nobodys.partition("/")[2], "ID")
