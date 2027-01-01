"""The one way the tests run headless Chrome: find it, run a page in it, read what the page's script wrote into
``<pre id="out">``. Every browser test goes through ``chrome_say`` (or ``chrome_json``), so what happens when Chrome is
missing, will not run, or runs out of time is decided here once.

Chrome is *expected* where the workflow installs one (CI sets ``NOVA_TEST_CHROME``, and ``CI``): there a missing Chrome, a
Chrome that fails or times out, and a page that wrote nothing FAIL the test. Only where no Chrome is expected (a laptop
without one) does a test skip. A pass can never turn silently into a skip on CI.

Chrome needs its libraries on some machines: ``NOVA_TEST_CHROME_LIBS=<dir>`` is put on its ``LD_LIBRARY_PATH``.

The page runs under ``--virtual-time-budget``: its timers run as fast as the machine allows, and the budget ends the
run. Chrome draws no frames there (headless, no GPU), and may never fire what is timed by a frame: ``requestAnimationFrame``
callbacks, a ``<dialog>``'s close event, transitions, ``ResizeObserver`` and ``IntersectionObserver`` callbacks. A test
therefore never waits for one: it stubs ``requestAnimationFrame`` to a zero timer (``NO_FRAMES_JS``) where the code under test
asks for a frame, and waits on the state the code leaves, never on the event."""

from __future__ import annotations

import base64
import contextlib
import functools
import glob
import html as htmllib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import pytest

import conftest
from nova.web import assets
from standin import NotInStandin


def chrome_expected() -> bool:
    """True where a Chrome is to be had (CI, or a run that names one): its absence or failure is then a failure."""
    return bool(os.environ.get("NOVA_TEST_CHROME") or os.environ.get("CI"))


def _unavailable(why: str):
    if chrome_expected():
        pytest.fail(why + " (a Chrome is expected here: NOVA_TEST_CHROME or CI is set)", pytrace=False)
    pytest.skip(why)


def find_chrome() -> str | None:
    """The headless Chrome to use (NOVA_TEST_CHROME first), or None; where one is expected and none is found, the test fails."""
    if conftest.STANDIN and conftest._UNDER_WAY:   # said also where there is no Chrome: the test would be skipped, and nobody told that it lacks the mark
        raise NotInStandin("what a test with Chrome needs")
    named = os.environ.get("NOVA_TEST_CHROME")
    if named and not os.path.exists(named):
        pytest.fail(f"NOVA_TEST_CHROME names {named}, which is not there", pytrace=False)
    for c in [named, shutil.which("chromium"), shutil.which("google-chrome"), shutil.which("chrome-headless-shell"),
              *sorted(glob.glob(os.path.expanduser(
                  "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell")))]:
        if c and os.path.exists(c):
            return c
    if chrome_expected():
        pytest.fail("no headless Chrome found, and one is expected here (NOVA_TEST_CHROME or CI is set)", pytrace=False)
    return None


def _run(exe: str, url: str, tmp: str, tag: str, window, budget, timeout, shot) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if os.environ.get("NOVA_TEST_CHROME_LIBS"):
        env["LD_LIBRARY_PATH"] = os.environ["NOVA_TEST_CHROME_LIBS"]
    args = [exe, "--headless", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp}/u{tag}"]
    if window:
        args.append(f"--window-size={window[0]},{window[1]}")
    if budget:
        args.append(f"--virtual-time-budget={budget}")
    try:
        if shot:
            subprocess.run(args + [f"--screenshot={shot}", url], capture_output=True, timeout=timeout, env=env)
        return subprocess.run(args + ["--dump-dom", url], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _unavailable(f"Chrome did not run: {exc}")


def chrome_say(*, doc: str | None = None, url: str | None = None, window: tuple[int, int] | None = None,
               budget: int = 300000, timeout: int = 90, shot: str | None = None) -> str:
    """What the page's script wrote into ``<pre id="out">``: the page ``doc`` (a file) or the page at ``url``, run once in
    headless Chrome for ``budget`` ms of the page's time. Never run again: a page that wrote nothing is a failure to find
    at its source, not to try once more. Skips when no Chrome is expected and none runs; fails when one is expected, or
    when the page wrote nothing."""
    exe = find_chrome()
    if not exe:
        pytest.skip("no headless Chrome here")
    with tempfile.TemporaryDirectory() as tmp:
        if doc is not None:
            url = "file://" + os.path.join(tmp, "t.html")
            with open(os.path.join(tmp, "t.html"), "w", encoding="utf-8") as f:
                f.write(doc)
        assert url, "chrome_say needs a page or an address"
        ran = _run(exe, url, tmp, "0", window, budget, timeout, shot)
        if ran.returncode != 0:
            _unavailable(f"Chrome did not run (exit {ran.returncode}): " + ran.stderr[-300:])
        if '<pre id="out">' not in ran.stdout:  # Chrome ran: it is the page that is wrong, never a reason to skip
            pytest.fail("Chrome ran, but the page it dumped has no <pre id=out> (the page it was to reach never loaded); "
                        "its stderr ended: " + ran.stderr[-300:], pytrace=False)
        said = htmllib.unescape(ran.stdout.split('<pre id="out">', 1)[1].split("</pre>", 1)[0])
        if said.strip():
            return said
        stderr = ran.stderr
    pytest.fail(f"the page's script wrote nothing in {budget} ms of its time; Chrome's stderr ended: {stderr[-300:]}", pytrace=False)


def chrome_json(**kw):
    """``chrome_say`` read as JSON; a dict that says ``error`` fails the test with it."""
    got = json.loads(chrome_say(**kw))
    if isinstance(got, dict) and "error" in got:
        pytest.fail(f"the page's script failed: {got['error']}", pytrace=False)
    return got


# ------------------------------------------------------------------------------------------------ pages

# a frame the page asks for runs at once, as a zero timer: where Chrome draws no frame the callback is never made
NO_FRAMES_JS = "window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 0);"


@functools.cache
def app_css() -> str:
    """The app's stylesheet with its fonts inlined (``data:`` urls). The served stylesheet names its fonts relatively
    (``url(fonts/...)``, beside /static/app.css); in a test page loaded from a file or inlined those 404, and the page
    would be measured in whatever fonts the runner has. Here the test page has Nova's own, always."""
    def inline(m: re.Match) -> str:
        data = (assets.FONT_DIR / m.group(1)).read_bytes()
        return "url(data:font/woff2;base64," + base64.b64encode(data).decode() + ")"
    css = re.sub(r"url\(fonts/([\w.-]+\.woff2)\)", inline, assets.CSS)
    assert "url(fonts/" not in css, "a font of the stylesheet was not inlined"
    return css


def after_load(script: str) -> str:
    """``script`` as it is to run in a test page: on load, once every font of the page has loaded (so what it measures is
    drawn in Nova's fonts, and not in the runner's), as a timer's turn (an error in it reaches ``window.onerror``). A font
    that cannot load is said in ``<pre id=out>``."""
    return ("window.addEventListener('load', () => {"
            "Promise.all([...document.fonts].map((f) => f.load())).then(() => document.fonts.ready).then(() => {"
            "const bad = [...document.fonts].filter((f) => f.status !== 'loaded').map((f) => f.family + ' ' + f.status);"
            "if (bad.length) throw new Error('fonts not loaded: ' + bad);"
            "setTimeout(() => {" + script + "}, 0);"
            "}).catch((e) => { const o = document.getElementById('out'); if (o) o.textContent = JSON.stringify({error: String(e)}); });"
            "});")


# ------------------------------------------------------------------------------------------------ downloads
# ``--dump-dom`` shows a page and cannot say that a file was saved, so a download is watched through Chrome's DevTools
# protocol, over two pipes (``--remote-debugging-pipe``: descriptors 3 and 4, messages ended by a zero byte). Time is
# real here; every wait is for an event, with a deadline that only a broken page reaches.

_ONTO_3_AND_4 = ("import fcntl, os, sys\n"
                 "a, b = (fcntl.fcntl(int(fd), fcntl.F_DUPFD_CLOEXEC, 20) for fd in sys.argv[1:3])\n"
                 "os.dup2(a, 3); os.dup2(b, 4)\n"
                 "os.execv(sys.argv[3], sys.argv[3:])\n")


ANSWER = 60.0   # the seconds Chrome has for each thing asked of it, at least: a long lesson on a busy machine asks hundreds


class _DevTools:
    def __init__(self, exe: str, tmp: str, deadline: float, args: tuple = ()):
        theirs_in, self.out = os.pipe()
        self.inp, theirs_out = os.pipe()
        env = dict(os.environ)
        if os.environ.get("NOVA_TEST_CHROME_LIBS"):
            env["LD_LIBRARY_PATH"] = os.environ["NOVA_TEST_CHROME_LIBS"]
        self.proc = subprocess.Popen(
            [sys.executable, "-c", _ONTO_3_AND_4, str(theirs_in), str(theirs_out), exe, "--headless", "--disable-gpu",
             "--no-sandbox", "--remote-debugging-pipe", f"--user-data-dir={tmp}/profile", *args],
            pass_fds=(theirs_in, theirs_out), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)  # its own process group, so close() ends its children too
        os.close(theirs_in)
        os.close(theirs_out)
        self.deadline, self.buffer, self.events, self.n = deadline, b"", [], 0

    def quit(self) -> None:
        """Chrome ends as a person ends it, and writes what it keeps to the end (``--log-net-log``)."""
        self.call("Browser.close")
        self.proc.wait(max(1.0, self.deadline - time.monotonic()))

    def close(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait()
        os.close(self.out)
        os.close(self.inp)

    def _read(self, waiting_for: str) -> dict:
        while b"\0" not in self.buffer:
            left = self.deadline - time.monotonic()
            if left <= 0 or not select.select([self.inp], [], [], left)[0]:
                pytest.fail(f"Chrome: timed out waiting for {waiting_for}", pytrace=False)
            got = os.read(self.inp, 1 << 16)
            if not got:
                _unavailable(f"Chrome ended while waiting for {waiting_for}")
            self.buffer += got
        one, self.buffer = self.buffer.split(b"\0", 1)
        return json.loads(one)

    def _send(self, method: str, params: dict | None, session: str | None) -> int:
        self.n += 1
        # a test that goes on is never late: however long it has taken, what it asks next has its time to be answered
        self.deadline = max(self.deadline, time.monotonic() + ANSWER)
        message = {"id": self.n, "method": method, "params": params or {}, **({"sessionId": session} if session else {})}
        os.write(self.out, json.dumps(message).encode() + b"\0")
        return self.n

    def call(self, method: str, params: dict | None = None, session: str | None = None, *, leaving: bool = False) -> dict:
        """What Chrome answers. ``leaving``: the page may be left before it has answered (a form was sent), which is then answered
        ``{"left": True}`` and is no failure."""
        n = self._send(method, params, session)
        while True:
            got = self._read(method)
            if got.get("id") == n:
                if leaving and "navigated or closed" in str((got.get("error") or {}).get("message")):
                    return {"left": True}
                if "error" in got:
                    pytest.fail(f"Chrome: {method}: {got['error'].get('message')}", pytrace=False)
                return got.get("result") or {}
            self.events.append(got)

    def draw(self, tab: str) -> None:
        """Draws a frame of the page in ``tab``, by asking for a picture of it. Of a page that is being left (a link was
        clicked, a form was sent) Chrome never makes that picture, once the next page has taken its place: it answers that
        the page is not the active one, or not at all. Then there is nothing left to draw, and the next page is there."""
        n = self._send("Page.captureScreenshot", None, tab)
        while True:
            got = self._read("a frame of the page")
            if got.get("id") == n:
                if "error" in got and got["error"].get("message") != "Not attached to an active page":
                    pytest.fail(f"Chrome: no frame of the page: {got['error'].get('message')}", pytrace=False)
                return
            self.events.append(got)
            if got.get("method") == "Page.frameNavigated" and got.get("sessionId") == tab and not got["params"]["frame"].get("parentId"):
                return

    def event(self, method: str, where=lambda p: True) -> dict:
        while True:
            for i, got in enumerate(self.events):
                if got.get("method") == method and where(got.get("params") or {}):
                    del self.events[i]
                    return got.get("params") or {}
            self.events.append(self._read(method))


@contextlib.contextmanager
def chrome_tab(url: str, *, cookie: tuple[str, str] | None = None, window: tuple[int, int] | None = None,
               downloads: str | None = None, timeout: int = 180, args: tuple = ()):
    """A tab on ``url``, loaded, driven through DevTools (real keys, real time): yields ``(chrome, tab, run)``, ``run``
    evaluating a script in the page and returning its value. ``window``: the page's size. ``args``: Chrome's own, besides.
    Skips when no Chrome is expected and none is found."""
    exe = find_chrome()
    if not exe:
        pytest.skip("no headless Chrome here")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # a killed child may still be writing
        chrome = _DevTools(exe, tmp, time.monotonic() + timeout, args)
        try:
            if downloads:
                chrome.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": downloads,
                                                            "eventsEnabled": True})
            target = chrome.call("Target.createTarget", {"url": "about:blank"})["targetId"]
            tab = chrome.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            chrome.call("Page.enable", session=tab)
            if window:
                chrome.call("Emulation.setDeviceMetricsOverride", {"width": window[0], "height": window[1],
                                                                   "deviceScaleFactor": 1, "mobile": False}, tab)
            if cookie:
                chrome.call("Network.setCookie", {"name": cookie[0], "value": cookie[1], "url": url}, tab)
            chrome.call("Page.navigate", {"url": url}, tab)
            chrome.event("Page.loadEventFired")

            def run(script: str):
                got = chrome.call("Runtime.evaluate", {"expression": script, "awaitPromise": True,
                                                       "returnByValue": True, "userGesture": True}, tab)
                if "exceptionDetails" in got:
                    pytest.fail(f"the page's script failed: {got['exceptionDetails']}", pytrace=False)
                return got["result"].get("value")
            yield chrome, tab, run
        finally:
            chrome.close()


def chrome_download(url: str, *, click: str, status: str, done: str, into: str, cookie: tuple[str, str] | None = None,
                    timeout: int = 180) -> dict:
    """The page at ``url``, with ``click`` (a selector) pressed, and the file the browser then saves into ``into``.
    ``status``: the selector of the element that says how it is going; ``done``: how its words begin once it is done.
    Returns ``{name, path, during, after}``: the name the browser gave the file, where it is, and the status right after
    the press and at the end. Skips when no Chrome is expected and none is found."""
    with chrome_tab(url, cookie=cookie, downloads=into, timeout=timeout) as (chrome, _, run):
        says = f"document.querySelector({json.dumps(status)}).textContent"
        during = run(f"document.querySelector({json.dumps(click)}).click(); {says}")
        begun = chrome.event("Browser.downloadWillBegin")
        ended = chrome.event("Browser.downloadProgress",
                             lambda p: p["guid"] == begun["guid"] and p["state"] != "inProgress")
        assert ended["state"] == "completed", ended
        after = run("new Promise((go) => { const look = () => { const t = " + says + "; "
                    f"if (t.startsWith({json.dumps(done)})) go(t); else setTimeout(look, 20); }}; look(); }})")
    name = begun["suggestedFilename"]
    return {"name": name, "path": os.path.join(into, name), "during": during, "after": after}
