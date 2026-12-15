"""The code of the stage module (tests/test_module_routes.py): one route of each kind, a viewer, a check, an env name."""

import html

COMMITTED = []   # what the viewer's commit was asked, in order (the test reads it)


def own(app, method, raw_path, headers, body):
    """A prefix with an access of its own: a token in the address, no sign-in."""
    token = raw_path.rsplit("/", 1)[-1]
    if token != "open-sesame":
        return 403, {"Content-Type": "text/plain"}, b"no"
    return 200, {"Content-Type": "text/plain"}, b"own:" + method.encode()


def passed(handler):
    """A pass-through: it answers on the connection itself."""
    body = b"pass:" + handler.path.encode()
    handler.send_response(200)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def note(app, req, rtype, rid, rest):
    """A segment under a record, for whoever is signed in."""
    app.hub.read_record(req["me"], f"{rtype}/{rid}")
    return f"<p>note of {html.escape(rtype)}/{html.escape(rid)}: {html.escape(rest)} by {html.escape(req['me']['id'])}</p>"


def embed(app, rec, attachment):
    return f"/stage-pass/frame/{rec['id']}/{attachment['blob']}"


def buttons(app, rec, attachment):
    return ' <a class="btn" href="/stage-pass/open">Open in the stage</a>'


def revision(app, base, field, attachment, version):
    link = f"{base}/stage-note/{field}?revision={version}"
    return link, link + "&embed=1"


def commit(hub, member, ref):
    COMMITTED.append((member["id"], ref))


def check(ctx):
    return "the stage answers"


ROUTES = {
    "stage.own": {"kind": "own", "prefix": "/stage-own/", "handle": own, "side": True},
    "stage.pass": {"kind": "pass", "prefix": "/stage-pass/", "handle": passed},
    "stage.note": {"kind": "record", "segment": "stage-note", "handle": note, "methods": ["GET"]},
}
VIEWERS = {
    "stage.viewer": {"extensions": ["nvw"], "embed": embed, "buttons": buttons, "revision": revision, "commit": commit,
                     "without": "The stage is not set up.", "edited_by": "Edited on the stage by "},
}
SELFCHECKS = {"stage answers": check}
ENV = {"NOVA_STAGE_URL": "where the stage answers"}
