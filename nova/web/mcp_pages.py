"""MCP over Streamable HTTP (``POST /mcp/<server>``, or ``/mcp/all`` for every server the caller may open) and the Connections (MCP) settings page.

The protocol and the tools are ``nova.mcp``; this is the transport. In order: the ``Origin`` is checked (a page
on another site may not drive a member's agent: 403), the caller shows a member's MCP token (``Authorization: Bearer
nova_...``, never a cookie: 401), the server must exist and be switched on (404), and the token must be for MCP and this
server, its member one a policy owner let connect, and its client one that runs where the organization keeps its data or
was attested (403, on the track as ``mcp.refused``). Replies are JSON, or a short event stream when a
``tools/list_changed`` notification goes first and the client accepts one.

Where the environment names a sign-in provider (``nova.integrations.oidc``), a bearer that is not a ``nova_`` token is
an access token of that provider: a listed client, a model, acting for the person it names. A bad one is a 401, and a
person not found here a 403; then the server, member and client checks are the ones above, the client being the
token's ``azp``. ``X-Tapas-*`` headers are not read here. A 401 then says where the metadata is (RFC 9728).

On ``/mcp/all`` each server that is on is asked on its own, on every message; only those that admit the credential are
listed or called, and with none the request is refused.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import urllib.parse
from contextlib import nullcontext

from .. import acting, mcp
from ..hub import Denied, Invalid, NotFound
from ..setup_flow import OUTSIDE, second
from .. import decimals
from ..integrations import oidc
from . import prefix as prefixmod
from . import settings_fields

e = html.escape
JSON = {"Content-Type": "application/json"}
MAX_BODY = 4 * 1024 * 1024


def _rpc(code: int, message: str, mid=None) -> bytes:
    return json.dumps(mcp._err(mid, code, message), default=decimals.jsonable).encode()


class McpPages:
    def mcp_routes(self, R):
        try:
            conf = oidc.config()
        except oidc.StartupError as exc:
            raise SystemExit(str(exc)) from None
        self.mcp_oidc = oidc.Verifier(conf) if conf else None
        self.mcp_sessions = mcp.Sessions()
        R("GET", r"/settings/connections", self.page_connections)
        R("POST", r"/settings/connections/token", self.post_connection_token)
        R("POST", r"/settings/connections/(?P<sid>[a-z][a-z0-9-]*)/(?P<verb>ask|approve|withdraw|off)",
          self.post_connection)

    # ------------------------------------------------------------------------------------------ transport
    def _origin_ok(self, headers: dict) -> bool:
        origin = headers.get("origin")
        if not origin:
            return True  # not a browser page: a client program (it still needs a token)
        allowed = {o.strip().rstrip("/") for o in os.environ.get("NOVA_MCP_ORIGINS", "").split(",") if o.strip()}
        if origin.rstrip("/") in allowed:
            return True
        host = urllib.parse.urlsplit(origin).netloc
        return bool(host) and host == headers.get("host", "")

    def mcp_metadata(self, method: str):
        """``GET /.well-known/oauth-protected-resource`` (RFC 9728): who signs people in to the MCP servers."""
        if not self.mcp_oidc:
            return 404, JSON, json.dumps({"error": "no sign-in provider is set up for MCP here"}).encode()
        if method != "GET":
            return 405, {**JSON, "Allow": "GET"}, json.dumps({"error": "read this with GET"}).encode()
        return 200, JSON, json.dumps(self.mcp_oidc.config.metadata()).encode()

    def _mcp_unauthorized(self, message: str):
        challenge = (f'Bearer resource_metadata="{self.mcp_oidc.config.metadata_url}"' if self.mcp_oidc
                     else 'Bearer realm="nova"')
        return 401, {**JSON, "WWW-Authenticate": challenge}, _rpc(mcp.INVALID_REQUEST, message)

    def _model_credential(self, claims: dict) -> dict:
        """What ``mcp.admit`` asks about, for a token of the sign-in provider: kept nowhere. It names every server that
        is on; whether this person and this client may open one is still the server's policy."""
        who = "\n".join(("oidc", claims["iss"], claims["sub"], claims["azp"]))
        return {"scope": "mcp", "servers": [s["id"] for s in mcp.servers(self.hub) if s["enabled"]],
                "client": {"name": claims["azp"]}, "token_hash": hashlib.sha256(who.encode()).hexdigest()}

    def handle_mcp(self, method: str, raw_path: str, headers: dict, body: bytes):
        path = urllib.parse.urlsplit(raw_path).path.rstrip("/")
        sid = path[len("/mcp/"):]
        sid = mcp.ORGANIZATION if sid == "practice" else sid  # the older name of the organization's own server
        if not self._origin_ok(headers):
            return 403, JSON, _rpc(mcp.INVALID_REQUEST, "this origin may not call Nova's MCP servers")
        auth = headers.get("authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        model = ""  # the sign-in provider's client that acts for the member, when it is one that does
        if self.mcp_oidc and bearer and not bearer.startswith("nova_"):
            try:
                claims = self.mcp_oidc.verify(bearer)
            except oidc.Refused as exc:
                return self._mcp_unauthorized(str(exc))
            try:
                member = self.hub.member_by_tapas_hash(claims["iss"], claims["sub"])
            except Denied as exc:
                return 403, JSON, _rpc(mcp.INVALID_REQUEST, str(exc))
            member = self.hub.follow_token_groups(member, claims)
            cred, model = self._model_credential(claims), claims["azp"]
        else:
            got = self.hub.credential(bearer) if bearer else None
            if not got:
                return self._mcp_unauthorized("a member's MCP token is needed (Authorization: Bearer nova_...)")
            member, cred = got
        # everything from here, who is let in included, is as the member holds it: a model, less than the person (a
        # server turned on for a group for people only does not admit it on the strength of theirs)
        with (acting.acting_for(self.hub, member, model) if model else nullcontext(member)) as member:
            return self._serve_mcp(method, headers, body, sid, member, cred, model)

    def _serve_mcp(self, method: str, headers: dict, body: bytes, sid: str, member: dict, cred: dict, model: str):
        """A message from a caller that is signed in: whether the server admits them, then the answer."""
        every = sid == mcp.ALL
        if not every and ("/" in sid or not mcp.server(self.hub, sid)):
            return 404, JSON, _rpc(mcp.INVALID_REQUEST, "there is no such MCP server here, or it is switched off")
        conn = {"client": cred.get("client") or {}, "credential": cred["token_hash"][:12]}
        opened, denied = {}, {}  # on /mcp/all: each server that is on, asked on its own
        if every:
            for s in mcp.servers(self.hub):
                if not s["enabled"]:
                    continue
                why = mcp.admit(self.hub, s["id"], member, cred)
                if why:
                    denied[s["id"]] = why
                else:
                    opened[s["id"]] = dict(conn)
                    if model:  # the client as the policy owners of this server attested it
                        opened[s["id"]]["client"] = dict(mcp.attested(s["policy"], model))
            refused = None if opened else next(iter(denied.values()), (404, "no MCP server is switched on here"))
        else:
            refused = mcp.admit(self.hub, sid, member, cred)
        if refused:
            self.hub.track.append(member, "mcp.refused", f"mcp:{sid}",
                                  data={"how": "mcp", "server": sid, "stage": "connect", "reason": refused[1],
                                        **mcp._conn_data(conn)})
            return refused[0], JSON, _rpc(mcp.INVALID_REQUEST, refused[1])
        if method != "POST":
            return 405, {**JSON, "Allow": "POST"}, _rpc(mcp.INVALID_REQUEST, "send JSON-RPC messages with POST")
        pv = headers.get("mcp-protocol-version")
        if pv and pv not in mcp.VERSIONS:
            return 400, JSON, _rpc(mcp.INVALID_REQUEST, f"unsupported MCP-Protocol-Version {pv[:40]}")
        if len(body or b"") > MAX_BODY:
            return 413, JSON, _rpc(mcp.INVALID_REQUEST, "the message is too large")
        try:
            msg = json.loads(body or b"")
        except ValueError:
            return 400, JSON, _rpc(mcp.PARSE_ERROR, "Parse error")
        if isinstance(msg, list):
            return 400, JSON, _rpc(mcp.INVALID_REQUEST, "send one message per request (no batches)")
        if model:  # the client as the policy owners attested it: its name, and where it sends what it reads
            if every:  # where it sends is each server's to say (above): here, only what they all say
                got = [c["client"] for c in opened.values()]
                conn["client"] = got[0] if all(c == got[0] for c in got) else {"name": model}
            else:
                conn["client"] = dict(mcp.attested(mcp.server(self.hub, sid)["policy"], model))
        session = headers.get("mcp-session-id")
        if session:
            row = self.mcp_sessions.get(session)
            if not row or row["member"] != member["id"] or row["server"] != sid:
                return 404, JSON, _rpc(mcp.INVALID_REQUEST, "this session is not known (initialize again)")
        with self.hub.reading_as(member):  # the titles its answers name are for this member
            resp, notes, new = mcp.handle(self.hub, sid, member, msg, session=session,
                                          sessions=self.mcp_sessions, conn=conn, opened=opened,
                                          refused={k: why for k, (_, why) in denied.items()})
        h = dict(JSON)
        if new:
            h["Mcp-Session-Id"] = new
        if resp is None:
            return 202, h, b""
        if notes and "text/event-stream" in headers.get("accept", ""):
            h["Content-Type"] = "text/event-stream"
            h["Cache-Control"] = "no-cache"
            stream = "".join(f"event: message\ndata: {json.dumps(m, default=decimals.jsonable)}\n\n" for m in [*notes, resp])
            return 200, h, stream.encode()
        return 200, h, json.dumps(resp, default=str).encode()

    # ------------------------------------------------------------------------------------------ settings
    def _base_url(self, req) -> str:
        if prefixmod.absolute_base():  # a Tapas app: the app's own address, prefix and all
            return prefixmod.absolute_base()
        host = req["headers"].get("host") or "localhost"
        scheme = req["headers"].get("x-forwarded-proto") or ("http" if host.startswith(("127.", "localhost")) else "https")
        return f"{scheme}://{host}"

    def _who_may(self, pol: dict | None, *, inline: bool = False) -> str:
        if not pol:
            return "<span class='muted'>nobody</span>"
        names = {r["id"]: r["name"] for r in self.hub.roles()}
        parts = [e(names.get(r, r)) for r in pol.get("roles", [])] + [self.who(m) for m in pol.get("members", [])]
        out = ", ".join(parts) or "<span class='muted'>nobody</span>"
        if pol.get("clients"):
            clients = ", ".join(f"{e(c['name'])} ({e(c['runs_in'])})" for c in pol["clients"])
            out += (f", with the attested clients {clients}" if inline
                    else f"<br><span class='muted'>attested clients: {clients}</span>")
        return out

    def _connectable(self, me) -> list[dict]:
        """Who the signed-in person issues MCP tokens for: themselves, and the agents and services they sponsor."""
        return [me] + [m for m in self.hub.members() if m["kind"] != "person" and m.get("sponsor") == me["id"]
                       and m["status"] == "active"]

    def page_connections(self, req, new_token: str | None = None, error: str | None = None):
        me, hub = req["me"], self.hub
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        base = self._base_url(req)
        home = mcp.residency(hub)
        rows, manage, waiting = [], [], []
        everyone = self._connectable(me)
        reachable = []
        for s in mcp.servers(hub):
            url = f"{base}/mcp/{s['id']}"
            req_ = mcp.request_of(hub, s["id"])
            if s.get("unavailable"):
                state = (f'<span class="loz removed">not running</span><br><span class="muted">'
                         f'{e(s["unavailable"])}</span>')
                n = "—"
            else:
                n = str(len(mcp.listed(mcp.tools(hub, s["id"], me))))
                state = ('<span class="loz success">on</span>' if s["enabled"] else '<span class="loz">off</span>')
                if req_:
                    state += ' <span class="loz moved">waiting for approval</span>'
            if s["enabled"] and any(mcp.may_connect(s["policy"], m) for m in everyone):
                reachable.append(s)
            rows.append(f'<tr><td data-label="Server"><b>{e(s["name"])}</b><br><span class="muted">'
                        f'{e(s["summary"])}</span><br><code class="url">{e(url)}</code></td>'
                        f'<td data-label="Who may connect">{self._who_may(s["policy"])}</td>'
                        f'<td class="num" data-label="Tools (yours)">{n}</td><td data-label="State">{state}</td></tr>')
            if req_:
                btns = ""
                two, may = hub.asked_two(req_)
                groups = hub.ask_refusal(me, OUTSIDE)
                mine = two and bool(hub.no_second_person(me["id"], req_["by"], *req_.get("asked_by", [])))
                if owner and not groups and not mine:
                    btns += (f'<form method="post" action="/settings/connections/{e(s["id"])}/approve" '
                             f'class="inline"><button data-confirm="Let them connect to {e(s["name"])}? You sign '
                             f'it.">Approve</button></form>')
                elif owner and not groups and mine and may and hub.may_approve_alone(me, "you asked for it"):
                    btns += self._alone_form(me, f"/settings/connections/{e(s['id'])}/approve")
                if owner:
                    btns += (f'<form method="post" action="/settings/connections/{e(s["id"])}/withdraw" '
                             f'class="inline"><button class="secondary">Withdraw</button></form>')
                if owner and two and (held := hub.held_words(me["id"], req_["by"], *req_.get("asked_by", []))):
                    btns = f'<p class="muted">{e(held)}</p>' + btns
                waiting.append(f'<div class="card"><p><b>{e(s["name"])}: waiting for {second(two)}.</b> '
                               f'{self.member_name(req_["by"])} asked to let {self._who_may(req_, inline=True)} '
                               f'connect, because: {e(req_["reason"])}</p><div class="mcp-btns">{btns}</div></div>')
            if owner and not s.get("unavailable"):
                manage.append(self._manage_form(s, req_ or s["policy"] or {}, home, first=not manage))
        sent = self._hosted_sentences()  # the one exception to "stays in the organization", from models.hosted
        away = f" Except: {e(' '.join(sent))}" if sent else ""
        warn = (f'<div class="flash warning" role="note"><p><b>Data stays in {e(home or "the organization")}.</b>{away} An MCP client '
                f'reads and changes whatever its member may, the most private records included, and many AI apps send what '
                f'they read to servers elsewhere. Every server starts switched off. A policy owner names who may '
                f'connect and which AI apps (clients) they may use, with where each sends what it reads; {second(hub.ask_rule(OUTSIDE)[0])} '
                f'approves. Every connection, call and record read is on the track.</p></div>')
        token = f'<div class="flash error" role="alert"><p>{e(error)}</p></div>' if error else ""
        if new_token:  # shown in this response only: never put in a URL, where history and logs keep it
            token = (f'<div class="flash success" role="status"><p>The new MCP token, shown once (only its hash is '
                     f'stored). Copy it now:</p><pre>{e(new_token)}</pre></div>')
        body = (warn + token + "".join(waiting) +
                "<p class='muted'>Each installed module, the organization's own definitions and your work are offered as "
                "Model Context Protocol servers. Their tools are made from the record types, lifecycles, workflows "
                "and views in force, and change only when a definition change is approved. Each caller sees only what "
                "its member may do. Agents never sign or approve.</p>"
                "<div class='tablewrap'><table class='connections'><thead><tr><th scope='col'>Server</th>"
                "<th scope='col'>Who may connect</th><th scope='col' class='nowrap'>Tools (yours)</th>"
                "<th scope='col'>State</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
        body += self._token_section(everyone, reachable, home, base)
        if manage:
            body += ("<div class='section'><h2>Who may connect</h2><p class='muted'>Switching a server on, or "
                     f"letting more groups, members or clients in, waits for {second(hub.ask_rule(OUTSIDE)[0])}. Narrowing it, or "
                     "switching it off, applies at once.</p>" + "".join(manage) + "</div>")
        elif not owner:
            then = "a second one" if hub.ask_rule(OUTSIDE)[0] else "a policy owner"
            body += f"<p class='muted'>A policy owner decides who may connect, and {then} approves.</p>"
        return self.layout(req, "Connections (MCP)", body, crumbs=[("/settings", "Settings"), (None, "Connections")])

    def _manage_form(self, s: dict, pol: dict, home: str, first: bool = False) -> str:
        sid = e(s["id"])
        has = settings_fields.by_key(settings_fields.CONNECTIONS)
        at = lambda k: f' id="{has[k].id}"' if first else ""  # noqa: E731 - the first server's: where the search opens
        roles = "".join(
            f'<label class="radio multi"><input type="checkbox" class="opt-input" name="roles" value="{e(r["id"])}"'
            f'{" checked" if r["id"] in pol.get("roles", []) else ""}> {e(r["name"])}</label>' for r in self.hub.roles())
        members = "".join(
            f'<label class="radio multi"><input type="checkbox" class="opt-input" name="members" value="{e(m["id"])}"'
            f'{" checked" if m["id"] in pol.get("members", []) else ""}> {e(m["name"])}'
            f'{" <small>(agent)</small>" if m["kind"] == "agent" else ""}</label>'
            for m in self.hub.members() if m["status"] == "active" and m["kind"] in ("person", "agent"))
        clients = "\n".join(f'{c["name"]} | {c["runs_in"]}' for c in pol.get("clients", []))
        off = ""
        if s["enabled"]:
            off = (f'<form method="post" action="/settings/connections/{sid}/off" class="inline-form">'
                   f'<label>Why switch it off *<input name="reason" required></label>'
                   f'<button class="danger" data-confirm="Switch {e(s["name"])} off? Clients connected to it stop.">'
                   f'Switch off</button></form>')
        where = e(home or "the organization's place")
        return (f'<details class="card"><summary><b>{e(s["name"])}</b> · '
                f'{"on" if s["enabled"] else "off"}</summary>'
                f'<form method="post" action="/settings/connections/{sid}/ask">'
                f'<fieldset class="choices options"{at("connect_groups")}><legend>{e(has["connect_groups"].label)}</legend>{roles}</fieldset>'
                f'<fieldset class="choices options"{at("connect_members")}><legend>{e(has["connect_members"].label)}</legend>{members}</fieldset>'
                f'<label>{e(has["connect_clients"].label)} <small class="help">{e(has["connect_clients"].help)}</small>'
                f'<textarea name="clients"{at("connect_clients")} rows="2">{e(clients)}</textarea></label>'
                f'<label>Why *<input name="reason" required value="{e(pol.get("reason", ""))}"></label>'
                f'<label class="radio multi"><input type="checkbox" class="opt-input" name="acknowledged" value="1" '
                f'required> I checked where each client above sends what it reads, and any outside {where} is '
                f'one the organization agreed to</label>'
                f'<button>{"Change who may connect" if s["enabled"] else "Ask to switch it on"}</button></form>'
                f'{off}</details>')

    def _token_section(self, everyone: list[dict], reachable: list[dict], home: str, base: str) -> str:
        if not reachable:
            return ("<div class='section'><h2>Connect a client</h2><p class='muted'>No server is switched on for you "
                    "(or for an agent you sponsor) yet.</p></div>")
        sample = next((s for s in reachable if s["id"] != mcp.CORE), reachable[0])
        has = settings_fields.by_key(settings_fields.CONNECTIONS)
        who = "".join(f'<option value="{e(m["id"])}">{e(m["name"])}{" (you)" if i == 0 else ""}</option>'
                      for i, m in enumerate(everyone))
        names = {}
        for s in reachable:
            for c in (s.get("policy") or {}).get("clients", []):
                names.setdefault(c["name"].casefold(), c)
        apps = "".join(f'<option value="{e(c["name"])}">{e(c["name"])} (sends to {e(c["runs_in"])})</option>'
                       for c in names.values()) or '<option value="">No client named yet</option>'
        boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="servers" '
                        f'value="{e(s["id"])}"> {e(s["name"])}</label>' for s in reachable)
        http_cfg = {"mcpServers": {f"nova-{sample['id']}": {
            "type": "http", "url": f"{base}/mcp/{sample['id']}", "headers": {"Authorization": "Bearer nova_YOUR_TOKEN"}}}}
        stdio_cfg = {"mcpServers": {f"nova-{sample['id']}": {
            "command": "nova", "args": ["mcp", sample["id"], "--url", base],
            "env": {"NOVA_TOKEN": "nova_YOUR_TOKEN"}}}}
        return ("<div class='section' data-chat='no'><h2>Connect a client</h2><p>An MCP token opens only the servers it names, for "
                "the one client it names, from those the policy owners named for the server; any other is "
                "refused there. An API token is not for an AI app: it is for the organization's own programs.</p>"
                '<form method="post" action="/settings/connections/token" class="card">'
                f'<label>{e(has["token_member"].label)}<select name="member" id="{has["token_member"].id}">{who}</select></label>'
                f'<fieldset class="choices options" id="{has["token_servers"].id}"><legend>{e(has["token_servers"].label)}</legend>{boxes}</fieldset>'
                f'<label>{e(has["token_client"].label)} *<select name="client" id="{has["token_client"].id}" required>{apps}</select></label>'
                '<button>Issue an MCP token</button></form>'
                "<p>Then, over HTTP:</p>"
                f"<pre>{e(json.dumps(http_cfg, indent=2, default=decimals.jsonable))}</pre>"
                "<p>Or through the command line bridge, for clients that speak stdio:</p>"
                f"<pre>{e(json.dumps(stdio_cfg, indent=2, default=decimals.jsonable))}</pre></div>")

    def post_connection_token(self, req):
        f, me = self.form(req), req["me"]
        many = lambda k: f.get(k, []) if isinstance(f.get(k), list) else ([f[k]] if f.get(k) else [])  # noqa: E731
        try:
            tok = mcp.issue_token(self.hub, me, str(f.get("member") or me["id"]), servers_=many("servers"),
                                  client=str(f.get("client", "")), runs_in=str(f.get("runs_in", "")))
        except (Denied, Invalid, NotFound) as exc:
            return self.page_connections(req, error=str(exc))
        return self.page_connections(req, new_token=tok)

    def post_connection(self, req, sid, verb):
        f, me, hub = self.form(req), req["me"], self.hub
        sid = mcp.ORGANIZATION if sid == "practice" else sid  # a form drawn before the word changed
        many = lambda k: f.get(k, []) if isinstance(f.get(k), list) else ([f[k]] if f.get(k) else [])  # noqa: E731
        try:
            if verb == "ask":
                clients = []
                for line in str(f.get("clients", "")).splitlines():
                    if line.strip():
                        name, _, where = line.partition("|")
                        clients.append({"name": name.strip(), "runs_in": where.strip()})
                mcp.ask_access(hub, me, sid, roles=many("roles"), members=many("members"), clients=clients,
                               reason=str(f.get("reason", "")), acknowledged=f.get("acknowledged") == "1")
            elif verb == "approve":
                mcp.approve_access(hub, me, sid, self._alone_reason(req, f))
            elif verb == "withdraw":
                mcp.withdraw_access(hub, me, sid)
            else:
                if not (me["kind"] == "person" and hub.is_policy_owner(me)):
                    raise Denied("a policy owner switches MCP servers off")
                mcp.switch_off(hub, me, sid, str(f.get("reason", "")))
        except (Denied, Invalid, NotFound) as exc:
            return self.page_connections(req, error=str(exc))
        from .server import Redirect
        raise Redirect("/settings/connections")
