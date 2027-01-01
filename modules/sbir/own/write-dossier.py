import json
import re

# The notes on each area, in the order the document writes them (the research step's in_parts.notes), and the step's answer.
NOTES = {"summary": "In short", "findings": "What was found", "evidence": "The evidence", "fit": "How it bears on what the company's documents show",
         "against": "What speaks against it", "use": "What the proposal should say, and where", "open": "What is still open",
         "sources": "Sources", "questions": "The questions it worked through"}
OVERALL = {"argument": "The strongest argument", "risks": "The main risks", "contradictions": "Where the areas disagree",
           "decisions": "What a person must decide"}
MAX_AREAS = 12       # the research step's in_parts.max
MAX_ANSWER = 3000    # characters of each part of the answer in the document
PREFIX = "dossier: "
HEAD = re.compile(r"^[ \t]*#+[ \t]*", re.M)
FENCE = re.compile(r"^[ \t]*(?:```|~~~).*$", re.M)
QUESTION = re.compile(r"^[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\[([ xX-])\][ \t]+(\S.*?)[ \t]*$", re.M)
LINK = re.compile(r"\[([^\[\]\n]*)\]\((https?://[^()\s]+)\)")
MARKS = re.compile(r"([\\`*_\[\]()#+\-.!|~>{}])")
SAID = {" ": "still open", "x": "answered", "X": "answered", "-": "left open"}


def one(value):
    return " ".join(str(value or "").split())


def plain(text):
    """Words with no heading mark and no code fence (the headings are Nova's own), and each link's address written out beside its words."""
    got = HEAD.sub("", FENCE.sub("", str(text or ""))).strip()
    return LINK.sub(lambda m: m.group(2) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", got)


def escaped(text):
    return MARKS.sub(r"\\\1", text)


def questions(text):
    got = QUESTION.findall(text)
    return "\n".join(f"- {q} ({SAID[mark]})" for mark, q in got) if got else text


def areas_of(input):
    raw = ((input.get("organization") or {}).get("sbir") or {}).get("research_areas") or []
    raw = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(raw, list) or len(raw) > MAX_AREAS:
        raise ValueError(f"The SBIR settings: the research areas are a list of at most {MAX_AREAS}")
    return [{"id": str(a.get("id") or ""), "name": one(a.get("name"))} for a in raw if isinstance(a, dict)]


def kept_of(areas, sections):
    """Each area's notes. Of one that was researched again ("dossier: <id>, again 2"), the last time it was finished counts, or else the
    time the fewest notes are missing of."""
    rounds = {}
    for s in sections:
        m = re.fullmatch(re.escape(PREFIX) + r"([a-z][a-z0-9-]*)(?:, again (\d+))?", one(s.get("section")).casefold())
        if m:
            parts = {n: plain(w) for n, w in (s.get("parts") or {}).items() if n in NOTES}
            rounds.setdefault(m.group(1), {})[int(m.group(2) or 0)] = {n: w for n, w in parts.items() if w}
    out = []
    for a in areas:
        got = [rounds[a["id"]][n] for n in sorted(rounds.get(a["id"], {}), reverse=True)] or [{}]
        parts = min(got, key=lambda p: len(NOTES) - len(p))   # (the newest first, so it is the one of two as full)
        out.append({**a, "parts": parts, "missing": [n for n in NOTES if n not in parts]})
    return out


def run(input):
    params = input["params"]
    # what a person finishing the agent's work finds of its notes would go in unchecked, so none of it does
    sections = [] if params.get("by_kind") == "person" else json.loads(params.get("kept") or "[]")
    listed = kept_of(areas_of(input), sections)
    if not any(a["parts"] for a in listed):
        return {"output": {"title": "", "words": ""}}
    done = [a for a in listed if not a["missing"]]
    short = [a["name"] for a in listed if a["missing"]]
    who = one(params.get("agent")) or "the analyst agent"
    said = (f"Researched by {who} from the web and the company's documents. No person has checked it. {len(done)} of {len(listed)} areas were "
            f"finished" + (f"; not finished: {', '.join(short)}." if short else "."))
    out = [escaped(said), "This document is internal: it is not part of the submission and is never sent to the agency. Open a source before you "
                          "rely on it.", "# The research in short"]
    for name, head in OVERALL.items():
        out += [f"## {head}", plain(str(params.get(name) or "")[:MAX_ANSWER]) or "The agent did not write this."]
    for a in (a for a in listed if a["parts"]):
        out.append(f"# {escaped(a['name'])}")
        for name, head in NOTES.items():
            if name in a["parts"]:
                words = a["parts"][name]
                out += [f"## {head}", questions(words) if name == "questions" else words]
    unfinished = [a for a in listed if a["missing"]]
    if unfinished:
        out += ["# Areas not finished", "\n".join(
            f"- {escaped(a['name'])}: " + (f"without {', '.join(NOTES[m].lower() for m in a['missing'])}" if a["parts"] else "nothing was kept")
            for a in unfinished)]
    about = one(input["record"]["fields"].get("title")) or "submission"
    return {"output": {"title": f"Deep research: {about}", "words": "\n\n".join(out)}}
