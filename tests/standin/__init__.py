"""An in-memory stand-in for the MongoDB server, for the unit tests alone (docs: ``mongo.py``)."""
from .mongo import Client
from .values import NotInStandin

__all__ = ["Client", "NotInStandin"]
