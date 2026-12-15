# Nova: organizational AI, from the schedule to the signature

- slug: openteams-ceo
- length: 285 s, within the 3 to 5 minutes asked for. The narration is about 520 words, about 3.5 minutes at 150 words a
  minute; the cards, pauses and typing on screen fill the rest. If a rehearsal runs past 300 s, cut scene 8 first, then
  scene 11's Track page (keep History).
- pack: openteams (overlay), with the dms module
- audience: the OpenTeams executive team, including the author of the whitepaper *The Distributed AI Economy*
  (Revision 9). Someone else presents the video for us, so the narration has to carry it without anyone explaining.
- promise: Nova is organizational AI. It takes a process the business already runs and makes it better with agents,
  without adding risk. A schedule starts the work, an agent drafts from the organization's own approved documents,
  people work together and decide, and when requirements change the documents are revised, not rewritten. These are
  the whitepaper's ideas (Frames, Cogs, Ops, Gates, Tracks), built in the words a business already uses: an iteration
  on the paper, not an alternative to it.
- story: one SBIR solicitation walked through its workflows, the way the SBIR video did it (branch `video-sbir`).
  It starts with "Check for new topics" (openteams-sbir-monthly), then follows the SBIR batch
  (openteams-sbir-batch) and one submission (openteams-sbir-submission) up to the release of its documents. Then
  the solicitation changes, and a template is revised under document control (dms-document). Where each highlight
  of the brief comes up:
  - organizational AI framing, and the whitepaper: scenes 1 and 2
  - scheduled tasks that prompt people: scenes 4 and 10
  - agent-to-human comments: scene 5
  - human-to-human collaboration, split screen: scenes 6 and 7
  - a solicitation's stages (RFI [R-F-I], draft RFP [R-F-P], final RFP), with revision history and change
    management: scene 10
  - signatures and audit: scenes 9 and 11
- before recording: start from a fresh database with the openteams overlay and the laptop demo's real documents
  loaded (see the memory note on the laptop demo). Use a strong hosted model for the analyst agent, so its review and
  fill read well on screen. The recording cuts while the agent works. The people, all with fictional names:
  - Sarah Martin, SBIR lead;
  - Ethan Bouchard, SME;
  - Chloe Campbell, a second engineer, who edits at the same time as Ethan;
  - Sophie Tremblay, SBIR manager;
  - Daniel Roy, document controller.

  Switching from one person to another is a cut. Scene 7 is recorded as a split screen: two browsers side by side,
  signed in as two people. The stage strip is nested: "Monthly check › Batch › Submission". Use the dev clock, so
  that times on screen run forward. Released before recording: the SBIR submission template, at revision 1.
- look: light themes throughout. Every person's Appearance is set to Light before recording, so Nova's pages and
  Collabora are light whatever the recording machine prefers. The story cards, the map, the lower thirds and the
  closing are drawn on a light ground too (the video's `theme = "light"` setting), not the series' dark navy.
- whitepaper tags: on each scene that matches a term from the paper, a slim lower third, clear of the content:
  "Whitepaper: <term>". Each scene lists its tag under "lower third".

## Scene 1: Where Nova comes from, and the problem

- sign in as: none (a story card)
- page: a story card (problem)
- shots:
  1. The title "Nova", with one line under it: "Built from years of ISO-compliant quality systems".
  2. The title "AI, one person at a time", then three lines that build as the narration names them: "Your own
     agent.", "Your own prompts.", "Your own answer."
  3. The foot, on the last sentence: "Organizational AI: one process, one approved context, every time."
- callouts: none
- narration: "Nova was built from years of developing ISO-compliant quality systems, where every document is
  controlled and every decision is signed. Businesses don't change their processes lightly... it's risky. Right now, everyone uses AI on their own. Their own
  agent, their own prompts, their own answer. Two people ask the same question, and get two different results...
  and nobody can check either one. Organizational AI is different. The agent works inside the business's own process,
  from the business's approved documents, the same way every time."
- backed by: no product claim. Scene 2 is where the claims start.

## Scene 2: The paper's ideas, in business words

- sign in as: none (a story card)
- page: a story card (map)
- shots:
  1. Two columns, one row per sentence. Each row has a business word on the left and the whitepaper's word on the
     right:

     | Business word | Whitepaper |
     |---|---|
     | Released documents | Frames |
     | Agents | Cogs |
     | Workflows | Ops |
     | Decisions | Gates |
     | History | Tracks |

     The left column is in the series' type. The right column is smaller and muted.
  2. On the last sentence, a line under the columns: "One core. Document control is a module. SBIR is one overlay."
- callouts: none
- narration: "Nova builds the ideas in our whitepaper, in the words a business already uses. Frames are the company's
  released documents: reviewed, approved and versioned, so the agent's context doesn't contradict itself. Agents are
  Cogs. Workflows are Ops, decisions are Gates, and the history is the Track. And the core knows nothing about SBIR
  [SIB-er]... it's one process, built on top."
- backed by: tests/test_core_is_neutral.py (the core says no word of any module); docs/overlays.md (the layers: core,
  modules, base, overlay); docs/dms.md (released, superseded, revisions); openteams-sbir-submission.json `filling`
  (`sources: ["type:Document@in_use"]`: the agent reads the documents in force).

## Scene 3: The map

- sign in as: none (a story card)
- page: a story card (map)
- shots:
  1. Three linked workflows, one stage lighting per sentence:
     - "Check for new topics": Nova, "on a schedule";
     - "SBIR batch": the agent reviews, then a person keeps the review and assigns the topics;
     - "Submission": the agent fills, people finish it together, then two people sign.
  2. The line under the map, on the last sentence: "Agents draft. People decide and sign. Nova keeps the record."
- callouts: none
- narration: "Here's one process: SBIR proposals. A scheduled check finds new topics. The analyst agent reviews them,
  and Sarah, our SBIR lead, decides which to chase, and who writes each one. The agent drafts the submission, people
  finish it together, and two people sign."
- backed by: overlays/openteams/workflows/openteams-sbir-monthly.json (`schedule` "monthly 1 09:00", action
  `openteams.sbir-open-batch`); openteams-sbir-batch.json (states drafting, to-keep, under-review; the edge "Accept
  the batch"); openteams-sbir-submission.json (filling, drafting, then the gates review and controller).
- lower third: "Whitepaper: three Ops, handing work on"

## Scene 4: On a schedule, with the same prompt every time

- sign in as: sarah (Sarah Martin, SBIR lead)
- page: Settings → Workflows → "Check for new topics", then Settings → Skills → "Review a month's new topics against
  what the company has done"
- shots:
  1. The workflow's page. Hold on its schedule (first sentence).
  2. The skill's page: its instructions (third sentence).
  3. Its version, and who approved it (last sentence).
- callouts:
  - [Automation] "Runs by itself on the 1st" on the schedule
  - [Agent at work] "One approved prompt" on the skill's instructions
  - [Rule] "Changed only by an approved proposal" on the skill's version
- narration: "On the first of the month, the check runs by itself. Nobody has to remember. And the agent gets the same
  prompt every run. It's approved and versioned, so the only thing that changes is the topics."
- backed by: openteams-sbir-monthly.json `trigger.schedule`; docs/workflows.md "Timing: due dates, deadlines and
  schedules"; overlays/openteams/skills/openteams-sbir-review.json; docs/customizing.md §3, the Skills row (a change to
  a skill is proposed by a person and approved by a policy owner).
- lower third: "Whitepaper: an Op, triggered on a schedule"

## Scene 5: The agent drafts, and you can talk to it

- sign in as: sarah (Sarah Martin, SBIR lead)
- page: Your work → "Read the review, then keep it, ask for another draft, or drop it", which opens the batch's Word
  document
- shots:
  1. A cut while the analyst works. Then the task in Sarah's list (first sentence).
  2. The review in the Word document, with the note above it saying an agent drafted it and no person has checked it
     yet. Scroll to a link to one of the company's own documents.
  3. Sarah selects a paragraph, adds a comment "@SBIR analyst agent why is this one a fit?", and saves. The agent's
     reply appears in the thread. `[EDIT: in the document's comment thread once #75 and #74 are fixed; until then,
     the same question in the record's Comments, which works today.]`
  4. The three moves: "Keep it", "Ask for another draft", "Drop it". Sarah chooses "Keep it".
- callouts:
  - [Agent at work] "Drafted by the agent, not yet checked" on the note
  - [Agent at work] "From our own released documents" on the link to a company document
  - [Agent at work] "Tag the agent, like a colleague" on the agent's reply
  - [Person decides] "Sarah decides" on the three moves
- narration: "The analyst agent reads each topic against our released documents, and drafts a review. It can't act
  on it. Its draft is marked unchecked. Sarah can tag the agent in a comment, like a colleague... and it answers in
  the thread. Then Sarah decides: keep it, ask for another draft, or drop it."
- backed by: openteams-sbir-batch.json (its summary: an agent's draft "is marked as not checked by a person"; the
  edges "Keep it", "Ask for another draft", "Drop it"); overlays/openteams/scripts/sbir_drafts.py; docs/customizing.md
  "Mentioning an agent" (an @ on the record is answered in that thread). An answer inside the file's own thread needs
  #75 and #74.
- lower third: "Whitepaper: a Cog drafts, a Gate decides"

## Scene 6: The lead assigns the work

- sign in as: sarah (Sarah Martin, SBIR lead)
- page: the batch's Word document, at the table of topics
- shots:
  1. Sarah picks Ethan Bouchard in a topic's Assignee drop-down (first sentence).
  2. Sarah chooses "Accept the batch". The table now shows the submission's key (second sentence).
- callouts:
  - [Person decides] "The pick is Sarah's" on the Assignee cell
  - [Automation] "A submission, opened and assigned by name" on the new key in the table
- narration: "Sarah picks who writes it, right in the document. When the batch is accepted, Nova opens the
  submission, builds its documents from our released template, and hands it to Ethan by name."
- backed by: openteams-sbir-batch.json edge "Accept the batch" (`dms.read-table-choices`,
  `openteams.sbir-accept-batch`, `dms.write-table`); docs/dms.md "A table field in a Word file, with people to choose
  in it (version 50)", and its part on documents made from a Word template (`dms.make-package`).

## Scene 7: Writing together, side by side

- sign in as: ethan (Ethan Bouchard, SME) on the left, chloe (Chloe Campbell) on the right, in a split screen
- page: Your work → "Finish the submission's documents, then send them to management" → the same document on both
  sides
- shots:
  1. The split screen. Ethan types on the left, and the words appear on the right (first sentence).
  2. Chloe edits a paragraph on the right, and it changes on the left (second sentence).
  3. Ethan adds a comment in the file, "@Chloe Campbell can you check the budget?", and saves. Chloe's notice
     appears on the right (last sentence).
- callouts:
  - [Person decides] "Two people, one document, live" across the two halves
  - [Automation] "Told when the save is kept" on Chloe's notice
- narration: "Ethan and Chloe write it together, in the same document, at the same time. No Word licences, and no
  copies in email: it's open source, inside Nova, on our own servers. And a comment can mention a colleague... who's
  told as soon as it's saved."
- backed by: nova/web/office_pages.py (Collabora in Nova); Collabora CODE in the image (AGENTS.md); docs/dms.md, on
  comments in office files (an `@` in a file comment names a member, who is told when Nova keeps the save).
- lower third: "Whitepaper: Organizational Memory"

## Scene 8: What the agent couldn't know

- sign in as: ethan (Ethan Bouchard, SME)
- page: the same submission
- shots:
  1. A red {REQUIRES INPUT} mark in a document (first sentence).
  2. "Send to management", and the refusal in words (second sentence).
- callouts:
  - [Agent at work] "Left for a person" on the red mark
  - [Rule] "Nothing goes on with a gap" on the refusal
- narration: "What the agent couldn't establish, it leaves in red, for a person. And Nova won't send the package on
  while one gap is left."
- backed by: openteams-sbir-submission.json (its summary: gaps are "marked {REQUIRES INPUT} in red", and sending "is
  refused while any field is empty, still shows guidance, or is marked"); overlays/openteams/scripts/sbir_fill.py;
  docs/dms.md "Every field required (version 27)".
- lower third: "Whitepaper: a Guard"

## Scene 9: Signed off and released

- sign in as: sophie (Sophie Tremblay, SBIR manager), then daniel (Daniel Roy, document controller)
- page: Your work → "Review the submission for management, then approve it or send it back", then "Approve the
  submission's documents for release"
- shots:
  1. Sophie chooses "Approve it for the agency" and signs (first sentence).
  2. A cut to Daniel. Daniel types into a document, and the save is refused: "In review, only comments are kept."
     (second sentence)
  3. "Approve the documents for release", signed. The documents are released (last sentence).
- callouts:
  - [Person decides] "A signed decision" on Sophie's signature
  - [Rule] "In review: comments only" on the refusal
  - [Rule] "Never whoever wrote it" on Daniel's approval
- narration: "Sophie approves it for the agency: a signed decision. In review, the documents are locked... Daniel can
  comment, but not change a word. Daniel didn't write any of it, so Daniel may release it."
- backed by: openteams-sbir-submission.json edges "Approve it for the agency" and "Approve the documents for
  release"; the gate `controller`, `not_by` ["record.editors", "record.sme", "manage"]; docs/dms.md, under the
  dms-document workflow (`comment_by`, "In review, only comments are kept").
- lower third: "Whitepaper: a Gate"

## Scene 10: The solicitation changes

- sign in as: none (a story card) for the first two shots, then sarah (Sarah Martin, SBIR lead)
- page: a story card (proposed), then the SBIR submission template's page → "Revisions"
- shots:
  1. A **proposed** card, marked "Proposed: not built yet" in its corner, in three steps:
     - a solicitation record's "Source" field, holding the agency's page address;
     - "Checked every day";
     - "The page changed: Sarah has a task: Update the template for the final RFP".
  2. Under it, the stages as a line, the current one lit: "RFI › draft RFP › final RFP".
  3. Cut to the live app. The submission template's page → "Revise", and its question "What changes, and why":
     Sarah types "Final RFP: new page limits" (fourth sentence).
  4. The Revisions tab: revision 2 released, revision 1 marked superseded, each with its date (fifth sentence).
  5. Revision 1 opened: read-only, watermarked SUPERSEDED (last sentence).
- callouts:
  - [Automation] "Proposed: watch the agency's page" on the card
  - [Person decides] "Every change starts with why" on the question
  - [Automation] "One revision in force" on the Revisions tab
  - [Automation] "Every earlier one kept" on the watermark
- narration: "Solicitations change: from an RFI, to a draft RFP, to the final one. Next, Nova will watch the agency's
  page, and give Sarah a task the day it changes. We haven't built that yet. When it changes, Sarah revises the
  template... and says why. It's reviewed and released as revision two, and every new submission uses it. Nothing is
  rewritten from scratch... and revision one is kept, marked superseded."
- backed by: the card is proposed, not built (see UI gaps). The rest: docs/dms.md, under dms-document: "Revise" ("What
  changes, and why", `revision_reason`), "released" (in force until revised; while it's revised, readers see the
  revision in force) and "revisions" (the Revisions tab; an earlier revision read-only, watermarked SUPERSEDED);
  overlays/openteams/scripts/sbir_templates.py (a document is made from the latest released revision of a template).
  Tested on all three paths while a newer revision is a draft: tests/test_dms_copy_tree.py ("Use this template"),
  tests/test_openteams_sbir_templates.py (the overlay's helper) and tests/test_dms_make_package.py
  (`dms.make-package`, PR #160, which also checks `made_from_revision`).
- lower third: "Whitepaper: Frames, versioned and approved"

## Scene 11: The proof

- sign in as: daniel (Daniel Roy, document controller)
- page: the submission → the "History" tab, then Settings → Audit → "Track"
- shots:
  1. History, scrolled from the agent's fill to the two signatures. Each line says whether a person or the agent did
     it (first sentence).
  2. The organization's Track: every action, signed and chained (last sentence).
- callouts:
  - [Automation] "Person or agent, on every line" on History
  - [Automation] "Signed and chained" on the Track's header
- narration: "And nobody wrote this down. Every draft, decision and signature, by a person or an agent... signed and
  chained."
- backed by: nova/views_history.py and the record's History tab; nova/web/server.py, the `/track` page ("everything
  that happened, signed and chained"); nova/track.py.
- lower third: "Whitepaper: the Track"

## Scene 12: The recap

- sign in as: none (a story card)
- page: a story card (recap)
- shots:
  1. Three columns that build one per sentence:
     - People: decisions, signatures and writing together;
     - The agent: a review, a filled package and an answer in a thread;
     - Nova: a schedule, routing, checks, releases, revisions and the record.

     Count every number on the card from the walk as recorded.
  2. The line, on the last sentence: "Nova governs AI and maintains order, so businesses can seamlessly adopt AI
     using existing processes."
- callouts: none
- narration: "People decided, wrote together, and signed. The agent prepared. Nova did the rest. Nova governs AI
  and maintains order... so businesses can seamlessly adopt AI using existing processes."
- backed by: the counts from the walk log.

## Scene 13: Close

- sign in as: none (a story card)
- page: a story card (close)
- shots:
  1. The series' end card: "Nova" / "Agents prepare. People decide. Nova does the rest." Under it, smaller, the call
     to action: "Governed AI, using existing processes." Hold 6 s, not the series' 4, so it can be read.
- callouts: none
- narration: ""
- backed by: STORY.md, "The close".

## UI gaps

1. **Agent replies inside a document (scene 5).** An agent tagged in a comment inside the file doesn't answer in the
   file's thread (#75), and can't read the document to answer (#74). Until both are fixed, scene 5 asks the
   question in the record's Comments, where the agent does answer (one model call, no tools: #77).
2. **Watching a solicitation's page (scene 10).** Not built. It's shown as a card marked "Proposed: not built yet",
   never as a Nova page. The parts it would use already exist: a scheduled workflow, a record field holding the
   address, Nova's outside client, and a task given to a person by name.
3. Not filmed before: the split screen (scene 7), and a template's revision 2 replacing revision 1 for new packages
   (scene 10).

## Open questions

Settled (2026-12-15): the series narrator speaks every scene, and scene 1 names no one; #74, #75 and #77 are being
built, so scene 5 is filmed in the document's own comment thread; the page watch is being built, so scene 10's card
becomes the real page once it lands; "Track" keeps its name, on purpose.

None left. The call to action is the owner's: "Nova governs AI and maintains order so businesses can seamlessly
adopt AI using existing processes", said word for word in scene 12 and shortened on the close card.
