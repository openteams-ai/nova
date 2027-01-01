import json
import re

# The topic's text as batch-topics writes it: held together by a test (tests/test_sbir_shown_own.py).
MOST = 20             # the research step's in_parts.max
TOPIC_CAP = 19000     # characters of one topic (twenty of them are what an action may give a step)
NAME_CAP = 70         # characters of a topic's name in a section's name (write-research reads them by it)
PREFIX = "research: "
CUT = re.compile(r"\n\(cut: the first (\d+) of (\d+) characters\)\Z")


def one(value, cap):
    return " ".join(str(value or "").split())[:cap]


def cut_marked(text, room):
    """``text`` in at most ``room`` characters, saying how much was left out."""
    if len(text) <= room:
        return text
    full = len(text)
    found = CUT.search(text)
    if found:
        text, full = text[:found.start()], int(found.group(2))
    for n in range(min(len(text), room), -1, -1):
        mark = f"\n(cut: the first {n} of {full} characters)"
        if n + len(mark) <= room:
            return text[:n] + mark
    return f"(cut: the first 0 of {full} characters)"[:max(0, room)]


def topic_text(s, t, cap, ident):
    head = (f"TOPIC {ident}: {t.get('topic_title', '')}\n"
            f"Solicitation: {s.get('solicitation_number', '')} {s.get('solicitation_title', '')} ({s.get('program', '')}, "
            f"{s.get('phase', '')}), {s.get('agency', '')}, {t.get('branch') or s.get('branch', '')}\n"
            f"Closes: {s.get('close_date', '') or s.get('application_due_date', '')}\n"
            f"Link: {t.get('sbir_topic_link') or s.get('solicitation_agency_url', '')}\n")
    subs = "".join(f"  Subtopic {x.get('subtopic_number', '')}: {x.get('subtopic_title', '')}. "
                   f"{cut_marked(x.get('subtopic_description') or '', 300)}\n" for x in t.get("subtopics") or [])
    subs = cut_marked(subs, max(0, cap // 3))
    room = max(0, cap - len(head) - len(subs) - len("Description: \n"))
    return head + "Description: " + cut_marked(t.get("topic_description") or "", room) + "\n" + subs


def section(ident):
    if len(ident) > NAME_CAP:   # shortened, and told apart by letters worked out from the whole of it
        mark = 0
        for c in ident:
            mark = (mark * 131 + ord(c)) % 2**32
        ident = f"{ident[:NAME_CAP - 9]}-{mark:08x}"
    return PREFIX + re.sub(r"[^A-Za-z0-9._/\-]", "-", ident)


def run(input, nova):
    record = input["record"]
    rows = record["fields"].get("topics") or []
    kept = nova.file(record["ref"], "snapshot")
    try:
        texts = {(one(s.get("solicitation_number"), 80), one(t.get("topic_number"), 60)): (s, t)
                 for s in (json.loads(bytes(kept["bytes"]).decode("utf-8")) if kept else []) for t in s.get("solicitation_topics") or []}
    except (ValueError, AttributeError, TypeError):
        texts = {}
    numbers = [str(r.get("topic_number") or "").casefold() for r in rows]
    found = []
    for r in rows:
        text = texts.get((str(r.get("solicitation_number") or ""), str(r.get("topic_number") or "")))
        if r.get("fit") in ("strong", "possible") and text:
            ident = (str(r.get("topic_number") or "") if numbers.count(str(r.get("topic_number") or "").casefold()) == 1
                     else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}")
            found.append((ident, r["fit"], text))
    first = sorted(range(len(found)), key=lambda n: (found[n][1] != "strong", n))[:MOST]   # the strong ones, in the batch's order
    parts = [{"title": one(ident, 200) or "topic", "ref": section(ident), "text": topic_text(s, t, TOPIC_CAP, ident)}
             for ident, _, (s, t) in (found[n] for n in sorted(first))]
    return {"sections": [{"title": "topics", "parts": parts}]}
