""""Not whoever asked for it" taken off Setup's workflow and put on again, walked in a browser (#772): the owner takes the gate
off, that change is approved as the rule in force asks, and from then on the owner approves alone; put on again, the gate holds
for the very next proposal. Once with the mouse on a wide window, once with the keyboard alone on a phone's."""

import json

import pytest

from conftest import M
from nova.setup_flow import FLOW, IN_FORCE, KIND, REVIEW
from test_setup_flow import POST, change
from test_specifications import yard  # noqa: F401  (rana, the organization's owner, and amara own policy)
from test_type_form_in_browser import opened
from test_workflow_screen_acts import reach

pytestmark = pytest.mark.integration

SETUP = f"/define/setup/{FLOW}"
MOVE = f"#move-{REVIEW}-{IN_FORCE}"
GATE = f'{MOVE} [name="gate.not-earlier"]'
SIGN = 'form[action$="/approve"]:not(.alone-form) button'
ALONE = 'form.alone-form[action$="/approve"]'


class Hands:
    """What a person does on the page: with the mouse, or with Tab and one key."""

    def __init__(self, page, keys: bool):
        self.page, self.keys = page, keys

    def act(self, selector: str, key: str = "Enter", loads: bool = False):
        self.page.chrome.events.clear()
        if self.keys:
            reach(self.page, selector)
            self.page.key(key)
        else:
            self.page.click(selector)
        if loads:
            self.page.chrome.event("Page.loadEventFired")

    def send(self, selector: str):
        """A button that sends its form: the page it answers with is waited for."""
        self.act(selector, loads=True)

    def write(self, selector: str, text: str):
        reach(self.page, selector) if self.keys else self.page.click(selector)
        self.page.type(text)

    def gate(self, on: bool, why: str):
        """"Not whoever asked for it" ticked or not on the move that approves, kept, and sent."""
        self.page.go(f"{SETUP}/edit", "rana")
        self.act(f"{MOVE} summary")
        assert self.page.run(f"document.querySelector('{GATE}').checked") is not on
        self.act(GATE, key=" ")
        self.send(f'{MOVE} [name="op"][value="set_move"] ~ button')
        now = "a second person is asked from now on" if on else "a second person is no longer asked. Whoever asks for it may approve it"
        assert now in self.main("#draft")
        # the box beside it was let go with this one and doesn't come back with it: that the owner stands alone no more is said
        assert ("the organization's owner may no longer approve alone" in self.main("#draft").replace("\u2019", "'")) is on
        self.write('#draft [name="note"]', why)
        self.send('#draft form[action$="/send"] button')
        assert now in self.main()   # the page it is approved on says it too

    def main(self, selector: str = "main") -> str:
        return self.page.run(f"document.querySelector('{selector}').innerText")

    def has(self, selector: str) -> bool:
        return self.page.run(f"!!document.querySelector('{selector}')")


@pytest.mark.parametrize("keys", [False, True], ids=["mouse-1440", "keyboard-390"])
def test_the_owner_takes_the_gate_off_approves_alone_and_puts_it_on_again(yard, keys):  # noqa: F811
    with opened(yard, window=(1440, 900)) as page:
        if keys:
            page.call("Emulation.setDeviceMetricsOverride", width=390, height=900, deviceScaleFactor=1, mobile=True)
        does = Hands(page, keys)
        does.gate(False, "one is enough here")
        # the change that takes it off goes by the rule in force: no plain approval for who asked for it
        assert not does.has(SIGN) and does.has(ALONE)
        if keys:   # the owner, alone, with a reason that is kept
            does.write(f'{ALONE} textarea', "There is nobody else here")
            does.send(f"{ALONE} button")
        else:      # or a second policy owner
            page.go(SETUP, "amara")
            does.send(SIGN)
        assert yard._active_row(KIND, FLOW)["version"] == 2
        page.go("/records/Setup/setup", "rana")   # Setup's list of who approves says so
        assert "also the one who asked for it" in does.main(".approval-rules")

        # from then on the owner approves their own, plainly: no second person, and no reason as for standing in
        mine = change(yard, "rana", "Lend it by courier")
        page.go(f"/workflows/{POST}", "rana")
        assert does.has(SIGN) and not does.has(ALONE)
        does.send(SIGN)
        assert yard.workflow(POST)[0].title == "Lend it by courier" and yard._active_row("workflow", POST)["version"] == mine

        # and what was changed, why, and who approved it are on the workflow's page
        page.go(SETUP, "rana")
        kept = does.main()
        assert "one is enough here" in kept and ("approved alone by the owner" if keys else "Amara Okafor") in kept, kept

        does.gate(True, "two again")
        does.send(SIGN)                                   # approved alone, by the rule in force as it was asked
        change(yard, "rana", "Lend it by post")
        page.go(f"/workflows/{POST}", "rana")
        assert not does.has(SIGN) and not does.has(ALONE)
        assert "You may not approve this" in does.main()
        page.go(f"/workflows/{POST}", "amara")
        does.send(SIGN)
        assert yard.workflow(POST)[0].title == "Lend it by post" and yard.verify()["ok"]
