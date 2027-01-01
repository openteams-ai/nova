"""What the document-package tests share (dms 15: templates, document packages, making a tree again). Everything is invented
and built in code: Word, Excel and PDF files are a few bytes of zip or text, never a binary kept in the repository."""
from builders import dms as dms_data
import io
import json
import zipfile

from conftest import M, item_for, snapshot_onto
from test_module_workflows import install, open_run

MAIN = {
    "docx": ("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
    "dotx": ("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"),
    "xlsx": ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
    "xltx": ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml"),
}
MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pdf": "application/pdf"}
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}   # what a retry or an upgrade runs as


def office(ext: str, words: str = "Hello") -> bytes:
    """A Word or Excel file (or its template) as a zip of the few parts that matter here: the main part and its content type.
    A template is one the ``dms.template-file`` check accepts: a .dotx with a text field, an .xltx with its fill-in names
    (the builders of the template tests)."""
    if ext == "dotx":
        from test_dms_templates import dotx, para, sdt
        return dotx(para(words.capitalize()), para("Name: ", sdt(1, "name", "Name")))
    if ext == "xltx":
        from test_dms_xlsx_fill import book
        return book(template=True)
    part, ctype = MAIN[ext]
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   f'relationships+xml"/><Override PartName="/{part}" ContentType="{ctype}"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   f'relationships"><Relationship Id="rId1" Type="officeDocument" Target="{part}"/></Relationships>')
        z.writestr(part, f"<root>{words}</root>")
    return b.getvalue()


def content_type_of(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read("[Content_Types].xml").decode()


def pdf(words: str = "Instructions") -> bytes:
    return f"%PDF-1.4\n1 0 obj<</Title({words})>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n".encode()


def ref(r: dict) -> str:
    return f"{r['resourceType']}/{r['id']}"


def link(r) -> dict:
    return {"reference": r if isinstance(r, str) else ref(r)}


def target(r):
    """A reference as stored: its text."""
    return r.get("reference") if isinstance(r, dict) else r


# A type that sits in a space or under its own kind, one day done for good: a page kept beside folders and documents (#572).
ERRAND = {"id": "Errand", "extends": "Page", "owner": ["Space", "Errand"], "key": "ERD", "label": "Errand", "plural": "Errands",
          "scheme": "documents",
          "field": [{"name": "parent", "type": "reference", "target": ["Errand"], "rel": "parent"},
                    {"name": "status", "type": "choice", "choices": ["open", "done"]}],
          "lifecycle": {"terminal": ["done"], "field": "status", "initial": "open", "final": ["done"], "transition": [{"from": ["open"], "to": "done"}]}}


def in_force(h, *types: dict) -> None:
    """Record types proposed and approved, in the organization's own hand."""
    for t in types:
        h.approve(M(h, "amara"), "type", t["id"], h.propose("type", M(h, "rana"), json.dumps(t))["version"])


def errand(h, title: str, owner, **more) -> dict:
    return h.create_record(M(h, "rana"), "Errand", {"title": title, "owned_by": link(owner), **more})


def build_dms(h) -> None:
    install(h, "dms")
    dms_data.build(h)
    h.set_roles(M(h, "rana"), "sam", ["document-author", "agent-sponsor"])   # an author who is no controller: sam builds, the controllers release


def cards(h, who: str, ref_: str) -> str:
    """The cards beside the page of ``ref_`` as ``who`` is given it, "" with none."""
    import re

    from test_module_added_pages import _get
    _, found, after = _get(h, who, f"/records/{ref_}").partition('<div class="rec-cards">')
    deep = 1
    for m in re.finditer(r"<(/?)div\b", after) if found else ():
        deep += -1 if m[1] else 1
        if not deep:
            return after[:m.start()]
    return ""


def space(h, name="Templates") -> dict:
    return h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": name})


def folder(h, who: str, title: str, owner) -> dict:
    return h.create_record(M(h, who), "DocumentFolder", {"title": title, "owned_by": link(owner), "parent": link(owner)}
                           if not str(owner if isinstance(owner, str) else ref(owner)).startswith(("Space/", "DocumentSpace/"))
                           else {"title": title, "owned_by": link(owner)})


def doc(h, who: str, title: str, owner, file: tuple[str, bytes] | None = None, **more) -> dict:
    actor = M(h, who)
    holder = owner if isinstance(owner, str) else ref(owner)
    data = {"title": title, "owned_by": link(holder), **more}
    if not holder.startswith(("Space/", "DocumentSpace/")):
        data["parent"] = link(holder)
    if file:
        name, raw = file
        data["file"] = h.add_file(actor, "Document", raw, name, MIME.get(name.rsplit(".", 1)[-1], "application/octet-stream"))
    return h.create_record(actor, "Document", data)


def template(h, who: str, title: str, owner, keeper: str | None = None, **more) -> dict:
    holder = owner if isinstance(owner, str) else ref(owner)
    data = {"title": title, "owned_by": link(holder), "keeper": keeper or who, **more}
    if not holder.startswith(("Space/", "DocumentSpace/")):
        data["parent"] = link(holder)
    return h.create_record(M(h, who), "Template", data)


def proposal_template(h, who: str = "sam", where=None) -> dict:
    """A template of three levels with a Word template, a Word file, an Excel template and a PDF. Returns its refs by name."""
    where = where or space(h)
    t = template(h, who, "Proposal pack", where)
    vol1 = folder(h, who, "Volume 1", t)
    deep = folder(h, who, "Annexes", vol1)
    vol2 = folder(h, who, "Volume 2", t)
    out = {"where": ref(where), "template": ref(t), "vol1": ref(vol1), "deep": ref(deep), "vol2": ref(vol2)}
    out["cover"] = ref(doc(h, who, "Cover letter", t, ("Cover letter.dotx", office("dotx", "cover"))))
    out["tech"] = ref(doc(h, who, "Technical volume", vol1, ("Technical.docx", office("docx", "tech"))))
    out["annex"] = ref(doc(h, who, "Annex A", deep, ("Annex.pdf", pdf("annex"))))
    out["cost"] = ref(doc(h, who, "Cost volume", vol2, ("Cost.xltx", office("xltx", "cost"))))
    out["notes"] = ref(doc(h, who, "Notes", vol2))
    return out


def decide(h, tpl_ref: str, outcome: str, who: str = "amara", note: str | None = None, workflow: str = "dms-template",
           step: str = "approve") -> None:
    run = open_run(h, workflow, tpl_ref)
    i = item_for(h, run, step)
    h.engine.claim(M(h, who), i)
    h.engine.decide(M(h, who), i, outcome, note)


def release_document(h, r, controller: str = "amara") -> None:
    """One document through its own review: whoever wrote it sends it (with a file, which a document needs to be sent) and a controller who
    did not write it approves it."""
    r = r if isinstance(r, str) else ref(r)
    if status(h, r) == "draft":
        author = next((a for a in sorted(h.revision_authors(r)) if ":" not in a), None) or read(h, r)["keeper"]   # a workflow sends nothing
        if not read(h, r).get("file"):
            h.update_record(M(h, author), r, {"file": h.add_file(M(h, author), "Document", pdf(), "Page.pdf", MIME["pdf"])})
        h.update_record(M(h, author), r, {"status": "review", "change_summary": read(h, r).get("change_summary") or "Written"})
    decide(h, r, "approve", next(c for c in (controller, "amara", "rana") if c not in h.revision_authors(r)), workflow="dms-document")


def revise_document(h, r, who: str = "sam", **data) -> None:
    """A released document opened for revision by ``who``, and changed (``data``)."""
    h.update_record(M(h, who), r, {"status": "draft", "revision_reason": "Something to change"})
    h.update_record(M(h, who), r, data)


def release_contents(h, pkg_ref: str, controller: str = "amara") -> None:
    """Each document a template or a package holds that is not finished yet, released by itself (#76): before it goes for review."""
    for r in h.package_contents(pkg_ref):
        if r.startswith("Document/") and status(h, r) in ("draft", "review"):
            release_document(h, r, controller)


def release(h, tpl_ref: str, who: str = "sam", controller: str = "amara") -> None:
    """Release each document in it, send it for review (by whoever holds it) and have a controller release it."""
    release_contents(h, tpl_ref, controller)
    h.update_record(M(h, who), tpl_ref, {"status": "review"})
    decide(h, tpl_ref, "approve", controller)


def take_off_gate(h, workflow: str) -> None:
    """The organization's own version of ``workflow``, whose approval no longer waits for what is under the record."""
    from pathlib import Path
    wf = json.loads((Path(__file__).parent.parent / f"modules/dms/workflows/{workflow}.json").read_text())
    way = next(e for e in wf["edge"] if e["id"] == "approve")
    way["gates"] = [g for g in way["gates"] if g["gate"] != "under-finished"]
    h.approve_workflow(M(h, "amara"), workflow, h.propose_workflow(M(h, "rana"), json.dumps(wf), "released together")["version"])


def status(h, r) -> str:
    return h.records.read(*(r if isinstance(r, str) else ref(r)).split("/", 1))["status"]


def read(h, r) -> dict:
    return h.records.read(*(r if isinstance(r, str) else ref(r)).split("/", 1))


def lib(h):
    """The dms module's lib/folders.py as it runs in this hub."""
    return next(m for m in h.pack.modules if m.id == "dms").module.lib.folders


def package(h, title: str, owner, who: str = "sam") -> dict:
    holder = owner if isinstance(owner, str) else ref(owner)
    data = {"title": title, "owned_by": link(holder), "keeper": who}
    if not holder.startswith(("Space/", "DocumentSpace/")):
        data["parent"] = link(holder)
    return h.create_record(M(h, who), "DocumentPackage", data)


def tree_of(h, root: str) -> dict:
    """What is below ``root``, by its path of titles: {path: record}."""
    out = {}

    def walk(ref_, path):
        for c in h.owned_directly(ref_):
            rec = h.records.read(*c.split("/", 1))
            out[path + (rec["title"],)] = rec
            walk(c, path + (rec["title"],))
    walk(root, ())
    return out


def output_of(h, run: dict, step: str = "make") -> dict:
    """What a run's automation step answered (the action's own output), or the failure's words."""
    for e in h.db.events.find({"run_id": run["id"], "action": "action.ran"}, sort=[("seq", 1)]):
        if e["data"].get("step") == step:
            return e["data"]["output"]
    state = h.engine.run(run["id"])["steps"].get(step) or {}
    raise AssertionError(f"{step} did not run: {state}")


def use(h, tpl_ref: str, title: str = "Made from the template", where=None, keeper: str = "sam", who: str = "sam"):
    """Start Use this template as ``who``: ``(the run, what dms.use-template answered)``."""
    where = where or space(h, f"Work for {title}")
    run = h.engine.start(M(h, who), "dms-use-template", record=tpl_ref, inputs={
        "where": where if isinstance(where, str) else ref(where), "title": title, "keeper": keeper})
    return run, output_of(h, run)


def from_folder(h, folder_ref: str, title: str = "A new template", where=None, who: str = "rana"):
    where = where or space(h, f"Templates for {title}")
    run = h.engine.start(M(h, who), "dms-folder-to-template", record=folder_ref, inputs={
        "where": where if isinstance(where, str) else ref(where), "title": title})
    return run, output_of(h, run)
