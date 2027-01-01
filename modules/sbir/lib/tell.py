"""Telling people about an SBIR submission: the SBIR lead, and with ``managers`` the managers too, when it is withdrawn or when the agency answers.

Notices go to people only (``alert`` and the board never reach an agent). Each says the submission's key and title and, for a
withdrawal, the reason the person typed (else the one written on the submission, ``withdrawn_reason``), or the agency's answer, to
who may open it as they read it (``nova/notices.py``)."""

from nova import notices

MAX_TEXT = 160   # of a notice's title: the reason, or the agency's answer


def _cap(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1].rstrip() + "…"


def _active_person(hub, mid) -> bool:
    row = hub.db.members.get(mid) if mid else None
    return bool(row and row.get("kind") == "person" and row.get("status") == "active")


def lead_ids(hub) -> list[str]:
    """The SBIR lead: the person ``[organization.sbir] lead`` names when they are an active person, else each active person
    holding ``sbir-lead``."""
    try:
        named = lib.config.settings(hub)["lead"]   # noqa: F821
    except ValueError:   # the settings cannot say (every agency archived, say): the lead they name is still the lead
        raw = (hub.organization or {}).get("sbir")
        named = str(raw.get("lead") or "").strip() if isinstance(raw, dict) else ""
    if _active_person(hub, named):
        return [named]
    return [m["id"] for m in hub.active_holders("sbir-lead", persons_only=True)]


def manager_ids(hub) -> list[str]:
    """Each active person holding ``sbir-manager``."""
    return [m["id"] for m in hub.active_holders("sbir-manager", persons_only=True)]


def act_tell(engine, run, step, params, actor):
    """``sbir.tell``: tells the SBIR lead, by a notice, that a submission was withdrawn and why, or what the agency answered; with
    ``managers`` it tells each active manager as well (every withdrawal and the agency's answer do). ``reason`` is the person's own words (the submission's ``withdrawn_reason`` when it is
    not given); ``answer`` is what the agency said, in words. People only: a notice is never sent to an agent."""
    hub = engine.hub
    from nova import schema
    ref = schema.ref_text(params.get("ref")) or str(run["record"])
    answer = " ".join(str(params.get("answer") or "").split())
    reason = " ".join(str(params.get("reason") or "").split())
    if not reason and not answer:
        rec = hub.records.read(*ref.split("/", 1)) or {}
        reason = " ".join(str(rec.get("withdrawn_reason") or "").split())
    said = _cap(f": {answer}" if answer else f" was withdrawn: {reason}" if reason else " was withdrawn")
    text = notices.when([notices.key(ref), " “", notices.named(ref), "”", said], f"Something about {notices.RECORD}", opens=[ref])
    who = lead_ids(hub)
    if params.get("managers"):
        who += [m for m in manager_ids(hub) if m not in who]
    who = [m for m in who if engine.may_be_given(hub.member(m), ref)]   # who may not open it is told nothing of it
    told = []
    for mid in who:
        if engine.alert(run, step, text, assignee=mid):   # never ``about``: the record is final, which would close it
            told.append(hub.member(mid)["name"])
    if not who:   # nobody holds the lead's role on duty: the organization's escalation role, as for any late work
        engine.alert(run, step, text, role="sbir-lead")
    names = told[0] if len(told) == 1 else ", ".join(told[:-1]) + " and " + told[-1] if told else ""
    return {"told": told, "summary": f"Sent a notice to {names}." if told else "No notice sent to a person: nobody on duty holds the SBIR lead's role."}
