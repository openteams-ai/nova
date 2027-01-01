"""An organization's own version of what a module's data provider gives a step (#769): an own action ``provider.<name>``.

It is an action that shows a step (``nova/context_actions.py``) and stands in for ``provider:<name>`` on the steps that name it, and
nowhere else. **It gives no more than the module's is declared to give** (``PROVIDER_GIVES``):

- it reads as whoever does the step, never as the workflow;
- it reads records of the declared types (``of``, and ``reads``: those the module's only looks at), or of types under them, and
  no organization setting, group or agent;
- where the module's holds words from outside (``OUTSIDE``), it says ``outside`` too.

Any field of those types that the doer may open it may give: the sentence of what it gives is its author's, and a person judges it
beside the module's. Where a step takes a part of the module's answer by name, no version stands in (:func:`barred`).

A run keeps the version it began with. The module's checks of the step's answer are still given the module's own (:func:`for_checks`)."""

from __future__ import annotations

from . import actions as actionsmod, context_actions, schema, visibility

PREFIX = "provider."


def aid(name: str) -> str:
    return PREFIX + name


def name_of(aid: str) -> str:
    """The provider the action ``aid`` is a version of, or ""."""
    return aid[len(PREFIX):] if aid.startswith(PREFIX) else ""


def entry(name: str) -> str:
    """The context entry a step is given a version's answer under."""
    return context_actions.PREFIX + aid(name)


def part_of(hub, name: str):
    """The module or connector here that brought the provider ``name``, or None."""
    return next((p for p in (*hub.pack.modules, *hub.pack.connectors) if name in p.providers), None) if hub.pack and name else None


def words(hub, name: str) -> str:
    return (hub.pack.provider_words.get(name) if hub.pack else None) or name.replace("-", " ")


def uses(hub, name: str) -> list[tuple]:
    """``[(workflow, step)]`` of the workflows in force that name the provider."""
    return [(w["workflow"], s) for w in hub.workflows() for s in w["workflow"].steps if name in context_actions.providers_of(s)]


def barred(hub, step, name: str) -> str | None:
    """Why no version can stand in for the provider on this step, in words that follow a workflow's title."""
    own = f"provider:{name}"

    def taken(text) -> bool:
        return str(text or "") == own or str(text or "").startswith(own + ".")

    if step.in_parts and taken(step.in_parts.get("over")):
        return "works through a part of it, piece by piece"
    if taken(step.fields_from):
        return "makes its form from a part of it"
    if step.subtasks == own:
        return "lists what is left of it as sub-tasks"
    if any(taken(f.get("lines_for")) for f in step.fields):
        return "asks an answer for each line of a part of it"
    if any(taken(f.get("choices_from")) for f in step.fields):
        return "offers a part of it as choices"
    if name in step.warns():
        return "warns whoever does a step with it"
    if step.skill and context_actions._has_check(hub, step.skill):
        return "has a check of the answer that is given it"
    return None


def cannot(hub, name: str) -> str | None:
    """Why no version of the module's provider can stand in for it, whatever it says, or None."""
    part = part_of(hub, name)
    if part is None:
        return "No module here brings it"
    if name not in hub.pack.provider_gives:
        return (f"{part.organization.get('name') or part.id} does not say what this gives a step, so no version of yours can stand in "
                f"for it yet")
    return None


def beyond(hub, name: str, a, part=None) -> list[str]:
    """Where the version ``a`` would give more than the module's provider is declared to give, in words. Asked when it is proposed
    and approved, and again each time it is worked out: a module's upgrade may declare less. ``part``: the module as it is coming,
    in place of what is in force."""
    if part is None and (why := cannot(hub, name)):
        return [why]
    said = part.provider_gives.get(name) if part else hub.pack.provider_gives[name]
    if said is None:
        return ["the module no longer says what this gives a step"]
    outside = name in ((part.outside if part else hub.pack.outside) or {})
    of = [t for t in (*said["of"], *said.get("reads", ())) if hub.record_type(t) is not None]
    kinds = " or ".join(hub.record_type(t).label for t in of) or "no record"
    out = [f"{key}: the module’s is declared to give of {kinds} only, and this reads {t}"
           for key, types in (("record", [a.record] if a.reads else []), ("asks", sorted(a.asks)))
           for t in types if not any(hub.is_a(t, x) for x in of)]
    out += [f"{key}: a version of a provider is given none: the module’s is declared to give of records only"
            for key, has in (("organization", a.organization), ("groups", a.groups), ("active", a.active_fields()),
                             ("asks_agents", a.asks_agents), ("asks_shown", a.asks_shown)) if has]
    if outside and not a.outside:
        out.append('outside: the module’s holds words from outside the organization, so yours says "outside" too: what they are and who wrote them')
    return out


def problems(hub, name: str, a) -> list[str]:
    """Why the action ``a`` cannot be a version of the provider ``name``."""
    if why := cannot(hub, name):
        return [why]
    out = []
    if not a.provider_gives:
        out.append("provider_gives: say in one line what yours gives a step: its approver reads it beside the module’s")
    if why := context_actions.unfit(a):
        out.append(f"it cannot show a step: {why}")
    if a.output:
        out.append("output: what it gives a step is what run returns, as \"sections\": leave output out")
    return out + beyond(hub, name, a)


def step_problems(hub, wf) -> list[str]:
    """Why a step of the workflow cannot be given the version in force of a provider it names."""
    out, held = [], None
    for s in wf.steps:
        for name in context_actions.providers_of(s):
            if not (got := context_actions.in_force(hub, aid(name))):
                continue
            where = f"step {s.id}: your organization has its own version of provider:{name}"
            if why := barred(hub, s, name):
                out.append(f"{where}, and this step {why}: go back to the module’s first")
            elif got[0].reads and not (wf.record and hub.is_a(wf.record, got[0].record)):
                out.append(f"{where}, which reads fields of a {got[0].record}, and the workflow is about {wf.record or 'no record'}")
            if not got[0].outside:   # as for an own action a step names: what holds words from outside is not passed on unsaid
                held = context_actions.outside_fields(hub) if held is None else held
                if met := context_actions.unsaid(hub, got[0], held):
                    t, field, by = met
                    out.append(f"{where}, which reads {field} of {t}, which holds words from outside the organization (written by {by}), "
                               f'so its definition has to say "outside": what they are and who wrote them')
    return out


# ------------------------------------------------------------------------------------------------ at work
def pins(hub, wf) -> dict[str, int]:
    """``{"provider.<name>": version}`` in force for the providers the workflow's steps name: what a run that starts now keeps."""
    named = sorted({aid(n) for s in wf.steps for n in context_actions.providers_of(s)})
    return {r["action_id"]: r["version"] for r in hub.db.action_versions.find({"action_id": {"$in": named}, "status": "active"})} if named else {}


def standing(run: dict, name: str) -> int | None:
    """The version of the organization's that the run is given in place of the provider, or None: the module's."""
    return visibility.own_pins(run).get(aid(name))


def for_checks(engine, view: dict, run: dict, step, member: dict) -> dict:
    """``view`` with what the module's own provider gives, for the module's code that checks the step's answer: it reads what the step
    is given by the provider's name, and a version that gives something else does not loosen what is asked of the answer. It is a copy,
    and is shown to nobody."""
    stood = [c[9:] for c in step.context if c.startswith("provider:") and standing(run, c[9:])]
    if not stood:
        return view
    added = {f"provider:{n}": engine.hub.pack.providers[n](engine, run, step, member) for n in stood if n in engine.hub.pack.providers}
    return {**view, "context": {**view["context"], **added}}


def in_use(hub, step) -> list:
    """The versions, as ``actions.Action``, of the providers the step's context names that a run may be given now or is still to be
    given: the one in force, and those runs under way began with."""
    named = [aid(c[9:]) for c in step.context if c.startswith("provider:")]
    if not named:
        return []
    rows = list(hub.db.action_versions.find({"action_id": {"$in": named}, "status": {"$in": ["active", "retired"]}}))
    if any(r["status"] == "retired" for r in rows):
        pinned = {(k, v) for run in hub.db.runs.find({"status": "running"}, fields=["ctx"])
                  for k, v in visibility.own_pins(run).items() if k in named}
        rows = [r for r in rows if r["status"] == "active" or (r["action_id"], r["version"]) in pinned]
    return [actionsmod.parse(r["source"]) for r in rows]


def versions(hub, step) -> list:
    """Every version ever approved, as ``actions.Action``, of the providers the step's context names: what any run may be given."""
    named = [aid(c[9:]) for c in step.context if c.startswith("provider:")]
    if not named:
        return []
    rows = hub.db.action_versions.find({"action_id": {"$in": named}, "status": {"$in": ["active", "retired"]}})
    return [actionsmod.parse(r["source"]) for r in rows]


def said_to_approver(hub, actor: dict, a, name: str) -> list[str]:
    """What ``actor``, who approves the version ``a``, reads of it beside the module's. A workflow they may not open is not named."""
    if not (part := part_of(hub, name)) or not (said := hub.pack.provider_gives.get(name)):
        return []
    from . import web_access
    types = " and ".join(hub.record_type(t).plural.lower() for t in [*([a.record] if a.reads else []), *a.asks]
                         if hub.record_type(t) is not None) or "no record"
    out = [f"It stands in for what the {part.id} module gives a step as “{words(hub, name)}”.",
           f"The module’s is given as: {said['gives']}.",
           f"Yours says it gives: {a.provider_gives}",
           f"Yours may give any field it lists of {types}, to whoever does the step and may open it."]
    if looked := [hub.record_type(t).plural.lower() for t in said.get("reads", ()) if hub.record_type(t) is not None
                  and any(hub.is_a(x, t) and not any(hub.is_a(x, y) for y in said["of"]) for x in [*([a.record] if a.reads else []), *a.asks])]:
        out.append(f"The module’s only looks at {' and '.join(looked)} to work out what it gives; yours may give any field it lists of them.")
    if not said["asks"]:
        out.append("The module’s may give what whoever does the step may not open; yours won’t.")
    named, shut = [], []
    for wf, s in uses(hub, name):
        if web_access.agent_may(s):
            (shut if hub.definition_shut(actor, "workflow", wf.id) else named).append((wf, s))
    agents = list(dict.fromkeys(f"“{s.title or s.id}” of “{wf.title}”" for wf, s in named))
    if shut:
        agents.append(f"{schema.counted(len(shut), 'step')} of workflows you may not open")
    if agents:
        out.append(f"What it gives goes to the agent that does {', '.join(agents)}.")
    return out


def cannot_reach(hub, name: str) -> str:
    """Before a version is written: what it may read, and what the module's has that it cannot."""
    said = hub.pack.provider_gives.get(name) if hub.pack else None
    if said is None:
        return ""
    def plurals(types) -> str:
        return " and ".join(rt.plural.lower() for t in types if (rt := hub.record_type(t)) is not None)

    kinds = plurals([*said["of"], *said.get("reads", ())]) or "no records"
    text = f"A version of yours reads records of {kinds} only, as whoever does the step may."
    if looked := plurals(said.get("reads", ())):
        text += f" The module’s only looks at {looked} to work out what it gives."
    if said.get("beyond"):
        text += f" It cannot reach what the module’s also uses: {'; '.join(said['beyond'])}."
    return text
