"""Document control: what a document says about itself in a list, the actions that keep its training records. Templates (a released Word file with fill-in fields, filled through Collabora into a new draft) are in lib/templates.py. The office
editor (Collabora: files opened, edited together and commented in the browser, an agent's edits among them) is in lib/editor.py.

Training (ISO 13485 6.2): a document says who must read it (``trainees``: roles, or people by member id). When a
revision comes into force, each active person it names, or who holds a role it names, and has not signed that
revision is asked to read it: one TrainingRecord per person per revision, walked by the dms-training workflow and
done by their own signature. Agents and services are never asked. A revision replaced, or a document superseded,
before someone read it withdraws their record; they are asked to read the new revision instead."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from nova import agent_writes, notices, schema
from nova import ids as newid
from nova.store import DESC, utcnow

READ = "I have read and understood this document"   # the document's signature, and the training record's move
DAYS = 30                                            # how long a person has to read a revision, unless it says


def summarize(rec: dict, is_a=None) -> str:
    """A document's name with its number: any kind of document (a kind of the Document type) shows its document number, and one marked
    as intentionally left blank says so wherever it is named."""
    kind = rec.get("resourceType") or ""
    if not (is_a(kind, "Document") if is_a else kind == "Document"):
        return ""
    num = f"{rec['number']} " if rec.get("number") else ""
    blank = f" ({rec['left_blank']})" if rec.get("left_blank") else ""
    return f"{num}{rec.get('title', '')}{blank}".strip()


def _ref(v) -> str:
    """A reference as stored ("Document/7", or ``{"reference": "Document/7"}``), as its text."""
    return schema.ref_text(v)


def _today(engine) -> date:
    """The organization's date now: the clock's own day while a tick runs (the morning that found it overdue)."""
    from nova import clock
    return clock.local(engine.instant(), engine.zone()).date()


def _revision(doc: dict) -> int:
    try:
        return int(doc.get("revision") or 0)
    except (TypeError, ValueError):
        return 0


def _trainings(hub, doc_ref: str) -> list[tuple[str, dict]]:
    """Every training record on the document, as (reference, record): found by the links their document field makes."""
    refs = [r["from_ref"] for r in hub.db.links.find({"to_ref": doc_ref, "rel": "document"})
            if hub.is_a(r["from_ref"].split("/", 1)[0], "TrainingRecord")]
    found = hub.records.read_many(refs)
    return [(r, found[r]) for r in sorted(found)]


def _asked(hub, doc: dict) -> dict[str, str]:
    """{member id: why they are asked} for the active people the document names: by a role it lists they hold (the
    role's name), or by name. An agent or a service is never asked; a name or role the hub does not know asks nobody."""
    out: dict[str, str] = {}
    for entry in [str(x).strip() for x in (doc.get("trainees") or []) if str(x).strip()]:
        role = hub.db.roles.get(entry)
        if role is not None or entry == "everyone":
            why = (role or {}).get("name") or "Everyone"
            for m in hub.active_holders(entry, persons_only=True):
                out.setdefault(m["id"], why)
            continue
        m = hub.db.members.get(entry)
        if m and m.get("kind") == "person" and m.get("status") == "active":
            out.setdefault(entry, "Named on the document")
    return out


def _signed(hub, doc_ref: str, mid: str, revision: int) -> bool:
    """Whether the member signed that they read and understood this revision of the document, on the document."""
    for e in hub.db.events.find({"action": "record.signed", "subject": doc_ref, "actor": mid}):
        sg = (e.get("data") or {}).get("signed") or {}
        if not e.get("signature") or sg.get("meaning") != READ:
            continue
        at = hub.db.record_versions.get(f"{doc_ref}@{sg.get('version')}")
        if at is not None and _revision(at.get("data") or {}) == revision:
            return True
    return False


def _withdrawn_to(hub, rec: dict) -> str | None:
    """The state a record is withdrawn to from where it stands, by the workflow it follows: the one way on that ends its work with no
    signature. None: there is no such way, or more than one."""
    rt, moves = hub.moves_on(rec)
    ends = {t["to"] for t in moves if not t.get("sign") and rt.is_marked(t["to"], "finished")}
    return ends.pop() if len(ends) == 1 else None


def _withdraw(hub, actor, run, ref: str, rec: dict, why: str) -> None:
    to = _withdrawn_to(hub, rec)
    if to is None:
        raise ValueError(f"{hub.key_of(ref) or ref} can't be withdrawn: its workflow has no one way from here that ends it unsigned")
    hub.update_record(actor, ref, {**rec, "status": to, "withdrawn_because": why}, run_id=run["id"])


def ask(hub, engine, run, actor, doc_ref: str, doc: dict, days: int) -> dict:
    """The document's revision in force (or coming into force: approved on this run's edge) asks each person it names
    to read it, once. Open records of an earlier revision are withdrawn first: that revision was replaced before
    they read it. ``days``: how long they have, unless the document says (``training_days``)."""
    revision, title = _revision(doc), summarize({**doc, "resourceType": "Document"}) or doc_ref
    mine = _trainings(hub, doc_ref)
    withdrawn = 0
    for ref, rec in mine:
        if not hub.marked(rec, "finished") and _revision(rec) != revision:
            _withdraw(hub, actor, run, ref, rec, f"revision {revision} came into force before revision "
                                                 f"{_revision(rec)} was read")
            withdrawn += 1
    have = {str(rec.get("trainee")) for _, rec in mine
            if _revision(rec) == revision and not rec.get("withdrawn_because")}
    try:
        allowed = int(doc.get("training_days") or days or DAYS)
    except (TypeError, ValueError):
        allowed = DAYS
    due = (_today(engine) + timedelta(days=max(1, allowed))).isoformat()
    asked, people = [], {}
    for mid, why in sorted(_asked(hub, doc).items()):
        if mid in have or _signed(hub, doc_ref, mid, revision):
            continue
        who = hub.db.members.get(mid) or {}
        made = hub.create_record(actor, "TrainingRecord", {
            "document": doc_ref, "revision": revision, "trainee": mid, "asked_as": why, "due_on": due,
            "status": "assigned", "document_title": title, "trainee_name": who.get("name") or mid},
            run_id=run["id"])
        asked.append(f"TrainingRecord/{made['id']}")
        people[mid] = who.get("name") or mid
    return {"asked": asked, "withdrawn": withdrawn, "people": people}


def _asked_words(people: dict[str, str], documents: int, readings: int, withdrawn: int, one: bool) -> str:
    """What the asking did, as it was: whom it asked (by name when one person) to read what ("it", the document being
    approved; else how many documents it asked anyone to read, and how many readings when it asked more than one
    person to read more than one), and how many readings it withdrew. A document that asked nobody is not counted."""
    who = "nobody" if not people else (next(iter(people.values())) if len(people) == 1 else f"{len(people)} people")
    if one:
        what = "it"
    elif not readings:
        what = "a document in force"
    else:
        what = f"{documents} document{'' if documents == 1 else 's'} in force"
        if len(people) > 1 and documents > 1:
            what += f": {readings} readings"
    words = f"Asked {who} to read {what}"
    if withdrawn:
        words += (f"; withdrew {withdrawn} reading{'' if withdrawn == 1 else 's'} whose revision was replaced before "
                  f"{'it was' if withdrawn == 1 else 'they were'} read")
    return words + "."


def unread(hub, doc: dict) -> bool:
    """Whether a document is one nobody reads as a document in force, so nobody is asked to read it or told of it, and it has no yearly
    review: it is marked as intentionally left blank, or a template holds it (a package that is only a pattern), where it is what new
    documents are made from (#76)."""
    if lib.left_blank.is_blank(doc):   # noqa: F821
        return True
    held = hub.package_of(doc)
    return held is not None and bool(held.rt.package.get("pattern"))


def _training_run(hub) -> bool:
    """Whether this organization runs training at all: the dms-training workflow is in force, and so is the record type it is
    about. An organization may leave them out (``leave_out`` in its pack.json); then nobody is asked to read anything, and
    what the training records hold from before is left as it was."""
    return hub._active_workflow("dms-training") is not None and hub.record_type("TrainingRecord") is not None


def _comes_into_force(hub, doc: dict) -> bool:
    """Whether a way on from where the document stands brings it into force: on the approval's way, before its move."""
    rt, moves = hub.moves_on(doc)
    return any(rt.is_marked(t["to"], "in_force") for t in moves)


def act_ask_trainees(engine, run, step, params, actor):
    """dms.ask-trainees: ask the people a document names to read its revision in force (``document``: the run's own
    record when it is a document, as on dms-document's approve edge, where it is still in review until the edge's move);
    with no document (dms-training-ask, each morning), every document in force that names anyone, so a person given
    a role since is asked too. ``days``: the module's time to read one (30), unless a document says otherwise. The
    output lists the training records made and says how many were withdrawn (a revision replaced before it was read);
    its summary says whom it asked to read what (``_asked_words``), never the documents that asked nobody."""
    hub = engine.hub
    if not _training_run(hub):
        return {"asked": [], "withdrawn": 0, "summary": "Training is not run in this organization: nobody was asked."}
    try:
        days = int(params.get("days") or DAYS)
    except (TypeError, ValueError):
        raise ValueError(f"dms.ask-trainees: days is a whole number of days, not {params.get('days')!r}") from None
    one = _ref(params.get("document")) or (run.get("record") if hub.is_a(str(run.get("record") or "").split("/", 1)[0], "Document")
                                          else "")
    if one:
        doc = hub.records.read(*one.split("/", 1)) if "/" in one else None
        if doc is None:
            raise ValueError(f"dms.ask-trainees: there is no document {one}")
        if not hub.marked(doc, "in_force") and not _comes_into_force(hub, doc):
            return {"asked": [], "withdrawn": 0, "summary": "The document is not in force: nobody was asked."}
        if unread(hub, doc):
            return {"asked": [], "withdrawn": 0, "summary": "Nobody reads it as a document in force: nobody was asked."}
        docs = [(one, doc)]
    else:
        docs = [(f"{d['resourceType']}/{d['id']}", d) for d in hub.records.search(hub.family("Document"), limit=None)
                if d.get("trainees") and hub.marked(d, "in_force") and not unread(hub, d)]
    asked, withdrawn, people, read = [], 0, {}, 0
    for ref, doc in docs:
        got = ask(hub, engine, run, actor, ref, doc, days)
        asked += got["asked"]
        withdrawn += got["withdrawn"]
        people.update(got["people"])
        read += bool(got["asked"])
    return {"asked": asked, "withdrawn": withdrawn,
            "summary": _asked_words(people, read, len(asked), withdrawn, bool(one))}


def act_withdraw_training(engine, run, step, params, actor):
    """dms.withdraw-training: withdraw every training record on the document that is still waiting to be read
    (``document``: the run's record), saying ``reason`` (the document was superseded)."""
    hub = engine.hub
    if not _training_run(hub):
        return {"withdrawn": 0, "summary": "Training is not run in this organization: nothing to withdraw."}
    one = _ref(params.get("document")) or str(run.get("record") or "")
    why = str(params.get("reason") or "").strip() or "the document is no longer in force"
    done = 0
    for ref, rec in _trainings(hub, one):
        if not hub.marked(rec, "finished"):
            _withdraw(hub, actor, run, ref, rec, why)
            done += 1
    return {"withdrawn": done, "summary": f"Withdrew {done} training record{'' if done == 1 else 's'}."}


def act_close_dropped(engine, run, step, params, actor):
    """``dms.close-dropped``: end what a dropped draft had started. When a document's revision was dropped (dms-revision-dropped), each
    training record still waiting to be read at a revision that is not the one in force is withdrawn, and each page watch made for the
    document since the revision was opened is paused, both saying why. What is about the revision in force is left as it is."""
    hub, ref = engine.hub, str(run.get("record") or "")
    doc = hub.records.read(*ref.split("/", 1))
    drop = hub.db.events.find_one({"subject": {"$in": hub.refs_of(ref)}, "action": "record.transitioned", "data.dropped": {"$ne": None}},
                                  sort=[("seq", -1)])
    if doc is None or drop is None:
        return {"withdrawn": 0, "paused": 0, "summary": "No revision of it was dropped: there is nothing to close."}
    why = f"the revision it was for was dropped: {drop['data']['dropped']['why']}"
    withdrawn = paused = 0
    for tref, rec in _trainings(hub, ref) if _training_run(hub) else []:
        if not hub.marked(rec, "finished") and _revision(rec) != _revision(doc):
            _withdraw(hub, actor, run, tref, rec, why)
            withdrawn += 1
    opened = drop["data"]["dropped"].get("opened")
    kinds = hub.family("WatchedPage") if opened and hub.record_type("WatchedPage") is not None else []
    for link in hub.db.links.find({"to_ref": ref, "rel": "about"}, sort="from_ref") if kinds else []:
        rtype, rid = link["from_ref"].split("/", 1)
        watch = hub.records.read(rtype, rid) if rtype in kinds else None
        if watch and not watch.get("paused") and not hub.is_gone(watch) and hub.db.events.find_one(
                {"subject": link["from_ref"], "action": "record.created", "seq": {"$gt": opened}}, fields=["seq"]):
            hub.update_record(actor, link["from_ref"], {**watch, "paused": True}, run_id=run["id"], comment=f"Paused: {why}")
            paused += 1
    said = [f"withdrew {schema.counted(withdrawn, 'training record')}"] * bool(withdrawn) + [f"paused {schema.counted(paused, 'page watch')}"] * bool(paused)
    words = " and ".join(said)
    return {"withdrawn": withdrawn, "paused": paused,
            "summary": f"{words[0].upper()}{words[1:]}." if words else "The dropped revision had started nothing that is still open."}


def _readers(hub, doc_ref: str, doc: dict) -> list[str]:
    """Everyone the document concerns as a reader: each person asked to read any revision of it (a training record of
    theirs that was not withdrawn), each person it names or whose role it names now, and each who signed that they read it."""
    out: list[str] = []
    for _ref_, rec in _trainings(hub, doc_ref):
        if not rec.get("withdrawn_because") and rec.get("trainee"):
            out.append(str(rec["trainee"]))
    out += list(_asked(hub, doc))
    out += [e["actor"] for e in hub.db.events.find({"action": "record.signed", "subject": doc_ref})
            if e.get("signature") and ((e.get("data") or {}).get("signed") or {}).get("meaning") == READ]
    return list(dict.fromkeys(out))


def act_notify(engine, run, step, params, actor):
    """dms.notify: a notice, with words of the workflow's own, to people about a document (``document``: the run's record).
    ``to`` is one or a list of: ``keeper`` (the document's keeper, or whoever wrote this revision when it has none),
    ``readers`` (whoever it asks to read it, or read it), ``role:<id>`` (each person holding the role) and a member's id.
    Only people who may read the document are told (``Engine.may_be_given``); when none is left, the escalation role's holders
    who can, else the policy owners, else the escalation role. ``text`` is what it says. Only active people
    are told, once each, and never the one who did what it tells of (``by``, when given). A notice is not a comment: it
    is in each person's own notices, and done when they have read it."""
    hub = engine.hub
    ref = _ref(params.get("document")) or str(run.get("record") or "")
    doc = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if doc is None:
        raise ValueError(f"dms.notify: there is no document {ref}")
    text = str(params.get("text") or "").replace(" ()", "").strip()   # "“Handbook” ()": a document need not have a number
    if not text:
        return {"told": [], "summary": "There was nothing to say: nobody was told."}
    want = params.get("to")
    want = [x for x in (want if isinstance(want, list) else [want]) if x]
    who: list[str] = []
    for name in want:
        name = str(name).removeprefix("member:")
        if name == "keeper":
            keeper = str(doc.get("keeper") or "").removeprefix("member:")
            who += [keeper] if keeper else sorted(hub.revision_authors(ref))
        elif name == "readers":
            who += [] if unread(hub, doc) else _readers(hub, ref, doc)
        elif name.startswith("role:"):
            who += [m["id"] for m in hub.active_holders(name[5:], persons_only=True)]
        else:
            who.append(name)
    skip = str(params.get("by") or "").removeprefix("member:")
    told, unreached = [], False
    for mid in dict.fromkeys(who):
        m = hub.db.members.get(mid)
        if not m or m.get("kind") != "person" or m.get("status") != "active" or mid == skip:
            continue
        if not engine.may_be_given(m, ref):  # a notice about a document out of someone's reach is not theirs to see
            unreached = True
            continue
        engine.alert(run, step, text, assignee=mid)
        told.append(m.get("name") or mid)
    if not told and unreached:
        # nobody who may read it was left: as a notice does, the escalation role's holders who can see it, then the policy
        # owners, then the work waits on the escalation role
        esc = hub.organization.get("escalation_role")
        holders = hub.active_holders(esc, persons_only=True) if esc else []
        next_up = [m for m in holders if engine.may_be_given(m, ref) and m["id"] != skip] or [
            m for m in hub.members("person") if m["status"] == "active" and hub.is_policy_owner(m)
            and engine.may_be_given(m, ref) and m["id"] != skip]
        for m in next_up:
            engine.alert(run, step, text, assignee=m["id"])
            told.append(m.get("name") or m["id"])
        if not next_up:
            engine.alert(run, step, text, role=esc)
        return {"told": told, "summary": ("Nobody who may read it was left to tell: " + (
            "told " + ", ".join(told) if told else "its escalation role was told")) + "."}
    return {"told": told, "summary": ("Told " + ", ".join(told) + ".") if told else "Nobody was left to tell."}


def writes_revise(record: dict) -> dict:
    """dms.revise-writes, on Revise: the reason it was opened for revision is what the revision's own summary of what
    changed starts as, for its author to write over when it is sent for review."""
    return {"change_summary": str(record.get("revision_reason") or "")}


WRITES = {"dms.revise-writes": writes_revise}


def _a_year_on(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:   # 29 February
        return day.replace(year=day.year + 1, day=28)


def act_publish(engine, run, step, params, actor):
    """``dms.publish``: put a document's revision in force. On dms-document's approve edge:
    ``record.update`` with the same parameters, but that a document nobody reads as one in force (``unread``) is given no day to be
    reviewed by."""
    from nova.engine import act_record_update
    ref = _ref(params.get("ref")) or str(run.get("record") or "")
    doc = engine.hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if doc is None:
        raise ValueError(f"dms.publish: there is no document {ref}")
    sets = dict(params.get("set") or {})
    if unread(engine.hub, doc):
        sets.pop("review_by", None)
    return act_record_update(engine, run, step, {**params, "set": sets}, actor)


def publish(hub, engine, run, actor, ref: str, days: int = DAYS) -> dict:
    """Release one draft document, as dms-document's approve edge does for the one it walks: its status is released, its
    first issue is revision 1 (a revision it has keeps its number), it is in force from today and due for review a year
    on, what it was returned for is cleared, and whoever it names is asked to read it (``ask``, unless the organization
    runs no training). One marked as intentionally left blank is released as marked: no yearly review, and nobody is asked to read
    it. A document already released is left as it is. It is written as the run that releases the package it
    is in: the one write that package's lock lets through. Returns ``{"reference", "released", "asked"}``."""
    doc = hub.records.read(*ref.split("/", 1))
    if doc is None:
        raise ValueError(f"dms.release-package: there is no document {ref}")
    if hub.marked(doc, "in_force"):
        return {"reference": ref, "released": False, "asked": []}
    live = hub.type_for(hub.record_type(doc["resourceType"]), doc).marked("in_force")
    if not live:
        raise ValueError(f"dms.release-package: no state of {ref} is in force, so it cannot be released")
    today = _today(engine)
    number = 1 if doc.get("revision") in (None, "") else _revision(doc)   # a first issue is revision 1, as approved by hand
    new = {**doc, "status": live[0], "revision": number, "effective": today.isoformat(),
           "review_by": _a_year_on(today).isoformat(), "returned_because": "", "revise_asked": False}
    if lib.left_blank.is_blank(doc):   # noqa: F821 - released as marked, so the record is whole; there is nothing in it to read or review
        hub.update_record(actor, ref, {**new, "review_by": doc.get("review_by")}, run_id=run["id"])
        return {"reference": ref, "released": True, "asked": []}
    hub.update_record(actor, ref, new, run_id=run["id"])
    asked = ask(hub, engine, run, actor, ref, hub.records.read(*ref.split("/", 1)), days)["asked"] if _training_run(hub) else []
    return {"reference": ref, "released": True, "asked": asked}


def _unread_documents(hub, docs: list) -> list[str]:
    """Of the documents ``(ref, record)`` a package holds, those its release would put in force that hold what an agent wrote and
    nobody has read."""
    finished = hub.finished([d for _, d in docs])
    return [r for r, d in docs if r not in finished and not hub.marked(d, "in_force") and agent_writes.mark_of(d)]


def unread_lines(hub, pkg: str, member: dict) -> list[str]:
    """What whoever decides on a package is told of the documents in it nobody has read, before they sign: a release is refused for
    them. One line: how many of those they may be told of, by key (``package_fields.told_to``). The others are as in the fields still
    to fill (``package_fields.said_too``): what a limit keeps from them is said only when there is nothing else, with no name and no
    number. [] when there is nothing to say."""
    pf = lib.package_fields   # noqa: F821
    unread = _unread_documents(hub, pf.package_documents(hub, pkg))
    if not unread:
        return []
    told = pf.told_to(hub, member)
    named = [r for r in unread if told(r)]
    others = pf.said_too(hub, member, pkg, set(unread) - set(named), not named)
    if not named:
        return [f"Releasing is refused: what an agent wrote has not been read, in {pf.UNNAMED}. Somebody who may open it has to say "
                f"“I have read it”, which they can do now, before the package is approved."] if others else []
    n, keys = len(named), _in_a_row([hub.key_of(r) for r in named])
    it = "it" if n == 1 else "them"
    return [f"{n} document{'' if n == 1 else 's'} {'holds' if n == 1 else 'hold'} what an agent wrote and nobody has read: {keys}. "
            + (f"Others do too, in {pf.UNNAMED}. " if others else "")
            + f"Releasing is refused until somebody who may edit {it} has said “I have read it”, which they can do now, before the "
              f"package is approved."]


def _in_a_row(keys: list[str]) -> str:
    return ", ".join(keys[:-1]) + (" and " if len(keys) > 1 else "") + keys[-1]


def _refuse_unread(hub, docs: list, closer: set) -> None:
    """Nothing is released while a document holds what an agent wrote and nobody has read. The words are the package's history, so
    they name by key the documents everybody who opens it may open. Of one fewer may open (``closer``) they say nothing, and when
    there is no other, that something has to be read, with no name and no number."""
    unread = _unread_documents(hub, docs)
    if not unread:
        return
    named = [hub.key_of(r) for r in unread if r not in closer]
    said = f"an agent wrote into {_in_a_row(named)} and nobody has read that yet. A person opens {'it' if len(named) == 1 else 'each'}" \
        if named else (f"what an agent wrote has not been read, in {lib.package_fields.UNNAMED}. "   # noqa: F821
                       f"Somebody who may open it opens it")
    raise ValueError(f"Nothing was released: {said} and says “I have read it”, and then a policy owner retries the release")


def act_release_package(engine, run, step, params, actor):
    """dms.release-package: release each document a package holds (``package``: the run's record) that is not finished yet, each through
    ``publish``, as the package's own run: the ones released or superseded by themselves while it was drafted stay as they are; one marked as intentionally left blank with them, as it is marked. The package is let go when it moves to released, and each document is then walked
    by its own workflow from where it stands."""
    hub = engine.hub
    pkg = _ref(params.get("package")) or str(run.get("record") or "")
    if "/" not in pkg or hub.records.read(*pkg.split("/", 1)) is None:
        raise ValueError(f"dms.release-package: there is no package {pkg}")
    try:
        days = int(params.get("days") or DAYS)
    except (TypeError, ValueError):
        raise ValueError(f"dms.release-package: days is a whole number of days, not {params.get('days')!r}") from None
    done, asked = [], []
    docs = lib.package_fields.package_documents(hub, pkg)   # noqa: F821
    finished = hub.finished([d for _, d in docs])
    closer = hub.kept_closer([r for r, _ in docs], pkg)   # the package's history says nothing of what fewer may see than it (dms 112)
    _refuse_unread(hub, docs, closer)
    for ref, _ in docs:
        if ref not in finished:
            got = publish(hub, engine, run, actor, ref, days)
            if got["released"]:
                done.append(ref)
                asked += got["asked"]
    blank, name = [r for r, _ in lib.left_blank.in_package(hub, pkg)], hub.key_of(pkg) or pkg   # noqa: F821
    told, blanks = [r for r in done if r not in closer], [r for r in blank if r not in closer]
    said = f"Released {len(told)} document{'' if len(told) == 1 else 's'} in {name}" if told or closer.issuperset(r for r, _ in docs) else \
        f"Every document in {name} was released by itself before"
    whose = "of them" if not told or set(blanks) <= set(told) else "of its documents"
    return {"released": done, "asked": asked, "left_blank": blank,
            "summary": said + (f", {len(blanks)} {whose} intentionally left blank and not part of what is sent." if blanks else ".")}


def act_withdraw_package(engine, run, step, params, actor):
    """dms.withdraw-package: close a package and its open work, with a reason, for work that no longer needs it (what it
    was made for was withdrawn). ``package``: its reference (or ``{{record.<field>}}``); ``reason``: why, written on it as
    ``withdrawn_because``. A package still drafting or in review is withdrawn, as the calling run: any other workflow's work
    open on what it holds (a fill) is stopped first, and the package's own run stops with the move, its keeper's and its
    approver's tasks cancelled. One approved or released is left as it is, and so is one already withdrawn: the summary
    says so in words, in the history of the work that called it. Never raises: no package, or a refusal, is said too, and
    a refusal leaves everything as it was."""
    hub = engine.hub
    ref = _ref(params.get("package"))
    why = " ".join(str(params.get("reason") or "").split()) or "the work it was made for was withdrawn"
    if "/" not in ref:
        return {"withdrawn": False, "summary": "There was no document package to withdraw."}
    rec = hub.records.read(*ref.split("/", 1))
    if rec is None or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage"):
        return {"withdrawn": False, "summary": f"There is no document package {ref}: nothing was withdrawn."}
    name = hub.key_of(ref) or hub.title(rec) or ref
    if rec.get("withdrawn_because") and hub.marked(rec, "finished"):
        return {"withdrawn": False, "package": ref, "summary": f"The document package {name} was already withdrawn."}
    rt, moves = hub.moves_on(rec)
    releases = any(hub.package_hold(rt, t["to"]) == "let_go" for t in moves)   # (approved: what is left of it is its release)
    to = None if releases else _withdrawn_to(hub, rec)
    if to is None:
        said = "approved for release" if releases else schema.mid_sentence(rt.state_label(rt.state_of(rec))) if rt else "under way"
        return {"withdrawn": False, "package": ref,
                "summary": f"The document package {name} was already {said}: it was left as it is."}
    stopped, told = [], 0
    try:
        with hub.db:   # a refusal leaves the package, and the work on it, as they were
            contents = hub.package_contents(ref)
            closer = hub.kept_closer(contents, ref)
            for r in (hub.db.runs.find({"record": {"$in": contents}, "status": "running"},
                                       fields=["id", "record", "workflow_id"]) if contents else []):
                crt = hub.record_type_for_reading(r["record"].split("/", 1)[0])
                if crt is not None and r["workflow_id"] in hub.own_workflows(crt):
                    continue   # the package suspends their own walk; it is not work anyone is given
                engine.stop(actor, r["id"], f"{name} was withdrawn: {why}", None)
                stopped.append(r["id"])
                told += r["record"] not in closer   # (nothing is said of what fewer may see than the package: dms 112)
            hub.update_record(actor, ref, {**rec, "status": to, "withdrawn_because": why}, run_id=run["id"])
    except Exception as exc:  # noqa: BLE001 - the calling work goes on; what stopped this is said
        said = " ".join(" ".join(getattr(exc, "problems", None) or [str(exc)]).split())
        return {"withdrawn": False, "package": ref, "summary": f"The document package {name} was not withdrawn: {said[:300]}"}
    more = f", and {told} other piece{'' if told == 1 else 's'} of work on it stopped" if told else ""
    return {"withdrawn": True, "package": ref, "stopped": stopped,
            "summary": f"Withdrew the document package {name} ({why}): its open tasks were closed{more}."}


def provide_still_to_fill(engine, run, step, member) -> list[str]:
    """The ``warn`` of an approval (``dms-still-to-fill``): the documents it would release whose fields are still to fill,
    read from each one's file. For a package, a line that
    says how many of its documents are, then each of them by its key and title; for one document, a line. [] when none is.
    Named as this member may see them; a warning only, it refuses nothing.

    A package whose every field is required (dms 26) is not approved as it is: the approval says, before anyone decides, why
    approving it is refused (``dms.package-filled``'s words: each document and each field still to fill), and [] once all are.

    For a package, before all of that, the documents in it that hold what an agent wrote and nobody has read
    (:func:`unread_lines`): for one document, Nova itself says it.

    Then, for a package, the documents in it that are intentionally left blank, each with why and who marked it (dms 84). Last,
    the figures Nova drew for the revision that is decided (:func:`figures_drawn`)."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    if "/" not in ref:
        return []
    one = hub.is_a(ref.split("/", 1)[0], "Document")
    first = [] if one else unread_lines(hub, ref, member)
    return [*first, *_still_to_fill(hub, ref, member, one)]


def _still_to_fill(hub, ref: str, member: dict, one: bool) -> list[str]:
    """:func:`provide_still_to_fill`, but for what nobody has read."""
    more = [*([] if one else lib.left_blank.lines(hub, ref, member)), *figures_drawn(hub, ref, member)]   # noqa: F821
    pkg = {} if one else (hub.records.read(*ref.split("/", 1)) or {})
    if not one and (pkg.get("limits") or pkg.get("every_field_required")):
        fields, limits, notes = lib.package_fields.refused_for(hub, pkg, member)   # noqa: F821
        return [f"Approving it is refused. {limits}"] * bool(limits) + notes + [f"Approving it is refused. {fields}"] * bool(fields) + more
    if one and (doc := hub.records.read(*ref.split("/", 1))) and unread(hub, doc):
        return more   # a template's fields are there to be filled in what is made from it
    refs = [ref] if one else [r for r in hub.package_contents(ref) if hub.is_a(r.split("/", 1)[0], "Document")]
    docs = {r: d for r in refs if (d := hub.records.read(*r.split("/", 1))) is not None and not lib.left_blank.is_blank(d)}   # noqa: F821
    left = [r for r, d in docs.items() if not hub.marked(d, "in_force")
            and lib.package_fields.has_unfilled(hub, d)]   # noqa: F821
    if not left:
        return more
    told = lib.package_fields.told_to(hub, member)   # noqa: F821
    shown = dict(zip(left, hub.redact_all(member, [docs[r] for r in left])))

    def name(r: str) -> str:
        key, title = hub.key_of(r), hub.short_title(shown[r])
        return f"{key} {title}" if key and key not in title else title
    if one:
        return [f"{name(ref) if told(ref) else 'This document'} still has fields to fill: approving it releases it with the template's guidance still in "
                f"those fields. Fill them in first (Fill in its fields, on its page), or approve it as it is.", *more]
    every, left, docs = left, [r for r in left if told(r)], {r: d for r, d in docs.items() if told(r)}
    others = [f"Some still have fields to fill among {lib.package_fields.UNNAMED}."] if lib.package_fields.said_too(   # noqa: F821
        hub, member, ref, set(every) - set(left)) else []
    if not left:
        return [*others, *more]
    pkg = lib.package_fields.package_called(hub, ref, told)   # noqa: F821
    it, has = ("them", "have") if len(left) > 1 else ("it", "has")
    return [f"{len(left)} of the {len(docs)} documents in {pkg} still {has} fields to fill: approving releases {it} with "
            f"the template's guidance still in those fields. Fill {it} in first (Fill in its fields, on each document's "
            f"page), or approve {it} as {'they are' if len(left) > 1 else 'it is'}.",
            *sorted(name(r) for r in left), *others, *more]


FIGURE_KINDS = {"dot": "a diagram", "chart": "a chart", "svg": "a drawing"}


def figures_drawn(hub, ref: str, member: dict) -> list[str]:
    """What whoever decides on ``ref`` (a document, or a package of them) is told of the figures Nova drew in it: how many, then
    each by the caption under it, what it is, the field it was drawn for and whether the revision in force had one there. A
    figure counts when the file last released does not show it. Both files are read: nothing is kept on a record. Only the
    documents the member may read are named. [] when there is none."""
    pf, wf = lib.package_fields, lib.word_figures   # noqa: F821
    one = hub.is_a(ref.split("/", 1)[0], "Document")
    doc = hub.records.read(*ref.split("/", 1)) if one else None
    docs = [(ref, doc)] if doc else [] if one else pf.counted_documents(hub, ref)
    out = []

    def drawn(rec: dict | None) -> list[dict]:
        got = pf.document_file(hub, rec) if rec else None
        try:
            return wf.drawn(got[0]) if got and got[1] == "docx" else []
        except wf.PlaceError:   # a file that cannot be read
            return []
    for r, d in docs:
        now = drawn(d) if lib.folders.may_read_record(hub, member, r, d) else []   # noqa: F821
        was = drawn(lib.facts.released_data(hub, d)) if now else []   # noqa: F821
        names, tags = {f["name"] for f in was}, {f["tag"] for f in was if f["tag"]}
        key, title = hub.key_of(r), hub.short_title(d)
        name = "" if one else (f"{key} {title}" if key and key not in title else title) + ": "
        for f in now:
            if f["name"] not in names:
                what = FIGURE_KINDS.get(f["kind"], "a figure") + (f" under {f['title']}" if f["title"] else "")
                out.append(f"{name}{f['caption'] or 'A figure with no caption'} ({what}{', drawn again' if f['tag'] in tags else ''})")
    if not out:
        return []
    n, where = len(out), "it" if one else "its documents"
    return [f"Nova drew {n} figure{'' if n == 1 else 's'} in {where} for this revision. Look at {'it' if n == 1 else 'each'} in "
            f"{'the' if one else 'its'} document before you decide:", *out]


def provide_figures_drawn(engine, run, step, member) -> list[str]:
    """``dms-figures-drawn``, a ``warn`` that refuses nothing: :func:`figures_drawn` of the run's record, for a workflow of an
    organization's own that asks for the decision with another ``warn`` than ``dms-still-to-fill``, which says them too."""
    ref = str(run.get("record") or "")
    kind = ref.split("/", 1)[0]
    return figures_drawn(engine.hub, ref, member) if engine.hub.is_a(kind, "Document") or engine.hub.is_a(kind, "DocumentPackage") else []


def provide_package_left(engine, run, step, member) -> list[str]:
    """The ``warn`` of the work of sending a package for review (``dms-package-left``), for whoever sends it: a package that says every
    field is required is not sent on while any field of its documents is still to fill, so the dialog says what is left first. A line
    saying how many fields are left in how many documents, then a line for each document with its key and title and the titles of
    the fields still to fill (only drafts count; no tag is named). The package is the run's record, or the one its record names in
    ``package``. [] when there is none, it does not require every field, or none is left (nothing is shown). Last, the documents of the
    package that are intentionally left blank, each with why and who marked it: whoever sends it on sees them (dms 84)."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        return []
    if not hub.is_a(ref.split("/", 1)[0], "DocumentPackage"):
        ref = schema.ref_of(rec.get("package")) or ""
        rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        return []
    pf = lib.package_fields   # noqa: F821
    told = pf.told_to(hub, member)
    called = f"The package {hub.key_of(ref) or ref}" if told(ref) else "This package"
    blank = lib.left_blank.lines(hub, ref, member)   # noqa: F821
    every = [row for row in pf.still_to_fill(hub, ref, required_only=True) if hub.at_start(row[1])] if rec.get("every_field_required") else []
    docs = [row for row in every if told(row[0])]
    for alone in (False, True):   # (as ``refused_for`` has it: what a limit keeps from them is said only when nothing else keeps it here)
        problems, notes = pf.limit_problems(hub, rec, member, alone) if rec.get("limits") else ([], [])
        others = [f"Some are left to fill in {pf.UNNAMED}."] if pf.said_too(hub, member, ref, {r for r, _, _ in every} - {r for r, _, _ in docs}, alone) else []
        if problems or docs or others:
            break
    over = ([f"{called} is over its limits and is not sent on while it is:", *problems] if problems else []) + notes
    if not docs:
        return over + ([f"{called} has fields left to fill: it is not sent on while any is.", *others] if others else []) + blank
    n = sum(len(fields) for _, _, fields in docs)
    return over + [f"{called} has {n} field{'' if n == 1 else 's'} left to fill in {len(docs)} "
            f"document{'' if len(docs) == 1 else 's'}: it is not sent on while any is. Each document's page has Fill in its fields.",
            *[f"{hub.key_of(r) or r} {hub.short_title(d)}".strip() + ": " + ", ".join(f["title"] for f in fields) for r, d, fields in docs],
            *others, *blank]


def provide_left_blank(engine, run, step, member) -> list[str]:
    """``dms-left-blank``, a ``warn`` that refuses nothing: the documents of the run's package that are intentionally left blank, each
    with why and who marked it (``left_blank.lines``), for whoever decides on the package or sends its documents out. The package is
    the run's record. [] when none is."""
    ref = str(run.get("record") or "")
    return lib.left_blank.lines(engine.hub, ref, member) if engine.hub.is_a(ref.split("/", 1)[0], "DocumentPackage") else []   # noqa: F821


def provide_next_to_fill(engine, run, step, member) -> dict:
    """``dms-next-to-fill``: the next chunk of the run's document package to fill (the run's record is a document package, or a
    kind of one): one document's next fields, as a form to read, with what the package says so far. ``{found, package,
    document, document_key, form, tags, digest, left}``. ``form`` is plain text: a header naming the document by its key and
    title, then one line for each field, ``- <tag>: <title> (<empty | shows the template's guidance>) \u2014 near: "<words>"``,
    then, for a field its template defines (dms 66), `` \u2014 what goes in it: "..." \u2014 example: "..." \u2014 kind: ... \u2014 limit: ...
    \u2014 choices: "..." \u2014 source: "..."`` (each part only when the definition gives it), ``\u2014 figure: allowed`` for a field
    that can take a figure under it (:func:`word_figures.room`), and last, for a field whose guidance can be
    read, `` \u2014 guidance: "<its guidance words>"`` (always the end of the line);
    when a field of the chunk can take a figure, ``figure_tags`` lists those that can and ``figure_guide`` says how to draw
    one (``lib.figures.GUIDE``), once, after the fields; neither is there when none can. The guide is a text of its own, not
    the end of ``form``: a prompt that has to be cut to its model's window cuts each long text from its end, and lines of
    the form are read as the template's words;
    ``tags`` are the fields' tags in order; ``digest`` the values filled so far (cut at 12,000 characters): the document being
    filled first, then what the documents say alike, then the others (see :func:`package_digest`);
    ``tables``, when a field of the chunk is in a table that can take more rows (a list of items, by its shape: ``word_rows.lists``), says
    which: a line for each, ``<tag>: <column> | <column> (2 rows; at most 18 more)``, the tag being that of the first field in its last
    row (:func:`package_fields.table_words`);
    ``left`` the fields still to fill in the whole package; for a package whose template defines its fields, ``person_left`` too,
    how many a person answers (they are not in ``form``, and a line under the lines of the form says so). ``found`` is False, and ``form`` says every field is filled, when
    none is left, and False for a record that is not a document package.

    ``needed_when`` is there for a document its template says is needed only at times and that nobody has written in (dms 84): when
    it is needed, in the template's words, and a line of the form says that it may be left blank instead.

    The words in ``form`` and ``digest`` are the organization's own: its template's titles and guidance, and what its documents
    already hold. They are not words from outside.

    ``per_visit`` (set below): the answer changes at each visit of the step, being the next piece of a loop, so the model's
    prompt puts it after what stays the same between visits."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    none = {"found": False, "package": "", "document": "", "document_key": "", "form": "", "tags": [], "digest": "", "left": 0}
    if "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage") or hub.records.read(*ref.split("/", 1)) is None:
        return {**none, "form": "The record is not a document package, so it has no fields to fill."}
    name = hub.key_of(ref) or ref
    got = lib.package_fields.next_to_fill(hub, ref)   # noqa: F821
    if got is None:
        if (person := lib.package_fields.person_left(hub, ref)):   # noqa: F821 - only a person's fields are left
            return {**none, "package": name, "person_left": person,
                    "form": f"No field of {name} is left for you to fill: {person} field{'' if person == 1 else 's'} "
                            f"{'is' if person == 1 else 'are'} for a person to answer."}
        return {**none, "package": name, "form": f"Every field of {name} is filled: there is nothing left to fill."}
    how = {"empty": "empty", "guidance": "shows the template's guidance"}
    lines = [f"Document {got['key']} {got['title']}".strip() + f": {len(got['fields'])} of its fields to fill."]
    file = lib.package_fields._file(hub, hub.records.read(*got["document"].split("/", 1)))   # noqa: F821
    if file and file[1] == "docx":
        lines[0] += f" {lib.templates.BOLD_SAID}"   # noqa: F821
    if got.get("needed_when"):
        lines.append(f'The template says this document is needed only when: "{got["needed_when"]}". Nobody has written in it, so it may '
                     f"be left blank instead, with the reason, when it is plain that it is not needed.")
    for f in got["fields"]:
        near = f' \u2014 near: "{f["context"]}"' if f.get("context") else ""
        guide = f' \u2014 guidance: "{f["guidance"]}"' if f.get("guidance") else ""   # last: a reader finds it at the end of the line
        d = f.get("definition") or {}
        defined = "".join(f" \u2014 {label}: " + (f'"{d[k]}"' if k in ("what", "example", "choices", "source") else d[k])
                          for k, label in (("what", "what goes in it"), ("example", "example"), ("kind", "kind"), ("limit", "limit"),
                                           ("choices", "choices"), ("source", "source")) if d.get(k))
        figure = " \u2014 figure: allowed" if f.get("figure") else ""
        lines.append(f"- {f['key']}: {f['title']} ({how.get(f['state'], f['state'])}){near}{defined}{figure}{guide}")
    person = got.get("person_left") or 0
    if person:
        lines.append(f"{person} more field{'' if person == 1 else 's'} of {name} {'is' if person == 1 else 'are'} for a person to answer: "
                     f"they are not listed here, and you leave them alone.")
    takes = [f["key"] for f in got["fields"] if f.get("figure")]
    return {"found": True, "package": name, "document": got["document"], "document_key": got["key"],
            "form": "\n".join(lines), **({"figure_tags": takes, "figure_guide": lib.figures.GUIDE} if takes else {}),   # noqa: F821
            "tags": [f["key"] for f in got["fields"]],
            **({"tables": lib.package_fields.table_words(got["tables"])} if got.get("tables") else {}),   # noqa: F821
            "digest": lib.package_fields.package_digest(   # noqa: F821
                hub, ref, cap=lib.package_fields.DIGEST_CHARS, current=got["document"]),   # noqa: F821
            "left": got["left"], **({"needed_when": got["needed_when"]} if got.get("needed_when") else {}),
            **({"person_left": got["person_left"]} if "person_left" in got else {})}


provide_next_to_fill.per_visit = True


def provide_left_to_fill(engine, run, step, member) -> list[str]:
    """``dms-left-to-fill``: what is left to fill of the run's document package, a title for each chunk ``dms-next-to-fill`` would give, in that
    order: the sub-tasks of the work that fills it (``subtasks``). Empty for a record that is no package."""
    hub, ref = engine.hub, str(run.get("record") or "")
    if "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage") or hub.records.read(*ref.split("/", 1)) is None:
        return []
    return lib.package_fields.left_to_fill(hub, ref)   # noqa: F821


# What each provider gives, of which records, and whether it asks if its reader may open them: whoever approves a workflow that names
# one reads it (nova/context_actions.py). Written from what the code does: change it with the code.
PROVIDER_GIVES = {
    "dms-still-to-fill": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "what would hold back or colour an approval: the documents with fields still to fill or that nobody has read, what is over a limit, what is left blank and why, and the captions of the figures Nova drew, naming only what its reader may be told of and saying only that there are others"},
    "dms-left-to-fill": {"of": ["DocumentPackage", "Document"], "asks": False,
        "gives": "the short titles of the documents still to fill, each with the titles of the first and last field of each part"},
    "dms-package-left": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "how many fields are left to fill, each such document's key, title and field titles, what is over a limit and what is left blank and why, naming only what its reader may be told of"},
    "dms-next-to-fill": {"of": ["DocumentPackage", "Document"], "asks": False,
        "gives": "the next fields to fill of one document of the package, with its key and title, the words around each field, the template's guidance and definitions, and what the package's documents already hold, but for a document that a limit keeps from more people than the package"},
    "dms-left-blank": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "the documents left blank on purpose, why, and who marked each, naming only what its reader may be told of"},
    "dms-figures-drawn": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "the captions of the figures Nova drew and the fields they stand under, in the documents its reader may open"},
    "dms-changes": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "the open suggestions and the words of the fields they are about, in the documents its reader may open, and how many others there are"},
    "dms-package-score": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "the package's score, what went down, how many suggestions are open and what the reviewer was not shown, naming a document only to who may open it"},
    "dms-scoring": {"of": ["DocumentPackage", "Document"], "asks": True,
        "gives": "the criterion or check to do next, what Nova counts over a limit, and the words of the package's documents that its reader may open, saying that others were left out"},
    "dms-left-to-score": {"of": ["DocumentPackage"], "asks": False,
        "gives": "the names of the criteria of the package still to score"},
    "dms-left-to-check": {"of": ["DocumentPackage"], "asks": False,
        "gives": "the titles of the checks of the package still to make"},
    "dms-document-fields": {"of": ["Document"], "asks": False,
        "gives": "every field of the record's draft with the words it holds, the draft's words and what its figures were drawn from"},
    "dms-template-undefined": {"of": ["Template"], "asks": False,
        "gives": "the field tags of the template that its field list does not define or no document holds, and where the two disagree"},
}
PROVIDER_WORDS = {
    "dms-document-fields": "the draft's fields as its file holds them",
    "dms-still-to-fill": "the documents with fields still to fill",
    "dms-left-to-fill": "the parts of the package still to fill",
    "dms-package-left": "the fields that must be filled before review",
    "dms-next-to-fill": "the next fields of the package to fill",
    "dms-left-blank": "the documents left blank on purpose, and why",
    "dms-figures-drawn": "the figures drawn in the document",
    "dms-changes": "what a reviewer suggested that an agent may change, and the fields as they stand",
    "dms-package-score": "the package's score in short",
    "dms-scoring": "what to score or check next, and the package's words",
    "dms-left-to-score": "the criteria still to score",
    "dms-left-to-check": "the checks still to make",
    "dms-template-undefined": "the fields of a template that have no definition",
}
PROVIDERS = {"dms-still-to-fill": provide_still_to_fill, "dms-left-to-fill": provide_left_to_fill, "dms-package-left": provide_package_left,
             "dms-next-to-fill": provide_next_to_fill, "dms-left-blank": provide_left_blank,
             "dms-figures-drawn": provide_figures_drawn,
             **lib.templates.PROVIDERS,   # noqa: F821
             **lib.scores.PROVIDERS,   # noqa: F821 - lib/scores.py: a package's score in short, for who approves it
             **lib.field_definitions.PROVIDERS,   # noqa: F821 - lib/field_definitions.py: the field list of a template
             **lib.suggestion_changes.PROVIDERS}   # noqa: F821 - lib/suggestion_changes.py: what an agent may change after a score


def panel_fields_to_fill(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a draft's page that says which of its fields are still to fill, read from its file (a copy made from a
    template, a Word file attached later and one saved in the office editor alike): each by its title in the document and
    how it is unfilled. None for a document that is not a draft, a template, or has none left."""
    if not hub.at_start(rec) or rec.get("template") or lib.left_blank.is_blank(rec):   # noqa: F821
        return None
    left = [f for f in lib.package_fields.document_fields(hub, rec) or [] if f["state"] != "filled"]   # noqa: F821
    if not left:
        return None
    how = lib.package_fields.HOW   # noqa: F821
    return {"title": "Fields still to fill", "lines": [f"{f['title']} ({how[f['state']]})" for f in left],
            "note": "Fill them in with Fill in its fields, where it is offered, or write in the document itself (Edit)."}


# ------------------------------------------------------------------------------------------------- watched pages
WATCH_ACTOR = {"id": "tick:dms.watch-pages", "kind": "automation", "name": "Page watch", "status": "active"}
WATCH_EVERY = 24 * 3600                    # how long a page that was read well is left before it is read again
WATCH_BACKOFF = (3600, 6 * 3600, 24 * 3600)   # after the 1st, the 2nd and any later failed read in a row
WATCH_MOST = 5                             # pages read in one pass of the clock (the oldest first)


def _stamp(value) -> datetime | None:
    try:
        got = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return got if got is None or got.tzinfo else got.replace(tzinfo=timezone.utc)


def _watch_due(w: dict, now: datetime) -> bool:
    """Whether a watch is read at this pass: not paused, and Check now was asked for, or it was never read, or its wait
    (a day after a good read, the backoff after failed ones) has passed."""
    if w.get("paused"):
        return False
    last = _stamp(w.get("checked_at"))
    if w.get("check_asked") or last is None:
        return True
    n = int(w.get("failures") or 0)
    wait = WATCH_BACKOFF[min(n, len(WATCH_BACKOFF)) - 1] if n else WATCH_EVERY
    return (now - last).total_seconds() >= wait


def _kept_text(hub, att) -> str | None:
    """The words of a text file kept on a watch (its ``snapshot``, its ``snapshot_before``), or None."""
    att = att if isinstance(att, dict) else None
    got = hub.db.get_file(att["blob"]) if att and att.get("blob") else None
    return got[0].decode("utf-8", "replace") if got else None


def _watch_read(hub, w: dict, now: datetime) -> None:
    """Read one watched page (outside any transaction: ``Hub.read_page``) and write what was seen on the record, as the
    clock. The first read, and the first after the address was changed, only set the baseline; a read whose readable text
    differs counts one more change and keeps the text and the difference from the text the watcher last dealt with (while a
    change waits for them, a second one is shown with it, never in its place); one that is the same writes only when it was
    read; one that failed is counted, with its words, however it failed (what no reading should raise is raised again once it
    is counted, so the clock tells it too). The record is read again just before it is written, so a person's edit made while
    the page was being read is kept; one paused or put aside meanwhile is left as it is."""
    from nova import internet, pagewatch
    rtype = w["resourceType"]
    ref = f"{rtype}/{w['id']}"
    fetched = w.get("address") or ""
    stamp = now.isoformat()
    text, error, cut, odd = "", "", False, None
    try:
        got = hub.read_page(fetched, actor=WATCH_ACTOR)
        if not 200 <= int(got["status"]) < 300:
            raise internet.Failed(f"the page answered with status {got['status']}")
        text, cut = got["text"], bool(got["truncated"])
        if not text.strip():
            raise internet.Failed("the page has no readable text")
    except (internet.Blocked, internet.Failed) as exc:
        error = str(exc) or type(exc).__name__
    except Exception as exc:  # noqa: BLE001 - counted as any failed read, so it waits its turn and its watcher is told
        error, odd = f"the page could not be read ({type(exc).__name__})", exc
    cur = hub.records.read(rtype, w["id"])
    if cur is None or cur.get("paused") or hub.is_gone(cur):  # deleted, paused or put aside while its page was being read
        return
    if error:
        change = {"checked_at": stamp, "check_error": error[:400], "failures": int(cur.get("failures") or 0) + 1,
                  "check_asked": False}
    else:
        fp = pagewatch.readable_fingerprint(text)
        change = {"checked_at": stamp, "read_at": stamp, "check_error": "", "failures": 0, "check_asked": False, "cut": cut}
        baseline = not cur.get("fingerprint") or cur.get("read_address") != fetched
        if baseline or fp != cur.get("fingerprint"):
            name = "".join(c if c.isalnum() else "-" for c in str(cur.get("title") or "page").lower()).strip("-")[:60] or "page"
            change.update(fingerprint=fp, read_address=fetched, snapshot=hub.add_file(
                WATCH_ACTOR, rtype, text.encode("utf-8"), name=f"{name}.txt", content_type="text/plain"))
            if baseline:
                change.update(diff="", snapshot_before=None, changes=int(cur.get("changes") or 0))
            else:
                before = (cur.get("snapshot_before") if cur.get("awaiting") else None) or cur.get("snapshot")
                kept = _kept_text(hub, before)
                change.update(changes=int(cur.get("changes") or 0) + 1, changed_at=stamp, snapshot_before=before, diff=(
                    "The page's text changed. The earlier text was not kept, so no line is shown." if kept is None else
                    pagewatch.diff(kept, text) or "The page changed again: its text is as it was before the change."))
    # whoever follows the watch is told of a change of the page, or that it cannot be read (or can again): not of every read
    lost, found = change["failures"] == 3, not error and int(cur.get("failures") or 0) >= 3
    hub.update_record(WATCH_ACTOR, ref, {**cur, **change}, tell=lost or found or "changed_at" in change)
    if odd is not None:
        raise odd


def tick_watch_pages(hub, now) -> dict:
    """``TICKS["dms.watch-pages"]``: read each watched page that is due, the longest unread first, at most ``WATCH_MOST`` in one
    pass; one put aside (by a lifecycle an organization gives the type) is locked, and not read. A page that cannot be read
    is counted on its record and does not stop the others; a failure of Nova's own (a write refused) is raised after the rest
    were read, so the clock tells the escalation role."""
    due = [w for w in hub.records.search(hub.family("WatchedPage"), limit=None) if _watch_due(w, now) and not hub.is_gone(w)]
    due.sort(key=lambda w: (str(w.get("checked_at") or ""), str(w["id"])))
    read, broken = [], None
    for w in due[:WATCH_MOST]:
        try:
            _watch_read(hub, w, now)
            read.append(f"{w['resourceType']}/{w['id']}")
        except Exception as exc:  # noqa: BLE001 - one watch's trouble never stops the others
            broken = broken or exc
    if broken is not None:
        raise broken
    return {"read": read}


def check_page_address(record: dict, hub, before=None) -> list[str]:
    """dms.page-address: a watched page's address is a plain https web address with a host (no user name, no spaces). An
    http address is allowed only for a test's own local server (``internet._TEST_REACHABLE``), as ``Hub.read_page`` allows it."""
    from urllib.parse import urlsplit
    from nova import internet
    addr = str(record.get("address") or "").strip()
    if not addr:
        return []
    try:
        parts = urlsplit(addr)
        host, port = parts.hostname, parts.port
    except ValueError:
        return ["The page address is not a web address: write it as https://..."]
    plain = bool(host) and not (parts.username or parts.password) and not any(c.isspace() for c in addr)
    local = parts.scheme == "http" and (host, port) in internet._TEST_REACHABLE
    if not plain or not (parts.scheme == "https" or local):
        return ["The page address must be an https web address (https://...): Nova reads only public pages, and only over https."]
    return []


def _day(hub, value) -> str:
    """A moment as the record's Details give it: the organization's own time (Sun 22 Nov 2026, 09:44)."""
    from nova import clock
    got = _stamp(value)
    if not got:
        return ""
    d = clock.local(got, hub.engine.zone())
    return f"{d:%a} {d.day} {d:%b %Y}, {d:%H:%M}"


def panel_page_watch(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a watched page's record: its address, when Nova last read it and when it last changed, why the last read
    failed, and the last difference (with one button to copy it). Written from the record: the page is never read on view."""
    lines = []
    failing = bool(rec.get("check_error"))
    good = rec.get("read_at") or (None if failing else rec.get("checked_at"))   # a record from before read_at: its last check, if that was good
    if good:
        lines.append(f"Last read: {_day(hub, good)}")
    elif failing:
        lines.append("Not read yet: every attempt so far has failed.")
    else:
        lines.append("Not read yet: Nova reads it at its next pass, or now with Check now.")
    if failing and rec.get("checked_at"):
        lines.append(f"Last attempt: {_day(hub, rec['checked_at'])}, failed")
    if rec.get("changed_at"):
        lines.append(f"Last changed: {_day(hub, rec['changed_at'])} ({int(rec.get('changes') or 0)} change(s) seen)")
    if rec.get("paused"):
        lines.append("Paused: Nova does not read this page.")
    if rec.get("cut"):
        lines.append("The page is longer than Nova reads: a change past the part it reads is not noticed.")
    if rec.get("check_error"):
        n = int(rec.get("failures") or 0)
        lines.append(f"Could not be read{f' ({n} in a row)' if n else ''}: {rec['check_error']}")
    tags = [{"text": "A change is waiting", "tone": "attention"}] if rec.get("awaiting") else []
    shown = str(rec.get("diff") or "").splitlines()
    out = {"title": "Watched page", "tags": tags, "lines": lines,
           "link": {"href": rec.get("address") or "", "text": rec.get("address") or ""}}
    if shown[:2] == ["--- before", "+++ after"]:   # drawn once, with its line breaks; its headings are for programs
        shown = ["..." if ln.startswith("@@") else ln for ln in shown[3:]]
        lines.append("What changed (- as it was, + as it is now):")
        out["copy"] = [{"label": "Copy the change", "text": "\n".join(shown)}]
    else:   # said in words: the earlier text was not kept, or the page is as it was again
        lines.extend(shown)
    return out


# what an organization's own action is told of a file's fields (``nova.fields``)
FILE_FIELDS = {"dms.fields": lambda data, ext: lib.package_fields.file_fields(data, ext) if ext in ("docx", "xlsx", "pptx") else None}   # noqa: F821
def answered_by(hub, ref: str, keys: list) -> dict:
    """Who the template's field list says answers each field of a document (``by`` of ``nova.fields``)."""
    rtype, _, rid = ref.partition("/")
    doc = hub.records.read(rtype, rid) if hub.is_a(rtype, "Document") else None
    if doc is None:
        return {}
    fields = lib.package_fields   # noqa: F821
    defs = fields.definitions_of_document(hub, doc)
    return {k: d["by"] for k in keys if (d := fields.definition_of(defs, k))}


FILE_ANSWERS = {"dms.answers": answered_by}
FILE_FILL = {"dms.fill": {"fields": lambda *a: lib.templates.fields_told(*a), "fill": lambda *a: lib.templates.fill_told(*a)}}   # noqa: F821
PANELS = {"dms.fields-to-fill": {"of": "Document", "show": panel_fields_to_fill},
          "dms.left-blank": {"of": "Document", "show": lib.left_blank.panel_document},   # noqa: F821 - lib/left_blank.py
          "dms.left-blank-in-package": {"of": "DocumentPackage", "show": lib.left_blank.panel_package},   # noqa: F821
          "dms.page-watch": {"of": "WatchedPage", "show": panel_page_watch},
          **lib.scores.PANELS,   # noqa: F821 - lib/scores.py: a package's scores and suggestions
          **lib.openchanges.PANELS}   # noqa: F821 - lib/openchanges.py: the tracked changes still open in a file
TICKS = {"dms.watch-pages": {"every": 900, "run": tick_watch_pages, "name": "Page watch"}}


def act_training_overdue(engine, run, step, params, actor):
    """dms.training-overdue: a training record not read by its due date is overdue (the run's record, chosen by the
    morning's clock). The document's owner is told, or, when they are the one late or are not on duty, a document
    controller; the trainee is reminded. Both notices are about the training record, so they are done once it is read
    or withdrawn. Nothing when it was read or withdrawn since the clock chose it."""
    hub = engine.hub
    ref = _ref(params.get("training")) or str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        raise ValueError(f"dms.training-overdue: there is no training record {ref}")
    today = _today(engine).isoformat()
    if not hub.at_start(rec) or not rec.get("due_on") or str(rec["due_on"]) >= today:
        return {"overdue": False, "summary": "Not overdue: nothing to do."}
    hub.update_record(actor, ref, {**rec, "status": "overdue"}, run_id=run["id"])
    doc_ref = _ref(rec.get("document"))
    doc = (hub.records.read(*doc_ref.split("/", 1)) if "/" in doc_ref else None) or {}
    what = f"{rec.get('document_title') or doc_ref}, revision {_revision(rec)}"
    who = rec.get("trainee_name") or rec.get("trainee")
    trainee = str(rec.get("trainee") or "")
    named = [notices.named(doc_ref) if doc else str(rec.get("document_title") or doc_ref), f", revision {_revision(rec)}"]
    engine.alert(run, step, ["Training overdue: ", notices.who({"id": trainee, "name": who}), " has not read ", *named, f" (due {rec['due_on']})"],
                 assignee=str(doc.get("keeper") or "") or None, role="document-controller", besides=trainee or None,
                 about=ref)
    m = hub.db.members.get(trainee) if trainee else None
    if m and m.get("kind") == "person" and m.get("status") == "active" and engine.may_be_given(m, ref):  # still theirs to read, and open to them: reminded
        engine.alert(run, step, ["Overdue: read ", *named, f" and sign that you understood it (it was due {rec['due_on']})"],
                     assignee=trainee, about=ref)
    return {"overdue": True, "summary": f"{who} has not read {what}: overdue, and the document's owner was told."}


def act_open_training(engine, run, step, params, actor):
    """dms.open-training: the training record a person's signature on a document completes (dms-read-signed: the
    signature that started this run): theirs, still waiting, for the revision they signed. ``training`` is its
    reference, or "" when they were not asked to read that revision (anyone may sign that they read a document)."""
    hub = engine.hub
    root = hub.db.events.get(run.get("root_event")) or {}
    sig = hub.db.events.get(root["cause"]) if root.get("cause") is not None else None
    sg = ((sig or {}).get("data") or {}).get("signed") or {}
    if not sig or sig.get("action") != "record.signed" or sg.get("meaning") != READ:
        return {"training": "", "summary": "No signature that the document was read started this."}
    doc_ref = sg.get("record") or sig.get("subject")
    at = hub.db.record_versions.get(f"{doc_ref}@{sg.get('version')}")
    revision = _revision((at or {}).get("data") or {})
    for ref, rec in _trainings(hub, doc_ref):
        if not hub.marked(rec, "finished") and str(rec.get("trainee")) == sig["actor"] and _revision(rec) == revision:
            return {"training": ref, "summary": f"Their training record for revision {revision}: {ref}."}
    return {"training": "", "summary": f"They had no training record waiting for revision {revision}."}


# What a Document held before module 11, and what it holds now: its status words (it is a Page now, with a keeper)
STATUS_WORDS = {"in-review": "review", "approved": "released", "obsolete": "superseded"}


def upgrade_documents_to_pages(hub, actor):
    """Module 11: a controlled document is a Page. Each stored document's status is renamed (in-review is review,
    approved is released, obsolete is superseded) and its own ``owner`` member field is the page's ``keeper``; the
    document's workflow, now dms-document, takes it up where it is (the workflow it replaces, dms-review, had its
    runs stopped). Idempotent: a document already as the module has it is left alone. None until the Document type
    and the workflow are in force (the owner approves the changed definitions), then a batch of documents a call,
    in id order from where the last stopped."""
    doc = hub.record_type("Document")
    if doc is None or hub._active_workflow("dms-document") is None or not doc.lifecycle \
            or (doc.workflow or {}).get("id") != "dms-document" or doc.field("keeper") is None \
            or "released" not in set((doc.field("status") or {}).get("choices") or []):
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "Document")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}},
                               sort="_id", limit=hub.UPGRADE_BATCH, fields=["_id"])
    moved, taken = [], []
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        ref = row["_id"]
        rec = hub.records.read(*ref.split("/", 1)) or {}
        was, to = rec.get("status"), STATUS_WORDS.get(rec.get("status"), rec.get("status"))
        converted = was != to or "owner" in rec   # one an older version left; any other is as the module has it
        if converted:
            new = {k: v for k, v in rec.items() if k != "owner"}
            if rec.get("owner") and not rec.get("keeper"):
                new["keeper"] = rec["owner"]
            new["status"] = to
            why = "The dms module 11 made a document a page: its status words and its keeper changed"
            rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
            new = hub.records.update(rec["resourceType"], rec["id"], new)
            hub._write_version(rt, new, actor, None, comment=why)
            ev = hub.track.append(actor, "record.updated", ref, data={"changed": ["status", "keeper"], "comment": why})
            if was != to:
                hub.track.append(actor, "record.transitioned", ref, cause=ev, data={"from": was, "to": to, "comment": why})
            moved.append(f"{ref}: {to}")
        if converted and to in ("draft", "review", "released", "retiring") and not hub.db.runs.find_one(
                {"record": ref, "workflow_id": "dms-document", "status": "running"}):
            hub.engine.start(actor, "dms-document", record=ref, via_automation=True, on_create=True, at_state=to)
            taken.append(ref)
    return {"documents_moved": moved, "documents_taken_up": taken, "more": len(rows) == hub.UPGRADE_BATCH}


def check_folder_tree(record: dict, hub) -> list[str]:
    """dms.folder-tree, which versions of the document types before 119 named as a rule of every write: where a record that is
    kept in folders may be kept is Nova's own rule now (``Hub.place_problems``), so this holds."""
    return []


def check_folder_removable(record: dict, hub, member=None) -> list[str]:
    """dms.folder-removable, on the move that removes a folder: it holds nothing, and a template or a document package it is in
    is a draft (one in none is in nothing that was released). What was put aside in it (a folder removed, a draft discarded)
    counts as nothing; whatever else it holds, of any kind, is said by how many there are (``Hub.holds_words``)."""
    pkg = hub.package_of(record, hub.record_type_for_reading(record.get("resourceType") or "DocumentFolder"))
    if pkg is not None and pkg.hold != "editable":
        name, state = hub._package_name(pkg, member), schema.mid_sentence(pkg.rt.state_label(pkg.state))
        return [schema.Sentence(hub.package_lock_words(pkg, member) if pkg.hold in ("locked", "frozen") else
                                f"{name} is {state}: a folder is removed only while what it is in is a draft." if hub.package_told(pkg, member) else
                                f"A folder is removed only while {name} is a draft.")]
    held = hub.holds_words(f"{record['resourceType']}/{record['id']}") if record.get("id") else ""
    return [schema.Sentence(held)] if held else []


NOT_DISCARDED = "It was released once, so it is not discarded: drop this revision, or propose superseding the document instead."


def check_never_released(record: dict, hub, before=None) -> list[str]:
    """dms.never-released, on a document put aside (``discarded``): only a draft that was never released is. A document that
    was in force once, in any version of its history (or was ever numbered: its first approval numbers it), has its revision
    dropped, or is superseded, instead. A write of a document already discarded is not asked again."""
    if before and before.get("status") == record.get("status"):
        return []
    if record.get("revision") not in (None, "") or (before or {}).get("revision") not in (None, ""):
        return [NOT_DISCARDED]
    kind = record.get("resourceType") or "Document"   # the record's own type: a kind of document keeps its own history
    rt = hub.record_type_for_reading(kind)
    live = ((rt.lifecycle if rt is not None else None) or {}).get("in_use") or "released"
    if record.get("id") and hub.db.record_versions.find_one({"type": kind, "id": record["id"], "data.status": live},
                                                           fields=["version"]):
        return [NOT_DISCARDED]
    return []


def check_template_ready(record: dict, hub, before=None) -> list[str]:
    """dms.template-ready, on the move that sends a template for review: it holds something."""
    ref = f"{record.get('resourceType') or 'Template'}/{record['id']}" if record.get("id") else ""   # its own type: a kind of template is checked too
    if ref and not hub.package_contents(ref):
        return ["It holds nothing yet: add the folders and documents it is made of, then send it for review."]
    return []


CHECKS = {"dms.folder-tree": check_folder_tree, "dms.folder-removable": check_folder_removable, "dms.template-ready": check_template_ready,
          "dms.never-released": check_never_released, "dms.page-address": check_page_address,
          "dms.template-file": lib.template_check.check_template_file,   # noqa: F821 - lib/template_check.py: a .dotx, .xltx or .potx upload
          "dms.left-blank": lib.left_blank.check_file,   # noqa: F821 - lib/left_blank.py: a document left blank is not written in
          "dms.package-filled": lib.package_fields.check_package_filled}   # noqa: F821 - lib/package_fields.py: every field filled

def _file_gate(check, was):
    """A check of a document's file as a gate: asked of the document, or of every document a package or a template holds.
    ``was``: the document as it was when its file last had to hold, which the check compares with."""
    def gate(record: dict, settings: dict, hub, ref: str, record_type, reader: dict | None = None):
        below = [(r, hub.records.read(*r.split("/", 1)) or {}) for r in hub.package_contents(ref)] if record_type.package else []
        problems = []
        for r, rec in below or [(ref, record)]:
            rt = hub.record_type_for_reading(r.split("/", 1)[0])
            if rt is None or not rt.field("file"):
                continue
            found = check(rec, hub, before=was(hub, rt, r, rec) if r.split("/", 1)[1] else None)
            if found and below and not (reader and hub.may_know_of(reader, r)):   # one whoever moves may not open is not named
                found = [f"A document in {lib.package_fields.UNNAMED} does not pass this check."]   # noqa: F821
            problems += found
        return " ".join(dict.fromkeys(problems)) if problems else True
    return gate


def _as_released(hub, rt, ref: str, rec: dict) -> dict | None:
    """The document as it was last released: a file that has not changed since was taken then, and is not read again."""
    rtype, rid = ref.split("/", 1)
    live = (rt.lifecycle or {}).get("in_use") or "released"
    row = hub.db.record_versions.find_one({"type": rtype, "id": rid, "data.status": live}, sort=[("version", DESC)], fields=["data"])
    return row["data"] if row else None


def _as_marked(hub, rt, ref: str, rec: dict) -> dict | None:
    """The document as it was when the mark that leaves it blank was put on it; None when it has none."""
    rtype, rid = ref.split("/", 1)
    first = None
    for row in hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)], fields=["data"]):
        if not lib.left_blank.is_blank(row["data"]):   # noqa: F821
            break
        first = row["data"]
    return first


CHECKS = {"dms.folder-tree": check_folder_tree, "dms.folder-removable": check_folder_removable, "dms.template-ready": check_template_ready,
          "dms.never-released": check_never_released, "dms.page-address": check_page_address,
          "dms.template-file": lib.template_check.check_template_file,   # noqa: F821 - lib/template_check.py: a .dotx, .xltx or .potx upload
          "dms.left-blank": lib.left_blank.check_file,   # noqa: F821 - lib/left_blank.py: a document left blank is not written in
          "dms.package-filled": lib.package_fields.check_package_filled}   # noqa: F821 - lib/package_fields.py: every field filled

GATES = {**lib.openchanges.GATES,   # noqa: F821 - lib/openchanges.py: no approval while a change an agent made is open
         "dms.template-file": _file_gate(lib.template_check.check_template_file, _as_released),   # noqa: F821
         "dms.left-blank": _file_gate(lib.left_blank.check_file, _as_marked)}   # noqa: F821

SPACE_NAME = "Controlled documents"  # the space an upgrade finds or makes for documents that had no space


def upgrade_spaces(hub, actor):
    """dms-13-spaces: every document is kept in a space or a folder of one. A document not owned by one moves into the
    space named Controlled documents (made only when one is needed, or found by that name): one that sat under another page (a
    page of some other module, say) goes into a folder of that space named after the page, one folder for each such page (found by its name and
    kept in the space's top, so a second run makes none again); one that sat under nothing goes to the top of the space. A
    document already in a space or a folder is left alone. Written straight to the record, by Nova, to each document's History
    (a document in review is locked to people, not to this). None until the spaces and folders and the owner of a document are in
    force; then a batch of documents a call, in id order from where the last stopped."""
    doc, space, folder = hub.record_type("Document"), hub.record_type("Space"), hub.record_type("DocumentFolder")
    if doc is None or space is None or folder is None or not doc.owner:
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "Document")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}},
                               sort="_id", limit=hub.UPGRADE_BATCH, fields=["_id"])
    home: dict = {}   # the space and its top folders by name, found when the first document needs them

    def the_space() -> str:
        if "space" not in home:
            found = next((r for r in hub.records.search("Space", limit=None) if r.get("name") == SPACE_NAME), None)
            made = found or hub.create_record(actor, "Space", {
                **hub.space_defaults("Space"), "name": SPACE_NAME, "description": "Every controlled document that was kept before spaces."})
            home["space"] = f"Space/{made['id']}"
            home["made"] = [] if found else [home["space"]]
            home["folders"] = {r.get("title"): f"DocumentFolder/{r['id']}"
                               for r in hub.records.search("DocumentFolder", limit=None)
                               if _ref(r.get("owned_by")) == home["space"] and not _ref(r.get("parent"))}
        return home["space"]

    def the_folder(title: str) -> str:
        top = the_space()
        if title not in home["folders"]:
            made = hub.create_record(actor, "DocumentFolder", {"title": title, "owned_by": {"reference": top}})
            home["folders"][title] = f"DocumentFolder/{made['id']}"
            home["made"].append(home["folders"][title])
        return home["folders"][title]
    moved = []
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        ref = row["_id"]
        rec = hub.records.read(*ref.split("/", 1)) or {}
        was, up = dict(rec), _ref(rec.get("parent"))
        owner = _ref(rec.get("owned_by"))
        held = owner.split("/", 1)[0] if owner else ""
        if held and (hub.is_a(held, "Space") or hub.is_a(held, "DocumentFolder")) \
                and hub.records.read(*owner.split("/", 1)) is not None:
            continue
        above = hub.records.read(*up.split("/", 1)) if "/" in up else None
        if above is not None and hub.is_a(above["resourceType"], "DocumentFolder"):
            target = up
        elif above is not None:
            target = the_folder(str(hub.title(above) or "Pages")[:200])
        else:
            target = the_space()
        rec["owned_by"] = {"reference": target}
        if target.startswith("DocumentFolder/"):
            rec["parent"] = {"reference": target}
        else:
            rec.pop("parent", None)
        if rec == was:
            continue
        rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
        rec = hub.records.update(rec["resourceType"], rec["id"], rec)
        why = "The dms module 13 keeps every controlled document in a space or folder"
        hub._write_version(rt, rec, actor, None, comment=why)
        hub.track.append(actor, "record.updated", ref, data={"changed": ["owned_by", "parent"], "comment": why})
        moved.append(f"{ref}: {target}")
    return {"documents_moved": moved, "spaces_and_folders_made": home.get("made", []), "more": len(rows) == hub.UPGRADE_BATCH}


BODY_NOTE = "Text this document held before documents lost their body:"
BODY_MARK = "dms-57-body-to-comment"   # on each comment the upgrade posts: what marks a document as done


def upgrade_body_to_comment(hub, actor):
    """dms-57-body-to-comment: a document no longer has a body. Text one held stays in its stored record, untouched (a strict
    type keeps a key its record already held, core 1.46), and is shown once as a comment by Nova that begins with
    ``BODY_NOTE`` and carries ``upgrade`` = ``BODY_MARK`` (so a second run posts none). No new version is written, so a
    released document's digest and its signatures stay current. A comment is read by everyone who reads the document, so for a
    document being revised the text is the version in force's, never the draft's (the draft's stays in the record, which only
    those who see the draft are given). Text written after its author read words from outside (the record's ``kept`` mark) is
    marked so on the comment. A body over a comment's length is split over several comments in order; only the first carries
    the note. None until the Document type is in force; then a batch of documents a call, in id order from where the last
    stopped."""
    if hub.record_type("Document") is None:
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "Document")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}},
                               sort="_id", limit=hub.UPGRADE_BATCH, fields=["_id"])
    posted = []
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        ref = row["_id"]
        rec = hub.records.read(*ref.split("/", 1)) or {}
        rt = hub.record_type(rec.get("resourceType") or "")
        in_force = hub._in_force_row(rt, rec) if rt is not None else None
        text = (in_force["data"] if in_force else rec).get("body")
        if not isinstance(text, str) or not text.strip():
            continue
        if any(c.get("upgrade") == BODY_MARK for c in hub.db.live_comments.find({"ref": ref})):
            continue
        outside = bool(((rec.get("meta") or {}).get("kept") or {}).get("outside"))
        text, first = text.strip(), True
        while text:
            head = (BODY_NOTE + "\n\n") if first else ""
            chunk, text = text[:4900 - len(head)], text[4900 - len(head):]
            cid = newid.new("c-")
            with hub.db:
                seq = hub.track.append(actor, "comment.added", ref, data={"comment": cid, "on": "page"})
                hub.db.live_comments.insert({
                    "_id": cid, "id": cid, "ref": ref, "field": "", "file": "", "quote": "", "before": "", "after": "",
                    "body": head + chunk, "by": actor["id"], "agent": False, "at": utcnow(), "replies": [],
                    "resolved": False, "mentions": [], "seq": seq, "upgrade": BODY_MARK,
                    **({"outside": True} if outside else {})})
            first = False
        posted.append(ref)
    return {"documents_with_a_comment": posted, "more": len(rows) == hub.UPGRADE_BATCH}


def upgrade_fields_from_file(hub, actor):
    """dms-71-fields-from-file: a document's file is the one source of its fields. Takes off stored documents the two
    copies older versions kept: ``to_fill`` (a note no signature covers) from every one, and ``prefilled`` from drafts. A
    document past draft keeps its ``prefilled``, which its signatures cover; nothing reads it. No new version is written.
    None until the Document type in force has dropped both fields; then a batch of documents a call."""
    rt = hub.record_type("Document")
    if rt is None or rt.field("to_fill") is not None or rt.field("prefilled") is not None:
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "Document")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}},
                               sort="_id", limit=hub.UPGRADE_BATCH, fields=["_id", "data"])
    cleared = 0
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        gone = ["to_fill"] + (["prefilled"] if row["data"].get("status") == "draft" else [])
        if gone := [k for k in gone if k in row["data"]]:
            hub.db.records.update({"_id": row["_id"]}, {"$unset": {f"data.{k}": "" for k in gone}})
            cleared += 1
    return {"documents_cleared": cleared, "more": len(rows) == hub.UPGRADE_BATCH}


UPGRADES = {"dms-documents-are-pages": upgrade_documents_to_pages, "dms-13-spaces": upgrade_spaces,
            "dms-57-body-to-comment": upgrade_body_to_comment, "dms-71-fields-from-file": upgrade_fields_from_file,
            **lib.scores.UPGRADES}   # noqa: F821 - a package's score, in fields (lib/scores.py)

ACTIONS = {"dms.fill-document": lib.templates.act_fill_document,   # noqa: F821 - named here too, so that UNREAD can be read without running
           "dms.ask-trainees": act_ask_trainees, "dms.withdraw-training": act_withdraw_training,
           "dms.training-overdue": act_training_overdue, "dms.open-training": act_open_training,
           "dms.publish": act_publish, "dms.release-package": act_release_package, "dms.withdraw-package": act_withdraw_package,
           "dms.notify": act_notify, "dms.close-dropped": act_close_dropped,
           "dms.start-score": lib.scores.act_start_score, "dms.save-score": lib.scores.act_save_score,   # noqa: F821
           "dms.write-words": lib.words.act_write_words,   # noqa: F821 - words into a document's own Word file (lib/words.py)
           "dms.write-table": lib.tables.act_write_table,   # noqa: F821 - a record's table into its own Word file (lib/tables.py)
           "dms.save-changes": lib.suggestion_changes.act_save_changes}   # noqa: F821 - named here too, for UNREAD
ACTIONS.update(lib.templates.ACTIONS)   # noqa: F821 - templates: filling a released Word template (lib/templates.py, run first)
ACTIONS.update(lib.folders.ACTIONS)   # noqa: F821 - folders: a template used, a template made from a folder (lib/folders.py)
ACTIONS.update(lib.package_fields.ACTIONS)   # noqa: F821 - a package's fields: what is left, filled from values (lib/package_fields.py)
ACTIONS.update(lib.field_definitions.ACTIONS)   # noqa: F821 - a template's field list refreshed from its documents (lib/field_definitions.py)
ACTIONS.update(lib.left_blank.ACTIONS)   # noqa: F821 - a document of a package intentionally left blank (lib/left_blank.py)
ACTIONS.update(lib.suggestion_changes.ACTIONS)   # noqa: F821 - a package's suggestions acted on (lib/suggestion_changes.py)
GUARDS = dict(lib.templates.GUARDS)   # noqa: F821
GUARDS.update(lib.left_blank.GUARDS)   # noqa: F821
GUARDS.update(lib.folders.GUARDS)   # noqa: F821
STANDINS = dict(lib.templates.STANDINS)   # noqa: F821
OFFERS = {**lib.templates.OFFERS, **lib.folders.OFFERS}   # noqa: F821 - which records an action's parameter offers
ACTION_CHECKS = lib.templates.ACTION_CHECKS   # noqa: F821 - what a proposed step would be refused for
ACTION_SAID = {**lib.templates.ACTION_SAID, **lib.suggestion_changes.ACTION_SAID}   # noqa: F821 - what a step does, in words


# What an action's params are, as a literal (read with ``ast`` where the code is not run; the shape docs/plans/actions-editor.md
# gives: field specs of nova/fields.py). Only the actions that take params from a workflow's edge are declared here.
# what may write an agent's words before anybody has read them (nova/web_access.py): only what an action that changes nothing worked out
# providers whose words an agent that read outside words may have written (nova/web_access.py): the work that reads them goes to a person
OUTSIDE = {"dms-scoring": "the documents of one package, which an agent that read the web may have written, and what is asked of them",
           "dms-changes": "what a reviewer agent suggested, and the words an agent wrote in the package's documents, either of which may come from the web"}
UNREAD = {"dms.save-changes": {
    "params": ["changes", "done", "agent", "by_kind", "outside"],
    "words": "writes again, from an agent's answer and before anybody has read it, words an agent wrote in the package's draft documents and no "
             "person has edited since; each such document then says that nobody has read it, and what was done about each suggestion is kept on "
             "the package",
    "into": {"Document": ["file"], "DocumentPackage": ["assessment", "score", "score_about", "score_by_criterion", "score_passages",
                                                       "score_not_read", "suggestions"]}},
          "dms.fill-document": {
    "params": ["document", "documents", "next_part", "values", "figures", "notes", "table_rows", "sources", "mark", "said", "by", "left_blank"],
    "words": "writes what an action that changes nothing worked out from the agent's answer into draft documents' own files, each of which then "
             "says that nobody has read it",
    "through": {"into": {"Document": ["file", "left_blank", "blank_because"]}, "target": ["document", "documents"], "answered_by": "by",
                "keeps": ["document", "reference", "documents", "more", "left_blank", "rows", "noted", "for_a_person"]}},
          "dms.write-words": {
    "params": ["document", "how", "template_named", "title", "heading", "values", "places", "words", "into", "keep_as", "known_in"],
    "words": "writes what an action that changes nothing worked out from the agent's answer into a draft document's own Word file, or into a "
             "file field of the record the work is about that only a workflow writes, which then says that nobody has read it; an address the "
             "agent did not open is taken out first",
    "through": {"into": {"Document": ["file"]}, "target": ["document"], "own_fields": {"into": "instead", "keep_as": "beside"},
                "known": "known_in",
                "keeps": ["document", "reference", "already", "addresses_removed", "links_removed"]}},
          "dms.save-score": {
    "params": ["score", "why", "passages", "suggestions", "about", "agent", "by_kind", "outside"],
    "words": "saves an agent's score of the package its run is about, and its suggestions, on the package, labelled as an agent's estimate and "
             "as words nobody has read, every quoted passage that is not in its document and every suggestion whose place is not there left out; "
             "it changes no document and stops nothing",
    "into": {"DocumentPackage": ["assessment", "score", "score_about", "score_by_criterion", "score_passages", "score_not_read",
                                 "suggestions"]}}}

# What each action gives back, as a literal too: an organization's own version of one gives back each of these (nova/replaced.py).
ACTION_OUTPUT = {
    "dms.ask-trainees": [{"name": "asked", "type": "list"}, {"name": "withdrawn", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.withdraw-training": [{"name": "withdrawn", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.close-dropped": [{"name": "withdrawn", "type": "number"}, {"name": "paused", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.notify": [{"name": "told", "type": "list"}, {"name": "summary", "type": "text"}],
    "dms.training-overdue": [{"name": "overdue", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "dms.open-training": [{"name": "training", "type": "string"}, {"name": "summary", "type": "text"}],
    "dms.release-package": [{"name": "released", "type": "list"}, {"name": "asked", "type": "list"}, {"name": "left_blank", "type": "list"},
                            {"name": "summary", "type": "text"}],
    "dms.withdraw-package": [{"name": "withdrawn", "type": "boolean"}, {"name": "package", "type": "string"}, {"name": "stopped", "type": "list"},
                             {"name": "summary", "type": "text"}],
    "dms.leave-blank": [{"name": "document", "type": "string"}, {"name": "summary", "type": "text"}],
    "dms.needed-after-all": [{"name": "document", "type": "string"}, {"name": "summary", "type": "text"}],
    "dms.template-definitions": [{"name": "reference", "type": "string"}, {"name": "summary", "type": "text"}, {"name": "fields", "type": "number"},
                                 {"name": "added", "type": "number"}, {"name": "undefined", "type": "number"}, {"name": "unused", "type": "number"},
                                 {"name": "conflicts", "type": "number"}, {"name": "changed", "type": "boolean"}],
    "dms.publish": [{"name": "reference", "type": "string"}, {"name": "unchanged", "type": "boolean"}],
    "dms.start-score": [{"name": "next", "type": "string"}, {"name": "summary", "type": "text"}],
    "dms.save-score": [{"name": "next", "type": "string"}, {"name": "summary", "type": "text"}],
    "dms.save-changes": [{"name": "changed", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.leave-suggestions": [{"name": "placed", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.fill-template": [{"name": "reference", "type": "string"}, {"name": "id", "type": "string"}, {"name": "blob", "type": "string"},
        {"name": "left", "type": "list"}, {"name": "summary", "type": "text"}],
    "dms.fill-document": [{"name": "document", "type": "string"}, {"name": "reference", "type": "string"},
        {"name": "blob", "type": "string"}, {"name": "documents", "type": "list"}, {"name": "filled", "type": "list"},
        {"name": "marked", "type": "list"}, {"name": "left", "type": "json"}, {"name": "left_blank", "type": "boolean"},
        {"name": "rows", "type": "number"}, {"name": "noted", "type": "number"}, {"name": "unplaced", "type": "text"},
        {"name": "rows_left", "type": "text"}, {"name": "more", "type": "boolean"}, {"name": "person", "type": "list"},
        {"name": "for_a_person", "type": "number"},
        {"name": "checked", "type": "boolean"}, {"name": "errors", "type": "list"}, {"name": "summary", "type": "text"}],
    "dms.fill-package": [{"name": "package", "type": "string"}, {"name": "documents", "type": "json"},
        {"name": "filled", "type": "number"}, {"name": "marked", "type": "number"}, {"name": "noted", "type": "number"},
        {"name": "unplaced", "type": "json"}, {"name": "summary", "type": "text"}],
    "dms.package-fields": [{"name": "package", "type": "string"}, {"name": "documents", "type": "json"},
        {"name": "next", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "dms.template-fields": [{"name": "fields", "type": "json"}, {"name": "form", "type": "json"}, {"name": "skipped", "type": "list"},
        {"name": "text", "type": "text"}, {"name": "summary", "type": "text"}],
    "dms.document-fields": [{"name": "fields", "type": "json"}, {"name": "form", "type": "json"}, {"name": "skipped", "type": "list"},
        {"name": "text", "type": "text"}, {"name": "figures", "type": "json"}, {"name": "summary", "type": "text"}],
    "dms.write-words": [{"name": "document", "type": "string"}, {"name": "reference", "type": "string"},
        {"name": "already", "type": "boolean"}, {"name": "addresses_removed", "type": "number"},
        {"name": "links_removed", "type": "number"}, {"name": "summary", "type": "text"}],
    "dms.write-table": [{"name": "written", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "dms.make-package": [{"name": "package", "type": "string"}, {"name": "reference", "type": "string"},
        {"name": "made", "type": "boolean"}, {"name": "gaps", "type": "list"}, {"name": "summary", "type": "text"}],
    "dms.use-template": [{"name": "reference", "type": "string"}, {"name": "package", "type": "string"}, {"name": "made", "type": "list"},
        {"name": "to_fill", "type": "list"}, {"name": "gaps", "type": "list"}, {"name": "folders", "type": "number"},
        {"name": "documents", "type": "number"}, {"name": "found", "type": "number"}, {"name": "revision", "type": "number"},
        {"name": "filled", "type": "number"}, {"name": "facts", "type": "number"}, {"name": "headings", "type": "list"},
        {"name": "problem", "type": "text"}, {"name": "summary", "type": "text"}],
    "dms.template-from-folder": [{"name": "reference", "type": "string"}, {"name": "template", "type": "string"},
        {"name": "made", "type": "list"}, {"name": "gaps", "type": "list"}, {"name": "folders", "type": "number"},
        {"name": "documents", "type": "number"}, {"name": "found", "type": "number"}, {"name": "summary", "type": "text"}],
}

ACTION_PARAMS = {
    "dms.save-changes": [
        {"name": "changes", "label": "Changes", "type": "json", "help": "lines: document | field | the whole new words of the field"},
        {"name": "done", "label": "What was done", "type": "json", "help": "lines: suggestion's number | done or left | what was changed, or why not"},
        {"name": "agent", "label": "Changed by", "type": "string", "help": "{{<step>.by_name}}"},
        {"name": "by_kind", "label": "Changed by (kind)", "type": "string", "help": "{{<step>.by_kind}}"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}"},
    ],
    "dms.leave-suggestions": [],
    "dms.start-score": [
        {"name": "title", "label": "Round", "type": "string", "help": "what the round is called"},
        {"name": "criteria", "label": "Criteria", "type": "json", "help": "[{name, asks, weight}], at most 50, scored one at a time"},
        {"name": "checks", "label": "Checks", "type": "json", "help": "[{id, title, asks}], at most 50, made one at a time after the criteria"},
        {"name": "said", "label": "Whose weights", "type": "string"},
        {"name": "note", "label": "Why there is no score", "type": "text", "help": "with no criteria and no checks, said on the package"},
    ],
    "dms.save-score": [
        {"name": "score", "label": "Score", "type": "json", "help": "a whole number from 1 to 5, {{<step>.score}}; a check has none"},
        {"name": "why", "label": "Why", "type": "text", "help": "{{<step>.why}}"},
        {"name": "passages", "label": "Passages", "type": "json", "help": "lines: document | heading | the words quoted"},
        {"name": "suggestions", "label": "Suggestions", "type": "json", "help": "lines: document | heading or field | wrong or better | level, some or none | agent or person | what to change"},
        {"name": "about", "label": "What was answered", "type": "string", "help": "the criterion's name or the check's id; an answer to anything but what is next is refused"},
        {"name": "agent", "label": "Scored by", "type": "string", "help": "{{<step>.by_name}}"},
        {"name": "by_kind", "label": "Scored by (kind)", "type": "string", "help": "{{<step>.by_kind}}"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}"},
    ],
    "dms.notify": [
        {"name": "to", "label": "Who is told", "type": "json", "required": True,
         "help": "keeper (the document's keeper, or whoever wrote this revision), readers (whoever it asks to read it, or has read it), "
                 "or a member's id; one or a list"},
        {"name": "text", "label": "What it says", "type": "text", "required": True,
         "help": "the notice's words; {{record.title}}, {{<step>.comment}} and {{<step>.by_name}} (the person's name) are filled in; {{<step>.by}} is their id"},
        {"name": "by", "label": "Not told", "type": "string",
         "help": "the member who did what it tells of (their id, {{<step>.by}}), who is left out"},
        {"name": "document", "label": "Document", "type": "record", "of": "Document",
         "help": "the run's record when not given"},
    ],
    "dms.ask-trainees": [
        {"name": "document", "label": "Document", "type": "record", "of": "Document",
         "help": "the document whose revision in force is asked of its readers; this record when it is a document; none and no document run: every document in force that names anyone"},
        {"name": "days", "label": "Days to read it", "type": "number",
         "help": "a whole number of days a person has to read a revision, unless the document says otherwise (30 when not given)"},
    ],
    "dms.withdraw-training": [
        {"name": "document", "label": "Document", "type": "record", "of": "Document",
         "help": "the document whose waiting training records are withdrawn; this record when not given; one already read is kept"},
        {"name": "reason", "label": "Why", "type": "text",
         "help": "written on each training record withdrawn (the document is no longer in force when not given)"},
    ],
    "dms.training-overdue": [
        {"name": "training", "label": "Training record", "type": "record", "of": "TrainingRecord",
         "help": "the training record to mark overdue; this record when not given; one read, withdrawn or not yet due is left as it is"},
    ],
    "dms.close-dropped": [],   # reads no parameter: the run's record says which document's revision was dropped
    "dms.open-training": [],   # reads no parameter: it finds the training record from the signature that started the run
    "dms.publish": [
        {"name": "ref", "label": "Document", "type": "record", "of": "Document",
         "help": "this record when not given"},
        {"name": "set", "label": "What it writes", "type": "json", "required": True,
         "help": "each field and its value, as record.update takes them; review_by is left out for a document of a template, "
                 "or one left blank: nobody reads it as a document in force"},
    ],
    "dms.release-package": [
        {"name": "package", "label": "Package", "type": "record", "of": "DocumentPackage",
         "help": "the package whose documents are released; this record when not given"},
        {"name": "days", "label": "Days to read it", "type": "number",
         "help": "a whole number of days a person has to read each document released, unless it says otherwise (30 when not given)"},
    ],
    "dms.template-fields": [
        {"name": "template", "label": "Template", "type": "record", "of": "Document", "offer": "dms.fillable",
         "help": "the released template whose fields and words are read; this record when not given"},
    ],
    "dms.document-fields": [
        {"name": "document", "label": "Document", "type": "record", "of": "Document", "offer": "dms.with-fields",
         "help": "the draft whose own fields and words are read; this record when not given"},
    ],
    "dms.template-definitions": [
        {"name": "template", "label": "Template", "type": "record", "of": "Template",
         "help": "the draft template whose field list is brought in step with its documents; this record when not given; one that is not a draft is refused"},
    ],
    "dms.fill-template": [
        {"name": "template", "label": "Template", "type": "record", "of": "Document", "offer": "dms.fillable", "named_by": "template_named",
         "help": "the released template that is filled; this record when not given"},
        {"name": "template_named", "label": "Or the template of this name in the space", "type": "string",
         "help": "instead of a template: the one released template with exactly this title kept in the space the run is in, in any folder of it; the step fails when there is none or more than one"},
        {"name": "makes", "label": "What is made", "type": "string",
         "help": "the type of record the filled document is made as, a kind of Document; empty: the template's own kind"},
        {"name": "title", "label": "Title of the new document", "type": "string", "required": True,
         "help": "the new draft document's title; the step is refused without one"},
        {"name": "keeper", "label": "Owner", "type": "member",
         "help": "the member who keeps the new draft, such as {{run.started_by}}"},
        {"name": "values", "label": "Values", "type": "rows", "one": "a value", "key": "field", "value": "words", "fields_of": "template",
         "columns": [{"name": "field", "label": "Field", "type": "string", "required": True},
                     {"name": "words", "label": "Words", "type": "text"}],
         "help": "the whole table may be a step's answer, the text of an object by field included ({{sum.values}}). Every field needs a value unless Leave the other fields for later is ticked; a blank value leaves its field showing the template's prompt. **Two asterisks** make words bold in a value typed here or in one that is only a quote of a task's answer; any other value keeps them."},
        {"name": "rest_later", "label": "Leave the other fields for later", "type": "boolean", "tick": True,
         "help": "a field with no value keeps the template's prompt, to be filled in the new document; it does not apply to an Answer"},
        {"name": "answer", "label": "Answer", "type": "string",
         "help": "instead of values: {{step}}, the answer of a task that asked each of the template's fields on its own"},
        {"name": "figures", "label": "Figures", "type": "rows", "one": "a figure", "key": "field", "fields_of": "template",
         "columns": [{"name": "field", "label": "Put after the field", "type": "string", "required": True, "takes": "figure"},
                     {"name": "kind", "label": "Kind", "type": "choice", "required": True, "choices": ["dot", "chart", "svg"],
                      "labels": {"dot": "a diagram (Graphviz)", "chart": "a bar, line or Gantt chart", "svg": "an SVG drawing"}},
                     {"name": "source", "label": "What it is drawn from", "type": "text", "required": True},
                     {"name": "caption", "label": "Caption", "type": "string"}],
         "help": "drawn and put just after a text field of a Word file, with a numbered caption"},
        {"name": "record", "label": "Record it is for", "type": "record", "of": "*",
         "help": "the record the new document is made for; the step does not read it, so it only keeps what the workflow says"},
    ],
    "dms.use-template": [
        {"name": "template", "label": "Template", "type": "record", "of": "Template", "offer": "dms.released",
         "help": "the released template the documents are made from; this record when not given"},
        {"name": "into", "label": "Make the documents in this package", "type": "record", "of": "DocumentPackage",
         "help": "the package the run is about ({{run.record}}): its documents are made in it and no new package is made"},
        {"name": "key_field", "label": "Field for the package's key", "type": "string",
         "help": "with into: the tag of a field of the documents that takes the package's own key"},
        {"name": "key_said", "label": "What the history calls that key", "type": "string",
         "help": "with key_field: the words after Filled from, such as the request's own key; none: the package's own key"},
        {"name": "where", "label": "Where it is kept", "type": "record", "of": ["Space", "DocumentFolder"],
         "help": "the space or folder the new package is kept in; needed unless into is given"},
        {"name": "title", "label": "Title of the package", "type": "string",
         "help": "the new package's title; needed unless into is given"},
        {"name": "keeper", "label": "Owner", "type": "member",
         "help": "the member who holds the package; none: the one who started the run"},
        {"name": "kind", "label": "Kind of package", "type": "string",
         "help": "the type the package is made as: a kind of Document package the organization defines; none: a document package. A kind of Template makes a new draft template as a copy, with nothing filled in it"},
        {"name": "values", "label": "Values the record already knows", "type": "object",
         "help": "an object keyed by a field's tag (Word) or fill_ name (Excel), written into each document of the new package where that field is still unfilled"},
        {"name": "values_from", "label": "Where the values came from", "type": "string",
         "help": "the key of the document the values come from, such as DOC-12: kept in the history of each document filled, and said by the fill-in form beside a field while it holds those words"},
        {"name": "fields", "label": "Fields of the package", "type": "object",
         "help": "an object keyed by the new package's own field names, with the value each holds from the start"},
        {"name": "every_field_required", "label": "Every field required", "type": "boolean",
         "help": "the package is not sent for review, approved or released while any field of its documents is empty"},
        {"name": "no_task", "label": "No task for its owner", "type": "boolean",
         "help": "the package gives its owner no task of its own to prepare it"},
        {"name": "limits", "label": "Limits", "type": "object",
         "help": "what the package's documents may not go over: fields {tag: most words}, sections {heading: most words}, pages {document title: most pages}, format {font, size, size_max, margins_in}"},
    ],
    "dms.template-from-folder": [
        {"name": "folder", "label": "Folder", "type": "record", "of": "DocumentFolder",
         "help": "the folder the template is made from; this record when not given; it is left as it was"},
        {"name": "where", "label": "Where it is kept", "type": "record", "of": ["Space", "DocumentFolder"], "required": True,
         "help": "the space or folder the new template is kept in, outside the folder it is made from"},
        {"name": "title", "label": "Title of the template", "type": "string", "required": True,
         "help": "the new template's title; the step is refused without one"},
        {"name": "keeper", "label": "Owner", "type": "member",
         "help": "the member who keeps the template and its documents (the one who runs the step when not given)"},
    ],
    "dms.make-package": [
        {"name": "template", "label": "Template", "type": "record", "of": "Template", "offer": "dms.released", "by_name": True, "required": True,
         "help": "the template a package is made from"},
        {"name": "into", "label": "Where it is kept", "type": "record", "of": ["Space", "DocumentFolder"], "by_name": True, "required": True,
         "help": "a space or folder; a path such as Quality manual/Procedures (the space, then folders) may be written by hand"},
        {"name": "make_folders", "label": "Make the folders of the path", "type": "boolean",
         "help": "make a folder of the path that is not there (never the space); without it the package is not made and the note says why"},
        {"name": "keeper", "label": "Owner", "type": "member",
         "help": "a member, or {{record.<field>}} naming one; a list is tried in order, the first active member is its owner. None: the one who started the run"},
        {"name": "title", "label": "Title of the package", "type": "string",
         "help": "defaults to the record's title (what its page is called); or {{record.<field>}} and words around it"},
        {"name": "link", "label": "Record field for the package", "type": "string",
         "help": "the run's record's reference field the package is written to; a record that already names one is left as it is"},
        {"name": "note", "label": "Record field for the note", "type": "string",
         "help": "the run's record's text field that says 'No document package was made: <why>' (or what the making left out); empty when all went well"},
        {"name": "values", "label": "Values the record already knows", "type": "object",
         "help": "an object keyed by a field's tag (Word) or fill_ name (Excel), with the words to write into each document of a new package where that field is still unfilled; {{record.<field>}} in each value"},
        {"name": "fields", "label": "Fields of the package", "type": "object",
         "help": "an object keyed by the new package's own field names (a kind of package the organization defines may have some), with the value each holds from the start; {{record.<field>}} in each value; a field the kind has not is refused"},
        {"name": "values_from", "label": "Where the values came from", "type": "string",
         "help": "said by the fill-in form beside each field Nova filled, as 'Filled from DOC-12': a short name of the record; or {{record.<field>}}"},
        {"name": "no_task", "label": "No task for its owner", "type": "boolean",
         "help": "the package gives its owner no task of its own to prepare it (the record that made it has the work); one that is returned to its owner gives one again"},
        {"name": "kind", "label": "Kind of package", "type": "string",
         "help": "the type the package is made as: a kind of Document package the organization defines (one whose moves only its workflow makes, for instance); none: a document package"},
        {"name": "every_field_required", "label": "Every field required", "type": "boolean",
         "help": "the package is not sent for review, approved or released while any field of its documents is empty, still shows the template's guidance, or is marked {REQUIRES INPUT}"},
        {"name": "limits", "label": "Limits", "type": "object",
         "help": "what the package's documents may not go over, each part optional: fields {tag: most words}, sections {heading: most words} (the words under a heading of a Word document), pages {document title: most pages}, format {font, size (points, the smallest), size_max (points, the largest), margins_in}; the package is not sent for review, approved or released while one is over"},
    ],
    "dms.package-fields": [
        {"name": "package", "label": "Package", "type": "record", "of": "DocumentPackage",
         "help": "the package whose unfilled fields are listed; this record when not given"},
    ],
    "dms.fill-package": [
        {"name": "package", "label": "Package", "type": "record", "of": "DocumentPackage",
         "help": "the package whose draft documents are filled; this record when not given"},
        {"name": "values", "label": "Values", "type": "object",
         "help": "an object keyed by each field's tag (Word) or fill_ name (Excel); a field already filled is never written over"},
        {"name": "mark", "label": "Mark what is left", "type": "boolean",
         "help": "each field still unfilled after holds {REQUIRES INPUT} in red, for a person to write"},
        {"name": "said", "label": "Said in each document's history", "type": "string",
         "help": "what leads the list of fields filled, such as 'Filled by the analyst agent'"},
    ],
    "dms.leave-blank": [
        {"name": "reason", "label": "Why", "type": "text", "required": True,
         "help": "why the run's document is left blank, in one or two sentences; or {{input.<field>}}"},
    ],
    "dms.needed-after-all": [],   # reads no parameter: it takes the mark off the run's own document
    "dms.withdraw-package": [
        {"name": "package", "label": "Package", "type": "record", "of": "DocumentPackage", "required": True,
         "help": "the package to withdraw; none is said, not failed"},
        {"name": "reason", "label": "Why", "type": "text",
         "help": "written on the package as why it was withdrawn; or {{<step>.<field>}}"},
    ],
    "dms.write-table": [
        {"name": "file", "label": "File field", "type": "string", "help": "the record's field that holds its Word file (file when not given)"},
        {"name": "field", "label": "Table field", "type": "string", "required": True, "help": "the record's table field whose rows are written"},
        {"name": "columns", "label": "Columns", "type": "json", "required": True,
         "help": "a list, one object for each column, in order: label (the column's head), field (the row's field it shows), and optionally "
                 "link (the row's field holding an address, which makes the words a link), group (a drop-down of the active people in "
                 "it), none (the words of its empty choice, Not assigned when not given) and weight (its relative width). Called again, only "
                 "the columns listed are updated"},
        {"name": "key", "label": "Key field", "type": "string",
         "help": "the row's field that names it (the first column's): a row is found again by it, so the table is updated in place"},
        {"name": "key_extra", "label": "Field that tells alike keys apart", "type": "string",
         "help": "a row whose key another row has too is named <this field>/<key>"},
        {"name": "place", "label": "Place", "type": "string", "help": "the tag of the template's field on a line of its own that takes the table"},
        {"name": "heading", "label": "Heading", "type": "string",
         "help": "when the file has no such place, the table goes at its end under this heading (the table field's label when not given)"},
        {"name": "size", "label": "Text size", "type": "number", "help": "in points (9 when not given)"},
        {"name": "make", "label": "Make the table", "type": "boolean", "help": "false: only update a table that is there, never make one"},
    ],
    "dms.write-words": [
        {"name": "document", "label": "Document", "type": "record", "of": "Document",
         "help": "the draft whose own Word file is written; this record when not given"},
        {"name": "how", "label": "How", "type": "choice", "choices": ["anew", "append", "after-note", "fill", "note"],
         "labels": {"anew": "make the file again", "append": "add a part at the end", "after-note": "add a part after the note",
                    "fill": "fill its unfilled fields", "note": "replace the words of its note"},
         "help": "anew when not given; after-note, fill and note take a person's words only"},
        {"name": "template_named", "label": "Template of this name in the space", "type": "string",
         "help": "anew: the file is made from the one released template with exactly this title in the space; none there: from the words alone"},
        {"name": "values", "label": "Values", "type": "object", "help": "with a template (anew) or the file there is (fill): {tag: words} for its fill-in fields"},
        {"name": "places", "label": "Longer texts", "type": "object",
         "help": "with a template: {tag: text} for its places, which take headings, paragraphs and tables"},
        {"name": "words", "label": "Words", "type": "text",
         "help": "what is written with no template (anew), under the heading (append, after-note), or as the note (note)"},
        {"name": "heading", "label": "Heading of the part", "type": "string",
         "help": "append and after-note: nothing is written when a part with this heading is there already"},
        {"name": "title", "label": "Title of the file", "type": "string", "help": "the record's title when not given"},
        {"name": "into", "label": "Into a file field of this record", "type": "string",
         "help": "with through: the name of a file field only a workflow writes, which gets the Word file instead of a document"},
        {"name": "keep_as", "label": "Keep the words in", "type": "string",
         "help": "with through: the name of a file field of this record only a workflow writes, which keeps the same words as Markdown"},
        {"name": "known_in", "label": "Addresses also count as opened in", "type": "string",
         "help": "the name of a file field of this record that only a workflow writes: an address standing in that file stays in the words"},
    ],
    "dms.fill-document": [
        {"name": "document", "label": "Document", "type": "record", "of": "Document", "offer": "dms.with-fields",
         "help": "the draft whose own Word file is filled; this record when not given"},
        {"name": "documents", "label": "Several documents", "type": "list",
         "help": "instead of document: drafts filled alike in one write, all or none, one on a line"},
        {"name": "values", "label": "Values", "type": "rows", "one": "a value", "key": "field", "value": "words", "fields_of": "document", "made_from": "template",
         "columns": [{"name": "field", "label": "Field", "type": "string", "required": True},
                     {"name": "words", "label": "Words", "type": "text"}],
         "help": "what is written into each field; one left out stays as it is. The whole table may be a step's answer, the text of an object by field included. **Two asterisks** make words bold in a value typed here or in one that is only a quote of a task's answer; any other value keeps them."},
        {"name": "answer", "label": "Answer", "type": "string",
         "help": "instead of values: {{step}}, the answer of a task that asked each of the document's fields on its own (fields_from: fields.form of dms.document-fields)"},
        {"name": "figures", "label": "Figures", "type": "rows", "one": "a figure", "key": "field", "fields_of": "document", "made_from": "template",
         "columns": [{"name": "field", "label": "Put after the field", "type": "string", "required": True, "takes": "figure"},
                     {"name": "kind", "label": "Kind", "type": "choice", "required": True, "choices": ["dot", "chart", "svg"],
                      "labels": {"dot": "a diagram (Graphviz)", "chart": "a bar, line or Gantt chart", "svg": "an SVG drawing"}},
                     {"name": "source", "label": "What it is drawn from", "type": "text", "required": True},
                     {"name": "caption", "label": "Caption", "type": "string"}],
         "help": "drawn and put just after a text field of a Word file, with a numbered caption"},
        {"name": "next_part", "label": "Fill the package's next part", "type": "boolean",
         "help": "the run's record is a package: the document and fields are the next ones left for a filler, and values for other fields wait their turn"},
        {"name": "mark", "label": "Mark what is left", "type": "boolean",
         "help": "each of those fields still unfilled after holds {REQUIRES INPUT} in red, for a person to write"},
        {"name": "notes", "label": "Comments at fields", "type": "rows", "one": "a comment", "key": "field", "fields_of": "document", "made_from": "template",
         "columns": [{"name": "field", "label": "At the field", "type": "string", "required": True},
                     {"name": "words", "label": "Words", "type": "text", "required": True},
                     {"name": "when", "label": "Leave it", "type": "choice", "choices": ["always", "refused", "unanswered", "written"],
                      "labels": {"always": "always", "refused": "if the document refuses the value",
                                 "unanswered": "if left unanswered with no other comment", "written": "if the value is written"}}],
         "help": "left in the file as comments, by whoever answered"},
        {"name": "table_rows", "label": "More rows of its tables", "type": "rows", "one": "a row", "key": "table",
         "columns": [{"name": "table", "label": "Table", "type": "string", "required": True},
                     {"name": "cells", "label": "Cells, with | between them", "type": "text", "required": True},
                     {"name": "from", "label": "From (document keys)", "type": "string"}],
         "help": "added after a table's last row; one that does not fit is left out and said in the result"},
        {"name": "sources", "label": "What each value was written from", "type": "rows", "one": "a source", "key": "field",
         "columns": [{"name": "field", "label": "Field", "type": "string", "required": True},
                     {"name": "from", "label": "Document keys", "type": "string"}],
         "help": "said beside each field in the document's history"},
        {"name": "by", "label": "Answered by", "type": "string", "who_did": True,
         "help": "who answered: {{<work>.by}} of a work of this workflow, and nothing else; through says it itself"},
        {"name": "said", "label": "Said in the history", "type": "string", "help": "what leads the list of fields filled"},
        {"name": "left_blank", "label": "Why the document is left blank", "type": "text",
         "help": "in place of values, why the whole document is not needed; only where its template says it is needed at times"},
    ],
}
