"""The analyst agent's filling of an SBIR submission, one chunk of one document at a time.

An SBIR submission (``SbirPackage``) is a package of the submission template's documents, with about 350 fields to fill. Each call
to the analyst is shown one chunk of the first document that has fields left (document control's ``dms-next-to-fill`` provider,
which comes from ``package_fields.next_to_fill``: at most 30 fields, or 24,000 characters of form), the topic, the month's kept
review and a digest of what the package already says, and answers each field it was shown as a line ``TAG | value``. A line
``TAG |`` with nothing after the bar says it cannot answer that field from what it was shown.

What it holds: ``guard_fill`` (``GUARDS["openteams-sbir-fill"]``: the hard rules on what the analyst hands in), ``fill_standin``
(``STANDINS["openteams-sbir-fill"]``: the model-free analyst, so the tests and a demo run with no model) and ``act_fill_document``
(``openteams.sbir-fill-document``: the unread automation of the edge out of the analyst's step, ``UNREAD`` in ``sbir_hooks.py``).

A value may cite the documents it was written from in double brackets, as ``[[DOC-12]]``: ``answers_of`` takes the citations out of the
words (no ``[[`` ever reaches a Word file) and ``act_fill_document`` keeps, for each field, those the visit was shown (what the step read
of the company's documents, and the month's kept review), by the key each goes by; the form and the document's history say them
beside the field, or that none was named. One it was not shown is dropped and named in the chunk's comment, never a refusal.

Definitions (dms 66): when the template the package was made from holds a definitions workbook, the form says on each field's line what
goes in it, its example, kind, limit, choices and source, and leaves out the fields the template says a person answers (the analyst
leaves them alone). ``guard_fill`` holds each answer to its field's kind, limit and choices (``field_definitions.value_problems``),
refusing in words that name the tag; a package with no definitions is checked as it always was. ``act_fill_document`` marks a
person's fields ``{REQUIRES INPUT}`` (``fill_document`` with ``mark`` never writes one) and names them in the comment, and, when
no field is left for the analyst and only a person's are, marks them in every draft document, those the loop never reached too.

The action writes only the answers of the chunk it works out again itself, into that one draft document, each unanswered field
marked ``{REQUIRES INPUT}`` in red for a person, the document's history saying the analyst agent filled them; and, when the analyst
named what it could not establish, a comment on the submission, written by the workflow (the analyst agent only answers: Nova
writes what it says). Nothing is made, moved or released by it. A field a person or an
earlier pass filled is never written over. When a chunk is shown and it writes and marks nothing, it raises in words, so the
workflow's ``on_fail`` takes the run to the SME and it never loops; with no chunk left (a template with no fields) it writes nothing
and the run goes on to the SME at once."""

import re

MARK = "{REQUIRES INPUT}"
FIELD_TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|…)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
MAX_FIELD = 4000     # characters of one answer
MAX_SHEET = 1000     # characters of one answer for a workbook's ``fill_`` name
MAX_GAPS = 4000
MAX_LEFT_OUT = 12    # documents named, in the chunk's comment, that the visit was not shown (the rest is a count)
FILLED_BY = "Filled by the analyst agent"
PROVIDER = "provider:dms-next-to-fill"
GUIDANCE = re.compile(r' \u2014 guidance: "(.*)"\s*$')


def _lib(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields


def field_definitions_of(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.field_definitions


def _one(text) -> str:
    return " ".join(str(text or "").split())


def lift(value) -> tuple[str, list[str]]:
    """A value without its citations: ``(the words, [what each [[...]] named])``, in order, once each. The words are on one line,
    with no ``[[`` or ``]]`` left (a stray one is dropped too) and no space left before the punctuation a citation followed.
    What a citation names is the model's text, data to check against what was shown, never a key to trust."""
    text = str(value or "")
    named = list(dict.fromkeys(m.strip() for m in scripts.sbir_guards.DOC_LINK.findall(text) if m.strip()))   # noqa: F821
    words = scripts.sbir_guards.DOC_LINK.sub(" ", text).replace("[[", " ").replace("]]", " ")   # noqa: F821
    return re.sub(r"\s+([.,;:!?])", r"\1", _one(words)), named


def answers_of(raw) -> tuple[list[tuple[str, str, list[str]]], list[str]]:
    """The analyst's ``fields`` (a list of lines, or text of them) as ``([(tag, value, cited)], lines that do not read)``, in order, each
    value on one line and without its ``[[DOC-12]]`` citations (``cited``: what they named, see :func:`lift`). A line is
    ``TAG | value``; a value left empty after the bar is an answer of "cannot say" (kept, as ``""``)."""
    out, bad = [], []
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        text = str(line or "").strip().lstrip("-*").strip()
        if not text:
            continue
        tag, sep, value = text.partition("|")
        tag = tag.strip().strip("`").strip()
        if not sep or not FIELD_TAG.match(tag):
            bad.append(text[:80])
        else:
            out.append((tag, *lift(value)))
    return out, bad


def _placeholder(value: str) -> bool:
    return bool(PLACEHOLDER.match(value) or PLACEHOLDER_IN.search(value))


def _shown(ctx) -> dict:
    return ((ctx or {}).get("context") or {}).get(PROVIDER) or {}


def _guidance_of(shown: dict) -> dict[str, str]:
    """The guidance the form shows for each tag, folded (case and spacing) for comparing: the words after `` \u2014 guidance: "`` up to
    the closing quote at the end of the field's line. A tag whose line has no guidance is left out."""
    out = {}
    for tag in (str(t) for t in shown.get("tags") or []):
        for line in str(shown.get("form") or "").splitlines():
            if line.startswith(f"- {tag}: ") and (m := GUIDANCE.search(line)):
                out[tag] = _one(m.group(1)).casefold()
                break
    return out


def _copies(value: str, guidance: str) -> bool:
    """Whether an answer only copies the field's guidance: it is the guidance, or the guidance was cut short (it ends in an
    ellipsis) and the answer begins with the words that were left. Sharing a few words with it is not copying."""
    value = _one(value).casefold()
    if not guidance or not value:
        return False
    if value == guidance:
        return True
    words = guidance[:-1].rstrip() if guidance.endswith("\u2026") else ""
    return bool(words) and value.startswith(words)


def _definitions(hub, shown: dict) -> dict:
    """The definitions of the fields of the document the chunk is of (dms 66): ``{}`` for no hub, a document that is gone, or a package
    whose template holds no definitions workbook."""
    ref = str(shown.get("document") or "")
    doc = hub.records.read(*ref.split("/", 1)) if hub is not None and "/" in ref else None
    return _lib(hub).definitions_of_document(hub, doc) if doc else {}


def _is_sheet(hub, shown: dict) -> bool:
    """Whether the document the chunk is of is a workbook (its answers are shorter)."""
    ref = str(shown.get("document") or "")
    doc = hub.records.read(*ref.split("/", 1)) if hub is not None and "/" in ref else None
    att = (doc or {}).get("file")
    return bool(isinstance(att, dict) and str(att.get("name") or "").lower().endswith((".xlsx", ".xlsm")))


# ------------------------------------------------------------------------------------------------------------ guard
def guard_fill(values, ctx, hub=None):
    """``GUARDS["openteams-sbir-fill"]``: what the analyst hands in for one chunk (``fields``: one ``TAG | value`` line for each tag
    it was shown, ``provider:dms-next-to-fill``'s ``tags`` in ``ctx["context"]``; ``gaps``). Refused, in words naming the tags: a
    line that does not read, a tag missing, a tag it was not shown, a tag given twice, a placeholder ({REQUIRES INPUT}, TBD, TODO,
    "to be confirmed", [...], or the form's own guidance words: an answer that is a field's guidance, or begins with the words of one that was cut short), an address or HTML, an answer too long (4,000 characters, 1,000 for
    a workbook's ``fill_`` name). A line ``TAG |`` with no value is the way to say it cannot answer, and is allowed. A person's
    decision on the step (``outcome``) has no rule of its own."""
    if "outcome" in (values or {}):
        return []
    shown = _shown(ctx)
    tags = [str(t) for t in shown.get("tags") or []]
    pairs, bad = answers_of(values.get("fields"))
    problems = []
    defs = _definitions(hub, shown)
    lib = _lib(hub) if defs else None
    if bad:
        problems.append("each line of fields is TAG | value, one line for each field, the tag as the form gives it; these do not read: "
                        + "; ".join(bad[:5]))
    seen: dict[str, str] = {}
    twice, unknown = [], []
    for tag, value, _ in pairs:
        if tag in seen:
            twice.append(tag)
        elif tag not in tags:
            unknown.append(tag)
        seen.setdefault(tag, value)
    if twice:
        problems.append("these tags are answered more than once: give each once: " + ", ".join(list(dict.fromkeys(twice))[:10]))
    persons = [u for u in unknown if lib and (d := lib.definition_of(defs, u)) and d["by"] == "person"]   # the template says a person answers it
    unknown = [u for u in unknown if u not in persons]
    if persons:
        problems.append("the template says a person answers these fields, so leave them alone and give no line for them: "
                        + ", ".join(list(dict.fromkeys(persons))[:10]))
    if unknown:
        folded = {t.casefold(): t for t in tags}
        problems.append("these tags were not shown to you: answer only the fields in the form you were given"
                        + "".join(f" ({u} is spelled {folded[u.casefold()]})" for u in unknown if u.casefold() in folded) + ": "
                        + ", ".join(list(dict.fromkeys(unknown))[:10]))
    missing = [t for t in tags if t not in seen]
    if missing:
        problems.append("answer every field you were shown, or leave it empty with TAG | and nothing after the bar; no line for: "
                        + ", ".join(missing[:15]) + (f" and {len(missing) - 15} more" if len(missing) > 15 else ""))
    limit = MAX_SHEET if _is_sheet(hub, shown) else MAX_FIELD
    form = {_one(x).casefold() for x in str(shown.get("form") or "").splitlines() if len(_one(x)) >= 12}
    guidance = _guidance_of(shown)
    placeholders, shown_back, addresses, tagged, long = [], [], [], [], []
    for tag, value in seen.items():
        if not value:
            continue
        if lib and tag in tags and (d := lib.definition_of(defs, tag)) and not _placeholder(value):   # what the template says the field takes (dms 66), naming the tag
            problems += field_definitions_of(hub).value_problems({**d, "tag": tag}, value)
        if _placeholder(value):
            placeholders.append(tag)
        elif value.casefold() in form or _copies(value, guidance.get(tag, "")):
            shown_back.append(tag)
        if ADDRESS.search(value):
            addresses.append(tag)
        if HTML.search(value):
            tagged.append(tag)
        if len(value) > limit:
            long.append(tag)
    if placeholders:
        problems.append("a placeholder is no answer: leave the field empty with TAG | and nothing after the bar instead of "
                        "{REQUIRES INPUT}, TBD, TODO, to be confirmed or [...]: " + ", ".join(placeholders[:10]))
    if shown_back:
        problems.append("these answers only repeat the form's own guidance words: write the answer, or leave it empty: "
                        + ", ".join(shown_back[:10]))
    if addresses:
        problems.append("leave out web addresses (http, www): say where the reader can look in words: " + ", ".join(addresses[:10]))
    if tagged:
        problems.append("leave out HTML (a tag between < and >): write plain words: " + ", ".join(tagged[:10]))
    if long:
        problems.append(f"an answer is at most {limit} characters: shorten " + ", ".join(long[:10]))
    gaps = str(values.get("gaps") or "")
    if len(gaps) > MAX_GAPS:
        problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
    if ADDRESS.search(gaps) or HTML.search(gaps):
        problems.append("gaps holds a web address or HTML: say it in plain words")
    return problems


# --------------------------------------------------------------------------------------------------------- stand-in
DATES = {"start", "begin", "begins", "date", "end", "ends", "on"}   # a tag naming a day is given one
NUMBERS = {"rate": "85", "price": "100000", "cap": "150000", "duration": "12", "fringe": "30", "ga": "10"}   # by a word of the tag
HEAD = re.compile(r"^TOPIC (.+?): (.*)$", re.M)
SOLICITATION = re.compile(r"^Solicitation: (\S+)(?: .*?)? \(([^,()]*), ([^()]*)\), ([^,\n]*)", re.M)
CLOSES = re.compile(r"^Closes: (.+)$", re.M)


def _topic_facts(ctx) -> dict:
    """What the step was shown of the topic (``provider:openteams-sbir-topic``): its number, title, solicitation, program, phase,
    agency and the date it closes, as far as its words say."""
    text = str((((ctx or {}).get("context") or {}).get("provider:openteams-sbir-topic") or {}).get("topic") or "")
    out = {}
    if (m := HEAD.search(text)):
        out["number"], out["title"] = m.group(1).strip(), m.group(2).strip()
    if (m := SOLICITATION.search(text)):
        out["solicitation"], out["program"], out["phase"], out["agency"] = (g.strip() for g in m.groups())
    if (m := CLOSES.search(text)):
        out["closes"] = m.group(1).strip()
    return out


def _words(tag: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", tag.casefold()) if w]


def _answer(tag: str, facts: dict) -> str:
    """The stand-in's answer to one tag: the topic's own value where the tag's words name one, a number where it names a rate,
    price, cap, duration, fringe or G&A, else a short plain sentence naming the field."""
    words = _words(tag)
    has = set(words)
    if "topic" in has and "number" in has and facts.get("number"):
        return facts["number"]
    if "topic" in has and "title" in has and facts.get("title"):
        return facts["title"]
    if "solicitation" in has and facts.get("solicitation"):
        return facts["solicitation"]
    if "agency" in has and facts.get("agency"):
        return facts["agency"]
    if has & {"close", "closes", "closing", "due"} and facts.get("closes"):
        return facts["closes"]
    if "program" in has and "phase" in has and facts.get("program"):
        return f"{facts['program']} {facts.get('phase', '')}".strip()
    if "program" in has and facts.get("program"):
        return facts["program"]
    if "phase" in has and facts.get("phase"):
        return facts["phase"]
    for word, number in NUMBERS.items():
        if word in has:
            return number
    if has & DATES:
        return "2027-02-01"
    name = " ".join(words) or "this field"
    topic = f" for topic {facts['number']}" if facts.get("number") else ""
    return f"This is the company's plain statement of its {name}{topic}, written by the demo's stand-in analyst."


KIND_LINE = re.compile(r' \u2014 kind: ([a-z ]+?)(?= \u2014 |$)')
LIMIT_LINE = re.compile(r' \u2014 limit: (.+?)(?= \u2014 |$)')
CHOICES_LINE = re.compile(r' \u2014 choices: "(.*?)"(?= \u2014 |$)')


def _defined(shown: dict, tag: str, answer: str) -> str:
    """The stand-in's ``answer`` for ``tag`` made to fit what the form's line says of the field (dms 66): a date a day, a number
    within its limit, a choice its first, a text cut to its limit. The line is the one the form gives, so a field with no
    definition is answered as it was."""
    line = next((x for x in str(shown.get("form") or "").splitlines() if x.startswith(f"- {tag}: ")), "")
    kind = (m.group(1) if (m := KIND_LINE.search(line)) else "")
    limit = (m.group(1) if (m := LIMIT_LINE.search(line)) else "")
    if kind == "date":
        return "2027-02-01"
    if kind == "choice" and (m := CHOICES_LINE.search(line)):
        return m.group(1).split(";")[0].strip()
    if kind == "number":
        nums = re.findall(r"-?\d+(?:\.\d+)?", limit)
        low, high = (float(nums[0]), float(nums[1])) if len(nums) == 2 and " to " in limit else (None, None)
        if "at least" in limit and nums:
            low = float(nums[0])
        if "at most" in limit and nums:
            high = float(nums[0])
        value = answer if re.fullmatch(r"\d+(?:\.\d+)?", answer) else "1"
        if low is not None and float(value) < low:
            value = f"{low:g}"
        if high is not None and float(value) > high:
            value = f"{high:g}"
        return value
    if (m := re.fullmatch(r"(\d+) (words|characters)", limit)):
        n = int(m.group(1))
        return " ".join(answer.split()[:n]) if m.group(2) == "words" else answer[:n].rstrip()
    return answer


def fill_standin(ctx):
    """``STANDINS["openteams-sbir-fill"]``: the model-free analyst. It answers every tag it was shown (``provider:dms-next-to-fill``'s
    ``tags``): the topic's own value where the tag names one (its number, title, solicitation, agency, close date, program, phase),
    a number for a rate, price, cap, duration, fringe or G&A, and otherwise a short plain sentence naming the field. It leaves
    nothing empty, so a walk reaches the SME with every field filled; a test that wants the empty case passes its own stand-in.
    ``{"answer": {"fields": [<TAG | value>], "gaps": ""}, "reason": ...}``. When it was shown no field (a template with none, or a
    submission with every field filled), it answers with no lines: the step is done, and the submission goes on to the SME."""
    tags = [str(t) for t in _shown(ctx).get("tags") or []]
    if not tags:
        return {"answer": {"fields": [], "gaps": ""}, "reason": "no fields were shown, so there is nothing to fill"}
    facts = _topic_facts(ctx)
    shown = _shown(ctx)
    return {"answer": {"fields": [f"{t} | {_defined(shown, t, _answer(t, facts))}" for t in tags], "gaps": ""},
            "reason": "answered from the topic's own words, and with plain sentences where it says nothing"}


# ------------------------------------------------------------------------------------------------------------ sources
FILL_STEP = "fill"   # the submission workflow's step the analyst answers; its item holds what the visit read


def _seen_names(engine, run, step) -> dict[str, str]:
    """What the analyst's visit to the fill step was shown, by every name a document may be cited by (``sbir_guards.shown_names``): the
    company's documents it was shown a passage of (kept by the hub on the step's item, never by the model) and the month's kept review.
    It reads the engine's own record of the visit (``_sources_state`` of the step's item, found in the run's steps): a public accessor
    for it is a follow-up."""
    item = ((run.get("steps") or {}).get(FILL_STEP) or {}).get("item")
    read = engine._sources_state(engine.item(item))["docs"] if item else []
    kept = scripts.sbir_providers.provide_kept_review(engine, run, step, None)   # noqa: F821
    return scripts.sbir_guards.shown_names({"sources": {"read": read}, "context": {"provider:openteams-sbir-kept-review": kept}})   # noqa: F821


def _plain(name: str) -> str:
    """A name a model gave, as plain words for a note (no brackets, no @, at most 60 characters)."""
    return " ".join(re.sub(r"[^\w .:/#-]", "", name).split())[:60]


def _sources(engine, run, cited: dict[str, list[str]], step=None) -> tuple[dict[str, list[str]], list[str]]:
    """What each field was written from: ``({tag: [the key of each document it cited and the visit was shown]}, [what it cited and was
    not shown])``, the second without a name twice. A field that cited nothing has an empty list; a name that is not one the visit
    was shown is dropped (it is the model's text, never a key to trust)."""
    names = _seen_names(engine, run, step) if any(cited.values()) else {}
    kept: dict[str, list[str]] = {}
    dropped: list[str] = []
    for tag, named in cited.items():
        kept[tag] = []
        for name in named:
            key = names.get(name.casefold())
            if key:
                kept[tag] = list(dict.fromkeys([*kept[tag], key]))
            elif (plain := _plain(name)) and plain not in dropped:
                dropped.append(plain)
    return kept, dropped


# ------------------------------------------------------------------------------------------------------ a person's fields
MAX_PERSON = 40   # a person's fields named in a comment (the rest is a count)


def _person_fields(hub, pkg: str) -> list[tuple[str, str]]:
    """The fields of the package's draft documents that the template's definitions say a person answers and are not filled yet:
    ``[(the document's key, the field's title)]``, in the package's order; none for a package with no definitions."""
    lib = _lib(hub)
    defs = lib.definitions_of(hub, pkg)
    out = []
    for ref, doc in (lib.package_documents(hub, pkg) if defs else []):
        if doc.get("status") == "draft":
            out += [(hub.key_of(ref) or ref, f["title"]) for f in lib.document_fields(hub, doc) or []
                    if f["state"] != "filled" and (d := lib.definition_of(defs, f["key"])) and d["by"] == "person"]
    return out


def _named(fields: list[tuple[str, str]]) -> str:
    """A person's fields in words, by document: ``DOC-1: A, B; DOC-2: C``, at most :data:`MAX_PERSON` of them and a count of the rest."""
    by: dict[str, list[str]] = {}
    for doc, title in fields[:MAX_PERSON]:
        by.setdefault(doc, []).append(_plain(title) or "a field")
    more = f" and {len(fields) - MAX_PERSON} more" if len(fields) > MAX_PERSON else ""
    return "; ".join(f"{doc}: {', '.join(titles)}" for doc, titles in by.items()) + more


def _mark_persons(hub, engine, run, actor, ref: str) -> list[tuple[str, str]]:
    """When no field is left for the analyst and only a person's are (the template's definitions), mark every one of them
    ``{REQUIRES INPUT}``, in every draft document of the package, those the loop never reached too (a document with only a person's
    fields is never a chunk). Returns what is left for a person: every such field, by document and title; none when a field is still
    left for the analyst (a later pass marks them) or the package has no definitions."""
    lib = _lib(hub)
    if lib.next_to_fill(hub, ref) is not None or not lib.person_left(hub, ref):
        return []
    lib.fill_package(hub, actor, ref, {}, mark=True, run_id=run.get("id"))   # nothing to write: it only marks the fields of a person
    return _person_fields(hub, ref)


# ------------------------------------------------------------------------------------------------------------ action
def act_fill_document(engine, run, step, params, actor):
    """``openteams.sbir-fill-document``: the unread automation of the edge out of the analyst's step (``filled``; ``UNREAD`` in
    ``sbir_hooks.py``). It works out the chunk the analyst was shown again (document control's ``package_fields.next_to_fill``), and
    writes each answered field of it, and only those, into that one draft document (``fill_document``), each field the analyst
    left empty marked ``{REQUIRES INPUT}`` in red, the document's history saying the analyst agent filled them. What a field
    already holds is never written over. What it could not establish (``gaps``) is a comment on the submission, one for each chunk
    that has gaps, written by the workflow itself (the analyst agent is a web agent: Nova refuses it a comment), and marked as words
    written after reading words from outside when an agent said them (a person's hand-in says "what is still not known", and names no agent).
    When no chunk is left (a template with no fields), it writes nothing and says so: the workflow's next step finds nothing left and goes on to the SME. It
    raises, in words, when a chunk is shown and it writes and marks nothing (the chunk is already as the answers would make it), so
    the workflow's ``on_fail`` takes the run to the SME and the run never loops. A ``[[DOC-12]]`` in an answer is taken out of the words
    (``answers_of``) and kept as the field's source when the visit was shown that document (``_sources``): the fill-in form and the
    document's history say it beside the field, by the name of whoever answered; one it was not shown is dropped, named in the comment.
    ``{"written": n, "marked": m, "document": "Document/<id>", "summary"}``."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    rtype = ref.split("/", 1)[0]
    pkg = hub.records.read(*ref.split("/", 1)) if "/" in ref and hub.is_a(rtype, "SbirPackage") else None
    if pkg is None:
        raise ValueError("openteams.sbir-fill-document: the run is about an SBIR submission")
    key = hub.key_of(ref) or ref
    if pkg.get("status") != "drafting":
        raise ValueError(f"{key} is {pkg.get('status')}, not drafting: its fields are left as they are")
    lib = _lib(hub)
    chunk = lib.next_to_fill(hub, ref)
    if not chunk:   # a template with no fields, or every field filled: nothing to write, and the submission goes on to the SME
        with hub.db:   # only a person's fields left (the template's definitions): marked in every document, and named
            left = _mark_persons(hub, engine, run, actor, ref)
        if left:
            _comment(engine, run, ref, f"{key}: for a person to answer: {_named(left)}.", by_person=True, says="")
        return {"written": 0, "marked": 0, "document": "", "summary": f"No field of {key} is left to fill."
                + (f" {len(left)} field(s) are for a person to answer, marked {MARK} in red." if left else "")}
    shown = [str(f["key"]) for f in chunk["fields"]]
    pairs, _ = answers_of(params.get("fields"))
    given: dict[str, str] = {}
    cited: dict[str, list[str]] = {}
    for tag, value, named in pairs:
        if tag in shown and tag not in given:
            given[tag], cited[tag] = value, named
    values = {t: v for t, v in given.items() if v and not _placeholder(v)}
    by_person = str(params.get("by_kind") or "") == "person"   # a person handed the chunk in: no visit read documents for them
    sources, dropped = ({}, []) if by_person else _sources(engine, run, {t: cited[t] for t in values}, step)
    empty = set(shown)   # every tag of the chunk still unfilled after the write is marked for a person: one it left out or empty, and one whose answer the document refused (a sentence for a date)
    docref = str(chunk["document"])
    doc = hub.records.read(*docref.split("/", 1))
    if doc is None:
        raise ValueError(f"The document {docref} of the chunk is gone")
    agent = _one(params.get("agent")) or "the analyst agent"
    said = f"Filled by {agent}" if str(params.get("by_kind") or "") == "person" else FILLED_BY
    with hub.db:   # a document that cannot be written leaves the submission as it was
        if by_person:   # their own words: said as they always were ("Filled by <person>"), with no source to name
            got = lib.fill_document(hub, actor, docref, doc, values, mark=empty, run_id=run.get("id"), said=said)
        else:
            got = lib.fill_document(hub, actor, docref, doc, values, mark=empty, run_id=run.get("id"), said=said, source=sources, by=agent)
        written, marked = len((got or {}).get("filled") or []), len((got or {}).get("marked") or [])
        if not written and not marked:
            raise ValueError(f"Nothing could be written into {chunk.get('key') or docref}: the analyst's answers changed none of its fields")
        person = list((got or {}).get("person") or [])   # this document's fields the template says a person answers: marked, never written
        left = _mark_persons(hub, engine, run, actor, ref)   # the last chunk: a person's fields in every document are marked too
    drew, refused = "", ""
    if str(params.get("figures") or "").strip() and not by_person:   # figures the analyst drew: data, checked by document control
        drew, refused = _draw_figures(engine, run, step, actor, docref, params.get("figures"))
    gaps = str(params.get("gaps") or "").strip()
    left_out = ""
    if dropped:   # a citation of a document it was not shown: no source, and said once beside the gaps (at most MAX_LEFT_OUT names)
        more = f" and {len(dropped) - MAX_LEFT_OUT} more" if len(dropped) > MAX_LEFT_OUT else ""
        left_out = f"{agent} named documents it was not shown, so they are left out as sources: " + ", ".join(dropped[:MAX_LEFT_OUT]) + more + "."
    name = chunk.get("key") or docref
    for_person = ""   # what the template says a person answers: all that is left when the loop ends, else this document's
    if left:
        for_person = f"for a person to answer: {_named(left)}."
    elif person:
        for_person = f"for a person to answer: {_named([(name, t) for t in person])}."
    commented = ""
    if gaps or left_out or for_person or refused:
        commented = _comment(engine, run, ref, " ".join(x for x in (
            f"{name}: {'what is still not known' if by_person else 'what the analyst agent could not establish'}. {gaps}"[:MAX_GAPS + 200] if gaps else f"{name}:",
            left_out, for_person, refused) if x), by_person=by_person or not (gaps or left_out),
            says=" Its gaps are a comment on the submission." if gaps else " The documents left out are a comment on the submission."
            if left_out else " The fields for a person to answer are a comment on the submission." if for_person
            else " The figures left for a person are a comment on the submission.")
    unanswered = marked - len(person) if person else marked
    return {"written": written, "marked": marked, "document": docref,
            "summary": f"Wrote {written} field(s) of {name} in {key}" + (f", and {drew}" if drew else "")
                       + (f", and marked {unanswered} the analyst could not answer {MARK} in red for a person" if unanswered else "")
                       + (f", and marked {len(person)} the template says a person answers" if person else "") + "." + commented}


def _draw_figures(engine, run, step, actor, docref: str, figures) -> tuple[str, str]:
    """The figures the analyst gave (``{tag: {kind, source, caption}}``, as text) drawn into the picture fields of the chunk's document
    by document control's ``dms.fill-document``, which checks every source and refuses the lot in words that name each figure. A figure
    that is refused never stops the fields' words, already written: it is left for a person and named. ``(what was drawn, what was
    refused)``, one of them empty."""
    try:
        got = next(m.module for m in engine.hub.pack.modules if m.id == "dms").lib.templates.act_fill_document(engine, run, step, {"document": docref, "figures": figures}, actor)
    except ValueError as e:
        return "", f"Its figures were not drawn, for a person to make: {str(e)[:600]}"
    return "drew its figures" if got else "", ""


def _comment(engine, run, ref: str, words: str, by_person: bool, says: str) -> str:
    """A comment on the submission, written by the workflow itself (the analyst agent is a web agent: Nova refuses it a comment), marked
    as words written after reading words from outside unless ``by_person`` (a person's hand-in, or only Nova's own words). What to say
    of it in the summary (``says``), or that it could not be written (the fields are written whatever happens to a note)."""
    try:
        from nova.hub import Denied, Invalid, NotFound
        from nova.live import live_of
        live_of(engine.hub).comment(engine.automation_actor(run), ref, words, run=str(run.get("id") or ""), outside=not by_person)
        return says
    except (Denied, Invalid, NotFound):
        return " Its gaps could not be written as a comment."
