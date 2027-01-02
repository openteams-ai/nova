"""The stage band above a record's History table (nova/web/history_band.py, ``HistoryPages._history_band``): a segment for each
stage as wide as the time the record spent there, a tick for each change shaped by its kind, every fact also in words, the same
stages as a strip on a narrow screen. The geometry is tested with times given (nothing reads a clock); the page on the boatyard
copy of tests/test_history_rows.py, its versions put back to known days."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from chrome_helper import app_css, chrome_json

from conftest import M
from nova.web import assets, history_band
from test_history_page import history, web  # noqa: F401 - the fixture
from test_history_rows import ann, made, stateless_vessels, yard  # noqa: F401 - the fixture

DAY0 = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)
ROOM = history_band.W - 2 * history_band.EDGE


def stage(label, days, *, at=0.0, now=False):
    start = DAY0 + timedelta(days=at)
    return {"label": label, "tone": "default", "start": start, "end": start + timedelta(days=days), "now": now}


def tick(days, kind="field", words="a change"):
    return {"at": DAY0 + timedelta(days=days), "kind": kind, "words": words}


# ------------------------------------------------------------------------------------------------ the geometry
def test_a_segment_is_as_wide_as_the_time_the_stage_lasted():
    lay = history_band.layout([stage("Open", 1), stage("In review", 3, at=1), stage("Closed", 6, at=4, now=True)], [])
    widths = [g["w"] for g in lay["segments"]]
    assert widths == pytest.approx([ROOM * 0.1, ROOM * 0.3, ROOM * 0.6])
    assert sum(widths) == pytest.approx(ROOM)
    xs = [g["x"] for g in lay["segments"]]
    assert xs[0] == history_band.EDGE and xs[1] == pytest.approx(xs[0] + widths[0]) and xs[2] == pytest.approx(xs[1] + widths[1])


def test_a_stage_too_short_to_see_is_held_to_the_least_width_and_the_others_share_the_rest_in_proportion():
    lay = history_band.layout([stage("Open", 1 / 86400), stage("In review", 1, at=0.0), stage("Closed", 3, at=1, now=True)], [])
    widths = [g["w"] for g in lay["segments"]]
    assert widths[0] == history_band.MIN_SEG
    assert widths[1:] == pytest.approx([(ROOM - history_band.MIN_SEG) * 0.25, (ROOM - history_band.MIN_SEG) * 0.75])
    nothing = history_band.layout([stage("Open", 0), stage("Done", 0, now=True)], [])
    assert [g["w"] for g in nothing["segments"]] == [ROOM / 2, ROOM / 2]   # no time passed: equal shares


def test_a_tick_stands_where_its_change_happened_and_changes_of_a_kind_in_one_place_are_one_tick():
    lay = history_band.layout([stage("Open", 2), stage("In review", 8, at=2, now=True)],
                              [tick(0, "created"), tick(2, "move"), tick(6, "field", "one"), tick(6, "field", "two"), tick(6, "comment")])
    a, b = lay["segments"]
    by = {(t["kind"], round(t["x"])): t for t in lay["ticks"]}
    assert by[("created", round(a["x"]))]["shape"] == "diamond" and by[("move", round(b["x"]))]["shape"] == "triangle"
    mid = round(b["x"] + b["w"] / 2)
    field, comment = by[("field", mid)], by[("comment", mid)]
    assert field["count"] == 2 and "2 changes" in field["words"] and comment["count"] == 1 and comment["shape"] == "ring"
    assert len({t["shape"] for t in lay["ticks"]}) == 4   # a shape for each kind, so none is told by colour alone
    assert history_band.layout([], [tick(1)])["ticks"] == []


def test_ticks_of_two_kinds_in_one_place_go_down_a_row_each_so_no_shape_lies_on_another():
    stages = [stage("Open", 10, now=True)]
    lay = history_band.layout(stages, [tick(5, "signature"), tick(5, "field"), tick(5.001, "move"), tick(9, "comment")])
    at = {t["kind"]: (round(t["x"]), t["row"]) for t in lay["ticks"]}
    assert [at[k][1] for k in ("field", "move", "signature")] == [0, 1, 2] and at["comment"][1] == 0   # one apart starts at the top again
    one = history_band.layout(stages, [tick(5, "field"), tick(5.1, "field"), tick(9, "move")])
    assert [t["row"] for t in one["ticks"]] == [0, 0, 0] and lay["height"] == one["height"] + 2 * history_band.ROW_H   # a kind may touch itself
    svg = history_band.draw(lay, say=str, kinds=[(k, "", k.title()) for k in history_band.SHAPES], title="t")
    top = {k: float(y) for k, y in re.findall(r'<g class="hist-tick (\w+)"><(?:circle [^>]*cy="|rect [^>]* y="|polygon points="[\d.]+,)([\d.]+)', svg)}
    row = lambda n: history_band.TICK_Y + n * history_band.ROW_H  # noqa: E731
    assert (top["field"], top["move"], top["signature"]) == (row(0), row(1) - history_band.MARK, row(2) - history_band.MARK)   # drawn there too
    # the legend is under the last row, inside the drawing
    legend = [float(y) for y in re.findall(r'hist-key \w+">.*?<text x="[\d.]+" y="([\d.]+)">', svg)]
    assert len(legend) == 4 and min(legend) > history_band.TICK_Y + 2 * history_band.ROW_H + 2 * history_band.MARK and max(legend) < lay["height"]


# ------------------------------------------------------------------------------------------------ the page
def _two_stages(hub):
    """Open for two days, in review for five, then open again (now: the frozen 17:00 UTC of the 8th)."""
    ref = made(hub)
    hub.update_record(ann(hub), ref, {"weather": "fair"})
    hub.move_record(ann(hub), ref, "review", comment="Over")
    hub.move_record(ann(hub), ref, "open", comment="Back")
    for n, at in ((1, "2026-12-01T17:00:00Z"), (2, "2026-12-01T17:00:00Z"), (3, "2026-12-03T17:00:00Z")):
        hub.db.record_versions.update({"_id": f"{ref}@{n}"}, {"$set": {"at": at}})
    return ref


def _segments(page):
    return re.findall(r'<g class="hist-seg ([^"]*)"><rect x="([\d.]+)" y="\d+" width="([\d.]+)" height="\d+"/>(?:<text[^>]*>([^<]*)</text>)?<title>([^<]*)</title></g>', page)


def test_the_band_has_a_segment_for_each_stage_as_wide_as_its_time(yard, web):
    hub = yard
    ref = _two_stages(hub)
    page = history(web, hub, "ann", ref)
    segs = _segments(page)
    assert len(segs) == 3
    widths = [float(s[2]) for s in segs]
    free = ROOM - history_band.MIN_SEG   # the last stage, open now, lasted no time: held to the least width
    assert widths == pytest.approx([free * 2 / 7, free * 5 / 7, history_band.MIN_SEG], abs=0.2)
    assert [s[0].endswith(" now") for s in segs] == [False, False, True]   # the stage it is in now is ringed, and says so in words below
    assert [s[3] for s in segs] == ["Open", "In review", ""]   # a label is drawn where it fits; the last is 28 wide and has its words in its title


def test_every_segment_and_tick_has_its_words_and_the_stages_are_written_out(yard, web):
    hub = yard
    ref = _two_stages(hub)
    page = history(web, hub, "ann", ref)
    band = page[page.index('<section class="hist-band"'):page.index("</section>", page.index('<section class="hist-band"'))]
    assert re.search(r'<svg class="hist-svg"[^>]* role="img" aria-label="Stages of the record: 3, from 2026-12-01 13:00 to now;[^"]*"', band)
    assert "<title>Stages of the record: 3" in band
    titles = [s[4] for s in _segments(band)]
    assert titles == ["Open: 2026-12-01 13:00 to 2026-12-03 13:00", "In review: 2026-12-03 13:00 to 2026-12-08 13:00",
                      "Open: 2026-12-08 13:00 to now"]
    words = re.search(r'<ol class="plain">(.*?)</ol>', band, re.S).group(1)
    assert re.findall(r"<li>(.*?)</li>", words) == [
        "<b>Open</b>: 2026-12-01 13:00 to 2026-12-03 13:00, for 2 days", "<b>In review</b>: 2026-12-03 13:00 to 2026-12-08 13:00, for 5 days",
        "<b>Open</b>: 2026-12-08 13:00 to now, where it is now"]
    ticks = re.findall(r'<g class="hist-tick (\w+)">(?:<[^>]+/>)+<title>([^<]*)</title></g>', band)
    assert {k for k, _ in ticks} == {"created", "field", "move"} and all("(by Ann Lowe)" in t and "2026-12-0" in t for _, t in ticks)
    assert any(t.startswith("2026-12-01 13:00 · Field: Weather") for _, t in ticks)
    for kind, word in (("created", "Created"), ("field", "Field"), ("move", "Move")):   # the legend: a shape and its word
        assert re.search(rf'<g class="hist-tick hist-key {kind}">(?:<[^>]+/>)+<text[^>]*>{word}</text></g>', band)


def test_a_narrow_screen_gets_the_same_stages_as_a_strip_in_place_of_the_drawing(yard, web):
    hub = yard
    ref = _two_stages(hub)
    page = history(web, hub, "ann", ref)
    strip = re.search(r'<ol class="jr-strip hist-strip"[^>]*>(.*?)</ol>', page, re.S).group(1)
    assert re.findall(r'<span class="loz \w+">([^<]*)</span> <span class="muted small">([^<]*)</span>', strip) == [
        ("Open", "2026-12-01 13:00"), ("In review", "2026-12-03 13:00"), ("Open", "2026-12-08 13:00")]
    assert "<li class=now>" in strip
    css = assets.CSS
    assert ".hist-band .hist-strip{display:none" in css
    assert "@media (max-width:640px){.hist-band .hist-svg{display:none}.hist-band .hist-strip{display:flex}}" in css


def test_a_record_of_a_type_with_no_lifecycle_has_no_band(stateless_vessels, yard, web):
    hub = yard
    vessel = f"Vessel/{hub.create_record(M(hub, 'una'), 'Vessel', {'name': 'Wren', 'hull': 'H-7'})['id']}"
    assert hub.record_type("Vessel").lifecycle is None
    page = history(web, hub, "una", vessel)
    assert "history-table" in page and "hist-band" not in page and "hist-svg" not in page
    assert "hist-band" in history(web, hub, "ann", made(hub))


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width, svg, strip", [(1440, "block", "none"), (390, "none", "flex")])
def test_a_wide_screen_shows_only_the_drawing_and_a_narrow_one_only_the_strip_as_the_browser_computes_it(yard, web, width, svg, strip):
    hub = yard
    page = history(web, hub, "ann", _two_stages(hub))
    band = re.search(r'<section class="hist-band".*?</section>', page, re.S).group(0)   # (the later .jr-strip rule must not win)
    script = ("document.getElementById('out').textContent = JSON.stringify({"
              "svg: getComputedStyle(document.querySelector('.hist-band .hist-svg')).display,"
              "strip: getComputedStyle(document.querySelector('.hist-band .hist-strip')).display});")
    doc = (f"<!doctype html><meta charset=utf-8><style>{app_css()}</style><body>{band}<pre id=out></pre>"
           f"<script>window.addEventListener('load', () => {{ {script} }});</script></body>")
    assert chrome_json(doc=doc, window=(width, 800)) == {"svg": svg, "strip": strip}


@pytest.mark.integration   # a browser
def test_the_strip_keeps_a_stage_its_mark_and_its_date_apart(yard, web):
    """On a narrow screen a stage's name used to touch its date, and the ring of the current one to lie over it; the mark before
    the next stage stands as far from the date before it."""
    hub = yard
    page = history(web, hub, "ann", _two_stages(hub))
    band = re.search(r'<section class="hist-band".*?</section>', page, re.S).group(0)
    script = """[getComputedStyle(document.querySelector('.hist-strip')).columnGap].concat([...document.querySelectorAll('.hist-strip li')].map(li => {
      const [loz, date] = [...li.children].map(c => c.getBoundingClientRect()); return Math.round(date.left - loz.right); }))"""
    doc = (f"<!doctype html><meta charset=utf-8><style>{app_css()}</style><body>{band}<pre id=out></pre><script>"
           f"window.addEventListener('load', () => {{ document.getElementById('out').textContent = JSON.stringify({script}); }});</script></body>")
    assert chrome_json(doc=doc, window=(390, 800)) == ["6px", 6, 6, 6]
