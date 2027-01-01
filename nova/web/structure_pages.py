"""The record structure, drawn and edited: every record type as a tree of what is part of what (``owner``, or the older
``part_of``), with the links people make by hand between them (``[[link]]``) drawn as arcs beside it. A type that names
several owners is drawn once, under the first, and names the others below itself. Dragging a type onto another makes it
a part of that one (as well, when it has several: a drag never takes one of them away); a type's panel changes what it is
part of and adds or removes its links. Each change is a proposal of a new version of that type, approved and signed by a
policy owner who did not make it, as any change to a record type is: the drawing shows what is in force, and marks the
types with a change waiting."""

from __future__ import annotations

import html
import re
import urllib.parse

from .. import remarks
from .. import schema
from ..hub import _and
from .definitions_pages import json_dumps
from .picker import Choice, picker

e = html.escape

ROW, NODE_H, NODE_W, INDENT, PAD = 44, 28, 210, 26, 12


class StructurePages:
    """Mixed into the web App."""

    def structure_routes(self, R):
        R("GET", r"/define/structure", self.page_structure)
        R("POST", r"/define/structure", self.post_structure)

    # ------------------------------------------------------------------------------------------ the model
    def _structure(self) -> dict:
        """Every type, the types that may own its records, the one of them it is drawn under, its rows in tree order,
        and the arcs: hand links, and (shown on request) what its reference fields point at."""
        hub = self.hub
        novas = hub.fixed_types()   # the definitions' own records are no part of what the organization keeps
        rts = {t: rt for t, rt in hub.record_types().items() if t not in novas}
        owners = {t: self._owners(rt, rts) for t, rt in rts.items()}
        owner: dict[str, str | None] = {}   # the first it names that is not itself, nor drawn under it (each may own the other)

        def drawn_under(o, t):
            while o is not None and o != t:
                o = owner.get(o)
            return o == t
        for t in rts:
            owner[t] = next((o for o in owners[t] if not drawn_under(o, t)), None)
        kids: dict[str | None, list[str]] = {}
        for t in rts:  # rts is in the organization's order already
            kids.setdefault(owner[t], []).append(t)
        rows: list[tuple[str, int]] = []

        def walk(t, depth):
            rows.append((t, depth))
            for k in kids.get(t, []):
                walk(k, depth + 1)
        for t in kids.get(None, []):
            walk(t, 0)
        pending = {d["id"]: d["proposed"] for d in hub.definitions("type") if d["proposed"]}
        defined = {d["id"] for d in hub.definitions("type")}
        arcs = []
        for t, rt in rts.items():
            for x in rt.links:
                for to in hub.concrete(x["to"]):
                    if to in rts:
                        arcs.append({"from": t, "to": to, "rel": x["rel"], "label": x["label"], "hand": True})
            for f in rt.fields:
                if f["type"] == "reference" and not (rt.owner and f["name"] == rt.owner["field"]):
                    for to in hub.concrete(f.get("target") or []):
                        if to in rts and to != t:
                            arcs.append({"from": t, "to": to, "rel": f.get("rel") or f["name"],
                                         "label": f["label"], "hand": False})
        return {"types": rts, "owner": owner, "owners": owners, "rows": rows, "pending": pending, "defined": defined,
                "arcs": arcs, "kids": kids}

    def _owners(self, rt, rts: dict) -> list[str]:
        """The types that may own a record of ``rt``, in the order it names them: one that keeps no records of its own (an
        abstract type, a core base) as the types under it."""
        out: list[str] = []
        for t in (rt.owner or {}).get("target") or []:
            out += [o for o in ([t] if t in rts and not rts[t].abstract else self.hub.concrete([t]))
                    if o in rts and o not in out]
        return out

    @staticmethod
    def _owners_said(rt, rts: dict, doc: dict) -> list[str]:
        """The types that may own a record of ``rt`` as ``doc``, a text of it, names them: its own, or those of the type
        it is a kind of."""
        said = doc.get("owner")
        if said is None and doc.get("part_of"):
            said = next((x.get("target") for x in doc.get("field") or [] if x.get("name") == doc["part_of"]), None) \
                or (rt.owner or {}).get("target")
        if said is None and rt.extends in rts:
            said = (rts[rt.extends].owner or {}).get("target")
        return [said] if isinstance(said, str) else list(said or [])

    @staticmethod
    def _type_words(st: dict, types) -> str:
        """The types named in a sentence: "spaces, document folders and templates"."""
        known = {**schema.bases(), **st["types"]}
        return _and([schema.mid_sentence(known[t].plural) if t in known else t for t in types])

    @staticmethod
    def _under(st: dict, t: str) -> set[str]:
        """``t`` and every type that is part of it, at any depth (a type is never made part of one of these)."""
        out, todo = set(), [t]
        while todo:
            x = todo.pop()
            if x not in out:
                out.add(x)
                todo += st["kids"].get(x, [])
        return out

    # ------------------------------------------------------------------------------------------ the page
    def page_structure(self, req, problems=None, kept: dict | None = None):
        st = self._structure()
        rts = st["types"]
        sel = str((kept or {}).get("type") or req["query"].get("type") or "")
        sel = sel if sel in rts else ""
        notice = self.said_now(req["me"], "structure")  # kept by the change, not read from the address
        out = [self.type_tabs(True)]
        if notice:
            t, ver = notice
            out.append(f'<div class="flash success" role="status"><p>Proposed version {e(ver)} of '
                       f'<a href="/define/types/{e(t)}#v{e(ver)}">{e(rts[t].label if t in rts else t)}</a>. It takes '
                       f'effect once a policy owner who did not propose it approves and signs it.</p></div>')
        if problems:
            out.append('<div class="flash error" role="alert"><p>Nova refused the change:</p><ul>'
                       + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>")
        out.append('<p class="muted">What the organization keeps records of: each type under the one its records are part '
                   'of, and the links people make between records. A type whose records may be part of one of several is '
                   'under the first and names the others. Drag a type onto another to make it a part of '
                   'that one, or onto <b>Top level</b> to make it stand alone; select a type to change its links. '
                   'Each change is proposed, and takes effect when a policy owner who did not make it approves it.</p>')
        out.append('<div class="st-layout"><div class="st-canvas">'
                   '<div class="st-legend" aria-hidden="true"><span class="st-key part"></span> part of '
                   '<span class="st-key hand"></span> link made by hand '
                   '<label class="st-key-toggle"><input type="checkbox" id="st-fields"> '
                   '<span class="st-key field"></span> reference fields</label></div>'
                   + self._structure_svg(st, sel) + '</div>'
                   + f'<aside class="st-side" aria-label="Selected type">{self._structure_panels(req, st, sel, kept)}'
                   f'</aside></div>')
        out.append(self._structure_dialog(st))
        return self.layout(req, "Record structure", "".join(out),
                           crumbs=[("/define/types", "Record types"), (None, "Structure")])

    def _structure_svg(self, st: dict, sel: str) -> str:
        rts, rows = st["types"], st["rows"]
        at = {t: i for i, (t, _) in enumerate(rows)}
        depth = {t: d for t, d in rows}
        top = ROW  # the first row is the "Top level" drop zone
        y = lambda t: top + at[t] * ROW + (ROW - NODE_H) // 2  # noqa: E731
        maxd = max([d for _, d in rows] or [0])
        also = {t: self._also(st, t) for t in at}   # said below its node; the arcs start past the longest
        rail = max([PAD + maxd * INDENT + NODE_W + 16,
                    *(PAD + depth[t] * INDENT + 22 + len(words) * 6 + 12 for t, words in also.items() if words)])
        parts = []
        # what is part of what: an elbow from the owner down its left side to each part
        for t, _ in rows:
            o = st["owner"].get(t)
            if o and o in at:
                x0 = PAD + depth[o] * INDENT + 12
                x1 = PAD + depth[t] * INDENT
                yc = y(t) + NODE_H // 2
                parts.append(f'<path class="st-part" d="M{x0},{y(o) + NODE_H} V{yc} H{x1}"/>')
        arcs = []
        named: set[tuple[str, str]] = set()  # a link is labelled once, on its first arc
        lanes: dict[tuple[str, str], int] = {}
        for a in st["arcs"]:
            if a["from"] not in at or a["to"] not in at:
                continue
            y1, y2 = y(a["from"]) + NODE_H // 2, y(a["to"]) + NODE_H // 2
            k = (a["from"], a["to"])
            lanes[k] = lanes.get(k, -1) + 1
            off = lanes[k] * 4
            x1 = PAD + depth[a["from"]] * INDENT + NODE_W
            x2 = PAD + depth[a["to"]] * INDENT + NODE_W
            bulge = min(36 + abs(y2 - y1) * 0.32, 300) + off * 3
            if y1 == y2:
                y2 += 6
            cls = "st-arc hand" if a["hand"] else "st-arc field"
            d = (f"M{x1},{y1 + off} H{rail} C{rail + bulge},{y1 + off} {rail + bulge},{y2} {rail},{y2} H{x2 + 4}")
            title = f'{rts[a["from"]].label} → {rts[a["to"]].label}: {a["label"]}'
            mid = (y1 + y2) / 2
            arcs.append(f'<g class="{cls}" data-from="{e(a["from"])}" data-to="{e(a["to"])}">'
                        f'<title>{e(title)}</title><path d="{d}" marker-end="url(#st-arrow)"/>'
                        + (f'<text x="{rail + bulge * 0.75 + 4:.0f}" y="{mid + 4:.0f}">{e(a["label"])}</text>'
                           if a["hand"] and (a["from"], a["rel"]) not in named else "") + '</g>')
            if a["hand"]:
                named.add((a["from"], a["rel"]))
        nodes = []
        for t, d in rows:
            rt = rts[t]
            x = PAD + d * INDENT
            badge = (f'<text class="st-badge" x="{x + NODE_W - 8}" y="{y(t) + 18}" text-anchor="end">'
                     f'{st["pending"][t]} proposed</text>' if t in st["pending"] else "")
            owners = st["owners"][t]
            part_of = self._type_words(st, owners)
            beside = (f'<title>{e(rt.plural)}: part of {e(part_of)}</title><text class="st-also" x="{x + 22}" '
                      f'y="{y(t) + NODE_H + 11}">{e(also[t])}</text>' if also[t] else "")
            label = rt.plural if len(rt.plural) <= 24 else rt.plural[:23] + "…"
            nodes.append(
                f'<a href="?type={e(urllib.parse.quote(t))}#st-panel" class="st-node{" selected" if t == sel else ""}'
                f'{" proposed" if t in st["pending"] else ""}" data-type="{e(t)}" data-label="{e(rt.plural)}" '
                f'data-owners="{e(" ".join(owners))}" data-part-of="{e(part_of)}"'
                f'{" data-several" if len((rt.owner or {}).get("target") or []) > 1 else ""} '
                f'aria-label="{e(rt.plural)}{", part of " + e(part_of) if owners else ""}">'
                f'<rect x="{x}" y="{y(t)}" width="{NODE_W}" height="{NODE_H}" rx="4"/>'
                f'<text x="{x + 10}" y="{y(t) + 18}">{e(label)}</text>{badge}{beside}</a>')
        width = rail + 340
        height = top + len(rows) * ROW + PAD
        root = (f'<g class="st-root" data-type=""><rect x="{PAD}" y="6" width="{NODE_W}" height="{NODE_H}" rx="4"/>'
                f'<text x="{PAD + 10}" y="24">Top level</text></g>')
        return (f'<svg class="st-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="group" '
                f'aria-label="Record types: what is part of what, and their links">'
                '<defs><marker id="st-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" '
                'orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z"/></marker></defs>'
                f'{root}<g class="st-parts">{"".join(parts)}</g><g class="st-arcs">{"".join(arcs)}</g>'
                f'<g class="st-nodes">{"".join(nodes)}</g></svg>')

    def _also(self, st: dict, t: str) -> str:
        """What a type drawn under one of its owners says below itself: the others."""
        o = st["owner"].get(t)
        words = self._type_words(st, [x for x in st["owners"][t] if x != o])
        return schema.clip(f"{'also ' if o else ''}part of {words}", 72) if words else ""

    def _structure_panels(self, req, st: dict, sel: str, kept: dict | None) -> str:
        """The selected type: what it is part of, its links, and the forms that propose a change to them."""
        rts = st["types"]
        if not sel:
            return ('<div id="st-panel"><p class="muted">Select a type to see what it is part of and the links it '
                    'allows, and to propose a change.</p></div>')
        rt = rts[sel]
        k = kept or {}
        out = [f'<div id="st-panel"><h2>{e(rt.plural)}</h2>'
               f'<p><a href="/define/types/{e(sel)}">The whole definition</a>'
               + (f' · <span class="loz moved">{st["pending"][sel]} proposed</span>' if sel in st["pending"] else "")
               + "</p>"]
        editable = sel in st["defined"]
        if sel in st["pending"]:
            out.append(f'<p class="muted">A change to {e(schema.mid_sentence(rt.plural))} waits for approval '
                       f'(<a href="/define/types/{e(sel)}">see it</a>). A change made here is added on top of it, '
                       f'so approving the newer version carries both.</p>')
        if not editable:
            out.append(f'<p class="muted">The organization has not defined {e(schema.mid_sentence(rt.plural))} itself yet (its records '
                       f'are kept as they come). <a href="/define/types/new">Define it</a> to give it a structure.</p>')
        said = self._owners_said(rt, rts, remarks.raw(schema.own_text(self._structure_base(sel)["source"]))) if editable else []
        several = len(said) > 1
        under = self._under(st, sel)
        offered = [t for t in rts if t not in under or t in said] + [t for t in said if t not in rts]
        if several:  # the ones it has first, in their order: a browser posts them in this order
            offered = said + [t for t in offered if t not in said]
        known = {**schema.bases(), **rts}
        which = picker("owner", [Choice(t, known[t].plural, known[t].summary, origin=self.hub.origin("type", t)) if t in known else Choice(t, t) for t in offered], said,
                       blank="Nothing (top level)", several=several)   # (several, and none chosen: nothing)
        hidden = f'<input type="hidden" name="type" value="{e(sel)}">'
        note = ('<label>Why <input name="note" maxlength="500" placeholder="for the approver"></label>')
        if editable:
            out.append(f'<form method="post" action="/define/structure" class="card stack">{hidden}'
                       f'<input type="hidden" name="op" value="owner">'
                       f'<label>Part of {which}</label>'
                       + ('<small class="muted">Each record is part of one record, of any of the types picked<span class="by-ctrl"> (Ctrl or ⌘ to pick '
                          'several)</span>. With none it is at the top level.</small>' if several else
                          '<small class="muted">A part never exists without its owner and is shown on its owner\'s page.</small>')
                       + f'{note}<button>Propose</button></form>')
        else:
            out.append(f'<p>Part of: {e(self._type_words(st, st["owners"][sel])) or "nothing (top level)"}</p>')
        out.append("<h3>Links made by hand</h3>")
        if rt.links:
            items = []
            for x in rt.links:
                to = ", ".join(rts[t].plural if t in rts else t for t in self.hub.concrete(x["to"]))
                drop = (f'<form method="post" action="/define/structure" class="inline">{hidden}'
                        f'<input type="hidden" name="op" value="drop-link"><input type="hidden" name="rel" '
                        f'value="{e(x["rel"])}"><button class="subtle small" aria-label="Remove the link '
                        f'{e(x["label"])}">Remove</button></form>' if editable else "")
                items.append(f'<li><b>{e(x["label"])}</b> <code class="muted">{e(x["rel"])}</code> → {e(to)}'
                             f'{"" if x["many"] else " <span class=muted>(one)</span>"}'
                             + (f' <span class="muted">read back as "{e(x["back"])}"</span>' if x.get("back") else "")
                             + f'{drop}</li>')
            out.append(f'<ul class="plain st-links">{"".join(items)}</ul>')
        else:
            out.append('<p class="muted">None.</p>')
        refs = [f for f in rt.fields if f["type"] == "reference"]
        if refs:
            out.append('<details><summary>Links its fields make</summary><ul class="plain">' + "".join(
                f'<li>{e(f["label"])} → {e(", ".join(rts[t].plural if t in rts else t for t in self.hub.concrete(f.get("target") or [])))}'
                + (" <span class=muted>(its owner)</span>" if rt.owner and f["name"] == rt.owner["field"] else "")
                + "</li>" for f in refs) + "</ul></details>")
        if editable:
            targets = picker("to", [Choice(t, r.plural, r.summary, origin=self.hub.origin("type", t)) for t, r in rts.items()], k.get("to") or [], several=True, required=True)
            out.append(f'<form method="post" action="/define/structure" class="card stack" id="st-add-link">{hidden}'
                       f'<input type="hidden" name="op" value="add-link"><h3>Add a link</h3>'
                       f'<label>Name <input name="label" required maxlength="80" value="{e(str(k.get("label") or ""))}" '
                       f'placeholder="e.g. Specialist\'s report"></label>'
                       f'<label>To {targets}</label>'
                       f'<label class="check"><input type="checkbox" name="many" value="1"'
                       f'{"" if k and not k.get("many") else " checked"}> more than one may be linked</label>'
                       f'<label>Help <input name="help" maxlength="200" value="{e(str(k.get("help") or ""))}" '
                       f'placeholder="what to link, for the person linking"></label>'
                       f'<label>Read from the other side as <input name="back" maxlength="80" '
                       f'value="{e(str(k.get("back") or ""))}" placeholder="e.g. Reports on this"></label>'
                       f'<small class="muted">What the record it points at calls these, in its own page. Leave it empty to '
                       f'list them as "Linked here".</small>{note}'
                       f'<button>Propose</button></form>')
        out.append("</div>")
        return "".join(out)

    def _structure_dialog(self, st: dict) -> str:
        """What a drop asks before it proposes: the move in words, and why."""
        return ('<dialog id="st-move" aria-labelledby="st-move-h"><form method="post" action="/define/structure" '
                'class="stack"><h2 id="st-move-h">Propose a change</h2><p id="st-move-what"></p>'
                '<input type="hidden" name="op" value="owner"><input type="hidden" name="type">'
                '<input type="hidden" name="owner"><label>Why <input name="note" maxlength="500" '
                'placeholder="for the approver"></label><div class="filters"><button class="primary">Propose</button>'
                '<button type="button" class="secondary" data-close>Cancel</button></div></form></dialog>')

    # ------------------------------------------------------------------------------------------ a change
    def post_structure(self, req):
        from ..hub import Invalid
        f = self.form(req)
        one = lambda k: (f.get(k)[0] if isinstance(f.get(k), list) else f.get(k)) or ""  # noqa: E731
        many = lambda k: [x for x in (f.get(k) if isinstance(f.get(k), list) else [f.get(k)]) if x]  # noqa: E731
        t, op, note = str(one("type")), str(one("op")), str(one("note")).strip()
        kept = {"type": t, "label": one("label"), "to": many("to"), "many": one("many"), "help": one("help"),
                "back": one("back")}
        try:
            base = self._structure_base(t) if t else None
            source, words = self._structure_change(t, op, one, many, base)
            # built on a version still waiting: it is recorded, for whoever wrote that one is no second person here
            out = self.hub.propose("type", req["me"], source, note or words,
                                   based_on=base["version"] if base and base["status"] == "proposed" else None)
        except Invalid as exc:
            from .server import Rendered
            raise Rendered(422, self.page_structure({**req, "query": {}}, problems=exc.problems or [str(exc)],
                                                    kept=kept)) from None
        self.say_next(req["me"], "structure", (t, str(out["version"])))
        raise self._redirect(f"/define/structure?type={urllib.parse.quote(t)}#st-panel")

    def _structure_base(self, t: str) -> dict:
        """The version of a type a change here is made on: the newest one still waiting for approval, when one is newer
        than the version in force (so a second change adds to the first and never drops it), else the one in force."""
        versions = self.hub.definition_versions("type", t)  # newest first
        active = next((v for v in versions if v["status"] == "active"), None)
        waiting = next((v for v in versions if v["status"] == "proposed"
                        and (active is None or v["version"] > active["version"])), None)
        return waiting or active or versions[0]

    def _structure_change(self, t: str, op: str, one, many, base: dict | None = None) -> tuple[str, str]:
        """The type's text in force with one change made, and the change in words (the proposal's note when the
        person gave none)."""
        from ..hub import Invalid
        hub = self.hub
        st = self._structure()
        rts = st["types"]
        if t not in st["defined"] or t not in rts:
            raise Invalid(f"{t or 'that'} is not a record type the organization has defined")
        rt = rts[t]
        base = base or self._structure_base(t)
        src = schema.own_text(base["source"])
        doc = remarks.raw(src)   # with its remarks: a change here changes what it says and nothing else
        on_top = f" (on top of version {base['version']}, which waits for approval)" if base["status"] == "proposed" else ""
        if op == "add-link":
            label = str(one("label")).strip()
            rel = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
            if not label or not rel or not rel[0].isalpha():
                raise Invalid("name the link in words, starting with a letter")
            to = many("to")
            if not to:
                raise Invalid("say which kinds of record it links to")
            link = {"rel": rel, "label": label, "to": to}
            if not one("many"):
                link["many"] = False
            if str(one("help")).strip():
                link["help"] = str(one("help")).strip()
            if str(one("back")).strip():
                link["back"] = str(one("back")).strip()
            doc["link"] = [*(doc.get("link") or []), link]   # added at the end: the rest of the text stays as it was
            return json_dumps(doc), f"Add the link {label} to {schema.mid_sentence(rt.plural)}{on_top}"
        if op == "drop-link":
            rel = str(one("rel"))
            links = [x for x in doc.get("link", []) if x.get("rel") != rel]
            if len(links) == len(doc.get("link", [])):
                raise Invalid(f"{schema.mid_sentence(rt.plural)} have no link {rel!r} to remove")
            if links:
                doc["link"] = links
            else:
                doc.pop("link", None)
            return json_dumps(doc), f"Remove the link {rel} from {schema.mid_sentence(rt.plural)}{on_top}"
        if op in ("owner", "add-owner"):  # the types it is part of, or (a drag, when it has several) one more
            said = self._owners_said(rt, rts, doc)
            picked = many("owner")
            new = [*said, *(x for x in picked if x not in said)] if op == "add-owner" else picked
            for x in new:
                if x not in said and x not in rts:
                    raise Invalid(f"there is no record type {x}")
                if x not in said and x in self._under(st, t):
                    raise Invalid(f"{rts[x].plural} are part of {schema.mid_sentence(rt.plural)}: a type is never part of its own "
                                  f"part")
            if set(new) == set(said):
                raise Invalid(f"{rt.plural} are already {'part of ' + self._type_words(st, said) if said else 'top level'}")
            lost = [x for x in said if x not in new]
            words = (f"{rt.plural} are part of {self._type_words(st, new)}"
                     + (f", no longer of {self._type_words(st, lost)}" if lost else "") if new else
                     f"{rt.plural} stand alone (no longer part of {self._type_words(st, said)})") + on_top
            if said and "owner" not in doc and "part_of" not in doc and not new:
                raise Invalid(f"{rt.plural} are part of what {schema.mid_sentence(rts[rt.extends].plural)} are part of: change "
                              f"it there")
            if "owner" in doc or (said and "part_of" not in doc):  # it names its owners (or its parent does: some of those)
                if new:
                    doc["owner"] = new[0] if len(new) == 1 and not isinstance(doc.get("owner"), list) else new
                else:  # and what is said only of a type with an owner goes with it
                    for k in ("owner", "hidden"):
                        doc.pop(k, None)
                    if doc.get("field"):
                        doc["field"] = [x for x in doc["field"] if x.get("name") != schema.OWNER_FIELD]
                return json_dumps(doc), words
            if not new:
                doc.pop("part_of", None)
                return json_dumps(doc), words
            fields = doc.setdefault("field", [])
            old_part = doc.get("part_of")
            fd = None
            if old_part and (len(said) > 1 or len(new) > 1):  # the older way, over a field that points at each of them
                fd = next((x for x in fields if x.get("name") == old_part), None)
                if fd is None:
                    raise Invalid(f"the field that says what {schema.mid_sentence(rt.plural)} are part of is not one of its own: "
                                  f"change it in the type's text")
                fd["target"] = new
            elif len(new) == 1:  # a field of its own that already points there: the records there are hold it
                fd = next((x for x in fields if x.get("type") == "reference"
                           and new[0] in hub.concrete([x["target"]] if isinstance(x.get("target"), str)
                                                      else x.get("target") or [])), None)
            if fd is None:  # none does: kept there, in the core's own field for that
                doc.pop("part_of", None)
                doc["owner"] = new[0] if len(new) == 1 else new
                doc["hidden"] = True
                if len(new) == 1:
                    fields.append({"name": schema.OWNER_FIELD, "label": rts[new[0]].label})
                if not fields:
                    doc.pop("field")
                name = schema.OWNER_FIELD
            else:
                fd["required"] = True
                doc["part_of"] = name = fd["name"]
            for sc in doc.get("screen", []):  # a required field is on every screen a record is made on
                if "create" not in (sc.get("on") or []):
                    continue
                lists = [sc["fields"]] if isinstance(sc.get("fields"), list) else \
                    [t["fields"] for t in sc.get("tab", [])[:1] if isinstance(t.get("fields"), list)]
                for entries in lists:
                    names = schema.entry_names(entries)
                    if name not in names:
                        at = names.index(old_part) + 1 if old_part in names else 0
                        entries.insert(at, name)
            return json_dumps(doc), words
        raise Invalid(f"there is no change {op!r}")
