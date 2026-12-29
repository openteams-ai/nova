"""The groups and lists document control no longer ships, for a test that writes an organization of its own over dms: its two
groups, and the lists the test organization (tests/packs/workshop) gives its two schemes and its workflows."""
from pathlib import Path

from nova import remarks

GROUPS = [
    {"id": "document-controller", "name": "Document controller", "description": "Reviews and approves controlled documents for use."},
    {"id": "document-author", "name": "Document author", "description": "Writes and revises controlled documents."},
]


def access(schemes: dict | None = None, workflows: dict | None = None, organization: dict | None = None) -> dict:
    """An ``access`` section with document control's lists (its schemes, and every workflow of its) and ``schemes``,
    ``workflows`` and ``organization`` as the test says them."""
    mine = remarks.raw((Path(__file__).parent / "packs" / "workshop" / "pack.json").read_text())["access"]
    return {"schemes": {**{k: v for k, v in mine["schemes"].items() if k in ("documents", "spaces")}, **(schemes or {})},
            "workflows": {**{k: v for k, v in mine["workflows"].items() if k.startswith("dms-")}, **(workflows or {})},
            "organization": dict(organization or {})}
