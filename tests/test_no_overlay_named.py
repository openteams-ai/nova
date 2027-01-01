"""No test depends on a client's overlay: only the files that leave the repository with it name it. A test of the core or
of a module runs on an invented organization (tests/packs), so it stays when the overlay goes. A programme (SBIR) is named by
the tests of its own module too, and by no other test."""
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
CLIENT, PROGRAMME = re.compile(r"openteams", re.I), re.compile(r"sbir", re.I)

# the overlay's own tests, helpers and data: they leave with it
LEAVE_WITH_IT = ("test_openteams*.py", "openteams_*")

# the sbir module's own tests, helpers and test organization: they stay, and name the programme but no client
OF_THE_MODULE = ("test_sbir*.py", "sbir_people.py", "builders/sbir*.py", "packs/dunmarrow/**/*", "data/sbir_before*/**/*")

# Allowed text, taken out of a line before it is looked at: the repository's address on GitHub, and a folder of the
# marketing material that a test of the video pipeline loads (marketing/videos/fixtures/).
ALLOWED_TEXT = ("openteams-ai/nova", "invented-sbir-template")

# Allowed files: the two that list the words no core or module file may say (this one and the guard of nova/ and modules/),
# and the list of the tests that run before a merge, which names test files by their own names.
ALLOWED_FILES = ("test_no_overlay_named.py", "test_core_is_generic.py", "critical.txt", "times.json")   # (the last two list test files)


def _files(patterns) -> set:
    return {f for pattern in patterns for f in TESTS.glob(pattern)}


def named_in(folder: Path, skip: set, module: set = frozenset()) -> list:
    """``file:line`` of every line under ``folder`` that names the client or the programme, in the files not in ``skip``; in a file
    of ``module``, only the client."""
    found = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path in skip or "__pycache__" in path.parts:
            continue
        name = path.relative_to(folder).as_posix()
        said = lambda words: CLIENT.search(words) or (path not in module and PROGRAMME.search(words))   # noqa: E731, B023
        if said(name):
            found.append(name)
        for n, line in enumerate(path.read_bytes().decode("utf-8", "replace").splitlines(), 1):
            for text in ALLOWED_TEXT:
                line = line.replace(text, "")
            if said(line):
                found.append(f"{name}:{n}")
    return found


def test_no_test_that_stays_names_the_client_overlay():
    found = named_in(TESTS, _files(LEAVE_WITH_IT) | _files(ALLOWED_FILES), _files(OF_THE_MODULE))
    assert not found, "these name a client overlay; use an invented organization of tests/packs:\n" + "\n".join(found)


def test_the_check_sees_a_name_in_a_line_and_in_a_file_name_and_lets_the_allowed_text_be(tmp_path):
    (tmp_path / "a.py").write_text("x = 'OpenTeams'\ny = 'ghcr.io/openteams-ai/nova'\nz = 'Sbir'\n")
    (tmp_path / "sbir_table.json").write_text("{}\n")
    assert named_in(tmp_path, set()) == ["a.py:1", "a.py:3", "sbir_table.json"]
    assert named_in(tmp_path, {tmp_path / "a.py"}) == ["sbir_table.json"]
    assert named_in(tmp_path, set(), {tmp_path / "a.py", tmp_path / "sbir_table.json"}) == ["a.py:1"]   # the module's own: no client
