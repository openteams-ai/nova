"""What document control says of its actions' outputs, and an organization's version of one (#769), in ``tree_org``."""
from conftest import M, tree_org
from nova import remarks


def test_each_action_said_to_give_something_back_says_what_it_takes_too(hub):
    tree_org(hub)
    assert hub.pack.action_outputs
    assert set(hub.pack.action_outputs) <= set(hub.pack.action_params) & set(hub.pack.actions)


def test_a_version_of_the_notice_action_with_the_module_s_parameters_and_outputs_is_taken(hub):
    tree_org(hub)
    source = remarks.dumps({"id": "dms.notify", "title": "Tell people", "record": "Document", "params": hub.pack.action_params["dms.notify"],
                            "output": hub.pack.action_outputs["dms.notify"],
                            "code": 'def run(input):\n    return {"output": {"told": [], "summary": ""}}\n'})
    assert hub.propose_action(M(hub, "rana"), source, "ours")["version"] == 1
