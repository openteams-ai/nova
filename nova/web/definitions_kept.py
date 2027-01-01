"""Two things the record type form asks beside its fields: where records of the type are kept (``owner``) and which fields name one
(``title``). What the text says in a way these controls cannot is said in words, and carried along as it is written."""
from __future__ import annotations

import re
from html import escape as e

from .. import schema
from ..setup_space import SETUP_TYPE, is_setup_type

SPACE, RECORD, NONE, ABOVE = "space", "record", "none", ""   # the choices of "Kept in"; ABOVE: as the type it is based on has it
TITLE_FORM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}(?:, \{[A-Za-z_][A-Za-z0-9_]*\})*")


def space_roots(hub) -> list[str]:
    """What "a space" stands for: the types of space that are under no other one (their kinds come with them)."""
    types, spaces = hub.record_types(), hub.space_types()
    return [t for t in spaces if not any(o != t and types[t].is_a(o) for o in spaces)]


def kept_types(hub) -> list[str]:
    """The record types of the organization that a record may be kept in."""
    return [t for t, rt in hub.record_types().items() if not is_setup_type(rt) and t != SETUP_TYPE]


def as_owner(types: list[str]):
    return types[0] if len(types) == 1 else list(types)


def owner_of(doc: dict) -> list[str] | None:
    """The types the text says records are kept in; None when it says none."""
    said = doc.get("owner")
    return None if said is None else [said] if isinstance(said, str) else list(said)


def _readable(doc: dict) -> bool:
    said = doc.get("owner")
    return said is None or isinstance(said, str) or isinstance(said, list) and all(isinstance(x, str) for x in said)


def named_fields(title) -> list[str] | None:
    """The fields a title is made of when it is only fields, commas between them; None for one with other words in it."""
    return schema.TITLE_PART.findall(title) if isinstance(title, str) and TITLE_FORM.fullmatch(title) else None


def _title_above(doc: dict, parent) -> str | None:
    """The title a type has without saying one: its parent's, else its core base's."""
    if parent is not None:
        return parent.title or getattr(schema.bases().get(parent.base or ""), "title", None)
    return getattr(schema.bases().get(str(doc.get("extends") or "")), "title", None)


def _fields(doc: dict, above) -> list[tuple[str, str, str]]:
    """The fields a record can be named by, each ``(name, label, kind)``: those the type writes, then those it has from above."""
    theirs = {f["name"]: f for f, _ in above}
    out = []
    for x in [*(x for x in doc.get("field") or [] if isinstance(x, dict)), *theirs.values()]:
        name = str(x.get("name") or "")
        kind = str(x.get("type") or theirs.get(name, {}).get("type") or "string")
        if name and name != schema.OWNER_FIELD and kind != "table" and name not in [n for n, _, _ in out]:
            out.append((name, str(x.get("label") or theirs.get(name, {}).get("label") or schema.default_label(name)), kind))
    return out


def first_text(doc: dict) -> str | None:
    return next((str(x["name"]) for x in doc.get("field") or [] if isinstance(x, dict) and x.get("name")
                 and x.get("name") != schema.OWNER_FIELD and str(x.get("type") or "string") == "string" and not x.get("list")), None)


def name_new(doc: dict, parent, keys=()) -> None:
    """A new type that names no field and takes no title from above is named by its first text field; and one left without a key gets
    its short name whole (``schema.new_key``), where no type has that among ``keys``."""
    label = str(doc.get("label") or "")
    if not doc.get("key") and not (parent is not None and parent.key_from) and (key := schema.new_key(label)) != schema.default_key(label) \
            and key not in keys:
        doc["key"] = key
    if "title" not in doc and not _title_above(doc, parent) and (first := first_text(doc)):
        doc["title"] = "{" + first + "}"


def read_kept(f: dict, doc: dict, parent, spaces: list[str], one, many) -> None:
    """What the two controls say, written into ``doc``, which holds what the text said. A control left as it was shown changes nothing."""
    if "t.title_shown" in f:
        picked = [n for n in many(f, "t.title") if n]
        if picked != (named_fields(doc.get("title")) or []):
            if picked:
                doc["title"] = ", ".join("{" + n + "}" for n in picked)
            else:
                doc.pop("title", None)
    if "t.kept" not in f:
        return
    choice, now, was = one(f, "t.kept"), owner_of(doc), one(f, "t.kept_was")
    if (str(doc.get("extends") or "") != one(f, "t.kept_for") and choice == was and choice in (SPACE, ABOVE)
            and parent is not None and parent.owner):   # the base was just chosen: what it says of this holds
        doc.pop("owner", None)
        return
    if choice == NONE:
        if now is None:
            return
        for k in ("owner", "hidden"):
            doc.pop(k, None)
        doc["field"] = [x for x in doc.get("field") or [] if x.get("name") != schema.OWNER_FIELD or "type" in x]
        if not doc["field"]:
            doc.pop("field")
    elif choice == ABOVE:
        doc.pop("owner", None)
    elif choice == SPACE:
        if spaces and (was != SPACE or now is None):
            doc["owner"] = as_owner(spaces)
    elif choice == RECORD:
        picked = [t for t in many(f, "t.owner") if t]
        if picked != now:
            doc["owner"] = as_owner(picked) if picked else []   # none picked yet: the check asks for one


def kept_section(doc: dict, *, did, parent, spaces, homes, labels, above, select, err, at) -> str:
    """"Kept in" and "Named by". ``homes``: the types that may be picked to keep records in; ``select``, ``err``, ``at``: the form's own."""
    words = lambda ts: " or ".join(str((labels or {}).get(t) or t) for t in ts)  # noqa: E731
    parent_words = str((labels or {}).get(parent.id) or parent.id) if parent is not None else ""
    one = schema.a_an(schema.mid_sentence(str(doc.get("label") or "record")))
    tid = str(doc.get("id") or "")
    out = ['<h2 class="fb-h">Its records</h2>']
    # ---- where they are kept
    now = owner_of(doc) if _readable(doc) else None
    if doc.get("space") is True or parent is not None and parent.space:
        out.append('<p class="fb-note"><b>Kept in:</b> nothing. It is a space itself.</p>')
    elif doc.get("part_of"):
        name = str(doc["part_of"])
        called = next((label for n, label, _ in _fields(doc, above) if n == name), name)
        out.append(f'<p class="fb-note"><b>Kept in:</b> the record its field “{e(str(called))}” names. Its records are reached only '
                   'through that record. The type’s text says this the older way. It works as before and is kept as written: '
                   'change it in the text view.</p>')
    elif not _readable(doc):
        out.append('<p class="fb-note"><b>Kept in:</b> said in its text in a way the form cannot show. It is kept as written: '
                   'change it in the text view.</p>')
    else:
        theirs = list(parent.owner["target"]) if parent is not None and parent.owner else []
        choice = (ABOVE if parent is not None else NONE) if now is None else SPACE if spaces and now and set(now) <= set(spaces) else RECORD
        options = []
        if parent is not None:
            said = ("in a space" if spaces and set(theirs) == set(spaces) else f"in {words(theirs)}") if theirs else "in no place"
            options.append((ABOVE, f"As {parent_words} has it: {said}"))
        if spaces and (not theirs or set(spaces) <= set(theirs)):
            only = f": {words(now)}" if choice == SPACE and set(now) != set(spaces) else ""   # not every kind of space
            options.append((SPACE, "A space" + only))
        options.append((RECORD, "Another record"))
        if not theirs:
            options.append((NONE, "No place: it is part of Setup"))
        radios = "".join(f'<label class="radio"><input type="radio" name="t.kept" value="{v}"{" checked" if v == choice else ""}> '
                         f'<span>{e(w)}</span></label>' for v, w in options)
        ids = [t for t in (theirs or homes) if t != tid]
        lab = {t: str((labels or {}).get(t) or t) for t in ids}
        kinds = [(t, lab[t] if list(lab.values()).count(lab[t]) == 1 else f"{lab[t]} ({t})") for t in ids]
        picker = select("b-owner", "t.owner", "Which records", kinds, now or [], multiple=True).replace(
            "<select ", "<select data-picker data-in-order ", 1)
        help_ = "Where a new record of this type is made: a space holds the work of one team or project."
        hidden = " Its records are reached only through the record they are kept in." if doc.get("hidden") is True else ""
        out.append(f'<div class="fb-kept"><input type="hidden" name="t.kept_was" value="{choice}">'
                   f'<input type="hidden" name="t.kept_for" value="{e(str(doc.get("extends") or ""))}">'
                   f'<fieldset class="choices"{at("b-kept")}><legend>Kept in</legend>{radios}</fieldset>'
                   f'<small class="help">{help_}{hidden}</small><div class="fb-kept-types">{picker}</div></div>')
    # ---- what names one
    title, inherited = doc.get("title"), _title_above(doc, parent)
    picked = named_fields(title)
    fields = _fields(doc, above)
    names = {n: label for n, label, _ in fields}
    if title is not None and (picked is None or not set(picked) <= set(names)):
        out.append(f'<p class="fb-note"><b>Named by:</b> <code>{e(str(title))}</code>. It has other words in it than field names, '
                   'so change it in the text view.</p>')
        return "".join(out)
    called = lambda ns: " and ".join(f"its {schema.mid_sentence(names.get(n, n))}" for n in ns)  # noqa: E731
    if picked:
        sentence = f"{one[0].upper() + one[1:]} is called by {called(picked)}."
    elif inherited:
        of = f"As {parent_words} has it" if parent is not None else "As Nova has it"
        theirs_named = named_fields(inherited)
        sentence = f"{of}: {one} is called by {called(theirs_named)}." if theirs_named else f"{of}: {inherited}"
    elif not did:
        first = first_text(doc)
        sentence = (f"Left alone, {one} is called by its first text field"
                    + (f", {schema.mid_sentence(names.get(first, first))}." if first else "."))
    else:
        sentence = f"No field names it: {one} is shown by the name of the type."
    select_ = select("b-title", "t.title", "Named by", [(n, label) for n, label, _ in fields], picked or [], multiple=True).replace(
        "<select ", f'<select data-picker data-in-order data-fb-title data-one="{e(one)}" ', 1)
    out.append(f'<input type="hidden" name="t.title_shown" value="1">{select_}'
               f'<p class="help" data-fb-called aria-live="polite">{e(sentence)}</p>')
    return "".join(out)
