"""The module's workflows are written with gates (#603, ``test_gates_one_way.py``) and keep the same people off the same work as before."""

from test_gates_one_way import kept_off


def test_the_module_s_workflows_are_written_with_gates_and_keep_the_same_people_off_the_same_work():
    assert kept_off("sbir") == {
        "sbir-submission/control": (["record.editors", "record.sme", "manage"], False),
        **{f"sbir-batch/{w}": ([], True) for w in ("look", "look-again")},
        **{f"sbir-submission/{w}": ([], True) for w in ("pick", "await-template", "unsaved", "finish", "submit", "answer")}}
