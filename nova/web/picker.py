"""A choice among many, drawn one way (#774): ``picker``, the control of a field that names one thing, or several, of a list or of what
a search finds.

What it draws is a plain control of a form: a drop-down for a list, a text box for a search. That is what the form posts, with the
script or without. The script (``pickers`` in ``assets.py``) puts a box in its place that opens a list and searches it as words are
typed, each choice by its name and one line on what it is, by keyboard as WAI-ARIA describes a combobox. It does so for every
drop-down of a form with more than ``MANY`` choices, whoever drew it, so a page has to say nothing to get it; ``picker`` is how a page
gives a choice its line, says why one cannot be taken, names an address that finds more, or has a short list searched too.

It asks nobody what they may see. Whoever gives the choices, and the page behind ``find``, gives only what its reader may."""

from __future__ import annotations

import html
from collections.abc import Iterable
from typing import NamedTuple

e = html.escape
MANY = 7   # with more choices than this a drop-down is searched


class Choice(NamedTuple):
    """One thing to choose."""

    value: str
    words: str        # its name
    line: str = ""    # what it is, of which its first line is shown
    off: str = ""     # why it cannot be chosen: it is shown, saying so, and not taken ("already in")
    whole: str = ""   # its name in full (a place's path), where ``words`` says it another way
    origin: str = ""  # the module or connector it came with, as ``Hub.origin`` says it: nothing for the organization's own and Nova's


LINE = 140   # characters of a line


def line(text) -> str:
    """A description as the one line a choice has: its first line, cut at a word where it is long."""
    said = " ".join(str(text or "").strip().partition("\n")[0].split())
    return said if len(said) <= LINE else said[:LINE].rpartition(" ")[0].rstrip(" ,;:") + "…"


def mark(origin: str) -> str:
    """Where a choice came from, beside its name on a page: muted at the end of its line, and read after the name."""
    return f'<span class="from"><span class="visually-hidden">, from </span>{e(origin)}</span>' if origin else ""


def from_attr(origin: str) -> str:
    """What the script reads of where a choice came from, for a row a form draws itself (``data-pick-row``)."""
    return f' data-from="{e(origin)}"' if origin else ""


def option(c: Choice, chosen: bool = False, more_attrs: str = "") -> str:
    """One choice as an ``<option>``. What the script reads of it is in ``data-line``, ``data-off`` and ``data-from``; without the script one
    that cannot be chosen says why after its name, and one a module brought says which."""
    said = line(c.line)
    more = (f' title="{e(c.whole)}"' if c.whole else "") + (f' data-line="{e(said)}"' if said else "") + (f' data-off="{e(c.off)}" disabled' if c.off else "")
    more += from_attr(c.origin) + more_attrs
    return (f'<option value="{e(c.value)}"{" selected" if chosen else ""}{more}>{e(c.words)}'
            f'{f" ({e(c.off)})" if c.off else ""}{f" (from {e(c.origin)})" if c.origin else ""}</option>')


def picker(name: str, choices: Iterable, value=None, *, attrs: str = "", blank: str | None = "", required: bool = False,
           several: bool = False, find: str = "", typed: bool = False, hint: str = "", search: bool = False, size: int = 6) -> str:
    """The control of a field ``name``, to be put in its label (or given its name in ``attrs``).

    ``choices``: what may be chosen, each a ``Choice``, or ``(value, words[, line[, off[, whole]]])``. ``value``: what is chosen, one or (with
    ``several``) a list; one that is not among the choices is the caller's to add, or it is lost when the form is saved.
    ``attrs``: more attributes, as written (`` id="…" aria-describedby="…"``, `` aria-label="…"``).
    ``blank``: the words for nothing chosen, first in the list; None for no such choice (one is always chosen).
    ``search``: searched however few the choices are.

    ``find``: the address that finds more than ``choices`` holds: ``GET <find>?q=words`` (``&q=`` when it has a query) answers
    ``{"records": [{"target", "words", "about"}]}``: the value, its name and its line. The control is then a text box, ``choices`` what
    it suggests at once, and what is typed in it and not picked is posted as typed (several: values with commas between), so whatever
    reads the form finds a thing by its name too. ``typed``: such a box with no address to ask. ``hint``: what the empty box says."""
    given = [c if isinstance(c, Choice) else Choice(*c) for c in choices]
    held = [str(v) for v in (value if isinstance(value, (list, tuple, set)) else [value]) if v not in (None, "")]
    req = " required" if required else ""
    if find or typed:
        lid = "pk-" + "".join(ch if ch.isalnum() else "-" for ch in name)
        return (f'<input name="{e(name)}"{attrs} data-picker{f' data-find="{e(find)}"' if find else ""}{" data-several" if several else ""} list="{e(lid)}" '
                f'value="{e(", ".join(held))}" autocomplete="off" placeholder="{e(hint)}"{req}><datalist id="{e(lid)}">'
                + "".join(option(c) for c in given if not c.off) + "</datalist>")
    first = "" if several or blank is None else f'<option value="">{e(blank)}</option>'
    return (f'<select name="{e(name)}"{attrs}{" data-picker" if search else ""}{f" multiple size={size}" if several else ""}{req}>{first}'
            + "".join(option(c, c.value in held) for c in given) + "</select>")
