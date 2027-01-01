"""The SBIR work as an organization's own (#770, phase 5): an organization with document control and NOT the sbir module, given
the module's own files through the doors a person or a chat has. ``NOVA_SBIR_OWN=1`` (``-p tests.builders.sbir_own_on``) makes the
module's tests run on it: ``builders.sbir.ORG`` is then this organization, and ``install_with_people`` puts the definitions in.

Nothing is written twice. Every definition is read from modules/sbir; the only change made to a text is an action's name
(``sbir.<x>`` becomes ``own.<x>``). What a door refuses is kept in ``REFUSED`` with what the door said, never worked around.

The doors: record types, workflows and views by the chat's tool (nova/mcp_setup.py: ``setup_check``, ``setup_propose``);
skills, actions and the agents' profiles as a person on Nova's pages. Groups, schemes, their lists and the settings' form
are the organization's overlay file, for no page declares a scheme or a form."""

import json
import os
import tempfile
from pathlib import Path

from nova import acting, mcp_setup, remarks

ON = bool(os.environ.get("NOVA_SBIR_OWN"))
ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "modules" / "sbir"
BASE = ROOT / "tests" / "packs" / "dunmarrow"
AUTHOR, APPROVER = "ethan", "sophie"   # two people: whoever proposes is not who approves
REFUSED: dict[str, list[str]] = {}     # "<kind> <id>" -> what the door said
PARTIAL: dict[str, list[str]] = {}     # "<kind> <id>" -> what was left out of a definition that did go in


def overlay_dir() -> Path:
    """The organization's overlay, written from the test organization's: the same groups, lists, agents and settings, with
    the module's schemes and settings form in place of the module."""
    d = Path(tempfile.gettempdir()) / f"nova-sbir-own-{os.getpid()}" / BASE.name
    pack = json.loads((BASE / "pack.json").read_text(encoding="utf-8"))
    module = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    pack["requires"] = [r for r in pack["requires"] if not r.startswith("sbir")]
    pack["schemes"] = module["schemes"]
    pack["settings"] = module["settings"]
    for group in pack["settings"]:
        if group["key"] == "sbir":   # the agencies asked, while the organization has no record of one: its own form says them
            group["fields"] = [*group["fields"], {"name": "agencies", "label": "Agencies", "kind": "words",
                                                  "help": "The agencies asked, by code, while there is no Agency record. Every agency when empty."}]
    for m in pack.get("members", []):
        m["profile"]["skills"] = []   # theirs once the skills are in
    d.mkdir(parents=True, exist_ok=True)
    (d / "pack.json").write_text(json.dumps(pack, indent=2) + "\n", encoding="utf-8")
    return d


def agencies_field(hub, monkeypatch) -> None:
    """The settings form's list of agencies on an organization of the module, whose form has none: own.collect and own.load-export read it."""
    group = next(g for p in hub.pack.all_parts() for g in (getattr(p, "settings", None) or []) if g["key"] == "sbir")
    monkeypatch.setitem(group, "fields", [*group["fields"], {"name": "agencies", "label": "Agencies", "kind": "words", "help": ""}])


def _actions() -> dict[str, str]:
    """The module's actions as an organization writes them: ``sbir.<x>`` is ``<x>`` here, ``own.<x>`` in a step."""
    out = {}
    for p in sorted((MODULE / "actions").glob("*.json")):
        doc = remarks.raw(p.read_text(encoding="utf-8"))
        doc["id"] = doc["id"].removeprefix("sbir.")
        out[doc["id"]] = remarks.dumps({**doc, "code": p.with_suffix(".py").read_text(encoding="utf-8")})
    return out


def own_action(aid: str) -> str:
    """An action written as an organization's own from the start (modules/sbir/own/): its definition with its code."""
    doc = remarks.raw((MODULE / "own" / f"{aid}.json").read_text(encoding="utf-8"))
    return remarks.dumps({**doc, "code": (MODULE / "own" / f"{aid}.py").read_text(encoding="utf-8")})


# the parts of pack.py that are written as actions of an organization's own (modules/sbir/own/), with what names them: the
# workflow's steps and context, and a skill's check
PROFILE = ("write-profile", "supersede-profile", "check-profile", "solicitation-text")


def own_solicitation(doc: dict, context: bool = True, supersede: bool = True) -> dict:
    """The workflow of a solicitation's profile with its code replaced by the organization's own: its two automations, the step that
    then writes the older profiles and, with ``context``, what the analyst is shown (as the workflow reads it). Without
    ``supersede``, those two steps are left out: the workflow as it is first approved, to give the type the status its search names."""
    for state in doc["state"] if context else []:
        for work in state.get("work", []):
            if work.get("context") == ["provider:sbir-solicitation"]:
                work.update(context=["action:own.solicitation-text"], **{"as": "workflow"},
                            tells_agent=["SbirSolicitation", "SbirSolicitation.solicitation_number", "SbirSolicitation.file", "internet access"])
    for edge in doc["edge"]:
        for step in list(edge.get("do", [])):
            if step["action"] in ("sbir.write-profile", "own.write-profile"):
                step["params"].pop("outside", None)
                step.update(action="own.write-profile", writes=["SbirSolicitation"], **{"as": "workflow"})
            if step["action"] in ("sbir.supersede-profile", "own.supersede-profile") and not supersede:
                edge["do"].remove(step)
            elif step["action"] in ("sbir.supersede-profile", "own.supersede-profile"):
                step.update(action="own.supersede-profile", reads=["SbirSolicitation"], writes=["SbirSolicitation"])
                edge["do"].append({"id": "older", "title": "Supersede each", "action": "record.update", "after": ["supersede"],
                                   "for_each": "{{supersede.older}}",
                                   "params": {"ref": "{{each}}", "set": {"status": "superseded", "superseded_by": {"reference": "{{run.record}}"}}}})
    return doc


def _workflows() -> dict[str, str]:
    out = _files("workflows")
    out["sbir-solicitation"] = remarks.dumps(own_solicitation(remarks.raw(out["sbir-solicitation"])))
    for wid in ("sbir-batch", "sbir-submission"):
        out[wid] = (MODULE / "own" / f"{wid}.json").read_text(encoding="utf-8")   # written as the organization's own
    return out


# the actions the month's workflow (modules/sbir/own/sbir-batch.json) and its skill's check name
BATCH = ("start-check", "start-note", "open-batch", "collect", "load-export", "batch-topics", "check-review", "keep-review", "write-draft",
         "pick-research", "research-topics", "write-research", "accept-batch", "write-summary")
# the actions the submission's workflow (modules/sbir/own/sbir-submission.json) names, and the checks of its skills
SUBMISSION = ("facts-agent", "use-template", "new-template", "tell", "check-dossier", "without-dossier", "write-dossier", "research-areas", "dossier-shown",
              "topic", "asks-shown", "kept-review", "facts-shown", "fill-document", "person-fields", "close-fill", "start-scoring",
              "scoring-solicitation", "pick-changes", "check-deep-research", "check-fill", "check-score", "check-improve")
CHECKS = {"sbir-dossier": "check-deep-research", "sbir-fill": "check-fill", "sbir-reviewer": "check-score", "sbir-improve": "check-improve"}
# the agents' groups whose work in a submission reads a solicitation's profile: the module's code reads it for them
PROFILE_AGENTS = ("sbir-analyst", "sbir-reviewer")
TEMPLATE_GROUPS = ("sbir-lead", "sbir-manager", "sbir-sme", "sbir-analyst")
SOURCE_GROUPS = (*TEMPLATE_GROUPS, "sbir-researcher", "sbir-reviewer")   # what the space the work is in takes


def _own_parts(hub) -> None:
    """The actions of ``modules/sbir/own`` that stand for pack.py's code, and the skills that name one as their check."""
    for name in (*PROFILE, *BATCH, *SUBMISSION):
        _until_stuck({f"action {name}": (name, own_action(name).replace(f'"sbir.{name}"', f'"{name}"'))}, lambda x: _action(hub, x))
    skill = (MODULE / "skills" / "sbir-solicitation.md").read_text(encoding="utf-8").replace("\nid: sbir-solicitation\n", "\nid: sbir-solicitation\ncheck: check-profile\n")
    _until_stuck({"skill sbir-solicitation": ("sbir-solicitation", skill)}, lambda x: _skill(hub, x))
    skill = (MODULE / "skills" / "sbir-review.md").read_text(encoding="utf-8").replace("\nid: sbir-review\n", "\nid: sbir-review\ncheck: check-review\n")
    _until_stuck({"skill sbir-review": ("sbir-review", skill)}, lambda x: _skill(hub, x))
    for sid, check in CHECKS.items():
        skill = (MODULE / "skills" / f"{sid}.md").read_text(encoding="utf-8").replace(f"\nid: {sid}\n", f"\nid: {sid}\ncheck: {check}\n")
        _until_stuck({f"skill {sid}": (sid, skill)}, lambda x: _skill(hub, x))


def _places(hub) -> None:
    """The organization's approval of the places the collection fetches from (Settings, Where data goes)."""
    boss = hub.member(APPROVER)
    for x in hub.places_asked():
        try:
            row = hub.propose_internet_asked(boss, x["name"])
            hub.approve_policy(boss, "internet", row["key"], row["version"], alone="the only policy owner of this organization")
        except Exception as exc:  # noqa: BLE001
            REFUSED[x["name"]] = _why(exc)


def _access(hub) -> None:
    """The month's own actions write on a batch what they read of the agencies and solicitation profiles, which is taken only where whoever
    may open the batch may open those: this organization opens the three types to everyone (REBUILD.md says the choice)."""
    from conftest import say_access
    say_access(hub, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)


def _profiles_for_agents(hub) -> None:
    """The submission's own actions read a solicitation's profile as whoever does the step, or set the step going: the agents too."""
    from conftest import say_access
    say_access(hub, "sbir", {"view": ["everyone", *PROFILE_AGENTS]}, by="priya", approver=APPROVER)


def _source_space(hub) -> None:
    """The space a person makes by hand, and limits: what the SBIR spaces own.open-batch makes take their limit from."""
    priya = hub.member("priya")
    made = hub.create_record(priya, "Space", {**hub.space_defaults("Space"), "name": "SBIR"})
    nova = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
    hub.write_limit(nova, f"Space/{made['id']}", "see", [], list(SOURCE_GROUPS))
    held = hub.create_record(priya, "Space", {**hub.space_defaults("Space"), "name": "SBIR Templates", "holds_templates": True})
    hub.write_limit(nova, f"Space/{held['id']}", "see", [], list(TEMPLATE_GROUPS))


def _renamed(text: str) -> str:
    for aid in _actions():
        text = text.replace(f'"sbir.{aid}"', f'"own.{aid}"')
    return text


def _files(folder: str) -> dict[str, str]:
    return {p.stem: _renamed(p.read_text(encoding="utf-8")) for p in sorted((MODULE / folder).glob("*.json"))}


def _without_code_checks(doc: dict) -> tuple[dict, list[str]]:
    """A type without the checks that name code, which only a module may give."""
    out, left = dict(doc), [c["code"] for c in doc.get("check") or [] if "code" in c]
    if left:
        out["check"] = [c for c in out["check"] if "code" not in c]
        if not out["check"]:
            del out["check"]
    return out, [f"check {c}" for c in left]


def _chat(hub, what: str, args: dict, author: str = AUTHOR) -> dict:
    with acting.at_a_page(None):   # a chat is not a page, whatever a test makes of its own calls
        return mcp_setup.run(hub, hub.member(author), what, args)


def _why(exc: Exception) -> list[str]:
    return [str(p) for p in getattr(exc, "problems", None) or [exc]]


def _through_chat(hub, items: list[tuple[str, str, str]], author: str = AUTHOR) -> None:
    """``(kind, id, text)`` proposed by the chat's tool and approved by a second person; a view is saved. Several at once go
    together, as a chat gives definitions that need each other."""
    first, *more = [{"kind": k, "id": i, "text": t} for k, i, t in items]
    args = {**first, **({"together_with": more} if more else {})}
    checked = _chat(hub, "setup_check", args, author)
    if not checked["ok"]:
        said = [p for d in checked.get("definitions", [checked]) for p in [*d["problems"], *d["refused_at_approval"]]]
        raise Refused(said)
    got = _chat(hub, "setup_propose", args, author)
    if got["status"] == "active":
        return
    boss = hub.member(APPROVER)
    if more:
        hub.approve_together(boss, got["together"])
    elif first["kind"] == "workflow":
        hub.approve_workflow(boss, first["id"], got["version"])
    else:
        hub.approve(boss, first["kind"], first["id"], got["version"])


class Refused(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _until_stuck(waiting: dict[str, object], put) -> None:
    """``put`` each one, again for as long as one more goes in: what one needs may come after it. The rest is ``REFUSED``."""
    while waiting:
        done = []
        for key, item in list(waiting.items()):
            try:
                put(item)
            except Exception as exc:  # noqa: BLE001 - any door's refusal is what is recorded
                REFUSED[key] = _why(exc)
            else:
                REFUSED.pop(key, None)
                done.append(key)
                del waiting[key]
        if not done:
            return


def _space_field(hub) -> None:
    for field in json.loads((MODULE / "extends" / "types" / "Space.json").read_text(encoding="utf-8"))["field"]:
        args = {"kind": "type", "id": "Space", "ops": [{"op": "add_field", **field}]}
        try:
            got = _chat(hub, "setup_propose", args)
            hub.approve(hub.member(APPROVER), "type", "Space", got["version"])
        except Exception as exc:  # noqa: BLE001
            REFUSED[f"type Space +{field['name']}"] = _why(exc)


def _skill(hub, item) -> None:
    got = hub.propose("skill", hub.member(AUTHOR), item[1])
    hub.approve(hub.member(APPROVER), "skill", item[0], got["version"])


def _action(hub, item) -> None:
    got = hub.propose_action(hub.member(APPROVER), item[1])
    hub.approve_action(hub.member(APPROVER), item[0], got["version"], alone="the only policy owner of this organization")


def _view(hub, item) -> None:
    """By the chat's tool; one that is for named groups alone is saved on its page, which is where such a limit is set."""
    try:
        _through_chat(hub, [item], APPROVER)
    except Exception:  # noqa: BLE001
        if not remarks.raw(item[2]).get("roles"):
            raise
        with acting.at_a_page(hub.member(APPROVER)):
            hub.save_view(hub.member(APPROVER), item[2], "from the module's file")
        PARTIAL[f"view {item[1]}"] = ["who it is for: saved on its page, not from a chat"]


def make_own(hub) -> None:
    """Put the module's definitions into ``hub``, an installed organization with its people."""
    REFUSED.clear()
    PARTIAL.clear()
    skills = {p.stem: p.read_text(encoding="utf-8") for p in sorted((MODULE / "skills").glob("*.md"))}
    _until_stuck({f"skill {i}": (i, t) for i, t in skills.items()}, lambda x: _skill(hub, x))
    _space_field(hub)
    _source_space(hub)
    types = {}
    for tid, text in _files("types").items():
        doc, left = _without_code_checks(remarks.raw(text))
        if left:
            PARTIAL[f"type {tid}"] = left
        types[f"type {tid}"] = (tid, remarks.dumps(doc), doc)
    _until_stuck(types, lambda x: _through_chat(hub, [("type", x[0], x[1])]))
    # a type whose workflow is not in yet goes in without naming it, so that the rest can be made; said in PARTIAL
    for key, (tid, _, doc) in list(types.items()):
        bare = {k: v for k, v in doc.items() if k not in ("workflow", "made_by", "instead_of")}
        types[key] = (tid, remarks.dumps(bare), bare)
        PARTIAL.setdefault(key, []).extend(sorted(set(doc) - set(bare)))
    _until_stuck(types, lambda x: _through_chat(hub, [("type", x[0], x[1])]))
    if types:   # types that point at each other go in as one change
        try:
            _through_chat(hub, [("type", tid, text) for tid, text, _ in types.values()])
        except Exception as exc:  # noqa: BLE001
            REFUSED.update(dict.fromkeys(types, _why(exc)))
        else:
            for key in types:
                REFUSED.pop(key, None)
    _access(hub)
    _profiles_for_agents(hub)
    for key, text in _actions().items():
        _until_stuck({f"action {key}": (key, text)}, lambda x: _action(hub, x))
    _own_parts(hub)
    first = remarks.raw(_files("workflows")["sbir-solicitation"])
    _until_stuck({"workflow sbir-solicitation without superseding": ("workflow", "sbir-solicitation",
                                                                    remarks.dumps(own_solicitation(first, supersede=False)))},
                 lambda x: _through_chat(hub, [x]))
    supersede = own_action("supersede-profile").replace('"sbir.supersede-profile"', '"supersede-profile"')
    # again: its search names the status the workflow has just given the type
    _until_stuck({"action supersede-profile": ("supersede-profile", supersede)}, lambda x: _action(hub, x))
    for name in ("asks-shown", "research-areas"):   # likewise: they search the profiles in force
        _until_stuck({f"action {name}": (name, own_action(name).replace(f'"sbir.{name}"', f'"{name}"'))}, lambda x: _action(hub, x))
    _until_stuck({f"workflow {i}": ("workflow", i, t) for i, t in _workflows().items()},
                 lambda x: _through_chat(hub, [x]))
    again = {f"workflow {i}": ("workflow", i, t) for i, t in _workflows().items() if f"workflow {i}" in REFUSED}
    _until_stuck(again, lambda x: _through_chat(hub, [x]))
    _until_stuck({f"view {i}": ("view", i, t) for i, t in _files("views").items()}, lambda x: _view(hub, x))
    have = [s for s in skills if f"skill {s}" not in REFUSED]
    for m in json.loads((BASE / "pack.json").read_text(encoding="utf-8"))["members"]:
        wanted = [s for s in m["profile"]["skills"] if s in have]
        if not hub.db.members.get(m["id"]):
            continue   # an agent the install makes only once the organization has its owner
        try:
            got = hub.propose_agent_profile(hub.member(APPROVER), m["id"], {"skills": wanted})
            if got.get("status") != "active":
                hub.approve_agent_profile(hub.member(APPROVER), m["id"], got["version"], alone="the only policy owner of this organization")
        except Exception as exc:  # noqa: BLE001
            REFUSED[f"profile {m['id']}"] = _why(exc)
    _places(hub)
