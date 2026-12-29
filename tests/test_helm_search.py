"""The Helm chart's web search: off by default, SearXNG in Nova's pod with ``search.enabled``, or one the cluster already
runs with ``search.url``. Turning it on opens nothing else. Needs ``helm`` (to render the chart); skipped without it."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHART = ROOT / "deploy" / "helm" / "nova"
pytestmark = [pytest.mark.integration,   # helm
              pytest.mark.skipif(not shutil.which("helm"), reason="helm is not installed")]
OUTSIDE = "http://searxng.search.svc:8080"


def _helm(*values, chart=CHART):
    sets = [a for v in ("image.repository=example/nova", "overlay=station", *values) for a in ("--set", v)]
    return subprocess.run(["helm", "template", "t", str(chart), *sets], capture_output=True, text=True, timeout=120)


def _chart(*values, chart=CHART) -> str:
    done = _helm(*values, chart=chart)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _parts(chart: str) -> tuple[str, str, str, str]:
    """Nova's pod, cut up: (the init container, the hub container, the search container or "", the volumes)."""
    pod = chart.split("\n        - name: init\n", 1)[1].split("\n---\n", 1)[0]
    init, rest = pod.split("\n        - name: hub\n", 1)
    containers, volumes = rest.split("\n      volumes:\n", 1)
    hub, _, search = containers.partition("\n        - name: search\n")
    return init, hub, search, volumes


def _script(search: str) -> str:
    """The shell script the search container runs."""
    block = re.search(r"^ {10}args:\n {12}- \|\n((?: {14}.*\n|\n)+)", search, re.M).group(1)
    return re.sub(r"^ {14}", "", block, flags=re.M)


def test_search_is_off_by_default_and_then_nothing_of_it_is_rendered(tmp_path):
    plain = _chart()
    # an install made before search was in the chart, upgraded with `--reuse-values`: its values hold no `search`
    older = shutil.copytree(CHART, tmp_path / "nova")
    values = (older / "values.yaml").read_text()
    (older / "values.yaml").write_text(re.sub(r"^search:\n(?: .*\n)+", "", values, flags=re.M))
    assert not re.search(r"^search:", (older / "values.yaml").read_text(), re.M) and plain == _chart(chart=older)
    assert "NOVA_SEARCH_URL" not in plain and "searx" not in plain.lower() and "name: search" not in plain
    assert _parts(plain)[2] == ""


def test_search_runs_searxng_beside_nova_and_tells_nova_where():
    off, on = _parts(_chart()), _parts(_chart("search.enabled=true"))
    line = '            - { name: NOVA_SEARCH_URL, value: "http://127.0.0.1:8888" }\n'
    assert line in on[1] and on[1].replace(line, "").split("# SearXNG")[0].rstrip() == off[1].rstrip()
    assert on[0] == off[0]                  # the init container is as it was
    search = on[2]
    assert "image: example/nova:0.1.0\n" in search      # Nova's own image, which holds SearXNG
    assert "readOnlyRootFilesystem: true" in search and "allowPrivilegeEscalation: false" in search
    assert "drop: [ALL]" in search and "memory: 256Mi" in search
    assert "- { name: search-tmp, mountPath: /tmp }" in search and "- name: search-tmp\n          emptyDir:" in on[3]


def test_searxng_listens_on_loopback_only_with_the_start_script_s_settings():
    script = _script(_parts(_chart("search.enabled=true"))[2])
    settings = re.search(r"<<YML\n(.*?)^YML$", script, re.S | re.M).group(1)
    tapas = re.search(r'settings\.yml" <<YML\n(.*?)^YML$', (ROOT / "scripts" / "tapas-start.sh").read_text(), re.S | re.M).group(1)
    assert settings == tapas.replace("$SEARX_PORT", "8888")
    assert 'bind_address: "127.0.0.1"' in settings and "formats: [html, json]" in settings
    done = subprocess.run(["sh", "-n"], input=script, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr


def test_papers_come_after_the_web_s_pages_and_no_engine_outlasts_nova_s_wait():
    """The settings are the start script's too (above). Nova waits 20 seconds for a search, SearXNG for its slowest engine."""
    script = _script(_parts(_chart("search.enabled=true"))[2])
    engines = dict(re.findall(r"^  - \{name: (\w+), (.*)\}$", script, re.M))
    for papers in ("arxiv", "openalex"):
        assert "categories: [general, science]" in engines[papers] and "weight: 0.3" in engines[papers]
    assert "disabled: false" in engines["openalex"]             # off in SearXNG's own settings; arXiv is on
    assert "general" not in engines["crossref"] and "disabled: false" in engines["crossref"]
    assert float(re.search(r"timeout: ([\d.]+)", engines["crossref"]).group(1)) < 20     # 30 in SearXNG's own
    assert engines["duckduckgo"] == engines["wikidata"] == "disabled: true"
    assert engines["yahoo"] == "disabled: false"                # the web still answers when Google refuses
    assert "bing" not in engines                                # it answers a server with unrelated pages


def test_searxng_is_asked_from_inside_and_never_keeps_nova_from_its_visitors():
    """It listens on loopback, which the kubelet cannot ask, and a container that is not ready takes the whole pod out."""
    search = _parts(_chart("search.enabled=true"))[2]
    probe = search.split("livenessProbe:", 1)[1]
    assert "exec:" in probe and '"127.0.0.1", 8888' in probe and '"/healthz"' in probe
    assert "readinessProbe" not in search and "startupProbe" not in search
    assert "ports:" not in search


def test_searxng_is_given_no_secret_and_its_key_is_made_at_each_start():
    chart = _chart("search.enabled=true", "hub.envFrom[0].secretRef.name=keys", "hub.env.KESTRA_URL=http://k",
                   "hub.extraVolumes[0].name=mine", "hub.extraVolumeMounts[0].name=mine", "hub.extraVolumeMounts[0].mountPath=/mine")
    hub, search = _parts(chart)[1:3]
    for given in ("NOVA_SECRET", "NOVA_DATABASE", "secretRef", "KESTRA_URL", "mountPath: /state", "mountPath: /mine"):
        assert given in hub and given not in search, given
    assert "SEARXNG_SECRET=\"$(python -c 'import secrets; print(secrets.token_hex(32))')\"" in _script(search)


def test_a_searxng_one_runs_is_named_and_no_container_is_added():
    off, named = _parts(_chart()), _parts(_chart(f"search.url={OUTSIDE}"))
    line = f'            - {{ name: NOVA_SEARCH_URL, value: "{OUTSIDE}" }}\n'
    assert line in named[1] and named[1].replace(line, "") == off[1]
    assert (named[0], named[2], named[3]) == (off[0], "", off[3])


@pytest.mark.parametrize("values", [("search.enabled=true",), (f"search.url={OUTSIDE}",)])
def test_search_does_not_give_agents_the_internet(values):
    assert "NOVA_ALLOW_INTERNET" not in _chart(*values)
    keyed = _parts(_chart(*values, "hub.env.NOVA_ALLOW_INTERNET=1"))
    assert "- name: NOVA_ALLOW_INTERNET\n" in keyed[1] and "NOVA_ALLOW_INTERNET" not in keyed[2]


def test_a_proxy_is_given_to_searxng_alone():
    _, hub, search, _ = _parts(_chart("search.enabled=true", "search.env.HTTPS_PROXY=http://proxy:3128"))
    assert '- name: HTTPS_PROXY\n              value: "http://proxy:3128"\n' in search and "HTTPS_PROXY" not in hub


@pytest.mark.parametrize("values, says", [
    (("search.enabled=true", f"search.url={OUTSIDE}"), "set one of search.enabled"),
    (("search.enabled=true", "hub.env.NOVA_SEARCH_URL=http://x"), "take it out of hub.env"),
    ((f"search.url={OUTSIDE}", "hub.env.NOVA_SEARCH_URL=http://x"), "take it out of hub.env")])
def test_two_addresses_for_search_are_refused_in_words(values, says):
    done = _helm(*values)
    assert done.returncode != 0 and says in done.stderr
