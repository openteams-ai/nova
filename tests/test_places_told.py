"""A place that a picture or a view names, for whoever may not open it (``nova/places_told.py``): what it asks for is kept in its writer's words, and
the place in them is told as one that is not open. What matters: no way out of Nova says the place's name, key or address, a search by them finds
nothing, and whoever saves the picture or the view saves the place as it was. The world is that of tests/test_picture_tab.py: Amara writes,
Liam may change a picture of hers and Rana a view, Jo reads. One place is a private space of Amara's, the other a folder with a limit that only Amara is on."""
import html
import json
import re
import urllib.parse

import pytest

from conftest import M, private
from nova import acting, data_request, drawing_agent, mcp, pictures, places_told, query, remarks
from nova import views as viewmod
from nova.hub import Invalid
from nova.limits import SEE
from test_limits import may_limit
from test_picture_tab import Tabs
from test_view_records import get, page, post
from yard_world import at

NAMES = ("Quiet plans", "Zephyr drafts")
PLACE = re.compile(rf"{places_told.NOT_OPEN} \([a-p]{{8}}\)")


class Told(Tabs):
    def __init__(self, hub):
        super().__init__(hub)
        self.quiet = private(hub, self.make("Space", **hub.space_defaults("Space"), name=NAMES[0]), ["amara"])
        self.zephyr = self.make("DocumentFolder", title=NAMES[1], owned_by=at(self.website))
        for n, there in enumerate((self.quiet, self.zephyr)):
            self.make("Document", title=f"Kept there {n}", owned_by=at(there))
        may_limit(hub, "DocumentFolder", "document-controller")
        with acting.at_a_page(M(hub, "amara")):
            hub.set_limit(M(hub, "amara"), self.zephyr, SEE, people=["amara"])
        self.shut = (self.quiet, self.zephyr)
        assert not [r for r in self.shut for who in ("rana", "liam", "jo") if hub.may(M(hub, who), "view", r)]

    def words(self, ref: str) -> list[str]:
        """What names a place: what it is called, its key and its address."""
        rec = self.hub.records.read(*ref.split("/"))
        return [rec.get("name") or rec["title"], self.hub.key_of(ref), rec["id"]]

    def make(self, kind: str, **more) -> str:
        try:
            return super().make(kind, **more)
        except Invalid as exc:
            pytest.fail(str(exc.problems))

    def named_in(self, text: str) -> list[str]:
        text = html.unescape(html.unescape(text))
        return [w for ref in self.shut for w in self.words(ref) if re.search(rf"{re.escape(w)}(?!\d)", text)]

    def plan(self, *data: dict, **more) -> str:
        return self.make("Plan", title="What is written", owned_by=at(self.website), data=[{"name": f"d{n}", "columns": "record", **d} for n, d in enumerate(data)], **more)

    def asks_everywhere(self) -> str:
        """A picture that names both, in each way a picture can, and asks for something else too."""
        return self.plan({"place": self.hub.key_of(self.quiet), "query": "type = Document"}, {"place": self.zephyr, "query": "type = Document"},
                         {"query": "type = Document"}, {"query": f'type = Document AND (under "{NAMES[0]}" OR in folder {self.hub.key_of(self.zephyr)}) AND title ~ "Kept"'.replace("title ~", "text ~")})

    def view(self, *widgets: dict, space: bool = True) -> str:
        try:
            return self.hub.save_view(M(self.hub, "amara"), remarks.dumps({"id": "ours-here" if space else "ours", "title": "Ours", "widget": list(widgets)}), space=self.website if space else None)["ref"]
        except Invalid as exc:
            pytest.fail(str(exc.problems))

    def rec(self, who: str, ref: str) -> dict:
        return self.hub.read_record(M(self.hub, who), ref)

    def stored(self, ref: str) -> dict:
        return self.hub.records.read(*ref.split("/"))


@pytest.fixture
def told(hub):
    return Told(hub)


PICKS = re.compile(r"<label data-filter-pick=.*?</label>", re.S)


def widgets(told) -> list[dict]:
    """A view's widgets that name both places in each text of theirs that can."""
    quiet, zephyr = told.hub.key_of(told.quiet), told.hub.key_of(told.zephyr)
    return [{"kind": "table", "title": "Listed", "type": "Document", "columns": ["title"], "sort": "title", "where": f"record.owned_by under '{quiet}' or record.owned_by under ['{NAMES[1]}', '{told.zephyr}']"},
            {"kind": "table", "title": "Asked", "type": "Record", "columns": ["title"], "query": f'type = Document AND under "{NAMES[0]}" ORDER BY title'},
            {"kind": "board", "title": "Moved", "type": "Document", "group_by": "status", "columns": ["title"], "quick": [{"label": "Drafts", "where": f"record.owned_by under '{zephyr}'"}]}]


def ways(told, ref: str) -> dict[str, str]:
    """All that Jo is given of a record, by where."""
    hub, jo, kind = told.hub, M(told.hub, "jo"), ref.partition("/")[0]
    version = told.stored(ref)["meta"]["versionId"]
    out = {url: get(told.app, url, "jo") for url in (f"/records/{ref}", f"/records/{ref}?all=1", f"/records/{ref}?tab=history", f"/records/{ref}/changes", f"/records/{ref}/export", f"/records/{ref}/journey",
                                                    f"/records/{ref}/revisions/1", f"/records/{ref}/revisions/{version}", f"/records/{ref}/activity", f"/records/{ref}/history.csv", f"/records/{kind}",
                                                    f"/records/{kind}/export", f"/api/records/{ref}", f"/api/records/{ref}/history")}
    assert not [url for url, (code, _) in out.items() if code not in (200, 303, 404)], {u: c for u, (c, _) in out.items()}
    assert sum(code == 200 for code, _ in out.values()) >= 12
    return {**{url: said for url, (_, said) in out.items()}, "mcp": json.dumps(mcp.call_tool(hub, "core", jo, "read_record", {"ref": ref}))}


def test_whoever_may_not_open_a_picture_s_place_is_not_told_its_name(told):
    ref = told.asks_everywhere()
    told.hub.update_record(M(told.hub, "amara"), ref, {"title": "What is written there"})
    assert told.rec("amara", ref)["data"] == told.stored(ref)["data"]   # her own words, for her
    data = told.rec("jo", ref)["data"]
    assert [bool(PLACE.fullmatch(r["place"])) for r in data[:2]] == [True, True] and data[0]["place"] != data[1]["place"]
    assert PLACE.sub("X", data[3]["query"]) == 'type = Document AND (under "X" OR in folder "X") AND text ~ "Kept"'
    assert {url: got for url, said in ways(told, ref).items() if (got := told.named_in(said))} == {}
    assert places_told.NOT_OPEN in html.unescape(get(told.app, f"/records/{ref}?all=1", "jo")[1])
    assert len(told.named_in(get(told.app, f"/records/{ref}?all=1", "amara")[1])) > 1
    look = pictures.look(told.hub, M(told.hub, "jo"), told.hub.record_type("Plan"), told.rec("jo", ref))
    assert [data_request.NO_PLACE in (a.problem or "") for a in look.answers] == [True, True, False, True] and not told.named_in(look.why)


def test_whoever_may_not_open_a_view_s_place_is_not_told_its_name(told):
    """In its record, its text of any version, and in what it lists and why it lists nothing; of a space and of the whole organization."""
    hub, jo = told.hub, M(told.hub, "jo")
    for space in (True, False):
        ref = told.view(*widgets(told), space=space)
        vid = ref.partition("/")[2]
        assert told.named_in(hub.view_told(M(hub, "amara"), vid, hub.view(vid).source)) and told.rec("amara", ref)["widgets"] == told.stored(ref)["widgets"]
        one, two, three = told.rec("jo", ref)["widgets"]
        assert PLACE.sub("X", one["where"]) == 'record.owned_by under "X" or record.owned_by under ["X", "X"]' and PLACE.sub("X", three["quick"][0]["where"]) == 'record.owned_by under "X"'
        assert PLACE.sub("X", two["query"]) == 'type = Document AND under "X" ORDER BY title'
        seen = {**ways(told, ref), "text": hub.view_told(jo, vid, hub.view(vid).source), "page": get(told.app, f"/views/{vid}" if not space else f"/records/{told.website}?tab=view-{vid}", "jo")[1],
                "definition": get(told.app, f"/define/views/{vid}", "jo")[1], "editor": get(told.app, f"/define/views/{vid}/edit", "rana")[1], "why": str([w["note"] for w in viewmod.compute(hub, jo, hub.view(vid))])}
        assert {url: got for url, said in seen.items() if (got := told.named_in(said))} == {} and (not space or places_told.NOT_OPEN in seen["editor"])
        assert [[r["title"] for r in w["rows"]] for w in viewmod.compute(hub, M(hub, "amara"), hub.view(vid))[:2]] == (
            [["Kept there 1"], []] if space else [["Kept there 0", "Kept there 1"], ["Kept there 0"]])   # (a space's view lists what is kept in the space)
        hub.delete_record(M(hub, "amara"), ref, "Made again")


def test_what_they_save_has_the_place_as_it_was(told):
    """From the form as they were given it. They can't ask about the place themselves, here or in another picture, and are not told more of it."""
    hub, ref, liam = told.hub, told.asks_everywhere(), M(told.hub, "liam")
    was, form = told.stored(ref)["data"], page(told.app, f"/records/{ref}?edit=1", "liam")
    assert not told.named_in(form) and places_told.NOT_OPEN in html.unescape(form)
    data = told.rec("liam", ref)["data"]
    hub.update_record(liam, ref, {"title": "Another title", "data": data})
    assert told.stored(ref)["data"] == was and told.stored(ref)["title"] == "Another title"
    for at_, sent in ((ref, [{**data[3], "query": f"{data[3]['query']} AND state = Draft"}]), (told.plan({"query": "type = Document"}), data[:1])):
        kept = told.stored(at_)["data"]
        with pytest.raises(Invalid) as e:
            hub.update_record(liam, at_, {"data": sent})
        assert data_request.NO_PLACE in str(e.value.problems) and not told.named_in(str(e.value.problems)) and told.stored(at_)["data"] == kept
    hub.update_record(liam, ref, {"data": data[2:3]})   # what names it is theirs to take out
    assert told.stored(ref)["data"] == was[2:3]


def test_a_view_they_save_has_the_place_as_it_was(told):
    hub, ref, rana = told.hub, told.view(*widgets(told)), M(told.hub, "rana")
    vid, was = ref.partition("/")[2], told.stored(ref)["widgets"]
    doc = remarks.raw(hub.view_told(rana, vid, hub.view(vid).source))
    doc["widget"][0]["title"] = "Mine"
    doc["widget"][0]["where"] += " or record.title == 'Write the pages'"
    hub.save_view(rana, remarks.dumps(doc), space=told.website)
    now = told.stored(ref)["widgets"]
    assert now[1:] == was[1:] and now[0] == {**was[0], "title": "Mine", "where": f"{was[0]['where']} or record.title == 'Write the pages'"}
    with pytest.raises(Invalid) as e:
        hub.save_view(rana, remarks.dumps({**doc, "id": "another"}), space=told.website)
    assert "names no such place" in str(e.value.problems) and not told.named_in(str(e.value.problems))
    mark, now = f'"{PLACE.search(doc["widget"][0]["where"]).group()}"', told.stored(ref)["widgets"]
    for wrong in (f"record.title == {mark}", f"§ {mark}", f"record.owned_by § under {mark}"):   # nor where no place is named, or beside what can't be read
        with pytest.raises(Invalid) as e:
            hub.update_record(rana, ref, {"widgets": [{**told.rec("rana", ref)["widgets"][0], "where": wrong}]})
        assert not re.search("Quiet|SPA", str(e.value.problems)) and told.stored(ref)["widgets"] == now


def test_a_search_by_a_place_they_may_not_open_finds_no_picture_and_no_view_for_them(told):
    """What finds it for Amara finds nothing for Jo, by every way of asking; by the words that Jo reads it is found."""
    hub, refs = told.hub, {"Plan": told.asks_everywhere(), "View": told.view(*widgets(told))}

    def found(who: str, words: str) -> dict[str, bool]:
        q, me, out = urllib.parse.quote(words, safe=""), M(hub, who), {}
        for kind, ref in refs.items():
            pages = {url: get(told.app, url, who)[1] for url in (f"/search?q={q}", f"/records/{kind}?q={q}", f"/search/advanced?q=type+%3D+{kind}+and+text+~+%22{q}%22")}
            pages = {url: PICKS.sub("", said) for url, said in pages.items()}   # (what a filter offers is all they may open, whatever is asked)
            out |= {f"{kind} {url}": f"/{ref.partition('/')[2]}" in said or f'/records/{ref}"' in said for url, said in pages.items()}
            out[f"{kind} query"] = ref in [f"{r['resourceType']}/{r['id']}" for r in query.run(hub, me, f'type = {kind} AND text ~ "{words}"').rows]
            out[f"{kind} count"] = hub.count_records(me, kind, text=words) > 0
        return out
    for words in (NAMES[0], *(hub.key_of(r) for r in told.shut), told.zephyr.partition("/")[2]):
        assert any(found("amara", words).values()), words
        assert [k for k, x in found("jo", words).items() if x] == [], words
    assert found("jo", "Document")["Plan query"] and found("jo", "Ours")["View query"]


def test_a_place_they_may_open_stays_in_its_writer_s_words(told):
    """By its name, a part of it, its key and its address, and what is no place at all; one that was called so is told as one that isn't open."""
    hub = told.hub
    fair = told.make("Space", **hub.space_defaults("Space"), name="Lantern walk")
    ref = told.plan({"place": hub.key_of(fair), "query": 'type = Document AND under "Lantern walk"'}, {"place": fair, "query": 'type = Document AND under Lantern'},
                    {"place": "everywhere", "query": 'type = Document AND text ~ "under Quiet plans"'})
    assert told.rec("jo", ref)["data"] == told.stored(ref)["data"]
    hub.update_record(M(hub, "amara"), fair, {"name": "Autumn fete"})
    now = told.rec("jo", ref)["data"]
    assert [PLACE.sub("X", r["query"]) for r in now[:2]] == ['type = Document AND under "X"'] * 2 and [r["place"] for r in now[:2]] == [hub.key_of(fair), fair]
    hub.update_record(M(hub, "liam"), ref, {"title": "As it was", "data": told.rec("liam", ref)["data"]})
    assert told.stored(ref)["data"][0]["query"].endswith('under "Lantern walk"') and told.stored(ref)["data"][1]["query"].endswith("under Lantern")


def test_no_model_is_told_the_place_of_a_picture_it_is_asked_to_change(told):
    ref, jo = told.asks_everywhere(), M(told.hub, "jo")
    before, _ = drawing_agent.as_it_is(told.hub, jo, told.rec("jo", ref), {})
    assert places_told.NOT_OPEN in str(before) and not told.named_in(str(before))
    got = mcp.call_tool(told.hub, "core", jo, "what_can_be_drawn", {"place": ref})
    assert not told.named_in(json.dumps(got))
