"""A move on work that was finished already (a second click, two people or two tabs at once) is answered with a page that
says what it was, who finished it and when, and the way back to its record, never as a refusal of the move. Walked on the
workshop (tests/packs/workshop): ``App._already_done`` and ``App.post_item``."""

import re

import pytest

from conftest import M, item_for
from test_record_page import _ellen
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _words(page: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


def _answered(hub):
    """A customer's question whose technician step was answered by Noor: its item is done."""
    run = hub.engine.start(M(hub, "jo"), "workshop-customer-question", record=_ellen(hub),
                           inputs={"question": "Use the cream how often?"})
    iid = item_for(hub, run, "technician")
    hub.engine.complete(M(hub, "noor"), iid, {"answer": "Twice daily."})
    assert hub.engine.item(iid)["status"] == "done"
    return run, iid


def test_a_second_move_on_work_that_is_done_says_it_was_done_by_whom_and_when_with_a_way_back(hub, server):
    run, iid = _answered(hub)
    back = f"/records/{run['record']}"
    for verb in ("claim", "complete", "decide", "release", "take-over"):
        code, page = call(server, "POST", f"/items/{iid}/{verb}", token(hub, "noor"), form={"_back": back})
        assert code == 409, (verb, code)
        words = _words(page)
        assert "Already done" in words and re.search(r"was already done by (\w+ )?Noor Siddiqui on \d{4}-\d\d-\d\d", words), (verb, words[:300])
        assert "Nothing was changed by this one." in words
        assert "may not take" not in words
        assert f'<a class="btn" href="{back}" data-modal-close>Back to the record</a>' in page, verb
    # a way back that is not Nova's own is not followed: the record's own page is
    code, page = call(server, "POST", f"/items/{iid}/claim", token(hub, "noor"), form={"_back": "https://elsewhere.example/"})
    assert code == 409 and "elsewhere.example" not in page and 'class="btn" href="/' in page


def test_a_move_on_work_that_was_cancelled_says_it_was_cancelled(hub, server):
    run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_ellen(hub),
                           inputs={"reason": "a form for my employer", "kind": "forms", "urgency": "routine"})
    iid = item_for(hub, run, "propose")
    hub.engine.cancel(M(hub, "jo"), run["id"], "booked by phone")
    assert hub.engine.item(iid)["status"] == "cancelled"
    code, page = call(server, "POST", f"/items/{iid}/claim", token(hub, "jo"), form={})
    words = _words(page)
    assert code == 409 and "Already done" in words and "was already cancelled" in words


def test_an_acknowledgement_is_not_stopped_by_an_item_that_is_done(hub, server):
    """``ack`` only closes a notice: it is the one verb that never asks whether the work is finished."""
    _, iid = _answered(hub)
    code, _ = call(server, "POST", f"/items/{iid}/ack", token(hub, "noor"), form={})
    assert code != 409
