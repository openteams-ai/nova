import json
import re

SUMMARY_CAP = 4000     # characters of the review's summary of the month
REVIEW_CAP = 39000     # characters of the review shown whole, or of one topic's section
BRIEF_CAP = 12000      # characters of a topic's research
RESEARCH = "research from the web"          # the heading of the document's Research part
QUESTIONS = "the questions it set itself"   # the part of a topic's research that is not given
BRIEF_MARK = ("This is outside evidence about the need, the field and the market, as an agent found it on public web pages; no person may have "
              "checked it. It is NEVER evidence of what the company has done, can do or holds: an award, a project or a result named here "
              "belongs to whoever the page says, not to the company.")


def one(value):
    return " ".join(str(value or "").split())


def fold(value):
    return one(value).casefold()


def cut(text, room):
    if len(text) <= room:
        return text
    mark = f"\n(cut: the first {room - 60} of {len(text)} characters)"
    return text[:room - 60] + mark


def words_of(blocks):
    return "\n\n".join(("#" * b["level"] + " " if b["level"] else "") + b["text"] for b in blocks)


def holds(text, ident):
    return bool(re.search(r"(?<![\w-])" + re.escape(ident) + r"(?![\w-])", text, re.I))


def part_of(blocks):
    """Where the Research part stands, ``(first, past the last)``, or None."""
    at = next((n for n in range(len(blocks) - 1, -1, -1) if blocks[n]["level"] == 1 and fold(blocks[n]["text"]) == RESEARCH), None)
    if at is None:
        return None
    return at, next((n for n in range(at + 1, len(blocks)) if blocks[n]["level"] == 1), len(blocks))


def sections(blocks, ids, ident):
    """The review's summary of the month and the topic's own section, each "" when the review has none."""
    start = next((n for n, b in enumerate(blocks) if b["level"] and holds(b["text"], ident)), None)
    if start is None:   # only what stands before the topics' level: a heading that lost its number is not told from the summary otherwise
        level = next((b["level"] for b in blocks if b["level"] and any(holds(b["text"], i) for i in ids)), None)
        if level is None:
            return "", ""
        return words_of(blocks[:next(n for n, b in enumerate(blocks) if b["level"] >= level)])[:SUMMARY_CAP], ""
    end = next((n for n in range(start + 1, len(blocks)) if blocks[n]["level"] and blocks[n]["level"] <= blocks[start]["level"]), len(blocks))
    first = next(n for n, b in enumerate(blocks) if b["level"] and any(holds(b["text"], i) for i in ids + [ident]))
    top = next((n for n in range(first - 1, -1, -1) if blocks[n]["level"] and not blocks[n + 1]["level"]), 0)
    return words_of(blocks[top:first])[:SUMMARY_CAP], words_of(blocks[start:end])[:REVIEW_CAP]


def researched(data, number, solicitation, ident):
    """Whether the batch keeps research on this topic: as the module writes it (JSON, by numbers) or as ``write-research`` does (Markdown,
    a heading a topic)."""
    try:
        kept = json.loads(data)
    except ValueError:
        return bool(re.search(r"^## " + re.escape(ident) + r"(?=:|\s*$)", data, re.M | re.I))
    mine = [b for b in kept if isinstance(b, dict) and fold(b.get("topic_number")) == fold(number)
            and (not solicitation or fold(b.get("solicitation_number")) == fold(solicitation))] if isinstance(kept, list) else []
    return len(mine) == 1


def brief(blocks, ident):
    """The words of the topic's section of the Research part as they are now, without the questions; "" when it is not there."""
    at = part_of(blocks)
    inside = blocks[at[0]:at[1]] if at else []
    heads = [n for n, b in enumerate(inside) if b["level"] == 2]
    start = next((n for n in heads if fold(inside[n]["text"]) == fold(ident) or fold(inside[n]["text"]).startswith(fold(ident) + ":")), None)
    if start is None:
        return ""
    end = next((n for n in heads if n > start), len(inside))
    end = next((n for n in range(start, end) if fold(inside[n]["text"]) == QUESTIONS), end)
    return words_of(inside[start:end])


def run(input, nova):
    ref, fields = input["record"]["ref"], input["record"]["fields"]
    number, solicitation = str(fields.get("topic_number") or ""), str(fields.get("solicitation_number") or "")
    bref = fields.get("batch")
    bref = bref.get("reference") if isinstance(bref, dict) else bref
    batch = nova.records.one(bref) if bref else None
    nothing = {"sections": []}
    if not batch:   # (so is one kept closer than the submission: what is written from it is there for whoever opens that)
        return nothing
    rows = batch["fields"].get("topics") or []
    if rows and not any(r.get("fit") for r in rows):   # the lead dropped the review: the document is the month's topics alone
        return nothing
    got = nova.blocks(bref, "file")
    blocks = got["blocks"] if got else []
    at = part_of(blocks)
    review = blocks[:at[0]] + blocks[at[1]:] if at else blocks
    if not words_of(review).strip():
        return nothing
    numbers = [fold(r.get("topic_number")) for r in rows]
    ids = [str(r.get("topic_number") or "") if numbers.count(fold(r.get("topic_number"))) == 1
           else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}" for r in rows]
    mine = next(((r, i) for r, i in zip(rows, ids) if fold(r.get("topic_number")) == fold(number)
                 and (not solicitation or fold(r.get("solicitation_number")) == fold(solicitation))), (None, number))
    out = [{"title": "the month's review", "text": f"{batch['key'] or bref} {batch['fields'].get('title') or ''}"}]
    row, ident = mine
    if row and row.get("fit"):
        out.append({"title": "assessment", "text": f"Fit: {row['fit']}. Recommended: {'yes' if row.get('pursue') else 'no'}."
                                                   + (f" Reason: {row['reason']}" if row.get("reason") else "")})
    kept = nova.file(bref, "research")
    if kept and ident and researched(bytes(kept["bytes"]).decode("utf-8", "replace"), number, solicitation, ident):
        if found := brief(blocks, ident):
            out.append({"title": "research", "text": BRIEF_MARK + "\n\n" + cut(found, BRIEF_CAP)})
    summary, section = sections(review, ids, ident) if ident else ("", "")
    out += [{"title": "summary", "text": summary}] if summary.strip() else []
    if not section:   # no heading of the review holds this topic's number
        return {"sections": out + [{"title": "note", "text": f"This topic's section of the review was not found (no heading holds "
                                                           f"{ident or 'its number'}): no topic's section is shown."}]}
    return {"sections": out + [{"title": "section", "text": section}]}
