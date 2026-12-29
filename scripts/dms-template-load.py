#!/usr/bin/env python3
"""Load a local folder tree into a Nova as one dms Template, released at revision 1.

It holds no content: the folder is an argument, and it works on any organization that has the `dms` module. The folder's
subfolders become the template's document folders (in their order, each under its parent), and each file in them becomes a
Document, kept by the starter, with the file attached as it is (never converted). The template is made in a document space
(``--space``, made once, by the person who releases) as a draft kept by the starter; then, by the `dms-template` workflow's
own edges, the starter sends each document for review and ``--release-by`` (a different person, a document controller) approves
it, and then the template the same way: a template is released only once every document in it is. The first release is revision 1. Nothing is written as a state.

    scripts/dms-template-load.py FOLDER --starter <person> --release-by <other person> [--title T] [--space S]
        [--type T] [--value field=value ...] [--state DIR] [--dry-run]

* title: ``--title``, else the folder's name; file titles are the file names without their extension.
* Idempotent: a Template with the title that is not withdrawn is left as it is and reported. One that was never
  released (no revision yet, left part-way in draft or review) is walked on to released when ``--release-by`` is given;
  one that has been released once is never touched again, whatever it is now (a revision in progress is somebody's work).
  Running it twice changes nothing.
* type: ``--type`` is the record type the template is made as (a type of the dms template family; default ``Template``).
  ``--value field=value`` (repeatable) sets one of that type's own fields. A value written ``Type:field=X`` (``site=Site:name=North Camp``)
  is the reference of the one ``Type`` record whose ``field`` is X; none, or several, stops the load.
* Without ``--release-by`` the template stays a draft. With it, a template that does not end up released stops the load
  (exit status 1).

Prints ids, statuses and counts only: never a title or a file's name.
"""
from __future__ import annotations

import argparse
import mimetypes
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TYPES = {  # what the standard library may not know
    ".dotx": "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xltx": "application/vnd.openxmlformats-officedocument.spreadsheetml.template",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".potx": "application/vnd.openxmlformats-officedocument.presentationml.template",
    ".pdf": "application/pdf",
}


class Stop(Exception):
    """The load cannot go on; the words say why."""


def _norm(s) -> str:
    return " ".join(str(s or "").split())


def _ref(rtype: str, rec: dict) -> str:
    return f"{rtype}/{rec['id']}"


REFERENCE = re.compile(r"^([A-Za-z]\w*):(\w+)=(.+)$")


def resolve(hub, text: str):
    """A ``--value``'s text as a field value: ``Type:field=X`` becomes ``{"reference": "Type/<id>"}`` (the one record of that type
    whose field is X, spaces aside); any other text stays as it is. Raises Stop, in words, for none or for several."""
    m = REFERENCE.match(text.strip())
    if m is None:
        return text
    rtype, fname, want = m[1], m[2], _norm(m[3])
    if hub.record_type(rtype) is None:
        raise Stop(f"there is no record type {rtype}")
    found = sorted((r for r in hub.records.search(rtype, limit=None) if _norm(r.get(fname)) == want), key=lambda r: str(r["id"]))
    if not found:
        raise Stop(f"there is no {rtype} whose {fname} is {want}: make it first")
    if len(found) > 1:
        raise Stop(f"{len(found)} {rtype} records have {fname} {want}: it must name one")
    return {"reference": _ref(rtype, found[0])}


def values_of(hub, pairs) -> dict:
    """``["field=value", ...]`` as the fields they set, each value through ``resolve``."""
    out = {}
    for pair in pairs or []:
        name, eq, text = pair.partition("=")
        if not eq or not name.strip():
            raise Stop("--value is field=value")
        out[name.strip()] = resolve(hub, text)
    return out


def tree_of(root: Path) -> tuple[list[str], list[Path]]:
    """(folders as relative paths, parents before children; files, in a stable order), hidden and lock files left out."""
    def keep(p: Path) -> bool:
        return not any(part.startswith((".", "~$")) for part in p.relative_to(root).parts) and not p.is_symlink()
    key = lambda p: [s.lower() for s in p.relative_to(root).parts]  # noqa: E731
    folders = sorted((p for p in root.rglob("*") if p.is_dir() and keep(p)), key=key)
    files = sorted((p for p in root.rglob("*") if p.is_file() and keep(p)), key=key)
    return [p.relative_to(root).as_posix() for p in folders], files


def _status(hub, ref: str) -> str:
    rtype, rid = ref.split("/", 1)
    return hub.records.read(rtype, rid)["status"]


def _decide(hub, workflow: str, ref: str, releaser: dict, outcome: str, note: str) -> None:
    """The releaser takes the open approval of ``ref`` in ``workflow``, if there is one, and answers it."""
    for run in hub.db.runs.find({"workflow_id": workflow, "record": ref, "status": "running"}):
        item = hub.db.items.find_one({"run_id": run["id"], "step_id": "approve", "kind": {"$ne": "notice"},
                                      "status": {"$in": ["open", "claimed"]}}, sort="n")
        if item is not None:
            hub.engine.claim(releaser, item["id"])
            hub.engine.decide(releaser, item["id"], outcome, note)
            return


def _open_documents(hub, ref: str) -> list[str]:
    """The documents below the template that are not released yet, in its order."""
    return [r for r in hub.package_contents(ref) if hub.is_a(r.split("/", 1)[0], "Document") and _status(hub, r) in ("draft", "review")]


def release(hub, ref: str, starter: dict, releaser: dict) -> str:
    """Each document in it draft -> review (the starter sends it) -> released (the releaser approves it), then the template the same
    way: it is released only once every document in it is. Returns its status."""
    if _status(hub, ref) == "review" and _open_documents(hub, ref):   # left there by an earlier load: its documents come first
        _decide(hub, "dms-template", ref, releaser, "return", "Its documents are released first.")
    for doc in _open_documents(hub, ref) if _status(hub, ref) == "draft" else []:
        if _status(hub, doc) == "draft":
            hub.update_record(starter, doc, {"status": "review", "change_summary": "Loaded from its file"})
        _decide(hub, "dms-document", doc, releaser, "approve", "Released as loaded.")
    if _status(hub, ref) == "draft":
        hub.update_record(starter, ref, {"status": "review"})
    if _status(hub, ref) == "review":
        _decide(hub, "dms-template", ref, releaser, "approve", "Released as loaded.")
    return _status(hub, ref)


def load(hub, folder, starter_id: str, release_by_id: str | None = None, title: str | None = None,
         space_name: str = "Templates", dry_run: bool = False, say=print, rtype: str = "Template",
         values: list[str] | None = None) -> dict:
    """Load ``folder`` into ``hub`` as one Template. Returns {"template", "status", "folders", "documents", "made"}.
    Raises Stop, in words, when it cannot."""
    root = Path(folder).resolve()
    if not root.is_dir():
        raise Stop("the folder is not a folder")
    title = _norm(title or root.name)
    folders, files = tree_of(root)
    if not files:
        raise Stop("the folder holds no files")
    if hub.record_type("Template") is None or hub.record_type("DocumentFolder") is None:
        raise Stop("this Nova has no document control module (dms): install it first")
    if hub.record_type(rtype) is None or not hub.is_a(rtype, "Template"):
        raise Stop(f"{rtype} is not a kind of template")
    extra = values_of(hub, values)
    people = {}
    for role, mid in (("starter", starter_id), ("releaser", release_by_id)):
        if mid is None:
            continue
        try:
            people[role] = hub.member(mid)
        except Exception:  # noqa: BLE001 - NotFound, in words
            raise Stop(f"there is no member {mid}") from None
    for role, group in (("starter", "document-author"), ("releaser", "document-controller")):
        who = people.get(role)
        if who is None:
            continue
        if who["kind"] != "person" or who["status"] != "active":
            raise Stop(f"{who['id']} is not an active person")
        if group not in (who.get("roles") or []):
            raise Stop(f"{who['id']} is not allowed to write here as the {role}: they are not in the {group} group")
    if release_by_id == starter_id:
        raise Stop("--release-by is a different person from --starter: nobody releases their own template")
    starter, releaser = people["starter"], people.get("releaser")
    there = sorted((t for t in hub.records.search(rtype, limit=None)
                    if _norm(t.get("title")) == title and t.get("status") != "withdrawn"), key=lambda t: str(t["id"]))
    result = {"template": None, "status": None, "folders": len(folders), "documents": len(files), "made": False}
    if there:
        ref = _ref(rtype, there[0])
        never_released = not there[0].get("revision")
        if releaser is not None and never_released and not dry_run:
            release(hub, ref, starter, releaser)
        result.update(template=ref, status=_status(hub, ref))
        say(f"{ref} is already there, {result['status']}: nothing made")
        if releaser is not None and never_released and not dry_run and result["status"] != "released":
            raise Stop(f"{ref} is {result['status']}, not released")
        return result
    if dry_run:
        say(f"dry run: would make 1 template, {len(folders)} folder(s), {len(files)} document(s)"
            f"{', then release it' if releaser else ', left a draft'}")
        return result
    attached = []
    for p in files:
        ctype = TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        attached.append(hub.add_file(starter, "Document", p.read_bytes(), p.name, ctype))
    with hub.db:
        space = next((r for r in hub.records.search("DocumentSpace", limit=None) if r.get("name") == space_name), None)
        if space is None:
            space = hub.create_record(releaser or starter, "DocumentSpace", {
                "name": space_name, "description": "Templates: folders of documents released as one."})
            say(f"made the space {_ref('DocumentSpace', space)}")
        tpl = hub.create_record(starter, rtype, {"title": title, "keeper": starter["id"], **extra,
                                                 "owned_by": {"reference": _ref("DocumentSpace", space)}})
        tref = _ref(rtype, tpl)
        where = {"": tref}
        for f in folders:
            link = {"reference": where[f.rsplit("/", 1)[0] if "/" in f else ""]}
            rec = hub.create_record(starter, "DocumentFolder", {"title": f.rsplit("/", 1)[-1], "owned_by": link,
                                                                "parent": link})
            where[f] = _ref("DocumentFolder", rec)
        for p, att in zip(files, attached):
            rel = p.relative_to(root).parent.as_posix()
            link = {"reference": where["" if rel == "." else rel]}
            hub.create_record(starter, "Document", {"title": p.stem, "owned_by": link, "parent": link,
                                                    "keeper": starter["id"], "file": att})
    result.update(template=tref, made=True)
    say(f"made {tref}: {len(folders)} folder(s), {len(files)} document(s)")
    if releaser is not None:
        release(hub, tref, starter, releaser)
    result["status"] = _status(hub, tref)
    say(f"{tref} is {result['status']}")
    if releaser is not None and result["status"] != "released":
        raise Stop(f"{tref} is {result['status']}, not released")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", help="the folder tree to load (read only)")
    ap.add_argument("--starter", required=True, help="the member id who makes and keeps it (document-author)")
    ap.add_argument("--release-by", help="another member id (a document controller) who releases it")
    ap.add_argument("--title", help="the template's title (default: the folder's name)")
    ap.add_argument("--space", default="Templates", help="the document space it is kept in (made once; default: %(default)s)")
    ap.add_argument("--type", default="Template", help="the record type to make (a kind of Template; default: %(default)s)")
    ap.add_argument("--value", action="append", default=[], metavar="field=value",
                    help="a field of that type; Type:field=X names the one record of Type whose field is X (repeatable)")
    ap.add_argument("--dry-run", action="store_true", help="say what it would do; change nothing")
    ap.add_argument("--state", default=os.environ.get("NOVA_STATE"), help="Nova's state folder (default: $NOVA_STATE)")
    args = ap.parse_args(argv)
    from nova.cli import build_hub
    hub = build_hub(argparse.Namespace(state=args.state))
    try:
        load(hub, args.folder, args.starter, args.release_by, args.title, args.space, args.dry_run, rtype=args.type, values=args.value)
    except Stop as e:
        print(f"stopped: {e}")
        return 1
    except Exception as e:  # noqa: BLE001 - the hub refuses in words (Invalid, Denied, NotFound)
        print(f"stopped: the hub refused: {type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
