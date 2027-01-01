"""A form of settings the organization makes of its own in the browser (#770), a definition of kind ``settings``: drafted, proposed, approved by
a second policy owner, retired, like a screen. In force it is one more group of the organization's settings, as one the overlay declares
(``Hub.declared_groups``): a page under Settings, its values kept by its id, a change to them proposed and approved.

    {"id": "purchasing", "title": "Purchasing", "summary": "How we buy.",
     "field": [{"name": "limit", "label": "Order limit", "kind": "amount", "help": "", "required": true, "default": "500.00"}]}

Everybody here reads settings, so there is no kind of field for a password, a key or a token, and none is named for one."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

from . import remarks
from .pack import CORE_ORGANIZATION_KEYS
from .workflows import DefinitionError

KIND = "settings"
ID = re.compile(r"[a-z][a-z0-9_]{0,59}")
KEYS = {"id", "title", "summary", "field", "remark"}
FIELD_KEYS = {"name", "label", "kind", "help", "required", "choices", "default", "min", "max", "remark"}
# the kinds a field is made of, in the order the form offers them, each with its words
KINDS = {"text": "Short text", "long": "Long text", "number": "Number", "amount": "Amount", "date": "Date", "yes_no": "Yes or no",
         "choice": "One of a list", "words": "List of short texts", "person": "Person", "group": "Group", "url": "Link"}
NOT_KEPT = "A password or a key isn't kept in settings: everybody here can read them."
_SECRET = re.compile(r"\b(passwords?|passwds?|pwd|passphrases?|passcodes?|secrets?|tokens?|credentials?|api ?keys?|private ?keys?|"
                     r"secret ?keys?|access ?keys?)\b")
MAX_FIELDS = 60
_NUMBER = re.compile(r"-?\d{1,15}(\.\d{1,2})?")


@dataclass
class SettingsForm:
    id: str
    title: str
    summary: str = ""
    fields: list[dict] = field(default_factory=list)
    source: str = ""

    @property
    def group(self) -> dict:
        """As a group of settings an overlay declares is read (``pack.settings_schema``)."""
        return {"key": self.id, "label": self.title, "description": self.summary, "fields": self.fields}


def says_secret(words: str) -> bool:
    """Whether a name or a label says that what it holds opens something."""
    said = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(words))
    return bool(_SECRET.search(re.sub(r"[\W_]+", " ", said).lower()))


def name_of(label: str, taken=()) -> str:
    """A field's name, or a form's id, made from its words."""
    plain = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:50] or "field"
    if not base[0].isalpha():
        base = f"f_{base}"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    return out


def parse(source: str, catalog=None) -> SettingsForm:
    """Parse and check a settings form. ``catalog`` (the hub) also checks each field's value to begin with."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The settings page is {exc}"]) from None
    problems = [f"unknown key {k!r} (a settings page has: {', '.join(sorted(KEYS - {'remark'}))})" for k in doc if k not in KEYS]
    fid = str(doc.get("id", ""))
    if not ID.fullmatch(fid) or fid == "new":
        problems.append("id: give the settings page an id of lower-case letters, digits and underscores, starting with a letter (not 'new')")
    title = doc.get("title")
    if not title or not isinstance(title, str) or len(title) > 80:
        problems.append("title: give the settings page a title of at most 80 characters")
    elif says_secret(title):
        problems.append(f"title: {NOT_KEPT}")
    if not isinstance(doc.get("summary", ""), str):
        problems.append("summary: text: what these settings are for")
    said = doc.get("field")
    if not said or not isinstance(said, list) or not all(isinstance(f, dict) for f in said):
        problems.append("field: a settings page has at least one field")
        said = []
    if len(said) > MAX_FIELDS:
        problems.append(f"field: at most {MAX_FIELDS} fields")
    fields, names = [], set()
    for n, f in enumerate(said[:MAX_FIELDS], 1):
        at = f"field {n}"
        problems += [f"{at}: unknown key {k!r}" for k in f if k not in FIELD_KEYS]
        label = str(f.get("label") or "").strip()
        name = str(f.get("name") or "").strip()
        kind = str(f.get("kind") or "text")
        if not label:
            problems.append(f"{at}: say in words what the field is (label)")
        if not ID.fullmatch(name):
            problems.append(f"{at}: name is lower-case letters, digits and underscores, starting with a letter")
        elif name in names:
            problems.append(f"{at}: {name} is a field already")
        names.add(name)
        if says_secret(label) or says_secret(name):
            problems.append(f"{at}: {NOT_KEPT}")
        if kind not in KINDS:
            problems.append(f"{at}: kind is {', '.join(KINDS)}, not {kind!r}")
            continue
        if not isinstance(f.get("required", False), bool):
            problems.append(f"{at}: required is true or false")
        row = {"name": name, "label": label, "kind": kind, "help": str(f.get("help") or "").strip(), "required": f.get("required") is True}
        if kind == "choice" or kind == "words" and f.get("choices") is not None:   # one of them, or any number of them
            ch = f.get("choices")
            if not isinstance(ch, list) or not ch or not all(isinstance(c, str) and c.strip() for c in ch):
                problems.append(f"{at}: a choice names its choices (a list of words)")
                continue
            row["choices"] = list(dict.fromkeys(c.strip() for c in ch))
        elif "choices" in f:
            problems.append(f"{at}: only a choice, or a list of short texts that is ticked from, names choices")
        for k in ("min", "max"):
            if f.get(k) is None:
                continue
            if kind != "number":
                problems.append(f"{at}: only a number says {k}")
            elif isinstance(f[k], bool) or not isinstance(f[k], (int, float)) or not math.isfinite(f[k]):
                problems.append(f"{at}: {k} is a number")
            else:
                row[k] = f[k]
        if "min" in row and "max" in row and row["min"] > row["max"]:
            problems.append(f"{at}: min is no more than max")
        if (value := f.get("default")) not in (None, ""):
            if kind in ("number", "amount"):   # as a value that was changed is kept
                if not _NUMBER.fullmatch(str(value).strip()):
                    problems.append(f"{at}, value to begin with: give a number")
                    value = None
                elif kind == "amount":
                    value = f"{Decimal(str(value).strip()):.2f}"
                else:
                    value = float(value) if "." in str(value) else int(value)
            elif kind == "words" and not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
                problems.append(f"{at}, value to begin with: give a list of words")
                value = None
            if catalog is not None and value is not None:
                try:
                    value = catalog.clean_field(row, value)
                except Exception as exc:  # noqa: BLE001 - the hub's own refusal, in its words
                    problems.append(f"{at}, value to begin with: {exc}")
            row["default"] = value
        fields.append(row)
    if problems:
        raise DefinitionError(problems)
    return SettingsForm(id=fid, title=title.strip(), summary=str(doc.get("summary") or "").strip(), fields=fields, source=source)


def taken(hub, did: str) -> str | None:
    """Why ``did`` cannot be the id of a settings page made here: whose it is already, or None."""
    used = "it is used already"
    if did in {*CORE_ORGANIZATION_KEYS, *hub.ORGANIZATION_EDITABLE, *hub.ORGANIZATION_PROPOSED, *hub.OLDER_SETTINGS}:
        return f"{used}: Nova keeps a setting by that name"
    for part in (hub.pack.all_parts() if hub.pack else []):
        if any(g["key"] == did for g in getattr(part, "settings", None) or []):
            return f"{used}: the {part.id} {'module' if part.module else 'overlay'} declares these settings"
    if any(did == mid.replace("-", "_") for mid in (m.id for m in getattr(hub.pack, "modules", None) or [])):
        return f"{used}: it is the name of a module"
    if did in (hub.db.get_setting("organization", {}) or {}):
        return f"{used}: the overlay keeps a setting by that name"
    if did in (hub.db.get_setting("organization_local", {}) or {}) and not hub.db.settings_versions.exists({"settings_id": did}):
        return f"{used}: a setting is kept by that name"
    return None
