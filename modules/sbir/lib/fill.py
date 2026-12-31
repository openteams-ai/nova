"""The analyst agent's filling of an SBIR submission, one chunk of one document at a time.

An SBIR submission (``SbirPackage``) is a package of the submission template's documents, with about 350 fields to fill. Each call
to the analyst is shown one chunk of the first document that has fields left (document control's ``dms-next-to-fill`` provider,
which comes from ``package_fields.next_to_fill``: at most 30 fields, or 24,000 characters of form), the topic, the month's kept
review and a digest of what the package already says, and answers each field it was shown as a line ``TAG | value``. A line
``TAG |`` with nothing after the bar says what it was shown does not give the answer. Its ``notes``, one line for each question
(``TAG, TAG | missing, decision or check | the words``, read by ``notes_of``), say why a field is empty, what a person has to
decide and what to check; they become comments in the document, at the fields.

What it holds: ``guard_fill`` (``GUARDS["sbir-fill"]``: the hard rules on what the analyst hands in), ``fill_standin``
(``STANDINS["sbir-fill"]``: the model-free analyst, so the tests run with no model) and ``act_fill_document``
(``sbir.fill-document``: the unread automation of the edge out of the analyst's step, ``UNREAD`` in ``pack.py``).

A value may cite the documents it was written from in double brackets, as ``[[DOC-12]]``: ``answers_of`` takes the citations out of the
words (no ``[[`` ever reaches a Word file) and ``act_fill_document`` keeps, for each field, those the visit was shown (what the step read
of the company's documents, and the month's kept review), by the key each goes by; the form and the document's history say them
beside the field, or that none was named. One it was not shown is dropped and named in the chunk's comment, never a refusal.

Notes (dms 74): a field is left empty only when what was shown does not give the answer, and every field left empty says why in the
document itself. ``guard_fill`` refuses an agent's answer that leaves a field empty with no note (a person's hand-in needs none).
``act_fill_document`` hands the notes to ``fill_document``, each led by what it is (:data:`KINDS`), and adds Nova's own: an answer
the document refused (:data:`UNFIT`), a field left marked that no note covers (:data:`UNEXPLAINED`), and a value that talks about the
draft or its own length (:data:`SELF_TALK`), which is still written and gets a note to check it. When nothing is left to fill, one
comment on the submission counts, for each document, the fields left for a person and the comments there by kind.

Definitions (dms 66): when the template the package was made from holds a definitions workbook, the form says on each field's line what
goes in it, its example, kind, limit, choices and source, and leaves out the fields the template says a person answers (the analyst
leaves them alone). ``guard_fill`` holds each answer to its field's kind, limit and choices (``field_definitions.value_problems``),
refusing in words that name the tag; a package with no definitions is checked as it always was. ``act_fill_document`` marks a
person's fields ``{REQUIRES INPUT}`` (``fill_document`` with ``mark`` never writes one; dms comments each) and, when no field is left
for the analyst and only a person's are, marks them in every draft document, those the loop never reached too.

Figures (dms 82): the chunk says which of its fields can take one (``figure_tags``) and how to draw it. What is wrong with an
agent's ``figures`` (``templates.sort_figures``: a tag that takes none, a source that cannot be drawn or reads badly once
printed) refuses its answer once (``nova.fields.ONCE``), so it can fix them; its next answer is taken as it is. The action then
draws the good ones and leaves out each bad one, saying why in a comment at its field in the document (on the submission, when
it has no field there). A figure never holds up the words.

Rows: a table of the template that is a list of items (tasks, milestones, risks) and can take more rows is named in the chunk
(``tables``). The analyst fills the rows it has as fields and gives each further item as a line of ``rows``, ``TAG | cell | cell``, the tag
being the table's. Document control says which table that is and copies its last row (``package_fields.sort_rows``, ``fill_document``
with ``rows``). They are plain rows, written with the fields in one version. What is wrong with an agent's row is told once, as with a
figure, and a row still wrong is left out and named in a comment at the table; it costs no other row and no field.

The action writes only the answers of the chunk it works out again itself, into that one draft document, each unanswered field
marked ``{REQUIRES INPUT}`` in red for a person, the document's history saying the analyst agent filled them; and, when there is
something about the chunk as a whole (its ``gaps``, a citation or a figure left out, a note that could not be placed), a comment on
the submission, written by the workflow (the analyst agent only answers: Nova writes what it says). Nothing is made, moved or
released by it. A field a person or an
earlier pass filled is never written over. When a chunk is shown and it writes and marks nothing, it raises in words, so the
workflow's ``on_fail`` takes the run to the SME and it never loops; with no chunk left (a template with no fields) it writes nothing
and the run goes on to the SME at once."""

import re

from nova import filecomments, web_access
from nova.fields import ONCE

MARK = "{REQUIRES INPUT}"
FIELD_TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|…)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
MAX_FIELD = 4000     # characters of one answer
MAX_SHEET = 1000     # characters of one answer for a workbook's ``fill_`` name
MAX_GAPS = 4000
MAX_NOTE = 800       # characters of one note's words
MAX_CELL = 1000      # characters of one cell of a new row
ROWS_SAID = 4        # rows named with why they are wrong, in a refusal or a comment; the others are a count
ROW_SHOWN = 80       # characters of a wrong row that are quoted
FIGURES_SAID = 4     # figures named with why they are wrong, in a refusal or a comment; the others by tag alone
FIGURE_WHY = 280     # characters of why one figure is wrong
ROWS_OUT = "a row for this table was left out, for a person to add if it is needed. "   # then which and why
FIGURE_OUT = "a figure for this field was left out, for a person to draw if it needs one. "   # then why
MAX_COMMENT = 5000   # characters Nova takes in one comment
ANSWER_SHOWN = 200   # characters of a refused answer that its note quotes
# a note's kind, and the words that lead its comment in the document (the closing comment counts the comments by these)
KINDS = {"missing": "Information missing", "decision": "Decision needed", "check": "Please check"}
UNFIT = "The answer given does not fit this field: "
UNEXPLAINED = "Left empty, and no reason was given."
CLOSING = "Filling is done"   # how the closing comment of a fill begins
# words that show a value talking to the reader of a draft, not to the agency: about the topic's text or about its own length. Kept
# small on purpose: a false alarm costs a person more than one missed costs, so "the rate limit of 100 requests" is not one
SELF_TALK = tuple(re.compile(p, re.I) for p in (
    r"\([^()]*\babout\s+\d[\d,]*\s*(?:characters?|words?)\b[^()]*\)",
    r"\(\s*limit\s+\d[\d,]*[^()]*\)",
    r"\blimit(?:\s+of)?\s+\d[\d,]*\s*(?:characters|words)\b",
    r"\b(?:character|word)\s+limit(?:\s+of|\s+is|:)?\s+\d[\d,]*",
    r"\bthe topic (?:states|says|names|asks|cites|requires)\b",
    r"\bthe solicitation (?:states|says)\b",
    r"\bno proprietary information\b"))
# a field that signs or certifies in somebody's name, by a word of its tag or title: no agent's words are ever written in one
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)
MAX_LEFT_OUT = 12    # documents named, in the chunk's comment, that the visit was not shown (the rest is a count)
FILLED_BY = "Filled by the analyst agent"
PROVIDER = "provider:dms-next-to-fill"
GUIDANCE = re.compile(r' \u2014 guidance: "(.*)"\s*$')


def _lib(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields


def _plain_words(hub, value: str) -> str:
    """An answer without the marks of its bold words, which count toward no limit."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.word_controls.plain_words(value) if hub else value


def _templates(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.templates


def _blanks(hub):
    """Document control's ``left_blank``: a document of a package that is intentionally left blank."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.left_blank


def field_definitions_of(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.field_definitions


def _one(text) -> str:
    return " ".join(str(text or "").split())


def lift(value) -> tuple[str, list[str]]:
    """A value without its citations: ``(the words, [what each [[...]] named])``, in order, once each. The words are on one line,
    with no ``[[`` or ``]]`` left (a stray one is dropped too) and no space left before the punctuation a citation followed.
    What a citation names is the model's text, data to check against what was shown, never a key to trust."""
    text = str(value or "")
    named = list(dict.fromkeys(m.strip() for m in lib.guards.DOC_LINK.findall(text) if m.strip()))   # noqa: F821
    words = lib.guards.DOC_LINK.sub(" ", text).replace("[[", " ").replace("]]", " ")   # noqa: F821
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


def rows_of(raw) -> tuple[list[dict], list[str]]:
    """The analyst's ``rows`` (a list of lines, or text of them) as ``([{"table", "cells", "cited"}], lines that do not read)``, in order. A
    line is ``TAG | cell | cell``, the tag the table is called by and the words for each of its columns; ``cited`` is what the citations in
    any of its cells named, taken out of the words (:func:`lift`)."""
    out, bad = [], []
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        text = str(line or "").strip().lstrip("-*|").strip()
        if not text:
            continue
        tag, *cells = text.split("|")
        tag = tag.strip().strip("`").strip()
        if not cells or not FIELD_TAG.match(tag):
            bad.append(text[:ROW_SHOWN])
            continue
        said = [lift(c) for c in cells]
        out.append({"table": tag, "cells": [words for words, _ in said], "cited": list(dict.fromkeys(n for _, named in said for n in named))})
    return out, bad


def _note_words(text) -> str:
    """A note's words as they are written in a document: on one line, a ``[[DOC-12]]`` kept as its key (no ``[[`` ever reaches a
    file) and no ``@``, so a note mentions nobody."""
    words = lib.guards.DOC_LINK.sub(lambda m: f" {m.group(1)} ", str(text or ""))   # noqa: F821
    words = words.replace("[[", " ").replace("]]", " ").replace("@", "")
    return re.sub(r"\s+([.,;:!?])", r"\1", _one(words))


def notes_of(raw, empty=()) -> tuple[list[dict], list[str]]:
    """The analyst's ``notes`` (a list of lines, or text of them) as ``([{"keys": [tag, ...], "kind", "words"}], lines that do not
    read)``. A line is ``TAG, TAG | kind | the words``; tags are separated by commas or semicolons, the one that asks the question
    first. ``kind`` is a key of :data:`KINDS`; when it is missing or is none of them, everything after the tags is the words, and
    the kind is ``missing`` when one of the tags is in ``empty`` (the fields left empty), else ``check``. A ``check`` note with a
    tag in ``empty`` is ``missing`` too: a blank has nothing to check, and the closing comment must count why it is blank. It is
    not refused, so that a small model is not asked over and over."""
    empty = {str(t).casefold() for t in empty}
    out, bad = [], []
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        text = str(line or "").strip().lstrip("-*").strip()
        if not text:
            continue
        first, sep, rest = text.partition("|")
        tags = [t.strip().strip("`").strip() for t in re.split(r"[,;]", first)]
        tags = list(dict.fromkeys(t for t in tags if t))
        if not sep or not tags or not all(FIELD_TAG.match(t) for t in tags):
            bad.append(text[:80])
            continue
        word, _, words = rest.partition("|")
        kind = word.strip().strip("*`:. ").casefold()
        blank = any(t.casefold() in empty for t in tags)
        if kind not in KINDS:
            kind, words = "missing" if blank else "check", rest
        elif kind == "check" and blank:
            kind = "missing"
        out.append({"keys": tags, "kind": kind, "words": _note_words(words)})
    return out, bad


def _as_shown(keys: list[str], shown: list[str]) -> list[str]:
    """Those of ``keys`` that name a field of the chunk, spelled as the form spells it, in the note's order."""
    folded = {t.casefold(): t for t in shown}
    return list(dict.fromkeys(folded[k.casefold()] for k in keys if k.casefold() in folded))


def _self_talk(value: str) -> str:
    """The first words of ``value`` that talk about the draft or its own length (:data:`SELF_TALK`), or empty."""
    hits = [m for p in SELF_TALK if (m := p.search(value))]
    return min(hits, key=lambda m: m.start()).group(0) if hits else ""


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


def signs(tag: str, title: str = "") -> bool:
    """Whether a field is one that signs or certifies in somebody's name (:data:`SIGNS`): a person's, whoever the template says answers it."""
    return bool(SIGNS.search(str(tag)) or SIGNS.search(str(title)))


def _signing(shown: dict) -> list[str]:
    """The tags of the chunk's form that sign or certify, by the tag or the title its line gives."""
    titles = {}
    for line in str(shown.get("form") or "").splitlines():
        if (m := re.match(r"- (\S+): (.*?) \((?:empty|shows the template's guidance)\)", line)):
            titles[m.group(1)] = m.group(2)
    return [str(t) for t in shown.get("tags") or [] if signs(t, titles.get(str(t), ""))]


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
    """``GUARDS["sbir-fill"]``: what the analyst hands in for one chunk (``fields``: one ``TAG | value`` line for each tag
    it was shown, ``provider:dms-next-to-fill``'s ``tags`` in ``ctx["context"]``; ``notes``; ``gaps``). Refused, in words naming the tags: a
    line that does not read, a tag missing, a tag it was not shown, a tag given twice, a placeholder ({REQUIRES INPUT}, TBD, TODO,
    "to be confirmed", [...], or the form's own guidance words: an answer that is a field's guidance, or begins with the words of one that was cut short), an address or HTML, an answer too long (4,000 characters, 1,000 for
    a workbook's ``fill_`` name). A line ``TAG |`` with no value is the way to say what it was shown does not give the answer, and
    is allowed with a note: a field left empty that no note covers is refused, unless a person hands the chunk in (``ctx["by"]``).
    Of the notes: a line that does not read, one with no words, one for no field it was shown, one over :data:`MAX_NOTE` characters
    and one holding HTML or an address other than a page it opened or its research brief or the submission's deep research names. A person's decision on the step (``outcome``) has no rule of its own.
    Of an agent's ``figures``, each thing wrong is marked ``ONCE``: it is told once and then lived with (:func:`_figure_problems`).
    Of its ``rows`` too (:func:`_row_problems`); a person's wrong row is refused as a field's answer is.
    An agent's words for a field that signs or certifies in somebody's name (:func:`signs`) are refused: it is left empty, with a note.
    ``left_blank`` in place of the answers says that the whole document is not needed, and why (:func:`_blank_problems`)."""
    if "outcome" in (values or {}):
        return []
    shown = _shown(ctx)
    if _one(values.get("left_blank")):
        return _blank_problems(values, shown, hub, str(((ctx or {}).get("by") or {}).get("kind") or "") == "person")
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
        if len(_plain_words(hub, value)) > limit:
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
    if str(((ctx or {}).get("by") or {}).get("kind") or "") != "person" and (signed := [t for t in _signing(shown) if seen.get(t)]):
        problems.append("only a person signs or certifies in somebody's name: leave these fields empty (TAG | and nothing after the bar), "
                        "with a line of notes that says who has to: " + ", ".join(signed[:10]))
    person = str(((ctx or {}).get("by") or {}).get("kind") or "") == "person"
    problems += _note_problems(values.get("notes"), tags, [t for t in tags if seen.get(t) == ""], person, {} if person else _pages_named(ctx, hub))
    gaps = str(values.get("gaps") or "")
    if len(gaps) > MAX_GAPS:
        problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
    if ADDRESS.search(gaps) or HTML.search(gaps):
        problems.append("gaps holds a web address or HTML: say it in plain words")
    problems += _row_problems(hub, values.get("rows"), shown, seen, person)
    if not person:   # a person's figures are not drawn
        problems += _figure_problems(hub, values.get("figures"), shown)
    return problems


def _blank_problems(values, shown: dict, hub, person: bool) -> list[str]:
    """Why the chunk's document is not left blank as ``left_blank`` asks, in words: an agent does so only for a document the form says
    may be (its template says when it is needed, and nobody has written in it), with one or two plain sentences and no answer beside them."""
    why, problems = _note_words(values.get("left_blank")), []
    if not shown.get("tags"):
        return ["there is no document here to leave blank: leave left_blank empty"]
    if not person and not shown.get("needed_when"):
        problems.append("this document may not be left blank as a whole: leave left_blank empty, and answer its fields, each with a value or TAG |")
    if any(value for _, value, _ in answers_of(values.get("fields"))[0]) or notes_of(values.get("notes"))[0] or rows_of(values.get("rows"))[0] \
            or _one(values.get("figures")):
        problems.append("a document is either filled or left blank: with left_blank, give no fields, no rows, no notes and no figures; or leave left_blank "
                        "empty and answer the fields")
    if hub is not None and (bad := _blanks(hub).reason_problem(why)):
        problems.append(f"left_blank: {bad}")
    if ADDRESS.search(why) or HTML.search(why):
        problems.append("left_blank holds a web address or HTML: say it in plain words")
    return problems


def _pages_named(ctx, hub) -> dict:
    """The addresses a note may name (``research.known``): the pages this step opened, and those the topic's research brief and the submission's
    deep research name (the agents that wrote them opened them)."""
    run = (ctx or {}).get("run") or {}
    brief = (((ctx or {}).get("context") or {}).get("provider:sbir-kept-review") or {}).get("research")
    deep = lib.dossier.addresses_of(hub, str(run.get("record") or "")) if hub and run.get("record") else {}   # noqa: F821
    if not brief and not deep and not (hub and run.get("id")):
        return {}
    research = lib.research   # noqa: F821
    opened = research.opened_in(hub.engine, hub.engine.run(run["id"]), str(((ctx or {}).get("step") or {}).get("id") or "")) if hub and run.get("id") else {}
    return {**deep, **research.known(web_access.addresses(brief)), **opened}


# ------------------------------------------------------------------------------------------------------------ rows
def _cell_problem(words: str, column: str, tag: str, by_person: bool) -> str:
    """Why the words of one cell of a new row are not written, in words that follow "the row"; empty when they are."""
    if not words:
        return ""
    if _placeholder(words):
        return "holds a placeholder: leave the cell empty, and it is marked for a person"
    if ADDRESS.search(words) or HTML.search(words):
        return "holds a web address or HTML: write plain words"
    if len(words) > MAX_CELL:
        return f"has a cell of more than {MAX_CELL} characters: shorten it"
    if not by_person and signs(tag, column):
        return f"signs or certifies in somebody's name: leave the cell under {column} empty"
    return ""


def _sort_rows(hub, doc: dict, tables: list, raw, values: dict[str, str], by_person: bool) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """``(the rows to add, [(the tag of a wrong one, its words cut short, why)])`` of an answer's ``rows``: what this module asks of any
    answer first, then document control's own rules (``package_fields.sort_rows``: which tables take rows, how many cells, how many rows, no
    row twice). ``values``: the answers given with them. A tag that is no table of the chunk is ``""``."""
    rows, unread = rows_of(raw)
    by_name = {t["name"].casefold(): t for t in tables}
    sound, wrong = [], []
    for r in rows:
        t = by_name.get(r["table"].casefold())
        of = zip(r["cells"], t["columns"], t["rows"][-1]) if t else ()
        why = next((w for words, column, tag in of if (w := _cell_problem(words, column, tag, by_person))), "")
        if why:
            wrong.append((r, why))
        else:
            sound.append(r)
    good, others = _lib(hub).sort_rows(hub, doc, tables, sound, values)
    bad = [("", line, "does not read: a line of rows is TAG | cell | cell") for line in unread]
    for r, why in wrong + others:
        t = by_name.get(r["table"].casefold())
        bad.append((t["name"] if t else "", " | ".join(r["cells"])[:ROW_SHOWN], why))
    return good, bad


def _rows_said(bad: list[tuple[str, str, str]]) -> str:
    """Wrong rows in one text: the first :data:`ROWS_SAID` with why, and how many more."""
    more = len(bad) - ROWS_SAID
    return " ".join(f"The row \u201c{words}\u201d {why}." for _, words, why in bad[:ROWS_SAID]) + (f" And {more} more." if more > 0 else "")


def _row_problems(hub, raw, shown: dict, seen: dict[str, str], person: bool) -> list[str]:
    """What is wrong with the ``rows`` of an answer, a line for each of the first few, marked ``ONCE`` for an agent: like a figure, a row is
    told once and never costs the words."""
    ref = str(shown.get("document") or "")
    doc = hub.records.read(*ref.split("/", 1)) if hub is not None and raw and "/" in ref else None
    if doc is None:
        return []
    _, bad = _sort_rows(hub, doc, _lib(hub).tables_shown(hub, doc, shown.get("tags") or []), raw, seen, person)
    once = "" if person else ONCE
    out = [once + f"rows: the row \u201c{words}\u201d" + (f" of {tag}" if tag else "") + f" {why}" for tag, words, why in bad[:ROWS_SAID]]
    return out + ([once + f"rows: {len(bad) - ROWS_SAID} more are wrong too"] if len(bad) > ROWS_SAID else [])


def _short(why: str) -> str:
    return why if len(why) <= FIGURE_WHY else why[:FIGURE_WHY - 1] + "\u2026"


def _figures_bad(bad: list) -> tuple[list[tuple[str, str]], list[str]]:
    """Document control's ``[(tag, why)]`` as it is said: the first :data:`FIGURES_SAID` with why, each cut short, and the tags of
    the others. A tag is the agent's own words, so only plain ones are kept; ``""`` stands for the answer as a whole."""
    said = [(_plain(tag), _short(why)) for tag, why in bad]
    return said[:FIGURES_SAID], [tag for tag, _ in said[FIGURES_SAID:]]


def _figure_problems(hub, raw, shown: dict) -> list[str]:
    """What is wrong with an agent's ``figures``, one short line for each, saying what to change, each marked ``ONCE``: the words
    of its answer are fine, so it gets one chance to fix a figure and is not sent back to a person over one."""
    if hub is None or not raw:
        return []
    _, bad = _templates(hub).sort_figures(raw, shown.get("figure_tags") or [], shown.get("tags") or [])
    said, more = _figures_bad(bad)
    out = [ONCE + (f"figure {tag}: {why}" if tag else f"figures: {why}") for tag, why in said]
    if more:
        out.append(ONCE + "these figures are wrong too: " + ", ".join(more))
    return out


def _note_problems(raw, tags: list[str], empty: list[str], person: bool, pages: dict | None = None) -> list[str]:
    """What the guard refuses of the ``notes`` of a chunk whose fields are ``tags``, ``empty`` of them left empty. A person who
    hands a chunk in owes no note. ``pages``: the addresses a note may name (:func:`_pages_named`), and no other."""
    notes, bad = notes_of(raw, empty)
    problems = []
    if bad:
        problems.append("each line of notes is TAG, TAG | kind | the words, the kind being missing, decision or check; these do not read: "
                        + "; ".join(bad[:5]))
    silent, unshown, long, addresses, tagged, covered = [], [], [], [], [], set()
    for n in notes:
        mine = _as_shown(n["keys"], tags)
        named = ", ".join(mine or n["keys"])
        if not mine:
            unshown.append(named)
        elif not n["words"]:
            silent.append(named)
        else:
            covered.update(mine)
        if len(n["words"]) > MAX_NOTE:
            long.append(named)
        if ADDRESS.search(lib.research.without_addresses(n["words"], pages) if pages else n["words"]):   # noqa: F821
            addresses.append(named)
        if HTML.search(n["words"]):
            tagged.append(named)
    if unshown:
        problems.append("these notes are for no field you were shown: give each note the tags of fields in the form: " + "; ".join(unshown[:10]))
    if silent:
        problems.append("these notes have no words: say what is missing, what is to be decided or what to check: " + "; ".join(silent[:10]))
    if long:
        problems.append(f"a note is at most {MAX_NOTE} characters: shorten the note for " + "; ".join(long[:10]))
    if addresses:
        problems.append("a note may name only the address of a page you opened or the research names, whole and as it stands there: take any other out, and say where "
                        "to look in words: " + "; ".join(addresses[:10]))
    if tagged:
        problems.append("leave HTML (a tag between < and >) out of notes: write plain words: " + "; ".join(tagged[:10]))
    blank = [t for t in empty if t not in covered]
    if blank and not person:
        problems.append("say why each field you left empty is empty, with a line of notes (TAG | missing | the words, or TAG | decision | "
                        "the words); no note for: " + ", ".join(blank[:15]) + (f" and {len(blank) - 15} more" if len(blank) > 15 else ""))
    return problems


# --------------------------------------------------------------------------------------------------------- stand-in
DATES = {"start", "begin", "begins", "date", "end", "ends", "on"}   # a tag naming a day is given one
NUMBERS = {"rate": "85", "price": "100000", "cap": "150000", "duration": "12", "fringe": "30", "ga": "10"}   # by a word of the tag
HEAD = re.compile(r"^TOPIC (.+?): (.*)$", re.M)
SOLICITATION = re.compile(r"^Solicitation: (\S+)(?: .*?)? \(([^,()]*), ([^()]*)\), ([^,\n]*)", re.M)
CLOSES = re.compile(r"^Closes: (.+)$", re.M)


def _topic_facts(ctx) -> dict:
    """What the step was shown of the topic (``provider:sbir-topic``): its number, title, solicitation, program, phase,
    agency and the date it closes, as far as its words say."""
    text = str((((ctx or {}).get("context") or {}).get("provider:sbir-topic") or {}).get("topic") or "")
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
    return f"This is the company's plain statement of its {name}{topic}, written by the stand-in analyst."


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
    """``STANDINS["sbir-fill"]``: the model-free analyst. It answers every tag it was shown (``provider:dms-next-to-fill``'s
    ``tags``): the topic's own value where the tag names one (its number, title, solicitation, agency, close date, program, phase),
    a number for a rate, price, cap, duration, fringe or G&A, and otherwise a short plain sentence naming the field. It leaves
    nothing empty but a field that signs or certifies (:func:`signs`), so a walk reaches the SME with every other field filled; a test that wants the empty case passes its own stand-in.
    ``{"answer": {"fields": [<TAG | value>], "notes": [], "gaps": ""}, "reason": ...}``. When it was shown no field (a template with none, or a
    submission with every field filled), it answers with no lines: the step is done, and the submission goes on to the SME."""
    tags = [str(t) for t in _shown(ctx).get("tags") or []]
    if not tags:
        return {"answer": {"fields": [], "notes": [], "gaps": ""}, "reason": "no fields were shown, so there is nothing to fill"}
    facts = _topic_facts(ctx)
    shown = _shown(ctx)
    signed = _signing(shown)   # a person's, as the guard has it
    return {"answer": {"fields": [f"{t} |" if t in signed else f"{t} | {_defined(shown, t, _answer(t, facts))}" for t in tags],
                       "notes": [", ".join(signed) + " | decision | Who signs this, and has that person read it?"] if signed else [], "gaps": ""},
            "reason": "answered from the topic's own words, and with plain sentences where it says nothing"}


# ------------------------------------------------------------------------------------------------------------ sources
FILL_STEP = "fill"   # the submission workflow's step the analyst answers; its item holds what the visit read


def _seen_names(engine, run, step, at: str = FILL_STEP) -> dict[str, str]:
    """What the analyst's visit to a step (``at``; the fill) was shown, by every name a document may be cited by (``guards.shown_names``): the
    company's documents it was shown a passage of (``engine.sources_shown``: kept by the hub on the step's item, never by the model) and
    the month's kept review."""
    read = engine.sources_shown(run, at)
    kept = lib.providers.provide_kept_review(engine, run, step, None)   # noqa: F821
    return lib.guards.shown_names({"sources": {"read": read}, "context": {"provider:sbir-kept-review": kept}})   # noqa: F821


def _plain(name: str) -> str:
    """A name a model gave, as plain words for a note (no brackets, no @, at most 60 characters)."""
    return " ".join(re.sub(r"[^\w .:/#-]", "", name).split())[:60]


def _sources(engine, run, cited: dict[str, list[str]], step=None, at: str = FILL_STEP) -> tuple[dict[str, list[str]], list[str]]:
    """What each field was written from: ``({tag: [the key of each document it cited and the visit was shown]}, [what it cited and was
    not shown])``, the second without a name twice. A field that cited nothing has an empty list; a name that is not one the visit
    was shown is dropped (it is the model's text, never a key to trust)."""
    names = _seen_names(engine, run, step, at) if any(cited.values()) else {}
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
def _mark_persons(hub, run, actor, ref: str) -> int:
    """When no field is left for the analyst and only a person's are (the template's definitions), mark every one of them
    ``{REQUIRES INPUT}``, in every draft document of the package, those the loop never reached too (a document with only a person's
    fields is never a chunk); dms comments each. Returns how many fields are left for a person: none when a field is still left
    for the analyst (a later pass marks them) or the package has no definitions."""
    lib = _lib(hub)
    if lib.next_to_fill(hub, ref) is not None or not lib.person_left(hub, ref):
        return 0
    lib.fill_package(hub, actor, ref, {}, mark=True, run_id=run.get("id"), notes=[])   # nothing to write: it marks a person's fields
    return lib.person_left(hub, ref)


# ------------------------------------------------------------------------------------------------------------ notes
def _notes(hub, doc: dict, shown: list[str], values: dict[str, str], raw, by_person: bool) -> list[dict]:
    """The notes to write into the chunk's document, ``[{"keys", "text"}]``: the analyst's (or the person's) own for fields of this
    chunk, each led by what it is, then Nova's. Worked out before the write, on a copy of the file, so that answers, marks and
    comments are all one version: an answer the document would refuse, a field that would be left marked with no note (never
    asked of a person), and a value of an agent's that talks about the draft or its own length."""
    lib = _lib(hub)
    got = lib.document_file(hub, doc)
    would = set(lib.fill_file(*got, values, mark=set(shown))[2]) if got else set()   # the fields that will be left marked
    notes, covered = [], set()
    for n in notes_of(raw, [t for t in shown if t not in values])[0]:
        keys = _as_shown(n["keys"], shown)
        if keys and n["words"]:
            notes.append({"keys": keys, "text": f"{KINDS[n['kind']]}: {n['words']}"})
            covered.update(keys)
    for tag in shown:
        value = _note_words(values.get(tag))
        if tag in would and tag in values:
            cut = value[:ANSWER_SHOWN] + ("\u2026" if len(value) > ANSWER_SHOWN else "")
            notes.append({"keys": [tag], "text": UNFIT + cut})
        elif tag in would:
            if not by_person and tag not in covered:
                notes.append({"keys": [tag], "text": UNEXPLAINED})
        elif not by_person and (found := _self_talk(value)):
            notes.append({"keys": [tag], "text": f"{KINDS['check']}: this value talks about the draft or its own length "
                                                 f"(\"{found}\"). Take those words out if they are not meant for the agency."})
    return notes


def _unplaced(notes: list) -> str:
    """The words of the notes that could not be put in the document, each with its fields, so that no reason is lost."""
    said = []
    for n in notes:
        keys = ", ".join(n.get("keys") or []) if isinstance(n, dict) else ""
        text = str(n.get("text") or "") if isinstance(n, dict) else str(n)
        said.append(f"{keys}: {text}" if keys else text)
    return ("Notes that could not be placed in the document. " + " ".join(said)) if said else ""


# ------------------------------------------------------------------------------------------------------------ closing
def _counted(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# the comments that say why a field is left for a person: how each begins, and the words that count them
WHY_LEFT = ((KINDS["missing"] + ":", "question with information missing", "questions with information missing"),
            (KINDS["decision"] + ":", "decision needed", "decisions needed"),
            (UNFIT.strip(), "answer that did not fit", "answers that did not fit"),
            (UNEXPLAINED, "with no reason given", "with no reason given"))


def _closing(hub, ref: str) -> str:
    """The closing comment's words: for each document of the submission, how many fields are left for a person, why, and how many
    comments ask to check a value; a document with neither is left out, and one left blank is said with its reason. All of it is read from the files themselves: the fields
    left, and of those the ones the template says a person answers, through document control; why, by the lead of each comment
    (a line of one: a workbook keeps two notes on one cell as one). A comment a person has resolved is settled and not counted.
    Empty when the package has no field at all (there was nothing to fill)."""
    lib, comments = _lib(hub), filecomments
    lines, fields_in_all = [], 0
    for docref, doc in lib.shared_documents(hub, ref):   # (not of one that fewer may see than the submission the comment is on)
        if _blanks(hub).is_blank(doc):
            fields_in_all += 1   # its fields are there, and not asked for
            lines.append(f"{hub.key_of(docref) or docref}: intentionally left blank ({_one(doc.get('blank_because')).rstrip('.')}).")
            continue
        got = lib.document_file(hub, doc)
        if not got:
            continue
        fields = lib.file_fields(*got) or []
        fields_in_all += len(fields)
        left = [f["key"] for f in fields if f["state"] != "filled"]
        said = [line for t in comments.threads(comments.comments_in(*got)) if not t["resolved"]
                for c in t["comments"] for line in str(c.get("text") or "").split("\n")]
        check = sum(1 for t in said if t.startswith(KINDS["check"] + ":"))
        parts = []
        if left:
            defs = lib.definitions_of_document(hub, doc)
            theirs = sum(1 for k in left if (d := lib.definition_of(defs, k)) and d["by"] == "person")
            why = [f"{theirs} the template says a person answers"] if theirs else []
            why += [_counted(n, one, many) for lead, one, many in WHY_LEFT if (n := sum(1 for t in said if t.startswith(lead)))]
            parts.append(_counted(len(left), "field", "fields") + " left for a person" + (f" ({', '.join(why)})" if why else ""))
        if check:
            parts.append(f"{check} to check")
        if parts:
            lines.append(f"{hub.key_of(docref) or docref}: {', '.join(parts)}.")
    if not fields_in_all:
        return ""
    return f"{CLOSING}. {' '.join(lines)}" if lines else f"{CLOSING}: every field is filled, and there is nothing to check."


def _close(engine, run, ref: str, once: bool = False) -> str:
    """Comment the closing count on the submission (:func:`_closing`): Nova's own words, so not marked as from outside, and naming
    nobody. With ``once``, not when the submission already has one (a pass that found nothing to fill says nothing again).
    What to add to the step's summary."""
    if once and any(str(c.get("body") or "").startswith(CLOSING) for c in engine.hub.db.live_comments.find({"ref": ref})):
        return ""
    words = _closing(engine.hub, ref)
    return _comment(engine, run, ref, words, by_person=True, says=" A count of what is left is a comment on the submission.") if words else ""


def act_close(engine, run, step, params, actor):
    """``sbir.close-fill``: nothing is left for the analyst: what only a person answers is marked, and the submission says once what is left. The last chunk does both as
    it is written, so this has something to do when there was no chunk at all (a template with no fields, or with a person's alone). ``{"left", "summary"}``."""
    hub, ref = engine.hub, str(run.get("record") or "")
    with hub.db:
        left = _mark_persons(hub, run, actor, ref)
    said = _close(engine, run, ref, once=True)
    return {"left": left, "summary": (f"{left} field(s) are for a person to answer, marked {MARK} in red." if left else "Every part is filled.") + said}


# ------------------------------------------------------------------------------------------------------------ action
def act_fill_document(engine, run, step, params, actor):
    """``sbir.fill-document``: the unread automation of the edge out of the analyst's step (``filled``; ``UNREAD`` in
    ``pack.py``). It works out the chunk the analyst was shown again (document control's ``package_fields.next_to_fill``), and
    writes each answered field of it, and only those, into that one draft document (``fill_document``), each field the analyst
    left empty marked ``{REQUIRES INPUT}`` in red, the document's history saying the analyst agent filled them. What a field
    already holds is never written over. The notes (:func:`_notes`) are written into the document by the same call, each a comment
    at its first field, by the name of whoever answered. What concerns the chunk as a whole (``gaps``), a citation or a figure
    left out and a note that could not be placed are one comment on the submission, written by the workflow itself (the analyst
    agent is a web agent: Nova refuses it a comment), and marked as words written after reading words from outside when an agent
    said them (a person's hand-in says "what is still not known", and names no agent). When nothing is left to fill, the closing
    comment counts what is left for a person (:func:`_close`). When no chunk is left to begin with (a template with no fields),
    it writes nothing and says so: the workflow's next step finds nothing left and goes on to the SME. It raises, in words, when a
    chunk is shown and it writes and marks nothing (the chunk is already as the answers would make it), so the workflow's
    ``on_fail`` takes the run to the SME and the run never loops. A ``[[DOC-12]]`` in an answer is taken out of the words
    (``answers_of``) and kept as the field's source when the visit was shown that document (``_sources``): the fill-in form and the
    document's history say it beside the field, by the name of whoever answered; one it was not shown is dropped, named in the comment.
    With ``left_blank`` the chunk's document is not written in: it is marked as intentionally left blank, with that reason, for whoever
    answered (``by``), by document control's own rule (``left_blank.mark``: of an agent, only a document its template says is needed at
    times and that nobody has written in, or it raises), and the next chunk is the next document's. A field that signs or certifies
    (:func:`signs`) is marked for a person whatever an agent answered. The ``rows`` are added to the tables of that one document in the
    same version (:func:`_sort_rows`), and a table grows once, so no later answer adds them again.
    ``{"written": n, "marked": m, "rows": r, "document": "Document/<id>", "summary"}``, and for a workbook with formulas ``checked`` and
    ``errors``, what it shows once it is calculated (document control's ``check_workbooks``)."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    rtype = ref.split("/", 1)[0]
    pkg = hub.records.read(*ref.split("/", 1)) if "/" in ref and hub.is_a(rtype, "SbirPackage") else None
    if pkg is None:
        raise ValueError("sbir.fill-document: the run is about an SBIR submission")
    key = hub.key_of(ref) or ref
    if not hub.at_start(pkg):
        raise ValueError(f"{key} is {pkg.get('status')}, not drafting: its fields are left as they are")
    lib = _lib(hub)
    chunk = lib.next_to_fill(hub, ref)
    if not chunk:   # a template with no fields, or every field filled: nothing to write, and the submission goes on to the SME
        with hub.db:   # only a person's fields left (the template's definitions): marked in every document
            left = _mark_persons(hub, run, actor, ref)
        said = _close(engine, run, ref, once=True)
        return {"written": 0, "marked": 0, "document": "", "summary": f"No field of {key} is left to fill."
                + (f" {left} field(s) are for a person to answer, marked {MARK} in red." if left else "") + said}
    shown = [str(f["key"]) for f in chunk["fields"]]
    pairs, _ = answers_of(params.get("fields"))
    given: dict[str, str] = {}
    cited: dict[str, list[str]] = {}
    for tag, value, named in pairs:
        if tag in shown and tag not in given:
            given[tag], cited[tag] = value, named
    by_person = str(params.get("by_kind") or "") == "person"   # a person handed the chunk in: no visit read documents for them
    if (why := _note_words(params.get("left_blank"))):
        return _leave_blank(engine, run, actor, ref, chunk, why, params, by_person)
    values = {t: v for t, v in given.items() if v and not _placeholder(v)}
    if not by_person:
        values = {t: v for t, v in values.items() if not signs(t, next(f["title"] for f in chunk["fields"] if str(f["key"]) == t))}
    empty = set(shown)   # every tag of the chunk still unfilled after the write is marked for a person: one it left out or empty, and one whose answer the document refused (a sentence for a date)
    docref = str(chunk["document"])
    doc = hub.records.read(*docref.split("/", 1))
    if doc is None:
        raise ValueError(f"The document {docref} of the chunk is gone")
    agent = _one(params.get("agent")) or "the analyst agent"
    said = f"Filled by {agent}" if str(params.get("by_kind") or "") == "person" else FILLED_BY
    rows, rows_bad = _sort_rows(hub, doc, chunk.get("tables") or [], params.get("rows"), values, by_person) if params.get("rows") else ([], [])
    cites = {**{t: cited[t] for t in values}, **{f"row {i}": r["cited"] for i, r in enumerate(rows)}}   # "row 0" is no field's tag
    sources, dropped = ({}, []) if by_person else _sources(engine, run, cites, step)
    rows = [{**r, "from": sources.pop(f"row {i}", [])} for i, r in enumerate(rows)]
    notes = _notes(hub, doc, shown, values, params.get("notes"), by_person)
    for tag in dict.fromkeys(t for t, _, _ in rows_bad if t in shown):   # said where the table is
        its = [b for b in rows_bad if b[0] == tag]
        notes.append({"keys": [tag], "text": f"{KINDS['check']}: {ROWS_OUT}{_nameless(_rows_said(its))}"})
    rows_bad = [b for b in rows_bad if b[0] not in shown]                # nowhere in the document to say it
    good, bad = {}, []
    if str(params.get("figures") or "").strip() and not by_person:   # figures the analyst drew: data, checked by document control
        good, bad = _templates(hub).sort_figures(params.get("figures"), [str(f["key"]) for f in chunk["fields"] if f.get("figure")], shown)
        notes += [{"keys": [tag], "text": f"{KINDS['check']}: {FIGURE_OUT}{_nameless(_short(why))}"} for tag, why in bad if tag in shown]
        bad = [(tag, why) for tag, why in bad if tag not in shown]      # nowhere in the document to say it
    with hub.db:   # a document that cannot be written leaves the submission as it was
        got = lib.fill_document(hub, actor, docref, doc, values, mark=empty, run_id=run.get("id"), said=said,
                                source="" if by_person else sources,   # a person's words are said as they always were, with no source
                                by=agent, notes=notes, rows=rows, bold=True)
        written, marked = len((got or {}).get("filled") or []), len((got or {}).get("marked") or [])
        if not written and not marked:
            raise ValueError(f"Nothing could be written into {chunk.get('key') or docref}: the analyst's answers changed none of its fields")
        person = list((got or {}).get("person") or [])   # this document's fields the template says a person answers: marked, never written
        _mark_persons(hub, run, actor, ref)   # the last chunk: a person's fields in every document are marked too
        unplaced = _unplaced(list((got or {}).get("unplaced") or []))
    added = int((got or {}).get("rows") or 0)
    rows_bad += [("", " | ".join(r["cells"])[:ROW_SHOWN], why) for r, why in (got or {}).get("rows_left") or []]
    rows_out = _nameless(f"Rows left out, for a person to add if they are needed. {_rows_said(rows_bad)}") if rows_bad else ""
    drew, refused = _draw_figures(engine, run, step, actor, docref, good, bad)
    found, sums = lib.check_workbooks(hub, [docref])[docref]   # a workbook calculated once: an error value is told, and stops nothing
    gaps = str(params.get("gaps") or "").replace("@", "").strip()   # a comment that names nobody
    left_out = ""
    if dropped:   # a citation of a document it was not shown: no source, and said once beside the gaps (at most MAX_LEFT_OUT names)
        more = f" and {len(dropped) - MAX_LEFT_OUT} more" if len(dropped) > MAX_LEFT_OUT else ""
        left_out = f"{agent} named documents it was not shown, so they are left out as sources: " + ", ".join(dropped[:MAX_LEFT_OUT]) + more + "."
    name = chunk.get("key") or docref
    commented = ""
    if gaps or left_out or refused or unplaced or rows_out:
        heading = "what is still not known" if by_person else "what the analyst agent could not establish"
        commented = _comment(engine, run, ref, " ".join(x for x in (
            f"{name}: {heading}. {gaps}"[:MAX_GAPS + 200] if gaps else f"{name}:", left_out, refused, rows_out, unplaced) if x),
            by_person=by_person or not (gaps or left_out or unplaced or refused or rows_out),   # only Nova's own words are not marked as from outside
            says=" Its gaps are a comment on the submission." if gaps else " The documents left out are a comment on the submission."
            if left_out else " The figures left for a person are a comment on the submission." if refused
            else " The rows left out are a comment on the submission." if rows_out
            else " The notes that could not be placed are a comment on the submission.")
    if lib.next_to_fill(hub, ref) is None:   # nothing is left to fill: one count of what is left for a person
        commented += _close(engine, run, ref)
    unanswered = marked - len(person) if person else marked
    return {"written": written, "marked": marked, "rows": added, "document": docref, **(found or {}),
            "summary": f"Wrote {written} field(s) of {name} in {key}" + (f", added {added} row(s) to its tables" if added else "") + (f", and {drew}" if drew else "")
                       + (f", and marked {unanswered} the analyst could not answer {MARK} in red for a person" if unanswered else "")
                       + (f", and marked {len(person)} the template says a person answers" if person else "") + "." + commented
                       + (f" {sums}" if sums else "")}


def _leave_blank(engine, run, actor, ref: str, chunk: dict, why: str, params: dict, by_person: bool) -> dict:
    """Mark the chunk's document as intentionally left blank for whoever answered (``by``), comment what they said of the chunk as a
    whole (``gaps``), and close the filling when nothing is left."""
    hub, docref = engine.hub, str(chunk["document"])
    with hub.db:   # refused in words: the submission is left as it was, and the run goes on to the SME
        got = _blanks(hub).mark(engine, actor, docref, why, str(params.get("by") or ""), run.get("id"))
        _mark_persons(hub, run, actor, ref)
    gaps, said = str(params.get("gaps") or "").replace("@", "").strip(), ""
    if gaps:
        said = _comment(engine, run, ref, f"{chunk.get('key') or docref}: {gaps}"[:MAX_GAPS + 200], by_person=by_person, says=" Its gaps are a comment on the submission.")
    if _lib(hub).next_to_fill(hub, ref) is None:
        said += _close(engine, run, ref)
    return {"written": 0, "marked": 0, "document": docref, "left_blank": True, "summary": got["summary"] + said}


def _nameless(words: str) -> str:
    """``words`` for a comment that names nobody and gives no address: what the analyst wrote in a figure is its own text."""
    return re.sub(r"\S*(?:://|\bwww\.)\S*", "(an address)", words.replace("@", ""), flags=re.I)


def _draw_figures(engine, run, step, actor, docref: str, good: dict, bad: list) -> tuple[str, str]:
    """The figures the analyst gave, as document control sorted them (``templates.sort_figures``): the ``good`` drawn just after
    their fields in the chunk's document by one call of ``dms.fill-document``, and the ``bad`` that have no field there, with any
    the drawing itself refuses, named with why, for a person to make. Only a field of the chunk that can take a figure does: a
    figure replaces what a field holds of earlier figures, and other fields are not this step's. The fields' words are already
    written, and nothing here undoes them or fails the action. ``(what was drawn, what was left out)``, either may be empty."""
    from nova.hub import HubError
    templates, bad = _templates(engine.hub), list(bad)

    def draw(some: dict) -> None:
        templates.act_fill_document(engine, run, step, {"document": docref, "figures": some}, actor)

    drawn = len(good)
    if good:
        try:
            draw(good)
        except (ValueError, HubError):   # what sorting cannot see, such as no Graphviz: one at a time, so it costs only itself
            drawn = 0
            for tag, spec in good.items():
                try:
                    draw({tag: spec})
                    drawn += 1
                except (ValueError, HubError) as e:
                    bad.append((tag, str(e).removeprefix(f"Figure {tag}: ")))
    said, more = _figures_bad(bad)
    left = " ".join(f"Figure {tag}: {why}" if tag else why for tag, why in said)
    if more:
        left += " Also left out: " + ", ".join(more) + "."
    return "drew its figures" if drawn else "", _nameless(f"Figures left out, for a person to make. {left}") if bad else ""


def _comment(engine, run, ref: str, words: str, by_person: bool, says: str) -> str:
    """A comment on the submission, written by the workflow itself (the analyst agent is a web agent: Nova refuses it a comment), marked
    as words written after reading words from outside unless ``by_person`` (a person's hand-in, or only Nova's own words). What to say
    of it in the summary (``says``), or that it could not be written (the fields are written whatever happens to a note)."""
    try:
        from nova.hub import Denied, Invalid, NotFound
        from nova.live import live_of
        words = words if len(words) <= MAX_COMMENT else words[:MAX_COMMENT - 1] + "\u2026"   # a long one is cut, not lost
        live_of(engine.hub).comment(engine.automation_actor(run), ref, words, run=str(run.get("id") or ""), outside=not by_person)
        return says
    except (Denied, Invalid, NotFound):
        return " A comment on the submission could not be written."
