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


def modules(root: Path, *, private: bool = True, along: dict | None = None, then: dict | None = None) -> Path:
    """A modules folder with document control at 92, or at 87 (not ``private``), before a space could be private. ``along``: the modules
    that worked with its spaces, each with the version it had. ``then``: a file of one of these -> ``(what it says now, what it said then)``."""
    now = Path(__file__).resolve().parent.parent / "modules"
    for mid in ("dms", *(along or {})):
        shutil.copytree(now / mid, root / mid, ignore=shutil.ignore_patterns("__pycache__"))
        for name, (now_says, said_then) in (then or {}).items():
            if name.startswith(f"{mid}/"):
                text = (root / name).read_text()
                assert text.count(now_says) == 1, f"{name} does this another way now: say in the test how it did before"
                (root / name).write_text(text.replace(now_says, said_then))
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


def by_fields(root: Path) -> Path:
    """The modules as they are, but for a space that says in its own fields who may see it: spaces 8, with nothing else about it that a later
    version changed, and without the modules that need a later one."""
    now = Path(__file__).resolve().parent.parent / "modules"
    shutil.copytree(now, root, ignore=shutil.ignore_patterns("__pycache__"))
    space = root / "spaces" / "types" / "Space.json"
    said = remarks.raw(space.read_text())
    space.write_text(remarks.dumps({**said, **PRIVATE, "field": [*said["field"], *PRIVATE_FIELDS]}))
    _head(root / "spaces", version="8")
    for m in sorted(root.glob("*/module.json")):
        needs = [r.partition(">=")[2] for r in remarks.raw(m.read_text())["module"].get("requires") or () if r.startswith("spaces>=")]
        if any(int(n) > 8 for n in needs):
            shutil.rmtree(m.parent)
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
