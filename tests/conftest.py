import __future__
import contextlib
import copy
import functools
import hashlib
import inspect
import json
import os
import re
import signal
import socketserver
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pymongo
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if str(Path(__file__).resolve().parent) not in sys.path:   # (pytest puts it there, but not for one that imports tests.conftest)
    sys.path.append(str(Path(__file__).resolve().parent))

# scripts/test-parallel.sh and scripts/ci-shards.sh stop the other shards of a run with SIGTERM when one fails. Python
# would end at once and leave fixtures (docker containers, databases) behind; as a KeyboardInterrupt, pytest tears them down.
def _terminate(signum, frame):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _terminate)

# The suite needs no model: an agent added without one is given the pack's stand-ins, not the hub's default (Ollama).
# A test of the default itself unsets this.
os.environ["NOVA_DEFAULT_MODEL"] = "standin"
# Nor does it reach a model server: an agent's profile form lists the models the hub can reach, and here there are none
# (a test of the list gives the gateway backends of its own).
os.environ["OLLAMA_URL"] = "http://127.0.0.1:9"
os.environ.pop("LITELLM_URL", None)

# Some test files import this one as tests.conftest: they are given this same module, not a second one with its own databases.
sys.modules.setdefault("tests.conftest", sys.modules[__name__])

import standin  # noqa: E402
import uses  # noqa: E402

USES: uses.Recorder | None = uses.begin()   # while a run records which test uses which code (tests/uses.py)

from nova import acting, clock, overlay_scripts, pack, remarks, sandbox  # noqa: E402
from nova.catalog import CatalogMixin
from nova.agents.runner import run_all_local  # noqa: E402
from nova.hub import Hub  # noqa: E402
from nova.store import Store  # noqa: E402

Hub.ONE_STEP_SECONDS = 3600   # by the clock of a busy machine an upgrade of a few records takes longer than people can be kept waiting

# ------------------------------------------------------------------------------------------ the clock the tests read
# No result may depend on the day or the time a test happens to run: a test run across the organization's midnight (04:00
# UTC for the test organization in Halifax) would compare two dates, data dated at build time would be a day old.
# So every test reads one clock, ``clock.real`` (nova/clock.py, which every date and time the hub reads comes from): it
# starts at ``CLOCK_AT``, a Tuesday morning in the test organization, and goes on at the real speed, so a sleep, an
# expiry or the order of two writes still works. It is one clock per process, never started again by a test, and
# the builders of test data read it too, so a hub built by one process and read by another is dated the same.
#   NOVA_TEST_CLOCK        the instant it starts at (ISO, with a zone), to run the suite as of any day or time
#   NOVA_TEST_CLOCK_SPEED  how many times faster than real it goes (default 1): 3600 reaches a midnight in seconds
# A test that must not see any time pass (two dates it compares, a day's end) asks for ``frozen_clock``.
CLOCK_AT = datetime.fromisoformat(os.environ.get("NOVA_TEST_CLOCK") or "2026-12-08T14:00:00+00:00")  # 10:00 in Halifax
CLOCK_SPEED = float(os.environ.get("NOVA_TEST_CLOCK_SPEED") or 1)
FROZEN_AT = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)  # what ``frozen_clock`` stops at: 13:00 in Halifax, mid-day


class _ProcessClock:
    """The process's clock: ``CLOCK_AT`` plus the time that has passed since it started, and what ``catch_up`` added."""

    def __init__(self):
        self.began, self.added = time.monotonic(), timedelta(0)

    def read(self) -> datetime:
        return CLOCK_AT + self.added + timedelta(seconds=(time.monotonic() - self.began) * CLOCK_SPEED)

    def catch_up(self, then: datetime) -> None:
        """Move on past ``then``, the time a hub another process built was kept at: what it wrote is never ahead of now."""
        late = then - self.read()
        if late > timedelta(0):
            self.added += late + timedelta(seconds=1)


_CLOCK = _ProcessClock()


@contextlib.contextmanager
def _the_process_clock():
    """The process's clock, though the test that asks has stopped or set its own: a hub that is kept for other tests is dated by it. One
    built at 17:00 by a test with ``frozen_clock`` was ahead of every test after it, whose new runs then sorted behind the old ones."""
    was, clock.real = clock.real, _CLOCK.read
    try:
        yield
    finally:
        clock.real = was


@pytest.fixture
def standing():
    """What every test stands on (its database, its clock, caches that never run out, the organization a fixture makes) is patched
    here and not with ``monkeypatch``: a test that undoes its own patches half way (``monkeypatch.undo()``) would take these away
    with them, and go on with caches that run out after seconds of real time, on the shell's own database."""
    patches = Patches()
    yield patches
    patches.undo()


@pytest.fixture(autouse=True)
def _the_clock(standing):
    standing.setattr(clock, "real", _CLOCK.read)


@pytest.fixture(autouse=True)
def _module_standins(standing):
    """A module ships no stand-in answers (#770): the stand-in model is given document control's from the tests, and one a
    pack declares still goes first."""
    from builders import dms_standins
    from nova.models import ModelGateway
    declared = ModelGateway.standins
    standing.setattr(ModelGateway, "standins", lambda self: {**dms_standins.STANDINS, **declared(self)})


@pytest.fixture
def frozen_clock(monkeypatch):
    """The clock stopped at a mid-day instant (13:00 in the test organization, ``FROZEN_AT``): no time passes while the
    test runs, so two dates it reads cannot fall either side of the organization's midnight. Returns the instant. Ask
    for it after the hub (a fixture that makes one), as the last argument."""
    monkeypatch.setattr(clock, "real", lambda: FROZEN_AT)
    return FROZEN_AT


@pytest.fixture
def server_zone(monkeypatch):
    """A function that sets the server's own time zone (``TZ``, and the C library told), for a test of what the hub reads
    when it is not the organization's. Put back, and the library told again, when the test ends."""
    def set_zone(name: str) -> None:
        monkeypatch.setenv("TZ", name)
        time.tzset()
    yield set_zone
    monkeypatch.undo()  # TZ as it was; the library still has the zone the test set until it is told
    time.tzset()


# A block's wall clock is longer here: the parallel suite on every core can take more than the hub's few seconds just
# to start the block's interpreter, and a block that overran fails closed (a workshop request then goes to an
# assistant's call-back), failing a test that is about something else. Its CPU allowance is longer too: when the machine is
# short of memory, the time the kernel spends finding pages for the interpreter is charged to the block, and a 0.05 s
# block was stopped for it. The CPU limit still stops a block that runs away.
sandbox.CPU_SECONDS = max(sandbox.CPU_SECONDS, 10)
_run_code = sandbox.run_code


def _run_code_unhurried(code, inputs, *, timeout=sandbox.TIMEOUT, **given):
    return _run_code(code, inputs, timeout=max(timeout, 30.0), **given)


sandbox.run_code = _run_code_unhurried

# Opening a hub compiles the code of its modules anew, most of what an opening costs. Here the same text is compiled once a
# process: compiled code can't be changed, and each hub still runs it for itself.
@functools.cache
def _compile_once(source, path, mode):
    return compile(source, path, mode, __future__.annotations.compiler_flag, dont_inherit=True)   # (as the two modules below are read)


pack.compile = overlay_scripts.compile = _compile_once

# A server a test started looks this often whether it is to stop (Python's half a second is how long the test then waits).
socketserver.BaseServer.serve_forever.__defaults__ = (0.02,)


def quiet(*_):
    pass


# The unit tests run on a stand-in for MongoDB in this process's memory (tests/standin), which refuses what it does not do
# exactly as MongoDB does. ``--integration`` runs every test on a MongoDB replica set: NOVA_TEST_DATABASE, else a one-node
# set on 127.0.0.1:27118 (scripts/test-mongo.sh starts one in docker).
TEST_URI = os.environ.get("NOVA_TEST_DATABASE",
                          "mongodb://127.0.0.1:27118/?replicaSet=rs0&directConnection=true")
STANDIN: standin.Client | None = None   # the stand-in, when the tests run on it


def _stand_in() -> None:
    """Nova's clients for the tests' address are the stand-in from here on. The address leads nowhere, so whatever would open
    it another way (a process of its own, a client of a test's own making) fails and does not find another database."""
    global STANDIN, TEST_URI
    from nova import anchors, store
    STANDIN, TEST_URI = standin.Client(), "mongodb://stand-in.invalid/?replicaSet=standin&directConnection=true"
    for of in (store, anchors):
        of._CLIENTS = _StandInClients(of._CLIENTS)
    pymongo.MongoClient = _RealClient
    _read_once()


def _read_once() -> None:
    """Every hub reads the definitions of its organization anew, and again after each approval: with a database that costs
    nothing, half of a test's time. Here what these functions made of a text is kept for the process and given for the same text
    again. They read nothing but their arguments; a refusal is not kept, and each caller gets a copy of its own. The
    integration tests leave Nova as it is."""
    import pickle
    from nova import expr, workflows
    words, checked, paths = (functools.lru_cache(20000)(f) for f in (expr.tokenize, expr.check, expr.paths))
    expr.tokenize, expr.paths = lambda src: list(words(src)), lambda src: list(paths(src))
    expr.check = lambda src, *, reader=False, places=False: checked(src, reader=reader, places=places)
    flow = functools.lru_cache(5000)(lambda source, after, parse=workflows.parse: pickle.dumps(parse(source, after=after), pickle.HIGHEST_PROTOCOL))
    real = workflows.parse
    workflows.parse = lambda source, catalog=None, after=True: pickle.loads(flow(source, after)) if catalog is None else real(source, catalog, after)
    as_json = functools.lru_cache(5000)(lambda path, text, read=remarks.read: read(path))
    remarks.read = lambda path, read=remarks.read: as_json(path, path.read_bytes()) if path.suffix in (".json", ".md") else read(path)


class _RealClient(pymongo.MongoClient):
    """A client that is opened another way: for the stand-in's address it says at once that nobody answers there, and does not
    wait the ten seconds Nova gives a server."""

    def __init__(self, host=None, *args, **more):
        super().__init__(host, *args, **{**more, **({"serverSelectionTimeoutMS": 50} if "stand-in.invalid" in str(host) else {})})


class _StandInClients(dict):
    def get(self, uri, default=None):
        return STANDIN if str(uri).startswith("mongodb://stand-in.invalid/") else super().get(uri, default)

# Every test still has databases of its own, but a test process makes them once and hands them on: making a database
# means dozens of collections and index files, seconds a test and thousands of files on the server. A test asks for
# a new database as the hub does (``nova_<random>``: NOVA_DATABASE_NAME, Hub(None)); each name
# it uses is given one of this process's databases instead, and after the test each is put back as it was handed
# out, in place: an empty one emptied, a prepared hub's (below) given back its documents. Its collections and
# indexes are kept; no test sees what another left.
# A database is made, checked and put back only for a test that uses one: the name in NOVA_DATABASE_NAME is set aside for
# every test, but nothing is asked of the server until a Store opens it, or a process is started that is told the name.
_PREFIX = f"pht{os.getpid()}"
_RANDOM = re.compile(r"nova_[0-9a-f]{12}")
_BARE = re.compile(r"ph_[0-9a-f]{12}")   # ``scratch_store``: a store with no hub's indexes, so never one of the pool's; dropped after the test
_EMPTY_MD5 = "d41d8cd98f00b204e9800998ecf8427e"
_DATABASES: set = set()   # every database this process made: dropped when it ends
_BASELINE: dict = {}      # database -> (snapshot it is put back to, or None for empty; dbHash of that state)
_LAID: dict = {}          # database -> where its hub's track ended when a copy was last laid down on it: see ``snapshot_onto``
_FILLED: dict = {}        # on the stand-in, the id of a snapshot -> (the snapshot, what a database filled with it holds)
_TEST: dict = {}          # this test's: "names" -> random name to database given, "used" -> databases to put back
_ASIDE = f"{_PREFIX}_s0"  # the database NOVA_DATABASE_NAME names in every test, handed out when it is first used


def _db(name: str):
    from nova.store import client_for
    return client_for(TEST_URI)[name]


def collection_class() -> type:
    """The class of the collections of the tests' database, for a test that counts or forbids its operations: pymongo's, or the stand-in's."""
    return type(_db("nova")["any"])


def _forget_cache(name: str) -> None:
    """The process's copy of the definitions and access settings (``nova.store.SHARED``) holds nothing of database ``name``:
    its documents are put back around the store, whose counters then go back too."""
    from nova.store import SHARED
    SHARED.forget(name=name)


def _hashes(name: str) -> dict:
    return _db(name).command("dbHash")["collections"]


# Opening a hub asks for every index of nova/db.py, a command for each collection, and a test opens its hub over a database
# that has them all: on a busy server that was most of a test's time. So this process asks once. It knows a collection by
# its UUID: one that was dropped and made again, by whichever process, has another and is asked for in full.
ENSURE = Store.ensure_indexes   # Nova's own
_INDEXED: dict = {}   # (the address that asked, a collection's UUID) -> the indexes this process made on it there


class _Asked(dict):
    """Stands for a database: keeps the indexes ``Store.ensure_indexes`` asks for, ``{collection: [IndexModel]}``."""

    def __missing__(self, coll):
        return SimpleNamespace(create_indexes=lambda models: self.__setitem__(coll, models))


def _uuids(db) -> dict:
    return {c["name"]: c["info"].get("uuid") for c in db.list_collections()}


def _index(db, asked: dict, uri: str = "") -> None:
    """Make the indexes ``asked`` for that this process has not made on these same collections already, through the same address
    (``uri``): an address names a database user, and what one user made another may be refused."""
    uri = uri or TEST_URI
    import bson
    want = {coll: {bson.encode({k: dict(v) if hasattr(v, "items") else v for k, v in sorted(m.document.items()) if v is not False})
                   for m in models} for coll, models in asked.items() if models}
    uuids = _uuids(db)
    missing = [coll for coll in want if not want[coll] <= _INDEXED.get((uri, uuids.get(coll)), set())]
    for coll in missing:
        db[coll].create_indexes(asked[coll])
    if any(coll not in uuids for coll in missing):
        uuids = _uuids(db)
    for coll in missing:
        _INDEXED.setdefault((uri, uuids[coll]), set()).update(want[coll])


def _mark(name: str):
    """What ``name`` holds now, to be put back to: each collection's dbHash, or all of it where that costs nothing (the stand-in)."""
    return STANDIN.of(name).snapshot() if STANDIN else _hashes(name)


def _put_back(name: str) -> None:
    """``name`` as it was handed out: each collection that differs (one dbHash says which) refilled or emptied."""
    snap, want = _BASELINE[name]
    _forget_cache(name)
    if STANDIN:
        STANDIN.of(name).put_back(want)
        return
    db = _db(name)
    for coll, md5 in _hashes(name).items():
        if coll.startswith("system.") or md5 == want.get(coll, _EMPTY_MD5):
            continue
        docs = snap[coll][0] if snap and coll in snap else None
        if docs and (added := _only_added(db[coll], docs)) is not None:
            db[coll].delete_many({"_id": {"$in": added}})
            continue
        db[coll].delete_many({})
        if docs:
            db[coll].insert_many(docs, ordered=False)
    if set(want) - set(db.list_collection_names()):  # the test dropped some (or all) of it: made again
        _fill(name, snap)


def _only_added(coll, docs) -> list | None:
    """The ids of what a test added after the ``docs`` a collection held; None when these are not all there, as they were and
    in their order (then all are written again: a search that names no order finds them as in every other test)."""
    from bson.codec_options import CodecOptions
    from bson.raw_bson import RawBSONDocument
    now = iter(coll.with_options(codec_options=CodecOptions(document_class=RawBSONDocument)).find().sort("$natural", 1))
    for d in docs:
        if getattr(next(now, None), "raw", None) != d.raw:
            return None
    return [d["_id"] for d in now]


def _fill(name: str, snap: dict | None) -> None:
    """Make ``name`` hold ``snap`` (None: nothing), the state it is put back to after each test from now on."""
    db = _db(name)
    _forget_cache(name)
    if STANDIN and snap is not None and id(snap) in _FILLED:
        _BASELINE[name] = _FILLED[id(snap)]
        STANDIN.of(name).put_back(_BASELINE[name][1])
        return
    have = set(db.list_collection_names())
    for coll in have:
        if not coll.startswith("system."):
            db[coll].delete_many({})
    _index(db, {coll: [pymongo.IndexModel(k, **o) for k, o in idx] for coll, (_, idx) in (snap or {}).items()})
    for coll, (docs, idx) in (snap or {}).items():
        if coll not in have and not idx:  # one with indexes was made with them
            db.create_collection(coll)
        if docs:
            db[coll].insert_many(docs, ordered=False)
    _BASELINE[name] = (snap, _mark(name))
    if STANDIN and snap is not None:
        _FILLED[id(snap)] = _BASELINE[name]


def _take(name: str) -> str:
    """Hand out database ``name`` to this test (made, empty, the first time)."""
    if name not in _DATABASES:
        _db(name).client.drop_database(name)  # one a process with this pid left
        _DATABASES.add(name)
        _BASELINE[name] = (None, None if STANDIN else {})
    _TEST["used"].append(name)
    _LAID.pop(name, None)
    return name


def _scratch() -> str:
    """An empty database for this test: the first of this process's not handed out yet (never ``_ASIDE``)."""
    k = 1
    while f"{_PREFIX}_s{k}" in _TEST["used"]:
        k += 1
    name = _take(f"{_PREFIX}_s{k}")
    if _BASELINE[name][0] is not None:  # it held a second copy of a prepared hub (snapshot_hub)
        _fill(name, None)
    return name


def _given(name: str) -> str:
    """The database a test that asked for ``name`` gets: a new name (``nova_<random>``) is one of the pool's, and the one
    set aside for it is handed out now, if it was not yet."""
    if not _TEST:
        return name
    if name == _ASIDE and name not in _TEST["used"]:
        _take(name)
    if not _RANDOM.fullmatch(name):
        return name
    if name not in _TEST["names"]:
        _TEST["names"][name] = _TEST.pop("next", None) or _scratch()
    return _TEST["names"][name]


_UNDER_WAY: list = []    # the test that is run, with every fixture made for it; none while the tests are collected
_OUTSIDE = re.compile(r"[\w.-]*chrom[\w.-]*|headless_shell|docker|helm", re.I)   # programs that make a test an integration test, whatever it does with them


def _told(event: str, args) -> None:
    """A process this one starts may open the database NOVA_DATABASE_NAME names: it is handed out before it starts. One
    whose environment does not name it (a sandbox block, a browser with one of its own) uses none."""
    if event != "subprocess.Popen":
        return
    program, argv, _, env = args
    if STANDIN and _UNDER_WAY:   # (a file may ask for docker's image as it is loaded, to say why its tests are left out)
        for part in (program, *(argv if isinstance(argv, (list, tuple)) else ())):   # (also one that another program starts)
            if _OUTSIDE.fullmatch(name := os.path.basename(str(part))):
                raise standin.NotInStandin(f"what a test with {name} needs")   # (also in a fixture of a whole file, before its first test)
    if not _TEST or _ASIDE in _TEST["used"]:
        return
    env = os.environ if env is None else env
    if env.get("NOVA_DATABASE_NAME") == _ASIDE or (isinstance(argv, (list, tuple)) and _ASIDE in argv):
        _take(_ASIDE)


sys.addaudithook(_told)


@pytest.fixture(scope="session", autouse=True)
def _databases():
    yield
    if not _DATABASES:  # no test opened one
        return
    from nova.store import client_for
    for name in _DATABASES:
        client_for(TEST_URI).drop_database(name)


def _answered() -> None:
    """Waits for what Nova's pages are still asked by a browser that is gone. A server that is closed does not: its threads go on, and one
    that wrote while the database was put back wrote into the next test's, or had a row there that was about to be written again
    (E11000 on ``cache_gens``, which a request's first transaction fills). Each request has a thread of its own, which ends with it."""
    for t in threading.enumerate():
        server = getattr(getattr(t, "_target", None), "__self__", None)   # (what the thread runs: its server's ``process_request_thread``)
        if isinstance(server, socketserver.ThreadingMixIn) and server.RequestHandlerClass.__module__ == "nova.web.server":
            t.join()


@pytest.fixture(autouse=True)
def _database(standing, request):
    _TEST.update(names={}, used=[], bare=set())
    standin.NotInStandin.said.clear()
    standing.setenv("NOVA_DATABASE", TEST_URI)
    standing.setenv("NOVA_DATABASE_NAME", _ASIDE)  # the name itself: a subprocess opens it too
    import nova.store as st
    real = st.Store.__init__

    def given(self, uri=None, database=None, **k):
        real(self, uri, database, **k)
        if _given(self.name) != self.name:
            real(self, uri, _given(self.name), **k)
        if _BARE.fullmatch(self.name):
            _TEST["bare"].add(self.name)
    standing.setattr(st.Store, "__init__", given)

    def asked_once(self, spec):
        asked = _Asked()
        ENSURE(SimpleNamespace(db=asked), spec)
        _index(self.db, asked, self.uri)
    standing.setattr(st.Store, "ensure_indexes", asked_once)
    try:
        yield
        _answered()
        if STANDIN and standin.NotInStandin.said:  # also when the code under test caught it
            pytest.fail(f"the stand-in database does not do this: {'; '.join(dict.fromkeys(standin.NotInStandin.said))}")
        for name in dict.fromkeys(_TEST["used"]):  # every workflow any test walked: one item from start to finish
            one_item_per_run(_db(name))
            if not request.node.get_closest_marker("own_shapes"):  # and nothing stored that db.py does not name
                stored_as_written_down(name)
    finally:
        used, bare, _ = _TEST.pop("used"), _TEST.pop("bare"), _TEST.clear()
        for name in bare:
            _forget_cache(name)
            _db(name).client.drop_database(name)
        for name in dict.fromkeys(used):
            _put_back(name)


@pytest.fixture(autouse=True)
def _nothing_remembered(standing):
    """Every cache that lives in a module, or on a class, for the whole process starts each test empty, so what a test
    sees never depends on which tests ran before it in this process (a split of the suite into shards changes which
    do). What a Hub (or an Engine, a Restrictions, a ModelGateway, an App) keeps on itself needs nothing here: each
    test has a Hub of its own, made over its documents (``snapshot_hub``) and cooled (``_cooled``) when it is not
    new: the 2 s restrictions cache, the engine's zone, ``Hub._off_premises`` (60 s), ``Hub._internet_read``, the
    model servers' lists, Collabora's discovery (``Collabora._cached``) and the notes kept for the next page load.
    Left alone because they are pure functions of their key: ``web_access._CHECKED``, ``remarks``' ``lru_cache``,
    ``schema.bases()``, ``sandbox._boundary``. Left alone because they are the process's own plumbing, not a result:
    the Mongo clients and the lease table (``store``, ``anchors``)."""
    from nova import internet, mcp_client, models, remarks, restrictions, web_access
    from nova.engine import Engine
    from nova import pack as packmod
    from nova.integrations import convert
    from nova.web import module_pages, portal_app, prefix
    convert.reset_conversion()    # the 30 s memo that Collabora could not be reached
    standing.setattr(convert, "_asked", None)   # and the organization that was asked where its editor is
    web_access.forget_tools()       # what an outside server listed, kept for a while
    models._NEAR.clear()            # hosts found on the premises (a DNS answer)
    prefix.forget()                 # the prefixes a gateway was seen to send
    remarks._told.clear()           # the TOML files already warned about, once per process
    mcp_client._TEST_ALLOW.clear()
    standing.setattr(internet, "_TEST_REACHABLE", frozenset())
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY"):  # the shell's own way out is no part of a test
        standing.delenv(name, raising=False)
        standing.delenv(name.lower(), raising=False)
    # and no cache runs out of time in the middle of a test: a count of reads, or a value read, would then depend on how
    # long the test took (a 2 s cache expiring between two askings made a read count 10 or 11). A cache here is kept
    # until the code that changes what it holds says so, or the test that wants it to run out sets its own duration.
    forever = 1e9
    for owner, name in [(restrictions, "_TTL"), (Hub, "OFF_PREMISES_FOR"), (Hub, "INTERNET_FRESH"), (Engine, "ZONE_FOR"),
                        (convert, "DOWN_FOR"),
                        (web_access, "KEEP_SECONDS"), (web_access, "KEEP_FAILED_SECONDS"), (models.ModelGateway, "OFFERED_FOR"),
                        (models.LiteLLM, "ROUTES_FOR"), (module_pages, "SAID_FOR"), (portal_app, "CONFIG_SECONDS")]:
        standing.setattr(owner, name, forever)
    # the editor's discovery is kept by a class of the document control module, and each organization loads its own copy
    load = packmod._load_module

    def loaded(*a, **k):
        got = load(*a, **k)
        cool = getattr(getattr(got, "lib", None), "collabora", None)
        if cool is not None:
            cool.Collabora.TTL = cool.Collabora.RETRY = forever
        return got
    standing.setattr(packmod, "_load_module", loaded)


def one_item_per_run(db) -> None:
    """Each run that has its item has that one item at the top (one key, one history), and every other piece of
    work on it (parallel steps, a step once per person) is a child of it. Notices and sponsor holds are apart."""
    for run in db.runs.find({"item": {"$type": "string"}}, {"item": 1}):
        top = [r["_id"] for r in db.items.find({"run_id": run["_id"], "parent_id": None,
                                                 "kind": {"$nin": ["notice", "hold"]}}, {"_id": 1})]
        assert top == [run["item"]], f"run {run['_id']}: top items {top}, not its one item {run['item']}"
        stray = db.items.count_documents({"run_id": run["_id"], "parent_id": {"$nin": [None, run["item"]]}})
        assert not stray, f"run {run['_id']}: {stray} child item(s) of another item"


_KEYS = [{"$project": {"k": {"$objectToArray": "$$ROOT"}}}, {"$unwind": "$k"}, {"$group": {"_id": "$k.k"}}]
_READ: dict = {}  # (collection, dbHash of its documents) -> what was wrong with them (None: nothing): read once per process


def stored_as_written_down(name: str) -> None:
    """Every collection in the database ``name``, and every field of its documents, is one ``nova/db.py``
    names (``SHAPES``): the data model is what is written down there, and a field added in passing fails here.
    Only what a test changed is read (one dbHash says what); the same documents are not read twice, but the verdict
    on them is kept, so every test that ends with those documents fails the same way, whichever tests ran before it
    in this process (a split of the suite into shards changes nothing about which tests fail).
    A test that stores documents of its own making, not the hub's, says so: ``@pytest.mark.own_shapes``."""
    from nova import db as model
    database = _db(name)
    for coll, md5 in _hashes(name).items():
        if coll.startswith(("system.", "files.")) or md5 == _EMPTY_MD5:
            continue
        if (coll, md5) not in _READ:
            problem = None
            if coll not in model.SHAPES:
                problem = f"the collection {coll} is not written down in nova/db.py (SHAPES)"
            else:
                extra = sorted({r["_id"] for r in database[coll].aggregate(_KEYS)} - model.fields(coll))
                if extra:
                    problem = f"{coll}: {', '.join(extra)} is not written down in nova/db.py (SHAPES)"
            _READ[(coll, md5)] = problem
        assert not _READ[(coll, md5)], _READ[(coll, md5)]


@pytest.fixture
def store():
    from nova.store import scratch_store
    return scratch_store()


# Installing a pack (and building its test data) takes seconds of database round trips; the result is the same every time. So the
# first test that asks for a given hub builds it for real, in a database this process keeps for it, and its
# documents are kept (raw BSON, every collection and its indexes); after every test that used it, that database is
# put back to them, and the next test gets a new Hub object over it.
# NOVA_SNAPSHOTS names a directory, and the copies are files there (``<key>-<fingerprint>.pickle``, each behind a
# ``.lock`` file taken with flock): the first process to need one builds it and the others, in the same run or another
# run at the same time, wait for it and read it. Unset (a plain pytest run), the copies live in memory only.
# scripts/test-parallel.sh points it at a cache that outlasts the run (``$XDG_CACHE_HOME/nova/test-hubs``, files older
# than two days removed at the start of each run), so the next run starts from the hubs this one built; with
# NOVA_SNAPSHOTS_FRESH=1 it is a directory for that run alone, deleted when it ends (as CI's jobs do, which always
# build fresh). The fingerprint in the file name is what keeps a stale hub from being used: a hash of what building a
# hub reads (see ``_fingerprint``), so any change to the code, the packs, the helpers or the test that builds the hub,
# and the clock the tests run on (below) makes the old file unreachable, and the hub is built again. No day makes
# one: every test reads the same fixed clock, so test data written relative to today is the same on every day. Only the files that define a hub count, not the ones that
# ask for it. Old files are never edited, only left to expire.
_SNAPSHOTS: dict = {}
_ROOT = Path(__file__).resolve().parent.parent
_TESTS = _ROOT / "tests"
_SHARED_HASH: list = []  # the part of the fingerprint every hub has in common, hashed once per process
_FILE_HASH: dict = {}


def _digest(path: Path) -> bytes:
    got = _FILE_HASH.get(path)
    if got is None:
        got = _FILE_HASH[path] = hashlib.sha256(path.read_bytes()).digest()
    return got


def _hash_files(h, paths) -> None:
    """Each file's path (from the repo root, so a worktree of the same commit hashes the same) and contents."""
    for p in sorted(set(paths)):
        h.update(p.relative_to(_ROOT).as_posix().encode() + b"\0" + _digest(p))


def _common_hash() -> bytes:
    """What every hub's build reads: the code, the packs, the test helpers, the dependencies, the Python, the clock the tests start from."""
    if not _SHARED_HASH:
        h = hashlib.sha256()
        files = []
        for d in ("nova", "modules", "overlays", "connectors", "base", "tests/packs"):
            files += [p for p in (_ROOT / d).rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
        files += [p for p in _TESTS.glob("*.py") if not p.name.startswith("test_")]
        files += [p for p in (_TESTS / "builders").glob("*.py")]
        files += [p for p in (_ROOT / n for n in ("pyproject.toml", "pixi.toml", "pixi.lock", "requirements.txt"))
                  if p.is_file()]
        _hash_files(h, files)
        for name in ("NOVA_MODULES", "NOVA_BASE", "NOVA_OVERLAYS", "NOVA_SHIPPED_CONNECTORS"):  # a directory the build is pointed at instead
            where = os.environ.get(name)
            h.update(f"{name}={where}\0".encode())
            if where and Path(where).is_dir():
                for p in sorted(q for q in Path(where).resolve().rglob("*")
                                if q.is_file() and "__pycache__" not in q.parts and q.suffix != ".pyc"):
                    h.update(p.relative_to(Path(where).resolve()).as_posix().encode() + b"\0" + _digest(p))
        h.update(sys.version.encode() + b"\0")
        h.update(f"clock={CLOCK_AT.isoformat()}\0".encode())  # what a builder dates its data from
        _SHARED_HASH.append(h.digest())
    return _SHARED_HASH[0]


def _under_tests(filename) -> Path | None:
    try:
        p = Path(filename).resolve()
    except (OSError, TypeError, ValueError):
        return None
    return p if p.suffix == ".py" and p.is_relative_to(_TESTS) and p.is_file() else None


def _test_files(make) -> set:
    """The test files that define a hub: those of the ``build`` callable (unwrapping partials and closures) and of the
    functions and modules of tests/ its code names, transitively. Not the files that ask for the hub: a key's hub
    does not depend on its caller (the first process to build it is the one every other reads), and a hub asked for
    from many test files must not be built again for each of them."""
    import types
    found, seen, todo = set(), set(), [make]
    while todo:
        fn = todo.pop()
        if id(fn) in seen or fn is None:
            continue
        seen.add(id(fn))
        if isinstance(fn, functools.partial):
            todo += [fn.func, *fn.args, *fn.keywords.values()]
            continue
        if isinstance(fn, types.ModuleType):
            if (p := _under_tests(getattr(fn, "__file__", None))):
                found.add(p)
            continue
        code = getattr(fn, "__code__", None)
        if code is None:
            continue
        p = _under_tests(code.co_filename)
        if p is None:
            continue
        found.add(p)
        todo += [c.cell_contents for c in (fn.__closure__ or ()) if _cell_has(c)]
        names, codes = set(), [code]
        while codes:
            c = codes.pop()
            names.update(c.co_names)
            codes += [k for k in c.co_consts if isinstance(k, types.CodeType)]
        todo += [fn.__globals__[n] for n in names if n in fn.__globals__]
    return found


def _cell_has(cell) -> bool:
    try:
        cell.cell_contents
    except ValueError:  # an empty cell
        return False
    return True


def _fingerprint(make) -> str:
    """Sixteen hex digits that change whenever anything building this hub reads changes: the common part
    (``_common_hash``) and the contents of the test files that define it (``_test_files``)."""
    with USES.aside() if USES else contextlib.nullcontext():
        h = hashlib.sha256(_common_hash())
        _hash_files(h, _test_files(make))
    return h.hexdigest()[:16]


def _shared(key: str, make):
    """The copy under ``key``: from memory, else the shared directory, else ``make()`` (and kept)."""
    if USES:
        USES.prepared(key)
        make = _recorded(key, make)
    got = _SNAPSHOTS.get(key)
    if got is not None:
        return got, False
    where = os.environ.get("NOVA_SNAPSHOTS")
    if not where:
        with _the_process_clock():
            got = _SNAPSHOTS[key] = make()
        return got, True
    import fcntl
    import pickle
    from bson.raw_bson import RawBSONDocument
    Path(where).mkdir(parents=True, exist_ok=True)
    path = Path(where) / f"{key.replace(':', '-')}-{_fingerprint(make)}{'-recorded' if USES else ''}{'-standin' if STANDIN else ''}.pickle"
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            snap, out, built = pickle.loads(path.read_bytes())
            got = ({n: ([RawBSONDocument(d) for d in docs], idx) for n, (docs, idx) in snap.items()}, out)
            made = False
            _CLOCK.catch_up(built)  # what it wrote is dated by the clock of the process that built it
            if USES:
                USES.made.setdefault(key, set()).update(json.loads(path.with_suffix(".uses").read_text()))
        else:
            with _the_process_clock():
                got, made = make(), True
            snap = {n: ([bytes(d.raw) for d in docs], idx) for n, (docs, idx) in got[0].items()}
            tmp = path.with_suffix(".tmp")
            if USES:
                path.with_suffix(".uses").write_text(json.dumps(sorted(USES.made[key])))
            tmp.write_bytes(pickle.dumps((snap, got[1], _CLOCK.read())))
            tmp.replace(path)
    _SNAPSHOTS[key] = got
    return got, made


def _recorded(key: str, make):
    """``make``, with what it uses recorded as what making ``key`` uses (tests/uses.py)."""
    if make is None:
        return None

    @functools.wraps(make)
    def run():
        with USES.making(key):
            return make()
    return run


def _snapshot(h) -> dict:
    from bson.codec_options import CodecOptions
    from bson.raw_bson import RawBSONDocument
    raw = CodecOptions(document_class=RawBSONDocument)
    snap = {}
    for name in h.db.db.list_collection_names():
        if name.startswith("system."):
            continue
        idx = [(list(i["key"].items()), {k: v for k, v in i.items() if k not in ("key", "v", "ns")})
               for i in h.db.db[name].list_indexes() if i["name"] != "_id_"]
        snap[name] = (list(h.db.db.get_collection(name, codec_options=raw).find()), idx)
    return snap


def copy_of_database(hub) -> dict:
    """What ``hub``'s database holds, for ``put_database`` to give another test: for a set-up that is made by the command line
    and so is no ``snapshot_onto``."""
    return _snapshot(hub)


def put_database(name: str, snap: dict) -> None:
    """``copy_of_database`` put into the test's own database ``name`` (``NOVA_DATABASE_NAME``), which it finds empty and
    which is emptied after it as ever."""
    from nova.store import client_for
    db = client_for(TEST_URI)[_given(name)]
    for coll, (docs, indexes) in snap.items():
        if indexes:
            db[coll].create_indexes([pymongo.IndexModel(k, **o) for k, o in indexes])
        if docs:
            db[coll].insert_many(docs, ordered=False)


def _as_built(h, modules) -> None:
    """The hub's memory as the build left it: the modules it installed (in memory), no cached parse."""
    from nova import pack as packmod
    if "collabora" in h.installed_modules() and "collabora" not in modules \
            and not any(m.id == "collabora" for m in h.pack.modules):   # (document control is installed with it)
        modules = [*modules, "collabora"]
    for name in modules:  # what install_module did in memory: the module's code runs in this hub
        packmod.add_module(h.pack, packmod.load_module(str(packmod.module_folder(name) or name)))
    h._modules_noted()  # it runs what was installed: its first request loads no second copy of a module
    _cooled(h)


def _cooled(h) -> None:
    """The hub's in-memory state with nothing remembered from before its documents were put there: the parse of the
    definitions, and every cache that is kept for a few seconds of the clock (restrictions, the organization's zone,
    whether a model is off the premises, the internet list, what the model servers offered). Whichever test built a
    hub, and however long ago its caches were filled, the test gets this."""
    from nova.restrictions import Restrictions
    h._defs_reset()
    h._sealed_ok = set()
    h._subjects()
    h.restrictions = Restrictions(h)
    h.engine._zone = None
    for name in ("_off_premises", "_internet_read"):
        h.__dict__.pop(name, None)
    models = getattr(h, "models", None)
    if hasattr(models, "_asked"):
        models._asked.clear()
    if hasattr(models, "_routes"):
        models._routes = None


_WORKSHOP: dict = {}
_TARGET: dict = {}   # snapshot_onto key -> dbHash of each collection once the copy is in (this process)


def workshop_overlay(dest: Path | None = None, requires=()) -> str:
    """The path of the workshop (tests/packs/workshop) as an overlay with only ``requires`` (by default no module): the
    test-only organization of a repair workshop (customers, visits, readings, parts orders, technicians, messages), never
    shipped, with its settings, people, agents, portal and calendar, and no module of its own: the types,
    workflows, skills, blocks and code are the overlay's. A minimal organization for tests that want nothing else
    installed. Written once into a directory named for what it holds,
    shared by every test process, or into ``dest`` (a directory the test owns and may edit: its ``workshop/`` is the
    overlay). A requirement named ``workshop`` is ignored: the workshop is the overlay itself."""
    import shutil
    import tempfile
    src = Path(__file__).resolve().parent / "packs" / "workshop"
    requires = tuple(r for r in requires if re.split(r"[<>=!~]", r)[0].strip() != "workshop")
    shared = dest is None
    if shared and requires in _WORKSHOP:
        return _WORKSHOP[requires]
    data = remarks.raw((src / "pack.json").read_text())
    assert "requires" in data
    data["requires"] = list(requires)
    text = remarks.dumps(data)
    shared = dest is None
    if shared:
        h = hashlib.sha256(text.encode())
        for p in sorted(src.rglob("*")):
            if p.is_file() and p.name != "pack.json" and "__pycache__" not in p.parts:
                h.update(str(p.relative_to(src)).encode() + b"\0" + p.read_bytes())
        dest = Path(tempfile.gettempdir()) / "nova-test-overlays" / f"workshop-{h.hexdigest()[:16]}"
    d = Path(dest) / "workshop"
    if shared and (d / "pack.json").exists():
        _WORKSHOP[requires] = str(d)
        return str(d)
    d.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=d.parent))
    shutil.rmtree(stage)
    shutil.copytree(src, stage, ignore=shutil.ignore_patterns("__pycache__"))
    (stage / "pack.json").write_text(text)
    try:
        os.rename(stage, d)
    except OSError:  # another process wrote the same bytes first
        shutil.rmtree(stage, ignore_errors=True)
    if shared:
        _WORKSHOP[requires] = str(d)
    return str(d)


def overlay_on(base_pack: str, modules=(), connectors=None, schemes=None) -> str:
    """The path of a copy of the test overlay ``base_pack`` that also runs ``modules`` and attaches ``connectors`` (a dict:
    connector id -> its settings table), with ``schemes`` (scheme id -> its access lists) added to its ``access``, written once into a directory named for what it holds (a hash of every file of
    the overlay and of the pack.json made), shared by every test process and never removed or changed while any runs
    (the copy keeps the overlay's directory name: its scripts' ids start with it). A connector comes with an
    overlay, not by installing it on a running hub (connectors/<id>/)."""
    import shutil
    import tempfile
    src = Path(base_pack)
    data = {"modules": list(modules), **remarks.raw((src / "pack.json").read_text())}   # top-level keys first
    for cid, table in (connectors or {}).items():
        data.setdefault("connectors", {})[cid] = dict(table)
    for sid, lists in (schemes or {}).items():   # the lists of a scheme a connector or module declares: the organization's say
        data.setdefault("access", {}).setdefault("schemes", {})[sid] = {a: list(g) for a, g in lists.items()}
    text = remarks.dumps(data)
    h = hashlib.sha256(f"{src.name}\0{text}".encode())
    for p in sorted(src.rglob("*")):
        if p.is_file() and p.name != "pack.json" and "__pycache__" not in p.parts:
            h.update(b"\0" + str(p.relative_to(src)).encode() + b"\0" + p.read_bytes())
    d = Path(tempfile.gettempdir()) / "nova-test-overlays" / h.hexdigest()[:16] / src.name
    if not (d / "pack.json").exists():  # a directory is renamed into place whole, so one that is there is complete
        d.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="stage-", dir=d.parent))
        shutil.rmtree(stage)
        shutil.copytree(src, stage, ignore=shutil.ignore_patterns("__pycache__"))
        (stage / "pack.json").write_text(text)
        try:
            os.rename(stage, d)
        except OSError:  # another process made it first: what it holds is the same bytes
            shutil.rmtree(stage, ignore_errors=True)
    return str(d)


def snapshot_hub(key: str, pack: str, build, modules=(), *, result: bool = False):
    """A new Hub with ``pack``, as ``build(hub)`` leaves it: built once under ``key``, then put back after each test.
    ``modules``: the modules ``build`` installs (install_module), which a later hub loads again. ``result``: return
    ``(hub, what build returned)``; the value is kept with the copy, so it must be plain data (ids, refs)."""
    name = f"{_PREFIX}_{re.sub(r'[^a-z0-9]', '_', key)}"
    if name in _TEST["used"]:  # a second hub of the same kind in one test: an empty database, filled
        name = _scratch()
        _TEST["used"].pop()
        got, _ = _shared(key, lambda: pytest.fail(f"{key} is built in its own database first"))
    elif name in _DATABASES and _BASELINE[name][0] is not None:
        got = _shared(key, None)[0]
    else:
        got = None
    _TEST["next"] = _take(name)
    if got is None:  # this process has not got it yet: build it, or take the run's copy
        out = []

        def make():
            h = Hub(None, pack=pack)
            out.append(build(h))
            h.db.agent_workers.delete({})  # no test starts with a worker seen: how long ago the build ran would tell in it
            return _snapshot(h), copy.deepcopy(out[0])
        got, made = _shared(key, make)
        if made:  # the database holds what was built: the test is given a new Hub over it, as every other test is
            _BASELINE[name] = (got[0], _mark(name))
            _TEST["next"] = name  # the hub that built it took the name
        else:
            _fill(name, got[0])
    elif _BASELINE[name][0] is not got[0]:
        _fill(name, got[0])
    # the Hub is made last, over the documents it will have in the test, whichever process built them and whenever:
    # never the one that built them (its caches are warm), never one made before they were put there (its are stale)
    h = Hub(None, pack=pack)
    _as_built(h, modules)
    stands(h, key)
    _LAID[h.db.name] = _track_end(h)
    return (h, copy.deepcopy(got[1])) if result else h


def _track_end(h) -> int:
    """The number of the last event of ``h``'s track: a change made through the hub moves it."""
    last = h.db.events.find_one({}, sort=[("seq", -1)])
    return last["seq"] if last else 0


def snapshot_onto(h, key: str, build, modules=()):
    """``h`` (a hub fixture just made) as ``build(h)`` leaves it, from a copy after the first time. What ``build``
    returns is kept with the copy (plain data: ids, refs) and returned. Its database is put back to ``h``'s own
    starting state after the test. A time ``build`` gave the engine (``engine._now``) is taken away again: no copy has it,
    so the day a test sees never depends on which process built it.

    Lay the organization down first: ``h`` is as ``snapshot_hub`` or an earlier ``snapshot_onto`` left it, or this refuses.
    A copy replaces all the database holds, so what was made before it would be lost where there is one, and would be in the
    copy, for every later test, where there is none yet: which of the two depends on who ran before."""
    assert _LAID.get(h.db.name) == _track_end(h), (
        f"snapshot_onto({key!r}): this hub is not as its fixture left it (changed since the copy it came from was laid down, or "
        "not made by snapshot_hub): lay the organization down first and make the test's own things after, or build them under "
        "a key of their own")
    out, was = [], h.engine._now

    def make():
        out.append(build(h))
        h.db.agent_workers.delete({})  # (as above)
        return _snapshot(h), copy.deepcopy(out[0])
    got, made = _shared(key, make)
    if made:  # ``h`` is the hub that built it, with warm caches and its modules already in: as a copy's hub is, but cooled
        h.engine._now = was
        _cooled(h)
        _TARGET[key] = _mark(h.db.name)
        _LAID[h.db.name] = _track_end(h)
        return copy.deepcopy(got[1])
    snap, _ = _BASELINE[h.db.name]
    db = h.db.db
    h.db.forget_cache()
    target = _TARGET.get(key)
    if STANDIN and target:
        STANDIN.of(h.db.name).put_back(target)
        _as_built(h, modules)
        _LAID[h.db.name] = _track_end(h)
        return copy.deepcopy(got[1])
    have = _hashes(h.db.name)
    for coll in db.list_collection_names():
        if not coll.startswith("system.") and coll not in got[0]:
            db[coll].delete_many({})
    for coll, (docs, idx) in got[0].items():
        # a collection already holding what the copy holds (one dbHash says so) is left alone
        if target is not None and coll in have and coll in target and have[coll] == target[coll]:
            continue
        db[coll].delete_many({})
        if idx and not (snap and coll in snap and snap[coll][1] == idx):
            db[coll].create_indexes([pymongo.IndexModel(k, **o) for k, o in idx])
        if docs:
            db[coll].insert_many(docs, ordered=False)
    if target is None:  # the first time in this process: what the database holds now is what every later time wants
        _TARGET[key] = _mark(h.db.name)
    _as_built(h, modules)
    _LAID[h.db.name] = _track_end(h)
    return copy.deepcopy(got[1])


# What many tests of a file begin with (a batch reviewed, a package filled) is often most of their time. On the stand-in, where
# a database is put back to any earlier state at no cost, it is done once a process: see ``prepared``.
_STOOD: dict = {}   # database -> where a hub handed out stands: (what it is called, its database's state, its engine's day, how many patches)
_LEFT: dict = {}    # what was done from where -> (the database's state after it, the engine's day, what it returned)


class Patches(pytest.MonkeyPatch):
    """``monkeypatch``, which counts what the test has changed: see ``prepared``."""
    made = 0


def _counted(name):
    real = getattr(pytest.MonkeyPatch, name)

    @functools.wraps(real)
    def run(self, *args, **kw):
        Patches.made += 1
        return real(self, *args, **kw)
    return run


for _name in ("setattr", "delattr", "setitem", "delitem", "setenv", "delenv", "syspath_prepend", "chdir"):
    setattr(Patches, _name, _counted(_name))


@pytest.fixture
def monkeypatch():
    patches = Patches()
    yield patches
    patches.undo()


def stands(h, what) -> None:
    """A fixture's word that ``h``, with all it changed or patched so far, is the same in every test that asks for ``what``."""
    if STANDIN:
        _STOOD[h.db.name] = (what, _mark(h.db.name), repr(h.engine._now), Patches.made)


def _stands(h):
    what, state, day, patches = _STOOD.get(h.db.name) or (None, None, None, None)
    same = (what and patches == Patches.made and day == repr(h.engine._now) and clock.real == _CLOCK.read   # (not a test's own, stopped or set)
            and STANDIN.of(h.db.name).is_at(state))
    return what if same else None


def prepared(fn):
    """``fn(h, ...)``, which many tests begin with, is done by the first of them and its outcome given to the others: ``h`` as
    ``fn`` leaves it and a copy of what it returned (plain data). Only to a test that has changed nothing before it: after a write
    to its database, a patch, another day or a clock of its own, ``fn`` is done for that test. One may begin with, or follow, another. What ``fn``
    changes beside the database is not kept, so a test that looks at that must not be given a copy. The integration tests are
    given none: there it is done every time."""
    @functools.wraps(fn)
    def run(h, *args, **kw):
        at = _stands(h)
        if at is None:
            return fn(h, *args, **kw)
        asked = inspect.signature(fn).bind(h, *args, **kw)
        asked.apply_defaults()
        said = [v for name, v in asked.arguments.items() if v is not h]
        key = (at, fn, repr(said), *filter(callable, said))   # a function is itself: another may come to stand at its address
        if key not in _LEFT:
            got = fn(h, *args, **kw)
            _LEFT[key] = (_mark(h.db.name), h.engine._now, copy.deepcopy(got))
        else:
            state, h.engine._now, got = _LEFT[key]
            h.db.forget_cache()
            STANDIN.of(h.db.name).put_back(state)
            got = copy.deepcopy(got)
        _cooled(h)   # whoever did it, the hub remembers nothing of it
        stands(h, key)
        return got
    return run


def dms_org(h):
    """``h`` (the test organization) with document control installed and the one shared dataset of the document tests:
    tests/builders/org.py (``build_dms``). Every test of documents, notes and mentions starts from this."""
    from builders import org
    return snapshot_onto(h, "dms-org", org.build_dms, modules=["dms"])


def tree_org(h):
    """``dms_org`` with sam, an author who is no controller (the document tree tests: sam builds, the controllers release)."""
    dms_org(h)
    h.set_roles(M(h, "rana"), "sam", ["document-author", "agent-sponsor"])


def _workshop(h):
    from builders import workshop
    workshop.build(h, workshop_overlay())


def _worked(h):
    _workshop(h)
    run_all_local(h, log=quiet)


@pytest.fixture
def tapas_runtime(standing):
    """What a hub needs to open in Tapas mode (``NOVA_AUTH=tapas``): it keeps nothing on disk, so ``NOVA_SECRET`` is
    required (a random one here, unless the test already has one) and, with a state folder, ``NOVA_ANCHORS`` must be a
    Mongo address: a scratch database of its own on the test Mongo, dropped after. It does not turn Tapas mode on."""
    import secrets
    import urllib.parse
    if not os.environ.get("NOVA_SECRET"):
        standing.setenv("NOVA_SECRET", secrets.token_hex(16))
    name = f"anchors_scratch_{secrets.token_hex(5)}"
    parts = urllib.parse.urlsplit(TEST_URI)
    url = urllib.parse.urlunsplit(parts._replace(path=f"/{name}"))
    standing.setenv("NOVA_ANCHORS", url)
    yield url
    from nova.store import client_for
    client_for(TEST_URI).drop_database(name)


@pytest.fixture
def hub(standing, request):
    standing.setenv("NOVA_SECRET", "test-secret")
    standing.delenv("NOVA_ALLOW_EXTERNAL_MODELS", raising=False)
    if "worked" in request.fixturenames:  # the test wants the worked hub: copy that one, and worked() returns it
        h = snapshot_hub("worked", workshop_overlay(), _worked)
        h._test_worked = True
        return h
    return snapshot_hub("workshop", workshop_overlay(), _workshop)


@pytest.fixture
def worked(hub):
    """The hub after every agent has worked its inbox once."""
    assert getattr(hub, "_test_worked", False)
    return hub


# For the headless-Chrome tests: wait for what the page's script does a moment after an event (a frame, a fetch), by
# the condition and never by a clock. Rejects after ``tries`` looks (20 ms of the page's time apart) in words.
UNTIL_JS = """
const until = (fn, what, tries = 3000) => new Promise((go, no) => {
  let n = 0;
  const look = () => { if (fn()) go(); else if (++n > tries) no(new Error("timed out waiting for " + what)); else setTimeout(look, 20); };
  look();
});
"""


def run_served_page(doc: str, width: int, height: int, path: str = "/") -> dict:
    """The page ``doc`` served at ``path`` on a local port (so the script's history calls work as on the real site),
    dumped by headless Chrome after its script has written the result as JSON into ``<pre id="out">``."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from chrome_helper import chrome_json

    class One(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = doc.encode() if not self.path.startswith("/favicon") else b""
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), One)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        return chrome_json(url=f"http://127.0.0.1:{server.server_port}{path}", window=(width, height), budget=24000)
    finally:
        server.shutdown()
        server.server_close()


def M(hub, mid):
    return hub.member(mid)


def _on_lists(hub, tuples, add: bool) -> None:
    """``tuples`` put on (``add``) or taken off the lists, and what they say of a scheme said of its types too: a group, in the lines of
    Standard, which has its own lists (#782); one member by name, on the lists of those lines, until Standard is next written."""
    from nova import permission_lines
    (hub.authz.write if add else hub.authz.delete)(list(tuples))
    acts = {rel: act for act, rel in permission_lines.LINE_RELATIONS.items() if act != "comment"}
    said, direct = {}, []
    for obj, rel, sub in tuples:
        kind, _, sid = obj.partition(":")
        if kind != "scheme" or rel not in acts or not permission_lines.written(hub):
            continue
        types = [t for t, rt in hub.record_types_for_reading().items() if rt.data_class == sid and t != permission_lines.TYPE]
        if types and sub.startswith("group:"):
            said.setdefault((sid, acts[rel]), (types, set()))[1].add(sub[6:].partition("#")[0])
        else:
            direct += [(hub.lists_for(t), rel, sub) for t in types]
    if said:
        def edit(rows):
            of = permission_lines.by_type_of(rows)
            for (sid, act), (types, groups) in said.items():
                held = [x for t in types if (x := of(hub.record_type_for_reading(t))) is not None]
                for x in rows:
                    if x in held or x.get("from") == sid:
                        had = set(x[act]) if isinstance(x.get(act), list) else set()
                        x[act] = sorted(had | groups if add else had - groups)
            return rows
        _said(hub, lambda rows: edit([dict(x) for x in rows]))
    if direct:
        (hub.authz.write if add else hub.authz.delete)(sorted(set(direct)))


def scheme_write(hub, tuples) -> None:
    """Who is put on the lists of an access scheme by hand, for its records as for what else is kept in it."""
    _on_lists(hub, tuples, True)


def scheme_delete(hub, tuples) -> None:
    _on_lists(hub, tuples, False)


def copied_lists_from_before(hub, did: str, by: str = "rana", approver: str = "amara") -> str:
    """The record type ``did`` has a copy of the lists it shares, as a Nova to core contract 1.350 made one: a scheme that says what it
    was copied from, and a version of the type that names it (``by`` writes it, ``approver`` approves). No page or call makes one now,
    and one that was made is read as it was."""
    from nova import remarks
    old, plural = hub.record_type(did).data_class, hub.record_type(did).plural
    new = re.sub(r"[^a-z0-9]+", "-", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", did).lower()).strip("-")
    hub.db.data_classes.insert({"_id": new, "id": new, "name": plural, "description": "", "module": "", "made_by": by, "copy_of": old,
                                **({} if old in hub.restricted_classes() else {"restricted": False})})
    hub.authz.write([(f"scheme:{new}", rel, sub) for (_, rel, sub) in hub.authz.read(obj=f"scheme:{old}")])
    local = copy.deepcopy(hub.access_local())
    local.setdefault("schemes", {})[new] = hub.scheme_lists(new)
    hub.db.set_setting("access_local", local)
    hub._defs_reset()
    hub.pack.access = hub.access_in_force(hub.pack.access)
    text = remarks.dumps({**remarks.raw(hub._active_row("type", did)["source"]), "scheme": new})
    hub.approve(M(hub, approver), "type", did, hub.propose("type", M(hub, by), text)["version"])
    return new


def own_access_asked_before(hub, did: str, by: str = "rana") -> dict:
    """A proposal that ``did`` have lists of its own, waiting since a Nova to core contract 1.350."""
    from nova.db import utcnow
    row = {"_id": f"own_access|{did}@1", "kind": "own_access", "key": did, "version": 1, "status": "proposed",
           "payload": {"from": hub.record_type(did).data_class, "scheme": did.lower(), "name": did}, "author": by, "note": "",
           "created_at": utcnow(), "approved_by": None, "approved_at": None, "rule": hub.kept_rule("rules", None)}
    hub.db.policy_changes.insert(row)
    return row


def as_before_782(hub) -> None:
    """Standard as a Nova that kept it in step with the access schemes had it, with no lists of its own."""
    from nova import approved, permission_lines
    held = permission_lines.standard(hub)
    approved.put_again(hub, permission_lines.STANDARD, {"lines": held}, "as it was")
    hub.authz.delete([t for t in hub.authz.read() if t[0].startswith(f"scheme:{permission_lines.TYPE}/standard/")])
    hub.db.data_classes.update({"_id": permission_lines.SCHEME}, {"$set": {"written": False}})
    hub._defs_reset()


def kept_by_schemes(hub, monkeypatch) -> None:
    """The organization as one whose Standard could not be written at the upgrade (#782): a type goes on going by the scheme it names,
    and a scheme's lists are changed as before."""
    from nova import permission_lines
    monkeypatch.setattr(permission_lines, "_answers_that_differ", lambda h, own: ["Quote" if "Quote" in h.record_types() else sorted(h.record_types())[0]])
    as_before_782(hub)


def _said(hub, edit) -> None:
    """The lines of Standard are ``edit`` of what they are, without the pages (#782)."""
    from nova import approved, permission_lines, specifications
    said = specifications.says(hub, permission_lines.STANDARD)["lines"]
    approved.put_again(hub, permission_lines.STANDARD, {"lines": edit(said)}, "said")
    with hub._definitions_change():
        pass


def say_line(hub, tid: str, **lists) -> None:
    """The organization says ``lists`` of the records of ``tid``: in a line of its own in Standard, which starts as the line that held for it.
    A list given as a function is what it makes of the one there was."""
    from nova import permission_lines

    def edit(rows):
        was = permission_lines.by_type_of(rows)(hub.record_type_for_reading(tid))
        new = {a: v(was.get(a, [])) if callable(v) else v for a, v in lists.items()}
        rest = [{**x, "types": [t for t in x["types"] if t != tid]} for x in rows]
        return [*(x for x in rest if x["types"]), {**was, "types": [tid], **new}]
    _said(hub, edit)


def add_to_list(hub, tid: str, act: str, *groups: str) -> None:
    """``groups`` are put on ``act`` of the line of Standard that holds for ``tid``, and of those of the other types of its access scheme."""
    from nova import permission_lines
    sid = hub.record_type_for_reading(tid).data_class

    def edit(rows):
        of = permission_lines.by_type_of(rows)
        held = [of(rt) for rt in hub.record_types_for_reading().values() if rt.data_class == sid]
        new = lambda x: sorted({*(x[act] if isinstance(x.get(act), list) else []), *groups})   # noqa: E731
        return [{**x, act: new(x)} if (x in held or x.get("from") == sid) and (isinstance(x.get(act), list) or x == of(hub.record_type_for_reading(tid)))
                else x for x in rows]
    _said(hub, edit)


def limit_field(hub, tid: str, name: str, scheme: str) -> None:
    """The line of Standard that holds for ``tid`` limits its field ``name`` to whoever Standard lets read, and change, the records that
    the access scheme ``scheme`` was for (#782)."""
    from nova import permission_lines

    def edit(rows):
        held = permission_lines.by_type_of(rows)(hub.record_type_for_reading(tid))
        of = next(x for x in rows if x.get("from") == scheme)
        limit = {name: {"view": of["view"], "change": of["edit"]}}
        return [{**x, "fields": {**(x.get("fields") or {}), tid: {**(x.get("fields") or {}).get(tid, {}), **limit}}} if x == held else x
                for x in rows]
    _said(hub, edit)


def own_line(hub, tid: str) -> None:
    """The organization gives the records of ``tid`` a line of their own, with the lists of the type's access scheme: a type under another
    goes by that one's line until it does (#782)."""
    from nova import permission_lines
    scheme = hub.record_type(tid).data_class
    line = permission_lines.line_from(hub, [tid], scheme, permission_lines._scheme_subjects(hub).get(scheme, {}))
    _said(hub, lambda rows: [*(x for x in ({**x, "types": [t for t in x["types"] if t != tid]} for x in rows) if x["types"]), line])


def say_access(hub, sid: str, lists: dict, by: str = "rana", approver: str = "amara") -> None:
    """The organization says ``lists`` of the records that the access scheme ``sid`` was for: in the lines of the permission specification
    Standard made from it (``by`` writes them and ``approver`` approves, without the pages), and, where a field is kept in the scheme, or
    Standard is not written, on the scheme itself (#782)."""
    from nova import permission_lines, specifications
    written = permission_lines.written(hub)
    if not written or sid in hub._field_schemes():
        row = hub.propose_access(M(hub, by), ("scheme", sid), lists)
        hub.approve_policy(M(hub, approver), row["kind"], row["key"], row["version"])
    if written:
        said = specifications.says(hub, permission_lines.STANDARD)["lines"]
        assert any(x.get("from") == sid for x in said), f"Standard has no line made from {sid}"
        _said(hub, lambda rows: [{**x, **lists} if x.get("from") == sid else x for x in rows])


class _Whoever:
    def __contains__(self, mid):
        return True


@pytest.fixture
def at_a_page(monkeypatch):
    """Each person a test calls the hub as does it from a page of Nova's, signed in there, as whoever limits a record has to (``acting.is_at_a_page``):
    for a file whose tests set limits by ``Hub.set_limit``. What goes through the web, a tool or a workflow is still told apart there."""
    monkeypatch.setattr(acting._HERE, "ids", _Whoever(), raising=False)


def may_sponsor(hub, *mids) -> None:
    """Put these people in Agent sponsors, the group whoever answers for an agent or a service is in (``nova/groups.py``)."""
    hub.authz.write([("group:agent-sponsor", "member", f"member:{m}") for m in mids])


def private(hub, space, people=(), groups=()):
    """A space (its record, or its reference) that only these people (member ids) and groups may see, with what is kept in it: a limit on
    who may see it (``nova/limits.py``), as whoever edits the space sets on its page. Returns the space as it was given."""
    where = space if isinstance(space, str) else f"{space['resourceType']}/{space['id']}"
    hub.write_limit({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, where, "see", people, groups)
    return space


def private_to(hub, space) -> tuple[list[str], list[str]] | None:
    """The people and the groups who alone may see a space (its record, or its reference); None: whoever may see spaces."""
    on = (hub.db.records.get(space if isinstance(space, str) else f"{space['resourceType']}/{space['id']}").get("limits") or {}).get("see")
    return on and (sorted(on["people"]), sorted(on["groups"]))


def set_access(hub, wid, *, start=None, exits=None, by="rana", approved_by="amara"):
    """Say who may start workflow ``wid`` (``start``: a list of group ids) and who takes each exit (``exits``: an edge id to
    its list of group ids), as the organization does: ``by`` proposes the lists, another policy owner approves them. For a
    workflow a test proposes itself (a workflow of the overlay says its lists in the overlay's ``access``)."""
    lists = {**({"start": list(start)} if start is not None else {}),
             **({"exits": {k: list(v) for k, v in exits.items()}} if exits else {})}
    row = hub.propose_access(M(hub, by), ("workflow", wid), lists)
    return hub.approve_policy(M(hub, approved_by), "access", f"workflow:{wid}", row["version"])


def off_the_list(hub, monkeypatch, types, *who: str, act: str = "view", on: bool = False) -> None:
    """From now on ``who`` (everyone, when nobody is named) may not ``act`` on a record of ``types``, as if their groups were not on that
    list (``on``: may, as if they were). What else they may do stays as it is."""
    from nova import permissions
    by_list = hub._by_list   # (what ``Hub.may``, ``listed`` and ``those`` all ask)

    def asked(member, action, rtype, *more):
        if action == act and rtype in types and (not who or (member or {}).get("id") in who):
            yield permissions.Step(permissions.LIST, on)
        else:
            yield from by_list(member, action, rtype, *more)
    monkeypatch.setattr(hub, "_by_list", asked)


def give_workflow_to(hub, wid, group, *, start=True, **who):
    """``group`` starts workflow ``wid`` (unless ``start`` is False) and takes every exit out of a state that has work for a
    person (what a step's ``role`` once said), as ``set_access`` puts it."""
    exits = {e: [group] for st in hub.workflow(wid)[0].steps if st.kind in ("task", "gate") for e in st.exits}
    if start or exits:
        set_access(hub, wid, start=[group] if start else None, exits=exits, **who)


def remove_module(hub, actor, name, reason=""):
    """Take a module out as the organization does: ``actor`` asks, another active policy owner approves it."""
    hub.uninstall_module(actor, name, reason)
    other = next(m for m in hub.members("person")
                 if m["id"] != actor["id"] and m["status"] == "active" and hub.is_policy_owner(m))
    return hub.approve_module_removal(other, name)


def a_document_space(hub) -> str:
    """The reference (``Space/<id>``) of a space for a controlled document to be kept in: the first open one
    there is (a private space, such as a team's records, is not everyone's), or one made."""
    found = [sp for sp in hub.records.search("Space", limit=None) if not hub.db.records.get(f"Space/{sp['id']}").get("limit")][:1]
    if found:
        return f"Space/{found[0]['id']}"
    made = hub.create_record({"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}, "Space",
                             {**hub.space_defaults("Space"), "name": "Controlled documents"})
    return f"Space/{made['id']}"


def words_file(hub, actor, words: str, title: str = "Document") -> dict:
    """A Word file that says ``words``, added for a controlled document (a document has no body: its words are its file)."""
    from nova import office_write
    return hub.add_file(actor, "Document", office_write.docx(title, [("p", para) for para in words.split("\n\n")]),
                        f"{title}.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def make_doc(hub, actor, data):
    """A controlled document made by ``actor``, kept in the first space there is (``data`` may say where it is
    kept: ``owned_by``, and ``parent`` for a folder). A document is never loose."""
    where = {} if data.get("owned_by") or data.get("parent") else {"owned_by": {"reference": a_document_space(hub)}}
    data = dict(data)
    words = data.pop("words", None)   # what the file says (a document has no body: its words are its file)
    if words is not None and not data.get("file"):
        data["file"] = words_file(hub, actor, str(words), data.get("title") or "Document")
    return hub.create_record(actor, "Document", {**where, **data})


def run_of(hub, workflow_id):
    runs = [r for r in hub.engine.runs() if r["workflow_id"] == workflow_id]
    assert runs, f"no {workflow_id} run"
    return runs[0]


def run_on(hub, ref, workflow_id):
    """The newest run of ``workflow_id`` about the record ``ref``: a move can start several runs on one record (a review
    and the notice to its followers), so the run wanted is picked by its workflow, not by its place in the list."""
    runs = [r for r in hub.engine.runs(record=ref) if r["workflow_id"] == workflow_id]
    assert runs, f"no {workflow_id} run on {ref}"
    return runs[0]


def visit_run(hub):
    """The test data's documented visit (Priya's): the appointment run whose visit has ended and is being written up."""
    runs = [r for r in hub.engine.runs(limit=1000) if r["workflow_id"] == "workshop-appointment-request"
            and r["steps"].get("end", {}).get("state") == "done"]
    assert runs, "no visit being documented"
    return runs[-1]


def claim_run(hub, run):
    """The visit's charge (a ChargeItem the signed visit made) and its workshop-visit-claim run: billing works on it."""
    ref = hub.engine.run(run["id"])["record"]
    kids = [k for k in hub.engine.children_of(ref) if k["ref"].startswith("ChargeItem/")]
    assert kids and kids[-1]["run"], f"no charge for {ref}"
    return kids[-1]["run"]


def notices_told(hub, query, *, who=None, **kw) -> list[dict]:
    """The notices that fit ``query``, each in the words ``who`` (a member's id; ``each``: whoever it is for; else the hub itself) reads it in
    (``nova/notices.py``). A ``title`` in it is asked of those words."""
    from nova.visibility import Viewer
    asked = {k: v for k, v in query.items() if k != "title"}
    found = hub.db.items.find({**asked, "kind": "notice"}, **kw)
    readers = [row["assignee"] if who == "each" else who for row in found]
    viewers = {mid: Viewer(hub, M(hub, mid) if mid else None) for mid in set(readers)}
    rows = [hub.engine.item_told(viewers[mid].me, row, viewer=viewers[mid]) for mid, row in zip(readers, found)]
    title = query.get("title", {"$regex": ""})
    return [r for r in rows if (r["title"] == title if isinstance(title, str) else re.search(title["$regex"], r["title"]))]


def failure_told(hub, who: str, record: str, named: str, words: str) -> str:
    """The notice of a step that failed for ``words``, as ``who`` reads it: of work on ``record`` that names the record ``named``."""
    from nova.engine import UNHANDLED_WORKFLOW, home_run
    run = hub.engine.run(home_run(hub, UNHANDLED_WORKFLOW, started_by="hub", cause=None, record=record, ctx={"made": {"reference": named}}))
    hub.engine._failed(run, hub.workflow_of(run)[0].step("look"), ValueError(words), 1)
    (title,) = {n["title"] for n in notices_told(hub, {"run_id": run["id"]}, who=who)}
    return title


def item_for(hub, run, step_id, status=("open", "claimed")):
    row = hub.db.items.find_one({"run_id": run["id"], "step_id": step_id, "kind": {"$ne": "notice"},
                                 "status": {"$in": list(status)}}, sort="n")
    assert row, f"no open item for {step_id}"
    return row["id"]


def follow_up_run(hub, run):
    """The follow-up (a Task, walked by workshop-customer-follow-up) a reading's review asked for: its run."""
    ref = hub.engine.run(run["id"])["record"]
    tasks = [t for t in hub.records.search("Task", limit=None) if (t.get("focus") or {}).get("reference") == ref]
    assert tasks, f"no follow-up for {ref}"
    (fu,) = hub.engine.runs(record=f"Task/{tasks[-1]['id']}")[:1]
    return fu


_LEFT_OUT = pytest.StashKey()   # how many integration tests this run left out
_CHOICE = pytest.StashKey()     # the tests --changed or --near chooses (uses.Choice)
_SAID = pytest.StashKey()       # what it says of them
_CRITICAL = pytest.StashKey()   # the test files --critical runs


def pytest_configure(config):
    if not config.getoption("--integration", True):
        _stand_in()
    if USES and (config.getoption("-k") or config.getoption("-m") or config.getoption("--critical", False)
                 or any("::" in a or a.endswith(".py") for a in config.args)):
        raise pytest.UsageError("a record is of every test there is: --record goes without the names of files or tests, -k and -m")
    changed, near = config.getoption("--changed", False), config.getoption("--near", False)
    if sum(map(bool, (changed, near, config.getoption("--critical", False)))) > 1:
        raise pytest.UsageError("--critical, --changed and --near each choose what runs: give one of them")
    if changed or near:
        try:
            config.stash[_CHOICE] = uses.choice(config.getoption("--since"), near=near)
        except ValueError as exc:
            raise pytest.UsageError(str(exc)) from None
    if config.getoption("--critical", False):
        try:
            config.stash[_CRITICAL], said = uses.critical(config.getoption("--since"))
        except ValueError as exc:
            raise pytest.UsageError(str(exc)) from None
        config.stash[_SAID] = [said]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    _UNDER_WAY[:] = [item.nodeid]
    try:
        with USES.test(item) if USES else contextlib.nullcontext():
            return (yield)
    finally:
        _UNDER_WAY.clear()


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    if USES is None or not isinstance(collector, pytest.Module):
        return (yield)
    with USES.file(collector.nodeid):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef):
    if USES is None or fixturedef.scope == "function":
        return (yield)
    with USES.making(uses.fixture_key(fixturedef)):   # made for every test of the file, by the first that asks
        return (yield)


def pytest_sessionfinish(session, exitstatus):
    if USES is not None and not session.config.option.collectonly:
        USES.write()
    _progress("end", int(exitstatus))


# NOVA_TEST_PROGRESS names a file this part writes as it goes (scripts/ci-shards.sh), so that a job cut off at its time limit
# still says which tests failed and how far it got (scripts/ci-issue.sh): names and numbers only. Taken out of the
# environment, so that a pytest a test starts writes nothing there.
_PROGRESS = os.environ.pop("NOVA_TEST_PROGRESS", "")


def _progress(*said) -> None:
    if _PROGRESS:
        with open(_PROGRESS, "a", encoding="utf-8") as f:
            print(*said, file=f)


def pytest_collection_finish(session):
    _progress("of", len(session.items))


def pytest_collectreport(report):
    if report.failed:
        _progress("ERROR", report.nodeid)


def pytest_runtest_logstart(nodeid):
    _progress("on", nodeid)


def pytest_runtest_logreport(report):
    if report.failed:
        _progress("FAILED" if report.when == "call" else "ERROR", report.nodeid)


def pytest_runtest_logfinish():
    _progress("ran")


def pytest_terminal_summary(terminalreporter, config):
    for line in config.stash.get(_SAID, ()):
        terminalreporter.write_line(line)
    if (n := config.stash.get(_LEFT_OUT, 0)):
        terminalreporter.write_line(f"{n} integration test{'s' if n > 1 else ''} left out: --integration runs them too")


def pytest_addoption(parser):
    parser.addoption("--integration", action="store_true",
                     help="run the integration tests too (marked `integration`); without it only the unit tests run")
    parser.addoption("--changed", action="store_true",
                     help="run only the tests that use what this branch changed since it left main (tests/uses.py); never decides a merge")
    parser.addoption("--near", action="store_true",
                     help="spot checks: the tests of the changed test files and, for each changed thing, the nearest that use it (tests/uses.py)")
    parser.addoption("--critical", action="store_true",
                     help="run the files of tests/critical.txt and those this branch added or changed: what runs before a merge")
    parser.addoption("--since", metavar="COMMIT", help="with --near, --changed or --critical: what differs from COMMIT instead")
    parser.addoption("--record", action="store_true", help="record which test uses which code, for --near and --changed (or NOVA_TEST_RECORD=1)")


# NOVA_SHARD=i/n runs the i-th of n parts of the tests asked for (scripts/test-parallel.sh and ci-shards.sh run them side by
# side). A part is given whole files, so it loads only those and prepares only the organizations they use; a file with more
# than its share of the tests is cut into runs of neighbouring tests. Which part has what follows from the names and the
# number of tests written in each file alone, so every part works out the same division.
_PIECES: dict = {}   # test file -> (the pieces this part runs, in how many the file is cut), where it is cut


def _times(files: dict, kind: str, measured: dict) -> dict:
    """The weight of each file, in seconds as ``measured`` (``{"unit": {file: seconds}, "integration": {...}}``), in place of the number of its
    tests: a run is as slow as its longest part. A file measured with none of this ``kind`` only has to be loaded; one that nobody measured yet
    counts as so many tests of the usual length."""
    at = {f: os.path.relpath(f, uses.ROOT) for f in files}
    known = {f: float(measured.get(kind, {}).get(at[f], 0.5)) for f in files if any(at[f] in x for x in measured.values())}
    if not known:
        return files
    usual = sum(known.values()) / max(1, sum(files[f] for f in known))
    return {f: known.get(f, n * usual) for f, n in files.items()}


def _measured() -> dict:
    """What NOVA_TEST_TIMES names: a JSON file made of the ``--durations`` of an earlier run. Nothing when it isn't there or doesn't read: the
    tests are counted then, as they always were."""
    try:
        return json.loads(Path(os.environ["NOVA_TEST_TIMES"]).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return {}


def _divide(weights: dict, n: int, tests: dict | None = None) -> list[dict]:
    """``weights`` ({file: number of tests, or seconds}) over ``n`` parts, as even as they get: for each part ``{file: ({piece}, pieces)}``.
    ``tests``: the number of tests in each file, where the weights are seconds: a file is cut into no more pieces than that."""
    share = max(1.0, sum(weights.values()) / n)
    pieces = []
    for f, w in weights.items():
        cut = min(max((tests or weights)[f], 1), -int(-w // share) or 1)
        pieces += [(w / cut, f, k, cut) for k in range(cut)]
    parts, load = [{} for _ in range(n)], [0.0] * n
    for w, f, k, cut in sorted(pieces, key=lambda x: (-x[0], x[1], x[2])):
        at = min(range(n), key=lambda p: (load[p], p))
        load[at] += w
        parts[at].setdefault(f, (set(), cut))[0].add(k)
    return parts


def _files_asked(args) -> dict | None:
    """``{file: number of tests written in it}`` of the files and directories pytest was given; None when it was given
    single tests, which are divided one by one."""
    found = {}
    for a in args:
        p = Path(a).resolve()
        if "::" in a or not p.exists():
            return None
        for f in sorted(p.rglob("test_*.py")) if p.is_dir() else [p]:
            found[str(f)] = len(re.findall(r"^\s*(?:async )?def test_", f.read_text(encoding="utf-8"), re.M))
    return dict(sorted(found.items()))


def _shard() -> tuple[int, int] | None:
    shard = os.environ.get("NOVA_SHARD")
    if not shard:
        return None
    i, n = (int(x) for x in shard.split("/"))
    return i, n


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session):
    shard, choice, critical = _shard(), session.config.stash.get(_CHOICE, None), session.config.stash.get(_CRITICAL, None)
    if not (shard or choice or critical):
        return
    with USES.aside() if USES else contextlib.nullcontext():
        files = _files_asked(session.config.args)
    if not files:
        return
    a_file = next(iter(files))
    if choice:   # only the files with a test to run are loaded, and divided
        files = {str(uses.ROOT / f): n for f, n in choice.of_files({os.path.relpath(f, uses.ROOT): n for f, n in files.items()}).items()}
    if critical:
        files = {f: n for f, n in files.items() if os.path.relpath(f, uses.ROOT) in critical}
    if shard:
        measured = _measured()
        kind = "integration" if session.config.option.markexpr == "integration" else \
            "all" if "all" in measured and session.config.getoption("--integration", False) else "unit"   # both kinds: tests/times.json
        weights = files if choice else _times(files, kind, measured)   # (of a choice only some tests of a file run: they are counted)
        _PIECES.update((files and _divide(weights, shard[1], files)[shard[0]]) or {a_file: (set(), 1)})  # nothing for this part: a file, and none of its tests
        files = _PIECES
    session.config.args = list(files) or [a_file]


def pytest_collection_modifyitems(config, items):
    """The integration tests are left out unless ``--integration`` asks for them; then a part of a run keeps its own."""
    if not config.getoption("--integration", True):
        left = [t for t in items if t.get_closest_marker("integration")]
        if left:
            config.stash[_LEFT_OUT] = len(left)
            config.hook.pytest_deselected(items=left)
            items[:] = [t for t in items if not t.get_closest_marker("integration")]
    if choice := config.stash.get(_CHOICE, None):
        chosen = [t for t in items if choice.takes(t.nodeid)]
        config.stash[_SAID] = choice.said(len(chosen), max(len(items), len(choice.record.tests)))
        config.hook.pytest_deselected(items=[t for t in items if not choice.takes(t.nodeid)])
        items[:] = chosen
    if (critical := config.stash.get(_CRITICAL, None)) is not None:
        other = [t for t in items if os.path.relpath(t.path, uses.ROOT) not in critical]
        config.hook.pytest_deselected(items=other)
        items[:] = [t for t in items if os.path.relpath(t.path, uses.ROOT) in critical]
    if not (shard := _shard()):
        return
    if _PIECES:
        theirs: dict = {}
        for t in items:
            theirs.setdefault(str(t.path), []).append(t)
        keep = [t for f, tests in theirs.items() for k in sorted(_PIECES[f][0])
                for t in tests[k * len(tests) // _PIECES[f][1]:(k + 1) * len(tests) // _PIECES[f][1]]]
    else:
        keep = items[shard[0]::shard[1]]
    kept = set(map(id, keep))
    config.hook.pytest_deselected(items=[t for t in items if id(t) not in kept])
    items[:] = keep


KIT_MODULE = '''[module]
requires_core = "1.0"
id = "kits"
name = "Kits"
version = "1"
summary = "A test module: kits made of kits."

[[schemes]]
id = "kits"
name = "Kits"
description = "Kits and what they are made of."
'''

KIT_TYPE = '''id = "Kit"
key = "KIT"
label = "Kit"
plural = "Kits"
scheme = "kits"
title = "{code}"
summary = "A kit, made of other kits."

[[field]]
name = "code"
required = true

[[field]]
name = "bom"
label = "Made of"
type = "table"

[[field.column]]
name = "part"
label = "Part"
type = "reference"
target = ["Kit"]
rel = "made-of"
required = true
graph = { down = "Bill of materials", up = "Used in" }

[[field.column]]
name = "quantity"
type = "number"
required = true
above = 0

[[field.column]]
name = "note"

[[field.column]]
name = "checked"
type = "datetime"
'''


def kit_module(hub, monkeypatch, tmp_path):
    """A module of our own, installed: Kit, whose table (``bom``) names other kits through a graph column."""
    import shutil
    from nova import pack as packmod
    d = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, d)
    (d / "kits" / "types").mkdir(parents=True)
    (d / "kits" / "module.toml").write_text(KIT_MODULE)
    (d / "kits" / "types" / "Kit.toml").write_text(KIT_TYPE)
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    hub.approve_module_code(M(hub, "amara"), "kits")
    hub.install_module(M(hub, "rana"), "kits")
    # a module names no groups: the organization says who may do what with kits (managers work on them, assistants read)
    say_access(hub, "kits", {"view": ["workshop-manager", "workshop-assistant"], "create": ["workshop-manager"],
                             "edit": ["workshop-manager"], "delete": ["workshop-manager"], "move": ["workshop-manager"]})
    return hub.record_type("Kit")


def kit(hub, code, *rows, by="rana"):
    """A kit, made of (Kit record, quantity) rows."""
    return hub.create_record(M(hub, by), "Kit", {"code": code,
                                                 "bom": [{"part": f"Kit/{k['id']}", "quantity": q} for k, q in rows]})


@pytest.fixture
def field_lists_of_old(monkeypatch):
    """As an organization from before #782 could make them: a proposed type may give a field an access list of its own. For what Nova
    goes on doing with such a field, which it keeps reading (``nova/field_schemes.py``); that none is made now has its own test, which lifts
    this with ``monkeypatch.undo()``: so it is patched with the test's own."""
    from nova.hub import Hub
    monkeypatch.setattr(Hub, "_field_list_problems", lambda self, rt, old: [])


@pytest.fixture
def checks_from_before(monkeypatch):
    """For a test of how a record type's ``check`` is asked, which an organization that has one goes on with: proposing a new one is
    refused (#768)."""
    monkeypatch.setattr(CatalogMixin, "_new_checks", lambda *a: [])
