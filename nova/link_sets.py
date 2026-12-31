"""What a record is linked to, both ways: what its page's Linked tab is made of, and what a person's chat reads (``nova/mcp_reading.py``)."""

from __future__ import annotations

from . import schema, visibility


def link_sets(hub, me: dict, rt, rec: dict, ref: str, beneath=frozenset(), reach=None) -> tuple[list[str], dict[str, dict]]:
    """What the Linked tab is made of, without reading a record or asking what may be unlinked: the records this
    one holds (``Contains``: what it owns or has as its parent) and every other record linked to or from it, each once,
    with the link's own names (the field that holds it, "Referred by"; or, from the other side, the link's words
    for it) and the hand links into this record that have an Unlink to offer (to be asked ``may_unlink``). The
    tab's count and its panel are both made of this, so they agree. ``beneath``: the records the page lists as under
    this one (``under_section``), which are not said again here for that; one linked in another way too is, by that."""
    structural = {f["name"] for f in (rt.field(rt.owner["field"]) if rt.owner else None, rt.field(rt.parent) if rt.parent else None)
                  if f}  # the fields that put it somewhere: named only when nothing else links the two
    rows: dict[str, dict] = {}   # the record -> its link names, and the hand links it may have an Unlink for

    def row(to):
        return rows.setdefault(to, {"names": [], "hand": [], "weak": []})

    def name(to, words, weak=False):
        r = row(to)
        (r["weak"] if weak else r["names"]).append(words)

    for f in rt.references:   # each named the way the reader knows it: the field that holds it, never its key or rel
        for v in schema.get(rec, f["path"]):
            for item in (v if isinstance(v, list) else [v]):
                to = schema.ref_of(item)
                if to:
                    name(to, f.get("label") or schema.human(f["name"]), weak=f["name"] in structural)
    for rel, to in hub.mention_links(rt, rec):
        name(to, schema.human(rel))
    for rel, tos in hub.hand_links(me, ref).items():   # the links made by hand, in the link's own words
        x = rt.link(rel) or {}
        for to in tos:
            name(to, x.get("label") or schema.human(rel))
    contains: list[str] = []
    for x in hub.linked(me, ref):
        src = x["ref"]
        if src == ref:
            continue   # a record is never offered as a link to itself
        srt = hub.record_type(src.split("/", 1)[0])
        link = (srt.link(x["rel"]) if srt else None) or {}
        rel_of = lambda fname: (srt.field(fname) or {}).get("rel") or fname
        holds = srt is not None and ((bool(srt.parent) and x["rel"] == rel_of(srt.parent))
                                     or (bool(srt.owner) and x["rel"] == rel_of(srt.owner["field"])))
        if holds:
            if src not in contains and src not in beneath:
                contains.append(src)
            continue
        name(src, "copy" if x["rel"] == schema.COPIED_FROM and srt and srt.base_field(x["rel"]) else (link.get("back") or schema.human(x["rel"])).lower())
        if x.get("hand") and srt:   # an Unlink is offered only where the hub would do it (``may_unlink``, asked when drawn)
            row(src)["hand"].append((x["rel"], src, ref, link.get("label") or (link.get("back") or x["rel"]).lower()))
    shut = visibility.shut_to(hub, me, reach or hub.reach(me))   # one they may not open is not named here, nor counted
    shut.ahead(rows)
    return contains, {to: r for to, r in rows.items() if not shut(to)}
