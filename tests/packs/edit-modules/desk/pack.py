"""The code of the desk module (tests/test_module_editing.py): the one entry of ``EDITING``, which writes down what it is asked."""

import html

from nova.hub import Denied, Invalid

ASKED = []   # what the core asked of the entry, in order: (function, what it was given) (the tests read and clear it)


class Desk:
    """What ``hub.editor`` is while this module edits files here."""

    def __init__(self, hub):
        self.hub = hub


def host(hub):
    ASKED.append(("host", hub))
    return Desk(hub)


def refusal(hub, mention_id):
    ASKED.append(("refusal", mention_id))
    return ""


def check_plan(args):
    ASKED.append(("check_plan", args))
    if not isinstance(args.get("steps"), list):
        raise Invalid("steps is a list")
    return args["steps"]


def edit(hub, mention_id, steps):
    ASKED.append(("edit", mention_id, steps, type(hub.editor).__name__))
    if steps == ["refuse"]:
        return {"refused": "the sheet is on the wall"}
    return {"saved": True, "applied": len(steps), "report": f"I changed {len(steps)} line at the desk."}


def file_of(hub, mention, record, type_id):
    ASKED.append(("file_of", mention, type_id))
    if not record.get("file"):
        raise Denied("the sheet holds no file")
    return "file", record["file"]


def threads(data, name, content_type):
    """One thread in every .nvx file: Lee's question, and what the file holds as the passage it is on."""
    ASKED.append(("threads", name))
    if not name.endswith(".nvx"):
        return []
    first = {"key": "k1", "author": "Lee Fraser", "date": "2026-12-01T09:00:00", "text": "Is this right?",
             "passage": data.decode()}
    return [{"key": "k1", "resolved": False, "comments": [first, {**first, "key": "k2", "text": "And this?", "passage": ""}]}]


def reply(hub, agent, mention, words):
    ASKED.append(("reply", agent["id"], mention["id"], words))
    if words == "nowhere":
        return {"where": "record", "why": "the desk is closed"}
    return {"where": "file", "id": "r1"}


def offered(app, field):
    return [(k, BLANKS[k][0]) for k in app.hub.blank_kinds()] if field.get("office") else []


def make_blank(app, member, type_id, extension, name):
    ASKED.append(("make_blank", type_id, extension, name))
    return app.hub.add_file(member, type_id, b"blank", f"{name or 'Untitled'}.{extension}", "application/octet-stream")


def page(type_id, rid, field, blob):
    return f"/records/{type_id}/{rid}/at-the-desk/{field}/{blob}"


def new_html(app, rt, record, fields):
    return f'<form data-desk-new="{html.escape(record["id"])}">{len(fields)} field</form>'


BLANKS = {"nvx": ("Desk sheet", "sheet for the desk"), "nvy": ("Desk plan", "plan for the desk")}
EDITING = {
    "desk.files": {"host": host, "without": "the desk is not set up", "refusal": refusal, "check_plan": check_plan, "edit": edit,
                   "file_of": file_of, "threads": threads, "reply": reply, "blanks": BLANKS, "offered": offered,
                   "make_blank": make_blank, "page": page, "new_html": new_html},
}
