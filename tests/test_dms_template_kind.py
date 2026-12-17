"""A kind of Template a module defines (here an invented one, with no organization's words in it) is sent for review, released and
found by its title as a template is: the checks and the lookup go by the record's own type, not by the name Template."""
import shutil

import pytest

from conftest import M
from dmstree import build_dms, doc, read, release, space
from nova import pack as packmod
from nova.hub import Invalid


@pytest.fixture
def mods(tmp_path, monkeypatch):
    d = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR / "dms", d / "dms")
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    return d


def test_a_kind_of_template_is_sent_for_review_released(hub, mods):
    from test_links_permitted import install
    kind = mods / "site-kind"
    (kind / "types").mkdir(parents=True)
    (kind / "module.toml").write_text('[module]\nid = "site-kind"\nname = "Site kind"\nversion = "1"\nrequires = ["dms"]\n')
    (kind / "types" / "SiteTemplate.toml").write_text('id = "SiteTemplate"\nextends = "Template"\nlabel = "Site template"\nkey = "STK"\n')
    build_dms(hub)
    install(hub, "site-kind")
    where = space(hub)
    made = hub.create_record(M(hub, "sam"), "SiteTemplate", {"title": "Site pack", "owned_by": {"reference": f"DocumentSpace/{where['id']}"}, "keeper": "sam"})
    ref = f"SiteTemplate/{made['id']}"
    with pytest.raises(Invalid, match="holds nothing yet"):        # the check runs, and goes by this record: an empty one is still refused
        hub.update_record(M(hub, "sam"), ref, {"status": "review"})
    doc(hub, "sam", "Cover", ref)
    release(hub, ref)
    assert read(hub, ref)["status"] == "released"
