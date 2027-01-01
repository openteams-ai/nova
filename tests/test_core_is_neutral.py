"""The core assumes no business: its code and its pages say nothing of any one organization.

Two guards, over one vocabulary. The vocabulary is not a list someone keeps: it is read from every pack and module
the repository ships (the overlays and modules: their record types, groups, schemes, workflows, blocks, skills,
views, portal kinds, members and subject words), plus a short list of words of trades Nova no longer ships a module
for (``tests/core_vocabulary.toml``, ``hand``). A new overlay's or module's words are banned from the core the day the pack is added.

- The source guard reads the core's code (``nova/**/*.py``: every string that is not a docstring, and every
  name) and the base types' values.
- The rendered guard starts an organization that is none of the shipped ones (``tests/packs/neutral``, a boatyard),
  renders every GET route of the web app as each of its members, and reads what the pages say.

What the core may still say is written down with its reason in ``tests/core_vocabulary.toml``; an entry there that
nothing needs any more fails, so the list cannot rot either.
"""

from __future__ import annotations

import ast
import functools
import html
import re
import tomllib
from pathlib import Path

import pytest

from conftest import quiet, snapshot_hub
from nova import pack as packmod, remarks

ROOT = Path(__file__).parent.parent
CORE = ROOT / "nova"
NEUTRAL = str(Path(__file__).parent / "packs" / "neutral")


# ------------------------------------------------------------------------------------------------- the vocabulary
def _words_of(part) -> dict[str, str]:
    """The words one pack or module is written in: its ids, and what it calls whoever its work is about."""
    out: dict[str, str] = {}

    def add(word, what):
        if isinstance(word, str) and word.strip():
            out.setdefault(word.strip(), f"{part.id}: {what}")
    add(part.id, "its id")
    add((part.organization or {}).get("id"), "the organization's id")
    for t in part.type_sources:
        add(t, "a record type")
    for dc in part.data_classes:
        add(dc["id"], "a scheme")
        for t in dc.get("record_types", []):
            add(t, "a record type")
    for r in part.roles:
        add(r["id"], "a group")
    for kind, ids in (("a workflow", part.workflow_sources), ("a block", part.block_sources), ("a skill", part.skills),
                      ("a view", part.view_sources), ("a portal kind", (part.portal or {}).get("kinds") or {})):
        for i in ids:
            add(i, kind)
    for m in part.members:
        add(m["id"], "a member")
    for ev in getattr(part, "events", None) or []:
        add(ev.get("id"), "an event")
    for key in ("label", "plural", "path", "registered_event"):
        add((part.subject or {}).get(key), f"its subject's {key}")
    return out


def _load(path: Path, kind: str):
    if kind == "module":
        return [packmod.load_module(str(path), run_code=False)]
    p = packmod.load(str(path), run_code=False, run_modules=False)
    return [p, *p.modules]


@functools.cache
def allowances() -> dict:
    return tomllib.loads((Path(__file__).parent / "core_vocabulary.toml").read_text())


@functools.cache
def vocabulary() -> dict[str, str]:
    """Every word the core may not say, and where it comes from."""
    out: dict[str, str] = {}
    places = [(d, "organization") for d in sorted((ROOT / "overlays").glob("*")) if (d / "pack.json").exists()]
    places += [(d, "module") for d in sorted((ROOT / "modules").iterdir()) if (d / "module.json").exists()]
    # what Nova ships, and no more: the test-only organizations under tests/packs (the workshop, the office, a sailing
    # school, ...) are never shipped, so their words are the tests', not a trade's for the core to avoid
    for d, kind in places:
        for part in _load(d, kind):
            for w, why in _words_of(part).items():
                out.setdefault(w, why)
    for w in allowances()["hand"]:
        out.setdefault(w, "a word of a trade Nova no longer ships a module for")
    return out


@functools.cache
def _pattern(word: str) -> re.Pattern:
    """The word standing alone: an id as it is written (``Encounter``, ``front-desk``), other words in any case."""
    return re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(word) + r"(?![A-Za-z0-9_-])",
                      0 if re.search(r"[A-Z]", word) else re.I)


@functools.cache
def _any_of(words: frozenset) -> list[re.Pattern]:
    """Two patterns that find whether any of the words is said at all: one for ids, one for words in any case."""
    out = []
    for flags, some in ((0, [w for w in words if re.search(r"[A-Z]", w)]),
                        (re.I, [w for w in words if not re.search(r"[A-Z]", w)])):
        if some:
            out.append(re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(map(re.escape, sorted(some, key=len, reverse=True)))
                                  + r")(?![A-Za-z0-9_-])", flags))
    return out


def said_in(text: str, words) -> set[str]:
    words = frozenset(words)
    if not any(p.search(text) for p in _any_of(words)):
        return set()
    return {w for w in words if _pattern(w).search(text)}


# ------------------------------------------------------------------------------------------------ the source guard
@functools.cache
def source_hits() -> dict[tuple[str, str], list[int]]:
    """(file, word) -> the lines of the core that say it."""
    vocab = vocabulary()
    plain = {w for w in vocab if re.fullmatch(r"[a-z0-9]+", w)}   # a word that can be part of a name
    hits: dict[tuple[str, str], list[int]] = {}
    for p in sorted(CORE.rglob("*.py")):
        rel = str(p.relative_to(CORE))
        tree = ast.parse(p.read_text())
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                for w in said_in(n.value, vocab):  # the line of a long string (a script, a page) that says it
                    at = n.lineno + n.value[:_pattern(w).search(n.value).start()].count("\n")
                    hits.setdefault((rel, w), []).append(at)
                continue
            else:
                name = (getattr(n, "id", None) if isinstance(n, ast.Name) else
                        getattr(n, "attr", None) if isinstance(n, ast.Attribute) else
                        getattr(n, "name", None) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else
                        getattr(n, "arg", None) if isinstance(n, (ast.arg, ast.keyword)) else None)
                if not isinstance(name, str):
                    continue
                found = ({name} & set(vocab)) | (set(name.lower().split("_")) & plain)
            for w in found:
                hits.setdefault((rel, w), []).append(n.lineno)
    for p in sorted((CORE / "base").glob("*.json")):
        def values(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    if k != "remark":   # a remark is what a comment was: for people, read by nothing, so no word of it is said
                        yield from values(x)
            elif isinstance(v, list):
                for x in v:
                    yield from values(x)
            elif isinstance(v, str):
                yield v
        for w in said_in("\n".join(values(remarks.loads(p.read_text()))), vocab):
            hits.setdefault((f"base/{p.name}", w), []).append(0)
    return hits


def _allowed_pairs(table: str) -> set[tuple[str, str]]:
    return {(a["file"], w) for a in allowances().get(table, []) for w in a["words"]}


def test_the_core_s_code_says_nothing_of_a_pack():
    """No string and no name in the core is a pack's record type, group, scheme, workflow, block, skill, view,
    member or subject word, or a word of a trade they serve. What it may say (a general word a pack also uses; a standard an
    integration speaks) is in tests/core_vocabulary.toml with its reason."""
    generic = set(allowances()["generic"])
    ok = _allowed_pairs("allow") | _allowed_pairs("known")
    vocab = vocabulary()
    found = sorted(f"nova/{f}:{lines[0]} says {w!r} ({vocab[w]})"
                   for (f, w), lines in source_hits().items() if w not in generic and (f, w) not in ok)
    assert found == [], "\n".join(["the core names something of a pack:", *found])


def test_every_allowance_is_still_needed():
    """An allowance nothing needs is a hole a new leak walks through: a general word no pack uses any more or the
    core no longer says, or a file's allowance for a word the file no longer says."""
    hits, vocab = source_hits(), vocabulary()
    said = {w for _, w in hits}
    stale = [f"generic {w!r}: no pack uses it" for w in allowances()["generic"] if w not in vocab]
    stale += [f"generic {w!r}: the core does not say it" for w in allowances()["generic"]
              if w in vocab and w not in said and w not in rendered_words()]
    for table in ("allow", "known"):
        stale += [f"{table} {f}: {w!r} is not said there" for f, w in sorted(_allowed_pairs(table))
                  if (f, w) not in hits]
    for a in allowances().get("allow", []) + [{"reason": r} for r in allowances()["generic"].values()]:
        assert str(a.get("reason") or "").strip(), f"an allowance needs its reason: {a}"
    assert stale == [], "\n".join(stale)


# ---------------------------------------------------------------------------------------------- the rendered guard
def _build(h):
    """One of everything a page can show: two subjects, each with a part; two parts walked by their workflow (the agent has no answer, so
    it passes its work up: one job waits on a person's estimate, the other on a decision), a booking, and members
    of each kind."""
    from nova.agents.runner import run_all_local
    h.install(NEUTRAL)
    mel, bo = h.member("mel"), h.member("bo")
    holder = h.create_record(mel, "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    ref = f"Holder/{holder['id']}"
    jobs = [h.create_record(mel, "Job", {"holder": {"reference": ref}, "what": what, "asked": "2026-11-02",
                                         "stage": "estimating"})
            for what in ("Replace the bilge pump", "Antifoul the hull")]
    run_all_local(h, log=quiet)
    runs = [h.db.runs.find_one({"record": f"Job/{j['id']}"}) for j in jobs]
    open_item = lambda run: h.db.items.find_one({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})  # noqa: E731
    h.engine.complete(bo, open_item(runs[1])["id"], {"hours": 6, "summary": "Two coats, one day on the hard"})
    haul = h.create_record(mel, "Haulout", {"holder": {"reference": ref}, "start": "2026-11-27T09:00:00-04:00",
                                            "end": "2026-11-27T10:00:00-04:00", "reason": "Winter storage",
                                            "crew": [bo["id"]]})
    vessel = h.create_record(mel, "Vessel", {"name": "Marguerite", "hull": "NS 4471", "keeper": {"reference": ref}})
    survey = h.create_record(mel, "Survey", {"vessel": {"reference": f"Vessel/{vessel['id']}"}, "on": "2026-10-14",
                                             "finding": "Rudder bearing worn"})
    return {"Holder": holder["id"], "Job": jobs[0]["id"], "Haulout": haul["id"], "run": runs[0]["id"],
            "Vessel": vessel["id"], "Survey": survey["id"],
            "key": jobs[0]["meta"]["key"], "items": [open_item(r)["id"] for r in runs], "seq": h.track.list(limit=1)[0]["seq"]}


@pytest.fixture
def yard(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    vocabulary()  # read from the shipped modules, before they are taken off the shelf
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path)  # no module on offer: the Modules page lists what is
    return snapshot_hub("neutral", NEUTRAL, _build, result=True)


SKIP = {  # GET routes the walk does not ask for, and why
    r"/logout": "signs the member out",
    r"/modules/(?P<mid>[a-z][a-z0-9-]*)": "the neutral organization installs no module",
    r"/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)": "the old address of a page that is a view now, and the neutral organization has none",
    r"/api/mentions/(?P<mid>mn-[0-9a-f]+)": "nobody was mentioned",
    r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)": "the neutral organization's overlay declares no settings of its own",
    r"/settings/frames": "the neutral organization has no Frames registry (tests/test_agent_frames.py walks the page)",
    r"/api/frames/(?P<sha>[0-9a-f]{64})": "the neutral organization keeps no Frame",
    r"/blocks/(?P<bid>[\w-]+)": "the neutral organization has no block",
    r"/outbox/(?P<oid>\d+)/files/(?P<blob>[0-9a-f]{64})": "the neutral organization sends no message with a file",
    r"/api/outbox/(?P<oid>\d+)/files/(?P<blob>[0-9a-f]{64})": "the neutral organization sends no message with a file",
    r"/blocks/(?P<bid>[\w-]+)/edit": "the neutral organization has no block",
    r"/api/pictures/(?P<run>[\w-]+)": "nobody in the neutral organization asked for a picture (tests/test_prompt_box.py)",
    r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/spaces/(?P<stype>[A-Za-z][\w]*)/(?P<sid>[\w.-]+)": "the neutral organization has no space",
}
DEFINED = {"types": "Job", "views": "yard-board", "skills": "job-estimate"}


def _urls(pattern: str, ids: dict, subjects: list[dict], *, types=("Holder", "Job", "Haulout", "Vessel", "Survey"),
          defined=None, pick=None) -> list[str]:
    """Addresses that match a route's pattern, for the records, run, items and definitions the organization has.
    ``types``, ``defined`` and ``pick`` say what another organization has (the boatyard's by default)."""
    defined = DEFINED if defined is None else defined
    groups = re.findall(r"\(\?P<(\w+)>", pattern)
    runs = pattern.startswith(("/runs", "/api/runs"))
    pick = {"iid": ids["items"], "wid": ["yard-job"], "vid": ["yard-board"], "seq": [str(ids["seq"])],
            "mid": ["una", "bo", "yard-agent"],
            "field": ["what"], "key": [ids["key"]], "verb": ["take-over", "release"], "blob": ["0" * 64], "did": ["yard-board"], "version": ["1"],
            "aid": ["docs-nobody"], "ref": ["organization"], "sid": ["job-page"], **(pick or {})}  # no agent answers from documents here: each page says so
    variants = [{}]
    if "rtype" in groups:
        variants = [{"rtype": t, "rid": ids[t]} for t in types]
    elif "rid" in groups:
        variants = [{"rid": ids["run"] if runs else ids["Job"]}]
    if "sp" in groups:   # each subject's own pages
        variants = [{**v, "sp": sd["path"], "pid": ids[sd["type"]]} for v in variants for sd in subjects]
    if "kinds" in groups:
        variants = [{**v, "kinds": k, "did": d} for v in variants for k, d in defined.items()]
    for g in groups:
        if g in ("rtype", "rid", "kinds", "sp", "pid") or g == "did" and "kinds" in groups:
            continue
        if g not in pick:
            return []
        variants = [{**v, g: x} for v in variants for x in pick[g]]
    out = []
    for v in variants:
        url = re.sub(r"\(\?P<(\w+)>(?:[^()]|\([^()]*\))*\)", lambda m: v[m.group(1)], pattern)
        out.append(url.replace(r"(?:\$|%24)", "$").replace("\\", ""))
    return out


def _visible(body: bytes) -> str:
    """What a page says: its markup without scripts and styles (the source guard reads those), entities resolved."""
    text = body.decode("utf-8", "replace")
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", text)
    return html.unescape(text)


@functools.cache
def rendered_words() -> frozenset:
    return frozenset(allowances().get("rendered", {}))


def test_every_page_of_an_organization_that_is_none_of_ours_says_nothing_of_ours(yard):
    """A boatyard's pages, every GET route as every member: nothing the core answers (a page, a refusal, an API's
    JSON) says a word of another organization, and nothing fails. A route the walk has no address for is named in SKIP
    with its reason, so a new route is walked or explained."""
    from nova import learn
    from nova.web.server import App
    hub, ids = yard
    app = App(hub, dev=True)
    own = {w for part in (hub.pack, *hub.pack.modules) for w in _words_of(part)}   # its own, and those of the modules every organization has
    banned = frozenset(w for w in vocabulary() if w not in own and w not in allowances()["generic"])
    members = list({tuple(m["roles"]) + (m.get("kind", "person"),): m["id"] for m in hub.pack.members}.values())
    texts = [{"kind": "type", "id": "Job", "source": hub._def_row("type", "Job")["source"]},
             {"kind": "workflow", "id": "yard-job", "source": hub.workflow("yard-job")[1]["source"]}]
    together = hub.propose_together(hub.member("mel"), texts, "as they are")["together"]
    shown, leaks, unwalked, failed, pages = set(), {}, [], [], 0
    for method, rx, _fn, _auth in app.routes:
        pattern = rx.pattern.removesuffix("/?$")
        if method != "GET" or pattern in SKIP:
            continue
        urls = _urls(pattern, ids, hub.pack.subjects, pick={"tid": [together], "lid": [x.id for x in learn.lessons(hub)]})
        if not urls:
            unwalked.append(pattern)
        for url in urls:
            assert rx.match(url), f"{url} does not match {pattern}"
            for mid in members:
                code, _headers, body = app.handle("GET", url, {"cookie": f"nova_as={mid}"}, b"")
                pages += code == 200
                if code >= 500:
                    failed.append(f"{code} {url} as {mid}")
                for w in said_in(_visible(body), banned):
                    shown.add(w)
                    if w not in rendered_words():
                        leaks.setdefault(w, f"{url} as {mid}")
    assert unwalked == [], "the walk has no address for these routes (give it one, or say why not in SKIP):\n" + \
        "\n".join(unwalked)
    assert failed == [] and pages > 200, (failed, pages)
    vocab = vocabulary()
    assert leaks == {}, "\n".join(["a page of a boatyard says a word of another organization:",
                                   *(f"{w!r} ({vocab[w]}) on {where}" for w, where in sorted(leaks.items()))])
    stale = sorted(set(rendered_words()) - shown)
    assert stale == [], f"no page says these any more; take them out of [rendered]: {stale}"


def portal_walk(hub) -> list[tuple[str, int, str]]:
    """A berth holder at the yard's portal, as a browser: every page signed out, a sign-in (the berth, and the code
    the hub would send), every page signed in, one request made and its answer read. (what, status, page)."""
    import urllib.parse
    from nova.web.portal_app import LocalClient, PortalApp
    from nova.web.server import App
    token = hub.issue_token(hub.member("una"), "dock-portal", "portal process", scope="portal")
    app = PortalApp(LocalClient(App(hub, dev=True), token), dev=True)
    jar, seen = {}, []

    def go(method, path, form=None):
        headers = {"host": "127.0.0.1:8210", "x-nova-client": "10.0.9.1",
                   "cookie": "; ".join(f"{k}={v}" for k, v in jar.items())}
        status, h, body = app.handle(method, path, headers, urllib.parse.urlencode(form or {}).encode())
        got = h.get("Set-Cookie")
        for c in (got if isinstance(got, list) else [got] if got else []):
            name, _, rest = c.partition("=")
            jar.pop(name, None) if "Max-Age=0" in c else jar.__setitem__(name, rest.split(";")[0])
        seen.append((f"{method} {path}", status, body.decode("utf-8", "replace")))
        return status, h, seen[-1][2]

    def field(page, name):
        return re.search(rf'name="{name}" value="([^"]+)"', page).group(1)

    for path in ("/", "/sign-in", "/new", "/code", "/me", "/book/ask-for-work", "/book/no-such-kind", "/nowhere"):
        go("GET", path)
    go("POST", "/sign-in", {"identifier": ""})                 # nothing typed: the form again, saying so
    go("POST", "/sign-in", {"identifier": "Z99"})              # nobody's berth: the same answer as anybody's
    jar.clear()
    _, h, _ = go("POST", "/sign-in", {"identifier": "c14"})
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(h["Location"]).query)["dev"][0]
    go("GET", h["Location"])
    go("POST", "/code", {"code": "000000"})                    # a wrong code
    go("POST", "/code", {"code": code})
    _, _, page = go("GET", "/me")
    _, _, page = go("GET", "/book/ask-for-work")
    form = {"_form": field(page, "_form"), "_submit": field(page, "_submit")}
    go("POST", "/book/ask-for-work", {**form, "job": "repaint"})    # not one of the answers offered
    _, h, _ = go("POST", "/book/ask-for-work", {**form, "job": "antifoul"})
    go("GET", h.get("Location") or "/me")
    go("GET", "/me")
    go("GET", "/cancel")
    go("POST", "/sign-out", {"_form": form["_form"]})
    return seen


def test_the_portal_of_an_organization_that_is_none_of_ours_says_nothing_of_ours(yard):
    """The boatyard's portal, signed out and signed in: no page says a word of another organization, and none fails."""
    hub, _ids = yard
    own = set(_words_of(hub.pack))
    banned = frozenset(w for w in vocabulary() if w not in own and w not in allowances()["generic"])
    seen = portal_walk(hub)
    failed = [f"{status} {what}" for what, status, _ in seen if status >= 500]
    assert failed == [] and len(seen) > 20, failed
    leaks = {}
    for what, _status, page in seen:
        for w in said_in(_visible(page.encode()), banned):
            if w not in allowances().get("portal", {}):
                leaks.setdefault(w, what)
    vocab = vocabulary()
    assert leaks == {}, "\n".join(["the boatyard's portal says a word of another organization:",
                                   *(f"{w!r} ({vocab[w]}) on {where}" for w, where in sorted(leaks.items()))])
    shown = {w for _what, _status, page in seen for w in said_in(_visible(page.encode()), banned)}
    stale = sorted(set(allowances().get("portal", {})) - shown)
    assert stale == [], f"the portal says these no more; take them out of [portal]: {stale}"


def test_every_route_skipped_is_a_route():
    from nova.web.server import App

    class _NoHub:
        pack = None
    patterns = {rx.pattern.removesuffix("/?$") for m, rx, _f, _a in App(_NoHub()).routes if m == "GET"}
    assert set(SKIP) <= patterns, sorted(set(SKIP) - patterns)


# ------------------------------------------------------------------------------------------- the portal's wording
def test_every_wording_the_portal_asks_for_exists():
    """``say("key")`` reads the pack's wording, else the core's: a key the core has no words for is an error the
    person at the portal sees as a failed page."""
    from nova.portal import WORDING
    asked = {}
    for p in sorted(CORE.rglob("*.py")):
        for n in ast.walk(ast.parse(p.read_text())):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "say" and n.args
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                asked.setdefault(n.args[0].value, f"{p.name}:{n.lineno}")
    missing = {k: where for k, where in asked.items() if k not in WORDING}
    assert asked and missing == {}, missing


# ------------------------------------------------------------------------ a trade's words anywhere in the core's text
# Wider than the source guard above, which reads strings and names: this reads every line, comments and docstrings
# too, for the whole words of trades Nova once shipped modules for (and no longer does).
TRADE = re.compile(r"\b("
                   # a device maker's
                   r"medical devices?|mdrs?|udis?|dhrs?|13485|qmsr|fda|health canada|reportab\w*|adverse events?|"
                   r"spiromet\w*|"
                   # a project tracker's
                   r"sprints?|backlogs?|burndowns?|epics?|swimlanes?|story points?|"
                   # a code host's
                   r"pull requests?|repositor\w+|merge requests?)\b", re.I)


def test_the_core_names_no_trade_s_own_words():
    """Whole words of one trade, any case (\"epicentre\" is not \"epic\"), in any line
    of the core's code or base types, comments and docstrings too."""
    found = []
    for path in sorted(CORE.rglob("*.py")) + sorted((CORE / "base").glob("*.json")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if m := TRADE.search(line):
                found.append(f"{path.relative_to(ROOT)}:{n}: {m.group(0)!r}")
    assert found == [], "a trade's own words in the core (put the rule in a pack):\n" + "\n".join(found)
