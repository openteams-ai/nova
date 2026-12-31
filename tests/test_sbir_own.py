"""The SBIR work made an organization's own (#770, phase 5): an organization with document control and not the sbir module is
given the module's files through the doors a person or a chat has (``builders/sbir_own.py``). This holds where that stands:
what goes in, and what a door still refuses (modules/sbir/REBUILD.md says why, and what it takes). A definition that starts
going in, or stops, fails here: move its line.

The module's other tests run on such an organization with ``pytest -p tests.builders.sbir_own_on``."""

from nova.hub import Hub

from builders import sbir_own
from sbir_people import add_people

# what a door refuses today
REFUSED = ["view sbir-batches", "workflow sbir-batch", "workflow sbir-solicitation", "workflow sbir-submission"]
# what goes in with a part left out, and the part
PARTIAL = {
    "type SbirBatch": ["lifecycle.abandoned (released added)", "made_by", "workflow"],
    "type SbirPackage": ["lifecycle.abandoned (released added)", "made_by", "workflow"],
    "type SolicitationPage": ["instead_of"],
    "view sbir-solicitations": ["who it is for: saved on its page, not from a chat"],
    "view sbir-submissions": ["who it is for: saved on its page, not from a chat"],
    "view sbir-month": ["who it is for: saved on its page, not from a chat"],
}


def test_what_the_doors_take_of_the_module_and_what_they_refuse(tmp_path):
    hub = Hub(None, pack=sbir_own.overlay_dir())
    hub.install(str(sbir_own.overlay_dir()))
    add_people(hub)
    sbir_own.make_own(hub)
    assert "sbir" not in [m.id for m in hub.pack.modules]
    for key, said in sorted(sbir_own.REFUSED.items()):
        print("REFUSED", key, said[:6])
    for key, left in sorted(sbir_own.PARTIAL.items()):
        print("PARTIAL", key, left)
    assert sorted(sbir_own.REFUSED) == REFUSED
    assert sbir_own.PARTIAL == PARTIAL
    assert hub.action_versions("stop-collecting")
