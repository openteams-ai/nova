"""The Helm chart's init container sets the organization up from exactly one of an overlay and a seed. Needs ``helm`` (to
render the chart); skipped without it."""

import shutil
import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parent.parent / "deploy" / "helm" / "nova"
pytestmark = pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")


def render(*values) -> tuple[int, str]:
    sets = [a for v in ("image.repository=example/nova", *values) for a in ("--set", v)]
    done = subprocess.run(["helm", "template", "t", str(CHART), *sets], capture_output=True, text=True, timeout=120)
    args = [line.strip() for line in done.stdout.splitlines() if line.strip().startswith('args: ["init"')]
    return done.returncode, (args[0] if args else done.stderr)


def test_the_default_sets_up_the_overlay():
    assert render() == (0, 'args: ["init", "--if-new", "--overlay", "openteams"]')


def test_a_seed_takes_the_overlay_s_place_pinned_or_not():
    assert render("overlay=", "seed.path=/state/seed.h5") == (0, 'args: ["init", "--if-new", "--seed", "/state/seed.h5"]')
    assert render("overlay=", "seed.path=/state/seed.h5", "seed.sha256=abc123") == \
        (0, 'args: ["init", "--if-new", "--seed", "/state/seed.h5", "--sha256", "abc123"]')


@pytest.mark.parametrize("values, says", [
    (("seed.path=/state/seed.h5",), "exactly one of overlay and seed.path"),
    (("overlay=",), "exactly one of overlay and seed.path"),
    (("seed.sha256=abc123",), "seed.sha256 pins a seed")])
def test_neither_or_both_is_refused_in_words(values, says):
    code, out = render(*values)
    assert code != 0 and says in out
