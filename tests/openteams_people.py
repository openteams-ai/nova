"""The seven people and the analyst agent the OpenTeams overlay once named in its pack.json, for tests that need an
organization with people in it. The overlay names none now (people come from Tapas, or ``nova init --owner``): a test that
wants these builds them on the installed overlay with ``add_people(hub)``. Invented data, never the overlay's."""

import json

PEOPLE = json.loads(r'''[
 {
  "id": "sophie",
  "name": "Sophie Tremblay",
  "title": "Managing director",
  "groups": [
   "director",
   "sbir-manager"
  ],
  "owner": true
 },
 {
  "id": "ethan",
  "name": "Ethan Bouchard",
  "title": "Senior engineer",
  "groups": [
   "sbir-sme",
   "document-author",
   "document-controller"
  ]
 },
 {
  "id": "chloe",
  "name": "Chloe Campbell",
  "title": "Engineer",
  "remark": "Holds document-author as well: the SME keeps the submission made for their topic and prepares and edits its documents (the package workflow gives its first task to its keeper only when the keeper holds the role). Owner decision 2026-12-10.",
  "groups": [
   "sbir-sme",
   "document-author"
  ]
 },
 {
  "id": "noah",
  "name": "Noah Wilson",
  "title": "Engineer",
  "remark": "Holds document-author as well: the SME keeps the submission made for their topic and prepares and edits its documents (the package workflow gives its first task to its keeper only when the keeper holds the role). Owner decision 2026-12-10.",
  "groups": [
   "sbir-sme",
   "document-author"
  ]
 },
 {
  "id": "hannah",
  "name": "Hannah Roy",
  "title": "Engineer",
  "remark": "Holds document-author as well: the SME keeps the submission made for their topic and prepares and edits its documents (the package workflow gives its first task to its keeper only when the keeper holds the role). Owner decision 2026-12-10.",
  "groups": [
   "sbir-sme",
   "document-author"
  ]
 },
 {
  "id": "daniel",
  "name": "Daniel MacDonald",
  "title": "Director of delivery",
  "groups": [
   "director",
   "sbir-manager"
  ]
 },
 {
  "id": "priya",
  "name": "Priya Singh",
  "title": "Engagement lead",
  "groups": [
   "sbir-lead",
   "document-author",
   "document-controller"
  ]
 },
 {
  "id": "sbir-analyst",
  "kind": "agent",
  "name": "SBIR analyst agent",
  "title": "Reviews each month's new SBIR topics against what the company has done, and fills the submission for each topic taken",
  "sponsor": "sophie",
  "groups": [
   "sbir-analyst"
  ],
  "profile": {
   "model": "anthropic/claude-sonnet-5-5",
   "max_risk": "low",
   "skills": [
    "openteams-sbir-review",
    "openteams-sbir-fill"
   ],
   "thinking": "high"
  }
 }
]''')


def add_people(hub, *, only=None):
    """Make the people (sophie, the owner, first) and then the analyst agent they sponsor, as the install once did. ``only``:
    the ids to make."""
    from nova.hub import member_ref
    installer = {"id": f"pack:{hub.pack.id}", "kind": "installer"}
    for m in sorted(PEOPLE, key=lambda m: m.get("kind", "person") != "person"):
        if only is not None and m["id"] not in only:
            continue
        hub._create_member(installer, {**m, "roles": list(m["groups"]), **{k: v for k, v in m.items() if k != "groups"}})
        if m.get("owner"):
            hub.authz.write([("organization:main", "owner", member_ref(m["id"]))])


def install_with_people(hub, name="openteams", *, demo=False):
    """``hub.install`` of the overlay, then its old people, then (``demo``) the overlay's demo script, in the order the install
    once did them."""
    from nova import overlay_scripts
    hub.install(name)
    add_people(hub)
    if demo:
        overlay_scripts.run_demo(hub.pack, hub)
