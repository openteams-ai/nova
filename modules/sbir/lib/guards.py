"""The hard rules on what an agent hands in (the monthly review) and on a person's decision on the batch, and the start's
own words. A guard reads and never writes. The review skill's guard (``GUARDS["sbir-review"]``) is given every answer of
every step that names the skill, so it tells the steps apart by the step's id. The fill skill's guard (``GUARDS["sbir-fill"]``)
is ``fill.guard_fill``."""

import re

MAX_BODY = 30000         # characters of a draft
MAX_HEADLINE = 200
MAX_GAPS = 4000
MAX_REASON = 600
ADDRESS = re.compile(r"""\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s<>"'\[\]`]+""")
LINK_TARGET = re.compile(r"\]\(\s*<?([^)\s>]+)")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
IMAGE = re.compile(r"!\[")

# the steps of the workflows that name the skills (their ids are the module's own)
AGENT_REVIEW = ("review", "redo")
DECISIONS = {"load": "loaded", "assign": "accept"}


def _lb():
    """The module\'s own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


def _trim(address: str) -> str:
    a = address
    while a:
        if a[-1] in ".,;:!?*’”":
            a = a[:-1]
        elif a[-1] == ")" and a.count(")") > a.count("("):
            a = a[:-1]
        else:
            break
    return a


def _norm(address) -> str:
    a = str(address or "").strip().split("#", 1)[0]
    m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*://)([^/?]*)(.*)$", a)
    if m:
        a = m.group(1).lower() + m.group(2).lower() + m.group(3)
    return a.rstrip("/")


def _step(ctx) -> str:
    return str(((ctx or {}).get("step") or {}).get("id") or "")


def _record(hub, ctx, rtype: str):
    ref = str(((ctx or {}).get("run") or {}).get("record") or "")
    return (ref, hub.records.read(*ref.split("/", 1))) if ref.startswith(rtype + "/") and hub else (ref, None)


def _text_problems(body: str, allowed: set, pages: list[dict], limit: int, what: str) -> list[str]:
    """The rules on the words of a draft: no picture, no raw HTML, no address the agency did not give and the agent did not open
    (``allowed``), no [[link]] to a document the agent was not shown, and not too long."""
    problems = []
    if len(body) > limit:
        problems.append(f"{what} is {len(body)} characters: keep it under {limit}, with shorter sections and fewer details")
    shown = {_norm(a) for a in allowed}
    for a in dict.fromkeys(_trim(m.group(0)) for m in ADDRESS.finditer(body)):
        if not re.match(r"^https?://[^\s/]+", a, re.I):
            problems.append(f"{what} names {a}, which is not a web address: use only the addresses the topics gave, and those of pages you opened")
        elif _norm(a) not in shown:
            problems.append(f"{what} names {a}, which is not an address the solicitations gave, nor a page you opened: take it "
                            f"out, or say where the reader can look in words")
    for target in dict.fromkeys(LINK_TARGET.findall(body)):
        if not re.match(r"^https?://", target, re.I) and not target.startswith("#"):
            problems.append(f"a link in {what} points to {target!r}: link only to the addresses the topics gave, and to pages you opened")
    held = {x.casefold() for p in pages for x in (p.get("key"), p.get("title")) if x}
    for target in dict.fromkeys(m.strip() for m in DOC_LINK.findall(body)):
        if target.casefold() not in held:
            problems.append(f"{what} cites [[{target}]], which is not one of the controlled documents you found with "
                            f"your tools, or the month's review you were given: cite one only by the key or title it was given with")
    if IMAGE.search(body):
        problems.append(f"{what} has a picture (![...]): leave pictures out")
    if HTML.search(body):
        problems.append(f"{what} has raw HTML (a tag between < and >): write plain markdown")
    return problems


def _pages(ctx) -> list[dict]:
    """What a draft may cite as ``[[...]]``: the controlled documents it was shown a passage of in this step
    (``ctx["sources"]["read"]``, kept by the hub, never by the model), each by its key or its number, and the month's kept review a
    submission's step was given (by its batch's key and title)."""
    got = ((ctx or {}).get("context") or {}).get("provider:sbir-kept-review") or {}
    read = [d for d in (((ctx or {}).get("sources") or {}).get("read") or []) if isinstance(d, dict)]
    own = [d.get("key") or d.get("number") or "" for d in read]   # "as": how the document itself is named, whichever name cited it
    docs = [{"key": own[i], "title": d.get("title") or "", "as": own[i]} for i, d in enumerate(read)]
    docs += [{"key": d["number"], "as": own[i]} for i, d in enumerate(read) if d.get("number")]
    docs += [{"key": got.get("key") or "", "title": got.get("title") or "", "as": got.get("key") or ""}] if got.get("found") else []
    return [d for d in docs if d["key"]]


def shown_names(ctx) -> dict[str, str]:
    """Every name a draft may cite a document by (its key, its number or its title, folded for comparing) and the key the document
    itself goes by: what :func:`_pages` allows, as ``{name: key}``."""
    out: dict[str, str] = {}
    for p in _pages(ctx):
        for name in (p.get("key"), p.get("title")):
            if name:
                out.setdefault(str(name).casefold(), p["as"])
    return out


# ------------------------------------------------------------------------------------------------------------ review
def assessment_lines(value) -> list[str]:
    if isinstance(value, str):
        value = value.splitlines()
    return [str(v).strip() for v in value or [] if str(v or "").strip()]


def review_draft(values, ctx, hub) -> list[str]:
    """What the analyst hands in for a batch: a headline and text, one assessment line for each topic of the batch (and for no
    other), no address the solicitations did not give, no page cited that it was not shown, no picture or HTML."""
    title, body, gaps = (str(values.get(k) or "") for k in ("title", "body", "gaps"))
    problems = []
    if not title.strip():
        problems.append("give the review a headline: one line saying what the month holds")
    elif "\n" in title.strip() or len(title.strip()) > MAX_HEADLINE:
        problems.append(f"the headline is one line of at most {MAX_HEADLINE} characters")
    if not body.strip():
        problems.append("write the review: body is empty")
    if len(gaps) > MAX_GAPS:
        problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
    _, batch = _record(hub, ctx, "SbirBatch")
    if batch is None:
        return problems
    agent = (ctx.get("by") or {}).get("kind") == "agent"
    run = hub.engine.run(ctx["run"]["id"]) if agent and (ctx.get("run") or {}).get("id") else None
    opened = {a for got in (hub.engine.web_opened(run, _step(ctx)) if run else []) for a in (got.get("url"), got.get("final")) if a}
    allowed = _lb().collect.snapshot_addresses(hub, batch) | opened   # what the agencies gave, and the pages this step opened
    problems += _text_problems(title, allowed, _pages(ctx), MAX_BODY, "the headline")
    rows = batch.get("topics") or []
    ids = _lb().source.row_ids(rows)   # a topic's number, or SOLICITATION/TOPIC where two rows share a number
    shown = (((ctx.get("context") or {}).get("provider:sbir-batch") or {}).get("shown"))
    wanted = [i for i in ids if shown is None or i in shown]   # what the agent was shown: it assesses these, and no others
    seen: dict = {}
    # an agent that worked through the topics in parts kept each topic's assessment in its scratchpad (the runner asked for every part
    # of it, and Nova writes the sections and fills the rows from them): its answer is the headline, the summary and the ranking alone; a
    # person who does the step writes the lines
    in_parts = bool((ctx.get("step") or {}).get("in_parts")) and agent
    if in_parts and run:   # said once: whatever is still wrong then is taken out when Nova writes the document (pages.scratch_sections)
        from nova.fields import ONCE
        sections = _lb().pages.scratch_sections(hub, run, batch, ids, at=_step(ctx))
        gone, lost = ([(sec["topic"], n, x) for sec in sections for n, x in sec[what]] for what in ("gone", "lost"))
        problems += [ONCE + (f"your notes on {topic} (matches) name {a}: matches is for the company's documents alone, so Nova takes the address out"
                             if n == "matches" else
                             f"your notes on {topic} ({n}) name {a}, which the topics did not give and you did not open: Nova takes the address out "
                             f"and writes there that a source could not be confirmed. Say in gaps which statement this leaves without a source")
                     for topic, n, a in gone[:20]]
        problems += [ONCE + f"your notes on {topic} ({n}) cite [[{d}]], which you were not shown: Nova takes it out and writes there that a "
                     f"document could not be confirmed, so rest nothing in your answer on it" for topic, n, d in lost[:20]]
    for line in ([] if in_parts else assessment_lines(values.get("assessments"))):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 4:
            problems.append(f"the assessment {line[:60]!r} is not TOPIC | strong, possible or weak | yes or no | the reason")
            continue
        number, fit, pursue, reason = parts[0], parts[1].casefold(), parts[2].casefold(), " | ".join(parts[3:]).strip()
        match = next((w for w in wanted if w.casefold() == number.casefold()), None)
        if match is None and any(i.casefold() == number.casefold() for i in ids):
            problems.append(f"the assessment names the topic {number[:60]!r}, which was not shown to you (its text did not fit): "
                            f"assess only the topics you were shown")
            continue
        if match is None:
            same = [i for i in ids if i.casefold().endswith("/" + number.casefold())]
            problems.append(f"the assessment names the topic {number[:60]!r}, which is not in this batch: assess only the topics you were given"
                            + (f" (name it as one of {', '.join(same[:4])}: the number is used by more than one solicitation)" if same else ""))
            continue
        if fit not in ("strong", "possible", "weak"):
            problems.append(f"the fit for {match} is strong, possible or weak, not {fit[:30]!r}")
        if pursue not in ("yes", "no"):
            problems.append(f"say yes or no to pursuing {match}, not {pursue[:30]!r}")
        if not reason or len(reason) > MAX_REASON:
            problems.append(f"give the reason for {match} in a sentence or two (at most {MAX_REASON} characters)")
        if match in seen:
            problems.append(f"{match} is assessed twice: once each")
        seen[match] = True
    for w in ([] if in_parts else wanted):
        if w not in seen:
            problems.append(f"{w} has no assessment: assess every topic you were shown, once")
    problems += _text_problems("\n".join([body, gaps, *assessment_lines(values.get("assessments"))]),
                               allowed, _pages(ctx), MAX_BODY, "the review")
    return problems


# ----------------------------------------------------------------------------------------- a person's decision
def decision(values, ctx, hub) -> list[str]:
    """The person's answer on a batch: what must hold before it is taken, in words (the edge they chose is ``outcome``): the export
    is readable and holds new topics (``loaded``), and accepting the batch has the topics assigned in the Assignee drop-downs of its Word
    document: the very rules the accept edge's ``sbir.read-assignees`` applies (its params, in the workflow), said before the
    lead's decision is taken. So are two released templates for one agency and phase, in words and with nothing decided. A topic with no
    template is not refused: its submission waits in Template missing."""
    step, outcome = _step(ctx), str(values.get("outcome") or "")
    if hub is None or DECISIONS.get(step) != outcome:
        return []
    ref, batch = _record(hub, ctx, "SbirBatch")
    if batch is None:
        return []
    if outcome == "loaded":
        try:
            _lb().collect.from_export(hub, batch)
        except ValueError as exc:
            return [str(exc)]
        return []
    wf, _ = hub.workflow("sbir-batch")
    read = next((s for s in wf.steps if s.action == "sbir.read-assignees"), None)
    if read is None:
        return []
    wt = _lb().tables
    spec, _ = wt.table_of(hub, batch, read.params.get("field"))
    data = wt.current_file(hub, ref, batch, read.params.get("file") or "file")
    rows, _, said = wt.check_choices(hub, batch, data, spec, read.params)
    if said:
        return [said]
    picked = [r for r in rows if r.get("assignee")]
    by = str((ctx.get("by") or {}).get("id") or "")
    asker = hub.member(by) if by and hub.db.members.get(by) else None   # whom the refusal is for
    if capped := _lb().assign.cap_problems(hub, picked, ref, asker):   # the proposal cap comes first, as the accept step checks it
        return [f"{_lb().assign.NOT_ACCEPTED} {' '.join(capped)} Nothing was made."]
    problems = _lb().assign.conflict_problems(hub, picked, ref, asker)   # two released templates for one agency and phase: the accept step refuses them too
    return [f"{_lb().assign.NOT_ACCEPTED} {' '.join(problems)} Nothing was made."] if problems else []


def guard_review(values, ctx, hub=None):
    """``GUARDS["sbir-review"]``: the agent's review (steps ``review`` and ``redo``), or the person's decisions on the batch."""
    if _step(ctx) in AGENT_REVIEW and "outcome" not in values and hub is not None:
        return review_draft(values, ctx, hub)
    return decision(values, ctx, hub)


# --------------------------------------------------------------------------------------------------------- the start
def start_note(values, ctx, hub=None) -> list[dict]:
    """What the start's form says while the organization has chosen no agency: the batch would hold whatever is open anywhere."""
    if hub is None:
        return []
    try:
        cfg = _lb().config.settings(hub)
    except ValueError:   # ``start_allowed`` says that
        return []
    if cfg["agencies"]:
        return []
    named = " that name one of the words it asks for" if cfg["keywords"] else ""
    return [{"words": f"No agency is chosen yet, so this batch takes the new topics of every agency{named}, up to {cfg['max_topics']}. Add the "
                      "agencies your organization looks at first. The words a topic must name, the programs and the most topics are under Settings.",
             "links": [["/records/Agency/new", "Add an agency"], ["/settings/declared/sbir", "SBIR work, under Settings"]]}]


def start_allowed(values, ctx, hub=None) -> list[str]:
    """The start guard of the batch's workflow: only a settings problem is refused, in words, to everyone. There is no limit of one batch a month: a person's start
    opens the month's next run (the clock's own start does nothing when the month has a batch)."""
    if hub is None:
        return []
    cf = _lb().config
    try:
        cf.settings(hub)
    except ValueError as exc:
        return [str(exc)]
    return []
