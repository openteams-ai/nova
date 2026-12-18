"""An agent's ``answer_sources`` as people read them (#77): in words and as a form, never in source notation.

The profile keeps each source in its text form (``type:Document@in_use``, ``files:Document/ab12``: ``Hub._check_answer_sources``,
what the API and MCP take). A page says it in words ("Documents in use", "the files of Visitors") and offers the types
of record as checkboxes; a source the form cannot show (one that names a record) is listed in words and kept as it is
when the form is saved."""
from __future__ import annotations

from html import escape as e

from .. import schema
from .. import sources as srcs
from ..hub import HubError

MANY = 8  # types listed in the form before it folds them into a <details>


def _parsed(raw) -> dict | None:
    try:
        return srcs.parse_source(raw)
    except srcs.SourceError:
        return None


def _plural(hub, tid: str) -> str:
    rt = hub.record_type_for_reading(tid)
    return (getattr(rt, "plural", None) or schema.plural_of(rt.label)) if rt is not None and rt.label else "records"


def _singular(hub, tid: str) -> str:
    rt = hub.record_type_for_reading(tid)
    return rt.label if rt is not None and rt.label else "record"


def _name_of(hub, me: dict, ref: str) -> str | None:
    """What the viewer is told the record is called, or ``None`` when they may not read it or it is gone. Never its id."""
    try:
        rec = hub.read_record(me, ref)
    except (HubError, KeyError, ValueError):
        return None
    name = (hub.title(rec) or "").strip()
    if not name or ref.split("/", 1)[1] in name:
        name = hub.key_of(ref) or ""
    return name or None


def words(hub, me: dict, raw) -> str:
    """One source in words, as plain text (escape it on a page)."""
    spec = _parsed(raw)
    if spec is None:
        return "a source that is not shown"
    in_use = bool(spec.get("in_use"))
    if spec["kind"] == "type":
        plural = _plural(hub, spec["type"])
        return plural[:1].upper() + plural[1:] + (" in use" if in_use else "")
    tid = spec["ref"].split("/", 1)[0]
    name = _name_of(hub, me, spec["ref"])
    if name is None:
        return f"{_singular(hub, tid)} (not shown)"
    text = {"record": f"the record {name}", "files": f"the files of {name}",
            "tree": f"{name} and what is filed under it"}[spec["kind"]]
    return text + (" (in use only)" if in_use else "")


def list_words(hub, me: dict, sources) -> str:
    """The list, in words, as plain text; ``the record only`` when it is empty."""
    return "; ".join(words(hub, me, s) for s in sources or ()) or "the record only"


def offered(hub, me: dict) -> list:
    """The types of record the form lists: not abstract, not a kind of member, ones the person may read."""
    return [t for t in hub.record_types().values()
            if not t.abstract and t.id not in hub.member_types() and hub.may_read(me, t.id)]


def _by_type(sources) -> dict:
    """``{type id: in_use}`` of the ``type:`` sources of a list."""
    out = {}
    for s in sources or ():
        spec = _parsed(s)
        if spec and spec["kind"] == "type":
            out[spec["type"]] = bool(spec.get("in_use"))
    return out


def kept(hub, me: dict, sources) -> list[str]:
    """The sources the form does not offer (a record's, a type's it does not list): kept as they are when it is saved."""
    shown = {t.id for t in offered(hub, me)}
    return [s for s in sources or () if (spec := _parsed(s)) is not None
            and not (spec["kind"] == "type" and spec["type"] in shown)]


def form(hub, me: dict, sources) -> str:
    """The form's fieldset: a checkbox for each type of record, and for one whose lifecycle has a state in use a second
    for only those in use; what it cannot show listed in words."""
    have, rows = _by_type(sources), []
    for t in offered(hub, me):
        plural = _plural(hub, t.id)
        uses = bool((getattr(t, "lifecycle", None) or {}).get("in_use"))
        rows.append(
            f'<li><label class="radio multi"><input type="checkbox" class="opt-input" name="answer_type" value="{e(t.id)}"'
            f'{" checked" if t.id in have else ""}> {e(plural[:1].upper() + plural[1:])}</label>'
            + (f' <label class="radio multi"><input type="checkbox" class="opt-input" name="answer_in_use" '
               f'value="{e(t.id)}"{" checked" if have.get(t.id) else ""}> only those in use</label>' if uses else "")
            + "</li>")
    listing = f'<ul class="plain">{"".join(rows)}</ul>' if rows else '<p class="muted">There are no types to choose.</p>'
    if len(rows) > MANY:
        listing = f'<details><summary>Types of record ({len(rows)})</summary>{listing}</details>'
    extra = kept(hub, me, sources)
    also = (f'<p class="muted">Also set outside this form, and kept as they are: '
            f'{e("; ".join(words(hub, me, s) for s in extra))}.</p>' if extra else "")
    return (f'<fieldset class="choices options"><legend>Answering a mention</legend>'
            f'<p class="muted">When someone mentions it, besides the record it is asked on, the agent may look in the '
            f'records of the types ticked here. Ticked none, it reads the record only. It finds only what it and the '
            f'person who asked may both read.</p>{listing}{also}</fieldset>')


def from_form(hub, me: dict, f: dict, sources) -> list[str]:
    """The list the form says: the types ticked (those only in use as such) and the sources it did not offer, kept."""
    def many(k):
        v = f.get(k, [])
        return v if isinstance(v, list) else ([v] if v else [])
    ticked, use = set(many("answer_type")), set(many("answer_in_use"))
    out = [f"type:{t.id}" + (srcs.IN_USE if t.id in use else "") for t in offered(hub, me) if t.id in ticked]
    return out + kept(hub, me, sources)
