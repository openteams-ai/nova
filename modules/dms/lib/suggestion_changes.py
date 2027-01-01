"""A package's open suggestions acted on by a workflow (``lib/scores.py`` keeps them): what an agent may change, the new words written over
an agent's own, and the suggestions left as comments in the documents.

* ``provider:dms-changes``: the open suggestions that are for an agent, each with the fields at its place, and those fields as they stand.
* ``dms.save-changes``: the unread automation of the way out of the agent's work: its new words into those fields, and what was done about
  each suggestion, kept on the package.
* ``dms.leave-suggestions``: each suggestion still open as a comment in its document.

What may be changed is decided here and never by the answer, when it is shown and again at the write: a field of a draft document of the
run's own draft package, that an agent filled and no person has changed since (:func:`lib.scores.agent_fields`), not one its template
says a person answers, and not one that signs or certifies in somebody's name. A document that fewer may see than its package is left out
(``package_fields.shared_documents``), and so is one whoever does the work may not open. Having read the words changes nothing: a field
a person has only read is still the agent's, and is marked unread again when it is written."""

import re

from nova import acting, agent_writes, flows, hooks, keep, store, web_access
from nova.hub import HubError

SOURCE = "a document of the package, written by an agent that read words from outside"
SAID = "the reviewer agent's suggestion"
NOT_SAID = "The agent said nothing of it."
MAX_SAID = 600                      # characters said of one suggestion
MAX_FIELD, MAX_SHEET = 4000, 1000   # characters of a field's new words, and of a workbook cell's
DONE = "done"
TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|\u2026)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)


def _draft(hub, doc: dict | None) -> bool:
    return bool(doc) and not agent_writes.not_a_draft(hub, doc) and not doc.get("template") and not lib.left_blank.is_blank(doc)   # noqa: F821


def _waiting(hub, ref: str) -> list[dict]:
    got = lib.scores.assessment_of(lib.scores._package(hub, ref))   # noqa: F821
    return [s for s in got["suggestions"] if s["state"] == "open" and s["who"] == "agent" and s.get("n")]


def offered(hub, ref: str, may) -> tuple[list[dict], dict, int]:
    """``(the open suggestions an agent may act on now, {(document's key, tag): the field}, how many are on documents ``may`` says no
    to)``. A suggestion comes with the tags at its place (``fields``); a field with its document's reference, its title, the words it
    holds, whether it is a workbook's and what its template says of it."""
    scores, pf = lib.scores, lib.package_fields   # noqa: F821
    waiting = _waiting(hub, ref)
    documents = {d["ref"]: d for d in scores.read_package(hub, ref)} if waiting else {}
    out, fields, held, hidden = [], {}, {}, 0
    for s in waiting:
        at = s["document"]
        if at not in documents:
            continue
        if not may(at):
            hidden += 1
            continue
        if at not in held:
            doc = hub.records.read(*at.split("/", 1))
            file = pf.document_file(hub, doc) if _draft(hub, doc) else None
            held[at] = (scores.agent_fields(hub, at, doc), pf.definitions_of_document(hub, doc), file[1] == "xlsx") if file else ({}, {}, False)
        mine, defs, sheet = held[at]
        titles = {f["key"]: f["title"] for f in documents[at]["fields"]}
        tags = [t for t in scores.fields_at(documents[at], s, mine)
                if not (SIGNS.search(t) or SIGNS.search(titles.get(t, ""))) and (pf.definition_of(defs, t) or {}).get("by") != "person"]
        if not tags:
            continue
        key = documents[at]["key"]
        out.append({"n": s["n"], "document": key, "place": s["place"], "about": s["about"], "wrong": s["wrong"], "change": s["change"], "fields": tags})
        for t in tags:
            fields[(key, t)] = {"ref": at, "title": titles.get(t, t), "words": mine[t], "sheet": sheet, "definition": pf.definition_of(defs, t)}
    return out, fields, hidden


def provide_changes(engine, run, step, member) -> dict:
    """``PROVIDERS["dms-changes"]``: the suggestions an agent may act on, each with the tags of its fields, and those fields as they stand."""
    hub, ref = engine.hub, str(run.get("record") or "")
    pf = lib.package_fields   # noqa: F821
    if "/" not in ref or not hub.is_a(ref.split("/", 1)[0], "DocumentPackage") or agent_writes.not_a_draft(hub, lib.scores._package(hub, ref)):   # noqa: F821
        return {"found": False}
    ideas, fields, hidden = offered(hub, ref, lib.scores._opens(hub, member, ref))   # noqa: F821
    said = {"not_shown": f"{hidden} suggestion(s) are on documents you may not open, and are not shown."} if hidden else {}
    if not ideas:
        return {"found": False, **said}
    return {"found": True,
            "suggestions": [{**{k: s[k] for k in ("n", "document", "place", "about", "fields")}, "wrong_as_it_stands": s["wrong"],
                             "change": web_access.framed(SAID, s["change"])} for s in ideas],
            "fields": [{"document": k, "tag": t, "title": f["title"], **(pf.described(f["definition"]) if f["definition"] else {}),
                        "at_most": MAX_SHEET if f["sheet"] else MAX_FIELD, "words": web_access.framed(SOURCE, f["words"])}
                       for (k, t), f in fields.items()], **said}


def _lines(raw) -> list[str]:
    rows = raw if isinstance(raw, list) else str(raw or "").splitlines()
    return [t for t in (str(r or "").strip().lstrip("-*").strip() for r in rows) if t]


def _changes(raw):
    """``DOC-12 | TAG | the field's new words`` lines as ``(document, tag, words on one line, what they cited)``; one that does not read is
    passed over."""
    for text in _lines(raw):
        document, _, rest = text.partition("|")
        tag, sep, value = rest.partition("|")
        tag = tag.strip().strip("`").strip()
        named = list(dict.fromkeys(m.strip() for m in DOC_LINK.findall(value) if m.strip()))
        words = " ".join(DOC_LINK.sub(" ", value).replace("[[", " ").replace("]]", " ").split())
        words = re.sub(r"\s+([.,;:!?])", r"\1", words)
        if sep and TAG.match(tag) and words:
            yield document.strip().strip("[]").upper(), tag, words, named


def _said(raw) -> dict[int, tuple[bool, str]]:
    """``3 | done or left | what was changed, or why not`` lines as ``{3: (done, words)}``."""
    good = {}
    for text in _lines(raw):
        if m := re.fullmatch(r"#?(\d{1,3})\s*\|\s*(done|left)\s*\|\s*(.+)", text, re.I | re.S):
            good[int(m[1])] = (m[2].lower() == DONE, " ".join(m[3].replace("@", "").split())[:MAX_SAID])
    return good


def _misfit(at: str, f: dict, words: str) -> list[str]:
    """Why ``words`` cannot stand in the field ``f`` (as ``at``), as when it was first filled. [] when they can."""
    out = []
    if f["definition"]:
        out += lib.field_definitions.value_problems({**f["definition"], "tag": at}, words)   # noqa: F821
    limit = MAX_SHEET if f["sheet"] else MAX_FIELD
    if PLACEHOLDER.match(words) or PLACEHOLDER_IN.search(words):
        out.append(f"{at}: a placeholder is no answer")
    if ADDRESS.search(words) or HTML.search(words):
        out.append(f"{at}: web addresses and HTML are not written")
    if len(words) > limit:
        out.append(f"{at} is at most {limit} characters")
    return out


def _by_cited(engine, run, heads, cited: dict[str, list[str]]) -> dict[str, list[str]]:
    """Each field's cited documents as the keys of those the quoted work was shown; anything else it named is no source."""
    hub, seen = engine.hub, {}
    for sid in heads:
        for d in engine.sources_shown(run, sid):
            if d.get("ref") and (key := hub.key_of(d["ref"])):
                seen[key.casefold()] = key
    return {tag: list(dict.fromkeys(seen[n.casefold()] for n in named if n.casefold() in seen)) for tag, named in cited.items()}


def act_save_changes(engine, run, step, params, actor):
    """``dms.save-changes``: write the new words into the fields that may be changed (worked out again now), leave out words that do not
    fit their field, and keep what was done about each suggestion: one is done only when a field at its place was changed, and a field is
    changed only for a suggestion said to be done. What an agent answered is marked unread. A person who does the step in its place may
    hand in nothing: every suggestion is then left open. ``{"changed": n, "summary"}``."""
    scores, pf = lib.scores, lib.package_fields   # noqa: F821
    hub = engine.hub
    ref, _ = scores._open_package(hub, run)
    answers, heads = scores._answerers(run, step)
    member = next((m for sid in heads if (m := hub.db.members.get(((run.get("ctx") or {}).get(sid) or {}).get("by") or ""))), None)
    # (who answered is Nova's to say: what the step types of it stands only where Nova knows nobody, and may only make it stricter)
    by = agent_writes.author(engine, run, step, None) or (f"a model acting for {actor.get('name')}" if acting.current() else "")
    who = by or (member or {}).get("name") or " ".join(str(params.get("agent") or "").split()) or "the agent"
    person = not by and (member or {}).get("kind") == "person" and str(params.get("by_kind") or "") != "agent"
    if not person:
        scores._may_go_on(engine, run, ref, heads)
    sources = {} if person else scores.used_by(engine, run, ref, heads)
    for at in dict.fromkeys(s["document"] for s in _waiting(hub, ref)):
        hooks.save_open(hub, at)   # what people have open is a version first, so what they wrote is theirs when it is asked whose the words are
    ideas, fields, _ = offered(hub, ref, scores._opens(hub, member, ref))
    said = _said(params.get("done"))
    meant = {(s["document"], t) for s in ideas if said.get(s["n"], (False,))[0] for t in s["fields"]}
    new: dict[str, dict[str, str]] = {}
    unfit: dict[tuple[str, str], str] = {}
    cited: dict[str, dict[str, list[str]]] = {}
    for key, tag, words, named in _changes(params.get("changes")):
        f = fields.get((key, tag))
        if (key, tag) not in meant or f is None:
            continue
        if wrong := _misfit(f"{key} {tag}", f, words):
            unfit[(f["ref"], tag)] = wrong[0][:300]
        elif tag not in new.get(f["ref"], {}):
            new.setdefault(f["ref"], {})[tag] = words
            cited.setdefault(f["ref"], {})[tag] = named
    changed, lost = set(), {}
    for at, values in new.items():
        if sources and not flows.lets(hub, sources, at, ["file"]):
            lost[at] = "not everybody who may open it may read what was used"
            continue
        source = {} if person else _by_cited(engine, run, heads, cited[at])
        kind, rid = at.split("/", 1)
        try:
            with hub.db:   # one document that cannot be written holds back no other
                had = agent_writes.mark_of(hub.records.read(kind, rid))
                if not person:   # marked before the write, so that nothing the write sets going finds it unmarked
                    agent_writes.mark(hub, at, by=who, step=step.title or "Save the changes", run=run["id"], fields=["file"], words=True)
                got = scores.change_fields(hub, actor, at, values, by=who, source=source, run_id=run.get("id"))["changed"]
                if not person and got:
                    keep.mark_kept(hub, at, by=who, outside=True)
                elif not person:
                    hub.records.mark_unread(kind, rid, had)
                changed |= {(at, t) for t in got}
        except (HubError, ValueError) as exc:
            lost[at] = " ".join(str(exc).split())[:200]
    done = {}
    for s in ideas:
        at = next(iter(fields[(s["document"], t)]["ref"] for t in s["fields"]))
        yes, words = said.get(s["n"], (False, ""))
        wrong = next((unfit[(at, t)] for t in s["fields"] if yes and (at, t) in unfit), "")
        if yes and any((at, t) in changed for t in s["fields"]):
            done[s["n"]] = (True, words or "Changed.")
        elif at in lost:
            done[s["n"]] = (False, f"Not changed: the document could not be written ({lost[at]}).")
        elif wrong:
            done[s["n"]] = (False, f"Not changed: the new words do not fit ({wrong}).")
        else:
            done[s["n"]] = (False, f"Not changed. {words}" if words else f"Not changed. {who} went on without it." if person else f"Not changed. {NOT_SAID}")
    if scores.set_done(hub, actor, ref, done, run_id=run.get("id")) and not person:
        keep.mark_kept(hub, ref, by=who, outside=True)
        agent_writes.mark(hub, ref, by=who, step=step.title or "Save the changes", run=run["id"], fields=[scores.FIELD, *scores.SAID], words=False)
    n = sum(1 for yes, _ in done.values() if yes)
    told = [words for _, words in pf.check_workbooks(hub, sorted({at for at, _ in changed})).values() if words]
    return {"changed": len(changed), "summary": " ".join([f"{n} of {len(done)} suggestion(s) acted on, {len(changed)} field(s) changed.", *told])}


def act_leave_suggestions(engine, run, step, params, actor):
    """``dms.leave-suggestions``: each suggestion still open becomes a comment in its document, by the reviewer's name, at its place, once.
    Only a draft of the run's own draft package takes one. Whatever goes wrong stops nothing. ``{"placed": n, "summary"}``."""
    scores = lib.scores   # noqa: F821
    hub = engine.hub
    try:
        with hub.db:
            ref, pkg = scores._open_package(hub, run)
            got = scores.assessment_of(pkg)
            if not got["rounds"]:
                return {"placed": 0, "summary": "There are no suggestions."}
            waiting = [s for s in got["suggestions"] if s["state"] == "open" and not s.get("commented")]
            for at in dict.fromkeys(s["document"] for s in waiting):
                hooks.save_open(hub, at)
            by = got["rounds"][-1].get("by") or "The reviewer agent"
            left = scores.place_comments(hub, actor, ref, by=by, run_id=run.get("id"), may=lambda at, doc: _draft(hub, doc))
            for at in {s["document"] for s in waiting} - {s["document"] for s in left["unplaced"]}:
                keep.mark_kept(hub, at, by=by, outside=True)
    except store.Transient:
        raise   # (the whole step is run again)
    except Exception as exc:  # noqa: BLE001 - what waits on it is not held up
        return {"placed": 0, "summary": f"The suggestions were not left as comments ({' '.join(str(exc).split())[:200] or type(exc).__name__}). "
                                        f"They are on the package's page."}
    lost = len(left["unplaced"])
    return {"placed": left["placed"], "summary": f"Left {left['placed']} suggestion(s) as comments in the documents."
            + (f" {lost} could not be placed in a file and {'is' if lost == 1 else 'are'} on the package's page alone." if lost else "")}


def _save_said(hub, params: dict) -> str:
    return ("writes an agent's new words again over words an agent wrote in the package's drafts and no person has edited since, and keeps "
            "what was done about each suggestion; nobody has read them then, and each document says so")


def _leave_said(hub, params: dict) -> str:
    return "leaves each open suggestion on the package as a comment in its draft document, once, by the reviewer's name"


ACTIONS = {"dms.save-changes": act_save_changes, "dms.leave-suggestions": act_leave_suggestions}
ACTION_SAID = {"dms.save-changes": _save_said, "dms.leave-suggestions": _leave_said}
PROVIDERS = {"dms-changes": provide_changes}
