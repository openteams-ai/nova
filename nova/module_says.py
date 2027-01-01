"""What installing a module approves of the actions it brings in two files (#770): what each may read and write and for whom, as the page of
an action says of one the organization wrote. Said from the module's own files, so that it can be read before anything of it is in."""

from __future__ import annotations

from . import actions, remarks, workflows as wfmod

WORKFLOW_READS = "as the workflow reads, each type and field it names being told to an agent"
DOERS = "read as whoever does the step may"


def _uses(m) -> dict[str, list[str]]:
    """``{action id: where the module's own definitions name it, and for whom it is read there}``."""
    out: dict[str, list[str]] = {}

    def add(aid, words: str) -> None:
        if aid in m.action_sources and words not in out.setdefault(aid, []):
            out[aid].append(words)

    def walk(x, where: str) -> None:
        if isinstance(x, dict):
            for entry in x.get("context") or []:
                if isinstance(entry, str) and entry.startswith("action:"):
                    add(entry[len("action:"):], f"shows the step “{x.get('title') or x.get('id')}” of {where}, "
                                                f"{WORKFLOW_READS if x.get('as') == 'workflow' else DOERS}")
            if x.get("widget") == "list" or x.get("kind") == "list":
                add(x.get("action"), f"a list of {where}, read as the person looking may")
            add((x.get("trigger") or {}).get("start_check") if isinstance(x.get("trigger"), dict) else None,
                f"may refuse the start of {where}")
            add((x.get("trigger") or {}).get("start_note_check") if isinstance(x.get("trigger"), dict) else None,
                f"says something at the start of {where}")
            for v in x.values():
                walk(v, where)
        elif isinstance(x, list):
            for v in x:
                walk(v, where)

    for wid, src in m.workflow_sources.items():
        walk(remarks.loads(src), f"the workflow {wid}")
    for (kind, did), fragment in m.extensions.items():
        walk(fragment, f"the {kind} {did}")
    for kind, sources in (("screen", m.screen_sources), ("view", m.view_sources)):
        for did, src in sources.items():
            walk(remarks.loads(src), f"the {kind} {did}")
    for sid, skill in m.skills.items():
        add(skill.check, f"checks the answers of the skill {sid}, given what the answerer was shown and read")
    return out


def _fields(names) -> str:
    return ", ".join(names) or "only that they are there, and their state"


def code_says(m) -> list[str]:
    """One line for each action ``m`` brings in two files."""
    uses, out = _uses(m), []
    for aid, src in sorted(m.action_sources.items()):
        try:
            a = actions.parse(src)
        except wfmod.DefinitionError:
            continue   # refused where it is checked
        said = [f"works on {a.record}" + (f" and reads its {', '.join(a.reads)}" if a.reads else ", reading none of its fields")]
        said += [f"may ask for {t} records: {_fields(names)}" for t, names in sorted(a.asks.items())]
        said.append("writes nothing" if a.gives or not (a.writes_any() or a.fetches) else a.writes_in_words())
        if a.organization:
            said.append(f"is given the settings {', '.join(a.organization)}")
        if a.groups:
            said.append(f"may ask who is in {', '.join(a.groups)}")
        if a.fetches:
            said.append("may fetch from " + "; ".join(a.fetches_in_words()))
        if a.outside:
            said.append(f"what it shows holds words from outside the organization: {a.outside}")
        if a.agent_reads:
            said.append(f"agents get the files of {a.agent_reads} of a {a.record} only as it answers")
        for ref in a.limits_from:
            name = m.record_sources.get(ref, {}).get("name") or ref
            said.append(f"a space it makes takes the limit of the space {name} ({ref}), which the module brings for "
                        f"{', '.join(m.record_limits.get(ref, ()))}, as that space is limited when it is made")
        said += uses.get(aid, [])
        out.append(f"{a.title} ({aid}): {'; '.join(said)}")
    return out
