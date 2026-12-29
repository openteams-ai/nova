"""The invented organization of the core's lessons: a community centre with a handbook and a few jobs. Everyone and everything in it
is invented."""
from pathlib import Path

PACK = Path(__file__).with_name("core")
PEOPLE = (("david", "David Wilson", "coordinator"), ("sarah", "Sarah Martin", "staff"), ("emily", "Emily Clark", "staff"),
          ("michael", "Michael Roy", "staff"))

GUIDES = {
    "open-day": ("Running an open day", None, "An open day takes four weeks to get ready.\n\n## Four weeks before\n\n"
                 "Book the hall and ask who can help.\n\n## The day before\n\nSet up the hall and put the signs out."),
    "hall": ("Setting up the hall", "open-day", "Forty chairs in five rows, and two tables by the door.\n\n"
             "Keep both fire exits clear."),
    "visitors": ("Welcoming visitors", "open-day", "Two people at the door, from half an hour before it opens."),
    "rooms": ("Booking a room", None, "Ask at the desk. A room is held for a week without a deposit."),
}
JOBS = {
    "chairs": ("Set out the chairs for the open day", "Forty chairs in the hall, in five rows.", "2026-10-09"),
    "poster": ("Print the open day poster", "Twenty copies, for the doors and the library.", "2026-10-06"),
    "key": ("Return the spare hall key", "It goes back in the box at the desk.", "2026-10-07"),
}


def build(hub, lesson: str) -> dict:
    """The organization as ``lesson`` starts: ``{name: record id}`` of what is in it."""
    hub.install(str(PACK))
    installer = {"id": "pack:maple-street", "kind": "installer"}
    for mid, name, group in PEOPLE:
        hub._create_member(installer, {"id": mid, "name": name, "kind": "person", "roles": [group]})
    hub.authz.write([("organization:main", "owner", "member:david")])
    david, made = hub.member("david"), {}

    def make(key: str, kind: str, fields: dict) -> None:
        made[key] = hub.create_record(david, kind, fields)["id"]
    make("handbook", "Handbook", {"name": "Centre handbook"})
    for key, (title, under, body) in GUIDES.items():
        make(key, "Guide", {"title": title, "body": body, "owned_by": f"Handbook/{made['handbook']}",
                            **({"parent": f"Guide/{made[under]}"} if under else {})})
    for key, (what, about, due) in JOBS.items():
        make(key, "Job", {"what": what, "about": about, "due": due, "stage": "to-do"})
    return made
