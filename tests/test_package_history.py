"""What a document's package did to it (#89): which packages it was below, from when to when (``Hub.package_spans``)."""

import pytest

from conftest import M, tree_org
from dmstree import doc, folder, link, package, pdf, read, ref, space, target
from test_dms_packages import a_package


@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


def seqs(h, *refs, action: str = "record.moved") -> list[int]:
    return [e["seq"] for e in h.db.events.find({"action": action, "subject": {"$in": list(refs)}}, sort=[("seq", 1)])]


def spans(h, r: str) -> list[tuple]:
    """Each span as ``(package, the first event of it, the first event after it)``."""
    return [(s["package"], s["since"]["seq"], (s["until"] or {}).get("seq")) for s in h.package_spans(r)]


# ------------------------------------------------------------------ which packages, from when to when
def test_a_document_made_in_a_package_is_below_it_from_its_making_on(dms):
    h = dms
    p = a_package(h)
    made, = seqs(h, p["one"], action="record.created")
    assert spans(h, p["one"]) == [(p["package"], made, None)]
    assert h.package_spans(p["one"])[0]["since"]["at"]   # each bound says when, as the track does
    deep, = seqs(h, p["two"], action="record.created")
    assert spans(h, p["two"]) == [(p["package"], deep, None)]          # in a folder of it, all the same
    assert h.package_spans(p["package"]) == []                         # a package is below none


def beside(h, p: dict) -> str:
    """Another package, in the space the package ``p`` is in."""
    return ref(package(h, "April review", target(read(h, p["package"])["owned_by"])))


def test_a_document_put_into_a_package_later_is_below_it_from_then(dms):
    h = dms
    p = a_package(h)
    april = beside(h, p)
    d = ref(doc(h, "sam", "Carried over", april))
    made, = seqs(h, d, action="record.created")
    h.place(M(h, "sam"), d, p["folder"])
    into, = seqs(h, d)
    assert spans(h, d) == [(april, made, into), (p["package"], into, None)]
    h.place(M(h, "sam"), d, p["package"])                              # from one folder of it to another: the same stay
    assert spans(h, d) == [(april, made, into), (p["package"], into, None)]


def test_a_document_taken_out_of_a_package_was_below_it_until_then(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    made, = seqs(h, p["one"], action="record.created")
    h.place(M(h, "sam"), p["one"], where)
    out, = seqs(h, p["one"])
    assert spans(h, p["one"]) == [(p["package"], made, out)]
    assert h.package_spans(ref(doc(h, "sam", "Loose", where))) == []   # one that never was in any


def test_a_document_given_to_another_owner_by_an_edit_is_told_the_same(dms):
    """Moved by dragging it makes no version; given to another folder on its form does. Both are on the track."""
    h = dms
    p = a_package(h)
    april = beside(h, p)
    made, = seqs(h, p["one"], action="record.created")
    h.update_record(M(h, "sam"), p["one"], {"owned_by": link(april), "parent": link(april)})
    into, = seqs(h, p["one"], action="record.owner_changed")
    assert spans(h, p["one"]) == [(p["package"], made, into), (april, into, None)]


def test_a_folder_taken_out_of_a_package_takes_its_document_with_it(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    made, = seqs(h, p["two"], action="record.created")
    h.place(M(h, "sam"), p["folder"], where)
    out, = seqs(h, p["folder"])
    assert not seqs(h, p["two"])                                       # the document itself was never moved
    assert spans(h, p["two"]) == [(p["package"], made, out)]
    late = ref(doc(h, "sam", "After", p["folder"], ("After.pdf", pdf("after"))))
    assert h.package_spans(late) == []                                 # put in the folder after it had left


def test_a_folder_that_joined_a_package_counts_from_then_and_what_is_made_in_it_from_its_making(dms):
    h = dms
    p, where = a_package(h), ref(space(h, "Plain"))
    f = ref(folder(h, "sam", "Section B", where))
    h.place(M(h, "sam"), f, p["package"])
    joined, = seqs(h, f)
    late = ref(doc(h, "sam", "Late", f))
    made, = seqs(h, late, action="record.created")
    assert spans(h, f) == [(p["package"], joined, None)]
    assert spans(h, late) == [(p["package"], made, None)]
