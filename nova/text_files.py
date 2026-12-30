"""A definition that is mostly a text, as Markdown with a few settings on top (#770, core contract 1.271): a skill
(``skills/<id>.md``) or a ready-made prompt (``prompts/<id>.md``)::

    ---
    id: client-brief
    title: Prepare a client brief
    output: hours, gaps
    output.hours.type: number
    output.hours.required: true
    output.gaps.help: what the client has not said
    ---

    Total what the client has asked for into a draft brief. Do not send anything.

The first line is ``---``, and so is the one that ends the settings; everything under it is the text (a skill's
``instructions``, a prompt's ``prompt``), as it is written but for the empty lines around it. A setting is ``name: value`` on
one line, without quotes or brackets. There is nothing more to it, and whatever is not that is refused in words:

* yes or no is ``true`` or ``false``, a number is its digits, a list has commas between its values;
* ``output`` lists a skill's answers in their order (``argument`` a prompt's arguments), and what each of them says is
  ``output.<answer>.<what>``, a choice's words ``output.<answer>.labels.<choice>``;
* ``remark``, ``help`` and ``summary`` may have several lines: the name is said again for each.

It says what the JSON says and is kept as JSON (``remarks.dumps``), so both forms of a definition are one and the same to a
review, an upgrade and an agent. :func:`write` gives the Markdown of a definition's data, or None for what this cannot say (a
skill's ``reading``, a choice with a comma in it): that stays JSON."""
from __future__ import annotations

import difflib
import json
import re

MARK = "---"
FOLDERS = {"skills": "instructions", "prompts": "prompt"}   # the folders of a unit that may hold such files, and the key their text is
FLAGS = {"organization_rules", "practice_rules", "chat", "required", "hidden", "agents", "of_record", "active"}
NUMBERS = {"min", "max", "max_length", "scale"}
LISTS = {"output", "argument", "choices", "roles", "outcomes", "target"}
SEVERAL_LINES = {"remark", "help", "summary"}
# the list whose values have settings of their own, by the key of the text, and what each of them may say
PARTS = {"instructions": ("output", {"label", "type", "help", "remark", "choices_from", "labels", "default", "unit", "empty", "same",
                                     "makes", "lines_for", *FLAGS - {"organization_rules", "practice_rules", "chat"}, *NUMBERS,
                                     "choices", "roles", "outcomes", "target"}),
         "prompt": ("argument", {"summary", "required", "remark"})}
JSON_ONLY = {"reading": "how a picture is read has forms of its own, which a line cannot say: write this skill as JSON, skills/<id>.json"}


class TextError(ValueError):
    """A text that does not read as a definition: what to say, in words (``remarks.TextError``)."""


def is_markdown(text: str) -> bool:
    """Whether a definition's text is written this way: its first line is ``---``, as no JSON or TOML begins."""
    return text.removeprefix("\ufeff").lstrip().partition("\n")[0].rstrip() == MARK


def read(text: str, body: str = "instructions") -> dict:
    """The data such a text stands for: its settings in their order, with the text (``body``) before the list that has settings of its
    own. A ``TextError`` says everything that is not understood, by its line."""
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n")
    marks = [i for i, line in enumerate(lines) if line.rstrip() == MARK]
    if not marks or any(line.strip() for line in lines[:marks[0]]):
        raise TextError(f"not written as Nova reads it: the first line is {MARK}, the settings follow (name: value), and another {MARK} ends them")
    if len(marks) == 1:
        raise TextError(f"not written as Nova reads it: nothing ends the settings: write {MARK} on a line of its own under the last one")
    given, wrong = _settings(lines[marks[0] + 1:marks[1]], marks[0] + 2)
    out = _data(given, wrong, body, "\n".join(lines[marks[1] + 1:]).strip())
    if wrong:
        raise TextError("not written as Nova reads it: " + "; ".join(f"line {n}: {said}" for n, said in sorted(wrong)))
    return out


def _settings(lines: list[str], first: int) -> tuple[dict[str, tuple[int, list[str]]], list[tuple[int, str]]]:
    """``{name: (its line, what it says, a text for each time)}`` and what is wrong, by line."""
    given, wrong = {}, []
    for n, line in enumerate(lines, first):
        name, colon, said = line.partition(":")
        if not line.strip():
            continue
        if line.startswith("#"):
            wrong.append((n, "there are no # comments: explain it as remark: ..."))
        elif not colon or not name or name != name.strip() or said and not said[0].isspace():
            wrong.append((n, f"{line.strip()[:50]!r} is not a setting: a name, a colon, a space and a value, from the start of the line"))
        elif name not in given:
            given[name] = (n, [said.strip()])
        elif name.rpartition(".")[2] in SEVERAL_LINES:
            given[name][1].append(said.strip())
        else:
            wrong.append((n, f"{name} is said already, on line {given[name][0]}"))
    return given, wrong


def _data(given: dict, wrong: list, body: str, text: str) -> dict:
    list_name, keys = PARTS[body]
    out: dict = {}
    parts: dict[str, dict] = {}
    for name, (n, said) in sorted(given.items(), key=lambda x: "." in x[0]):   # (what a list names, before what is said of it)
        top, dot, rest = name.partition(".")
        if name == body or top in JSON_ONLY:
            wrong.append((n, JSON_ONLY.get(top) or f"{body} is the text under the settings, not one of them"))
        elif not dot:
            if name == list_name:
                out[body] = text
            value = _value(name, said, "", n, wrong)
            if name == list_name:
                value = [parts.setdefault(x, {"name": x}) for x in value or []]
            out[name] = value
        elif top != list_name:
            wrong.append((n, f"there is no setting {name}: only {list_name} has settings with a dot"))
        else:
            _of_part(name, n, said, given, parts, keys, wrong)
    out.setdefault(body, text)
    return out


def _of_part(name: str, n: int, said: list[str], given: dict, parts: dict, keys: set, wrong: list) -> None:
    list_name, part, key, *word = name.split(".", 3) if name.count(".") > 1 else (*name.split("."), "")
    if part not in parts:
        wrong.append((n, f"{part!r} is not one of {list_name}: name it there ({list_name}: {', '.join([*parts, part])})"))
    elif key not in keys or bool("".join(word)) != (key == "labels"):
        near = difflib.get_close_matches(key, sorted(keys), n=1)
        wrong.append((n, f"there is no setting {name}" + (f" (did you mean {list_name}.{part}.{near[0]}{'.<choice>' if near[0] == 'labels' else ''}?)" if near else "")))
    else:
        kind = given.get(f"{list_name}.{part}.type", (0, [""]))[1][0]
        value = _value(key, said, kind, n, wrong)
        if word:
            parts[part].setdefault(key, {})[word[0]] = value
        else:
            parts[part][key] = value


def _value(key: str, said: list[str], kind: str, n: int, wrong: list):
    """What a setting's words stand for; ``kind``: of the answer's ``type``, which its ``default`` is of."""
    text = "\n".join(said)
    of = {"boolean": "flag", "number": "number", "list": "list"}.get(kind) if key == "default" else \
        "flag" if key in FLAGS else "number" if key in NUMBERS else "list" if key in LISTS else None
    why = None
    if not text.strip():
        why = f"{key} says nothing: write a value after the colon, or leave the line out"
    elif of == "flag" and text not in ("true", "false"):
        why = f"{key} is true or false, not {text[:40]!r}"
    elif of == "number" and not re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", text):
        why = f"{key} is a number, not {text[:40]!r}"
    elif of == "list" and (text[0] in "[\"'" or not all(x.strip() for x in text.split(","))):
        why = f"{key} is a list: its values with a comma between them, without brackets or quotes"
    elif of is None and len(text) > 1 and text[0] in "\"'" and text.endswith(text[0]) and text.count(text[0]) == 2:
        why = f"{key} is written without quotes around it"
    if why:
        wrong.append((n, why))
        return None
    return [x.strip() for x in text.split(",")] if of == "list" else json.loads(text) if of else text


def write(data: dict, body: str = "instructions") -> str | None:
    """The definition's data (``remarks.raw``) as such a text, or None when it says something that a setting cannot: the text is read
    again, and has to say the same."""
    list_name, _ = PARTS[body]
    data = {k: v for k, v in data.items() if k != "$schema" and not (k == list_name and v == [])}
    parts = data.get(list_name, [])
    if not isinstance(data.get(body), str) or not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
        return None
    out = [MARK]

    def say(name: str, value) -> None:
        if name.rpartition(".")[2] in SEVERAL_LINES and isinstance(value, str):
            out.extend(f"{name}: {line}".rstrip() for line in value.split("\n"))
        else:
            out.append(f"{name}: " + (value if isinstance(value, str) else ", ".join(map(str, value)) if isinstance(value, list) else json.dumps(value)))
    for key, value in data.items():
        if key == list_name:
            say(key, [p.get("name") for p in parts])
            for p in parts:
                for k, v in p.items():
                    if k == "labels" and isinstance(v, dict):
                        for choice, words in v.items():
                            say(f"{key}.{p.get('name')}.labels.{choice}", words)
                    elif k != "name":
                        say(f"{key}.{p.get('name')}.{k}", v)
        elif key != body:
            say(key, value)
    text = "\n".join([*out, MARK, "", data[body].strip()]) + "\n"
    try:
        return text if read(text, body) == {**data, body: data[body].strip()} else None
    except TextError:
        return None
