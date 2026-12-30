"""The page "SBIR topics and submissions" (``/pages/sbir/month``, ``PAGES`` in pack.py): which topics are open to the organization, when
they close and what the review said, and where each submission stands and who has it now.

One page for both, so each topic is on it once: as its submission once it has one, and as an open topic until then. A module's view
cannot say either: a topic is a row of its batch's table, not a record a table widget lists, and no widget says who has a submission now,
how many days are left or what is late.

What it reads: the batches and submissions through the hub's own search as the person looking (what they may not read is not there, and
is in no count), the topics from each batch's own table (``topics``, never its Word file), and where the submissions and the batches still
open stand, with who has the work, from their workflows' runs and items, two queries for all of them (:func:`work_of`). It writes nothing and
asks no model. The days are the organization's (``engine.now()``: its time zone)."""

from datetime import date, datetime

RECENT = 30        # days after it closed, or was answered, that a submission which has ended stays on the page
WHY = 140          # characters of the review's reason, or of why a submission was withdrawn, on the page: the rest is in the record
NOT_YET = "Not reviewed yet"
LATE = {"text": "Late", "tone": "ended"}
NOVA = "Nova is working on it"
STUCK = "Stuck: a step did not go through, and an owner of the organization can try it again"


def _lb():
    """The module's own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


def may(hub, member) -> bool:
    """A person who may read batches or submissions at all (an agent has no use for a page). What each may see on it is read as them."""
    return member.get("kind") == "person" and any(hub.may_read(member, t) for t in ("SbirBatch", "SbirPackage"))


# --------------------------------------------------------------------------------------------------------------- words
def _count(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _short(text) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= WHY else text[:WHY].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def closes(day: date | None, today: date) -> str:
    """When something closes, with the days left."""
    if day is None:
        return "No closing date given"
    left = (day - today).days
    if left < 0:
        return f"Closed {day}, {_count(-left, 'day')} ago"
    return f"Closes {day}, " + ("today" if left == 0 else "tomorrow" if left == 1 else f"{left} days left")


def _closed(hub, batch: dict) -> bool:
    """Whether the batch is in force, as its type marks it (asked of the type, so a page of many batches reads nothing more for each)."""
    rt = hub.record_type("SbirBatch")
    return bool(batch) and rt is not None and rt.is_marked(rt.state_of(batch), "in_force")


def review_of(row: dict, batch: dict, at: str, closed: bool = False) -> tuple[str, str]:
    """What the kept review said of a topic, in the words of the batch's table (its fit, and whether the analyst recommended it), and the
    tone to show it in; or, in words, that nobody has reviewed it yet or that no review of it was kept. ``at``: where the batch's work is.
    ``closed``: the batch is in force."""
    fit = row.get("fit")
    if fit:
        said = "" if row.get("pursue") is None else ", recommended" if row["pursue"] else ", not recommended"
        return f"{str(fit).capitalize()} fit{said}", "waiting" if row.get("pursue") is False else {"strong": "done", "possible": "active"}.get(fit, "waiting")
    if any(r.get("fit") for r in batch.get("topics") or []):
        return "Not in the review", "attention"
    if closed or at == "under-review":   # the lead dropped the review, or closed the batch without one
        return "No review was kept", "attention"
    return NOT_YET, "attention"


# --------------------------------------------------------------------------------------------- where it is and who has it
def work_of(hub, recs: list[dict]) -> dict[str, tuple[dict, dict | None]]:
    """``{ref: (run, item)}``: the newest run of each record's own workflow and the piece of work that walks it, in two queries for
    however many records there are. ``recs``: records the person looking was already given by the hub's search."""
    from nova.store import RUNS_NEWEST
    flows = {f for t in {r["resourceType"] for r in recs} for f in hub.own_workflows(hub.record_type(t))}
    runs: dict = {}
    for run in hub.db.runs.find({"record": {"$in": [_ref(r) for r in recs]}, "workflow_id": {"$in": sorted(flows)}}, sort=RUNS_NEWEST,
                                fields=["record", "workflow_id", "version", "status", "item", "at", "steps"]) if recs else []:
        runs.setdefault(run["record"], run)
    ids = [run["item"] for run in runs.values() if run.get("item")]
    items = {i["_id"]: i for i in hub.db.items.find({"_id": {"$in": ids}}, fields=["status", "role", "assignee", "claimed_by", "due_at"])} if ids else {}
    return {ref: (run, items.get(run.get("item"))) for ref, run in runs.items()}


class Words:
    """Members, groups and the states of workflows by name, each looked up once for a page."""

    def __init__(self, hub):
        self.hub, self.members, self.groups, self.flows = hub, {}, {}, {}

    def member(self, mid) -> dict:
        mid = str(mid or "").removeprefix("member:")
        if mid not in self.members:
            self.members[mid] = self.hub.db.members.get(mid) or {"name": mid}
        return self.members[mid]

    def name(self, mid) -> str:
        return str(self.member(mid).get("name") or mid)

    def group(self, gid: str) -> tuple[str, list[dict]]:
        """The group's name and its active members."""
        if gid not in self.groups:
            try:
                got = self.hub.role(gid)
                self.groups[gid] = (str(got.get("name") or gid), [m for m in got.get("holders") or [] if m.get("status") == "active"])
            except Exception:  # noqa: BLE001 - a group that is gone: its id says which
                self.groups[gid] = (gid, [])
        return self.groups[gid]

    def stage(self, rec: dict, run: dict | None) -> dict:
        """Where the record is, as a tag: the label and tone of the state its own workflow has it in (what its page's strip says), else
        its status in words (its work was cancelled, or none was started)."""
        run = run or {}
        key, here = (run.get("workflow_id"), run.get("version")), None
        if run.get("status") in ("running", "completed"):
            if key not in self.flows:
                try:
                    self.flows[key] = {s["id"]: s for s in (self.hub.workflow(*key)[0].shape or {}).get("states") or []}
                except Exception:  # noqa: BLE001 - a workflow that cannot be read names no state
                    self.flows[key] = {}
            here = self.flows[key].get(run.get("at") or rec.get("status"))
        rt = self.hub.record_type(rec["resourceType"])
        return {"text": (here or {}).get("label") or rt.status_label(rec.get("status")) or "Stage not known", "tone": (here or {}).get("tone") or "waiting"}

    def holder(self, run: dict | None, item: dict | None) -> str:
        """Who has the work now: a person or an agent by name, else the group it waits for (an agent, when only agents are in it), else
        that Nova is at work on it or that nobody has it."""
        from nova.web.holder import holder   # who holds a piece of work, as every page of Nova says it
        if any((s or {}).get("state") == "failed" and not s.get("failed_over") for s in ((run or {}).get("steps") or {}).values()):
            return STUCK
        if not run or run.get("status") != "running" or not item or item.get("status") in ("done", "cancelled"):
            return "Nobody has it: no work is open on it"
        if item.get("status") == "waiting":   # between two people's steps: it still names who did the last one
            return NOVA
        held = holder(item)
        if held["member"]:
            who, name = self.member(held["member"]), self.name(held["member"])
            return f"With {name}" if who.get("kind") != "agent" else f"With the {name}" if name.casefold().endswith("agent") else f"With {name}, an agent"
        if held["role"]:
            name, there = self.group(held["role"])
            if not there:
                return f"Waiting for {name}, a group nobody is in"
            return f"Waiting for {'an agent' if all(m.get('kind') == 'agent' for m in there) else 'anyone'} in {name}"
        return NOVA


def late_of(hub, pkg: dict, item: dict | None, today: date) -> str:
    """In words, why a submission that has not gone to the agency is late: its topic has closed, or the work on it now is past due. Empty: it is not."""
    from nova import clock
    day = _day(pkg.get("close_date"))
    if day and day < today:
        return "Its topic closed before it was submitted."
    if item and item.get("due_at") and item.get("status") in ("open", "claimed", "held"):
        due = datetime.fromisoformat(str(item["due_at"]).replace("Z", "+00:00"))
        if due < hub.engine.instant():
            on = clock.local(due, hub.engine.zone()).date()
            return f"This step was due {on}, " + (f"{_count((today - on).days, 'day')} ago." if on < today else "earlier today.")
    return ""


# ------------------------------------------------------------------------------------------------------------ the page
def _read(hub, member, rtype: str) -> list[dict]:
    """The records of a type the person may read (none, when they may read none of the type)."""
    return hub.reachable(hub.search_records(member, rtype, limit=None)) if hub.may_read(member, rtype) else []


def _ref(rec: dict) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


def _named(rec: dict) -> str:
    """A submission as Nova names a record: its key, then its title."""
    return " ".join(x for x in (str((rec.get("meta") or {}).get("key") or ""), str(rec.get("title") or "")) if x)


def _recent(pkg: dict, today: date) -> bool:
    """Whether a submission that has ended is still worth showing: its topic is open or closed lately, or the answer came lately."""
    return any(day and (today - day).days <= RECENT for day in (_day(pkg.get("close_date")), _day(pkg.get("result_on"))))


def _by_day(pkg: dict) -> tuple:
    return str(pkg.get("close_date") or "9999"), _named(pkg)


def _submission(hub, words: Words, pkg: dict, work: tuple, topic: tuple, today: date) -> dict:
    """A submission that has not gone to the agency: its stage, when it closes, who has it now, who answers for it, what the review said of
    its topic (``topic``: its row and batch, when the person may read them) and why it is late."""
    late, has = late_of(hub, pkg, work[1], today), words.holder(*work)
    sme = words.name(pkg["sme"]) if pkg.get("sme") else ""
    row, batch = topic
    review = review_of(row, batch, "", _closed(hub, batch))[0] if row else review_of(pkg, {}, "")[0] if pkg.get("fit") else ""
    return {"text": _named(pkg), "ref": _ref(pkg), "late": bool(late),
            "tags": [*([LATE] if late else []), words.stage(pkg, work[0])],
            "detail": " · ".join(x for x in (closes(_day(pkg.get("close_date")), today), has,
                                             f"{sme} answers for it" if sme and has != f"With {sme}" else "", review) if x),
            "lines": [late] if late else []}


def _waiting(words: Words, pkg: dict, work: tuple) -> dict:
    """A submission the agency has: when it went, and who writes down the answer. The section's title is its stage."""
    on = _day(pkg.get("submitted_on"))
    return {"text": _named(pkg), "ref": _ref(pkg),
            "detail": f"{f'Submitted {on}' if on else 'The day it was submitted is not known'} · {words.holder(*work)}, to write down the agency's answer"}


def _over(words: Words, pkg: dict, work: tuple, today: date) -> dict:
    """A submission that has ended: how, when its topic closes or closed, and why it was withdrawn. Only an award is in the colour of one."""
    on, stage = _day(pkg.get("result_on")), words.stage(pkg, work[0])
    return {"text": _named(pkg), "ref": _ref(pkg), "tags": [{**stage, "tone": "done" if pkg.get("result") == "selected" else "waiting"}],
            "detail": closes(_day(pkg.get("close_date")), today) + (f" · Answered {on}" if on else ""),
            "lines": [f"Why: {_short(pkg.get('withdrawn_reason'))}"] if pkg.get("withdrawn_reason") else []}


def _batch(hub, words: Words, batch: dict, work: tuple, today: date) -> dict:
    """A batch the lead has not finished with: where its review is, who has it, and whether that step is past due."""
    late = late_of(hub, batch, work[1], today)
    topics = _count(len(batch.get("topics") or []), "topic") if batch.get("topic_count") is not None else "Topics not read yet"
    return {"text": str(batch.get("title") or ""), "ref": _ref(batch),
            "tags": [*([LATE] if late else []), words.stage(batch, work[0])],
            "detail": f"{topics} · {words.holder(*work)}", "lines": [late] if late else []}


def _topic(words: Words, row: dict, batch: dict, at: str, today: date) -> dict:
    """A topic with no submission on the page: when it closes, what the review said, and who it was assigned to."""
    cf = _lb().config
    closed = _closed(words.hub, batch)
    review, tone = review_of(row, batch, at, closed)
    given = (f"Assigned to {words.name(row['assignee'])}" if row.get("assignee")
             else "Nobody was assigned" if closed else "Not assigned yet")
    src = _lb().source
    of = " ".join(x for x in (str(row.get("agency") or ""), src.said(row, "program"), src.said(row, "phase")) if x)
    return {"text": " ".join(x for x in (str(row.get("topic_number") or ""), str(row.get("title") or "")) if x), "ref": _ref(batch),
            "tags": [{"text": review, "tone": tone}],
            "detail": " · ".join(x for x in (closes(_day(row.get("close_date")), today), given, of, cf.batch_label(batch.get("period"), batch.get("run"))) if x),
            "lines": [_short(row.get("reason"))] if row.get("reason") else []}


def show(hub, member, query) -> dict:
    """``PAGES["sbir.month"]``: the page for the person looking (module docstring), in the shape the core draws (``nova/web/module_pages.py``)."""
    today, words = hub.engine.now().date(), Words(hub)
    batches = sorted(_read(hub, member, "SbirBatch"), key=lambda b: (str(b.get("period") or ""), int(b.get("run") or 0)), reverse=True)
    packages = sorted(_read(hub, member, "SbirPackage"), key=_by_day)
    if not batches and not packages:
        return {"lines": ["There is nothing here yet, or nothing you may see. Topics come with each month's batch."]}
    finished = hub.finished([*batches, *packages])   # as their workflows say it, of the state each is in
    unfinished = [b for b in batches if _ref(b) not in finished]
    over = [p for p in packages if _ref(p) in finished]
    going, lately = [p for p in packages if _ref(p) not in finished], [p for p in over if _recent(p, today)]
    work = work_of(hub, [*unfinished, *going, *lately])
    of = lambda rec: work.get(_ref(rec), (None, None))   # noqa: E731
    rows = {_sub_of(r): (r, b) for b in batches for r in b.get("topics") or [] if _sub_of(r)}
    under_way = [_submission(hub, words, p, of(p), rows.get(_ref(p), (None, None)), today) for p in going if not p.get("submitted_on")]
    away = [_waiting(words, p, of(p)) for p in going if p.get("submitted_on")]
    shown = {_ref(p) for p in [*going, *lately]}
    topics, closed = [], []
    for b in batches:
        days = [_day(r.get("close_date")) for r in b.get("topics") or []]
        if gone := [d for d in days if d and d < today]:
            closed.append({"text": str(b.get("title") or ""), "ref": _ref(b), "detail": f"{_count(len(gone), 'topic')} closed, the last on {max(gone)}"})
        at = (of(b)[0] or {}).get("at") or ""
        # a topic whose submission is on the page is not said twice; one whose submission they may not see is an open topic like any other
        topics += [((str(day or "9999"), str(r.get("topic_number") or "")), _topic(words, r, b, at, today))
                   for r, day in zip(b.get("topics") or [], days) if (day is None or day >= today) and _sub_of(r) not in shown]
    open_topics = [t for _, t in sorted(topics, key=lambda x: x[0])]
    late, unread = sum(1 for r in under_way if r["late"]), sum(1 for t in open_topics if t["tags"][0]["text"] == NOT_YET)
    return {
        "lines": [f"Today is {today}. {_count(len(under_way), 'submission')} under way" + (f", {late} late" if late else "")
                  + f". {len(open_topics)} more open topic{'' if len(open_topics) == 1 else 's'}" + (f", {unread} not reviewed yet" if unread else "") + "."],
        "sections": [
            {"title": "Submissions under way", "lines": [] if under_way else ["None now."], "rows": under_way},
            *([{"title": "Batches being reviewed", "lines": ["A topic is assigned when the lead accepts its batch."],
                "rows": [_batch(hub, words, b, of(b), today) for b in unfinished]}] if unfinished else []),
            {"title": "Open topics", "rows": open_topics,
             "lines": ["The soonest to close first. A topic with a submission on this page is not repeated here." if open_topics else "None now."]},
            *([{"title": "With the agency", "rows": away}] if away else []),
            *([{"title": "Ended", "rows": [_over(words, p, of(p), today) for p in lately],
                "lines": [f"{len(over) - len(lately)} more ended earlier: see the list of submissions."] if len(over) > len(lately) else []}] if over else []),
            *([{"title": "Closed topics", "lines": ["Their closing date has passed. The document of each batch lists its topics."], "rows": closed}] if closed else [])]}


def _sub_of(row: dict) -> str:
    sub = row.get("submission")
    return str((sub.get("reference") if isinstance(sub, dict) else sub) or "")


def act(hub, member, verb, fields):
    """The page has no button: nothing is changed here."""
    from nova.hub import Invalid
    raise Invalid("This page changes nothing: open the batch or the submission to work on it.")


PAGES = {"sbir.month": {"title": "SBIR topics and submissions", "show": show, "act": act, "may": may, "list_of": "SbirPackage",
                        "exists": lambda hub: hub.record_type("SbirBatch") is not None and hub.record_type("SbirPackage") is not None}}
