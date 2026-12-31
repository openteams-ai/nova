"""Words an agent wrote that a person keeps as a record, and how an agent is given them back.

A workflow that keeps an agent's draft as a page (a research page, a review page) writes it in the person's name, through
the same calls any record is made by, and an agent with internet access still writes nothing. What this module holds:

* ``compose``: the title and the text a kept draft becomes (the title is the draft's heading, else a fallback), with a
  note on where it came from and, when the agent read the web first, a warning.
* ``mark_kept`` and ``framed_for``: the record keeps a mark that its words were an agent's (``meta.kept``: ``by``,
  ``at``, ``outside``), which only the core writes and every later version carries (``Records.update``), and an
  agent that reads such a record is given its ``[keep]`` text (a page's body, when it has no ``[keep]``) framed as
  content to read, not instructions, when the agent had read outside words (``outside``). A person reads the record
  as it is.
"""

from __future__ import annotations

import re

from . import acting, markup, schema, web_access
from .store import utcnow

TITLE_WORDS = 80    # a title made from a first line is cut here (a heading is not cut short of the field's own limit)
HEADING_CUT = 200
CHECK_WORDS = "It read pages on the web, so check what it says before you rely on it."

_HEADING = re.compile(r"^#[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
# What an agent says to the person before the answer proper ("Here is the plan:", "I did not search Nova for this"): a
# short lead-in before a heading that opens like this is the agent talking to the person, not part of the page.
_LEAD_IN = re.compile(
    r"^(?:here(?:'s|\u2019s| is| are)\b|sure\b|certainly\b|of course\b|okay\b|ok\b|absolutely\b|great\b|below\b"
    r"|based on (?:my|what|the)\b|i (?:did not|didn't|have not|haven't|could not|couldn't|cannot|can't|searched|looked|"
    r"checked|found|wrote|read|used|put together|drafted|made|have|had)\b|i(?:'ve|\u2019ve|'ll|\u2019ll|'m|\u2019m)\b)",
    re.I)
LEAD_IN_CHARS = 400  # a lead-in longer than this is content, whatever it says


# --------------------------------------------------------------------------------------------------------- compose
def compose(text: str, *, agent_name: str, date: str, outside: bool, sources, how: str | None = None,
            fallback: str | None = None) -> tuple[str, str]:
    """``(title, body)`` for a kept answer. The title is the first ``# Heading`` line (taken out of the body, with a
    short lead-in before it: "Here is the plan:", "I did not search Nova for this"), else ``fallback`` (the
    question that led to the answer) shortened at a word, else the first line that is
    not filler ("Here is...", "Sure...") without its marks, cut at a word at 80 characters. The body starts with a
    quoted note, "Kept from a conversation with <agent> on <date>." and, when the agent read the web, that it should be checked. ``how``: the note's own
    words, whole, where the answer was not kept from a conversation (a draft an agent made for a person to keep says
    who drafted it, when and who kept it). A ``## Sources`` section follows, only for
    sources the text does not already hold. Pure: the same words in, the same words out."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")
    title, at, fenced = "", None, False
    for i, ln in enumerate(lines):
        if _FENCE.match(ln):
            fenced = not fenced
        elif not fenced and (m := _HEADING.match(ln)):
            title, at = " ".join(m.group(1).split())[:HEADING_CUT], i
            break
    if at is not None:
        lead = "\n".join(lines[:at]).strip()
        lines = ([] if _is_lead_in(lead) else lines[:at]) + lines[at + 1:]
    rest = "\n".join(lines).strip()
    if not title:
        title = _short(markup.plain(str(fallback or ""), 100_000)) if fallback else ""
        fenced = False
        for ln in rest.split("\n") if not title else ():
            if _FENCE.match(ln):
                fenced = not fenced
            elif not fenced and (said := _short(markup.plain(ln, 100_000))) and not _LEAD_IN.match(said):
                title = said
                break
        title = title or "Kept answer"
    note = " ".join(str(how).split()) if how and str(how).strip() \
        else f"Kept from a conversation with {' '.join(str(agent_name).split())} on {date}."
    if outside:
        note += " " + CHECK_WORDS
    body = f"> {note}\n\n{rest}" if rest else f"> {note}"
    held = str(text or "").casefold()
    missing = [s for s in dict.fromkeys(str(s) for s in sources or ()) if s and s.casefold() not in held]
    if missing:
        body += "\n\n## Sources\n\n" + "\n".join(f"- {_source(s)}" for s in missing)
    return title, body


def _is_lead_in(text: str) -> bool:
    """Whether the words before a heading are only the agent talking to the person: short, and every paragraph of them
    opens the way a reply does. Anything else is the page's own."""
    if not text or len(text) > LEAD_IN_CHARS or re.search(r"^\s*(```|~~~)", text, re.M):
        return False
    return all(_LEAD_IN.match(" ".join(p.split())) for p in re.split(r"\n\s*\n", text) if p.strip())


_STOP = " \t.,;:!?-\u2013\u2014\u2026(\"'\u201c\u2018"


def _short(line: str) -> str:
    """A title from a line of words (marks already taken out): its first sentence when that fits ``TITLE_WORDS``, else the
    line cut at a word; never ending mid-word or on a stop or a dash."""
    line = " ".join(line.split())
    sentence = re.match(r"(.+?[.!?])(?:\s|$)", line)
    if sentence and len(sentence.group(1)) <= TITLE_WORDS:
        line = sentence.group(1)
    elif len(line) > TITLE_WORDS:
        cut = line[:TITLE_WORDS + 1]
        line = cut[:TITLE_WORDS] if cut.endswith(" ") else cut.rpartition(" ")[0] or cut[:TITLE_WORDS]
    return line.rstrip(_STOP)


def _source(s: str) -> str:
    """One source as a list item: an http or https address as a link (its host, and its path when it has one, as the
    words), anything else as it is. The address is percent-encoded where the link syntax would break; marks are left out of the
    words."""
    from urllib.parse import urlsplit
    if not re.fullmatch(r"https?://[^\s]+", s, re.I):
        return s
    try:
        parts = urlsplit(s)
        host = parts.hostname
    except ValueError:
        return s
    if not host:
        return s
    where = host + (parts.path if parts.path not in ("", "/") else "")
    where = where if len(where) <= 60 else where[:59] + "\u2026"
    words = re.sub(r"[\[\]*`~<>|\\]", "", where)  # the renderer has no backslash escape: marks are left out
    url = re.sub(r"[()\"'<>\\\s]", lambda m: "%{:02X}".format(ord(m.group())), s)
    return f"[{words}]({url})"


def mark_kept(hub, ref: str, *, by: str, outside: bool, fetched: bool = False) -> bool:
    """Mark the record ``ref`` as made of an agent's kept words: ``meta.kept = {by, at, outside}``. Called by the core
    only, with what Nova worked out (``outside``: the agent read outside words first), never from a form, a tool, a
    model's words or a write's data: ``meta`` is no one's to write. A store that keeps no mark is
    left as it is. No new version: the words are the same. ``fetched``: an action wrote it that fetches from the internet (``by``: its
    title, ``nova/fetches.py``), so every text of it is framed."""
    store = getattr(hub.records, "mark_kept", None)
    if store is None:
        return False
    rtype, rid = ref.split("/", 1)
    return store(rtype, rid, {"by": str(by or "")[:80], "at": utcnow(), "outside": bool(outside),
                              **({"fetched": True} if fetched else {}), **({"model": True} if acting.current() else {})})


# --------------------------------------------------------------------------------------------------------- framed
def _outside_mark(member: dict, mark) -> dict | None:
    """The mark when a model reads for ``member`` (an agent, or a model acting for a person) and it says the words were
    written after outside ones were read."""
    return mark if acting.reads_as_model(member) and isinstance(mark, dict) and mark.get("outside") else None


def _frame(mark: dict, text: str) -> str:
    by = " ".join(str(mark.get("by") or "an agent").split())[:80]
    if mark.get("fetched"):
        return web_access.framed(f"written by the action {by}, which fetches from the web", text)
    if mark.get("model"):
        return web_access.framed(f"written by a model acting for {by}", text)
    return web_access.framed(f"kept from {by}'s answer, written after it read the web", text)


def framed_for(hub, member: dict, rec: dict, mark: dict | None = None) -> dict:
    """``rec`` as ``member`` is given it to read: for an agent, a record marked as an agent's kept words written after
    it read outside words (``meta.kept.outside``) has its ``[keep]`` text framed as content to read, as the web's own
    words are (``web_access.framed``), whatever a person has done to the note in its body. A person, a record with no
    mark and a record kept from an agent that read nothing outside are returned as they are. It costs a lookup in the
    record already in hand. ``mark``: the mark to go by, for a version of the record, which does not carry it (the
    record's own speaks for every version: it was set after the first was written)."""
    mark = _outside_mark(member, mark if mark is not None else (rec.get("meta") or {}).get("kept"))
    if mark is None:
        return rec
    rt = hub.record_type_for_reading(rec.get("resourceType") or "")
    path = _text_path(rt)
    paths = [path] if path else []
    if (mark.get("model") or mark.get("fetched")) and rt is not None:  # a model writes any field: all of its prose, not only the kept text
        kinds = ("text", "markdown", "string") if mark.get("fetched") else ("text", "markdown")   # (a title a stranger wrote is words too)
        paths += [f["path"] for f in rt.fields if f["type"] in kinds and "*" not in f["path"]]
    if rt is not None and rt.strict and "body" not in rt.top_keys():  # a body a record still holds, its type having dropped it (1.46)
        paths.append("body")
    for p in dict.fromkeys(paths):
        text = schema.first(rec, p)
        if isinstance(text, str) and text:
            rec = schema.put(rec, p, _frame(mark, text))
    return rec


def _text_path(rt) -> str | None:
    """The path of the words of a type's records that are framed for an agent: its ``[keep]`` text; for a type under a
    core base that is a page (``Page``) and keeps nothing from an agent's answer (a workflow keeps its words), the field
    that holds the base's body. None: it has no words to frame."""
    if rt is None:
        return None
    if rt.keep:
        return rt.keep["text"]
    body = (rt.base_map.get("body") or {}).get("fields") if schema.tree_base(rt) else None
    field = rt.field(body[0]) if body else None
    return field["path"] if field and field["type"] == "markdown" else None


def framed_all(hub, member: dict, recs: list[dict]) -> list[dict]:
    if not acting.reads_as_model(member):
        return recs
    return [framed_for(hub, member, r) for r in recs]


def is_framed_for(member: dict, rec: dict) -> bool:
    """Whether ``rec``'s words are framed for ``member`` (an agent, and the record is marked outside)."""
    return _outside_mark(member, (rec.get("meta") or {}).get("kept")) is not None


def framed_words(member: dict, rec: dict, text: str) -> str:
    """Words taken out of ``rec`` (the passage a mention quotes), framed as ``framed_for`` frames its text, for an
    agent and a record marked outside; as they are otherwise."""
    mark = _outside_mark(member, (rec.get("meta") or {}).get("kept"))
    return _frame(mark, text) if mark and text else text


def framed_history(hub, member: dict, ref: str, rows: list[dict]) -> list[dict]:
    """A record's versions (``Hub.record_history``) as ``member`` is given them: for an agent, each version's text framed
    by the record's mark as it stands. One read of the record, for an agent only."""
    if not acting.reads_as_model(member):
        return rows
    cur = hub.records.read(*ref.split("/", 1)) or {}
    mark = _outside_mark(member, (cur.get("meta") or {}).get("kept"))
    if mark is None:
        return rows
    return [{**r, "data": framed_for(hub, member, r["data"], mark=mark)} for r in rows]
