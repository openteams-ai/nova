"""A view open on a screen asks whether anything may have changed (``nova/web/view_live.py``): the answer, what it costs, and
that it is given only to who may open the view."""
import contextlib
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from nova.web.server import App, make_handler
from yardspace import make

@pytest.fixture
def yard(monkeypatch, tmp_path):
    from test_view_follows_in_browser import shelf
    return shelf(monkeypatch, tmp_path)


@contextlib.contextmanager
def serving(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=True)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    def get(path, who="una", tag=None):
        headers = {"Cookie": f"nova_as={who}"} if who else {}
        if tag:
            headers["If-None-Match"] = tag
        try:
            with urllib.request.build_opener(Stay).open(urllib.request.Request(base + path, headers=headers)) as r:
                return r.status, r.headers, r.read().decode()
        except urllib.error.HTTPError as err:
            return err.code, err.headers, err.read().decode()
    try:
        yield get
    finally:
        httpd.shutdown()
        httpd.server_close()


ASK = "/views/tally/changed"


def marked(get, who="una") -> str:
    status, _, page = get("/views/tally", who)
    assert status == 200
    return re.search(r'data-view-tag="&quot;(\w+)&quot;"', page)[1].join('""')


def digests(get) -> list[str]:
    return re.findall(r'data-w="(\w+)"', get("/views/tally")[2])


def test_the_answer_is_no_until_something_is_written(yard):
    hub, shed = yard
    with serving(hub) as get:
        tag, before = marked(get), digests(get)
        # neither asking nor opening the page is a change, and what is drawn again is the same
        assert get(ASK, tag=tag)[0] == 304 and get("/records/Errand")[0] == 200 and get(ASK, tag=tag)[0] == 304
        assert digests(get) == before and len(before) == 3
        hub.track.append(hub.member("una"), "record.viewed", "Errand/anything")   # somebody reading is no change
        assert get(ASK, tag=tag)[0] == 304
        make(hub, "Errand", "Sweep", shed, "una", size="small")
        status, headers, body = get(ASK, tag=tag)
        assert (status, body) == (200, "") and headers["ETag"] != tag
        assert get(ASK, tag=headers["ETag"])[0] == 304
        assert all(a != b for a, b in zip(digests(get), before))


def test_somebody_without_the_view_or_signed_out_gets_the_ordinary_answer(yard):
    hub, shed = yard
    with serving(hub) as get:
        tag = marked(get)
        assert get("/views/nothing/changed", tag=tag)[0] == get("/views/nothing")[0] == 404
        assert get(ASK, who=None, tag=tag)[0] == get("/views/tally", who=None)[0] != 304
        hub.delete_record(hub.member("una"), "View/tally", "not wanted")
        assert get(ASK, tag=tag)[0] == 404


def test_the_question_reads_a_few_things_however_many_records_there_are(yard):
    hub, shed = yard
    una, coll = hub.member("una"), type(hub.db.events)
    with serving(hub) as get:
        def reads() -> list[str]:
            make(hub, "Errand", "One more", shed, "una", size="small")
            tag = marked(get)
            make(hub, "Errand", "And one", shed, "una", size="large")
            read = []
            with pytest.MonkeyPatch.context() as mp:
                for name in ("find", "find_one", "get", "get_many", "count", "distinct"):
                    was = getattr(coll, name)
                    mp.setattr(coll, name, lambda self, *a, _was=was, _n=name, **k: (read.append(f"{self.name}.{_n}"), _was(self, *a, **k))[1])
                assert get(ASK, tag=tag)[0] == 200
                changed = len(read)
                assert get(ASK, tag=get(ASK, tag=tag)[1]["ETag"])[0] == 304
            return [changed, len(read), sorted(read)]
        few = reads()
        for n in range(30):
            make(hub, "Errand", f"Errand {n}", shed, "una", size="small")
        many = reads()
    print(few)
    assert few[:2] == many[:2] and few[0] <= 12, (few, many)


def test_a_write_to_a_record_the_reader_may_not_see_answers_as_any_write_and_draws_nothing_of_it(yard):
    hub, _ = yard
    vault = next(f"Basin/{r['id']}" for r in hub.records.search("Basin", limit=None) if r.get("name") == "Vault")  # finn's alone
    with serving(hub) as get:
        def drawn():
            return re.findall(r'data-w="(\w+)"', get("/views/tally")[2])
        tag, before = marked(get), drawn()
        make(hub, "Errand", "Quiet one", vault, "finn", size="small")
        status, headers, body = get(ASK, tag=tag)
        assert (status, body) == (200, "")   # the same as for any write: no record, type or number of them is in it
        assert headers["ETag"] not in (tag, marked(get, "finn"))   # sealed for each reader
        assert drawn() == before
