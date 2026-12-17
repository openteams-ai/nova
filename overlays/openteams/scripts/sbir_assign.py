"""Accepting a batch: an SBIR submission for each topic assigned in the batch's Word document.

Each topic of the batch is a row of the table in its Word document, with the analyst's fit, whether it recommends the topic and why,
once the lead kept its review. The lead picks a person in the Assignee drop-down of each topic to pursue (the people who hold
``sbir-sme``: the list offers no one else). Accepting the batch (``openteams.sbir-accept-batch``) comes after the edge's
``dms.read-table-choices``, which read those choices into the ``assignee`` of each row of the batch's ``topics`` and refused, in words
naming the topic, a choice that is wrong (the edge's params say which; ``guards.decision`` says it before the lead's decision is
taken): each topic with an assignee becomes one SBIR submission (an ``SbirPackage``: a package of the released submission template's
documents, that person its SME), the submission is written into its row, and the edge's ``dms.write-table`` then writes each
submission's key into the table's Submission column. The submission's own workflow starts at once, so the analyst agent begins to
fill its documents straight away."""

import re
import types

from nova import schema


NOT_ACCEPTED = "Not accepted, the batch is still open."
TEMPLATE = "SBIR submission template"   # the template a submission is made from, when the accept step names none


def _lb():
    """The overlay's SBIR scripts by their short names (``config``, ``source``...)."""
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


# ----------------------------------------------------------------------------------------------------- accepting
SUBMISSION_FIELDS = ("topic_number", "solicitation_number", "agency", "branch", "program", "phase", "close_date", "link", "fit", "reason")


def _one(text) -> str:
    return " ".join(str(text or "").split())


def _agency_named(hub, said) -> str | None:
    want = _one(said).casefold()
    if not want:
        return None
    for rec in hub.records.search("Agency", limit=None):
        if want in {_one(rec.get(k)).casefold() for k in ("name", "identifier")}:
            return f"Agency/{rec['id']}"
    return None


def find_agency(hub, said, branch=None) -> str | None:
    """``Agency/<id>`` of the agency a topic names, or None: the topic's branch first (SBIR.gov lists the Navy as a branch of the
    Department of Defense), then its agency, each by its name or its code, case aside. A topic whose agency is not one the
    organization keeps is left blank, never made up."""
    if hub.record_type("Agency") is None:
        return None
    return _agency_named(hub, branch) or _agency_named(hub, said)


# ------------------------------------------------------------------------------------------------ the template of a topic
def phase_of(said) -> str:
    """``I``, ``II`` or ``III`` from how a topic row names its phase ("Phase I", "I", "1", "PHASE II"); a row with none is Phase I."""
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", _one(said).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


def _chain(hub, ref) -> list[str]:
    """The agency and the agencies it is part of, nearest first (a loop is cut)."""
    out = []
    while ref and ref not in out:
        out.append(ref)
        rec = hub.records.read(*ref.split("/", 1)) or {}
        ref = schema.ref_of(rec.get("part_of")) if rec.get("part_of") else None
    return out


def _usable(hub, ref) -> bool:
    """Whether a template can be made from: it has a released revision (a revision being drafted leaves the last released one in use)."""
    dms = next(m.module for m in hub.pack.modules if m.id == "dms").lib
    return dms.folders.released_revision(hub, None, ref)[0] is not None


def _name(hub, ref) -> str:
    return _one((hub.records.read(*ref.split("/", 1)) or {}).get("name")) or ref


def template_for(hub, row: dict, general: str) -> tuple[str | None, str]:
    """``(template ref, "")`` the submission for a topic row is made from, else ``(None, why)`` in words: the released SbirTemplate for
    the topic's agency and phase, else the one of the agency it is part of (and so on up), else the general template ``general``
    (a title; it has no agency or phase). Two released for one agency and phase are refused, naming both."""
    phase = phase_of(row.get("phase"))
    agency = find_agency(hub, row.get("agency"), row.get("branch"))
    who = _name(hub, agency) if agency else (_one(row.get("agency")) or "its agency")
    if agency and hub.record_type("SbirTemplate") is not None:
        every = hub.records.search("SbirTemplate", limit=None)
        for up in _chain(hub, agency):
            found = [t for t in every if schema.ref_of(t.get("agency")) == up and t.get("phase") == phase and _usable(hub, f"SbirTemplate/{t['id']}")]
            if len(found) > 1:
                names = " and ".join(f"{hub.key_of('SbirTemplate/' + str(t['id'])) or t['id']} ({_one(t.get('title'))})" for t in found)
                raise ValueError(f"{NOT_ACCEPTED} Two released templates are for Phase {phase} of {_name(hub, up)}: {names}. Withdraw one, then accept the batch.")
            if found:
                return f"SbirTemplate/{found[0]['id']}", ""
    dms = next(m.module for m in hub.pack.modules if m.id == "dms").lib
    ref, why = dms.folders.find_template(hub, general)
    if ref is not None:
        info, why = dms.folders.released_revision(hub, None, ref)
        ref = ref if info is not None else None
    if ref is None:
        return None, (f"No released Phase {phase} template for {who}, and no general {TEMPLATE} ({why.rstrip('.')}).")
    return ref, ""


def templates_for(hub, rows: list[dict], general: str) -> tuple[list[str | None], list[str]]:
    """The template of each row (``template_for``), and every problem in words, for all the rows at once (nothing is made before they are known)."""
    got, problems = [], []
    for row in rows:
        try:
            ref, why = template_for(hub, row, general)
        except ValueError as exc:
            ref, why = None, str(exc).removeprefix(NOT_ACCEPTED).strip()
        got.append(ref)
        if why and why not in problems:
            problems.append(why)
    return got, problems


# ------------------------------------------------------------------------------------------ the solicitation's rules
def _profile(hub, row: dict):
    """The in-force SbirSolicitation of a topic row's solicitation number, or None (also when the type is not installed)."""
    if hub.record_type("SbirSolicitation") is None or not _one(row.get("solicitation_number")):
        return None
    return _lb().solicitation.profile_for(hub, row.get("solicitation_number"))


def cap_problems(hub, rows: list[dict]) -> list[str]:
    """In words, each solicitation whose proposal cap (``max_proposals`` of its in-force profile) the accept would pass: the
    submissions already made for it that are not withdrawn (withdrawn, or withdrawn after it was submitted), plus the topics of ``rows``
    for it. A solicitation with no profile in force, or with no cap, is not limited. Checked before anything is made."""
    by: dict = {}
    for row in rows:
        if (profile := _profile(hub, row)) and profile.get("max_proposals"):
            by.setdefault(_one(row.get("solicitation_number")).casefold(), [profile, row, 0])[2] += 1
    out = []
    for key, (profile, row, new) in by.items():
        kept = [p for p in hub.records.search("SbirPackage", limit=None)
                if _one(p.get("solicitation_number")).casefold() == key and p.get("status") != "withdrawn" and p.get("result") != "withdrawn"]
        cap = int(profile["max_proposals"])
        if len(kept) + new > cap:
            out.append(f"Solicitation {_one(row.get('solicitation_number'))} allows {cap} proposal(s) per company: {len(kept)} submission(s) "
                       f"already made and not withdrawn, and {new} topic(s) assigned in this batch would make {len(kept) + new}. Assign fewer topics, or withdraw a submission.")
    return out


def act_find_template(engine, run, step, params, actor):
    """``openteams.sbir-find-template``: the accept edge's step before ``make``. For each topic assigned in the batch's table, the
    template its submission is made from (``template_for``: its agency and phase, then the parent agency, then the general template, the
    ``template`` param). Every topic is checked before anything is made: one with no template, or with two, refuses the accept in words and
    the batch stays open. Its output ``templates`` maps each assigned topic's name in the batch (as ``act_accept_batch`` reads it)
    to its template."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if not batch:
        raise ValueError("openteams.sbir-find-template: the run is about a batch")
    ids = _lb().source.row_ids(batch.get("topics") or [])
    picked = [(ids[k], r) for k, r in enumerate(batch.get("topics") or []) if r.get("assignee")]
    if capped := cap_problems(hub, [r for _, r in picked]):
        raise ValueError(f"{NOT_ACCEPTED} {' '.join(capped)} Nothing was made.")
    got, problems = templates_for(hub, [r for _, r in picked], _one(params.get("template")) or TEMPLATE)
    if problems:
        raise ValueError(f"{NOT_ACCEPTED} {' '.join(problems)} Nothing was made.")
    return {"templates": {i: t for (i, _), t in zip(picked, got)},
            "summary": f"Found the template of {len(picked)} topic(s)."}


def known_values(hub, row: dict, sme: str) -> dict:
    """What Nova already knows of a topic, by the tag of the template's field it fills (a Word content control's tag, or a
    workbook's named cell): the topic's number and title, the agency, the solicitation, the program and phase, the date the topic
    closes and the SME's name. ``row``: the topic's row of the batch; ``sme``: the member id of the person it is assigned to. A value
    Nova does not know is left out, for the analyst agent to fill or mark."""
    who = (hub.db.members.get(sme) or {}) if sme else {}
    words = {"topic_number": row.get("topic_number"), "topic_title": row.get("title"),
             "agency": row.get("agency"), "solicitation_number": row.get("solicitation_number"),
             "program_phase": _one(f"{row.get('program') or ''} {row.get('phase') or ''}"),
             "close_date": row.get("close_date"), "sme": who.get("name") or sme}
    return {k: _one(v) for k, v in words.items() if v not in (None, "") and _one(v)}


def fill_own_key(hub, actor, run, package: str) -> int:
    """The field tagged ``proposal_key`` (the proposal's key in Nova) in each document of a submission just made is the submission's own
    key ("SBIR-3"): there is no step that makes a proposal first. It is known only once the package exists, so it is written after it
    is made, each document's history saying it was filled from the submission's own key (as the other known values say where they came
    from). A field that already holds words is left as it is. How many fields were filled."""
    key = hub.key_of(package)
    if not key:
        return 0
    fields = next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields
    return fields.fill_package(hub, actor, package, {"proposal_key": key}, run_id=run.get("id"),
                               said=f"Filled from the submission's own key ({key})", source="the submission's own key")["filled"]


def template_headings(hub, pkg: str) -> list[str]:
    """The headings of the Word documents of a submission (copies of its template's), in document order."""
    pf = next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields
    out = []
    for _, doc in pf.package_documents(hub, pkg):
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        got = hub.db.get_file(att["blob"]) if att and att.get("blob") and str(att.get("name") or "").lower().endswith(".docx") else None
        out += [h for h, _ in pf.section_words(got[0]).values()] if got else []
    return out


def say_profile(hub, who, run, pkg: str, profile, phase: str) -> None:
    """A comment on the submission about the solicitation's rules: none in force (no limits or checklist apply), or the sections the
    solicitation asks for that the template lacks or has out of order. The accept goes on either way. ``who``: the member who writes
    it, the lead who accepted (a workflow's own actor reaches its own record only, and the submission is another record)."""
    from nova.live import live_of
    if profile is None:
        words = "No solicitation record was in force for this topic's solicitation, so no limits or portal checklist apply."
    else:
        problems = _lb().solicitation.heading_problems(profile, phase, template_headings(hub, pkg))
        if not problems:
            return
        words = "The template does not match the solicitation's sections. " + " ".join(problems)
    live_of(hub).comment(who, pkg, f"Nova: {words}", run=str(run.get("id") or ""))


def act_accept_batch(engine, run, step, params, actor):
    """``openteams.sbir-accept-batch``: the accept edge of the batch. Refuses in words what the rules above refuse, and makes one SBIR
    submission for each assigned topic, by document control's own ``dms.make-package`` code: a package of the released submission
    template's documents (the edge's ``template`` param, "SBIR submission template" when it names none) kept in the Submissions folder
    of the batch's month, as an ``SbirPackage`` whose own fields come from the batch's row (its topic, fit and reason; ``sme`` the
    assignee, who also keeps it; ``lead`` the person who made the accept move (the batch's keeper when no person did), who submits it; ``batch`` this batch), every field of every document required, the fields Nova already knows filled
    in (``known_values``, each saying it was filled from the batch; ``fill_own_key`` adds the submission's own key, once it has one), and no task for its keeper (the submission's workflow gives it
    work when the analyst agent is done). The package's workflow starts at once. Each submission is written into its row of the
    batch's topics (the table in its Word document is written by the edge's next step).

    ``dms.make-package`` never fails a workflow on its own: it says what went wrong in a note. Here a submission that is not made
    raises instead, in words naming the topic and the reason, so the whole step is undone and nothing is left half made."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if not batch:
        raise ValueError("openteams.sbir-accept-batch: the run is about a batch")
    lb = _lb()
    ids = lb.source.row_ids(batch.get("topics") or [])
    picks = [(k, str(r["assignee"]), ids[k]) for k, r in enumerate(batch.get("topics") or []) if r.get("assignee")]
    if not picks:
        raise ValueError(f"{NOT_ACCEPTED} No topic is assigned: choose a person in the Assignee of each topic to pursue in the batch's Word document.")
    space = lb.pages.space_ref_of(hub, batch)
    if not space:
        raise ValueError(f"{NOT_ACCEPTED} The batch is not kept in a document space, so there is no Submissions folder to keep its submissions in.")
    period = str(batch.get("period") or "") or lb.config.month_of(hub)
    into = lb.pages.month_folders(hub, actor, space, period, run.get("id"))["submissions"]
    general = _one(params.get("template")) or TEMPLATE
    found = params.get("templates") if isinstance(params.get("templates"), dict) else {}   # the template of each topic, found by the step before (``act_find_template``)
    make = hub.pack.actions.get("dms.make-package")
    rows = [dict(r) for r in batch.get("topics") or []]
    mover = _one(params.get("by")).removeprefix("member:") or (str(actor.get("id") or "") if actor.get("kind") == "person" else "")
    lead = mover if (hub.db.members.get(mover) or {}).get("kind") == "person" else str(batch.get("keeper") or "")   # who made the accept move: they submit each one
    made, keys = [], []
    for k, sme, ident in picks:
        row = rows[k]
        fields = {f: row[f] for f in SUBMISSION_FIELDS if row.get(f) not in (None, "")}
        fields.update({"batch": {"reference": ref}, "sme": sme, **({"lead": lead} if lead else {})})
        agency = find_agency(hub, row.get("agency"), row.get("branch"))
        if agency:
            fields["agency_record"] = {"reference": agency}
        title = _one(f"{row.get('topic_number') or ident} {row.get('title') or ''}")[:200]
        profile = _profile(hub, row)
        phase = phase_of(row.get("phase"))
        sol = lb.solicitation
        portal = sol.portal_for(profile, phase) if profile else []
        if portal:
            fields["portal_checklist"] = [{"name": x["heading"], "guidance": x["guidance"], "done": False} for x in portal]
        extra = {"limits": sol.limits_for(profile, phase)} if profile else {}
        got = make(engine, run, step, {"template": _one(found.get(ident)) or general, "into": into, "kind": "SbirPackage", "keeper": sme, "title": title,
                                       "every_field_required": True, "no_task": True,
                                       "values": known_values(hub, row, sme), "values_from": hub.key_of(ref) or "",
                                       "fields": fields, **extra}, actor)
        pref = str((got or {}).get("package") or "")
        if not pref:
            why = _one((got or {}).get("summary")) or "nothing said why"
            raise ValueError(f"{NOT_ACCEPTED} The submission for {ident} could not be made. {why} Nothing was made.")
        made.append(pref)
        fill_own_key(hub, actor, run, pref)
        say_profile(hub, hub.member(lead) or actor, run, pref, profile, phase)
        keys.append(hub.key_of(pref) or pref.split("/", 1)[1])
        row.update({"assignee": sme, "submission": {"reference": pref}})
    shown = ", ".join(keys)
    hub.update_record(actor, ref, {"topics": rows}, run_id=run["id"], comment=f"Submissions made for the assigned topics: {shown}")
    return {"made": made, "summary": f"Made {len(made)} submission(s): {shown}."}
