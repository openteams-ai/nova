"""A model acting for a person (issue #103): what is true of the call while it runs.

Inside :func:`acting_for` the person holds less than they do on the page. A record's words may come from strangers, and
a model reads them and acts, so:

* every group marked ``people_only`` is left out of the person's standing (``Hub.roles_of``, ``Hub.can``), the
  organization's ``owner`` implies nothing, and no organization power is held except through a group;
* wherever Nova requires a person (a signature, a gate, an approval, work for people only, high-risk work), the model is
  refused (:func:`why_not`), and it makes no emergency access. Plain work of whoever has the record is theirs to do from
  their chat only where its step says so (:func:`_their_own`);
* what it writes is marked as an agent's words (``Records``, ``nova/keep.py``), and every event says ``via: "model"``.

A notice is the person's, in words made for them: a model is never given those words. It reads and ticks off only what
:func:`notices_for_model` gives, a kind in fixed words and the record, where it may open all that the notice is about.

It is otherwise the person: it is not an agent, and it creates, changes, moves (never into force) and finishes
ordinary work. "Never into force" is held where a record's state is written (``Hub._no_model_into_force``), so it
covers what the model's call sets going too: the whole call is undone. A record's row also remembers that a model last
changed it (``by_model``), until a person writes it or tries its failed step again: a wait ending and a scheduled sweep
then run as the model's (``caused_by``), as does what a later write starts about it (a trigger, its own workflow), so
nothing with no person in it puts into force what a person has not seen to.
Everything here is by member id and held in a context variable, so it follows the call's thread, nests
without ever widening, and ends with the block. Outside the block nothing is changed.

Beside that it says who is **at a page** here (:func:`is_at_a_page`), for what a person does there and nowhere else: limiting a
record. The web server opens it for a request that a person's own sign-in made (:func:`at_a_page`). A token, theirs too, a chat, a tool, a job
and the command line are nobody at a page, and neither is what Nova does by itself because of what the person did. Whoever only looks at a page
is on it too (:func:`is_on_a_page`), and does nothing by it: what the organization's key opens is asked so (``nova/org_key.py``).
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from contextvars import ContextVar

from .workflows import goes_with_the_record

# (member id, client) for each block open in this context, the innermost last
_ACTING: ContextVar[tuple] = ContextVar("nova_acting_for", default=())
# the model client that set going the background work running here (a queued job, a wait the clock ends), or None
_CAUSED: ContextVar[str | None] = ContextVar("nova_caused_by_model", default=None)

# who is at a page in this thread (``at_a_page``). Not a ContextVar: a thread that is started with a copy of the context is nobody's request
_HERE = threading.local()

INTO_FORCE = "it would put a record into force: a person does that, in Nova"


def cause() -> str | None:
    """The model client behind what runs here: one acting now, or the one that set this later work going."""
    got = current()
    return got[1] if got else _CAUSED.get()


def mark() -> dict:
    """What work left for later keeps of the model that set it going (``{"model": client}``), else nothing."""
    client = cause()
    return {"model": client} if client else {}


@contextmanager
def at_a_page(member: dict | None, looking: bool = False):
    """Run a block as what ``member`` sent from a page of Nova's that they are signed in on, or, with None, as nobody's at a page: any other request,
    and what Nova does by itself because of theirs (``Engine._act``, ``Engine._run_block``). ``looking``: they only opened the page (a GET), which
    does nothing in their name."""
    before = {k: getattr(_HERE, k, None) for k in ("ids", "on", "by_key")}
    _HERE.on = (member["id"],) if member else ()
    _HERE.ids, _HERE.by_key = () if looking else _HERE.on, set()
    try:
        yield
    finally:
        for k, was in before.items():
            setattr(_HERE, k, was)


def is_at_a_page(member: dict) -> bool:
    """Whether ``member`` is a person and what runs here is their own doing, from a page of Nova's they are signed in on. Ask it where a person has to be
    there, not only to be named: a call that names a person says nothing of who makes it."""
    return member.get("kind") == "person" and not is_model(member) and member.get("id") in (getattr(_HERE, "ids", None) or ())


def is_on_a_page(member: dict) -> bool:
    """:func:`is_at_a_page`, or ``member`` is a person who looks at such a page themselves."""
    return is_at_a_page(member) or member.get("kind") == "person" and not is_model(member) and member.get("id") in here()


def here() -> tuple:
    """The id of whoever is on a page here, in a tuple; empty: nobody."""
    return getattr(_HERE, "on", None) or ()


def by_key() -> set:
    """What the organization's key opened here since the block of :func:`at_a_page` began, as ``(relation, object)``: the lists alone said no to
    it. What the track says was done with the key goes by it (``OrgKeyMixin.done_with_key``)."""
    got = getattr(_HERE, "by_key", None)
    return set() if got is None else got


@contextmanager
def caused_by(client: str | None):
    """Run later work that a model set going (nothing for None). It is nobody's standing: it only keeps what follows
    from putting a record into force."""
    token = _CAUSED.set(client or _CAUSED.get())
    try:
        yield
    finally:
        _CAUSED.reset(token)


def client_for(mid: str | None) -> str | None:
    """The model client acting for the member ``mid`` here, or None: what reduces their standing."""
    return next((client for who, client in reversed(_ACTING.get()) if who == mid), None)


def current() -> tuple[str, str] | None:
    """(member id, client) of the innermost block, or None: what the track says an event came by."""
    stack = _ACTING.get()
    return stack[-1] if stack else None


def is_model(member: dict | None) -> bool:
    """Whether ``member`` is a person as a model holds them. A dict that says so itself (``via_model``) is taken at its
    word; any other is asked by its id, so a person's full row passed into a block is still held by the model."""
    if not member:
        return False
    if "via_model" in member:
        return bool(member["via_model"])
    return client_for(member.get("id")) is not None


def reads_as_model(member: dict | None) -> bool:
    """Whether a model reads what ``member`` is given: an agent, or a model acting for a person."""
    return bool(member) and (member.get("kind") == "agent" or is_model(member))


def held(hub, member: dict) -> dict:
    """``member`` as the model holds them when one acts for them here (their reduced groups), else as given."""
    if not member or "via_model" in member or client_for(member.get("id")) is None:
        return member
    return {**member, **hub.member(member["id"])}


@contextmanager
def acting_for(hub, member: dict, client: str):
    """Run a block as a model (the Keycloak client ``client``) acting for ``member``. Yields the member as the model
    holds them: what every check and tool inside the block must be given."""
    before = hub._reader_kept()  # what this thread named and reached for the reader
    token = _ACTING.set((*_ACTING.get(), (member["id"], str(client or "model"))))
    try:
        mine = {k: v for k, v in member.items() if k != "via_model"}
        mine.update(hub.member(member["id"]))
        hub.read_as(mine)  # nothing the fuller standing named or reached is carried in
        yield mine
    finally:
        _ACTING.reset(token)
        hub._reader_back(before)


@contextmanager
def asking_for_themselves(hub, member: dict):
    """Run a QUESTION about what the person could do at a page of their own, also while their chat is what asks (``nova/chat_asks.py``).
    It yields the person with their own groups; nothing is to be written inside it."""
    before = hub._reader_kept()
    token = _ACTING.set(())
    try:
        mine = hub.member(member["id"])
        hub.read_as(mine)
        yield mine
    finally:
        _ACTING.reset(token)
        hub._reader_back(before)


# ---------------------------------------------------------------------------------------- what a model may see
def may_see_ref(hub, member: dict, ref: str | None) -> bool:
    """Whether the model may be told of the record ``ref``: its type is one they read and it is not kept from them.
    True for what names no record."""
    if not ref or "/" not in str(ref):
        return True
    ref = str(ref)
    t = ref.split("/", 1)[0]
    if hub.record_type_for_reading(t) is None:
        return True
    return hub.may_read(member, t) and not hub.kept_from(member, ref)


def hides_run(hub, member: dict, run: dict) -> bool:
    """Whether a model is told nothing of a run: the hub's own notices (their stored words were made for the person, who
    reads more), and work about a record the model may not see."""
    return run.get("version") == 0 or not may_see_ref(hub, member, run.get("record")) \
        or not may_see_ref(hub, member, run.get("subject"))


def hides_item(hub, member: dict, item: dict, run: dict | None = None) -> bool:
    """Whether a model is told nothing of a work item: a notice or an approval (a person's, on Nova's pages), work of a
    group for people only, work about a record the model may not see, or a step that reads what it may not. What cannot
    be worked out is hidden."""
    from .visibility import Viewer
    if item.get("kind") in ("notice", "hold"):
        return True
    if item.get("role") and hub.role_kept_from_chat(member, item["role"]):
        return True
    try:
        run = run or hub.engine.run(item["run_id"])
        if hides_run(hub, member, run):
            return True
        if not item.get("step_id"):
            return False
        wf = hub.workflow_of(run)[0]
        step = wf.step(item["step_id"])
        takers = hub.work_takers(step)
        if any(hub.role_people_only(g) for g in takers) and not hub.takes_work(member, step, item.get("role")):
            return True
        return not Viewer(hub, member).step_visible(wf, item["step_id"], unanswered=item.get("status") in ("open", "claimed"))[0]
    except Exception:  # noqa: BLE001 - what cannot be read is not shown
        return True


HIDDEN = "this item is not yours to open"
A_PERSONS = "only a person does this: open it in Nova"


def _their_own(hub, member: dict, item: dict, wf, step) -> bool:
    """Whether a chat may do this work, kept for one person, for that person: they have it only because they have the record it is
    about, no group takes it, no way out of it is a move somebody signs, and the step says so (``"from_their_chat": true``), both in the
    version of the workflow the record is on and in the one in force now, so an organization that takes the key off is obeyed at once."""
    if item.get("role") or (item.get("claimed_by") or item.get("assignee")) != member["id"]:
        return False
    run = hub.engine.run(item["run_id"])
    if any((made := hub.engine.way_move(run, step, o)) and made[2].get("sign") for o in step.outcomes or [""]):
        return False
    return all(s.from_their_chat and goes_with_the_record(s) for s in (step, hub.workflow(wf.id)[0].step(step.id)))


def why_not(hub, member: dict, item: dict) -> str | None:
    """Why a model may not open, take or finish this item for the person, or None."""
    if hides_item(hub, member, item):
        return HIDDEN
    if item.get("kind") == "gate":
        return A_PERSONS
    try:
        _, wf, step = hub.engine.step_of(item)
        if item.get("persons_only") and not _their_own(hub, member, item, wf, step):
            return A_PERSONS
    except Exception:  # noqa: BLE001 - a step that cannot be read is no model's work
        return A_PERSONS
    if not step.agents_may or step.signer == "person" or step.risk == "high":
        return A_PERSONS
    return None


NOTICE_KINDS = {"mention": "somebody mentioned you, or replied in a thread you are in", "escalates": "work is overdue",
                "hands": "work was handed to you", "given": "a record was given to you",
                "review": "emergency access to review", "work": "a notice from the work on this record"}
SOME_NOTICES = "Some notices are only on your page."


def _notice_kind(item: dict, run: dict) -> str | None:
    """Which of :data:`NOTICE_KINDS` a notice is, by what it holds and never by its words; None where only they say."""
    from .restrictions import OVERRIDE_WORKFLOW
    out = item.get("output") if isinstance(item.get("output"), dict) else {}
    if out.get("mention"):
        return "mention"
    for key in ("escalates", "hands", "given"):
        if item.get(key):
            return key
    if run.get("workflow_id") == OVERRIDE_WORKFLOW:
        return "review"
    return "work" if run.get("version") != 0 else None


def notices_for_model(hub, member: dict) -> dict:
    """The person's open notices as their chat is told of them: ``{"notices": [{"id", "at", "kind",
    "record", "key", "title"}], "more": bool}``, ``record``, ``key`` and ``title`` being the record it is about as the
    model reads it. A notice is here only where the model may open every record it names or is about and its kind can be
    said without its words, which are never given. ``more``: there are others (:data:`SOME_NOTICES`). Nothing for an
    agent or a service."""
    from . import keep, notices, visibility
    out = {"notices": [], "more": False}
    if member.get("kind") != "person":
        return out
    mid = member["id"]
    member = held(hub, member)
    every = {o.split(":", 1)[1] for o, r, _ in hub.authz.read(subject=f"member:{mid}") if o.startswith("group:") and r == "member"}
    mine = set(member.get("roles") or [])
    with hub.reading_as(member):
        viewer = visibility.Viewer(hub, member)
        for row in hub.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]},
                                      "$or": [{"assignee": mid}, {"assignee": None, "role": {"$in": sorted(every)}}]}, sort="n"):
            item = hub.engine.item(row["_id"])
            run = hub.engine.run(item["run_id"])
            kind = _notice_kind(item, run)
            about = item.get("output") if isinstance(item.get("output"), dict) else {}
            refs = {str(r) for r in (*notices.records_in(item), run.get("record"), run.get("subject")) if r and "/" in str(r)}
            shown = next((str(r) for r in (about.get("about"), item.get("given"), run.get("record")) if r and "/" in str(r)), None)
            if (kind is None or shown is None or hub.records.read(*shown.split("/", 1)) is None
                    or item.get("role") and hub.role_kept_from_chat(member, item["role"])
                    or not item.get("assignee") and item.get("role") not in mine
                    or not all(may_see_ref(hub, member, r) and notices.opens(viewer, r) and not notices.shut(viewer, r) for r in refs)):
                out["more"] = True
                continue
            rec = keep.framed_for(hub, member, hub.read_record(member, shown))   # an agent's outside words stay marked
            out["notices"].append({"id": item["id"], "at": item["created_at"], "kind": NOTICE_KINDS[kind], "record": shown,
                                   "key": (rec.get("meta") or {}).get("key") or "", "title": hub.title(rec)})
    return out


def brief_item(hub, member: dict, item: dict) -> dict:
    """A work item as a tool hands it to a model: what it is and where it stands, never its history, answers or notes;
    only its id and status where the model may not see it (the run's item moves on to a step that may not be theirs)."""
    keys = ["id", "status"]
    if not hides_item(hub, member, item):
        keys += ["title", "kind", "role", "step_id", "claimed_by", "assignee", "priority", "due_at", "created_at"]
    return {k: item.get(k) for k in keys}
