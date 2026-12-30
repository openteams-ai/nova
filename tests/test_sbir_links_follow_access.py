"""The audit of ``test_links_follow_access.py`` (#763) for the types the SBIR module adds: each address and tool, for a record of each."""
from pathlib import Path

import pytest

from conftest import M, snapshot_onto
from nova import acting, mcp
from nova.web.server import App
from test_limits_everywhere import arguments, said, side_column_kept
from test_links_follow_access import PARTS, addresses, asked, build, marks, named

OWN = sorted(f.stem for f in (Path(__file__).resolve().parent.parent / "modules" / "sbir" / "types").glob("*.json"))


@pytest.fixture
def yard(hub, frozen_clock):
    """``(hub, a record of each type by the type, the module's types that are among them, the two that Jo may not open)``."""
    got = snapshot_onto(hub, "sbir-links-follow-access", lambda h: build(h, "sbir"), modules=["dms", "sbir"])
    own = [t for t in OWN if t in got["at"]]
    assert own
    return hub, got["at"], own, got["both"]


@pytest.mark.parametrize("part", range(PARTS))
def test_no_answer_names_a_record_that_its_reader_may_not_open(yard, part):
    hub, at, own, both = yard
    app, those = App(hub, dev=True), marks(hub, both)
    side_column_kept(app)
    rest = set(addresses(hub, app, {t: r for t, r in at.items() if t not in own}))
    urls = [u for u in addresses(hub, app, at) if u not in rest]
    assert urls
    got = {url: asked(app, "jo", url) for url in urls[part::PARTS]}
    assert [url for url, (code, _) in got.items() if code >= 500] == []
    assert {url: which for url, (_, text) in got.items() if (which := named(text, those))} == {}


def test_who_may_open_them_finds_them_in_each_answer(yard):
    hub, at, own, both = yard
    app, ids = App(hub, dev=True), [r.partition("/")[2] for r in both]
    for t in own:
        code, text = asked(app, "liam", f"/api/records/{at[t]}")
        assert code == 200 and named(text, ids), t


@pytest.mark.parametrize("chat", ["", "a-chat"], ids=["the person", "their chat"])
def test_no_tool_that_reads_names_it(yard, chat):
    hub, at, own, both = yard
    those, out = marks(hub, both), {}
    with acting.acting_for(hub, M(hub, "jo"), chat) if chat else acting.at_a_page(M(hub, "jo")) as me:
        me = me or M(hub, "jo")
        for sid in (s["id"] for s in mcp.servers(hub)):
            try:
                listed = mcp.tools(hub, sid, me)
            except mcp.RpcError:   # not theirs to connect to
                continue
            for t in (t for t in listed if t["annotations"].get("readOnlyHint")):
                for args in arguments(hub, t, [at[x] for x in own], ("Yard",)):
                    out[f"{sid} {t['name']} {args}"] = said(lambda: mcp.call_tool(hub, sid, me, t["name"], args, ts=listed))
    assert out
    assert {what: which for what, (_, text) in out.items() if (which := named(text, those))} == {}
