"""The Helm chart's init container sets the organization up from exactly one of its name, an overlay and a seed. Needs ``helm`` (to
render the chart); skipped without it."""

import shutil
import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parent.parent / "deploy" / "helm" / "nova"
pytestmark = [pytest.mark.integration,   # helm
              pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")]


def render(*values) -> tuple[int, str]:
    sets = [a for v in ("image.repository=example/nova", *values) for a in ("--set", v)]
    done = subprocess.run(["helm", "template", "t", str(CHART), *sets], capture_output=True, text=True, timeout=120)
    args = [line.strip() for line in done.stdout.splitlines() if line.strip().startswith('args: ["init"')]
    return done.returncode, (args[0] if args else done.stderr)


def _chart(*values) -> str:
    sets = [a for v in ("image.repository=example/nova", *values) for a in ("--set", v)]
    return subprocess.run(["helm", "template", "t", str(CHART), *sets], capture_output=True, text=True, timeout=120,
                          check=True).stdout


def test_an_overlay_is_set_up_by_its_name():
    assert render("overlay=station") == (0, 'args: ["init", "--if-new", "--overlay", "station"]')


def test_an_organization_starts_without_an_overlay_by_its_name_and_time_zone():
    assert render("organization.name=Northside Station", "organization.timezone=America/Halifax") == \
        (0, 'args: ["init", "--if-new", "--name", "Northside Station", "--timezone", "America/Halifax"]')


def test_a_seed_takes_the_overlay_s_place_pinned_or_not():
    assert render("seed.path=/state/seed.h5") == (0, 'args: ["init", "--if-new", "--seed", "/state/seed.h5"]')
    assert render("seed.path=/state/seed.h5", "seed.sha256=abc123") == \
        (0, 'args: ["init", "--if-new", "--seed", "/state/seed.h5", "--sha256", "abc123"]')


@pytest.mark.parametrize("values, says", [
    (("overlay=station", "seed.path=/state/seed.h5"), "exactly one of organization.name"),
    (("overlay=station", "organization.name=Northside Station", "organization.timezone=UTC"), "exactly one of organization.name"),
    ((), "exactly one of organization.name"),
    (("organization.name=Northside Station",), "organization.name and organization.timezone go together"),
    (("overlay=station", "seed.sha256=abc123"), "seed.sha256 pins a seed")])
def test_neither_or_both_is_refused_in_words(values, says):
    code, out = render(*values)
    assert code != 0 and says in out


def test_an_overlay_or_a_seed_comes_in_on_a_volume_of_ones_own_with_the_image_as_it_is():
    """Rule: an organization is brought to Nova from outside, never built into its image. The volume is seen by the init
    container, which sets the organization up, and by Nova, which reviews a later version from it."""
    plain = _chart("overlay=/organization/station")
    mounted = _chart("overlay=/organization/station", "hub.extraVolumes[0].name=organization",
                     "hub.extraVolumes[0].persistentVolumeClaim.claimName=mine",
                     "hub.extraVolumeMounts[0].name=organization", "hub.extraVolumeMounts[0].mountPath=/organization")
    assert 'args: ["init", "--if-new", "--overlay", "/organization/station"]' in mounted
    init, hub = mounted.split("- name: init", 1)[1].split("- name: hub\n", 1)
    hub, volumes = hub.split("\n      volumes:\n", 1)
    for part in (init, hub):
        assert "mountPath: /organization\n" in part and "mountPath: /state" in part and "mountPath: /anchors" in part, part
    assert "claimName: mine" in volumes and "claimName: t-nova-state" in volumes, volumes
    assert "organization" not in plain.split("- name: hub\n", 1)[1]   # none given, none added
