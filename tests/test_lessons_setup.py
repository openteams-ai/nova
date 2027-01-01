"""The part of Learn Nova that shows how Nova is set up (#789): where a lesson stands, whose it is, and that one whose pages are not
recorded yet (a draft) is on no page."""
import html
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

import test_lessons   # (it puts the recorder's folder on the path)
import setup as world

from nova import learn
from nova.hub import Hub
from nova.web.server import App

PEOPLE = ("david", "sarah", "emily", "michael")
RIGHT = {"title": "T", "summary": "S", "minutes": 1, "as": "david", "step": [{"say": "Read", "do": "read"}]}


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")


@pytest.fixture
def centre():
    """The invented community centre with what all the lessons before the last one and the last one make."""
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "all")
    return hub


def written(folder, name: str, **says) -> None:
    """A lesson in ``folder``, with pages unless it is a draft."""
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps({**RIGHT, "title": name.replace("-", " ").title(), **says}))
    if not says.get("draft"):
        (folder / "pages").mkdir(exist_ok=True)
        (folder / "pages" / f"{name}.json").write_text("{}")


def in_step(step: str) -> dict:
    return {"part": {"of": "setup", "step": step}}


@pytest.fixture
def few(tmp_path, monkeypatch):
    """Lessons of a part in place of the core's: one for everyone, one a policy owner's, one for whoever may make a space, a draft and one of no
    part."""
    written(tmp_path, "over", **in_step("overview"))
    written(tmp_path, "a-type", order=20, **in_step("config"), **{"for": {"power": "policy_owner"}}, real="/define/types/new")
    written(tmp_path, "a-space", order=10, **in_step("spaces"), **{"for": {"create": "Space"}}, real="/records/Space/new")
    written(tmp_path, "not-yet", order=30, draft=True, **in_step("config"))
    written(tmp_path, "of-no-part")
    monkeypatch.setattr(learn, "HERE", tmp_path)
    return tmp_path


def seen(hub, who: str, path: str, status: int = 200) -> str:
    code, _, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    assert code == status, (path, code)
    return body.decode().partition("<main")[2]


def links(page: str) -> list[str]:
    return [x for x in re.findall(r'href="/learn/([\w.-]+)"', page) if x not in learn.PARTS]


# ------------------------------------------------------------------------------------------------ how one is written
@pytest.mark.parametrize("change, said", [
    ({"part": {"of": "setup"}}, "part is"),
    ({"part": {"of": "setup", "step": "later"}}, "part is"),
    ({"part": {"of": "boats", "step": "config"}}, "part is"),
    ({"for": {"power": "member_admin"}}, "for is"),
    ({"real": "define/types/new"}, "real is"),
    ({"real": "//example.org/x"}, "real is"),
    ({"draft": "yes"}, "draft is"),
    ({"step": [{"say": "Press", "do": "press", "at": {"link": "Jobs"}, "over": True}]}, "over goes with type"),
    ({"step": [{"say": "Write", "do": "type", "at": {"field": "Name"}, "text": "Jobs", "over": "yes"}]}, "over goes with type"),
])
def test_a_part_a_page_and_a_draft_written_wrong_say_what_is_wrong(change, said):
    assert learn.problems({**RIGHT, **in_step("result"), "real": "/start", "draft": True, "for": {"power": "policy_owner"}}) == []
    assert any(said in p for p in learn.problems({**RIGHT, **change})), learn.problems({**RIGHT, **change})


def test_a_step_may_write_over_what_a_field_holds():
    step = {"say": "Write", "do": "type", "at": {"field": "Name"}, "text": "Jobs", "over": True}
    assert learn.problems({**RIGHT, "step": [step, *RIGHT["step"]]}) == []


def test_a_walk_keeps_a_form_sent_again_and_drops_the_page_a_redirect_leads_to():
    def asked(method: str, path: str, page: bool = True) -> dict:
        return {"method": method, "path": path, "page": page}
    sent = [asked("GET", "/new"), asked("POST", "/build"), asked("POST", "/build"), asked("GET", "/made"), asked("GET", "/x", page=False)]
    assert test_lessons.record.without_redirects(sent) == [sent[0], sent[1], sent[2], sent[4]]
    later = [{**asked("POST", "/approve"), "step": 7}, {**asked("GET", "/setup"), "step": 9}]   # the next page a person opens is no redirect
    assert test_lessons.record.without_redirects(later) == later


# ------------------------------------------------------------------------------------------------ a draft
def test_a_draft_is_on_no_page(centre, few):
    assert "not-yet" not in [x.id for x in learn.lessons(centre)]
    for path in ("/", "/learn"):
        assert "not-yet" not in links(seen(centre, "david", path))
    seen(centre, "david", "/learn/not-yet", 404)


# ------------------------------------------------------------------------------------------------ the list
def test_the_part_comes_first_for_whoever_may_set_things_up(centre, few):
    page = seen(centre, "david", "/learn")
    assert links(page) == ["over", "a-type", "a-space", "of-no-part"]
    assert page.index("Set up Nova") < page.index("Using Nova") < page.index('href="/learn/of-no-part"') and "<h2>More</h2>" not in page
    assert re.findall(r'<h3 class="flow-head">(\w+)</h3>', page) == ["Config", "Specification", "Spaces", "Execution", "Result"]


def test_the_part_is_under_more_for_everyone_else_with_every_lesson_in_it(centre, few):
    page = seen(centre, "emily", "/learn")
    assert page.index('href="/learn/of-no-part"') < page.index("<h2>More</h2>") < page.index("Set up Nova") and "Using Nova" not in page
    assert links(page) == ["of-no-part", "over", "a-type", "a-space"]


def test_your_work_offers_the_part_after_the_rest_to_whoever_it_is_theirs_and_to_nobody_else(centre, few):
    for who in ("david", "emily"):
        assert learn.offered(centre, centre.member(who)).id == "of-no-part"
        learn.finish(centre, centre.member(who), "of-no-part")
    assert learn.offered(centre, centre.member("david")).id == "over"
    assert learn.offered(centre, centre.member("emily")) is None


def test_what_a_person_finished_is_marked_in_the_part(centre, few):
    learn.finish(centre, centre.member("david"), "a-type")
    assert re.search(r'href="/learn/a-type">A Type</a> <span class="loz done">Finished</span></li>', seen(centre, "david", "/learn"))
    assert "Finished</span>" not in seen(centre, "sarah", "/learn")


def test_a_modules_lesson_stands_in_the_step_it_names(tmp_path):
    written(tmp_path / "core", "mine", **in_step("result"))
    written(tmp_path / "boats", "sail", **in_step("config"))
    both = learn.in_folder(tmp_path / "core") + learn.in_folder(tmp_path / "boats", "boats")
    assert [x.id for x in learn.of_part(both, "setup")] == ["boats.sail", "mine"]


@pytest.mark.parametrize("who, theirs", [("david", True), ("sarah", True), ("emily", False), ("michael", False)])
def test_a_policy_owners_lesson_is_theirs(centre, few, who, theirs):
    assert learn.may(centre, centre.member(who), learn.lesson(centre, "a-type")) is theirs


# ------------------------------------------------------------------------------------------------ the picture
@pytest.mark.parametrize("who", PEOPLE)
def test_the_picture_has_the_five_steps_each_with_its_sentence_and_lessons(centre, few, who):
    page = seen(centre, who, "/learn/setup")
    over, *steps = learn.PARTS["setup"].steps
    columns = re.findall(r'<section class="flow-col" id="setup-(\w+)".*?</section>', page, re.S)
    assert columns == [x.id for x in steps]
    assert all(f"<p>{x.say.replace(chr(39), '&#x27;')}</p>" in page for x in steps)
    assert links(page) == ["over", "a-type", "a-space"]
    assert 'href="/learn/setup"' in seen(centre, who, "/learn")


def test_the_picture_is_there_before_any_lesson_is_recorded(centre, tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "HERE", tmp_path)
    assert links(seen(centre, "emily", "/learn/setup")) == [] and "Set up Nova" not in seen(centre, "emily", "/learn")


# ------------------------------------------------------------------------------------------------ the end of a lesson
def end_of(hub, who: str, lid: str, monkeypatch) -> list[tuple]:
    """What a lesson offers when it is over: each link's address and words."""
    monkeypatch.setattr(learn, "to_play", lambda it: {"id": it.id, "pages": [], "steps": []})
    code, _, body = App(hub, dev=True).handle("GET", f"/learn/{lid}", {"cookie": f"nova_as={who}"}, b"")
    assert code == 200
    after = re.search(r'<span id="lesson-after" hidden>(.*?)<button', body.decode(), re.S)[1]
    return re.findall(r'href="([^"]*)">([^<]*)</a>', after)


def test_a_lesson_of_a_part_leads_to_the_next_and_to_the_real_page(centre, few, monkeypatch):
    assert end_of(centre, "david", "over", monkeypatch) == [("/learn/a-type", "Next: A Type"), ("/learn", "More lessons")]
    assert end_of(centre, "david", "a-type", monkeypatch) == [
        ("/learn/a-space", "Next: A Space"), ("/define/types/new", "Do it for real"), ("/learn", "More lessons")]
    assert end_of(centre, "david", "a-space", monkeypatch) == [("/records/Space/new", "Do it for real"), ("/learn", "More lessons")]
    assert end_of(centre, "david", "of-no-part", monkeypatch) == [("/learn", "More lessons")]


@pytest.mark.parametrize("who", ["emily", "michael"])
def test_the_real_page_is_offered_to_nobody_it_is_not_theirs_to_use(centre, few, monkeypatch, who):
    for lid in ("a-type", "a-space"):
        assert "Do it for real" not in [words for _, words in end_of(centre, who, lid, monkeypatch)]


def every_real() -> list:
    return [x for x in test_lessons.record.every() if x.real]


def test_every_real_page_is_one_nova_has(centre):
    app = App(centre, dev=True)
    for x in every_real():
        assert any(method == "GET" and rx.match(x.real) for method, rx, *_ in app.routes), (x.id, x.real)
    assert not any(method == "GET" and rx.match("/define/nothing/new") for method, rx, *_ in app.routes)


@pytest.mark.parametrize("who", PEOPLE)
def test_whoever_is_offered_a_real_page_can_open_it(centre, who):
    app = App(centre, dev=True)
    for x in every_real():
        if learn.may(centre, centre.member(who), x):
            code, _, _ = app.handle("GET", x.real, {"cookie": f"nova_as={who}"}, b"")
            assert code in (200, 303), (x.id, who, code)


# ------------------------------------------------------------------------------------------------ the organization each lesson starts with
def holds(hub) -> dict:
    """What there is in the invented community centre."""
    def records(kind: str) -> list[str]:
        return sorted(r.get("name") or r.get("what") for r in hub.search_records(hub.member("david"), kind)
                      if r.get("id") != "standard") if hub.record_type(kind) and hub.may_read(hub.member("david"), kind) else []

    def versions(kind: str, did: str) -> list[str]:
        table, key = hub.KINDS[kind]
        return [v["status"] for v in sorted(hub.db[table].find({key: did}), key=lambda v: v["version"])]
    return {"type": versions("type", "Repair"), "workflow": versions("workflow", "repair"), "screen": versions("screen", "report-a-repair"),
            "holds": records("RecordSpecification"), "follows": records("WorkflowSpecification"), "shows": records("ScreenSpecification"),
            "may": records("PermissionSpecification"), "together": records("SpaceSpecification"), "space": records("Space"),
            "repairs": records("Repair"), "view": bool(hub.definition_versions("view", "repairs"))}


NOTHING = {"type": [], "workflow": [], "screen": [], "holds": [], "follows": [], "shows": [], "may": [], "together": [], "space": [], "repairs": [],
           "view": False}
TYPED = {**NOTHING, "type": ["active"]}
FLOWED = {**TYPED, "workflow": ["active"]}
SCREENED = {**FLOWED, "screen": ["active"]}
HELD = {**SCREENED, "holds": ["Repairs"]}
FOLLOWING = {**HELD, "follows": ["Repairs"]}
SHOWN = {**FOLLOWING, "shows": ["Repairs"]}
TOGETHER = {**SHOWN, "may": ["Repairs"], "together": ["Repairs"]}
SPACED = {**TOGETHER, "space": ["Repairs"], "repairs": ["The back door does not close"]}
CLOCKED = {**SPACED, "workflow": ["retired", "active"]}
STARTS = {"how-nova-fits": NOTHING, "make-groups-and-people": NOTHING, "make-a-record-type": NOTHING, "make-a-workflow": TYPED, "make-a-screen": FLOWED,
          "approve-a-change": {**FLOWED, "screen": ["proposed"]}, "say-what-a-space-holds": SCREENED, "say-how-it-works": HELD,
          "say-what-people-fill-in": FOLLOWING, "say-who-may": SHOWN, "put-them-together": {**SHOWN, "may": ["Repairs"]}, "make-a-space": TOGETHER,
          "start-the-work": SPACED,
          "make-a-dashboard": CLOCKED, "all": {**CLOCKED, "view": True}}


def test_there_is_a_start_for_each_lesson():
    assert [name for name, _ in world.STAGES] == [x for x in STARTS if x != "all"]


@pytest.mark.parametrize("lid", STARTS)
def test_each_lesson_starts_with_what_the_ones_before_it_made(lid):
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, lid)
    # the caretakers and their group are there once the lesson that makes them has been taken
    there = lid not in ("how-nova-fits", "make-groups-and-people")
    assert [m["id"] for m in hub.members("person") if "caretakers" in m["roles"]] == (["michael"] if there else [])
    assert any(r["id"] == "caretakers" for r in hub.roles()) is there
    assert holds(hub) == STARTS[lid]


def test_whoever_writes_the_workflow_is_offered_repairs_by_then():
    hub = Hub(None, pack=str(world.PACK))
    world.build(hub, "make-a-workflow")
    assert hub.may_name_type(hub.member(world.WRITER), "Repair")   # the workflow editor offers it, though nobody may open repairs


def test_the_safety_check_is_made_on_monday(centre):
    """The clock of the workflow makes one Repair in the space that uses it, once for its slot."""
    before = holds(centre)["repairs"]
    monday = datetime(2030, 10, 7, 12, 5, tzinfo=timezone.utc)   # 8:05 at the centre
    centre.engine.tick(monday - timedelta(days=1))   # (the clock sees the space, and starts with the next Monday)
    centre.engine.tick(monday)
    centre.engine.tick(monday)
    assert holds(centre)["repairs"] == sorted([*before, world.SAFETY_CHECK])


# ------------------------------------------------------------------------------------------------ the words
def setting_up() -> list[learn.Lesson]:
    """The core's lessons of the part, recorded or not, in their order."""
    return learn.of_part(learn.in_folder(learn.HERE, drafts=True), "setup")


def test_there_is_a_lesson_for_each_start_in_the_steps_of_the_part():
    assert [x.id for x in setting_up()] == [name for name, _ in world.STAGES]
    assert [x.part[1] for x in setting_up()] == ["overview", "config", "config", "config", "config", "config", "specification", "specification",
                                                  "specification", "specification", "specification", "spaces", "execution", "result"]
    assert all(x.minutes <= 4 for x in setting_up())


def test_a_coordinator_is_offered_them_all_and_others_the_picture(centre):
    def theirs(who):
        return [x.id for x in setting_up() if learn.may(centre, centre.member(who), x)]
    for who in ("david", "sarah"):
        assert theirs(who) == [x.id for x in setting_up()]
    for who in ("emily", "michael"):
        assert theirs(who) == ["how-nova-fits"]


def test_the_lessons_do_not_say_that_anything_is_easy():
    said = " ".join(s["say"] for x in setting_up() for s in x.steps).lower()
    assert not re.search(r"\b(simply|just|easy|easily)\b", said)


def test_the_pull_back_the_lessons_make_opens_from_the_repairs_page(centre):
    """A checked repair offers "Not fixed yet…", and what it opens moves it back: the type has no states of its own, the workflow has."""
    repair = next(r for r in centre.search_records(centre.member("david"), "Repair", limit=None) if r["what"] != world.SAFETY_CHECK)
    ref = f"Repair/{repair['id']}"
    michael = centre.member("michael")
    for _ in ("take", "repair"):   # the caretaker takes it, then repairs it
        item = next(i for i in centre.engine.inbox(michael) if i.get("record") == ref)
        centre.engine.complete(michael, item["id"], {}, assign={"repair/repair": "michael"})
    assert centre.records.read("Repair", repair["id"])["status"].endswith("checked")
    page = seen(centre, "sarah", f"/records/{ref}/move?to=fixing")
    assert "Not fixed yet" in page and f'action="/records/{ref}/move"' in page, page[:600]


def test_each_lesson_of_the_part_ends_with_the_next_one_and_its_real_page(centre, monkeypatch):
    """The shipped lessons, as a coordinator takes them: the next one after each but the last, and "Do it for real" after each
    but the overview, which has no one page."""
    those = learn.of_part(learn.lessons(centre), "setup")
    assert [x.id for x in those[:2]] == ["how-nova-fits", "make-groups-and-people"] and len(those) == 14   # the overview, then thirteen
    for i, lesson in enumerate(those):
        want = [(f"/learn/{those[i + 1].id}", f"Next: {html.escape(those[i + 1].title)}")] if i + 1 < len(those) else []
        want += [(lesson.real, "Do it for real")] if lesson.id != "how-nova-fits" else []
        assert end_of(centre, "david", lesson.id, monkeypatch) == want + [("/learn", "More lessons")], lesson.id
