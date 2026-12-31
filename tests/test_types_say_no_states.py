"""A shipped record type says what its records hold, never where one stands: the workflow it follows says that (#768)."""
import re
from pathlib import Path

from nova import remarks

ROOT = Path(__file__).parent.parent
# These still list states, with rules by state (who edits or comments while a record is in one) that a workflow cannot say yet.
# A type joins this list by nobody's choice of convenience; it leaves it when its workflow says its states.
STILL = {"dms/Document", "dms/Template", "dms/DocumentPackage", "sbir/SbirBatch", "sbir/SbirPackage"}
FACTS = {"sbir/SbirTemplate.phase"}   # a choice field named like a stage that is a fact about the record (the agency's phase)


def says_states(name: str, doc: dict) -> list[str]:
    said = ["lifecycle"] if "lifecycle" in doc else []
    said += [f"field {f['name']}" for f in doc.get("field") or [] if f.get("name") in ("status", "stage", "phase")
             and f.get("type") == "choice" and f"{name}.{f['name']}" not in FACTS]
    w = doc.get("workflow")
    if isinstance(w, dict) and re.search(r"record\.(status|stage)\b", w.get("when") or ""):
        said.append("workflow.when")
    return said


def test_no_shipped_type_says_where_a_record_stands():
    found = {}
    for path in sorted(ROOT.glob("modules/*/types/*.json")):
        name = f"{path.parts[-3]}/{path.stem}"
        if said := says_states(name, remarks.loads(path.read_text(encoding="utf-8"))):
            found[name] = said
    assert set(found) == STILL, found
