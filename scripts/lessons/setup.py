"""The invented organization of the lessons that show how Nova is set up (#789): the community centre, with a group of caretakers and
nothing in Setup yet. Each of those lessons starts where the one before it ended, so ``build`` makes what the lessons before have made
(``STAGES``, in the order of the lessons). Everyone and everything in it is invented."""
import json
from pathlib import Path

from nova import approved, permission_lines, specifications, state_moves

PACK = Path(__file__).with_name("setup")
PEOPLE = (("david", "David Wilson", "coordinator"), ("sarah", "Sarah Martin", "coordinator"), ("emily", "Emily Clark", "staff"),
          ("michael", "Michael Roy", "caretakers"))
FILES = {}
WRITER, APPROVER = "david", "sarah"   # who writes a definition, and who approves it: never the same person

TYPE = {"id": "Repair", "key": "REP", "label": "Repair", "plural": "Repairs", "summary": "Something broken at the centre.",
        "title": "{what}", "owner": ["Space"],
        "field": [{"name": "what", "label": "What is broken", "type": "string", "required": True},
                  {"name": "where", "label": "Where", "type": "string"},
                  {"name": "urgent", "label": "How urgent", "type": "choice", "choices": ["low", "soon", "today"]},
                  {"name": "photo", "label": "Photo", "type": "attachment"}]}
WORKFLOW = {"id": "repair", "title": "Repair", "record": "Repair",
            "summary": "A caretaker takes the repair and does it; the coordinator looks at it.",
            "start": {"to": "reported"},
            "state": [{"id": "reported", "label": "Reported", "tone": "active",
                       "work": [{"id": "take", "title": "Take the repair", "kind": "task", "persons_only": True}]},
                      {"id": "fixing", "label": "Being repaired", "tone": "attention",
                       "work": [{"id": "repair", "title": "Repair it", "kind": "task", "persons_only": True}]},
                      {"id": "checked", "label": "Checked", "tone": "done", "terminal": True}],
            "edge": [{"id": "taken", "label": "I have it", "from": "reported", "to": "fixing"},
                     {"id": "repaired", "label": "Repaired", "from": "fixing", "to": "checked"},
                     {"id": "not-fixed", "label": "Not fixed yet", "from": "checked", "to": "fixing"}]}
SCREEN = {"id": "report-a-repair", "title": "Report a repair", "summary": "What somebody says who has found something broken.",
          "tab": [{"fields": ["what", "where", "urgent", "photo", "owned_by"]}]}
NAME = "Repairs"   # of the specifications, the space and the dashboard
EVERYONE = ["everyone"]
FIXERS = ["coordinator", "caretakers"]   # who moves a repair on, and back
LINES = [{"types": ["Repair"], "view": EVERYONE, "comment": "view", "create": EVERYONE, "edit": ["caretakers"], "move": FIXERS},
         {"types": ["Space"], "view": EVERYONE, "edit": ["coordinator"], "move": ["coordinator"]}]
SAFETY_CHECK = "Weekly safety check"
EVERY_MONDAY = "weekly mon 08:00"
DASHBOARD = {"id": "repairs", "title": NAME,
             "widget": [{"kind": "count", "title": "Open repairs", "type": "Repair", "where": "record.status != 'checked'"},
                        {"kind": "chart", "title": "Where they stand", "type": "Repair", "group_by": "status"}]}


class Centre:
    """What is made as the lessons go, each step by the person who would make it."""

    def __init__(self, hub):
        self.hub, self.made = hub, {}

    def who(self, mid: str) -> dict:
        return self.hub.member(mid)

    def propose(self, kind: str, doc: dict) -> int:
        text = json.dumps(doc)
        if kind == "workflow":
            return self.hub.propose_workflow(self.who(WRITER), text)["version"]
        return self.hub.propose(kind, self.who(WRITER), text)["version"]

    def approve(self, kind: str, doc: dict) -> None:
        version = self.propose(kind, doc)
        if kind == "workflow":
            table, key = self.hub.KINDS[kind]
            if self.hub.db[table].count({key: doc["id"]}) > 1:   # a change: the records there are stay as they are
                state_moves.say_for_version(self.hub, self.who(WRITER), doc["id"], version, False, {})
            self.hub.approve_workflow(self.who(APPROVER), doc["id"], version)
        else:
            self.hub.approve(self.who(APPROVER), kind, doc["id"], version)

    def keep(self, key: str, kind: str, fields: dict) -> str:
        """A record kept in Setup or in the space, by its ``Type/id``."""
        rid = self.hub.create_record(self.who(WRITER), kind, fields)["id"]
        self.made[key] = rid
        return f"{kind}/{rid}"

    def ref(self, key: str, kind: str) -> str:
        return f"{kind}/{self.made[key]}"

    def in_force(self, ref: str) -> None:
        self.hub.move_record(self.who(WRITER), ref, approved.REVIEW)
        self.hub.approve_record(self.who(APPROVER), ref, approved.IN_FORCE)

    def again(self, ref: str, **says) -> None:
        """A new version of a specification in force."""
        self.hub.move_record(self.who(WRITER), ref, approved.DRAFT)
        self.hub.update_record(self.who(WRITER), ref, says)
        self.in_force(ref)

    # -------------------------------------------------------------------------------------------- what each lesson makes
    def record_type(self) -> None:
        """The type, and who may see its records, said in the permission specification Standard: Nova's workflow editor offers only the
        types its writer may see, and nobody sees a new type's records until a specification says who."""
        self.approve("type", TYPE)
        lines = specifications.says(self.hub, permission_lines.STANDARD)["lines"]   # it has a line for the new type, naming nobody
        others = [{**x, "types": rest} for x in lines if (rest := [t for t in x["types"] if t != "Repair"])]
        self.again(permission_lines.STANDARD, lines=[*others, {"types": ["Repair"], "view": EVERYONE}])

    def workflow(self) -> None:
        self.approve("workflow", WORKFLOW)

    def screen(self) -> None:
        self.screen_version = self.propose("screen", SCREEN)   # it waits: the next lesson approves it

    def approval(self) -> None:
        self.hub.approve(self.who(APPROVER), "screen", SCREEN["id"], self.screen_version)

    def holds(self) -> None:
        self.records = self.keep("records", "RecordSpecification", {"name": NAME, "offers": "listed", "types": [{"type": "Repair"}]})
        self.in_force(self.records)

    def how_it_works(self) -> None:
        """Which workflow a Repair follows there: a workflow specification, written for the record specification."""
        self.in_force(self.keep("workflows", "WorkflowSpecification",
                                {"name": NAME, "record_specification": {"reference": self.records},
                                 "workflows": [{"type": "Repair", "workflow": WORKFLOW["id"]}]}))

    def what_is_filled_in(self) -> None:
        """Which screen a new Repair is reported on there: a screen specification, written for the record specification."""
        self.in_force(self.keep("screens", "ScreenSpecification",
                                {"name": NAME, "record_specification": {"reference": self.records},
                                 "screens": [{"type": "Repair", "action": "create", "screen": SCREEN["id"]}]}))

    def who_may(self) -> None:
        self.permissions = self.keep("permissions", "PermissionSpecification",
                                     {"name": NAME, "record_specification": {"reference": self.records}, "lines": LINES})
        self.in_force(self.permissions)

    def space(self) -> None:
        self.space_ref = self.keep("space", "Space", {"name": NAME, "description": "What is broken at the centre, and who has it.",
                                                      "permission_specification": {"reference": self.permissions}})  # (brings the rest)
        self.keep("repair", "Repair", {"what": "The back door does not close", "where": "Back hall", "urgent": "soon",
                                       "owned_by": {"reference": self.space_ref}})

    def clock(self) -> None:
        """The workflow starts a Repair by the clock, in each space that uses it."""
        make = {"id": "make", "title": "Make the safety check", "action": "record.create",
                "params": {"type": "Repair", "data": {"what": SAFETY_CHECK}}}
        self.approve("workflow", {**WORKFLOW, "trigger": {"schedule": EVERY_MONDAY, "in_spaces": True},
                                  "start": {**WORKFLOW["start"], "makes": "make", "do": [make]}})

    def dashboard(self) -> None:
        self.hub.save_view(self.who(WRITER), json.dumps(DASHBOARD), space=self.space_ref)


# the lessons in their order, each with what it makes: a lesson starts with all that those before it made
STAGES = (("how-nova-fits", ()), ("make-a-record-type", ("record_type",)), ("make-a-workflow", ("workflow",)),
          ("make-a-screen", ("screen",)), ("approve-a-change", ("approval",)), ("say-what-a-space-holds", ("holds",)),
          ("say-how-it-works", ("how_it_works",)),
          ("say-what-people-fill-in", ("what_is_filled_in",)), ("say-who-may", ("who_may",)), ("make-a-space", ("space",)),
          ("start-the-work", ("clock",)), ("make-a-dashboard", ("dashboard",)))


def build(hub, lesson: str) -> dict:
    """The organization as ``lesson`` starts: ``{name: record id}`` of the records in it. ``"all"``: with what every lesson makes."""
    hub.install(str(PACK))
    installer = {"id": "pack:maple-street", "kind": "installer"}
    for mid, name, group in PEOPLE:
        hub._create_member(installer, {"id": mid, "name": name, "kind": "person", "roles": [group]})
    hub.authz.write([("organization:main", "owner", "member:david")])
    centre = Centre(hub)
    for name, makes in STAGES:
        if name == lesson:
            break
        for what in makes:
            getattr(centre, what)()
    return centre.made
