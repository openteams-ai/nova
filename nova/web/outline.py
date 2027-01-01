"""The outline: every space of a type as a folded tree, each opening to the folders and pages it holds, and theirs.

The page of a space type's list (document control's spaces) draws this instead of a table of spaces
(``RecordPages.page_records``). The nodes are ``Hub.outline``'s: what the member may read, one read of the store for each
type. The server draws all of it, folded (``<details>``, so it works without the script); the script
(``outline_assets.OUTLINE_JS``) remembers what was open, adds Expand all and Collapse all and the arrow keys.

Nothing here names a module's type: a node's icon comes from what its type is (a space, a folder under the core's
Folder base, a page that holds a file, a page) and its words from the record.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from html import escape as e

from .. import ranks, schema, specifications
from ..places import may_hold, moves_by_place, not_a_place
from .picker import mark
from .assets import ICONS
from .empty_tree import empty_tree

# Expand all and Collapse all, over any tree (the script wires them: ``outline_assets.OUTLINE_JS``)
CONTROLS = ('<span class="ot-ctl"><button type="button" class="btn subtle" data-ot="expand">Expand all</button>'
            '<button type="button" class="btn subtle" data-ot="collapse">Collapse all</button></span>')

# One 16px outline icon per kind, drawn in the current colour (the stylesheet colours each kind).
ICON = {
    "space": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
             '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "page": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    "document": '<path d="M6 3h8l5 5v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M14 3v5h5M8 13h8M8 17h5"/>',
}


def _kind(pages, spaces: set[str], t: str, cache: dict) -> str:
    """What a node of type ``t`` looks like: a space, a folder (the core's base), a page that holds a file, a page."""
    if t not in cache:
        rt = pages.hub.record_type(t)
        cache[t] = ("space" if t in spaces else "folder" if pages.hub.is_a(t, "Folder")
                    else "document" if rt is not None and any(f["type"] == "attachment" for f in rt.fields) else "page")
    return cache[t]


def _dot(pages, rec: dict, rt, stop: str | None = None, always: bool = False) -> str:
    """The state as a small coloured dot, its name in the tooltip and for screen readers (the words the record's own page
    gives it). Only where it helps: a record that is not yet what its readers may rely on. A type that says which state is
    in use (``in_use``) shows every other state; any other type shows those in which the work is not finished. ``stop``: the lozenge of
    a stop only the record's own run keeps (``RecordPages.stop_loz``), shown as its page shows it. ``always``: a package
    shows its own status whatever it is, the word its page shows. A state there is no work in is shown where it is not the one a
    record begins in (a folder that is a draft or archived)."""
    if stop:
        m = re.search(r'class="loz ([a-z]+)[^"]*">(.*?)</span>', stop, re.S)
        return _dot_html(m.group(1), html.unescape(re.sub(r"<[^>]+>", "", m.group(2)))) if m else ""
    lc = getattr(rt, "lifecycle", None)
    if not lc:
        return ""
    st = schema.first(rec, lc["path"])
    if st in (None, ""):
        return ""
    live = lc.get("in_use")
    if always:
        pass
    elif not rt.counts(st):
        if st == lc.get("initial"):
            return ""
    elif live:
        if st in ([live] if isinstance(live, str) else live):
            return ""
    elif rt.is_terminal(st):
        return ""
    loz = pages._state_loz(st, rt)
    m = re.search(r'class="loz ([a-z]+)">(.*?)</span>', loz, re.S)
    return _dot_html(m.group(1), html.unescape(m.group(2))) if m else ""


def _dot_html(tone: str, name: str) -> str:
    return (f'<span class="ot-dot {e(tone)}" role="img" title="{e(name)}" aria-label="{e(name)}"></span>')


def _hold_mark(gov) -> str:
    """The mark of a hold, once, on the package that limits what may be done below it (``gov``: ``(the package's title,
    its hold, whether this node is the package, where it is in words)``): "Locked" for a hold that ends (only its own run
    may change what is below it now). For a hold that does not (nothing may), the state it is in, in the words its own
    page gives it (Withdrawn, Released), the lock said in its tooltip: a state is more than that it cannot be changed. The
    rows inside it say nothing: they are under the package's hold, not each a lock of their own. Where it has let go, or
    is editable, nothing is said."""
    if not gov or gov[1] not in ("locked", "frozen") or not gov[2]:
        return ""
    if gov[1] == "locked":
        word, why = "Locked", "locked for now: it is changed again once it is moved on or back"
    else:
        word = gov[3] or "Locked for good"
        why = (f"{schema.mid_sentence(gov[3])}, and locked for good" if gov[3] else "locked for good") + \
            ": nothing below it can be changed"
    return f'<span class="loz moved ot-lock" title="{e(gov[0])} is {why}">{e(word)}</span>'


def _kinds_below(nodes: list[dict], out: dict[str, dict[str, int]] | None = None) -> dict[str, dict[str, int]]:
    """For each node of the tree (by reference), how many records of each type are below it: one walk for the whole tree,
    not one for each row."""
    out = {} if out is None else out

    def walk(node: dict) -> dict[str, int]:
        kinds: dict[str, int] = {}
        for k in node["kids"]:
            rt = k["rec"]["resourceType"]
            kinds[rt] = kinds.get(rt, 0) + 1
            for t, c in walk(k).items():
                kinds[t] = kinds.get(t, 0) + c
        out[node["ref"]] = kinds
        return kinds
    for n in nodes:
        walk(n)
    return out


def _counted_noun(hub, node: dict, below: dict[str, dict[str, int]]) -> str:
    """What a node's count counts, in words: "3 documents" where everything below is of one kind, else "3 records".
    ``below``: ``_kinds_below`` of the tree. Acronyms keep their capitals ("3 RFQ responses")."""
    kinds = below.get(node["ref"], {})
    n = node["n"]
    if len(kinds) == 1:
        rt = hub.record_type(next(iter(kinds)))
        if rt is not None:
            word = (rt.label if n == 1 else (rt.plural or rt.label)) or ""
            if word:
                return f"{n} {schema.mid_sentence(word)}"
    return f"{n} {'record' if n == 1 else 'records'}"


def _held(gov) -> bool:
    """Whether a package keeps a row as it is (``Tree.governs``): it is below one that is locked."""
    return bool(gov) and gov[1] in ("locked", "frozen") and not gov[2]


class Tree:
    """One drawing of nodes (``Hub.outline``'s shape: ``ref``, ``rec``, ``kids``, ``n``) as the folded tree. The outline of
    spaces and a record page's navigator column draw with this one class, so the two look and behave the same: a row is
    a chevron, the kind's icon, the key, the title (cut with an ellipsis in a narrow column, whole in its tooltip), the
    state's lozenge and the count below it. ``current``: a record's reference, drawn as the one the reader is on, with
    the nodes above it open (and it too, when it holds some); ``adds``: given a node, the ways to make a record in it
    (``(words, address)``), drawn as one "+" menu on the row that has any; ``opened``: references open whether or not the
    current one is under them."""
    picks = True   # a row has a box to select it with others, where it may be moved

    def __init__(self, pages, nodes: list[dict], *, current: str | None = None, adds=None, opened: tuple = (),
                 me=None):
        self.pages, self.hub = pages, pages.hub

        def flat(ns):
            for n in ns:
                yield n["rec"]
                yield from flat(n["kids"])
        self.hub.db.records.prefetch(f"{r['resourceType']}/{r['id']}" for r in flat(nodes))   # the owners a row asks for: one read
        self.hub.prefetch_run_versions(list(flat(nodes)))  # each row's run version in one read, for the moves the row names
        # the stops only a record's own run keeps, for the rows that have one (one read, for the types that can)
        self.stops = pages.stop_lozenges(me, list(flat(nodes))) if me is not None else {}
        self.spaces, self.kinds = set(self.hub.space_types()), {}
        self.below = _kinds_below(nodes)   # what is under each node, counted once for the tree
        self.limits = pages.limits_on(me, flat(nodes)) if me is not None else {}   # where a limit on seeing begins: a lock beside the row
        self.current, self.adds = current, adds
        self.keep: set[str] = set(opened)   # the nodes above the current one, and the current one
        self.held = self.hub._package_content_types() if self.hub.package_types() else frozenset()   # what a package governs
        self.me = me
        self.edits = self._edited(list(flat(nodes))) if me is not None else set()   # the rows the member may edit
        self.read_types: dict = {}   # each type a row asks of once (``orderable``)
        self.drag = frozenset(t for t in {r.partition("/")[0] for r in self.edits}
                              if moves_by_place(self.hub, self.hub.record_type(t)))   # of their types, those that move (a row drags)
        self.places = self.hub.places(me) if self.drag else None   # why a place refuses a type, asked of each place once
        self.refused: dict[str, dict[str, str]] = {}
        self.held_by: dict[str, list[str]] = {}   # for each type of row, the types in ``drag`` it may hold (``takes``)

        def above(node: dict, path: tuple) -> bool:
            if node["ref"] == current:
                self.keep.update(path + ((node["ref"],) if node["kids"] else ()))
                return True
            return any(above(k, path + (node["ref"],)) for k in node["kids"])
        if current:
            any(above(n, ()) for n in nodes)

    def kind(self, rec: dict) -> str:
        return _kind(self.pages, self.spaces, rec["resourceType"], self.kinds)

    def _edited(self, recs: list[dict]) -> set[str]:
        """The rows the member may edit, by reference. ``Hub.place`` moves the records of some types to another place (``drag``:
        ``places.moves_by_place``, which reads the type) and puts any of them in order where it is. Whether a row is moved or put
        in order also depends on its package (``movable``, ``orderable``)."""
        return self.hub.those(self.me, "edit", [r for r in recs if self.hub.record_type(r["resourceType"]) is not None],
                              reach=self.pages.reach_of(self.me))

    def movable(self, node: dict, gov) -> bool:
        """Whether the row is moved to another place: the member may edit it, and no package holds it where it is (what a
        package locks stays put, as ``Hub.place`` says)."""
        return node["rec"]["resourceType"] in self.drag and node["ref"] in self.edits and not _held(gov)

    def orderable(self, node: dict, gov, under: str | None) -> bool:
        """Whether the row is put in order among those beside it (``Hub.place`` where it is, ``nova/order.py``): it is kept under the
        row above it (``under``; a space, at the top of the tree, is under none), and may be changed as one that is moved may."""
        up = self.hub.order_parent(node["rec"], self.read_types) if under and node["ref"] in self.edits and not _held(gov) else None
        return bool(up) and up.partition("/")[2] == under.partition("/")[2]

    def takes(self, t: str) -> list[str]:
        """The types the member may move here that a record of type ``t`` may hold (``places.may_hold``). A row whose type holds none of
        them is no place."""
        if t not in self.held_by:
            rt = self.hub.record_type(t)
            self.held_by[t] = [d for d in sorted(self.drag) if rt is not None and may_hold(rt, self.hub.record_type(d))]
        return self.held_by[t]

    def attrs(self) -> str:
        """What the tree's root says for the script: for each type the member may move here, the words for a place that never
        holds one (``places.not_a_place``), its name left as ``{place}``. They are the same for every row, so they are said once."""
        words = {t: not_a_place(self.hub.record_type(t), "{place}") for t in sorted(self.drag)}
        return f' data-not-a-place="{e(json.dumps(words))}"' if words else ""

    def refusals(self, node: dict) -> dict[str, str]:
        """For a row that is a place, the types it takes (``takes``) but refuses now and why, in words (``Places.problem``, the one
        question the server asks again on a drop: it is locked, or closed), so the page can show a place that will not take what is
        dragged without a call to the server. What depends on the record dragged (itself, or what is inside it) is the page's own:
        it knows the tree."""
        if node["ref"] not in self.refused:
            out = {}
            for t in self.takes(node["rec"]["resourceType"]):
                why = self.places.problem(self.hub.record_type(t), node["ref"])
                if why:
                    out[t] = why
            self.refused[node["ref"]] = out
        return self.refused[node["ref"]]

    def governs(self, node: dict, above):
        """The package that holds the node, for its mark and for what is below it: ``(title, hold, is the node itself, where
        the package is in words)``."""
        hub = self.hub
        rt = hub.record_type(node["rec"]["resourceType"])
        if rt is not None and rt.package:
            st = schema.first(node["rec"], rt.lifecycle["path"]) if rt.lifecycle else None
            where = schema.stage_words(rt.status_label(st), rt.state_label(st)) if st is not None else ""   # as its page says it
            return hub.title(node["rec"]), hub.package_hold(rt, st), True, where
        return (above[0], above[1], False, above[3]) if above and node["rec"]["resourceType"] in self.held else None

    def row(self, node: dict, tag: str, gov=None, under: str | None = None) -> str:
        pages, hub = self.pages, self.hub
        rec = node["rec"]
        rt = hub.record_type(rec["resourceType"])
        kind = self.kind(rec)
        title = hub.title(rec)
        key = "" if kind == "space" else pages.key_tag_of(rec, title)   # a space is named, not keyed
        shown = "" if kind == "space" else (hub.key_shown(rec) or "")
        tip = pages._tree_tip(rec, kind=True, key="" if title.startswith(shown) else shown)   # a narrow column cuts the title (and may leave the key out): all of it, its state and its kind are here
        here = node["ref"] == self.current
        said = _counted_noun(hub, node, self.below) if node["n"] else ""
        count = f'<span class="ot-n" title="{e(said)}" aria-label="{e(said)}">{node["n"]}</span>' if said else ""
        move, order = self.movable(node, gov), self.orderable(node, gov, under)
        place = ""
        if takes := self.takes(rec["resourceType"]):   # a place: a record of these types may be dropped on it, unless it refuses it now
            refuses = self.refusals(node)
            place = f' data-place="{e(node["ref"])}" data-takes="{e(" ".join(takes))}"' + (f' data-refuses="{e(json.dumps(refuses))}"' if refuses else "")
        grip = ('<span class="ot-grip" aria-hidden="true"></span>' if move or order else "")
        drag = (' draggable="true"' + (f' data-move="{e(node["ref"])}"' if move else "") + f' data-type="{e(rec["resourceType"])}"'
                + (" data-order" if order else "") if move or order else ' draggable="false"' if self.edits else "")
        return (f'<{tag} class="ot-row{" on" if here else ""}"{place}>{grip}<span class="ot-chev" aria-hidden="true"></span>'
                f'<a class="ot-name ot-{kind}" href="{e(pages.record_href(node["ref"]))}"{drag}{tip}'
                f'{" aria-current=page" if here else ""}><svg class="ot-ico" viewBox="0 0 24 24" aria-hidden="true">'
                f'{ICON[kind]}</svg>{key}<span class="ot-title">{e(title)}</span></a>'
                f'{self.dot(node, rt)}{_hold_mark(gov)}{pages.lock_beside(self.limits, node["ref"], under)}{count}</{tag}>')

    def dot(self, node: dict, rt) -> str:
        """The state of a row's record, where it helps (``_dot``)."""
        return _dot(self.pages, node["rec"], rt, self.stops.get(node["ref"]), always=bool(rt is not None and rt.package))

    def plus(self, node: dict) -> str:
        """The row's "+": one small menu of what may be made in this node, beside (not inside) the row, so the row's own
        click only folds it. Shown on hover and focus (always where there is no hover); a ``<details>``, so it works
        without the script. Nothing for a node that takes nothing."""
        entries = self.adds(node) if self.adds else []
        if not entries:
            return ""
        name = e(self.hub.title(node["rec"]))
        return (f'<details class="menu-pop ot-add"><summary class="ot-plus" title="Add to {name}" aria-label="Add to {name}">'
                f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></summary><ul class="ot-menu">'
                + "".join(f'<li><a href="{e(href)}" data-modal>{e(words)}{mark(self.pages.type_origin_of(href))}</a></li>' for words, href in entries)
                + '</ul></details>')

    def tools(self, node: dict, gov, under: str | None = None) -> str:
        """For a row that may be moved (``movable``): a box to select it with others and a "Move to…" button, beside the row as
        the "+" is, shown on hover and focus (always where there is no hover). Its dialog also moves the row up and down among
        those beside it, which is all it does for a row that is only put in order (``orderable``). Dragging is never the only way."""
        put = self.aside(node)
        move = self.movable(node, gov)
        if not move and not self.orderable(node, gov, under):
            return f'<span class="ot-tools">{put}</span>' if put else ""
        name = e(self.hub.title(node["rec"]))
        pick = f'<input type="checkbox" class="ot-pick" data-pick="{e(node["ref"])}" aria-label="Select {name}">' if move and self.picks else ""
        tip, said = ("Move to…", f"Move {name} to…") if move else ("Move up or down", f"Move {name} up or down")
        return (f'<span class="ot-tools">{pick}<button type="button" class="ot-moveto" data-moveto="{e(node["ref"])}" '
                f'title="{tip}" aria-label="{said}"><svg viewBox="0 0 24 24" aria-hidden="true">'
                f'<path d="M4 12h13M13 6l6 6-6 6"/></svg></button>{put}</span>')

    def aside(self, node: dict) -> str:
        """For a row with nothing under it whose type's states are no piece of work (``RecordType.unstaged``: a folder),
        the button that opens its Delete dialog, when the member may do it now (``Hub.move_options``, the record page's own answer); "" for any
        other. The dialog asks why, and comes back to what held the record."""
        hub, rec = self.hub, node["rec"]
        rt = hub.record_type(rec["resourceType"])
        if self.me is None or node["kids"] or rt is None or not rt.unstaged:
            return ""
        raw = hub.records.read(*node["ref"].split("/", 1))   # what the moves are judged on; what is said is the row's own record
        if raw is None:
            return ""
        out = ""
        up = hub.direct_owner(rec, rt)
        for o in hub.move_options(self.me, rt, node["ref"], raw):
            t = o["t"]
            if o["why"] or t["to"] not in rt.lifecycle["gone"] or t["asks"] or t["sign"]:
                continue
            words = f'{t["label"]}: {hub.title(rec)}'
            href = self.pages.delete_href(node["ref"], self.pages.record_href(up) if up else "")   # its dialog asks why
            out += (f'<a class="ot-away" href="{e(href)}" data-modal title="{e(t["label"])}" aria-label="{e(words)}">'
                    f'<svg viewBox="0 0 24 24" aria-hidden="true">{ICONS["deleted"]}</svg></a>')
        return out

    def draw(self, node: dict, above=None, under: str | None = None) -> str:
        kind = self.kind(node["rec"])
        gov = self.governs(node, above) if self.held else None
        if not node["kids"] and kind not in ("space", "folder"):   # nothing under it: no toggle
            return (f'<li class="ot-node ot-leaf">{self.row(node, "div", gov, under)}'
                    f'{self.tools(node, gov, under)}{self.plus(node)}</li>')
        inner = "".join(self.draw(k, gov or above, node["ref"]) for k in node["kids"]) or \
            '<li class="ot-empty">Nothing here yet</li>'
        opened = " open" if node["ref"] in self.keep else ""
        ordered = " data-ordered" if self.edits and any(ranks.under(k["rec"], node["ref"]) for k in node["kids"]) else ""   # by hand: Undo puts one back in it
        return (f'<li class="ot-node ot-{kind}"><details data-id="{e(node["ref"])}"{opened}>'
                f'{self.row(node, "summary", gov, under)}<ul class="ot-list"{ordered}>{inner}</ul></details>'
                f'{self.tools(node, gov, under)}{self.plus(node)}</li>')


def adder(pages, me, kinds: list[str], *, by_owner: bool = True):
    """What ``Tree`` offers on a row: ``adds(node)`` gives ``(words, address)`` for each of ``kinds`` the member may make
    in that node, so the new record lands there: owned by it (``?<owner field>=<ref>``, in a tree of spaces) or under
    it (``?parent=<ref>``, in a tree of pages), but none in a record sealed or closed (``open_to_add``). The same links
    the record page's own buttons make."""
    hub = pages.hub
    makers: dict[tuple, bool] = {}   # whether the member may make a record of a type there, asked once for the places the same lists hold for
    places = hub.places(me)   # the spaces the nodes are in, each record read once
    locks: dict[tuple, object] = {}   # the package that locks what is below an owner, asked once for each owner and type

    def lock_of(host, rec: dict):
        """``Hub.package_lock(rec, host, itself=True)``: a record's own package state is read for it, but the package
        it is below is found by climbing its owners, which siblings under one owner share (one climb for them all)."""
        if host.package:
            return hub.package_lock(rec, host, itself=True)
        key = (hub.direct_owner(rec, host), host.id)
        if key not in locks:
            locks[key] = hub.package_lock(rec, host, itself=True)
        return locks[key]

    def adds(node: dict) -> list[tuple[str, str]]:
        out = []
        host = hub.type_for(hub.record_type(node["rec"]["resourceType"]), node["rec"])
        if host is not None and not pages.open_to_add(host, node["rec"], lock=lock_of(host, node["rec"])):  # a sealed or closed record takes nothing new
            return out
        places.recs.setdefault(node["ref"], node["rec"])
        for t in specifications.in_order(hub, places.get(places.space(node["ref"])), kinds):
            rt = hub.record_type(t)
            if rt is None or not (pages._owned_in(rt, node["rec"]) if by_owner else pages._sits_under(rt, node["rec"])):
                continue
            if not pages.offered_in(rt, node["rec"], places):   # a kind that belongs to some places only, or that the space does not offer
                continue
            made = (t, hub.lists_for(t, node["rec"]))
            if made not in makers:
                makers[made] = pages._may_create(me, t, node["rec"])
            if makers[made]:
                field = rt.owner["field"] if by_owner else "parent"
                out.append((f"New {pages._lower(rt.label)}", f"/records/{t}/new?{field}={urllib.parse.quote(node['ref'])}"))
        return out
    return adds


def counted(nodes: list[dict]) -> list[dict]:
    """The nodes with ``n`` set to how many records are below each, to the bottom (``Hub.outline`` does it for its own)."""
    for n in nodes:
        n["n"] = sum(1 + k["n"] for k in counted(n["kids"]))
    return nodes


def nodes_of_rows(pages, rows: list[tuple[int, dict]]) -> list[dict]:
    """Nested nodes out of the rows of ``Hub.tree`` (depth, record), the order it gives, a folder before the pages in
    it, as the outline has them, unless somebody has put what is in it in order (``Hub.in_order``)."""
    top: list[dict] = []
    stack: list[tuple[int, dict]] = []
    for depth, rec in rows:
        node = {"ref": f"{rec['resourceType']}/{rec['id']}", "rec": rec, "kids": [], "n": 0}
        while stack and stack[-1][0] >= depth:
            stack.pop()
        (stack[-1][1]["kids"] if stack else top).append(node)
        stack.append((depth, node))
    hub = pages.hub

    def settle(nodes: list[dict]) -> list[dict]:
        for n in nodes:
            n["kids"] = settle(n["kids"])
        return hub.in_order(nodes, lambda r: not hub.is_a(r["resourceType"], "Folder"), rec=lambda n: n["rec"])   # each kind as the tree gave it
    return settle(top)


def outline_html(pages, me, nodes: list[dict], space_type: str, *, current: str | None = None) -> str:
    """The tree of ``nodes`` (``Hub.outline``). ``current``: a record's reference, drawn as the one the reader is on,
    with the nodes above it open. The links are the page's own absolute paths (``record_href``), so an app's prefix
    is put on them as on every other page."""
    hub = pages.hub
    label = hub.record_type(space_type).plural or space_type
    if not nodes:
        return f'<div class="tree-empty">{empty_tree(pages, me, [space_type])}</div>'
    tree = Tree(pages, nodes, current=current, adds=adder(pages, me, hub.outline_kinds(space_type)), me=me)
    some = any(n["kids"] or tree.kind(n["rec"]) in ("space", "folder") for n in nodes)
    bar = ('<div class="ot-bar"><span class="ot-sum">'
           f'{len(nodes)} {e(pages._lower(label if len(nodes) != 1 else (hub.record_type(space_type).label or label)))}'
           f'</span>{CONTROLS}</div>') if some else ""
    return (f'<div class="otree ot-still" data-tree="{e(space_type)}"{tree.attrs()}>{bar}'
            f'<ul class="ot-list ot-top" aria-label="{e(label)}">{"".join(tree.draw(n) for n in nodes)}</ul></div>')
