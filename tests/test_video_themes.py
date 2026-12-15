"""The video pipeline's two looks (marketing/videos/pipeline/themes.py): a directions file's `theme`, the palettes'
contrast on their grounds, and that a light video draws on a light ground everywhere the pipeline draws."""

import re
import sys
from pathlib import Path

import pytest

VIDEOS = Path(__file__).resolve().parents[1] / "marketing" / "videos"
sys.path.insert(0, str(VIDEOS))

from pipeline import closing, storycards, themes  # noqa: E402


def test_a_directions_theme_is_dark_by_default_light_when_asked_and_nothing_else():
    assert themes.theme_of({}) == "dark"
    assert themes.theme_of({"theme": "dark"}) == "dark"
    assert themes.theme_of({"theme": "light"}) == "light"
    for bad in ("Light", "bogus", "", None, True, 1):
        with pytest.raises(SystemExit, match="theme ="):
            themes.theme_of({"theme": bad})


def test_the_directions_file_accepts_the_theme_key_and_checks_it():
    src = (VIDEOS / "pipeline" / "directions.py").read_text()
    assert re.search(r'TOP = \{[^}]*"theme"', src)
    assert re.search(r"theme_of\(directions\)", src)  # check_file validates it before the hub starts


@pytest.mark.parametrize("theme", themes.THEMES)
def test_every_colour_pair_meets_its_contrast_in_each_theme(theme):
    rows = themes.colours(theme) + themes.overlay_colours(theme) + themes.closing_colours(theme)
    assert len(rows) > 40
    low = [(what, c, on, ratio, least) for what, c, on, ratio, least in rows if ratio < least]
    assert not low


def test_the_light_ground_is_light_and_the_dark_one_is_dark():
    assert themes.contrast(themes.CARDS["light"]["ground"], "#ffffff") < 1.2
    assert themes.contrast(themes.CARDS["dark"]["ground"], "#000000") < 1.3


def test_a_story_card_is_drawn_on_the_themes_ground_and_the_default_is_the_series_dark():
    spec = {"kind": "map", "title": "T", "stages": [{"name": "A", "who": "agent"}], "between": "x"}
    dark, light = storycards.html(spec), storycards.html(spec, "light")
    assert storycards.html(spec, "dark") == dark
    assert f"--ground:{themes.CARDS['dark']['ground']}" in dark
    assert f"--ground:{themes.CARDS['light']['ground']}" in light
    assert f"--ground:{themes.CARDS['dark']['ground']}" not in light
    # the actors keep their colours: the agent's mark is violet in both
    assert "--c:#7c3aed" in dark and "--c:#7c3aed" in light


def test_the_closing_is_a_pale_dawn_with_the_light_drawn_deeper_and_the_dark_one_a_night():
    dark, light = closing.html({}), closing.html({}, "light")
    assert "mix-blend-mode:screen" in dark and "mix-blend-mode:multiply" not in dark
    assert "mix-blend-mode:multiply" in light and "mix-blend-mode:screen" not in light
    assert f"background:{themes.CLOSING['dark']['sky']};" in dark
    assert f"background:{themes.CLOSING['light']['sky']};" in light and "background:#0f1b2d;" not in light
    assert "stop-color=\"#e0f2fe\"" in dark and "stop-color=\"#1e3a8a\"" in light  # the shell's rim


def test_the_overlay_reads_only_colours_both_palettes_give():
    used = set(re.findall(r"var\(--([a-z0-9-]+)\)", (VIDEOS / "pipeline" / "overlay.js").read_text()))
    used -= {"c", "s", "fs", "pad"}  # per-element variables (a callout's colour, the strip's sizes)
    for theme in themes.THEMES:
        assert used <= set(themes.OVERLAY[theme]), sorted(used - set(themes.OVERLAY[theme]))
    assert set(themes.OVERLAY["dark"]) == set(themes.OVERLAY["light"])
