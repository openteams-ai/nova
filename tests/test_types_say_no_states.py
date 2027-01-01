"""A shipped record type says what its records hold, never where one stands: the workflow it follows says that (#768)."""
import re
from pathlib import Path

from nova import remarks

ROOT = Path(__file__).parent.parent
# None of the shipped types says where a record stands. A type would join this list only with rules by state that a workflow
# cannot say yet, and leaves it when its workflow says its states.
STILL: set[str] = set()


def says_states(name: str, doc: dict, facts: set = frozenset()) -> list[str]:
    """``facts``: the choice fields named like a stage that are a fact about the record."""
    said = ["lifecycle"] if "lifecycle" in doc else []
    said += [f"field {f['name']}" for f in doc.get("field") or [] if f.get("name") in ("status", "stage", "phase")
             and f.get("type") == "choice" and f"{name}.{f['name']}" not in facts]
    w = doc.get("workflow")
    if isinstance(w, dict) and re.search(r"record\.(status|stage)\b", w.get("when") or ""):
        said.append("workflow.when")
    return said


def that_say_states(module: str, facts: set = frozenset()) -> dict:
    found = {}
    for path in sorted(ROOT.glob(f"modules/{module}/types/*.json")):
        name = f"{module}/{path.stem}"
        if said := says_states(name, remarks.loads(path.read_text(encoding="utf-8")), facts):
            found[name] = said
    return found


def test_no_shipped_type_says_where_a_record_stands():
    """(A module whose name only its own tests say has one of these of its own: ``test_<module>_types_say_no_states.py``.)"""
    modules = [p.name for p in sorted((ROOT / "modules").iterdir()) if (p / "types").is_dir()
               and not (ROOT / "tests" / f"test_{p.name}_types_say_no_states.py").exists()]
    found = {name: said for m in modules for name, said in that_say_states(m).items()}
    assert "dms" in modules and set(found) == STILL, found
