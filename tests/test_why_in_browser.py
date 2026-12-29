"""Why can't someone open this?, as a person asks it, in headless Chrome over the running app (#682): from the record's menu with the
keyboard alone, at a phone's width and a desktop's. The answer has the focus when it comes, so a screen reader reads it first; nothing
scrolls sideways; Esc closes it over the same page (all invented)."""
import pytest

from conftest import private
from chrome_helper import chrome_tab
from dmstree import doc, ref
from test_kept_in_a_place import places  # noqa: F401 - a fixture
from test_under_a_record import served
from test_workflow_editor_in_browser import Driven

pytestmark = pytest.mark.integration   # a browser

DIALOG = "document.querySelector('dialog.form-modal[open]')"
WHERE = f"(() => {{ const a = document.activeElement, d = {DIALOG}; return [a.tagName, a.name || a.textContent.trim(), !!d && d.contains(a)]; }})()"
FITS = f"""(() => {{ const d = {DIALOG}, b = d.getBoundingClientRect();
  return b.left >= 0 && b.right <= innerWidth + 1 && document.documentElement.scrollWidth <= innerWidth && d.querySelector('.fm-body').scrollWidth <= d.querySelector('.fm-body').clientWidth; }})()"""


@pytest.mark.parametrize("wide", [390, 1280])
def test_it_is_asked_and_read_with_the_keyboard_alone(places, wide):  # noqa: F811
    h, at = places
    shut = private(h, h.create_record(h.member("rana"), "Space", {**h.space_defaults("Space"), "name": "The office"}), ["rana", "sam"])
    plan = ref(doc(h, "sam", "Rent", shut))
    with served(h, dev=True) as base, chrome_tab(f"{base}/records/{plan}", cookie=("nova_as", "rana"), window=(wide, 800)) as (chrome, tab, _):
        d = Driven(chrome, tab)
        d.run("window.stayed = true; document.querySelector('.rec-menu:not(.rec-add) > summary').focus()")
        d.key("Enter")
        d.until("document.querySelector('.rec-menu:not(.rec-add)').open")
        d.run("document.querySelector('.rec-menu a[href$=\"/why\"]').focus()")
        d.key("Enter")
        d.until(f"{DIALOG} && {DIALOG}.querySelector('select[name=person]')")
        assert d.run(WHERE) == ["SELECT", "person", True] and d.run(FITS)
        # the box has its label, and nobody is chosen for whoever asks
        assert d.run(f"[{DIALOG}.querySelector('select').labels[0].firstChild.textContent, {DIALOG}.querySelector('select').value]") == ["Who", ""]
        d.run(f"(() => {{ const s = {DIALOG}.querySelector('select'); s.value = 'liam'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")
        d.key("Tab")
        assert d.run(WHERE)[:2] == ["BUTTON", "Say why"]
        d.key("Enter")
        d.until(f"{DIALOG} && {DIALOG}.querySelector('.why-head')")
        tag, words, inside = d.run(WHERE)
        assert tag == "H2" and words.startswith("Liam Fraser can’t open this") and inside and d.run(FITS)
        rows = d.run(f"[...{DIALOG}.querySelectorAll('.why-acts li')].map((x) => [x.className, x.querySelector('b').textContent])")
        assert [x[1].split(":")[0] for x in rows] == ["View", "Create", "Edit", "Move", "Comment", "Delete", "Limit"]
        assert all(words.split(": ")[1] == said for said, words in rows)   # said in words, not by the mark and its colour alone
        low = f"[...{DIALOG}.querySelectorAll('form :is(select, button, .btn)')].filter((x) => x.getBoundingClientRect().height < 44).length"
        assert wide > 640 or d.run(low) == 0   # a finger finds each of them
        d.key("Escape")
        d.until(f"!{DIALOG}")
        assert d.run("[window.stayed, location.pathname]") == [True, f"/records/{plan}"]
