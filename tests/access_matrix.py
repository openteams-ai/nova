"""What every member of an organization may do, read off a hub as it stands: each record type's five actions (view, create,
edit, delete, move), each workflow's start and each of its exits, and the organization's powers, asked of ``Hub.allowed``.
The tests of access that must not change when the definitions change hands (tests/test_access_unchanged.py) compare this
against a table taken before (tests/access_before). ``case_matrix(root, name, tmp)`` reads one case's table from the
definitions under ``root``: a checkout, or a copy of an older one, which is how the tables were made."""
from __future__ import annotations

import json
import sys

ACTIONS = ("view", "create", "edit", "delete", "move")
POWERS = ("policy_owner", "member_admin", "break_glass")


def matrix(hub) -> dict[str, list[str]]:
    """``{member id: sorted list of what they may do}``, each as ``<target>:<action>``; the members are everyone the
    hub holds, people, agents and services, and a probe for each group (``probe:<group id>``)."""
    targets: list[tuple[str, tuple, str]] = []
    for tid in sorted(hub.record_types()):
        targets += [(f"type:{tid}", ("type", tid), a) for a in ACTIONS]
    for item in hub.workflows():
        wf = item["workflow"]
        targets.append((f"workflow:{wf.id}", ("workflow", wf.id), "start"))
        pieces = {x for s in wf.steps if s.kind != "automation" for x in s.exits}   # work done in order: each piece has a list of its own
        for edge in sorted(pieces | {e["id"] for e in (wf.shape or {}).get("edges", [])}):
            targets.append((f"exit:{wf.id}/{edge}", ("exit", wf.id, edge), "take"))
    targets += [("organization", ("org",), p) for p in POWERS]
    people = sorted(hub.members(), key=lambda x: x["id"])
    # a probe is a person who holds one group and nothing else (and, as every person does, ``everyone``): what holding a
    # group is worth, whether or not anyone in the organization holds it
    from nova.hub import member_ref
    for gid in sorted({r["id"] for r in hub.roles()} | {"everyone"}):
        pid = f"probe:{gid}"
        hub.authz.write([(f"group:{g}", "member", member_ref(pid)) for g in {gid, "everyone"}])
        people.append({"id": pid, "kind": "person", "status": "active", "roles": sorted({gid} - {"everyone"})})
    out: dict[str, list[str]] = {}
    for m in people:
        with hub.db.reads_once(), hub.definitions_read_once():   # each member's questions in one request, as a page asks them: what it reads is read once
            out[m["id"]] = sorted(f"{name}:{action}" for name, target, action in targets if hub.allowed(m, action, target))
    return out


def build(overlay: str, then=None):
    """A hub with ``overlay`` installed and no records; ``then(hub)`` adds what a case's table was made with (its people)."""
    from nova.hub import Hub
    h = Hub(None, pack=overlay)
    h.install(overlay)
    if then:
        then(h)
    return h


def requiring(src: str, dest: str, requires=None) -> str:
    """A copy of the overlay directory ``src`` under ``dest`` whose pack.json requires ``requires`` and nothing else
    (as it is when ``requires`` is None); the directory keeps its name: its scripts' ids start with it."""
    import shutil
    from pathlib import Path

    from nova import remarks
    s = Path(src)
    d = Path(dest) / s.name
    shutil.copytree(s, d, ignore=shutil.ignore_patterns("__pycache__"))
    data = remarks.raw((d / "pack.json").read_text())
    if requires is not None:
        data["requires"] = list(requires)
    (d / "pack.json").write_text(remarks.dumps(data))
    return str(d)


# The organizations whose access is held to a table: name -> (overlay directory from the repository's root, the modules it is
# made to require, or None to leave what its pack.json says, and where its modules are, from the root, if not modules/).
# The workshop also runs with document control.
CASES = {
    "workshop": ("tests/packs/workshop", (), "modules"),
    "workshop-dms": ("tests/packs/workshop", ("dms",), "modules"),
    "office": ("tests/packs/office", None, "modules"),
    "neutral": ("tests/packs/neutral", None, "modules"),
    "flows": ("tests/packs/flows", None, "modules"),
    "sailing-school": ("tests/packs/sailing-school", None, "modules"),
    "thin-root": ("tests/packs/thin-root", None, "tests/packs/thin-modules"),
}


def case_matrix(root, name: str, tmp, case=None, then=None) -> dict[str, list[str]]:
    """The matrix of one case, built from the definitions under ``root`` (a checkout, or a copy of one kept apart).
    ``case``, ``then``: one that is not in ``CASES`` (its directories as there) and what ``build`` does after installing."""
    from pathlib import Path

    from nova import pack as packmod
    overlay, requires, modules = case or CASES[name]
    old = packmod.MODULES_DIR
    packmod.MODULES_DIR = Path(root) / modules
    try:
        return matrix(build(requiring(str(Path(root) / overlay), str(tmp), requires), then))
    finally:
        packmod.MODULES_DIR = old
