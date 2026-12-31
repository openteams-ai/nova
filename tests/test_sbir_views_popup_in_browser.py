"""Every view that a module ships is the same after each of its parts was opened in the popup and done
(``tests/test_canvas_popup_in_browser.py`` does it for screens, and says how), on the invented organization that has the SBIR module."""
import json

import pytest
from conftest import M, snapshot_hub
from nova import web_access
from sbir_people import ORG, install_with_people
from test_canvas_popup_in_browser import opened, script, settled

pytestmark = pytest.mark.integration   # a browser


@pytest.fixture
def firm(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("sbir:popup", str(ORG), install_with_people)


def test_every_shipped_view_is_the_same_after_each_part_was_opened_and_done(firm):
    hub = firm
    views = {v: hub.view(v).source for v in hub.view_ids() if hub.view(v).source}
    assert len(views) >= 4
    who = next(m["_id"] for m in hub.db.members.find() if hub.view_change_refusal(M(hub, m["_id"]), None, "create") is None)
    with opened(hub) as tab:
        for vid, source in views.items():
            tab.go("/define/views/new", who)
            settled(tab)
            got = script(tab, f"""
              mode("code"); await until(() => !document.getElementById("dz-code").hidden, "the text");
              const box = document.getElementById("dz-toml");
              box.value = {json.dumps(source)};
              mode("canvas"); await until(() => !document.getElementById("dz-main").hidden, "the canvas");
              const before = await text();
              const held = await everything();
              return JSON.stringify({{ before, held, after: await text() }});""")
            assert got["after"] == got["before"], vid
            assert len(got["held"]) == len(json.loads(got["before"])["widget"]) + 1 and all(got["held"]), (vid, got["held"])
