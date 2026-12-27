"""The pages and checks of Nova as a Tapas app (``docs/plans/nova-in-tapas.md``, Phase 3A): who the viewer is from
Tapas's headers, what a visitor who is nobody here yet sees, the Team page's section for access requests and invites.
Mixed into ``App``; nothing here runs unless ``NOVA_AUTH=tapas``."""

from __future__ import annotations

import html

from ..hub import Denied, Invalid, NotFound
from ..integrations import tapas

e = html.escape


class NotAdmitted(Denied):
    """A viewer Tapas signed in who is no member here (``request``: what they left for an admin; ``early``: the
    organization has no owner yet), or whose member is switched off (``off``)."""

    def __init__(self, message: str, request: dict | None = None, off: bool = False, early: bool = False):
        super().__init__(message)
        self.request, self.off, self.early = request, off, early


class TapasPages:
    """The Tapas side of ``App``: sign-in by header, the Team page's requests."""

    # ------------------------------------------------------------------------------------------ who is looking
    def tapas_viewer(self, headers: dict) -> tapas.Viewer:
        """Who Tapas says is looking (``Unauthenticated``: nobody)."""
        from .server import Unauthenticated
        who = tapas.viewer(headers)
        if who is None:
            raise Unauthenticated("not signed in through Tapas: open Nova from Tapas")
        return who

    def tapas_authenticate(self, headers: dict) -> dict:
        """The member for a request Tapas's gateway forwarded: the member whose Tapas name it is; on a fresh install, the
        first owner; else a member made now, or a request an admin answers where the organization asks first.
        The headers are trusted whatever the peer's address: only Tapas's gateway reaches the pod."""
        who, hub = self.tapas_viewer(headers), self.hub
        member = hub.member_by_tapas(who.id) or hub.first_tapas_owner(who)
        if member is None:
            if hub.asks_to_join():
                raise NotAdmitted("you are not a member here yet: ask an admin to add you",
                                  request=hub.record_access_request(who))
            if not hub.policy_owner_count():  # whoever is to be the first owner must not become a plain member first
                raise NotAdmitted("this Nova has no owner yet: its owner opens it first", early=True)
            member = hub.join_from_sign_in(who)
        if member["status"] != "active":
            raise NotAdmitted(f"{member['name']} is switched off here", off=True)
        return hub.follow_sign_in(member, who)

    def page_not_admitted(self, req, exc: NotAdmitted) -> str:
        """What a viewer sees who is signed in through Tapas and is no member (yet)."""
        if exc.off:
            body = (f'<div class="error" role="alert"><p>{e(str(exc))}.</p></div><p>{self._admins_who_help()} can '
                    f'switch you on again.</p>')
            return self.layout(req, "Your access is switched off", body)
        if exc.early:
            return self.layout(req, "Nova is not set up yet",
                               '<p>You are signed in, but this Nova has no owner yet. Its owner opens it first. Come back '
                               'after that, and you are in.</p>')
        r = exc.request or {}
        who = e(r.get("display") or r.get("username") or r.get("id") or "")
        body = (f'<p>You are signed in through {self.signed_in_by} as <b>{who}</b> '
                f'(<span class="muted">{e(r.get("id") or "")}</span>), but you are not a member here yet.</p>'
                f'<p><b>Ask an admin to add you.</b> {self._admins_who_help()} sees your request on the Team page and '
                f'adds you with the groups you need. Come back once they have.</p>')
        return self.layout(req, "Ask an admin to add you", body)

    def page_unauthenticated(self, req) -> str:
        """The 401 page: nobody signed in through Tapas. There is no Nova sign-in to send anyone to."""
        return self.layout(req, "Sign in through Tapas",
                           '<p>Nova is an app in Tapas, and Tapas signs people in. Open Nova from Tapas.</p>')

    # ------------------------------------------------------------------------------------------ routes
    def tapas_routes(self, R) -> None:
        """What a Nova with a gateway in front has, Tapas's or a cluster's: access requests and invites on the Team page."""
        R("POST", r"/team/access/(?P<tid>[a-z0-9-]+)/(?P<verb>admit|decline)", self.post_access_answer)
        R("POST", r"/team/invite", self.post_invite)
        R("POST", r"/team/invite/withdraw", self.post_invite_withdraw)

    # ------------------------------------------------------------------------------------------ the Team page
    @staticmethod
    def _many(f: dict, key: str) -> list:
        got = f.get(key, [])
        return got if isinstance(got, list) else [got] if got else []

    def tapas_team_section(self, me) -> str:
        """How people get in, for someone who manages members: by signing in; or, where the organization asks first, who
        asked to be added, and the invites."""
        hub = self.hub
        if not hub.can(me, "member_admin", "organization:main"):
            return ""
        if not hub.asks_to_join():
            return ('<p class="muted" id="access">Whoever can open Nova is a member from their first visit, by the name they '
                    'sign in with. Their groups come with their sign-in, as <a href="/settings/sign-in-groups">Settings</a> '
                    'says, and any others are given on their page. Switch someone off to keep them out.</p>')
        reasons = self._role_reasons(me)
        rows = []
        # a cluster's gateway passes on only an email Keycloak has verified (``gateway.viewer``)
        by, unsure = self.signed_in_by, "" if self.gateway else " (email not verified)"
        for r in hub.access_requests(me):
            tid = r["id"]
            who = e(r.get("display") or r.get("username") or tid)
            tag = (f' <span class="badge">email matches an invite from {self.who(r["invited_by"])}{unsure}'
                   f'</span>' if r["invited"] else "")
            groups = f'<div class="muted">{by} groups: {e(", ".join(r["groups"]))}</div>' if r.get("groups") else ""
            warn = self._request_warnings(r)
            suggest = use = ""
            if r["invited"]:
                suggest = (f'<p class="muted">The invite for {e(r.get("email") or "")} suggested: '
                           f'{e(self._role_words(r["invite_roles"]) or "no groups")}. An email is no proof of who '
                           f'someone is, so nothing is ticked: choose the groups yourself.</p>')
                use = ('<label class="radio multi"><input type="checkbox" class="opt-input" name="use_invite" '
                       'value="1"> This is who the invite was for: use it up. Left unticked, the invite stays until '
                       'you withdraw it.</label>')
            rows.append(
                f'<div class="card" id="ask-{e(tid)}"><p><b>{who}</b>{tag}<br><span class="muted">'
                f'{e(r.get("username") or "")} · {e(r.get("email") or "no email")} · {by} name {e(tid)} · asked '
                f'{self._at(r["at"])}</span>{groups}</p>{warn}{suggest}'
                f'<form method="post" action="/team/access/{e(tid)}/admit" class="stack">'
                f'<label>Name<input name="name" value="{e(r.get("display") or r.get("username") or "")}"></label>'
                f'<fieldset class="choices options"><legend>Groups</legend>'
                f'{self._role_boxes((), reasons=reasons, kind="person", me=me)}</fieldset>{use}'
                f'<div class="filters"><button class="primary">Admit</button></div></form>'
                f'<form method="post" action="/team/access/{e(tid)}/decline" class="inline">'
                f'<input name="reason" placeholder="why (optional)" aria-label="Why you decline"> '
                f'<button class="secondary">Decline</button></form></div>')
        invites = []
        for i in hub.access_invites(me):
            invites.append(
                f'<tr><td>{e(i["email"])}</td><td>{e(self._role_words(i["roles"]))}</td><td>{self.who(i["invited_by"])}'
                f'</td><td><form method="post" action="/team/invite/withdraw" class="inline">'
                f'<input type="hidden" name="email" value="{e(i["email"])}"><button class="secondary">Withdraw</button>'
                f'</form></td></tr>')
        invited = ('<table><tr><th>Invited email</th><th>Groups</th><th>By</th><th></th></tr>' + "".join(invites)
                   + "</table>") if invites else ""
        return (f'<h2 id="access">Asking to join</h2>'
                + (f'<p class="muted">Each signed in through {by} and is no member yet. Admitting adds them as a '
                   f'person, keyed by their {by} name.</p>{"".join(rows)}' if rows
                   else '<p class="muted">No one is waiting to be added.</p>')
                + f'<h2>Invite someone ahead</h2><p class="muted">When someone with this email asks to join, their request '
                  f'says it matches the invite and suggests these groups in words. An invite admits no one and ticks '
                  f'nothing: an email is no proof of who someone is, so you still admit them and choose the groups. '
                  f'Admitting leaves the invite until you withdraw it or choose to use it up.</p>{invited}'
                  f'<form method="post" action="/team/invite" class="card stack">'
                  f'<label>Email<input name="email" type="email" required></label>'
                  f'<fieldset class="choices options"><legend>Groups</legend>{self._role_boxes((), reasons=reasons, kind="person", me=me)}'
                  f'</fieldset><div class="filters"><button class="primary">Invite</button></div></form>')

    def _request_warnings(self, r: dict) -> str:
        """What an admin should know before admitting: the email on this request is also on another open request, or
        on a member. Tapas says an email may be unverified, so someone may be using one that is not theirs."""
        out = []
        if r.get("same_email_requests"):
            out.append(f'{e(r.get("email") or "")} is also on {len(r["same_email_requests"])} other open request'
                       f'{"s" if len(r["same_email_requests"]) > 1 else ""} ({self.signed_in_by} name'
                       f'{"s" if len(r["same_email_requests"]) > 1 else ""} '
                       f'{e(", ".join(r["same_email_requests"]))}): at most one can be the person it belongs to.')
        if r.get("member_with_email"):
            out.append(f'{e(r.get("email") or "")} is already the email of '
                       f'{e(", ".join(self._member_name(m) for m in r["member_with_email"]))}, a member here: this '
                       f'may be someone using their address.')
        return "".join(f'<div class="warn" role="alert"><p>{w}</p></div>' for w in out)

    def _member_name(self, mid: str) -> str:
        row = self.hub.db.members.get(mid)
        return (row or {}).get("name") or mid

    def post_access_answer(self, req, tid, verb):
        from .server import Redirect
        f, hub, me = self.form(req), self.hub, req["me"]
        if verb == "decline":
            hub.decline_access_request(me, tid, str(f.get("reason", "")))
            raise Redirect("/team#access")
        out = hub.admit_access_request(me, tid, self._many(f, "roles"), name=str(f.get("name", "")),
                                       use_invite=bool(f.get("use_invite")))
        raise Redirect(f"/team/{out['id']}")

    def post_invite(self, req):
        from .server import Redirect
        f = self.form(req)
        self.hub.invite_email(req["me"], str(f.get("email", "")), self._many(f, "roles"))
        raise Redirect("/team#access")

    def post_invite_withdraw(self, req):
        from .server import Redirect
        self.hub.withdraw_invite(req["me"], str(self.form(req).get("email", "")))
        raise Redirect("/team#access")

    # ------------------------------------------------------------------------------------------ signing
    def tapas_confirm_signer(self, req, given: str) -> None:
        """A signature in Tapas mode: Tapas signed the person in, so it asks for no passphrase (``given`` is not read),
        and the track says what it can: the Tapas name, and that the person signed in through Tapas (Nova holds no
        token of theirs to check)."""
        self.hub.confirm_tapas_signer(req["me"], self.tapas_viewer(req["headers"]).id)

    def gateway_sign_prompt(self) -> str:
        """What a signing form says where a gateway signed the person in, Tapas's or a cluster's: no passphrase."""
        return (f'<p class="muted">You are signed in through {self.signed_in_by}. Signing records that, and your '
                f'{self.signed_in_by} name.</p>')
