"""What a newer version of this overlay does to records an older one left (``UPGRADES``, run once each when the overlay is upgraded)."""


def upgrade_space_roles(hub, actor):
    """openteams-1-sbir-space-roles: the private SBIR document space lists the roles that reach it (``reach_roles``). A space made
    before it did lists none, and the rule that let the SBIR roles in without listing them is gone, so the space is filled in
    with the four SBIR roles. A space that lists roles already, or is not there, is left as it is. None until the space type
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


UPGRADES = {"openteams-1-sbir-space-roles": upgrade_space_roles}
