import json
import re

# The topic's text as batch-topics writes it: held together by a test (tests/test_sbir_shown_own.py).
TOPIC_CAP = 20000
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


def run(input, nova):
    fields = input["record"]["fields"]
    number, solicitation = str(fields.get("topic_number") or ""), str(fields.get("solicitation_number") or "")
    batch = fields.get("batch")
    batch = batch.get("reference") if isinstance(batch, dict) else batch
    kept = nova.file(batch, "snapshot") if batch else None
    try:
        for s in json.loads(bytes(kept["bytes"]).decode("utf-8")) if kept else []:
            for t in s.get("solicitation_topics") or []:
                if t.get("topic_number") == number and (not solicitation or s.get("solicitation_number") == solicitation):
                    return {"sections": [{"title": "topic", "text": topic_text(s, t, TOPIC_CAP, t.get("topic_number"))}]}
    except (ValueError, AttributeError, TypeError):
        pass
    return {"sections": [{"title": "topic", "text": f"TOPIC {number}: {fields.get('title') or ''} (the batch's snapshot no longer holds its "
                                                    "text: draft only from what is stated here, and say so)"}]}
