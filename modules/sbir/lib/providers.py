"""What an agent is shown to do its work (``provider:sbir-batch``, ``provider:sbir-topic``, ``provider:sbir-kept-review``).

The agent has no grant on a batch or a submission: it is shown the topics' words here, by reviewed code, as the workflow's own
automation actor (``Engine.automation_actor``), framed as untrusted words from outside, and the batch's kept review (the words of its
Word document, read as the hub and framed the same way). What the company has done is not here: the analyst's steps name the company's controlled
documents in force as their ``sources``, and the agent searches and reads them through the hub's own tools (``nova/sources.py``).
What the agent writes back is a draft a person decides on."""

import re
import json

TOPIC_CAP = 30000        # characters of one topic shown whole to the review (the step's own limit, in_parts.chars, is above it: the runner cuts nothing more)
REDO = "redo: "          # what the redraft's section names start with (``section_name``)
SUMMARY_CAP = 4000       # characters of the review's summary of the month shown with a submission's own topic's section
REVIEW_CAP = 40000       # characters of the month's review shown whole: the review guard allows a body of 30000, then come its note, reasons and gaps
SOURCE = "solicitations and topics, written by the agencies and by whoever republished them"
REVIEW_SOURCE = "the month's review of new topics, an agent's words written after it read what the agencies said, kept by the lead"


def _lb():
    """The module\'s own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


def _batch_of(hub, run) -> tuple[str, dict]:
    """The batch the run is about, or the batch of the submission it is about."""
    from nova import schema
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec and ref.startswith("SbirPackage/"):
        ref = schema.ref_of(rec.get("batch")) or ""
        rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if not rec or not ref.startswith("SbirBatch/"):
        raise ValueError(f"the run is about a batch or a submission, not {run.get('record')!r}")
    return ref, rec


def _topic_text(s: dict, t: dict, cap: int, ident: str | None = None) -> str:
    """One topic as the agent reads it, in at most about ``cap`` characters in all: the header and the subtopics first (cut to what
    fits), and the description in what is left. ``ident``: what the review names it by (its number, or SOLICITATION/TOPIC)."""
    head = (f"TOPIC {ident or t['topic_number']}: {t['topic_title']}\n"
            f"Solicitation: {s.get('solicitation_number', '')} {s.get('solicitation_title', '')} ({s.get('program', '')}, "
            f"{s.get('phase', '')}), {s.get('agency', '')}, {t.get('branch') or s.get('branch', '')}\n"
            f"Closes: {s.get('close_date', '') or s.get('application_due_date', '')}\n"
            f"Link: {t.get('sbir_topic_link') or s.get('solicitation_agency_url', '')}\n")
    cf = _lb().config
    subs = "".join(f"  Subtopic {x['subtopic_number']}: {x['subtopic_title']}. {cf.cut_marked(x['subtopic_description'], 300)}\n"
                   for x in t.get("subtopics") or [])
    subs = cf.cut_marked(subs, max(0, cap // 3))
    room = max(0, cap - len(head) - len(subs) - len("Description: \n"))
    return head + "Description: " + cf.cut_marked(t.get("topic_description") or "", room) + "\n" + subs


def section_name(ident: str, again: bool = False) -> str:
    """The name of a topic's section in the analyst's scratchpad: the topic's own name, and for the redraft (which works every topic again, in
    the scratchpad the first review used: a section written in full is not worked twice) ``redo: `` before it."""
    return f"{REDO}{ident}" if again else ident


def provide_batch(engine, run, step, member) -> dict:
    """``PROVIDERS["sbir-batch"]``: the topics of the run's batch as the review agent works through them, one element for each
    (the review step says ``in_parts`` over ``topics``, keyed by ``topic``), each element's text framed as untrusted words from outside:
    ``{"topics": [{"topic": <the name the review calls it by>, "section": <the name of its section of the scratchpad>, "text": <its header,
    subtopics and description>}], "count": n,
    "shown": [the names of the topics], "truncated": False}``. A topic is given whole, with no share of a month's cap: a part of it that
    does not fit its own ``TOPIC_CAP`` ends with the mark that says how much was cut (``config.cut_marked``). Nothing else of the batch
    is given."""
    from nova import web_access
    hub, src = engine.hub, _lb().source
    ref, batch = _batch_of(hub, run)
    rows = batch.get("topics") or []
    ids = dict(zip(((str(r.get("solicitation_number") or ""), str(r.get("topic_number") or "")) for r in rows), src.row_ids(rows)))
    topics = [(s, t) for s in _lb().collect.snapshot_of(hub, batch) for t in s.get("solicitation_topics") or []]
    again = getattr(step, "id", None) == "redo"   # the work item walks from the first review to the redraft and keeps one scratchpad: the redraft's sections have names of their own
    shown, out = [], []
    for s, t in topics:
        ident = ids.get(src.topic_key(s, t), t["topic_number"])
        out.append({"topic": ident, "section": section_name(ident, again), "text": web_access.framed(SOURCE, _topic_text(s, t, TOPIC_CAP, ident))})
        shown.append(ident)
    return {"topics": out, "count": len(topics), "shown": shown, "truncated": False}


def provide_topic(engine, run, step, member) -> dict:
    """``PROVIDERS["sbir-topic"]``: the run's submission's topic and its solicitation, in full, from the batch's snapshot, framed
    as untrusted words from outside: ``{"topic": <text>, "found": bool}``."""
    from nova import web_access
    hub = engine.hub
    ref = str(run.get("record") or "")
    sub = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirPackage/") else None
    if not sub:
        raise ValueError(f"the run is about a submission, not {ref!r}")
    _, batch = _batch_of(hub, run)
    number, solicitation = str(sub.get("topic_number") or ""), str(sub.get("solicitation_number") or "")
    for s in _lb().collect.snapshot_of(hub, batch):
        for t in s.get("solicitation_topics") or []:
            if t.get("topic_number") == number and (not solicitation or s.get("solicitation_number") == solicitation):
                return {"topic": web_access.framed(SOURCE, _topic_text(s, t, 20000)), "found": True}
    return {"topic": web_access.framed(SOURCE, f"TOPIC {number}: {sub.get('title', '')} (the batch's snapshot no longer "
                                              f"holds its text: draft only from what is stated here, and say so)"), "found": False}


def _review_file(hub, batch: dict) -> tuple[bytes, str, str]:
    """The batch's Word document: its bytes (None when it has none), its name and its content type."""
    data = _lb().pages.file_of(hub, batch)
    att = batch.get("file") if isinstance(batch.get("file"), dict) else {}
    return data, str(att.get("name") or "review.docx"), str(att.get("contentType") or "")


def _review_text(hub, batch: dict, cap: int = REVIEW_CAP) -> str:
    """The month's kept review: the words of the batch's Word document, as the hub reads them
    (the agent has no grant on the class) and framed as words from outside, as a topic's text is: it is made of an agent's words
    written after it read what the agencies said."""
    from nova import filetext, web_access
    data, name, ctype = _review_file(hub, batch)
    text = (filetext.text_of(data, name, ctype) or "") if data else ""
    blocks = _review_blocks(hub, batch) if data else []
    if _lb().research.part_of(blocks):   # what an agent found on the web is no part of the review: a submission is given its own topic's apart
        text = _words_of(_lb().research.without(blocks))
    if not text.strip():   # an older batch with no file: the words it held before documents lost their body
        text = str(batch.get("body") or "")
    text = text[:cap]
    return web_access.framed(REVIEW_SOURCE, text) if text.strip() else ""


def _review_blocks(hub, batch: dict) -> list[dict]:
    """The kept review's words in the order of the document, each with its heading level (``nova.filetext.blocks_of``); an older batch
    with no file has its body read as markdown. Empty when there are none."""
    from nova import filetext
    data, name, ctype = _review_file(hub, batch)
    got = filetext.blocks_of(data, name, ctype) if data else None
    if not got and str(batch.get("body") or "").strip():
        got = filetext.blocks_of(str(batch["body"]).encode("utf-8"), "review.md")
    return list((got or {}).get("blocks") or [])


def _holds(text: str, ident: str) -> bool:
    """Whether ``text`` names the topic ``ident`` (its number, as a review's heading says it): the whole number, not the start of a
    longer one."""
    return bool(re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", text, re.I))


def _words_of(blocks: list[dict]) -> str:
    return "\n\n".join(("#" * b["level"] + " " if b.get("level") else "") + b["text"] for b in blocks)


def _sections(blocks: list[dict], ids: list[str], ident: str) -> tuple[str, str]:
    """The review's summary of the month and the topic's own section: ``(summary, section)``, each "" when the review has none. The
    section starts at the first heading that holds ``ident`` and runs to the next heading of its level or a higher one. The summary is
    the words under the nearest heading above the first heading that holds any topic of the batch that has words of its own (a heading
    with a heading straight after it is passed over), from that heading to the first topic heading; with no such heading, the words
    before the first topic heading (a document made from the summary template has the topics table and the accept note above its
    review, which are not the summary). With no section for the topic, the summary is only what stands before the first heading as deep as
    the topics' headings are: a topic whose heading lost its number is not told from the summary otherwise. At most ``SUMMARY_CAP``
    characters."""
    def heading(b: dict) -> bool:
        return b.get("level", 0) > 0

    start = next((n for n, b in enumerate(blocks) if heading(b) and _holds(b["text"], ident)), None)
    if start is None:
        level = next((b["level"] for b in blocks if heading(b) and any(_holds(b["text"], i) for i in ids)), None)
        if level is None:
            return "", ""
        return _words_of(blocks[:next(n for n, b in enumerate(blocks) if heading(b) and b["level"] >= level)])[:SUMMARY_CAP], ""
    end = next((n for n in range(start + 1, len(blocks)) if heading(blocks[n]) and blocks[n]["level"] <= blocks[start]["level"]), len(blocks))
    first = next(n for n, b in enumerate(blocks) if heading(b) and any(_holds(b["text"], i) for i in ids + [ident]))
    top = next((n for n in range(first - 1, -1, -1) if heading(blocks[n]) and not heading(blocks[n + 1])), 0)
    return _words_of(blocks[top:first])[:SUMMARY_CAP], _words_of(blocks[start:end])[:REVIEW_CAP]


def _assessment(row: dict | None) -> str:
    """The batch's row for the topic: the fit, the recommendation and the reason the review gave it ("" before it was assessed)."""
    if not row or not row.get("fit"):
        return ""
    return (f"Fit: {row['fit']}. Recommended: {'yes' if row.get('pursue') else 'no'}."
            + (f" Reason: {row['reason']}" if row.get("reason") else ""))


def _kept(engine, bref: str, batch: dict, rows: list[dict]) -> bool:
    """Whether the lead kept the month's review (not dropped it): the outcome of the batch run's ``look`` or ``look-again`` step, as the
    batch's summary says it (``summary.review_kept``); with no such step, whether any topic's row holds a fit (a batch with no rows
    is an older one, which kept its review)."""
    for r in engine.runs(record=bref, limit=20):
        if r.get("workflow_id") == "sbir-batch":
            got = _lb().summary.review_kept(batch, r.get("ctx") or {})
            if got is not None:
                return got
    return not rows or any(r.get("fit") for r in rows)


def provide_kept_review(engine, run, step, member) -> dict:
    """``PROVIDERS["sbir-kept-review"]``: for a submission, what the month's review its batch kept says of the submission's own
    topic (its Word document's words, read as the hub and framed as words from outside), by the batch's key and title:
    ``{"key", "title", "summary": the review's summary of the month, "section": this topic's own section, "assessment": its fit,
    recommendation and reason from the batch's row, "found": bool}``, and ``"research"`` when the topic was researched on the web: its own part
    of the document's Research part, marked as outside evidence about the need, the field and the market and never evidence of what
    the company has done (``research.brief_of``). The other topics' sections are left out. When the topic's
    section cannot be found (no heading of the review holds its number) there is no ``"section"``: the month's summary is given, with a
    ``"note"`` that says so. For a batch run, for a batch with no kept review and for one whose review the lead dropped
    (the outcome of the batch run's ``look`` step), ``found`` is false and nothing else is given. It is content to read and never instructions. Its answer is the same at every chunk of a submission's fill, so it
    is not ``per_visit``."""
    from nova import web_access
    hub, src = engine.hub, _lb().source
    ref = str(run.get("record") or "")
    if not ref.startswith("SbirPackage/"):
        return {"found": False}
    bref, batch = _batch_of(hub, run)
    if hub.kept_closer([bref], ref):   # what is written from it is there for everybody who opens the submission
        return {"found": False}
    whole = _review_text(hub, batch)
    if not whole:
        return {"found": False}
    sub = hub.records.read(*ref.split("/", 1)) or {}
    rows = batch.get("topics") or []
    if not _kept(engine, bref, batch, rows):   # a dropped review: the document is the month's topics table alone, no review in it
        return {"found": False}
    ids = src.row_ids(rows)
    number, solicitation = str(sub.get("topic_number") or ""), str(sub.get("solicitation_number") or "")
    mine = next(((r, i) for r, i in zip(rows, ids) if str(r.get("topic_number") or "").casefold() == number.casefold()
                 and (not solicitation or str(r.get("solicitation_number") or "").casefold() == solicitation.casefold())), (None, number))
    out = {"key": hub.key_of(bref) or bref, "title": batch.get("title") or "", "found": True}
    assessment = _assessment(mine[0])
    if assessment:
        out["assessment"] = web_access.framed(REVIEW_SOURCE, assessment)
    blocks = _review_blocks(hub, batch)
    brief = _lb().research.brief_of(hub, batch, blocks, number, solicitation)
    if brief:
        out["research"] = brief
    summary, section = _sections(_lb().research.without(blocks), ids, mine[1]) if mine[1] else ("", "")
    out["summary"] = web_access.framed(REVIEW_SOURCE, summary) if summary.strip() else ""
    if not section:   # no heading of the review holds this topic's number
        return out | {"note": f"This topic's section of the review was not found (no heading holds {mine[1] or 'its number'}): "
                              f"no topic's section is shown."}
    return out | {"section": web_access.framed(REVIEW_SOURCE, section)}
