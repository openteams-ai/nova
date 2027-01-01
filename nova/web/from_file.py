"""**From a file** on the editors of definitions: a person who has a definition written already chooses its file (an action: its two
files) instead of pasting it. The text goes into the editor, checked as it is when proposed, and nothing is saved or proposed by
choosing a file. One reading of a chosen file and one card for every kind."""
from __future__ import annotations

from .. import remarks
from ..hub import Invalid
from ..view_files import MAX_BYTES

# a kind, as a refusal names it
WORDS = {"type": "a record type", "workflow": "a workflow", "screen": "a screen", "view": "a view", "skill": "a skill",
         "action": "an action", "gate": "a gate", "settings": "a settings page"}


def text_of(name: str, data: bytes, most: int = MAX_BYTES, what: str = "a definition") -> str:
    """The text of a chosen file, or Invalid in words: too large, or no text."""
    if len(data) > most:
        raise Invalid(f"the file {name} is too large: {what} is at most {most // 1024} KiB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = "\x00"
    if "\x00" in text:
        raise Invalid(f"the file {name} is not a text file")
    return text.replace("\r\n", "\n")


def kind_of(text: str) -> str | None:
    """Which kind of definition ``text`` is, by what it says; None where it does not show (the editor's check then says what is
    wrong with it)."""
    if not remarks.is_json(text):
        return "skill" if text.lstrip().startswith("---") else None   # a skill's Markdown file begins with its own keys
    try:
        doc = remarks.loads(text)
    except remarks.TextError:
        return None
    if not isinstance(doc, dict):
        return None
    has = doc.keys()
    if "widget" in has:
        return "view"
    if "tab" in has:
        return "screen"
    if has & {"state", "edge", "step"}:
        return "workflow"
    if {"message", "types"} <= has:
        return "gate"
    if "record" in has and has & {"reads", "writes", "code", "output", "params", "asks"}:
        return "action"
    if "instructions" in has:
        return "skill"
    if has & {"plural", "label", "key", "extends"}:
        return "type"
    return "settings" if {"id", "title", "field"} <= has else None


def right_kind(name: str, text: str, kind: str) -> None:
    """Invalid where the file is plainly a definition of another kind than the one made here."""
    if (found := kind_of(text)) and found != kind:
        raise Invalid(f"the file {name} is {WORDS[found]}, and here you make {WORDS[kind]}")


def card(address: str, kind: str, *, new: bool, then: str = "propose", hidden: str = "") -> str:
    """The card on an editor. ``then``: what keeps the text, ``propose`` or ``save``. ``new``: nothing is there yet."""
    files = ('Choose its two files together: the definition (.json) and the code (.py). They fill'
             if kind == "action" else f'Choose its file ({".md or .json" if kind == "skill" else ".json"}). It fills')
    accept = {"action": ".json,.py,application/json,text/x-python", "skill": ".md,.json,text/markdown,application/json"}.get(
        kind, ".json,application/json")
    return (f'<form method="post" action="{address}" enctype="multipart/form-data" class="card from-file">{hidden}'
            f'<p><b>Is it written already?</b> {files} {"the form" if new else "this form"}; nothing is saved until you {then} it.</p>'
            '<label class="btn secondary" style="cursor:pointer">From a file '
            f'<input type="file" name="file"{" multiple" if kind == "action" else ""} accept="{accept}" required '
            'onchange="this.form.submit()" style="width:0;height:0;opacity:0;position:absolute"></label>'
            '<noscript><button class="secondary">Read it in</button></noscript></form>')
