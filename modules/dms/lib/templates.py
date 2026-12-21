"""Document control, templates: a released Word document with fill-in fields (content controls) is filled through
Collabora and filed as a new draft document. This file holds what the dms-template-fill workflow runs: the start
guard, the action that reads the template's fields, the guard on the values a person or an agent gives, the action
that fills the file and files the draft, and the stand-in answer.

A document made from a template (a package's copy, marked ``to_fill``) is filled where it stands: the dms-document-fill
workflow reads the draft's own fields, a person or an agent holding document-author gives their values, and
``dms.fill-document`` writes them into the draft's own file, which any workflow's edge may also call.

Collabora is the core's (``nova.integrations.collabora``); what a template is, who may fill one and where the result
goes is this module's."""

import io
import json
import re
import zipfile
from html import unescape

from nova import filetext, keylinks, schema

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
_KEPT = frozenset({"values", "outcome", "comment", "by", "by_kind", "by_name", "event", "approved_by", "signature",
                   "meaning", "each", "person"})


def _cool():
    from nova.integrations import collabora
    return collabora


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
    if doc.get("status") != "released":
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


def _held_words(data: bytes) -> dict[str, str]:
    """What each fill-in field of a Word document holds now (its words, by tag): only a field with words of its own, not one that
    shows the template's guidance, is empty or is marked {REQUIRES INPUT}."""
    try:
        flat = lib.office_flip   # noqa: F821
        wc = lib.word_controls   # noqa: F821
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            text = flat.xml_text(zf, flat.main_part(zf, "word/document.xml"))
        return {c.tag: " ".join(unescape(c.shown).split()) for c in wc.scan(text or "")
                if wc.is_field(c) and wc.state(c) == "filled"}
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


def definition_help(d: dict | None) -> str:
    """A field's definition as the help of the form that asks a person for it: ``What goes in it. For example: ... Limit: ...
    Source: ...`` (each sentence only when the definition has it, closed with a full stop); empty when it has none of these."""
    if not d:
        return ""

    def stop(words: str) -> str:
        words = " ".join(str(words or "").split())
        return words + ("" if not words or words.endswith((".", "!", "?", "…", ":")) else ".")
    pf = lib.package_fields   # noqa: F821
    parts = [stop(d.get("what")), f"For example: {stop(d['example'])}" if d.get("example") else "",
             f"Limit: {pf.limit_words(d.get('limit'))}." if pf.limit_words(d.get("limit")) else "",
             f"Choose from: {'; '.join(d['choices'])}." if d.get("choices") else "",
             f"Source: {stop(d['source'])}" if d.get("source") else ""]
    return " ".join(p for p in parts if p)


def _form(fields: list[dict], controls: dict[str, str], prefilled: dict | None = None) -> list[dict]:
    """The form a person fills (``fields_from`` of the step that asks): a field for each fill-in field, labelled by its
    title in Word (its tag in words when it has none), what it holds or shows now and the words it takes as the field's
    help, said in plain words and never as the tag. A field Nova filled when the document was made (``prefilled``: tag ->
    ``{"from", "words"}``) holds those words and says where they came from (``Filled from DOC-12``); one a member wrote from
    what it read adds ``"by"``, the member's name, and says who and from which documents (``Filled by Ana from DOC-12 and
    DOC-31``), or that it named none (``Written by Ana, no document named``). Words for a text
    field (a line break or a new paragraph kept), a line for a choice or a date; none is required (left empty, a field
    stays as it is, still to fill).

    A field its template defines (dms 66: ``definition``, see ``field_definitions.py``) has the definition as its help, in place of
    the template's guidance: what goes in it, then ``For example: ...``, ``Limit: ...`` and the ``Source`` the answer comes from, and
    its label ends ``(required)`` unless the definition says it is not required. One whose definition says none of these keeps the guidance (a field that holds words or is marked says that, and then the definition)."""
    out = []
    for f in fields:
        multi = controls.get(f["tag"]) in ("plain-text", "rich-text")
        pre = (prefilled or {}).get(f["tag"])
        said = []
        if pre:
            said.append(_filled_by(pre.get("from"), pre.get("by")))
        elif lib.word_controls.MARK in (f.get("guidance") or ""):   # noqa: F821 - nobody could answer it: it needs a person's words
            said.append(f"Marked {lib.word_controls.MARK}: it needs your input.")   # noqa: F821
        if (shown := definition_help(f.get("definition"))):   # what the template's author wrote down for this field, said whatever it holds
            said.append(shown)
        elif not said and f.get("guidance"):   # the template's own words, closed with a full stop so the next sentence is one
            g = f["guidance"].rstrip()
            said.append(f"The template shows: {g}" + ("" if g.endswith((".", "!", "?", "…", ":")) else "."))
        if f.get("times", 1) > 1:
            said.append(f"It appears {f['times']} times; each gets these words.")
        said.append(f"It takes {f['kind']}.")
        label = (f.get("alias") or field_title(f["tag"]))[:200]
        if (f.get("definition") or {}).get("required"):
            label = label[:190] + " (required)"
        help_, links = keylinks.join(said)
        spec = {"name": f["name"], "label": label, "type": "text" if multi else "string",
                "help": help_, "max_length": MAX_FIELD if multi else 500, **({"help_links": links} if links else {})}
        if pre and pre.get("words"):
            spec["default"] = pre["words"][:MAX_FIELD if multi else 500]
        out.append(spec)
    return out


def read_fields(data: bytes, ext: str = "docx", prefilled: dict | None = None, by: dict | None = None,
                definitions: dict | None = None) -> dict:
    """What a doer is told of a template (a ``.docx``, or a ``.dotx``, read as the document it makes): ``fields`` (one per
    tag: ``tag``, ``name``: what the form asks it as (:func:`form_names`), ``alias``, ``kind``, ``times`` it appears,
    ``guidance``: the placeholder text the template shows in it, ``around``: the template's own words by it), ``form``:
    the field specs a person fills, one for each (:func:`_form`), ``skipped`` (what is left alone, in words) and ``text``:
    the template's words, cut at :data:`MAX_TEXT`. A new line in a value is a line break; in a field that sits on a line
    of its own it starts a new paragraph (its ``kind`` says so). ``prefilled``: tag -> where the words came from; ``by``: tag ->
    the member who wrote them from what it read. ``definitions``: the definitions of the package the document is in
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
    now = _held_words(data) if prefilled else {}
    known = {t: {"from": src, "words": now[t], **({"by": by[t]} if (by or {}).get(t) else {})}
             for t, src in (prefilled or {}).items() if now.get(t)}
    return {"fields": found, "form": _form(found, kinds, known), "skipped": list(dict.fromkeys(skipped)),
            "text": words[:MAX_TEXT] + (" ..." if len(words) > MAX_TEXT else "")}


SHEET_TAKES = {"text": "text", "number": "a number", "date": "a date (like 2026-12-31)"}


def read_sheet_fields(data: bytes, prefilled: dict | None = None, by: dict | None = None, definitions: dict | None = None) -> dict:
    """What a doer is told of a workbook, in the shape :func:`read_fields` gives for a Word document, so one form and one check
    serve both: a field for each ``fill_`` name of one cell (its ``tag`` is the name without ``fill_``; ``takes`` says whether
    its cell takes text, a number or a date), labelled by the name in words, with where the cell is (``Inputs!B2``), the words
    beside it, what the sheet's own input message says and what it holds or is marked as now, below it. A name that is a table
    is ``skipped`` in words: it is written in the office editor. A field Nova filled when the document was made says where
    the words came from (and who wrote them, from ``by``), as a Word field does. ``definitions``: as :func:`read_fields` has it; a
    field it defines has ``definition``, its help says what goes in it, and its label ends ``(required)``. No call is made to Collabora."""
    xf = lib.xlsx_fill   # noqa: F821
    flat = lib.office_flip   # noqa: F821
    data, _ = flat.template_to_document(data, "xltx")
    got = xf.read_fields(data)
    every = xf.field_states(data)
    states = {fd.alias: st for fd, st in every}
    held = xf.field_words(data)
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
        pre = tag in (prefilled or {}) and bool(held.get(tag))
        src = (prefilled or {}).get(tag)
        if pre:
            said.append(_filled_by(src, (by or {}).get(tag)))
        elif states.get(tag) == "marked":
            said.append(f"Marked {lib.package_fields.MARK}: it needs your input.")   # noqa: F821
        elif held.get(tag):
            said.append(f"The cell holds: {held[tag][:200]}.")
        if f["labels"].get("left"):
            said.append(f"The cell beside it says: {f['labels']['left']}.")
        if (shown := definition_help(defined)):
            said.append(shown)
        elif f["guidance"]:
            said.append(f"The sheet says: {f['guidance'].rstrip('.')}.")
        said.append(f"It is {f['cells']} and takes {SHEET_TAKES.get(kind, kind)}.")
        help_, links = keylinks.join(said)
        spec = {"name": name, "label": xf.human(tag)[:190] + (" (required)" if (defined or {}).get("required") else ""),
                "type": "string", "help": help_, "max_length": 500, **({"help_links": links} if links else {})}
        if pre:
            spec["default"] = held[tag][:500]
        form.append(spec)
    return {"fields": fields, "form": form, "skipped": list(dict.fromkeys(skipped)), "text": got["text"]}


def fill_sheet(data: bytes, values: dict) -> bytes:
    """The workbook with ``values`` (``{tag: text}``, the tag the name without ``fill_``) written into its cells: a blank text
    leaves its cell as it is, and so does a text the cell already holds (it is not written again, which would turn a number
    into text). A cell that was marked {REQUIRES INPUT} given words has its red taken off. A ValueError in words, before
    anything is written, when nothing is given, or a value is not of the kind its cell takes."""
    xf = lib.xlsx_fill   # noqa: F821
    held = xf.field_words(data)
    todo = {k: v for k, v in values.items() if str(v).strip() and " ".join(str(v).split()) != held.get(k)}
    if not any(str(v).strip() for v in values.values()):
        raise ValueError("There is nothing to put in the workbook: every field was left empty.")
    return xf.fill(data, todo) if todo else data


def read_slide_fields(data: bytes, prefilled: dict | None = None, by: dict | None = None, definitions: dict | None = None) -> dict:
    """What a doer is told of a presentation (a ``.pptx``, or a ``.potx`` read as the presentation it makes), in the shape
    :func:`read_fields` gives for a Word document, so one form and one check serve all: a field for each ``fill_`` shape (its
    ``tag`` is the name without ``fill_``; ``slide`` is where it is, ``guidance`` the shape's alt text or the placeholder it
    shows), labelled by the name in words, with what it holds or is marked as now, below it. A shape that is not a text shape is
    ``skipped`` in words. ``prefilled``, ``by`` and ``definitions`` are as :func:`read_sheet_fields` has them. No call is made to
    Collabora."""
    pf = lib.pptx_fill   # noqa: F821
    flat = lib.office_flip   # noqa: F821
    data, _ = flat.template_to_document(data, "potx")
    shapes = pf.shapes(data)
    held = pf.field_words(data)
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
        pre = tag in (prefilled or {}) and bool(held.get(tag))
        if pre:
            said.append(_filled_by((prefilled or {})[tag], (by or {}).get(tag)))
        elif s.state == "marked":
            said.append(f"Marked {lib.package_fields.MARK}: it needs your input.")   # noqa: F821
        elif held.get(tag):
            said.append(f"The shape holds: {held[tag][:200]}.")
        if (shown := definition_help(defined)):
            said.append(shown)
        elif s.guidance:
            said.append(f"The template shows: {s.guidance.rstrip('.')}.")
        if len(group) > 1:
            said.append(f"It appears {len(group)} times; each gets these words.")
        said.append(f"It is on slide {s.slide} and takes text.")
        help_, links = keylinks.join(said)
        spec = {"name": name, "label": field_title(tag)[:190] + (" (required)" if (defined or {}).get("required") else ""),
                "type": "text", "help": help_, "max_length": MAX_FIELD, **({"help_links": links} if links else {})}
        if pre:
            spec["default"] = held[tag][:MAX_FIELD]
        form.append(spec)
    words = pf.text_of(data)
    return {"fields": fields, "form": form, "skipped": list(dict.fromkeys(skipped)),
            "text": words[:MAX_TEXT] + (" ..." if len(words) > MAX_TEXT else "")}


def fill_slides(data: bytes, values: dict) -> bytes:
    """The presentation with ``values`` (``{tag: text}``, the tag the name without ``fill_``) written into its shapes: a blank
    text leaves its shape as it is, and so does a text the shape already holds. A shape that was marked {REQUIRES INPUT} given
    words has its red taken off. A ValueError in words, before anything is written, when nothing is given."""
    pf = lib.pptx_fill   # noqa: F821
    held = pf.field_words(data)
    todo = {k: v for k, v in values.items() if str(v).strip() and " ".join(str(v).split()) != held.get(k)}
    if not any(str(v).strip() for v in values.values()):
        raise ValueError("There is nothing to put in the presentation: every field was left empty.")
    return pf.fill(data, todo) if todo else data


def fill_template(data: bytes, ext: str, values: dict) -> bytes:
    """The ``.docx`` a Word template makes once filled: ``values`` is ``{tag: text}`` (a tag that is not the template's, or
    a template with nothing to write, is a ValueError in words; a blank text leaves its field as it is). ``ext``: ``docx``
    or ``dotx``; a template type has its main part's content type changed first (``template_to_document``), and Collabora is
    only asked about the document. A new line in a text is a line break (Collabora's own way); in a rich-text field that sits
    on a line of its own, Nova writes one paragraph for each line into the document part itself, after Collabora has
    filled the fields (Collabora hands such a field back as a plain-text one, with line breaks), so it is a rich-text field
    again in its place and its paragraph style."""
    cool = _cool()
    doc, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821
    controls = cool.structure(doc, "docx")
    have = {c["tag"] for c in controls if c["tag"] and c["type"] in cool.FILLABLE}
    unknown = [t for t in values if t not in have]
    if unknown:
        raise ValueError(f"These are not fields of the template: {', '.join(map(str, unknown))} "
                         f"(its fields are {', '.join(sorted(have))}).")
    return _fill_controls(doc, controls, {k: str(v) for k, v in values.items()})


def _fill_controls(doc: bytes, controls: list[dict], values: dict) -> bytes:
    """``doc`` (a ``.docx``) with its controls filled from ``values`` (by tag); ``controls``: what Collabora's structure
    said of ``doc``."""
    cool, wc, flat = _cool(), lib.word_controls, lib.office_flip   # noqa: F821
    todo = {c["index"]: values[c["tag"]] for c in controls
            if c["tag"] in values and c["type"] in cool.FILLABLE and str(values[c["tag"]]).strip()}
    if not todo:
        raise cool.CollaboraError("There is nothing to put in the template: every field was left empty.")
    zf = flat.open_zip(doc)
    xml = flat.xml_text(zf, flat.main_part(zf, "word/document.xml")) or ""
    by_tag: dict[str, list] = {}
    for c in wc.scan(xml):
        by_tag.setdefault(c.tag, []).append(c)
    counted = {t: sum(1 for c in controls if c["tag"] == t) for t in {c["tag"] for c in controls}}
    seen: dict[str, int] = {}   # the nth control Collabora lists with a tag is the nth the part holds with it
    lines = []                  # (tag, nth, text): a block-level rich-text field is given its paragraphs afterwards
    for c in controls:
        k = seen.get(c["tag"], 0)
        seen[c["tag"]] = k + 1
        mine = by_tag.get(c["tag"], [])
        if c["index"] in todo and k < len(mine) and mine[k].block and len(mine) == counted[c["tag"]]:
            lines.append((c["tag"], k, todo[c["index"]]))
    # Collabora writes every field (a new line becomes a line break): a rich-text field on a line of its own comes back
    # as a plain-text one, and loses its paragraphs. So Nova gives it one paragraph for each line after Collabora has
    # written, in the document part itself, and the field is a rich-text field again.
    out = cool.fill(doc, "docx", todo)
    if lines:
        zf = flat.open_zip(out)
        main = flat.main_part(zf, "word/document.xml")
        xml = flat.xml_text(zf, main) or ""
        for tag, k, text in lines:
            mine = [c for c in wc.scan(xml) if c.tag == tag]
            if k < len(mine):
                xml = wc.fill_one(xml, mine[k], text) or xml
        out = flat.rewrite(out, {main: xml.encode("utf-8")})
    return out


# ------------------------------------------------------------------------------------------------------------ figures
MAX_FIGURES = 12      # figures one fill may draw
MAX_CAPTION = 300     # characters of a figure's caption
_FIGURE_KEYS = {"kind", "source", "caption"}


def _figures_given(params: dict):
    """The ``figures`` a fill action is given: its own param, else the ``figures`` of a task's answer; None when it has none."""
    got = params.get("figures")
    if got is None and isinstance(params.get("answer"), dict):
        got = params["answer"].get("figures")
    return got if got not in (None, "", {}) else None


def parse_figures(raw) -> tuple[list[dict] | None, list[str]]:
    """The figures a fill is given, ``{tag: {kind, source, caption?}}`` (one JSON object, as text or already one), drawn:
    ``(figures, problems)``; each figure is ``{tag, kind, source, caption, svg, png, note}``. Every source goes through
    ``lib.figures.draw`` (its limits and its cleaning as they are), and what it refuses is said in words that name the
    figure's tag; nothing is placed here, so a refused figure leaves the document as it was."""
    fig = lib.figures   # noqa: F821
    if isinstance(raw, (str, bytes)):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw.strip()).strip()
        try:
            raw = json.loads(text)
        except ValueError:
            return None, ['The figures are a JSON object keyed by each picture field\'s tag, e.g. {"fig_plan": {"kind": "dot", "source": "digraph { a -> b }"}}.']
    if not isinstance(raw, dict):
        return None, ["The figures are a JSON object keyed by each picture field's tag, not a list or a single value."]
    if len(raw) > MAX_FIGURES:
        return None, [f"A fill may draw at most {MAX_FIGURES} figures; it was given {len(raw)}."]
    out, problems = [], []
    for tag, spec in raw.items():
        where = f"Figure {tag}"
        if not isinstance(spec, dict):
            problems.append(f"{where}: give {{kind, source, caption}}, with the kind one of {', '.join(fig.KINDS)}.")
            continue
        extra = sorted(set(spec) - _FIGURE_KEYS)
        if extra:
            problems.append(f"{where}: {', '.join(map(str, extra))} is not part of a figure (it has kind, source and caption).")
            continue
        caption = spec.get("caption")
        if caption is not None and (not isinstance(caption, str) or len(caption) > MAX_CAPTION):
            problems.append(f"{where}: the caption is text of at most {MAX_CAPTION} characters.")
            continue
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


def place_figures(docx: bytes, figures: list[dict]) -> bytes:
    """``docx`` with each drawn figure (:func:`parse_figures`) in the picture control with its tag, at the control's size,
    with the PNG as the picture Word falls back to when there is one. A tag that is not a picture control of the document is a
    ValueError in words that name the figure."""
    wc = lib.word_controls   # noqa: F821
    for f in figures:
        try:
            if f["png"]:
                docx = wc.set_picture(docx, f["tag"], f["svg"], "image/svg+xml", fallback_png=f["png"])
            else:
                docx = wc.set_picture(docx, f["tag"], f["svg"], "image/svg+xml")
        except wc.PictureError as e:
            raise ValueError(f"Figure {f['tag']}: {e}.") from e
    return docx


def kept_figures(held: str | None, figures: list[dict]) -> str:
    """The ``figures`` field of a Document once ``figures`` are drawn: what it held (a JSON list) with each tag's source
    replaced by the new one, so a revision redraws from the latest source and a figure given before stays as it was."""
    try:
        have = json.loads(held) if held else []
    except ValueError:
        have = []
    by_tag = {h["tag"]: h for h in have if isinstance(h, dict) and h.get("tag")}
    for f in figures:
        by_tag[f["tag"]] = {"tag": f["tag"], "kind": f["kind"], "source": f["source"], **({"caption": f["caption"]} if f["caption"] else {})}
    return json.dumps(list(by_tag.values()), ensure_ascii=False)


def drawn_figures(held: str | None, figures: list[dict]) -> str:
    """The ``figures_drawn`` field of a Document once ``figures`` are drawn: what it held (a JSON list of ``{tag, kind, caption?}``,
    the figures drawn in the revision being written; release clears it) with each tag's entry replaced by the new one."""
    try:
        have = json.loads(held) if held else []
    except ValueError:
        have = []
    by_tag = {h["tag"]: h for h in have if isinstance(h, dict) and h.get("tag")}
    for f in figures:
        by_tag[f["tag"]] = {"tag": f["tag"], "kind": f["kind"], **({"caption": f["caption"]} if f["caption"] else {})}
    return json.dumps(list(by_tag.values()), ensure_ascii=False)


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


def guard_values(values, ctx, hub=None) -> list[str]:
    """The hard rule on the values someone gives for a template: words for the fields the template has (named by
    their tag, pictures left out) and for no other; given as one JSON object, a text for every one of them; and words
    for at least one. A field its template defines (dms 66: ``definition`` on the field, from the package's definitions) also
    holds its answer to the definition's kind, limit and choices (``field_definitions.value_problems``), each refusal naming the
    tag; one with no definition is held to what it always was."""
    shown = ((ctx.get("context") or {}).get("fields") or {})
    fields = shown.get("fields") if isinstance(shown, dict) else None
    if fields is None:
        return ["The template's fields were not read, so the values cannot be checked."]
    got, problems = answer_values(values, [f["tag"] for f in fields])
    for f in fields if got is not None else []:   # a workbook's cell takes text, a number or a date: said before it is written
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


def act_fill(engine, run, step, params, actor):
    """``dms.fill-template``: fill the released template with ``values`` (a JSON object keyed by tag), or ``answer`` (a
    task's answer that asked each field on its own), through Collabora and file the result as a new draft Document,
    ``title``, kept by ``keeper``, made from the template (``made_from``). Returns the new document's
    reference."""
    hub = engine.hub
    cool = _cool()
    doc, data, ext = _template(hub, params.get("template") or run.get("record"))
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
    else:
        values, problems = _given(params, tags, partial=False)
    if problems:
        raise ValueError(" ".join(problems))
    if slides:
        made = fill_slides(flipped, values)
    else:
        made = _fill_controls(flipped, controls, values) if not figures or any(str(v).strip() for v in values.values()) else flipped
        if figures:
            made = place_figures(made, figures)
    att = hub.add_file(actor, doc["resourceType"], made, f"{title}.{'pptx' if slides else 'docx'}",
                       PPTX if slides else DOCX)   # what is made is the template's own kind of document
    where = {k: doc[k] for k in ("owned_by", "parent") if doc.get(k)}  # kept beside the template
    new = hub.create_record(actor, doc["resourceType"], {
        **where, "title": title, "keeper": params.get("keeper"), "file": att,
        "made_from": {"reference": f"{doc['resourceType']}/{doc['id']}"},   # the exact release it was filled from (it is in force, so its last version is it)
        "made_from_version": hub.record_version(f"{doc['resourceType']}/{doc['id']}"),
        **({"made_from_revision": doc["revision"]} if doc.get("revision") is not None else {}),
        **({"figures": kept_figures(None, figures), "figures_drawn": drawn_figures(None, figures)} if figures else {}),   # the sources, kept with the document: a revision redraws from them; what was drawn, for the approval
    }, run_id=run["id"])
    ref = f"{doc['resourceType']}/{new['id']}"
    return {"reference": ref, "id": new["id"], "blob": att["blob"],
            "summary": f"Filled {hub.short_title(doc)} and filed {ref} as a draft" + (f"; {_figure_words(figures)}." if figures else ".")}


# ------------------------------------------------------------------------------------------ a draft's own fields
def document_problems(hub, doc: dict | None) -> list[str]:
    """Why ``doc`` (a Document record) is not a draft whose own fields can be filled in place now, in words; [] when it can.
    Only a draft is changed (a document in review or in force is what was approved), only a Word document (.docx), a
    workbook (.xlsx) or a presentation (.pptx), and never a template (a template is filled into a new document, and keeps its fields); a Word document
    is not filled where Collabora is not set up (a workbook's cells and a presentation's shapes are written by Nova itself)."""
    if doc is None:
        return ["There is no such document."]
    name = hub.short_title(doc)
    if doc.get("status") != "draft":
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
    problems = document_problems(hub, doc)
    if problems:
        return problems
    name = hub.short_title(doc)
    if not doc.get("to_fill") and not lib.package_fields.has_unfilled(hub, doc):   # noqa: F821 - a file attached later has them too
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
    if member is None or not (doc.get("keeper") == who or hub.may_write(member, "Document")):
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


def act_document_fields(engine, run, step, params, actor):
    """``dms.document-fields``: the draft's own fields and its words, for whoever supplies the values."""
    doc, data = _own(engine.hub, params.get("document") or run.get("record"))
    defs = lib.package_fields.definitions_of_document(engine.hub, doc)   # noqa: F821 - dms 66: the package's template defines its fields
    if _ext(doc["file"]) == "xlsx":
        got = read_sheet_fields(data, lib.package_fields.prefilled_of(doc), lib.package_fields.prefilled_by(doc), defs)   # noqa: F821
    elif _ext(doc["file"]) == "pptx":
        got = read_slide_fields(data, lib.package_fields.prefilled_of(doc), lib.package_fields.prefilled_by(doc), defs)   # noqa: F821
    else:
        got = read_fields(data, "docx", lib.package_fields.still_prefilled(doc, data), lib.package_fields.prefilled_by(doc), defs)   # noqa: F821
    got["summary"] = (f"{engine.hub.short_title(doc)} has {len(got['fields'])} field(s) to fill"
                      + (f" and {len(got['skipped'])} it leaves alone." if got["skipped"] else "."))
    return got


def _unmark_sheet(doc: dict, data: bytes, values: dict, words=None) -> str | None:
    """``prefilled`` once a person has written ``values`` into a workbook (or, with ``words``, the function that reads what a
    presentation's shapes hold): each field they gave words different from what its
    cell held (what Nova filled) loses its mark, as :func:`lib.package_fields.unmark_written` does for a Word document.
    None when no mark is lost."""
    pf = lib.package_fields   # noqa: F821
    held = pf._prefilled_lines(doc)
    now = (words or lib.xlsx_fill.field_words)(data)   # noqa: F821
    lost = [k for k in held if k in values and " ".join(str(values[k] or "").split())
            and " ".join(str(values[k]).split()) != now.get(k)]
    return pf._prefilled_text({k: v for k, v in held.items() if k not in lost}) if lost else None


def act_fill_document(engine, run, step, params, actor):
    """``dms.fill-document``: fill the fields of a draft Document's own file (``document``, the run's record when not given) with
    ``values`` (a JSON object keyed by tag; a tag left out, or given as ``""``, stays as it is), or ``answer`` (a task's answer
    that asked each field on its own, ``{{supply}}``), through Collabora (a workbook and a presentation are written by Nova itself), replace
    the draft's file with the filled one (a new version of the document, as a saved edit is) and clear ``to_fill`` once no
    fill-in field is left showing its placeholder. A document that is not a draft is refused in words."""
    hub = engine.hub
    cool = _cool()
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
    if figures and sheet:
        raise ValueError(f"{hub.short_title(doc)} is a workbook: it has no picture fields to draw a figure in.")
    if figures and params.get("answer") is None and params.get("values") in (None, "", {}):
        values, problems = {}, []   # only figures are given: no field's words
    else:
        values, problems = _given(params, tags, partial=True)
    if problems:
        raise ValueError(" ".join(problems))
    if sheet:   # a workbook's cells are written by Nova itself; the file stays a workbook
        made = fill_sheet(data, values)
        left = [f["key"] for f in lib.package_fields.file_fields(made, "xlsx") or [] if f["state"] != "filled"]   # noqa: F821
        lost = _unmark_sheet(doc, data, values)
    elif slides:   # a presentation's shapes are written by Nova itself; the file stays a presentation
        made = fill_slides(data, values)
        left = [f["key"] for f in lib.package_fields.file_fields(made, "pptx") or [] if f["state"] != "filled"]   # noqa: F821
        lost = _unmark_sheet(doc, data, values, lib.pptx_fill.field_words)   # noqa: F821
    else:
        made = _fill_controls(data, controls, values) if not figures or any(str(v).strip() for v in values.values()) else data
        made = _unmarked(made, [t for t, v in values.items() if str(v).strip()])
        if figures:
            made = place_figures(made, figures)
        left = fields_left(made)
        lost = lib.package_fields.unmark_written(doc, data, values)   # noqa: F821 - a field a person changed is no longer Nova's
    att = doc["file"]
    kind = "xlsx" if sheet else "pptx" if slides else "docx"
    new = hub.add_file(actor, doc["resourceType"], made, att.get("name") or f"{hub.short_title(doc)}.{kind}",
                       {"xlsx": XLSX, "pptx": PPTX, "docx": DOCX}[kind])
    ref = f"{doc['resourceType']}/{doc['id']}"
    hub.update_record(actor, ref, {"file": new, "to_fill": bool(left), **({"prefilled": lost} if lost is not None else {}),
                                   **({"figures": kept_figures(doc.get("figures"), figures),
                                      "figures_drawn": drawn_figures(doc.get("figures_drawn"), figures)} if figures else {})},
                      run_id=run.get("id"),
                      comment=("Filled in its fields" if values or not figures else "Drew its figures")
                      + (f"; {_figure_words(figures)}" if figures and values else "")
                      + (f"; still to fill: {', '.join(left)}." if left else "."))
    return {"reference": ref, "blob": new["blob"], "left": left,
            "summary": f"Filled in {hub.short_title(doc)}" + (f" ({_figure_words(figures)})" if figures else "")
                       + (f"; {len(left)} field(s) are still to fill ({', '.join(left)})." if left else ": no field is left to fill.")}


def standin_values(ctx) -> dict:
    """The stand-in model's values: a short line for each field, from its name, field by field when the step asks each on
    its own, else as one JSON object. A person or a model writes the real ones."""
    shown = ((ctx.get("context") or {}).get("fields") or {})
    fields = shown.get("fields") if isinstance(shown, dict) else None
    if not fields:
        return {"answer": {}, "escalate": True, "reason": "the template's fields were not read"}
    asked = {f.get("name") for f in ctx.get("fields") or []}
    if "values" not in asked and asked:
        return {"answer": {f["name"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields if f.get("name") in asked},
                "reason": "a line for each field of the template"}
    values = {f["tag"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields}
    return {"answer": {"values": json.dumps(values, ensure_ascii=False)}, "reason": "a line for each field of the template"}


ACTIONS = {"dms.template-fields": act_fields, "dms.fill-template": act_fill,
           "dms.document-fields": act_document_fields, "dms.fill-document": act_fill_document}
GUARDS = {"dms-template-values": guard_values, "dms-document-values": guard_values,
          "dms.template-start": start_guard, "dms.fill-document-start": fill_start_guard}
STANDINS = {"dms-template-values": standin_values, "dms-document-values": standin_values}
