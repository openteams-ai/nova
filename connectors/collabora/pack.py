"""Collabora as Nova's editor of office files: the tables of ``nova/hooks.py``, from lib/editor.py.

What is here talks to Collabora; what is about documents is not. lib/: ``collabora.py`` (the server, its discovery and proof
keys, blank files), ``wopi.py`` (Nova as the host Collabora reads from and saves to), ``office_pages.py`` (the buttons, the
editor page and its script), ``coolpass.py`` (Collabora under Nova's own address), ``doorkeeper.py`` (who has to leave a
document where it is not), ``coedit.py`` and ``coolws.py`` (an agent's edit in the open document). Not here: the comments
inside a file (``nova/filecomments.py``), converting a file (``nova/integrations/convert.py``), a template's fields and the
tracked changes of a document (document control).

Who may open, edit and comment is asked of the record, by the core and its types; the connector is handed a file for one
person at a time.
"""

ROUTES, VIEWERS, EDITING = lib.editor.ROUTES, lib.editor.VIEWERS, lib.editor.EDITING   # noqa: F821
SELFCHECKS, ENV = lib.editor.SELFCHECKS, lib.editor.ENV   # noqa: F821
