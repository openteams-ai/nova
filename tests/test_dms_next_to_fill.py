"""A long package filled a chunk at a time (dms 53): ``next_to_fill`` (the next draft document's first fields that are empty or
still show the template's guidance, with the words around each), ``package_digest`` (what the package holds so far), ``mark`` as a
set of tags, the provider ``dms-next-to-fill``, ``next`` in ``dms.package-fields``, and ``fields`` on ``dms.make-package``. Every
file is a few invented bytes built in code."""
import re

import pytest

from conftest import M
from dmstree import doc, package, read, ref, space
from test_dms_make_package import make, work  # noqa: F401 - work is a fixture
from test_dms_required_fields import BID_DEFINITIONS, MARK, dlib, dms, docs_of, file_of, fill, made  # noqa: F401 - dms is a fixture
from test_dms_templates import docx, document_xml, para, sdt


def pf(h):
    return dlib(h).package_fields


def run_on(pkg: str) -> dict:
    return {"id": "run-chunk", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}


def states(h, r: str) -> dict:
    return {f["key"]: f["state"] for f in pf(h).document_fields(h, read(h, r))}


def fillm(h, pkg: str, values: dict, mark):
    """Fill the package as the lib does, ``mark`` being a set of tags (the action's own ``mark`` is a boolean)."""
    run = run_on(pkg)
    return pf(h).fill_package(h, h.engine.automation_actor(run), pkg, values, mark=mark, run_id=run["id"], said="Filled by a model")


def long_package(h, n: int = 40, extra: bool = True) -> tuple[str, str]:
    """A package "Long pack" holding "Long form" (``n`` Word fields f01..., each after a question) and, with ``extra``, a short
    "Short form" of two: ``(package ref, the long form's ref)``."""
    pkg = package(h, "Long pack", space(h, "Work"))
    rows = []
    for i in range(1, n + 1):
        rows += [para(f"Question {i:02d}"), para(sdt(i, f"f{i:02d}", f"Field {i:02d}"))]
    long = doc(h, "sam", "Long form", pkg, ("Long.docx", docx(*rows)))
    if extra:
        doc(h, "sam", "Short form", pkg, ("Short.docx", docx(para("Name: ", sdt(1, "name", "Name")), para("Role: ", sdt(2, "role", "Role")))))
    return ref(pkg), ref(long)


def test_the_first_draft_document_with_a_field_left_gives_its_fields_with_the_words_around_each_and_the_counts_of_the_package(dms):
    h = dms
    pkg = made(h)
    cover, costs = docs_of(h, pkg)["Cover letter"][0], docs_of(h, pkg)["Costs"][0]
    order = [r for r, _ in pf(h).package_documents(h, pkg)]
    first, second = (cover, costs) if order.index(cover) < order.index(costs) else (costs, cover)
    got = pf(h).next_to_fill(h, pkg)
    assert got["document"] == first and got["key"] == h.key_of(first) and got["left"] == 6 and got["documents_left"] == 2
    words = {"Cover letter": {"client": "Client:", "theme": "Theme:", "lead": "Lead:"},
             "Costs": {"client": "Client", "rate": "Rate", "start": "Start"}}[got["title"]]
    assert [(f["key"], f["context"]) for f in got["fields"]] == list(words.items())
    assert {f["state"] for f in got["fields"]} == ({"guidance"} if got["title"] == "Cover letter" else {"empty"})
    assert got["fields"][0]["title"] == "Client"
    # the document is filled: the next one comes, and its numbers fall
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot", "lead": "Sam"})
    got = pf(h).next_to_fill(h, pkg)
    assert got["document"] == costs and got["left"] == 2 and got["documents_left"] == 1
    assert [f["key"] for f in got["fields"]] == ["rate", "start"] and got["fields"][0]["context"] == "Rate"
    fill(h, pkg, {"rate": 120, "start": "2027-01-04"})
    assert pf(h).next_to_fill(h, pkg) is None


def test_a_chunk_is_at_most_limit_fields_and_max_chars_of_titles_and_context_and_never_empty(dms):
    h = dms
    pkg, long = long_package(h)
    got = pf(h).next_to_fill(h, pkg)
    assert got["document"] == long and len(got["fields"]) == 30 and got["fields"][-1]["key"] == "f30"
    assert got["left"] == 42 and got["documents_left"] == 2                                # the whole package, not the chunk
    assert [f["key"] for f in pf(h).next_to_fill(h, pkg, limit=5)["fields"]] == ["f01", "f02", "f03", "f04", "f05"]
    each = len("Field 01") + len("Question 01") + len("Click to enter")                 # a field's title, context and guidance
    assert len(pf(h).next_to_fill(h, pkg, max_chars=3 * each)["fields"]) == 3
    assert len(pf(h).next_to_fill(h, pkg, max_chars=3 * each - 1)["fields"]) == 2
    assert [f["key"] for f in pf(h).next_to_fill(h, pkg, max_chars=1)["fields"]] == ["f01"]   # one is always given


def test_a_marked_field_is_passed_over_a_document_with_only_marked_fields_is_skipped_and_a_document_not_in_draft_does_not_count(dms):
    h = dms
    pkg, long = long_package(h)
    fillm(h, pkg, {"f02": "Two"}, {"f01", "f03"})
    got = pf(h).next_to_fill(h, pkg, limit=3)
    assert [f["key"] for f in got["fields"]] == ["f04", "f05", "f06"] and got["left"] == 42 - 3
    rows = {f["key"]: f["state"] for f in pf(h).file_fields(file_of(h, long), "docx")}
    assert (rows["f01"], rows["f02"], rows["f03"], rows["f04"]) == ("marked", "filled", "marked", "guidance")
    fill(h, pkg, {}, mark=True)                                                          # every field of the package marked
    assert pf(h).next_to_fill(h, pkg) is None
    pkg, long = long_package(h, n=2)
    short = next(r for r, d in pf(h).package_documents(h, pkg) if d["title"] == "Short form")
    h.records.update("Document", long.split("/", 1)[1], {**read(h, long), "status": "released"})
    got = pf(h).next_to_fill(h, pkg)
    assert got["document"] == short and got["left"] == 2 and got["documents_left"] == 1   # the released one is not a draft


def guided_package(h, shown: dict[str, str], n: int = 0) -> tuple[str, str]:
    """A package "Guided pack" holding "Guided form": a field for each tag in ``shown`` (its placeholder the words given, the
    tags Introduction 1... of one heading), then ``n`` more with the usual placeholder: ``(package ref, the form's ref)``."""
    pkg = package(h, "Guided pack", space(h, "Work"))
    rows = [para("Introduction")]
    for i, (tag, words) in enumerate(shown.items(), 1):
        rows.append(para(sdt(i, tag, f"Introduction {i}", shown=words)))
    for j in range(n):
        rows.append(para(sdt(100 + j, f"more{j}", f"More {j}")))
    form = doc(h, "sam", "Guided form", pkg, ("Guided.docx", docx(*rows)))
    return ref(pkg), ref(form)


def test_a_chunk_gives_each_field_the_guidance_it_shows_on_one_line_cut_at_its_bound_and_leaves_it_out_of_a_field_that_shows_none(dms):
    h = dms
    pf_ = pf(h)
    long_words = " ".join(f"word{i:03d}" for i in range(120))                              # 959 characters
    pkg, form = guided_package(h, {"one": "Say what the work is,   in two lines.", "two": long_words, "three": "Name the lead"})
    got = pf_.next_to_fill(h, pkg)
    by = {f["key"]: f for f in got["fields"]}
    assert by["one"]["guidance"] == "Say what the work is, in two lines." and by["three"]["guidance"] == "Name the lead"
    assert [f["title"] for f in got["fields"]] == ["Introduction 1", "Introduction 2", "Introduction 3"]   # the titles alone do not tell them apart
    cut = by["two"]["guidance"]
    assert len(cut) <= pf_.GUIDANCE_CHARS and cut.endswith("…") and long_words.startswith(cut[:-1].rstrip())
    assert not cut[:-1].endswith(" ") and cut[:-1].split()[-1] in long_words.split()       # at a whole word
    assert pf_.trimmed("short") == "short" and pf_.trimmed("a b c", 3) == "a…" and pf_.trimmed("abcdef", 4) == "abc…"
    # a field that holds an answer, is marked or is empty shows no placeholder: the key is left out
    fillm(h, pkg, {"one": "The depot move"}, {"three"})
    rows = {f["key"]: f for f in pf_.file_fields(file_of(h, form), "docx", context=True, guidance=True)}
    assert (rows["one"]["state"], rows["three"]["state"], rows["two"]["state"]) == ("filled", "marked", "guidance")
    assert "guidance" not in rows["one"] and "guidance" not in rows["three"] and rows["two"]["guidance"] == cut
    assert "guidance" not in pf_.file_fields(file_of(h, form), "docx")[1]                  # only when asked for
    assert [f["key"] for f in pf_.next_to_fill(h, pkg)["fields"]] == ["two"]


def test_the_guidance_is_counted_in_the_chunk_s_size(dms):
    h = dms
    words = "x" * 50
    pkg, _ = guided_package(h, {f"g{i}": words for i in range(6)})
    each = len("Introduction 1") + len("Introduction") + len(words)                        # title, context and guidance of a field
    assert len(pf(h).next_to_fill(h, pkg, max_chars=3 * each)["fields"]) == 3
    assert len(pf(h).next_to_fill(h, pkg, max_chars=3 * each - 1)["fields"]) == 2
    assert [f["key"] for f in pf(h).next_to_fill(h, pkg, max_chars=1)["fields"]] == ["g0"]
    # a field whose guidance is long is cut, so thirty such fields still fit the chunk's 24,000 characters
    big, _ = guided_package(h, {f"b{i}": "y" * 5000 for i in range(30)})
    got = pf(h).next_to_fill(h, big)
    assert len(got["fields"]) == 30 and all(len(f["guidance"]) == pf(h).GUIDANCE_CHARS for f in got["fields"])
    assert sum(len(f["title"]) + len(f["context"]) + len(f["guidance"]) for f in got["fields"]) <= pf(h).CHUNK_CHARS


def test_a_workbook_name_s_guidance_is_its_input_message_read_in_any_state(dms):
    h = dms
    pkg = made(h)
    costs = docs_of(h, pkg)["Costs"][0]
    got = {f["key"]: f for f in pf(h).file_fields(file_of(h, costs), "xlsx", guidance=True)}
    assert got["rate"]["state"] == "empty" and got["rate"]["guidance"] == "Rate: The hourly rate in dollars, numbers only."
    fillm(h, pkg, {"rate": 120}, {"start"})
    got = {f["key"]: f for f in pf(h).file_fields(file_of(h, costs), "xlsx", guidance=True)}
    assert (got["rate"]["state"], got["start"]["state"]) == ("filled", "marked")
    assert got["rate"]["guidance"].startswith("Rate:") and "guidance" not in got["start"]   # still readable once written; none to read
    assert "guidance" not in pf(h).file_fields(file_of(h, costs), "xlsx")[0]


def test_the_form_the_provider_shows_carries_each_field_s_guidance(dms):
    h = dms
    pkg, _ = guided_package(h, {"one": "Say what the work is.", "two": "Name the lead"}, n=0)
    got = h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))
    assert got["form"].splitlines()[1:] == ['- one: Introduction 1 (shows the template\'s guidance) — near: "Introduction" — guidance: "Say what the work is."',
                                          '- two: Introduction 2 (shows the template\'s guidance) — near: "Introduction" — guidance: "Name the lead"']


def test_the_digest_lists_the_values_filled_so_far_says_what_the_documents_share_once_leaves_out_the_rest_and_is_cut_at_its_cap(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    fillm(h, pkg, {"rate": 120}, {"start"})
    cover, costs = docs_of(h, pkg)["Cover letter"][0], docs_of(h, pkg)["Costs"][0]
    text = pf(h).package_digest(h, pkg)
    share = "## Said the same in more than one document"
    assert text.splitlines() == [share, "client: Acme (invented)", f"## {h.key_of(costs)} Costs", "rate: 120"]   # guidance, empty and marked are left out
    assert h.key_of(cover) not in text and MARK not in text and "theme" not in text and "start" not in text
    assert pf(h).package_digest(h, pkg, cap=5) == text[:5]                               # nothing fits: the first line is cut
    empty, _ = long_package(h, n=2)
    assert pf(h).package_digest(h, empty) == ""


def test_a_long_value_is_cut_in_the_digest(dms):
    h = dms
    pkg, _ = long_package(h, n=2, extra=False)
    fill(h, pkg, {"f01": "word " * 200})
    (line,) = [l for l in pf(h).package_digest(h, pkg).splitlines() if l.startswith("f01: ")]
    assert len(line) < 320 and line.endswith("…")


def spread(h, names=("Alpha", "Beta", "Gamma", "Delta"), tags=("client", "goal", "scope")):
    """A package "Spread pack" of Word documents each with the same fields: ``(package ref, {title: ref})``."""
    pkg = package(h, "Spread pack", space(h, "Work"))
    refs = {}
    for name in names:
        rows = [para(f"{t.title()}: ", sdt(i, t, t.title())) for i, t in enumerate(tags, 1)]
        refs[name] = ref(doc(h, "sam", name, pkg, (f"{name}.docx", docx(*rows))))
    return ref(pkg), refs


def put(h, r: str, values: dict):
    """Fill one document of a package with the values (the same tag may hold other words in another document)."""
    run = run_on(r)
    return pf(h).fill_document(h, h.engine.automation_actor(run), r, read(h, r), values, run_id=run["id"], said="Filled by a model")


def lengthy(name: str, what: str, words: int = 70) -> str:
    return f"{name} {what} " + "word " * words + "end"


def test_the_digest_for_a_document_starts_with_its_own_answers_when_the_earlier_documents_alone_pass_the_cap(dms):
    h = dms
    pkg, refs = spread(h)
    for name, r in refs.items():
        put(h, r, {"client": "Acme (invented)", "goal": lengthy(name, "goal"), "scope": lengthy(name, "scope")})
    last = refs["Delta"]
    cap = 2000
    before = pf(h).package_digest(h, pkg, cap=cap)
    assert "Gamma goal" in before and "Delta goal" not in before                         # the earlier documents alone fill the cap
    got = pf(h).package_digest(h, pkg, cap=cap, current=last)
    own = f"## {h.key_of(last)} Delta (the document being filled)"
    assert got.startswith(own + "\n")
    own_lines = got.splitlines()[1:4]
    assert own_lines[0] == "client: Acme (invented)"
    assert own_lines[1].startswith(f"goal: {lengthy('Delta', 'goal')} (differs from DOC-")      # whole, though past the cut of 300
    assert own_lines[2].startswith(f"scope: {lengthy('Delta', 'scope')} (differs from DOC-")
    assert len(got) <= cap and "…" not in "\n".join(own_lines)
    assert got.splitlines()[-1].startswith("(left out: ") and h.key_of(last) not in got.splitlines()[-1]
    # a value of the others is cut at 300 characters
    assert "…" in got
    # the same package gives the same digest
    assert got == pf(h).package_digest(h, pkg, cap=cap, current=last)


def test_the_document_being_filled_takes_up_to_half_the_room_and_leaves_the_rest_to_the_others(dms):
    h = dms
    pkg, refs = spread(h, names=("Alpha", "Beta"))
    put(h, refs["Alpha"], {"client": "Acme (invented)"})
    put(h, refs["Beta"], {"goal": "word " * 400, "scope": "word " * 400})                 # 2,000 characters each
    cap = 4000
    got = pf(h).package_digest(h, pkg, cap=cap, current=refs["Beta"])
    beta, alpha = got.index(f"## {h.key_of(refs['Beta'])} Beta"), got.index(f"## {h.key_of(refs['Alpha'])} Alpha")
    assert beta == 0 and 0 < alpha <= cap // 2 + 2 and len(got) <= cap                  # the first of Beta's two answers (cut at a quarter of the cap) fills its half
    assert "goal: " in got and "scope: " not in got and got.splitlines()[-1] == f"(left out: 1 field of {h.key_of(refs['Beta'])})"


def test_the_provider_s_digest_starts_with_the_document_it_gives_the_form_for(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    got = h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))
    named = f"## {got['document_key']} {read(h, got['document'])['title']} (the document being filled)"
    assert got["digest"].startswith(named + "\nclient: Acme (invented)")
    assert got["digest"] == pf(h).package_digest(h, pkg, current=got["document"])
    assert got["digest"].count("client: Acme (invented)") == 1


def test_a_detail_every_document_holds_is_said_once(dms):
    h = dms
    pkg, refs = spread(h)
    for name, r in refs.items():
        put(h, r, {"client": "Acme (invented)", "goal": f"{name} goal"})
    for current in (None, refs["Gamma"]):
        text = pf(h).package_digest(h, pkg, current=current)
        assert text.count("client: Acme (invented)") == 1
        goals = [l for l in text.splitlines() if l.startswith("goal: ")]
        assert sorted(l.split(" goal")[0] for l in goals) == ["goal: Alpha", "goal: Beta", "goal: Delta", "goal: Gamma"]   # each one's own
    text = pf(h).package_digest(h, pkg)
    assert text.splitlines()[:2] == ["## Said the same in more than one document", "client: Acme (invented)"]
    assert all(" (differs from " in l for l in text.splitlines() if l.startswith("goal: "))


def test_a_tag_with_two_values_is_flagged_under_both_documents(dms):
    h = dms
    pkg, refs = spread(h, names=("Alpha", "Beta", "Gamma"))
    put(h, refs["Alpha"], {"client": "Acme (invented)", "goal": "Move the depot"})
    put(h, refs["Beta"], {"client": "Apex (invented)", "scope": "The yard"})
    key = {n: h.key_of(r) for n, r in refs.items()}
    text = pf(h).package_digest(h, pkg)
    assert text.splitlines() == [f"## {key['Alpha']} Alpha", f"client: Acme (invented) (differs from {key['Beta']})", "goal: Move the depot",
                                 f"## {key['Beta']} Beta", f"client: Apex (invented) (differs from {key['Alpha']})", "scope: The yard"]
    own = pf(h).package_digest(h, pkg, current=refs["Beta"]).splitlines()
    assert own[:3] == [f"## {key['Beta']} Beta (the document being filled)", f"client: Apex (invented) (differs from {key['Alpha']})", "scope: The yard"]
    assert f"client: Acme (invented) (differs from {key['Beta']})" in own


def test_a_cut_digest_names_what_it_left_out_and_still_fits_its_cap(dms):
    h = dms
    pkg, refs = spread(h, names=("Alpha", "Beta", "Gamma"))
    for name, r in refs.items():
        put(h, r, {"client": f"{name} client", "goal": f"{name} goal", "scope": f"{name} scope"})
    key = {n: h.key_of(r) for n, r in refs.items()}
    full = pf(h).package_digest(h, pkg)
    assert "(left out" not in full
    total = sum(1 for l in full.splitlines() if ": " in l and not l.startswith("("))
    assert total == 9
    cut = pf(h).package_digest(h, pkg, cap=len(full) // 2)
    assert 0 < len(cut) <= len(full) // 2
    *kept, note = cut.splitlines()
    shown = sum(1 for l in kept if not l.startswith("## "))
    gone = {n: int(c) for c, n in re.findall(r"(\d+) fields? of (DOC-\d+)", note)}
    assert note.startswith("(left out: ") and note.endswith(")") and sum(gone.values()) == total - shown and shown < total
    assert set(gone) <= set(key.values()) and key["Alpha"] not in gone                 # the first document is the one that fits
    assert full.startswith("\n".join(kept))
    # a document being filled has its own room, and the note still fits the cap
    small = pf(h).package_digest(h, pkg, cap=300, current=refs["Gamma"])
    assert small.startswith(f"## {key['Gamma']} Gamma (the document being filled)\nclient: Gamma client") and len(small) <= 300
    assert small.splitlines()[-1].startswith("(left out: ")
    one = pf(h).package_digest(h, pkg, cap=len(full) - 2)                                  # the last line goes, and the note takes its room
    assert one.splitlines()[-2:] == [f"goal: Gamma goal (differs from {key['Alpha']})", f"(left out: 1 field of {key['Gamma']})"] and len(one) <= len(full) - 2


def test_mark_as_a_set_marks_only_the_named_tags_that_are_still_unfilled_in_word_and_in_the_workbook(dms):
    h = dms
    pkg = made(h)
    cover, costs = docs_of(h, pkg)["Cover letter"][0], docs_of(h, pkg)["Costs"][0]
    # the workbook's name may be given with its fill_: only that one is marked
    out = fillm(h, pkg, {}, ["fill_rate"])
    assert out["marked"] == 1 and states(h, costs) == {"client": "empty", "rate": "marked", "start": "empty"}
    assert set(states(h, cover).values()) == {"guidance"}
    # a tag that is named and given a value is filled, not marked; one named and left unfilled is marked; one nobody has is ignored
    out = fillm(h, pkg, {"client": "Acme (invented)"}, {"client", "lead", "start", "nobody"})
    assert out["filled"] == 2 and out["marked"] == 2
    assert states(h, cover) == {"client": "filled", "theme": "guidance", "lead": "marked"}
    assert states(h, costs) == {"client": "filled", "rate": "marked", "start": "marked"}
    xml = document_xml(file_of(h, cover))
    assert MARK in xml and xml.count(MARK) == 1                                          # one mark in the cover letter: the lead's
    # no tags marks nothing; True marks every field left
    assert fillm(h, pkg, {}, set())["marked"] == 0
    assert fill(h, pkg, {}, mark=True)["marked"] == 1 and states(h, cover)["theme"] == "marked"


def test_fill_file_takes_a_bool_or_a_set_of_tags_for_word_and_workbook(dms):
    h = dms
    from test_dms_required_fields import NAMES, book
    word = docx(para("A: ", sdt(1, "a", "A")), para("B: ", sdt(2, "b", "B")))
    sheet = book(NAMES)
    fill_file = pf(h).fill_file
    for data, ext, tags in ((word, "docx", ("a", "b")), (sheet, "xlsx", ("client", "rate", "start"))):
        _, filled, marked = fill_file(data, ext, {}, mark={tags[1]})
        assert (filled, marked) == ([], [tags[1]])
        assert fill_file(data, ext, {}, mark=False)[2] == [] and fill_file(data, ext, {}, mark=frozenset())[2] == []
        assert fill_file(data, ext, {}, mark=True)[2] == list(tags)
        _, filled, marked = fill_file(data, ext, {tags[0]: "x" if ext == "docx" else "Acme"}, mark={tags[0], tags[1]})
        assert (filled, marked) == ([tags[0]], [tags[1]])


def test_the_provider_gives_the_form_the_tags_the_digest_and_what_is_left_and_says_so_when_every_field_is_filled(dms):
    h = dms
    pkg = made(h, values={"client": "Acme (invented)"})
    provide = h.pack.providers["dms-next-to-fill"]
    got = provide(h.engine, run_on(pkg), None, M(h, "sam"))
    assert set(got) == {"found", "package", "document", "document_key", "form", "tags", "digest", "left"}
    assert got["found"] is True and got["package"] == h.key_of(pkg) and got["left"] == 4
    assert got["document"] == pf(h).next_to_fill(h, pkg)["document"] and got["document_key"] == h.key_of(got["document"])
    title = read(h, got["document"])["title"]
    head, *lines = got["form"].splitlines()
    assert head.startswith(f"Document {got['document_key']} {title}")
    assert len(lines) == len(got["tags"]) and all(l.startswith("- ") for l in lines)
    if title == "Cover letter":
        assert got["tags"] == ["theme", "lead"]
        assert lines == ['- theme: Theme (shows the template\'s guidance) — near: "Theme:" — guidance: "Click to enter"',
                         '- lead: Lead (shows the template\'s guidance) — near: "Lead:" — guidance: "Click to enter"']
    else:   # a workbook name's guidance is the input message over its cells, read though the field is empty
        assert [l.split(" — guidance: ")[0] for l in lines] == ['- rate: Rate (empty) — near: "Rate"', '- start: Start (empty) — near: "Start"']
        assert lines[0].endswith(' — guidance: "Rate: The hourly rate in dollars, numbers only."')
    assert "client: Acme (invented)" in got["digest"]
    fill(h, pkg, {"theme": "Moving the depot", "lead": "Sam", "rate": 120, "start": "2027-01-04"})
    done = provide(h.engine, run_on(pkg), None, M(h, "sam"))
    assert done["found"] is False and done["tags"] == [] and done["document"] == "" and done["left"] == 0
    assert "filled" in done["form"] and h.key_of(pkg) in done["form"]
    other = provide(h.engine, run_on(docs_of(h, pkg)["Cover letter"][0]), None, M(h, "sam"))   # a document is not a package
    assert other["found"] is False and "not a document package" in other["form"]


def test_package_fields_says_next_while_a_chunk_is_left_and_still_lists_the_documents(dms):
    h = dms
    pkg = made(h)
    action = h.pack.actions["dms.package-fields"]
    out = action(h.engine, run_on(pkg), None, {}, M(h, "sam"))
    assert out["next"] is True and sum(len(d["fields"]) for d in out["documents"]) == 6 and out["package"] == pkg
    fill(h, pkg, {"client": "A", "theme": "B", "lead": "C", "rate": 1, "start": "2027-01-04"})
    out = action(h.engine, run_on(pkg), None, {}, M(h, "sam"))
    assert out["next"] is False and out["documents"] == [] and "is filled" in out["summary"]
    pkg, _ = long_package(h, n=2, extra=False)
    fill(h, pkg, {}, mark=True)                                                          # all marked: listed, but nothing to fill next
    out = action(h.engine, run_on(pkg), None, {}, M(h, "sam"))
    assert out["next"] is False and sum(len(d["fields"]) for d in out["documents"]) == 2


# --------------------------------------------------------------------------------------------------- dms.make-package: fields
def test_make_package_fields_are_written_when_the_package_is_made_and_may_name_the_record(work):
    h, _, _, rec = work
    from test_dms_make_package import PARAMS
    out = make(h, rec, {**PARAMS, "fields": {"approver": "{{record.keeper}}"}})
    assert out["made"] is True, out["summary"]
    assert read(h, out["package"])["approver"] == "rana"                                  # {{record.keeper}}, written as it was made
    out = make(h, rec, {**PARAMS, "title": "Second", "fields": '{"approver": "sam", "withdrawn_because": "Kept for the record"}'})   # JSON text, as an overlay passes it
    assert out["made"] is True, out["summary"]
    assert read(h, out["package"])["approver"] == "sam" and read(h, out["package"])["withdrawn_because"] == "Kept for the record"
    out = make(h, rec, {**PARAMS, "title": "Third", "fields": {"approver": ""}})        # a blank value is no value
    assert out["made"] is True and not read(h, out["package"]).get("approver")


def test_make_package_refuses_a_field_the_kind_has_not_and_one_that_making_sets_and_the_type_checks_the_values(work):
    h, _, _, rec = work
    from test_dms_make_package import PARAMS
    out = make(h, rec, {**PARAMS, "fields": {"colour": "red"}})
    assert out["made"] is False and out["package"] is None
    said = read(h, ref(rec))["change_summary"]
    assert said == "No document package was made: DocumentPackage has no field called colour, so fields cannot give it a value."
    out = make(h, rec, {**PARAMS, "fields": {"title": "Another"}})
    assert out["made"] is False and "fields may not give title" in out["summary"]
    out = make(h, rec, {**PARAMS, "fields": "not json"})
    assert out["made"] is False and "fields is a JSON object" in out["summary"]
    out = make(h, rec, {**PARAMS, "fields": {"approver": "nobody-at-all"}})              # the type says what a value may be
    assert out["made"] is False and "there is no member 'nobody-at-all'" in out["summary"]
    assert not h.records.search("DocumentPackage", limit=None)                            # nothing was made halfway


# ======================================================================================== the template's field definitions (dms 66)
def emptied(h, r: str, tag: str):
    """The Word document with the field ``tag`` as Word leaves one nobody wrote in and whose placeholder is gone (empty, showing nothing)."""
    data = file_of(h, r)
    flat = dlib(h).office_flip
    zf = flat.open_zip(data)
    main = flat.main_part(zf, "word/document.xml")
    xml = flat.xml_text(zf, main)
    start = xml.index(f'<w:tag w:val="{tag}"/>')
    a, b = xml.rindex("<w:sdt>", 0, start), xml.index("</w:sdt>", start) + len("</w:sdt>")
    control = xml[a:b].replace("<w:showingPlcHdr/>", "").replace(">Click to enter<", "><")
    sam = M(h, "sam")
    new = h.add_file(sam, "Document", flat.rewrite(data, {main: (xml[:a] + control + xml[b:]).encode("utf-8")}), "Cover.docx",
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    h.update_record(sam, r, {"file": new})


def defined_chunk(h, pkg: str) -> dict:
    """The next chunk once the workbook holds what it can and Client, which both documents have, is filled: the cover letter's."""
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120, "start": "2027-01-04"})
    return pf(h).next_to_fill(h, pkg)


def test_a_chunk_carries_each_fields_definition_after_the_guidance_is_gone(dms):
    """Theme's placeholder is gone from the file (the field is empty), so the chunk has no guidance for it, and still tells the model
    what goes in it, an example, its kind, limit and source. Undo: leave ``definition`` out of the chunk's fields and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    emptied(h, docs_of(h, pkg)["Cover letter"][0], "theme")
    got = defined_chunk(h, pkg)
    assert got["title"] == "Cover letter" and [(f["key"], f["state"]) for f in got["fields"]] == [("theme", "empty")]
    theme = got["fields"][0]
    assert "guidance" not in theme
    assert theme["definition"] == {"what": "What the bid is about, in a sentence.", "example": "Moving the depot", "kind": "narrative",
                                   "limit": "8 words"}


def test_the_form_the_provider_shows_prints_the_definition_before_the_guidance_and_names_how_many_are_a_persons(dms):
    """A field's line says what goes in it, its example, kind, limit and source, and ends with its guidance (what a reader of the line
    looks for); the form says how many fields a person answers and lists none of them. Undo: print the definition after the
    guidance, or leave the person's count out of the form, and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    fill(h, pkg, {"client": "Acme (invented)", "rate": 120, "start": "2027-01-04"})
    got = h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))
    head, line, last = got["form"].splitlines()
    assert got["tags"] == ["theme"] and got["person_left"] == 1 and line == (
        '- theme: Theme (shows the template\'s guidance) — near: "Theme:" — what goes in it: "What the bid is about, in a sentence." '
        '— example: "Moving the depot" — kind: narrative — limit: 8 words — guidance: "Click to enter"')
    assert last == f"1 more field of {h.key_of(pkg)} is for a person to answer: they are not listed here, and you leave them alone."


def test_a_field_a_person_answers_is_left_out_of_the_chunk_and_counted(dms):
    """Lead is a person's: the cover letter's chunk has Theme and not Lead, ``left`` does not count it and ``person_left`` does,
    marked or not; with Theme filled no chunk is left, and the provider says only a person's fields are. Undo: stop leaving a
    person's field out of the chunk and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    got = defined_chunk(h, pkg)
    assert [f["key"] for f in got["fields"]] == ["theme"] and got["left"] == 1 and got["documents_left"] == 1 and got["person_left"] == 1
    fill(h, pkg, {"theme": "Moving the depot"})
    assert pf(h).next_to_fill(h, pkg) is None and pf(h).person_left(h, pkg) == 1       # nothing for a model: a person's field is left
    shown = h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))
    assert shown["found"] is False and shown["person_left"] == 1 and shown["form"] == (
        f"No field of {h.key_of(pkg)} is left for you to fill: 1 field is for a person to answer.")
    fill(h, pkg, {}, mark=True)                                                          # marked for the person, and still counted as theirs
    assert pf(h).person_left(h, pkg) == 1
    fill(h, pkg, {"lead": "Sam"})
    assert pf(h).person_left(h, pkg) == 0
    assert "filled" in h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))["form"]


def test_an_agent_that_fills_and_marks_never_writes_a_persons_field_and_the_history_names_it(dms):
    """With mark, a value for a person's field is not written and the field is marked as an unknown is, whether the marks are a set of
    tags or true; the history says the template names a person for it. Without mark (a package made with what is known) the value is
    written. Undo: let the value through, or leave the field out of the marks, and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    cover, record = docs_of(h, pkg)["Cover letter"]
    got = pf(h).fill_document(h, M(h, "sam"), cover, record, {"theme": "Moving the depot", "lead": "A guess (invented)"},
                              mark={"client"}, run_id="run-agent", said="Filled by an agent")
    assert got["filled"] == ["Theme"] and got["marked"] == ["Client", "Lead"] and got["person"] == ["Lead"]
    assert states(h, cover) == {"client": "marked", "theme": "filled", "lead": "marked"}
    said = " ".join(str(e.get("data")) for e in h.db.events.find({"subject": cover}))
    assert f"Marked {MARK} in red, for a person to write: Client, Lead." in said and "The template says a person answers: Lead." in said
    assert "A guess" not in document_xml(file_of(h, cover))
    again, record = docs_of(h, made(h, definitions=BID_DEFINITIONS))["Cover letter"]
    got = pf(h).fill_document(h, M(h, "sam"), again, record, {"lead": "A guess (invented)"}, mark=True, run_id="run-agent")
    assert got["marked"] == ["Client", "Theme", "Lead"] and got["person"] == ["Lead"] and "A guess" not in document_xml(file_of(h, again))
    known, record = docs_of(h, made(h, definitions=BID_DEFINITIONS))["Cover letter"]
    got = pf(h).fill_document(h, M(h, "sam"), known, record, {"lead": "Sam"}, run_id="run-known", said="Filled from what was known")
    assert got["filled"] == ["Lead"] and "person" not in got and states(h, known)["lead"] == "filled"


def test_a_package_with_no_workbook_fills_as_before(dms):
    """A template with no definitions workbook gives the chunk, the provider's line and the answer of a fill exactly as they were: no
    definition, no person_left, no change to the history. Undo: give a package with no workbook a ``person_left`` or a definition and
    this fails."""
    h = dms
    pkg = made(h)
    got = pf(h).next_to_fill(h, pkg)
    assert set(got) == {"document", "key", "title", "fields", "left", "documents_left"} and got["left"] == 6
    assert all(set(f) <= {"key", "title", "state", "context", "guidance"} for f in got["fields"])
    assert pf(h).person_left(h, pkg) == 0 and pf(h).definitions_of(h, pkg) == {}
    shown = h.pack.providers["dms-next-to-fill"](h.engine, run_on(pkg), None, M(h, "sam"))
    assert "person_left" not in shown and not any("what goes in it" in line or "for a person" in line for line in shown["form"].splitlines())
    cover, record = docs_of(h, pkg)["Cover letter"]
    done = pf(h).fill_document(h, M(h, "sam"), cover, record, {"lead": "Sam", "theme": "Moving the depot"}, mark=True, run_id="run-plain")
    assert done == {"reference": cover, "filled": ["Theme", "Lead"], "marked": ["Client"], "left": 1}
    said = " ".join(str(e.get("data")) for e in h.db.events.find({"subject": cover}))
    assert "a person answers" not in said
    assert states(h, cover) == {"client": "marked", "theme": "filled", "lead": "filled"}


def test_a_workbook_fields_definition_comes_with_its_input_message_and_a_field_with_no_row_has_none(dms):
    """Rate is defined (a number from 0 to 500, not required: still asked of a model) and keeps the sheet's own message; Start has no
    row, so it is given as it always was. Undo: find a definition by its tag exactly (case and a leading ``fill_`` counted) and this fails."""
    h = dms
    pkg = made(h, definitions=BID_DEFINITIONS)
    fill(h, pkg, {"client": "Acme (invented)", "theme": "Moving the depot"})
    got = pf(h).next_to_fill(h, pkg)
    by = {f["key"]: f for f in got["fields"]}
    assert got["title"] == "Costs" and list(by) == ["rate", "start"] and got["person_left"] == 1
    assert by["rate"]["definition"] == {"what": "The hourly rate in dollars.", "example": "120", "kind": "number", "limit": "0 to 500"}
    assert by["rate"]["guidance"].startswith("Rate:") and "definition" not in by["start"]


# ------------------------------------------------------------------------------------------------ figures (picture fields)
def figure_package(h, drawn: bool = False) -> str:
    """A package "Figure pack" holding "Plan form": a text field, a picture field fig_plan (a place for a drawn figure) and a
    picture field logo (a person's, it does not begin fig_). ``drawn``: fig_plan already holds a picture."""
    from test_dms_word_picture import png
    pkg = package(h, "Figure pack", space(h, "Work"))
    data = docx(para("Name: ", sdt(1, "name", "Name")), para("Plan"), para(sdt(2, "fig_plan", "Plan figure", "picture", "Insert the plan")),
                para(sdt(3, "logo", "Logo", "picture")))
    if drawn:
        data = dlib(h).word_controls.set_picture(data, "fig_plan", png())
    doc(h, "sam", "Plan form", pkg, ("Plan.docx", data))
    return ref(pkg)


def test_a_chunk_lists_the_unfilled_figure_fields_apart_from_the_text_fields_and_leaves_a_persons_picture_out(dms):
    """next_to_fill gives the picture fields whose tag begins fig_ in ``figures``, not among ``fields``; the logo (a person's) is in
    neither. Undo: leave ``figures`` out of the chunk, or let a picture field into ``fields``, and this fails."""
    h = dms
    pkg = figure_package(h)
    got = pf(h).next_to_fill(h, pkg)
    assert [f["key"] for f in got["fields"]] == ["name"]
    assert got["figures"] == [{"key": "fig_plan", "title": "Plan figure", "state": "guidance", "context": "Plan",
                               "guidance": "Insert the plan"}]


def test_a_figure_field_that_holds_a_picture_is_no_longer_offered(dms):
    """Undo: list a picture field whatever it holds and this fails."""
    h = dms
    got = pf(h).next_to_fill(h, figure_package(h, drawn=True))
    assert [f["key"] for f in got["fields"]] == ["name"] and "figures" not in got


def test_the_form_has_a_figures_section_that_says_how_to_answer_and_the_tags_stay_the_text_fields(dms):
    """Undo: leave the Figures section out of the form, or put fig_plan among ``tags``, and this fails."""
    h = dms
    got = h.pack.providers["dms-next-to-fill"](h.engine, run_on(figure_package(h)), None, M(h, "sam"))
    assert got["tags"] == ["name"] and got["figure_tags"] == ["fig_plan"]
    head, field, blank, title, fig = got["form"].splitlines()
    assert field.startswith("- name: Name") and "fig_plan" not in field
    assert title == "Figures: picture fields to answer with a figure, in the figures output (not as TAG | value):"
    assert fig == '- fig_plan: Plan figure (shows the template\'s guidance) — near: "Plan" — guidance: "Insert the plan"'
    assert "logo" not in got["form"]


# ------------------------------------------------------------------------------------------------ figures left unanswered (dms 73)
def figure_states(h, pkg: str) -> dict:
    """{tag: state} of the picture fields for figures (``fig_``) of the package's one document."""
    return {f["key"]: f["state"] for f in pf(h).document_fields(h, pf(h).package_documents(h, pkg)[0][1]) if f.get("figure")}


def only_figures_left(h):
    """The figure package with its text field filled: only fig_plan is left. Returns the package ref."""
    pkg = figure_package(h)
    fillm(h, pkg, {"name": "Acme (invented)"}, set())
    return pkg


def test_a_picture_field_for_a_figure_is_a_field_of_the_file_with_its_state_and_a_persons_picture_is_not(dms):
    """file_fields lists fig_plan (figure True) with its state (guidance, then empty/marked/filled), and not the logo. Undo: leave the
    figure fields out of file_fields and this fails."""
    h = dms
    pkg = figure_package(h)
    got = {f["key"]: f for f in pf(h).document_fields(h, pf(h).package_documents(h, pkg)[0][1])}
    assert list(got) == ["name", "fig_plan"] and got["fig_plan"]["figure"] is True and got["fig_plan"]["state"] == "guidance"
    assert not got["name"].get("figure")
    assert figure_states(h, figure_package(h, drawn=True)) == {"fig_plan": "filled"}


def test_a_figure_left_without_one_is_marked_when_the_fill_marks_and_a_later_figure_still_replaces_the_mark(dms):
    """fill_package with mark=True writes {REQUIRES INPUT} in the picture field; a figure drawn after still goes in. Undo: leave the picture
    fields out of write_fields' marking (or let set_picture refuse a marked one) and this fails."""
    from test_dms_word_picture import png
    h = dms
    pkg = figure_package(h)
    done = fillm(h, pkg, {"name": "Acme (invented)"}, True)
    assert done["documents"][0]["marked"] == ["Plan figure"]
    assert figure_states(h, pkg) == {"fig_plan": "marked"}
    r = pf(h).package_documents(h, pkg)[0][0]
    assert MARK in document_xml(file_of(h, r)) and "showingPlcHdr" not in document_xml(file_of(h, r)).split("fig_plan")[1].split("</w:sdt>")[0]
    again = fillm(h, pkg, {}, True)   # marking twice changes nothing
    assert not again["documents"]
    drawn = dlib(h).word_controls.set_picture(file_of(h, r), "fig_plan", png())
    assert dlib(h).word_controls.picture_state(document_xml(drawn), next(c for c in dlib(h).word_controls.scan(document_xml(drawn)) if c.tag == "fig_plan")) == "filled"
    assert pf(h).file_fields(drawn, "docx")[1] == {"key": "fig_plan", "title": "Plan figure", "state": "filled", "figure": True}


def test_a_figure_is_marked_only_when_asked_by_tag_and_never_given_words(dms):
    """mark as a set marks just the tags in it, and a value given for a picture field is not written. Undo: drop the tag check, or write a
    value into a picture field, and this fails."""
    h = dms
    pkg = figure_package(h)
    fillm(h, pkg, {"name": "A (invented)", "fig_plan": "some words"}, {"name"})
    assert figure_states(h, pkg) == {"fig_plan": "guidance"}
    fillm(h, pkg, {}, {"fig_plan"})
    assert figure_states(h, pkg) == {"fig_plan": "marked"}


def test_a_package_whose_every_field_is_required_is_held_back_by_a_figure_not_drawn_or_marked_and_goes_on_once_it_is_drawn(dms):
    """The gate counts a picture field: refused while it shows its placeholder or is marked, not once a picture is in it. Undo: leave the
    figures out of file_fields and the gate lets the package go and this fails."""
    from test_dms_word_picture import png
    h = dms
    pkg = only_figures_left(h)
    record = {"id": pkg.split("/", 1)[1], "every_field_required": True}
    said = pf(h).check_package_filled(record, h)
    assert said and "Plan figure" in str(said[0])
    fillm(h, pkg, {}, True)
    assert "Plan figure" in str(pf(h).check_package_filled(record, h)[0])      # marked is not filled: a person still draws it
    r = pf(h).package_documents(h, pkg)[0][0]
    h.update_record(h.member("sam"), r, {"file": h.add_file(h.member("sam"), "Document", dlib(h).word_controls.set_picture(
        file_of(h, r), "fig_plan", png()), "Plan.docx", dlib(h).package_fields.DOCX)})
    assert pf(h).check_package_filled(record, h) == []


def test_a_document_with_only_a_figure_left_is_offered_for_it_and_one_marked_is_passed_over(dms):
    """next_to_fill gives a document whose text fields are all filled for its figure (fields empty, counted in left), and gives nothing once
    the figure is marked, so the loop ends. Undo: skip documents with no field of words, or offer a marked figure, and this fails."""
    h = dms
    pkg = only_figures_left(h)
    got = pf(h).next_to_fill(h, pkg)
    assert got["fields"] == [] and [f["key"] for f in got["figures"]] == ["fig_plan"] and got["left"] == 1 and got["documents_left"] == 1
    assert pf(h).act_package_fields(h.engine, run_on(pkg), None, {}, h.engine.automation_actor(run_on(pkg)))["next"] is True
    fillm(h, pkg, {}, {f["key"] for f in got["figures"]})
    assert pf(h).next_to_fill(h, pkg) is None


def test_the_form_of_a_chunk_with_only_figures_says_so(dms):
    """Undo: print '0 of its fields to fill' and this fails."""
    h = dms
    got = h.pack.providers["dms-next-to-fill"](h.engine, run_on(only_figures_left(h)), None, M(h, "sam"))
    assert got["found"] and got["tags"] == [] and got["figure_tags"] == ["fig_plan"]
    assert got["form"].splitlines()[0].endswith("no field of words is left to fill, only its figures.")
