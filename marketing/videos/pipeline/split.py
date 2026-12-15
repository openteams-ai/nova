"""A split scene: two people side by side in one frame.

    [scene.7]
    split = ["ethan", "chloe"]        # two people the directions sign in: the left pane, then the right one
    steps = [{at = 1, click = "Edit", pane = "right"}]   # a step runs in its pane (default "left")

The recorder (pipeline/recorder.py) opens one signed-in browser context for each person, so they have a cookie each,
as two people at two screens do. Each context is half the video's width, 960 px, and 1048 px high: a 32 px bar above
each page carries the person's name, so nothing of the page is covered, and a 4 px divider sits on the seam. A pane is
960 px wide, which is as wide as Nova's page goes down to without turning into its narrow layout. Both panes are
captured on the one clock; this module joins their frames into frames of the video's size, in the page split.js
(drawn by the browser, as every frame already is).

This module is plain Python with no libraries, so the directions check and the tests need nothing the build does."""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent
W, H = 1920, 1080  # the video's size (recorder.py has the same)
LABEL = 32  # px: the bar above each pane, for the person's name
DIVIDER = 4  # px: the line on the seam, over the panes' two inner edges (2 px each)
PANE_W, PANE_H = W // 2, H - LABEL
PANES = ("left", "right")
MIN_GAP = 0.04  # seconds: frames of the two panes closer than this are joined into one (25 a second at most)


def layout() -> dict:
    """The sizes split.js draws with."""
    return {"w": W, "h": H, "label": LABEL, "divider": DIVIDER, "pane": PANE_W}


def split_of(directions: dict, n: int) -> list[str] | None:
    """Scene n's `split`, or None."""
    d = (directions.get("scene") or {}).get(str(n)) or {}
    return d.get("split")


def signed_in(directions: dict, scenes) -> set[str]:
    """The people the directions sign in: its `sign`, its people, and every scene's member."""
    ids = set(directions.get("sign") or [])
    ids |= {p["id"] for p in directions.get("people") or [] if isinstance(p, dict) and "id" in p}
    ids |= {s.member for s in scenes if getattr(s, "member", None)}
    return ids


def check_split(n: int, split, signed: set[str], scene=None):
    """`split` is two different people the directions sign in; the scene is a hub scene (it has a member)."""
    where = f"[scene.{n}]: split = {split!r}"
    if (not isinstance(split, list) or len(split) != 2 or not all(isinstance(x, str) and x for x in split)
            or split[0] == split[1]):
        raise SystemExit(f"{where}: two different people, [\"left\", \"right\"] by their ids")
    if lost := [x for x in split if x not in signed]:
        raise SystemExit(f"{where}: {', '.join(lost)} is not signed in by the directions (sign = [...], [[people]], "
                         f"or a scene's member; those are: {', '.join(sorted(signed)) or 'none'})")
    if scene is not None and (scene.member is None or getattr(scene, "portal", False)):
        raise SystemExit(f"[scene.{n}]: split is for a scene on the hub; this one is a card or on the portal")


def check_pane(n: int, where: str, act: dict, split):
    """A step's `pane`: "left" or "right", and only in a split scene."""
    if "pane" not in act:
        return
    if not split:
        raise SystemExit(f"scene {n}, {where}: {act!r}: pane goes in a split scene ([scene.{n}] split = [...])")
    if act["pane"] not in PANES:
        raise SystemExit(f"scene {n}, {where}: {act!r}: pane is \"left\" or \"right\"")


def labels(directions: dict, split: list[str]) -> list[str]:
    """What each pane's bar says: the person's name from the directions' people, else their id."""
    names = {p["id"]: p.get("name") for p in directions.get("people") or [] if isinstance(p, dict) and "id" in p}
    return [names.get(x) or x.replace("-", " ").title() for x in split]


def merge(left: list[tuple[str, float]], right: list[tuple[str, float]], min_gap: float = 0.0
          ) -> list[tuple[str, str, float]]:
    """The two panes' frames, each (path, seconds), joined: (left path, right path, seconds) for every moment either
    pane changed (the other as it was then), once both have a first frame. Changes at one moment make one frame; with
    `min_gap`, changes closer than it to the frame before are held back to the next, and the last change always makes
    its frame."""
    events = sorted([(t, 0, p) for p, t in left] + [(t, 1, p) for p, t in right], key=lambda e: (e[0], e[1]))
    have: list = [None, None]
    out: list[tuple[str, str, float]] = []
    for i, (t, side, path) in enumerate(events):
        have[side] = path
        if None in have:
            continue
        last = i == len(events) - 1
        if out and out[-1][2] == t:
            out[-1] = (have[0], have[1], t)
        elif out and t - out[-1][2] < min_gap and not last:
            continue
        elif out and last and t - out[-1][2] < min_gap:
            out[-1] = (have[0], have[1], out[-1][2])  # the last state, in the frame just before
        else:
            out.append((have[0], have[1], t))
    return out
