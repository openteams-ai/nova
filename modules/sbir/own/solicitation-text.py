import json

PIECE = 39000   # characters of one section (a section holds 40,000 at most)


def wide(text):
    """The characters ``text`` takes in a prompt, which holds it as JSON (a line break or a curly quote takes more than one)."""
    return len(json.dumps(text)) - 2


def cut(text, room):
    """``(what fits in room, what is left out in words or "")``."""
    kept = text[:room]
    while kept and wide(kept) > room:
        kept = kept[:min(len(kept) - 1, len(kept) * room // wide(kept))]
    return kept, "" if len(kept) == len(text) else f"characters {len(kept) + 1}–{len(text)} of {len(text)}"


def run(input, nova):
    record = input["record"]
    text = nova.text(record["ref"], "file") or ""
    if not text.strip():
        return {"sections": [{"title": "found", "text": "No words could be read from the solicitation's file."}]}
    head = f"Solicitation {record['fields'].get('solicitation_number') or ''}\n"
    room, left_out = nova.agent_for("draft")["room"], ""
    if room is not None:   # (none where no agent could: a person reads it all)
        text, left_out = cut(text, max(0, room - wide(head)))
    text = head + text
    sections = [{"title": "solicitation", "text": text[at:at + PIECE]} for at in range(0, len(text), PIECE)]
    if left_out:
        sections.append({"title": "left_out", "text": f"Left out, for the model holds no more: {left_out}."})
    return {"sections": sections}
