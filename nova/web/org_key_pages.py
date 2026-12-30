"""The organization's key on the web (#753, ``nova/org_key.py``): who holds it, on Settings > Organization, with what its holder does with it
there, and the line that reminds them of it in Setup. Mixed into the web App. It decides nothing: the hub refuses what is not theirs."""
from __future__ import annotations

import html

e = html.escape


class OrgKeyPages:
    def org_key_routes(self, R):
        R("POST", r"/settings/key/hand-over", self.post_key_handed_over)
        R("POST", r"/settings/key/put-away", self.post_key_put_away)

    def holds_the_key(self, me: dict, who: dict) -> str:
        """"You hold the organization's key", or "<name> holds ...": how each page that says it begins (HTML)."""
        return f'{"You hold" if who["id"] == me["id"] else e(who["name"]) + " holds"} the organization’s key'

    def org_key_section(self, me: dict) -> str:
        """Who holds the key, to everybody who reads the page; its holder may hand it over or put it away."""
        hub, who = self.hub, self.hub.key_holder()
        out = ['<section class="admin-group org-key" id="key" aria-labelledby="key-h"><h2 id="key-h">The organization’s key</h2>']
        if who is None:
            return out[0] + ('<p>Nobody holds it. Whoever looks after the server can give it to one person, with '
                             '<code>nova owners key --give &lt;member id&gt;</code>.</p></section>')
        out.append(f'<p>{self.holds_the_key(me, who)}. Whoever holds it may see, make and change everything here while they are signed in, whatever the '
                   'lists say, and the history says what was done with it. A private space, or a record somebody limited, stays shut to them.</p>')
        if who["id"] == me["id"]:
            others = "".join(f'<option value="{e(m["id"])}">{e(m["name"])}</option>' for m in
                             sorted(hub.members("person"), key=lambda m: m["name"].casefold()) if m["status"] == "active" and m["id"] != me["id"])
            if others:
                out.append('<form method="post" action="/settings/key/hand-over" class="card stack" data-confirm="Hand the organization’s key over? You will '
                           'not have it any more." data-confirm-label="Hand it over"><label>To<select name="to" required><option value="">Choose a person'
                           f'</option>{others}</select></label>'
                           + ("" if self.signed_in_by else '<p class="muted">If one person alone gave them the code they set their passphrase with, that '
                              'passphrase ends: they get another code, which a second policy owner approves.</p>')
                           + '<div class="filters"><button class="secondary">Hand it over</button></div></form>')
            out.append('<form method="post" action="/settings/key/put-away" class="inline" data-confirm="Put the organization’s key away? Only whoever looks '
                       'after the server can give it again." data-confirm-label="Put it away"><button class="secondary">Put it away</button></form>')
        return "".join(out) + "</section>"

    def org_key_reminder(self, me: dict) -> str:
        """One line for the holder, once another policy owner is here to approve with: they need the key no more. Else ""."""
        if not self.hub.holds_key(me) or self.hub.policy_owner_count() < 2:
            return ""
        return ('<p class="flash org-key-reminder">You hold the organization’s key. There is a second policy owner now, so you may '
                '<a href="/settings/organization#key">put it away</a>.</p>')

    def post_key_handed_over(self, req):
        self.hub.hand_over_key(req["me"], str(self.form(req).get("to") or ""))
        raise self._redirect("/settings/organization#key")

    def post_key_put_away(self, req):
        self.hub.put_key_away(req["me"])
        raise self._redirect("/settings/organization#key")
