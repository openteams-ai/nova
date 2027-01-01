import json
import re

# The same topic as the model's own text in sbir-topic and research-topics: held together by a test (tests/test_sbir_shown_own.py).
MOST = 200            # parts one action gives at most
WORKED = 50           # the review steps' in_parts.max: a topic past it is listed as not assessed, so only its head is given
HEAD_ONLY = 600       # characters of one of those
TOPIC_CAP = 30000     # characters of one topic
ALL = 380000          # characters of all of them (an action gives a step 400,000)
REDO = "redo: "       # the redraft works every topic again in the same scratchpad, so its sections have names of their own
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


def shared(lengths, room):
    """A cap for each of ``lengths`` so that they fit ``room`` together: the short ones whole, the long ones an equal part of what is left."""
    caps, left = [0] * len(lengths), len(lengths)
    for i in sorted(range(len(lengths)), key=lambda i: lengths[i]):
        caps[i] = min(lengths[i], max(0, room // left))
        room, left = room - caps[i], left - 1
    return caps


def run(input, nova):
    record = input["record"]
    rows = record["fields"].get("topics") or []
    kept = nova.file(record["ref"], "snapshot")
    try:
        snapshot = json.loads(bytes(kept["bytes"]).decode("utf-8")) if kept else []
        topics = [(s, t) for s in snapshot for t in s.get("solicitation_topics") or []][:MOST]
    except (ValueError, AttributeError, TypeError):
        topics = []
    numbers = [str(r.get("topic_number") or "").casefold() for r in rows]
    ids = {(str(r.get("solicitation_number") or ""), str(r.get("topic_number") or "")):
           str(r.get("topic_number") or "") if numbers.count(str(r.get("topic_number") or "").casefold()) == 1
           else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}" for r in rows}
    names = [ids.get((one(s.get("solicitation_number"), 80), one(t.get("topic_number"), 60)), str(t.get("topic_number") or "")) for s, t in topics]
    texts = [topic_text(s, t, TOPIC_CAP if i < WORKED else HEAD_ONLY, names[i]) for i, (s, t) in enumerate(topics)]
    again = REDO if input.get("step") == "redo" else ""
    refs = []
    for name in names:
        ref = re.sub(r"[^A-Za-z0-9._/\-]", "-", name).lstrip("._/-")[:74] or "topic"
        n = 1
        while again + (ref if n == 1 else f"{ref}-{n}") in refs:
            n += 1
        refs.append(again + (ref if n == 1 else f"{ref}-{n}"))
    room = ALL - sum(min(len(n), 200) + len(r) for n, r in zip(names, refs))
    caps = shared([len(x) for x in texts], room)
    parts = [{"title": one(name, 200) or "topic", "ref": ref,
              "text": text if cap == len(text) else topic_text(s, t, cap, name)}
             for (s, t), name, ref, text, cap in zip(topics, names, refs, texts, caps)]
    return {"sections": [{"title": "topics", "parts": parts}]}
