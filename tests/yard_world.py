"""A yard with sites, some of them private, and jobs at every depth under them: what the tests of a picture's data are drawn from.
Three types of a workshop's own (invented), so nothing here is a module's. Amara reads everything and is on every site; Liam reads
every type and is on no private site; Jo may not read a job's cost (its scheme is not theirs)."""
from conftest import M, limit_field

YARD = """id = "Yard"
label = "Yard"
plural = "Yards"
key = "YRD"
scheme = "workshop-visits"
title = "{name}"
[[field]]
name = "name"
required = true
"""
SITE = """id = "Site"
label = "Site"
plural = "Sites"
key = "SIT"
scheme = "workshop-visits"
owner = ["Yard"]
title = "{name}"
[members]
field = "people"
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "people"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
"""
JOB = """id = "Job"
label = "Job"
plural = "Jobs"
key = "JOB"
scheme = "workshop-visits"
owner = ["Site", "Job"]
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["todo", "in-hand", "done", "dropped"]
[[field]]
name = "due"
type = "date"
[[field]]
name = "seen"
type = "datetime"
[[field]]
name = "points"
type = "number"
[[field]]
name = "cost"
type = "decimal"
scale = 2
unit = "CAD"
[[field]]
name = "who"
type = "member"
[[field]]
name = "tags"
type = "string"
list = true
[[field]]
name = "urgent"
type = "boolean"
[[field]]
name = "helps"
label = "Helps"
type = "reference"
target = ["Site"]
[[field]]
name = "notes"
type = "markdown"
[lifecycle]
field = "status"
initial = "todo"
gone = ["dropped"]
terminal = ["done", "dropped"]
labels = { todo = "To do" }
[[lifecycle.transition]]
from = ["todo"]
to = "in-hand"
[[lifecycle.transition]]
from = ["in-hand"]
to = "done"
[[lifecycle.transition]]
from = ["todo", "in-hand"]
to = "dropped"
"""


def approved(hub, src: str) -> None:
    tid = src.split('"')[1]
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def at(ref: str) -> dict:
    return {"reference": ref}


class Yard:
    """``yard``: an open site (``open``), one Amara keeps private (``shut``) and one more yard (``other``) with a site of its own."""

    def __init__(self, hub):
        self.hub = hub
        for src in (YARD, SITE, JOB):
            approved(hub, src)
        limit_field(hub, "Job", "cost", "workshop-service")   # what a job cost: not for whoever only reads jobs
        self.yard, self.other = self.make("Yard", name="North yard"), self.make("Yard", name="South yard")
        self.open = self.make("Site", name="Open site", owned_by=at(self.yard))
        self.shut = self.make("Site", name="Shut site", owned_by=at(self.yard), people=["amara"], private=True)
        self.far = self.make("Site", name="Far site", owned_by=at(self.other))

    def make(self, kind: str, *, by: str = "amara", **data) -> str:
        r = self.hub.create_record(M(self.hub, by), kind, data)
        return f"{r['resourceType']}/{r['id']}"

    def job(self, title: str, under: str, *moves: str, **data) -> str:
        ref = self.make("Job", title=title, owned_by=at(under), **data)
        for state in moves:
            self.hub.update_record(M(self.hub, "amara"), ref, {"status": state}, comment="Not needed" if state == "dropped" else None)
        return ref

    def fill(self) -> "Yard":
        """Five jobs under the open site (two of them under another), two in the shut one and one in the other yard."""
        roof = self.job("Roof", self.open, "in-hand", due="2026-01-10", points=3, cost="10.10", who="sam", tags=["red", "blue"], urgent=True,
                        seen="2026-01-10T09:30:00Z", helps=at(self.open))
        self.job("Tiles", roof, "in-hand", "done", due="2026-03-05", points=5, cost="20.20", who="jo", helps=at(self.far))
        self.job("Gutter", roof, due="2026-03-20", points=2.5, cost="30.30", who="sam", helps=at(self.shut))
        self.job("Door", self.open, due="2026-04-01", points=1, urgent=False)
        self.job("Sign", self.open)
        self.job("Safe", self.shut, points=100, cost="1000.00", due="2026-03-09")
        self.job("Lock", self.shut, points=100, cost="1000.00")
        self.job("Fence", self.far, points=7)
        return self
