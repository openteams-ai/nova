"""The one round of changes after a submission is scored (#477): the analyst agent makes the changes the reviewer suggested that an agent may
make, before the submission's SME reads it, and the criteria are scored again.

What the analyst is given, and what is written, is decided here and not by its instructions: only suggestions the reviewer (and document control,
``lib/scores.py``) left for an agent, and only the fields at their places that an agent filled and no person has changed since. That is worked out
when the analyst is shown them and again when its words are written. What was done about each suggestion, or why not, is kept beside it on
the submission. There is one round: :func:`act_pick` lets it start only after the first score, and no edge of the workflow comes back to it."""

import functools
import re
import types

IMPROVE = "improve"        # the work's id in the submission's workflow
SKILL = "openteams-sbir-improve"
SOURCE = "a document of the submission, written by an agent that read words from outside"
SAID = "the reviewer agent's suggestion"
DONE, LEFT = "done", "left"
NOT_SAID = "The analyst agent said nothing of it."
MAX_SAID = 600             # characters said of one suggestion


def _lb():
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


def _dms(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def _going_on(fn, **out):
    """``fn`` as an automation that never stops the workflow (``sbir_scores.goes_on``; found when it runs, whatever order the scripts load in)."""
    def act(engine, run, step, params, actor):
        return _lb().scores.goes_on(**out)(fn)(engine, run, step, params, actor)
    return functools.wraps(fn)(act)


def offered(hub, ref: str) -> tuple[list[dict], dict]:
    """``(the open suggestions an agent may act on now, {(document's key, tag): the field})``. A suggestion comes with the tags at its place (``fields``);
    a field with its document's reference, its title, the words it holds, whether it is a workbook's and what its template says of it."""
    lib = _dms(hub)
    pkg = hub.records.read(*ref.split("/", 1)) or {}
    waiting = [s for s in lib.scores.assessment_of(pkg)["suggestions"] if s["state"] == "open" and s["who"] == "agent" and s.get("n")]
    documents = {d["ref"]: d for d in lib.scores.read_package(hub, ref)} if waiting else {}
    out, fields, held = [], {}, {}
    for s in waiting:
        at = s["document"]
        if at not in documents:
            continue
        if at not in held:
            doc = hub.records.read(*at.split("/", 1))
            file = lib.package_fields.document_file(hub, doc)
            held[at] = (lib.scores.agent_fields(hub, at, doc), lib.package_fields.definitions_of_document(hub, doc), bool(file) and file[1] == "xlsx")
        mine, defs, sheet = held[at]
        titles = {f["key"]: f["title"] for f in documents[at]["fields"]}
        tags = [t for t in lib.scores.fields_at(documents[at], s, mine)
                if not _lb().fill.signs(t, titles.get(t, "")) and (lib.package_fields.definition_of(defs, t) or {}).get("by") != "person"]
        if not tags:
            continue
        key = documents[at]["key"]
        out.append({"n": s["n"], "document": key, "place": s["place"], "about": s["about"], "wrong": s["wrong"], "change": s["change"], "fields": tags})
        for t in tags:
            fields[(key, t)] = {"ref": at, "title": titles.get(t, t), "words": mine[t], "sheet": sheet, "definition": lib.package_fields.definition_of(defs, t)}
    return out, fields


def provide_changes(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-changes"]``: the suggestions the analyst may act on, each with the tags of its fields, and those fields as they stand."""
    from nova import web_access
    hub, ref = engine.hub, str(run.get("record") or "")
    if not ref.startswith("SbirPackage/"):
        return {"found": False}
    ideas, fields = offered(hub, ref)
    if not ideas:
        return {"found": False}
    pf = _dms(hub).package_fields
    return {"found": True,
            "suggestions": [{**{k: s[k] for k in ("n", "document", "place", "about", "fields")}, "wrong_as_it_stands": s["wrong"],
                             "change": web_access.framed(SAID, s["change"])} for s in ideas],
            "fields": [{"document": k, "tag": t, "title": f["title"], **(pf.described(f["definition"]) if f["definition"] else {}),
                        "words": web_access.framed(SOURCE, f["words"])} for (k, t), f in fields.items()]}


def changes_of(raw) -> tuple[list[tuple[str, str, str, list[str]]], list[str]]:
    """The analyst's ``changes`` as ``([(document, tag, words, cited)], lines that do not read)``: a line is ``DOC-12 | TAG | the field's new words``."""
    good, bad = [], []
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        text = str(line or "").strip().lstrip("-*").strip()
        if not text:
            continue
        document, _, rest = text.partition("|")
        got, _ = _lb().fill.answers_of([rest])
        if got and got[0][1]:
            good.append((document.strip().strip("[]").upper(), *got[0]))
        else:
            bad.append(text[:80])
    return good, bad


def said_of(raw) -> tuple[dict[int, tuple[bool, str]], list[str]]:
    """The analyst's ``done`` as ``({n: (done, words)}, lines that do not read)``: a line is ``3 | done or left | what was changed, or why not``."""
    good, bad = {}, []
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        text = str(line or "").strip().lstrip("-*").strip()
        if not text:
            continue
        m = re.fullmatch(r"#?(\d{1,3})\s*\|\s*(done|left)\s*\|\s*(.+)", text, re.I | re.S)
        if m:
            good[int(m[1])] = (m[2].lower() == DONE, " ".join(m[3].replace("@", "").split())[:MAX_SAID])
        else:
            bad.append(text[:80])
    return good, bad


def misfit(hub, at: str, f: dict, words: str) -> list[str]:
    """Why ``words`` cannot stand in the field ``f`` (as ``at``), as when it was first filled. [] when they can."""
    fill, out = _lb().fill, []
    if f["definition"]:
        out += _dms(hub).field_definitions.value_problems({**f["definition"], "tag": at}, words)
    limit = fill.MAX_SHEET if f["sheet"] else fill.MAX_FIELD
    if fill._placeholder(words):
        out.append(f"{at}: a placeholder is no answer: leave the field as it is and say why in done")
    if fill.ADDRESS.search(words) or fill.HTML.search(words):
        out.append(f"{at}: leave out web addresses and HTML: write plain words")
    if len(words) > limit:
        out.append(f"{at} is at most {limit} characters")
    return out


def guard_changes(values, ctx, hub=None) -> list[str]:
    """``GUARDS["openteams-sbir-improve"]``: every suggestion is answered, a change is to a field that was offered, and its words fit the field. The agent is told
    of what is wrong once (``nova.fields.ONCE``); what is still wrong when it answers again is left out as the changes are written, and holds nothing up. A
    person who does the step may answer nothing."""
    from nova.fields import ONCE
    ctx, values = ctx or {}, values or {}
    if hub is None or "outcome" in values or (ctx.get("by") or {}).get("kind") != "agent":
        return []
    ideas, fields = offered(hub, str(ctx["run"].get("record") or ""))
    got, bad = changes_of(values.get("changes"))
    said, unread = said_of(values.get("done"))
    problems = []
    if bad:
        problems.append("each line of changes is DOCUMENT | TAG | the field's new words; these do not read: " + "; ".join(bad[:5]))
    if unread:
        problems.append("each line of done is NUMBER | done or left | what was changed, or why not; these do not read: " + "; ".join(unread[:5]))
    seen = set()
    for key, tag, words, _ in got:
        at, f = f"{key} {tag}", fields.get((key, tag))
        if f is None:
            problems.append(f"{at} is not one of the fields you were given to change: leave it as it is")
            continue
        if (key, tag) in seen:
            problems.append(f"{at} is changed more than once: give its new words once")
        seen.add((key, tag))
        problems += misfit(hub, at, f, words)
    missing = [str(s["n"]) for s in ideas if s["n"] not in said]
    if missing:
        problems.append("say of each suggestion in done whether it was done or left; no line for: " + ", ".join(missing))
    for s in ideas:
        if said.get(s["n"], (False,))[0] and not {(s["document"], t) for t in s["fields"]} & seen:
            problems.append(f"suggestion {s['n']} is said to be done, but none of its fields ({', '.join(s['fields'][:6])}) is changed")
    meant = {(s["document"], t) for s in ideas if said.get(s["n"], (False,))[0] for t in s["fields"]}
    problems += [f"{key} {tag} is changed, but no suggestion about it is said to be done" for key, tag in sorted((seen & set(fields)) - meant)] if not missing else []
    return [ONCE + p for p in problems[:20]]


def act_pick(engine, run, step, params, actor):
    """``openteams.sbir-pick-changes``: whether the analyst has something to change: ``{"improve": bool, "summary"}``. Only after the first score of a submission,
    once, when a suggestion is for an agent and an agent here can make it."""
    hub, ref = engine.hub, str(run.get("record") or "")
    got = _dms(hub).scores.assessment_of(hub.records.read(*ref.split("/", 1)) or {})
    if len(got["rounds"]) != 1 or any(s.get("done") for s in got["suggestions"]):
        return {"improve": False, "summary": "The round of changes was made already."}
    if not offered(hub, ref)[0]:
        return {"improve": False, "summary": "No suggestion is one an agent may act on."}
    work = _lb().scores._step(engine, run, IMPROVE)
    if work is None or not engine.agents_that_could(work):
        return {"improve": False, "summary": "No agent here can make the changes, so every suggestion is left for a person."}
    return {"improve": True, "summary": "The analyst agent makes the changes it may."}


def act_save(engine, run, step, params, actor):
    """``openteams.sbir-save-changes``: the unread automation of the edge out of the analyst's step (:data:`UNREAD`). It writes the new words into the fields that were
    offered and that are still an agent's (worked out again now), leaves out words that do not fit their field, and keeps what was done about each suggestion: a suggestion is done only when a field at its place
    was changed, and a field is changed only for a suggestion said to be done. A document that cannot be written is left as it is, and said. ``{"changed": n, "summary"}``."""
    from nova import keep
    from nova.hub import HubError
    hub, ref = engine.hub, str(run.get("record") or "")
    lib, fill = _dms(hub), _lb().fill
    ideas, fields = offered(hub, ref)
    person = str(params.get("by_kind") or "") == "person"
    who = " ".join(str(params.get("agent") or "").split()) or "the analyst agent"
    new: dict[str, dict[str, str]] = {}
    unfit: dict[tuple[str, str], str] = {}
    cited: dict[str, dict[str, list[str]]] = {}
    said, answers = said_of(params.get("done"))[0], {}
    meant = {(s["document"], t) for s in ideas if said.get(s["n"], (False,))[0] for t in s["fields"]}
    for key, tag, words, named in changes_of(params.get("changes"))[0]:
        if (key, tag) not in meant:   # a field of no suggestion it says is done is left as it is
            continue
        f = fields.get((key, tag))
        if f and (wrong := misfit(hub, f"{key} {tag}", f, words)):
            unfit[(f["ref"], tag)] = wrong[0][:300]
        elif f and tag not in new.get(f["ref"], {}):
            new.setdefault(f["ref"], {})[tag] = words
            cited.setdefault(f["ref"], {})[tag] = named
    changed, lost = set(), {}
    for at, values in new.items():
        sources = {} if person else fill._sources(engine, run, cited[at], step, IMPROVE)[0]
        try:
            with hub.db:   # one document that cannot be written holds back no other
                changed |= {(at, t) for t in lib.scores.change_fields(hub, actor, at, values, by=who, source=sources, run_id=run.get("id"))["changed"]}
        except (HubError, ValueError) as exc:
            lost[at] = " ".join(str(exc).split())[:200]
    for s in ideas:
        at = next(iter(fields[(s["document"], t)]["ref"] for t in s["fields"]))
        done, words = said.get(s["n"], (False, ""))
        did = done and any((at, t) in changed for t in s["fields"])
        wrong = next((unfit[(at, t)] for t in s["fields"] if done and (at, t) in unfit), "")
        if did:
            answers[s["n"]] = (True, words or "Changed.")
        elif at in lost:
            answers[s["n"]] = (False, f"Not changed: the document could not be written ({lost[at]}).")
        elif wrong:
            answers[s["n"]] = (False, f"Not changed: the new words do not fit ({wrong}).")
        else:
            answers[s["n"]] = (False, f"Not changed. {words}" if words else f"Not changed. {NOT_SAID}" if not person else f"Not changed. {who} went on without it.")
    lib.scores.set_done(hub, actor, ref, answers, run_id=run.get("id"))
    if not person:
        keep.mark_kept(hub, ref, by=who, outside=True)
    n = sum(1 for done, _ in answers.values() if done)
    return {"changed": len(changed), "summary": f"{n} of {len(answers)} suggestion(s) acted on, {len(changed)} field(s) changed."}


def standin(ctx):
    """``STANDINS["openteams-sbir-improve"]``: the model-free analyst: it adds a sentence to the first field of each suggestion, once a field, and leaves a figure alone."""
    got = (ctx.get("context") or {}).get("provider:openteams-sbir-changes") or {}
    changes, done, seen = [], [], set()
    for s in got.get("suggestions") or []:
        tag = next((t for t in s["fields"] if t not in {"rate", "start"} and (s["document"], t) not in seen), None)
        if tag is None:
            done.append(f"{s['n']} | left | Written without a model (the stand-in): it changes no figure.")
            continue
        seen.add((s["document"], tag))
        changes.append(f"{s['document']} | {tag} | Words put here without a model (the stand-in) for suggestion {s['n']}.")
        done.append(f"{s['n']} | done | Wrote it again.")
    return {"answer": {"changes": changes, "done": done}, "reason": "scripted"}


def reading_standin(ctx):
    return {"text": "I have what the changes need."}


GUARDS = {SKILL: guard_changes}
STANDINS = {SKILL: standin, "research:" + SKILL: reading_standin}
PROVIDERS = {"openteams-sbir-changes": provide_changes}
ACTIONS = {"openteams.sbir-pick-changes": _going_on(act_pick, improve=False), "openteams.sbir-save-changes": _going_on(act_save, changed=0)}

# Literal tables, read with ``ast`` and never run, as in ``sbir_hooks.py``.
ACTION_PARAMS = {
    "openteams.sbir-pick-changes": [],
    "openteams.sbir-save-changes": [
        {"name": "changes", "label": "Changes", "type": "json", "help": "{{<step>.changes}}: document | tag | the field's new words; a field an agent did not fill, or that a person changed since, is left as it is"},
        {"name": "done", "label": "What was done", "type": "json", "help": "{{<step>.done}}: number | done or left | what was changed, or why not, one line for each suggestion"},
        {"name": "agent", "label": "Changed by", "type": "string", "help": "the agent's name, normally {{<step>.by_name}}; the documents' history carries it"},
        {"name": "by_kind", "label": "Changed by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
}
OUTSIDE = {"openteams-sbir-changes": "the suggestions of the reviewer agent and the fields they are about, written by agents that read the web and the agency's words"}
UNREAD = {"openteams.sbir-save-changes": {
    "params": ["changes", "done", "agent", "by_kind", "outside"],
    "words": "writes the analyst agent's changes into a submission's draft documents, once, after the first score: only in fields an agent filled that no person has changed "
             "since, at the places the reviewer agent named, each said in the document's history; what was done about each suggestion is kept beside it"}}
