"""The left panel (#754): the spaces as one tree, each opening where it stands to its views and records, in the order its structure prescribes.
What is in it is ``Hub.panel``'s (``nova/panel.py``); here it is drawn, by the one class every tree of records is drawn with (``outline.Tree``), so a row
folds, is dragged, moved and added to as it is in any other. Mixed into the web App.

A page draws what the person has open and the way to the record it is of. What is inside anything else is asked for as it is opened (``GET
/panel/in``), and what they open and fold is kept (``POST /api/panel``), so that the next page is drawn as they left this one. Without the script a closed
line says where to go for what is in it.

What the person pinned stands above the spaces, under a heading of its own: a space there is the same row it is anywhere, and a view a line to its page.
A space and a view have a button that pins them, on their line and in the menu of their page (:meth:`PanelPages.pin_button`), which is where there is no
hover. It is a form (``POST /panel/pin``) that comes back to the page it was on; with the script the panel alone is drawn again."""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from collections import Counter

from .. import defaults, ranks, schema, specifications
from ..definition_records import type_of
from ..groups import GROUP_TYPE
from ..hub import Invalid, NotFound
from ..module_records import MODULE_TYPE
from ..panel import ELSEWHERE, Here, Node, asked
from ..people import MEMBER_TYPE
from ..places import moves_by_place, not_a_place
from ..setup_space import SETUP_REF, SETUP_TYPE
from ..view_records import is_view_type
from .assets import ICONS
from .definitions_pages import KINDS, OWN_PAGES
from .outline import Tree, adder

e = html.escape
OF_KIND = {f"/{'' if at in OWN_PAGES else 'define/'}{at}": type_of(kind) for at, (kind, _, _) in KINDS.items()}   # a definition's own pages -> its type
PIN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8.5 3.5h7M10 3.5v6l-3 3.5v2h10v-2l-3-3.5v-6M12 15v5.5"/></svg>'
KIND_ICONS = {type_of(k): i for k, i in (("workflow", "flow"), ("type", "type"), ("block", "block"), ("action", "code"), ("gate", "gate"), ("skill", "skill"),
                                         ("screen", "screen"))}
KIND_ICONS |= {GROUP_TYPE: "people", MODULE_TYPE: "module"}


def type_icon(hub, tid: str) -> str:
    """The icon that stands for the records of a type, by its name in ``ICONS``."""
    rt, spec = hub.record_type(tid), specifications.KINDS.get(tid)
    return KIND_ICONS.get(tid) or (spec.icon if spec else "view" if is_view_type(rt) else "team" if rt.is_a("Member") else "records")


class PanelTree(Tree):
    """The panel's lines. A record's row is every tree's (``Tree.row``); a view, the line of a type, a page of Nova's and a heading are the panel's own."""

    picks = False   # (several at once are moved in the outline of a space's own page)

    def __init__(self, pages, nodes: list[Node], *, me, current: str = "", at_pin: bool = False, links: dict[str, dict] | None = None):
        self.of: dict[str, Node] = {}
        self.links, self.at_pin = links or {}, at_pin
        hub = pages.hub
        kinds = list(dict.fromkeys(t for s in hub.space_types() if s != SETUP_TYPE for t in hub.outline_kinds(s)))
        super().__init__(pages, [self._as_row(n) for n in nodes if n.rec is not None], current=current, adds=adder(pages, me, kinds), me=me)
        kept = hub.panel_kept(me)
        self.keeps, self.pinned = set(kept["open"]), set(kept["pins"])
        self.alike = Counter(n.view.title.casefold() for n in nodes if n.pin)   # how many of the pinned views have a name
        # what may be opened later is dragged to what is drawn now: a place says what it takes of every type the reader may move, not only of those here
        self.drag = frozenset(t for t in kinds if moves_by_place(hub, hub.record_type(t)) and hub.may_write(me, t))
        self.places = hub.places(me) if self.drag else None

    def _as_row(self, n: Node) -> dict:
        """A line's record as the tree has it, with every record drawn under it, whichever line it is under."""
        self.of[n.id] = n

        def recs(nodes):
            for x in nodes:
                if x.rec is not None:
                    yield self._as_row(x)
                else:
                    yield from recs([y for _, rows in x.parts or () for y in rows])
        return {"ref": n.id, "rec": n.rec, "kids": list(recs([x for _, rows in n.parts or () for x in rows])), "n": 0}

    def attrs(self) -> str:
        """As every tree's, for whatever may be opened later too."""
        words = {t: not_a_place(self.hub.record_type(t), "{place}") for t in sorted(self.drag)}
        return f' data-not-a-place="{e(json.dumps(words))}"' if words else ""

    def dot(self, node: dict, rt) -> str:
        """Only of what readers may not rely on yet (a draft of a type that says what is in use) and of a package: how far work is, its list and board say."""
        lc = getattr(rt, "lifecycle", None) or {}
        return super().dot(node, rt) if lc.get("in_use") or rt is not None and rt.package else ""

    def aside(self, node: dict) -> str:
        n = self.of[node["ref"]]
        return "" if n.holds and n.parts is None else super().aside(node)   # (what is in it is not read yet: it may hold something)

    # ------------------------------------------------------------------ a line
    def line(self, n: Node, above=None, under: str | None = None) -> str:
        if n.rec is None:
            return self.other(n, above, under)
        node = self._as_row(n)
        gov = self.governs(node, above) if self.held else None
        space, setup = n.what == "space", n.id == SETUP_REF
        plus = self.pages.setup_plus_row(self.me) if setup else self.plus(node)
        side = self.pinner(n, self.hub.title(n.rec)) if space else self.tools(node, gov, under)
        kind = "space" if space else self.kind(n.rec)
        tag = "summary" if n.holds else "div"
        row = self.row(node, tag, gov, under)
        if space:   # in the strip of icons a space is its first letters (``_monograms``)
            row = row.replace("</a>", f'\x00{"setup" if setup else "space"}\x00{e(self.hub.title(n.rec))}\x00</a>', 1)
        if setup:
            row = re.sub(r'<svg class="ot-ico".*?</svg>', f'<svg class="ot-ico" viewBox="0 0 24 24" aria-hidden="true">{ICONS["setup"]}</svg>', row, count=1, flags=re.S)
        if not n.holds:
            return f'<li class="ot-node ot-leaf">{row}{side}{plus}</li>'
        return f'<li class="ot-node ot-{kind}"><details data-id="{e(n.id)}"{self.opened(n)}>{row}{self.inside(n, gov or above)}</details>{side}{plus}</li>'

    def opened(self, n: Node) -> str:
        """Whether a line is drawn open: ``data-now`` where that is for this page alone so far, and not what the person left open."""
        return "" if n.parts is None else " open" if n.id in self.keeps else " open data-now"

    def inside(self, n: Node, above=None) -> str:
        """What is under a line, or, while that is not read, where to go for it."""
        if n.parts is None:
            return (f'<ul class="ot-list" data-lazy><li class="ot-empty"><a href="{e(self.href(n))}">Open its page</a></li></ul>')
        parts = [(text, rows) for text, rows in n.parts if rows]
        up = n.id if n.rec is not None else n.id.partition("#")[0]
        rest = f'<li class="ot-more"><a class="ot-name" href="{e(self.more(n))}">More</a></li>' if n.more else ""
        if n.what == "space":   # by its headings, each with its own lines
            out = "".join(f'<li class="ot-sec">{f"<span class=ot-head>{e(text)}</span>" if text else ""}{self.rows(rows, up, above, text)}</li>' for text, rows in parts)
            return f'<ul class="ot-list">{out or EMPTY}{rest}</ul>'
        lines = parts[0][1] if parts else []
        return self.rows(lines, up, above, tail=rest) if lines else f'<ul class="ot-list">{EMPTY}</ul>'

    def rows(self, nodes: list[Node], up: str, above=None, text: str = "", tail: str = "") -> str:
        ordered = " data-ordered" if self.edits and any(n.rec is not None and ranks.under(n.rec, up) for n in nodes) else ""
        label = f' aria-label="{e(text)}"' if text else ""
        return f'<ul class="ot-list"{label}{ordered}>{"".join(self.line(n, above, up) for n in nodes)}{tail}</ul>'

    def other(self, n: Node, above=None, under: str | None = None) -> str:
        """The line of a view, a type, a page of Nova's own, or of what no space holds."""
        words, icon, tip = self.said(n)
        here = n.id == self.current and n.pin == self.at_pin
        home = self.hub.title(n.home) if n.home else ""
        beside = f'<span class="ot-in">{e(home)}</span>' if home and self.alike[words.casefold()] > 1 else ""   # every space has a Board
        mark = f'\x00space\x00{e(words)}\x00' if n.pin else ""   # (in the strip of icons it is its first letters, as a space is)
        a = (f'<a class="ot-name ot-line" href="{e(self.href(n))}" title="{e(tip or words)}"{" aria-current=page" if here else ""} draggable="false">'
             f'<svg class="ot-ico" viewBox="0 0 24 24" aria-hidden="true">{ICONS[icon]}</svg><span class="ot-title">{e(words)}</span>{beside}{mark}</a>')
        tag = "summary" if n.holds else "div"
        row = f'<{tag} class="ot-row{" on" if here else ""}"><span class="ot-chev" aria-hidden="true"></span>{a}</{tag}>'
        if not n.holds:
            side = self.pinner(n, f"{words} ({home})" if beside else words) if n.what == "view" else ""
            return f'<li class="ot-node ot-leaf">{row}{side}</li>'
        return f'<li class="ot-node ot-group"><details data-id="{e(n.id)}"{self.opened(n)}>{row}{self.inside(n, above)}</details></li>'

    def pinner(self, n: Node, name: str) -> str:
        """The button beside a line that pins it to the top, or takes it down: shown on hover and focus, as the "+" is."""
        on = n.id in self.pinned
        said = e(f"Unpin {name}" if on else f"Pin {name} to the top")
        return ('<span class="ot-tools ot-pinner">'
                + self.pages.pin_form(n.id, on, f'<button class="ot-pin{" on" if on else ""}" title="{said}" aria-label="{said}">{PIN}</button>') + '</span>')

    def said(self, n: Node) -> tuple[str, str, str]:
        """A line's words, its icon and what its tooltip says beside the words."""
        if n.what == "page":
            page = self.links[n.page]
            return page["label"], page["icon"], ""
        if n.what == "elsewhere":
            return "Not in a space", "records", "Records that no space holds"
        if n.what == "filter":
            return n.saved["name"], "filter", f"{n.saved['name']}: {self.hub.record_type(n.saved['type']).plural}, as you filtered them"
        if n.what == "view":
            layout = defaults.layout_of(n.view.id)
            return n.view.title, layout[0] if layout and layout[0] in ICONS else "view", f"{n.view.title} · {self.hub.title(n.home)}" if n.home else ""
        return self.hub.record_type(n.type).plural, type_icon(self.hub, n.type), ""

    def href(self, n: Node) -> str:
        """The page of a line: a record's own, a space's tab for its view, the list of a type in its space."""
        up = n.id.partition("#")[0]
        if n.rec is not None:
            return self.pages.record_href(n.id)
        if n.what == "page":
            return self.links[n.page]["href"]
        if n.what == "filter":
            return n.saved["href"]
        if n.what == "elsewhere":
            return "/records"
        if n.view is not None:
            return self.pages.space_tab_href(up, n.view.id) if up != SETUP_REF else f"/views/{n.view.id}"
        if up in (SETUP_REF, ELSEWHERE):
            sc = self.pages.subject_cfg(n.type)
            return f'/{sc["path"]}' if sc else f"/records/{n.type}"
        return f"/records/{n.type}?in={urllib.parse.quote(up, safe='')}"

    def more(self, n: Node) -> str:
        """Where all of what a line holds is listed."""
        return self.href(n)


EMPTY = '<li class="ot-empty">Nothing here yet</li>'


class PanelPages:
    """Mixed into the web App."""

    def panel_routes(self, R):
        R("GET", r"/panel/in", self.page_panel_part)
        R("POST", r"/api/panel", self.api_panel_keep)
        R("POST", r"/panel/pin", self.post_panel_pin)

    # ------------------------------------------------------------------ what a page is on
    def panel_here(self, req, me) -> Here:
        """What the page is of, as the panel's lines are told apart (``nova/panel.py``)."""
        path = self.flat_path(req.get("path") or "/").rstrip("/") or "/"
        q = req.get("query") or {}
        if path == "/define/views/new" and not q.get("space") and self.hub.view_type():   # (one of a space is made among that space's)
            return Here(type=self.hub.view_type())
        for at, tid in OF_KIND.items():
            if path == at or path.startswith(at + "/"):
                return Here(type=tid)
        kinds = self.hub.member_kind_types()   # everyone together is on Setup's line, and a form that adds one on the line of its kind
        adds = {"/team": MEMBER_TYPE, "/team/new": kinds.get(str(q.get("kind") or "person"), MEMBER_TYPE), "/settings/groups/new": GROUP_TYPE}
        if path in adds and self.hub.found_in_setup(f"{adds[path]}/"):
            return Here(type=adds[path])
        if m := re.fullmatch(r"/views/([a-z][a-z0-9-]*)", path):
            return Here(view=m[1])
        if key := next((k for k, p in self.setup_pages(me).items() if path == p["href"] or path.startswith(p["href"] + "/")), ""):
            return Here(page=key)
        path = re.sub(r"^/team/(?!new(?:/|$))", f"/records/{MEMBER_TYPE}/", path)   # one page, two addresses
        if (at := re.match(r"/records/([A-Za-z]\w*/[\w.-]+)", path)) and at[1].partition("/")[2] not in ("new", "export", "import"):
            ref, rec = self.hub.resolve_record(at[1])
            if rec is None or not self.hub._panel_reads(me, [rec]):
                return Here()   # not for them: nor is what it is part of told by the panel
        path = self._whole_path({**req, "path": path}, me)
        if m := next((sd for sd in self.subjects if path == f'/{sd["path"]}' or path.startswith(f'/{sd["path"]}/')), None):
            return Here(type=m["type"])   # (a subject's own page is of its list, which no space holds)
        if (m := re.match(r"/records/([A-Za-z]\w*)(?:/([\w.-]+))?", path)) is None:
            return Here()
        tid, rid = m.groups()
        if rid in (None, "new", "export", "import"):
            place = str(q.get("in") or q.get(schema.OWNER_FIELD) or q.get("parent") or "")
            if rid is not None and schema.REF_TEXT.fullmatch(place):   # a new one, where it is made
                return Here(ref=place)
            return Here(type=tid, space=place if schema.REF_TEXT.fullmatch(place) else "", asked=asked(urllib.parse.urlencode(q)))
        tab = str(q.get("tab") or "")
        return Here(ref=f"{tid}/{rid}", view=tab.removeprefix("view-") if tab.startswith("view-") else "")

    # ------------------------------------------------------------------ drawing
    def panel_html(self, req, me) -> str:
        """The spaces, as the tree of the panel."""
        hub, links = self.hub, self.setup_pages(me)
        got = hub.panel(me, self.panel_here(req, me), frozenset(links))
        tops = [*got.pins, *got.spaces, *([got.elsewhere] if got.elsewhere else [])]
        types = [t for t in hub.space_types() if t != SETUP_TYPE and self._may_read(me, t)]
        if not tops and not types:
            return ""
        tree = PanelTree(self, tops, me=me, current=got.current, at_pin=got.at_pin, links=links)
        make = [(f"New {self._lower(hub.record_type(t).label)}", f"/records/{t}/new") for t in types if self._may_create(me, t)]
        plus = "".join(f'<a class="ot-headplus" href="{e(href)}" data-modal title="{e(words)}" aria-label="{e(words)}">{PLUS}</a>' for words, href in make[:1])
        every = [(t, hub.record_type(t).plural) for t in types]
        lit = " aria-current=page" if every and self.flat_path(req.get("path") or "/") == f"/records/{every[0][0]}" else ""
        head = f'<a href="/records/{e(every[0][0])}"{lit}>{e(every[0][1])}</a>' if every else "Spaces"
        rest = "".join(f'<li class="ot-more"><a class="ot-name" href="/records/{e(t)}">All {e(self._lower(name))}</a></li>' for t, name in (every if got.more else every[1:]))
        lines = [tree.line(n) for n in got.spaces]
        fold = ('<button type="button" class="ot-headplus" data-ot="collapse" title="Fold everything" aria-label="Fold everything">'
                '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4l5 5 5-5M7 20l5-5 5 5"/></svg></button>')
        last = tree.line(got.elsewhere) if got.elsewhere else ""
        pins = (f'<div class="sec ot-bar"><span class="ot-sum">Pinned</span></div>'
                f'<ul class="ot-list ot-top ot-pins" aria-label="Pinned">{"".join(tree.line(n) for n in got.pins)}</ul>') if got.pins else ""
        return (f'<div class="otree ot-nav ot-panel ot-still" data-tree="panel" data-kept{tree.attrs()}>{pins}'
                f'<div class="sec ot-bar"><span class="ot-sum">{head}</span>{fold}{plus}</div>'
                f'<ul class="ot-list ot-top" aria-label="Spaces">{"".join(lines)}{rest}{last}</ul></div>')

    def page_panel_part(self, req) -> str:
        """What is under one line of the panel, as it is opened."""
        me, node = req["me"], str(req["query"].get("node") or "")
        links = self.setup_pages(me)
        got = self.hub.panel_part(me, node, frozenset(links))
        if got is None:
            raise NotFound("That is not there.")
        tree = PanelTree(self, [got], me=me, links=links)
        above = None
        if got.rec is not None and got.what == "record" and tree.held:   # the package that holds it, if one does
            for ref, rec in reversed(list(self.hub.owners_up(got.rec))):
                above = tree.governs({"ref": ref, "rec": rec}, above) or above if rec is not None else above
            above = tree.governs({"ref": got.id, "rec": got.rec}, above) or above
        return tree.inside(got, above)

    def api_panel_keep(self, req) -> dict:
        """What the person opened and folded in the panel, or the line they pinned to its top or took down (``pin``, ``unpin``)."""
        said = self.body_json(req)
        opened, shut = said.get("open") or [], said.get("shut") or []
        if not isinstance(opened, list) or not isinstance(shut, list):
            raise Invalid("say which lines were opened and which were folded, each as a list")
        self.hub.panel_fold(req["me"], opened, shut)
        for way in ("unpin", "pin"):
            if said.get(way):
                self.hub.panel_pin(req["me"], said[way], way == "pin")
        return {"ok": True}

    # ------------------------------------------------------------------ pins
    @staticmethod
    def pin_form(node: str, on: bool, button: str) -> str:
        """The form whose ``button`` pins a line (``node``, by its id) to the top of the panel, or, where it is pinned (``on``), takes it down."""
        return f'<form method="post" action="/panel/pin" class="inline"><input type="hidden" name="{"unpin" if on else "pin"}" value="{e(node)}">{button}</form>'

    def pin_button(self, me, node: str) -> str:
        """The same on the page of a space or a view, among what else may be done there."""
        on = node in self.hub.panel_kept(me)["pins"]
        return self.pin_form(node, on, f'<button class="btn subtle">{"Unpin from" if on else "Pin to"} the left panel</button>')

    def post_panel_pin(self, req):
        """The same without the script: back to the page it was pressed on."""
        said = self.form(req)
        self.hub.panel_pin(req["me"], str(said.get("pin") or said.get("unpin") or ""), "pin" in said)
        raise self._redirect(self._back_link(req))


PLUS = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>'
