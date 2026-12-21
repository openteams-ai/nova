"""The model-free review: ``STANDINS["openteams-sbir-review"]``, and the reading that comes before it and before the fill's
(``STANDINS["research:openteams-sbir-review"]``, ``["research:openteams-sbir-fill"]``), so the tests and a demo run with no model. The
review works through each topic by itself (the step's ``in_parts``): the reading stand-in searches the controlled documents in force for the
topic and keeps each part of its assessment in the scratchpad, from the words the topic and the best document share, and the review stand-in writes
the headline, the summary and the ranking from the sections: a plain, honest scripted draft that says it was written without a model, built to pass the same hard rules a model's must.
The fill's own stand-in is ``sbir_fill.fill_standin``."""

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
        "missing": ("Written without a model (a demo's stand-in): the fit counts shared words and reads no further."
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
    gaps = ("Written without a model (a demo's stand-in): the fit counts shared words and reads no further."
            + ("" if cited else " No controlled document in force was found, so nothing shows what the company has done and every topic reads as weak.")
            + (f" Not assessed: {', '.join(str(x.get('key')) for x in lost)}." if lost else ""))
    return {"answer": {"title": f"{len(kept) + len(lost)} new topics, {len(strong)} worth a submission", "body": body, "gaps": gaps},
            "reason": "written from the sections the analyst kept"}


def _first(text: str) -> str:
    return " ".join(str(text).split())[:200]
