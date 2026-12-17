"""The `[load]` table of a directions file: local-only data a video's organization starts with.

    [load]
    documents = { env = "NOVA_VIDEO_DOCS", space = "Documents", keeper = "<id>", approver = "<id>" }
    template  = { env = "NOVA_VIDEO_TEMPLATE", starter = "<id>", release_by = "<id>" }

Every path comes from the environment variable the table names, never from the repository. A final build without the
variable refuses; a rehearsal loads the small invented fixtures under marketing/videos/fixtures/ instead. Pure Python
(no browser or product imports), so the product's own tests can read it.
"""
from __future__ import annotations

import os
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KINDS = {"documents": ({"env", "space", "keeper", "approver"}, {"env", "keeper", "approver"}),
         "template": ({"env", "starter", "release_by", "space", "title", "fixture"}, {"env", "starter", "release_by"})}
INVENTED = {"documents": FIXTURES / "documents", "template": FIXTURES / "invented-template"}


def check(table) -> None:
    """The table's own keys, checked before the hub starts."""
    if not isinstance(table, dict):
        raise SystemExit("[load] is a table: documents = {...}, template = {...}")
    for kind, row in table.items():
        if kind not in KINDS:
            raise SystemExit(f"[load]: no key {kind} (its keys: {', '.join(sorted(KINDS))})")
        allowed, needed = KINDS[kind]
        if not isinstance(row, dict) or set(row) - allowed or needed - set(row):
            raise SystemExit(f"[load] {kind} = {{...}}: keys {', '.join(sorted(allowed))}; "
                             f"required {', '.join(sorted(needed))}")
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            raise SystemExit(f"[load] {kind}: every value is a non-empty word")


def plan(directions: dict, rehearse: bool, environ=None) -> dict:
    """{kind: {"path", ...the row's other keys}} for what the directions load; {} when they load nothing. A final build
    refuses, in words, when a named variable is unset or names no folder."""
    environ = os.environ if environ is None else environ
    table = directions.get("load") or {}
    check(table)
    out = {}
    for kind, row in table.items():
        if rehearse:
            path = FIXTURES / row["fixture"] if row.get("fixture") else INVENTED[kind]   # `fixture`: a rehearsal's own invented folder
        else:
            name = row["env"]
            value = (environ.get(name) or "").strip()
            if not value:
                raise SystemExit(f"[load] {kind}: a final build loads local files, and {name} is not set: give it the "
                                 f"folder's path; --rehearse uses the invented fixtures")
            path = Path(value).expanduser()
            if not path.is_dir():
                raise SystemExit(f"[load] {kind}: {name} does not name a folder")
        out[kind] = {**{k: v for k, v in row.items() if k not in ("env", "fixture")}, "path": str(path)}
    return out
