"""An overlay's ``scripts/``: Python automation scripts and a demo script, reviewed by digest like a module's code.

``scripts/<name>.py`` files (a Python name, not starting with ``_``) belong to a custom overlay. They are code, so they
are held to the same review as ``pack.py``: their bytes are folded into the overlay's code hash (``module_sha256``, in
force on the track at install and upgrade) and, like every file, into its digest. A script that differs from the one
reviewed and put into force is not run (the overlay's ``pack_problem``), until a policy owner reviews and another
upgrades to it (``Hub.review_pack`` / ``Hub.upgrade_pack``). They run in the core's process with the same freedom as
module code, no more: nothing is run before its bytes were hashed, and only the bytes that were hashed run.

Each script runs in name order as a module of its own that sees ``pack`` (None: an overlay has no pack.py) and
``scripts`` (every script by name). What plugs in is the same tables a module's pack.py declares, under ids that start
with the overlay's name (``<overlay>.<verb>``, or ``<overlay>-<name>`` as a module's providers and guards are named; TICKS, PANELS and
PAGES are ``<overlay>.<verb>``):

    ACTIONS, PROVIDERS, STANDINS, GUARDS, CHECKS, WRITES, TICKS, PANELS, PAGES, UPGRADES, OUTSIDE, UNREAD

``UPGRADES = {"<overlay>-<id>": fn(hub, actor)}`` (by convention in ``scripts/upgrades.py``) is the overlay's own home
for what a newer version does to records an older one left, as a module's pack.py has: each runs once, when the overlay
is upgraded (``nova overlay upgrade``, then the restart) or the hub opens with it in force (``Hub.run_pack_upgrades``; done ids are kept,
so none runs twice, and an overlay installed afresh has none to run). The functions are code under the same review as
the rest of the scripts. ``OUTSIDE`` and ``UNREAD`` (they change what an agent may read unread) may be declared too, but
only as literal tables, as a module's pack.py declares them: they are read from the bytes that are hashed, without running
them, so the review (``nova overlay review``) and the checks on the overlay's workflows say what they are before any script
runs; an ``UNREAD`` may name only an action the scripts give themselves. ``ACTION_PARAMS`` (action id -> its parameters, a
list of field specs as a module's pack.py declares them, ``[]`` for an action that takes none) is read the same way, from
the bytes and never run, and names only an action the scripts give themselves: it is what the workflow editor draws a typed
form from and what a workflow's step is checked against. A script may define ``summarize(rec)`` (a
record's name, for a type that has no ``title``) and ``facts(rec)`` (a subject's headline facts), as a module's pack.py
does. ``scripts/demo.py`` may define ``demo(hub)``, run by
``Hub.install(..., demo=True)`` after the base's and the modules' demos, and ``DEMO_REPLACES`` (module ids whose own
demos it replaces). A script that defines none of these simply has helpers.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import types
from pathlib import Path

TABLES = ("ACTIONS", "PROVIDERS", "STANDINS", "GUARDS", "CHECKS", "WRITES", "TICKS", "PANELS", "PAGES", "UPGRADES",
          "OUTSIDE", "UNREAD")
LITERAL_TABLES = ("OUTSIDE", "UNREAD")   # data, not functions: each id is the overlay's, the table is a literal in the file


def files(overlay_dir: Path) -> dict[str, bytes] | None:
    """The scripts of an overlay as bytes by path (``scripts/<name>.py``), None without a ``scripts/`` folder."""
    d = Path(overlay_dir) / "scripts"
    if not d.is_dir():
        return None
    out = {}
    for p in sorted(d.iterdir()):
        if p.name == "__pycache__" or p.suffix == ".pyc":
            continue
        if p.is_dir():
            raise ValueError(f"{overlay_dir.name}: scripts/{p.name} is a folder: scripts/ holds <name>.py files only")
        if p.suffix != ".py":
            continue  # a note beside the scripts: in the digest, never run
        if not p.stem.isidentifier() or p.stem.startswith("_"):
            raise ValueError(f"{overlay_dir.name}: scripts/{p.name}: a script's name is a Python name, not starting "
                             f"with _")
        out[f"scripts/{p.name}"] = p.read_bytes()
    return out or None


def sha256(base_sha: str, scripts: dict[str, bytes] | None) -> str:
    """The overlay's code hash: the base's own (pack.py and lib/) when there are no scripts, so an overlay without
    them keeps the hash it was installed with; else one hash over that and every script's path and bytes."""
    if not scripts:
        return base_sha
    h = hashlib.sha256()
    h.update(b"base\0" + base_sha.encode() + b"\0")
    for path in sorted(scripts):
        h.update(path.encode() + b"\0" + scripts[path] + b"\0")
    return h.hexdigest()


def run(overlay_dir: Path, overlay_id: str, scripts: dict[str, bytes], base_module=None) -> types.SimpleNamespace:
    """Run the scripts (the bytes that were hashed), each as a module of its own, in name order. Returns a namespace
    of them by name (``ns.demo`` is scripts/demo.py)."""
    ns = types.SimpleNamespace()
    prefix = f"nova_overlay_{overlay_id.replace('-', '_')}"
    for path in sorted(scripts):
        stem = path[len("scripts/"):-len(".py")]
        part = importlib.util.module_from_spec(importlib.util.spec_from_file_location(f"{prefix}_{stem}",
                                                                                     Path(overlay_dir) / path))
        part.__dict__.update(pack=base_module, scripts=ns)
        setattr(ns, stem, part)
        exec(compile(scripts[path], str(Path(overlay_dir) / path), "exec"), part.__dict__)
    return ns


def tables(ns: types.SimpleNamespace, overlay_id: str, where: str) -> dict[str, dict]:
    """What the scripts declare, checked in words: ``{"actions": {...}, "ticks": {...}, ...}`` keyed as the Pack's
    own tables. Every id starts with ``<overlay id>.``; one id is declared by one script only."""
    from .pack import _pages, _panels, _ticks
    out: dict[str, dict] = {t.lower(): {} for t in TABLES}
    # as modules name theirs: actions, checks and writes "<id>.<verb>"; providers, guards and stand-ins "<id>-<name>"
    # (a skill's or a block's id: "block:<id>-<name>" too)
    prefixes = (overlay_id + ".", overlay_id + "-", "block:" + overlay_id + "-", "research:" + overlay_id + "-")
    for stem, part in vars(ns).items():
        for t in TABLES:
            table = getattr(part, t, None)
            if table is None:
                continue
            if not isinstance(table, dict):
                raise ValueError(f"{where}: scripts/{stem}.py: {t} is a table of \"{overlay_id}.<verb>\" = ...")
            if t in ("TICKS", "PANELS", "PAGES"):
                table = {"TICKS": _ticks, "PANELS": _panels, "PAGES": _pages}[t](table, overlay_id, f"{where}: "
                                                                                 f"scripts/{stem}.py")
            else:
                for k, v in table.items():
                    if not isinstance(k, str) or not k.startswith(prefixes):
                        raise ValueError(f"{where}: scripts/{stem}.py: {t} {k!r} must start with the overlay's name "
                                         f"and a dot or a dash ({overlay_id}. or {overlay_id}-)")
                    if not callable(v) and t != "STANDINS" and t not in LITERAL_TABLES:
                        raise ValueError(f"{where}: scripts/{stem}.py: {t} {k} is a function")
            dup = sorted(set(table) & set(out[t.lower()]))
            if dup:
                raise ValueError(f"{where}: {t} {', '.join(dup)} is declared by more than one script")
            out[t.lower()].update(table)
    return out


def declared(scripts: dict[str, bytes] | None) -> tuple[dict, list, set | None]:
    """``(tables, built, actions)``: the ``OUTSIDE`` and ``UNREAD`` the scripts declare as literal tables, read from the
    bytes that are hashed with ``ast`` and never run (as a module's pack.py's are, ``web_access.read_tables``); what
    they declare that is built in code, by file, so it is said and refused where the code runs; and the actions the
    scripts' ``ACTIONS`` name (None when one is not a table written out, so only the core's own are refused here)."""
    from .web_access import TABLE_NAMES, read_actions, read_tables
    out, built, own = {n: {} for n in TABLE_NAMES}, [], set()
    for path in sorted(scripts or {}):
        part, bad = read_tables({"pack.py": scripts[path]})
        for n in TABLE_NAMES:
            dup = sorted(set(part[n]) & set(out[n]))
            if dup:
                raise ValueError(f"{path}: {n} {', '.join(dup)} is declared by more than one script")
            out[n].update(part[n])
        built += [f"{path}: {n}" for n in bad]
        got = read_actions({"pack.py": scripts[path]})
        if got is None:  # no ACTIONS at all, or one that is not a table written out
            own = None if own is None or re.search(rb"^ACTIONS\s*[:=]", scripts[path], re.M) else own
        elif own is not None:
            own |= got
    return out, built, own


def declared_params(scripts: dict[str, bytes] | None, where: str) -> dict:
    """The ``ACTION_PARAMS`` the scripts declare, as literals read from the bytes that are hashed with ``ast`` and never
    run (action id -> its parameters, field specs). A table that is not written out is refused in words, as is an action
    declared by two scripts, one the scripts do not give, or a parameter that does not read."""
    from .web_access import check_action_params, read_action_params
    out: dict = {}
    for path in sorted(scripts or {}):
        part, built = read_action_params({"pack.py": scripts[path]})
        if built:
            raise ValueError(f"{where}: {path}: ACTION_PARAMS is a table written out (a dict of literals), so what the editor "
                             f"shows and the checks read is what runs")
        dup = sorted(set(part) & set(out))
        if dup:
            raise ValueError(f"{where}: ACTION_PARAMS {', '.join(dup)} is declared by more than one script")
        out.update(part)
    check_action_params(out, declared(scripts)[2], where)
    return out


def merge(pack, ns: types.SimpleNamespace, overlay_id: str, where: str, read: dict | None = None,
          built: list | None = None) -> None:
    """Add the scripts' tables to the organization's. A script may not replace what the pack (or its code) defines.
    ``read`` and ``built``: what :func:`declared` read of ``OUTSIDE`` and ``UNREAD``, which must be what runs."""
    new = tables(ns, overlay_id, where)
    if read is not None:
        from .web_access import agree
        agree({"OUTSIDE": new["outside"], "UNREAD": new["unread"]}, read, [b.rpartition(": ")[2] for b in built or []], where)
    for what, table in new.items():
        have = getattr(pack, what)
        clash = sorted(k for k in table if k in have)
        if clash:
            raise ValueError(f"{where}: {what} {', '.join(clash)} already exist in the pack this overlay builds on")
    for what, table in new.items():
        getattr(pack, what).update(table)


def demo_of(pack):
    """The demo(hub) function of scripts/demo.py, or None."""
    ns = getattr(pack, "scripts", None)
    fn = getattr(getattr(ns, "demo", None), "demo", None)
    return fn if callable(fn) else None


def demo_replaces(pack) -> set[str]:
    """Modules whose own demos scripts/demo.py replaces (its ``DEMO_REPLACES``)."""
    ns = getattr(pack, "scripts", None)
    return set(getattr(getattr(ns, "demo", None), "DEMO_REPLACES", ()) or ())


def run_demo(pack, hub) -> bool:
    """Run the overlay's demo script on the hub; whether there was one."""
    fn = demo_of(pack)
    if fn is None:
        return False
    fn(hub)
    return True


def status(overlay_dir: Path, in_force_sha: str | None = None) -> dict:
    """For ``nova overlay status``: the scripts on disk (``files``: path -> sha256 of its bytes), the one hash over
    them (``sha256``), the hash in force if given, and whether the scripts wait for review."""
    scripts = files(overlay_dir) or {}
    now = sha256("", scripts)
    return {"files": {p: hashlib.sha256(b).hexdigest() for p, b in scripts.items()}, "sha256": now,
            "demo": "scripts/demo.py" in scripts,
            "in_force": in_force_sha, "changed": in_force_sha is not None and in_force_sha != now}
