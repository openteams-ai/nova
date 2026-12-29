"""A module's (or an overlay's) ready-made prompts (#510): ``prompts/<id>.json``, a sentence a person starts a chat with instead
of writing it, offered by their MCP client (``prompts/list``, ``prompts/get``: ``nova/mcp.py``)::

    {"id": "yard-late", "title": "What's late", "summary": "Work past its date, by boat",
     "argument": [{"name": "boat", "summary": "the boat's name", "required": true}],
     "prompt": ["List the open work on {boat} that is past its date.", "Say who has each."]}

A prompt is the person's own words in their own chat: it gives no access and runs nothing, the tools the chat then calls do
what they would for any other sentence. It is a file of the unit, so it is reviewed and put into force with it."""

from __future__ import annotations

import difflib
import re

from . import remarks

KEYS = {"id", "title", "summary", "argument", "prompt"}
ARGUMENT_KEYS = {"name", "summary", "required"}
ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
NAME = re.compile(r"[a-z][a-z0-9_]*")
MARK = re.compile(r"\{([a-z][a-z0-9_]*)\}")  # where an argument goes in the words
LONGEST = 2000  # characters of one argument


def parse(source: str) -> dict:
    """``{"id", "title", "summary", "arguments", "text"}``, or ValueError with all that is wrong."""
    p = remarks.loads(source)
    problems = _unknown(p, KEYS, "")
    pid = p.get("id")
    if not isinstance(pid, str) or not ID.fullmatch(pid) or len(pid) > 64:
        problems.append("id: lower-case letters, digits and dashes, 64 at most")
    for k in ("title", "prompt"):
        if not isinstance(p.get(k), str) or not p[k].strip():
            problems.append(f"{k}: is required, as text")
    if not isinstance(p.get("summary", ""), str):
        problems.append("summary: is text")
    args = []
    listed = p.get("argument", [])
    if not isinstance(listed, list):
        problems.append("argument: is a list of tables, one for each")
        listed = []
    for n, a in enumerate(listed, 1):
        if not isinstance(a, dict) or not isinstance(a.get("name"), str) or not NAME.fullmatch(a["name"]):
            problems.append(f"argument {n}: a name of lower-case letters, digits and _")
            continue
        problems += _unknown(a, ARGUMENT_KEYS, f"argument {a['name']}: ")
        if not isinstance(a.get("required", False), bool) or not isinstance(a.get("summary", ""), str):
            problems.append(f"argument {a['name']}: summary is text, and required is true or false")
        if a["name"] in [x["name"] for x in args]:
            problems.append(f"argument {a['name']}: is said twice")
        args.append({"name": a["name"], "summary": str(a.get("summary") or ""), "required": a.get("required") is True})
    text = p["prompt"] if isinstance(p.get("prompt"), str) else ""
    names, marks = {a["name"] for a in args}, set(MARK.findall(text))
    problems += [f"prompt: {{{m}}} is no argument of it" for m in sorted(marks - names)]
    problems += [f"argument {m}: the prompt does not use it: write {{{m}}} where it goes" for m in sorted(names - marks)]
    if problems:
        raise ValueError("; ".join(problems))
    return {"id": pid, "title": p["title"].strip(), "summary": str(p.get("summary") or "").strip(), "arguments": args,
            "text": text.strip()}


def _unknown(table: dict, keys: set, where: str) -> list[str]:
    out = []
    for k in table:
        if k not in keys:
            near = difflib.get_close_matches(str(k), sorted(keys), n=1)
            out.append(f"{where}unknown key {k!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    return out


def problems_with(prompt: dict, given) -> list[str]:
    """What is wrong with the arguments a client gave for the prompt."""
    if not isinstance(given, dict):
        return ["arguments: a table of texts"]
    names = {a["name"] for a in prompt["arguments"]}
    out = [f"{k}: is no argument of this prompt" for k in given if k not in names]
    out += [f"{k}: is text, {LONGEST} characters at most" for k, v in given.items()
            if k in names and (not isinstance(v, str) or len(v) > LONGEST)]
    out += [f"{a['name']}: is required" for a in prompt["arguments"] if a["required"] and not str(given.get(a["name"]) or "").strip()]
    return out


def words(prompt: dict, given: dict) -> str:
    """The prompt with its arguments in place, each put in once: a ``{name}`` inside what was given stays as it was written. A line
    whose arguments were all left out is left out with them."""
    lines = []
    for line in prompt["text"].split("\n"):
        marks = MARK.findall(line)
        if marks and not any(str(given.get(m) or "").strip() for m in marks):
            continue
        lines.append(MARK.sub(lambda m: str(given.get(m.group(1)) or "").strip(), line))
    return "\n".join(lines).strip()
