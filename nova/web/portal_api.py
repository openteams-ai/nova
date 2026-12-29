"""The hub's side of the online portal: ``/api/portal/<op>``, JSON in and out, for the portal's own process only.

The portal's pages (``portal_app.py``) run apart from the hub, on the internet side, and hold no database and no secret
of the hub's: only a token of the ``[portal] member`` service with scope ``portal``, which opens this and nothing
else (and no other token opens this). Everything a person does there comes here: the codes, the sessions, the counts,
the bookings (through workflows) and the track are the hub's, in ``nova/portal.py``.

Every operation is a POST. A person's session is the opaque string the hub gave at sign-in; the portal keeps it in
the person's cookie and sends it back. ``client`` is the person's address as the portal saw it (it is counted, never
trusted for anything else). A form that changes something carries the session's ``form`` (against cross-site
posts) and its own ``submit`` (the same form sent twice gets one answer: ``done``). Files a person sends come as
``files = [{name, data}]``, each file's bytes in base64; what each is, is read from those bytes here, never from the
name or what the browser said."""

from __future__ import annotations

import base64
import binascii
import json
import secrets

from ..hub import Denied, HubError, Invalid, NotFound
from ..portal import MAX_FILES, TOLD, Clash, Portal, config

PREFIX = "/api/portal/"


def _json(status: int, data: dict) -> tuple[int, dict, bytes]:
    return status, {"Content-Type": "application/json"}, json.dumps(data, default=str).encode()


class Unauthenticated(HubError):
    pass


def _portal(app) -> Portal:
    """The hub's portal for its pack as loaded now (a pack upgraded or modules changed: made again)."""
    pack, got = app.hub.pack, getattr(app, "_portal", None)
    if got is None or got[0] is not pack or got[1].dev != app.dev:
        got = app._portal = (pack, Portal(app.hub, dev=app.dev))
    return got[1]


def handle(app, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
    hub = app.hub
    if method != "POST":
        return _json(405, {"error": "POST only"})
    auth = str(headers.get("authorization") or "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    me = hub.authenticate(token, scope="portal") if token else None
    cfg = config(hub.pack)
    if me is None or not cfg or me["id"] != cfg.get("member"):
        return _json(401, {"error": "a portal token of the organization's [portal] member"})
    try:
        p = _portal(app)
    except ValueError as exc:
        print(f"portal closed: {exc}")
        return _json(503, {"error": "closed", "says": "Online booking is closed for now. Call the organization."})
    why = p.closed()
    if why:
        print(f"portal closed: {why}")
        return _json(503, {"error": "closed", "says": p.say("closed")})
    try:
        data = json.loads(body or b"{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return _json(400, {"error": "a JSON object"})
    op = path[len(PREFIX):].strip("/")
    fn = OPS.get(op)
    if fn is None:
        return _json(404, {"error": f"no portal operation {op!r}"})
    try:
        return _json(200, fn(p, data) or {})
    except Clash as exc:
        return _json(409, {"error": "clash", "says": p.say("clash"), "slots": exc.slots})
    except Unauthenticated as exc:
        return _json(401, {"error": "signed_out", "says": str(exc)})
    except Invalid as exc:
        return _json(422, {"error": "invalid", "says": str(exc), "problems": list(exc.problems or [])})
    except Denied as exc:
        return _json(403, {"error": "denied", "says": str(exc)})
    except NotFound as exc:
        return _json(404, {"error": "not_found", "says": str(exc)})


def _s(data: dict, key: str) -> str:
    v = data.get(key)
    return str(v)[:500] if v is not None else ""


def _session(p: Portal, data: dict, *, form: bool = False) -> dict:
    row = p.session(_s(data, "session"))
    if row is None:
        raise Unauthenticated("Your session has ended. Sign in again.")
    if form and not secrets.compare_digest(str(row.get("form") or ""), _s(data, "form")):
        raise Invalid("This form has expired. Open the page again.")
    return row


def op_config(p: Portal, data: dict) -> dict:
    return p.public()


def op_sign_in(p: Portal, data: dict) -> dict:
    given = data.get("checks") if isinstance(data.get("checks"), dict) else {}
    given = {str(k)[:64]: str(v)[:200] for k, v in list(given.items())[:8]}
    return p.begin_sign_in(_s(data, "identifier"), given, client=_s(data, "client") or None)


def op_code(p: Portal, data: dict) -> dict:
    return {"session": p.finish_sign_in(_s(data, "challenge"), _s(data, "code"), client=_s(data, "client") or None)}


def op_session(p: Portal, data: dict) -> dict:
    row = _session(p, data)
    return {"form": row["form"], "expires_at": row["expires_at"], "notices": p.notices_due(row["record"])}


def op_sign_out(p: Portal, data: dict) -> dict:
    p.end_session(_s(data, "session"))
    return {}


def op_me(p: Portal, data: dict) -> dict:
    row = _session(p, data)
    return {"form": row["form"], "upcoming": p.upcoming(row["record"]), "requests": p.open_requests(row["record"]),
            "limits": p.limits(row["record"]), "checklists": p.checklists(row["record"])}


def op_slots(p: Portal, data: dict) -> dict:
    row = _session(p, data)
    kid = _s(data, "kind")
    days = p.free_days(kid)
    want = _s(data, "day")
    day = want if any(d["date"] == want for d in days) else (days[0]["date"] if days else None)
    return {"days": days, "day": day, "slots": p.free_slots(kid, day=day) if day else [],
            "limit": p.limits(row["record"]).get(kid), "about": p.about_choices(row["record"], p.kind(kid))}


def op_book(p: Portal, data: dict) -> dict:
    row = _session(p, data, form=True)
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    answers = {str(k)[:64]: str(v)[:4000] for k, v in answers.items()}
    kid, slot, about = _s(data, "kind"), _s(data, "slot") or None, _s(data, "about") or None
    p.kind(kid)
    return {"done": p.once(row["record"], _s(data, "submit"), "book",
                           lambda: p.book(row["record"], kid, slot, answers, about))}


def op_cancel(p: Portal, data: dict) -> dict:
    row = _session(p, data, form=True)
    ref = _s(data, "booking")

    def go():
        b = p.cancel(row["record"], ref)
        return {"when": b["when"], "kind": b["kind"], TOLD: [ref]}
    return {"done": p.once(row["record"], _s(data, "submit"), "cancel", go)}


def op_done(p: Portal, data: dict) -> dict:
    person = None
    if data.get("session"):
        person = _session(p, data)["record"]
    try:
        return p.answer(person, _s(data, "id"))
    except NotFound:
        if person is None:
            raise
        return p.answer(None, _s(data, "id"))  # a form anyone may send (an ask), sent while signed in


def op_upload(p: Portal, data: dict) -> dict:
    row = _session(p, data, form=True)
    uid = _s(data, "upload")
    u = p.upload_kind(uid)
    raw = data.get("files") if isinstance(data.get("files"), list) else []
    if len(raw) > int(u.get("max_files", MAX_FILES)):
        raise Invalid(f"Send at most {int(u.get('max_files', MAX_FILES))} files at a time.")
    files = []
    for f in raw:
        if not isinstance(f, dict):
            continue
        try:
            blob = base64.b64decode(str(f.get("data") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise Invalid("A file did not arrive whole. Send it again.") from None
        files.append((str(f.get("name") or "")[:200], blob))
    noticed = data.get("noticed") is True
    return {"done": p.once(row["record"], _s(data, "submit"), "upload",
                           lambda: p.upload(row["record"], uid, files, noticed=noticed))}


def op_register(p: Portal, data: dict) -> dict:
    values = data.get("values") if isinstance(data.get("values"), dict) else {}
    values = {str(k)[:64]: str(v)[:200] for k, v in values.items()}
    client = _s(data, "client") or None

    def go():
        p.register(values, client=client)
        return {"requested": True}
    return {"done": p.once(None, _s(data, "submit"), "register", go)}


def op_ask(p: Portal, data: dict) -> dict:
    aid = _s(data, "ask")
    p.ask_kind(aid)
    values = data.get("values") if isinstance(data.get("values"), dict) else {}
    values = {str(k)[:64]: str(v)[:4000] for k, v in values.items()}
    client = _s(data, "client") or None

    def go():
        p.ask(aid, values, client=client)
        return {"ask": aid}  # what the page shows: never the record it became
    return {"done": p.once(None, _s(data, "submit"), "ask", go)}


OPS = {"config": op_config, "sign-in": op_sign_in, "code": op_code, "session": op_session, "sign-out": op_sign_out,
       "me": op_me, "slots": op_slots, "book": op_book, "cancel": op_cancel, "done": op_done,
       "register": op_register, "upload": op_upload, "ask": op_ask}
