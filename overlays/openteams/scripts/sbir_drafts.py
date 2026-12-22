"""The model-free review: ``STANDINS["openteams-sbir-review"]``, and the reading that comes before it and before the fill's
(``STANDINS["research:openteams-sbir-review"]``, ``["research:openteams-sbir-fill"]``), so the tests run with no model. The
review is written from what the step was shown (the topics' text) and what its sources tools found (the company's controlled documents in
force) by counting the words a topic and a document share: a plain, honest scripted draft that says it was written without a model, built to pass the same hard rules a model's must.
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
    text = str(shown.get("topics") or shown.get("topic") or "")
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


def research_standin(ctx):
    """The stand-in's reading before it drafts: one search of the controlled documents for the company's capability and past
    performance, and one for each of the first few topics' titles, then done (the model-free analyst's own use of ``sources_search``, for the review and for the fill)."""
    rounds = [r for r in ctx.get("rounds") or [] if r.get("role") == "results"]
    if "sources_search" in (ctx.get("tools") or []) and not rounds:
        queries = ["capability statement past performance past proposals"] + [t["title"] for t in _topics(ctx)[:4] if t["title"]]
        return {"calls": [{"name": "sources_search", "args": {"query": q[:200]}} for q in queries]}
    return {"text": "I have read what the documents say."}


def review_standin(ctx):
    """A review, scripted: each topic's fit from the words it shares with the best of the company's controlled documents the step
    found (strong from nine, possible from four), recommended when strong."""
    topics, docs = _topics(ctx), _documents(ctx)
    if not topics:
        return {"answer": {}, "escalate": True, "reason": "no topics were shown, so there is nothing to review"}
    lines, sections, strong = [], [], []
    for t in topics:
        n, page, shared = _score(t, docs)
        fit = "strong" if n >= STRONG else "possible" if n >= POSSIBLE else "weak"
        cite = f" See [[{page['key']}]]." if page and n >= POSSIBLE else ""
        why = (f"the topic and the document {page.get('title')} share {n} key words ({', '.join(shared[:6])})." if page and n
               else "none of the company's documents shows work like this.")
        lines.append(f"{t['number']} | {fit} | {'yes' if fit == 'strong' else 'no'} | {why[0].upper()}{why[1:]}"[:600])
        if fit == "strong":
            strong.append(t["number"])
        sections.append(f"### {t['number']}: {t['title']}\n\nFit: {fit}. The topic's text and the company's documents: {why}{cite}"
                        + (f"\n\nTopic page: {t['link']}" if t["link"] else ""))
    gaps = ("Written without a model (the stand-in): the fit counts shared words and reads no further."
            + (" No controlled document in force was found, so nothing shows what the company has done and every topic reads as weak." if not docs else ""))
    body = (f"This month holds {len(topics)} new topic(s); {len(strong)} fit the company's own documents strongly"
            f"{': ' + ', '.join(strong) if strong else ''}.\n\n## Topics\n\n" + "\n\n".join(sections)
            + "\n\n## Recommendation\n\n" + (f"Prepare submissions for {', '.join(strong)}." if strong else "None of the topics is a strong fit this month.")
            + (("\n\n## Controlled documents\n\nFound among the controlled documents: "
                + ", ".join(f"[[{d['key']}]]" for d in docs[:3]) + ".") if docs else
               "\n\n## Controlled documents\n\nNone in force was found, so nothing here shows what the company has done."))
    return {"answer": {"title": f"{len(topics)} new topics, {len(strong)} worth a submission", "body": body, "assessments": lines, "gaps": gaps},
            "reason": "written from the words the topics and the documents share"}
