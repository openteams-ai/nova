"""The skeletons of an SBIR submission's supporting documents (``scripts/openteams-supporting-skeletons.py``): each is a Word file dms
reads, says when it is needed, and leaves to a person every field in which somebody signs, certifies or promises."""
import importlib.util
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from nova import pack

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {"Letter of support", "Technical data rights assertions", "Funding agreement certification", "Lifecycle certification", "Allocation of rights",
            "Joint venture eligibility cover note", "Export control form cover note", "Additional cost information",
            "Request for technical and business assistance", "Consultant agreement letter", "Subcontract statement of work"}


def _script(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return _script(ROOT / "scripts" / "openteams-supporting-skeletons.py", "supporting_skeletons")


@pytest.fixture(scope="module")
def lib():
    return pack._load_module(ROOT / "modules" / "dms", "dms").lib


@pytest.fixture(scope="module")
def made(script, tmp_path_factory):
    out = tmp_path_factory.mktemp("skeletons") / "out"
    assert script.main([str(out)]) == 0
    return out


def test_the_script_makes_each_document_and_the_rows_of_the_field_list_and_says_when_each_is_needed(script, made, capsys):
    assert {p.stem for p in made.glob("*.docx")} == EXPECTED and (made / "Field definitions.xlsx").exists()
    assert script.main(["--list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {r["title"] for r in listed} == EXPECTED and all((made / r["file"]).exists() for r in listed)
    assert all(0 < len(r["needed_when"]) <= 300 and "\n" not in r["needed_when"] for r in listed)       # what the field Needed only when holds
    assert not any("foreign" in t.casefold() for t in EXPECTED | {r["needed_when"] for r in listed})     # typed into the agency's web form, never a file


def test_every_field_is_found_still_to_fill_and_has_its_row(script, lib, made):
    rows, bad = lib.field_definitions.read((made / "Field definitions.xlsx").read_bytes())
    assert bad == []
    seen = set()
    for s in script.SKELETONS:
        data = (made / f"{s['title']}.docx").read_bytes()
        fields = lib.package_fields.file_fields(data, "docx")
        tags = [f["key"] for f in fields]
        assert sorted(tags) == sorted(re.findall(r"@@(\w+)@@", s["body"])) and len(set(tags)) == len(tags), s["title"]
        assert all(f["state"] == "guidance" for f in fields), s["title"]
        assert b"@@" not in zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
        assert {t for t in tags if t not in script.KNOWN} == {f[0] for f in s["fields"]} <= set(rows), s["title"]
        assert any(rows[t]["by"] == "agent" for t in tags if t in rows), s["title"]                      # else no agent is ever shown it
        assert not seen & {f[0] for f in s["fields"]}                                                     # a tag is one field of the template's list
        seen |= {f[0] for f in s["fields"]}
    assert set(rows) == seen


def test_a_skeleton_can_be_filled_and_what_is_not_answered_is_marked(script, lib, made):
    data = (made / "Letter of support.docx").read_bytes()
    out, filled, marked = lib.package_fields.fill_file(data, "docx", {"support_from": "Birch Lab (invented)", "support_work": "One line.\nAnother."},
                                                       mark={"support_signature"})[:3]
    assert set(filled) == {"support_from", "support_work"} and set(marked) == {"support_signature"}
    held = lib.package_fields.held_words(out, "docx")
    assert held["support_from"] == "Birch Lab (invented)" and "{REQUIRES INPUT}" in zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml").decode()


def test_only_a_person_answers_a_field_that_signs_certifies_or_promises(script, lib, made):
    signs = _script(ROOT / "overlays" / "openteams" / "scripts" / "sbir_fill.py", "sbir_fill_alone").signs
    rows = lib.field_definitions.read((made / "Field definitions.xlsx").read_bytes())[0]
    persons = {t for t, r in rows.items() if r["by"] == "person"}
    assert {t for t, r in rows.items() if signs(t, r["title"])} <= persons
    assert {t for t in rows if t.endswith(("_signature", "_signed_on", "_name", "_statement", "_terms", "_agrees", "_category"))} <= persons
    for title in ("Letter of support", "Consultant agreement letter", "Funding agreement certification", "Lifecycle certification", "Subcontract statement of work"):
        s = next(s for s in script.SKELETONS if s["title"] == title)
        assert any(f[0].endswith("_signature") for f in s["fields"]), title


def test_it_never_writes_over_a_file_that_is_there(script, made, tmp_path, capsys):
    (tmp_path / "Letter of support.docx").write_bytes(b"somebody's work")
    assert script.main([str(tmp_path)]) == 1 and "nothing was written" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == ["Letter of support.docx"] and (tmp_path / "Letter of support.docx").read_bytes() == b"somebody's work"
