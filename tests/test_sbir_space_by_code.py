"""The month's spaces, which code makes, are given the standard three specifications where several are in force (#785)."""
from builders.sbir import sbir_code
from test_module_starts_with import _install, hub as station  # noqa: F401 - a fixture
from test_space_by_code import STANDARD, second, used


def test_the_first_sbir_month_makes_its_spaces_with_the_standard_three(station):   # noqa: F811
    owner = _install(station, "dms", "sbir")
    second(station)
    code = sbir_code(station)
    cfg = code.config.settings(station)
    for which in ("space", "templates_space"):
        work = code.pages.ensure_space(station, owner, cfg, which=which)
        assert used(station, f"Space/{work['id']}") == STANDARD
