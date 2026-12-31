"""A settings page made with the mouse in headless Chrome (#770): three fields, approved by a second policy owner, then a value changed.

Chrome needs its libraries here: NOVA_TEST_CHROME_LIBS=<dir>, as in tests/test_board_columns.py."""

import pytest

from conftest import M
from test_type_form_in_browser import opened

pytestmark = pytest.mark.integration   # a browser


def test_one_of_three_fields_is_made_approved_and_a_value_changed(hub):
    with opened(hub) as page:
        page.go("/define/settings/new")
        page.fill("title", "Room booking")
        page.fill("summary", "How the rooms are booked.")
        for i, (label, kind) in enumerate((("Hours a week", "number"), ("Keeper", "person"), ("Room", "choice"))):
            if i:
                page.press('button[value="add"]')
            page.fill(f"f.{i}.label", label)
            page.pick(f"f.{i}.kind", kind)
        page.fill("f.2.choices", "upstairs\ndownstairs")
        page.fill("note", "rooms")
        page.press("form.fb button.primary")
    row = hub.db.settings_versions.find_one({"settings_id": "room_booking"})
    hub.approve(M(hub, "amara"), "settings", "room_booking", row["version"])
    with opened(hub) as page:
        page.go("/settings/declared/room_booking")
        page.fill("hours_a_week", "12")
        page.pick("room", "downstairs")
        page.press("form.settings button.primary")
    waiting = hub.policy_pending("setting", "room_booking")
    hub.approve_policy(M(hub, "amara"), "setting", "room_booking", waiting["version"])
    assert hub.organization["room_booking"] == {"hours_a_week": 12, "room": "downstairs"}
