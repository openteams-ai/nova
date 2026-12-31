"""The import page's table: each column of the file, the field it goes to or "Leave out", and under a choice, a person or the state
what each word of the file means. It writes the mapping ``importer`` reads; the file goes along in the page, so it is chosen once."""

from __future__ import annotations

import base64
import binascii
import json
from html import escape as e

from .. import importer, remarks, schema
from ..hub import Denied, HubError, Invalid
from ..records import fold
from ..setup_space import SETUP_REF

WORDS = 30      # the words matched under one column: a column with more is read as it is
_STATE_NAMES = ("state", "status", "stage")


def read(rt, data: bytes, name: str) -> tuple[str, list[str], list[tuple[str, dict]]]:
    """The file's format, its columns' names and its rows."""
    fmt = "ndjson" if name.lower().endswith((".ndjson", ".jsonl")) else "csv"
    rows = importer.read_rows(importer.Mapping(rt, fmt, None, "refuse", None, {}, []), data)
    heads = list(dict.fromkeys(h for _, r in rows for h in r))
    if fmt == "csv" and not rows:
        raise Invalid("the file has no rows")
    return fmt, heads, rows


def targets(hub, me, rt) -> dict[str, dict]:
    """What a column may go to, ``{path: {label, type, field}}``: the id, the fields a person fills, a table's columns, the state."""
    out = {}
    state = importer.state_path(hub, rt)
    for f in [*schema.form_fields(rt, moves=True), *rt.cells()]:
        if importer._unmappable(rt, f) is None and f["path"] != state:
            out[f["path"]] = {"label": f["label"], "name": f["name"], "type": f["type"], "field": f}
    if state:
        out[state] = {"label": "State", "name": state, "type": "state", "field": None}
    out["id"] = {"label": "The record's own id", "name": "id", "type": "string", "field": None}
    return out


def meanings(hub, me, rt, path: str, t: dict) -> list[str]:
    """The words a choice, a person or the state may be, as the page offers them."""
    if t["type"] == "state":
        shapes = [w["workflow"].shape for w in hub.workflows() if w["workflow"].record and rt.is_a(w["workflow"].record)]
        said = [s.get("label") or schema.state_words(s["id"]) for x in shapes for s in (x or {}).get("states") or []
                if not s.get("within")]
        if rt.lifecycle:
            said = [rt.state_label(s) for s in rt.states()] + said
        return list(dict.fromkeys(said))
    if t["type"] == "member":
        return sorted({p["name"] for p in hub.members("person") if p.get("status") == "active"}, key=fold)
    if t["type"] == "choice":
        return [str(c) for c in t["field"]["choices"]]
    return []


def words_of(rows, head: str) -> list[str]:
    said = {}
    for _, r in rows:
        v = r.get(head)
        if v is not None and str(v).strip():
            said.setdefault(fold(str(v)).strip(), str(v).strip())
    return list(said.values()) if len(said) <= WORDS else []


def matched(word: str, meant: list[str]) -> str:
    return next((m for m in meant if fold(m).strip() == fold(word).strip()), "")


def by_name(heads: list[str], to: dict[str, dict]) -> dict[str, str]:
    """``{column: path}``: each column whose name is a field's label or name; the state's also state, status or stage."""
    norm = lambda s: fold(str(s)).replace("_", " ").replace("-", " ").strip()  # noqa: E731
    out: dict = {}
    for h in heads:
        for path, t in to.items():
            names = {norm(t["label"]), norm(t["name"]), norm(path)} if path != "id" else {"id"}
            if t["type"] == "state":
                names |= set(_STATE_NAMES)
            if path not in out.values() and norm(h) in names:
                out[h] = path
                break
    return out


def owners(hub, me, rt) -> tuple[dict | None, list[tuple[str, str]]]:
    """The field that says where a record of ``rt`` is kept, and the places its importer may open, ``(ref, title)``."""
    f = rt.field(schema.OWNER_FIELD) if rt.owner else None
    if f is None:
        return None, []
    out = []
    for t in f.get("target") or []:
        if t != "*" and hub.record_type(t):
            try:
                out += [(ref, hub.title(r)) for r in hub.search_records(me, t, limit=200)
                        if (ref := f"{r.get('resourceType') or t}/{r['id']}") != SETUP_REF]
            except (Denied, HubError):
                continue
    return f, sorted(out, key=lambda x: fold(x[1]))


def chosen(hub, me, rt, form: dict, heads: list[str], rows, *, into: tuple | None = None) -> dict:
    """What the table says, as it was sent (nothing sent yet: by name). ``into``: for an import opened from a place, that place and the
    ``(ref, title)`` of those the drop-down offers; the rows go there unless another of them is picked."""
    to = targets(hub, me, rt)
    sent = any(f"col.{i}" in form for i in range(len(heads)))
    cols = {h: str(form.get(f"col.{i}") or "") for i, h in enumerate(heads)} if sent else by_name(heads, to)
    words = {}
    for i, h in enumerate(heads):
        path = cols.get(h)
        if path not in to:
            continue
        meant = meanings(hub, me, rt, path, to[path])
        if not meant:
            continue
        said = {str(form.get(f"word.{i}.{n}") or ""): str(form.get(f"means.{i}.{n}") or "")
                for n in range(WORDS) if f"word.{i}.{n}" in form}
        words[h] = {w: said[w] if w in said else matched(w, meant) for w in words_of(rows, h)}
    f, places = owners(hub, me, rt)
    owner = str(form.get("owner") or "") if sent else (places[0][0] if len(places) == 1 else "")
    if into:
        places = into[1]
        owner = owner if sent and owner in dict(places) else into[0]
    keys = [list(k) for k in rt.unique or ()]
    mine = set(cols.values())
    usable = [k for k in keys if all(rt.field(n)["path"] in mine for n in k)] + ([["id"]] if "id" in mine else [])
    match = str(form.get("match") or "") if sent and "match" in form else (",".join(usable[0]) if usable else "")
    return {"columns": cols, "words": words, "owner": owner, "match": match,
            "on_match": str(form.get("on_match") or "skip"), "usable": usable, "targets": to, "into": into}


def mapping(rt, fmt: str, got: dict) -> dict:
    """The mapping the table says."""
    cols: dict = {}
    for head, path in got["columns"].items():
        if not path:
            continue
        if path in cols:
            raise Invalid(f"two columns go to {got['targets'].get(path, {}).get('label', path)}: leave one of them out")
        means = {w: m for w, m in got["words"].get(head, {}).items() if m and m != w}
        cols[path] = {"column": head, **({"words": means} if means else {})}
    out = {"type": rt.id, "format": fmt, "columns": cols}
    f = rt.field(schema.OWNER_FIELD) if rt.owner else None
    if got["owner"] and f is not None and f["path"] not in cols:
        out["set"] = {f["path"]: got["owner"]}
    if got["match"]:
        names = got["match"].split(",")
        out["match"] = names[0] if len(names) == 1 else names
        out["on_match"] = got["on_match"]
    return out


def kept_at(rt, text: str, ref: str):
    """A mapping written as text for an import opened from a place: one that says nothing of where records are kept says that place.
    One that does not read is left as it is, for the import to say why."""
    try:
        spec = remarks.raw(text)
    except remarks.TextError:
        return text
    path = rt.owner["path"]
    if isinstance(spec, dict) and isinstance(spec.get("columns"), dict) and isinstance(spec.get("set", {}), dict) \
            and path not in spec["columns"] and path not in spec.get("set", {}):
        return {**spec, "set": {**spec.get("set", {}), path: ref}}
    return text


def as_text(spec: dict) -> str:
    return json.dumps(spec, indent=2, ensure_ascii=False)


def unpack(form: dict) -> tuple[bytes, str]:
    """The file the page carried."""
    try:
        data = base64.b64decode(str(form.get("data") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise Invalid("choose the file to import")
    if not data:
        raise Invalid("choose the file to import")
    return data, str(form.get("file_name") or "")


def carried(data: bytes, name: str) -> str:
    return (f'<input type="hidden" name="data" value="{base64.b64encode(data).decode()}">'
            f'<input type="hidden" name="file_name" value="{e(name)}">')


def _options(pairs, picked: str) -> str:
    return "".join(f'<option value="{e(v)}"{" selected" if v == picked else ""}>{e(t)}</option>' for v, t in pairs)


def table(hub, me, rt, heads: list[str], rows, got: dict) -> str:
    to = got["targets"]
    offered = [("", "Leave out"), *((p, t["label"]) for p, t in to.items())]
    body = []
    for i, head in enumerate(heads):
        path = got["columns"].get(head, "")
        eg = next((str(r[head]).strip() for _, r in rows if str(r.get(head) or "").strip()), "")
        under = ""
        if words := got["words"].get(head):
            meant = [(m, m) for m in meanings(hub, me, rt, path, to[path])]
            ok, missing = 'class="importword"', 'class="importword unmatched"'
            under = '<div class="importwords">' + "".join(
                f'<div {ok if m else missing}>'
                f'<input type="hidden" name="word.{i}.{n}" value="{e(w)}"><span>“{e(w)}”</span>'
                f'<select name="means.{i}.{n}" aria-label="What {e(w)} means">{_options([("", "Not matched"), *meant], m)}</select>'
                + ("" if m else '<span class="badge due">not matched</span>') + "</div>"
                for n, (w, m) in enumerate(words.items())) + "</div>"
        body.append(f'<tr><th scope="row">{e(head)}<div class="muted">{e(eg[:40])}</div></th>'
                    f'<td><select name="col.{i}" aria-label="Field for column {e(head)}">{_options(offered, path)}</select>{under}</td></tr>')
    out = (f'<div class="tablewrap"><table class="importmap"><thead><tr><th>Column of the file</th><th>Goes to</th></tr></thead>'
           f'<tbody>{"".join(body)}</tbody></table></div>')
    f, places = owners(hub, me, rt)
    offered = got["into"][1] if got.get("into") else [("", "Nowhere chosen"), *places]
    if f is not None and f["path"] not in got["columns"].values():
        out += (f'<label>Keep every {e(schema.mid_sentence(rt.label))} in <select name="owner">'
                f'{_options(offered, got["owner"])}</select></label>')
    if got["usable"]:
        keys = [("", "Make a new record of every row")] + \
            [(",".join(k), "Find it by " + " and ".join(to[rt.field(n)["path"]]["label"] if n != "id" else "id" for n in k))
             for k in got["usable"]]
        out += (f'<label>A row for a record already there <select name="match">{_options(keys, got["match"])}</select></label>'
                f'<label>and then <select name="on_match">{_options([("skip", "leave it as it is"), ("update", "change it"), ("refuse", "refuse the row")], got["on_match"])}</select></label>')
    return out
