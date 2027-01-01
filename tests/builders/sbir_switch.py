"""The real arrangement of the SBIR module's switch (#770): the module installed, and its month's, profile's and submission's
workflows with their actions and skills' checks approved as the organization's own versions, while work begun on the module's is
under way. Both kinds of run then stand side by side.

Not decided yet, and taken here the wide way: everyone may view the agencies, solicitations and pages (and the analyst's and
reviewer's groups with them), without which the approval refuses three of the actions. The space named SBIR is made and limited by
hand, as the month's own action asks."""
from builders import sbir as ob
from builders import sbir_own as own
from nova import asks, internet, state_moves

FLOWS = ("sbir-solicitation", "sbir-batch", "sbir-submission")


def _flow(hub, wid: str, source: str) -> None:
    """One workflow proposed in the chat, whose author says there that the records begun on the module's stay on it, and approved
    by a second person."""
    got = own._chat(hub, "setup_propose", {"kind": "workflow", "id": wid, "text": source})
    boss = hub.member(own.APPROVER)
    state_moves.say_for_version(hub, hub.member(own.AUTHOR), wid, got["version"], False, {})
    hub.approve_workflow(boss, wid, got["version"])


def switch(hub, monkeypatch) -> None:
    """Approve the organization's own in ``hub``, an installed organization of the module. Whatever a door refuses fails the test."""
    monkeypatch.setattr(asks.Asks, "_submit", asks.Asks._submit)   # the stand-ins below take their places: undone afterwards
    monkeypatch.setattr(internet, "fetch", internet.fetch)
    monkeypatch.setattr(hub._lib.collect, "collect", hub._lib.collect.collect)
    monkeypatch.setattr(hub.models, "_standins", hub.models._standins)
    monkeypatch.setattr(hub.pack, "standins", dict(hub.pack.standins))
    collect = hub._lib.collect.collect
    own.REFUSED.clear()
    own.PARTIAL.clear()
    own.agencies_field(hub, monkeypatch)   # (the switch brings it with the module's settings form)
    own._source_space(hub)
    own._access(hub)
    own._profiles_for_agents(hub)
    for key, text in own._actions().items():
        own._until_stuck({f"action {key}": (key, text)}, lambda x: own._action(hub, x))
    own._own_parts(hub)
    # (the researcher's check, which the harness of an organization without the module leaves out)
    text = own.own_action("check-research").replace('"sbir.check-research"', '"check-research"')
    own._until_stuck({"action check-research": ("check-research", text)}, lambda x: own._action(hub, x))
    skill = (own.MODULE / "skills" / "sbir-research.md").read_text(encoding="utf-8").replace("\nid: sbir-research\n", "\nid: sbir-research\ncheck: check-research\n")
    own._until_stuck({"skill sbir-research": ("sbir-research", skill)}, lambda x: own._skill(hub, x))
    flows = own._workflows()
    own._until_stuck({f"workflow {i}": (i, flows[i]) for i in FLOWS}, lambda x: _flow(hub, *x))
    own._places(hub)
    assert not own.REFUSED, own.REFUSED
    ob._own_standins(hub)
    hub.pack.standins.update({k: ob._as_the_module_shows(fn) for k, fn in hub.pack.standins.items()})
    monkeypatch.setattr(hub._lib.collect, "collect", collect)   # (a test calls no collection by hand: the engine's tick asks it)
