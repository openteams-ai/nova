"""The pages of a Nova whose people are signed in by a cluster's gateway, with Keycloak (``nova/integrations/gateway.py``):
who is looking, from the token the gateway passed on, and what they see when it names nobody Nova lets in. Mixed into
``App``; nothing here runs unless ``NOVA_AUTH=gateway``. ``tapas_pages.py`` is the same for Tapas's headers."""

from __future__ import annotations

import html

from ..integrations import gateway
from .tapas_pages import NotAdmitted

e = html.escape


class GatewayPages:
    """The gateway's side of ``App``: sign-in by its token, and signing."""

    def gateway_claims(self, headers: dict) -> dict:
        """What the gateway's token says, checked (``Unauthenticated``: there is none, or Nova does not accept it)."""
        from .server import Unauthenticated
        try:
            return gateway.verified(headers.get("authorization"))
        except gateway.Refused as exc:
            raise Unauthenticated(f"not signed in through the gateway: {exc}") from None

    def gateway_authenticate(self, headers: dict) -> dict:
        """The member the gateway's token names; on a fresh install, its first owner; else a member made now, or a request
        an admin answers where the organization asks first. The same answers in the same order as ``tapas_authenticate``,
        by the whole hash of who they are at Keycloak: a username there may change, and pass to someone else."""
        claims, hub = self.gateway_claims(headers), self.hub
        who, full = gateway.viewer(claims), gateway.subject_hash(claims)
        member = hub._member_signed_in(who, full) or self.gateway_first_owner(who)
        if member is None:
            if hub.asks_to_join():
                raise NotAdmitted("you are not a member here yet: ask an admin to add you",
                                  request=hub.record_access_request(who))
            if not hub.policy_owner_count():  # whoever is to be the first owner must not become a plain member first
                raise NotAdmitted("this Nova has no owner yet: its owner opens it first", early=True)
            member = hub.join_from_sign_in(who, subject_hash=full)
        if member["status"] != "active":
            raise NotAdmitted(f"{member['name']} is switched off here", off=True)
        return hub.follow_sign_in(member, who)

    def gateway_first_owner(self, who) -> dict | None:
        """On a fresh install, the first visit by the Keycloak username ``NOVA_GATEWAY_OWNER`` names makes that person the
        organization's first owner. None when it is not theirs, or the organization has an owner already."""
        if not who.user or who.user != gateway.owner_name():
            return None
        return self.hub.make_first_owner(who.name or who.user, email=who.email, tapas_id=who.id,
                                         how="NOVA_GATEWAY_OWNER, the first time they opened a fresh install")

    def page_no_gateway_sign_in(self, req, exc: Exception) -> str:
        """The 401 page: the request came with no sign-in Nova accepts. There is no Nova sign-in to send anyone to."""
        return self.layout(req, "Your sign-in did not reach Nova",
                           f'<p>You sign in to Nova with Keycloak, before you reach it. This time Nova could not use that '
                           f'sign-in.</p><p><a class="btn primary" href="/">Try again</a></p>'
                           f'<p class="muted">If it happens again, tell whoever looks after Nova: {e(str(exc))}.</p>')

    def gateway_confirm_signer(self, req) -> None:
        """A signature behind the gateway: Keycloak signed the person in, so it asks for no passphrase, and the track says
        who they are there, by the token this very request carries."""
        claims = self.gateway_claims(req["headers"])
        self.hub.confirm_gateway_signer(req["me"], gateway.viewer(claims).id, claims["iss"], claims["azp"])
