"""The record type form with no organization behind it: the page's own code (``nova/web/definitions_pages.py``) over types held in
memory, for tests of what the form draws, reads back and refuses. What an organization does with the type is tested with one
(tests/test_type_form.py)."""

import html
import re
from types import SimpleNamespace

from nova import remarks, schema
from nova.web.definitions_pages import DefinitionPages
from test_web import _BuilderForm, _textarea


class Desk(DefinitionPages):
    """``types``: the organization's own, as their texts say them; ``spaces``: which of them are kinds of space."""

    def __init__(self, *types: dict, spaces=()):
        self.types: dict = {}
        self.hub = SimpleNamespace(
            record_types=lambda: self.types, definition_versions=lambda kind, did: [], space_types=lambda: list(spaces),
            data_classes=lambda: [{"id": "plain", "name": "Plain"}], with_module_additions=lambda kind, source: source,
            check_definition=lambda kind, source: self.read(source), drafts=lambda kind, did=None, author=None: [])
        for t in types:
            self.types[t["id"]] = self.read(remarks.dumps(t))

    # what the language asks of an organization's types
    def read(self, source: str):
        return schema.parse(source, catalog=self)

    def type_parent(self, ext, tid):
        return self.types.get(ext), None

    def is_a(self, t, of) -> bool:
        rt = self.types.get(t) or schema.bases().get(t)
        return rt is not None and rt.is_a(of)

    # what the page asks of the server
    def then_approved(self, me) -> str:
        return "Saving is a proposal."

    def form(self, req) -> dict:
        return req["form"]

    def layout(self, req, title, body, crumbs=()):
        return body

    def told(self, reasons) -> list[str]:
        """The reasons as their texts say them: nobody is signed in to be told a specification's name."""
        return [str(r) for r in reasons]

    def _in_force(self, kind, did):
        return None

    def page_definition_edit(self, req, kinds, did, *, source, note="", problems=()):
        return "".join(f"<li>{html.escape(p)}</li>" for p in problems) + f'<textarea name="source">{html.escape(source)}</textarea>'

    # what a test does with it
    def press(self, form, op: str) -> str:
        """A button of the form, or of the page of its text: the page that comes back."""
        sent: dict = {}
        for k, v in [*form, ("op", op)]:
            sent.setdefault(k, []).append(v)
        return self.post_type_build({"method": "POST", "form": sent, "me": {"id": "rana"}}, "types")

    def show(self, doc: dict) -> str:
        """The form of a type written as text."""
        return self.press([("source", remarks.dumps(doc)), ("note", "")], "form")

    def text(self, form) -> dict:
        """What the form says, as its text."""
        return remarks.loads(_textarea(self.press(form, "json"), "source"))


def controls(page: str) -> list:
    """What a browser would post for the form."""
    return _BuilderForm(page).pairs


def filled(form, **values) -> list:
    """The form's pairs with some controls filled in (``f_1_label="Assignee"`` is the control ``f.1.label``; None takes one off)."""
    named = {re.sub(r"^(t|f_\d+)_", lambda m: m.group(0).replace("_", "."), k): v for k, v in values.items()}
    return [(k, v) for k, v in form if k not in named] + [(k, v) for k, v in named.items() if v is not None]


def row(page: str, i: int) -> str:
    """One row of the Fields section, as it is drawn."""
    return html.unescape(re.search(rf'<div class="fb-field fb-fd"[^>]* id="b-f{i}".*?</div></div>(?=<div class="fb-field|<details|<p|<div class="actions)', page, re.S).group(0))


def ticks(page: str, name: str) -> list[tuple[str, str, bool]]:
    """The ticks of one list of the form: each one's value, its words and whether it is on."""
    return [(html.unescape(v), html.unescape(w), bool(on)) for v, on, w in re.findall(
        rf'name="{re.escape(name)}" value="([^"]*)"( checked)?> <span>(.*?)</span>', page)]


def kept(page) -> str:
    """The answer the form shows to where the type's records are kept."""
    return re.search(r'<input type="radio" name="t\.kept" value="(\w+)"[^>]* checked>', page).group(1)


def placed(form, answer, *places, own=False) -> list:
    """The form's pairs with that question answered."""
    return [(k, v) for k, v in form if k not in ("t.kept", "t.in", "t.in_own")] + [("t.kept", answer)] + [("t.in", p) for p in places] \
        + ([("t.in_own", "1")] if own else [])
