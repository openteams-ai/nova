PIECE = 39000   # characters of one section (a section holds 40,000 at most)


def run(input, nova):
    record = input["record"]
    text = (nova.text(record["ref"], "file") or "").replace("\f", "")
    if not text.strip():
        return {"sections": [{"title": "found", "text": "No words could be read from the solicitation's file."}]}
    text = f"Solicitation {record['fields'].get('solicitation_number') or ''}\n{text}"
    return {"sections": [{"title": "solicitation", "text": text[at:at + PIECE]} for at in range(0, len(text), PIECE)]}
