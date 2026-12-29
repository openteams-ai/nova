"""The Helm chart's Frames registry: off by default, its address in ``frames.url``, its credential a file from a Secret the installer
makes, seen by Nova alone. Needs ``helm`` (to render the chart); skipped without it."""

import re
import shutil

import pytest

from test_helm_search import CHART, _chart, _helm, _parts

pytestmark = [pytest.mark.integration,   # helm
              pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")]
URL = "http://frames.frames.svc:8080/mcp"


def test_frames_are_off_by_default_and_then_nothing_of_them_is_rendered(tmp_path):
    plain = _chart()
    older = shutil.copytree(CHART, tmp_path / "nova")   # an install made before, upgraded with its old values
    values = (older / "values.yaml").read_text()
    (older / "values.yaml").write_text(re.sub(r"^frames:\n(?: .*\n)+", "", values, flags=re.M))
    assert not re.search(r"^frames:", (older / "values.yaml").read_text(), re.M) and plain == _chart(chart=older)
    assert "NOVA_FRAMES" not in plain and "frames" not in plain


def test_the_registry_is_named_to_nova_and_its_credential_is_a_file_of_the_secret():
    off, on = _parts(_chart()), _parts(_chart(f"frames.url={URL}", "frames.tokenSecret.name=nova-frames", "search.enabled=true"))
    assert f'- {{ name: NOVA_FRAMES_URL, value: "{URL}" }}' in on[1]
    assert '- { name: NOVA_FRAMES_TOKEN_FILE, value: "/run/frames/token" }' in on[1]
    assert "- { name: frames-token, mountPath: /run/frames, readOnly: true }" in on[1]
    assert "secret: { secretName: nova-frames, items: [{ key: token, path: token }] }" in on[3]
    assert on[0] == off[0] and "frames" not in on[2]   # neither the init container nor SearXNG is given it
    assert "NOVA_FRAMES_TOKEN," not in on[1]


def test_a_registry_that_asks_for_no_credential_mounts_none():
    on = _chart(f"frames.url={URL}")
    assert "NOVA_FRAMES_URL" in on and "frames-token" not in on and "NOVA_FRAMES_TOKEN_FILE" not in on


@pytest.mark.parametrize("values, says", [
    (("frames.tokenSecret.name=nova-frames",), "set frames.url"),
    ((f"frames.url={URL}", "hub.env.NOVA_FRAMES_URL=http://x"), "take NOVA_FRAMES_URL out of hub.env"),
    ((f"frames.url={URL}", "hub.env.NOVA_FRAMES_TOKEN=x"), "take NOVA_FRAMES_TOKEN out of hub.env")])
def test_what_does_not_go_together_is_refused_in_words(values, says):
    done = _helm(*values)
    assert done.returncode != 0 and says in done.stderr
