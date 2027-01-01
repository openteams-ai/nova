"""Steps that read a record some group that takes them may not open. Having work gives no right to see: such a record is left out of what
the step gives (``engine._build_step_view``), and where the step reads a whole access class the class check refuses the work
(``Hub.reads_given``). That is said, never refused: to whoever approves a workflow or a permission specification, and in Setup to the policy
owners, so that an organization which was running before reads it there; no upgrade widens who may view. A step that reads no record by a
``record:`` entry (only what it names, a provider's words among them) is given with the record not named, and is no warning."""
from __future__ import annotations

from . import permission_lines as lines
from . import field_lines, schema, specifications

EVERYONE = lines.EVERYONE
HERE = "this specification"
ENTRY = "record:"


def unopened(hub, ref: str, said: list[dict], workflows: list, where: str = HERE, *, unsaid: bool = True) -> list[str]:
    """A sentence for each step with a ``record:`` entry, group that takes it and kind of record the entry gives that the permission
    specification ``ref``, with the lines ``said``, does not let the group view. ``where``: how the sentence names it. ``unsaid``: also of a
    type that no line is about (else only for Standard, as a space that follows another specification holds none of them)."""
    scope = {rt.id for rt in lines.scope(hub, ref)}
    of = lines.by_type_of(said)
    out: dict[str, None] = {}
    for wf in workflows:
        about = [rt for rt in hub.record_types().values() if (rt.workflow or {}).get("id") == wf.id] or [hub.record_type(wf.record or "")]
        about = [rt for rt in about if rt is not None]
        for step in wf.steps:
            given = {c[len(ENTRY):] for c in step.context if c.startswith(ENTRY) and not c.startswith(ENTRY + field_lines.PREFIX)}
            if step.kind not in ("task", "gate") or not given:
                continue
            given = {x for cls in given for x in step.gives(cls)}
            for rt in [*about, *([] if step.own_record_only else _about(hub, about))]:
                if rt.abstract or rt.id not in scope or hub.context_class(rt.id) not in given:
                    continue
                line = of(rt)
                if line is None and said and not unsaid and ref != lines.STANDARD:
                    continue
                viewers = lines.on(line, "view") if said else set(hub.scheme_lists(rt.data_class).get("view") or [])
                for g in hub.work_takers(step, wf.record):
                    if g in viewers or viewers and (g == EVERYONE or EVERYONE in viewers and not hub.role_agents_only(g)):
                        continue
                    out[f"The step “{step.title}” goes to the group {hub.group_words(g)}, which may not open {schema.mid_sentence(rt.plural)} "
                        f"in {where}: they are not given what the step reads of them"] = None
    return list(out)


def _about(hub, subjects: list) -> list:
    """The types whose records may be about a record of one of ``subjects`` (a reference field with ``rel`` subject)."""
    ids = {rt.id for rt in subjects}
    return [rt for rt in hub.record_types().values() if rt.id not in ids
            and any(f.get("rel") == "subject" and any(hub.is_a(x, t) for x in ids for t in f.get("target") or []) for f in rt.fields)]


def in_use(hub, workflows: list) -> list[str]:
    """:func:`unopened` for each permission specification that something here goes by, each named."""
    others = set(lines.elsewhere(hub).values())
    out: dict[str, None] = {}
    for ref in [*dict.fromkeys([lines.STANDARD, lines.usual(hub), *sorted(others)])]:
        said = specifications.says(hub, ref)
        if said is None:
            if ref != lines.STANDARD:
                continue
            said = {"name": "Standard", "lines": []}
        # a type goes by the usual one where its records are in no space, and by another where a space follows it
        held = lines.held(hub)
        kinds = [wf for wf in workflows if (rt := hub.record_type(wf.record or "")) is not None
                 and (ref == lines.usual_for(hub, rt.id) or ref in others and rt.id in held)]
        out.update(dict.fromkeys(unopened(hub, ref, said.get("lines") or [], kinds, f"the permission specification {said.get('name')}", unsaid=False)))
    return list(out)
