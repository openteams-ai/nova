"""What a newer version of this module does to records an older one left (``UPGRADES``, run once each when the module is upgraded)."""


def upgrade_space_roles(hub, actor):
    """sbir-1-space-roles: the private SBIR document space lists the roles that reach it (``reach_roles``). A space made
    before it did lists none, and the rule that let the SBIR roles in without listing them is gone, so the space is filled in
    with the SBIR groups. A space that lists roles already, or is not there, is left as it is. None until the space type
    has the field in force."""
    space_type = hub.record_type("DocumentSpace")
    if space_type is None or space_type.field("reach_roles") is None:
        return None
    try:
        cfg = lib.config.settings(hub)   # noqa: F821
    except ValueError:
        return {"spaces": 0}
    space = lib.pages.space_of(hub, cfg)   # noqa: F821
    if space is None or list(space.get("reach_roles") or []):
        return {"spaces": 0}
    lib.pages.fill_roles(hub, actor, space)   # noqa: F821
    return {"spaces": 1}


def _reach(hub, actor, group: str):
    """Add ``group`` to the space the month's SBIR work is in: see :func:`upgrade_researcher_reach`."""
    space_type = hub.record_type("DocumentSpace")
    if space_type is None or space_type.field("reach_roles") is None:
        return None
    try:
        cfg = lib.config.settings(hub)   # noqa: F821
    except ValueError:
        return {"spaces": 0}
    space = lib.pages.space_of(hub, cfg)   # noqa: F821
    listed = list((space or {}).get("reach_roles") or [])
    if "sbir-analyst" not in listed or group in listed:
        return {"spaces": 0}
    hub.update_record(actor, f"DocumentSpace/{space['id']}", {**space, "reach_roles": [*listed, group]})
    return {"spaces": 1}


def upgrade_researcher_reach(hub, actor):
    """sbir-2-researcher-reach: the private space the month's SBIR work is in lists the researcher agent's group too, so that the agent
    can take its step about a batch there. Only a space that lists the analyst's group gets it (one whose list a document
    controller changed to leave the agents out stays so), and the templates space never does. A space that has the group, or
    is not there, is left as it is. None until the space type has the field in force."""
    return _reach(hub, actor, "sbir-researcher")


def upgrade_reviewer_reach(hub, actor):
    """sbir-3-reviewer-reach: the same for the reviewer agent's group, so that the agent can take its steps about a submission there."""
    return _reach(hub, actor, "sbir-reviewer")


def _carry(hub, actor, piece: str, names: dict[str, str]):
    """Carry the organization's lists over to the pieces ``names`` of the submission's workflow; None until the version that has them, one of which is
    ``piece``, is in force."""
    wid = "sbir-submission"
    try:
        wf, _ = hub.workflow(wid)
    except Exception:  # noqa: BLE001 - not in force yet, whatever the reason
        return None
    if not any(s.id == piece and s.exits == [piece] for s in wf.steps):
        return None
    return {"lists": hub.carry_exit_lists(actor, wid, names)}


def upgrade_review_lists(hub, actor):
    """sbir-4-review-lists: the scoring of a submission is one state, done in order, so who does each piece is listed by the piece and not by the edge out of a
    state of its own; and Score again is the SME's own choice there, not another workflow. An organization's lists that still have the old names go
    on for the new. None until the submission's workflow that has them is in force."""
    return _carry(hub, actor, "rescore", {"score": "scored", "verify": "verified", "improve": "improved", "rescore": "rescored", "score-again": "sbir-score-again:start"})


def upgrade_analyst_lists(hub, actor):
    """sbir-5-analyst-lists: the same for the fill, a state done in order since sbir 7."""
    return _carry(hub, actor, "fill", {"fill": "filled"})


def upgrade_batch_list(hub, actor):
    """sbir-6-batch-list: the clock or a lead starts the batch's own workflow, with no workflow before it, so who may start sbir-monthly may start that one."""
    try:
        wf, _ = hub.workflow("sbir-batch")
    except Exception:  # noqa: BLE001 - not in force yet, whatever the reason
        return None
    return {"lists": hub.carry_exit_lists(actor, "sbir-batch", {":start": "sbir-monthly:start"})} if wf.makes else None
