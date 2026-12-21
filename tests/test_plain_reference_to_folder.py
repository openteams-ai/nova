"""A reference to a kind of folder is a place only where it says where the record is kept (its owner or its parent field).
A plain link to one (a Memo's "Binder to keep in step") offers the records it can point at, as any reference does; the
owner field of a record that sits in a tree still offers only the places it may go (tests/test_dms_place.py). Everything
is made up for the boatyard (tests/test_package_folder.py's yard)."""
import re

import pytest

from conftest import M
from nova.web.server import App
from test_package_folder import binder, move, ref, yard, _build  # noqa: F401

MEMO = """id = "Memo"
extends = "Page"
owner = "Shelf"
key = "MEM"
label = "Memo"
plural = "Memos"
scheme = "yardwork"
title = "{title}"
layout = "record"
[[field]]
name = "title"
required = true
[[field]]
name = "about"
label = "Binder to keep in step"
type = "reference"
target = ["Binder"]
"""


def options(html: str, name: str) -> dict:
    sel = html.split(f'<select name="{name}"', 1)[1].split("</select>", 1)[0]
    return {v: lbl for v, lbl in re.findall(r'<option value="([^"]+)"[^>]*>([^<]*)</option>', sel)}


def form(h, path):
    una = {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}
    code, _, body = App(h, dev=True).handle("GET", path, una, b"")
    assert code == 200
    return body.decode()


@pytest.fixture
def memos(yard):
    h = yard
    v = h.propose("type", h.member("una"), MEMO, "memos")["version"]
    h.approve(h.member("finn"), "type", "Memo", v)
    return h


def test_a_plain_reference_to_a_kind_of_folder_offers_those_records_on_the_new_and_edit_forms(memos):
    h = memos
    b = binder(h, "Annual file")
    move(h, b, "review")   # a locked package: no record may be put in it, so a place picker would leave it out
    html = form(h, "/records/Memo/new")
    assert ref(b) in options(html, "about")
    m = h.create_record(M(h, "una"), "Memo", {"title": "Check", "owned_by": {"reference": h.records.read("Binder", b["id"])["owned_by"]["reference"]},
                                              "about": {"reference": ref(b)}})
    assert ref(b) in options(form(h, f"/records/Memo/{m["id"]}?edit=1"), "about")


def test_the_owner_field_of_a_record_in_a_tree_is_still_a_place_picker(memos):
    h = memos
    b = binder(h, "Annual file")
    html = form(h, "/records/Leaf/new")
    got = options(html, "owned_by")
    assert ref(b) in got and got[ref(b)]   # the binder it may go in, named by its place
    shelf = h.records.read("Binder", b["id"])["owned_by"]["reference"]
    assert shelf in got
