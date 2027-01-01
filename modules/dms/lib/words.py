"""Words into a document's own Word file (dms 146, #770): ``dms.write-words``, and what of it other modules' code calls.

Through an action (``through``), the step may name file fields of the run's own record: ``into``, where the Word file is written
instead of into a document's own, and ``keep_as``, where the same words are kept too, as Markdown, in the same write.

``how: anew`` makes the file again, from a released template found by its title in the run's space, or from the words alone under the title.
``how: append`` adds a part under a heading at the end of the file there is, once, and ``how: after-note`` right after its note. ``how: fill``
gives each field of the file there is that nobody has filled its ``values``; what a field holds stays. ``how: note`` puts the words (one
paragraph a line) in place of the words of the note at the start; the rest of the file is as it was. ``fill``, ``note`` and ``after-note`` take a
person's words and the organization's own only: an agent's words go in by ``anew`` and ``append``, under the note that says so. The record is
the run's, or the draft document the step names. What is open in the office editor is saved first.

An agent's words are held to what the agent really had, here, whoever worked them out: an address it did not open at that work is taken out, a
``[[link]]`` to a document it was not shown becomes its words, and pictures and raw HTML go. Nova says who wrote them and writes the note that
no person has checked them. A person's own words are written as they are."""

import json
import re

from nova import agent_writes, clock, filetext, hooks, space_starts, through, web_access
from nova import cited as cites
from nova import workflows as wfmod
from nova.actions import KeptApart
from nova.integrations.tapas import public_url

MAX_WORDS = 500000      # characters of the words, the places and the values of one write, together: some two hundred pages
FILE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
CHECK_WORDS = "An agent wrote it after reading words written outside the organization: check what it says before you rely on it."


def _one(text, default: str = "") -> str:
    return " ".join(str(text or "").split()) or default


def file_name(title: str) -> str:
    """The Word file's name: the record's title, without the marks a file name may not hold."""
    return (_one(FILE_NAME.sub(" ", str(title or "")))[:150] or "document") + ".docx"


def file_of(hub, rec: dict, field: str = "file") -> bytes | None:
    """The bytes of the record's own Word file, or of the file in ``field``, or None when it has none (or it is gone)."""
    att = rec.get(field)
    blob = att.get("blob") if isinstance(att, dict) else None
    got = hub.db.get_file(blob) if isinstance(blob, str) and blob else None
    return got[0] if got else None


def now_file(hub, ref: str, rec: dict) -> tuple[dict, bytes | None]:
    """The record and its Word file as they are now, with what people are writing in it in the office editor saved first."""
    hooks.save_open(hub, ref)
    rec = hub.records.read(*ref.split("/", 1)) or rec
    return rec, file_of(hub, rec)


def record_link(hub):
    """What makes a ``[[DOC-12]]`` the text cites a link to that record's page in Nova, in the Word file; None when Nova has no
    address of its own to give (``NOVA_PUBLIC_URL``): the key is then written as words."""
    base = public_url().rstrip("/")
    if not base:
        return None

    def link(key: str):
        ref = str((hub.find_key(None, key) or {}).get("ref") or "")
        return f"{base}/records/{ref}" if "/" in ref else None
    return link


def appended(data: bytes, markdown: str, link=None) -> bytes:
    """The Word file with ``markdown`` after everything else in it (before its last page settings); nothing that is there changes."""
    word = lib.word_write   # noqa: F821

    def change(xml, ctx, styles):
        end = xml.rfind("</w:body>")
        at = xml.rfind("<w:sectPr", 0, end)
        if at < 0 or max(xml.rfind("</w:p>", 0, end), xml.rfind("</w:tbl>", 0, end), xml.rfind("</w:sdt>", 0, end)) > at:
            at = end
        return xml[:at] + word.body_xml(markdown, ctx) + xml[at:]
    return word.edit(data, change, link=link)


def titled(data: bytes, title: str) -> bytes:
    """The file's title property says ``title`` (the record's), when the file has one."""
    from xml.sax.saxutils import escape
    flat = lib.office_flip   # noqa: F821
    if not _one(title):
        return data
    core = flat.xml_text(flat.open_zip(data), "docProps/core.xml")
    if not core or "<dc:title>" not in core:
        return data
    said = escape(_one(title), {'"': "&quot;"})
    new = re.sub(r"<dc:title>.*?</dc:title>", lambda m: f"<dc:title>{said}</dc:title>", core, count=1, flags=re.S)
    return flat.rewrite(data, {"docProps/core.xml": new.encode("utf-8")}) if new != core else data


def from_template(data: bytes, ext: str, values: dict, places: dict, note, link=None, mark: bool = False, title: str = "") -> bytes:
    """A Word document made of a template's file: each place of ``places`` (``{tag: markdown}``) holding its body, each field of ``values``
    (``{tag: words}``) filled, with ``mark`` each field still unfilled holding ``{REQUIRES INPUT}``, and ``note`` (lines) as its note."""
    if ext == "dotx":
        data, _ = lib.office_flip.template_to_document(data, ext)   # noqa: F821
    for tag, body in places.items():
        data = lib.word_write.fill_place(data, tag, str(body), link=link)   # noqa: F821
    data, _, _ = lib.package_fields.fill_file(data, "docx", {k: v for k, v in values.items() if _one(v)}, mark=mark)   # noqa: F821
    if note:
        data = lib.word_write.put_note(data, note)   # noqa: F821
    return titled(data, title)


def has_part(data: bytes, heading: str) -> bool:
    """Whether a top-level heading of the Word file says ``heading``."""
    blocks = (filetext.blocks_of(data, "a.docx", lib.word_write.DOCX) or {}).get("blocks") or []   # noqa: F821
    return any(b.get("level") == 1 and _one(b.get("text")).casefold() == heading.casefold() for b in blocks)


# ------------------------------------------------------------------------------------------- holding an agent's words
def _works(run: dict, step) -> list[str]:
    """The steps of the run whose work the step's words are made of."""
    said = step.through.params if getattr(step, "through", None) else step.params
    heads = (m.group(1).split(".")[0] for m in wfmod.TEMPLATE.finditer(json.dumps(said or {}, default=str)))
    return [sid for sid in dict.fromkeys(heads) if sid in (run.get("steps") or {})]


def known_from(hub, run: dict, name: str) -> list[str]:
    """The addresses that stand in the file of the field ``name`` of the run's record, which count as opened (``known_in``): a file only a
    workflow writes, and none an agent wrote that nobody has read."""
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None or not through.known_field(hub, ref.partition("/")[0], name):
        raise KeptApart("known_in does not name a file of this record that only a workflow writes: nothing was written")
    if name in ((agent_writes.mark_of(rec) or {}).get("fields") or []):
        return []
    att = rec.get(name) if isinstance(rec.get(name), dict) else {}
    got = hub.db.get_file(att["blob"]) if att.get("blob") else None
    if not got:
        return []
    file_name_ = str(att.get("name") or "")
    if filetext.extension(file_name_) == "json":
        try:
            return web_access.addresses_in(json.loads(got[0].decode("utf-8")))
        except ValueError:
            return []
    return web_access.addresses_in([filetext.text_of(got[0], file_name_, att.get("contentType") or "", max_chars=None) or ""])


class Held:
    """An agent's words held to what it had at the works they are made of: the addresses it opened there and the documents it was shown."""

    def __init__(self, engine, run: dict, works, known=()):
        hub = engine.hub
        self.opened = cites.known([*(a for sid in works for a in cites.opened_addresses(engine, run, sid)), *known])
        self.shown: set[str] = set()
        for d in (d for sid in works for d in engine.sources_shown(run, sid)):
            ref = str(d.get("ref") or "")
            att = (hub.records.read(*ref.split("/", 1)) or {}).get("file") if "/" in ref else None
            names = (ref, d.get("key"), d.get("number"), d.get("title"), att.get("name") if isinstance(att, dict) else "")
            self.shown |= {_one(n).casefold() for n in names if _one(n)}
        self.addresses: dict[str, None] = {}
        self.links: dict[str, None] = {}

    def _link(self, m) -> str:
        target, bar, words = m.group(1).partition("|")
        if _one(target).casefold() in self.shown:
            said, gone = cites.cited(words, self.opened)
            self.addresses.update(dict.fromkeys(gone))
            return f"[[{target.strip()}{bar}{said}]]"
        self.links[_one(target)] = None
        return words if bar else target

    def __call__(self, text) -> str:
        text = cites.tidied(cites.lines(text, MAX_WORDS), lambda t: cites.RECORD_LINK.sub(self._link, t))
        # (what is left in [[ ]] with no bracket inside is a document it was shown, and is the only thing not read for addresses)
        text, gone = cites.cited(text, self.opened, links=re.compile(r"\[\[[^\[\]\n]*\]\]"))
        self.addresses.update(dict.fromkeys(gone))
        return text


# ------------------------------------------------------------------------------- into the fields of the run's own record
def own_fields(engine, run: dict, params: dict, writing) -> tuple[str, str, str]:
    """``(the run's record, into, keep_as)``, each field "" when the step names none: asked again at the write of what the workflow was
    asked when it was approved. The record is a draft."""
    hub = engine.hub
    into, keep_as = _one(params.get("into")), _one(params.get("keep_as"))
    ref = str(run.get("record") or "")
    if not (into or keep_as):
        return ref, "", ""
    if not writing:
        raise KeptApart("into and keep_as go with through: nothing was written")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        raise KeptApart("the run is about no record with such a field: nothing was written")
    rt = hub.type_at(hub.record_type_for_reading(rec["resourceType"]), ref)
    for name, how in ((into, "instead"), (keep_as, "beside")):
        if name and (why := through.field_problem(rt, name, how)):
            raise KeptApart(f"{why}: nothing was written")
    if why := agent_writes.not_a_draft(hub, rec):
        raise KeptApart(f"only a draft is written, and the record {why}: nothing was written")
    return ref, into, keep_as


def words_kept(how: str, heading: str, words: str, places: dict, values: dict) -> str:
    """The words of one write as Markdown, as they went into the Word file: the heading of a part that was added, the words, each longer
    text and each value of a template."""
    top = f"# {cites.escaped(heading)}" if how in ("append", "after-note") and heading else ""
    return "\n\n".join(x for x in (top, words, *places.values(), *values.values()) if x and x.strip())


# ------------------------------------------------------------------------------------------------------ the action
def _object(params: dict, name: str) -> dict:
    got = params.get(name)
    if isinstance(got, str) and got.strip():
        try:
            got = json.loads(got)
        except ValueError:
            got = None
    if got in (None, "", {}):
        return {}
    if not isinstance(got, dict) or not all(isinstance(v, (str, int, float)) for v in got.values()):
        raise KeptApart(f"{name}: an object of words, each by the tag of its field in the template")
    return {str(k): str(v) for k, v in got.items()}


def _template(hub, ref: str, rec: dict, name: str) -> tuple[str, bytes, str] | None:
    """``(reference, its file, the file's kind)`` of the released template titled ``name`` in the space the record is in, as
    ``dms.fill-template`` finds one by ``template_named``: only one that everybody who may read what is written there may read. None when
    there is none."""
    t = lib.templates   # noqa: F821
    space = space_starts.space_of(hub, rec)
    if not space:
        raise KeptApart(t.NO_SPACE)
    kind = ref.partition("/")[0]
    found = [d for d in t._of_name(hub, name, space) if t._read_in(hub, d, space, kind)]
    if not found:
        return None
    if len(found) > 1:
        raise KeptApart("more than one released template of that title is in this space, so none is picked: nothing was written")
    source = f"{found[0]['resourceType']}/{found[0]['id']}"
    att = found[0].get("file") if isinstance(found[0].get("file"), dict) else {}
    got = hub.db.get_file(att["blob"]) if att.get("blob") else None
    return (source, got[0], filetext.extension(att.get("name") or "") or "docx") if got else None


def act_write_words(engine, run, step, params, actor):
    """``dms.write-words``: see the top of this file. Returns ``document`` (and ``reference``), ``already`` when the part was there, and
    how many addresses and links were taken out."""
    hub = engine.hub
    how = str(params.get("how") or "anew")
    if how not in ("anew", "append", "after-note", "fill", "note"):
        raise KeptApart("how: anew, append, after-note, fill or note")
    writing = engine.writing_unread()
    run_ref, into, keep_as = own_fields(engine, run, params, writing)
    slot = into or "file"
    if into and params.get("document"):
        raise KeptApart("what is written into a field of the run's record is not also given a document: nothing was written")
    said = params.get("document") or run.get("record")
    ref = str((said.get("reference") if isinstance(said, dict) else said) or "")
    if writing:   # refuses one that is no draft or is not there for whoever answered, saves what is open, and marks it
        if keep_as and run_ref != ref:
            engine.about_to_write(run_ref, fields=[keep_as])
        engine.about_to_write(ref, save_open=True, fields=[f for f in (into, keep_as) if f] if into else ())
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if not into:
        if rec is None or not hub.is_a(ref.partition("/")[0], "Document"):
            raise KeptApart("there is no document there for this to write: nothing was written")
        if why := agent_writes.not_a_draft(hub, rec):
            raise KeptApart(f"only a draft is written, and the document {why}: nothing was written")
        if rec.get("template"):
            raise KeptApart("the document is a template, which keeps its fields: nothing was written")
        att = rec.get("file") if isinstance(rec.get("file"), dict) else None
        if att and filetext.extension(att.get("name") or "") not in ("docx", ""):
            raise KeptApart("the document's file is not a Word file: nothing was written")
        if lib.left_blank.is_blank(rec):   # noqa: F821
            raise KeptApart("the document is marked as intentionally left blank: nothing was written")
        if not writing:
            rec, _ = now_file(hub, ref, rec)
    out = {"document": ref, "reference": ref}

    cause = engine._via[1] if engine._via else None
    by = writing.by if writing else agent_writes.author(engine, run, step, cause)
    person = not by and not (writing and writing.agent)
    by = by or "an agent"
    works = _works(run, step)
    outside = bool(writing and writing.outside) or any(isinstance(got := ((run.get("ctx") or {}).get(sid) or {}).get("outside"), dict)
                                                      and got.get("kind") for sid in works)
    known = str(params.get("known_in") or "")
    if how in ("fill", "note", "after-note") and (writing or not person):
        # (a note says who wrote the file and a field may be a person's to answer: an agent's words change neither)
        raise KeptApart(f"how: {how} takes a person's own words, not an agent's: nothing was written")
    held = None if person else Held(engine, run, works, known_from(hub, run, known) if known else ())
    clean = held or (lambda text: cites.lines(text, MAX_WORDS))

    values, places = _object(params, "values"), _object(params, "places")
    words = str(params.get("words") or "")
    if sum(map(len, [words, *values.values(), *places.values()])) > MAX_WORDS:
        raise KeptApart(f"more than {MAX_WORDS:,} characters of words in one write: nothing was written")
    words = clean(words).strip()
    values, places = {k: _one(clean(v)) for k, v in values.items()}, {k: clean(v).strip() for k, v in places.items()}
    title = _one(clean(params.get("title")))[:200] or _one(hub.title(rec))
    word, link = lib.word_write, record_link(hub)   # noqa: F821
    today = clock.local(engine.instant(), engine.zone()).date().isoformat()
    note = [] if person else [CHECK_WORDS] if outside else []
    handed = writing.handed if writing else ""
    # (the words are a person's, and the record holds an agent's nobody has read: the note names both, and what the action was given may be quoted)
    theirs = f"{handed} handed this in on {today}. This record holds {by}'s words that no person has checked, so check what it says." if handed else ""
    data, tpl, used = file_of(hub, rec, slot), None, ""

    if how == "anew":
        if not person:
            note = [theirs or f"Drafted by {by} on {today}. No person has checked it yet.", *note]
        name = _one(params.get("template_named"))
        if not name and not words:
            raise KeptApart("there are no words to write: nothing was written")
        data = None
        if name:
            found = _template(hub, ref, rec, name)
            if found:
                try:
                    data, tpl = from_template(found[1], found[2], values, places, note, link=link, title=title), found[0]
                    used = " Made from the released template."
                except Exception:  # noqa: BLE001 - as below: the words are written all the same
                    data = None
                    used = " The template could not be used, so the words were written as a plain document."
            else:
                used = " There is no released template of that name in this space, so the words were written as a plain document."
            if data is None and not words:
                raise KeptApart("the template could not be used, and there are no words to write without it: nothing was written")
        if data is None:
            data = word.document(words, title=title, note=note, link=link)
        comment = ("Wrote the words into the document." if person else f"Words {handed} handed in, written into the document." if handed else
                   f"{by}'s words, written into the document: no person has checked them yet.") + used
    elif how in ("fill", "note"):
        if data is None:
            raise KeptApart("the document has no Word file to write in: nothing was written")
        if how == "fill":
            given = {k: v for k, v in values.items() if v}
            if not given:
                raise KeptApart("there are no values to fill: nothing was written")
            data, filled, _ = lib.package_fields.fill_file(data, "docx", given)   # noqa: F821 - only what nobody has filled
            if not filled:
                return {**out, "already": True, "summary": "No field of the file was left to fill, so nothing was written."}
            comment = "Filled fields of the document."
        else:
            if not words:
                raise KeptApart("there are no words for the note: nothing was written")
            data = word.put_note(data, words.split("\n"))
            comment = "Wrote the note at the start of the document."
    else:
        heading = _one(clean(params.get("heading")))[:200]
        if not heading or not words:
            raise KeptApart("a part that is added at the end has a heading and words: nothing was written")
        if data is not None and has_part(data, heading):
            return {**out, "already": True, "summary": "The part was in the document already, so nothing was written."}
        top = f"# {cites.escaped(heading)}"
        if not person:
            note = [theirs or f"{by[:1].upper() + by[1:]} wrote this part on {today}. No person has checked it.", *note]
        # (a heading of the part's own words never starts another part of the document)
        body = "\n\n".join([top, *(f"**{cites.escaped(line)}**" for line in note), re.sub(r"(?m)^([ \t]*)#(?=[ \t])", r"\1##", words)])
        add = word.insert_after_note if how == "after-note" else appended
        data = add(data, body, link=link) if data is not None else word.document(f"# {cites.escaped(title)}\n\n{body}", title=title,
                                                                                link=link)
        comment = ("Added a part after the note of the document." if how == "after-note" else
                   "Added a part at the end of the document." if person else f"Words {handed} handed in, added at the end of the document." if handed else
                   f"{by}'s words, added at the end of the document: no person has checked them.")
    new = hub.add_file(actor, ref.partition("/")[0], data, file_name(title), word.DOCX)
    sets = {slot: new}
    if keep_as:   # (both or neither: one step's transaction)
        text = words_kept(how, _one(clean(params.get("heading")))[:200], words, places, values)
        att = hub.add_file(actor, run_ref.partition("/")[0], text.encode("utf-8"), file_name(title)[:-5] + ".md", "text/markdown")
        if run_ref == ref:
            sets[keep_as] = att
        else:
            hub.update_record(actor, run_ref, {keep_as: att}, run_id=run.get("id"))
    hub.update_record(actor, ref, sets, run_id=run.get("id"), comment=comment, copied_from=tpl)
    gone, lost = (len(held.addresses), len(held.links)) if held else (0, 0)
    return {**out, "addresses_removed": gone, "links_removed": lost,
            "summary": "Wrote the words into the document." + used
                       + (f" {gone} address(es) that had not been opened were taken out." if gone else "")
                       + (f" {lost} link(s) to a document that had not been shown were left as words." if lost else "")}
