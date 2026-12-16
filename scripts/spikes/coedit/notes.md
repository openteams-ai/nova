# Spike: agents co-editing in Collabora (#193, phase P0)

Settles "To settle" 1 (how an agent joins a live session) and 4 (whose save it is). The scripts are throwaway; P1 builds
`nova/integrations/coedit.py` from what is learned here.

CODE under test: `collabora/code:26.04.5.2.1` (Collabora Online Development Edition 26.04.5.2, hash 42745e44dd), the
container `scripts/test-collabora.sh` makes. Only this one version was available, so "stable across an upgrade" is
reasoned, not measured.

## Run it

Needs the test Mongo (`scripts/test-mongo.sh`) and the test Collabora (`scripts/test-collabora.sh`). The WOPI host the spike
serves listens on a free high port on all interfaces and is reached from the container on the docker bridge address
(`SPIKE_BRIDGE`, default 172.17.0.1). Headless Chrome is `NOVA_TEST_CHROME` (or the playwright shell) with
`NOVA_TEST_CHROME_LIBS`.

    PYTHONPATH=tests:scripts/spikes/coedit .venv/bin/python -m pytest -p conftest -x -s \
        scripts/spikes/coedit/spike_coedit.py -k join_a_postmessage      # (a)
        ... -k join_b_websocket                                           # (b)
        ... -k attribution | cold_join | after_a_person                   # whose save

The spike uses the test hub fixtures (a scratch database, dropped with the test), the real `Wopi` class (`issue`, `handle`,
`commit`) and a draft `.docx` Document. The person is a headless Chrome on a host page that posts Collabora's editor form,
as Nova's editor page does. `harness.py` is the host, Chrome and measuring code; `wsclient.py` is a stdlib websocket client.

## Result: both ways work

| | (a) headless Chrome, PostMessage | (b) websocket to coolwsd |
|---|---|---|
| Person's page shows the edit live | Yes: tracked deletion and insertion, the comment card by the agent, the agent as a second view | Yes, same |
| Saved file holds `w:ins`, `w:del`, comment | Yes: 2 `w:ins`, 1 `w:del`, 1 comment, author "Scribe agent" (the member's name from CheckFileInfo) | Same |
| PutFile token on the agent's explicit save | the agent's | the agent's |
| Version made by `Wopi.commit` | `scribe-agent`, "Edited ... by Scribe agent" | same |
| Time to join | 0.8 to 7 s (first load of the page and of the document is slowest) | 0.2 to 0.5 s |
| Memory per agent | Chrome tree about 670 to 690 MB RSS (shared pages counted in each process); CODE +1 to 5 MB for the view | Python client +2.6 MB; CODE +0 to 1 MB for the view (+21 MB when it is the first view and the document loads) |
| API | Documented: PostMessage API (`Host_PostmessageReady`, `Send_UNO_Command`, `Action_Save`) | Internal: `coolclient 0.1`, `load url=...`, `uno .uno:...`, `save ...` text frames; the editor's own protocol, not in the integration docs |
| Needs | Chrome and its libs in the image (already shipped for tests; the Nova image would need it) | nothing beyond the stdlib |

(a) and (b) are both used with the same UNO commands: `.uno:TrackChanges` (a toggle: it is a document-wide setting, so it
turns track changes on for the person's view too, so P1 should read the state and restore
it after), `.uno:ExecuteSearch` (`SearchItem.Command` 0 find, then 2 replace) and `.uno:InsertAnnotation`.

## Whose save it is (settle 4)

- An explicit save is made with the session's own token: `Action_Save` (a) or `save ...` (b) makes a PutFile with the
  agent's token, so `Wopi.commit` makes the version as the agent, and the file's tracked changes carry the agent's name.
- An autosave is not under our control. Collabora wrote the autosave (about 22 to 25 s after the edit) with the person's
  token in two runs and the agent's in one; it is not "first in" or "last in". Observed: with a comment inserted the person's
  token carried it; without, the agent's. If nobody saves explicitly, the person's token is what makes the version (the
  person's explicit save carried the person's token, and `joined` held only them): the agent is then not an author.
- Autosave before the agent's save puts the person in `authors` of the agent's version (`['rana', 'scribe-agent']`) because
  `commit` names everyone who wrote the working copy. That is the existing "everyone who had it open" rule, so no change.
- When the agent's socket closes with no save, Collabora saved only by autosave (the person's token); nothing named the agent.
  So P1 must save explicitly, wait for the save to be answered (`Wopi.saves`), and only then leave.
- With no person in the session the agent is the only editor: its save and the closing UNLOCK carry its token.

## Findings that change P1

1. An agent cannot get a WOPI write session today. `Wopi.may_edit` needs `hub.may_write`, which for an agent needs
   `direct_writes` on its profile, and a draft's `edit_by` list (keeper, authors, controllers) does not name an agent.
   The spike lets one agent through both checks (patched in the fixture) to measure transport only. P1 has to decide how an
   agent's edit counts as "work it is given" (a `run_id`, as `require_writer` allows) so its profile need not have
   `direct_writes`, and who may start an edit on whose draft.
2. (a) loses commands silently: on a fresh browser profile Collabora's first-run tour covered the page, and the first run lost
   every command except `.uno:TrackChanges`. Clicking Skip and sending `Grab_Focus` fixed it. In production the agent's profile
   would carry `<kind>.onboardingTourSeen` as Nova's editor page sets it. Commands are fire and forget; P1 must read the
   results (`Inserted_Comment`, `Doc_ModifiedStatus`, `statechanged`) and the saved file, never assume.
3. (b) has a quicker, safer loop: replies such as `statechanged: .uno:TrackedChangeIndex=2` and `comment: {...}` come back
   on the socket, so a step's effect is readable (not tried: a search that finds nothing; P1 tests it).
4. The person sees "Scribe agent" as a second view in the avatar list (`Views_List`), and the agent's name on each change.

## Recommendation

Use (b) for P1, with (a) as the fallback the plan names, behind one small interface (`join`, `send_uno`, `save`, `leave`) so the
transport can be swapped. Reasons: about 250 times less memory, an order of magnitude faster to join, no Chrome in the Nova
image, and results readable on the socket. The cost is that the protocol is internal. Mitigations: pin the CODE version Nova
ships (it is pinned by digest already), keep a test against the test Collabora that runs this spike's scenario (CI already
has the container), and keep (a) working in the spike as the documented-API fallback when a CODE upgrade breaks (b). Neither
needs the plan's file-rewrite fallback.
