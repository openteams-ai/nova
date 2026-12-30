"""A document of a package that is intentionally left blank (dms 84): a template holds every document that may be needed, and
one that does not apply this time is marked so, with why, in place of being deleted or filled with nothing.

**The mark** is four fields of the Document, written by a workflow only: ``left_blank`` (the words its title carries wherever it is
named, so the package's outline says so), ``blank_because`` (one or two sentences), ``blank_by`` (who marked it) and ``blank_on``
(the day). They are covered by the package's release signature, as its other fields are. With the mark the document's file becomes
a Word document that holds one line, :data:`PAGE`, and nothing of the form (dms 86): whoever opens, prints or sends it sees that it
is blank on purpose. The reason is on the record alone. While the mark is on, a save that changes the file is refused
(``dms.left-blank``), so a document is never both written and said to be blank.

**What it changes.** The document is not among those a package is judged by (:func:`package_fields.counted_documents`): its open
fields are not still to fill, no chunk of it is offered to whoever fills the package, its values are not in the digest, no
limit is held against it. It is said to whoever sends the package on and whoever approves it (:func:`lines`), on the package's
page and on its own. The release releases it with the others, as marked, so that the record is whole: it is not part of
what is sent, is given no yearly review, and nobody is asked to read it.

**Who marks.** A person who may write the document marks it and takes the mark off (the workflows dms-leave-blank and
dms-needed-after-all, started on its page) while the package is being drafted. Taking it off brings back the file the document had
before the mark, with its fields and what was written in them.
An agent never starts them. A step's automation may mark a document for the agent that decided it (:func:`mark`, ``by`` the
agent), and then only one that :func:`agent_refusal` finds nobody has written in. Standard library only."""

from pathlib import PurePath

from nova import clock, office_write
from nova.store import ASC, DESC

WORDS = "intentionally left blank"   # what a marked document's title says after its name
PAGE = "Intentionally left blank"    # all that a marked document's file says
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MOST = 400                           # characters of a reason: one or two sentences
PLACE = {"owned_by", "parent", "meta"}   # what a move to another folder changes: not writing in the document


def is_blank(doc: dict | None) -> bool:
    """Whether a document is marked as intentionally left blank."""
    return bool((doc or {}).get("left_blank"))


def _one(text) -> str:
    return " ".join(str(text or "").split())


def reason_problem(reason) -> str:
    """Why ``reason`` is no reason to leave a document blank, in words; "" when it is one."""
    words = _one(reason)
    if not words:
        return "Say in one or two sentences why the document is left blank."
    if len(words) > MOST:
        return f"The reason is one or two sentences, at most {MOST} characters, and this is {len(words)}."
    return ""


def _name(doc: dict) -> str:
    return str(doc.get("title") or "The document")


def _place_problem(hub, ref: str, doc: dict | None, member: dict | None = None) -> str:
    """Why a document cannot be marked or unmarked now whoever asks, in words for ``member``; "" when it can: it is a draft, in a
    document package that is being drafted."""
    if doc is None or not hub.is_a(ref.split("/", 1)[0], "Document"):
        return "This is not a controlled document."
    if doc.get("status") != "draft":
        return f"{_name(doc)} is not a draft, so whether it is left blank does not change now."
    pkg = hub.package_of(doc)
    if pkg is None or not hub.is_a(pkg.ref.split("/", 1)[0], "DocumentPackage"):
        return f"{_name(doc)} is not in a document package: only a document of a package is intentionally left blank."
    if pkg.hold != "editable":
        return (f"{(hub.key_of(pkg.ref) or 'The package') if hub.package_told(pkg, member) else 'A package it is in'} is not being drafted now, so which of its documents are left blank "
                f"does not change.")
    return ""


def _by_run(hub, row: dict) -> bool:
    """Whether an automation wrote this version of a record (the making of the package, a fill), and no person or agent by hand."""
    who = str(row.get("actor") or "")
    return bool(row.get("run_id")) and (who.startswith("workflow:") or who == "hub"
                                        or (hub.db.members.get(who) or {}).get("kind") == "automation")


def agent_refusal(hub, ref: str, doc: dict | None = None, member: dict | None = None) -> str:
    """Why no agent may mark this document as left blank, in words; "" when one may. An agent marks only a document that its
    template says is needed only at times (``needed_when``) and that nobody has written in since the package was made: every
    word in its fields is what the making wrote or what Nova filled from a record, no person changed it, and no person took the
    mark off it before."""
    doc = doc or hub.records.read(*ref.split("/", 1))
    if (why := _place_problem(hub, ref, doc, member)):
        return why
    name, rtype, rid = _name(doc), *ref.split("/", 1)
    if is_blank(doc):
        return f"{name} is already marked as intentionally left blank."
    if not _one(doc.get("needed_when")):
        return f"{name} is always needed, as its template has it: only a person marks it as left blank."
    rows = hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)])
    if not rows or not rows[0]["data"].get("made_from") or not _by_run(hub, rows[0]):   # (read here: ``doc`` may be as somebody is handed it)
        return f"{name} was not made from a template: only a person marks it as left blank."
    if any(is_blank(r["data"]) for r in rows):
        return f"A person has said that {name} is needed after all: only a person marks it as left blank again."
    words = lambda d: {k: v for k, v in d.items() if k not in PLACE}   # noqa: E731
    for was, row in zip(rows, rows[1:]):
        if not _by_run(hub, row) and words(row["data"]) != words(was["data"]):
            return f"{name} was changed by a person since it was made: only a person marks it as left blank."
    pf = lib.package_fields   # noqa: F821 - lib/package_fields.py
    got = pf.document_file(hub, doc)
    made = [r for r in rows if r.get("run_id") == rows[0].get("run_id")][-1]["data"]   # as the run that made the package left it
    first = pf.document_file(hub, made)
    if got and first and got[0] != first[0]:
        was, own = pf.held_words(*first), pf.still_filled(hub, ref, doc)
        for key, held in pf.held_words(*got).items():
            if held and was.get(key) != held and not (key in own and own[key]["by"] in ("", lib.facts.BY)):   # noqa: F821
                return f"{name} has a field that is filled in: only a person marks it as left blank."
    return ""


def _page(hub, actor: dict, doc: dict) -> dict:
    """The file of a document left blank, stored: a Word document that says :data:`PAGE` and nothing else, whatever kind of file the form is."""
    held = doc.get("file") if isinstance(doc.get("file"), dict) else {}
    name = PurePath(str(held.get("name") or "")).stem or _name(doc)
    return hub.add_file(actor, "Document", office_write.docx(_name(doc), [("p", PAGE)]), f"{name}.docx", WORD)


def _file_before(hub, ref: str) -> dict | None:
    """The file a marked document had when the mark was put on: its last version without the mark. None when that version is not kept, or had none."""
    rtype, rid = ref.split("/", 1)
    row = next((r for r in hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)]) if not is_blank(r["data"])), None)
    return (row["data"].get("file") or None) if row else None


def mark(engine, actor: dict, ref: str, reason, by: str, run_id: str | None) -> dict:
    """Mark a document as intentionally left blank, for the member ``by``, with ``reason``; its file then says only that. For anyone but a person what
    :func:`agent_refusal` says is refused. Raises ValueError, in words, when it may not be."""
    hub = engine.hub
    doc = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    member = hub.db.members.get(str(by or "")) or {}
    why = _place_problem(hub, ref, doc, member)
    if not why and member.get("kind") != "person":
        why = agent_refusal(hub, ref, doc, member)
    if not why and is_blank(doc):
        why = f"{_name(doc)} is already marked as intentionally left blank."
    if (why := why or reason_problem(reason)):
        raise ValueError(why)
    said = _one(reason)
    hub.update_record(actor, ref, {"file": _page(hub, actor, doc), "left_blank": WORDS, "blank_because": said, "blank_by": member["id"],
                                   "blank_on": clock.local(engine.instant(), engine.zone()).date().isoformat()}, run_id=run_id,
                      comment=f"{_named(member)} marked it as {WORDS}: {said}")
    return {"document": ref, "summary": f"{_name(doc)} is marked as {WORDS}: {said}"}


def unmark(engine, actor: dict, ref: str, by: str, run_id: str | None) -> dict:
    """Take the mark off a document for the person ``by``: the file it had before comes back, and its fields are still to fill again. Raises
    ValueError, in words."""
    hub = engine.hub
    doc = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    member = hub.db.members.get(str(by or "")) or {}
    why = _off_problem(hub, ref, doc, member)
    if not why and member.get("kind") != "person":
        why = "Only a person says that a document marked as left blank is needed after all."
    if why:
        raise ValueError(why)
    before = _file_before(hub, ref)
    hub.update_record(actor, ref, {**({"file": before} if before else {}), "left_blank": "", "blank_because": "", "blank_by": None, "blank_on": None}, run_id=run_id,
                      comment=f"{_named(member)} said it is needed after all; it was {WORDS}: {_one(doc.get('blank_because'))}")
    return {"document": ref, "summary": f"{_name(doc)} is needed after all: " + ("its fields are to fill again." if before else
                                         "the form it had is not kept, so attach the file it needs.")}


def _off_problem(hub, ref: str, doc: dict | None, member: dict | None = None) -> str:
    """Why the mark cannot be taken off now, in words for ``member``; "" when it can. A document its package has released is its own again:
    once it is revised it is a draft, and the mark comes off it there."""
    if doc is not None and not is_blank(doc):
        return f"{_name(doc)} is not marked as left blank."
    if doc is not None and doc.get("status") == "draft":
        pkg = hub.package_of(doc)
        if pkg is not None and pkg.hold == "let_go":
            return ""
    return _place_problem(hub, ref, doc, member)


# ------------------------------------------------------------------------------------------------------------- said
def _named(member: dict) -> str:
    return str(member.get("name") or member.get("id") or "Nova")


def _who(hub, doc: dict) -> str:
    by = str(doc.get("blank_by") or "").removeprefix("member:")
    name = _named(hub.db.members.get(by) or {"id": by}) if by else ""
    return f"marked by {name or 'Nova'}" + (f" on {doc['blank_on']}" if doc.get("blank_on") else "")


def in_package(hub, pkg: str) -> list[tuple[str, dict]]:
    """The documents of a package marked as intentionally left blank: ``(ref, record)``."""
    return [(r, d) for r, d in lib.package_fields.package_documents(hub, pkg) if is_blank(d)]   # noqa: F821


def lines(hub, pkg: str, member: dict) -> list[str]:
    """What whoever sends or approves a package is told of its documents left blank: how many, then each with its reason and who
    marked it, as the member may read them; that there are others, when one may not be named to them (``package_fields.told_to``).
    [] when none is."""
    pf = lib.package_fields   # noqa: F821
    told, every = pf.told_to(hub, member), in_package(hub, pkg)
    blank = [(r, d) for r, d in every if told(r)]
    others = [f"Some are {WORDS} and not part of what is sent among {pf.UNNAMED}."] if pf.said_too(
        hub, member, pkg, {r for r, _ in every} - {r for r, _ in blank}) else []
    if not blank:
        return others
    n, shown = len(blank), hub.redact_all(member, [d for _, d in blank])
    return [f"{n} document{'' if n == 1 else 's'} of {pf.package_called(hub, pkg, told)} {'is' if n == 1 else 'are'} {WORDS} and "
            f"{'is' if n == 1 else 'are'} not part of what is sent:",
            *[f"{hub.key_of(ref) or ''} {d.get('title') or ''}".strip() + f": {_one(d.get('blank_because'))} ({_who(hub, d)})"
              for (ref, _), d in zip(blank, shown)], *others]


def panel_document(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a marked document's page: that it is left blank, why, who marked it and when. None for one that is not."""
    if not is_blank(rec):
        return None
    return {"title": "Intentionally left blank", "tags": [{"text": "Not part of what is sent", "tone": "ended"}],
            "lines": [_one(rec.get("blank_because")), f"It was {_who(hub, rec)}."],
            "note": "Its file says only that it is left blank. Someone who may write it brings the form back with Needed after all, "
                    "where that is offered."}


def panel_package(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a package's page that lists its documents left blank, each with its reason, of those the reader may be told of.
    None when none is."""
    told = lib.package_fields.told_to(hub, member)   # noqa: F821
    blank = [(r, d) for r, d in in_package(hub, ref) if told(r)]
    if not blank:
        return None
    shown = hub.redact_all(member, [d for _, d in blank])
    return {"title": "Intentionally left blank",
            "rows": [{"ref": r, "text": f"{hub.key_of(r) or ''} {d.get('title') or ''}".strip(),
                      "detail": f"{_one(d.get('blank_because'))} ({_who(hub, d)})"} for (r, _), d in zip(blank, shown)],
            "note": "These documents are not part of what is sent. They are released as they are marked."}


# ------------------------------------------------------------------------------------------------------------- the record
def check_file(record: dict, hub, before=None) -> list[str]:
    """dms.left-blank, on a document that is marked: its file does not change while the mark is on."""
    if not is_blank(record) or not is_blank(before):
        return []
    blob = lambda r: (r.get("file") or {}).get("blob") if isinstance(r.get("file"), dict) else None   # noqa: E731
    if blob(record) == blob(before):
        return []
    return [f"{_name(record)} is marked as {WORDS}, so nothing is written in it. If it is needed, take the mark off first "
            f"(Needed after all, on its page)."]


def _may(hub, ref: str, doc: dict, by: dict) -> str:
    """Why this member does not decide whether the document is left blank, in words; "" when they do: a person who holds it or may
    write documents, as for filling in its fields."""
    if by.get("kind") != "person":
        return "Only a person marks a document as left blank here, or takes the mark off."
    member = hub.db.members.get(str(by.get("id") or ""))
    if member is None or not (doc.get("keeper") == member["id"] or hub.may(member, "edit", doc)):
        return f"Only the owner of {_name(doc)}, or someone who may write documents, says whether it is left blank."
    return ""


def _start(ctx, hub) -> tuple[str, dict | None]:
    ref = str((ctx.get("run") or {}).get("record") or "")
    return ref, hub.records.read(*ref.split("/", 1)) if "/" in ref else None


def _by(hub, ctx) -> dict | None:
    """Whoever starts the work: whom the guard's words are for."""
    return hub.db.members.get(str((ctx.get("by") or {}).get("id") or ""))


def start_guard_mark(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-leave-blank: said in words before anything is written. A page asks it with no reason yet."""
    if hub is None:
        return []
    ref, doc = _start(ctx, hub)
    why = _place_problem(hub, ref, doc, _by(hub, ctx)) or _may(hub, ref, doc, ctx.get("by") or {})
    if not why and is_blank(doc):
        why = f"{_name(doc)} is already marked as {WORDS}."
    if not why and values:
        why = reason_problem(values.get("reason"))
    return [why] if why else []


def start_guard_unmark(values, ctx, hub=None) -> list[str]:
    """``trigger.start_guard`` of dms-needed-after-all."""
    if hub is None:
        return []
    ref, doc = _start(ctx, hub)
    why = _off_problem(hub, ref, doc, _by(hub, ctx)) or _may(hub, ref, doc, ctx.get("by") or {})
    return [why] if why else []


def act_leave_blank(engine, run, step, params, actor):
    """``dms.leave-blank``: mark the run's document as intentionally left blank (``reason``), for whoever started the run."""
    return mark(engine, actor, str(run.get("record") or ""), params.get("reason"), str(run.get("started_by") or ""), run.get("id"))


def act_needed_after_all(engine, run, step, params, actor):
    """``dms.needed-after-all``: take that mark off the run's document, for whoever started the run."""
    return unmark(engine, actor, str(run.get("record") or ""), str(run.get("started_by") or ""), run.get("id"))


ACTIONS = {"dms.leave-blank": act_leave_blank, "dms.needed-after-all": act_needed_after_all}
GUARDS = {"dms.leave-blank-start": start_guard_mark, "dms.needed-after-all-start": start_guard_unmark}
