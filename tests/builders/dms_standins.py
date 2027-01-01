"""The stand-in model's answers to document control's two fill-in skills (#770): a module ships none, so the tests bring
them (``tests/conftest.py`` hands them to the stand-in)."""

import json


def values(ctx) -> dict:
    """A short line for each field, from its name, field by field when the step asks each on its own, else as one JSON
    object."""
    seen = ctx.get("context") or {}
    shown = seen.get("fields") or seen.get("provider:dms-document-fields") or {}
    fields = shown.get("fields") if isinstance(shown, dict) else None
    if not fields:
        return {"answer": {}, "escalate": True, "reason": "the template's fields were not read"}
    asked = {f.get("name") for f in ctx.get("fields") or []}
    if "values" not in asked and asked:
        asked -= {f.get("name") for f in ctx.get("fields") or [] if f.get("group")}   # what already holds words is left as it is
        return {"answer": {f["name"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields if f.get("name") in asked},
                "reason": "a line for each field of the template"}
    said = {f["tag"]: f"{f.get('alias') or f['tag']} (to be written)" for f in fields}
    return {"answer": {"values": json.dumps(said, ensure_ascii=False)}, "reason": "a line for each field of the template"}


STANDINS = {"dms-template-values": values, "dms-document-values": values}
