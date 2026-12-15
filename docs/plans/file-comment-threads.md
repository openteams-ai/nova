# File comment threads: what Collabora CODE writes (Phase 0 of #75)

Status: Phase 0 done 2026-12-15. Notes only; the plan itself is the "## Plan" comment on issue #75. The comment ranges
(for #74) are in `docs/plans/mention-tools.md`.

## How it was run

- CODE `26.04.5.2` (`scripts/test-collabora.sh`, the container `nova-test-collabora`).
- A small WOPI host on the Docker bridge (`172.17.0.1`) served the file, and took each save. Two users: "Avery Tremblay"
  and "Jordan Leblanc" (fictional), so the authors come from `UserFriendlyName`.
- The editor was driven over CODE's own websocket with the messages its UI sends. The UI (`bundle.js` of this CODE)
  sends `.uno:InsertAnnotation` with `Author` and `Html` (text documents), `.uno:ReplyComment` with `Id` and `Html`/`Text`,
  `.uno:EditAnnotation` with `Id`, and `.uno:ResolveComment` with `Id`. Saves were `save dontSaveIfUnmodified=0`.
- Each step after the first opened the last save in a new session, so CODE imported it again from storage.
- Steps, each two seconds apart so the dates differ:
  1. Avery adds a comment on "The pump " (it holds a link to `/team/analyst-agent`, as a mention does), a comment on a
     point in line 2, and a comment on "The " in line 3. Save, then save again in the same session.
  2. Jordan replies to the first comment. Save.
  3. Avery replies to Jordan's reply, edits the point comment, and resolves the third. Save, then save again.
  4. Two more sessions that change nothing and save.
- Headless Chrome could not show the editor: it drew only the loading skeleton, because it draws no frames. So the
  threading checks below read CODE's own comment model, `commandvalues command=.uno:ViewAnnotations`. That is the list
  (with `id`, `parentId`, `author`, `resolved`, `dateTime`) that CODE's comment sidebar renders its threads from.

## D2: what stays the same across saves

| Value | docx | odt |
|---|---|---|
| comment id | `w:comment/@w:id`: **not stable**. Renumbered 0, 1, 2… in document order on every save. The point comment was `1`, then `2` after a reply was added before it, then `3`. | `office:annotation/@office:name`: written only on a comment that has a range or has a reply. A point comment and a last reply have none. A reply gained a name (`__Annotation__1734_…`) only once someone replied to it. Once written, it stayed the same. |
| paragraph id | `w14:paraId` on the comment's `w:p`: **not stable**. Renumbered `01000000`, `02000000`… in document order on every save, so it moves with `w:id`. | — |
| author | `w:comment/@w:author`: stable. | `dc:creator`: stable. |
| date | `w:comment/@w:date`: stable, whole seconds, `Z` (`2026-12-15T18:59:21Z`). An edit does not change it. | `dc:date`: stable, nanoseconds, no zone (`2026-12-15T18:59:42.451029102`). `coext:date-utc` beside it is stable too. An edit does not change either. |
| parent link | `w15:commentEx/@w15:paraIdParent` in `word/commentsExtended.xml`: always right, but its value is the parent's paraId *in that save*, so it is renumbered with it. | `office:annotation/@loext:parent-name` = the parent's `office:name`: stable. |
| resolved | `w15:commentEx/@w15:done="1"`. | `office:annotation/@loext:resolved="true"`. |
| text | Edited in place. | Edited in place. |

Two saves in a row, in one session or across sessions, gave the same values. No value in either format changed
without a change by a person.

**Key choice: D2 as planned.** Neither `w:id` nor `w14:paraId` can key a comment. Nor can the odt name, since many
comments have none. The key is a hash of the author, the date, the parent's key and the first 200 characters of the
text. Resolve the parent within the one file: `paraIdParent` → the comment whose `w14:paraId` it names (docx), and
`loext:parent-name` → the annotation whose `office:name` it names (odt).

What this means for keys:
- Resolving a comment keeps its key: done/resolved is not part of the key.
- Editing a comment gives it a new key, as the plan accepts.
- A docx date has whole seconds only. Two comments by one author in the same second, with the same words and the same
  parent, would share a key.

## The XML, as CODE writes it

docx, `word/comments.xml` (run properties left out):

```xml
<w:comment w:id="0" w:author="Avery Tremblay" w:date="2026-12-15T18:59:21Z" w:initials="">
  <w:p w14:paraId="01000000"><w:r><w:annotationRef/></w:r><w:r><w:t xml:space="preserve">Please check the rate </w:t></w:r>
    <w:hyperlink r:id="rId1"><w:r><w:t>@Analyst agent</w:t></w:r></w:hyperlink></w:p>
</w:comment>
<w:comment w:id="1" w:author="Jordan Leblanc" w:date="2026-12-15T18:59:29Z" w:initials="">
  <w:p w14:paraId="02000000"><w:r><w:annotationRef/></w:r><w:r><w:t>Reply from Jordan</w:t></w:r></w:p>
</w:comment>
```

- The link's address is in `word/_rels/comments.xml.rels` (`rId1` → `http://…/team/analyst-agent`, `TargetMode="External"`).
- A comment's paraId is the `w14:paraId` of its last `w:p`.

`word/commentsExtended.xml`: one `commentEx` per reply and per resolved comment. A top-level comment that is not
resolved has none.

```xml
<w15:commentEx w15:paraId="02000000" w15:paraIdParent="01000000"/>
<w15:commentEx w15:paraId="03000000" w15:paraIdParent="02000000"/>
<w15:commentEx w15:paraId="05000000" w15:done="1"/>
```

Other comment parts:
- CODE also writes `word/commentsIds.xml` (`w16cid:commentId w16cid:paraId=… w16cid:durableId=…`, durableId equal to
  the paraId) and `word/commentsExtensible.xml` (`w16cex:commentExtensible w16cex:durableId=… w16cex:dateUtc=…`).
- Both are renumbered with the paraIds, and Nova needs neither.

`word/document.xml`: a thread's references sit together, the root's first, then its replies' in order. Replies have no
range of their own.

```xml
<w:commentRangeStart w:id="0"/><w:r><w:t xml:space="preserve">The pump </w:t></w:r><w:r/><w:commentRangeEnd w:id="0"/>
<w:r><w:commentReference w:id="0"/></w:r><w:r><w:commentReference w:id="1"/></w:r><w:r><w:commentReference w:id="2"/></w:r>
```

odt, `content.xml`: a thread is the root, its `annotation-end`, then the replies in order.

```xml
<office:annotation office:name="__Annotation__1728_712380519" loext:resolved="false" coext:date-utc="2026-12-15T18:59:42.451081542Z">
  <dc:creator>Avery Tremblay</dc:creator><dc:date>2026-12-15T18:59:42.451029102</dc:date>
  <text:p><text:span>Please check the rate </text:span><text:span><text:a xlink:href="http://nova.example/team/analyst-agent" xlink:type="simple">@Analyst agent</text:a></text:span></text:p>
</office:annotation>The pump <office:annotation-end office:name="__Annotation__1728_712380519"/>
<office:annotation office:name="__Annotation__1734_712380519" loext:parent-name="__Annotation__1728_712380519" loext:resolved="false" coext:date-utc="…">
  <dc:creator>Jordan Leblanc</dc:creator><dc:date>2026-12-15T18:59:50.879395002</dc:date><text:p>Reply from Jordan</text:p>
</office:annotation>
<office:annotation loext:parent-name="__Annotation__1734_712380519" loext:resolved="false" coext:date-utc="…">
  <dc:creator>Avery Tremblay</dc:creator><dc:date>2026-12-15T18:59:55.126994382</dc:date><text:p>Reply to the reply from Avery</text:p>
</office:annotation>runs at forty litres a minute.
```

## A reply written on the server: CODE shows it threaded

A reply was written into a saved file by a script, as `filecomments.add_reply` would. The file was then opened in
CODE. Results:

- **CODE shows the reply threaded under its parent, with the given author and date**, in both formats. This held for a
  reply to a top-level range comment, to a reply (docx), and to a point comment (both formats).
- CODE kept the reply on its next save, in its own shape.
- **No fallback is needed.** The "Re: <first words>" top-level comment is not used.

What a reply needs, docx (three parts; `commentsIds.xml` and `commentsExtensible.xml` can stay as they are):

1. `word/comments.xml`: a new `<w:comment w:id="N" w:author="Analyst agent" w:date="2026-12-15T19:30:00Z" w:initials="…">`
   holding `<w:p w14:paraId="P"><w:r><w:annotationRef/></w:r><w:r><w:t xml:space="preserve">…</w:t></w:r></w:p>`.
   - `N` is one more than the largest `w:id`.
   - `P` is 8 hex digits, below `80000000`, and used by no other paragraph in the file.
2. `word/commentsExtended.xml`: `<w15:commentEx w15:paraId="P" w15:paraIdParent="<the parent's paraId>" w15:done="0"/>`.
3. `word/document.xml`: `<w:r><w:commentReference w:id="N"/></w:r>`, right after the last reference run of the
   parent's thread (the parent's own reference, then any reference runs that follow it).
   - Put right after the parent's own reference instead, CODE still threads the reply, but lists it before the earlier
     replies.

On the next save CODE renumbers `N` and `P` like the rest.

What a reply needs, odt (`content.xml` only):

```xml
<office:annotation loext:parent-name="<parent's office:name>"><dc:creator>Analyst agent</dc:creator>
  <dc:date>2026-12-15T19:30:00</dc:date><text:p>…</text:p></office:annotation>
```

- It goes after the parent's `office:annotation-end` (or right after the parent, if it has no range), and after any
  replies already there.
- If the parent has no `office:name` (a point comment, or the last reply), give the parent one (for example
  `office:name="__Annotation__nova_1"`). CODE reads that and keeps it. It needs no `annotation-end`.

## Fixtures (`tests/data/file-comments/`)

All are small files made by CODE (or by script from them), with fictional authors.

| File | What it holds |
|---|---|
| `code-first-save.docx`, `.odt` | Step 1: a range comment holding a link to `/team/analyst-agent`, a point comment, and a range comment. Nothing resolved. |
| `code-threads.docx`, `.odt` | After step 4: the same three, plus a reply by Jordan to the first and Avery's reply to that reply. The point comment is edited and the third is resolved. Compared with `code-first-save`, the docx `w:id`/`paraId` have moved, while the author, date and (unedited) text have not. |
| `agent-reply-written.docx`, `.odt` | `code-threads` with a reply by "Analyst agent" (2026-12-15T19:30:00) to the first comment, written by script as above. In docx it is placed after the thread's other replies. |
| `agent-reply-saved-by-code.docx`, `.odt` | That file after CODE opened and saved it: the reply is kept, threaded and renumbered. |
