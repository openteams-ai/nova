"""What a module written for an earlier version of this one asks of the office editor, which was here until version 119 and is a
connector's now: the open copies, and one of them saved before something else writes the file. An organization may have this
version in force before that module's next one; this goes when no such module can be in force."""

from nova import hooks

DRAFTS = "office_drafts"


class Wopi:
    def __init__(self, hub, _server=None):
        self.hub = hub

    def commit(self, member: dict, sess: dict, reason: str = "") -> None:
        """What is typed in the open copies of the file's record is made a version, by the editor that holds them."""
        hooks.save_open(self.hub, sess["ref"])
