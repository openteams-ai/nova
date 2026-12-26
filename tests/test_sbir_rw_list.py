"""The SME hands in an escalated chunk's "Filled..." lines (``TAG | value``), and a value may hold commas.

A list field typed into a form was cut at every comma as well as every line, so the analyst guard (``answers_of``) saw fragments and
the hand-in was refused with a 422. Now each line is one answer, whole."""
import re

from test_openteams_sbir import AGENT, firm, read, web  # noqa: F401  (the fixtures and helpers shared with the batch tests)
from test_openteams_sbir_submission import accepted, fill_loop, left_of, open_item, pf, running, word_field
from test_web import browser, passphrase

COMMAS = "{} (kept whole, with commas, and a second clause)."


def _given_up(firm):
    """The analyst agent gives the fill step up to people: (the submission's ref, the item's id)."""
    ref = accepted(firm, ("DEMO-N02-01",), fielded=True)["DEMO-N02-01"]
    iid = open_item(firm, running(firm, ref), "fill")["id"]
    firm.engine.claim(firm.member(AGENT), iid)
    firm.engine.release(firm.member(AGENT), iid, "I could not find the company's past work", escalate=True)
    return ref, iid


def _shown(firm, ref):
    return firm.pack.providers["dms-next-to-fill"](firm.engine, running(firm, ref), None, firm.member("chloe"))


def _to_the_cover_sheet(firm):
    """The first chunk (the cost workbook: numbers and a day) is handed in by the SME as the stand-in would answer it; the next
    (the cover sheet, with prose) goes up to people too. (the submission's ref, the open item of that chunk)."""
    ref, iid = _given_up(firm)
    shown = _shown(firm, ref)
    answers = firm.pack.standins["openteams-sbir-fill"]({"context": {"provider:dms-next-to-fill": shown}})["answer"]["fields"]
    firm.engine.complete(firm.member("chloe"), iid, {"fields": answers, "gaps": ""})
    nxt = open_item(firm, running(firm, ref), "fill")
    assert nxt, "the next chunk's fill step is not open"
    firm.engine.claim(firm.member(AGENT), nxt["id"])
    firm.engine.release(firm.member(AGENT), nxt["id"], "I could not find the company's past work", escalate=True)
    return ref, nxt["id"]


def test_the_sme_hands_in_filled_lines_whose_values_hold_commas_and_each_is_written_whole(firm, web):
    """On an escalated chunk the SME's "Filled" form (posted as a browser posts it, the lines in one box) is accepted, and every
    value reaches the document with its commas. Undo: split a list field's text at commas again (nova/fields.py) and this is a 422."""
    ref, iid = _to_the_cover_sheet(firm)
    shown = _shown(firm, ref)
    tags = shown["tags"]
    assert {"abstract", "pi_name"} <= set(tags)
    words = {"abstract": "Aerial inspection, done with small drones, cuts the cost of surveys, and the risk to crews.",
             "pi_name": "Dr. Avery Quinn, principal investigator, 12 years of imaging, lead of the lab"}
    lines = [f"{t} | {words[t]}" if t in words else f"{t} | Plain words for {t}" for t in tags]
    sme = browser(web)
    assert sme("POST", "/login", {"member": "chloe", "passphrase": passphrase(firm, "chloe")})[0] == 303
    code, page = sme("POST", f"/items/{iid}/complete", {"_dialog": "1", "outcome": "filled", "fields": "\n".join(lines), "gaps": ""})
    assert code == 303, re.sub(r"<[^>]+>", " ", page)[:600]
    assert firm.engine.item(iid)["step_id"] == "finish", "the hand-in was not accepted: the work did not move on"   # the one item walks on
    for tag, value in words.items():   # the whole value, commas and all, is in the document's field
        assert value in re.sub(r"<[^>]+>", "", word_field(firm, shown["document"], tag)), tag
    fill_loop(firm, ref)
    assert left_of(firm, ref) == {}
