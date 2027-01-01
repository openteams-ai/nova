"""A picture asked for in words (#511): a person says what they want to see, and an agent answers with what to ask the data for and what
draws it.

The agent is one whose approved profile has the skill :data:`SKILL`, which Nova keeps in force beside the type ``Drawing``
(``nova/drawings.py``). It is not let into the place the picture is for, and isn't told of it: it is given the person's words, and the names,
kinds and choices of the fields that *the person* may read (:func:`offer`); never a record, a number or a name out of one. So it can draw for
a place it may not open. What it answers is only a request (``nova/data_request.py``) and code for the sealed frame, both checked as the
person (:func:`take`); an answer refused is refused in words that name no record.

Each asking is a run of the hub's own (:data:`WORKFLOW`), about no record, which only the person and the agent may see, with one notice for
the agent. The run keeps the words, the answer and, when the code failed in the person's browser, the kind of error and its line. Nothing
else is kept until the person saves it (:func:`save`): the picture as theirs, its code as a drawing marked as a model's, a draft like any other.
"""
from __future__ import annotations

import json
import re

from . import acting, data_request, drawings, listing, notices, pictures, remarks, schema, state_keys, views_access
from .data_request import EVERYWHERE, HERE, RequestError
from .store import utcnow
from .workflows import acts_only_source

SKILL = "draw-pictures"
WORKFLOW = "picture-request"
SOURCE = acts_only_source(WORKFLOW, "A picture to draw", "Someone said what they want to see, and an agent draws it.", "draw", "Draw the picture")

MOST_WORDS = 2000        # characters of what is asked
MOST_OFFERED = 24_000    # characters of types with their fields; a type past them is given by its name alone
MOST_NAMED = 100         # types given at all
MOST_CHOICES = 40        # of one field
MOST_SAID = 500          # characters of the agent's own words shown to the person

# how a picture is said, for whoever writes one: the agent, and a person's chat (``nova/mcp_pictures.py``)
FORM = """1. data: what to ask for. One request is enough for most pictures. A request has a query, and then either by and totals or columns, never both.
- query: which records. It starts with type = and one type, and adds conditions joined by AND or OR: type = Task AND status != "Done" AND \
due <= today + 28d. A choice or a state is in quotes, as its choices are written. A person asking about themselves is me. A field may be \
"is empty" or "is not empty". Dates: today, today - 7d, startOfWeek(), startOfMonth(), endOfMonth(), or 2026-01-31.
- by and totals: to count or add up, one row for each group. by is the fields a group shares, 1 to 3 of them with commas between; a date \
there takes a period: due:day, due:week, due:month, due:quarter or due:year. totals is count, or sum(points), avg(points), min(due), max(due).
- columns: to show each record, one row for each: its fields, with commas between; record is its name. The query may then end with ORDER BY due.
- as gives a column a short name: sum(points) as size.
- place: leave it out. Say everywhere only when the person says the whole organization.
- The query is already of the place the picture is for, so "this space", "this project" or "here" needs no condition.
- name: only when there are several requests, one word for each.
2. chart: Nova's own charts come first. bars draws the first number for each group or record. lines draws it along a date, which must be in \
by, with a line for each value of what else is in by.
3. code: only when neither chart can show what was asked; leave chart out then. It is JavaScript that defines one function, \
draw({rows, data, width, rowOf}), and returns the picture. rows holds the rows of the first request, each with its columns by name; \
data.name holds the rows of the request called name. A date is text such as "2026-03-09", and any value may be null. width is the room in \
pixels. Observable Plot is there as Plot and D3 as d3: return Plot.plot({width, marks: [...]}), or a plain SVG as \
{tag: "svg", attrs: {width, height}, children: [...]}, where a child is another such tag or a text, and attributes are named as SVG names \
them: {tag: "text", attrs: {x: 4, y: 20, "text-anchor": "end"}, children: ["12 h"]}. href: (r) => "#" + rowOf(r) opens a row's record. There is no page, no network and \
no import. Label what is drawn, and give the unit of a number.
4. title: what the picture shows, in at most eight words.

Two pictures, where a Task has assignee, status, points, start and due:
- "How many points does each person have open in this space?" {"title": "Open points for each person", "data": [{"query": "type = Task AND status != \\"Done\\"", \
"by": "assignee", "totals": "sum(points)"}], "chart": "bars"}
- "Points against due date for each task" {"title": "Points against due date", "data": [{"query": "type = Task AND due is not empty", "columns": \
"record, due, points"}], "code": "function draw({rows, width, rowOf}) {\\n  return Plot.plot({width, marks: [Plot.dot(rows, {x: (r) => new Date(r.due), \
y: \\"points\\", href: (r) => \\"#\\" + rowOf(r), title: \\"record\\"})]});\\n}"}"""

HOW = f"""You turn what a person asks to see into a picture: what to ask the data for, and what draws it. You are never given a record. You \
are given the types of record there are, and the fields, kinds and choices of each: use those names, exactly as written, and no others.

{FORM}

When there is a <draft>, the person is changing that picture: keep what they did not ask to change. If what they ask for is in no field you \
were given, set "escalate" to true and say in "reason" what is missing, in words for the person."""

_TEXT = {"type": "string"}
REQUEST = {"type": "object", "additionalProperties": False, "required": ["query"],
           "properties": {k: {"type": "string", "enum": [HERE, EVERYWHERE]} if k == "place" else _TEXT
                          for k in ("query", "by", "totals", "columns", "place", "name")}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["title", "data"],
          "properties": {"title": _TEXT, "data": {"type": "array", "items": REQUEST}, "chart": {"type": "string", "enum": list(pictures.CHARTS)},
                         "code": _TEXT}}
FIELDS = [{"name": "title", "type": "string", "required": True, "help": "what the picture shows, in at most eight words"},
          {"name": "data", "type": "list of requests", "required": True,
           "help": "each with a query, and by and totals or else columns"},
          {"name": "chart", "type": "choice", "help": "one of Nova's own charts; left out when there is code"},
          {"name": "code", "type": "text", "help": "JavaScript that defines draw(...); left out when there is a chart"}]


def skill_source() -> str:
    """The text of the skill, in the one layout every definition is written in."""
    return remarks.dumps({
        "remark": ["How an agent draws a picture somebody describes (``nova/drawing_agent.py``). An agent with this skill in its approved profile",
                   "is asked. The shape of its answer, and what it is given, are Nova's; the words are the organization's to change."],
        "id": SKILL, "title": "Draw pictures of data", "organization_rules": False, "instructions": HOW})


def agent_for(hub) -> dict | None:
    """The agent that draws here: switched on, with the skill in its profile, and one whose worker runs when there are several. None: nobody
    was given it yet. One that reads the web is not asked: it writes nothing but drafts."""
    if hub.skill(SKILL) is None:
        return None
    able = [m for m in hub.members("agent") if m["status"] == "active" and SKILL in ((m.get("profile") or {}).get("skills") or [])
            and not hub.is_web_agent(m)]
    return next((m for m in able if len(able) > 1 and hub.worker_status(m)["running"]), able[0] if able else None)


# ------------------------------------------------------------------------------------------------ where a picture may be kept
def kinds(hub, member: dict, rec: dict) -> list[str]:
    """What saving a picture asked for at the record ``rec`` makes: the kinds of picture it can own that ``member`` may make, or, of a picture,
    its own when they may change it. Empty: none is asked for here, or the space it is in offers none."""
    from .hub import HubError
    rt = hub.record_type(rec.get("resourceType") or "")
    if rt is None:
        return []
    if rt.is_a(pictures.PICTURE):
        return [rt.id] if hub.edit_refusal(member, rt, f"{rt.id}/{rec['id']}", rec) is None else []
    if not hub.open_to_add(rt, rec):
        return []
    out, places = [], hub.places(member)
    for t in hub.concrete([pictures.PICTURE]):
        kind = hub.record_type(t)
        try:
            if (kind.owner and any(rt.is_a(x) for x in kind.owner["target"]) and hub.may_create(member, t, rec)
                    and not places.not_offered(kind, f"{rt.id}/{rec['id']}")):
                out.append(t)
        except HubError:   # a type retired meanwhile
            continue
    return out


# ------------------------------------------------------------------------------------------------ what the agent is given
def offer(hub, member: dict, at: str | None, *, only: list[str] | None = None, most: int = MOST_OFFERED) -> list[dict]:
    """What a picture for ``member`` may be asked of: each type they may read, with the fields they may read, those kept under ``at`` first.
    Names, kinds and choices, as the types define them; nothing that a record holds. ``only``: these types; ``most``: the characters with
    fields, and past them a type is given by its name alone. How the organization works (``Hub.fixed_types``) is given when it is asked for."""
    first, apart = _kept_there(hub, member, at), () if only else hub.fixed_types()
    types = [rt for t in hub.record_types() if t not in apart and hub.may_read(member, t) and (rt := hub.record_type(t)) and not rt.abstract
             and not rt.is_a(pictures.PICTURE) and rt.id != drawings.DRAWING_TYPE and (not only or {rt.id.lower(), rt.label.lower()} & {o.lower() for o in only})]
    out, room = [], most
    for rt in sorted(types, key=lambda rt: (rt.label not in first, rt.id))[:MOST_NAMED]:
        whole = {"type": rt.id, "label": rt.label, "fields": [_field(hub, rt, f, member) for f in listing.filterable(hub, member, rt)]}
        room -= len(json.dumps(whole))
        out.append(whole if room >= 0 else {"type": rt.id, "label": rt.label})
    return out


def _kept_there(hub, member: dict, at: str | None) -> set[str]:
    """The labels of the types of what is kept under ``at``, as far as ``member`` may see."""
    [ask] = data_request.parse([{"by": "type", "totals": "count"}])
    [got] = data_request.run(hub, member, [ask], at) if at else [None]
    return {str(r["type"]) for r in got.rows} if got else set()


def _field(hub, rt, f: dict, member: dict) -> dict:
    out = {"name": f["name"], "label": f["label"], "kind": data_request.KINDS.get(f["type"], "text")}
    state = bool(rt.lifecycle) and f["path"] == rt.lifecycle["path"]
    if state:   # the words for every state its records are in, their workflows' own too
        choices = list(dict.fromkeys(words for _, words, _, _ in state_keys.of(hub, member, rt).options()))
    else:
        choices = [schema.choice_label(f, c) for c in f.get("choices") or []]
    if choices:
        out["choices"] = choices[:MOST_CHOICES]
    if f["type"] == "member":
        out["holds"] = "a person"
    elif f["type"] == "reference":
        out["holds"] = " or ".join(t.label for x in f.get("target") or [] if (t := hub.record_type(x))) or "a record"
    if f.get("unit"):
        out["unit"] = f["unit"]
    if f.get("list"):
        out["many"] = True
    return out


def given(hub, item: dict, run: dict) -> dict:
    """What the agent is given to answer from, in the form of any step (``Engine.context``)."""
    from .hub import Denied
    ask, skill = run["ctx"]["picture"], hub.skill(SKILL)
    who = _asker(hub, run)
    if who is None or skill is None:
        raise Denied("this picture is not asked for any more")
    before, words = ask.get("before"), f"What the person asks to see:\n{ask['words'][-1]}"
    if before:
        words += "\n\nThey are changing the picture in <draft>." + (
            "\nWhat they asked for before, oldest first:\n" + "\n".join(f"- {w}" for w in ask["words"][:-1]) if ask["words"][:-1] else "")
    with hub.reading_as(who):
        types = offer(hub, who, ask["at"])
    if ask.get("failed"):
        words += "\n\n" + _failed(ask["failed"], before["code"])
    return {"item": item, "run": {"id": run["id"], "title": run["title"], "record": None, "workflow": WORKFLOW, "version": 0},
            "step": {"id": "draw", "title": "Draw the picture", "kind": "task", "risk": "low", "role": "", "instructions": words, "skill": SKILL},
            "skill": {"id": SKILL, "title": skill.title, "instructions": skill.instructions, "organization_rules": skill.organization_rules},
            "context": {"types": types}, "draft": _draft(before) if before else None, "fields": FIELDS, "schema": SCHEMA,
            "choices": {"chart": list(pictures.CHARTS)}}


def _draft(before: dict) -> dict:
    """The picture being changed, with no record named as the place it is about: one a person chose is theirs, and kept (:func:`_chosen_place`)."""
    return {**{k: before.get(k) or "" for k in ("title", "chart", "code")},
            "data": [{**r, "place": r["place"] if r["place"] == EVERYWHERE else HERE} for r in before["data"]]}


def _failed(failed: dict, code: str) -> str:
    """What the code did in the person's browser: the kind of error and its line, which is all that is said of it."""
    line, lines = failed.get("line"), code.split("\n")
    at = f" on line {line}, which is:\n{lines[line - 1]}\n" if line and line <= len(lines) else ". "
    return f"The code in <draft> stopped with {failed['kind']}{at}Put that right, and change nothing else."


# ------------------------------------------------------------------------------------------------ asking
def _asker(hub, run: dict) -> dict | None:
    """Whoever asked, while they are here and may still open where they asked."""
    from .hub import HubError
    try:
        who = hub.member(run["started_by"])
        return who if who["status"] == "active" and views_access.may_open(hub, who, run["ctx"]["picture"]["at"]) else None
    except HubError:
        return None


def ask(hub, member: dict, at: str, words: str = "", *, after: str | None = None, failed: dict | None = None) -> str:
    """``member`` says in ``words`` what they want to see of the record ``at``, or what to change of a picture: of ``at`` itself when it is one,
    or of the answer to an earlier asking (``after``). ``failed``: the kind and line of the error the code of that answer stopped with, in place
    of words. The asking's run; one still unanswered of theirs is dropped."""
    from .engine import _item_doc, _new_id, home_run
    from .hub import Denied, Invalid
    if member.get("kind") != "person" or acting.is_model(member):
        raise Denied("only a person asks for a picture here")
    rec = hub.read_record(member, at)
    if not kinds(hub, member, rec):
        raise Denied(f"{member['name']} may not keep a picture here")
    agent = agent_for(hub)
    if agent is None:
        raise Invalid(NOBODY)
    earlier = asked(hub, member, at, after)["ctx"]["picture"] if after else {}
    before, said = as_it_is(hub, member, rec, earlier)
    if failed:
        if not (before or {}).get("code") or earlier.get("failed"):
            raise Invalid("an error is given back once, and only of code")
    else:
        words = " ".join(str(words or "").split("\x00")).strip()
        if not words:
            raise Invalid("say what you want to see")
        if len(words) > MOST_WORDS:
            raise Invalid(f"say it in at most {MOST_WORDS:,} characters")
        said = [*said, words]
    with hub.db:
        hub.db.items.update({"kind": "notice", "status": "open", "output.drawing_for": member["id"]},
                            {"$set": {"status": "done", "updated_at": utcnow()}}, many=True)
        run_id, item_id = None, _new_id("item")
        seq = hub.track.append(member, "picture.asked", f"item:{item_id}", data={"agent": agent["id"], **({"failed": failed} if failed else {})})
        run_id = home_run(hub, WORKFLOW, title="A picture to draw", started_by=member["id"], cause=seq, ctx={"picture": {
            "at": at, "agent": agent["id"], "words": said, "before": before, "failed": failed, "item": item_id}})
        hub.db.items.insert(_item_doc(hub, id=item_id, run_id=run_id, step_id="draw", kind="notice", assignee=agent["id"], cause=seq,
                                      output={"drawing_for": member["id"]}, **notices.kept("A picture to draw")))
    hub.wake_agents()
    return run_id


NOBODY = "no agent draws pictures here yet: a policy owner gives one the skill “Draw pictures of data”"


def as_it_is(hub, member: dict, rec: dict, earlier: dict) -> tuple[dict | None, list[str]]:
    """The picture that is being changed, as the agent is given it, and what was asked for it so far (of an asking that nothing came of, what
    was asked before it)."""
    if earlier:
        return (earlier["answer"], earlier["words"]) if earlier.get("answer") else (earlier.get("before"), earlier["words"][:-1])
    if not hub.record_type(rec["resourceType"]).is_a(pictures.PICTURE):
        return None, []
    code = drawings.runs(hub, member, ref) if (ref := schema.ref_of(rec.get("drawing"))) else None
    return {"title": rec.get("title") or "", "data": [{k: r.get(k) or "" for k in data_request.KEYS} for r in rec.get("data") or []],
            "chart": rec.get("chart") or "", "code": code.code if code else ""}, [w for w in [str(rec.get("about") or "").strip()] if w]


def asked(hub, member: dict, at: str, run_id: str) -> dict:
    """The run of an asking of ``member``'s own at the record ``at``."""
    from .hub import NotFound
    run = hub.db.runs.get(run_id)
    if not run or run["workflow_id"] != WORKFLOW or run["version"] != 0 or run["started_by"] != member["id"] or run["ctx"]["picture"]["at"] != at:
        raise NotFound("there is no such asking for a picture")
    return run


def waits(hub, run: dict) -> bool:
    """Whether the agent has not answered yet."""
    return (hub.db.items.get(run["ctx"]["picture"]["item"]) or {}).get("status") == "open"


# ------------------------------------------------------------------------------------------------ the answer
def take(hub, agent: dict, item_id: str, said: dict) -> dict:
    """The agent's answer (:data:`SCHEMA`), or ``{"cannot": why}``. One that could not be drawn for the person is refused with what is wrong,
    and may be given again."""
    from .hub import Invalid
    item = hub.engine.item(item_id)
    run = hub.engine.run(item["run_id"])
    if item["kind"] != "notice" or run["workflow_id"] != WORKFLOW or not isinstance(said, dict):
        raise Invalid("this is not a picture to draw")
    hub.engine._require_eligible(agent, item)
    ask, who = run["ctx"]["picture"], _asker(hub, run)
    why = "Whoever asked may not open that any more." if who is None else " ".join(str(said.get("cannot") or "").split())[:MOST_SAID]
    answer = None
    if not why:
        try:
            with hub.reading_as(who):
                answer = checked(hub, who, said, ask.get("before"))
            if unchanged(answer, ask.get("before")) and (ask.get("failed") or answer["title"] == ask["before"]["title"]):
                raise RequestError([SAME])
        except RequestError as exc:
            raise Invalid("the picture could not be drawn", exc.plain) from None
    with hub.db:
        hub.track.append(agent, "picture.drawn" if answer else "picture.not_drawn", f"item:{item_id}", run_id=run["id"], cause=item["cause"],
                         data={"with": "code" if answer["code"] else answer["chart"]} if answer else {})
        hub.db.items.set(item_id, {"status": "done", "claimed_by": agent["id"], "updated_at": utcnow()})
        hub.db.runs.set(run["id"], {"ctx": {**run["ctx"], "picture": {**ask, "answer": answer, "why": why}}, "updated_at": utcnow()})
    return {"taken": answer is not None}


SAME = "the picture is as it was, and something of it was to be different"


def unchanged(answer: dict, before: dict | None) -> bool:
    """Whether an answer to a change asks for the same data and draws it the same, whatever it is called."""
    of = lambda p: ([{k: v for k, v in r.items() if v and (k, v) != ("place", HERE)} for r in p["data"]], p.get("chart") or "", p.get("code") or "")   # noqa: E731
    return bool(before) and of(answer) == of(before)


def checked(hub, who: dict, said: dict, before: dict | None = None, *, places: bool = False, redrawn: bool = True) -> dict:
    """The picture ``said`` (:data:`SCHEMA`) as it is kept, once it could be drawn for ``who``. Raises :class:`RequestError`; its ``plain``
    words name no record. ``before``: the picture it changes. ``places``: a request may name a place, for one who reads as ``who`` does.
    ``redrawn``: False when what draws it stays as it is, and isn't said."""
    title, chart, code = (str(said.get(k) or "").strip() for k in ("title", "chart", "code"))
    raw = [{k: str(r.get(k) or "").strip() for k in data_request.KEYS} for r in said.get("data") or [] if isinstance(r, dict)]
    asks = data_request.parse([{k: v for k, v in r.items() if v} for r in raw])
    problems, plain, columns = [], [], {}
    for n, (q, r) in enumerate(zip(asks, raw)):
        if places and r["place"]:   # it said which
            r["place"] = q.place
        elif q.place not in (HERE, EVERYWHERE):
            problems.append(f"{q.name}: its place is {HERE} or {EVERYWHERE}")
            plain.append(problems[-1])
        elif q.place == HERE:
            r["place"] = _chosen_place(before, len(raw), n)
        try:
            columns[q.name] = data_request.shape(hub, who, q)
        except RequestError as exc:
            problems += [f"{q.name}: {p}" for p in exc.problems]
            plain += [f"{q.name}: {p}" for p in exc.plain]
    more = [] if title else ["title: say what the picture shows"]
    if chart in pictures.CHARTS and code:   # a small model gives both: Nova's own chart, where it can show the data
        chart, code = ("", code) if problems or pictures.lacking(asks, chart, None, columns) else (chart, "")
    if code and not re.search(r"\bfunction\s+draw\b|\bdraw\s*=(?!=)", code):
        more.append("code: it defines a function called draw")
    elif len(code) > drawings.MAX_CODE:
        more.append(f"code: at most {drawings.MAX_CODE:,} characters")
    elif redrawn and (chart not in ("", *pictures.CHARTS) or not (chart or code)):
        more.append(f"chart: {' or '.join(pictures.CHARTS)}, or else code")
    elif chart and not problems:
        more += pictures.lacking(asks, chart, None, columns)
    if problems or more:
        raise RequestError(problems + more, plain + more)
    return {"title": title[:120], "data": raw, "chart": chart, "code": code, "needs": _needs(columns, code) if code else []}


def _chosen_place(before: dict | None, many: int, n: int) -> str:
    """Where a request answered with ``here`` is about: the place a person chose for it in the picture being changed, which the agent was given
    as ``here``, when that picture has as many requests."""
    was = (before or {}).get("data") or []
    return (was[n].get("place") or HERE) if len(was) == many and was[n].get("place") != EVERYWHERE else HERE


def _needs(columns: dict[str, list], code: str) -> list[dict]:
    """The columns the code reads, as a drawing names them: those of the data whose name is a word in it."""
    words, kind = set(re.findall(r"[A-Za-z]\w*", code)), {k: name for name, kinds_ in drawings.KINDS.items() for k in kinds_}
    return [{"column": f"{q}.{c.name}" if len(columns) > 1 else c.name, "kind": kind[c.kind], "about": c.label}
            for q, cols in columns.items() for c in cols if c.name in words]


# ------------------------------------------------------------------------------------------------ what the person has of it
def picture(hub, member: dict, run: dict, kind: str) -> tuple[dict, drawings.Code | None]:
    """The answer as the record it would be saved as, and the code that would draw it."""
    ask = run["ctx"]["picture"]
    a, rt = ask["answer"], hub.record_type(kind)
    was = hub.read_record(member, ask["at"], raw=True) if ask["at"].partition("/")[0] == kind else {
        "resourceType": kind, rt.owner["field"]: {"reference": ask["at"]}}
    rec = {**{k: v for k, v in was.items() if k not in pictures.DRAWN_FROM}, "title": a["title"], "data": _rows(a["data"]),
           "about": "\n\n".join(ask["words"])[-4000:], **({"chart": a["chart"]} if a["chart"] else {})}
    return rec, drawings.Code("", 0, a["code"], a["needs"], by_model=True) if a["code"] else None


def _rows(data: list[dict]) -> list[dict]:
    return [{k: v for k, v in r.items() if v} for r in data]


def save(hub, member: dict, run: dict, kind: str, title: str = "") -> str:
    """The answer made a picture by ``member``, or the picture it was asked for changed. Its code is a drawing of its own: written as a model
    acting for them, so every page says so, and a draft until a policy owner approves it. The picture's address."""
    from .hub import Invalid
    ask = run["ctx"]["picture"]
    if not ask.get("answer"):
        raise Invalid("there is no picture to save yet")
    if ask.get("saved"):   # pressed twice
        return ask["saved"]
    rec, _ = picture(hub, member, run, kind)
    with hub.db:
        ref = keep(hub, member, ask["at"], kind, {**ask["answer"], "title": title.strip() or rec["title"], "about": rec["about"]}, ask["agent"])
        hub.db.runs.set(run["id"], {"ctx": {**run["ctx"], "picture": {**ask, "saved": ref}}})
    return ref


def keep(hub, member: dict, at: str, kind: str, said: dict, by: str, *, cause: int | None = None, version: str | None = None) -> str:
    """The picture ``said`` (as :func:`checked` gives it, with ``about``) kept as ``member``'s: made at the record ``at``, or, when ``at`` is a
    picture, that one changed (the ``version`` that was read of it); without a chart or code, what draws it stays. ``by``: the agent or
    client that wrote it. The picture's address."""
    data = {"title": said["title"], "about": said["about"], "data": _rows(said["data"])}
    changes = at.partition("/")[0] == kind
    with hub.db:
        if said["code"]:
            data |= {"chart": None, "drawing": {"reference": _drawing(hub, member, data, said, at if changes else "", by, cause)}}
        elif said["chart"]:
            data |= {"chart": said["chart"], "drawing": None}
        if changes:
            hub.update_record(member, at, data, cause=cause, expected_version=version)
            return at
        owner = hub.record_type(kind).owner["field"]
        made = hub.create_record(member, kind, {**{k: v for k, v in data.items() if v}, owner: {"reference": at}}, cause=cause)
        return f"{made['resourceType']}/{made['id']}"


def _drawing(hub, member: dict, data: dict, said: dict, of: str, by: str, cause: int | None) -> str:
    """The drawing that holds the code: the draft of theirs that draws only the picture ``of`` when there is one, else a new one."""
    text = {"code": said["code"], "needs": said["needs"], "about": data["about"][-2000:]}
    was = schema.ref_of((hub.read_record(member, of, raw=True) if of else {}).get("drawing"))
    mine = drawings.draft(hub, member, was) if was else None
    with acting.acting_for(hub, member, by) as held:
        if mine is not None and drawings.in_force(hub, member, was) is None and hub.read_record(member, was, raw=True).get("status") == drawings.DRAFT \
                and [f"{p['resourceType']}/{p['id']}" for p in drawings.pictures(hub, member, was)[0]] == [of]:
            hub.update_record(held, was, text, cause=cause)
            return was
        made = hub.create_record(held, drawings.DRAWING_TYPE, {"name": data["title"][:120], **text}, cause=cause)
    return f"{drawings.DRAWING_TYPE}/{made['id']}"
