"""An organization with a batch under way takes the versions that make its document spaces spaces (``test_spaces_upgrade.py`` has what
holds for every organization)."""

import json
from datetime import datetime

import old_spaces
from builders import sbir as ob
from conftest import M
from nova import pack as packmod
from nova.hub import Hub
from sbir_people import add_people
from test_sbir import batches, opened, read
from test_spaces_upgrade import as_was, but_specifications, called_now, might, nova, organization, seen, standard, take_it  # noqa: F401 - nova: the fixture

# how the module makes its private spaces, and how it did while a space's own fields said who may see it (until sbir 31)
THEN = {"sbir/lib/pages.py": (
    """        hub.write_limit(actor, f"Space/{made['id']}", limits.SEE, [], space_roles(templates), "SBIR work is private")
""", """        made = hub.update_record(actor, f"Space/{made['id']}", {**made, "private": True, "reach_roles": space_roles(templates)})
""")}


def test_an_sbir_organization_goes_on_with_its_batch_in_its_private_space(tmp_path, nova):  # noqa: F811
    nova.before(along={"sbir": "10"}, then=THEN)
    h = organization(tmp_path, old_spaces.overlay(ob.ORG, tmp_path / "overlays", requires=("dms", "sbir")), add_people)

    def at_work(h):
        ob.use_standin(h)
        h._lib = ob.sbir_code(h)
        return h
    batch = opened(at_work(h))
    h.create_record(M(h, "priya"), "DocumentSpace", {"name": "Forms", "private": True, "people": ["priya"], "holds_templates": True})
    was, could = seen(h, "DocumentSpace"), json.dumps(might(h))
    spaces = {s["name"]: s for s in h.records.search("DocumentSpace", limit=None)}
    (run,) = [r for r in h.engine.runs(record=batch) if r["status"] == "running"]
    at = {x["id"]: x["step_id"] for x in h.db.items.find({"run_id": run["id"], "status": "open"})}
    owners = [m["id"] for m in h.members("person") if h.is_policy_owner(m)]

    nova.after()
    h = Hub(tmp_path / "state")
    assert h.module_plan("dms")["along"] == ["sbir"] and take_it(h, tmp_path, *owners[:2])["along"] == ["sbir"]

    h = at_work(Hub(tmp_path / "state"))
    assert h.module_version("sbir") == packmod.load_module("sbir", run_code=False).version and h.verify()["problems"] == []
    assert seen(h, "Space") == called_now(was) and standard(h)
    assert {who: sorted(x) for who, x in json.loads(called_now(could)).items()} == but_specifications(h, might(h))
    bare = lambda s: {k: v for k, v in as_was(s).items() if k not in ("meta", "resourceType")}   # noqa: E731
    assert {s["name"]: bare(s) for s in h.records.search("Space", limit=None)} == {n: bare(s) for n, s in spaces.items()}
    assert {x["id"]: x["step_id"] for x in h.db.items.find({"run_id": run["id"], "status": "open"})} == at and at
    h.engine._now = datetime(2027, 1, 1, 9, 0)
    h.engine.start(M(h, "priya"), "sbir-batch")   # the next month's is filed in the same space
    later = next(b for b in batches(h) if b["period"] == "2027-01")
    home = f"Space/{spaces['SBIR Documents']['id']}"
    assert h.owner_chain(later)[-1] == home == h.owner_chain(read(h, batch))[-1]
    assert len(h.records.search("Space", limit=None)) == len(spaces)
