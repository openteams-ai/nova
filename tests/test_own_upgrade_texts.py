"""Where a module changed an action or a gate that the organization has its own version of, the upgrade's review shows three texts: the
module's before, the module's now and the organization's (#769). The organization and the module are test_own_version.py's."""
import pytest

from nova import remarks, replaced
from nova.web.server import App
from test_module_actions import hub  # noqa: F401 - hub is a fixture
from test_module_kept import mods  # noqa: F401 - mods is a fixture
from test_own_gate import NO, SCRIPT, answering, module_gate, ours, proposed
from test_own_version import GREET, PY, TABLES, get, newer, python_module, stand_in
from conftest import M

CHANGED = GREET.replace('"theirs"', '"theirs, newer"')


def review(hub) -> str:
    return get(hub, "/modules/pump", "kai")


def test_the_three_texts_of_a_python_action_the_module_changed(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", CHANGED + TABLES)
    page = review(hub)
    assert "The module changed the action pump.hello: compare it with yours" in page
    before, now, mine = (page.split(f"<h4>{title}</h4>")[1].split("</pre>")[0] for title in ("The module’s before", "The module’s now", "Yours"))
    assert '"theirs"}' in before and '"theirs, newer"}' in now and '"ours"' in mine and "# gives back: said (string)" in now


def test_an_action_that_reads_as_before_says_only_that_other_code_changed(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", GREET + TABLES + "\nMORE = 1\n")
    page = review(hub)
    assert "reads as before. Other code of the module changed" in page and "<h4>The module’s now</h4>" not in page


def test_nothing_is_said_where_the_code_is_the_same_or_there_is_no_version_of_ones_own(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    newer(hub, mods, "3", CHANGED + TABLES)
    assert "compare it with yours" not in review(hub)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "4", GREET + TABLES)
    assert "Other code of the module changed" not in review(hub)


def test_an_action_the_module_moved_into_files_shows_the_files_as_now(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", "")
    d = mods / "pump" / "actions"
    d.mkdir(exist_ok=True)
    (d / "hello.json").write_text(remarks.dumps({k: v for k, v in PY.items() if k != "code"}))
    (d / "hello.py").write_text('def run(input):\n    return {"output": {"said": "from files"}}\n')
    page = review(hub)
    assert "from files" in page.split("<h4>The module’s now</h4>")[1].split("</pre>")[0]


def test_the_three_texts_of_a_gate_the_module_changed(tmp_path, mods):  # noqa: F811
    hub = module_gate(tmp_path, mods)
    answering(hub, NO)
    hub.approve(M(hub, "kai"), "gate", "pump-ready", proposed(hub))
    d = mods / "pump"
    (d / "module.json").write_text((d / "module.json").read_text().replace('"version": "2"', '"version": "3"'))
    (d / "pack.py").write_text((d / "pack.py").read_text().replace("the module says no", "the module says not yet"))
    page = review(hub)
    assert "The module changed the gate pump-ready: compare it with yours" in page
    before, now, mine = (page.split(f"<h4>{title}</h4>")[1].split("</pre>")[0] for title in ("The module’s before", "The module’s now", "Yours"))
    assert "the module says no" in before and "the module says not yet" in now and "ours says no" in mine and '"action": "ready"' in mine


def test_the_texts_are_not_shown_to_somebody_who_may_not_read_the_organizations_own_actions(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    newer(hub, mods, "3", CHANGED + TABLES)
    app, look = App(hub), hub.module_looked_at("pump")
    with hub.db:
        hub._create_member({"id": "installer", "kind": "installer"}, {"id": "helper", "kind": "agent", "name": "Helper agent", "sponsor": "kai", "roles": []})
    assert "compare it with yours" in app._three_texts_html(M(hub, "kai"), "pump", look)
    assert not app.may_read_actions(M(hub, "helper")) and app._three_texts_html(M(hub, "helper"), "pump", look) == ""


def test_where_the_new_function_cannot_be_found_the_review_says_to_read_the_code(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods)
    stand_in(hub, remarks.dumps(PY))
    built = ('def _made():\n    def act_hello(engine, run, step, params, actor):\n        return {{"said": "built"}}\n    return act_hello\n\n\n'
             'ACTIONS = {{"{mid}.hello": _made()}}\n')
    newer(hub, mods, "3", built + TABLES)
    now = review(hub).split("<h4>The module’s now</h4>")[1].split("</pre>")[0]
    assert "Not found by reading the new files: read the module’s code." in now


def test_an_action_that_gives_a_nest_of_values_says_why_no_version_can_stand_in(tmp_path, mods):  # noqa: F811
    hub = python_module(tmp_path, mods, code=GREET + TABLES.replace('"name": "said", "type": "string"', '"name": "said", "type": "json"'))
    assert "It gives back said as a nest of values, which an action of your own cannot give" in replaced.cannot(hub, "pump.hello")
