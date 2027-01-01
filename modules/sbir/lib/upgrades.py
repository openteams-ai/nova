"""What a newer version of this module does to records an older one left (``UPGRADES``, run once each when the module is upgraded)."""


def upgrade_space_roles(hub, actor):
    """sbir-1-space-roles: the SBIR space listed the roles that reach it. It is limited to them now, as each private space there was is limited to
    those it listed (the spaces module, version 9), so there is nothing to do."""
    return {"spaces": 0}


def _reach(hub, actor, group: str):
    """Put ``group`` on the limit of the space the month's SBIR work is in: see :func:`upgrade_researcher_reach`."""
    try:
        cfg = lib.config.settings(hub)   # noqa: F821
    except ValueError:
        return {"spaces": 0}
    space = lib.pages.space_of(hub, cfg)   # noqa: F821
    on = lib.pages.limited(hub, space) if space else None   # noqa: F821
    if on is None or "sbir-analyst" not in on["groups"] or group in on["groups"]:
        return {"spaces": 0}
    hub.write_limit(actor, f"Space/{space['id']}", "see", on["people"], [*on["groups"], group], on["why"])
    return {"spaces": 1}


def upgrade_researcher_reach(hub, actor):
    """sbir-2-researcher-reach: the private space the month's SBIR work is in is open to the researcher agent's group too, so that the agent
    can take its step about a batch there. Only a space that is limited to the analyst's group among others gets it (one whose limit somebody
    changed to leave the agents out stays so), and the templates space never does. A space that has the group, or
    is not there, is left as it is."""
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


def upgrade_page_state(hub, actor):
    """sbir-7-page-state: where a solicitation is was a field of its page, ``stage``; it is the page's state now, with the same value.
    The organization's own views and saved filters that name ``stage`` say ``status`` from then on.
    Idempotent: a page without the field is left alone. None until the type and its workflow are in force."""
    rt = hub.record_type("SolicitationPage")
    if rt is None or rt.field("stage") is not None:
        return None
    try:
        hub.workflow("sbir-solicitation-page")
    except Exception:  # noqa: BLE001 - not in force yet, whatever the reason
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "SolicitationPage")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}},
                               sort="_id", limit=hub.UPGRADE_BATCH, fields=["_id"])
    why = "The sbir module 45 made a solicitation page's stage its state"
    moved = []
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        rec = hub.records.read(*row["_id"].split("/", 1)) or {}
        if "stage" not in rec:
            continue
        new = {k: v for k, v in rec.items() if k != "stage"}
        new["status"] = rec["stage"] or "rfi"
        hub.rewrite_record(actor, new, why=why, changed=["status", "stage"])
        moved.append(f"{row['_id']}: {new['status']}")
    if len(rows) == hub.UPGRADE_BATCH:
        return {"pages_moved": moved, "more": True}
    named = hub.rename_field_in_own(actor, "SolicitationPage", "stage", "status", why=why)
    return {"pages_moved": moved, **named, "more": False}


def upgrade_retired_agencies(hub, actor):
    """sbir-8-archive-retired-agencies: an agency is not marked as retired any more, it is archived. A retired one is moved there, as one more
    version; one that cannot be (the organization's own workflow is about agencies) is named. None until Nova has said what workflow an
    agency follows."""
    from nova import plain
    rt = hub.record_type("Agency")
    if rt is None:
        return {"archived": 0}
    if "Agency" not in (hub.db.get_setting(plain.GIVEN) or []):
        return None
    archived, left = 0, []
    for rec in hub.records.search("Agency", limit=None):
        if not rec.get("retired"):
            continue
        lent = hub.type_for(rt, rec)
        if "archived" not in ((lent.lifecycle or {}).get("states") or ()):
            left.append(hub.key_of(f"Agency/{rec['id']}") or rec["id"])
            continue
        new = {**rec, lent.lifecycle["path"]: "archived"}
        if rt.field("retired") is None:
            del new["retired"]
        hub.rewrite_record(actor, new, why="It was marked as retired: it is archived now", changed=[lent.lifecycle["path"], "retired"])
        archived += 1
    return {"archived": archived, **({"retired_and_not_archived": ", ".join(left)} if left else {})}
