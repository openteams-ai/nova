"""A video's directions played on the application's own pages, with no browser and nothing recorded. Links, forms and dialogs are
followed as the page script follows them (``nova/web/assets.py``), and a step's target is looked for by the recorder's own rules
(``marketing/videos/pipeline/overlay.js``, ``find``). There is no layout here and no office editor: whether a target is seen, where its
label goes and what an editor does are a rehearsal's to prove. A target in an office document is looked for in the words of its file."""
import html.parser
import re
import urllib.parse

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
INLINE = {"a", "abbr", "b", "button", "code", "em", "i", "kbd", "label", "mark", "small", "span", "strong", "sub", "sup", "time"}
UNSEEN = {"head", "script", "style", "svg", "template", "title"}
CLICKED = {"button", "a", "summary", "label", "select", "input", "textarea"}
QUOTES = str.maketrans("“”‘’", "\"\"''")


class Miss(AssertionError):
    """A step the page does not take: the target is not there, or it does something else than the step says."""


def norm(text: str) -> str:
    return " ".join(text.translate(QUOTES).split()).lower()


class Node:
    def __init__(self, tag, attrs=(), up=None):
        self.tag, self.attrs, self.up, self.kids = tag, {k: v or "" for k, v in attrs}, up, []

    def walk(self):
        for k in self.kids:
            if isinstance(k, Node):
                yield k
                yield from k.walk()

    def _put_away(self) -> bool:
        """Hidden by the page itself. "Work in the document" is written hidden and shown by the page script, beside the document."""
        return self.tag in UNSEEN or self.attrs.get("type") == "hidden" or ("hidden" in self.attrs and "data-doc-work" not in self.attrs)

    def raw(self) -> str:
        """The words a person sees in it: what is hidden, and a closed part's, are not among them."""
        if self._put_away():
            return ""
        shown = [k for k in self.kids if self.tag != "details" or "open" in self.attrs or (isinstance(k, Node) and k.tag == "summary")]
        text = "".join(k if isinstance(k, str) else k.raw() for k in shown)
        return text if self.tag in INLINE else f" {text} "

    @property
    def text(self) -> str:
        return " ".join(self.raw().split())

    def up_to(self, *tags):
        n = self
        while n and n.tag not in tags:
            n = n.up
        return n

    def seen(self) -> bool:
        n = self
        while n:
            if n._put_away():
                return False
            if n.up and n.up.tag == "details" and "open" not in n.up.attrs and n.tag != "summary":
                return False
            n = n.up
        return True

    def after(self):
        """The elements beside it that follow it."""
        beside = [k for k in self.up.kids if isinstance(k, Node)] if self.up else []
        return beside[beside.index(self) + 1:] if beside else []


class _Tree(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.top = self.at = Node("#page")

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.at)
        self.at.kids.append(n)
        if tag not in VOID:
            self.at = n

    def handle_endtag(self, tag):
        n = self.at
        while n.up and n.tag != tag:
            n = n.up
        if n.up:
            self.at = n.up

    def handle_data(self, data):
        self.at.kids.append(data)


def tree(page: str) -> Node:
    t = _Tree()
    t.feed(page)
    return t.top


def _scripted(page: Node) -> Node:
    """What the page script adds that a person clicks: "Next: ..." on each part of a form in parts."""
    for nav in select(page, "nav.form-tabs"):
        form = nav.up_to("form") or nav.up
        for link in select(nav, "a")[1:]:
            form.kids.append(Node("button", [("type", "button")], form))
            form.kids[-1].kids = [f"Next: {link.text}"]
    return page


# ---------------------------------------------------------------------------------------------------- selectors
_PART = re.compile(r"""(?P<tag>[a-z][a-z0-9]*|\*)|\#(?P<id>[\w-]+)|\.(?P<cls>[\w-]+)|\[(?P<attr>[\w-]+)(?:(?P<op>[*^]?=)(?P<q>'?)(?P<val>[^\]]*?)(?P=q))?\]"""
                   r"""|:(?P<fn>has-text|text-is|has)\(""")


def _inside(css: str, i: int) -> int:
    """Where the bracket opened before ``i`` closes."""
    depth, quoted = 1, False
    while depth:
        c = css[i]
        quoted ^= c == "'"
        depth += 0 if quoted else (c == "(") - (c == ")")
        i += 1
    return i - 1


def _parse(css: str) -> list[tuple[str, list]]:
    """``[(how it stands to the one before: " ", ">" or "+", its parts)]``."""
    out, i, how, parts = [], 0, " ", []
    while i < len(css):
        if m := re.compile(r"\s*([>+])\s*|\s+").match(css, i):
            if parts:
                out.append((how, parts))
            how, parts, i = m.group(1) or " ", [], m.end()
            continue
        m = _PART.match(css, i)
        if not m:
            raise ValueError(f"a selector this does not read: {css!r}, from {css[i:]!r}")
        i = m.end()
        if m["fn"]:
            end = _inside(css, i)
            parts.append((m["fn"], css[i:end].strip("'") if m["fn"] != "has" else css[i:end]))
            i = end + 1
        else:
            parts.append(("tag", m["tag"]) if m["tag"] else ("id", m["id"]) if m["id"] else ("class", m["cls"]) if m["cls"]
                         else ("attr", (m["attr"], m["op"], m["val"])))
    return out + [(how, parts)]


def _is(n: Node, parts: list) -> bool:
    for kind, v in parts:
        if kind == "tag":
            ok = v in ("*", n.tag)
        elif kind == "id":
            ok = n.attrs.get("id") == v
        elif kind == "class":
            ok = v in n.attrs.get("class", "").split()
        elif kind == "attr":
            have = n.attrs.get(v[0])
            ok = have is not None and (v[1] is None or (have == v[2] if v[1] == "=" else have.startswith(v[2]) if v[1] == "^=" else v[2] in have))
        elif kind == "has":
            ok = bool(select(n, v))
        else:
            ok = norm(v) in norm(n.raw()) if kind == "has-text" else norm(v) == norm(n.raw())
        if not ok:
            return False
    return True


def select(scope: Node, css: str) -> list[Node]:
    """The elements under ``scope`` a selector finds, of the kinds the directions use (Playwright's ``:has-text``, ``:text-is`` and
    ``>> nth=`` among them)."""
    css, _, nth = css.partition(" >> nth=")
    found = [scope]
    for how, parts in _parse(css.strip()):
        near = ([k for n in found for k in n.kids if isinstance(k, Node)] if how == ">" else [n.after()[0] for n in found if n.after()] if how == "+"
                else [k for n in found for k in n.walk()])
        found = [n for n in dict.fromkeys(near) if _is(n, parts)]
    return found[int(nth):][:1] if nth else found


# ---------------------------------------------------------------------------------------------------- a person at a page
class Player:
    """One person's window on the application: ``app`` answers it as the server does."""

    def __init__(self, app, member: str):
        self.app, self.member, self.path, self.page, self.dialog = app, member, "", None, None
        self._confirms: dict[Node, tuple[Node, Node]] = {}

    def _ask(self, method, path, body=b"", modal=False, kind="application/x-www-form-urlencoded"):
        headers = {"cookie": f"nova_as={self.member}", "sec-fetch-site": "same-origin", "content-type": kind, **({"x-modal": "1"} if modal else {})}
        code, head, out = self.app.handle(method, path, headers, body)
        return code, {k.lower(): v for k, v in head.items()}, out.decode() if isinstance(out, bytes) else str(out)

    def goto(self, path: str):
        for _ in range(5):
            path = path.partition("#")[0]
            code, head, out = self._ask("GET", path)
            if code not in (302, 303):
                break
            path = urllib.parse.urljoin(path, head["location"])
        if code != 200:
            raise Miss(f"{path} answers {self.member} with {code}")
        self.path, self.page, self.dialog = path, _scripted(tree(out)), None

    def _open(self, href: str):
        code, head, out = self._ask("GET", href, modal=True)
        if code in (302, 303):
            return self.goto(urllib.parse.urljoin(href, head["location"]))
        if code != 200:
            raise Miss(f"the dialog {href} answers {self.member} with {code}")
        self._show(out)

    def _show(self, out: str):
        got = _scripted(tree(out))
        part = next((x[0] for css in ("main [data-modal-body]", "main form", "main") if (x := select(got, css))), None)
        body = next(iter(select(self.page, "body")), self.page)
        if self.dialog in body.kids:
            body.kids.remove(self.dialog)
        self.dialog = Node("dialog", [("open", "")], body)
        head = Node("h2", (), self.dialog)
        head.kids = [select(got, "main h1")[0].text] if select(got, "main h1") else []
        self.dialog.kids = [head, *(part.kids if part else [])]
        if part:
            for k in part.kids:
                if isinstance(k, Node):
                    k.up = self.dialog
        body.kids.append(self.dialog)

    def _ask_first(self, asked: Node, form: Node, button: Node):
        """The page script's own question before a move ("Are you sure?"), with the button that makes the move."""
        body = next(iter(select(self.page, "body")), self.page)
        self.dialog = Node("dialog", [("open", "")], body)
        box = Node("form", [("method", "dialog")], self.dialog)
        ok = Node("button", [("class", "danger" if "data-confirm-danger" in asked.attrs else "primary")], box)
        ok.kids = [asked.attrs.get("data-confirm-label") or "Confirm"]
        box.kids, self.dialog.kids = [asked.attrs["data-confirm"], ok], [box]
        body.kids.append(self.dialog)
        self._confirms[ok] = (form, button)

    # ---- targets
    def find(self, target: str, clicked: bool = False) -> Node:
        n = self._find(target)
        if n is None:
            raise Miss(f"nothing on {self.path} matches {target!r} for {self.member}")
        if not clicked:
            return n
        return next((x for x in _ups(n) if x.tag in CLICKED or x.attrs.get("role") == "button"), n)

    def _find(self, target: str):
        if target.startswith("css="):
            return next((n for n in select(self.page, target[4:]) if n.seen()), None)
        scope = self.dialog or next(iter(select(self.page, "body")), self.page)
        if target.startswith("row="):
            want = norm(target[4:])
            rows = [n for n in scope.walk() if n.tag in ("th", "dt", "label", "legend") and n.seen() and norm(n.raw()).startswith(want)]
            return min(rows, key=lambda n: len(norm(n.raw())), default=None)
        exact, wants = target.startswith("exact="), [norm(w) for w in re.sub(r"^(text|exact)=", "", target).split(" && ")]
        best, size = None, 10 ** 9
        for n in scope.walk():
            t = norm(n.raw() or n.attrs.get("value", ""))
            if (t == wants[0] if exact else all(w in t for w in wants)) and (len(t) < size or (len(t) == size and best in _ups(n))) and n.seen():
                best, size = n, len(t)
        return best

    # ---- what a person does
    def click(self, target: str, nav: bool = False, dialog: bool = False):
        """What the element does when it is clicked; it must be what the step says: another page (``nav``), a dialog, or neither."""
        n, was = self.find(target, clicked=True), (self.page, self.dialog)
        if n.tag == "a" and "href" in n.attrs:
            if "data-modal" in n.attrs:
                self._open(n.attrs["href"])
            elif not n.attrs["href"].startswith("#"):
                self.goto(urllib.parse.urljoin(self.path, n.attrs["href"]))
        elif n.tag == "button" and n.attrs.get("type", "submit") == "submit" and (form := n.up_to("form")):
            asked = next((x for x in (n, form) if x.attrs.get("data-confirm")), None)
            if n in self._confirms:
                self.dialog = None
                self._send(*self._confirms[n])
            elif asked:
                self._ask_first(asked, form, n)
            else:
                self._send(form, n)
        elif n.tag not in CLICKED:
            raise Miss(f"{target!r} on {self.path} is nothing to click (a {n.tag})")
        moved, opened = self.page is not was[0], self.dialog is not None and self.dialog is not was[1]
        if moved != nav or opened != dialog:
            raise Miss(f"a click on {target!r} (from {self.path}) " + ("opens a dialog" if opened else "goes to another page" if moved else "stays on the page")
                       + f"; the step says nav = {nav}, dialog = {dialog}")

    def fill(self, target: str, text: str):
        self.find(target, clicked=True).attrs["value"] = text

    def choose(self, target: str, words: str):
        options = [o for o in self.find(target, clicked=True).walk() if o.tag == "option"]
        pick = next((o for o in options if o.text == words), None) or next((o for o in options if o.attrs.get("value") == words), None)
        if pick is None:
            raise Miss(f"{target!r} on {self.path} does not offer {words!r}: {[o.text for o in options]}")
        for o in options:
            o.attrs.pop("selected", None)
        pick.attrs["selected"] = ""

    def _send(self, form: Node, button: Node):
        fields = []
        for n in form.walk():
            name, kind = n.attrs.get("name"), n.attrs.get("type", "")
            if n.tag not in ("input", "select", "textarea") or not name or "disabled" in n.attrs or kind in ("submit", "button", "file"):
                continue
            if n.tag == "select":
                options = [o for o in n.walk() if o.tag == "option"]
                value = [o.attrs.get("value", o.text) for o in options if "selected" in o.attrs] or ([] if "multiple" in n.attrs else [options[0].attrs.get("value", "")] if options else [])
            elif kind in ("checkbox", "radio"):
                value = [n.attrs.get("value", "on")] if "checked" in n.attrs else []
            else:
                value = [n.attrs.get("value", n.raw().strip() if n.tag == "textarea" else "")]
            of_its_name = [x for x in form.walk() if x.attrs.get("name") == name and "checked" in x.attrs]
            if "required" in n.attrs and not any(value) and not (kind == "radio" and of_its_name):   # one of a radio's choices is enough
                raise Miss(f"{self.path}: the form is not sent: {name} is required and empty")
            fields += [(name, v) for v in value]
        if button.attrs.get("name"):
            fields.append((button.attrs["name"], button.attrs.get("value", "")))
        to = urllib.parse.urljoin(self.path, button.attrs.get("formaction") or form.attrs.get("action") or self.path)
        modal = self.dialog is not None and self.dialog in _ups(form)
        body = urllib.parse.urlencode(fields)
        if form.attrs.get("method", "get").lower() == "get":
            to = to.partition("?")[0] + "?" + body
            return self._open(to) if modal else self.goto(to)
        code, head, out = self._ask("POST", to, body.encode(), modal=modal)
        if code in (302, 303) or head.get("x-redirect"):
            return self.goto(urllib.parse.urljoin(self.path, head.get("x-redirect") or head["location"]))
        if code != 200:
            said = [n.text for n in select(tree(out), "[role=alert]")] or [tree(out).text[-400:]]
            raise Miss(f"{to} refuses {self.member} ({code}): {' '.join(said)[:600]}")
        if modal and "data-modal-stay" in out:
            return self._show(out)
        self.goto(self.path)


def _ups(n: Node):
    while n:
        yield n
        n = n.up
