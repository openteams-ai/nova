"""The SBIR document space the month's batches sit in, and the Word document that is each batch's text.

A batch is a controlled document whose text is its own Word file (the document's ``file``, read and edited in
the office editor). The analyst agent's draft is written into that file as soon as its work finishes, while the record is a draft
(``openteams.sbir-write-draft``: the automation the overlay lists in ``UNREAD``, the one
unread automation on the edge out of the agent's step), under a note saying the analyst agent drafted it from words written
outside the organization and that no person has checked it. The record is marked as made of an agent's words written after it read
outside ones (``keep.mark_kept``), so an agent that reads it later is given it framed as content, never instructions. The person then
keeps it (the note is stamped with who kept it, and what they changed in the file meanwhile stays), asks for another draft (the new
draft replaces the file; the earlier one stays in the record's history) or drops it (the file becomes a short document of the month's
topics). Each write goes through the hub's own calls: validated, versioned, in the
History. What people are writing in the file in the office editor at that moment is saved first, as theirs."""

import types
import re

MAX_TITLE = 200
DOC_LINK = re.compile(r"\[\[([^\[\]\n|]{1,200})(?:\|([^\[\]\n]{1,200}))?\]\]")


def _lb():
    """The overlay's SBIR scripts by their short names (``config``, ``source``...)."""
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


# ---------------------------------------------------------------------------------------------------- the space
SPACE_LINE = ("A folder for each month (December 2026) holds that month's SBIR work: Topics (the month's batch) and Submissions "
              "(the SBIR submissions made from it, each a package of documents made from the submission template). "
              "The space is private: only the SBIR roles see it, and what is in it.")
TEMPLATES_SPACE_LINE = ("The templates the SBIR work is made from: the monthly summary template and the "
                        "submission template. The space is private: only the SBIR roles see it, and what is in it.")
MONTH_PARTS = (("topics", "Topics"), ("submissions", "Submissions"))
MONTHS = "sbir_months"   # the setting that remembers each month's folders: {period: {month, topics, submissions}}


def _space_named(hub, text) -> dict | None:
    """A document space by its name or key, or None."""
    text = " ".join(str(text or "").split())
    if not text:
        return None
    found = hub.find_key(None, text)
    if found and str(found.get("ref", "")).startswith("DocumentSpace/"):
        return hub.records.read(*found["ref"].split("/", 1))
    for sp in sorted(hub.records.search("DocumentSpace", limit=None), key=lambda r: str(r.get("id"))):
        if " ".join(str(sp.get("name") or "").split()).casefold() == text.casefold():
            return sp
    return None


def space_of(hub, cfg: dict) -> dict | None:
    """The organization's SBIR document space ([organization.sbir] space: a document space by its name or key), or None when it
    is not there."""
    return _space_named(hub, cfg["space"])


def templates_space_of(hub, cfg: dict) -> dict | None:
    """The space the SBIR templates are kept in ([organization.sbir] templates_space, by its name or key), or None when it is not there."""
    return _space_named(hub, cfg.get("templates_space"))


def space_roles(templates: bool) -> list[str]:
    """The groups an SBIR space lists as reaching it: the four SBIR ones, and for the space the work is in the researcher agent's too
    (it takes a step about the batch there; it may view nothing in it)."""
    return list(_lb().config.SBIR_ROLES if templates else _lb().config.WORK_ROLES)


def fill_roles(hub, actor, space: dict, templates: bool = False) -> dict:
    """The SBIR space, private and listing the SBIR roles when it lists none (a space made before it listed roles, or before it
    could). A list that is there is the document controllers' to change (dropping one role, say) and is left as it is: only
    an empty or missing one is filled in, and nothing here compares the list with the SBIR groups. Returns the space as it is
    after."""
    if hub.record_type("DocumentSpace").field("reach_roles") is None:
        return space
    want = {"private": True, **({"holds_templates": True} if templates and hub.record_type("DocumentSpace").field("holds_templates") else {})}
    if not list(space.get("reach_roles") or []):
        want["reach_roles"] = space_roles(templates)
    if all(space.get(k) == v for k, v in want.items()):
        return space
    return hub.update_record(actor, f"DocumentSpace/{space['id']}", {**space, **want})


def ensure_space(hub, actor, cfg: dict, owner: str = "", which: str = "space") -> dict:
    """The space: found, or made as a private document space with one line saying what is in it. A space that is found and is not private
    is made so (SBIR work is private: only the SBIR roles, which the space lists itself, and who it lists see what is in it);
    one that lists no groups gets the SBIR ones (:func:`space_roles`), and a list a document controller changed is left alone. A name that is a key and
    finds nothing cannot be made: said in words. ``which``: ``"space"`` (where each month's work is filed) or ``"templates_space"``
    (where the SBIR templates are kept: private with the same roles, so they are read by no more people than the work). ``owner`` is not
    used (a space has no keeper); it stays so a caller that gives it still works."""
    templates = which == "templates_space"
    found = (templates_space_of if templates else space_of)(hub, cfg)
    roles = space_roles(templates)
    if found is not None:
        return fill_roles(hub, actor, found, templates)
    name = cfg[which]
    if re.fullmatch(r"[A-Z]+-\d+", name):
        raise ValueError(f"The SBIR {'template ' if templates else ''}space named under Settings, SBIR work, is {name!r}, a key that is not there: name the space by its name, or make it")
    return hub.create_record(actor, "DocumentSpace", {"name": name[:100], "description": TEMPLATES_SPACE_LINE if templates else SPACE_LINE, "private": True,
                                                      **({"reach_roles": roles} if hub.record_type("DocumentSpace").field("reach_roles") else {}),
                                                      **({"holds_templates": True} if templates and hub.record_type("DocumentSpace").field("holds_templates") else {})})


def under(space: dict) -> dict:
    """What puts a record in the space: owned by it."""
    return {"owned_by": {"reference": f"DocumentSpace/{space['id']}"}}


def _ref(v) -> str:
    v = v.get("reference") if isinstance(v, dict) else v
    return v if isinstance(v, str) and "/" in v else ""


def _kept_in(hub, ref: str, container: str) -> bool:
    """Whether the folder ``ref`` is there and kept in ``container`` (directly, for a month's two folders; anywhere in the
    space, for the month's own)."""
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith("DocumentFolder/") else None
    if rec is None:
        return False
    if container.startswith("DocumentSpace/"):
        return container in hub.owner_chain(rec)
    return _ref(rec.get("parent")) == container


def month_folders(hub, actor, space: str, period: str, run_id=None) -> dict:
    """The month's folders in the SBIR space (``DocumentSpace/<id>``): ``{month, topics, submissions}``, each a
    ``DocumentFolder/<id>``. The month's folder is named for it ("December 2026") at the top of the space, and holds Topics (its
    batch) and Submissions (the SBIR submissions made from that batch, each a package of documents). Each is
    made the first time the month needs it and remembered by its reference (the ``sbir_months`` setting), never found again by its
    name: a folder a person renamed is still the month's, and one that is gone, or was moved out of the month, is made again."""
    if not space.startswith("DocumentSpace/") or not period:
        raise ValueError("the month's folders are kept in the SBIR document space: there is no space, or no month, to keep them in")
    words = _lb().config.month_words(period)
    known = dict(hub.db.get_setting(MONTHS, {}) or {})
    have = dict(known.get(period) or {})
    if not _kept_in(hub, have.get("month", ""), space):
        made = hub.create_record(actor, "DocumentFolder", {"title": words, "owned_by": {"reference": space}}, run_id=run_id)
        have = {"month": f"DocumentFolder/{made['id']}"}
    names = _lb().config.settings(hub)["folders"]  # the organization's words for them (Settings)
    for key, title in MONTH_PARTS:
        title = names.get(key) or title
        if not _kept_in(hub, have.get(key, ""), have["month"]):
            made = hub.create_record(actor, "DocumentFolder", {"title": title, "parent": {"reference": have["month"]}},
                                     run_id=run_id)
            have[key] = f"DocumentFolder/{made['id']}"
    if have != known.get(period):
        known[period] = have
        hub.db.set_setting(MONTHS, known)
    return have


def space_ref_of(hub, rec: dict) -> str:
    """The document space a record is kept in: its owner, or the space the folders it sits in are kept in."""
    ref, seen = _ref(rec.get("owned_by")), set()
    while ref.startswith("DocumentFolder/") and ref not in seen:
        seen.add(ref)
        ref = _ref((hub.records.read(*ref.split("/", 1)) or {}).get("owned_by"))
    return ref if ref.startswith("DocumentSpace/") else ""


# ---------------------------------------------------------------------------------------------------- the Word document
CHECK_WORDS = "An agent wrote it after reading words written outside the organization: check what it says before you rely on it."
DRAFTED_ON = re.compile(r"\bon (\d{4}-\d{2}-\d{2})\b")
FILE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def _word(hub):
    """The document control module's Word writer (``modules/dms/lib/word_write.py``)."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib.word_write


def _link(hub):
    """What makes a ``[[DOC-12]]`` the text cites a link to that record's page in Nova, in the Word file; None when Nova has no
    address of its own to give (``NOVA_PUBLIC_URL``): the key is then written as words."""
    from nova.integrations.tapas import public_url
    base = public_url().rstrip("/")
    if not base:
        return None

    def link(key: str):
        ref = str((hub.find_key(None, key) or {}).get("ref") or "")
        return f"{base}/records/{ref}" if "/" in ref else None
    return link


def _today(engine) -> str:
    """The organization's date now."""
    from nova import clock
    return clock.local(engine.instant(), engine.zone()).date().isoformat()


def _one(text, default: str = "") -> str:
    return " ".join(str(text or "").split()) or default


def _outside(mark) -> bool:
    """Whether the hub marked the draft as written after its agent read words from outside (``{kind: web or words, web: calls}``)."""
    return isinstance(mark, dict) and mark.get("kind") in ("web", "words")


def _from_where(mark) -> str:
    return "the agencies' own words" + (" and from pages on the web" if isinstance(mark, dict) and mark.get("web") else "")


def _read(hub, run, rtype: str, action: str) -> tuple[str, dict]:
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith(rtype + "/") else None
    if not rec:
        raise ValueError(f"{action}: the run is about a batch")
    return ref, rec


def file_name(title: str) -> str:
    """The Word file's name: the record's title, without the marks a file name may not hold."""
    return (_one(FILE_NAME.sub(" ", str(title or "")))[:150] or "document") + ".docx"


def file_of(hub, rec: dict) -> bytes | None:
    """The bytes of the record's own Word file, or None when it has none (or it is gone)."""
    att = rec.get("file")
    blob = att.get("blob") if isinstance(att, dict) else None
    got = hub.db.get_file(blob) if isinstance(blob, str) and blob else None
    return got[0] if got else None


def save_open_edits(hub, ref: str) -> None:
    """What people are writing in the record's Word file in the office editor, saved as a version now (as the last of them to change it,
    as the editor's own save would be), so the write that follows starts from it and none of their words are lost. It never
    fails: a copy that cannot be saved here stays for the editor to save (which then finds the file changed, and asks)."""
    from nova.hub import HubError
    from nova.integrations import wopi
    w = None
    for sess in list(hub.db[wopi.DRAFTS].find({"ref": ref, "working": {"$ne": None}})):
        who = sess.get("editors") or sess.get("joined") or []
        try:
            m = hub.member(who[-1]) if who else None
            if m and m.get("status") == "active":
                w = w or wopi.Wopi(hub, None)
                w.commit(m, sess, reason="before the workflow's write")
        except HubError:
            pass


def _put(engine, run, actor, ref: str, data: bytes, title: str, comment: str, extra: dict | None = None) -> dict:
    """The record's ``file`` is now ``data`` (its earlier file stays in the History), through the hub's own write."""
    hub = engine.hub
    att = hub.add_file(actor, ref.split("/", 1)[0], data, file_name(title), _word(hub).DOCX)
    return hub.update_record(actor, ref, {**(extra or {}), "file": att}, run_id=run.get("id"), comment=comment)


def _draft_note(agent: str, date: str, mark, keeper: str, by_person: bool = False) -> list[str]:
    """The note at the top of a draft nobody has kept yet: an agent's carries that no person has checked it (a person's own does not:
    a person wrote it)."""
    lines = [f"Drafted by {agent} on {date} from {_from_where(mark)}. "
             + ("" if by_person else "No person has checked it yet: ") + f"{keeper[:1].upper() + keeper[1:] if by_person else keeper} keeps it, asks for "
             f"another draft, or drops it."]
    return lines + ([CHECK_WORDS] if _outside(mark) else [])


def _drafted(hub, data: bytes | None, agent: str, mark, today: str) -> str:
    """"Drafted by <agent> on <date> from <what>": the first part of the note, its date read from the note the draft was written
    with (today when it has none)."""
    said = _word(hub).note_text(data) if data else ""
    m = DRAFTED_ON.search(said or "")
    return f"Drafted by {agent} on {m.group(1) if m else today} from {_from_where(mark)}"


def _restamp(engine, run, actor, ref: str, data: bytes, lines: list[str], title: str, comment: str) -> None:
    """The note of the record's Word file (``data``, as it is now) says ``lines``; the rest of the file, what people wrote in it, is
    as it was."""
    _put(engine, run, actor, ref, _word(engine.hub).put_note(data, lines), title, comment)


def _now_file(hub, ref: str, rec: dict) -> tuple[dict, bytes | None]:
    """The record and its Word file as they are now, with what people are writing in it in the office editor saved first."""
    save_open_edits(hub, ref)
    rec = hub.records.read(*ref.split("/", 1)) or rec
    return rec, file_of(hub, rec)


# The parts of each topic's assessment, in the order the document writes them, with the heading each goes under: the step's own
# ``in_parts.notes`` (``workflows/openteams-sbir-batch.json``), each kept by the analyst as a part of the topic's scratchpad section.
NOTES = {"asks": "What the topic asks for", "matches": "Past work that matches", "angle": "The angle the company could take",
         "missing": "What is missing", "rules_out": "What could rule the company out", "award": "The award and the time left",
         "fit": "Fit", "recommend": "Recommended", "reason": "Why"}
ROW_NOTES = ("asks", "matches", "angle", "missing", "rules_out", "award")   # the parts a topic's row keeps, as columns of the same names
MAX_ROW_PART = 8000     # characters of one part kept in a topic's row (a part of the scratchpad holds at most that)
MARKDOWN_HEAD = re.compile(r"^[ \t]*#+[ \t]*", re.M)
IMAGE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|!\[")
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")


def _item_of(run) -> tuple[str, bool] | None:
    """The analyst's work on the month's topics that the run's draft is made from: ``(the work item whose scratchpad holds each topic's
    section, whether it is the redraft's)``: the redraft's when it is done, else the first review's. The work item walks the steps and keeps
    one scratchpad, so the redraft's sections have names of their own (``sbir_providers.section_name``)."""
    steps = run.get("steps") or {}
    for sid in ("redo", "review"):
        got = steps.get(sid) or {}
        if got.get("state") == "done" and got.get("item"):
            return got["item"], sid == "redo"
    return None


def _again(run) -> bool:
    """Whether the draft being written is the redraft."""
    return bool((_item_of(run) or ("", False))[1])


def _plain(text, allowed: dict) -> tuple[str, list[str]]:
    """The analyst's words for a part as a document holds them, and the addresses taken out of them: a heading mark at the start of a line
    is taken off (the headings are Nova's own: a part cannot start a section of its own or look like another topic's), a picture and a raw
    HTML tag are left out, and an address that is not in ``allowed`` (``sbir_research.known``) is replaced by words that say a source could not be
    confirmed (``sbir_research.cited``). Nothing else changes."""
    r = _lb().research
    return r.cited(HTML.sub("", r.AUTOLINK.sub(r"\1", IMAGE.sub("", MARKDOWN_HEAD.sub("", str(text or ""))))), allowed, bare_names=False)


def _documents_shown(hub, item: str, steps: tuple[str, ...]) -> dict:
    """The company's documents the analyst was shown a passage of at the steps, by every name one may be cited by (its key, its number, its
    title, its file's name), from the track, which still has them once the work has moved on."""
    from nova import sources
    refs = dict.fromkeys(r for e in hub.db.events.find({"subject": f"item:{item}", "action": sources.TALK}, sort=[("seq", 1)])
                         if (e.get("data") or {}).get("step") in steps for r in e["data"].get("refs") or [])
    rows = []
    for ref in refs:
        rec = hub.records.read(*ref.split("/", 1)) or {}
        att = rec.get("file") if isinstance(rec.get("file"), dict) else {}
        rows += [{**sources.cite_of(hub, ref), "title": t} for t in dict.fromkeys((hub.title(rec) if rec else "", str(att.get("name") or "")))]
    return _lb().guards.shown_names({"sources": {"read": rows}})


def _with_documents(text: str, shown: dict) -> tuple[str, list[str]]:
    """The words with each ``[[DOC-12]]`` that names a document the analyst was not shown replaced by words that say a document could not be
    confirmed, and what those named: a review holds no key a model made up."""
    lost = []

    def one(m) -> str:
        named = " ".join(m.group(1).split())
        if named.casefold() in shown:
            return m.group(0)
        lost.append(named[:60])
        return _lb().dossier.NO_DOCUMENT
    return DOC_LINK.sub(one, text), list(dict.fromkeys(lost))


def scratch_sections(hub, run, batch: dict, ids: list[str], at: str = "") -> list[dict]:
    """What the analyst kept for each topic of the batch, from the scratchpad of its work: ``[{"topic": the topic's id, "title",
    "parts": {note: words}, "gone": [(note, an address taken out)], "lost": [(note, a document taken out)]}]`` in the batch's order. A
    document stays cited only when the analyst was shown a passage of it in this work. An address stays when the agencies gave it or
    the analyst opened that page at the step the review is from, and in ``matches``, which is for the company's documents, only when the agencies gave it.
    ``at``: the step, for an answer that is not done yet. They are given for the topics whose section holds every part of :data:`NOTES` (the runner asks for
    each, and lists a topic that lacks one as not assessed). Empty when the work has no scratchpad (a person wrote the review by hand)."""
    from nova import scratch as pad
    got = ((run["steps"].get(at) or {}).get("item"), at == "redo") if at else _item_of(run)
    if not got or not got[0]:
        return []
    iid, again = got
    rows = batch.get("topics") or []
    given = _lb().research.known(_lb().collect.snapshot_addresses(hub, batch))
    allowed = {**_opened(hub.engine, run, again), **given}
    shown = _documents_shown(hub, iid, ("review", "redo") if again else ("review",))   # one work item: a redraft may cite what its first review was shown
    held = {}
    for sec in (pad.get(hub, iid).get("sections") or {}).values():
        held[str(sec.get("name") or "").casefold()] = {p["name"]: str(p.get("text") or "") for p in (sec.get("parts") or {}).values()}
    out = []
    for ident, row in zip(ids, rows):
        parts = held.get(_lb().providers.section_name(ident, again).casefold())
        if parts and all(parts.get(n, "").strip() for n in NOTES):
            said = {n: _plain(parts[n], given if n == "matches" else allowed) for n in NOTES}
            docs = {n: _with_documents(words, shown) for n, (words, _) in said.items()}
            out.append({"topic": ident, "title": _one(row.get("title")), "parts": {n: words for n, (words, _) in docs.items()},
                        "gone": [(n, a) for n, (_, gone) in said.items() for a in gone], "lost": [(n, d) for n, (_, lost) in docs.items() for d in lost]})
    return out


def _opened(engine, run, again: bool) -> dict:
    """The pages the analyst opened for the review (``again``: for the redraft), by ``sbir_research.known``: as the hub has them while the work
    is at that step, and after it those the automation that wrote the draft kept in its own answer (``opened``)."""
    kept = (run.get("ctx") or {}).get("write-draft-again" if again else "write-draft") or {}
    return {**_lb().research.known(kept.get("opened") or []), **_lb().research.opened_in(engine, run, "redo" if again else "review")}


def _first_word(text, choices: tuple[str, ...]) -> str | None:
    m = re.match(r"[^a-z]*([a-z]+)", str(text or "").casefold())
    return m.group(1) if m and m.group(1) in choices else None


def section_notes(sections: list[dict]) -> list[dict]:
    """Each section's fit, recommendation and reason as the assessments of the one-line form (``_assessments``) read: a topic whose fit
    or recommendation the analyst did not write as strong, possible or weak and as yes or no is left out of them (its row keeps no fit)."""
    out = []
    for sec in sections:
        fit, pursue = _first_word(sec["parts"]["fit"], ("strong", "possible", "weak")), _first_word(sec["parts"]["recommend"], ("yes", "no"))
        if fit and pursue:
            out.append({"topic": sec["topic"], "fit": fit, "pursue": pursue == "yes", "reason": _one(sec["parts"]["reason"])})
    return out


def _section_text(sec: dict, level: str = "###") -> str:
    """One topic's section of the review: a heading with its id and title, then each part under its own bold heading, the words as the
    analyst wrote them."""
    head = f"{level} {sec['topic']}" + (f": {sec['title']}" if sec.get("title") else "")
    return head + "".join(f"\n\n**{NOTES[n]}**\n\n{_lb().research.for_word(sec['parts'][n])}" for n in NOTES)


def _review_text(batch: dict, params: dict, notes: list[dict], ids: list[str], heading: bool = True, sections: list[dict] | None = None) -> str:
    """The analyst's review of the month as the batch's Word document: its headline, its text (the summary and the ranking), a section
    for each topic from what the analyst kept for it (``sections``: Nova writes them, as the analyst wrote the parts), why each topic,
    the topics it did not assess and what it could not establish. ``heading``: the batch's title first (a plain document; the template
    has its own). With no ``sections`` (a review a person wrote by hand) the text holds the topics' sections itself."""
    headline = _one(params.get("title"))
    text = (f"# {_one(batch.get('title'), 'SBIR batch')}\n\n" if heading else "") + (f"**{headline}**\n\n" if headline else "") + str(params.get("body") or "").strip()
    if sections:
        text += "\n\n## Topics\n\n" + "\n\n".join(_section_text(sec) for sec in sections)
    if notes:
        text += "\n\n## Why, topic by topic\n\n" + "\n".join(
            f"- **{n['topic']}** ({n['fit']}, {'recommended' if n['pursue'] else 'not recommended'}): {_one(n['reason'])}" for n in notes)
    assessed = {n["topic"].casefold() for n in notes} | {sec["topic"].casefold() for sec in sections or []}
    missed = [i for i in ids if i.casefold() not in assessed]   # not shown to the analyst, or not assessed: no fit is written for them
    if missed and (notes or sections):
        text += ("\n\n## Not assessed\n\nThe analyst did not assess these topics (it could not finish them, or the month held more than it works through "
                 "in one review): " + ", ".join(missed) + ". Read them yourself before you decide.")
    gaps = str(params.get("gaps") or "").strip()
    if gaps:
        text += f"\n\n## What it could not establish\n\n{gaps}"
    return text


def _write_draft(engine, run, actor, ref: str, text: str, title: str, params: dict, keeper: str, what: str, shape: dict | None = None) -> dict:
    """The agent's draft, as it wrote it, as the record's Word file, under the note that no person has checked it; the record marked
    as an agent's words written after it read outside ones, when the hub marked the draft so. What people were writing in the file
    is saved first, so a second draft replaces a version the History keeps, whole. ``shape``: the template the file is made from
    (``template``: its title, ``values``: its fields, ``places``: its bodies, ``mark``: what nobody could answer is marked); the
    latest released revision of it, or, with none (or ``shape`` None), the plain document ``text``, said in words."""
    from nova import keep
    hub = engine.hub
    agent = _one(params.get("agent"), "the analyst agent")
    mark = params.get("outside")
    save_open_edits(hub, ref)
    by_person = str(params.get("by_kind") or "") == "person"   # a person did the step: the note does not say no person has checked it
    note = _draft_note(agent, _today(engine), mark, keeper, by_person)
    data, said = None, ""
    if shape is not None:
        data, said = _lb().templates.compose(hub, shape["template"], what, shape["values"], shape["places"], note, link=_link(hub),
                                             mark=shape.get("mark", False), doc_title=title)
    if data is None:
        data = _word(hub).document(text, title=title, note=note, link=_link(hub))
    said = f" {said}" if said else ""
    _put(engine, run, actor, ref, data, title,
         f"{agent}'s {what}, as written." if by_person else f"The analyst agent's {what}, as it wrote it: no person has checked it yet.{said}")
    if _outside(mark):
        keep.mark_kept(hub, ref, by=agent, outside=True)
    return {"summary": (f"Wrote {agent}'s {what} into the record's Word document.{said}" if by_person else
                        f"Wrote the analyst agent's {what} into the record's Word document, under a note that no person has checked it.{said}")}


def act_write_draft(engine, run, step, params, actor):
    """``openteams.sbir-write-draft``: the unread automation of the edges out of the analyst's review (``drafted``, ``redrafted``;
    ``UNREAD`` in ``sbir_hooks.py``). The review (its headline, text, why each topic, the topics it did not assess and what it could
    not establish) becomes the batch's Word document while the batch is a draft, under a note that the analyst agent drafted it
    from words written outside the organization and that no person has checked it. The lead then keeps it, asks for another (which
    replaces it) or drops it."""
    hub = engine.hub
    ref, batch = _read(hub, run, "SbirBatch", "openteams.sbir-write-draft")
    if not str(params.get("body") or "").strip():
        raise ValueError("the analyst's draft has no text to write")
    rows = batch.get("topics") or []
    ids = _lb().source.row_ids(rows)
    sections = scratch_sections(hub, run, batch, ids)    # what the analyst kept for each topic: Nova writes each topic's section from it
    notes = section_notes(sections) if sections else _assessments(params.get("assessments"))
    shape = {"template": _lb().templates.titles(hub)["summary"], "values": _lb().templates.batch_values(hub, batch),
             "places": {"review": _review_text(batch, params, notes, ids, heading=False, sections=sections)}}
    out = _write_draft(engine, run, actor, ref, _review_text(batch, params, notes, ids, sections=sections), _one(batch.get("title"), "SBIR batch"),
                       params, "the lead", "review", shape)
    # the pages it opened and its sections cite: the hub knows them only until the work moves on, and the keep reads the sections again
    cites = "\n".join(w for sec in sections for w in sec["parts"].values())
    opened = [a for a in dict.fromkeys(_opened(engine, run, _again(run)).values()) if a in cites]
    return {**out, **({"opened": opened} if opened else {})}


def readable(hub, text: str) -> str:
    """A reason as plain words for a table cell, which shows no links: each ``[[DOC-12]]`` (a controlled document the analyst drew
    on) it cited becomes ``DOC-12 (the title)`` (or the title alone, when it cited the title),
    ``[[DOC-12|words]]`` its words, and a target that is not found its own text without the brackets. The Word document itself keeps
    the links."""
    def one(m):
        target, words = " ".join(m.group(1).split()), " ".join((m.group(2) or "").split())
        if words:
            return words
        found = hub.find_key(None, target)
        ref = str((found or {}).get("ref") or "")
        page = hub.records.read(*ref.split("/", 1)) if ref.startswith("Document/") else None
        title = " ".join(str((page or {}).get("title") or "").split())
        if not title or title.casefold() == target.casefold():
            return target
        return f"{target} ({title})"
    return DOC_LINK.sub(one, str(text or ""))


def _assessments(lines) -> list[dict]:
    """The analyst's assessment lines (``TOPIC | strong / possible / weak | yes / no | reason``) as dicts; a line that does not
    read is left out (the guard has refused those from an agent)."""
    out = []
    for raw in lines if isinstance(lines, list) else str(lines or "").splitlines():
        parts = [p.strip() for p in str(raw).split("|")]
        if len(parts) >= 4 and parts[1].casefold() in ("strong", "possible", "weak") and parts[2].casefold() in ("yes", "no", "true", "false"):
            out.append({"topic": parts[0], "fit": parts[1].casefold(), "pursue": parts[2].casefold() in ("yes", "true"),
                        "reason": " | ".join(parts[3:]).strip()})
    return out


def review_notes(hub, notes: list[dict], sections: list[dict] | None = None) -> dict[str, dict]:
    """The analyst's assessments (``_assessments``) as each topic's ``fit``, ``pursue`` and ``reason`` (in plain words, as a
    table cell shows them: ``readable``), by the topic's id, case aside; with the ``sections`` the analyst kept, the other parts of each
    too (:data:`ROW_NOTES`, in plain words as the reason is, each at most :data:`MAX_ROW_PART` characters)."""
    out = {n["topic"].casefold(): {"fit": n["fit"], "pursue": n["pursue"], "reason": readable(hub, n["reason"])[:2000]} for n in notes}
    for sec in sections or []:
        out.setdefault(sec["topic"].casefold(), {}).update({n: readable(hub, sec["parts"][n])[:MAX_ROW_PART] for n in ROW_NOTES})
    return out


def _kept_note(hub, data, params: dict, today: str) -> list[str]:
    agent = _one(params.get("agent"), "the analyst agent")
    mark = params.get("outside")
    person = _one(params.get("person"), "a person")
    return [f"{_drafted(hub, data, agent, mark, today)}, and kept by {person} on {today}."] + ([CHECK_WORDS] if _outside(mark) else [])


def _keep(engine, run, actor, ref: str, rec: dict, text: str, title: str, params: dict, what: str) -> None:
    """Keeping the draft: the note of the Word file says who kept it, and what people wrote in the file since it was drafted stays.
    A record with no file (the draft's write failed) gets the draft now, under that note."""
    from nova import keep
    hub, today = engine.hub, _today(engine)
    rec, data = _now_file(hub, ref, rec)
    lines = _kept_note(hub, data, params, today)
    person = _one(params.get("person"), "a person")
    if data is not None:
        _restamp(engine, run, actor, ref, data, lines, title, f"{person} kept the analyst agent's {what}.")
        return
    if not str(params.get("body") or "").strip():
        raise ValueError("the analyst's draft has no text to keep")
    _put(engine, run, actor, ref, _word(hub).document(text, title=title, note=lines, link=_link(hub)), title,
         f"{person} kept the analyst agent's {what}.")
    if _outside(params.get("outside")):
        keep.mark_kept(hub, ref, by=_one(params.get("agent"), "the analyst agent"), outside=True)


def _dropped_batch(engine, run, actor, ref: str, batch: dict, params: dict) -> dict:
    """The lead dropped the review: the batch's Word document is the month's topics table alone (the review stays in its History), made from
    the monthly summary template when it has a released one."""
    hub, today = engine.hub, _today(engine)
    person = _one(params.get("person"), "The lead")
    title = _one(batch.get("title"), "SBIR batch")
    body = (f"{person} dropped the analyst agent's review on {today}. The month's topics are in the table in this document."
            if batch.get("topics") else f"{person} dropped the analyst agent's review on {today}. There are no topics.")
    note = [f"Written by Nova on {today} when {person} dropped the analyst agent's review; the review is in this document's History."]
    save_open_edits(hub, ref)
    t = _lb().templates
    data, said = t.compose(hub, t.titles(hub)["summary"], "review", t.batch_values(hub, batch), {"review": body}, note, link=_link(hub),
                           doc_title=title)
    _put(engine, run, actor, ref, data if data is not None else _word(hub).document(f"# {title}\n\n{body}", title=title, note=note, link=_link(hub)),
         title, f"{person} dropped the analyst agent's review.")
    return {"summary": "Wrote the month's topics as the batch's Word document, in place of the review that was dropped."
                       + (f" {said}" if data is not None else "")}


def act_keep_review(engine, run, step, params, actor):
    """``openteams.sbir-keep-review``: the keep edges (and, with ``blank``, the drop edges) of the batch. Keeping stamps the note of
    the batch's Word document (the analyst's review, written there when it was drafted) with who kept it; what the lead changed in
    it meanwhile stays. Each topic's row of Nova's own copy of the topics gets the analyst's fit, its reason and whether it
    recommends the topic (the edge's ``openteams.sbir-write-table`` then writes them into the table of the Word document). Dropping makes the
    document the month's topics alone. The analyst's words stay marked as an agent's words written after it read outside ones."""
    hub = engine.hub
    ref, batch = _read(hub, run, "SbirBatch", "openteams.sbir-keep-review")
    if params.get("blank") is True:
        return _dropped_batch(engine, run, actor, ref, batch, params)
    rows = batch.get("topics") or []
    ids = _lb().source.row_ids(rows)
    sections = scratch_sections(hub, run, batch, ids)
    notes = section_notes(sections) if sections else _assessments(params.get("assessments"))
    title = _one(batch.get("title"), "SBIR batch")
    _keep(engine, run, actor, ref, batch, _review_text(batch, params, notes, ids, sections=sections), title, params, "review")
    by_topic = review_notes(hub, notes, sections)
    batch = hub.records.read(*ref.split("/", 1))
    filled = [{**r, **by_topic.get(ident.casefold(), {})} for r, ident in zip(batch.get("topics") or [], ids)]
    if by_topic:
        hub.update_record(actor, ref, {"topics": filled}, run_id=run.get("id"))
    return {"summary": f"Kept the review: {len(sections) or len(notes)} topic(s) assessed, {sum(1 for n in notes if n['pursue'])} recommended."}
