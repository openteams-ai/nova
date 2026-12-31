"""An activity feed says what each person did in plain words, and no class of Nova defines a name twice: the second would replace the first
without a word, as it once did with the feed's words."""
import ast
import re
from pathlib import Path

from conftest import M, dms_org, visit_run
from nova import hooks
from nova.hub import Hub
from nova.web.server import App

ROOT = Path(__file__).resolve().parent.parent


def named(node) -> list[str]:
    """The names a statement of a class body gives a value or a function to; none for a second half that is meant (a property's setter)."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [] if any(isinstance(d, ast.Attribute) and d.attr in ("setter", "getter", "deleter") for d in node.decorator_list) else [node.name]
    if isinstance(node, ast.Assign):
        return [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
    return [node.target.id] if isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name) else []


def twice(source: str) -> list[str]:
    out = []
    for c in ast.walk(ast.parse(source)):
        seen: dict[str, int] = {}
        for node in c.body if isinstance(c, ast.ClassDef) else []:
            for name in named(node):
                if name in seen:
                    out.append(f"{c.name}.{name}: line {seen[name]}, and again on line {node.lineno}")
                seen[name] = node.lineno
    return out


def test_no_class_defines_a_name_twice():
    assert twice("class A:\n W = 1\n def f(self): pass\n W = 2\n def f(self): pass") == [
        "A.W: line 2, and again on line 4", "A.f: line 3, and again on line 5"]
    assert twice("class A:\n @property\n def f(self): pass\n @f.setter\n def f(self, v): pass") == []
    found = {str(p.relative_to(ROOT)): t for d in ("nova", "modules") for p in sorted((ROOT / d).rglob("*.py")) if (t := twice(p.read_text()))}
    assert found == {}


def in_two(cls) -> dict[str, list[str]]:
    """The functions two of the classes that ``cls`` is put together from both give: the one named first there is the only one ever called."""
    given: dict[str, list[str]] = {}
    for part in cls.__mro__[:-1]:
        for name, what in vars(part).items():
            if not (name.startswith("__") and name.endswith("__")) and (callable(what) or isinstance(what, (staticmethod, classmethod, property))):
                given.setdefault(name, []).append(part.__name__)
    return {name: parts for name, parts in given.items() if len(parts) > 1}


def test_no_two_parts_of_the_app_or_of_the_hub_give_one_name():
    one, two = type("One", (), {"said": staticmethod(repr), "FRESH": 1}), type("Two", (), {"said": repr, "read": repr, "FRESH": 2})
    assert in_two(type("Both", (one, two), {})) == {"said": ["One", "Two"]}
    assert in_two(App) == {} and in_two(Hub) == {}


def test_a_feed_says_what_each_did(hub):
    run = hub.engine.run(visit_run(hub)["id"])
    events = [*hub.track.list(run_id=run["id"], limit=500), *hub.track.list(subject=run["record"], limit=500)]
    feed = App(hub)._activity(events, M(hub, "amara"))
    words = {" ".join(re.sub(r"<[^>]+>", " ", x).split()) for x in re.findall(r"</b> (.*?)</div>", feed)}
    assert {"started this work", "started a step", "finished a step", "created", "changed"} <= words
    assert not [w for w in words if re.fullmatch(r"(run|step|item|record) \w+", w)]   # an event's stored name


def written(source: str) -> set[str]:
    """The events a source file writes to the track with the work they belong to, by the name it spells out."""
    calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "append"
             and any(k.arg == "run_id" for k in n.keywords) and len(n.args) > 1]
    return {c.value for n in calls for c in ast.walk(n.args[1]) if isinstance(c, ast.Constant) and re.fullmatch(r"[a-z]+\.[a-z_]+", str(c.value))}


def test_every_event_written_about_work_has_words_for_the_feed(hub):
    assert written('t.append(a, "x.one" if b else "x.two", s, run_id=r)\nt.append(a, "x.three", s)') == {"x.one", "x.two"}
    files = [p for d in ("nova", "modules") for p in (ROOT / d).rglob("*.py")]
    events = set().union(*(written(p.read_text()) for p in files))
    dms_org(hub)
    editor = hooks.editing(hub.pack)["events"]   # (the office editor's are said by the module that edits)
    assert len(events) > 30 and sorted(events - set(App.FEED_WORDS) - set(editor)) == []
    ref = "Patient/none"
    hub.track.append(M(hub, "amara"), "coedit.saved", ref)
    assert "saved the document" in App(hub)._activity(hub.track.list(subject=ref), M(hub, "amara"))
    assert "item.completed" in App.FEED_WORDS and "gate.decided" in App.FEED_WORDS   # (written under a name handed on)


def test_an_events_name_on_the_track_is_the_word_on_screen_today(hub):
    app = App(hub)
    assert app._action_name("member.roles_changed") == "Member groups changed"
    assert app.FEED_WORDS["record.created"] == "created"
