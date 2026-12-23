"""A model off the premises is given no file unless the organization's pack says so (``"files": true`` in its
``[[models.hosted]]`` entry, for the agents it lists on the models it lists). Invented organization and documents; the
models are not called."""
import pytest

from conftest import item_for, make_doc
from nova import models, remarks, sources
from nova.hub import Denied
from nova.mentions import Mentions
from nova.pack import _models, hosted_for
from pdfs import make_pdf
from station import release, run_of
from test_step_sources import DOC, desk, library  # noqa: F401 - the fixture

OPUS, SONNET = "anthropic/claude-opus-5-5", "anthropic/claude-sonnet-5-5"
ENTRY = {"provider": "Anthropic", "region": "outside Canada", "models": [OPUS], "agents": ["bot"]}


def hosted(h, monkeypatch, *entries, model=OPUS):
    """The pack lists ``entries`` and the desk's digest agent is on ``model``."""
    monkeypatch.setattr(h.pack, "models", _models({"hosted": list(entries)}, "pack.json") if entries else {})
    h.db.members.set("bot", {"profile": {"model": model, "max_risk": "low", "skills": ["digest"]}})
    return h.member("bot")


def handbook(h):
    """A released document whose text is its PDF (about vacation days); returns (ref, the file's blob)."""
    pdf = make_pdf([["Vacation", "Every full-time employee gets twenty days of paid vacation a year."]])
    att = h.add_file(h.member("lena"), "Document", pdf, "Handbook.pdf", "application/pdf")
    rec = make_doc(h, h.member("lena"), {"title": "Employee handbook", "file": att})
    ref = f"Document/{rec['id']}"
    release(h, ref, "lena", "omar")
    return ref, att["blob"]


def step(h, bot):
    q = h.create_record(h.member("lena"), "Question", {"title": "Vacation?", "stage": "reading"})
    run = run_of(h, f"Question/{q['id']}", "docdesk-digest", status="running")
    item = item_for(h, run, "read")
    h.engine.claim(bot, item)
    return item


def test_the_default_keeps_files_from_a_model_off_the_premises_and_the_search_says_so(desk, monkeypatch):
    h = desk
    bot = hosted(h, monkeypatch, ENTRY)
    refs = library(h, "lena", "omar")
    ref, blob = handbook(h)
    note = make_doc(h, h.member("lena"), {"title": "Lidar note", "words": "Nothing here.",   # words in a field, not in a file
                                          "change_summary": "The Phase I toolkit for sensor fusion lidar."})
    release(h, f"Document/{note['id']}", "lena", "omar")
    assert h.answers_off_premises(bot) and h.kept_from_files(bot) and not h.files_allowed("bot", OPUS)
    with pytest.raises(Denied, match="has not let it read files"):
        h.read_file(bot, ref, blob)
    assert not h.may_read_file(bot, ref, blob) and h.may_read_file(bot, ref, blob, but_model=True)
    item = step(h, bot)
    got = h.engine.sources(bot, item, "sources_search", {"query": "paid vacation twenty days"})
    assert "4 file(s) among these sources are not shown to you: your model runs off the premises and the organization " \
           "has not let it read files. Their records' other fields are shown." in got["body"]
    assert "twenty days" not in got["body"] and "Handbook" not in got["body"]  # a count, never a name or a word
    ev = [e for e in h.db.events.find({"actor": "bot"}, sort="seq") if e["action"] == "agent.sources"][-1]
    assert ev["data"]["files_withheld"] == 4   # the handbook's PDF and the Word files of the note and the two released library documents
    # the records' other text still comes, with the same note
    got = h.engine.sources(bot, item, "sources_search", {"query": "sensor fusion toolkit lidar"})
    assert "Phase I toolkit" in got["body"] and h.key_of(f"Document/{note['id']}") in got["body"] and "4 file(s)" in got["body"]
    # reading the file by its key says why, and gives nothing of it
    key = f"{ref}#file:{blob[:16]}"
    said = h.engine.sources(bot, item, "sources_read", {"ref": key, "part": 0})
    assert not said["error"] and "not shown to you" in said["body"] and "twenty" not in said["body"]


def test_with_files_true_the_listed_agent_on_the_listed_model_reads_the_file(desk, monkeypatch):
    h = desk
    bot = hosted(h, monkeypatch, {**ENTRY, "files": True})
    ref, blob = handbook(h)
    assert h.answers_off_premises(bot) and not h.kept_from_files(bot) and h.files_allowed("bot", OPUS)
    data, meta = h.read_file(bot, ref, blob)
    assert data.startswith(b"%PDF") and meta["name"] == "Handbook.pdf"
    item = step(h, bot)
    got = h.engine.sources(bot, item, "sources_search", {"query": "paid vacation twenty days"})
    assert "twenty days" in got["body"] and "not shown to you" not in got["body"]
    assert "for sources_read: ref" in got["body"]   # a step's own tool keeps its name
    hit = next(x for x in sources.search_specs(h, h.member("lena"), [sources.parse_source(DOC)], "paid vacation twenty days",
                                                also=bot)["hits"])
    said = h.engine.sources(bot, item, "sources_read", {"ref": hit["doc"], "part": hit["n"]})
    assert not said["error"] and "twenty days" in said["body"]
    # a mention gives it the file's words too, and a field filled from a file is not hidden from it
    assert Mentions(h).file_text(bot, ref, "file", "Handbook.pdf")["available"]
    # the allowance widens nothing: an agent with no grant to read documents is refused the file all the same
    h.set_roles(h.member("lena"), "bot", [])
    bare = h.member("bot")
    assert not h.kept_from_files(bare) and not h.may_read_file(bare, ref, blob)
    with pytest.raises(Denied):
        h.read_file(bare, ref, blob)


def test_the_same_agent_on_another_hosted_model_or_unlisted_is_kept_from_files_again(desk, monkeypatch):
    h = desk
    two = {**ENTRY, "models": [SONNET], "agents": ["bot"]}
    bot = hosted(h, monkeypatch, {**ENTRY, "files": True}, two, model=SONNET)  # listed, but its entry says no files
    ref, blob = handbook(h)
    assert h.kept_from_files(bot)
    with pytest.raises(Denied, match="has not let it read files"):
        h.read_file(bot, ref, blob)
    assert "1 file(s)" in h.engine.sources(bot, step(h, bot), "sources_search", {"query": "paid vacation twenty days"})["body"]
    # a model the pack does not list at all, and an agent the entry does not list
    assert h.kept_from_files(hosted(h, monkeypatch, {**ENTRY, "files": True}, model="anthropic/claude-haiku-4-5"))
    assert h.kept_from_files(hosted(h, monkeypatch, {**ENTRY, "agents": ["someone-else"], "files": True}))
    # back on the listed model the files are given; a model on the premises is never kept from them
    assert not h.kept_from_files(hosted(h, monkeypatch, {**ENTRY, "files": True}))
    assert not h.kept_from_files(hosted(h, monkeypatch, model="standin"))
    # an organization's own listing (a second policy owner's approval of a profile) never carries files
    hosted(h, monkeypatch, {**ENTRY, "models": ["anthropic/claude-other-5"]})
    h.db.hosted_listings.insert({"_id": "bot|" + OPUS, "agent_id": "bot", "spec": OPUS, "provider": "Anthropic",
                                 "region": "us", "version": 1, "author": "lena", "approved_by": "omar", "approved_at": "x"})
    assert OPUS in h.hosted_models("bot") and h.kept_from_files(h.member("bot") | {"profile": {"model": OPUS}})
    # ... nor takes away what the pack's entry says, when both list the model
    monkeypatch.setattr(h.pack, "models", _models({"hosted": [{**ENTRY, "files": True}]}, "pack.json"))
    assert h.hosted_models("bot")[OPUS]["files"] is True and not h.kept_from_files(h.member("bot") | {"profile": {"model": OPUS}})


def test_two_agents_on_one_model_have_files_each_by_its_own_entry_wherever_it_is_asked(desk, monkeypatch):
    """One entry lets the writer be given files, another lists the same model for the desk's agent and says none: in either order
    nothing of the first reaches the second, at use, in what is offered, after an approval here, or in the overlay's own words."""
    h = desk
    ref, blob = handbook(h)
    h.db.members.insert({**h.db.members.get("bot"), "_id": "writer", "id": "writer", "name": "Writer agent"})
    h.authz.write([(r["object"], r["relation"], "member:writer") for r in h.db.tuples.find({"subject": "member:bot"})])
    theirs, mine = {**ENTRY, "agents": ["writer"], "files": True}, ENTRY
    for entries in ((theirs, mine), (mine, theirs)):
        bot = hosted(h, monkeypatch, *entries)
        h.db.members.set("writer", {"profile": {"model": OPUS, "max_risk": "low", "skills": ["digest"]}})
        writer = h.member("writer")
        assert h.files_allowed("writer", OPUS) and not h.files_allowed("bot", OPUS)
        assert h.kept_from_files(bot) and not h.kept_from_files(writer)
        assert h.read_file(writer, ref, blob)[0].startswith(b"%PDF")
        with pytest.raises(Denied, match="has not let it read files"):
            h.read_file(bot, ref, blob)
        gw = models.ModelGateway(h, allow_external=True)
        assert gw.files_allowed(writer, OPUS) and not gw.files_allowed(bot, OPUS)
        assert "files" not in h.pack_listed("bot", OPUS) and h.pack_listed("writer", OPUS)["files"] is True
        h.db.set_setting(h.HOSTED_STOPPED, [f"writer|{OPUS}"])      # the organization stops one of them: the other is as it was
        assert OPUS not in h.hosted_models("writer") and h.hosted_models("bot")[OPUS] == {"provider": "Anthropic", "region": "outside Canada"}
        h.db.set_setting(h.HOSTED_STOPPED, [])
    # a listing a second policy owner approved for one says nothing of the other
    h.db.hosted_listings.insert({"_id": "bot|" + OPUS, "agent_id": "bot", "spec": OPUS, "provider": "Anthropic", "region": "us",
                                 "files": False, "version": 1, "author": "lena", "approved_by": "omar", "approved_at": "x"})
    assert h.files_allowed("writer", OPUS) and not h.files_allowed("bot", OPUS)


def test_a_pack_says_files_true_or_nothing_and_a_remark_beside_it_works():
    for bad in (False, "yes", 1, None, "true", [True]):
        with pytest.raises(ValueError, match="files is true"):
            _models({"hosted": [{**ENTRY, "files": bad}]}, "pack.json")
    got = _models({"hosted": [{**ENTRY, "files": True}, {**ENTRY, "models": [SONNET]}]}, "pack.json")
    assert got["hosted"][0]["files"] is True and "files" not in got["hosted"][1]
    assert hosted_for(got, "bot") == {OPUS: {"provider": "Anthropic", "region": "outside Canada", "files": True},
                                      SONNET: {"provider": "Anthropic", "region": "outside Canada"}}
    text = ('{"models": {"hosted": [{"remark": "owner decision", "provider": "Anthropic", "region": "outside Canada", '
            f'"models": ["{OPUS}"], "agents": ["bot"], "files": true}}]}}}}')
    assert _models(remarks.loads(text)["models"], "pack.json")["hosted"][0]["files"] is True


def test_the_gateway_gives_the_words_of_a_file_only_to_an_agent_the_pack_lets():
    seen = {}

    class Hosted:
        external, takes = True, models.PICTURE_TYPES

        def __call__(self, model, system, prompt, schema, ctx, pictures=(), thinking=None):
            seen.update(prompt=prompt, ctx=ctx)
            return {"answer": {}, "escalate": True, "reason": "looked", "served_by": model, "usage": {}}

    gw = models.ModelGateway(None, allow_external=True)
    gw.backends["anthropic"] = Hosted()
    slip = {"ref": "Document/1", "field": "file", "blob": "b1", "name": "t.pdf", "contentType": "application/pdf",
            "size": 9, "text": "Box 14 Employment income 61,250.00"}
    ctx = {"run": {"title": "Draft"}, "step": {"id": "draft", "title": "Draft", "kind": "task", "risk": "low"},
           "fields": [], "schema": {"type": "object", "properties": {}}, "context": {"file:file": slip}}

    def agent(files):
        return {"id": "bot", "name": "Bot", "profile": {"model": OPUS}, "hosted_models": {
            OPUS: {"provider": "Anthropic", "region": "outside Canada", **({"files": True} if files else {})}}}
    gw.answer(agent(False), ctx)
    assert "61,250.00" not in seen["prompt"] and seen["ctx"]["context"]["file:file"]["withheld"] == models.WITHHELD
    assert "has not let it read files" in models.WITHHELD
    gw.answer(agent(True), ctx)
    assert "61,250.00" in seen["prompt"] and gw.files_allowed(agent(True), OPUS) and not gw.files_allowed(agent(False), OPUS)
