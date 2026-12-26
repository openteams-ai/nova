"""The web research between the lead keeping the month's review and assigning its topics: which topics are researched, what the
researcher agent is shown of them, what it wrote put into the batch's Word document, and what of it a submission's fill is given.

The researcher is an agent of its own (``sbir-researcher``) that reads the open web and nothing of the company's. The rule everything
here keeps: what goes INTO its step is only what the agencies published (:func:`provide_topics`): never how a topic was rated, why, which past
work matches, or any other word of the analyst, the lead or the company, and never how the topics were chosen. What comes OUT is
words from outside. They go into the draft batch's Word document as a part of their own, under a note that no person has checked them
(:func:`act_write_research`), and a submission is given its own topic's part as outside evidence about the need, the field and the market,
never as evidence of what the company has done (:func:`brief_of`).

An address reaches the document only when the agent opened it (``Engine.web_opened``): any other is taken out by :func:`clean`, and the
section says a source could not be confirmed. The agent is told of them once first (:func:`guard_research`)."""

import hashlib
import json
import re
import types

STEP = "research"                  # the work item's step in the batch's workflow
GROUP = "sbir-researcher"
PREFIX = "research: "              # the researcher's sections of the item's scratchpad, apart from the analyst's (``redo: `` and the plain ones)
NAME_CAP = 70                      # characters of a topic's name in a section's name (a section's name holds 80)
TOPIC_CAP = 28000                  # characters of one topic shown whole (the step's in_parts.chars, 30000, is above it with the frame)
MAX_TOPICS = 20                    # the step's in_parts.max
BRIEF_CAP = 12000                  # characters of a topic's research shown to a submission's fill, at every chunk
MAX_WORDS = 4000                   # characters of the agent's overview, and of its gaps
HEADING = "Research from the web"
UNCONFIRMED = "(a source could not be confirmed)"
NOTES = {"need": "The need", "prior_awards": "Related awards and who holds them", "state_of_art": "The state of the art",
         "customer": "Who would use it and who would buy it", "risks": "Evidence against pursuing it", "open": "What could not be found",
         "sources": "Sources", "questions": "The questions it set itself"}   # the step's in_parts.notes, in the order the document has them
SOURCE = "research on the web by an agent that read public pages and knows nothing of the company"
BRIEF_MARK = ("This is outside evidence about the need, the field and the market, as an agent found it on public web pages; no person may have "
              "checked it. It is NEVER evidence of what the company has done, can do or holds: an award, a project or a result named here "
              "belongs to whoever the page says, not to the company.")
PICTURE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|!(?=\[)")
AUTOLINK = re.compile(r"<\s*((?:https?://|mailto:)[^\s<>]+)\s*>", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>|<!--|-->")
FENCE = re.compile(r"^[ \t]*(?:```|~~~).*$", re.M)
HEAD = re.compile(r"^[ \t]*#+[ \t]*", re.M)
RECORD_LINK = re.compile(r"\[\[+([^\[\]]*)\]\]+")
LINK = re.compile(r"\[([^\[\]\n]*)\]\(\s*<?([^()\s>]*(?:\([^()\s>]*\)[^()\s>]*)*)>?[^()\n]*\)")
HELD = re.compile("\ue100(\\d+)\ue101")
ESCAPE = re.compile(r"([\\`*_\[\]()#+\-.!|~>{}])")
ESCAPED = re.compile(r"\\([\\`*_\[\]()#+\-.!|~>{}])")
MARKS = str.maketrans({"(": "%28", ")": "%29", "[": "%5B", "]": "%5D", "|": "%7C", "*": "%2A", "`": "%60"})   # in an address, the marks markdown would read
PRIVATE = re.compile("[\ue000-\uf8ff]")   # characters nobody writes: they are used here (and by the Word writer) to hold places


def _lb():
    """The overlay's SBIR scripts by their short names (``config``, ``source``...)."""
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


# ---------------------------------------------------------------------------------------------------- which topics
def section_name(ident: str) -> str:
    """The name of a topic's section in the scratchpad: ``research: `` and the topic's own name (a very long one shortened, and told apart
    by a few letters worked out from the whole of it)."""
    if len(ident) > NAME_CAP:
        ident = f"{ident[:NAME_CAP - 9]}-{hashlib.sha256(ident.encode()).hexdigest()[:8]}"
    return PREFIX + ident


def picked(hub, batch: dict) -> tuple[list[dict], list[str]]:
    """The topics of the kept review worth a closer look, those it rated strong or possible, whose published text the batch holds:
    ``([{"topic": the name the review calls it by, "row", "s": its solicitation, "t": the topic}], [the names of those left out])``, in the
    batch's order. At most :data:`MAX_TOPICS`, the strong ones first. For Nova's own use: the rating goes no further than this."""
    src = _lb().source
    rows = batch.get("topics") or []
    texts = {src.topic_key(s, t): (s, t) for s in _lb().collect.snapshot_of(hub, batch) for t in s.get("solicitation_topics") or []}
    found = []
    for ident, row in zip(src.row_ids(rows), rows):
        text = texts.get((str(row.get("solicitation_number") or ""), str(row.get("topic_number") or "")))
        if row.get("fit") in ("strong", "possible") and text:
            found.append({"topic": ident, "row": row, "s": text[0], "t": text[1]})
    first = sorted(range(len(found)), key=lambda n: (found[n]["row"]["fit"] != "strong", n))[:MAX_TOPICS]
    return [found[n] for n in sorted(first)], [found[n]["topic"] for n in range(len(found)) if n not in first]


def why_not(hub, batch: dict) -> str:
    """Why no topic of the batch is researched on the web, in words; "" when some are. What stands in the way of the agent's reading is
    asked of the tools Nova would give it (``web_access.internet_tools``): with the server's switch off, or no search set up, the work would
    only wait for a person who has nothing to do there."""
    from nova import web_access
    if not picked(hub, batch)[0]:
        return "the review rated no topic strong or possible"
    agents = [m for m in hub.active_holders(GROUP) if m.get("kind") == "agent"]
    if not agents:
        return "the organization has no active agent in the SBIR researcher group"
    if not web_access.server_allows():
        return "this server lets no agent read the web"
    if not any(t["kind"] == "search" for m in agents for t in web_access.internet_tools(hub, m)):
        return "no web search is set up on this server"
    return ""


def act_pick_research(engine, run, step, params, actor):
    """``openteams.sbir-pick-research``: after the lead kept the review, how many topics are to be researched on the web: ``{"topics": n}``. With
    none (:func:`why_not`) the batch goes straight on to its assigning, and a comment on it says that no research was made, and why."""
    hub, ref = engine.hub, str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if batch is None:
        raise ValueError("openteams.sbir-pick-research: the run is about a batch")
    why = why_not(hub, batch)
    if why:
        said = f"No topic was researched on the web: {why}."
        from nova.hub import HubError
        from nova.live import live_of
        try:
            live_of(hub).comment(engine.automation_actor(run), ref, said, run=str(run.get("id") or ""))
        except HubError:   # the batch goes on whatever happens to a comment
            pass
        return {"topics": 0, "summary": said}
    n = len(picked(hub, batch)[0])
    return {"topics": n, "summary": f"{n} topic{'' if n == 1 else 's'} to research on the web."}


def provide_topics(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-research-topics"]``: the topics to research, one element for each (the step says ``in_parts`` over
    ``topics``, keyed by ``section``): ``{"topics": [{"topic", "section", "text"}], "count": n, "shown": [names], "truncated": False}``.

    The text is only what the agency published, from the batch's own copy of it: the topic, its solicitation, agency, dates and
    address, framed as untrusted words. How the review rated a topic, why, what the company has that matches, how the topics were chosen and how
    many were not are never given, in any field: the agent that is given this searches the open web."""
    from nova import web_access
    hub = engine.hub
    _, batch = _lb().providers._batch_of(hub, run)
    out = [{"topic": p["topic"], "section": section_name(p["topic"]),
            "text": web_access.framed(_lb().providers.SOURCE, _lb().providers._topic_text(p["s"], p["t"], TOPIC_CAP, p["topic"]))}
           for p in picked(hub, batch)[0]]
    return {"topics": out, "count": len(out), "shown": [e["topic"] for e in out], "truncated": False}


# ------------------------------------------------------------------------------------------------ addresses it opened
def known(addresses) -> dict[str, str]:
    """Addresses, each by the ways it may be written again, and the address itself."""
    from nova import web_access
    out: dict[str, str] = {}
    for a in addresses:
        for key in web_access.known_addresses(str(a or "")):
            out.setdefault(key, str(a).translate(MARKS))
    return out


def opened_in(engine, run: dict, step: str = STEP) -> dict[str, str]:
    """The addresses the agent working ``step`` of this run opened (:func:`known`): what was asked for and where it led."""
    return known(a for got in engine.web_opened(run, step) for a in (got.get("url"), got.get("final")))


def _found(address: str, opened: dict[str, str]) -> str | None:
    """The opened page an address names, or None."""
    from nova import web_access
    keys = web_access.known_addresses(address)
    return opened.get(next(iter(keys))) if len(keys) == 1 else None


def _names_a_page(word: str) -> bool:
    """Whether a word with no ``https://`` names a page all the same (``www.x.org``, ``x.org/page``, a mail address, a number): a plain
    host name ("SBIR.gov refused to be read") is a name, not a citation."""
    from nova import web_access
    return any(re.search(r"[/?:@\[]", k) or re.fullmatch(r"[\d.]+", k) or "www." in word.casefold() for k in web_access.known_addresses(word))


def clean(text, opened: dict[str, str]) -> tuple[str, list[str]]:
    """The agent's words as the document may hold them, and the addresses taken out of them: ``(words, [address])``.

    A heading mark, a code fence, a picture and a raw HTML tag go (the headings are Nova's own), and a ``[[key]]`` is its words
    alone (the agent knows no record). Its addresses are then :func:`cited`'s to hold."""
    text, before = PRIVATE.sub("", _lb().config.block(text, 100000)), None
    while text != before:   # taking one thing out may put another together
        before = text
        text = ESCAPED.sub(r"\1", text)
        text = RECORD_LINK.sub(r"\1", HTML.sub("", AUTOLINK.sub(r"\1", PICTURE.sub("", HEAD.sub("", FENCE.sub("", text))))))
    return cited(text, opened)


def cited(text: str, opened: dict[str, str], bare_names: bool = True) -> tuple[str, list[str]]:
    """Words with only the addresses in ``opened`` in them, and the addresses taken out: ``(words, [address])``. One that is there stays, as it
    was opened; any other is replaced by :data:`UNCONFIRMED`, a link to one by its words and that. ``bare_names``: a page named with no
    ``https://`` or ``www.`` (``x.org/page``) is held to it too. A ``[[key]]`` is left as it is."""
    guards = _lb().guards
    held: list[str] = []
    gone: list[str] = []

    def hold(words: str) -> str:
        held.append(words)
        return f"\ue100{len(held) - 1}\ue101"

    def bare(m) -> str:
        a = guards._trim(m.group(0))
        at, rest = _found(a, opened), m.group(0)[len(a):]
        if at:
            return hold(at) + rest
        gone.append(a)
        return UNCONFIRMED + rest

    def words_of(t: str) -> str:
        def one(m):
            word = m.group(0)
            core = guards._trim(word.strip("()\"'“”‘’<>,;"))
            if not core or "\ue100" in word or not _names_a_page(core) or not (bare_names or "www." in core.casefold()):
                return word
            at = _found(core, opened)
            if not at:
                gone.append(core)
            return word.replace(core, hold(at) if at else UNCONFIRMED, 1)
        return re.sub(r"\S+", one, guards.ADDRESS.sub(bare, t))

    def link(m) -> str:
        if m.group(2).startswith("#"):
            return m.group(1)
        at = _found(m.group(2), opened)
        label = words_of(m.group(1)).strip()
        if at:
            said = HELD.sub(lambda h: held[int(h.group(1))], label)
            return hold(at if said in ("", at) or UNCONFIRMED in said else f"[{said}]({at})")
        gone.append(m.group(2))
        return f"{label} {UNCONFIRMED}".strip() if UNCONFIRMED not in label else label
    text = guards.DOC_LINK.sub(lambda m: hold(m.group(0)), text)
    text = words_of(LINK.sub(link, text))
    while HELD.search(text):
        text = HELD.sub(lambda h: held[int(h.group(1))], text)
    return text.strip(), list(dict.fromkeys(gone))


def without_addresses(text: str, opened: dict[str, str]) -> str:
    """The words with the addresses in ``opened`` taken out: what is left holds an address only when one is there that is not."""
    guards = _lb().guards
    return guards.ADDRESS.sub(lambda m: m.group(0)[len(guards._trim(m.group(0))):] if _found(guards._trim(m.group(0)), opened) else m.group(0), text)


# ------------------------------------------------------------------------------------------------ what the agent wrote
def sections_of(engine, run: dict, batch: dict, opened: dict[str, str]) -> list[dict]:
    """What the researcher kept for each topic, from its own sections of the item's scratchpad and no other's (their names, and that the
    part was written at this step), cleaned: ``[{"topic", "title", "row", "by": who wrote it, "parts": {note: words}, "gone": [addresses
    taken out, each with the part it stood in]}]`` in the batch's order. A topic with nothing but its questions is not there."""
    from nova import scratch as pad
    item = ((run.get("steps") or {}).get(STEP) or {}).get("item")
    if not item:
        return []
    held = {str(s.get("name") or "").casefold(): s for s in (pad.get(engine.hub, item).get("sections") or {}).values()}
    out = []
    for p in picked(engine.hub, batch)[0]:
        sec = held.get(section_name(p["topic"]).casefold()) or {}
        mine = [x for x in (sec.get("parts") or {}).values() if x.get("step") == STEP and x.get("name") in NOTES]
        parts, gone = {}, []
        for x in mine:
            words, bad = clean(x.get("text"), opened)
            gone += [(x["name"], a) for a in bad]
            if words:
                parts[x["name"]] = words
        if set(parts) - {"questions"}:
            out.append({"topic": p["topic"], "title": _one(p["t"].get("topic_title")), "row": p["row"], "by": mine[-1].get("by") or "",
                        "parts": parts, "gone": gone})
    return out


def _one(text) -> str:
    return " ".join(str(text or "").split())


def guard_research(values, ctx, hub=None) -> list[str]:
    """``GUARDS["openteams-sbir-research"]``: the researcher's answer. Each problem is said once (``fields.ONCE``), so the agent corrects
    what it can and is not kept from finishing: whatever is still wrong then is taken out when Nova writes the document. A person who
    finishes the step in its place is refused nothing."""
    from nova.fields import ONCE
    ctx = ctx or {}
    if hub is None or str((ctx.get("step") or {}).get("id") or "") != STEP or (ctx.get("by") or {}).get("kind") != "agent":
        return []
    guards = _lb().guards
    run = hub.engine.run(ctx["run"]["id"])
    batch = hub.records.read(*str(run["record"]).split("/", 1))
    opened, problems = opened_in(hub.engine, run), []
    if not _one(values.get("overview")):
        problems.append("write the overview: what the research found across the topics, in a few sentences")
    for name, label in (("overview", "the overview"), ("gaps", "gaps")):
        text = str(values.get(name) or "")
        if len(text) > MAX_WORDS:
            problems.append(f"{label} is longer than {MAX_WORDS} characters: say it in a few sentences")
        if guards.IMAGE.search(text) or guards.HTML.search(text):
            problems.append(f"{label} has a picture or an HTML tag: write plain words")
        problems += [f"{label} names {a}, which you did not open: take it out" for a in clean(text, opened)[1]]
    for sec in sections_of(hub.engine, run, batch, opened):
        problems += [f"your notes on {sec['topic']} ({part}) name {a}, which you did not open: Nova takes the address out and writes there that a "
                     f"source could not be confirmed. Say in gaps which finding this leaves without a source" for part, a in sec["gone"]]
    if len(problems) > 20:
        problems = problems[:20] + [f"and {len(problems) - 20} more like these"]
    return [ONCE + p for p in problems]


# ------------------------------------------------------------------------------------------------ into the document
def _escaped(text: str) -> str:
    return ESCAPE.sub(r"\\\1", text)


def for_word(text: str) -> str:
    """Words :func:`cited` gave as the markdown the Word writer reads, each address a link that shows the address itself (its own marks escaped,
    so no part of it reads as emphasis): on paper, and in a submission's brief, which reads the document's words, a source still says
    where it is."""
    def one(m):
        a = m.group("to") or _lb().guards._trim(m.group(0))
        link = f"[{_escaped(a)}]({_escaped(a)})"
        return f"{m.group('words')} ({link})" if m.group("to") else link + m.group(0)[len(a):]
    return re.sub(r"\[(?P<words>[^\[\]\n]*)\]\((?P<to>https?://[^()\s]+)\)|https?://[^\s<>\"'\[\]`]+", one, text)


def _questions(text: str) -> str:
    """The research list as a document says it: each question with how it ended, in words."""
    from nova import settle
    said = {"settled": "answered", "dropped": "left open", "open": "still open"}
    got = settle.items(text)
    return "\n".join(f"- {q['text']} ({said[q['state']]})" for q in got) if got else text


def heading_of(sec: dict) -> str:
    return _one(f"{sec['topic']}: {sec['title']}" if sec.get("title") else sec["topic"])


def _section_text(sec: dict) -> str:
    """One topic's section: its heading, then each part under its own fixed heading in :data:`NOTES`' order, a part the agent did not
    write said so, and how many addresses were taken out."""
    out = f"## {_escaped(heading_of(sec))}"
    if sec["gone"]:
        n = len(sec["gone"])
        out += (f"\n\nNova took {n} address{'' if n == 1 else 'es'} out of this section, which the agent named and had not opened: where one stood, "
                f"it says that a source could not be confirmed.")
    for name, head in NOTES.items():
        words = sec["parts"].get(name) or "The agent did not write this part."
        out += f"\n\n**{head}**\n\n{for_word(_questions(words) if name == 'questions' else words)}"
    return out


def research_text(sections: list[dict], params: dict, opened: dict[str, str], who: str, today: str, missed: list[str]) -> str:
    """The Research part of the batch's Word document. ``who``: the agent that did it."""
    overview, gaps = (clean(str(params.get(k) or "")[:MAX_WORDS], opened)[0] for k in ("overview", "gaps"))
    text = (f"# {HEADING}\n\n**{_escaped(who)} wrote this part on {today} from pages it opened on the web. No person has checked it: open a source "
            f"before you rely on it. The agent was given only what the agencies published and knows nothing of the company, so nothing "
            f"here says what the company has done or can do.**")
    text += f"\n\n{for_word(overview)}" if overview else ""
    text += "".join("\n\n" + _section_text(sec) for sec in sections)
    if missed:
        text += "\n\n## Not researched\n\nThe agent did not get to these topics: " + _escaped(", ".join(missed)) + "."
    return text + (f"\n\n## What it could not establish\n\n{for_word(gaps)}" if gaps else "")


def appended(word, data: bytes, markdown: str, link=None) -> bytes:
    """The Word file with ``markdown`` after everything else in it (before its last page settings); nothing that is there changes."""
    def change(xml, ctx, styles):
        end = xml.rfind("</w:body>")
        at = xml.rfind("<w:sectPr", 0, end)
        if at < 0 or max(xml.rfind("</w:p>", 0, end), xml.rfind("</w:tbl>", 0, end), xml.rfind("</w:sdt>", 0, end)) > at:
            at = end
        return xml[:at] + word.body_xml(markdown, ctx) + xml[at:]
    return word.edit(data, change, link=link)


def act_write_research(engine, run, step, params, actor):
    """``openteams.sbir-write-research``: the unread automation of the edge out of the research (``UNREAD`` in ``sbir_hooks.py``). What the
    researcher kept for each topic goes to the end of the batch's Word document as a part of its own (:data:`HEADING`) while the
    batch is a draft, under a note that an agent which reads the web wrote it and that no person has checked it; the review and the
    topics table with its Assignee drop-downs are not touched, and what people have open in the office editor is saved first. The same
    words are kept on the batch by topic (its ``research`` file). When nothing was researched (the lead went on without it),
    nothing is written."""
    from nova import keep
    hub, pages = engine.hub, _lb().pages
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if batch is None:
        raise ValueError("openteams.sbir-write-research: the run is about a batch")
    opened = opened_in(engine, run)
    sections = sections_of(engine, run, batch, opened)
    by_person = str(params.get("by_kind") or "") == "person"
    if not sections and (by_person or not _one(params.get("overview"))):
        return {"topics": 0, "summary": "Nothing was researched on the web, so nothing was written."}
    batch, data = pages._now_file(hub, ref, batch)
    if data is not None and part_of(_lb().providers._review_blocks(hub, batch)):
        return {"topics": len(sections), "summary": "The research is already in the batch's Word document."}
    author = next((m for m in hub.members("agent") if sections and m["id"] == sections[0]["by"]), None)
    who = _one((author or {}).get("name")) or ("" if by_person else _one(params.get("agent"))) or "the researcher agent"
    done, (topics, over) = {s["topic"] for s in sections}, picked(hub, batch)
    text = research_text(sections, params, opened, who[:1].upper() + who[1:], pages._today(engine),
                         [p["topic"] for p in topics if p["topic"] not in done] + over)
    title, word = _one(batch.get("title")) or "SBIR batch", pages._word(hub)
    data = appended(word, data, text) if data is not None else word.document(f"# {_escaped(title)}\n\n{text}", title=title)
    kept = [{"topic_number": s["row"].get("topic_number") or "", "solicitation_number": s["row"].get("solicitation_number") or "",
             "topic": s["topic"], "heading": heading_of(s), "parts": s["parts"]} for s in sections]
    name = f"sbir-{batch.get('period') or 'month'}{'-' + str(batch['run']) if batch.get('run') else ''}-research.json"
    att = hub.add_file(actor, "SbirBatch", json.dumps(kept, indent=1).encode(), name=name, content_type="application/json")
    pages._put(engine, run, actor, ref, data, title,
               f"What {who} found on the web, added at the end as it wrote it: no person has checked it.", {"research": att})
    if not (((batch.get("meta") or {}).get("kept") or {}).get("outside")):
        keep.mark_kept(hub, ref, by=who, outside=True)
    gone = sum(len(s["gone"]) for s in sections)
    return {"topics": len(sections), "summary": f"Wrote the research on {len(sections)} topic{'' if len(sections) == 1 else 's'} into the batch's Word "
            f"document, under a note that no person has checked it." + (f" {gone} address(es) the agent had not opened were taken out." if gone else "")}


# ------------------------------------------------------------------------------------------------ read back, for a submission
def part_of(blocks: list[dict]) -> tuple[int, int] | None:
    """Where the Research part stands in a document's blocks, ``(first, past the last)``: from the last top-level heading that says
    :data:`HEADING` to the next top-level heading. None when there is none."""
    at = next((n for n in range(len(blocks) - 1, -1, -1) if blocks[n].get("level") == 1 and _one(blocks[n]["text"]).casefold() == HEADING.casefold()), None)
    if at is None:
        return None
    return at, next((n for n in range(at + 1, len(blocks)) if blocks[n].get("level") == 1), len(blocks))


def without(blocks: list[dict]) -> list[dict]:
    """A document's blocks with the Research part left out: the review alone."""
    at = part_of(blocks)
    return blocks[:at[0]] + blocks[at[1]:] if at else blocks


def _kept_briefs(hub, batch: dict) -> list[dict]:
    att = batch.get("research") if isinstance(batch.get("research"), dict) else None
    got = hub.db.get_file(att["blob"]) if att and att.get("blob") else None
    try:
        data = json.loads(got[0].decode("utf-8")) if got else []
    except ValueError:
        return []
    return [b for b in data if isinstance(b, dict)] if isinstance(data, list) else []


def brief_of(hub, batch: dict, blocks: list[dict], number: str, solicitation: str) -> str:
    """The research on one topic, for its submission, framed and marked as outside evidence (:data:`BRIEF_MARK`): "" when it was not
    researched. The topic is found by its number and its solicitation's in what the batch kept; its words are those of its section of the
    batch's Word document as they are now, so what the lead corrected or took out holds (a section that is gone gives nothing); of a document that
    cannot be read, those the batch kept. Never another topic's, and without the questions the agent set itself."""
    from nova import web_access
    fold = lambda v: _one(v).casefold()   # noqa: E731
    mine = [b for b in _kept_briefs(hub, batch) if fold(b.get("topic_number")) == fold(number)
            and (not solicitation or fold(b.get("solicitation_number")) == fold(solicitation))]
    if len(mine) != 1 or not fold(number):
        return ""
    brief = mine[0]
    if blocks:
        at = part_of(blocks)
        inside = blocks[at[0]:at[1]] if at else []
        heads = [n for n, b in enumerate(inside) if b.get("level") == 2]
        start = next((n for n in heads if fold(inside[n]["text"]) == fold(brief.get("heading"))), None)
        if start is None:   # the lead changed the title in the heading: the topic's own name still starts it
            start = next((n for n in heads if fold(inside[n]["text"]).startswith(fold(brief.get("topic")) + ":")), None)
        if start is None:
            return ""
        end = next((n for n in heads if n > start), len(inside))
        end = next((n for n in range(start, end) if fold(inside[n]["text"]) == fold(NOTES["questions"])), end)
        words = _lb().providers._words_of(inside[start:end])
    else:
        parts = brief.get("parts") if isinstance(brief.get("parts"), dict) else {}
        words = "\n\n".join([str(brief.get("heading") or "")] + [f"{NOTES[n]}\n\n{parts[n]}" for n in NOTES if n != "questions" and parts.get(n)])
    return web_access.framed(SOURCE, BRIEF_MARK + "\n\n" + _lb().config.cut_marked(words, BRIEF_CAP))
