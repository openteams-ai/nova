"""The sponsor approves held high-risk work from a page."""

import re
import urllib.parse

from conftest import M
from test_rules import _high_risk_reorder
from nova.web.server import App


def test_the_sponsor_approves_from_the_page(hub):
    run, hold = _high_risk_reorder(hub)
    app = App(hub, dev=True)
    amara, jo = {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, {"cookie": "nova_as=jo", "sec-fetch-site": "same-origin"}
    code, _, body = app.handle("GET", f"/items/{hold}", amara, b"")
    assert code == 200 and b"waits for you" in body and b"approve" in body
    code, _, body = app.handle("GET", f"/items/{hold}", {"cookie": "nova_as=liam"}, b"")
    assert b"You cannot decide this" in body  # another technician sees it, and may not decide it
    code, _, body = app.handle("GET", f"/items/{hold}", jo, b"")
    assert code == 404 and b"reorder" not in body.lower()  # the front desk may not see a parts order step at all
    code, _, body = app.handle("GET", f"/items/{hold}", amara, b"")
    seen = re.search(rb'name="seen" value="([0-9a-f]{64})"', body).group(1)
    form = {**amara, "content-type": "application/x-www-form-urlencoded"}
    code, _, _ = app.handle("POST", f"/items/{hold}/decide", form, b"outcome=approve&comment=ok")
    assert code == 422  # signed without having been shown the answer
    code, _, _ = app.handle("POST", f"/items/{hold}/decide", form, b"outcome=approve&comment=ok&seen=" + seen)
    assert code == 303
    assert hub.engine.run(run["id"])["steps"]["prepare"]["state"] == "done"
    code, _, body = app.handle("GET", "/", {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200


def test_a_decision_over_the_api_signs_what_the_context_showed(hub):
    import json
    run, hold = _high_risk_reorder(hub)
    app = App(hub, dev=True)
    amara = {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin", "content-type": "application/json"}
    code, _, _ = app.handle("POST", f"/api/items/{hold}/decide", amara, b'{"outcome": "approve"}')
    assert code == 422  # no seen
    code, _, body = app.handle("GET", f"/api/items/{hold}/context", amara, b"")
    seen = json.loads(body)["seen"]
    code, _, _ = app.handle("POST", f"/api/items/{hold}/decide", amara,
                            json.dumps({"outcome": "approve", "seen": seen}).encode())
    assert code == 200
    assert hub.engine.run(run["id"])["steps"]["prepare"]["state"] == "done"
    # outside dev mode a cookie is not a credential: it is sent without the signer meaning to
    amara_m = M(hub, "amara")  # the workshop's active orders are all asked for by now: write one more, on a customer she may reach
    agent = M(hub, "service-admin-agent")
    ellen = next(r for r in hub.records.search("PartsOrder", limit=None) if r["status"] == "active"
                 and not hub.restrictions.withholds_from(agent, r["subject"]["reference"], reaching=True))["subject"]
    rx = hub.create_record(amara_m, "PartsOrder", {
        "status": "draft", "intent": "order", "subject": ellen, "medicationCodeableConcept": {"text": "Drive belt 500 mm"},
        "dosageInstruction": [{"text": "1 piece per service"}], "dispenseRequest": {"quantity": {"value": 1, "unit": "piece"}}})
    hub.sign_record(amara_m, f"PartsOrder/{rx['id']}", "I order this part as written")
    run, hold = _high_risk_reorder(hub)
    strict = App(hub, dev=False)
    code, _, _ = strict.handle("POST", f"/api/items/{hold}/decide", amara,
                               json.dumps({"outcome": "approve", "seen": seen}).encode())
    assert code in (401, 403)


def test_dev_mode_asks_for_the_passphrase_as_in_use_and_only_one_never_set_may_be_left_empty(hub):
    """Dev mode signs as the hub does in use: the passphrase is asked for in the same words, with no dev line (its
    sign-in page says what differs). A signer who has set no passphrase may leave it empty; one who has set one gives
    it, and an empty one is refused."""
    from test_web import passphrase
    run, hold = _high_risk_reorder(hub)
    app = App(hub, dev=True)
    amara = {"cookie": "nova_as=amara", "sec-fetch-site": "same-origin"}
    body = app.handle("GET", f"/items/{hold}", amara, b"")[2].decode()
    assert "Your passphrase, to sign" in body and "Dev mode" not in body
    assert "Signing asks for the signer's passphrase" in app.handle("GET", "/login", {}, b"")[2].decode()
    words = passphrase(hub, "amara")
    me = M(hub, "amara")
    assert app._sign_prompt(me) == App(hub)._sign_prompt(me)  # set: what is asked reads as in use, and is required
    assert 'autocomplete="current-password" required>' in app._sign_prompt(me)
    body = app.handle("GET", f"/items/{hold}", amara, b"")[2].decode()
    seen = re.search(r'name="seen" value="([0-9a-f]{64})"', body).group(1).encode()
    form = {**amara, "content-type": "application/x-www-form-urlencoded"}
    code, _, _ = app.handle("POST", f"/items/{hold}/decide", form, b"outcome=approve&comment=ok&seen=" + seen)
    assert code != 303 and hub.engine.run(run["id"])["steps"]["prepare"]["state"] != "done"
    code, _, _ = app.handle("POST", f"/items/{hold}/decide", form, b"outcome=approve&comment=ok&seen=" + seen
                            + b"&passphrase=" + urllib.parse.quote(words).encode())
    assert code == 303 and hub.engine.run(run["id"])["steps"]["prepare"]["state"] == "done"


def test_dev_mode_marks_the_passphrase_optional_only_for_a_signer_who_has_set_none(hub):
    """A signer with no passphrase signs with none in dev mode: the box says so (no star, a note, not required) rather
    than marking it required and taking nothing; outside dev mode, and once one is set, it is required with its star."""
    from test_web import passphrase
    me = M(hub, "amara")
    dev = App(hub, dev=True)._sign_prompt(me)
    assert "optional in dev mode" in dev and " required" not in dev and "sign *" not in dev
    strict = App(hub)._sign_prompt(me)  # outside dev mode, with none set, it also says to set one first
    assert "optional" not in strict and "sign *" in strict and strict.endswith("required></label>")
    passphrase(hub, "amara")
    set_ = App(hub, dev=True)._sign_prompt(me)
    assert "optional" not in set_ and "sign *" in set_ and set_.endswith("required></label>")
