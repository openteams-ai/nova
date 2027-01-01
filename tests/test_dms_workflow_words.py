"""What approving says in document control (#792): no warning about a template's own empty fields, and one about a workflow that
never numbers a new revision."""
from nova.web.server import App  # noqa: F401

from conftest import M
from test_dms_templates import dms, fake, release, worksheet  # noqa: F401 - dms, fake are fixtures


def warned(hub, ref: str) -> list[str]:
    return hub.pack.providers["dms-still-to-fill"](hub.engine, {"record": ref}, None, M(hub, "amara"))


def test_approving_a_template_warns_nothing_of_its_own_empty_fields(dms, fake):  # noqa: F811
    hub = dms
    template = release(hub, "Project brief", worksheet(), approve=False)
    other = release(hub, "Brief for the move", worksheet(), template=False, approve=False)
    assert warned(hub, template) == []
    (line,) = warned(hub, other)
    assert "still has fields to fill" in line
