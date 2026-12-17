"""The one test organization's shared data. The workshop (builders/workshop.py: its people, groups, customers and work in
progress) is the base; the document tests add document control on top, with the one dataset they all use: the
quality manual with its released procedure (builders/dms.py), the two notebooks of notes (tests/notes.py). Built once per run and kept (tests/conftest.py ``snapshot_onto``)."""


def build_dms(h) -> None:
    """Document control installed on the workshop, with the documents and notes every document test reads from."""
    import notes
    notes.build(h)    # installs dms, the Notebook and Note types, the author group, dms data and the notes
