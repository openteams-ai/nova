"""A move's ``only_by``: only a member named in one of the fields it names (as the record stands before the move) or
holding one of its roles makes it by hand. Anyone else who may write the record is refused in words that say who may,
and is not offered the move; a workflow's own move and Nova's are not limited."""

import pytest

from conftest import M
from nova.hub import Denied, Invalid

FOLDER = '''id = "Binder"
title = "{name}"
scheme = "workshop-visits"
[[field]]
name = "name"
required = true
[[field]]
name = "owner"
type = "member"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "filed", "dropped"]
[lifecycle]
terminal = ["filed", "dropped"]
field = "status"
initial = "draft"
[[lifecycle.transition]]
from = ["draft"]
to = "filed"
label = "File"
only_by = { fields = ["owner"], roles = ["workshop-technician"] }
[[lifecycle.transition]]
from = ["draft"]
to = "dropped"
'''


def _folder(hub, src=FOLDER):
    hub.approve(M(hub, "amara"), "type", "Binder", hub.propose("type", M(hub, "rana"), src)["version"])
    return f"Binder/{hub.create_record(M(hub, 'jo'), 'Binder', {'name': 'a', 'owner': 'noor'})['id']}"


def test_a_move_with_only_by_is_made_by_who_it_names_or_a_holder_of_its_roles_and_refused_to_others_in_words(hub):
    ref = _folder(hub)
    jo, noor, amara = M(hub, "jo"), M(hub, "noor"), M(hub, "amara")
    for how in (lambda: hub.move_record(jo, ref, "filed"), lambda: hub.update_record(jo, ref, {"status": "filed"})):
        with pytest.raises(Denied) as no:  # Jo may write a folder, but is not its owner and holds no technician role
            how()
        assert str(no.value) == "only the owner or the Technician group may move it to filed (File)"
    screen = hub.transition_screen(jo, ref)
    assert [m["label"] for m in screen["may"]] == ["Dropped"] and screen["may_not"][0]["label"] == "File"
    assert "File" in {m["label"] for m in hub.transition_screen(noor, ref)["may"]}  # the one the owner field names
    hub.move_record(amara, ref, "filed")                                              # a holder of a role it names
    assert hub.records.read(*ref.split("/"))["status"] == "filed"


def test_it_reads_the_record_as_it_stood_so_a_write_cannot_make_its_writer_the_one_who_may(hub):
    ref = _folder(hub)
    with pytest.raises(Denied):
        hub.update_record(M(hub, "jo"), ref, {"owner": "jo", "status": "filed"})
    assert hub.records.read(*ref.split("/"))["status"] == "draft"


def test_a_workflow_s_move_and_nova_s_own_are_not_limited(hub):
    ref = _folder(hub)
    auto = {"id": "module:test", "kind": "automation", "name": "Test", "status": "active"}
    hub.update_record(auto, ref, {"status": "filed"})
    assert hub.records.read(*ref.split("/"))["status"] == "filed"


def test_only_by_is_checked_when_the_type_is_proposed(hub):
    def refused(src):
        with pytest.raises(Invalid) as e:
            _folder(hub, src)
        return " ".join(e.value.problems)
    assert "only_by is an object" in refused(FOLDER.replace('{ fields = ["owner"], roles = ["workshop-technician"] }', '"owner"'))
    assert "only_by is an object" in refused(FOLDER.replace('{ fields = ["owner"], roles = ["workshop-technician"] }', "{}"))
    assert "only_by: there is no field 'nobody'" in refused(FOLDER.replace('fields = ["owner"]', 'fields = ["nobody"]'))
    assert "only_by: name is string" in refused(FOLDER.replace('fields = ["owner"]', 'fields = ["name"]'))
    assert "only_by: there is no group 'nobody'" in refused(FOLDER.replace('"workshop-technician"', '"nobody"'))
