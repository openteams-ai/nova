"""Specifications for the tests that need some: equipment loans kept in spaces, lent by hand or by post, each with notes (all invented)."""
import hashlib
import json
import re
from urllib.parse import urlencode

from conftest import M
from nova import approved, permission_lines, plain, remarks, space_choice, specification_pick, specifications
from nova.hub import member_ref
from nova.web.server import App
from test_carried_workflow import BY_HAND, POSTED, UNSAID
from test_check_together import FLOW, in_force
from test_module_added_pages import _at
from test_type_form_roundtrip import _Posted

RECORDS = "RecordSpecification"
WORKFLOWS, SCREENS = "WorkflowSpecification", "ScreenSpecification"   # each written for a record specification (#785)
STD = f"{RECORDS}/standard"
HOME = {"owner": ["Space"]}
NOTE = {"id": "LoanNote", "label": "Loan note", "plural": "Loan notes", "scheme": "workshop-service", "title": "{words}", "owner": ["EquipmentLoan"],
        "field": [{"name": "words", "label": "Words", "required": True}]}
SKETCH = {**NOTE, "id": "Sketch", "label": "Sketch", "plural": "Sketches", "owner": ["Space"]}


def without_plain(hub, *types) -> None:
    """The types ``types``, not made yet, are looked at already: they are given no workflow (``nova/plain.py``), for a test of what a type
    with no states does."""
    hub.db.set_setting(plain.GIVEN, sorted({*(hub.db.get_setting(plain.GIVEN) or []), *types}))


def lending(hub):
    """Loans, their notes and sketches are kept in spaces; loans are lent by hand, and a workflow for the post is in force beside it. Rana
    makes spaces."""
    in_force(hub, ("type", {**UNSAID, **HOME}), ("workflow", FLOW), ("type", {**BY_HAND, **HOME}), ("workflow", POSTED), ("type", NOTE),
             ("type", SKETCH))
    hub.authz.write([("group:document-controller", "member", member_ref("rana"))])
    return hub


def draft(hub, kind: str, who: str = "liam", **says) -> str:
    offers = {"offers": "listed" if "types" in says else "every"} if kind == RECORDS else {}
    if kind in (WORKFLOWS, SCREENS) and hub.record_type(kind).field("record_specification") is not None:
        says = {"record_specification": {"reference": STD}, **says}
    return f"{kind}/{hub.create_record(M(hub, who), kind, {'name': 'Yard', **offers, **says})['id']}"


def approve(hub, ref: str, who: str = "amara", by: str = "liam") -> str:
    hub.move_record(M(hub, by), ref, approved.REVIEW)
    hub.approve_record(M(hub, who), ref, approved.IN_FORCE)
    return ref


def retire(hub, ref: str, by: str = "liam", who: str = "amara", comment: str = "Not wanted") -> None:
    """Retired by two people: one asks, a second agrees."""
    for actor in (by, who):
        hub.move_record(M(hub, actor), ref, approved.RETIRED, comment=comment)


def change(hub, ref: str, by: str = "liam", **says) -> str:
    """A change of one in force, written and not approved."""
    hub.move_record(M(hub, by), ref, approved.DRAFT)
    hub.update_record(M(hub, by), ref, says)
    return ref


def offers(*types) -> list[dict]:
    return [{"type": t} for t in types]


def follows(**workflows) -> list[dict]:
    return [{"type": t, "workflow": w} for t, w in workflows.items()]


def space(hub, name: str = "Yard", who: str = "rana", **by) -> str:
    """A space, set up by Nova's standard specifications but for those given (``record_specification="Type/id"``,
    ``permission_specification=…``): by the space specification that names them (:func:`space_specification`)."""
    given = picking(hub, {k: {"reference": v} if v else v for k, v in by.items()})
    says = {**hub.space_defaults("Space", given), **given}
    return f"Space/{hub.create_record(M(hub, who), 'Space', {'name': name, **{k: v for k, v in says.items() if v}})['id']}"


def space_specification(hub, **named) -> str:
    """The space specification in force that names ``named`` (``permission_specification="Type/id"`` and so on, as references or as a record
    says them); where only a record specification is named, the permission specification written for it (:func:`written_for`), and where
    none is, the record specification the others are written for. Written the first time it is asked for, as Nova brings one (nothing is
    signed). Standard, where it names all of that."""
    names = specifications.NAMES
    named = {k: v["reference"] if isinstance(v, dict) else v for k, v in named.items() if v}
    records = named.get(names[RECORDS]) or next(
        (to for k, v in named.items() if (to := permission_lines.linked(specifications.says(hub, v) or {}))), STD)
    four = {**named, names[RECORDS]: records}
    four.setdefault(names[specifications.PERMISSIONS], written_for(hub, records))
    standard = f"{specifications.SPACE}/standard"
    said = specifications.says(hub, standard) or {}
    if set(four) <= set(names.values()) and all((said.get(k) or {}).get("reference") == v for k, v in four.items()):
        return standard
    rid = "of-" + hashlib.sha256(json.dumps(four, sort_keys=True).encode()).hexdigest()[:12]
    if hub.records.read(specifications.SPACE, rid) is None:
        with hub._definitions_change():
            approved.put(hub, [(specifications.SPACE, rid, {"name": f"Set-up {rid[3:]}", **{k: {"reference": v} for k, v in four.items()}})])
        hub._request_forgets()
    return f"{specifications.SPACE}/{rid}"


def picking(hub, says: dict, rtype: str = "Space") -> dict:
    """``says`` of a new space, with what it names one by one (``…_specification``) named by the one space specification that has it all."""
    fields = specifications.fields_of(hub.record_type(rtype))
    old = {k: v for k, v in says.items() if k in specifications.NAMES.values()}
    if specifications.SPACE not in fields:   # as before #791: a record specification is named by the permission specification written for it
        perm = specifications.NAMES[specifications.PERMISSIONS]
        if OLD in says and perm not in says and hub.record_type(rtype).field(OLD) is None:
            says = {**{k: v for k, v in says.items() if k != OLD}, perm: {"reference": written_for(hub, says[OLD])}}
        return says
    if not old:
        return says
    rest = {k: v for k, v in says.items() if k not in old}
    if not any(old.values()):
        return rest
    return {**rest, fields[specifications.SPACE]["name"]: {"reference": space_specification(hub, **old)}}


OLD = "record_specification"


def as_then(doc: dict) -> None:
    """The type of spaces with a permission specification of its own, as before a space named a space specification (#791)."""
    doc["field"] = [f for f in doc["field"] if f["name"] != "space_specification"]
    if not any(f["name"] == "permission_specification" for f in doc["field"]):
        doc["field"].append({"name": "permission_specification", "label": "Permission specification", "type": "reference",
                             "target": [permission_lines.TYPE], "required": True})


def add_the_field(hub):
    """The type of spaces as it was when a space named a record specification beside its permission specification, and no space specification."""
    doc = remarks.raw(hub._active_row("type", "Space")["source"])
    as_then(doc)
    doc["field"] += [{"name": OLD, "label": "Record specification", "type": "reference", "target": [RECORDS], "required": True}]
    in_force(hub, ("type", doc))


def written_for(hub, records: str | dict) -> str:
    """The permission specification with Standard's lines that is written for the record specification ``records``, in force; made the first
    time it is asked for, as Nova brings one (nothing is signed). Asked again, it says Standard's lines as they are then."""
    records = records["reference"] if isinstance(records, dict) else records
    rid = records.partition("/")[2]
    ref = permission_lines.STANDARD if rid == "standard" else f"{permission_lines.TYPE}/for-{rid}"
    if rid != "standard":
        lines = specification_pick._lines(hub, permission_lines.STANDARD, specifications.says(hub, permission_lines.STANDARD)["lines"])
        if hub.records.read(*ref.split("/")) is None:
            with hub._definitions_change():
                approved.put(hub, [(permission_lines.TYPE, ref.partition("/")[2], {
                    "name": f"For {(specifications.says(hub, records) or {}).get('name') or rid}",
                    permission_lines.LINK: {"reference": records}, "lines": lines})])
                hub.db.set_setting(permission_lines.COPIES, {**(hub.db.get_setting(permission_lines.COPIES) or {}), ref: permission_lines.STANDARD})
        elif specifications.says(hub, ref)["lines"] != lines:
            with hub._definitions_change():
                approved.put_again(hub, ref, {"lines": lines}, "Standard says other lines now")
        hub._request_forgets()
    return ref


def again(hub) -> None:
    """``written_for`` once more for each it made, so that they have lines for the types that came since, as Standard has."""
    for row in list(hub.db.records.find({"type": permission_lines.TYPE}, fields=["_id", "data"])):
        if row["_id"].partition("/")[2].startswith("for-"):
            written_for(hub, permission_lines.linked(row["data"]))


def following(hub, at: str, **others) -> str:
    """The space specification that names what the space ``at`` follows but for ``others`` (``permission_specification="Type/id"`` and so
    on): what a space is given to follow one of them in place of the one it does. With a permission specification written for another
    record specification go that one, and no workflow or screen specification but those given."""
    names, rec = specifications.NAMES, hub.records.read(*at.split("/"))
    now = {name: specifications.followed(hub, k, rec) for k, name in names.items()}
    if (to := others.get(names[specifications.PERMISSIONS])) and \
            (permission_lines.linked(specifications.says(hub, to) or {}) or STD) != now[names[RECORDS]]:
        now = {}
    return space_specification(hub, **{**now, **others})


def use(hub, at: str, records: str, by: str = "rana", who: str = "amara") -> None:
    """The space ``at`` follows the specification ``records`` from now on, proposed and approved: a workflow specification, or a record
    specification, by the permission specification that is written for it."""
    others = {"workflow_specification": records} if records.partition("/")[0] == WORKFLOWS \
        else {"permission_specification": written_for(hub, records)}
    hub.propose_space_permissions(M(hub, by), at, following(hub, at, **others))
    hub.approve_policy(M(hub, who), space_choice.KIND, at, hub.policy_pending(space_choice.KIND, at)["version"])


def text(doc: dict) -> str:
    return json.dumps(doc)


# ------------------------------------------------------------------------------------------------ the form of one, as a browser without scripts has it
def browser_form(hub, who: str, path: str) -> dict[str, list[str]]:
    """What a browser without scripts sends of the record form at ``path`` when nothing in it was touched."""
    code, _, said = App(hub, dev=False).handle("GET", path, _at(hub, who), b"")
    page = said.decode()
    assert code == 200, (code, page[:300])
    action = path.partition("?")[0].removesuffix("/new")
    form = re.search(rf'<form method="post" action="{re.escape(action)}(?:/edit)?"(?: enctype="[^"]*")? class="card stack.*?</form>', page, re.S)
    posted = _Posted()
    posted.feed(re.sub(r"<template>.*?</template>", "", form.group(0), flags=re.S))   # (what is in one is for a script: no browser sends it)
    return posted.fields


def send(hub, who: str, path: str, fields: dict) -> str:
    """The form sent: the address the browser is led to."""
    code, head, said = App(hub, dev=False).handle("POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}),
                                                  urlencode([(k, v) for k, vs in fields.items() for v in (vs if isinstance(vs, list) else [vs])]).encode())
    page = said.decode()
    assert code == 303, re.sub(r"<[^>]+>", " ", page[page.find('role="alert"'):][:600])
    return {k.lower(): v for k, v in dict(head).items()}["location"]


def held(hub, ref: str) -> dict:
    return hub.records.read(*ref.split("/"))


THREE = ("permission_specification", "workflow_specification", "screen_specification")


def as_before_791(hub):
    """The type of spaces as it was when a space named its permission, workflow and screen specification."""
    doc = remarks.raw(hub._active_row("type", "Space")["source"])
    at = next(i for i, f in enumerate(doc["field"]) if f["name"] == "space_specification")
    doc["field"][at:at + 1] = [{"name": n, "label": n.replace("_", " ").capitalize(), "type": "reference",
                               "target": [f"{n.split('_')[0].capitalize()}Specification"], **({"required": True} if n == THREE[0] else {})}
                              for n in THREE]
    in_force(hub, ("type", doc))
