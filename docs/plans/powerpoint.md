# Full PowerPoint support (#120): Phase 0 spike notes

Run on 2026-12-18 against Collabora CODE 26.04.5.2.1 (the test container, `scripts/test-collabora.sh`; a second private
container was used for the browser check so other test runs did not move its WOPI host). The spike drove CODE over its own
websocket (`CoolSocket`, as `coedit.py` does) with a minimal WOPI host, and one headless Chrome run. These are local
real-CODE checks, per S5: CI runs no Collabora. Nothing here is wired into the product yet; Phase 1 starts after the
findings are posted on the issue.

| Check | Finding | Path |
|---|---|---|
| S1 blank .pptx | A stdlib-built blank (`nova/integrations/pptx_blank.py`: content types, rels, presentation, one master, one layout, a theme, one empty title slide) converts to PDF, opens in Impress, takes typed text, saves through WOPI. The saved file reopens in CODE and `filetext` reads the text (`Slide 1: Quarterly`). | Recommended path (stdlib builder). The checked-in-bytes fallback is not needed. |
| S3 .ppt | Discovery offers `ppt` edit, view and interactivepreview. A .ppt opened, took text and saved as a real .ppt (OLE2, not converted). With `UserCanWrite: false` CODE says `perm: readonly`. Also offered for edit: pptx, potx, ppsx, pptm, odp, otp; `pot` is view only. `editnew` exists for pptx, odp, otp. | Recommended: .ppt is handled as .doc and .xls are. Discovery says edit, so the tests assert edit, not read-only. |
| S4 shape names | Impress keeps `p:cNvPr/@name` on save (`fill_title`, `fill_owner` both kept; shape ids are renumbered, so a template must be found by name, never by id). Alt text (`descr`) is kept on an ordinary text box but is **dropped from a placeholder** (title, body) when CODE saves a .pptx. In an .odp the same text is kept as `svg:desc` on the placeholder. | Recommended `fill_` shape-name convention holds. Guidance in `descr` works for text boxes only: on a placeholder it survives only in a file never re-saved by CODE. Phase 3 documents this and reads `descr` where it is present; it does not need the `{fill_name}` fallback. |
| S4 structure commands | `extract-document-structure` on a pptx answers with no filter only: slide count, layout, per-object kind and paragraphs (`Title`, `Empty`, texts), with no shape names. `filter=contentcontrol` and other filters give an empty structure. `transform-document-structure` has no Impress commands (the library has none: a transform of a pptx is accepted and changes nothing). | Nova's own `pptx_fill` (stdlib), as recommended. Collabora cannot fill a presentation. |
| S6a UI_Mention | Not sent by Impress. In CODE's bundle every call of `handleMentionInput` (the comment box, the sidebar reply, the text input) is guarded by `docType === "text"`, i.e. Writer only; Impress and Calc never post `UI_Mention`. A comment can still be added in Impress. This was read from the shipped bundle; the comment box could not be typed into reliably under headless Chrome, so it was not observed live. | Fallback: state the limit on the editor bar. Superseded by #184: a mention is typed as plain `@Name` and Nova reads it (`PLAIN_KINDS` in `nova/filecomments.py`). |
| S6b pptx comment | A saved pptx holds each comment twice: legacy `ppt/comments/comment1.xml` (`p:cm` with `p:text`, plain) and `ppt/comments/modernComment_1.xml` (a plain `a:r` run). Authors are in `commentAuthors.xml` and `authors.xml`. Neither holds a link: a link in an imported comment loses its text (`please look   ok`). | Fallback. |
| S6c odp comment | An `.odp` comment is `officeooo:annotation` (not `office:annotation`). A `text:a` href put in one by other software survives a CODE round trip (its link text is dropped to a space). But Impress has no way to make one (no `UI_Mention`), and converting to pptx loses it. | Fallback: nothing for Nova to read as a link. Superseded by #184: plain `@Name` text in an .odp comment is read and notifies (`PLAIN_KINDS`). |

## What this means for the phases

- Phase 1: use `pptx_blank.blank()` from `collabora.blank_document("pptx")`; add `_MIME["ppt"]`.
- Phase 2: .ppt is tested as editable and kept as .ppt. CODE adds `docProps`, `presProps` and a `coext:pageGuid` extension on save; `filetext` reads the
  saved file unchanged.
- Phase 3: a field is a text shape named `fill_...`. Match by name, not id. Alt text guidance is read from `descr` when present
  and is lost on placeholders after a CODE save; the template check can say so. Placeholders keep their name.
- Phase 6: the editor-bar line ("@ in this file's comments tells no one. To tell someone, mention them in the comments on this
  record.") was planned for every kind whose comments `filecomments` cannot read. Since #184 (#75 P2b) `filecomments` reads
  plain `@Name` text in .pptx, .odp, .xlsx and .ods comments (`PLAIN_KINDS`) and notifies the person named, so those kinds need no
  such line. The owner decided on 2026-12-25 to say it for the kinds Nova does not read (.ppt, .doc, .xls and the rest):
  `UNREAD_HINT` in `nova/web/office_pages.py`, shown where `filecomments.reads` says no, never from a second list.

## Fixture

`tests/data/pptx-named-fields.pptx` is an invented two-shape slide (a title placeholder named `fill_title`, a text box named
`fill_owner`, each with alt text), built by hand as the input of the S4 check. Saved through Impress, the title's alt text is
the one CODE drops.
