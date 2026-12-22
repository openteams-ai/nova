"""The workflow editor's model, written out as the JSON a workflow is authored in.

The visual editor (``editor`` in ``assets.py``) edits a workflow as the document ``remarks.raw`` reads from its text:
``start``, ``state`` with its ``work``, and ``edge`` with its ``do`` (see
``nova/states.py``). It sends that document here, and the hub writes the text: the same text is checked as it
is edited, shown in the text tab, and proposed. Keys the editor has no control for are kept as they were read.

A workflow in the old form (a list of ``[[steps]]``) is not opened in the editor: it says so and offers the text.
"""

from __future__ import annotations

import json

from .. import expr, remarks

HEAD = ("id", "title", "record", "summary")
DROP_FALSE = {"persons_only", "required"}  # false is what leaving them out says
CONDITIONS = ("when", "until", "agent_criteria")


def is_old_form(data) -> bool:
    """Whether a workflow's document is written in the old form, as a list of steps, rather than states and edges."""
    return isinstance(data, dict) and "steps" in data and not ("state" in data or "start" in data or "edge" in data)


def _clean(v):
    """What the editor's model says, without what an empty control leaves behind (blank text, empty lists). ``params`` stay
    as they are: there a blank is a value (``"set": {"returned_because": ""}`` clears the field)."""
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if str(k).startswith("_"):
                continue
            x = x if k == "params" else _clean(x)
            if x is None or (isinstance(x, (str, list, dict)) and not x) or (x is False and k in DROP_FALSE):
                continue
            out[str(k)] = x
        return out
    if isinstance(v, list):
        return [_clean(x) for x in v if x is not None]
    return v


def _aot(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def editor_text(model: dict) -> str:
    """The workflow's text (JSON, the one layout of ``remarks.dumps``) from the editor's model: its own keys, its tables
    (``trigger``, ``start``...), what the starter gives, then the states and, after them, the edges grouped by the state they
    leave. Keys the editor has no control for, remarks among them, are kept as they were read."""
    if not isinstance(model, dict):
        raise ValueError("the workflow is a table of its keys")
    doc = _clean(model)
    out: dict = {k: doc[k] for k in HEAD if k in doc}
    rest = {k: v for k, v in doc.items() if k not in HEAD}
    if "remark" in rest:
        out = {"remark": rest.pop("remark"), **out}
    out.update({k: v for k, v in rest.items() if not isinstance(v, dict) and not _aot(v)})
    out.update({k: v for k, v in rest.items() if isinstance(v, dict)})
    states = doc.get("state") if _aot(doc.get("state")) else []
    edges = doc.get("edge") if _aot(doc.get("edge")) else []
    out.update({k: v for k, v in rest.items() if _aot(v) and k not in ("state", "edge")})
    if states:
        out["state"] = states
    ordered, placed = [], set()
    for s in states:
        for i, e in enumerate(edges):
            if i not in placed and e.get("from") == s.get("id"):
                ordered.append(e)
                placed.add(i)
    ordered += [e for i, e in enumerate(edges) if i not in placed]
    if ordered:
        out["edge"] = ordered
    return remarks.dumps(out)


def source_of(form: dict) -> str:
    """The text a proposal sends: the text editor's, else the visual editor's model written out."""
    source = str(form.get("source") or "")
    if source.strip() or not form.get("model"):
        return source
    try:
        return editor_text(json.loads(form["model"]))
    except (ValueError, TypeError):
        return ""


def condition_words(data, say=None) -> dict:
    """Each condition the workflow says, in words, for the editor to show beside it (``expr.words``, or ``say(condition)``
    where the page can say it better: a status by its name)."""
    out: dict = {}

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in CONDITIONS and isinstance(x, str) and x.strip():
                    out[x] = (say(x) if say else "") or expr.words(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(data)
    return out
