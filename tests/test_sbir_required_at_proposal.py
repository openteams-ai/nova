"""No workflow that Nova ships leaves out a required field of a record it makes (``Hub._unfilled_problems``)."""
from pathlib import Path

from test_module_workflows import install
from test_sbir_empty_org import empty_of, person

from nova import workflows as wfmod

ROOT = Path(__file__).resolve().parent.parent


def test_the_shipped_workflows_give_every_required_field(monkeypatch):
    """Every workflow of the core, the base organization, each shipped module and each overlay in this repository."""
    hub = empty_of(monkeypatch)
    for who in ("amara", "rana"):
        person(hub, who, ["director"])
    for name in ("spaces", "tasks"):
        if name not in hub.installed_modules():
            install(hub, name)
    flows = {w["workflow"].id: w["workflow"] for w in hub.workflows()}
    for path in [*ROOT.glob("modules/*/workflows/*.json"), *ROOT.glob("overlays/*/workflows/*.json")]:   # and those this organization leaves out
        wf = wfmod.parse(path.read_text())
        flows.setdefault(wf.id, wf)
    assert len(flows) > 20
    assert [f"{wid}: {p}" for wid, wf in flows.items() for p in hub._unfilled_problems(wf)] == []
