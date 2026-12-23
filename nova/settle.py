"""An agent that settles its own open questions before it answers (core contract 1.13).

An agent whose reviewed profile says ``settle = true`` keeps a **research list** in its research conversation: its own words, written
as a markdown task list, one question to settle on each line:

    - [ ] a question it has not settled
    - [x] one it has settled
    - [-] one it could not settle from what it could read (it says why)

Nova reads that list from what the agent wrote, never from its hidden thinking, and does two things with it:

* **Settling.** When the agent gives an answer (it makes no more tool calls) while its latest list still has a question
  open, the caller asks the model to carry on instead of ending the turn: it is told which questions are open, and to settle
  each or mark it ``- [-]`` with the reason. This happens at most :data:`ROUNDS` times in a turn and only while the turn
  may still call tools; after that the answer stands, with the open questions shown as open.
* **Showing.** Each message that carries a list gets a ``research`` part (the questions and whether each is settled), so a page
  can show the list as it fills in. The words of the message are not changed. The list's heading counts honestly:
  "all 3 settled" only when every question is; a question the agent let go (``- [-]``) is "left open" ("Research: 5 settled, 1
  left open"), never counted settled.

**In a step that works through a list in parts** (core contract 1.90) the workflow asks for it, not the profile: ``in_parts.settle`` names
the note that holds an element's research list. The runner (``AgentRunner._element``) reads that note as the hub keeps it in the
scratchpad, with :func:`items` and :func:`unsettled`, and asks again with :func:`nudge` while a question is open, bounded by the
element's ``prompts``. Out of prompts the element ends as assessed, and its questions stay open in the note for whoever reads it.

An agent that does not opt in is never read for a list, never asked to settle and is shown no part. Nothing here gives an
agent a tool or a write: the list is words in the agent's own messages.
"""

from __future__ import annotations

import re

KIND = "research"      # the part's kind, on a message that carries a list
ROUNDS = 3             # the most extra rounds a turn is given to settle what is open
MAX_ITEMS = 40         # questions of one list that are kept (a longer list is cut)
MAX_TEXT = 300         # characters of one question that are kept

# one line of a list: a bullet or number, then [ ], [x] or [-], then the question
LINE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\[([ xX-])\][ \t]+(\S.*?)[ \t]*$")
STATE = {" ": "open", "x": "settled", "X": "settled", "-": "dropped"}

RULE = ("Keep a research list in this conversation. When a question needs looking up, first write what you need to settle as a "
        "task list in your own words, one question to a line: `- [ ] question`. Look each one up from the best "
        "source you can read, and each time you report progress write the whole list again with `- [x]` on every "
        "question you have settled, or `- [-]` and the reason on one you cannot settle from anything you can read. The "
        "person sees this list as your progress, so keep it true and add a question the moment you find you need to "
        "settle one. Do not answer while a question on it is open: you will be asked to carry on. Use a task list "
        "only for this list, never inside the answer itself.")


def items(text) -> list[dict]:
    """The research list a message holds: ``[{"text", "state"}]`` (``state``: open, settled or dropped), its task lines in
    order; empty when it holds none."""
    out = []
    for line in str(text or "").splitlines():
        m = LINE.match(line)
        if m and len(out) < MAX_ITEMS:
            out.append({"text": m.group(2)[:MAX_TEXT], "state": STATE[m.group(1)]})
    return out


def part(found: list[dict]) -> dict | None:
    """The ``research`` part for a list (None for no list)."""
    return {"kind": KIND, "items": [dict(i) for i in found]} if found else None


def unsettled(found: list[dict] | None) -> list[str]:
    """The questions of a list that are still open."""
    return [i["text"] for i in found or [] if i["state"] == "open"]


def nudge(left: list[str]) -> str:
    """What the model is told, after its answer, while questions are open (a note that is nobody's message)."""
    shown = "\n".join(f"- [ ] {q}" for q in left[:MAX_ITEMS])
    return ("(Your research list still has questions open:\n" + shown + "\nDo not answer yet. Settle each from the best "
            "source you can read, or mark it `- [-]` with the reason it cannot be settled, write the whole list again "
            "with its marks, and then answer.)")
