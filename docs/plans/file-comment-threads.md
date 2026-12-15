# File comment threads: what Collabora CODE writes (Phase 0 of #75)

Status: Phase 0 done 2026-12-15, revised the same day after review (two keys, the first docx reply, placement,
dates, limits). Notes only; the plan itself is the "## Plan" comment on issue #75. The comment ranges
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

**Key choice: D2, refined to two keys (the hash stays).** Neither `w:id` nor `w14:paraId` can key a comment. Nor can
the odt name, since many comments have none. So each comment gets two hashes:

| Key | Hash of | Used for |
|---|---|---|
| **identity** | the author, the date and the parent's identity key (empty for a top-level comment). No text. | Parent links, the record-page anchor, and the target of `add_reply`. |
| **sent** | the identity key and the comment's text. | Sending a mention or a follow-up once: Nova keeps the sent keys it has acted on. |

- The values, exactly as written in the file (CODE keeps these strings byte for byte):
  - author: docx `w:comment/@w:author`; odt `dc:creator` text.
  - date: docx `w:comment/@w:date`; odt `dc:date` text (not `coext:date-utc`, which an older file may lack).
  - text: what `filecomments.comments_in` reads, per paragraph (`w:p` / `text:p`), paragraphs joined with `"\n"`, the
    ends trimmed, and kept up to `MAX_WORDS` (5000) characters: the whole kept text, so an edit anywhere in the comment
    gives a new sent key. XML escapes are decoded first (`&amp;` is `&`). Only the sent key holds the text.
- The hash: SHA-256 over the fields joined with `"\x1f"`, as UTF-8, written as the first 16 hex digits (both keys are
  16 hex characters); identity = H(author, date, parent identity), sent = H(identity, text).
- Resolve the parent within the one file: `paraIdParent` → the comment whose last `w14:paraId` it names (docx), and
  `loext:parent-name` → the annotation whose `office:name` it names (odt). Compute keys from the root down.
- What changes which key:
  - Resolving: neither (done/resolved is in neither key).
  - Editing a comment's own text: its sent key only, so the mention or follow-up may go once more. Its identity
    stays, so its replies keep their parent and the record page keeps its anchor.
  - Editing a parent's text: nothing below it changes, since a reply hashes only its parent's identity.
- `add_reply(file, parent identity, author, text)` returns the new reply's identity key. Recording the reply as sent
  uses its sent key, which the caller works out from that identity and the reply's text; it is the same as the
  reader's `sent_key`, so no second return value is needed.
- If no comment in the file has the given parent identity (the parent was deleted, or its author or date changed),
  `add_reply` writes nothing to the file. The reply goes to the record page instead, with the reason, on the same path
  D1 uses for a locked file.

## Thread order

- Order a thread's replies by where their references sit: `w:commentReference` order in `word/document.xml` (docx),
  `office:annotation` order in `content.xml` (odt). Break ties by date.
- Never by the order in `word/comments.xml`: in a file Nova wrote, the new comment is last there until CODE saves it.
  (`agent-reply-written.docx` lists the reply last in `comments.xml`, but its reference sits after the thread's other
  references, and CODE shows it last in the thread.)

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
- Both are renumbered with the paraIds. Nova reads neither, but writes an entry in each for its own replies (below).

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

A reply was written into a saved file by a script (`inject.py` in the spike), as `filecomments.add_reply` would. The
file was then opened in CODE, read back through `.uno:ViewAnnotations`, saved by CODE, and the saved file opened again.
Results:

- **CODE shows the reply threaded under its parent, with the given author and date**, in both formats, before and
  after its own save. This held for a reply to:
  - a top-level range comment that has replies (docx, odt);
  - a top-level comment with no reply yet, in a file with no `commentsExtended.xml` (docx), and the same in odt;
  - a reply to a reply, the last in its thread (docx, odt; in odt that parent had no name and was given one);
  - a point comment (odt only: there is no docx fixture for this case; it was given a name).
- A reply of two paragraphs, with `&`, `<`, `>` and `"` in it, came back as two paragraphs with those characters.
- **No fallback is needed.** The "Re: <first words>" top-level comment is not used.

### docx

`add_reply` does these steps, in this order:

1. If `word/commentsExtended.xml` is missing (a file where no comment has a reply or is resolved, such as
   `code-first-save.docx`), create it, with its type and its link:
   - the part: `<w15:commentsEx xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
     xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" mc:Ignorable="w15"></w15:commentsEx>`;
   - in `[Content_Types].xml`: `<Override PartName="/word/commentsExtended.xml"
     ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"/>`;
   - in `word/_rels/document.xml.rels`: `<Relationship Id="rIdK"
     Type="http://schemas.microsoft.com/office/2011/relationships/commentsExtended" Target="commentsExtended.xml"/>`,
     with `rIdK` an id not used in that file.
   - Seen in the spike: with the type and link written but the part itself missing, CODE listed the reply as a
     top-level comment. With all three, it threads. (Leaving out only the type or only the link was not tried.)
2. `word/comments.xml`: a new `<w:comment w:id="N" w:author="…" w:date="…" w:initials="…">` with one `w:p` per
   paragraph of the reply:
   - `N` is one more than the largest `w:id`.
   - Each `w:p` has its own `w14:paraId`: 8 hex digits, below `80000000`, used by no other paragraph in the file.
   - The first `w:p` starts with `<w:r><w:annotationRef/></w:r>`. Each paragraph's text is one
     `<w:r><w:t xml:space="preserve">…</w:t></w:r>`, XML-escaped (`&` `<` `>` `"`). The author is escaped the same way.
   - The comment's paraId is the `w14:paraId` of its **last** `w:p`. (CODE writes a paraId only on the last paragraph
     when it saves.)
3. `word/commentsExtended.xml`: `<w15:commentEx w15:paraId="<the reply's paraId>" w15:paraIdParent="<the parent's
   paraId>" w15:done="0"/>`.
4. `word/commentsIds.xml` and `word/commentsExtensible.xml`, when the file has them (CODE always writes both): an entry
   for the reply, `w16cid:commentId paraId=… durableId=…` and `w16cex:commentExtensible durableId=… dateUtc=…`, with
   `durableId` equal to its paraId.
   - CODE threads the reply without these. But CODE adds no entry on its save for a comment that has none, so without
     them the reply has no `durableId`/`dateUtc` for desktop Word. Written, CODE keeps them (renumbered) on its save.
5. `word/document.xml`: `<w:r><w:commentReference w:id="N"/></w:r>`, placed right after the last
   `w:commentReference` run, in document order, of any comment in the same thread (found through the parent links).
   - Put right after the parent's own reference instead, CODE still threads the reply, but lists it before the
     earlier replies.

On its next save CODE renumbers `N` and the paraIds like the rest.

### odt (`content.xml` only)

```xml
<office:annotation loext:parent-name="<parent's office:name>" coext:date-utc="2026-12-15T19:30:00Z">
  <dc:creator>Analyst agent</dc:creator><dc:date>2026-12-15T19:30:00</dc:date>
  <text:p>First reply &amp; &lt;checked&gt; &quot;rate&quot;</text:p><text:p>A second paragraph</text:p>
</office:annotation>
```

- One `text:p` per paragraph, XML-escaped.
- Place it after the last of: the thread root's `office:annotation-end`, and every `office:annotation` in the same
  thread (found through the parent links).
- If the parent has no `office:name` (a point comment, or the last reply), give it one: `__Annotation__nova_<n>`, with
  the smallest `n` not already used as an `office:name` or a `loext:parent-name` in the file. CODE reads that name and
  keeps it on save. It needs no `annotation-end`.
- `coext:date-utc` only when `content.xml` declares the `coext` namespace (CODE's files do). CODE kept it on save.

### Dates

- docx `w:date`: UTC, whole seconds, with `Z` (`2026-12-15T19:30:00Z`).
- odt `dc:date`: no zone and no fractions (`2026-12-15T19:30:00`), in UTC; and the same time in `coext:date-utc`
  with `Z`.
- CODE kept both strings exactly as written on its save, so the reply's identity key does not change.
- To an agent or a person, show odt times from `coext:date-utc` when it is there: CODE's own `dc:date` has no zone and
  nanoseconds (`2026-12-15T18:59:42.451029102`).

## Limits of this spike

- **Dates are proven stable for CODE saves only.** Desktop Word, LibreOffice desktop or Google Docs may rewrite
  `w:date` or `dc:date` on save (a zone, fractions, a local time). Then every identity key in the file changes, and
  Nova sees new comments. Not tested here.
- **No fixture has a range that spans paragraphs.** All ranges here sit inside one paragraph. The reading rule in
  `mention-tools.md` should cover the cross-paragraph case, but no file here proves it.
- **Same-second duplicates can collide.** docx dates have whole seconds. Two comments by one author, in the same
  second, under the same parent, share an identity key (and a sent key too if their text is the same). `add_reply`
  then answers the first of them in thread order.

## Fixtures (`tests/data/file-comments/`)

All are small files made by CODE, or by script from them, with fictional authors. In each pair, `-written` is the
file as the script wrote it and `-saved-by-code` is that file after CODE opened and saved it. In every
`-saved-by-code` file the reply is kept, threaded and renumbered, and re-opening it in CODE shows it threaded.

| File | What it holds |
|---|---|
| `code-first-save.docx`, `.odt` | Step 1: a range comment holding a link to `/team/analyst-agent`, a point comment, and a range comment. Nothing resolved. The docx has no `commentsExtended.xml`. |
| `code-threads.docx`, `.odt` | After step 4: the same three, plus a reply by Jordan to the first and Avery's reply to that reply. The point comment is edited and the third is resolved. Compared with `code-first-save`, the docx `w:id`/`paraId` have moved, while the author, date and (unedited) text have not. |
| `agent-reply-written`, `-saved-by-code` (`.docx`, `.odt`) | `code-threads` with a reply by "Analyst agent" (2026-12-15T19:30:00) to the first comment, after the thread's other replies. |
| `agent-reply-first-written`, `-saved-by-code` (`.docx`, `.odt`) | `code-first-save` with a two-paragraph reply holding `& < > "` to the first comment. In docx this is the first reply in the file, so `commentsExtended.xml`, its content type and its relationship are created. |
| `agent-reply-to-reply-written`, `-saved-by-code` (`.docx`, `.odt`) | `code-threads` with a reply to Avery's reply to the reply (the last in the thread). In odt that parent had no name and is given `__Annotation__nova_1`. |
| `agent-reply-point-written`, `-saved-by-code` (`.odt`) | `code-threads` with a reply to the point comment, which is given the name `__Annotation__nova_1`. |
