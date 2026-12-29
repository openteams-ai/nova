"""Reading the left panel (#754) in the tests of what is kept in a space: its markup on a page, and every line of it that somebody reaches by
opening one after another (a page draws what is open, and the rest is fetched)."""
from __future__ import annotations

import json
import re
from dataclasses import asdict

from nova.panel import Here


def panel_of(page: str) -> str:
    """The left panel of a page, as it is drawn: from the bar over the spaces to the last of them."""
    side = re.search(r'<aside class="side".*?</aside>', page, re.S)[0]
    return side[side.index('<div class="otree ot-nav ot-panel'):]


def lines(hub, me: dict, here: Here | None = None) -> dict[str, str]:
    """Every line the panel has for ``me`` beside the page ``here``, by its id, with the id of the line it stands under (``""``: none). Each is there once."""
    out: dict[str, str] = {}

    def walk(nodes, up: str) -> None:
        for n in nodes:
            assert n.id not in out, f"{n.id} is under {out[n.id]} and under {up}"
            out[n.id] = up
            inside = n.parts if n.parts is not None else hub.panel_part(me, n.id).parts if n.holds else ()
            for _, rows in inside or ():
                walk(rows, n.id)
    got = hub.panel(me, here)
    walk([*got.spaces, *([got.elsewhere] if got.elsewhere else [])], "")
    return out


def said(hub, me: dict, ref: str) -> str:
    """All that the left panel has for ``me`` beside the page of ``ref``, as text: what is read for it, and every line that opens from it."""
    here = Here(ref=ref)
    return json.dumps([asdict(hub.panel(me, here)), lines(hub, me, here)], sort_keys=True, default=str)


def under(there: dict[str, str], top: str) -> set[str]:
    """The records among ``lines`` that are kept in ``top``, at any depth."""
    def up(x: str):
        while x := there[x]:
            yield x
    return {x for x in there if "#" not in x and x != top and top in up(x)}
