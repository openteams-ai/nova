"""The sources of an agent's ``answer_sources`` (#77) and of a workflow step's ``sources`` as people read and choose them: in
words, never in source notation.

The profile keeps each source in its text form (``type:Document@in_use``, ``files:Document/ab12``: ``Hub._check_answer_sources``,
what the API and MCP take). A page says it in words ("Documents in use", "the files of Visitors"). The agent's form lists the
types of record, and the records already chosen that the person may read, as boxes to tick; the page's script puts a search and a
dropdown in their place (``pickLists`` in ``assets.py``), which also finds any other record (``GET /api/sources/suggest``). A
source the person may not read is listed as not shown, and kept as it is when the form is saved. The workflow editor chooses a
step's sources with the same control and the same words (:func:`offer_types`, :func:`offer_record`, :func:`said_in`)."""
from __future__ import annotations

import hashlib
from html import escape as e

from .. import schema
from .. import sources as srcs
from ..hub import HubError
from .picker import from_attr

MANY = 8  # boxes listed in the form before it folds them into a <details>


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


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _of_record(kind: str, name: str, in_use: bool = False) -> str:
    return {"record": f"the record {name}", "files": f"the files of {name}",
            "tree": f"everything in {name}"}[kind] + (" (in use only)" if in_use else "")


def words(hub, me: dict, raw) -> str:
    """One source in words, as plain text (escape it on a page)."""
    spec = _parsed(raw)
    if spec is None:
        return "a source that is not shown"
    in_use = bool(spec.get("in_use"))
    if spec["kind"] == "type":
        return _cap(_plural(hub, spec["type"])) + (" in use" if in_use else "")
    tid = spec["ref"].split("/", 1)[0]
    name = _name_of(hub, me, spec["ref"])
    if name is None:
        return f"{_singular(hub, tid)} (not shown)"
    return _of_record(spec["kind"], name, in_use)


def list_words(hub, me: dict, sources) -> str:
    """The list, in words, as plain text; ``the record only`` when it is empty."""
    return "; ".join(words(hub, me, s) for s in sources or ()) or "the record only"


def offered(hub, me: dict) -> list:
    """The types of record the form lists: not abstract, not a kind of member, ones the person may read."""
    return [t for t in hub.record_types().values()
            if not t.abstract and t.id not in hub.member_types() and hub.may_read(me, t.id)]


def _has_in_use(rt) -> bool:
    return bool((getattr(rt, "lifecycle", None) or {}).get("in_use"))


def _ways(hub, rt) -> list[tuple[str, bool]]:
    """How much of a record of the type a source may take, as ``(kind, in_use)``, the likeliest first: everything in it, for one
    that may hold others (a space, a folder); the record; its files, for a type with a field for one. Each once more for only
    what is in use, where the type's lifecycle names such a state (a step that asks it of any other type is refused)."""
    kinds = ["tree"] if srcs.may_hold(hub, rt) else []
    kinds += ["record"] + (["files"] if any(f["type"] == "attachment" for f in rt.fields) else [])
    return [(k, use) for use in ((False, True) if _has_in_use(rt) else (False,)) for k in kinds]


def offer_types(hub, me: dict) -> list[dict]:
    """The types of record a source may be every record of, for the control that chooses one: ``{title, reach: [{value, words}]}``
    where ``value`` is the source's text form and ``words`` what the choice is called."""
    out = []
    for t in offered(hub, me):
        ids = [f"type:{t.id}"] + ([f"type:{t.id}{srcs.IN_USE}"] if _has_in_use(t) else [])
        out.append({"title": _cap(_plural(hub, t.id)), "from": hub.origin("type", t.id), "reach": [{"value": x, "words": words(hub, me, x)} for x in ids]})
    return out


def offer_record(hub, rec: dict, name: str) -> dict | None:
    """One record found by a search, as :func:`offer_types` gives a type, with ``about``: its kind and its key. ``rec`` as the
    person may see it. None for a record that is no source (a member of the organization)."""
    rt = hub.record_type(rec.get("resourceType") or "")
    if rt is None or rt.id in hub.member_types():
        return None
    ref, key = f"{rt.id}/{rec['id']}", (rec.get("meta") or {}).get("key") or ""
    return {"title": name, "about": " · ".join(x for x in (rt.label, key) if x),
            "reach": [{"value": f"{kind}:{ref}{srcs.IN_USE if use else ''}", "words": _cap(_of_record(kind, name, use))}
                      for kind, use in _ways(hub, rt)]}


def said_in(hub, me: dict, workflow) -> dict[str, str]:
    """Each source the steps of a workflow's document name, by its text form, in words: what the editor calls them."""
    out: dict[str, str] = {}
    states = workflow.get("state") if isinstance(workflow, dict) else None
    for st in states if isinstance(states, list) else ():
        work = st.get("work") if isinstance(st, dict) else None
        for w in work if isinstance(work, list) else ():
            got = w.get("sources") if isinstance(w, dict) else None
            for raw in got if isinstance(got, list) else ():
                if (spec := _parsed(raw)) is not None:
                    out[srcs.source_id(spec)] = _cap(words(hub, me, raw))
    return out


def _token(source: str) -> str:
    """What the form calls a source that names a record: never its notation, which a page does not show."""
    return hashlib.sha256(source.encode()).hexdigest()[:16]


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


def _named(hub, me: dict, source: str) -> bool:
    """Whether the form may offer to take the source away: the person is told what it is."""
    spec = _parsed(source)
    return bool(spec) and (spec["kind"] == "type" or _name_of(hub, me, spec["ref"]) is not None)


def form(hub, me: dict, sources) -> str:
    """The form's fieldset: a checkbox for each type of record, and for one whose lifecycle has a state in use a second
    for only those in use; one, ticked, for each record chosen that the person may read; what it may not show them listed in
    words. The script draws it as a search and a dropdown over the same boxes."""
    have, rows = _by_type(sources), []
    for t in offered(hub, me):
        title = _cap(_plural(hub, t.id))
        rows.append(
            f'<li data-pick-row="{e(title)}"{from_attr(hub.origin("type", t.id))}><label class="radio multi"><input type="checkbox" class="opt-input" name="answer_type" '
            f'value="{e(t.id)}"{" checked" if t.id in have else ""}> {e(title)}</label>'
            + (f' <label class="radio multi"><input type="checkbox" class="opt-input" name="answer_in_use" '
               f'value="{e(t.id)}"{" checked" if have.get(t.id) else ""} data-words="{e(title)} in use"> only those in use</label>'
               if _has_in_use(t) else "")
            + "</li>")
    extra = kept(hub, me, sources)
    named = [s for s in extra if _named(hub, me, s)]
    for s in named:
        text = words(hub, me, s)
        rows.append(f'<li data-pick-row="{e(_cap(text))}"><input type="hidden" name="answer_listed" value="{_token(s)}">'
                    f'<label class="radio multi"><input type="checkbox" class="opt-input" name="answer_keep" value="{_token(s)}" '
                    f'checked> {e(text)}</label></li>')
    listing = f'<ul class="plain">{"".join(rows)}</ul>' if rows else '<p class="muted">There are no types to choose.</p>'
    if len(rows) > MANY:
        listing = f'<details><summary>What it may look in ({len(rows)})</summary>{listing}</details>'
    rest = [s for s in extra if s not in named]
    also = (f'<p class="muted">Also set, and kept as they are: {e("; ".join(words(hub, me, s) for s in rest))}.</p>'
            if rest else "")
    return (f'<fieldset class="choices options"><legend>Answering a mention</legend>'
            f'<p class="muted">When someone mentions it, besides the record it is asked on, the agent may look in what is '
            f'chosen here. With nothing chosen, it reads the record only. It finds only what it and the '
            f'person who asked may both read.</p>'
            f'<div class="pick-from" data-pick-list="What it may look in" data-pick-hint="Search types and records" '
            f'data-pick-url="/api/sources/suggest" data-pick-add="answer_source">{listing}</div>{also}</fieldset>')


def from_form(hub, me: dict, f: dict, sources) -> list[str]:
    """The list the form says: the types ticked (those only in use as such), the sources it did not offer or offered and are
    still ticked, and the records the search added (``answer_source``, each in its text form)."""
    def many(k):
        v = f.get(k, [])
        return v if isinstance(v, list) else ([v] if v else [])
    ticked, use = set(many("answer_type")), set(many("answer_in_use"))
    out = [f"type:{t.id}" + (srcs.IN_USE if t.id in use else "") for t in offered(hub, me) if t.id in ticked]
    gone = set(many("answer_listed")) - set(many("answer_keep"))
    return out + [s for s in kept(hub, me, sources) if _token(s) not in gone] + [str(s) for s in many("answer_source")]
