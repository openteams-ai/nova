"""What a new version of a definition changes in who sees something or may do it, each in one plain sentence, for whoever approves the
version: ``Hub.impact_of`` of a record type and a view, ``Hub.agent_impact_of`` of a workflow. (A type that moves to another scheme, or
whose records become scopes or fall under one, is said there, with how many records it is.)

Who may do what is otherwise the access lists', which are not a definition's and are changed by themselves. ``groups``: some groups'
names in words, by their ids (``Hub.group_words``); ``types``: a record type's label, by its id."""

from __future__ import annotations


def of_fields(old, new) -> list[str]:
    """The fields that both versions of a type have and that are seen and changed by another scheme than they were."""
    def own(rt, f):
        return f.get("data_class") if f.get("data_class") != rt.data_class else None
    was, out = {f["name"]: f for f in old.fields}, []
    for f in new.fields:
        if f["name"] not in was or (a := own(old, was[f["name"]])) == (b := own(new, f)):
            continue
        out.append(f"{f['label']} moves to the {b} scheme from {f'the {a} scheme' if a else 'that of its record'}: who may see and change it changes." if b else
                   f"{f['label']} is in no scheme of its own any more (it was in {a}): everyone who may see the record sees it.")
    return out


def of_records(old, new, groups, types) -> list[str]:
    """Whom a type's records are limited to: the people and groups they list (``members``), and what they fall under (``access``, or
    what they belong to: ``owner``)."""
    def label(rt, name):
        return (rt.field(name) or {}).get("label") or name
    out, a, b = [], old.members, new.members
    everyone = f"everyone who may read {new.data_class} sees them" + (
        ", as far as what they are under allows" if new.access or new.owner else "")
    if a and not b:
        out.append(f"{label(old, a.field)} no longer says who sees a record: each stays limited to those it is limited to now, until somebody "
                   f"changes that on its page.")
    if a and b:
        if a.field != b.field:
            out.append(f"The people a record is limited to are those in {label(new, b.field)} instead of {label(old, a.field)}.")
        if set(a.override) != set(b.override):
            out.append(f"Every one of its records is reached by {groups(b.override)} instead of {groups(a.override)}, whoever it lists.")
        if a.restricted != b.restricted:
            out.append(f"Every one of its records is limited to its people, instead of only those with {label(old, a.restricted)} on."
                       if not b.restricted else
                       f"Only a record with {label(new, b.restricted)} on is limited to its people, instead of "
                       + (f"one with {label(old, a.restricted)} on." if a.restricted else f"every one: of the others, {everyone}."))
        if a.roles != b.roles:
            out.append(f"The groups a record names in {label(old, a.roles)} no longer reach it." if not b.roles else
                       f"A record is reached by the groups it names in {label(new, b.roles)}"
                       + (f" instead of {label(old, a.roles)}." if a.roles else " too."))
    if old.access and not new.access:
        out.append(f"Its records no longer fall under the {label(old, old.access).lower()} they name"
                   + ("." if new.members else f": {everyone}."))
    elif old.access and old.access != new.access:
        out.append(f"Its records fall under the {label(new, new.access).lower()} they name instead of the {label(old, old.access).lower()}: "
                   f"who sees each of them changes.")
    x, y = ([types(t) for t in (rt.owner or {}).get("target") or []] for rt in (old, new))
    if set(x) != set(y):
        out.append(f"Its records belong to {' or '.join(y) or 'nothing'} instead of {' or '.join(x) or 'nothing'}: who sees what they "
                   f"belong to is who sees them.")
    return out


def of_view(old, new, groups) -> list[str]:
    if set(old.roles) == set(new.roles):
        return []
    return [f"It is for {groups(new.roles) if new.roles else 'everyone'} instead of {groups(old.roles) if old.roles else 'everyone'}."]


def while_in(state: str, locked: bool, edits: list[str], comments: list[str]) -> str:
    """"While Review: nobody edits; whoever it was given to comments in its file.": what holds in one state. ``edits``,
    ``comments``: whom each rule names, in words; a record passes every one."""
    said = ["nobody edits"] if locked else [f"only {' and '.join(edits)} edits"] if edits else []
    if comments:
        said.append(f"only {' and '.join(comments)} comments in its file")
    return f"While {state}: {'; '.join(said)}."


def of_states(old, new, label, words) -> list[str]:
    """What a version of a workflow changes in who edits or comments while a record is in a state (``edit_by``, ``comment_by`` on the state;
    ``old``: None for a first version). Each only narrows what the permission specification gives. ``label``: a state's words by
    its id; ``words``: whom a rule names."""
    def rules(wf):
        return {s["id"]: {k: s[k] for k in ("edit_by", "comment_by") if s.get(k)} | {"locked": bool(s.get("locked"))}
                for s in ((wf.shape or {}).get("states") or [] if wf is not None else [])}
    was, out = rules(old), []
    for sid, now in rules(new).items():
        had = was.get(sid, {})
        if all(had.get(k) == now.get(k) for k in ("edit_by", "comment_by")):
            continue
        if now.get("edit_by") or now.get("comment_by"):
            out.append(while_in(label(sid), now["locked"], [words(now["edit_by"])] if now.get("edit_by") else [],
                                [words(now["comment_by"])] if now.get("comment_by") else []))
        gone = [w for k, w in (("edit_by", "edits"), ("comment_by", "comments in its file")) if had.get(k) and not now.get(k)]
        if gone:
            out.append(f"While {label(sid)}: the workflow no longer says who {' or '.join(gone)}; the permission specification alone does.")
    return out


def of_workflow(old, new, groups, ways) -> list[str]:
    """The groups that take a way out, and those the workflow itself names. ``ways``: a version's ways out, ``{id: (its words, the
    groups that take it)}``: whose they are is the access lists', by the way's id, so a version changes it with a way out that is
    new or a record type that is another. (Who a piece of work goes to follows, and ``agent_impact_of`` says it.)"""
    out, was = [], ways(old)
    for wid, (said, now) in ways(new).items():
        if wid not in was:
            out.append(f"There is a new way out, {said}: it is taken by {groups(now)}.")
        elif set(now) != set(was[wid][1]):
            out.append(f"The way out {said} is taken by {groups(now)} instead of {groups(was[wid][1])}.")
    before = {s.id: s for s in old.steps}
    for s in new.steps:
        if (o := before.get(s.id)) is None:
            continue
        if set(s.reassign_by) != set(o.reassign_by):
            usual = "the group told when it is late"
            out.append(f"'{s.title}' is given to someone else by {groups(s.reassign_by) if s.reassign_by else usual} instead of "
                       f"{groups(o.reassign_by) if o.reassign_by else usual}.")
        if s.escalate_to != o.escalate_to:
            out.append(f"When '{s.title}' is late, it is told to {groups([s.escalate_to] if s.escalate_to else [])} instead of "
                       f"{groups([o.escalate_to] if o.escalate_to else [])}: who is told may give it to someone else.")
        if s.people_role != o.people_role:
            usual = "the groups that take it"
            out.append(f"When an agent does not finish '{s.title}', it goes to {groups([s.people_role]) if s.people_role else usual} instead "
                       f"of {groups([o.people_role]) if o.people_role else usual}.")
    if set(new.cancel_by) != set(old.cancel_by):
        out.append(f"Once their work is taken up, only {groups(new.cancel_by)} may cancel a run"
                   + (f", instead of {groups(old.cancel_by)}." if old.cancel_by else ", not whoever started it.") if new.cancel_by else
                   f"Whoever started a run may cancel it until its end: it is no longer kept to {groups(old.cancel_by)}.")
    return out
