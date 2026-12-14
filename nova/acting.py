"""A model acting for a person (issue #103): what is true of the call while it runs."""

from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def acting_for(hub, member: dict, client: str):
    """Run a block as a model (the Keycloak client ``client``) acting for ``member``. Yields the member as the model
    holds them: what every check and tool inside the block must be given."""
    yield member
