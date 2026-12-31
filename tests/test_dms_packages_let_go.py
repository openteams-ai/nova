"""Templates and document packages say no states; their workflows do (#768). In every state of both, an organization from before
has the same people editing it, the same hold on what is in it, the same signature and the same ways, with the module's workflows
and with one of its own."""
import json
import re
import shutil
from pathlib import Path

import pytest

from conftest import M, _workshop, item_for, snapshot_hub, workshop_overlay
from dmstree import decide, doc, folder, package, read, ref, release, release_contents, space, template
from nova import pack as packmod
from states_let_go import table
from test_dms_states_let_go import module_files
from builders import org as orgs

BEFORE = Path(__file__).parent / "data" / "dms_before_133"
OWN = ("dms-template", "dms-package")


def old_org(hub, tmp_path, monkeypatch, own: bool):
    """``hub`` as document control left it; ``own``: the organization has a version of its own of both workflows."""
    now = packmod.MODULES_DIR
    shutil.copytree(now, tmp_path / "modules", ignore=shutil.ignore_patterns("__pycache__"))
    module_files(tmp_path / "modules" / "dms", BEFORE)
    monkeypatch.setattr(packmod, "MODULES_DIR", tmp_path / "modules")
    orgs.build_dms(hub)
    hub.set_roles(M(hub, "rana"), "sam", ["document-author", "agent-sponsor"])
    if own:
        for wid in OWN:
            doc_ = json.loads((BEFORE / "workflows" / f"{wid}.json").read_text())
            doc_["title"] += " (ours)"
            version = hub.propose_workflow(M(hub, "rana"), json.dumps(doc_))["version"]
            hub.approve_workflow(M(hub, "amara"), wid, version)
    return now


def upgrade(hub, tmp_path, now) -> None:
    module_files(tmp_path / "modules" / "dms", now / "dms")
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.approve_module_code(M(hub, owners[0]), "dms")
    hub.upgrade_module(M(hub, owners[-1]), "dms")


def a_template(hub, where, title: str) -> str:
    t = template(hub, "sam", title, where)
    doc(hub, "sam", f"{title} volume", folder(hub, "sam", f"{title} folder", t))
    return ref(t)


def in_every_state(hub, shelf: str = "Templates") -> dict:
    """A template and a package in each of their states: ``{state: ref}`` for each."""
    where = space(hub, shelf)
    out = {}
    t = a_template(hub, where, "Draft pack")
    out["Template", "draft"] = t
    for state in ("review", "released", "retiring", "withdrawn"):
        t = out["Template", state] = a_template(hub, where, f"{state.capitalize()} pack")
        release_contents(hub, t)
        hub.update_record(M(hub, "sam"), t, {"status": "review"})
        if state == "review":
            continue
        decide(hub, t, "approve")
        if state != "released":
            hub.update_record(M(hub, "sam"), t, {"status": "retiring", "withdrawn_because": "Replaced"})
        if state == "withdrawn":
            decide(hub, t, "withdraw", step="retire")
    for state in ("drafting", "review", "approved", "released", "withdrawn"):
        p = package(hub, f"{state.capitalize()} filing", where)
        doc(hub, "sam", f"{state.capitalize()} letter", p)
        p = out["DocumentPackage", state] = ref(p)
        if state == "drafting":
            continue
        if state == "withdrawn":
            hub.move_record(M(hub, "sam"), p, "withdrawn", comment="No longer wanted", values={"withdrawn_because": "No longer wanted"})
            continue
        release_contents(hub, p)
        hub.update_record(M(hub, "sam"), p, {"status": "review"})
        if state == "released":
            decide(hub, p, "approve", workflow="dms-package")
        if state == "approved":   # its release follows the approval at once, so it is put there as one that is stuck stands
            hub.records.update("DocumentPackage", p.split("/")[1], {**read(hub, p), "status": "approved"})
    return out


def edited(hub, r: str, writer: str = "sam") -> str | None:
    rec = read(hub, r)
    return hub.edit_refusal(M(hub, writer), hub.type_for(hub.record_type(rec["resourceType"]), rec), r, rec)


def everybody(hub) -> list[str]:
    """Every member: the people, the agents and Nova's own."""
    return sorted(m["id"] for m in hub.db.members.find({}))


def said(hub, refs: dict, reader: str = "rana", writer: str = "sam") -> dict:
    """Every state of both types as it is: ``{(type, state, what): …}``."""
    out = {}
    people = everybody(hub)
    moves = table(hub, list(refs.values()), people)
    for (kind, state), r in refs.items():
        rec = read(hub, r)
        rt = hub.type_for(hub.record_type(kind), rec)
        st = rt.state_of(rec)
        assert st == state.split()[0], (kind, state, st)
        out[kind, state, "state"] = st
        lc = rt.lifecycle
        out[kind, state, "marks"] = (lc.get("in_use") == st, *(st in (lc.get(k) or []) for k in ("locked", "terminal", "gone")))
        out[kind, state, "asked"] = sorted(
            (t["to"], t["label"] if t["by"] != "workflow" else "", sorted(t["asks"]), sorted(t["requires"]), sorted(t.get("edits") or ()))
            for t in rt.lifecycle["transition"] if t["by"] != "workflow" and st in t["from"] and not t.get("abandon"))
        for who in people:
            head, _, ways = moves[r, who]
            out[kind, state, "means", who] = head
            out[kind, state, "moves", who] = ways
            member = M(hub, who)
            out[kind, state, "edits", who] = (hub.may(member, "edit", rec), hub.edit_refusal(member, rt, r, rec))
        held = sorted(hub.package_contents(r))
        out[kind, state, "holds"] = (hub.package_hold(rt, st), hub.package_governs(rt, st))
        out[kind, state, "below"] = [(hub.read_record(M(hub, reader), c)["title"], hub.package_lock(read(hub, c)) is not None and
                                      hub.package_lock(read(hub, c)).hold,
                                      edited(hub, c, writer)) for c in held]
        meaning = rt.package["signed"]
        out[kind, state, "signatures"] = ([g["meaning"] for g in rt.signatures if not g["states"] or st in g["states"]],
                                          meaning, st in rt.package["sign_before"])
    return out


def keyless(rows: dict) -> dict:
    """The rows with a record's number left out of the words: two made alike differ only in it."""
    return {k: re.sub(r"\b(TPL|DPKG)-\d+", r"\1-#", v) if isinstance(v, str) else
            [re.sub(r"\b(TPL|DPKG)-\d+", r"\1-#", str(x)) for x in v] if isinstance(v, list) else v for k, v in rows.items()}


def shown(rows: dict) -> str:
    return "\n".join(f"{' | '.join(map(str, k))} = {v}" for k, v in rows.items())


def test_a_new_organization_stands_as_one_from_before(hub, tmp_path, monkeypatch):
    now = old_org(hub, tmp_path, monkeypatch, False)
    was = said(hub, in_every_state(hub))
    monkeypatch.setattr(packmod, "MODULES_DIR", now)
    new = snapshot_hub("workshop", workshop_overlay(), _workshop)
    orgs.build_dms(new)
    new.set_roles(M(new, "rana"), "sam", ["document-author", "agent-sponsor"])
    assert new.record_type("Template").written is not None
    same(keyless(was), keyless(said(new, in_every_state(new))))


@pytest.mark.parametrize("own", [False, True], ids=["as-shipped", "with-workflows-of-its-own"])
def test_every_state_of_templates_and_packages_is_as_before(hub, tmp_path, monkeypatch, own):
    now = old_org(hub, tmp_path, monkeypatch, own)
    refs = in_every_state(hub)
    was = said(hub, refs)
    upgrade(hub, tmp_path, now)
    for kind, state in refs:
        assert not (own is False and hub.record_type(kind).written is None), kind
    after = said(hub, refs)
    print(shown(was))
    same(was, after)
    same(keyless(was), keyless(said(hub, in_every_state(hub, "Made since"))))   # and those made since, which the new workflows walk from their start


def same(was: dict, now: dict) -> None:
    different = {k: (was[k], now.get(k)) for k in was if was[k] != now.get(k)}
    assert not different, f"{len(different)} differ\n" + "\n".join(
        f"{k}\n  WAS {a}\n  NOW {b}" for k, (a, b) in list(different.items())[:8])
