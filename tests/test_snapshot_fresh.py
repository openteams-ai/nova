"""A test is given a hub with nothing remembered, whichever process built the snapshot it was copied from: the one that
builds it gets a new Hub over what was built, as every other test does, never the hub that built it (its caches warm)."""
import secrets
import time
from datetime import datetime

from conftest import snapshot_hub, snapshot_onto, workshop_overlay


def _warm(h):
    """What using a hub for a while leaves in it: the restrictions read, a model's place asked, the zone, the internet list, the
    time a builder gave the engine."""
    h.restrictions.any()
    h.__dict__["_off_premises"] = {"ollama/x": (time.monotonic(), True)}
    h._internet_read = time.monotonic()
    h.engine.zone()
    h.engine._now = datetime(2026, 12, 1, 9, 0)
    return {"built": True}


def _cold(h):
    assert h.restrictions._at < 0, "the restrictions were read before this test began"
    assert "_off_premises" not in h.__dict__ and "_internet_read" not in h.__dict__
    assert h.engine._zone is None or h.engine._zone[0] > 0
    assert h.engine._now is None, "the time the builder worked at is still the engine's"


def test_the_test_that_builds_a_snapshot_is_given_a_hub_as_a_copy_would_be():
    built = []

    def build(h):
        built.append(h)
        return _warm(h)
    h, out = snapshot_hub(f"fresh:{secrets.token_hex(4)}", workshop_overlay(), build, result=True)
    assert built and h is not built[0], "the hub that built the snapshot was handed to the test"
    assert out == {"built": True}
    _cold(h)


def test_the_test_that_builds_a_snapshot_onto_its_hub_has_the_caches_cooled(hub):
    out = snapshot_onto(hub, f"fresh-onto:{secrets.token_hex(4)}", _warm)
    assert out == {"built": True}
    _cold(hub)


def test_no_cache_runs_out_of_time_in_the_middle_of_a_test(hub, monkeypatch):
    """A read count must not depend on how long the test took: a cache kept for a few seconds is kept for the whole test."""
    import nova.restrictions as restrictions
    import nova.engine as engine
    hub.restrictions.any()
    at = hub.restrictions._at
    zone = hub.engine.zone()
    until = hub.engine._zone[0]
    later = time.monotonic() + 1000
    monkeypatch.setattr(restrictions.time, "monotonic", lambda: later)
    monkeypatch.setattr(engine.time if hasattr(engine, "time") else time, "monotonic", lambda: later)
    hub.restrictions.any()
    assert hub.restrictions._at == at, "the restrictions were read again after a long time"
    assert hub.engine.zone() is zone and hub.engine._zone[0] == until
