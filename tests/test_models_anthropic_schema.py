"""The schema Nova sends Claude as the shape of an answer stays inside what Claude's structured output takes.

Nothing reaches Anthropic. ``accepted`` below is a small checker written from Anthropic's structured-outputs page
(https://platform.claude.com/docs/en/build-with-claude/structured-outputs, "JSON Schema limitations" and "Schema
complexity limits"), and from what the ``anthropic`` Python SDK's own ``transform_schema`` keeps and what it moves
into a description. A request may hold:

- ``type`` as one name (object, array, string, integer, number, boolean, null), never an array of names (a type
  array counts as a union, of which a request may hold 16);
- ``enum`` of strings, numbers, booleans or nulls, not empty (an empty one is refused: a field of reference values
  with none yet); ``const``; ``description``, ``title``, ``default``;
- ``anyOf`` (not ``oneOf``, not ``not``), alone in its schema but for ``description``, ``title`` and ``default``;
- ``properties``, ``required`` and ``additionalProperties`` (``false`` on every object), ``items``, ``$ref``/``$defs``;
- ``format`` of string schemas (date-time, time, date, duration, email, hostname, uri, ipv4, ipv6, uuid);
- ``minItems`` 0 or 1 alone; no numeric limits (``minimum``, ``maximum``, ``multipleOf``), no string limits
  (``minLength``, ``maxLength``, ``pattern``), no other array limit;
- at most 16 parameters that use ``anyOf`` or a type array, and at most 24 optional ones (not in ``required``),
  across the request.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from nova import fields as fieldmod, models, pack as packmod, workflows

ROOT = Path(__file__).resolve().parent.parent
KINDS = {"object", "array", "string", "integer", "number", "boolean", "null"}
FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"}
NOTES = {"description", "title", "default"}
KNOWN = NOTES | {"type", "enum", "const", "anyOf", "allOf", "properties", "required", "additionalProperties",
                 "items", "$ref", "$defs", "definitions", "format", "minItems"}


def accepted(schema: dict) -> list[str]:
    """What in ``schema`` Claude's structured output refuses, in words (nothing: it takes it)."""
    refused, counts = [], {"unions": 0, "optional": 0}

    def look(s, where):
        if not isinstance(s, dict):
            return refused.append(f"{where}: a schema is an object")
        for key in s:
            if key not in KNOWN:
                refused.append(f"{where}: {key} is not taken")
        kind = s.get("type")
        if isinstance(kind, list):
            counts["unions"] += 1
            refused.append(f"{where}: a type array ({kind}) is a union, which is the most refused")
        elif kind is not None and kind not in KINDS:
            refused.append(f"{where}: type {kind!r} is not taken")
        if "enum" in s:
            if not s["enum"]:
                refused.append(f"{where}: an empty enum")
            elif not all(v is None or isinstance(v, (str, int, float, bool)) for v in s["enum"]):
                refused.append(f"{where}: an enum of more than plain values")
            elif None in s["enum"] and kind is not None:
                refused.append(f"{where}: a null in an enum beside a type")
        if "anyOf" in s:
            counts["unions"] += 1
            if set(s) - NOTES - {"anyOf"}:
                refused.append(f"{where}: anyOf beside {sorted(set(s) - NOTES - {'anyOf'})}")
            for i, v in enumerate(s["anyOf"]):
                look(v, f"{where}.anyOf[{i}]")
        if "format" in s and s["format"] not in FORMATS:
            refused.append(f"{where}: format {s['format']!r} is not taken")
        if s.get("minItems") not in (None, 0, 1):
            refused.append(f"{where}: minItems {s['minItems']}")
        if kind == "object" or "properties" in s:
            if s.get("additionalProperties") is not False and "properties" in s:
                refused.append(f"{where}: additionalProperties must be false")
            props = s.get("properties") or {}
            counts["optional"] += len([k for k in props if k not in (s.get("required") or ())])
            for k in s.get("required") or ():
                if k not in props:
                    refused.append(f"{where}: required {k} is not a property")
            for k, v in props.items():
                look(v, f"{where}.{k}")
        if "items" in s:
            look(s["items"], f"{where}[]")

    look(schema, "answer")
    if counts["unions"] > 16:
        refused.append(f"{counts['unions']} parameters use anyOf or a type array: 16 is the most")
    if counts["optional"] > 24:
        refused.append(f"{counts['optional']} optional parameters: 24 is the most")
    return refused


def sent(fields, ctx=None) -> dict:
    """The answer's schema as the Claude backend sends it for a step with ``fields``."""
    return models.anthropic_schema(models.envelope(fieldmod.json_schema(fields, ctx)))


def asked(fields, ctx=None) -> dict:
    return sent(fields, ctx)["properties"]["answer"]["properties"]


# ------------------------------------------------------------------------------------------------ the walk's case
def test_a_field_of_reference_values_the_model_may_leave_empty_is_sent_in_a_form_claude_takes():
    """The walk's step: a choice among the project's components (none or some, read from the project) and a list of
    its open issues, each a field the model may leave empty. Claude refused the nullable enum (400 Invalid schema)."""
    spec = [{"name": "kind", "label": "Kind", "type": "choice", "choices": ["bug", "task"], "required": True},
            {"name": "component", "label": "Component", "type": "choice", "choices_from": "components",
             "help": "the one that fits"},
            {"name": "duplicates", "label": "Repeats", "type": "list", "choices_from": "open"},
            {"name": "why", "label": "Why", "type": "text", "required": True}]
    for components, open_issues in (([], []), (["API", "Web"], []), ([], ["WEB-1"]), (["API", "Web"], ["WEB-1", "WEB-2"])):
        ctx = {"components": components, "open": open_issues}
        raw = models.envelope(fieldmod.json_schema(spec, ctx))
        assert accepted(raw), "what Ollama is given is not what Claude takes: the check must see it"
        got = sent(spec, ctx)
        assert accepted(got) == []
        a = got["properties"]["answer"]
        assert a["required"] == ["kind", "component", "duplicates", "why"]
        assert a["properties"]["kind"] == {"type": "string", "enum": ["bug", "task"]}
        assert a["properties"]["why"] == {"type": "string"}
        if components:  # a choice that may be empty: one of the components, or null, its words beside, not in, it
            assert a["properties"]["component"] == {
                "anyOf": [{"type": "string", "enum": components}, {"type": "null"}], "description": "the one that fits"}
        else:  # none to choose from: only empty
            assert a["properties"]["component"] == {"type": "null", "description": "the one that fits"}
        if open_issues:
            assert a["properties"]["duplicates"] == {"anyOf": [
                {"type": "array", "items": {"type": "string", "enum": open_issues}}, {"type": "null"}]}
        else:
            assert a["properties"]["duplicates"] == {"type": "null"}
        # the answer is still checked against the field rules, as before: a null is an empty field, a value not in
        # the choices is refused
        assert fieldmod.coerce(spec, {"kind": "bug", "component": None, "duplicates": None, "why": "x"}, ctx)[
            "duplicates"] == []
        if components:
            with pytest.raises(fieldmod.FieldError, match="not one of the allowed values"):
                fieldmod.coerce(spec, {"kind": "bug", "component": "Nope", "duplicates": None, "why": "x"}, ctx)


def test_a_field_that_must_be_filled_and_has_nothing_to_choose_from_is_not_an_empty_enum():
    spec = [{"name": "kind", "label": "Kind", "type": "choice", "choices_from": "kinds", "required": True}]
    got = asked(spec, {"kinds": []})
    assert got == {"kind": {"type": "string"}} and accepted(sent(spec, {"kinds": []})) == []
    with pytest.raises(fieldmod.FieldError, match="not one of the allowed values"):
        fieldmod.coerce(spec, {"kind": "anything"}, {"kinds": []})


def test_what_ollama_and_litellm_are_given_is_not_changed():
    spec = [{"name": "size", "label": "Size", "type": "choice", "choices": ["s", "m"]}]
    asked_of_others = models.envelope(fieldmod.json_schema(spec))["properties"]["answer"]["properties"]["size"]
    assert asked_of_others == {"type": ["string", "null"], "enum": ["s", "m", None]}
    assert models.anthropic_schema({"type": "object"}) == {"type": "object"}


def test_past_sixteen_fields_that_may_be_empty_the_rest_may_be_left_out_instead():
    spec = [{"name": f"f{i}", "label": f"F{i}", "type": "text"} for i in range(20)]
    got = sent(spec)["properties"]["answer"]
    assert accepted(sent(spec)) == []
    assert [k for k, v in got["properties"].items() if "anyOf" in v] == [f"f{i}" for i in range(16)]
    assert got["required"] == [f"f{i}" for i in range(16)]
    assert got["properties"]["f19"] == {"type": "string"}  # left out reads as empty (``fields.coerce``)
    assert fieldmod.coerce(spec, {})["f19"] is None


# ------------------------------------------------------------------------------------------------ every shipped step
def _parts():
    """Every shipped overlay with its modules, as it loads, the test organizations that have choices read from the
    organization (the workshop) and an agent's steps in workflows of their own (the field station), and every module alone."""
    for top in ("overlays", "tests/packs/workshop", "tests/packs/station"):
        dirs = [ROOT / top] if top != "overlays" else sorted((ROOT / top).iterdir()) if (ROOT / top).is_dir() else []
        for d in dirs:
            if (d / "pack.json").exists():
                p = packmod.load(str(d), run_code=False, run_modules=False)
                yield d.name, p.all_parts()
    for d in sorted((ROOT / "modules").iterdir()):
        if (d / "module.json").exists():
            yield f"module {d.name}", [packmod.load_module(str(d), run_code=False)]


def _steps():
    """Every step of every shipped workflow that asks for fields, with the fields it asks (the steps a model answers
    are among them), where a choice read from the organization has a few values, or none."""
    for name, parts in _parts():
        skills = {sid: sk for part in parts for sid, sk in part.skills.items()}
        for part in parts:
            for wid, src in part.workflow_sources.items():
                for step in workflows.parse(src, None).steps:
                    fields = step.fields or (skills[step.skill].output if step.skill in skills else [])
                    if fields:
                        yield pytest.param(name, wid, step.id, fields, id=f"{name}:{wid}:{step.id}")


STEPS = list(_steps())


def test_every_step_that_asks_for_fields_was_found():
    assert len(STEPS) >= 20 and {"station", "module dms"} <= {
        p.values[0] for p in STEPS}
    assert any(f.get("choices_from") for p in STEPS for f in p.values[3])


@pytest.mark.parametrize("name,wid,step,fields", STEPS)
@pytest.mark.parametrize("known", [[], ["a-1", "b-2"]], ids=["none-yet", "some"])
def test_every_shipped_step_s_answer_is_sent_to_claude_in_a_form_it_takes(name, wid, step, fields, known):
    ctx = {f["choices_from"]: known for f in fields if f.get("choices_from")}
    got = sent(fields, ctx)
    assert accepted(got) == [], f"{name} {wid} {step}"
    assert list(got["properties"]["answer"]["properties"]) == [f["name"] for f in fields]  # the step's order
