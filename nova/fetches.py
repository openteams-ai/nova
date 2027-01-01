"""The places an action may fetch from (#770): ``fetches`` in its definition, ``nova.fetch`` in its code.

    "fetches": [{"id": "topics", "address": "https://www.example.org/api/topics?agency={agency}&start={start}",
                 "values": {"agency": {"one_of": ["A", "B"]}, "start": {"type": "integer"}}, "why": "the open topics"}]

    nova.fetch("topics", agency="A", start=100)     {"status", "content_type", "text", "truncated"}

The definition names the whole address. The host and the start of the path are fixed; a ``{value}`` stands only after them, and is one of a list
(written there, or ``{"setting": name}``, a list among the action's settings), a whole number or a date. Never free text, so no text an action has read
leaves through an address. Which listed value, which number (up to :data:`MAX_NUMBER`) or which date the code chooses can still carry something:
whoever approves the code sees what it sends. No part of a path climbs (``..``). The request is ``nova/internet.py``'s own GET: no header, cookie, key or body of the code's, only public
addresses, redirects to the same host alone.

A place with ``send`` is a form. The address is the page that has it; Nova reads the page, keeps the form's hidden fields, adds these and posts it
(``nova/outside.py``'s ``submit_form``: to the same host, no redirect followed, no cookie or header of the code's).

    {"id": "topics", "address": "https://www.example.org/search", "send": {"status": "Open", "kind": "{kind}"}, "values": {"kind": {"one_of": ["A"]}}, ...}

A field of ``send`` is a fixed text, or one ``{value}`` of those above. What comes back is what a fetch answers. A service that says to wait is
answered with ``wait_until``.

A server whose ``NOVA_ALLOW_INTERNET`` is not 1 fetches nothing. Two approvals hold when it runs (``nova/asks.py``): the action's, whose approver signs each place and why, and the organization's, on Settings,
Where data goes. What comes back was written by strangers: everything an action that fetches gives back or writes is marked so for agents.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date
from urllib.parse import quote, unquote

from . import internet
from .sandbox import Refused

MAX_PLACES = 10
MAX_FETCHES = 20          # in one run of the action
MEGABYTES = 2             # of one answer, unless the place says more ("megabytes")
MOST_MEGABYTES = 10
WAIT = 60.0               # seconds one run waits for the network, all in all
EACH = 20.0               # seconds for one fetch
APART = 1.0               # seconds, at least, between two fetches of one host
MAX_NUMBER = 1_000_000    # the largest whole number a place takes
YEARS = (1900, 2200)
KEYS = {"id", "address", "values", "why", "remark", "send", "megabytes"}
MAX_SENT, MAX_SENT_TEXT = 30, 200   # the fields a form is sent, and the characters of a fixed one

ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
HOLE = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")

_clock, _sleep = time.monotonic, time.sleep   # (a test's own, in their place)
_last: dict[str, float] = {}                  # by host: when its latest fetch was let go
_turns = threading.Lock()


def _climbs(text: str) -> bool:
    """Whether a path, or a value put into one, has a ``..`` segment, however it is written."""
    return ".." in re.split(r"[/\\]", unquote(text))


# ------------------------------------------------------------------------------------------------- the definition
def _send_problem(send, address: str) -> str | None:
    if not isinstance(send, dict) or not send or len(send) > MAX_SENT:
        return f"send is the fields the form is sent, {{name: text}}, at most {MAX_SENT}"
    if "?" in address:
        return "the page of a form is written without a query: say what is sent in send"
    for name, text in send.items():
        if not name or len(name) > MAX_SENT_TEXT or any(c in name for c in "{}"):
            return "a field of send has a plain name"
        if not isinstance(text, str) or len(text) > MAX_SENT_TEXT or not (HOLE.fullmatch(text) or not any(c in text for c in "{}")):
            return f"a field of send is a fixed text, at most {MAX_SENT_TEXT} characters, or one {{value}}"
    return None


def _address_problem(address) -> str | None:
    if not isinstance(address, str) or not address.startswith("https://"):
        return "an address is written whole and begins https://"
    netloc, slash, tail = address[len("https://"):].partition("/")
    if not slash:
        return "give the address a path: write a / after the host"
    if any(c in netloc for c in "{}@\\?#"):
        return "the host is fixed: no {value}, user name or password in it"
    if "#" in tail or "\\" in tail:
        return "an address has no # or backslash"
    try:
        _, host, port, _, _ = internet._split(f"https://{netloc}/")
    except internet.Blocked as exc:
        return str(exc)
    if port != 443 and (host, port) not in internet._TEST_REACHABLE:
        return "only the ordinary https port is fetched"
    if _climbs(tail.partition("?")[0]):
        return "a path has no .. in it"
    if any(c in HOLE.sub("", tail) for c in "{}") or any(ord(c) < 0x21 or ord(c) == 0x7F for c in tail):
        return "a value is written {name}, and an address has no spaces"
    return None


def _value_problem(declared, settings: list[dict]) -> str | None:
    if isinstance(declared, dict) and len(declared) == 1:
        if (listed := declared.get("one_of")) is not None:
            if isinstance(listed, list) and listed and all(isinstance(x, str) and x or type(x) is int for x in listed):
                return "a value has no .. as a part of a path" if any(_climbs(str(x)) for x in listed) else None
        elif (name := declared.get("setting")) is not None:
            if found := [s for s in settings if s["name"] == name and (s.get("type") == "list" or s.get("list"))]:
                return "a value has no .. as a part of a path" if any(_climbs(str(x)) for x in found[0].get("default") or []) else None
            return f"there is no list among the settings named {str(name)[:48]!r}"
        elif declared.get("type") in ("integer", "date"):
            return None
    return 'say what it may be: {"one_of": [...]}, {"setting": "a list of yours"}, {"type": "integer"} or {"type": "date"}; never free text'


def parse(value, settings: list[dict], problems: list[str]) -> list[dict]:
    """An action's ``fetches``, checked; what is wrong with them is added to ``problems``."""
    if value in (None, "", []):
        return []
    if not isinstance(value, list) or not all(isinstance(p, dict) for p in value):
        problems.append('fetches: a list of places, each {"id": ..., "address": ..., "values": {...}, "why": ...}')
        return []
    if len(value) > MAX_PLACES:
        problems.append(f"fetches: an action names at most {MAX_PLACES} places")
    out, seen = [], set()
    for p in value:
        pid = str(p.get("id") or "")
        at = f"fetches {pid[:48] or '(no id)'}"
        if not ID.fullmatch(pid) or pid in seen:
            problems.append(f"{at}: give each place an id of its own, of lower-case letters, digits and dashes")
        seen.add(pid)
        problems += [f"{at}: {k} is not something a place says ({', '.join(sorted(KEYS))})" for k in sorted(set(p) - KEYS)]
        address, values, why = p.get("address"), p.get("values") or {}, p.get("why")
        if not isinstance(why, str) or not why.strip():
            problems.append(f"{at}: say in why what it is fetched for")
        if wrong := _address_problem(address):
            problems.append(f"{at}: {wrong}")
            continue
        if not isinstance(values, dict):
            problems.append(f"{at}: values is a table of name = what it may be")
            continue
        send = p.get("send")
        if send is not None and (wrong := _send_problem(send, address)):
            problems.append(f"{at}: {wrong}")
            continue
        big = p.get("megabytes", MEGABYTES)
        if type(big) is not int or not 1 <= big <= MOST_MEGABYTES:
            problems.append(f"{at}: megabytes is the most one answer may be, a whole number from 1 to {MOST_MEGABYTES}")
            big = MEGABYTES
        holes = set(HOLE.findall(address)) | {m[1] for text in (send or {}).values() if (m := HOLE.fullmatch(text))}
        problems += [f"{at}: the address has {{{n}}}, which values does not say" for n in sorted(holes - set(values))]
        problems += [f"{at}: values names {str(n)[:48]}, which the address does not have" for n in sorted(set(values) - holes)]
        problems += [f"{at}: {str(n)[:48]}: {wrong}" for n, d in values.items() if (wrong := _value_problem(d, settings))]
        out.append({"id": pid, "address": address, "values": values, "why": str(why or "").strip(), **({"send": send} if send else {}),
                    **({"megabytes": big} if big != MEGABYTES else {})})
    return out


def words(place: dict, settings: dict) -> str:
    """One place in words, for whoever approves it. ``settings``: what the action is set to."""
    said = []
    for name, declared in place["values"].items():
        if "one_of" in declared:
            said.append(f"{name} is one of {', '.join(map(str, declared['one_of']))}")
        elif "setting" in declared:
            now = settings.get(declared["setting"])
            said.append(f"{name} is one of the setting {declared['setting']}" + (f" ({', '.join(map(str, now))})" if now else ""))
        else:
            said.append(f"{name} is {'a whole number' if declared['type'] == 'integer' else 'a date'}")
    sent = f"its form, sent {', '.join(f'{n} = {t}' for n, t in place['send'].items())}, at " if place.get("send") else ""
    big = f", up to {place['megabytes']} MB an answer" if "megabytes" in place else ""
    return f"{sent}{place['address']}" + (f", where {' and '.join(said)}" if said else "") + f"{big}, because: {place['why']}"


def most(place: dict) -> int:
    """The bytes one answer from the place may be."""
    return place.get("megabytes", MEGABYTES) * 1_000_000


# ------------------------------------------------------------------------------------------------- one fetch
def _written(name: str, declared: dict, value, settings: dict) -> str:
    """A value as it is put into an address, refused unless it is what the place says it may be."""
    if "one_of" in declared or "setting" in declared:
        listed = declared["one_of"] if "one_of" in declared else settings.get(declared["setting"]) or []
        if any(type(x) is type(value) and x == value for x in listed):
            if _climbs(str(value)):
                raise Refused(f"{name} has .. as a part of a path, which no address takes")
            return str(value)
        raise Refused(f"{name} is not one of those it may be: {', '.join(map(str, listed)) or 'the list is empty'}")
    if declared["type"] == "integer":
        if type(value) is int and 0 <= value <= MAX_NUMBER:
            return str(value)
        raise Refused(f"{name} is a whole number from 0 to {MAX_NUMBER}")
    try:
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value) and YEARS[0] <= date.fromisoformat(value).year <= YEARS[1]:
            return value
    except ValueError:
        pass
    raise Refused(f"{name} is a date, as 2027-01-04")


def address(place: dict, given: dict, settings: dict) -> str:
    """The address one fetch asks for. Raises ``Refused``."""
    if not isinstance(given, dict) or set(given) != set(place["values"]):
        raise Refused(f"{place['id']} takes {', '.join(place['values']) or 'no values'}, each of them and nothing else")
    text = {n: _written(n, d, given[n], settings) for n, d in place["values"].items()}
    made = HOLE.sub(lambda m: quote(text[m[1]], safe=""), place["address"])
    if _climbs(made.partition("?")[0]):   # (two values, or a value and the fixed part, that make one only together)
        raise Refused(f"{place['id']} would ask for a path with .. in it")
    return made


def sent(place: dict, given: dict, settings: dict) -> dict:
    """What a form is sent: each fixed text, and each value that :func:`address` has already let through."""
    return {n: (str(given[m[1]]) if (m := HOLE.fullmatch(t)) else t) for n, t in place["send"].items()}


def spec(place: dict) -> dict:
    """What an approval of the place holds."""
    return {k: place[k] for k in ("address", "values", "send", "megabytes") if k in place}


def turn(host: str) -> None:
    """Wait until this host may be asked again."""
    with _turns:
        now = _clock()
        at = max(now, _last.get(host, now - APART) + APART)
        _last[host] = at
    if at > now:
        _sleep(at - now)
