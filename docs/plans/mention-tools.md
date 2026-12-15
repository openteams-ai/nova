# Mention tools: how CODE writes a comment's range (Phase 0 of #74)

Status: Phase 0 done 2026-12-15. Notes only; the plan itself is the "## Plan" comment on issue #74.

The run, the authors and the fixtures are those of `docs/plans/file-comment-threads.md` (#75): CODE `26.04.5.2`, driven
with the commands its own UI sends, saved and re-opened several times. The fixtures are in `tests/data/file-comments/`.

## D4: the range is written and paired, for a comment on a range

| Comment | docx | odt |
|---|---|---|
| on a word range | `<w:commentRangeStart w:id="N"/>` … `<w:commentRangeEnd w:id="N"/>` in `word/document.xml`. `N` is the same as the comment's `w:id` in `word/comments.xml` *in the same save* (the ids are renumbered each save, so pair them within one file). Then `<w:r><w:commentReference w:id="N"/></w:r>`. | `<office:annotation office:name="X">…</office:annotation>` then the commented words, then `<office:annotation-end office:name="X"/>`, paired by `office:name`. |
| on a point (no selection) | No range markers: only `<w:r><w:commentReference w:id="N"/></w:r>` where the comment is. | An `office:annotation` with no `office:name` and no `annotation-end`. |
| a reply | No range markers. Its reference run follows its thread's root's reference. | An `office:annotation` with `loext:parent-name`, right after the root's `annotation-end` (and earlier replies). It has no range of its own. |

The ranges survived every re-save unchanged (`code-first-save` vs `code-threads`, both formats). A resolved comment
keeps its range.

**Outcome: D4 holds, and the fallback is not needed for a comment on a range.**
- The passage is the text between the paired markers.
- A point comment has no passage (as the plan's test expects).
- A reply has none of its own. For a mention in a reply, the thread root's passage is the one to give.

## Reading the passage

- docx:
  - Walk `word/document.xml` in order. Collect the `w:t` text (and `w:tab`/`w:br` as `filetext` does) after
    `commentRangeStart w:id="N"` until `commentRangeEnd w:id="N"`.
  - The markers are siblings of runs inside a `w:p`. A range can span runs and paragraphs; CODE ends it with an empty
    `<w:r/>` before the end marker.
  - Limit: every range in these fixtures sits inside one paragraph. No file here has a range across paragraphs, so
    joining paragraphs (with `"\n"`, as `filetext` does) is the rule but is not proven on a CODE file.
  - Example (`code-threads.docx`):
    `<w:commentRangeStart w:id="0"/><w:r><w:t xml:space="preserve">The pump </w:t></w:r><w:r/><w:commentRangeEnd w:id="0"/>`.
- odt:
  - Walk `content.xml` in order. Collect the text after the `office:annotation` element with `office:name="X"` (not
    the annotation's own body: its `dc:creator`, `dc:date` and `text:p`) until `office:annotation-end office:name="X"`.
  - Other annotations inside the range are skipped the same way.
  - Example (`code-threads.odt`):
    `<office:annotation office:name="__Annotation__1728_712380519" …>…</office:annotation>The pump <office:annotation-end office:name="__Annotation__1728_712380519"/>`.
- The passages in the fixtures:

  | Comment | Passage |
  |---|---|
  | first comment | "The pump " |
  | point comment | none |
  | third comment | "The " |
