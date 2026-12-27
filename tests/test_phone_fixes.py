"""A record label's article: a small thing the phone walk-through found."""

from nova import schema


def test_a_record_label_takes_a_or_an_by_how_it_is_said():
    """Every message that names a record by its label asks ``schema.a_an`` (it said "a epic" once). The hub's own
    refusal is checked on a type with a vowel label in tests/test_rules.py."""
    assert schema.a_an("apple") == "an apple" and schema.a_an("trip") == "a trip" and schema.a_an("hour") == "an hour"
    import pathlib
    import re as _re
    root = pathlib.Path(__file__).parent.parent
    said = [f"{p.name}:{n}" for top in ("nova", "modules") for p in (root / top).rglob("*.py") for n, line in enumerate(p.read_text().splitlines(), 1)
            if _re.search(r"""f["'].*\ba \{[a-z]*\.?label(\.lower\(\))?\}""", line)]
    assert not said, f"a record's label after a bare 'a': {said} (use schema.a_an)"
