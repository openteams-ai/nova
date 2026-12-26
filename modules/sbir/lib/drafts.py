"""The model-free review: ``STANDINS["openteams-sbir-review"]``, and the reading that comes before it and before the fill's
(``STANDINS["research:openteams-sbir-review"]``, ``["research:openteams-sbir-fill"]``), so the tests run with no model. The
review works through each topic by itself (the step's ``in_parts``): the reading stand-in searches the controlled documents in force for the
topic and keeps each part of its assessment in the scratchpad, from the words the topic and the best document share, and the review stand-in writes
the headline, the summary and the ranking from the sections: a plain, honest scripted draft that says it was written without a model, built to pass the same hard rules a model's must.
The fill's own stand-in is ``sbir_fill.fill_standin``. The web researcher's are at the end (``web_standin``, ``web_answer_standin``)."""

import re

STOP = set("""about above after again against allow also another around because before being between both cannot could
during each every first from further have having into itself might more most must other over phase project projects provide
proposals proposal submission submissions research should since some such than that their them then there these they this those through under until
using very what when where which while will with within without would your invented sample demo client clients company
pages topic topics agency text laboratory laboratories release content small builds tests written later early""".split())
TOPIC = re.compile(r"^TOPIC (.+?): (.*)$", re.M)
STRONG, POSSIBLE = 9, 4   # words shared with the best page: from these a topic reads as a strong or a possible fit
LINK = re.compile(r"^Link: (\S+)", re.M)


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z][a-z\-]{4,}", str(text or "").lower()) if w not in STOP}


def _topics(ctx) -> list[dict]:
    """The topics the step was shown (a batch's, or a submission's one): number, title, and the words of the block that follows its heading."""
    shown = ((ctx.get("context") or {}).get("provider:openteams-sbir-batch") or (ctx.get("context") or {}).get("provider:openteams-sbir-topic") or {})
    text = shown.get("topics") or shown.get("topic") or ""
    text = "\n".join(str(e.get("text") or "") for e in text if isinstance(e, dict)) if isinstance(text, list) else str(text)
    el = (ctx.get("context") or {}).get("element")   # a topic of the month's review, worked on by itself (the step's in_parts)
    if isinstance(el, dict) and el.get("text"):
        text = str(el["text"])
    marks = list(TOPIC.finditer(text))
    out = []
    for i, m in enumerate(marks):
        block = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        link = LINK.search(block)
        out.append({"number": m.group(1).strip(), "title": m.group(2).strip(), "text": f"{m.group(2)} {block}",
                    "link": link.group(1) if link else ""})
    return out


def _score(topic: dict, docs: list[dict]) -> tuple[int, dict | None, list[str]]:
    mine = _words(topic["text"])
    best, shared, hit = 0, [], None
    for d in docs:
        common = sorted(mine & _words(d.get("text")))
        if len(common) > best:
            best, shared, hit = len(common), common, d
    return best, hit, shared


DOC_HEAD = re.compile(r"^Document: ((?:\[\[[^\[\]]+\]\](?: / )?)+) (.*)$", re.M)
DOC_KEY = re.compile(r"\[\[([A-Z][A-Z0-9]*-\d+)\]\]")


def _documents(ctx) -> list[dict]:
    """The controlled documents the step found (``sources:results`` in its context, as the runner put them), each once, in the
    order they came: ``{"key", "title", "text"}``, its text what the tools showed of it (the passages of every call)."""
    got = (ctx.get("context") or {}).get("sources:results") or []
    out: dict[str, dict] = {}
    for r in got:
        if not isinstance(r, dict) or r.get("error") or r.get("tool") not in ("sources_search", "sources_read"):
            continue
        text = str(r.get("text") or "")
        marks = list(DOC_HEAD.finditer(text))
        for i, m in enumerate(marks):
            keys = DOC_KEY.findall(m.group(1))
            if not keys:
                continue
            block = text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
            d = out.setdefault(keys[0], {"key": keys[0], "title": m.group(2).strip(), "text": ""})
            d["text"] += "\n" + block
    return list(out.values())


def _scripted_parts(topic: dict, docs: list[dict]) -> dict[str, str]:
    """The parts of one topic's assessment, scripted (the model-free analyst's own words, from the words the topic and the best document
    share): the notes of the review step's ``in_parts``."""
    n, page, shared = _score(topic, docs)
    fit = "strong" if n >= STRONG else "possible" if n >= POSSIBLE else "weak"
    body = topic["text"].split("Description: ", 1)[-1]
    cut = "(cut:" in topic["text"]
    risks = sorted({w for w in ("clearance", "partner", "restricted", "export-controlled") if w in topic["text"].lower()})
    award = re.search(r"\$[\d,]+(?:\.\d+)?(?:[ -]?[kKmM]\b)?", topic["text"])
    why = (f"the topic and the document {page.get('title')} share {n} key words ({', '.join(shared[:6])})." if page and n
           else "none of the company's documents shows work like this.")
    return {
        "asks": f"{topic['title']}. {' '.join(body.split())[:300]}",
        "matches": ((f"[[{page['key']}]] {page.get('title')}: {n} key words in common ({', '.join(shared[:6])})." if n >= POSSIBLE else
                     f"The closest is [[{page['key']}]] {page.get('title')}, with {n} key words in common: too few to show work like this.")
                    if page and n else "None found: no controlled document in force shows work like this."),
        "angle": (f"Build on {page.get('title')}, which the topic's words match." if page and n >= POSSIBLE
                  else "None to take from the company's documents: they show nothing that fits."),
        "missing": ("Written without a model (the stand-in): the fit counts shared words and reads no further."
                    + (" The topic's text was cut, so what it asks for may be incomplete." if cut else "")),
        "rules_out": (f"The topic's text mentions {', '.join(risks)}." if risks else "The topic's text says nothing of the kind."),
        "award": (f"The topic names {award.group(0)}." if award else "The topic does not state the award or the time left."),
        "fit": fit, "recommend": "yes" if fit == "strong" else "no", "reason": why[0].upper() + why[1:]}


def _research_part(ctx):
    """The stand-in's work on one topic of the review (an element of the step's ``in_parts``): one search of the controlled documents for
    the topic's title, then each part of the topic's section still missing written into the scratchpad, then done."""
    topics = _topics(ctx)
    if not topics:
        return {"text": "There is no topic here to assess."}
    topic, tools, results = topics[0], ctx.get("tools") or [], [r for r in ctx.get("results") or [] if isinstance(r, dict)]
    if "sources_search" in tools and not any(r.get("tool") == "sources_search" for r in results):
        return {"calls": [{"name": "sources_search", "args": {"query": f"{topic['title']} past performance capability"[:200]}}]}
    key = ctx["part"]["key"]
    wrote = {(r.get("args") or {}).get("part") for r in results if r.get("tool") == "scratch_write" and not r.get("error")}
    todo = [n for n in ctx["part"].get("missing") or [] if n not in wrote]
    if not todo:
        return {"text": "I have written what I found for this topic."}
    parts = _scripted_parts(topic, _documents({"context": {"sources:results": results}}))
    return {"calls": [{"name": "scratch_write", "args": {"section": key, "part": n, "text": parts[n]}} for n in todo if n in parts]}


PART = re.compile(r"\[part (\w+), [\d,]+ characters\]\n(.*?)(?=\n\n\[part \w+, [\d,]+ characters\]\n|\Z)", re.S)


def _kept_sections(ctx) -> list[dict]:
    """What the last prompt of the review is given of each topic (``parts:sections``): ``{"topic", "parts": {note: words}}``."""
    out = []
    for sec in (ctx.get("context") or {}).get("parts:sections") or []:
        text = str(sec.get("text") or "")
        name = str(sec.get("section") or "")
        out.append({"topic": name[len("redo: "):] if name.startswith("redo: ") else name, "parts": {m.group(1): m.group(2).strip() for m in PART.finditer(text)}})
    return out


def research_standin(ctx):
    """The stand-in's reading before it drafts: one search of the controlled documents for the company's capability and past
    performance, and one for each of the first few topics' titles, then done (the model-free analyst's own use of ``sources_search``, for the review and for the fill)."""
    if ctx.get("part"):
        return _research_part(ctx)
    rounds = [r for r in ctx.get("rounds") or [] if r.get("role") == "results"]
    if "sources_search" in (ctx.get("tools") or []) and not rounds:
        queries = ["capability statement past performance past proposals"] + [t["title"] for t in _topics(ctx)[:4] if t["title"]]
        return {"calls": [{"name": "sources_search", "args": {"query": q[:200]}} for q in queries]}
    return {"text": "I have read what the documents say."}


def review_standin(ctx):
    """The review's last prompt, scripted (the topics themselves were worked through by :func:`research_standin`): the headline, the summary of the month and the ranking of the topics the analyst
    recommended (``yes``, strongest first), from the sections it kept (the topics' own sections are Nova's to write)."""
    kept, lost = _kept_sections(ctx), (ctx.get("context") or {}).get("parts:not_assessed") or []
    if not kept and not lost:
        return {"answer": {}, "escalate": True, "reason": "no topics were shown, so there is nothing to review"}
    rank = {"strong": 0, "possible": 1, "weak": 2}
    fits = {k["topic"]: (re.match(r"\W*(\w+)", k["parts"].get("fit", "")) or [None, ""])[1].lower() for k in kept}
    strong = sorted((k["topic"] for k in kept if fits[k["topic"]] == "strong"), key=lambda t: t)
    cited = any("[[" in k["parts"].get("matches", "") for k in kept)
    ranking = "\n".join(f"{i}. {t}: {_first(next(k for k in kept if k['topic'] == t)['parts'].get('reason', ''))}" for i, t in enumerate(
        sorted((k["topic"] for k in kept if fits[k["topic"]] in rank and k["parts"].get("recommend", "").lower().startswith("yes")),
               key=lambda t: (rank[fits[t]], t)), 1))
    body = (f"This month holds {len(kept) + len(lost)} new topic(s); {len(kept)} were assessed one at a time and {len(strong)} fit the "
            f"company's own documents strongly{': ' + ', '.join(strong) if strong else ''}.\n\n## Ranking\n\n"
            + (ranking if ranking else "None of the topics is a strong fit this month.")
            + ("" if cited else "\n\nNo controlled document in force was found, so nothing here shows what the company has done."))
    gaps = ("Written without a model (the stand-in): the fit counts shared words and reads no further."
            + ("" if cited else " No controlled document in force was found, so nothing shows what the company has done and every topic reads as weak.")
            + (f" Not assessed: {', '.join(str(x.get('key')) for x in lost)}." if lost else ""))
    return {"answer": {"title": f"{len(kept) + len(lost)} new topics, {len(strong)} worth a submission", "body": body, "gaps": gaps},
            "reason": "written from the sections the analyst kept"}


def _first(text: str) -> str:
    return " ".join(str(text).split())[:200]


# ------------------------------------------------------------------------------------------------ the web research
QUESTIONS = ("Who holds awards for work like this, and for how much?", "What is the state of the art?", "What speaks against pursuing it?")


def _web_parts(topic: dict, page: str) -> dict[str, str]:
    """The parts of one topic's research, scripted: it says it was written without a model, and cites the one page it opened (none when
    it opened none)."""
    seen = f"See [the page it opened]({page})." if page else "No page was opened."
    said = "Written without a model (the stand-in): it opens the first page a search gives and reads no further."
    return {
        "questions": "\n".join(f"- [{'x' if page else '-'}] {q}" + ("" if page else " (nothing could be opened)") for q in QUESTIONS),
        "need": f"The agency asks for: {' '.join(topic['title'].split())[:200]}. {seen}",
        "prior_awards": f"None was established. {said}", "state_of_art": f"{said} {seen}",
        "customer": "Not established by the stand-in.",
        "risks": "Nothing was found against it, which says little: one page was read." if page else "Nothing was looked up.",
        "open": "Every question needs a reader: the stand-in weighs nothing.",
        "sources": f"- [The page it opened]({page})" if page else "None: no page was opened."}


def web_standin(ctx):
    """``STANDINS["research:openteams-sbir-research"]``: the researcher's work on one topic with no model. It writes its questions first, searches the
    web for the topic's title when the step gives it a search, opens the first address the search gave, then writes each part
    still missing, citing the page it opened. With no search (a server that has none) it opens nothing."""
    from nova import web_access
    if not ctx.get("part"):
        return {"text": "I have what I kept."}
    topics = _topics(ctx)
    if not topics:
        return {"text": "There is no topic here to research."}
    topic, tools = topics[0], ctx.get("tools") or []
    results = [r for r in ctx.get("results") or [] if isinstance(r, dict)]
    key, missing = ctx["part"]["key"], ctx["part"].get("missing") or []

    def write(n, text):
        return {"name": "scratch_write", "args": {"section": key, "part": n, "text": text}}

    def ran(name):
        return next((r for r in results if r.get("tool") == name), None)
    if not results and "questions" in missing:
        return {"calls": [write("questions", "\n".join(f"- [ ] {q}" for q in QUESTIONS))]}
    if "web_search" in tools and ran("web_search") is None:
        return {"calls": [{"name": "web_search", "args": {"query": topic["title"][:200]}}]}
    found = ran("web_search") or {}
    hits = web_access.addresses(found.get("text")) if found and not found.get("error") else []
    if "web_fetch" in tools and hits and ran("web_fetch") is None:
        return {"calls": [{"name": "web_fetch", "args": {"url": hits[0]}}]}
    parts = _web_parts(topic, hits[0] if hits and ran("web_fetch") and not ran("web_fetch").get("error") else "")
    wrote = {(r.get("args") or {}).get("part") for r in results if r.get("tool") == "scratch_write" and not r.get("error")}
    todo = [n for n in missing if n != "questions" and n not in wrote]
    if not todo:
        return {"text": "I have written what I found for this topic."}
    return {"calls": [write(n, parts[n]) for n in ["questions", *todo] if n in parts]}


def web_answer_standin(ctx):
    """``STANDINS["openteams-sbir-research"]``: the researcher's last answer, scripted: how many topics it worked through, and that nothing was
    weighed."""
    got = ctx.get("context") or {}
    kept, lost = got.get("parts:sections") or [], got.get("parts:not_assessed") or []
    if not kept and not lost:
        return {"answer": {}, "escalate": True, "reason": "no topics were shown, so there is nothing to research"}
    return {"answer": {"overview": f"{len(kept)} of {len(kept) + len(lost)} topic(s) were looked up on the web, each apart from the others.",
                       "gaps": "Written without a model (the stand-in): nothing here was weighed."},
            "reason": "written from the sections kept for each topic"}
