"""Document control, templates: a released Word document with fill-in fields (content controls) is filled through
Collabora and filed as a new draft document. This file holds what the dms-template-fill workflow runs: the start
guard, the action that reads the template's fields, the guard on the values a person or an agent gives, the action
that fills the file and files the draft, and the stand-in answer.

A document made from a template (a package's copy) is filled where it stands: the dms-document-fill
workflow reads the draft's own fields, a person or an agent holding document-author gives their values, and
``dms.fill-document`` writes them into the draft's own file, which any workflow's edge may also call.

Collabora's side of it is ``collabora.py``, beside this file; what a template is, who may fill one and where the result
goes is said here."""

import contextlib
import io
import json
import re
import time
import zipfile
from html import unescape

from nova import agent_writes, filetext, hooks, keylinks, limits, notices, schema, word_fields
from nova import workflows as wfmod
from nova.actions import KeptApart
from nova.hub import Denied, Invalid

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
KINDS = {"plain-text": "text", "rich-text": "text (its words only, no formatting)", "drop-down-list": "one of its choices",
         "combo-box": "one of its choices, or other words", "date": "a date as it should read in the document"}
MAX_TEXT = 6000  # characters of the template's words handed to whoever fills it
MAX_VALUES = 200000  # characters of an answer (the skill's field says the same)
MAX_FIELD = 100000  # characters of one field's words, asked on its own (a section of a proposal may be long)
# the names a field of the form is never given (a field's name is the answer's key: these are the way a task ended, the
# one JSON object of all the values, and what Nova keeps beside an answer)
SHOWN = "shown_file"   # the hidden field of the fill-in form: the file its boxes were read from
FILLED = "Already filled"   # the heading the form folds the filled fields under
_KEPT = frozenset({SHOWN, "values", "outcome", "comment", "by", "by_kind", "by_name", "event", "approved_by", "signature",
                   "meaning", "each", "person"})


def _cool():
    return lib.docfill   # noqa: F821


def _ref(v) -> str:
    return schema.ref_text(v)


def template_problems(hub, doc: dict | None) -> list[str]:
    """Why ``doc`` (a Document record) is not one that can be filled now, in words; [] when it can. Only a document in
    force that its author marked as a template, with a Word file, is filled: a draft or a superseded template is not,
    and a Word template is not filled where Collabora is not set up (a PowerPoint template is filled by Nova itself)."""
    if doc is None:
        return ["There is no such document."]
    name = hub.short_title(doc)
    if not doc.get("template"):
        return [f"{name} is not a template: its author marks a document as one on its page (Template)."]
    if not hub.marked(doc, "in_force"):
        return [f"{name} is a template that is not in force (it is {doc.get('status') or 'new'}): only a released "
                f"template is filled."]
    att = doc.get("file") if isinstance(doc.get("file"), dict) else None
    if not att or not att.get("blob"):
        return [f"{name} has no file: a template is a Word file (.docx) or a PowerPoint file (.pptx) with fill-in fields."]
    ext = _ext(att)
    if ext not in ("docx", "dotx", "pptx", "potx"):
        return [f"{name}'s file is not a Word document (.docx or .dotx) or a PowerPoint presentation (.pptx or .potx): only a "
                f"Word or PowerPoint template is filled here (a Word, Excel or PowerPoint template is made into documents by Use "
                f"this template)."]
    if ext in ("docx", "dotx") and not _cool().convert_url():
        return [_cool().NOT_CONFIGURED]
    return []


def _ext(att: dict) -> str:
    return filetext.extension(att.get("name") or "") or _cool().extension("", att.get("contentType") or "")


def start_guard(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-template-fill: said in words before anything is made."""
    ref = str((ctx.get("run") or {}).get("record") or "")
    doc = _document(hub, ref)
    if hub is None:
        return []
    if not str(values.get("title") or "").strip():
        return ["Give the new document a title."]
    return template_problems(hub, doc)


def _document(hub, ref: str) -> dict | None:
    """The document ``ref`` names (any kind of document), or None: it names none, or something else."""
    if hub is None or "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "Document"):
        return None
    return hub.records.read(*ref.split("/", 1))


def _template(hub, ref: str) -> tuple[dict, bytes, str]:
    """The released template, its file's bytes and the file's extension (``docx``, ``dotx``, ``pptx`` or ``potx``), or a ValueError in words."""
    ref = _ref(ref)
    doc = _document(hub, ref)
    problems = template_problems(hub, doc)
    if problems:
        raise ValueError(problems[0])
    got = hub.db.get_file(doc["file"]["blob"])
    if got is None:
        raise ValueError(f"{hub.short_title(doc)}'s file is not there.")
    return doc, got[0], _ext(doc["file"])


def _paragraph_tags(xml_data: bytes) -> dict[str, bool]:
    """The tags of the rich-text fields that sit on a line of their own (block level): a new line in their value starts a
    new paragraph. {} when the document part cannot be read."""
    try:
        flat = lib.office_flip   # noqa: F821
        with zipfile.ZipFile(io.BytesIO(xml_data)) as zf:
            text = flat.xml_text(zf, flat.main_part(zf, "word/document.xml"))
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError):
        return {}
    return {c.tag: True for c in lib.word_controls.scan(text or "") if c.block and c.tag}   # noqa: F821


BOLD_SAID = "**Two asterisks** around words make them bold; use it for names or amounts that matter, not for whole sentences."


def _held_words(data: bytes) -> dict[str, str]:
    """What each fill-in field of a Word document holds now (its words, a line for each paragraph, by tag): only a field with words of its own, not one that
    shows the template's guidance, is empty or is marked {REQUIRES INPUT}."""
    try:
        flat = lib.office_flip   # noqa: F821
        wc = lib.word_controls   # noqa: F821
        zf = flat.open_zip(data)
        texts = [flat.xml_text(zf, part) or "" for part in lib.package_fields._word_parts(zf)]   # noqa: F821
        found = [(xml, c) for xml in texts for c in wc.scan(xml) if wc.is_field(c)]
        unfilled = {c.tag for _, c in found if wc.state(c) != "filled"}   # a tag in two places is unfilled when either is
        return {c.tag: wc.held_text(xml, c) for xml, c in found if c.tag not in unfilled}
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError):
        return {}


def form_names(tags: list[str]) -> list[str]:
    """The name each tag is asked under, in order: a form's field is named in lower-case letters, digits and ``_`` (a tag
    is free words), so ``Project title`` is ``project_title``; one that would start with a digit, be empty or be a name the
    answer keeps for itself (:data:`_KEPT`) starts ``field_``, and a second tag that comes out the same gets ``_2``. The same
    tags in the same order always give the same names: they are how an answer's words find their tag again."""
    out, seen = [], set()
    for t in tags:
        base = re.sub(r"[^a-z0-9]+", "_", str(t).lower()).strip("_")[:48]
        if not base or not base[0].isalpha() or base in _KEPT:
            base = f"field_{base}".rstrip("_")
        name, n = base, 2
        while name in seen:
            name, n = f"{base}_{n}", n + 1
        seen.add(name)
        out.append(name)
    return out


def field_title(tag: str) -> str:
    """A field's title when its author gave it none: its tag in words (``proposal_key`` is "Proposal key")."""
    words = " ".join(re.sub(r"[_\-]+", " ", str(tag)).split())
    return (words[:1].upper() + words[1:])[:200]


def _filled_by(src: str | None, who: str | None) -> tuple[str, list[dict]]:
    """What the fill-in form says beside a field Nova filled: where its words came from, and who wrote them when a member did; and
    where in those words the documents' keys stand (``nova/keylinks.py``), for the page to link where the reader may open the
    document. ``src`` is what Nova kept of the sources (``package_fields``: the keys it checked, joined as ``DOC-12 and DOC-31``);
    only a member's line (``who``) has keys, and only a part of it that is a key is marked, so nothing else is ever a link."""
    if who:
        if not src:
            return f"Written by {who}, no document named: change it here if it is not right.", []
        return keylinks.join([f"Filled by {who} from ", _keys_said(src), ": change it here if it is not right."], "")
    return (f"Filled from {src}: change it here if it is not right." if src else
            "Filled when the document was made: change it here if it is not right."), []


def _keys_said(src: str) -> tuple[str, list[dict]]:
    """The sources of a field as ``package_fields`` kept them (``DOC-12, DOC-31 and DOC-40``), each part that is a key marked."""
    parts = re.split(r"(, | and )", src)
    return keylinks.join([(p, [{"at": 0, "key": p}]) if keylinks.KEY.fullmatch(p) else p for p in parts], "")


def _count(limit: dict | None, words) -> str:
    """``Now 1,680 of 3,000 characters.`` of the words a field holds, counted as ``field_definitions.value_problems``
    counts them against the limit; empty when it holds none or has no limit in words or characters."""
    text, limit = str(words or "").strip(), limit or {}
    if not text:
        return ""
    if "words" in limit:
        return f"Now {len(text.split()):,} of {int(limit['words']):,} words."
    if "characters" in limit:
        return f"Now {len(text):,} of {int(limit['characters']):,} characters."
    return ""


def definition_help(d: dict | None, words: str = "") -> str:
    """A field's definition as the help of the form that asks a person for it: ``What goes in it. For example: ... Limit: ...
    Source: ...`` (each sentence only when the definition has it, closed with a full stop); empty when it has none of these.
    With ``words`` (what the field holds now), a limit in words or characters is followed by the count: ``Now 1,680 of 3,000
    characters.``"""
    if not d:
        return ""

    def stop(words: str) -> str:
        words = " ".join(str(words or "").split())
        return words + ("" if not words or words.endswith((".", "!", "?", "…", ":")) else ".")
    pf = lib.package_fields   # noqa: F821
    parts = [stop(d.get("what")), f"For example: {stop(d['example'])}" if d.get("example") else "",
             f"Limit: {pf.limit_words(d.get('limit'))}." if pf.limit_words(d.get("limit")) else "",
             _count(d.get("limit"), words),
             f"Choose from: {'; '.join(d['choices'])}." if d.get("choices") else "",
             f"Source: {stop(d['source'])}" if d.get("source") else ""]
    return " ".join(p for p in parts if p)


def _in_box(words: str | None, limit: int, said: list) -> dict:
    """What a field already holding words adds to its form spec: folded with the other filled ones, its box holding the
    words. Words longer than the box takes are not put in it (sent back cut, they would cut the field): said instead."""
    if words is None:
        return {}
    if len(words) > limit:
        said.append(f"It holds more than {limit} characters, so its words are not shown here: leave it empty to keep them.")
        return {"group": FILLED}
    return {"group": FILLED, "default": words}


def _unfilled_first(form: list[dict]) -> list[dict]:
    return sorted(form, key=lambda spec: bool(spec.get("group")))


def _form(fields: list[dict], controls: dict[str, str], current: dict | None = None, sources: dict | None = None) -> list[dict]:
    """The form a person fills (``fields_from`` of the step that asks): a field for each fill-in field, labelled by its
    title in Word (its tag in words when it has none), what it holds or shows now and the words it takes as the field's
    help, said in plain words and never as the tag. A field that already holds words (``current``: tag -> its words in the
    file now) starts with them in its box and comes after the unfilled ones, folded (:data:`FILLED`). One Nova filled and
    nobody has changed since (``sources``: tag -> ``{"from", "by"}``) says where its words came from (``Filled from DOC-12``);
    one a member wrote from what it read says who and from which documents (``Filled by Ana from DOC-12 and DOC-31``), or that
    it named none (``Written by Ana, no document named``). Words for a text
    field (a line break or a new paragraph kept), a line for a choice or a date; none is required (left empty, a field
    stays as it is, still to fill).

    A field its template defines (dms 66: ``definition``, see ``field_definitions.py``) has the definition as its help, in place of
    the template's guidance: what goes in it, then ``For example: ...``, ``Limit: ...`` and the ``Source`` the answer comes from, and
    its label ends ``(required)`` unless the definition says it is not required. One whose definition says none of these keeps the guidance (a field that holds words or is marked says that, and then the definition).
    A field with a limit that holds words says its count against it (:func:`definition_help`)."""
    out = []
    for f in fields:
        multi = controls.get(f["tag"]) in ("plain-text", "rich-text")
        words = (current or {}).get(f["tag"])
        pre = (sources or {}).get(f["tag"]) if words is not None else None
        said = []
        if pre:
            said.append(_filled_by(pre.get("from"), pre.get("by")))
        elif lib.word_controls.MARK in (f.get("guidance") or ""):   # noqa: F821 - nobody could answer it: it needs a person's words
            said.append(f"Marked {lib.word_controls.MARK}: it needs your input.")   # noqa: F821
        if (shown := definition_help(f.get("definition"), words or "")):   # what the template's author wrote down for this field, said whatever it holds
            said.append(shown)
        elif not said and words is None and f.get("guidance"):   # the template's own words, closed with a full stop so the next sentence is one
            g = f["guidance"].rstrip()
            said.append(f"The template shows: {g}" + ("" if g.endswith((".", "!", "?", "…", ":")) else "."))
        if f.get("times", 1) > 1:
            said.append(f"It appears {f['times']} times; each gets these words.")
        said.append(f"It takes {f['kind']}.")
        label = (f.get("alias") or field_title(f["tag"]))[:200]
        if (f.get("definition") or {}).get("required"):
            label = label[:190] + " (required)"
        limit = MAX_FIELD if multi else 500
        held = _in_box(words, limit, said)
        help_, links = keylinks.join(said)
        out.append({"name": f["name"], "label": label, "type": "text" if multi else "string",
                    "help": help_, "max_length": limit, **({"help_links": links} if links else {}), **held})
    return _unfilled_first(out)


def read_fields(data: bytes, ext: str = "docx", current: bool = False, sources: dict | None = None,
                definitions: dict | None = None) -> dict:
    """What a doer is told of a template (a ``.docx``, or a ``.dotx``, read as the document it makes): ``fields`` (one per
    tag: ``tag``, ``name``: what the form asks it as (:func:`form_names`), ``alias``, ``kind``, ``times`` it appears,
    ``guidance``: the placeholder text the template shows in it, ``around``: the template's own words by it), ``form``:
    the field specs a person fills, one for each (:func:`_form`), ``skipped`` (what is left alone, in words) and ``text``:
    the template's words, cut at :data:`MAX_TEXT`. A new line in a value is a line break; in a field that sits on a line
    of its own it starts a new paragraph (its ``kind`` says so). ``current``: the form is for the document's own fields, so
    each box starts with what its field holds now, and ``sources`` says where Nova's words came from (:func:`_form`). ``definitions``: the definitions of the package the document is in
    (``package_fields.definitions_of``): each field it defines also has ``definition``, which the form uses as its help and the guard
    holds the answer to. Raises the Collabora error, in words."""
    cool = _cool()
    data, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821 - Collabora is never asked about a template type
    controls = cool.structure(data, "docx")
    around: dict[str, list[str]] = {}
    guidance: dict[str, str] = {}
    for c in filetext.docx_controls(data):
        lines = around.setdefault(c["tag"], [])
        if c["around"] not in lines and len(lines) < 3:
            lines.append(c["around"])
        if c["placeholder"] and not guidance.get(c["tag"]):
            guidance[c["tag"]] = c["placeholder"]
    blocks = _paragraph_tags(data)
    fields, skipped, kinds = {}, [], {}
    for c in controls:
        who = c["alias"] or c["tag"] or f"field {c['index'] + 1}"
        if not c["tag"]:
            skipped.append(f"{who} has no tag, so it cannot be filled: its author gives it one in Word.")
        elif c["type"] in cool.FILLABLE:
            kind = KINDS.get(c["type"], c["type"])
            if blocks.get(c["tag"]):  # (Collabora lists such a field as plain text: the part says what it is)
                kind = "text (a new line starts a new paragraph)"
            elif c["type"] in ("plain-text", "rich-text"):
                kind += "; a new line is a line break"
            f = fields.setdefault(c["tag"], {"tag": c["tag"], "alias": c["alias"], "kind": kind, "times": 0,
                                             "guidance": guidance.get(c["tag"], ""), "around": around.get(c["tag"], [])})
            f["times"] += 1
            kinds.setdefault(c["tag"], c["type"])
        else:
            what = cool.SKIPPED.get(c["type"]) or f"a field of a kind ({c['type'] or 'unknown'}) that is not filled"
            skipped.append(f"{who} is {what}: it stays as the template has it.")
    text = cool.convert(data, "docx", "txt")
    words = text.decode("utf-8", "replace").lstrip("\ufeff").strip() if text else ""
    found = list(fields.values())
    for f, name in zip(found, form_names([f["tag"] for f in found])):
        f["name"] = name
        if (d := lib.package_fields.definition_of(definitions, f["tag"])):   # noqa: F821
            f["definition"] = d
    form = _form(found, kinds, _held_words(data) if current else None, sources)
    if (first := next((s for s in form if s["type"] == "text"), None)):   # said once, of a Word file only
        first["help"] += f" {BOLD_SAID}"
    return {"fields": found, "form": form, "skipped": list(dict.fromkeys(skipped)),
            "text": words[:MAX_TEXT] + (" ..." if len(words) > MAX_TEXT else "")}


SHEET_TAKES = {"text": "text", "number": "a number", "date": "a date (like 2026-12-31)"}


def read_sheet_fields(data: bytes, current: bool = False, sources: dict | None = None, definitions: dict | None = None) -> dict:
    """What a doer is told of a workbook, in the shape :func:`read_fields` gives for a Word document, so one form and one check
    serve both: a field for each ``fill_`` name of one cell (its ``tag`` is the name without ``fill_``; ``takes`` says whether
    its cell takes text, a number or a date), labelled by the name in words, with where the cell is (``Inputs!B2``), the words
    beside it, what the sheet's own input message says and what it holds or is marked as now, below it. A name that is a table
    is ``skipped`` in words: it is written in the office editor. ``current`` and ``sources`` are as :func:`read_fields` has
    them. ``definitions``: as :func:`read_fields` has it; a
    field it defines has ``definition``, its help says what goes in it, and its label ends ``(required)``. No call is made to Collabora."""
    xf = lib.xlsx_fill   # noqa: F821
    flat = lib.office_flip   # noqa: F821
    data, _ = flat.template_to_document(data, "xltx")
    got = xf.read_fields(data)
    every = xf.field_states(data)
    states = {fd.alias: st for fd, st in every}
    held = lib.package_fields.held_words(data, "xlsx") if current else {}   # noqa: F821
    ranges = {fd.alias: fd for fd, _ in every if fd.is_range}
    fields, form = [], []
    names = form_names([f["alias"] for f in got["fields"] if f["alias"] not in ranges])
    skipped = list(got["skipped"]) + [
        f"{fd.title} is a table ({fd.cells}): its rows are written in the office editor (Edit)." for fd in ranges.values()]
    for f, name in zip((f for f in got["fields"] if f["alias"] not in ranges), names):
        tag, kind = f["alias"], f["kind"]
        around = [w for w in (f["labels"].get("left"), f["labels"].get("above")) if w]
        defined = lib.package_fields.definition_of(definitions, tag)   # noqa: F821
        fields.append({"tag": tag, "name": name, "alias": xf.human(tag), "kind": SHEET_TAKES.get(kind, kind), "takes": kind,
                       "times": 1, "guidance": f["guidance"], "around": around[:3], "cell": f["cells"],
                       **({"definition": defined} if defined else {})})
        said = []
        words = held.get(tag)
        if words is not None and (pre := (sources or {}).get(tag)):
            said.append(_filled_by(pre["from"], pre["by"]))
        elif states.get(tag) == "marked":
            said.append(f"Marked {lib.package_fields.MARK}: it needs your input.")   # noqa: F821
        if f["labels"].get("left"):
            said.append(f"The cell beside it says: {f['labels']['left']}.")
        if (shown := definition_help(defined, held.get(tag, ""))):
            said.append(shown)
        elif f["guidance"]:
            said.append(f"The sheet says: {f['guidance'].rstrip('.')}.")
        said.append(f"It is {f['cells']} and takes {SHEET_TAKES.get(kind, kind)}.")
        box = _in_box(words, 500, said)
        help_, links = keylinks.join(said)
        spec = {"name": name, "label": xf.human(tag)[:190] + (" (required)" if (defined or {}).get("required") else ""),
                "type": "text" if "\n" in (words or "") else "string", "help": help_, "max_length": 500, **({"help_links": links} if links else {}), **box}
        form.append(spec)
    return {"fields": fields, "form": _unfilled_first(form), "skipped": list(dict.fromkeys(skipped)), "text": got["text"]}


def fill_sheet(data: bytes, values: dict) -> bytes:
    """The workbook with ``values`` (``{tag: text}``, the tag the name without ``fill_``) written into its cells: a blank text
    leaves its cell as it is, and so does a text the cell already holds (it is not written again, which would turn a number
    into text). A cell that was marked {REQUIRES INPUT} given words has its red taken off. A ValueError in words, before
    anything is written, when nothing is given, or a value is not of the kind its cell takes."""
    xf = lib.xlsx_fill   # noqa: F821
    held = xf.field_words(data)
    todo = {k: v for k, v in values.items() if str(v).strip() and (k not in held or _words_of(v) != _words_of(held[k]))}
    if not any(str(v).strip() for v in values.values()):
        raise ValueError("There is nothing to put in the workbook: every field was left empty.")
    return xf.fill(data, todo) if todo else data


def read_slide_fields(data: bytes, current: bool = False, sources: dict | None = None, definitions: dict | None = None) -> dict:
    """What a doer is told of a presentation (a ``.pptx``, or a ``.potx`` read as the presentation it makes), in the shape
    :func:`read_fields` gives for a Word document, so one form and one check serve all: a field for each ``fill_`` shape (its
    ``tag`` is the name without ``fill_``; ``slide`` is where it is, ``guidance`` the shape's alt text or the placeholder it
    shows), labelled by the name in words, with what it holds or is marked as now, below it. A shape that is not a text shape is
    ``skipped`` in words. ``current``, ``sources`` and ``definitions`` are as :func:`read_sheet_fields` has them. No call is made to
    Collabora."""
    pf = lib.pptx_fill   # noqa: F821
    flat = lib.office_flip   # noqa: F821
    data, _ = flat.template_to_document(data, "potx")
    shapes = pf.shapes(data)
    held = lib.package_fields.held_words(data, "pptx") if current else {}   # noqa: F821
    unique, skipped = {}, []
    for s in shapes:
        if not s.has_text:
            skipped.append(f"{s.name} on slide {s.slide} is not a text shape: it stays as the template has it.")
        else:
            unique.setdefault(s.key.casefold(), []).append(s)
    names = form_names([v[0].key for v in unique.values()])
    fields, form = [], []
    for group, name in zip(unique.values(), names):
        s = group[0]
        tag = s.key
        defined = lib.package_fields.definition_of(definitions, tag)   # noqa: F821
        fields.append({"tag": tag, "name": name, "alias": field_title(tag), "kind": "text (a new line starts a new paragraph)",
                       "takes": "text", "times": len(group), "guidance": s.guidance, "around": [f"slide {s.slide}"],
                       "slide": s.slide, **({"definition": defined} if defined else {})})
        said = []
        words = held.get(tag)
        if words is not None and (pre := (sources or {}).get(tag)):
            said.append(_filled_by(pre["from"], pre["by"]))
        elif s.state == "marked":
            said.append(f"Marked {lib.package_fields.MARK}: it needs your input.")   # noqa: F821
        if (shown := definition_help(defined, words or "")):
            said.append(shown)
        elif s.guidance:
            said.append(f"The template shows: {s.guidance.rstrip('.')}.")
        if len(group) > 1:
            said.append(f"It appears {len(group)} times; each gets these words.")
        said.append(f"It is on slide {s.slide} and takes text.")
        box = _in_box(words, MAX_FIELD, said)
        help_, links = keylinks.join(said)
        spec = {"name": name, "label": field_title(tag)[:190] + (" (required)" if (defined or {}).get("required") else ""),
                "type": "text", "help": help_, "max_length": MAX_FIELD, **({"help_links": links} if links else {}), **box}
        form.append(spec)
    words = pf.text_of(data)
    return {"fields": fields, "form": _unfilled_first(form), "skipped": list(dict.fromkeys(skipped)),
            "text": words[:MAX_TEXT] + (" ..." if len(words) > MAX_TEXT else "")}


def fill_slides(data: bytes, values: dict) -> bytes:
    """The presentation with ``values`` (``{tag: text}``, the tag the name without ``fill_``) written into its shapes: a blank
    text leaves its shape as it is, and so does a text the shape already holds. A shape that was marked {REQUIRES INPUT} given
    words has its red taken off. A ValueError in words, before anything is written, when nothing is given."""
    pf = lib.pptx_fill   # noqa: F821
    held = pf.field_words(data, lines=True)
    todo = {k: v for k, v in values.items() if str(v).strip() and (k not in held or _words_of(v) != _words_of(held[k]))}
    if not any(str(v).strip() for v in values.values()):
        raise ValueError("There is nothing to put in the presentation: every field was left empty.")
    return pf.fill(data, todo) if todo else data


def fill_template(data: bytes, ext: str, values: dict, bold: bool = False) -> bytes:
    """The ``.docx`` a Word template makes once filled: ``values`` is ``{tag: text}`` (a tag that is not the template's, or
    a template with nothing to write, is a ValueError in words; a blank text leaves its field as it is). ``ext``: ``docx``
    or ``dotx``; a template type has its main part's content type changed first (``template_to_document``), and Collabora is
    only asked about the document. A new line in a text is a line break (Collabora's own way); in a rich-text field that sits
    on a line of its own, Nova writes one paragraph for each line into the document part itself, after Collabora has
    filled the fields (Collabora hands such a field back as a plain-text one, with line breaks), so it is a rich-text field
    again in its place and its paragraph style. ``bold``: the values are what an agent or a person answered, whose
    ``**words**`` are bold (``package_fields.fill_file``)."""
    cool = _cool()
    doc, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821
    controls = cool.structure(doc, "docx")
    have = {c["tag"] for c in controls if c["tag"] and c["type"] in cool.FILLABLE}
    unknown = [t for t in values if t not in have]
    if unknown:
        raise ValueError(f"These are not fields of the template: {', '.join(map(str, unknown))} "
                         f"(its fields are {', '.join(sorted(have))}).")
    return _fill_controls(doc, controls, {k: str(v) for k, v in values.items()}, bold)


def _fill_controls(doc: bytes, controls: list[dict], values: dict, bold: bool | set = False) -> bytes:
    """``doc`` (a ``.docx``) with its controls filled from ``values`` (by tag); ``controls``: what Collabora's structure
    said of ``doc``. Collabora's fill drops a comment marked inside a field it writes, so a field that holds one is written
    by Nova, in every place its tag is, with the marks kept. And Collabora, saving a file, leaves only the first paragraph
    inside a field that holds several and puts the others after it, whether or not it wrote the field: a document with such
    a field has every field written by Nova. So does a document that shows a figure Nova drew, which Collabora would draw
    again at a third of its size. Collabora writes plain words only, so a field whose words have marks that ``bold``
    takes (:func:`_strong`) is written by Nova too."""
    cool, wc, flat = _cool(), lib.word_controls, lib.office_flip   # noqa: F821
    todo = {c["index"]: values[c["tag"]] for c in controls
            if c["tag"] in values and c["type"] in cool.FILLABLE and str(values[c["tag"]]).strip()}
    if not todo:
        raise cool.CollaboraError("There is nothing to put in the template: every field was left empty.")
    zf = flat.open_zip(doc)
    xml = flat.xml_text(zf, flat.main_part(zf, "word/document.xml")) or ""
    asked = {c["tag"] for c in controls if c["index"] in todo}
    noted = {c.tag for c in wc.scan(xml) if c.tag in asked and wc.holds_comment(xml, c)}
    parts = [flat.xml_text(zf, part) or "" for part in lib.package_fields._word_parts(zf)]   # noqa: F821
    held = any(c.block and wc.is_field(c) and len(re.findall(r"<w:p(?=[\s/>])", part[c.inner[0]:c.inner[1]])) > 1
               for part in parts for c in wc.scan(part))
    if held or lib.word_figures.shows(xml):   # noqa: F821
        noted = asked   # Collabora would lose the paragraphs of such a field, or the print picture of a figure
    noted = noted | {c["tag"] for c in controls if c["index"] in todo and _strong(bold, c["tag"])
                     and wc.plain_words(values[c["tag"]]) != str(values[c["tag"]])}
    blocks = {c.tag for c in wc.scan(xml) if c.tag in noted and c.block}
    todo = {c["index"]: todo[c["index"]] for c in controls if c["index"] in todo and c["tag"] not in noted}
    by_tag: dict[str, list] = {}
    for c in wc.scan(xml):
        by_tag.setdefault(c.tag, []).append(c)
    counted = {t: sum(1 for c in controls if c["tag"] == t) for t in {c["tag"] for c in controls}}
    lists = wc.list_styles(flat.xml_text(zf, "word/styles.xml") or "")
    seen: dict[str, int] = {}   # the nth control Collabora lists with a tag is the nth the part holds with it
    lines = []                  # (tag, nth, text): a field on a line of its own that takes paragraphs is given them afterwards
    for c in controls:
        k = seen.get(c["tag"], 0)
        seen[c["tag"]] = k + 1
        mine = by_tag.get(c["tag"], [])
        if (c["index"] in todo and k < len(mine) and len(mine) == counted[c["tag"]]
                and (mine[k].block or wc.several_lines(mine[k], todo[c["index"]], xml, lists))):
            lines.append((c["tag"], k, todo[c["index"]]))
    # Collabora writes every field (a new line becomes a line break): a rich-text field on a line of its own comes back
    # as a plain-text one, and loses its paragraphs. So Nova gives it one paragraph for each line after Collabora has
    # written, in the document part itself. And each field, those that wait for a later step too, has the kind it had.
    out = word_fields.keep_kinds(doc, cool.fill(doc, "docx", todo)) if todo else doc
    if lines:
        zf = flat.open_zip(out)
        main = flat.main_part(zf, "word/document.xml")
        xml = flat.xml_text(zf, main) or ""
        for tag, k, text in lines:
            mine = [c for c in wc.scan(xml) if c.tag == tag]
            if k < len(mine):
                xml = wc.fill_one(xml, mine[k], text) or xml
        out = flat.rewrite(out, {main: xml.encode("utf-8")})
    if noted:
        out = _fill_noted(out, {t: str(values[t]) for t in noted}, blocks, bold)
    return out


def _fill_noted(doc: bytes, values: dict, blocks: set, bold: bool | set = False) -> bytes:
    """``doc`` with each field of ``values`` (``{tag: text}``) written by Nova, keeping the comment marks it holds;
    ``blocks``: the tags of the block-level rich-text fields; they, and a field alone in its paragraph that several lines ask paragraphs of
    (``word_controls.several_lines``), get a paragraph for each line."""
    wc, flat = lib.word_controls, lib.office_flip   # noqa: F821
    zf = flat.open_zip(doc)
    lists = wc.list_styles(flat.xml_text(zf, "word/styles.xml") or "")
    changed = {}
    for part in lib.package_fields._word_parts(zf):   # noqa: F821
        was = xml = flat.xml_text(zf, part) or ""
        for i in reversed(range(len(wc.scan(xml)))):   # a write adds and takes no control, so each keeps its place
            c = wc.scan(xml)[i]
            if c.tag not in values or not wc.is_field(c):
                continue
            text, strong = values[c.tag], _strong(bold, c.tag)
            said = wc.plain_words(text) if strong else text
            choice = (next((v for w, v in wc.list_items(c) if said in (w, v)), None) if c.kind == "drop-down-list" else None)
            got = (wc.choose(xml, c, choice) if choice is not None else
                   wc.fill_one(xml, c, text, strong) if c.tag in blocks or wc.several_lines(c, said, xml, lists) else None)
            xml = got or wc.set_text(xml, c, text, bold=strong) or xml
        if xml != was:
            changed[part] = xml.encode("utf-8")
    return flat.rewrite(doc, changed) if changed else doc


# ------------------------------------------------------------------------------------------------------------ figures
MAX_FIGURES = 12      # figures one fill may draw
MAX_CAPTION = 300     # characters of a figure's caption
_FIGURE_KEYS = {"kind", "source", "caption"}
SORT_SECONDS = 15.0   # what Graphviz may take over all the figures of one sorting (a database transaction waits on it)
SORT_LEAST = 1.0      # and what each graph is given at the least


def _figures_given(params: dict):
    """The ``figures`` a fill action is given: its own param, else the ``figures`` of a task's answer; None when it has none."""
    got = params.get("figures")
    if got is None and isinstance(params.get("answer"), dict):
        got = params["answer"].get("figures")
    return got if got not in (None, "", {}) else None


def _figures_read(raw):
    """``raw`` as what it says: text is read as JSON (a model may fence it), anything else is taken as it is. A
    ``ValueError`` for text that is not JSON. A source may be written over several lines as they are: JSON wants each new line
    in a string as ``\\n``, and whoever writes JSON inside another answer often forgets the second backslash."""
    if not isinstance(raw, (str, bytes)):
        return raw
    try:
        return json.loads(_figures_text(raw), strict=False)
    except RecursionError as e:   # brackets without end
        raise ValueError("nested too deeply") from e


def _figures_text(raw: str | bytes) -> str:
    raw = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()).strip()


_ENTRY = re.compile(r'[\s,]*("(?:[^"\\]|\\.){0,200}")\s*:\s*')
_NEXT_ENTRY = re.compile(r'\}\s*,\s*(?="(?:[^"\\]|\\.){0,200}"\s*:\s*\{\s*"(?:kind|source|caption)"\s*:)')


def _figures_apart(text: str) -> tuple[dict, list[tuple[str, str]]]:
    """The figures of a text that is not JSON as a whole, read one at a time: ``(those that read, [(tag, why)])``. A quote not
    escaped in one source then costs that figure alone. Both empty when it does not start as an object of figures."""
    read, got, bad, at = json.JSONDecoder(strict=False), {}, [], 1
    while text.startswith("{") and (m := _ENTRY.match(text, at)):
        tag = json.loads(m.group(1), strict=False) if "\\" in m.group(1) else m.group(1)[1:-1]
        try:
            spec, at = read.raw_decode(text, m.end())
            if text[at:].lstrip()[:1] not in ("", ",", "}"):
                raise json.JSONDecodeError("Expecting ',' delimiter", text, at)
            got[tag] = spec
        except (ValueError, RecursionError) as e:
            where = f", after {text[max(m.end(), e.pos - 30):e.pos]!r}" if isinstance(e, json.JSONDecodeError) else ""
            got.pop(tag, None)
            bad.append((tag, f'its JSON breaks{where}: write each double quote inside the source as \\", or use single quotes.'))
            after = _NEXT_ENTRY.search(text, m.end())
            if not after:
                break
            at = after.end()
    return got, bad


_NOT_JSON = 'The figures are a JSON object keyed by each text field\'s tag, e.g. {"approach": {"kind": "dot", "source": "digraph { a -> b }"}}.'
_NOT_OBJECT = "The figures are a JSON object keyed by each text field's tag, not a list or a single value."


def _figure_shape(spec) -> str:
    """What is wrong with how one figure is given (``{kind, source, caption?}``), or ``""``; its source is not looked at."""
    if not isinstance(spec, dict):
        return f"give {{kind, source, caption}}, with the kind one of {', '.join(lib.figures.KINDS)}."   # noqa: F821
    extra = sorted(str(k) for k in set(spec) - _FIGURE_KEYS)
    if extra:
        return f"{', '.join(extra)} is not part of a figure (it has kind, source and caption)."
    caption = spec.get("caption")
    if caption is not None and (not isinstance(caption, str) or len(caption) > MAX_CAPTION):
        return f"the caption is text of at most {MAX_CAPTION} characters."
    return ""


def sort_figures(raw, takes, shown=()) -> tuple[dict, list[tuple[str, str]]]:
    """The figures a writer gave (``{tag: {kind, source, caption?}}``, one JSON object as text or already one), sorted before
    anything goes into a document, so that one that is wrong does not cost the others: ``(good, bad)``. ``good`` is
    ``{tag: figure}`` in the order given, as ``dms.fill-document`` takes them; ``bad`` is ``[(tag, why)]``, ``why`` in words
    whoever wrote the figure can act on. A figure is bad when its tag is not one of ``takes`` (the fields that can take one;
    ``shown``, when given, is every field the writer was given, so that the words say which it is), when it comes after the
    :data:`MAX_FIGURES` one fill draws, when it is not a figure, or when ``lib.figures.check`` finds something wrong with its
    source. In a text that is not JSON, the figures that do read are taken and the one where it breaks is bad; an answer that is
    wrong as a whole (no figure reads, not an object) is one entry with the tag ``""``. Nothing is written
    and no PNG is made. It raises for nothing.

    Graphviz has :data:`SORT_SECONDS` in all, so that a writer's twelve graphs cannot hold the caller for two minutes; a
    graph looked at after that is still given :data:`SORT_LEAST`, which any graph a page can show is drawn in."""
    fig = lib.figures   # noqa: F821
    bad: list[tuple[str, str]] = []
    try:
        given = None if isinstance(raw, str) and not raw.strip() else _figures_read(raw)
    except ValueError:
        try:
            given, bad = _figures_apart(_figures_text(raw))
        except ValueError:      # a tag that is no text
            given = {}
        if not given and not bad:
            return {}, [("", _NOT_JSON)]
    if given is None or given in ("", [], {}):
        return {}, bad
    if not isinstance(given, dict):
        return {}, [("", _NOT_OBJECT)]
    takes = [str(t) for t in takes]
    shown = {str(t) for t in shown}
    good: dict = {}
    deadline = time.monotonic() + SORT_SECONDS
    for n, (tag, spec) in enumerate(given.items()):
        tag = str(tag)
        if n >= MAX_FIGURES:
            why = f"a fill draws at most {MAX_FIGURES} figures."
        elif tag not in takes:
            why = (("that field cannot take a figure" if tag in shown else "not a field of this chunk")
                   + (f"; a figure goes under one of: {', '.join(takes)}." if takes else "; no field of this chunk takes one."))
        else:
            why = _figure_shape(spec)
            if not why:
                left = max(SORT_LEAST, min(fig.DOT_TIMEOUT, deadline - time.monotonic()))
                why = " ".join(fig.check(spec.get("kind"), spec.get("source"), timeout=left))
        if why:
            bad.append((tag, why))
        else:
            good[tag] = spec
    return good, bad


def parse_figures(raw) -> tuple[list[dict] | None, list[str]]:
    """The figures a fill is given, ``{tag: {kind, source, caption?}}`` (one JSON object, as text or already one), drawn:
    ``(figures, problems)``; each figure is ``{tag, kind, source, caption, svg, png, note}``. Every source goes through
    ``lib.figures.draw`` (its limits and its cleaning as they are), and what it refuses is said in words that name the
    figure's tag; nothing is placed here, so a refused figure leaves the document as it was."""
    fig = lib.figures   # noqa: F821
    try:
        raw = _figures_read(raw)
    except ValueError:
        return None, [_NOT_JSON]
    if not isinstance(raw, dict):
        return None, [_NOT_OBJECT]
    if len(raw) > MAX_FIGURES:
        return None, [f"A fill may draw at most {MAX_FIGURES} figures; it was given {len(raw)}."]
    out, problems = [], []
    for tag, spec in raw.items():
        where = f"Figure {tag}"
        if (why := _figure_shape(spec)):
            problems.append(f"{where}: {why}")
            continue
        caption = spec.get("caption")
        try:
            drawn = fig.draw(spec.get("kind"), spec.get("source"))
        except fig.FigureError as e:
            problems.append(f"{where}: {e}")
            continue
        kind = str(spec["kind"]).strip().lower()
        source = spec["source"]
        if isinstance(source, dict):
            source = json.dumps(source, ensure_ascii=False, sort_keys=True)
        out.append({"tag": str(tag), "kind": kind, "source": source.decode("utf-8", "replace") if isinstance(source, bytes) else source,
                    "caption": (caption or "").strip(), **drawn})
    return (None, problems) if problems else (out, [])


def _figure_words(figures: list[dict]) -> str:
    notes = list(dict.fromkeys(f["note"] for f in figures if f["note"]))
    return f"drew {'figure' if len(figures) == 1 else 'figures'} {', '.join(f['tag'] for f in figures)}" + (f" ({' '.join(notes)})" if notes else "")


def act_fields(engine, run, step, params, actor):
    """``dms.template-fields``: the released template's fields and its words, for whoever supplies the values."""
    doc, data, ext = _template(engine.hub, params.get("template") or run.get("record"))
    got = read_slide_fields(data) if ext in ("pptx", "potx") else read_fields(data, ext)
    got["summary"] = (f"{engine.hub.short_title(doc)} has {len(got['fields'])} field(s) to fill"
                      + (f" and {len(got['skipped'])} it leaves alone." if got["skipped"] else "."))
    return got


def parse_values(raw, tags: list[str], partial: bool = False) -> tuple[dict | None, list[str]]:
    """The answer (a JSON object, as text or already one) against the template's tags: ``(values, problems)``. An
    unknown tag and a missing tag are each named (with ``partial``, a missing tag is left as it is, not named); a value
    may be long, and ``""`` leaves its field blank."""
    if isinstance(raw, dict):
        got = raw
    else:
        text = str(raw or "").strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()  # a model fences its JSON
        try:
            got = json.loads(text)
        except ValueError:
            return None, ['The values are a JSON object with a text for each field, keyed by its tag, e.g. {"%s": "..."}.'
                          % (tags[0] if tags else "tag")]
    if not isinstance(got, dict):
        return None, ["The values are a JSON object keyed by each field's tag, not a list or a single value."]
    problems = []
    unknown = [k for k in got if k not in tags]
    if unknown:
        problems.append(f"These are not fields of the template: {', '.join(map(str, unknown))} "
                        f"(its fields are {', '.join(tags)}).")
    missing = [t for t in tags if t not in got]
    if missing and not partial:
        problems.append(f'No value for: {", ".join(missing)} (give "" to leave a field blank).')
    bad = [k for k, v in got.items() if k in tags and (isinstance(v, (bool, list, dict)) or v is None)]
    if bad:
        problems.append(f"The value of {', '.join(bad)} is not text.")
    if problems:
        return None, problems
    return {k: str(v) for k, v in got.items()}, []


def answer_values(answer: dict, tags: list[str], partial: bool = False) -> tuple[dict | None, list[str]]:
    """The values a task's answer gives, keyed by tag: ``(values, problems)``. Asked field by field (the step's
    ``fields_from``), each field's words are its tag's (:func:`form_names`), a field left empty is ``""`` and what else the
    answer holds (who gave it, when) is not a value; asked as one JSON object (``values``, the skill's own answer), it is
    that object (:func:`parse_values`, ``partial`` as there)."""
    if isinstance(answer.get("values"), (str, dict)):
        return parse_values(answer["values"], tags, partial)
    names = dict(zip(form_names(tags), tags))
    return parse_values({names[k]: "" if v is None else v for k, v in answer.items() if k in names}, tags, partial=True)


def _shown_fields(ctx) -> dict:
    """The fields the step was shown: the run's (a template fill), or the draft's read as the form opened."""
    seen = ctx.get("context") or {}
    return seen.get("fields") or seen.get("provider:dms-document-fields") or {}


def _words_of(text) -> str:
    """Words as compared with what a field holds: the marks of bold words aside."""
    return lib.word_controls.kept_lines(lib.word_controls.plain_words(text or "")).strip()   # noqa: F821


def _unbolded(values: dict, bold=True) -> dict:
    """The values for a sheet or a slide, which show no marks: those that would be bold in a Word file lose them."""
    return {k: lib.word_controls.plain_words(v) if isinstance(v, str) and _strong(bold, k) else v for k, v in values.items()}   # noqa: F821


_NOT_STEPS = {"run", "record", "each", "each_record", "cancel", "inputs", "linked"}   # names a quote reads that are no step's answer


def _bold_tags(hub, run, step, params: dict):
    """Whose ``**words**`` are bold (dms 128): True for every field, of an ``answer``; else the tags of the ``values`` rows
    that are one quote of what a task step answered (``{{write.what_won}}``), or words the workflow's author typed with no
    quote in them. A row that quotes anything else (a record, an action's result), or mixes typed words with a quote, may
    hold a stranger's words, which are written as they stand. Told from the step as the workflow says it (``step.params``),
    never from the words."""
    if params.get("answer") is not None:
        return True
    rows = (getattr(step, "params", None) or {}).get("values")
    if not isinstance(rows, dict):   # one JSON text, or one quote of the whole object: plain, as before
        return set()
    typed, quoted = set(), {}
    for tag, said in rows.items():
        if not isinstance(said, str):
            continue
        if not (quote := wfmod.TEMPLATE.search(said)):
            typed.add(tag)
        elif quote.group(0) == said and not quote.group(2) and "." in quote.group(1):   # the whole row, no date arithmetic
            quoted[tag] = quote.group(1).partition(".")[0]
    if quoted:
        tasks = {s.id for s in hub.workflow_of(run)[0].steps if s.kind == "task"} - _NOT_STEPS
        typed |= {tag for tag, sid in quoted.items() if sid in tasks}
    return typed


def _strong(bold, tag) -> bool:
    """Whether a field's words take their marks: ``bold`` is True (all of them), False, or the tags that do."""
    return bold is True or bool(bold) and tag in bold


def guard_values(values, ctx, hub=None) -> list[str]:
    """The hard rule on the values someone gives for a template: words for the fields the template has (named by
    their tag, pictures left out) and for no other; given as one JSON object, a text for every one of them; and words
    for at least one. A field its template defines (dms 66: ``definition`` on the field, from the package's definitions) also
    holds its answer to the definition's kind, limit and choices (``field_definitions.value_problems``), each refusal naming the
    tag; one with no definition is held to what it always was."""
    shown = _shown_fields(ctx)
    fields = shown.get("fields") if isinstance(shown, dict) else None
    if fields is None:
        return ["The template's fields were not read, so the values cannot be checked."]
    got, problems = answer_values(values, [f["tag"] for f in fields])
    boxed = {spec["name"]: spec.get("default") for spec in shown.get("form") or []}
    for f in fields if got is not None else []:   # a workbook's cell takes text, a number or a date: said before it is written
        if boxed.get(f.get("name")) is not None and _words_of(got.get(f["tag"])) == _words_of(boxed[f["name"]]):
            continue   # sent back as the file holds it: nothing is written, so nothing to check
        if f.get("definition"):   # dms 66: what the template says the field takes (its kind, limit and choices), naming the tag
            problems += lib.field_definitions.value_problems({**f["definition"], "tag": f["tag"]}, got.get(f["tag"]))   # noqa: F821 - named by the field's own tag
            if f["definition"].get("kind"):
                continue
        if f.get("takes") in ("number", "date") and str(got.get(f["tag"]) or "").strip():
            try:
                lib.xlsx_fill.convert_value(got[f["tag"]], f["takes"], False, False)   # noqa: F821
            except ValueError as why:
                problems.append(f"{f.get('alias') or f['tag']} takes {why}, not {got[f['tag']].strip()[:60]}.")
    if got is not None and not any(v.strip() for v in got.values()):
        problems.append("Every value is empty, so nothing would be filled: give words for at least one field.")
    return problems


def _given(params: dict, tags: list[str], partial: bool) -> tuple[dict | None, list[str]]:
    """The values a fill action is given, keyed by tag: ``answer`` (a task's whole answer, ``{{supply}}``: field by
    field, :func:`answer_values`) or ``values`` (one JSON object keyed by tag, as text or already one)."""
    if params.get("answer") is not None:
        if not isinstance(params["answer"], dict):
            return None, ["answer is a task's answer ({{<step>}}), whose fields are the document's own."]
        return answer_values(params["answer"], tags, partial)
    return parse_values(params.get("values"), tags, partial)


def _later(params: dict) -> bool:
    """Whether a fill leaves a field with no value for later (``rest_later``, dms 126). Never with ``answer``: a writer
    that was asked each field and forgot one is refused."""
    return params.get("rest_later") in (True, "true") and params.get("answer") is None


def _read_in(hub, doc: dict, space: str, made: str = "") -> bool:
    """Whether everybody who may read a document made from the template ``doc`` (of the kind ``made``; none: the template's own)
    in the space ``space`` may read the template too: by the permission specifications and the limits of both, never by who is
    in a group today (``nova/flows.py``)."""
    from nova import flows
    if hub.restrictions.restricted(doc) or hub.in_force_rows([doc]):
        return False
    rows = hub.db.records.get_many(sorted(limits.holding(hub, space)))
    on = [kept[limits.SEE] for r in rows if r and (kept := r.get("limits") or {}).get(limits.SEE)]
    target = flows.readers(hub, hub.record_type(made or doc["resourceType"]), hub.reach(None).follows(space), on=on)
    return flows.within(target, flows.of_record(hub, f"{doc['resourceType']}/{doc['id']}", ["file"], certain=True))


BOTH = "Give the template itself or the name of one in the space, not both."
KEPT_FROM = ("The template is kept from some people, and a document made from it in that space could be read by them. "
             "Use a template that everyone who reads the space may read.")
NO_SPACE = ("A template is found by its name in the space the workflow runs in, and this one runs in no space. A workflow by the clock "
            "runs in each space that uses it when its trigger says \"in_spaces\": true; else name the template itself.")


def _of_name(hub, title: str, space: str) -> list[dict]:
    """The released templates of exactly the title ``title`` kept in the space ``space``, at any depth in it."""
    from nova import space_starts
    return [doc for kind in hub.record_types() if hub.is_a(kind, "Document") for doc in hub.records.search(kind, limit=None)
            if doc.get("template") and doc.get("title") == title and hub.marked(doc, "in_force") and not hub.is_gone(doc)
            and space_starts.space_of(hub, doc) == space]


def _named_in(hub, title: str, space: str, made: str) -> str:
    """The one released template named ``title`` in ``space`` that a fill there takes, by reference, or a ValueError in words. Only
    those that everybody who may read what is made may read are counted, so the words tell of no other."""
    found = [f"{d['resourceType']}/{d['id']}" for d in _of_name(hub, title, space) if _read_in(hub, d, space, made)]
    if not found:
        raise ValueError(f"There is no released template named “{title}” in this space that everyone who reads the space may read. "
                         f"Release one in the space, in any folder of it, with that title.")
    if len(found) > 1:
        raise ValueError(f"More than one released template named “{title}” is in this space, so none is picked. Keep one of them: "
                         f"rename or withdraw the others.")
    return found[0]


def _not_made(hub, makes: str) -> str:
    """Why ``makes`` is not a kind of document a fill makes, in words, or ""."""
    rt = hub.record_type(makes)
    if rt is None or rt.abstract or not hub.is_a(makes, "Document"):
        return f"“{makes}” is not a kind of controlled document. Name a type of record that is a kind of Document."
    return ""


def _never_in_a_space(hub, params: dict) -> bool:
    """Whether a workflow about ``_record`` (core 1.343) runs in no space: it starts in none, and its record is kept in none."""
    if "_record" not in params or "_in_spaces" in params:
        return False
    kind, spaces = params["_record"], hub.space_types()
    return not kind or not (kind in spaces or any(kind in hub.outline_kinds(s) for s in spaces))


def _opens(hub, member, ref: str) -> bool:
    """Whether ``member`` may be told of what the template ``ref`` holds."""
    kind, _, rid = ref.partition("/")
    return bool(hub.may_read(member, kind) and not hub.reach(member).keeps_from(ref) and hub.face_of(member, hub.records.read(kind, rid)) is not None)


def _unfilled(hub, ref: str, params: dict) -> list[tuple[str, str]]:
    """The fields of the released template ``ref`` that ``params`` give no value, as a problem; [] when it cannot be told."""
    if _later(params) or params.get("answer") is not None:
        return []
    values = params.get("values")
    if values in (None, "", {}) and _figures_given(params) is not None:
        return []   # only figures are given: no field's words are asked for
    if isinstance(values, str) and values.strip():
        try:
            values = json.loads(values)
        except ValueError:   # read from the run, or not yet JSON: said when it runs
            return []
    values = values or {}
    if not isinstance(values, dict):
        return []
    try:
        doc, data, ext = _template(hub, ref)
    except ValueError:
        return []
    flipped, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821
    fields = lib.package_fields.file_fields(flipped, "pptx" if ext in ("pptx", "potx") else "docx") or []   # noqa: F821
    missing = [f["title"] for f in fields if f["key"] not in values]
    if not missing:
        return []
    return [("values", f"No value for: {', '.join(missing)}. Give each one a value, or tick Leave the other fields for later.")]


def check_fill(hub, member, params: dict) -> list[tuple[str, str]]:
    """What a proposed ``dms.fill-template`` step would be refused for when it runs, where that can be told now: the template
    is one fixed released record and some of its fields are given no value. ``[(parameter, words)]``. Nothing is said to
    a ``member`` who may not open the template: the answer is the one for a record that is not there."""
    ref = params.get("template")
    name, makes = str(params.get("template_named") or "").strip(), str(params.get("makes") or "").strip()
    if name and str(ref or "").strip():
        return [("template_named", BOTH)]
    if name and _never_in_a_space(hub, params):
        return [("template_named", NO_SPACE)]
    if makes and "{{" not in makes:
        if wrong := _not_made(hub, makes):
            return [("makes", wrong)]
        from nova import specifications
        for space in params.get("_in_spaces") or ():
            rec = hub.records.read(*space.split("/", 1))
            if wrong := specifications.refusal(hub, hub.record_type(makes), rec, member=member):
                return [("makes", wrong)]
    if name:   # which template it is, is found in the space the step runs in: a space that uses the workflow may hold one already
        for space in params.get("_in_spaces") or ():
            for doc in _of_name(hub, name, space):
                ref = f"{doc['resourceType']}/{doc['id']}"
                if _opens(hub, member, ref) and (wrong := _unfilled(hub, ref, params)):
                    return wrong
        return []
    if not isinstance(ref, str) or not ref.strip() or "{{" in ref:
        return []   # which template is not known until it runs
    kind, _, rid = ref.partition("/")
    if not (rid and hub.record_type(kind) and hub.is_a(kind, "Document")):   # (a record's key is not read where the template is filled)
        return [("template", f"{ref} is not how a template is named here: write it as its type, a slash and its own id, as Document/<id>. A "
                             f"record's key, such as DOC-12, is not read.")]
    if not _opens(hub, member, ref):
        return []
    doc = _document(hub, ref)
    # (not what only this server lacks: the definition is as good on one that has Collabora)
    if wrong := [p for p in template_problems(hub, doc) if p != _cool().NOT_CONFIGURED]:
        return [("template", wrong[0])]
    if not all(_read_in(hub, doc, space, "" if "{{" in makes else makes) for space in params.get("_in_spaces") or ()):
        return [("template", "The template is kept from some people who could read what is made from it in a space this workflow starts in. "
                             "Use a template that everyone who reads those spaces may read.")]
    return _unfilled(hub, ref, params)


def act_fill(engine, run, step, params, actor):
    """``dms.fill-template``: fill the released template with ``values`` (a JSON object keyed by tag), or ``answer`` (a
    task's answer that asked each field on its own), through Collabora and file the result as a new draft Document,
    ``title``, kept by ``keeper``, made from the template (``made_from``). Returns the new document's
    reference."""
    hub = engine.hub
    cool = _cool()
    name, makes = str(params.get("template_named") or "").strip(), str(params.get("makes") or "").strip()
    if name and params.get("template"):
        raise ValueError(BOTH)
    if makes and (wrong := _not_made(hub, makes)):
        raise ValueError(wrong)
    space = run.get("space") if run.get("space") and not run.get("record") else ""
    if name:
        from nova import space_starts
        if not space and run.get("record"):
            space = space_starts.space_of(hub, hub.records.read(*run["record"].split("/", 1)))
        if not space:
            raise ValueError(NO_SPACE)
    doc, data, ext = _template(hub, _named_in(hub, name, space, makes) if name else params.get("template") or run.get("record"))
    kind = makes or doc["resourceType"]
    if not space and kind != doc["resourceType"]:   # made beside the template, but another kind may have other readers there
        from nova import space_starts
        at = space_starts.space_of(hub, doc)
        if not at:
            raise ValueError("The template is kept in no space, so only its own kind of document is made from it. Keep it in a space, or leave "
                             "What is made empty.")
        if not _read_in(hub, doc, at, kind):
            raise ValueError(KEPT_FROM)
    later = _later(params)
    title = str(params.get("title") or "").strip()
    if not title:
        raise ValueError("Give the new document a title.")
    flipped, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821
    slides = ext in ("pptx", "potx")   # a presentation is filled by Nova itself, a Word document through Collabora
    if slides:
        controls = None
        tags = [fd["key"] for fd, _ in lib.pptx_fill.field_states(flipped)]   # noqa: F821
    else:
        controls = cool.structure(flipped, "docx")
        tags = list(dict.fromkeys(c["tag"] for c in controls if c["tag"] and c["type"] in cool.FILLABLE))
    figures, fig_problems = parse_figures(_figures_given(params)) if _figures_given(params) is not None else ([], [])
    if fig_problems:
        raise ValueError(" ".join(fig_problems))
    if figures and slides:
        raise ValueError("Figures are drawn into Word documents; a presentation template takes only its fields' words.")
    if figures and params.get("answer") is None and params.get("values") in (None, "", {}):
        values, problems = {t: "" for t in tags}, []   # only figures are given: no field's words are asked for
    elif later and params.get("values") in (None, "", {}):
        values, problems = {}, []
    else:
        values, problems = _given(params, tags, partial=later)
    if problems:
        raise ValueError(" ".join(problems))
    bold = _bold_tags(hub, run, step, params)   # only an answer's **words** are bold: other rows may hold words from anywhere
    words = any(str(v).strip() for v in values.values())
    if slides:
        made = fill_slides(flipped, _unbolded(values, bold)) if words or not later else flipped
    else:
        made = _fill_controls(flipped, controls, values, bold) if words or not (figures or later) else flipped
        if figures:
            made = lib.word_figures.place(made, figures)   # noqa: F821 - after the words
    att = hub.add_file(actor, kind, made, f"{title}.{'pptx' if slides else 'docx'}", PPTX if slides else DOCX)
    where = {k: doc[k] for k in ("owned_by", "parent") if doc.get(k)}  # kept beside the template
    source = f"{doc['resourceType']}/{doc['id']}"
    left, still = [], ""
    if later:
        left = [t for t in tags if not str(values.get(t, "")).strip()]
        titles = {f["key"]: f["title"] for f in lib.package_fields.file_fields(flipped, "pptx" if slides else "docx") or []}   # noqa: F821
        still = f"still to be filled: {', '.join(titles.get(t, t) for t in left)}" if left else ""
    if space:   # what a run set in a space makes is made there, not beside the template (core 1.324), as is what a template found by name gives
        where = {"owned_by": {"reference": space}}
        if not _read_in(hub, doc, space, kind):
            raise ValueError(KEPT_FROM)
    body = {
        **where, "title": title, "keeper": params.get("keeper"), "file": att,
        "made_from_version": hub.record_version(source),   # the exact release it was filled from (it is in force, so its last version is it)
        **({"made_from_revision": doc["revision"]} if doc.get("revision") is not None else {}),
    }
    with hub.db:   # (a template's words an agent wrote and nobody has read are the new document's too)
        fields = hub.record_type(kind).top_keys()
        body = {k: v for k, v in body.items() if not k.startswith("made_from") or k in fields}
        new = hub.create_record(actor, kind, body, run_id=run["id"], copied_from=source,
                                comment=still[:1].upper() + still[1:] + "." if still else None)
        ref = f"{kind}/{new['id']}"
        agent_writes.copied(hub, lib.folders._starter(hub, run, actor), source, ref)   # noqa: F821 - lib/folders.py
    return {"reference": ref, "id": new["id"], "blob": att["blob"], **({"left": left} if later else {}),
            "summary": f"Filled {hub.short_title(doc)} and filed {ref} as a draft" + (f"; {_figure_words(figures)}" if figures else "")
                       + (f"; {still}" if still else "") + "."}


# ------------------------------------------------------------------------------------------ a draft's own fields
def document_problems(hub, doc: dict | None) -> list[str]:
    """Why ``doc`` (a Document record) is not a draft whose own fields can be filled in place now, in words; [] when it can.
    Only a draft is changed (a document in review or in force is what was approved), only a Word document (.docx), a
    workbook (.xlsx) or a presentation (.pptx), and never a template (a template is filled into a new document, and keeps its fields); a Word document
    is not filled where Collabora is not set up (a workbook's cells and a presentation's shapes are written by Nova itself)."""
    if doc is None:
        return ["There is no such document."]
    name = hub.short_title(doc)
    if not hub.at_start(doc):
        return [f"{name} is {doc.get('status') or 'new'}, not a draft: only a draft's own file is filled in."]
    if doc.get("template"):
        return [f"{name} is a template: it is filled into a new document (Fill a document template), and keeps its fields."]
    att = doc.get("file") if isinstance(doc.get("file"), dict) else None
    if not att or not att.get("blob"):
        return [f"{name} has no file: a Word document (.docx) with fill-in fields, a workbook (.xlsx) with fill_ names or a "
                f"presentation (.pptx) with fill_ shapes is filled."]
    ext = _ext(att)
    if ext not in ("docx", "xlsx", "pptx"):
        return [f"{name}'s file is not a Word document (.docx), a workbook (.xlsx) or a presentation (.pptx): only these have "
                f"their fields filled in place."]
    if ext == "docx" and not _cool().convert_url():
        return [_cool().NOT_CONFIGURED]
    return []


def _own(hub, ref: str) -> tuple[dict, bytes]:
    """The draft (a Document) and its file's bytes, or a ValueError in words."""
    ref = _ref(ref)
    doc = _document(hub, ref)
    problems = document_problems(hub, doc)
    if problems:
        raise ValueError(problems[0])
    got = hub.db.get_file(doc["file"]["blob"])
    if got is None:
        raise ValueError(f"{hub.short_title(doc)}'s file is not there.")
    return doc, got[0]


def _sheet_fields(data: bytes) -> list[tuple]:
    """The ``fill_`` names of a workbook a form can ask, each with what it holds (``(Field, state)``): the names of one cell
    each. A name that is a table (a rectangle of cells, filled with a list of rows) is not asked: it is written in the
    office editor. Empty when the file cannot be read."""
    try:
        return [(fd, st) for fd, st in lib.xlsx_fill.field_states(data) if not fd.is_range]   # noqa: F821
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
        return []


def _slide_fields(data: bytes) -> list[tuple]:
    """The ``fill_`` shapes of a presentation a form can ask, each once, with what it holds (``(field, state)``): a text
    shape each. Empty when the file cannot be read."""
    try:
        return lib.pptx_fill.field_states(data)   # noqa: F821
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
        return []


def fields_left(data: bytes) -> list[str]:
    """The tags of the fill-in fields of a Word document that still show their placeholder, or hold ``{REQUIRES INPUT}``
    (still to be filled): none when every field holds words. Read from the document part itself, so no call is made to
    Collabora."""
    try:
        flat = lib.office_flip   # noqa: F821
        zf = flat.open_zip(data)
        xml = flat.xml_text(zf, flat.main_part(zf, "word/document.xml")) or ""
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError):   # noqa: F821
        return []
    wc = lib.word_controls   # noqa: F821
    return list(dict.fromkeys(c.tag for c in wc.scan(xml) if c.tag and c.kind in wc.FILL_IN
                              and (re.search(r"<w:showingPlcHdr\b", c.props) or wc.MARK in unescape(c.shown))))


def fill_start_guard(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-document-fill: said in words before anything is made. The draft's keeper, or anyone
    who may write documents, fills it; a draft with no fields left to fill is not offered one."""
    if hub is None:
        return []
    ref = str((ctx.get("run") or {}).get("record") or "")
    doc = _document(hub, ref)
    if lib.left_blank.is_blank(doc):   # noqa: F821
        return [f"{doc.get('title')} is marked as intentionally left blank, so its fields are not asked for."]
    problems = document_problems(hub, doc)
    if problems:
        return problems
    name = hub.short_title(doc)
    if not lib.package_fields.has_unfilled(hub, doc):   # noqa: F821
        return [f"{name} has no fields still to fill."]
    if not _has_fields(hub, doc):
        if _ext(doc["file"]) == "xlsx":
            return [f"{name} has no fill_ name of a single cell in its workbook, so there is nothing to ask: write in it on "
                    f"its page (Edit in Collabora). Its author names the cells to fill, fill_ and a word (Formulas, Name Manager)."]
        if _ext(doc["file"]) == "pptx":
            return [f"{name} has no fill_ shape in its presentation, so there is nothing to ask: write in it on its page "
                    f"(Edit in Collabora). Its author names the text shapes to fill, fill_ and a word (Selection Pane)."]
        return [f"{name} has no fill-in fields (content controls with a tag) in its Word file, so there is nothing to fill "
                f"in: write in it on its page (Edit in Collabora). Its author gives a template's fields a tag in Word "
                f"(Developer, Properties)."]
    who = str((ctx.get("by") or {}).get("id") or "")
    try:
        member = hub.member(who)
    except Exception:  # noqa: BLE001 - nobody: refused below
        member = None
    if member is None or not (doc.get("keeper") == who or hub.may(member, "edit", doc)):
        return [f"Only the owner of {name}, or someone who may write documents, fills in its fields."]
    return []


def _has_fields(hub, doc: dict) -> bool:
    """Whether the draft's Word file has a fill-in field with a tag, read from the document part itself (no call is made to
    Collabora), or its workbook a ``fill_`` name of one cell. A file that cannot be read is taken as having some: the fill-in then says what is wrong with it."""
    got = hub.db.get_file(doc["file"]["blob"])
    if got is None:
        return True
    if _ext(doc["file"]) == "xlsx":
        return bool(_sheet_fields(got[0]))
    if _ext(doc["file"]) == "pptx":
        return bool(_slide_fields(got[0]))
    try:
        flat = lib.office_flip   # noqa: F821
        zf = flat.open_zip(got[0])
        xml = flat.xml_text(zf, flat.main_part(zf, "word/document.xml")) or ""
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError):   # noqa: F821
        return True
    wc = lib.word_controls   # noqa: F821
    return any(c.tag and c.kind in wc.FILL_IN for c in wc.scan(xml))


def _unmarked(data: bytes, tags: list) -> bytes:
    """The filled document with the red of ``{REQUIRES INPUT}`` taken off the fields just written (Collabora keeps the look of
    the words it replaces)."""
    if not tags:
        return data
    flat, wc = lib.office_flip, lib.word_controls   # noqa: F821
    zf = flat.open_zip(data)
    main = flat.main_part(zf, "word/document.xml")
    xml = flat.xml_text(zf, main) or ""
    new = wc.unmark(xml, tags)
    return flat.rewrite(data, {main: new.encode("utf-8")}) if new != xml else data


def provide_document_fields(engine, run, step, member) -> dict:
    """``dms-document-fields``: the draft's fields as its file holds them now, read each time the fill-in's form is shown
    (the step's context and ``fields_from``). When the draft cannot be read now, ``summary`` says why and there is no form."""
    try:
        return act_document_fields(engine, run, step, {}, None)
    except ValueError as exc:   # (Collabora's errors are ValueErrors too)
        return {"fields": [], "form": [], "skipped": [], "text": "", "summary": str(exc)}


provide_document_fields.per_visit = True


def act_document_fields(engine, run, step, params, actor):
    """``dms.document-fields``: the draft's own fields and its words, for whoever supplies the values. ``figures``, when Nova drew
    any that it shows: what each was drawn from, by its field's tag, as ``dms.fill-document`` takes it, so whoever revises the
    document changes a figure's source and gives it back to be drawn again."""
    doc, data = _own(engine.hub, params.get("document") or run.get("record"))
    defs = lib.package_fields.definitions_of_document(engine.hub, doc)   # noqa: F821 - dms 66: the package's template defines its fields
    sources = lib.package_fields.still_filled(engine.hub, f"{doc['resourceType']}/{doc['id']}", doc)   # noqa: F821
    if _ext(doc["file"]) == "xlsx":
        got = read_sheet_fields(data, True, sources, defs)
    elif _ext(doc["file"]) == "pptx":
        got = read_slide_fields(data, True, sources, defs)
    else:
        got = read_fields(data, "docx", True, sources, defs)
        if (held := lib.word_figures.sources(lib.word_figures.tidy(data))):   # noqa: F821
            got["figures"] = {e["tag"]: {k: e[k] for k in ("kind", "source", "caption")} for e in held}
    got["form"] = [*got["form"], {"name": SHOWN, "label": "File the form was read from", "type": "string", "hidden": True,
                                  "default": doc["file"]["blob"]}]
    got["summary"] = (f"{engine.hub.short_title(doc)} has {len(got['fields'])} field(s) to fill"
                      + (f" and {len(got['skipped'])} it leaves alone." if got["skipped"] else "."))
    return got


def _changed(values: dict, now: dict, shown: dict | None) -> tuple[dict, list[str]]:
    """``(to write, clashes)``: of the words given (by tag), those that change the file. ``now``: what each filled field
    holds; ``shown``: what each held when the form was read (None: no form). A box sent back as it was shown, or as the
    field already holds, writes nothing. A field whose words in the file changed since the form was shown, and was also
    given other words, is a clash: it is left as the file has it."""
    write, clashes = {}, []
    for tag, value in values.items():
        given = _words_of(value)
        if not given or given == _words_of(now.get(tag)):
            continue
        if shown is not None:
            if given == _words_of(shown.get(tag)):
                continue
            if _words_of(shown.get(tag)) != _words_of(now.get(tag)):
                clashes.append(tag)
                continue
        write[tag] = value
    return write, clashes


# ------------------------------------------------------------------------------------------ notes, rows and the next part
SAY_WHEN = ("always", "refused", "unanswered", "written")   # when a note given to a fill is left in the file
BEYOND = ("next_part", "mark", "notes", "table_rows", "sources", "by", "left_blank")   # parameters only the fuller fill takes
CELL_BAR = "|"


def _lines(params: dict, name: str) -> list[dict]:
    got = params.get(name)
    if isinstance(got, str) and got.strip():   # (rows an action gave back as one JSON text)
        try:
            got = json.loads(got)
        except ValueError:
            raise ValueError(f"{name}: a list, one row each") from None
    if got in (None, "", []):
        return []
    if not isinstance(got, list) or not all(isinstance(r, dict) for r in got):
        raise ValueError(f"{name}: a list, one row each")
    return got


def _words_on_a_line(text) -> str:
    """A note's words as written in a file: on one line and without an @, so a note mentions nobody."""
    return " ".join(str(text or "").replace("@", "").split())


def _notes_to_leave(params: dict, data: bytes, ext: str, values: dict, shown: list[str]) -> list[dict]:
    """Of the notes given, those this write leaves, as ``fill_document`` takes them. Worked out on a copy of the file first, so that
    a note said only of a value the document refuses, or of a field left unanswered, is of this very write."""
    pf = lib.package_fields   # noqa: F821
    would = set(pf.fill_file(data, ext, values, mark=set(shown))[2])   # the fields that will be left marked
    folded = {t.casefold(): t for t in shown}

    def tags(said) -> list[str]:
        """The fields a note is at: one tag, or a list of them (the first asks); none named, the first field this write is of."""
        named = [str(t).strip() for t in (said if isinstance(said, list) else [said or ""])]
        return list(dict.fromkeys(folded[t.casefold()] for t in named if t.casefold() in folded)) if any(named) else shown[:1]
    given = []
    for n in _lines(params, "notes"):
        words, when = _words_on_a_line(n.get("words")), str(n.get("when") or "always")
        if when == "unanswered" and not n.get("field"):   # each field of this write left unanswered, one note each
            given += [{"keys": [t], "words": words, "when": when} for t in shown]
        else:
            given.append({"keys": tags(n.get("field")), "words": words, "when": when})
    if wrong := next((n["when"] for n in given if n["when"] not in SAY_WHEN), ""):
        raise ValueError(f"notes: {wrong!r} is not one of {', '.join(SAY_WHEN)}")
    said = {t for n in given if n["when"] == "always" for t in n["keys"]}
    answered = {t for t, v in values.items() if str(v or "").strip()}
    out = []
    for n in given:
        keys, when = n["keys"], n["when"]
        tag = keys[0] if keys else ""
        holds = (when == "always" or when == "refused" and tag in would and tag in answered
                 or when == "unanswered" and tag in would and tag not in answered and tag not in said
                 or when == "written" and tag in answered and tag not in would)
        if holds and keys and n["words"]:
            out.append({"keys": keys, "text": n["words"]})
    return out


def _write_to(engine, ref: str) -> None:
    """Before a draft's file is written with what an agent answered and nobody has read (``through``): Nova is told which it is, which refuses
    one that is no draft or is not there for whoever answered, and marks it; then it must be one a person could fill now. The refusals name no
    document: the answer may have chosen it, and whoever reads the run may not. Nothing otherwise."""
    if engine.writing_unread() is None:
        return
    hub = engine.hub
    engine.about_to_write(ref)
    doc = _document(hub, ref)
    if not hub.at_start(doc):
        raise KeptApart("the document is not a draft: only a draft is filled, and nothing was written")
    if doc.get("template"):
        raise KeptApart("the document is a template, which keeps its fields: nothing was written")
    if not (doc.get("file") or {}).get("blob") or _ext(doc["file"]) not in ("docx", "xlsx"):
        raise KeptApart("the document has no Word document or workbook to fill: nothing was written")
    if lib.left_blank.is_blank(doc):   # noqa: F821
        raise KeptApart("the document is marked as intentionally left blank: nothing was written")
    if hooks.held_open(hub, ref, "file", doc["file"]["blob"]):
        raise KeptApart("the document is open in the editor, and is not replaced while somebody has it open: run this again once it is closed")


def _fill_each(engine, run, step, params: dict, actor) -> dict:
    """``dms.fill-document`` of several documents (``documents``) in one write: each takes the ``values`` of the fields it has, and the
    rest as one is given them. One that cannot be written writes none of them."""
    hub, pf = engine.hub, lib.package_fields   # noqa: F821
    if any(params.get(k) not in (None, "", False) for k in ("document", "next_part", "left_blank", "table_rows", "figures", "answer")):
        raise ValueError("documents goes with values, mark, notes, sources, said and by, and nothing else.")
    refs = list(dict.fromkeys(_ref(r) for r in (params["documents"] if isinstance(params["documents"], list) else [params["documents"]]) if r))
    values = lib.package_fields._values(params.get("values"))   # noqa: F821
    for ref in refs:
        _write_to(engine, ref)
    tags = {r: [f["key"] for f in pf.file_fields(*got) or []] for r in refs if (got := pf.document_file(hub, _document(hub, r)))}
    if unknown := sorted(set(values) - {t for found in tags.values() for t in found}):
        raise ValueError(f"values: no document of those has the field {', '.join(unknown)}.")
    done = []
    for ref in refs:
        mine = {t: v for t, v in values.items() if t in tags.get(ref, ())}
        done.append(_fill_fully(engine, run, step, {**params, "documents": None, "document": ref, "values": mine or None}, actor))
    wrote = [d for d in done if d["filled"] or d["marked"] or d.get("noted")]
    person = list(dict.fromkeys(t for d in done for t in d.get("person") or []))
    return {"documents": [d["document"] for d in wrote], "filled": [t for d in wrote for t in d["filled"]],
            "marked": [t for d in wrote for t in d["marked"]], **({"person": person, "for_a_person": len(person)} if person else {}),
            "summary": f"Filled {len(wrote)} of {len(refs)} document(s)." if refs else "No document was named."}


def _by_agent(engine, params: dict) -> bool:
    """Whether what is being written is an agent's answer: worked out from one (``through``), or given as answered by an agent
    (``by``, or a task's ``answer``), or, with neither given, written from the answer of work an agent did."""
    if (writing := engine.writing_unread()) is not None:
        return writing.agent
    answer = params.get("answer")
    given = (params.get("by"), answer.get("by") if isinstance(answer, dict) else None)
    if not any(given):   # leaving ``by`` out gets nobody around the fields a person answers
        return engine.quotes_an_agent(("values", "table_rows", "figures", "documents"))
    return any((engine.hub.db.members.get(str(m)) or {}).get("kind") == "agent" for m in given if m)


def _kept_for_a_person(hub, doc: dict, data: bytes, ext: str, tags) -> dict[str, str]:
    """Of ``tags``, those of a field the template says a person answers, each with the field's title."""
    pf = lib.package_fields   # noqa: F821
    defs = pf.definitions_of_document(hub, doc)
    titles = {f["key"]: f["title"] for f in pf.file_fields(data, ext) or []}
    return {t: titles.get(t, t) for t in tags if (d := pf.definition_of(defs, t)) and d["by"] == "person"}


def _left_to_a_person(titles) -> str:
    return f" Left for a person, as the template says: {', '.join(titles)}." if titles else ""


def _fill_fully(engine, run, step, params: dict, actor) -> dict:
    """``dms.fill-document`` where the fill says more than words: ``next_part`` (the run's record is a package, and the part to fill
    is the next one with a field left for a filler), ``mark``, ``notes``, ``table_rows``, ``sources``, ``by``, ``left_blank``. One
    write of one document, by ``fill_document``'s own checks."""
    hub, pf = engine.hub, lib.package_fields   # noqa: F821
    chunk = None
    if params.get("next_part") in (True, "true"):
        if params.get("document"):
            raise ValueError("Give the document or next_part, not both.")
        package = str(run.get("record") or "")
        if not hub.is_a(package.partition("/")[0], "DocumentPackage"):
            raise ValueError("next_part: the run is about no package")
        chunk = pf.next_to_fill(hub, package)
        if chunk is None:
            return {"document": "", "filled": [], "marked": [], "more": False, "summary": "No field is left to fill."}
    ref = chunk["document"] if chunk else _ref(params.get("document") or run.get("record"))
    by = str(params.get("by") or "")
    _write_to(engine, ref)
    if str(params.get("left_blank") or "").strip():
        got = lib.left_blank.mark(engine, actor, ref, _words_on_a_line(params["left_blank"]), by, run.get("id"))   # noqa: F821
        return {**got, "document": ref, "filled": [], "marked": [], "left_blank": True,
                "more": bool(chunk) and pf.next_to_fill(hub, str(run["record"])) is not None}
    doc = _document(hub, ref)   # (Nova writes this file itself, so no office editor is asked)
    if not hub.at_start(doc):
        raise ValueError(f"{hub.short_title(doc)} is {doc.get('status')}: only a draft is filled.")
    if lib.left_blank.is_blank(doc):   # noqa: F821
        raise ValueError(f"{hub.short_title(doc)} is marked as intentionally left blank.")
    data, ext = pf.document_file(hub, doc) or (b"", "")
    if ext not in ("docx", "xlsx"):
        raise ValueError(f"{hub.short_title(doc)}: notes, rows, marks and the next part are for a Word document or a workbook")
    tags = [f["key"] for f in pf.file_fields(data, ext) or []]
    shown = [str(f["key"]) for f in chunk["fields"]] if chunk else tags
    raw = params.get("values")
    if chunk and isinstance(raw, str) and raw.lstrip().startswith("{"):   # (as an action gives it back)
        with contextlib.suppress(ValueError):
            raw = json.loads(raw)
    if chunk and isinstance(raw, dict):   # (a value for a field of another part is for that part's turn)
        raw = {t: v for t, v in raw.items() if t in shown}
    values, problems = ({}, []) if raw in (None, "", {}) else _given({**params, "values": raw}, tags, partial=True)
    if problems:
        raise ValueError(" ".join(problems))
    values = {t: v for t, v in values.items() if str(v or "").strip()}
    theirs = _kept_for_a_person(hub, doc, data, ext, values) if _by_agent(engine, params) else {}   # never written by an agent
    values = {t: v for t, v in values.items() if t not in theirs}
    unread = engine.writing_unread() is not None
    bold = unread or _bold_tags(hub, run, step, params)   # what goes through an action is made of somebody's answer
    by_name = str((hub.db.members.get(by) or {}).get("name") or by)
    sources = {str(r.get("field") or ""): [s.strip() for s in str(r.get("from") or "").split(",") if s.strip()] for r in _lines(params, "sources")}
    rows, left_out, more_notes, wrong_rows = [], [], [], []
    if given := _lines(params, "table_rows"):
        tables = chunk.get("tables") or [] if chunk else pf.tables_shown(hub, doc, shown)
        asked = [{"table": str(r.get("table") or ""), "cells": [c.strip() for c in str(r.get("cells") or "").split(CELL_BAR)],
                  "from": [s.strip() for s in str(r.get("from") or "").split(",") if s.strip()]} for r in given]
        rows, wrong = pf.sort_rows(hub, doc, tables, asked, values)
        left_out = [f"“{' | '.join(r['cells'])[:200]}” {why}" for r, why in wrong]
        wrong_rows = [(str(r.get("table") or ""), f"“{' | '.join(r['cells'])[:80]}” {why}") for r, why in wrong]
    figures = None
    if unread and (given_figures := _figures_given(params)) is not None:   # one that cannot be drawn costs only itself, and is noted
        takes = [str(f["key"]) for f in (chunk["fields"] if chunk else []) if f.get("figure")] or ([] if chunk else tags)
        figures, bad = sort_figures(given_figures, takes, shown)
        for tag, spec in list(figures.items()):   # what sorting cannot see, such as no Graphviz: drawn here, and nothing written yet
            if problems := parse_figures({tag: spec})[1]:
                bad.append((tag, " ".join(problems).removeprefix(f"Figure {tag}: ")))
                del figures[tag]
        for tag, why in bad:   # why may quote what was answered: no address, no mention, cut short
            why = " ".join(re.sub(r"\S+://\S+|www\.\S+", "(an address)", str(why)).replace("@", "").split())[:280]
            more_notes.append({"field": tag, "words": f"Please check: a figure for this field was left out, for a person to draw if it "
                                                      f"needs one. {why}"} if tag in shown else
                              {"field": "", "words": f"Please check: a figure was left out, for a person to make.{f' {tag}:' if tag else ''} {why}"})
    for table, said_of in wrong_rows if unread else ():   # said where the table is
        more_notes.append({"field": table if table in shown else "",
                           "words": f"Please check: a row for this table was left out, for a person to add if it is needed. "
                                    + " ".join(re.sub(r"\S+://\S+|www\.\S+", "(an address)", said_of).replace("@", "").split())})
    notes = _notes_to_leave({**params, "notes": [*_lines(params, "notes"), *more_notes]} if more_notes else params, data, ext, values, shown)
    said = str(params.get("said") or "Filled")
    if unread:   # (the history names nobody by what an action gave)
        said = _words_on_a_line(said)[:200]
    got = pf.fill_document(hub, actor, ref, doc, values, mark=set(shown) if params.get("mark") in (True, "true") else False,
                           run_id=run.get("id"), said=said, source=sources if params.get("sources") not in (None, "") else "",
                           by=by_name, notes=notes if "notes" in params or more_notes else None, rows=rows, bold=bold is True or bool(bold),
                           held=list(theirs))
    if unread and chunk and not (got or {}).get("filled") and not (got or {}).get("marked"):
        # (a step that fills part by part would be given the same part for ever)
        raise KeptApart("nothing could be written into the document: the answer changed none of its fields")
    got = got or {}
    left_out += [f"“{' | '.join(r['cells'])[:200]}” {why}" for r, why in got.get("rows_left") or []]
    unplaced = [f"{', '.join(n.get('keys') or [])}: {n.get('text')}" for n in got.get("unplaced") or []]
    found, told = pf.check_workbooks(hub, [ref])[ref] if ext == "xlsx" and got else (None, "")
    filled, marked = list(got.get("filled") or []), list(got.get("marked") or [])
    person = list(dict.fromkeys([*(got.get("person") or []), *theirs.values()]))
    return {"document": ref, "reference": ref, "filled": filled, "marked": marked, "rows": int(got.get("rows") or 0),
            **({"figures_to_draw": figures} if figures is not None else {}),
            "noted": int(got.get("noted") or 0), "unplaced": " ".join(unplaced), "rows_left": " ".join(left_out), **(found or {}),
            **({"more": pf.next_to_fill(hub, str(run["record"])) is not None} if chunk else {}),
            **({"person": person, "for_a_person": len(person)} if person else {}),
            "summary": (f"Filled in {len(filled)} field(s) of {hub.short_title(doc)}" + (f", marked {len(marked)} for a person" if marked else "")
                        + (f", added {got['rows']} row(s)" if got.get("rows") else "") + "." if got else
                        f"Nothing was written into {hub.short_title(doc)}.") + _left_to_a_person(theirs.values()) + (f" {told}" if told else "")}


def act_fill_document(engine, run, step, params, actor):
    """``dms.fill-document``: fill the fields of a draft Document's own file (``document``, the run's record when not given) with
    ``values`` (a JSON object keyed by tag; a tag left out, or given as ``""``, stays as it is), or ``answer`` (a task's answer
    that asked each field on its own, ``{{supply}}``), through Collabora (a workbook and a presentation are written by Nova itself), replace
    the draft's file with the filled one (a new version of the document, as a saved edit is). Only words that change the file
    are written (:func:`_changed`): a field changed in the file since the answer's form was read is not written over, and is
    named. A document that is not a draft is refused in words. A workbook is calculated once after it is written
    (``package_fields.check_workbooks``): the answer then has ``checked`` and ``errors``, and the summary names each error value."""
    if params.get("documents") not in (None, "", []):
        return _fill_each(engine, run, step, params, actor)
    # (an agent's answer worked out by an action is written by the fuller fill, by its checks: only its figures are drawn by the other)
    if any(params.get(k) not in (None, "", False, []) for k in BEYOND) or engine.writing_unread() and _figures_given(params) is None:
        got = _fill_fully(engine, run, step, params, actor)
        sorted_ = got.pop("figures_to_draw", None)
        if (figures_wanted := _figures_given(params) if sorted_ is None else sorted_) and got["document"]:   # drawn into what was just written
            act_fill_document(engine, run, step, {"document": got["document"], "figures": figures_wanted}, actor)
        return got
    hub = engine.hub
    cool = _cool()
    _write_to(engine, _ref(params.get("document") or run.get("record")))
    doc, data = _own(hub, params.get("document") or run.get("record"))
    sheet = _ext(doc["file"]) == "xlsx"
    slides = _ext(doc["file"]) == "pptx"
    if sheet:
        tags = [fd.alias for fd, _ in _sheet_fields(data)]
    elif slides:
        tags = [fd["key"] for fd, _ in _slide_fields(data)]
    else:
        controls = cool.structure(data, "docx")
        tags = list(dict.fromkeys(c["tag"] for c in controls if c["tag"] and c["type"] in cool.FILLABLE))
    figures, fig_problems = parse_figures(_figures_given(params)) if _figures_given(params) is not None else ([], [])
    if fig_problems:
        raise ValueError(" ".join(fig_problems))
    if figures and (sheet or slides):
        raise ValueError(f"{hub.short_title(doc)} is a {'workbook' if sheet else 'presentation'}: figures are drawn into the text "
                         f"fields of a Word document only.")
    if figures and params.get("answer") is None and params.get("values") in (None, "", {}):
        values, problems = {}, []   # only figures are given: no field's words
    else:
        values, problems = _given(params, tags, partial=True)
    if problems:
        raise ValueError(" ".join(problems))
    kind = "xlsx" if sheet else "pptx" if slides else "docx"
    pf = lib.package_fields   # noqa: F821
    theirs = {}
    if _by_agent(engine, params):   # what the template says a person answers takes neither an agent's words nor its figure
        theirs = _kept_for_a_person(hub, doc, data, kind, [*values, *(f["tag"] for f in figures)])
        values = {t: v for t, v in values.items() if t not in theirs}
        figures = [f for f in figures if f["tag"] not in theirs]
        if theirs and not values and not figures:
            return {"reference": f"{doc['resourceType']}/{doc['id']}", "blob": doc["file"]["blob"], "person": list(theirs.values()),
                    "left": [f["key"] for f in pf.file_fields(data, kind) or [] if f["state"] != "filled"],
                    "summary": f"Nothing was written into {hub.short_title(doc)}." + _left_to_a_person(theirs.values())}
    ref = f"{doc['resourceType']}/{doc['id']}"
    answer = params.get("answer") if isinstance(params.get("answer"), dict) else {}
    seen = hub.db.get_file(str(answer[SHOWN])) if answer.get(SHOWN) else None
    clashed = ""
    if any(_words_of(v) for v in values.values()):
        values, clashes = _changed(values, pf.held_words(data, kind), pf.held_words(seen[0], kind) if seen else None)
        if clashes:
            titles = {f["key"]: f["title"] for f in pf.file_fields(data, kind) or []}
            clashed = (f"Not written, because the file was changed after the form was opened: "
                       f"{', '.join(titles.get(t, t) for t in clashes)}.")
            words = f"{clashed} Open Fill in its fields again to see what each holds now."
            engine.alert(run, step, [notices.named(ref), ": ", notices.when(words, "not all that was given was written into it.", opens=[ref])],
                         assignee=str(answer.get("by") or run.get("started_by") or "") or None, about=ref)
        if not values and not figures:
            left = [f["key"] for f in pf.file_fields(data, kind) or [] if f["state"] != "filled"]
            return {"reference": ref, "blob": doc["file"]["blob"], "left": left,
                    "summary": f"Nothing was written into {hub.short_title(doc)}." + (f" {clashed}" if clashed else "")}
    bold = _bold_tags(hub, run, step, params)   # as in act_fill
    if sheet or slides:
        values = _unbolded(values, bold)
    if sheet:   # a workbook's cells are written by Nova itself; the file stays a workbook
        made = fill_sheet(data, values)
        left = [f["key"] for f in pf.file_fields(made, "xlsx") or [] if f["state"] != "filled"]
    elif slides:   # a presentation's shapes are written by Nova itself; the file stays a presentation
        made = fill_slides(data, values)
        left = [f["key"] for f in pf.file_fields(made, "pptx") or [] if f["state"] != "filled"]
    else:
        wf = lib.word_figures   # noqa: F821
        written = [t for t, v in values.items() if str(v).strip()]
        # a field written again loses the figures drawn for it before
        made = _fill_controls(wf.strip(data, written), controls, values, bold) if written or not figures else data
        made = wf.tidy(_unmarked(made, written))   # a picture deleted from the file drops its source
        if figures:
            made = wf.place(made, figures)   # after the words are written
        left = fields_left(made)
    att = doc["file"]
    new = hub.add_file(actor, doc["resourceType"], made, att.get("name") or f"{hub.short_title(doc)}.{kind}",
                       {"xlsx": XLSX, "pptx": PPTX, "docx": DOCX}[kind])
    hub.update_record(actor, ref, {"file": new},
                      run_id=run.get("id"),
                      comment=("Filled in its fields" if values or not figures else "Drew its figures")
                      + (f"; {_figure_words(figures)}" if figures and values else "")
                      + (f"; still to fill: {', '.join(left)}." if left else ".") + (f" {clashed}" if clashed else ""))
    found, told = pf.check_workbooks(hub, [ref])[ref] if sheet else (None, "")
    return {"reference": ref, "blob": new["blob"], "left": left, **(found or {}), **({"person": list(theirs.values()), "for_a_person": len(theirs)} if theirs else {}),
            "summary": f"Filled in {hub.short_title(doc)}" + (f" ({_figure_words(figures)})" if figures else "")
                       + (f"; {len(left)} field(s) are still to fill ({', '.join(left)})." if left else ": no field is left to fill.")
                       + _left_to_a_person(theirs.values()) + (f" {clashed}" if clashed else "") + (f" {told}" if told else "")}


# ------------------------------------------------------------------------------------------ a file's fields, through a chat
def _told_file(hub, member, ref: str) -> tuple[dict, str, bytes] | None:
    """``(the document as ``member`` reads it, its file's kind, the file's bytes)``, read as opening it on the page is; None
    for a record that is no document, or has no Word, Excel or PowerPoint file they are given."""
    if not hub.is_a(ref.split("/", 1)[0], "Document"):
        return None
    rec = hub.read_record(member, ref)
    att = rec.get("file") if isinstance(rec.get("file"), dict) else None
    if not att or not att.get("blob") or _ext(att) not in ("docx", "xlsx", "pptx"):
        return None
    return rec, _ext(att), hub.read_file(member, ref, att["blob"])[0]


def _fill_refused(hub, member, ref: str) -> None:
    """Refused, in words, where ``member`` could not fill the fields of the document's own file now: it is not theirs to
    write, it is no draft with fields, or somebody has the file open in the editor."""
    hub.read_record(member, ref)
    doc = _document(hub, ref)
    if lib.left_blank.is_blank(doc):   # noqa: F821
        raise Invalid(f"{doc.get('title')} is marked as intentionally left blank, so its fields are not asked for.")
    rt = hub.record_type_for_reading(ref.split("/", 1)[0])
    if why := hub.edit_refusal(member, rt, ref, doc) or hub.field_refusal(member, rt, rt.field("file"), doc):
        raise Denied(why)
    if problems := document_problems(hub, doc):
        raise Invalid(problems[0])
    if hooks.held_open(hub, ref, "file", doc["file"]["blob"]):
        raise Invalid(f"the file in {rt.field('file')['label']} of {schema.a_an(schema.mid_sentence(rt.label))} is open in the editor: "
                      f"it is not replaced while somebody has it open. Run this again once it is closed")


def fields_told(hub, member, ref: str) -> list[dict] | None:
    """Each fill-in field of the document's own file: ``tag``, ``title``, ``kind``, ``state`` (filled, empty, guidance or
    marked), ``asks`` (what goes in it) and ``value`` (what it holds, when filled). None for a record with no such file.
    What the template's definitions say is told only to whoever could fill the fields, as the page's form is."""
    got = _told_file(hub, member, ref)
    if got is None:
        return None
    rec, ext, data = got
    pf = lib.package_fields   # noqa: F821
    try:
        _fill_refused(hub, member, ref)
        defs = pf.definitions_of_document(hub, _document(hub, ref))
    except (Denied, Invalid):
        defs = {}
    held = pf.held_words(data, ext)
    boxes = _boxes(data) if ext == "docx" else {}
    takes = {f["alias"]: SHEET_TAKES.get(f["kind"], f["kind"]) for f in lib.xlsx_fill.read_fields(data)["fields"]} if ext == "xlsx" else {}   # noqa: F821
    out = []
    for f in pf.file_fields(data, ext, context=True, guidance=True) or []:
        tag = f["key"]
        box = boxes.get(tag) or {}
        kind = takes.get(tag) or box.get("type") or "text"
        choices = f"one of: {'; '.join(box['choices'])}." if box.get("choices") else ""
        asks = " ".join(x for x in (definition_help(pf.definition_of(defs, tag), held.get(tag, "")), choices,
                                    f.get("guidance", ""), f.get("context", "")) if x)
        out.append({"tag": tag, "title": f["title"], "kind": kind, "state": f["state"], "asks": asks,
                    **({"value": held[tag]} if held.get(tag) else {})})
    return out


def fill_told(hub, member, ref: str, values: dict, write: bool) -> dict:
    """``values`` (``{tag: words}``) into the fields of a draft's own file, for ``member``'s chat: ``{"changes": [{"tag",
    "title", "was", "now"}], "left"}``. Without ``write`` nothing is written. Refused as the page's fill refuses, and
    written by the action its work runs (``dms.fill-document``), the words as a writer's answer."""
    _fill_refused(hub, member, ref)
    _, ext, data = _told_file(hub, member, ref)
    pf = lib.package_fields   # noqa: F821
    fields = {f["key"]: f for f in pf.file_fields(data, ext) or []}
    got, problems = parse_values(values, list(fields), partial=True)
    if not problems:
        defs = pf.definitions_of_document(hub, _document(hub, ref))
        takes = {f["alias"]: f["kind"] for f in lib.xlsx_fill.read_fields(data)["fields"]} if ext == "xlsx" else {}   # noqa: F821
        for tag, words in got.items():
            d = pf.definition_of(defs, tag)
            if d:
                problems += lib.field_definitions.value_problems({**d, "tag": tag}, words)   # noqa: F821
                if d.get("kind"):
                    continue
            if takes.get(tag) in ("number", "date") and str(words).strip():
                try:
                    lib.xlsx_fill.convert_value(words, takes[tag], False, False)   # noqa: F821
                except ValueError as why:
                    problems.append(f"{fields[tag]['title']} takes {why}, not {str(words).strip()[:60]}.")
    if problems:
        raise Invalid(" ".join(problems), problems)
    held = pf.held_words(data, ext)
    write_these = _changed(got, held, None)[0]
    if not write_these:
        raise Invalid("Nothing would change: every value is empty or is what its field holds already.")
    changes = [{"tag": t, "title": fields[t]["title"], "was": held.get(t, ""), "now": v} for t, v in write_these.items()]
    if not write:
        return {"changes": changes}
    try:
        made = act_fill_document(hub.engine, {"record": ref}, None, {"answer": {"values": write_these}}, member)
    except ValueError as why:
        raise Invalid(str(why)) from why
    return {"changes": changes, "left": made["left"]}


def standin_values(ctx) -> dict:
    """The stand-in model's values: a short line for each field, from its name, field by field when the step asks each on
    its own, else as one JSON object. A person or a model writes the real ones."""
    shown = _shown_fields(ctx)
    fields = shown.get("fields") if isinstance(shown, dict) else None
    if not fields:
        return {"answer": {}, "escalate": True, "reason": "the template's fields were not read"}
    asked = {f.get("name") for f in ctx.get("fields") or []}
    if "values" not in asked and asked:
        asked -= {f.get("name") for f in ctx.get("fields") or [] if f.get("group")}   # what already holds words is left as it is
        return {"answer": {f["name"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields if f.get("name") in asked},
                "reason": "a line for each field of the template"}
    values = {f["tag"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields}
    return {"answer": {"values": json.dumps(values, ensure_ascii=False)}, "reason": "a line for each field of the template"}


def _fillable(hub, member, ref: str) -> bool:
    """Whether a workflow's editor offers ``ref`` as a template to fill: the test filling it makes."""
    return not template_problems(hub, _document(hub, ref))


def _fields_of(hub, member, rec: dict) -> list[dict]:
    """The fill-in fields of the record's Word, Excel or PowerPoint file, for the editor to name them by: ``name`` (the
    tag), ``label`` and ``figure`` (whether a figure can go after it). ``rec`` is the record as ``member`` sees it."""
    att = rec.get("file") if isinstance(rec.get("file"), dict) else None
    got = hub.db.get_file(att["blob"]) if att and att.get("blob") else None
    if got is None:
        return []
    ext = _ext(att)
    data, kind = got[0], {"dotx": "docx", "potx": "pptx"}.get(ext, ext)
    if kind != ext:
        data = lib.office_flip.template_to_document(data, ext)[0]   # noqa: F821
    boxes = _boxes(data) if kind == "docx" else {}
    return [{"name": f["key"], "label": f["title"], "figure": bool(f.get("figure")), **boxes.get(f["key"], {})}
            for f in lib.package_fields.file_fields(data, kind) or []]   # noqa: F821


def _boxes(data: bytes) -> dict[str, dict]:
    """The fields of a Word file that take a date or one of a list, by tag, for the editor's own control for each."""
    flat, wc = lib.office_flip, lib.word_controls   # noqa: F821
    out = {}
    try:
        zf = flat.open_zip(data)
        for part in lib.package_fields._word_parts(zf):   # noqa: F821
            for c in wc.scan(flat.xml_text(zf, part) or ""):
                if wc.is_field(c) and c.kind == "date":
                    out[c.tag] = {"type": "date"}
                elif wc.is_field(c) and c.kind == "drop-down-list":
                    out[c.tag] = {"type": "choice", "choices": [shown for shown, _ in wc.list_items(c)]}
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError):
        return {}
    return out


def _named_refs(hub, member, title: str, workflow: str) -> list[str]:
    """The released templates of that name in the spaces that use the workflow ``workflow``, for the editor to read their fields from."""
    from nova import space_starts
    wf = hub._active_workflow(workflow)
    spaces = space_starts.spaces(hub, wf) if wf is not None and wf.in_spaces else []
    return [f"{d['resourceType']}/{d['id']}" for space in spaces for d in _of_name(hub, title, space)]


def _fill_said(hub, params: dict) -> str:
    """A ``dms.fill-template`` step that names its template, or says what is made, in words; "" for any other."""
    name, makes = str(params.get("template_named") or "").strip(), str(params.get("makes") or "").strip()
    rt = hub.record_type(makes) if makes else None
    if not name and rt is None:
        return ""
    what = f"the template named “{name}” in the space" if name else "the template"
    return f"Fills {what}" + (f", and makes {schema.a_an(schema.mid_sentence(rt.label))}" if rt else "")


ACTION_SAID = {"dms.fill-template": _fill_said}
OFFERS = {"dms.fillable": {"offered": _fillable, "fields": _fields_of, "named": _named_refs}, "dms.with-fields": {"fields": _fields_of}}
ACTIONS = {"dms.template-fields": act_fields, "dms.fill-template": act_fill,
           "dms.document-fields": act_document_fields, "dms.fill-document": act_fill_document}
GUARDS = {"dms-template-values": guard_values, "dms-document-values": guard_values,
          "dms.template-start": start_guard, "dms.fill-document-start": fill_start_guard}
ACTION_CHECKS = {"dms.fill-template": check_fill}
PROVIDERS = {"dms-document-fields": provide_document_fields}
STANDINS = {"dms-template-values": standin_values, "dms-document-values": standin_values}
