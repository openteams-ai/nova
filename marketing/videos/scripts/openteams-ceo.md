# Nova: accountable work, from the schedule to the signature

- slug: openteams-ceo
- length: 270 s, within the 3 to 5 minutes asked for. The narration is about 470 words, about 3 minutes at 150 words a
  minute; the cards, pauses and typing on screen fill the rest. If a rehearsal runs past 300 s, cut scene 9 first, then
  scene 12's Track page (keep History).
- pack: openteams (overlay), with the dms module
- audience: the OpenTeams CEO, who wrote the whitepaper *The Distributed AI Economy* (Revision 9). The video shows
  that Nova puts the paper's accountability plane to work on a real process.
- promise: In Nova, agents work inside the organization's own quality system. A schedule starts the work, an agent
  drafts, people decide and sign, documents are revised under control, and every step is on the record. These are
  the whitepaper's Ops, Cogs, Gates and Tracks, in business words.
- story: one SBIR month walked through its workflows, the way the SBIR video did it (branch `video-sbir`). It starts
  with "Check for new topics" (openteams-sbir-monthly), then follows the month's SBIR batch (openteams-sbir-batch)
  from collected to released. After that it follows one submission (openteams-sbir-submission) from filling to the
  release of its documents, and one controlled document's revisions (dms-document). The five things the owner asked
  to see come up where they happen:
  - scheduled tasks and prompts: scene 4
  - agent-to-human collaboration: scenes 5 and 8
  - human-to-human collaboration: scenes 6, 7 and 9
  - edits to documents: scenes 7, 8 and 10
  - revision history and change management: scenes 10 to 12
- before recording: start from a fresh database with the openteams overlay and the laptop demo's real documents
  loaded (see the memory note on the laptop demo). The analyst agent runs for real, and the recording cuts while it
  works. The people, all with fictional names: Priya Singh (SBIR lead), Ethan Bouchard (SME), Chloe Campbell
  (a second engineer, who edits at the same time as Ethan), Sophie Tremblay (SBIR manager) and Daniel Roy (document
  controller). Switching from one person to another is a cut. The stage strip is nested: "Monthly check ›
  Batch › Submission". Use the dev clock, so that times on screen run forward. Have a released document with two
  revisions ready for scene 11.
- whitepaper tags: on each scene that matches a term from the paper, a slim lower third, clear of the content:
  "Whitepaper: <term>". Each scene lists its tag under "lower third".

## Scene 1: Who's speaking, and the problem

- sign in as: none (a story card)
- page: a story card (problem)
- shots:
  1. The presenter's name, with one line under it: `[EDIT: e.g. "Quality systems and systems engineering"]`.
  2. The title "Can you trust the work?", then three lines that build as the narration names them: "Controlled
     documents.", "Signed decisions.", "An audit trail."
  3. The foot, on the last sentence: "Now agents do work too."
- callouts: none
- narration: "`[EDIT: one sentence on you, e.g. "I've spent my career in quality systems and systems engineering."]`
  Quality systems answered one question for people, long ago... can you trust the work? Controlled documents.
  Signed decisions. An audit trail. Now agents do real work too... and they need the same answer. That's what I mean
  by organizational AI: agents inside the quality system, not beside it."
- backed by: no product claim. Scene 2 is where the claims start.

## Scene 2: The turn, in Nova's words

- sign in as: none (a story card)
- page: a story card (map)
- shots:
  1. Two columns, one row per sentence: "Workflows" with "Ops" beside it, "Agents" with "Cogs", "Checks" with
     "Guards", "Decisions" with "Gates", and "History and audit" with "Tracks". The left column, the business words,
     is in the series' type. The right column, the whitepaper's words, is smaller and muted.
  2. On the last sentence, a line under the columns: "One core. Document control is a module. SBIR is OpenTeams'
     own overlay."
- callouts: none
- narration: "Here's the same idea in Nova. I use business words... but each one is a term from the whitepaper.
  Workflows are Ops. Agents are Cogs. Checks are Guards, decisions are Gates, and the history is the Track. Nova's
  core knows nothing about any one business. This process is our own overlay."
- backed by: tests/test_core_is_neutral.py (the core says no word of any module); docs/overlays.md (the layers:
  core, modules, base, overlay); modules/dms (document control); overlays/openteams (the SBIR types, workflows and
  skills).

## Scene 3: The map

- sign in as: none (a story card)
- page: a story card (map)
- shots:
  1. Three linked workflows, one stage lighting per sentence. "Check for new topics": Nova, "on the 1st, at 9:00".
     "SBIR batch": the agent reviews, then a person keeps the review and assigns the topics. "Submission": the agent
     fills, a person finishes, then two people sign.
  2. The line under the map, on the last sentence: "Agents draft. People decide and sign. Nova keeps the record."
- callouts: none
- narration: "Every month, a check opens a batch of new SBIR [SIB-er] topics. The analyst agent reviews them...
  Priya, our SBIR lead, keeps the review and assigns the topics. Each topic assigned becomes a submission: the agent
  fills it, people finish it, and two people sign."
- backed by: overlays/openteams/workflows/openteams-sbir-monthly.json (`schedule` "monthly 1 09:00", action
  `openteams.sbir-open-batch`); openteams-sbir-batch.json (states drafting, to-keep, under-review; edge "Accept the
  batch" runs `openteams.sbir-accept-batch`); openteams-sbir-submission.json (filling, drafting, then the gates
  review and controller).
- lower third: "Whitepaper: three Ops, handing work on"

## Scene 4: On a schedule, with a controlled prompt

- sign in as: priya (Priya Singh, SBIR lead)
- page: Settings → Workflows → "Check for new topics", then Settings → Skills → "Review a month's new topics against
  what the company has done"
- shots:
  1. The workflow's page. Hold on its schedule (first sentence).
  2. The skill's page: its instructions, then the fields its answer must have (third sentence).
  3. Its version, and who approved it (last sentence).
- callouts:
  - [Automation] "Runs by itself on the 1st" on the schedule
  - [Agent at work] "The agent's prompt" on the skill's instructions
  - [Rule] "Changed only by an approved proposal" on the skill's version
- narration: "On the first of the month, the check runs by itself. Nobody has to remember. The agent's prompt is a
  skill: what to do, and the shape the answer must take. It's versioned. And the agent can't change it: a person
  proposes a change, and a policy owner approves it."
- backed by: openteams-sbir-monthly.json `trigger.schedule`; docs/workflows.md "Timing: due dates, deadlines and
  schedules"; overlays/openteams/skills/openteams-sbir-review.json; docs/customizing.md §3, the Skills row ("An
  agent never proposes a change to a skill or prompt block on its own profile: a person does, and a second policy
  owner approves it"). The memory note on the owner approving alone (2026-12-15) applies to governance changes.
- lower third: "Whitepaper: Op, triggered as a scheduled job · Frame"

## Scene 5: The agent drafts, and the lead decides

- sign in as: priya (Priya Singh, SBIR lead)
- page: Your work → "Read the review, then keep it, ask for another draft, or drop it", which opens the batch's Word
  document
- shots:
  1. A cut while the analyst works. Then the task in Priya's list (first sentence).
  2. The review in the batch's Word document, with the note above it saying an agent drafted it and no person has
     checked it yet. Scroll to a link to one of the company's own documents.
  3. The three moves: "Keep it", "Ask for another draft", "Drop it".
  4. In Comments, Priya types "@SBIR analyst agent which topic fits our MBSE [M-B-S-E] work best?". The agent's
     answer appears in the thread. This is a cut if the model is slow.
- callouts:
  - [Agent at work] "Drafted by the agent, not yet checked" on the note
  - [Agent at work] "Measured against our own documents" on the link to a company document
  - [Person decides] "Priya keeps it, asks again, or drops it" on the three moves
  - [Agent at work] "Ask it in the thread" on the agent's reply
- narration: "The analyst agent reads each topic against our own released documents... and drafts a review. It
  can't act on it. Its draft is marked unchecked... and Priya decides: keep it, ask for another, or drop it. And
  anyone can just ask. Mention the agent in a comment, and it answers in the thread."
- backed by: openteams-sbir-batch.json (summary: "an agent's is marked as not checked by a person"; edges "Keep
  it", "Ask for another draft", "Drop it"; sources are the company's released documents);
  overlays/openteams/scripts/sbir_drafts.py; docs/customizing.md "Mentioning an agent" (it answers in the thread, it
  reads only what its groups allow, and only a person brings an agent in).
- lower third: "Whitepaper: Cog drafts · Gate decides"

## Scene 6: The lead assigns the work

- sign in as: priya (Priya Singh, SBIR lead)
- page: the batch's Word document, at the table of topics
- shots:
  1. Priya picks Ethan Bouchard in a topic's Assignee drop-down (first sentence).
  2. Priya chooses "Accept the batch" and confirms. The table now shows the submission's key (second sentence).
- callouts:
  - [Person decides] "The pick is Priya's" on the Assignee cell
  - [Automation] "A submission, opened and assigned by name" on the new key in the table
- narration: "Priya picks who writes it, right in the document. When the batch is accepted... Nova opens a submission,
  writes its key into the table, and hands it to Ethan by name."
- backed by: openteams-sbir-batch.json edge "Accept the batch" (`dms.read-table-choices`,
  `openteams.sbir-accept-batch`, `dms.write-table`); docs/dms.md "A table field in a Word file, with people to choose
  in it (version 50)".

## Scene 7: Writing together

- sign in as: ethan (Ethan Bouchard, SME), with chloe (Chloe Campbell) in the same document from a second browser
- page: Your work → "Finish the submission's documents, then send them to management" → a document in the editor
- shots:
  1. The two of them editing the same document, each with their own cursor (first and second sentences).
  2. Ethan adds a comment in the file, "@Chloe Campbell can you check the budget?", and saves (third sentence).
  3. Cut to Chloe's notice (last sentence).
- callouts:
  - [Person decides] "Two people, one document, live" on the two cursors
  - [Automation] "Told when the save is kept" on Chloe's notice
- narration: "Ethan and Chloe write it together... in the same document, at the same time. It's Collabora, inside
  Nova, on our own server. A comment in the file can mention a colleague... and they're told when the save is
  kept."
- backed by: nova/web/office_pages.py (Collabora in Nova); docs/dms.md and docs/overlays.md on comments in Collabora files (an @
  in a file comment lists people; they're told when Nova keeps the save); the memory note "Comment in Collabora"; Collabora CODE in the image (AGENTS.md).
- lower third: "Whitepaper: Organizational Memory"

## Scene 8: What the agent couldn't know

- sign in as: ethan (Ethan Bouchard, SME)
- page: the same submission
- shots:
  1. A red {REQUIRES INPUT} mark in a document (first sentence).
  2. "Send to management", and the refusal in words (second sentence).
  3. Ethan fills in the field and sends it (last sentence).
- callouts:
  - [Agent at work] "Left for a person" on the red mark
  - [Rule] "Nothing goes on with a gap" on the refusal
- narration: "The agent filled the package from our documents. What it couldn't establish, it left in red, for a
  person. And Nova won't send it on while one gap is left."
- backed by: openteams-sbir-submission.json (summary: each gap is "marked {REQUIRES INPUT} in red"; "it is refused
  while any field is empty, still shows guidance, or is marked"); overlays/openteams/scripts/sbir_fill.py; docs/dms.md
  "Every field required (version 27)".
- lower third: "Whitepaper: Guard"

## Scene 9: Sent back, then signed

- sign in as: sophie (Sophie Tremblay, SBIR manager)
- page: Your work → "Review the submission for management, then approve it or send it back"
- shots:
  1. Sophie chooses "Send back to the SME" and types a short reason (first sentence).
  2. A cut to Ethan: the note in the record's comment thread (second sentence).
  3. A cut: it's back with Sophie, who chooses "Approve it for the agency" and signs (last sentence).
- callouts:
  - [Person decides] "A send-back is a note" on the reason
  - [Person decides] "An approval is signed" on the signature
- narration: "Sophie sends it back, with a note. The note lands on the thread, and Ethan's told. When it's right...
  Sophie approves it, and that's a signature."
- backed by: openteams-sbir-submission.json edges "Send back to the SME" (`record.comment`) and "Approve it for the
  agency"; the memory note "Declining is unsigned" (send back is unsigned, with a comment; approvals are signed).
- lower third: "Whitepaper: Gate"

## Scene 10: Released under document control

- sign in as: daniel (Daniel Roy, document controller)
- page: Your work → "Approve the submission's documents for release" → a document in the editor
- shots:
  1. Daniel types into the text, and the save is refused: "In review, only comments are kept." (first sentence).
  2. Daniel adds a comment instead (second sentence).
  3. "Approve the documents for release", signed. The documents are released (last sentences).
- callouts:
  - [Rule] "In review: comments only" on the refusal
  - [Rule] "Never whoever wrote it" on the approval
  - [Automation] "Every document released" on the documents' status
- narration: "In review, the documents are locked. Daniel can comment... but not change a word. Daniel didn't write any of it...
  so Daniel may sign. That's separation of duties. The signature releases every document in the package."
- backed by: docs/dms.md, under the dms-document workflow (`comment_by`, "In review, only comments are kept");
  openteams-sbir-submission.json gate `controller`, `not_by` ["record.editors", "record.sme", "manage"]; state
  `approved`, automation "Release the documents".
- lower third: "Whitepaper: Gate · Guard"

## Scene 11: Revisions

- sign in as: daniel (Daniel Roy, document controller)
- page: a released document with two revisions → the "Revisions" tab → the earlier revision
- shots:
  1. The Revisions tab, newest first, each with its release date (first sentence).
  2. The earlier revision: what has changed since, and the file read-only with a SUPERSEDED watermark (second
     sentence).
  3. "Revise", and its question "What changes, and why". Cancel (last sentence).
- callouts:
  - [Automation] "One revision in force, every one kept" on the tab
  - [Automation] "Marked superseded" on the watermark
  - [Person decides] "Every change starts with why" on the question
- narration: "One revision is in force... and every earlier one is kept, with what's changed since, marked
  superseded. And a new revision starts with a reason."
- backed by: docs/dms.md, under dms-document: "revisions" (the Revisions tab, the earlier revision's page, the
  SUPERSEDED watermark) and "Revise" ("What changes, and why", `revision_reason`).
- lower third: "Whitepaper: Frames are versioned, audited, owned"

## Scene 12: The proof

- sign in as: daniel (Daniel Roy, document controller)
- page: the submission → the "History" tab, then Settings → Audit → "Track"
- shots:
  1. History, scrolled from the agent's fills through the send-back to the two signatures. Each line says whether
     a person or the agent did it (first sentence).
  2. The organization's Track: every action, signed and chained (last sentence).
- callouts:
  - [Automation] "Person or agent, on every line" on History
  - [Automation] "Signed and chained" on the Track's header
- narration: "And nobody wrote this. Every draft, decision and signature, person or agent... signed and chained."
- backed by: nova/views_history.py and the record's History tab; nova/web/server.py, the `/track` page ("everything
  that happened, signed and chained"); nova/track.py.
- lower third: "Whitepaper: Track"

## Scene 13: The recap

- sign in as: none (a story card)
- page: a story card (recap)
- shots:
  1. Three columns that build one per sentence. People: decisions and signatures. The agent: a review, a filled
     package and an answer in a thread. Nova: a schedule, routing, checks, releases and the record. Count every
     number on the card from the walk as recorded.
  2. The line: "Accountable work, on our own infrastructure."
- callouts: none
- narration: "People decided and signed. The agent prepared. Nova did the rest... on our own infrastructure."
- backed by: the counts from the walk log.

## Scene 14: Close

- sign in as: none (a story card)
- page: a story card (close)
- shots:
  1. The series' end card: "Nova" / "Agents prepare. People decide. Nova does the rest."
     `[EDIT: the call to action line, or leave it blank]`
- callouts: none
- narration: ""
- backed by: STORY.md, "The close".

## UI gaps

none known. Walk it before recording: scenes 5 (the agent's reply in a comment thread) and 7 (two editors at once in
Collabora) haven't been filmed before.

## Open questions

1. **Who speaks scene 1?** Your own recorded voice, then the series' narrator from scene 2 on? Or the narrator for
   all of it, in which case scene 1 changes from "I" to your name.
2. **Names.** These are the old SBIR video's fictional names, plus Daniel Roy. Keep them?
3. **Whitepaper lower thirds.** They're new to the series. Keep them, or move the mapping to scene 2's card only?
4. **"Track" on screen.** Settings → Audit has a page titled "Track", which is the whitepaper's word, while a record's
   tab says "History". Keep it on purpose, or rename it "Audit trail"? (See
   `marketing/videos/openteams-ceo-terms.md`.)
