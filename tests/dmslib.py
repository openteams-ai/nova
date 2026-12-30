"""The office editor's code as the Collabora connector holds it (``connectors/collabora/lib``), for the tests that call it by
hand: ``from dmslib import Wopi, coedit as ce, collabora as cool``; and the template fields document control reads and writes
with the converter (``docfill``). A connector's or module's lib/ is not importable, so one copy of each is loaded here, as Nova
loads one for an organization.

Each organization runs a copy of its own (Nova loads it anew for each hub). Where a test goes through the organization
(a page, an address, an agent's round) and has to change a piece of the editor, or to name one of its exceptions, it takes the
organization's own with :func:`of`; a change made to the copy here is not seen there."""

from types import SimpleNamespace

from nova import connectors, filecomments
from nova import pack as packmod

FOREVER = 1e9


def _kept(lib):
    """Collabora's discovery, once read, does not run out in the middle of a test (``conftest._nothing_remembered``)."""
    lib.collabora.Collabora.TTL = lib.collabora.Collabora.RETRY = FOREVER
    return lib


_editor = _kept(packmod.load_module(str(connectors.SHIPPED_DIR / "collabora")).module.lib)
_documents = packmod.load_module("dms").module.lib
lib = SimpleNamespace(**{**vars(_documents), **vars(_editor), "filecomments": filecomments})   # document control's code and the connector's, as one to call
docfill = _documents.docfill
wopi, coedit, coolws, collabora = lib.wopi, lib.coedit, lib.coolws, lib.collabora
doorkeeper, coolpass, office_pages, pptx_blank = lib.doorkeeper, lib.coolpass, lib.office_pages, lib.pptx_blank
Wopi, OfficePages = wopi.Wopi, office_pages.OfficePages
EDITED_BY, COMMENTED_BY, REPLIED_BY = wopi.EDITED_BY, wopi.COMMENTED_BY, wopi.REPLIED_BY
COMMENTS_ONLY, OUTSIDE_NOTE = wopi.COMMENTS_ONLY, wopi.OUTSIDE_NOTE
SCRIPT = office_pages.SCRIPT


def of(hub):
    """The copies this organization runs: the connector's, with document control's beside them."""
    parts = {m.id: m.module.lib for m in hub.pack.modules if m.id in ("dms", "collabora")}
    return SimpleNamespace(**{**vars(parts["dms"]), **vars(parts["collabora"]), "filecomments": filecomments})


def opened(hub, collabora):
    """The office host over ``collabora`` (or None: nothing asks Collabora), put where Nova keeps the one it opens at its start
    (``hub.editor``): a move then makes a version of what an open editor has saved."""
    hub.editor = Wopi(hub, collabora)
    return hub.editor
