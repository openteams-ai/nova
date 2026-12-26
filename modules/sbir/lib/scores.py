"""The reviewer agent: a filled submission scored by the agency's own criteria before its SME reads it, and what would raise the score.

The reviewer is an agent of its own (``sbir-reviewer``), not the analyst that filled the documents. Document control keeps what it says as data
on the submission (``lib/scores.py``): this script gives it what to read, holds its answers to the documents, and says what comes next. It
works one thing at a time, a visit of its step for each (as the fill works a chunk at a time), so no visit carries another's words:

* **The score is blind.** For each criterion of the solicitation's profile the reviewer is given the submission's documents, the topic, what the
  solicitation asks, the five levels and that one criterion (:func:`provide_documents`, :func:`provide_next`). It is given nothing else: not the
  research, not the fill's notes, not the company's documents, not another criterion's score and not an earlier round's. The step that scores
  names no source and no tool, so there is nowhere to look.
* **The checks have the sources.** In a step of their own, the same agent then checks the statements that cite a company document against that
  document, the figures and names against each other, the solicitation's limits and rules, and the documents left blank (:func:`checks_for`).
* **After the changes** the criteria alone are scored again, by the same rules and as blind as before.

What does not fit the model's window is cut from the longest documents, and the score says so. A submission that cannot be scored says why and
goes on: nothing here holds one up."""

import functools
import json
import types

SCORE, CHECK, RESCORE = "score", "verify", "rescore"   # the work's ids in the submission's workflow
SKILL = "openteams-sbir-reviewer"
MAX_SHOWN = 300000          # characters of the documents one visit is shown, whatever the model could hold: about 90,000 tokens
KEPT_FREE = 6000            # of the room, for the criterion or check itself and what the hub adds
RULES_CAP = 40000           # characters of what the solicitation asks for
PIECE = 9000                # characters of statements in one visit: with the research beside them they fit a reading conversation (CONTEXT_CHARS)
MAX_PIECES = 8              # visits spent on statements
STATEMENT = 3000            # characters of one field's words
SOURCE = "a document of the submission being reviewed, written by an agent that read words from outside"
CLAIMS, AGREE, RULES, BLANKS = "claims", "agree", "rules", "blanks"
WHAT = {
    CLAIMS: "Each of these statements stands in the submission, with the company documents it was written from. Open each document it cites and check that it says "
            "so: the client, the dates, the figures, who did the work, what was achieved. A statement about the company that cites nothing is checked by a search. "
            "Suggest a change for each one that its document does not support, or says otherwise.",
    AGREE: "Compare the documents with each other, not with anything outside them: the cost, the hours and rates, the schedule and its months, the staff and their "
           "roles, the names of partners, products and the project. Suggest a change wherever two places do not agree, at the place that is wrong or, when you cannot "
           "tell, at the later one, and name both places and both values.",
    RULES: "Compare the documents with what the solicitation asks for: each section that must be there and what it must cover, its limits, its cost and length limits, its "
           "options, and what it forbids. counted is what Nova measured itself: each line that says something is over a limit is a wrong statement of its own.",
    BLANKS: "These documents were left blank on purpose, each with a reason. Say of each whether the solicitation, the topic or the other documents show that it is needed "
            "after all. Suggest a change for one that is: its place is Left blank."}
TITLES = {AGREE: "Cost, hours, schedule, staff and names agree between the documents", RULES: "The solicitation's limits and rules", BLANKS: "Documents left blank"}


def _lb():
    """The overlay's SBIR scripts by their short names (``config``, ``solicitation``...)."""
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


def _dms(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def _submission(hub, run) -> tuple[str, dict]:
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirPackage/") else None
    if rec is None:
        raise ValueError("the run is about an SBIR submission")
    return ref, rec


def _wide(value) -> int:
    """The characters ``value`` takes in a prompt, which holds it as JSON (a line break or a curly quote takes more than one)."""
    return len(json.dumps(value, indent=1, default=str))


def _step(engine, run, *ids):
    """The first of the steps ``ids`` the run's workflow has, or None."""
    steps = {s.id: s for s in engine.hub.workflow(run["workflow_id"], run["version"])[0].steps}
    return next((steps[i] for i in ids if i in steps), None)


def goes_on(**out):
    """For an automation of the scoring: what goes wrong in it never stops the submission's workflow. What it wrote is put back, the submission says why
    its scoring stopped, and ``out`` is its answer, which leads on towards the SME."""
    def of(fn):
        @functools.wraps(fn)
        def act(engine, run, step, params, actor):
            hub = engine.hub
            try:
                with hub.db:
                    return fn(engine, run, step, params, actor)
            except Exception as exc:  # noqa: BLE001 - whatever it is, the SME gets the submission
                words = f"The scoring stopped, because something in Nova went wrong ({' '.join(str(exc).split())[:200] or type(exc).__name__})."
                _dms(hub).scores.no_score(hub, actor, str(run.get("record") or ""), words, run_id=run.get("id"))
                return {**out, "summary": words}
        return act
    return of


# ------------------------------------------------------------------------------------------------------ what a visit is given
def rules_of(hub, pkg: dict) -> tuple[str, str]:
    """``(what the solicitation asks of this submission's phase, as text, what was cut from it, in words)``, from its approved profile."""
    lb = _lb()
    profile, phase = lb.solicitation.profile_for(hub, pkg.get("solicitation_number")), pkg.get("phase")
    if not profile:
        return "The solicitation has no approved profile here, so what it asks for beyond the topic is not known.", ""
    same = lambda table: [{k: v for k, v in r.items() if k != "phase" and v not in (None, "")} for r in profile.get(table) or []   # noqa: E731
                          if lb.solicitation.phase_of(r.get("phase")) == lb.solicitation.phase_of(phase)]
    asked = {**{k: profile[k] for k in ("title", "max_proposals", "font", "font_size", "font_size_max", "margins_in", "header") if profile.get(k)},
             **{t: rows for t in ("sections", "page_limits", "portal_parts", "options") if (rows := same(t))}}
    text = json.dumps(asked, ensure_ascii=False, indent=1, default=str)
    kept = lb.config.cut_marked(text, RULES_CAP)
    return kept, "" if kept == text else f"Only the first part of what the solicitation asks for was read (it is {len(text)} characters long)."


def shown(engine, run, step, member, beside: int = 0, blanks: bool = True) -> tuple[list[dict], list[str]]:
    """``(the submission's documents as one visit is given them, what was cut, in words)``: as much of them as the window of the reviewer's
    model holds with ``beside`` characters of other things next to them, each framed as words to judge and never instructions.
    ``blanks``: also the ones left blank, each as why it is."""
    from nova import web_access
    lib = _dms(engine.hub).scores
    documents = [d for d in lib.read_package(engine.hub, str(run["record"])) if blanks or not d.get("blank")]
    room = MAX_SHOWN if step is None else min(MAX_SHOWN, _lb().solicitation._room(engine, run, step, member, ""))
    room = most = max(0, room - beside - KEPT_FREE)
    while True:   # a prompt holds the words as JSON, which is wider than they are
        given, cut = lib.shown_package(documents, most)
        given = [{**d, "words": web_access.framed(SOURCE, d["words"])} for d in given]
        wide = _wide(given)
        if wide <= room or not most:
            return given, cut
        most = min(most - 1, most * room // wide)


def provide_documents(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-scoring-documents"]``: what every criterion is scored from, the same at each visit of a round (so a model may keep it
    in its cache): the documents, the topic, what the solicitation asks and what each score means. Nothing of the research, the fill's notes, the company's
    documents or any score is in it."""
    from nova import web_access
    hub = engine.hub
    _, pkg = _submission(hub, run)
    lib = _dms(hub).scores
    rules, cut_rules = rules_of(hub, pkg)
    rest = {"topic": _lb().providers.provide_topic(engine, run, step, member)["topic"],
            "solicitation": web_access.framed("what the solicitation asks for, from its profile", rules),
            "levels": {str(n): words for n, words in lib.LEVELS.items()}}
    documents, cut = shown(engine, run, step, member, _wide(rest), blanks=False)   # one left blank is no part of what is sent, so it is not scored
    return {"documents": documents, **rest, "not_shown": [*cut, *([cut_rules] if cut_rules else [])]}


def statements(hub, ref: str) -> tuple[list[list[dict]], int]:
    """``(the statements to check, in pieces of one visit each, how many fields are in none)``: each field an agent filled that nobody has changed since,
    with its words and the company documents it was written from; the ones that name a document first."""
    lb, pf = _lb(), _dms(hub).package_fields
    rows = []
    for docref, doc in pf.package_documents(hub, ref):
        said, words = pf.still_filled(hub, docref, doc), _dms(hub).scores.agent_fields(hub, docref, doc)
        rows += [{"document": hub.key_of(docref) or docref, "field": tag, "words": lb.config.cut_marked(w, STATEMENT), "cites": said[tag]["from"] or "no document"}
                 for tag, w in words.items()]
    rows.sort(key=lambda r: r["cites"] == "no document")   # a stable sort: the documents' own order within each
    pieces: list[list[dict]] = []
    left = 0
    for r in rows:
        if pieces and _wide("\n\n".join(_statement(x) for x in [*pieces[-1], r])) <= PIECE:
            pieces[-1].append(r)
        elif len(pieces) < MAX_PIECES:
            pieces.append([r])
        else:
            left += 1
    return pieces, left


def _statement(r: dict) -> str:
    return f"[{r['document']}, field {r['field']}, written from {r['cites']}]\n{r['words']}"


def _blank(hub, ref: str) -> list[dict]:
    """The documents of the submission marked as intentionally left blank, each with the reason and what its template says of when it is needed."""
    return [{"document": hub.key_of(r) or r, "title": hub.short_title(d), "because": str(d.get("blank_because") or ""), "needed_when": str(d.get("needed_when") or "")}
            for r, d in _dms(hub).package_fields.package_documents(hub, ref) if _dms(hub).left_blank.is_blank(d)]


def checks_for(hub, ref: str) -> list[dict]:
    """The checks of a full review, in order: the statements a piece at a time, then what agrees, the rules and the documents left blank."""
    n = len(statements(hub, ref)[0])
    return [{"id": f"{CLAIMS}-{i}", "title": "What the submission says of the company" + (f", part {i} of {n}" if n > 1 else "")} for i in range(1, n + 1)] + [
        {"id": k, "title": TITLES[k]} for k in (AGREE, RULES, *([BLANKS] if _blank(hub, ref) else []))]


def provide_next(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-scoring-next"]``: the one thing this visit is about: a criterion (its name and what it asks: no weight, no score), or a check with
    what it is made on. It changes with each visit (``per_visit``)."""
    from nova import web_access
    hub = engine.hub
    ref, pkg = _submission(hub, run)
    what = _dms(hub).scores.next_of(pkg)
    if what is None:
        return {"found": False}
    if "criterion" in what:
        return {"found": True, "criterion": what["criterion"]["name"], "asks": web_access.framed("the solicitation's own words", what["criterion"]["asks"])}
    check = what["check"]
    kind, _, n = check["id"].partition("-")
    out = {"found": True, "check": check["title"], "what": WHAT[kind]}
    if kind == CLAIMS:
        pieces = statements(hub, ref)[0]
        rows = pieces[int(n) - 1] if int(n) <= len(pieces) else []
        return {**out, "statements": web_access.framed(SOURCE, "\n\n".join(_statement(r) for r in rows))}   # framed once: a frame on each would take more room than the words
    if kind == BLANKS:
        out["left_blank"] = _blank(hub, ref)
    if kind in (RULES, BLANKS):
        out["solicitation"] = web_access.framed("what the solicitation asks for, from its profile", rules_of(hub, pkg)[0])
    if kind == RULES:
        out["counted"] = [w for rows in _dms(hub).package_fields.limit_problems(hub, pkg) for w in rows] or ["Nova measured nothing over a limit."]
    documents, cut = shown(engine, run, step, member, _wide(out) + _dossier_wide(engine, run, step, member))
    return {**out, "documents": documents, "not_shown": cut}


provide_next.per_visit = True


def _dossier_wide(engine, run, step, member) -> int:
    """The characters the saved research takes beside a check, when the step is given it."""
    name = "openteams-sbir-dossier"
    return _wide(_lb().dossier.provide_dossier(engine, run, step, member)) if step is not None and f"provider:{name}" in step.context else 0


# ------------------------------------------------------------------------------------------------------ its answers
def guard_scores(values, ctx, hub=None) -> list[str]:
    """``GUARDS["openteams-sbir-reviewer"]``: a score is a whole number from 1 to 5, said why, and rests on a passage that is really in the document it
    names; a suggestion's place is there. A score that is none is refused; the rest is refused once (``fields.ONCE``), and what is still wrong
    then is left out when the answer is saved. A person who does the step is refused nothing."""
    from nova.fields import ONCE
    ctx, values = ctx or {}, values or {}
    if hub is None or "outcome" in values or (ctx.get("by") or {}).get("kind") != "agent":
        return []
    ref, pkg = _submission(hub, {"record": ctx["run"].get("record")})
    lib = _dms(hub).scores
    what = lib.next_of(pkg) or {}
    hard, once = [], []
    if "criterion" in what and (problem := lib.score_problem(values.get("score"))):
        hard.append(problem)
    good, _, problems = lib.sort_answer(lib.read_package(hub, ref), values.get("passages") or [], values.get("suggestions") or [])
    once += problems
    if not str(values.get("why") or "").strip():
        once.append("why says in a few sentences what keeps the score from the next level" if "criterion" in what else "why says in a few sentences what you checked and what you found")
    if "criterion" in what and not good and not problems:
        once.append("a score rests on what the documents say: quote at least one passage")
    return hard + [ONCE + p for p in once[:20]]


@goes_on()
def act_save(engine, run, step, params, actor):
    """``openteams.sbir-save-score``: the unread automation of the edge out of the reviewer's step (:data:`UNREAD`): its answer on the criterion or the check that was
    next, kept on the submission. A person who finishes the step with no score ends the scoring there, and the submission says so. ``{"summary"}``."""
    from nova import keep
    hub = engine.hub
    ref, pkg = _submission(hub, run)
    lib = _dms(hub).scores
    what = lib.next_of(pkg)
    if what is None:
        return {"summary": "Nothing was left to score."}
    who = " ".join(str(params.get("agent") or "").split()) or "the reviewer agent"
    if str(params.get("by_kind") or "") == "person" and ("check" in what or lib.score_problem(params.get("score"))):
        words = f"The reviewer agent did not finish its scoring, and {who} went on without the rest."
        lib.no_score(hub, actor, ref, words, run_id=run.get("id"))
        return {"summary": words}
    if "criterion" in what:
        cut = provide_documents(engine, run, _step(engine, run, SCORE, RESCORE), None)["not_shown"]
    else:
        cut = provide_next(engine, run, _step(engine, run, CHECK), None).get("not_shown") or []
        left = statements(hub, ref)[1] if what["check"]["id"].startswith(CLAIMS) else 0
        cut += [f"What {left} more field{' says' if left == 1 else 's say'} was not checked against the company's documents."] if left else []
    got = lib.save_answer(hub, actor, ref, score=params.get("score"), why=str(params.get("why") or ""), passages=params.get("passages") or [],
                          suggestions=params.get("suggestions") or [], by=who, cut=cut, run_id=run.get("id"))
    keep.mark_kept(hub, ref, by=who, outside=True)
    return {"summary": (f"{got['about']}: {got['score']} of 5" if "criterion" in what else f"Checked: {got['about']}") + f", {got['suggestions']} suggestion(s)."
                       + (f" {got['dropped']} line(s) that named something not in the documents were left out." if got["dropped"] else "")}


# ------------------------------------------------------------------------------------------------------ what comes next
def _next(hub, ref: str) -> str:
    what = _dms(hub).scores.next_of(hub.records.read(*ref.split("/", 1))) or {}
    return SCORE if "criterion" in what else CHECK if "check" in what else ""


@goes_on(next="")
def act_start(engine, run, step, params, actor):
    """``openteams.sbir-start-scoring``: start a round, or say on the submission why there is none. Without params: a full review, the criteria and then the checks, once
    for a submission (``again``: one more, asked for by a person). ``after_changes``: the criteria alone, to see what the changes did, and only when a suggestion
    was acted on. ``{"next": "score", "verify" or "", "summary"}``. It never fails: whatever is missing is a reason to go on without a score."""
    hub = engine.hub
    ref, pkg = _submission(hub, run)
    lib, sol = _dms(hub).scores, _lb().solicitation
    got, after = lib.assessment_of(pkg), params.get("after_changes") is True
    try:
        criteria = sol.criteria_for(hub, sol.profile_for(hub, pkg.get("solicitation_number")), pkg.get("phase"))
        why = ""
    except ValueError as exc:
        criteria, why = {"criteria": [], "said": ""}, f"{exc}."
    if after:
        if why or not criteria["criteria"] or not lib.total((got["rounds"] or [{}])[-1])[0] or not any(s["state"] == "done" for s in got["suggestions"]):
            return {"next": "", "summary": "Nothing was changed after the first score, so it is not scored again."}
        rows, checks, title = criteria["criteria"], [], "After the changes"
        steps = (RESCORE, SCORE)
    else:
        if got["rounds"] and params.get("again") is not True:
            return {"next": "", "summary": "It has its score already."}
        rows, checks, title = criteria["criteria"], checks_for(hub, ref), f"Score {len(got['rounds']) + 1}" if got["rounds"] else "First score"
        steps = (SCORE,)
    work = _step(engine, run, *steps)
    if work is None or not engine.agents_that_could(work):
        words = "No score was made: no agent here can do it (it needs an active agent in the SBIR reviewer group, with the reviewer's skill)."
        if not after:
            lib.no_score(hub, actor, ref, words, run_id=run.get("id"))
        return {"next": "", "summary": words}
    reader = _step(engine, run, CHECK)
    if checks and (reader is None or not engine.agents_that_could(reader)):
        checks, why = [], why or "The checks against the company's documents were not made: no agent here can do them."
    if not rows and not checks:
        lib.no_score(hub, actor, ref, f"No score was made: {why or 'the solicitation has no approved profile that names its criteria.'}", run_id=run.get("id"))
        return {"next": "", "summary": "There is nothing to score by."}
    if not rows:
        why = f"There is no score, only suggestions: {why or 'the solicitation has no approved profile that names its criteria.'}"
    lib.start_round(hub, actor, ref, title=title, criteria=rows, checks=checks, said=criteria["said"], note=why, run_id=run.get("id"))
    return {"next": _next(hub, ref), "summary": f"{title}: {len(rows)} criteria" + (f" and {len(checks)} checks." if checks else ".")}


@goes_on(next="")
def act_next(engine, run, step, params, actor):
    """``openteams.sbir-scoring-next``: what the reviewer does next in the open round: ``{"next": "score", "verify" or "", "summary"}``. When nothing is left it ends the round:
    the total is worked out and the suggestions are put in order."""
    hub = engine.hub
    ref, pkg = _submission(hub, run)
    lib = _dms(hub).scores
    if (after := _next(hub, ref)):
        return {"next": after, "summary": "There is more to score or check."}
    if lib.open_round(pkg) is None:
        return {"next": "", "summary": "The scoring is over."}
    got = lib.close_round(hub, actor, ref, run_id=run.get("id"))
    return {"next": "", "summary": (f"Scored {got['total']} of 5, an agent's estimate" if got["total"] else "No score") + f", with {got['suggestions']} open suggestion(s)."
                                   + (" " + " ".join(got["went_down"]) if got["went_down"] else "")}


@goes_on(placed=0)
def act_leave(engine, run, step, params, actor):
    """``openteams.sbir-leave-suggestions``: each suggestion still open becomes a comment in its document, by the reviewer's name, at its place."""
    hub = engine.hub
    ref, pkg = _submission(hub, run)
    lib = _dms(hub).scores
    rounds = lib.assessment_of(pkg)["rounds"]
    if not rounds:
        return {"placed": 0, "summary": "There are no suggestions."}
    got = lib.place_comments(hub, actor, ref, by=rounds[-1].get("by") or "The reviewer agent", run_id=run.get("id"))
    lost = len(got["unplaced"])
    return {"placed": got["placed"], "summary": f"Left {got['placed']} suggestion(s) as comments in the documents."
            + (f" {lost} could not be placed in a file and {'is' if lost == 1 else 'are'} on the submission's page alone." if lost else "")}


def guard_again(values, ctx, hub=None) -> list[str]:
    """``GUARDS["openteams.sbir-score-again"]``: whether one more score may be asked for now: while the submission is with its SME, who works on it, and is not
    being scored already."""
    ref = str((ctx.get("run") or {}).get("record") or "") if hub is not None else ""
    if not ref.startswith("SbirPackage/"):
        return ["Only a submission is scored"]
    run = next((r for r in hub.engine.runs(record=ref, status="running") if r["workflow_id"] == "openteams-sbir-submission"), None)
    if run is None or not hub.db.items.find_one({"run_id": run["id"], "step_id": "finish", "kind": {"$ne": "notice"}, "status": {"$in": ["open", "claimed"]}}):
        return ["A submission is scored again only while it is with its SME"]
    return []


def provide_before_approval(engine, run, step, member) -> list[str]:
    """``PROVIDERS["openteams-sbir-before-approval"]``: what whoever approves a submission is told beside the decision, which it does not stop: the
    documents left blank, and the reviewer agent's score in short, as document control says each."""
    given = engine.hub.pack.providers
    return [*given["dms-left-blank"](engine, run, step, member), *given["dms-package-score"](engine, run, step, member)]


# ------------------------------------------------------------------------------------------------------ the stand-in
def _lines_of(document: dict) -> list[str]:
    return [x for x in str(document.get("words") or "").splitlines() if len(x) >= 30 and not x.startswith(("#", "[", "(cut:"))]


def standin(ctx):
    """``STANDINS["openteams-sbir-reviewer"]``: the model-free reviewer: a middling score resting on the first line it is shown, and one suggestion at the first field."""
    got = ctx.get("context") or {}
    now = got.get("provider:openteams-sbir-scoring-next") or {}
    documents = (got.get("provider:openteams-sbir-scoring-documents") or now).get("documents") or []
    if now.get("check"):
        return {"answer": {"why": "Written without a model (the stand-in): nothing was compared.", "suggestions": []}, "reason": "scripted"}
    line = next(((d["document"], x) for d in documents for x in _lines_of(d)), None)
    spot = next(((d["document"], str(d["fields"]).split(";")[0].split(" (")[0]) for d in documents if d.get("fields")), None)
    return {"answer": {"score": 3, "why": f"Written without a model (the stand-in): {now.get('criterion')} was not weighed.",
                       "passages": [f"{line[0]} | | {line[1][:120]}"] if line else [],
                       "suggestions": [f"{spot[0]} | {spot[1]} | better | some | agent | Say more on {now.get('criterion')}."] if spot else []},
            "reason": "scripted"}


def reading_standin(ctx):
    """``STANDINS["research:openteams-sbir-reviewer"]``: one search of the company's documents for the check at hand."""
    now = (ctx.get("context") or {}).get("provider:openteams-sbir-scoring-next") or {}
    if "sources_search" in (ctx.get("tools") or []) and not ctx.get("results"):
        return {"calls": [{"name": "sources_search", "args": {"query": str(now.get("check") or "past performance")[:200]}}]}
    return {"text": "I have read what the check needs."}


GUARDS = {"openteams-sbir-reviewer": guard_scores, "openteams.sbir-score-again": guard_again}
STANDINS = {"openteams-sbir-reviewer": standin, "research:openteams-sbir-reviewer": reading_standin}
PROVIDERS = {"openteams-sbir-scoring-documents": provide_documents, "openteams-sbir-scoring-next": provide_next,
             "openteams-sbir-before-approval": provide_before_approval}
ACTIONS = {"openteams.sbir-start-scoring": act_start, "openteams.sbir-save-score": act_save, "openteams.sbir-scoring-next": act_next,
           "openteams.sbir-leave-suggestions": act_leave}

# Literal tables, read with ``ast`` and never run, as in ``sbir_hooks.py``.
ACTION_PARAMS = {
    "openteams.sbir-start-scoring": [
        {"name": "again", "label": "Again", "type": "boolean", "help": "a full review once more, when a person asks for one; left out, a submission that has a score is not scored again"},
        {"name": "after_changes", "label": "After the changes", "type": "boolean", "help": "score the criteria alone, to see what the changes to the documents did; nothing is scored when nothing was changed"},
    ],
    "openteams.sbir-scoring-next": [],
    "openteams.sbir-leave-suggestions": [],
    "openteams.sbir-save-score": [
        {"name": "score", "label": "Score", "type": "json", "help": "a whole number from 1 to 5, {{<step>.score}}; a check has none"},
        {"name": "why", "label": "Why", "type": "text", "help": "what keeps the score from the next level, or what the check found, {{<step>.why}}"},
        {"name": "passages", "label": "Passages", "type": "json", "help": "the lines it rests on, {{<step>.passages}}: document | heading | the words quoted; one that is not in its document is left out"},
        {"name": "suggestions", "label": "Suggestions", "type": "json", "help": "{{<step>.suggestions}}: document | heading or field | wrong or better | level, some or none | agent or person | what to change; one whose place is not there is left out"},
        {"name": "agent", "label": "Scored by", "type": "string", "help": "the agent's name, normally {{<step>.by_name}}; the scores and comments carry it"},
        {"name": "by_kind", "label": "Scored by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place: with no score, the scoring ends there"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
}
OUTSIDE = {"openteams-sbir-scoring-documents": "the documents of one submission, written by an agent that read the web, with the topic and the solicitation, written by the agency",
           "openteams-sbir-scoring-next": "what the reviewer looks at next in one submission: a criterion in the agency's words, or statements and documents written by an agent that read the web"}
UNREAD = {"openteams.sbir-save-score": {
    "params": ["score", "why", "passages", "suggestions", "agent", "by_kind", "outside"],
    "words": "saves the reviewer agent's score of a submission's draft documents and its suggestions on the submission, labelled as an agent's estimate, every quoted "
             "passage that is not in its document and every suggestion whose place is not there left out; it changes no document, stops nothing, and nothing of it is "
             "sent to the agency"}}
