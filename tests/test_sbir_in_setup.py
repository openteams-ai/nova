"""With document control and SBIR installed, what no space holds is in Setup."""
from nova.panel import Here
from nova.setup_space import SETUP_REF
from test_sbir import firm  # noqa: F401  (a fixture)

FOUR = ["Agencies", "SBIR solicitation profiles", "Watched pages"]   # (this organization leaves training out)


def test_the_module_s_records_are_under_records_in_setup(firm):  # noqa: F811
    hub = firm
    lee = hub.member("priya")
    [setup] = [n for n in hub.panel(lee, Here(ref=SETUP_REF)).spaces if n.id == SETUP_REF]
    assert [hub.record_type(n.type).plural for text, rows in setup.parts if text == "Records" for n in rows] == FOUR
    agency = hub.create_record(lee, "Agency", {"name": "Department of Testing", "identifier": "DOT"})   # saved at once: no approval
    assert hub.found_where(hub.records.read("Agency", agency["id"])) == SETUP_REF
