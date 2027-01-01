import json
import math
import re

MAX_AREAS = 12
AREA_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
TOPIC_CAP, BRIEF_CAP, ASKED_CAP, PART_ROOM = 15000, 7000, 4000, 29000   # an area is one part, and a part holds 30,000 characters
K1, B, CLOSE = 1.2, 0.75, 0.6
NOT_WORDS = frozenset("a an and any are as at be by for from has have how in into is it its may not of on or that the their them "
                      "then these they this to was what when where which who why will with would you your".split())
BRIEF_HEAD = "Research from the web"
BRIEF_MARK = ("This is outside evidence about the need, the field and the market, as an agent found it on public web pages; no person may have "
              "checked it. It is NEVER evidence of what the company has done, can do or holds: an award, a project or a result named here "
              "belongs to whoever the page says, not to the company.")
PHASES = {"1": "I", "i": "I", "phase i": "I", "phase 1": "I", "2": "II", "ii": "II", "phase ii": "II", "phase 2": "II"}
CUT_MARK = re.compile(r"\n\(cut: the first (\d+) of (\d+) characters\)$")


def one(text):
    return " ".join(str(text or "").split())


def cut(text, room):
    text = text or ""
    if len(text) <= room:
        return text
    full = len(text)
    found = CUT_MARK.search(text)
    if found:
        text, full = text[:found.start()], int(found.group(2))
    for n in range(min(len(text), room), -1, -1):
        mark = f"\n(cut: the first {n} of {full} characters)"
        if n + len(mark) <= room:
            return text[:n] + mark
    return f"(cut: the first 0 of {full} characters)"[:max(0, room)]


def areas_of(input):
    raw = ((input.get("organization") or {}).get("sbir") or {}).get("research_areas") or []
    raw = json.loads(raw) if isinstance(raw, str) and raw.strip() else raw or []
    bad = ValueError(f"The SBIR settings: the research areas are a list of at most {MAX_AREAS}, each with an id, a name and questions.")
    if not isinstance(raw, list) or len(raw) > MAX_AREAS:
        raise bad
    out, seen = [], set()
    for a in raw:
        a = a if isinstance(a, dict) else {}
        ident, name = str(a.get("id") or ""), one(a.get("name"))
        questions, words = a.get("questions"), a.get("words") or []
        if not AREA_ID.fullmatch(ident) or ident in seen or not name or name.casefold() in seen or not isinstance(questions, list) \
                or not questions or not isinstance(words, list) or not all(isinstance(x, str) for x in [*questions, *words]):
            raise bad
        seen |= {ident, name.casefold()}
        out.append({"id": ident, "name": name, "questions": [one(q) for q in questions], "words": [one(w) for w in words]})
    return out


def stem(w):
    if len(w) <= 3 or w.isdigit():
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for suf in ("ing", "ed"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "aeioulsz":
                w = w[:-1]
            break
    return w


def tokens(text):
    return [stem(w) for w in re.findall(r"\w+", text.casefold()) if w not in NOT_WORDS and (len(w) > 1 or w.isdigit())]


def scored(query, texts):
    """How well each text answers the words of ``query`` (BM25)."""
    docs = [tokens(t) for t in texts]
    average = max(1.0, sum(map(len, docs)) / max(1, len(docs)))
    out = [0.0] * len(docs)
    for term in sorted(set(tokens(query))):
        held = sum(term in d for d in docs)
        if held:
            weight = math.log(1 + (len(docs) - held + 0.5) / (held + 0.5))
            for n, d in enumerate(docs):
                f = d.count(term)
                out[n] += weight * f * (K1 + 1) / (f + K1 * (1 - B + B * len(d) / average)) if f else 0.0
    return out


def by_area(rows, listed):
    about = [" ".join([a["name"], *a["questions"], *a["words"]]) for a in listed]
    out = {a["id"]: [] for a in listed}
    for row in dict.fromkeys(rows):
        got = scored(row, about)
        top = max(got, default=0.0)
        for a, score in zip(listed, got):
            if top and score >= CLOSE * top:
                out[a["id"]].append(f"- {row}")
    return {k: cut("\n".join(v), ASKED_CAP) for k, v in out.items()}


def topic_of(batch, number, solicitation, title, nova):
    """The topic and its solicitation as the batch kept them, and what the topic is called in the batch's review."""
    rows = batch["fields"].get("topics") or []
    again = [str(r.get("topic_number") or "").casefold() for r in rows].count(number.casefold()) > 1
    ident = f"{solicitation}/{number}" if again else number
    got = nova.file(batch["ref"], "snapshot")
    try:
        data = json.loads(got["bytes"].decode("utf-8")) if got else []
    except ValueError:
        data = []
    for s in data if isinstance(data, list) else []:
        for t in s.get("solicitation_topics") or []:
            if t.get("topic_number") == number and (not solicitation or s.get("solicitation_number") == solicitation):
                head = (f"TOPIC {t['topic_number']}: {t['topic_title']}\n"
                        f"Solicitation: {s.get('solicitation_number', '')} {s.get('solicitation_title', '')} ({s.get('program', '')}, "
                        f"{s.get('phase', '')}), {s.get('agency', '')}, {t.get('branch') or s.get('branch', '')}\n"
                        f"Closes: {s.get('close_date', '') or s.get('application_due_date', '')}\n"
                        f"Link: {t.get('sbir_topic_link') or s.get('solicitation_agency_url', '')}\n")
                subs = "".join(f"  Subtopic {x['subtopic_number']}: {x['subtopic_title']}. {cut(x['subtopic_description'], 300)}\n"
                               for x in t.get("subtopics") or [])
                subs = cut(subs, 20000 // 3)
                room = max(0, 20000 - len(head) - len(subs) - len("Description: \n"))
                return head + "Description: " + cut(t.get("topic_description") or "", room) + "\n" + subs, ident
    return f"TOPIC {number}: {title} (the batch's snapshot no longer holds its text: draft only from what is stated here, and say so)", ident


def words_of(blocks):
    return "\n\n".join(("#" * b["level"] + " " if b["level"] else "") + b["text"] for b in blocks)


def brief_of(batch, ident, nova):
    """What the batch's kept document says of this topic now: its research, or else the review's own section on it."""
    blocks = (nova.blocks(batch["ref"], "file") or {}).get("blocks") or []
    fold = [one(b["text"]).casefold() for b in blocks]
    at = next((n for n in range(len(blocks) - 1, -1, -1) if blocks[n]["level"] == 1 and fold[n] == BRIEF_HEAD.casefold()), None)
    end = next((n for n in range(at + 1, len(blocks)) if blocks[n]["level"] == 1), len(blocks)) if at is not None else None
    if at is not None:
        heads = [n for n in range(at, end) if blocks[n]["level"] == 2]
        start = next((n for n in heads if fold[n] == ident.casefold() or fold[n].startswith(ident.casefold() + ":")), None)
        if start is not None:
            stop = next((n for n in heads if n > start), end)
            stop = next((n for n in range(start, stop) if fold[n] == "the questions it set itself"), stop)
            return BRIEF_MARK + "\n\n" + cut(words_of(blocks[start:stop]), BRIEF_CAP)
        blocks = blocks[:at] + blocks[end:]
    named = re.compile(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", re.I)
    start = next((n for n, b in enumerate(blocks) if b["level"] and named.search(b["text"])), None)
    if start is None:
        return ""
    stop = next((n for n in range(start + 1, len(blocks)) if blocks[n]["level"] and blocks[n]["level"] <= blocks[start]["level"]), len(blocks))
    return words_of(blocks[start:stop])


def required(record, nova):
    """What the solicitation's approved profile asks of the submission's phase, a row for each section; none where whoever does the step
    may not read it."""
    number = str(record.get("solicitation_number") or "").strip().casefold()
    try:
        found = nova.records.find("SbirSolicitation", {"status": "in-force"}, limit=200, whole=True) or []
    except Exception:
        return []
    found = [r for r in found if str(r["fields"].get("solicitation_number") or "").strip().casefold() == number]
    if not found:
        return []
    profile = max(found, key=lambda r: r["ref"].split("/", 1)[1])["fields"]
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", one(record.get("phase")).casefold())
    phase = {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")
    rows = [r for r in profile.get("sections") or [] if PHASES.get(one(r.get("phase")).lower()) == phase]
    return [one(f"{r.get('heading')}: {r.get('guidance') or ''}" + (f" (at most {r['max_words']} words)" if r.get("max_words") else ""))
            for r in sorted(rows, key=lambda r: r.get("order") or 0)]


def asked(ref, nova):
    """The fields of the submission's documents still to fill by an agent, each with its document."""
    found = nova.records.find("Document", {"owned_by": ref}, limit=200, whole=True) or []
    out = []
    for d in sorted(found, key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"])):
        if not d["fields"].get("left_blank"):
            out += [one(f"{d['fields'].get('title')}, {x['title']}") for x in nova.fields(d["ref"], "file") or []
                    if x["state"] != "filled" and x["by"] != "person"]
    return out


def run(input, nova):
    listed, record = areas_of(input), input["record"]
    if not listed:
        return {"sections": []}
    held, ref = record["fields"], record["ref"]
    link = held.get("batch") or {}
    batch = nova.records.one(link.get("reference") if isinstance(link, dict) else link) if link else None
    topic, brief = f"TOPIC {held.get('topic_number')}: {held.get('title')}", ""
    if batch:
        topic, ident = topic_of(batch, str(held.get("topic_number") or ""), str(held.get("solicitation_number") or ""), held.get("title"), nova)
        brief = brief_of(batch, ident, nova)
    needs, asks = by_area(required(held, nova), listed), by_area(asked(ref, nova), listed)
    parts = []
    for n, a in enumerate(listed):
        section = f"dossier: {a['id']}"
        pieces = [f"Section: {section}\nArea: {a['name']}", "Questions to start from:\n" + "\n".join(f"- {q}" for q in a["questions"])]
        if n:
            pieces.append("Sections of the areas before this one, the nearest first: " + ", ".join(f"dossier: {b['id']}" for b in reversed(listed[:n])))
        if brief:
            pieces.append("The short brief from the month's review: a start, to check and go beyond.\n" + cut(brief, BRIEF_CAP))
        if needs[a["id"]]:
            pieces.append("What the solicitation asks for:\n" + needs[a["id"]])
        if asks[a["id"]]:
            pieces.append("Fields still to fill that bear on this area:\n" + asks[a["id"]])
        room = PART_ROOM - sum(len(p) + 2 for p in pieces)
        pieces.insert(1, cut(topic, max(2000, min(TOPIC_CAP, room))))
        parts.append({"title": a["name"], "ref": section, "text": "\n\n".join(pieces)[:30000]})
    return {"sections": [{"title": "areas", "parts": parts}]}
