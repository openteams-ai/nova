"""An organization as it was before spaces were a module's of their own (dms 100, #555): document control had them, as document spaces.
Its modules, its base organization and its overlay are made here from the files as they are, saying the old names, so that a test can
set one up and take it through the upgrade. And one from when a space's own fields said who sees it (``by_fields``)."""

import re
import shutil
from pathlib import Path

from nova import pack as packmod
from nova import remarks

# what a private space's type said until spaces 9: a space's own fields listed who may see it
PRIVATE = {
    "members": {"field": "people", "restricted": "private", "roles": "reach_roles"},
    "check": [{"when": "record.private == true", "must": "count(record.people.*) > 0 or count(record.reach_roles.*) > 0",
               "message": "a private space says who may see it: list people or groups, or nobody could open it again"}]}
PRIVATE_FIELDS = [
    {"name": "private", "label": "Private", "type": "boolean"},
    {"name": "people", "label": "Also open to", "type": "member", "list": True, "agents": False},
    {"name": "reach_roles", "label": "Groups that may see it", "type": "choice", "choices_from": "groups", "list": True}]
# and how the SBIR module made one of its own, until sbir 31
NOW_SBIR = """        hub.write_limit(actor, f"Space/{made['id']}", limits.SEE, [], space_roles(templates), "SBIR work is private")
"""
THEN_SBIR = """        made = hub.update_record(actor, f"Space/{made['id']}", {**made, "private": True, "reach_roles": space_roles(templates)})
"""
NAMED = re.compile(r"""(?<=["'`])Space(?=["'`/])""")   # the type's id where a file names it: "Space", or a reference's "Space/..."


def _old_names(folder: Path) -> None:
    for p in folder.rglob("*"):
        if p.suffix in (".json", ".py") and p.name != "module.json":
            p.write_text(NAMED.sub("DocumentSpace", p.read_text()))


def _head(folder: Path, **said) -> None:
    doc = remarks.raw((folder / "module.json").read_text())
    doc["module"] = {k: v for k, v in {**doc["module"], **said}.items() if v is not None}
    if folder.name == "dms":
        doc["schemes"].append({"id": "document-spaces", "name": "Document spaces", "description": "The places documents are kept."})
    (folder / "module.json").write_text(remarks.dumps(doc))


def modules(root: Path, *, private: bool = True, along: dict | None = None) -> Path:
    """A modules folder with document control at 92, or at 87 (not ``private``), before a space could be private. ``along``: the modules
    that worked with its spaces, each with the version it had."""
    now = Path(__file__).resolve().parent.parent / "modules"
    for mid in ("dms", *(along or {})):
        shutil.copytree(now / mid, root / mid, ignore=shutil.ignore_patterns("__pycache__"))
        if mid == "sbir":
            _then_sbir(root)
        _old_names(root / mid)
    said = remarks.raw((now / "spaces" / "types" / "Space.json").read_text())
    said = {**said, "id": "DocumentSpace", "key": "DSPACE", "label": "Document space", "plural": "Document spaces", "scheme": "document-spaces"}
    del said["space"]
    said["field"] = [f for f in said["field"] if not f["name"].endswith("_specification")]   # (none before spaces were set up by any, #577)
    if private:
        said = {**said, **PRIVATE, "field": [*said["field"], *PRIVATE_FIELDS]}
    (root / "dms" / "types" / "DocumentSpace.json").write_text(remarks.dumps(said))
    _head(root / "dms", version="92" if private else "87", requires=None, hand_over=None, shortcuts=["DocumentSpace"])
    for mid, version in (along or {}).items():
        extends = root / mid / "extends" / "types"
        (extends / "Space.json").rename(extends / "DocumentSpace.json")
        _head(root / mid, version=version, requires=["dms>=87"])
    return root


def _then_sbir(root: Path) -> None:
    pages = root / "sbir" / "lib" / "pages.py"
    text = pages.read_text()
    assert text.count(NOW_SBIR) == 1, "the SBIR module makes its private spaces another way now: say here how it did before"
    pages.write_text(text.replace(NOW_SBIR, THEN_SBIR))


def by_fields(root: Path) -> Path:
    """The modules as they are, but for a space that says in its own fields who may see it, and the SBIR module that goes with it: spaces 8 and
    sbir 30, each with nothing else about it that a later version changed."""
    now = Path(__file__).resolve().parent.parent / "modules"
    shutil.copytree(now, root, ignore=shutil.ignore_patterns("__pycache__"))
    space = root / "spaces" / "types" / "Space.json"
    said = remarks.raw(space.read_text())
    space.write_text(remarks.dumps({**said, **PRIVATE, "field": [*said["field"], *PRIVATE_FIELDS]}))
    _then_sbir(root)
    _head(root / "spaces", version="8")
    _head(root / "sbir", version="30", requires=["dms>=112"])
    return root


def base(root: Path) -> Path:
    """The base organization, requiring no module."""
    shutil.copytree(packmod.BASE_DIR, root)
    doc = remarks.raw((root / "base.json").read_text())
    del doc["requires"]
    (root / "base.json").write_text(remarks.dumps(doc))
    return root


def overlay(src, dest: Path, requires=("dms",)) -> Path:
    """The overlay ``src`` with the lists of the spaces under the scheme's old id. It keeps its name, which its own ids start with."""
    d = dest / Path(src).name
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("__pycache__"))
    doc = remarks.raw((d / "pack.json").read_text())
    lists = doc["access"]["schemes"]
    doc["access"]["schemes"] = {{"spaces": "document-spaces"}.get(k, k): v for k, v in lists.items()}
    (d / "pack.json").write_text(remarks.dumps({**doc, "requires": list(requires)}))
    return d
