"""Accepting a batch: an SBIR submission for each topic assigned in the batch's Word document.

Each topic of the batch is a row of the table in its Word document, with the analyst's fit, whether it recommends the topic and why,
once the lead kept its review. The lead picks a person in the Assignee drop-down of each topic to pursue (the people who hold
``sbir-sme``: the list offers no one else). Accepting the batch (``sbir.accept-batch``) comes after the edge's
``sbir.read-assignees``, which read those choices into the ``assignee`` of each row of the batch's ``topics`` and refused, in words
naming the topic, a choice that is wrong (the edge's params say which; ``guards.decision`` says it before the lead's decision is
taken): each topic with an assignee becomes one SBIR submission (an ``SbirPackage``, that person its SME), made with no documents, the
submission is written into its row, and the edge's ``sbir.write-table`` then writes each submission's key into the table's Submission
column. The submission's own workflow starts at once, at its "Finding the template" state: ``sbir.use-template`` makes its documents
from the released template of its agency and phase, or the submission waits in "Template missing" for a person (``act_use_template``)."""

from nova import schema, visibility

NOT_ACCEPTED = "Not accepted, the batch is still open."


def _lb():
    """The module\'s own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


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
    """The phase of the submission made for a topic, from how its row names it (``solicitation.asked_phase``)."""
    return _lb().solicitation.asked_phase(said)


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


def template_for(hub, row: dict, at: str = "", member: dict | None = None) -> tuple[str | None, str]:
    """``(template ref, "")`` the submission for a topic row is made from, else ``(None, why)`` in words: the released SbirTemplate for
    the topic's agency and phase, else the one of the agency it is part of (and so on up). There is no general fallback: a template
    that names no agency and phase is never a match. Two released templates for one agency and phase are refused, naming both. ``at``: the record its words are written on, ``member`` whom they are
    for: one they may not be told of is not named (``visibility.unsaid``)."""
    phase = phase_of(row.get("phase"))
    agency = find_agency(hub, row.get("agency"), row.get("branch"))
    who = _name(hub, agency) if agency else (_one(row.get("agency")) or "its agency")
    if agency and hub.record_type("SbirTemplate") is not None:
        every = hub.records.search("SbirTemplate", limit=None)
        for up in _chain(hub, agency):
            found = [t for t in every if schema.ref_of(t.get("agency")) == up and t.get("phase") == phase and _usable(hub, f"SbirTemplate/{t['id']}")]
            if len(found) > 1:
                refs = [f"SbirTemplate/{t['id']}" for t in found]
                apart = visibility.unsaid(hub, member, refs, at) if at else set()
                names = " and ".join([f"{hub.key_of(r) or t['id']} ({_one(t.get('title'))})" for r, t in zip(refs, found) if r not in apart]
                                     + ["one that is not named here"] * bool(apart))
                raise ValueError(f"{NOT_ACCEPTED} Two released templates are for Phase {phase} of {_name(hub, up)}: {names}. Withdraw one, then accept the batch.")
            if found:
                return f"SbirTemplate/{found[0]['id']}", ""
    return None, f"No released Phase {phase} template for {who}."


def conflict_problems(hub, rows: list[dict], at: str = "", member: dict | None = None) -> list[str]:
    """In words, each topic row for which two released templates are for its agency and phase (the one answer ``template_for`` must give is
    not there): the accept is refused until one is withdrawn. A row with no template is no problem here: its submission waits in Template missing."""
    out = []
    for row in rows:
        try:
            template_for(hub, row, at, member)
        except ValueError as exc:
            why = str(exc).removeprefix(NOT_ACCEPTED).strip()
            if why not in out:
                out.append(why)
    return out


# ------------------------------------------------------------------------------------------ the solicitation's rules
def _profile(hub, row: dict, at: str = ""):
    """The in-force SbirSolicitation of a topic row's solicitation number, or None (also when the type is not installed). ``at``: the record it is
    read for (``solicitation.profile_for``)."""
    if hub.record_type("SbirSolicitation") is None or not _one(row.get("solicitation_number")):
        return None
    return _lb().solicitation.profile_for(hub, row.get("solicitation_number"), at)


def _withdrawn(hub, pkg: dict) -> bool:
    """Whether the submission was withdrawn: before it was sent (its workflow holds what is in it frozen where it stands), or after."""
    rt, _ = hub.moves_on(pkg)
    return pkg.get("result") == "withdrawn" or rt is not None and hub.package_hold(rt, rt.state_of(pkg)) == "frozen"


def cap_problems(hub, rows: list[dict], at: str = "", member: dict | None = None) -> list[str]:
    """In words, each solicitation whose proposal cap (``max_proposals`` of its in-force profile) the accept would pass: the
    submissions already made for it that are not withdrawn (withdrawn, or withdrawn after it was submitted), plus the topics of ``rows``
    for it. A solicitation with no profile in force, or with no cap, is not limited. Checked before anything is made. ``at``: the batch, on which
    it is written, and ``member``, whom it is for: a submission they may not be told of counts, and the words then have no number."""
    by: dict = {}
    for row in rows:
        if (profile := _profile(hub, row)) and profile.get("max_proposals"):
            by.setdefault(_one(row.get("solicitation_number")).casefold(), [profile, row, 0])[2] += 1
    out = []
    for key, (profile, row, new) in by.items():
        kept = [p for p in hub.records.search("SbirPackage", limit=None)
                if _one(p.get("solicitation_number")).casefold() == key and not _withdrawn(hub, p)]
        cap = int(profile["max_proposals"])
        apart = visibility.unsaid(hub, member, [f"SbirSolicitation/{profile['id']}", *(f"SbirPackage/{p['id']}" for p in kept)], at) if at else set()
        kept, every = [p for p in kept if f"SbirPackage/{p['id']}" not in apart], len(kept)
        if every + new > cap and (f"SbirSolicitation/{profile['id']}" in apart or len(kept) + new <= cap):
            out.append(f"Solicitation {_one(row.get('solicitation_number'))} does not allow as many proposals of one company as there would be with the "
                       f"topics assigned in this batch. Assign fewer of its topics.")
        elif every + new > cap:
            out.append(f"Solicitation {_one(row.get('solicitation_number'))} allows {cap} proposal(s) per company: {len(kept)} submission(s) "
                       f"already made and not withdrawn, and {new} topic(s) assigned in this batch would make {len(kept) + new}. Assign fewer topics, or withdraw a submission.")
    return out


def known_values(hub, row: dict, sme: str) -> dict:
    """What Nova already knows of a topic, by the tag of the template's field it fills (a Word content control's tag, or a
    workbook's named cell): the topic's number and title, the agency, the solicitation, the program and phase, the date the topic
    closes and the SME's name. ``row``: the topic's row of the batch; ``sme``: the member id of the person it is assigned to. A value
    Nova does not know is left out, for the analyst agent to fill or mark."""
    who = (hub.db.members.get(sme) or {}) if sme else {}
    phase = f"Phase {phase_of(row['phase'])}" if row.get("phase") else ""
    words = {"topic_number": row.get("topic_number"), "topic_title": row.get("title"),
             "agency": row.get("agency"), "solicitation_number": row.get("solicitation_number"),
             "program_phase": _one(f"{_lb().source.said(row, 'program')} {phase}"),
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
    for _, doc in pf.shared_documents(hub, pkg):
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


def _place(container: str) -> dict:
    """Where a record made in ``container`` is kept: a space owns it at its top, any other container is its owner and its parent."""
    link = {"reference": container}
    return {"owned_by": link} if container.startswith("Space/") else {"owned_by": link, "parent": link}


def act_accept_batch(engine, run, step, params, actor):
    """``sbir.accept-batch``: the accept edge of the batch. Refuses in words what the rules above refuse (the proposal cap of a
    solicitation, two released templates for one agency and phase), and makes one SBIR submission for each assigned topic: an ``SbirPackage``
    kept in the Submissions folder of the batch's month, whose own fields come from the batch's row (its topic, fit and reason; ``sme`` the
    assignee, who also keeps it; ``lead`` the person who made the accept move (the batch's keeper when no person did), who submits it;
    ``batch`` this batch; the solicitation's limits and portal checklist), every field of every document required and no task for its
    keeper (the submission's workflow gives it work when the analyst agent is done). It is made with **no documents**: its workflow starts
    at once, at its "Finding the template" state (``act_use_template``). A topic with no template does not refuse the accept. Each
    submission is written into its row of the batch's topics (the table in its Word document is written by the edge's next step).

    A submission that is not made raises, in words naming the topic and the reason, so the whole step is undone and nothing is left half made."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if not batch:
        raise ValueError("sbir.accept-batch: the run is about a batch")
    lb = _lb()
    ids = lb.source.row_ids(batch.get("topics") or [])
    picks = [(k, str(r["assignee"]), ids[k]) for k, r in enumerate(batch.get("topics") or []) if r.get("assignee")]
    if not picks:
        raise ValueError(f"{NOT_ACCEPTED} No topic is assigned: choose a person in the Assignee of each topic to pursue in the batch's Word document.")
    space = lb.pages.space_ref_of(hub, batch)
    if not space:
        raise ValueError(f"{NOT_ACCEPTED} The batch is not kept in a space, so there is no Submissions folder to keep its submissions in.")
    rows = [dict(r) for r in batch.get("topics") or []]
    chosen = [rows[k] for k, _, _ in picks]
    if capped := cap_problems(hub, chosen, ref):
        raise ValueError(f"{NOT_ACCEPTED} {' '.join(capped)} Nothing was made.")
    if problems := conflict_problems(hub, chosen, ref):
        raise ValueError(f"{NOT_ACCEPTED} {' '.join(problems)} Nothing was made.")
    period = str(batch.get("period") or "") or lb.config.month_of(hub)
    into = lb.pages.month_folders(hub, actor, space, period, run.get("id"))["submissions"]
    limits_of = next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields.check_limits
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
        profile = _profile(hub, row, into)   # what it asks is written on the submission, which is kept there
        phase = phase_of(row.get("phase"))
        sol = lb.solicitation
        portal = sol.portal_for(profile, phase) if profile else []
        if portal:
            fields["portal_checklist"] = [{"name": x["heading"], "guidance": x["guidance"], "done": False} for x in portal]
        limits = limits_of(sol.limits_for(profile, phase)) if profile else None
        try:
            got = hub.create_record(actor, "SbirPackage", {"title": title, **_place(into), "keeper": sme, "every_field_required": True, "no_task": True,
                                                           **({"limits": limits} if limits else {}), **fields}, run_id=run["id"])
        except Exception as exc:  # noqa: BLE001 - said in words naming the topic
            why = _one(" ".join(getattr(exc, "problems", None) or []) or exc)
            raise ValueError(f"{NOT_ACCEPTED} The submission for {ident} could not be made. {why} Nothing was made.") from None
        pref = f"SbirPackage/{got['id']}"
        made.append(pref)
        keys.append(hub.key_of(pref) or pref.split("/", 1)[1])
        row.update({"assignee": sme, "submission": {"reference": pref}})
    closer = hub.kept_closer(made, ref)   # the batch's history names none that fewer may see than it
    told = [k for k, r in zip(keys, made) if r not in closer]
    shown = ", ".join(told)
    hub.update_record(actor, ref, {"topics": rows}, run_id=run["id"], comment="Submissions made for the assigned topics" + (f": {shown}" if shown else "."))
    return {"made": made, "summary": f"Made {len(told)} submission(s): {shown}." if told else "The batch is accepted."}


# -------------------------------------------------------------------------------------------- the submission's template
def row_of(pkg: dict) -> dict:
    """A submission's own fields as the topic row they were copied from (what ``template_for`` and ``known_values`` read)."""
    title, number = _one(pkg.get("title")), _one(pkg.get("topic_number"))
    if number and title.startswith(number):
        title = title[len(number):].strip()
    return {**{k: pkg.get(k) for k in SUBMISSION_FIELDS if pkg.get(k) not in (None, "")}, "title": title}


def guard_pick(values, ctx, hub=None):
    """``GUARDS["sbir-template"]``: the lead's answer in Template missing. "Use this template" must name a template with a released
    revision (a draft, a withdrawn one or one never released is refused, in words); the other moves have no rule of their own."""
    if hub is None or str((values or {}).get("outcome") or "") != "use-this":
        return []
    ref = schema.ref_of((values or {}).get("template")) if (values or {}).get("template") else ""
    if not ref or "/" not in ref or hub.records.read(*ref.split("/", 1)) is None:
        return ["Choose the template to use."]
    dms = next(m.module for m in hub.pack.modules if m.id == "dms").lib
    if not hub.is_a(ref.split("/", 1)[0], "Template"):
        return [f"{_name(hub, ref)} is not a template."]
    info, why = dms.folders.released_revision(hub, None, ref)
    return [] if info is not None else [f"{why} Choose a released template, or release this one first."]


def act_use_template(engine, run, step, params, actor):
    """``sbir.use-template``: makes a submission's documents, into the package it already is, from a released template. The template
    is the param ``template`` (a lead's choice: any released Template), else the rule's (``template_for``: the SbirTemplate for the
    submission's agency and phase, else its parent agency's). With none found it writes a comment on the submission saying which
    agency and phase have no released template, makes nothing and answers ``found`` false (``strict`` raises instead, so the lead's
    answer is refused in these words and the submission stays where it is). Found, it makes the documents (document control's ``copy_tree``, in
    ``use`` mode, as the released revision was signed), writes ``made_from`` and ``made_from_revision`` on the package, fills what Nova
    already knows (``known_values``, the submission's own key), then each field still to fill whose definition names a fact of the company's
    bid workbook (document control's ``facts.fill_package``, read as the SME may read it; the document's history names the workbook and its
    revision, and a workbook that cannot be read is said in a comment), and says on the package when the template does not match the
    solicitation's sections. A submission that has its documents is left as it is. ``{"found", "package", "template", "summary"}``."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    pkg = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirPackage/") else None
    if pkg is None:
        raise ValueError("sbir.use-template: the run is about an SBIR submission")
    key = hub.key_of(ref) or ref
    if pkg.get("made_from"):
        return {"found": True, "package": ref, "template": schema.ref_of(pkg["made_from"]), "summary": f"{key} already has its documents."}
    if not hub.at_start(pkg):
        raise ValueError(f"{key} is {pkg.get('status')}, not drafting: nothing is made")
    dms = next(m.module for m in hub.pack.modules if m.id == "dms").lib
    row = row_of(pkg)
    named = params.get("template")
    tpl = schema.ref_of(named) if named else ""
    if tpl:
        if "/" not in tpl or hub.records.read(*tpl.split("/", 1)) is None or not hub.is_a(tpl.split("/", 1)[0], "Template"):
            raise ValueError(f"{tpl or 'That'} is not a template.")
    else:
        tpl, why = template_for(hub, row, ref)
        if tpl is None:
            if params.get("strict") is True:
                raise ValueError(f"{why} Release an SBIR template for its agency and phase, then check again, or choose a released template.")
            from nova.live import live_of
            live_of(hub).comment(engine.automation_actor(run), ref, f"Nova: {why} The submission waits in Template missing until one is released "
                                 f"in the SBIR Templates space, or its lead chooses a released template.", run=str(run.get("id") or ""))
            return {"found": False, "package": ref, "template": "", "summary": why}
    sme = str(pkg.get("sme") or pkg.get("keeper") or "")
    reader = hub.member(sme) if (hub.db.members.get(sme) or {}).get("status") == "active" else actor
    info, why = dms.folders.released_revision(hub, reader, tpl, ref)
    if info is None:
        raise ValueError(why)
    lead = str(pkg.get("lead") or "")
    with hub.db:   # a package made halfway is undone
        result = dms.folders.copy_tree(hub, actor, tpl, ref, keeper=sme, mode="use", run_id=run.get("id"), reader=reader, released=info)
        data = {**({"made_from_revision": info["revision"]} if info.get("revision") is not None else {}), **({"gaps": " ".join(result["gaps"])[:2000]} if result["gaps"] else {})}
        hub.update_record(actor, ref, data, run_id=run.get("id"), copied_from=tpl)
        batch_ref = schema.ref_of(pkg.get("batch")) if pkg.get("batch") else ""
        batch_key = "" if not batch_ref or hub.kept_closer([batch_ref], ref) else hub.key_of(batch_ref) or ""
        fields = dms.package_fields
        values = {k: v for k, v in known_values(hub, row, sme).items()}
        if values:
            fields.fill_package(hub, actor, ref, values, run_id=run.get("id"), source=batch_key[:80],
                                said=f"Filled from {batch_key}" if batch_key else "Filled from what was known when it was made")
        fill_own_key(hub, actor, run, ref)
        facts = dms.facts.fill_package(hub, actor, ref, reader, run.get("id"))   # last: a fact takes the place of nothing already filled
        profile, phase = _profile(hub, row, ref), phase_of(row.get("phase"))
        say_profile(hub, hub.member(lead) if lead else actor, run, ref, profile, phase)
        if facts["problem"]:
            from nova.live import live_of
            live_of(hub).comment(engine.automation_actor(run), ref, f"Nova: {facts['problem']}", run=str(run.get("id") or ""))
    return {"found": True, "package": ref, "template": tpl,
            "summary": f"Made the documents of {key} from {result['from']}" + (f" revision {result['revision']}" if result["revision"] is not None else "") + "."
            + (f" Filled {facts['filled']} field(s) from {facts['from']}." if facts["filled"] else "") + (f" {facts['problem']}" if facts["problem"] else "")}


TEMPLATE = "SBIR submission template"   # the general template a new one starts as a copy of, when the lead names none (it is never used by itself)


def act_new_template(engine, run, step, params, actor):
    """``sbir.new-template``: the lead's "Make a new template" in Template missing. Makes a draft ``SbirTemplate`` in the SBIR
    Templates space, for the submission's agency and phase, titled "<agency> Phase <X> submission template" and kept by the lead: a copy
    of the released revision of ``start_from`` (any released template), else of the released general "SBIR submission template", else
    empty (document control's ``copy_tree``, ``use`` mode). The template's own workflow (dms-template) then gives the lead the draft to
    revise, review (a signed approval by a person) and release; a template that is not released is never used. The submission links it
    (``new_template``) and a comment on it names it and says it must be approved first. A second one while that draft is open is refused,
    naming it. ``{"template", "summary"}``."""
    from nova.live import live_of
    hub = engine.hub
    ref = str(run.get("record") or "")
    pkg = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirPackage/") else None
    if pkg is None:
        raise ValueError("sbir.new-template: the run is about an SBIR submission")
    dms = next(m.module for m in hub.pack.modules if m.id == "dms").lib
    row = row_of(pkg)
    phase = phase_of(row.get("phase"))
    agency = schema.ref_of(pkg.get("agency_record")) if pkg.get("agency_record") else find_agency(hub, row.get("agency"), row.get("branch"))
    if not agency:
        raise ValueError(f"The submission's agency ({_one(row.get('agency')) or 'none named'}) is not one the organization keeps: add it as an Agency first, so a template can be for it.")
    open_ones = [t for t in hub.records.search("SbirTemplate", limit=None)
                 if schema.ref_of(t.get("agency")) == agency and t.get("phase") == phase and not hub.marked(t, "finished")]
    apart = visibility.unsaid(hub, None, [f"SbirTemplate/{t['id']}" for t in open_ones], ref)
    if open_ones and all(f"SbirTemplate/{t['id']}" in apart for t in open_ones):
        raise ValueError(f"A template for Phase {phase} of {_name(hub, agency)} is already being made: choose The template is released once it is.")
    if open_ones:   # any open one for this agency and phase, whoever made it and whatever this submission links
        t = next(t for t in open_ones if f"SbirTemplate/{t['id']}" not in apart)
        tref = f"SbirTemplate/{t['id']}"
        raise ValueError(f"{hub.key_of(tref) or tref} ({_one(t.get('title'))}) is already a {t.get('status')} template for Phase {phase} of {_name(hub, agency)}: "
                         f"revise and release that one, then choose The template is released.")
    lead = str(pkg.get("lead") or pkg.get("keeper") or "")
    lead = lead if (hub.db.members.get(lead) or {}).get("status") == "active" else str(run.get("started_by") or actor.get("id") or "")
    reader = hub.member(lead)
    named = params.get("start_from")
    start = schema.ref_of(named) if named else ""
    if start and (hub.records.read(*start.split("/", 1)) is None or not hub.is_a(start.split("/", 1)[0], "Template")):
        raise ValueError(f"{start} is not a template.")
    if not start:
        start = dms.folders.find_template(hub, TEMPLATE)[0] or ""
    info = None
    if start:
        info, why = dms.folders.released_revision(hub, reader, start)
        if info is None and named:
            raise ValueError(why)
    lb = _lb()
    cfg = lb.config.settings(hub)
    space = lb.pages.templates_space_of(hub, cfg) or lb.pages.ensure_space(hub, actor, cfg, lead, "templates_space")
    title = f"{_name(hub, agency)} Phase {phase} submission template"
    with hub.db:
        made = hub.create_record(actor, "SbirTemplate", {"title": title, "owned_by": {"reference": f"Space/{space['id']}"}, "keeper": lead,
                                                         "agency": {"reference": agency}, "phase": phase}, run_id=run.get("id"),
                                 copied_from=start if info is not None else None)
        tref = f"SbirTemplate/{made['id']}"
        if info is not None:
            dms.folders.copy_tree(hub, actor, start, tref, keeper=lead, mode="use", run_id=run.get("id"), reader=reader, released=info)
        hub.update_record(actor, ref, {"new_template": {"reference": tref}}, run_id=run.get("id"))
        copied = f" It starts as a copy of {dms.folders.called(hub, start, ref, 'another template')}." if info is not None else " It starts empty."
        new = dms.folders.called(hub, tref, ref, "")
        live_of(hub).comment(engine.automation_actor(run), ref, f"Nova: A new template, {f'{new} ({title})' if new else 'which fewer people may open'}, was made for Phase {phase} of "
                             f"{_name(hub, agency)}, kept by its lead.{copied} It must be revised, reviewed and released (approved by a person) before it is used: "
                             f"then choose Check again.", run=str(run.get("id") or ""))
    return {"template": tref, "summary": f"Made the draft template{f' {new}' if new else ''} for Phase {phase} of {_name(hub, agency)}."}
