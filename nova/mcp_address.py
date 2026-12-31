"""The addresses a chat is given and gives back (#790). A chat shows a person its answer as it stands, so a path there is nothing
to click: where ``NOVA_PUBLIC_URL`` is set, each address of this Nova leaves whole, and comes back whole or as a path.

Only what Nova itself gives as an address is made whole: the ``link`` of an answer and of the entries named in ``LISTS``, the same
address where the answer's words say it, and the addresses of a read page (``nova/web/page_text.py``). What a record or a
definition holds is left as written, an entry of its own called ``link`` too."""
from __future__ import annotations

import re

from .integrations.tapas import public_url

LISTS = ("proposals", "widgets", "results")  # the lists of an answer whose entries are Nova's own, each with a link of its own
PARTS = ("to_approve",)  # and the parts that are


def base() -> str:
    """This Nova's address, prefix and all, with no slash at the end; "" when it is not set."""
    return public_url().rstrip("/")


def whole(path: str) -> str:
    """``path`` of this Nova with its address in front, when it is one and the address is set; else as it was."""
    return base() + path if base() and path[:1] == "/" and path[1:2] not in ("/", "\\") else path


def path_of(said: str) -> str:
    """What follows this Nova's address when ``said`` begins with it (``/records/Type/id``); else ``said``."""
    at = base()
    return said[len(at):] if at and said.startswith(at + "/") else said


def record_of(said: str) -> str:
    """``Type/id`` when ``said`` is the whole address of a record's page here; else ``said``."""
    path = path_of(said)
    if path == said or not path.startswith("/records/"):
        return said
    return re.split("[?#]", path[len("/records/"):])[0].rstrip("/")


def _links(data: dict, found: set) -> dict:
    out = dict(data)
    link = out.get("link")
    if isinstance(link, str) and whole(link) != link:
        found.add(link)
        out["link"] = whole(link)
    for k in PARTS:
        if isinstance(out.get(k), dict):
            out[k] = _links(out[k], found)
    for k in LISTS:
        if isinstance(out.get(k), list):
            out[k] = [_links(x, found) if isinstance(x, dict) else x for x in out[k]]
    return out


def answered(result: dict) -> dict:
    """A tool's result with its addresses whole."""
    data = result.get("structuredContent")
    if not base() or not isinstance(data, dict):
        return result
    found: set = set()
    data = _links(data, found)
    if not found:
        return result
    # (the longest first; an address is one only where no other goes on from it)
    said = re.compile(r"(?<![\w./:-])(" + "|".join(map(re.escape, sorted(found, key=len, reverse=True))) + r")(?![\w/-]|[.#?]\w)")

    def words(text):
        return said.sub(lambda m: whole(m.group(1)), text) if isinstance(text, str) else text

    if result.get("isError"):
        data = {**data, **{k: words(data[k]) for k in ("reason",) if k in data}}
    return {**result, "structuredContent": data,
            "content": [{**c, "text": words(c.get("text"))} if c.get("type") == "text" else c for c in result["content"]]}
