"""A kind of page that exists only in tests: a ``Note`` (formatted text written live by several people, in a tree) owned by a
``Notebook`` or by the note it sits under, and a few invented notes.

No module ships a live page, so what the page does for any kind that has one (the live editor, comments and mentions on its
words, versions compared and restored, the tree and its navigator beside it, links by title) is tried on these. A note is in
the controlled documents' scheme, so whoever is in the group ``document-author`` writes notes (the test data gives it to every person),
a ``document-controller`` publishes one whose keeper has left, and everyone reads."""

from builders import dms as dms_data
import pytest

from conftest import M, dms_org

NOTEBOOK = '''id = "Notebook"
key = "NBK"
label = "Notebook"
plural = "Notebooks"
scheme = "documents"
title = "{name}"
order = 19
[[field]]
name = "name"
label = "Name"
required = true
max_length = 100
[[field]]
name = "description"
label = "What it is for"
type = "markdown"
max_length = 2000
'''

NOTE = '''id = "Note"
extends = "Page"
owner = ["Notebook", "Note"]
key = "NTE"
label = "Note"
plural = "Notes"
scheme = "documents"
title = "{title}"
parent = "parent"
flag = "status"
layout = "page"
order = 20
[navigator]
tops = "Notebooks"
hide = ["archived"]
[keep]
text = "body"
title = "title"
by = "keeper"
[[field]]
name = "title"
required = true
max_length = 200
[[field]]
name = "parent"
label = "Under"
type = "reference"
target = ["Note"]
rel = "parent"
[[field]]
name = "owned_by"
label = "Belongs to"
[[field]]
name = "body"
label = "Page"
type = "markdown"
live = true
[[field]]
name = "labels"
type = "list"
[[field]]
name = "keeper"
type = "member"
default = "me"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "published", "archived"]
[lifecycle]
field = "status"
initial = "draft"
[[lifecycle.transition]]
from = ["draft"]
to = "published"
label = "Publish"
only_by = { fields = ["keeper"], roles = ["document-controller"] }
[[lifecycle.transition]]
from = ["draft", "published"]
to = "archived"
label = "Archive"
[[lifecycle.transition]]
from = ["archived"]
to = "draft"
label = "Restore"
'''


def build(hub) -> None:
    """Document control installed (the scheme and the groups notes use), the two types in force, every person a writer, and a few
    notes: two notebooks, Workshop and IT. For ``snapshot_onto(hub, key, build, modules=["dms"])``."""
    hub.approve_module_code(M(hub, "amara"), "dms")
    hub.install_module(M(hub, "rana"), "dms")
    hub.approve_module_code(M(hub, "amara"), "collabora")   # the office editor, which the document tests edit with
    hub.install_module(M(hub, "rana"), "collabora")
    for tid, src in (("Notebook", NOTEBOOK), ("Note", NOTE)):
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])
    dms_data.build(hub)
    me = {"id": "module:notes", "kind": "automation", "name": "Notes test data", "status": "active"}
    owner = "rana"

    def book(name, about):
        return hub.create_record(me, "Notebook", {"name": name, "description": about})

    def note(title, body, parent=None, status="published", labels=(), notebook=None):
        data = {"title": title, "body": body.strip(), "status": status, "keeper": owner, "labels": list(labels)}
        data["owned_by"] = {"reference": f"Note/{parent['id']}"} if parent else {"reference": f"Notebook/{notebook['id']}"}
        if parent:
            data["parent"] = {"reference": f"Note/{parent['id']}"}
        return hub.create_record(me, "Note", data)

    sop = next((r for r in hub.records.search("Document", limit=50) if r.get("number") == "SOP-014"), None)
    sop_link = f"[[Document/{sop['id']}|SOP-014, handling a critical reading]]" if sop else "SOP-014"
    workshop = book("Workshop", "How the workshop works, for everyone who works here: the handbook and how we do things.")
    it_book = book("IT", "Accounts, devices and backups.")
    home = note("Workshop handbook", """
How this workshop works, for everyone who works here. Start with [[Onboarding]] if you are new.

## In this space

- [[Onboarding]]: your first week
- [[On-call guide]]: evenings, weekends and who to call
- [[Booking rules]]: how long each kind of visit takes
""", labels=["handbook"], notebook=workshop)
    note("Onboarding", """
Welcome. In your first week:

1. Get your account and sign in to Nova with your own name.
2. Read and sign the controlled documents you work under (**Records → Controlled documents**).
3. Shadow a colleague for one workshop.

## Who to ask

| About | Ask |
|---|---|
| Accounts and devices | the [[IT and systems]] page |
| Service questions | the technician on call: see the [[On-call guide]] |
""", home, labels=["onboarding", "new staff"])
    note("On-call guide", f"""
## Evenings and weekends

The technician on call carries the on-call phone from 17:00 to 08:00, and all weekend.

## A critical reading

Follow {sop_link}: call the customer the same day. If the technician is away, the covering technician decides.

> Never leave a critical result in an inbox overnight.
""", home, labels=["on-call", "meter"])
    note("Booking rules", """
| Visit | Length |
|---|---|
| Follow-up | 15 minutes |
| New customer | 30 minutes |
| Annual service | 45 minutes |

Book a longer visit when the customer brings a list. ~~Double-booking~~ is not allowed.
""", home, labels=["booking"])
    it = note("IT and systems", """
Accounts, devices and backups. Nova keeps every record in one database; see [[Backups]].
""", labels=["it"], notebook=it_book)
    note("Backups", """
A backup runs every night. To check one:

```
nova backup --to /backups/tonight
nova verify
```

Restores are done by IT only, and every restore is written to the track.
""", it, labels=["backup"])
    how = note("How we work", """
How the workshop does things day to day, written together. A page here is not controlled: when one has to be approved,
released and signed, a document author files it as a controlled document.
""", home, labels=["how-to"])
    note("Hand hygiene", """
## When

Clean your hands **before** touching a customer, **before** a clean or aseptic task, **after** contact with body
fluids, **after** touching a customer, and **after** touching their surroundings.

## How

1. Use alcohol hand rub unless your hands are visibly dirty.
2. Rub every surface of both hands for 20 to 30 seconds, until dry.
3. If your hands are visibly dirty, or after caring for a customer with diarrhoea, wash with soap and water for
   40 to 60 seconds, and dry with a single-use towel.

## Checklist for each room

- [x] Hand rub at the door and at the sink
- [x] Soap and paper towels stocked
- [ ] Poster at the sink

> [!note]
> Gloves are not a substitute for clean hands. Clean your hands before you put gloves on and after you take them off.
""", how, labels=["how-to", "infection control"])
    note("Cleaning the treatment rooms", """
## Between customers

1. Wipe the couch, the trolley top and anything the customer touched with a detergent wipe.
2. Change the couch roll.
3. Empty the sharps bin when it is three-quarters full.

## At the end of the day

| Surface | With | Who |
|---|---|---|
| Floors | mop and detergent | cleaner |
| Sinks and taps | detergent wipe | workshop assistant |
| Fridge (calibrations) | do not clean: report anything spilt | workshop assistant |
""", how, status="draft", labels=["how-to", "infection control"])


def everyone_writes(hub) -> None:
    """Every active person is a document author, as the notes tests have it (the shared dataset leaves it to the few)."""
    from nova.hub import member_ref
    hub.authz.write([("group:document-author", "member", member_ref(m["id"]))
                     for m in hub.members("person") if m["status"] == "active"])


def named(hub, title, rtype="Note"):
    """The record of ``rtype`` with this title."""
    return next(p for p in hub.records.search(rtype, limit=None) if p.get("title") == title)


@pytest.fixture
def notes(hub, server):
    """``(hub, server)`` with the notes built (a test module that uses it imports ``server`` from test_web too)."""
    dms_org(hub)
    everyone_writes(hub)
    return hub, server
