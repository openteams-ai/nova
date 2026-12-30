"""The skills of the sbir module are Markdown files that say what their JSON files said (#770)."""
import hashlib

import pytest

from nova import remarks
from test_definitions_json import ROOT

# the first letters of the sha256 of each JSON file. A skill that is changed later says something else than then: take its line out with the change.
AS_JSON = {
    "sbir-dossier": "0e303d7093d94c57",
    "sbir-fill": "e5e4e5ddc8d6d1dd",
    "sbir-improve": "35897ba77ed2fe25",
    "sbir-research": "c11a723be6987d4d",
    "sbir-review": "19d296baec1f0b43",
    "sbir-reviewer": "2eb7dc749f35a0de",
    "sbir-solicitation": "af2330e1929c7e26",
    "sbir-template": "63a11bade06fb4f1",
}


@pytest.mark.parametrize("sid", AS_JSON)
def test_a_skill_says_in_markdown_what_its_json_file_said_to_the_letter(sid):
    now = remarks.read(ROOT / f"modules/sbir/skills/{sid}.md")
    assert AS_JSON[sid] in {hashlib.sha256(text.encode()).hexdigest()[:16] for text in (now, remarks.with_end(now))}
