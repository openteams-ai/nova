"""What a newer version of this overlay does to records an older one left (``UPGRADES``, run once each when the overlay is upgraded)."""


def upgrade_space_roles(hub, actor):
    """openteams-1-sbir-space-roles: the private SBIR document space lists the roles that reach it (``reach_roles``). A space made
    before it did lists none, and the rule that let the SBIR roles in without listing them is gone, so the space is filled in
    with the SBIR groups. A space that lists roles already, or is not there, is left as it is. None until the space type
    has the field in force."""
    space_type = hub.record_type("DocumentSpace")
    if space_type is None or space_type.field("reach_roles") is None:
        return None
    try:
        cfg = scripts.sbir_config.settings(hub)   # noqa: F821
    except ValueError:
        return {"spaces": 0}
    space = scripts.sbir_pages.space_of(hub, cfg)   # noqa: F821
    if space is None or list(space.get("reach_roles") or []):
        return {"spaces": 0}
    scripts.sbir_pages.fill_roles(hub, actor, space)   # noqa: F821
    return {"spaces": 1}


def _reach(hub, actor, group: str):
    """Add ``group`` to the space the month's SBIR work is in: see :func:`upgrade_researcher_reach`."""
    space_type = hub.record_type("DocumentSpace")
    if space_type is None or space_type.field("reach_roles") is None:
        return None
    try:
        cfg = scripts.sbir_config.settings(hub)   # noqa: F821
    except ValueError:
        return {"spaces": 0}
    space = scripts.sbir_pages.space_of(hub, cfg)   # noqa: F821
    listed = list((space or {}).get("reach_roles") or [])
    if "sbir-analyst" not in listed or group in listed:
        return {"spaces": 0}
    hub.update_record(actor, f"DocumentSpace/{space['id']}", {**space, "reach_roles": [*listed, group]})
    return {"spaces": 1}


def upgrade_researcher_reach(hub, actor):
    """openteams-2-sbir-researcher-reach: the private space the month's SBIR work is in lists the researcher agent's group too, so that the agent
    can take its step about a batch there. Only a space that lists the analyst's group gets it (one whose list a document
    controller changed to leave the agents out stays so), and the templates space never does. A space that has the group, or
    is not there, is left as it is. None until the space type has the field in force."""
    return _reach(hub, actor, "sbir-researcher")


def upgrade_reviewer_reach(hub, actor):
    """openteams-3-sbir-reviewer-reach: the same for the reviewer agent's group, so that the agent can take its steps about a submission there."""
    return _reach(hub, actor, "sbir-reviewer")


UPGRADES = {"openteams-1-sbir-space-roles": upgrade_space_roles, "openteams-2-sbir-researcher-reach": upgrade_researcher_reach,
            "openteams-3-sbir-reviewer-reach": upgrade_reviewer_reach}
