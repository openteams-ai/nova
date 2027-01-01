import json
import re

# what is worked out here is what ``lib/fill.py`` works out of the same answer; the write itself is document control's
MARK = "{REQUIRES INPUT}"
FIELD_TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|\u2026)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
MAX_GAPS, MAX_CELL, ROW_SHOWN, ANSWER_SHOWN, MAX_LEFT_OUT = 4000, 1000, 80, 200, 12
KINDS = {"missing": "Information missing", "decision": "Decision needed", "check": "Please check"}
UNFIT = "The answer given does not fit this field: "
UNEXPLAINED = "Left empty, and no reason was given."
# words that show a value talking to the reader of a draft, not to the agency: about the topic's text or about its own length. Kept
# small on purpose: a false alarm costs a person more than one missed costs, so "the rate limit of 100 requests" is not one
SELF_TALK = tuple(re.compile(p, re.I) for p in (
    r"\([^()]*\babout\s+\d[\d,]*\s*(?:characters?|words?)\b[^()]*\)",
    r"\(\s*limit\s+\d[\d,]*[^()]*\)",
    r"\blimit(?:\s+of)?\s+\d[\d,]*\s*(?:characters|words)\b",
    r"\b(?:character|word)\s+limit(?:\s+of|\s+is|:)?\s+\d[\d,]*",
    r"\bthe topic (?:states|says|names|asks|cites|requires)\b",
    r"\bthe solicitation (?:states|says)\b",
    r"\bno proprietary information\b"))
# a field that signs or certifies in somebody's name, by a word of its tag or title: no agent's words are ever written in one
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)


def one_line(text):
    return " ".join(str(text or "").split())


def lift(value):
    """A value without its citations, on one line, and what each ``[[...]]`` named."""
    text = str(value or "")
    named = list(dict.fromkeys(m.strip() for m in DOC_LINK.findall(text) if m.strip()))
    words = DOC_LINK.sub(" ", text).replace("[[", " ").replace("]]", " ")
    return re.sub(r"\s+([.,;:!?])", r"\1", one_line(words)), named


def note_words(text):
    """A note's words on one line, a ``[[DOC-12]]`` kept as its key and no ``@``, so a note mentions nobody."""
    words = DOC_LINK.sub(lambda m: f" {m.group(1)} ", str(text or "")).replace("[[", " ").replace("]]", " ").replace("@", "")
    return re.sub(r"\s+([.,;:!?])", r"\1", one_line(words))


def lines(raw):
    for line in raw if isinstance(raw, list) else str(raw or "").splitlines():
        if text := str(line or "").strip().lstrip("-*").strip():
            yield text


def answers_of(raw):
    """``TAG | value`` lines as ``{tag: (value, cited)}``, the first of a tag."""
    out = {}
    for text in lines(raw):
        tag, sep, value = text.partition("|")
        tag = tag.strip().strip("`").strip()
        if sep and FIELD_TAG.match(tag) and tag not in out:
            out[tag] = lift(value)
    return out


def placeholder(value):
    return bool(PLACEHOLDER.match(value) or PLACEHOLDER_IN.search(value))


def signs(*said):
    return any(SIGNS.search(str(s)) for s in said)


def self_talk(value):
    hits = [m for p in SELF_TALK if (m := p.search(value))]
    return min(hits, key=lambda m: m.start()).group(0) if hits else ""


def notes_of(raw, values):
    """``TAG, TAG | kind | words`` lines as the comments they become. A ``check`` note on a field left empty is ``missing``."""
    answered = {t.casefold() for t in values}
    out = []
    for text in lines(raw):
        first, sep, rest = text.partition("|")
        tags = list(dict.fromkeys(t for t in (t.strip().strip("`").strip() for t in re.split(r"[,;]", first)) if t))
        if not sep or not tags or not all(FIELD_TAG.match(t) for t in tags):
            continue
        word, _, words = rest.partition("|")
        kind = word.strip().strip("*`:. ").casefold()
        blank = any(t.casefold() not in answered for t in tags)
        if kind not in KINDS:
            kind, words = "missing" if blank else "check", rest
        elif kind == "check" and blank:
            kind = "missing"
        if words := note_words(words):
            out.append({"field": tags, "words": f"{KINDS[kind]}: {words}"})
    return out


def titles(ref, nova):
    """``{tag: every title a document of the submission gives it}``: what a field that signs is told by."""
    found = nova.records.find("Document", where={"owned_by": ref}, limit=200, whole=True)
    if found is None:
        raise ValueError("Nothing was done: more than 200 documents would have to be looked through.")
    out = {}
    for d in found:
        for f in nova.fields(d["ref"], "file") or []:
            out.setdefault(f["key"], []).append(f["title"])
    return out


def rows_of(raw, by_person):
    """``TAG | cell | cell`` lines as rows to add, each with what its cells cited; a row with a cell that may not be written is left out
    and said."""
    rows, bad = [], []
    for text in lines(raw):
        tag, *cells = text.lstrip("|").strip().split("|")
        tag = tag.strip().strip("`").strip()
        if not cells or not FIELD_TAG.match(tag):
            bad.append(("", f"\u201c{text[:ROW_SHOWN]}\u201d does not read: a line of rows is TAG | cell | cell"))
            continue
        said = [lift(c) for c in cells]
        why = ""
        for words, _ in said:
            if not words or why:
                continue
            if placeholder(words):
                why = "holds a placeholder: leave the cell empty, and it is marked for a person"
            elif ADDRESS.search(words) or HTML.search(words):
                why = "holds a web address or HTML: write plain words"
            elif len(words) > MAX_CELL:
                why = f"has a cell of more than {MAX_CELL} characters: shorten it"
            elif not by_person and signs(tag):
                why = "signs or certifies in somebody's name: leave it empty"
        if why:
            bad.append((tag, f"\u201c{' | '.join(w for w, _ in said)[:ROW_SHOWN]}\u201d {why}"))
        else:
            rows.append({"table": tag, "cells": [w for w, _ in said], "cited": list(dict.fromkeys(n for _, named in said for n in named))})
    return rows, bad


def nameless(text):
    """Words Nova says of what was answered: no mention and no address."""
    return " ".join(re.sub(r"\S+://\S+|www\.\S+", "(an address)", str(text)).replace("@", "").split())


def run(input, nova):
    p, ref = input.get("params") or {}, input["record"]["ref"]
    by_person = str(p.get("by_kind") or "") == "person"   # a person handed the part in: no agent's words, and no document read for them
    agent = one_line(p.get("agent")) or "the analyst agent"
    answers = answers_of(p.get("fields"))
    values = {t: v for t, (v, _) in answers.items() if v and not placeholder(v)}
    if not by_person:
        named = titles(ref, nova)
        values = {t: v for t, v in values.items() if not signs(t, *named.get(t, ()))}
    rows, rows_bad = rows_of(p.get("rows"), by_person)
    sources, dropped = [], []
    if not by_person:
        cited = {**{t: answers[t][1] for t in values}, **{i: r["cited"] for i, r in enumerate(rows)}}
        seen = {k.casefold(): k for k in nova.shown("fill")["keys"]} if any(cited.values()) else {}
        kept = {}
        for at, names in cited.items():
            kept[at] = list(dict.fromkeys(seen[n.casefold()] for n in names if n.casefold() in seen))
            for n in names:
                plain = one_line(re.sub(r"[^\w .:/#-]", "", n))[:60]
                if n.casefold() not in seen and plain and plain not in dropped:
                    dropped.append(plain)
        sources = [{"field": t, "from": ", ".join(kept[t])} for t in values]
        for i, r in enumerate(rows):
            r["from"] = ", ".join(kept[i])
    notes = notes_of(p.get("notes"), values)
    for tag, value in values.items():
        cut = note_words(value)
        notes.append({"field": tag, "words": UNFIT + cut[:ANSWER_SHOWN] + ("\u2026" if len(cut) > ANSWER_SHOWN else ""), "when": "refused"})
        if not by_person and (found := self_talk(cut)):
            notes.append({"field": tag, "when": "written", "words": f"{KINDS['check']}: this value talks about the draft or its own length "
                                                                     f"(\"{found}\"). Take those words out if they are not meant for the agency."})
    if not by_person:
        notes.append({"words": UNEXPLAINED, "when": "unanswered"})
    # what concerns the part as a whole is one comment at its first field
    whole = []
    if gaps := str(p.get("gaps") or "").replace("@", "").strip():
        heading = "What is still not known" if by_person else "What the analyst agent could not establish"
        whole.append(f"{heading}: {gaps}"[:MAX_GAPS])
    if dropped:
        more = f" and {len(dropped) - MAX_LEFT_OUT} more" if len(dropped) > MAX_LEFT_OUT else ""
        whole.append(f"{agent} named documents it was not shown, so they are left out as sources: {', '.join(dropped[:MAX_LEFT_OUT])}{more}.")
    notes += [{"words": words} for words in whole]
    notes += [{"field": tag, "words": f"{KINDS['check']}: a row for this table was left out, for a person to add if it is needed. {nameless(why)}"}
              for tag, why in rows_bad[:4]]
    return {"output": {"values": json.dumps(values), "notes": json.dumps(notes),
                       "table_rows": json.dumps([{"table": r["table"], "cells": " | ".join(r["cells"]), "from": r.get("from", "")} for r in rows]),
                       "sources": "" if by_person else json.dumps(sources),
                       "said": f"Filled by {agent}" if by_person else "Filled by the analyst agent",
                       "left_blank": note_words(p.get("left_blank")), "figures": "" if by_person else str(p.get("figures") or "")}}
