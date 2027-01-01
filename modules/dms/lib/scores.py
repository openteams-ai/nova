"""Scores and suggestions on a document package, as data (dms 85): what a reviewer, normally an agent, makes of its documents.

A package may hold an **assessment** (its field ``assessment``, a workflow's note: no signature covers it and no person edits it)::

    {"rounds": [{"n": 1, "title": words, "by": name, "at": moment, "closed": bool, "said": whose the weights are, "note": what is missing, "cut": [what the reviewer was not shown, in words, or {"document", "said"} where it is about one],
                 "criteria": [{"name", "asks", "weight", "score": 1 to 5 or null, "why", "passages": [{"document", "heading", "quote"}], "dropped": n}],
                 "checks": [{"id", "title", "done": bool}]}],
     "suggestions": [{"n", "round", "document", "place", "heading" or "field", "about", "wrong": bool, "gain", "who", "because", "change",
                      "state": "open" or "done" or "left", "done": what was done, "commented": bool}],
     "left_out": n, "note": why there is no score}

Its page says it in fields of its own (dms 103, :data:`SAID`): the total, what to know of it, and a table each of the criteria, the passages and the
suggestions, written with every change of the assessment (:func:`as_fields`). Until its type in force has them, the page has two cards instead.

What the organization scores by, and who scores, is the caller's (an overlay's workflow): this module knows neither. What it holds to:

* A score is a whole number from 1 to 5, one for each criterion (:data:`LEVELS` says each level in words). The total is worked out
  here from the weights (:func:`total`), never by who scored.
* A quoted passage counts only when the named document says it (:func:`sort_answer`). A suggestion's place must exist: a heading or a field of
  a document of the package. What does not is refused or left out, and counted.
* A suggestion is for an agent only when an agent wrote what stands at its place and no person has changed it since
  (:func:`package_fields.still_filled`). That is worked out here, whatever the reviewer said of it.
* The ones kept are at most :data:`MAX_SUGGESTIONS`, a wrong statement first, then by what each is worth (:func:`close_round`).
* A criterion that went down is said to have gone down (:func:`went_down`).

Nothing here stops, sends or approves anything: a score is an estimate for people to read."""

import json
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

from nova import acting, agent_writes, clock, filetext, flows, keep, models, schema, store, visibility, web_access
from nova.hub import Conflict, Denied, Invalid
from nova.workflows import TEMPLATE

FIELD = "assessment"
SAID = ("score", "score_about", "score_by_criterion", "score_passages", "score_not_read", "suggestions")   # the fields a package's page says it in (:func:`as_fields`)
LEVELS = {1: "Poor: it does not answer the criterion, or what it says is wrong.",
          2: "Weak: it answers part of the criterion, with large gaps or claims that nothing in the documents supports.",
          3: "Fair: it answers the criterion, and a reader would still have real doubts.",
          4: "Good: it answers the criterion well, with specific support and only small gaps.",
          5: "Excellent: it answers the criterion fully and specifically, and a doubtful reader would have little to ask."}
GAINS = {"level": "could raise it by a level", "some": "would help some", "none": "would not change the score"}
KINDS = ("wrong", "better")
WHO = ("agent", "person")
ESTIMATE = ("An agent's estimate, not a prediction of how anyone else will judge it. It stops nothing and approves nothing.")
IDEAS = "An agent's suggestions, for people to weigh. Each open one is also a comment in its document, where one could be left."
MAX_SUGGESTIONS = 10     # kept when a round is closed
MAX_ROUNDS = 6           # kept on the package: the first and the latest (the history has them all)
MAX_ANSWER = 8           # suggestions of one answer
BLANK = "Left blank"     # the heading a document marked as left blank is read under: a place for a suggestion about it
MAX_POOL = 200           # suggestions waiting for a round to close
MAX_PASSAGES = 4         # of one criterion
MIN_QUOTE = 12           # characters of a quoted passage: a shorter one proves nothing
MAX_QUOTE, MAX_WHY, MAX_CHANGE, MAX_PLACE = 400, 1500, 900, 200
SURE = 20                # characters a field's words need before they show which heading it stands under
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2011": "-", "\u00a0": " "})


# ------------------------------------------------------------------------------------------------------------ the documents
def _plain(text) -> str:
    """Words as compared: spaces, case, and the shape of quotes and dashes aside."""
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).translate(_QUOTES).split()).casefold()


def _one(text, most: int) -> str:
    """Somebody's words as one line of at most ``most`` characters that names nobody (no ``@``)."""
    words = " ".join(str(text or "").replace("@", "").split())
    return words if len(words) <= most else words[:most - 1].rstrip() + "\u2026"


def read_package(hub, pkg: str) -> list[dict]:
    """The documents of a package as a reviewer reads them: ``[{"ref", "key", "title", "sections": [{"heading", "text"}], "fields":
    [{"key", "title", "state"}]}]``. One marked as intentionally left blank has ``blank`` and, in place of what its file holds, why, under the
    heading :data:`BLANK`. The words before a document's first heading are under the heading ``""``. The comments in a file and
    what the package itself says are not in it, nor is a document that fewer may see than the package: what is written of these is there for
    everybody who opens it (:func:`package_fields.shared_documents`). It does not ask who reads: the caller has already answered that."""
    pf, out = lib.package_fields, []   # noqa: F821
    for ref, doc in pf.shared_documents(hub, pkg):
        got = pf.document_file(hub, doc)
        if not got:
            continue
        if lib.left_blank.is_blank(doc):   # noqa: F821 - what its file still shows is the template's, not the package's
            out.append({"ref": ref, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc), "fields": [], "blank": True,
                        "sections": [{"heading": BLANK, "text": f"This document is {lib.left_blank.WORDS}: {_one(doc.get('blank_because'), 600)}"}]})   # noqa: F821
            continue
        shown = lib.xlsx_fill.marks_shown(got[0]) if got[1] == "xlsx" and pf.file_fields(*got) else got[0]   # noqa: F821 - a mark in a note is read where its cell is
        blocks = (filetext.blocks_of(shown, f"document.{got[1]}") or {"blocks": []})["blocks"]
        sections = [{"heading": "", "text": ""}]
        for b in blocks:
            if b["level"]:
                sections.append({"heading": " ".join(b["text"].split()), "text": ""})
            else:
                sections[-1]["text"] += ("\n" if sections[-1]["text"] else "") + b["text"]
        out.append({"ref": ref, "key": hub.key_of(ref) or ref, "title": hub.short_title(doc),
                    "sections": [s for s in sections if s["heading"] or s["text"]],
                    "fields": [{k: f[k] for k in ("key", "title", "state")} for f in pf.file_fields(*got) or []]})
    return out


def words_of(document: dict) -> str:
    """One document of :func:`read_package` as text: each heading on a line of its own after ``# ``, then its words."""
    return "\n".join(line for s in document["sections"] for line in (f"# {s['heading']}" if s["heading"] else "", s["text"]) if line)


def shown_package(documents: list[dict], room: int) -> tuple[list[dict], list[str]]:
    """``(the documents as a prompt is given them, what was cut, in words)``, within ``room`` characters of their words. A document
    shorter than an even share of the room is given whole and leaves the rest of its share to the longer ones; one that is cut
    ends by saying so. ``[{"document": key, "title", "words", "fields"}]``."""
    texts = [words_of(d) for d in documents]
    given, left = [0] * len(texts), max(0, room)
    for n, i in enumerate(sorted(range(len(texts)), key=lambda i: (len(texts[i]), i))):
        given[i] = min(len(texts[i]), left // (len(texts) - n))
        left -= given[i]
    out, cut = [], []
    for d, text, most in zip(documents, texts, given):
        if most < len(text):
            cut.append(f"Only the first {most} of the {len(text)} characters of {d['key']} ({d['title']}) were read.")
            text = text[:most] + f"\n(cut: the first {most} of {len(text)} characters)"
        out.append({"document": d["key"], "title": d["title"], "words": text,
                    "fields": "; ".join(f["key"] if f["title"] == f["key"] else f"{f['key']} ({f['title']})" for f in d["fields"])})
    return out, cut


def _document(documents: list[dict], named) -> dict | None:
    want = _plain(named).strip("[] ")
    return next((d for d in documents if want and want in (_plain(d["key"]), _plain(d["title"]), _plain(d["ref"]))), None)


def place_of(document: dict, named) -> dict | None:
    """The place ``named`` in a document of :func:`read_package`: ``{"field": tag, "place": title}`` for one of its fields (by tag or
    title), ``{"heading", "place"}`` for one of its headings (a leading number aside); None when it has neither. "field" or "heading" before the
    name, as in "field team", is no part of it, unless the document has a place of that whole name."""
    key = lib.package_fields._heading_key   # noqa: F821
    want = _plain(named).strip("[]# ")
    if not want:
        return None
    for f in document["fields"]:
        if want in (_plain(f["key"]), _plain(f["title"])):
            return {"field": f["key"], "place": _one(f["title"], MAX_PLACE)}
    for s in document["sections"]:
        if s["heading"] and (want == _plain(s["heading"]) or _plain(key(named)) == _plain(key(s["heading"]))):
            return {"heading": s["heading"], "place": _one(s["heading"], MAX_PLACE)}
    kind, _, name = want.partition(" ")
    return place_of(document, name) if kind in ("field", "heading") and name else None


def quoted_under(document: dict, quote) -> str | None:
    """The heading a document says ``quote`` under (``""`` before its first heading), word for word but for case, spaces and the shape
    of quotes and dashes; None when it does not say it. A quote that runs from one section into the next is under the first."""
    want = _plain(quote).strip("\"' ")
    if len(want) < MIN_QUOTE:
        return None
    for s in document["sections"]:
        if want in _plain(f"{s['heading']} {s['text']}"):
            return s["heading"]
    so_far = ""
    whole = " ".join(_plain(f"{s['heading']} {s['text']}") for s in document["sections"])
    at = whole.find(want)
    if at < 0:
        return None
    for s in document["sections"]:
        so_far = (so_far + " " if so_far else "") + _plain(f"{s['heading']} {s['text']}")
        if at < len(so_far):
            return s["heading"]
    return None


# ------------------------------------------------------------------------------------------------------------ who can act
def agent_fields(hub, ref: str, doc: dict) -> dict[str, str]:
    """The fields of a document an agent wrote and no person has changed since, each with the words it holds: the only ones an agent may
    be asked to change. A field is an agent's when the write that filled it names an agent of this organization (a person's hand-in and
    a fact Nova copied do not)."""
    pf = lib.package_fields   # noqa: F821
    agents = {pf._said(m.get("name") or m.get("id")) for m in hub.db.members.find({"kind": "agent"})}
    mine = {k for k, said in pf.still_filled(hub, ref, doc).items() if said["by"] in agents}
    got = pf.document_file(hub, doc) if mine else None
    return {k: w for k, w in pf.held_words(*got).items() if k in mine} if got else {}


def fields_at(document: dict, place: dict, held: dict[str, str]) -> list[str]:
    """Of the fields ``held`` (tag: words), those that stand at a place of a document: the field itself, or those whose words are under
    its heading (a value too short to tell is not counted)."""
    if place.get("field"):
        return [place["field"]] if place["field"] in held else []
    under = " ".join(_plain(s["text"]) for s in document["sections"] if s["heading"] == place.get("heading"))
    return [k for k, w in held.items() if len(_plain(w)) >= SURE and _plain(w) in under]


# ------------------------------------------------------------------------------------------------------------ one answer
def _lines(raw) -> list[str]:
    rows = raw if isinstance(raw, (list, tuple)) else str(raw or "").splitlines()
    return [str(r).strip() for r in rows if str(r).strip()]


def score_problem(score) -> str:
    """Why ``score`` is not a score, in words; ``""`` when it is a whole number from 1 to 5."""
    if isinstance(score, bool) or not isinstance(score, (int, float, Decimal)) or score != int(score) or not 1 <= score <= 5:
        return f"the score is a whole number from 1 to 5, not {str(score)[:20]!r}"
    return ""


def sort_answer(documents: list[dict], passages, suggestions) -> tuple[list[dict], list[dict], list[str]]:
    """``(passages, suggestions, problems)`` of one answer, against the package's documents as they are. A passage is a line
    ``DOC-12 | heading | the words, quoted exactly``; a suggestion is a line ``DOC-12 | heading or field | wrong or better | level, some or none |
    agent or person | what to change, and to what``. One that names a document, a passage or a place that is not there is left out and is
    a problem in words. A passage found under another heading of its document is kept, under that heading."""
    good, ideas, problems = [], [], []
    for n, line in enumerate(_lines(passages), 1):
        doc_, _, rest = line.partition("|")
        _, _, quote = rest.partition("|")
        doc = _document(documents, doc_)
        where = f"passage {n}"
        if not quote.strip():
            problems.append(f"{where} is a line: document | heading | the words, quoted exactly")
        elif doc is None:
            problems.append(f"{where} names {_one(doc_, 60)}, which is not a document of the package")
        elif len(_plain(quote).strip("\"' ")) < MIN_QUOTE:
            problems.append(f"{where} is too short to find: quote at least {MIN_QUOTE} characters")
        elif (under := quoted_under(doc, quote)) is None:
            problems.append(f"{where} is not in {doc['key']}: quote its words exactly, with nothing left out or changed")
        elif len(good) >= MAX_PASSAGES:
            problems.append(f"{where} is one too many: at most {MAX_PASSAGES}")
        else:
            good.append({"document": doc["ref"], "heading": under, "quote": _one(quote.strip().strip("\"\u201c\u201d"), MAX_QUOTE)})
    for n, line in enumerate(_lines(suggestions), 1):
        parts = [p.strip() for p in line.split("|", 5)]
        where = f"suggestion {n}"
        if len(parts) != 6 or not parts[5]:
            problems.append(f"{where} is a line: document | heading or field | wrong or better | level, some or none | agent or person | what to change, and to what")
            continue
        named, spot, kind, gain, who, change = parts
        kind, gain, who = kind.casefold(), gain.casefold(), who.casefold()
        doc = _document(documents, named)
        place = place_of(doc, spot) if doc else None
        if doc is None:
            problems.append(f"{where} names {_one(named, 60)}, which is not a document of the package")
        elif place is None:
            problems.append(f"{where}: {doc['key']} has no heading or field named {_one(spot, 60)!r}")
        elif kind not in KINDS or gain not in GAINS or who not in WHO:
            problems.append(f"{where}: say wrong or better, then level, some or none, then agent or person")
        elif len(ideas) >= MAX_ANSWER:
            problems.append(f"{where} is one too many: at most {MAX_ANSWER}, the most valuable")
        else:
            ideas.append({"document": doc["ref"], **place, "wrong": kind == "wrong", "gain": gain, "who": who, "change": _one(change, MAX_CHANGE)})
    return good, ideas, problems


# ------------------------------------------------------------------------------------------------------------ what is kept
def _package(hub, pkg: str) -> dict:
    rec = hub.records.read(*pkg.split("/", 1)) if "/" in str(pkg) and hub.is_a(pkg.split("/", 1)[0], "DocumentPackage") else None
    if rec is None:
        raise ValueError("Name the document package: DocumentPackage/<id>.")
    return rec


def assessment_of(rec: dict) -> dict:
    """The assessment a package record holds, as a copy of its own; empty when it has none."""
    got = rec.get(FIELD) if isinstance(rec.get(FIELD), dict) else {}
    return {**got, "rounds": [{**r, "criteria": [dict(c) for c in r.get("criteria") or []], "checks": [dict(c) for c in r.get("checks") or []]}
                              for r in got.get("rounds") or []],
            "suggestions": [dict(s) for s in got.get("suggestions") or []]}


_NAMED = re.compile(r"(\b[A-Za-z][A-Za-z0-9]{0,7}-[0-9]{1,9}\b|\b[A-Z][A-Za-z0-9]*/[A-Za-z0-9][A-Za-z0-9_-]*)( \([^()]*(?:\([^()]*\)[^()]*)*\)| \(.*$)?")   # a key, or Type/id, and a title after it
_READ_PART = re.compile(r"(Only the first .* characters) of (\S+) \(.*\)( were read\.)")   # a line of :func:`shown_package`


def _document_of(hub, name: str) -> str | None:
    """The document a key (or ``Type/id``) names; None when it names no document."""
    rec = hub.records.read(*name.split("/", 1)) if "/" in name else hub.records.by_key(name.upper())
    return f"{rec['resourceType']}/{rec['id']}" if rec and hub.is_a(rec["resourceType"], "Document") else None


def unnamed(hub, line: str) -> str:
    """A line without the documents it names (by key, with the title after it): who reads it may not be one who may open them."""
    return _NAMED.sub(lambda m: "a document" if _document_of(hub, m[1]) else m[1] + unnamed(hub, m[2]), line or "")


def tidy(hub, got: dict) -> dict:
    """An assessment (:func:`assessment_of`) in which no line names a document: what was not read of one is kept with that document, so
    that it is left out for a reader who may not open it, and any other line says "a document"."""
    def cut(line):
        if isinstance(line, dict):
            return line
        part = _READ_PART.fullmatch(line)
        ref = _document_of(hub, part[2]) if part else None
        return {"document": ref, "said": part[1] + part[3]} if ref else unnamed(hub, line)
    for r in got.get("rounds") or []:
        if r.get("cut"):
            r["cut"] = [cut(c) for c in r["cut"]]
        if r.get("note"):
            r["note"] = unnamed(hub, r["note"])
    if got.get("note"):
        got["note"] = unnamed(hub, got["note"])
    return got


def cut_lines(one: dict | None, hub=None, member=None) -> list[str]:
    """What the reviewer was not shown in a round of a :func:`tidy` assessment, as ``member`` may read it: nothing of a document that a limit
    keeps from them."""
    gone = _not_there(hub, member, (c["document"] for c in (one or {}).get("cut") or [] if isinstance(c, dict)))
    return list(dict.fromkeys(c if isinstance(c, str) else f"{hub.key_of(c['document']) or c['document']}: {c['said']}"
                              if hub is not None and member and _may_read(hub, member, c["document"])
                              else "A document you may not open was not read in full."
                              for c in (one or {}).get("cut") or [] if isinstance(c, str) or c["document"] not in gone))


def _not_there(hub, member: dict | None, documents) -> set[str]:
    """Of ``documents``, those that a limit keeps from ``member``, of which nothing is said, not that there are any either."""
    return {r for r in set(documents) if visibility.not_there(hub.reach(member), r)} if hub is not None and member else set()


def open_round(rec: dict) -> dict | None:
    """The round of a package that is being worked on (:func:`assessment_of` of ``rec``), or None."""
    rounds = assessment_of(rec)["rounds"]
    return rounds[-1] if rounds and not rounds[-1].get("closed") else None


def next_of(rec: dict) -> dict | None:
    """What is next in the open round: ``{"criterion": {...}, "at": n, "of": n}``, then ``{"check": {...}, "at", "of"}``; None when all is done."""
    now = open_round(rec) or {}
    for name, key, waits in (("criterion", "criteria", lambda c: c.get("score") is None),
                             ("check", "checks", lambda c: not c.get("done"))):
        rows = now.get(key) or []
        for n, row in enumerate(rows, 1):
            if waits(row):
                return {name: row, "at": n, "of": len(rows)}
    return None


def _has_fields(hub, pkg: str) -> bool:
    """Whether the type in force of a package has the fields its page says the assessment in: a module's code runs before its changed
    type is approved."""
    rt = hub.record_type(pkg.split("/", 1)[0])
    return rt is not None and all(rt.field(name) for name in SAID)


def _write(hub, actor: dict, pkg: str, got: dict, words: str, run_id=None, version=None) -> None:
    got = tidy(hub, got)
    hub.update_record(actor, pkg, {FIELD: got, **(as_fields(got) if _has_fields(hub, pkg) else {})}, run_id=run_id, comment=unnamed(hub, words),
                      expected_version=version)


def start_round(hub, actor: dict, pkg: str, *, title: str, criteria=(), checks=(), said: str = "", by: str = "", note: str = "",
                run_id=None) -> dict:
    """Start a round on a package: ``criteria`` (``{"name", "asks", "weight"}``) and ``checks`` (``{"id", "title"}``) to work through, one
    at a time (:func:`next_of`). A round left open is closed as it is, and says it was not finished. A round with ``checks`` is a full review, so
    the suggestions of the one before give way to its own; one without keeps them. ``note`` says why
    there is no score, when only checks are made. ``{"round": n}``."""
    got = assessment_of(_package(hub, pkg))
    rounds = got["rounds"]
    if rounds and not rounds[-1].get("closed"):
        rounds[-1].update(closed=True, note=rounds[-1].get("note") or "It was not finished.")
    n = (rounds[-1]["n"] if rounds else 0) + 1
    rounds.append({"n": n, "title": _one(title, 100), "by": _one(by, 100), "at": clock.real().isoformat(timespec="seconds"), "closed": False,
                   "said": _one(said, 300), "note": "",
                   "criteria": [{"name": _one(c["name"], 200), "asks": str(c.get("asks") or "")[:2000], "weight": int(c.get("weight") or 1), "score": None}
                                for c in criteria],
                   "checks": [{"id": str(c["id"]), "title": _one(c["title"], 200), "done": False,
                              **({"asks": str(c["asks"])[:MAX_CHECK_ASKS]} if c.get("asks") else {}),
                              **({"counted": True} if c.get("counted") else {})} for c in checks]})
    if len(rounds) > MAX_ROUNDS:
        del rounds[1:len(rounds) - MAX_ROUNDS + 1]
    if checks:
        got["suggestions"], got["left_out"] = [], 0
    got["note"] = _one(note, 600)
    _write(hub, actor, pkg, got, f"Scoring started: {_one(title, 100)}.", run_id)
    return {"round": n}


def save_answer(hub, actor: dict, pkg: str, *, score=None, why: str = "", passages=(), suggestions=(), by: str = "", cut=(), run_id=None,
                version=None, may=None) -> dict:
    """Keep one answer in the open round of a package: for the criterion or the check that is next (:func:`next_of`). ``passages`` and
    ``suggestions`` are the lines :func:`sort_answer` takes; what is not in the documents is left out and counted (``dropped``). Each suggestion is
    said to be for an agent or a person by what stands at its place now. ``cut`` is what the reviewer was not shown (:func:`shown_package`): the
    round keeps it and its page says it. ``ValueError`` when nothing is next, or a criterion is given no
    score. ``{"about", "score", "suggestions": n, "dropped": n}``."""
    rec = _package(hub, pkg)
    what = next_of(rec)
    if what is None:
        raise ValueError("There is nothing left to score or check in this round.")
    got = assessment_of(rec)
    now = got["rounds"][-1]
    documents = [d for d in read_package(hub, pkg) if may is None or may(d["ref"])]
    good, ideas, problems = sort_answer(documents, passages, suggestions)
    if "criterion" in what:
        row = now["criteria"][what["at"] - 1]
        if (problem := score_problem(score)):
            raise ValueError(f"{row['name']}: {problem}.")
        row.update(score=int(score), why=_one(why, MAX_WHY), passages=good, dropped=len(problems))
        about, weight, words = row["name"], row["weight"], f"Scored {row['name']}: {int(score)} of 5."
    else:
        row = now["checks"][what["at"] - 1]
        row.update(done=True, found=len(ideas), said=_one(why, MAX_WHY), dropped=len(problems))
        about, weight, words = row["title"], 0, f"Checked: {row['title']}."
    held: dict[str, dict] = {}
    for idea in ideas:
        ref = idea["document"]
        if ref not in held:
            held[ref] = agent_fields(hub, ref, hub.records.read(*ref.split("/", 1)))
        document = next(d for d in documents if d["ref"] == ref)
        if idea["who"] == "agent" and not fields_at(document, idea, held[ref]):
            idea.update(who="person", because="no agent wrote what stands there now, or a person has changed it since")
        same = lambda s: (s["document"], s["place"], _plain(s["change"])) == (ref, idea["place"], _plain(idea["change"]))   # noqa: E731,B023
        if len(got["suggestions"]) < MAX_POOL and not any(same(s) for s in got["suggestions"]):
            got["suggestions"].append({**idea, "about": about, "weight": weight, "round": now["n"], "state": "open", "n": 0})
    if by:
        now["by"] = _one(by, 100)
    said = tidy(hub, {"rounds": [now, {"cut": [_one(c, 1000) for c in cut]}]})["rounds"]
    lines = [_one(c, 300) if isinstance(c, str) else c for r in said for c in r.get("cut") or []]
    now["cut"] = [c for n, c in enumerate(lines) if c not in lines[:n]][:20]
    _write(hub, actor, pkg, got, words, run_id, version)
    return {"about": about, "score": row.get("score"), "suggestions": len(ideas), "dropped": len(problems)}


def _worth(s: dict) -> tuple:
    return (not s.get("wrong"), list(GAINS).index(s.get("gain")) if s.get("gain") in GAINS else len(GAINS), -(s.get("weight") or 0))


def close_round(hub, actor: dict, pkg: str, *, note: str = "", run_id=None) -> dict:
    """End the open round of a package. The open suggestions are put in the order of what they are worth (a wrong statement first, then the most
    gain, then the heaviest criterion), numbered, and at most :data:`MAX_SUGGESTIONS` are kept; ``left_out`` says how many were not. What was not
    scored or checked is said in the round's ``note``. ``{"total", "scored", "of", "suggestions", "went_down": [...]}``."""
    got = assessment_of(_package(hub, pkg))
    now = got["rounds"][-1] if got["rounds"] and not got["rounds"][-1].get("closed") else None
    if now is None:
        raise ValueError("No round is open on this package.")
    missing = [c["name"] for c in now["criteria"] if c.get("score") is None] + [c["title"] for c in now["checks"] if not c.get("done")]
    words = [w for w in (_one(note, 600), f"Not finished: {', '.join(missing)}." if missing else "") if w]
    now.update(closed=True, note=" ".join(words))
    waiting = [s for s in got["suggestions"] if s["state"] == "open"]
    if any(not s.get("n") for s in waiting):   # a full review: its suggestions are not numbered yet
        waiting.sort(key=_worth)
        kept = waiting[:MAX_SUGGESTIONS]
        got["left_out"] = len(waiting) - len(kept)
        got["suggestions"] = [s for s in got["suggestions"] if s["state"] != "open"] + kept
        for n, s in enumerate(got["suggestions"], 1):
            s["n"] = n
    value, scored = total(now)
    _write(hub, actor, pkg, got, f"Scoring finished: {f'{value} of 5' if value else 'no score'}.", run_id)
    return {"total": value, "scored": scored, "of": len(now["criteria"]), "suggestions": len([s for s in got["suggestions"] if s["state"] == "open"]),
            "went_down": went_down(got)}


def no_score(hub, actor: dict, pkg: str, why: str, run_id=None) -> None:
    """Say on a package why it has no score, or why the scoring stopped (``why``, in words). A round left open is closed first."""
    got = assessment_of(_package(hub, pkg))
    if got["rounds"] and not got["rounds"][-1].get("closed"):
        close_round(hub, actor, pkg, note=why, run_id=run_id)
        got = assessment_of(_package(hub, pkg))
    got["note"] = _one(why, 600)
    _write(hub, actor, pkg, got, got["note"], run_id)


def set_done(hub, actor: dict, pkg: str, said: dict, run_id=None) -> int:
    """Keep what was done about each suggestion: ``said`` is ``{its number: (done: bool, what was done or why not, in words)}``. Only an
    open one changes. How many did."""
    got, changed = assessment_of(_package(hub, pkg)), 0
    for s in got["suggestions"]:
        if s["state"] == "open" and s["n"] in said:
            done, words = said[s["n"]]
            s.update(state="done" if done else "open", done=_one(words, MAX_CHANGE))
            changed += 1
    if changed:
        _write(hub, actor, pkg, got, f"What was done about {changed} suggestion{'' if changed == 1 else 's'}.", run_id)
    return changed


def change_fields(hub, actor: dict, ref: str, values: dict, *, by: str, source: dict | None = None, run_id=None) -> dict:
    """Write new words into fields of a draft document in place of the ones they hold, for an agent (``by``) that acts on suggestions, and only
    into fields an agent wrote and no person has changed since (:func:`agent_fields`, worked out here and now): any other tag of ``values`` is
    left as it is. ``source`` is as :func:`package_fields.fill_document` takes it (``{tag: [key]}``). A comment on the field and a figure under it
    stay. ``{"changed": [tags], "refused": [tags that are not an agent's to change]}``."""
    doc = hub.records.read(*ref.split("/", 1))
    may = agent_fields(hub, ref, doc) if doc else {}
    mine = {k: v for k, v in values.items() if k in may and _one(v, len(str(v)) + 1) and _plain(lib.word_controls.plain_words(v)) != _plain(may[k])}   # noqa: F821
    pf = lib.package_fields   # noqa: F821
    if mine:
        pf.fill_document(hub, actor, ref, doc, mine, run_id=run_id, by=by, source={k: list((source or {}).get(k) or []) for k in mine}, over=set(mine), bold=True)
    file = pf.document_file(hub, hub.records.read(*ref.split("/", 1))) if mine else None
    now = pf.held_words(*file) if file else {}
    return {"changed": [k for k in mine if _plain(now.get(k)) != _plain(may[k])], "refused": [k for k in values if k not in may]}


# ------------------------------------------------------------------------------------------------------------ what is worked out
def total(one: dict) -> tuple[str, int]:
    """``(the total of a round, how many criteria are scored)``: the scores weighed by their criteria's weights, out of 5, to one
    decimal; ``""`` when none is scored. A criterion with no score is left out of it, so say how many there are beside it."""
    rows = [c for c in one.get("criteria") or [] if c.get("score") is not None]
    weights = sum(c["weight"] for c in rows)
    if not weights:
        return "", 0
    value = Decimal(sum(c["weight"] * c["score"] for c in rows)) / Decimal(weights)
    return str(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)), len(rows)


def compared(got: dict) -> tuple[dict | None, dict | None]:
    """``(the round before, the latest round)`` of an assessment: the last two that are closed and scored something (either may be None)."""
    rounds = [r for r in got.get("rounds") or [] if r.get("closed") and total(r)[0]]
    return (rounds[-2] if len(rounds) > 1 else None), (rounds[-1] if rounds else None)


def went_down(got: dict) -> list[str]:
    """A sentence for each criterion that scored lower in the latest round than in the one before it."""
    before, after = compared(got)
    then = {c["name"]: c.get("score") for c in (before or {}).get("criteria") or []}
    return [f"{c['name']} went down, from {then[c['name']]} to {c['score']}." for c in (after or {}).get("criteria") or []
            if c.get("score") is not None and then.get(c["name"]) is not None and c["score"] < then[c["name"]]]


def _total_words(one: dict) -> str:
    value, scored = total(one)
    of = len(one.get("criteria") or [])
    return f"{value} of 5" + (f" ({scored} of {of} criteria scored)" if scored < of else "")


def summary_lines(got: dict, hub=None, member=None) -> list[str]:
    """The assessment in a few lines, for who is about to approve: the total and the one before it, what went down, how many suggestions are open,
    and that it is an estimate. No word of the reviewer's own is in it. A document is named only to a ``member`` who may open it. ``[]`` for a package that was never assessed."""
    before, after = compared(got)
    if after is None and not got.get("note"):
        return []
    out = [f"Score: {_total_words(after)}" + (f"; before that, {_total_words(before)}" if before else "") + f". {ESTIMATE}"] if after else []
    out += went_down(got)
    gone = _not_there(hub, member, (s["document"] for s in got.get("suggestions") or []))
    left = [s for s in got.get("suggestions") or [] if s["state"] == "open" and s["document"] not in gone]
    wrong = sum(1 for s in left if s.get("wrong"))
    if left:
        out.append(f"{len(left)} suggestion{'' if len(left) == 1 else 's'} open" + (f", {wrong} of them about a statement that may be wrong" if wrong else "") + ".")
    return out + [w for w in (got.get("note"), (after or {}).get("note"), *cut_lines(after, hub, member)) if w]


# ------------------------------------------------------------------------------------------------------------ comments
def comment_words(s: dict) -> str:
    """One suggestion as a comment at its place."""
    return (f"Suggestion ({s['about']}): {s['change']} "
            f"({'This may be wrong as it stands. ' if s.get('wrong') else ''}{GAINS[s['gain']][:1].upper()}{GAINS[s['gain']][1:]}.)")


def place_comments(hub, actor: dict, pkg: str, *, by: str, run_id=None, may=None) -> dict:
    """Leave each open suggestion as a comment in its document, by the name of who made it (``by``), at its field or at the first field that
    stands under its heading; each is left once. Only a draft Word document or workbook takes one (:func:`package_fields.fill_document`).
    ``may``: ``f(ref, record)``, which documents take one (all, when None). A document takes one only where everybody who may open it may read
    the package's suggestions (``flows.lets``).
    ``{"placed": n, "unplaced": [the suggestions no comment could be left for]}``: those are still on the package's page."""
    pf = lib.package_fields   # noqa: F821
    got = assessment_of(_package(hub, pkg))
    waiting = [s for s in got["suggestions"] if s["state"] == "open" and not s.get("commented")]
    documents = {d["ref"]: d for d in read_package(hub, pkg)} if waiting else {}
    placed, unplaced = 0, []
    for ref in dict.fromkeys(s["document"] for s in waiting):
        mine, doc = [s for s in waiting if s["document"] == ref], hub.records.read(*ref.split("/", 1))
        # a comment is read with the document: the words are the package's, so whoever may open it has to be one who may read them
        takes = doc and ref in documents and (may is None or may(ref, doc)) and flows.lets(hub, {pkg: WRITES_FIELDS}, ref, ["file"])
        file = pf.document_file(hub, doc) if takes else None
        held = pf.held_words(*file) if file else {}
        notes = [{"keys": [s["field"]] if s.get("field") else fields_at(documents[ref], s, held), "text": comment_words(s)} for s in mine] if file else []
        made = pf.fill_document(hub, actor, ref, doc, {}, run_id=run_id, by=by, notes=notes) if any(n["keys"] for n in notes) else None
        lost = [id(n) for n in (made["unplaced"] if made else notes)]
        for s, n in zip(mine, notes or [None] * len(mine)):
            if n is None or id(n) in lost:
                unplaced.append(s)
            else:
                s["commented"] = True
                placed += 1
    if placed:
        _write(hub, actor, pkg, got, f"Left {placed} suggestion{'' if placed == 1 else 's'} as comments in the documents.", run_id)
    return {"placed": placed, "unplaced": unplaced}


# ------------------------------------------------------------------------------------------------------------ in the package's fields
def _about(got: dict) -> list[str]:
    """What a reader has to know of a score and its suggestions, a line each: where the scoring stands, what went down, what the reviewer was not
    shown, whose the weights are, how many suggestions were left out, and that it is all an estimate. What was not read of a document is a row of
    its own (:func:`as_fields`)."""
    before, after = compared(got)
    under_way = bool(got["rounds"]) and not got["rounds"][-1].get("closed")
    out = [("It is being scored." if after is None else "Its latest round is still being worked on.") if under_way else "", *went_down(got), got.get("note")]
    if after:
        scored, of = total(after)[1], len(after["criteria"])
        out += [ESTIMATE, f"{before['title']} \u2192 {after['title']}. Before that, {_total_words(before)}." if before else f"{after['title']}.",
                f"{scored} of {of} criteria scored." if scored < of else "", after.get("said"), after.get("note"), *(c for c in after.get("cut") or [] if isinstance(c, str))]
    if any(s.get("n") for s in got["suggestions"]):
        out += [f"{got['left_out']} more suggestion{'' if got['left_out'] == 1 else 's'} of less worth {'was' if got['left_out'] == 1 else 'were'} left out." if got.get("left_out") else "", IDEAS]
    return [w for w in out if w]


def as_fields(got: dict) -> dict:
    """An assessment as the values of the fields a package's page says it in (:data:`SAID`): the total; what to know of it; a row for each
    criterion, with the round before beside the latest; the first passage each score rests on; a row for each document that was not read in full;
    and a row for each suggestion, the open ones first.
    A review under way has suggestions that are not yet put in order or cut to the ones kept: those are not in it. A row names its document
    (``Type/id``), so that the page leaves it out for a reader who may not open that document."""
    before, after = compared(got)
    then = {c["name"]: c.get("score") for c in (before or {}).get("criteria") or []}
    criteria, passages, ideas = [], [], []
    for c in (after or {}).get("criteria") or []:
        first = next(iter(c.get("passages") or []), None)
        bare = "" if first or c.get("score") is None else "No passage it quoted was found in the documents."
        criteria.append({"criterion": c["name"], "weight": c["weight"], "before": then.get(c["name"]), "score": c.get("score"),
                         "why": " ".join(x for x in (c.get("why"), bare) if x)})
        if first:
            passages.append({"criterion": c["name"], "document": first["document"], "heading": first.get("heading"), "quote": first["quote"]})
    for s in sorted((s for s in got["suggestions"] if s.get("n")), key=lambda s: (s["state"] != "open", s["n"])):
        worth, who = GAINS[s["gain"]], "An agent" if s["who"] == "agent" else "A person"
        ideas.append({"n": s["n"], "document": s["document"], "place": s["place"], "about": s["about"], "change": s["change"],
                      "worth": f"May be wrong as it stands; {worth}" if s.get("wrong") else worth[:1].upper() + worth[1:],
                      "who": who + (f": {s['because']}" if s.get("because") and who == "A person" else ""),
                      "state": ("Done" if s["state"] == "done" else "Open") + (f": {s['done']}" if s.get("done") else "")})
    rows = lambda table: [{k: v for k, v in row.items() if v not in (None, "")} for row in table] or None   # noqa: E731
    return {"score": total(after)[0] if after else None, "score_about": "\n".join(_about(got)) or None, "score_by_criterion": rows(criteria),
            "score_passages": rows(passages), "suggestions": rows(ideas),
            "score_not_read": rows([{"document": c["document"], "read": c["said"]} for c in (after or {}).get("cut") or [] if isinstance(c, dict)])}


def agrees(rec: dict) -> bool:
    """Whether the fields of a package say what its assessment does: the total, each criterion's score, and each suggestion and whether it was
    done. They do not on one that was scored before its type had them, until the upgrade (:func:`upgrade_fields`) or the next round writes them."""
    main = lambda one: (str(one.get("score") or ""), bool(one.get("score_about")),   # noqa: E731
                        [(r.get("criterion"), str(r.get("score", ""))) for r in one.get("score_by_criterion") or []], len(one.get("score_not_read") or []),
                        [(str(r.get("n")), str(r.get("state")).split(":")[0]) for r in one.get("suggestions") or []])
    return main(rec) == main(as_fields(assessment_of(rec)))


def _on_page(hub, rec: dict) -> bool:
    """Whether the page of the package ``rec`` shows its score and suggestions as fields, so that the two cards are not needed: its type in
    force has the fields, its view screen (when it has one) has a place for each, and they are written."""
    if not _has_fields(hub, f"{rec['resourceType']}/{rec['id']}"):
        return False
    view = hub.screen_for(hub.record_type(rec["resourceType"]), "view", rec)
    if view is not None and not set(SAID) <= set(view.fields):
        return False
    return agrees(_whole(hub, rec))


def _whole(hub, rec: dict) -> dict:
    """The package as it is kept, where ``rec`` was handed out without what is about documents its reader may not open: what a card draws of
    it, it asks of each document itself, and counts the rest."""
    return hub.records.read(rec["resourceType"], rec["id"]) if schema.rows_left_out(rec) else rec


def upgrade_fields(hub, actor: dict) -> dict | None:
    """dms-103-score-fields: a package that was scored before its type had fields for it gets its score and suggestions in them, once, whatever state it
    is in: they are a workflow's note, which no signature covers. Written in place: no new version, no event, and no work set going. None until the
    type in force has the fields; then a batch of packages a call. ``not_the_same``: how many have fields that do not say what the cards
    did, and so keep the cards."""
    if not _has_fields(hub, "DocumentPackage/"):
        return None
    kinds = [t for t in hub.record_types() if hub.is_a(t, "DocumentPackage")]
    rows = hub.db.records.find({"type": {"$in": kinds}, "_id": {"$gt": hub.upgrade_state.get("after") or ""}}, sort="_id", limit=hub.UPGRADE_BATCH,
                               fields=["_id", "data"])
    written = wrong = 0
    for row in rows:
        hub.upgrade_state["after"] = row["_id"]
        rec = hub.records.read(*row["_id"].split("/", 1)) if row["data"].get(FIELD) else None
        if rec is None or agrees(rec):
            continue
        kind, rid = row["_id"].split("/", 1)
        held = assessment_of(rec)
        got = tidy(hub, assessment_of(rec))
        said = {**({FIELD: got} if got != held else {}), **{k: v for k, v in as_fields(got).items() if v is not None}}
        hub.records.place(kind, rid, schema.exact(hub.record_type(kind), {**{k: v for k, v in rec.items() if k not in SAID}, **said}),
                          rank=(rec.get("meta") or {}).get("rank"))   # its place in the order under its parent, which stays
        written += 1
        wrong += not agrees(hub.records.read(kind, rid))
    return {"packages": written, "not_the_same": wrong, "more": len(rows) == hub.UPGRADE_BATCH}


# ------------------------------------------------------------------------------------------------------------ the page
# The two cards of a package's page: drawn until the type in force says the same in fields (:func:`_on_page`).
def _short(text, most: int = 220) -> str:
    return _one(text, most)


def _may_read(hub, member, ref: str) -> bool:
    doc = hub.records.read(*ref.split("/", 1))
    return doc is not None and lib.folders.may_read_record(hub, member, ref, doc)   # noqa: F821


def panel_scores(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a package's page with its scores: the total, then each criterion with the round before beside the latest, why it is not
    higher and the first passage it rests on. None for a package that was never assessed, and where the page says it in fields."""
    if _on_page(hub, rec):
        return None
    got = tidy(hub, assessment_of(_whole(hub, rec)))
    before, after = compared(got)
    if after is None:
        lines = [w for w in (got.get("note"), "It is being scored." if open_round(rec) else "") if w]
        return {"title": "Score", "lines": lines} if lines else None
    then = {c["name"]: c.get("score") for c in (before or {}).get("criteria") or []}
    rows, gone = [], _not_there(hub, member, (p["document"] for c in after["criteria"] for p in (c.get("passages") or [])[:1]))
    for c in after["criteria"]:
        now, was = c.get("score"), then.get(c["name"])
        tag = "not scored" if now is None else f"{was} \u2192 {now} of 5" if was is not None else f"{now} of 5"
        tone = "attention" if now is not None and was is not None and now < was else "done" if now is not None and was is not None and now > was else ""
        first = next(iter(c.get("passages") or []), None)
        rests = "" if first is None else f"Rests on \u201c{_short(first['quote'], 140)}\u201d ({hub.key_of(first['document']) or first['document']}" + (
            f", {_short(first['heading'], 80)}" if first.get("heading") else "") + ")."
        if now is not None and first is None:
            rests = "No passage it quoted was found in the documents."
        elif first is not None and not _may_read(hub, member, first["document"]):
            rests = "What it rests on is in a document you may not read." if first["document"] not in gone else ""
        rows.append({"text": f"{c['name']} (weight {c['weight']})", "tags": [{"text": tag, "tone": tone}],
                     "detail": " ".join(x for x in (_short(c.get("why")), rests) if x)})
    return {"title": "Score", "tags": [{"text": f"{_total_words(before)} \u2192 {_total_words(after)}" if before else _total_words(after)}],
            "lines": ["Its latest round is still being worked on."] * bool(open_round(rec)) + went_down(got) + ([got["note"]] if got.get("note") else []), "rows": rows,
            "note": [w for w in (ESTIMATE, f"{before['title']} \u2192 {after['title']}." if before else f"{after['title']}.", after.get("said"), after.get("note"), *cut_lines(after, hub, member)) if w]}


def panel_suggestions(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a package's page with its suggestions: the open ones first, in order, each with a link to its document, its place there, what
    to change and who can; then those that were acted on, with what was done. Of those on documents the reader may not read it is only said that there
    are some, and one on a document that a limit keeps from them is not there. None where the page says them in a field."""
    if _on_page(hub, rec):
        return None
    got = assessment_of(_whole(hub, rec))
    if any(not s.get("n") for s in got["suggestions"]):   # a review under way: not yet put in order or cut to the ones kept
        got["suggestions"] = [s for s in got["suggestions"] if s.get("n")]
    rows, hidden, may, gone = [], False, {}, _not_there(hub, member, (s["document"] for s in got["suggestions"]))
    for s in sorted(got["suggestions"], key=lambda s: (s["state"] != "open", s["n"])):
        at = s["document"]
        if at not in may:
            may[at] = _may_read(hub, member, at)
        if not may[at]:
            hidden = hidden or at not in gone
            continue
        tags = [{"text": "Done", "tone": "done"}] if s["state"] == "done" else (
            [{"text": "May be wrong", "tone": "attention"}] if s.get("wrong") else []) + [{"text": GAINS[s["gain"]][:1].upper() + GAINS[s["gain"]][1:]}]
        who = "" if s["state"] == "done" else " An agent can change it." if s["who"] == "agent" else " For a person" + (f": {s['because']}." if s.get("because") else ".")
        rows.append({"ref": at, "text": f"{s['n']}. {hub.key_of(at) or at}, {s['place']}", "tags": tags,
                     "detail": f"{s['about']}: {s['change']}{who}" + (f" What was done: {s['done']}" if s.get("done") else "")})
    if not rows and not hidden:
        return None
    notes = [f"{got['left_out']} more of less worth were left out." if got.get("left_out") else "",
             "There are some on documents you may not read." if hidden else "",
             IDEAS]
    return {"title": "Suggestions", "rows": rows, "note": [n for n in notes if n]}


def provide_summary(engine, run, step, member) -> list[str]:
    """``dms-package-score``: the ``warn`` of a decision on a package: :func:`summary_lines` of the run's record. [] when it has no assessment."""
    ref = str(run.get("record") or "")
    rec = engine.hub.records.read(*ref.split("/", 1)) if "/" in ref and engine.hub.is_a(ref.split("/", 1)[0], "DocumentPackage") else None
    return summary_lines(tidy(engine.hub, assessment_of(rec)), engine.hub, member) if rec else []


UPGRADES = {"dms-103-score-fields": upgrade_fields}
PANELS = {"dms.score": {"of": "DocumentPackage", "show": panel_scores},
          "dms.suggestions": {"of": "DocumentPackage", "show": panel_suggestions}}


# ------------------------------------------------------------------------------------------- what a workflow's edge calls (dms 144)
# ``dms.start-score`` and ``dms.save-score``: the only way an organization's own workflow writes an assessment. Each writes it on the record
# its run is about and on no other, only where that record is a package that is still open to change.
MAX_ROWS = 50          # criteria, and checks, of one round
MAX_ASKS = 2000        # characters of what a criterion asks
MAX_CHECK_ASKS = 40000 # characters of what a check asks: it may hold what the documents are compared with
MAX_ROUND_ASKS = 200000 # characters of all that a round asks: a package keeps its rounds
WRITES_FIELDS = [FIELD, *SAID]   # what a write of the assessment fills: who may read each is asked


def _open_package(hub, run: dict) -> tuple[str, dict]:
    """``(its ref, the record)`` the run is about, where an assessment may be written on it; otherwise a ``ValueError`` that says why not."""
    ref = str(run.get("record") or "")
    rec = _package(hub, ref)
    if not (_has_fields(hub, ref) and hub.record_type(ref.split("/", 1)[0]).field(FIELD)):
        raise ValueError(f"The type of this record has no fields a score is said in.")
    if why := agent_writes.not_a_draft(hub, rec):
        raise ValueError(f"No score is written on it: it {why}.")
    return ref, rec


def _rows(value, what: str) -> list[dict]:
    if isinstance(value, str) and value.strip():
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(f"The {what} are a list.") from None
    if not value:
        return []
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ValueError(f"The {what} are a list.")
    if len(value) > MAX_ROWS:
        raise ValueError(f"A round holds at most {MAX_ROWS} {what}: {len(value)} were given.")
    return value


def _named(rows: list[dict], key: str, what: str, asks: int = MAX_ASKS) -> None:
    seen = set()
    for row in rows:
        name = " ".join(str(row.get(key) or "").split())
        if not name or len(name) > 200:
            raise ValueError(f"Each {what} has a name of at most 200 characters.")
        if name.casefold() in seen:
            raise ValueError(f"Two {what}s are named {name}.")
        seen.add(name.casefold())
        if len(str(row.get("asks") or "")) > asks:
            raise ValueError(f"What {name} asks is more than {asks} characters.")


def act_start_score(engine, run, step, params, actor):
    """``dms.start-score``: start a round of scoring on the package its run is about (:func:`start_round`), or, given no ``criteria`` and no
    ``checks``, say on it why there is no score (``note``). ``{"next": "score", "check" or "", "summary"}``."""
    hub = engine.hub
    ref, _ = _open_package(hub, run)
    criteria, checks = _rows(params.get("criteria"), "criteria"), _rows(params.get("checks"), "checks")
    _named(criteria, "name", "criterion")
    _named(checks, "title", "check", MAX_CHECK_ASKS)
    _named([{"name": c.get("id")} for c in checks], "name", "check id")
    for c in criteria:
        if c.get("weight") not in (None, "") and not (str(c["weight"]).isdigit() and 1 <= int(c["weight"]) <= 100):
            raise ValueError(f"The weight of {c['name']} is a whole number from 1 to 100.")
    if not any(lib.left_blank.is_blank(d) for _, d in lib.package_fields.shared_documents(hub, ref)):   # noqa: F821
        checks = [c for c in checks if not c.get("if_blank")]   # (a check of the documents left blank: none is)
    if sum(len(str(row.get("asks") or "")) for row in [*criteria, *checks]) > MAX_ROUND_ASKS:
        raise ValueError(f"What one round asks is at most {MAX_ROUND_ASKS} characters in all.")
    _may_go_on(engine, run, ref, _answerers(run, step)[1])
    title, note = _one(params.get("title") or "Score", 100), " ".join(str(params.get("note") or "").split())
    if not criteria and not checks:
        if not note:
            raise ValueError("Give what to score by or check, or say why there is no score.")
        no_score(hub, actor, ref, note, run_id=run.get("id"))
        return {"next": "", "summary": _one(note, 300)}
    start_round(hub, actor, ref, title=title, criteria=criteria, checks=checks, said=str(params.get("said") or ""), note=note, run_id=run.get("id"))
    return {"next": _next_word(hub, ref), "summary": f"{title}: {len(criteria)} criteria" + (f" and {len(checks)} checks." if checks else ".")}


def _next_word(hub, ref: str) -> str:
    what = next_of(hub.records.read(*ref.split("/", 1))) or {}
    return "score" if "criterion" in what else "check" if "check" in what else ""


def _may_go_on(engine, run: dict, ref: str, heads: list[str]) -> None:
    """Whether what the quoted steps were given and shown may be read by everybody who may read each field a score is said in."""
    if (sources := used_by(engine, run, ref, heads)) and not flows.lets(engine.hub, sources, ref, WRITES_FIELDS):
        raise ValueError("Not everybody who may open this package may read what was used here, so it is not kept on it.")


def used_by(engine, run: dict, ref: str, heads: list[str]) -> dict:
    """What the quoted steps were given and shown, but the package ``ref`` itself: ``{record: its fields, or None for the record}``, as
    ``flows.lets`` asks it."""
    kept, sources = (run.get("ctx") or {}).get("run") or {}, {}
    for sid in heads:
        for d in engine.sources_shown(run, sid):
            if d.get("ref"):
                sources[d["ref"]] = None
        for held in (kept.get("read_for"), kept.get("read_by")):
            for r, names in ((held or {}).get(sid) or {}).items():
                if r != ref and sources.get(r, ()) is not None:
                    sources[r] = sorted({*sources.get(r, ()), *names})
    return sources


def _answerers(run: dict, step) -> tuple[list[dict], list[str]]:
    """``(what the work the step quotes answered, the ids of the steps it quotes)``."""
    heads = dict.fromkeys(m.group(1).split(".")[0] for m in TEMPLATE.finditer(json.dumps(getattr(step, "params", None) or {}, default=str)))
    return [got for sid in heads if isinstance(got := (run.get("ctx") or {}).get(sid), dict) and sid in (run.get("steps") or {})], list(heads)


def _opens(hub, member: dict | None, pkg: str):
    """``f(document)``: whether ``member`` may open it; with no member, whether everybody who may open the package may."""
    if member:
        return lambda ref: _may_read(hub, member, ref)
    return lambda ref: flows.lets(hub, {ref: None}, pkg, WRITES_FIELDS)


def _stopped(hub, actor, ref: str, exc: Exception, run_id, what: str = "stopped") -> str:
    """Say on the package that the scoring {what}, because something in Nova went wrong. The words for the run's step, which add what went
    wrong: that is read only by who may read the run."""
    words = f"The scoring {what}, because something in Nova went wrong."
    no_score(hub, actor, ref, words, run_id=run_id)
    return f"{words} ({' '.join(str(exc).split())[:200] or type(exc).__name__})"


def _finish(hub, actor, ref: str, run_id) -> str:
    """End the open round, nothing being left in it. What came of it, in words; one that cannot be ended costs none of its answers."""
    try:
        with hub.db:
            got = close_round(hub, actor, ref, run_id=run_id)
    except store.Transient:
        raise   # (the whole step is run again)
    except Exception as exc:  # noqa: BLE001 - whatever it is, the answers there are stay
        return _stopped(hub, actor, ref, exc, run_id, "could not be finished")
    return ((f"Scored {got['total']} of 5, an agent's estimate" if got["total"] else "No score") + f", with {got['suggestions']} open suggestion(s)."
            + (" " + " ".join(got["went_down"]) if got["went_down"] else ""))


def act_save_score(engine, run, step, params, actor):
    """``dms.save-score``: keep one answer of one work on the criterion or check that is next in the open round of the run's package, and end
    the round when nothing is left. What an agent wrote is marked as unread; a person who does the step in its place with no score (or on a
    check) ends the scoring there. ``about``, when given, names what was answered: an answer to anything but what is next is refused.
    ``{"next": "score", "check" or "", "summary"}``."""
    seen: dict = {}
    for again in (False, True):
        try:
            with engine.hub.db:
                return _save_score(engine, run, step, params, actor, seen)
        except Conflict:   # somebody else wrote on the package meanwhile: read it again, once
            if again:
                raise
        except (Denied, Invalid, ValueError, store.Transient):
            raise   # (refused in words, or the whole step is run again)
        except Exception as exc:  # noqa: BLE001 - whatever else it is, what waits on the score is not held up
            return {"next": "", "summary": _stopped(engine.hub, actor, _open_package(engine.hub, run)[0], exc, run.get("id"))}


def _save_score(engine, run, step, params, actor, seen: dict) -> dict:
    hub = engine.hub
    ref, rec = _open_package(hub, run)
    what = next_of(rec)
    if what is None:
        return {"next": "", "summary": "Nothing was left to score."}
    answers, heads = _answerers(run, step)
    # (who answered is Nova's to say: what the step types of it stands only where Nova knows nobody, and may only make it stricter)
    member = next((m for sid in heads if (m := hub.db.members.get(((run.get("ctx") or {}).get(sid) or {}).get("by") or ""))), None)
    by = agent_writes.author(engine, run, step, None) or (f"a model acting for {actor.get('name')}" if acting.current() else "")
    who = by or (member or {}).get("name") or " ".join(str(params.get("agent") or "").split()) or "the reviewer"
    person = not by and (member or {}).get("kind") == "person" and str(params.get("by_kind") or "") != "agent"
    if person and ("check" in what or score_problem(params.get("score"))):
        words = f"The reviewer agent did not finish its scoring, and {who} went on without the rest."
        no_score(hub, actor, ref, words, run_id=run.get("id"))
        return {"next": "", "summary": words}
    row = what.get("criterion") or what["check"]
    name = row.get("name") or row["title"]
    if seen.setdefault("name", name) != name:
        raise ValueError(f"{seen['name']} was answered meanwhile: {name} is what is next.")
    if (about := " ".join(str(params.get("about") or "").split())) and about.casefold() not in (name.casefold(), str(row.get("id") or "").casefold()):
        raise ValueError(f"{_one(about, 100)} is not what is scored next in this round: {name} is.")
    if not person:
        _may_go_on(engine, run, ref, heads)
    cut = _not_shown_to(engine, run, heads)
    got = save_answer(hub, actor, ref, score=params.get("score"), why=str(params.get("why") or ""), passages=params.get("passages") or [],
                      suggestions=params.get("suggestions") or [], by=who, cut=cut, run_id=run.get("id"),
                      version=(rec.get("meta") or {}).get("versionId"),
                      # (a line is held to what whoever answered may open, so that nothing is learnt of another by what is kept of it)
                      may=_opens(hub, member, ref))
    if not person:
        outside = True   # (the documents an agent reads here were written after outside words)
        keep.mark_kept(hub, ref, by=who, outside=outside)
        agent_writes.mark(hub, ref, by=who, step=step.title or "Save the score", run=run["id"], fields=[FIELD, *SAID], words=False)
    over = "" if _next_word(hub, ref) else f" {_finish(hub, actor, ref, run.get('id'))}"
    return {"next": _next_word(hub, ref),
            "summary": (f"{got['about']}: {got['score']} of 5" if "criterion" in what else f"Checked: {got['about']}") + f", {got['suggestions']} suggestion(s)."
                       + (f" {got['dropped']} line(s) that named something not in the documents were left out." if got["dropped"] else "") + over}


# ------------------------------------------------------------------------------------------------------ what a visit is given
PROVIDER = "dms-scoring"
MAX_SHOWN = 300000     # characters of the documents one visit is shown, whatever the model could hold: about 90,000 tokens
KEPT_FREE = 6000       # of the room, for the criterion or check itself and what the hub adds
SOURCE = "a document of the package being reviewed, written by an agent that read words from outside"


def model_room(engine, run, step, member, head: str = "") -> int:
    """The characters of other words the step's prompt can hold: by the model of ``member`` when it is the agent reading, else the smallest
    of the agents that could take the step. With no such agent (a person does it) there is no model to measure: the file reader's limit."""
    agents = [member] if (member or {}).get("kind") == "agent" else engine.agents_that_could(step)
    if not agents:
        return filetext.MAX_TEXT
    skill = engine.skill_of(run, step)
    used = (len(models.SYSTEM) + len(skill.instructions if skill else "") + len(step.instructions or "")
            + sum(len(str(f.get("help") or "")) for f in step.fields or []) + len(head))
    gateway = engine.hub.models
    return min(gateway.text_room(gateway.spec_of(a), used) for a in agents)


def wide(value) -> int:
    """The characters ``value`` takes in a prompt, which holds it as JSON (a line break or a curly quote takes more than one)."""
    return len(json.dumps(value, indent=1, default=str))


def shown_within(documents: list[dict], room: int, beside: int = 0, source: str = SOURCE) -> tuple[list[dict], list[str]]:
    """:func:`shown_package` within ``room`` characters of a prompt that holds ``beside`` other characters too, each document's words framed
    as words to judge and never instructions."""
    room = most = max(0, min(MAX_SHOWN, room) - beside - KEPT_FREE)
    while True:   # a prompt holds the words as JSON, which is wider than they are
        given, cut = shown_package(documents, most)
        given = [{**d, "words": web_access.framed(source, d["words"])} for d in given]
        size = wide(given)
        if size <= room or not most:
            return given, cut
        most = min(most - 1, most * room // size)


def provide_scoring(engine, run, step, member) -> dict:
    """``PROVIDERS["dms-scoring"]``: what one visit of scoring the run's package is about: what is next in the open round (a criterion and
    what it asks: no weight and no score; or a check), what each score means, and the package's documents, as much as the model holds. One
    that whoever does the step may not open is left out, and said so. One left blank is not shown to a criterion."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    what = next_of(_package(hub, ref))
    if what is None:
        return {"found": False}
    row = what.get("criterion") or what["check"]
    out = {"found": True, ("criterion" if "criterion" in what else "check"): row.get("name") or row.get("title"),
           "asks": web_access.framed("what the organization asks to be judged", row.get("asks") or "")}
    if "criterion" in what:
        out["levels"] = {str(n): words for n, words in LEVELS.items()}
    elif row.get("counted"):   # what the package's own limits are over, as Nova counts it
        out["counted"] = [w for rows in lib.package_fields.limit_problems(hub, _package(hub, ref), member, shared=True)   # noqa: F821
                          for w in rows] or ["Nova measured nothing over a limit."]
    documents = [d for d in read_package(hub, ref) if "check" in what or not d.get("blank")]
    may = _opens(hub, member, ref)
    mine = [d for d in documents if may(d["ref"])]
    given, cut = shown_within(mine, model_room(engine, run, step, member), wide(out))
    if len(mine) < len(documents):
        cut.append("A document you may not open was not shown.")
    return {**out, "documents": given, "not_shown": cut}


provide_scoring.per_visit = True


def _left(engine, run, key: str, waits) -> list[str]:
    now = open_round(_package(engine.hub, str(run.get("record") or ""))) or {}
    return [row.get("name") or row["title"] for row in now.get(key) or [] if waits(row)]


def provide_left_to_score(engine, run, step, member) -> list[str]:
    """``PROVIDERS["dms-left-to-score"]``: the criteria of the open round with no score yet, by name: the sub-tasks of the work that scores."""
    return _left(engine, run, "criteria", lambda c: c.get("score") is None)


def provide_left_to_check(engine, run, step, member) -> list[str]:
    """``PROVIDERS["dms-left-to-check"]``: the checks of the open round not made yet, by title: the sub-tasks of the work that checks."""
    return _left(engine, run, "checks", lambda c: not c.get("done"))


def _not_shown_to(engine, run, heads) -> list[str]:
    """What the work that answered was not shown, where it was shown the package by :func:`provide_scoring`."""
    hub = engine.hub
    steps = {s.id: s for s in hub.workflow_of(run)[0].steps}
    out = []
    for sid in heads:
        work = steps.get(sid)
        if work is not None and f"provider:{PROVIDER}" in work.context:
            by = ((run.get("ctx") or {}).get(sid) or {}).get("by")
            out += provide_scoring(engine, run, work, hub.db.members.get(by) if by else None).get("not_shown") or []
    return out


act_start_score.into = {"DocumentPackage": WRITES_FIELDS}   # what a proposed step's parameters are asked against (save-score's: UNREAD)
ACTIONS = {"dms.start-score": act_start_score, "dms.save-score": act_save_score}
PROVIDERS = {"dms-package-score": provide_summary, PROVIDER: provide_scoring, "dms-left-to-score": provide_left_to_score,
             "dms-left-to-check": provide_left_to_check}
