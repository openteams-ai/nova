"""The player the video directions' test walks with (``page_player``) finds what is on a page, and says so when a step does not fit it."""
import urllib.parse

import pytest

from page_player import Miss, Player, select, tree

PAGE = """<body><script>In a script</script><main><h1>Order 7</h1><section class="card wide"><h3>What changes</h3><ul><li>One</li></ul></section>
<table><tr id="v1"><th>Version</th><td>1</td></tr></table><table class="last"></table>
<p>Waiting for <a href="/team/kay">Kay</a></p><p hidden>Put away</p><details><summary>More</summary><p>Inside</p></details>
<a href="/items/1?outcome=go" data-modal>Send it on…</a><a href="/other">Elsewhere</a>
<form method="post" action="/revise"><button data-confirm="Revise it?">Revise</button></form></main></body>"""
DIALOG = """<body><main><h1>Send it on</h1><div data-modal-body><form method="post" action="/items/1"><input type="hidden" name="outcome" value="go">
<label for="n">Note</label><textarea name="note" id="n" required></textarea>
<input type="radio" name="kind" value="a" required><input type="radio" name="kind" value="b" checked required>
<select name="assign:step"><option value="">-</option><option value="kay">Kay Ng</option></select>
<button class="primary">Send it on</button></form></div></main></body>"""


class App:
    """``/`` and its dialog; what is posted is kept."""

    def __init__(self):
        self.posted, self.refuse = [], ""

    def handle(self, method, path, headers, body):
        if method == "POST":
            self.posted.append((path, dict(urllib.parse.parse_qsl(body.decode()))))
            if self.refuse:
                return 422, {}, f"<main><p role=alert>{self.refuse}</p></main>".encode()
            return (204, {"X-Redirect": "/done"}, b"") if headers.get("x-modal") else (303, {"Location": "/done"}, b"")
        return (200, {}, (DIALOG if path.startswith("/items/") else PAGE).encode()) if path != "/gone" else (404, {}, b"")


@pytest.fixture
def at():
    p = Player(App(), "kay")
    p.goto("/")
    return p


def test_a_target_is_found_by_the_recorder_s_rules(at):
    page = tree(PAGE)
    assert [n.text for n in select(page, ".card:has(> h3:text-is('What changes')) > ul")] == ["One"]
    assert select(page, "h3:has-text('changes') + *")[0].tag == "ul" and select(page, "tr#v1 td")[0].text == "1"
    assert select(page, "main table >> nth=-1")[0].attrs["class"] == "last" and select(page, "a[href*='team']")[0].text == "Kay"
    for none in ("a[href^='team']", "h1.card", "h3:has-text('What stays')", "h3:text-is('What')", ".card:has(> h1)"):
        assert not select(page, none), none
    assert at.find("waiting for").tag == "p" and at.find("exact=Kay").tag == "a" and at.find("row=Version").tag == "th"
    for gone in ("Put away", "Inside", "In a script", "exact=Order", "css=dialog[open]", "Note"):
        with pytest.raises(Miss):
            at.find(gone)
    with pytest.raises(Miss, match="404"):
        at.goto("/gone")


def test_a_click_must_do_what_the_step_says(at):
    at.click("Send it on…", dialog=True)
    assert at.find("Note") and at.find("css=dialog[open] textarea[name='note']")
    with pytest.raises(Miss, match="note is required"):
        at.click("css=dialog[open] button.primary", nav=True)
    at.fill("css=dialog[open] textarea[name='note']", "All there")
    at.choose("css=dialog[open] select[name^='assign:']", "Kay Ng")
    with pytest.raises(Miss, match="does not offer"):
        at.choose("css=dialog[open] select", "Nobody")
    at.app.refuse = "Not while a field is open"
    with pytest.raises(Miss, match="Not while a field is open"):
        at.click("css=dialog[open] button.primary", nav=True)
    at.app.refuse = ""
    at.click("css=dialog[open] button.primary", nav=True)
    assert at.app.posted[-1] == ("/items/1", {"outcome": "go", "note": "All there", "kind": "b", "assign:step": "kay"}) and at.path == "/done"
    for wrong in ({}, {"dialog": True}):
        with pytest.raises(Miss, match="goes to another page"):
            at.click("Elsewhere", **wrong)
    with pytest.raises(Miss, match="nothing to click"):
        at.click("Order 7")


def test_a_move_that_asks_first_is_made_by_the_button_that_answers(at):
    at.click("exact=Revise", dialog=True)
    assert at.app.posted == [] and at.find("Revise it?")
    at.click("css=dialog[open] button.primary", nav=True)
    assert at.app.posted == [("/revise", {})]
