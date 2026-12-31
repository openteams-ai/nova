"""What a place holds, for somebody who may open the place and not a type of record kept in it: a space, a folder and a package say
nothing of such a record, on the page, on each part of it that is fetched alone, over the API and over MCP. Told by asking everything
twice, before the record is there and after: whatever is said is the same, but that there is something they can't open, which the page
says without how much of it. Nor does what happened to it since, nor a message to it."""
import html as htmllib
import json
import re

import pytest

from conftest import M, private, scheme_write, tree_org, snapshot_onto
from dmstree import doc, folder, in_force, link, package, ref, space
from nova import acting, mcp
from nova.hub import Denied
from nova.web.server import App
from panel_lines import lines, said
from test_web import call, server, token  # noqa: F401 - server is a fixture

QUOTE = {"id": "Quote", "key": "QTE", "label": "Quote", "plural": "Quotes", "scheme": "workshop-billing", "title": "{title}",
         "owner": ["Space", "DocumentFolder", "DocumentPackage"], "field": [{"name": "title", "required": True}, {"name": "owned_by", "label": "Kept in"},
                                                                       {"name": "status", "type": "choice", "choices": ["open", "sent"]}],
         "lifecycle": {"field": "status", "initial": "open", "final": ["sent"], "terminal": ["sent"], "transition": [{"from": ["open"], "to": "sent"}]}}
WORDS = "Zephyr overhaul"
TABS = ("", "?tab=links", "?tab=history", "?tab=work", "?tab=signatures", "?tab=revisions", "/activity", "/journey", "/changes", "/files-stamp", "/move",
        "/workflow", "/export")
SOME = ("Some records are kept from you and are not shown.", "Nothing in it that you can open.", "Nothing in it yet. Add a document or a folder to start it.")


@pytest.fixture
def places(hub, frozen_clock):
    """``(hub, {kind of place: its ref})``: each with a document that everybody reads in it. Jo reads documents and no quote; Rana reads both."""
    at = snapshot_onto(hub, "kept-places", _places, modules=["dms"])
    assert hub.may_read(M(hub, "jo"), "Document") and not hub.may_read(M(hub, "jo"), "Quote") and hub.may_read(M(hub, "rana"), "Quote")
    return hub, at


def _places(hub):
    tree_org(hub)
    in_force(hub, QUOTE)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing", "agent-sponsor"])
    hub.approve_roles(M(hub, "amara"), "sam")   # whoever reaches further than they did waits for a second policy owner
    top = space(hub, "The yard")
    inside = folder(hub, "sam", "Plans of the yard", top)
    held = package(hub, "The pack", top)
    for at in (top, inside, held):
        doc(hub, "sam", f"A plan in {at.get('name') or at['title']}", at)
    return {"space": ref(top), "folder": ref(inside), "package": ref(held)}


def quote(hub, at: str) -> tuple[str, str]:
    """A quote kept in ``at``: its ref and its key."""
    r = ref(hub.create_record(M(hub, "sam"), "Quote", {"title": f"{WORDS} {at.split('/')[0].lower()}", "owned_by": link(at)}))
    return r, hub.key_of(r)


def words(got: str) -> str:
    main = re.sub(r"<(script|style)\b.*?</\1>", " ", got, flags=re.S)
    text = " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", main)).split())
    for x in SOME:
        text = text.replace(x, "")
    return " ".join(text.split())


def everything(hub, base, who: str, at: str) -> dict[str, tuple[int, str]]:
    """All there is to ask about the place ``at``, and what is answered: ``{what was asked: (status, answer)}``."""
    tk, name = token(hub, who), hub.short_title(hub.records.read(*at.split("/", 1)))
    out = {f"page {x}": call(base, "GET", f"/records/{at}{x}", tk) for x in TABS}
    for x in (f"/records/Quote?linked={at}", f"/search?q={WORDS.split()[0]}", "/records", f"/api/records/{at}", f"/api/records/{at}/links",
              f"/api/records/{at}/%24everything", "/api/records/Quote/%24export", f"/api/places?q={WORDS.split()[0]}", f"/api/places?ref={at}",
              f"/api/links/suggest?type=Document&q={WORDS.split()[0]}", f"/api/choices?q={WORDS.split()[0]}", f"/panel/in?node={at}", f"/panel/in?node={at}%23Quote"):
        out[x] = call(base, "GET", x, tk)
    status, got = call(base, "GET", "/api/events?limit=500", tk)   # (their own calls say what they asked for: the key looked for)
    out["/api/events"] = (status, json.dumps([x for x in json.loads(got)["events"] if x["actor"] != who]))
    asks = [("query_records", {"query": q}) for q in (f'in folder "{name}"', f'under "{name}"', f'text ~ "{WORDS.split()[0]}"')]
    asks += [("find_by_key", {"key": f"QTE-{n}"}) for n in (1, 2, 3)]
    for chat in ("", "a-chat"):
        with acting.acting_for(hub, M(hub, who), chat) if chat else _as_they_are(hub, who) as me:
            for tool, args in asks:
                got = mcp.call_tool(hub, "core", me, tool, args)
                out[f"{chat or 'mcp'} {tool} {json.dumps(args)}"] = (200, json.dumps(got, sort_keys=True))
            out[f"{chat or 'mcp'} left panel"] = (200, said(hub, me, at))
    return out


class _as_they_are:
    def __init__(self, hub, who):
        self.me = M(hub, who)

    def __enter__(self):
        return self.me

    def __exit__(self, *exc):
        return False


def test_a_private_space_keeps_the_records_of_a_type_that_was_retired(places):  # noqa: F811
    """They are read by the type's last version, and stay for who is in the space."""
    hub, at = places
    kept, key = quote(hub, at["folder"])
    private(hub, at["space"], ["rana"])
    asks = lambda who: (len(hub.search_records(M(hub, who), "Quote", limit=None)), hub.count_records(M(hub, who), "Quote"),   # noqa: E731
                        key in json.dumps(mcp.call_tool(hub, "core", M(hub, who), "query_records", {"query": "type = Quote"})), hub.reach(M(hub, who)).keeps_from(kept))
    before = {who: asks(who) for who in ("sam", "rana")}
    assert before == {"sam": (0, 0, False, True), "rana": (1, 1, True, False)}
    hub.retire(M(hub, "rana"), "type", "Quote", "not used any more")
    hub.approve_retirement(M(hub, "amara"), "type", "Quote")
    assert {who: asks(who)[:2] + asks(who)[3:] for who in before} == {"sam": (0, 0, True), "rana": (1, 1, False)}
    assert hub.read_record(M(hub, "rana"), kept)["title"].startswith(WORDS)
    with pytest.raises(Denied):
        hub.read_record(M(hub, "sam"), kept)


@pytest.mark.parametrize("kind", ["space", "folder", "package"])
def test_a_record_of_a_type_the_reader_may_not_read_is_not_told_by_the_place_it_is_kept_in(places, server, kind):  # noqa: F811
    hub, at = places[0], places[1][kind]
    before = everything(hub, server, "jo", at)
    kept, key = quote(hub, at)
    after = everything(hub, server, "jo", at)
    told = {asked: [x for x in (WORDS, key, kept, kept.split("/")[1]) if x in got] for asked, (_, got) in after.items()}
    # (what they asked for themselves comes back in the answer: the words of a search, the key looked for)
    told = {asked: [x for x in found if x not in asked and x.split()[0] not in asked] for asked, found in told.items()}
    assert {asked: x for asked, x in told.items() if x} == {}
    plain = lambda asked, got: (got[0], words(got[1])) if asked.startswith(("page", "/records", "/search")) else got  # noqa: E731
    differ = {asked: (plain(asked, before[asked]), plain(asked, after[asked])) for asked in before
              if plain(asked, before[asked]) != plain(asked, after[asked]) and "/events" not in asked}   # (what was asked meanwhile is an event)
    assert differ == {}
    # somebody who reads both is told of it there, by its title and its key
    page = call(server, "GET", f"/records/{at}", token(hub, "rana"))[1]
    assert f"{WORDS} {at.split('/')[0].lower()}" in page and key in page and kept in page
    rana, jo = (lines(hub, M(hub, who)) for who in ("rana", "jo"))
    assert kept in rana and at in jo and kept not in jo


def test_what_happens_to_a_record_is_told_to_who_may_open_it(places, server):  # noqa: F811
    """Its events and theirs before them, the words of a move among them: somebody who may not read its type is told of none. Nor why
    somebody else's call was refused, which its words may name."""
    hub, at = places[0], places[1]["space"]
    kept, key = quote(hub, at)
    hub.move_record(M(hub, "sam"), kept, "sent", comment="Gone to the harbour office")
    papers = ref(doc(hub, "sam", "A plan with a quote", hub.records.read(*at.split("/", 1))))
    hub.track.append(M(hub, "sam"), "record.child", papers, data={"child": kept, "type": "Quote"})
    hub.track.append(M(hub, "sam"), "mcp.refused", "mcp:core", data={"how": "tool", "server": "core", "tool": "x", "reason": f"{WORDS} waits for the harbour"})
    moved = hub.db.events.find_one({"subject": kept, "action": "record.transitioned"})["seq"]
    told = {}
    for who in ("jo", "sam", "rana"):
        status, got = call(server, "GET", "/api/events?limit=500", token(hub, who))
        told[who] = [x for x in ("Gone to the harbour office", "waits for the harbour", key, kept, papers) if x in got]
        assert status == 200 and call(server, "GET", f"/api/events/{moved}/chain", token(hub, who))[0] == (404 if who == "jo" else 200)
    assert told["jo"] == [papers] and all({"Gone to the harbour office", "waits for the harbour", kept, papers} <= set(told[who]) for who in ("sam", "rana"))


def test_a_message_to_a_record_does_not_name_it_to_who_may_not_open_it(places, server):  # noqa: F811
    """The outbox lists a message whose words are not the reader's to read without its words, its subject line among them, and without
    what it is to: on the page to a person, and to the connector of its channel, which may not take it either."""
    hub, at = places[0], places[1]["space"]
    kept, _ = quote(hub, at)
    n = hub.db.next_seq("outbox")
    hub.db.outbox.insert({"_id": n, "id": n, "at": "2026-01-05T09:00:00Z", "channel": "fax", "recipient": kept, "subject": f"About {WORDS}", "body": "It is 40 dollars",
                          "run_id": None, "sent_by": "sam", "status": "failed", "classes": [hub.message_class, "workshop-billing"], "claimed_by": None,
                          "claimed_at": None, "done_at": None, "done_by": None, "note": f"No answer about {WORDS}", "escalated": 0, "purpose": None, "address": None, "files": []})
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "workshop-billing", "workshop-front-desk", "agent-sponsor"])
    hub.approve_roles(M(hub, "amara"), "sam")
    pages = {who: call(server, "GET", "/outbox", token(hub, who)) for who in ("jo", "sam")}
    assert [p[0] for p in pages.values()] == [200, 200]
    said = {who: [x for x in (f"About {WORDS}", "It is 40 dollars", f"No answer about {WORDS}", kept, "Quote you may not open") if x in p[1]] for who, p in pages.items()}
    assert said == {"jo": ["Quote you may not open"], "sam": [f"About {WORDS}", "It is 40 dollars", f"No answer about {WORDS}", kept]}
    assert WORDS not in App(hub, dev=False)._message_card(M(hub, "jo"), n) and WORDS in App(hub, dev=False)._message_card(M(hub, "sam"), n)
    hub.db.outbox.set(n, {"status": "queued"})
    rana = M(hub, "rana")
    for mid, reads in (("faxer", (hub.message_class,)), ("other-faxer", (hub.message_class, "workshop-billing"))):
        hub.add_member(rana, {"id": mid, "kind": "service", "name": mid, "sponsor": "amara", "roles": []})
        scheme_write(hub, [(f"scheme:{c}", "viewer", f"member:{mid}") for c in reads])
        hub.grant_channel(rana, mid, "fax")
    seen = {mid: next(m for m in hub.outbox_pending(M(hub, mid)) if m["id"] == n) for mid in ("faxer", "other-faxer")}
    assert [(m["recipient"], m["subject"], m["body"]) for m in seen.values()] == [(None, None, None), (kept, f"About {WORDS}", "It is 40 dollars")]
