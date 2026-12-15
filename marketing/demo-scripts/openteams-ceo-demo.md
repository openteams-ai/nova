# Nova demo for the OpenTeams CEO: script

A live demo, about 25 minutes plus questions. Like the SBIR video, it's driven by the workflow. It starts with the
problem, puts up a map of the workflows, and then walks one month of SBIR work through them, stage by stage, in the
real app. The month starts with a scheduled check for topics and ends with signed, released and revised documents.
Before each stage, the map comes up with that stage lit ("you are here").

The five things asked for show up at the stage where they really happen:

| Highlight | Scenes |
|---|---|
| Agent-to-human comments and collaboration | 5, 6 and 9 |
| Human-to-human collaboration | 7, 8 and 10 |
| Edits to a document, and how they show up | 8, 9 and 11 |
| Document revision history and change management | 11 and 12 |
| Scheduled tasks and prompts | 4 and 5 |

The script opens with the presenter's background in QMS and systems engineering, frames the demo as *organizational
AI*, and ties each stage back to the whitepaper, *The Distributed AI Economy* (Revision 9,
[ownyourintelligence/inthub-whitepaper](https://github.com/ownyourintelligence/inthub-whitepaper/blob/main/whitepaper.md)).
The [terms](#terms-nova-and-the-whitepaper) section at the end maps Nova's business words to the whitepaper's.

How to read a scene:

- **Who** is the person signed in. Switching to another person is a cut to another browser profile.
- **Show** is what to click. Labels in quotes are the words on screen.
- **Say** is spoken. Change it to your own words.
- **Callouts** are what to point at. Each is tagged **[Automation]** (Nova does it), **[Agent at work]** (an agent
  drafts) or **[Person decides]** (a person decides), as in the video.
- **Whitepaper** is the link to make out loud.
- `[EDIT: ...]` marks something only you can fill in or decide.

---

## Before the demo (not spoken)

Agent runs take minutes. Stage each one's result ahead of time and cut to it, as the video did.

- [ ] **Instance.** `[EDIT: laptop demo or the powershift app]`. Powershift reloads its seed every time it starts,
      so export the organization before any restart.
- [ ] **Hosted model.** Load the key, set `NOVA_ALLOW_EXTERNAL_MODELS=1`, and check the SBIR analyst agent's model on
      its Team page.
- [ ] **One browser profile each** for the SBIR lead, an SME, a manager and a document controller.
      `[EDIT: the demo names; use common Canadian names]`.
- [ ] **A second person on the call** to edit the same document as you in scene 8. Otherwise use a second profile on
      another screen.
- [ ] **Staged records,** one for each cut:
  - [ ] a batch at the agent's review, so you can show the task waiting for the agent (scene 5);
  - [ ] the same batch, or a copy of it, with the agent's draft written in (scene 6);
  - [ ] a submission the agent has finished filling, with at least one field marked {REQUIRES INPUT} (scene 9);
  - [ ] a released document with at least two revisions (scene 12).
- [ ] **The workflow map,** one slide: "Check for new topics" › "SBIR batch" › "Submission", with document control
      under the submission. Have one copy of it for each stage, with that stage lit. `[EDIT: build it from the
      video's scene 2 card, or show each workflow's own page instead]`

---

## Scene 1: Who I am, and the problem (3 min)

**Show:** a title slide, then the problem slide.

**Say**

> `[EDIT: your background in a few sentences: the industries, the quality systems (ISO 13485, design controls,
> document control, CAPA), and the systems engineering work (requirements, traceability, verification and
> validation).]`
>
> Quality systems answered "how do we trust the work?" for people a long time ago. Controlled documents, so everyone
> works from the approved revision. Signed decisions at defined points. An audit trail of who did what, when and
> why. Separation of duties, so nobody approves their own work.
>
> Now we have agents that can do real work, and the question is the same one: how do we trust it? Organizational AI,
> to me, means putting agents inside that same system, not beside it.
>
> Here's a real job. Every month, agencies post new SBIR topics, each on its own calendar. Someone has to read every
> one against our work, pick the few worth chasing, decide who writes each, and get a complete, approved package out
> before a date that won't move. Today that's browser tabs, a shared drive, and whoever remembers.

**Whitepaper:** §1, "context dissipation" and the "governance vacuum". §4.2: "The industry built the agent. The
Intelligence Hub is where agents are employed — with context, supervision, and a record."

---

## Scene 2: Nova's words, and one general system (3 min)

**Show:** a slide of the term table, then Settings → Modules → Workflows → Record types.

| Whitepaper | In Nova (on screen) |
|---|---|
| Intelligence Hub | the organization's Nova, on its own infrastructure |
| Frames | skills (the agents' prompts) and the company's released documents |
| Cogs | agents |
| Ops | workflows |
| Guards | checks: required fields, answer checks and separation of duties |
| Gates | decisions, signed |
| Tracks | history and audit |

**Say**

> I've used business words that a quality manager or a proposal lead already knows: revisions, history and audit,
> agents, permissions, workflows, decisions and batches. Under each one is an idea from your paper, and I'll point
> them out as we go.
>
> And Nova isn't an SBIR tool. The core knows nothing about any one business: there's a test that fails the build if
> it does. Document control is a module. OpenTeams' SBIR process is an overlay on top: its record types, its
> workflows and its agent's skills. `[EDIT: keep or cut: Before we narrowed the scope, the same core ran accounting,
> a clinic and a medical-device QMS.]` Everything you'll see is a definition you can edit in the browser, and
> changing one is itself a reviewed change.

**Whitepaper:** §4.5. Ops are "installable, versioned programs" that pick up local context.

---

## Scene 3: Three workflows, handing work on (1 min)

**Show:** the workflow map: "Check for new topics" › "SBIR batch" › "Submission", with document control under the
submission.

**Say**

> Here's the same job in Nova. An agent, the SBIR analyst agent, does the first read and the first draft. People make
> every decision. Nova keeps the checking, the routing, the dates and the record.
>
> A monthly check opens a batch of new topics. The agent reviews them, and the SBIR lead keeps the review and assigns
> the topics. Each topic assigned becomes a submission: the agent fills it, an SME finishes it, a manager and a
> document controller sign it, and it goes to the agency.

**Whitepaper:** §5.7's loop: "Frames orient work. Cogs perform work. Ops orchestrate work. Guards validate work.
Gates control action. Tracks preserve evidence."

---

## Scene 4: The monthly check (2 min): scheduled tasks

**Map:** "Check for new topics" is lit.

**Who:** the SBIR lead

**Show:** Settings → Workflows → "Check for new topics". Point at its schedule, then its one step, "Open this month's
batch".

**Callouts**

- **[Automation]** "Runs by itself on the 1st, at 09:00", on the schedule

**Say**

> On the first of every month, at nine, this check runs on its own. It collects the new solicitation topics from
> SBIR.gov and opens the month's batch, already narrowed to the topics we care about and without any we've already
> seen. Nobody has to remember to do it.
>
> It isn't code, either. A workflow is a definition: its stages and the moves between them. Where a step needs code,
> it calls a small action.

**Whitepaper:** §4.5. An Op is "Triggerable", and one of the ways is "as a scheduled job triggered by time, event, or
external system".

---

## Scene 5: The analyst agent reviews the topics (3 min): prompts

**Map:** "SBIR batch" is lit, at the agent's review.

**Who:** the SBIR lead

**Show:** the batch. Its status line names the task waiting for the analyst agent: "Review the month's topics against
what the company has done". Then Settings → Skills → the review skill (`openteams-sbir-review`): its instructions and
the shape of its answer. Then the analyst agent's Team page → "What it may do".

**Callouts**

- **[Automation]** "Sent on to the analyst agent, by itself", on the status line
- **[Agent at work]** "Its prompt is a controlled skill", on the skill's instructions
- **[Person decides]** "A person answers for the agent", on the agent's owner

**Say**

> Next, the analyst agent reviews the topics. Here's what it's told to do. In Nova a prompt is a skill: instructions,
> plus the shape the answer must take. It's versioned, and a change to it is proposed by one person and approved by a
> policy owner. The agent can't change its own instructions.
>
> And here's the agent as a member of the organization. It has groups, which set what it may see and do. It has the
> riskiest step it may take, the model it runs on, and the person who answers for it. By default, agents run on a
> model on our own server. A hosted model only answers if the organization has allowed it, and that allowance is
> approved and recorded.

**Whitepaper:**

- §4.3: Frames carry "Skills" and "Prompts" and are "versioned, audited, owned".
- §4.4: a Cog is "model, context, tools, and permissions that can be named, versioned, inspected, and replaced".
- §2: sovereignty is control of "its model choice, its data paths, its policies, and its evidence".

*Cut to the staged batch with the agent's draft written in.*

---

## Scene 6: The lead keeps the review (3 min): agent to human

**Map:** "SBIR batch" is lit, at "keep or drop".

**Who:** the SBIR lead

**Show:** Your work → "Read the review, then keep it, ask for another draft, or drop it". It opens the batch's Word
document, with the agent's review in it and a note above the review saying an agent drafted it and no person has
checked it yet. Then the three moves: "Keep it", "Ask for another draft" and "Drop it".

Then go to the record's Comments section. Write `@` and the analyst agent's name, then a question such as "Which of
these topics fits our MBSE work best, and why?". The agent answers in the thread. `[EDIT: stage the answer if the
model is slow]`

**Callouts**

- **[Agent at work]** "Drafted by the agent, not yet checked", on the note
- **[Agent at work]** "Each claim cites our own documents", on a link to a company document
- **[Person decides]** "Keep it, ask again, or drop it", on the three moves
- **[Agent at work]** "Ask it in the thread", on the agent's reply

**Say**

> The agent read each topic against our own released documents, our past work and capability, and drafted a review.
> It doesn't act on it. Its words go into the batch's draft, marked as the agent's and unchecked, and the lead
> decides. If the lead asks for another draft, the lead's note goes to the agent, the new draft replaces the first, and the first
> stays in the history.
>
> The lead can also just ask. Mention the agent in a comment and it answers in the thread. It reads only what its groups
> allow, and only a person can bring an agent into a thread, so two agents never talk to each other in a loop.

**Show:** choose "Keep it".

**Whitepaper:**

- §5.2: "Guards check. Gates decide." Keep, ask again or drop is a Gate.
- §5.1: the "Expert Guard" sends output to human review.
- §4.2: "Autonomy … is granted rather than assumed." Drafting only is this agent's autonomy budget.

---

## Scene 7: The lead assigns the topics (2 min): human to human

**Map:** "SBIR batch" is lit, at the assignment.

**Who:** the SBIR lead

**Show:** the batch's Word document → the table of topics. Pick an SME in two topics' "Assignee" drop-downs. Then
choose "Accept the batch", and show the table with the new submission keys in it.

**Callouts**

- **[Person decides]** "The picks are the lead's, not the agent's", on the Assignee column
- **[Automation]** "One submission for each topic assigned", on the new keys in the table

**Say**

> The picks are the lead's, not the agent's, made in the document itself. When the lead accepts the batch, Nova
> makes a submission for each assigned topic, writes its key back into the table, and gives the work to that person
> by name, not to a queue. The batch is released, so what was decided this month stays on record.

**Whitepaper:** §7.2. The Hub is for "knowledge workers", who "are not engineers". The structure sits under a Word
table.

*Cut: the analyst agent fills the submission. Go to the staged submission.*

---

## Scene 8: Writing the submission together (3 min): human to human, document edits

**Map:** "Submission" is lit, at drafting.

**Who:** the SME, with a second person on the call

**Show:** Your work → "Finish the submission's documents, then send them to management". Open a document in the
editor. The second person opens the same document, and each of you sees the other's cursor and edits. Then add a
comment inside the file with `@` and a colleague's name, and save. Switch to that colleague's profile and show the
notice.

**Callouts**

- **[Person decides]** "Two people, one document, live", on the two cursors
- **[Automation]** "Mentioned in the file, told on save", on the colleague's notice

**Say**

> Two people, one document, at the same time. That's Collabora running inside Nova, on our own server. A comment in
> the file can mention a colleague, and they're told when the save is kept. Comments on the record work the same way.
>
> Every save is a version, and Nova knows who saved it. Someone who only opened the document isn't counted as an
> author.

**Whitepaper:** §3.4: Organizational Memory is "what the organization has thought, decided, and discussed". Here it
lives in the documents and their threads.

---

## Scene 9: What the agent couldn't know (2 min): agent to human

**Map:** "Submission" is still lit, at drafting.

**Who:** the SME

**Show:** a red {REQUIRES INPUT} mark in a document. Choose "Send to management" while a mark is still there and show
the refusal. Fill in the field, then send it again.

**Callouts**

- **[Agent at work]** "What it can't establish, it leaves for a person", on the red mark
- **[Automation]** "Nothing goes on with a gap", on the refusal

**Say**

> The agent filled the package one part at a time, from the topic, the kept review and our released documents.
> Whatever it couldn't establish, it left for a person, marked in red. Nova won't let the package go to management
> while any mark, empty field or leftover guidance is still there.

**Whitepaper:** §5.4, the "Post-run" checks: "Is the output correct, useful, safe, and ready for action?" §5.5: the
"Algorithmic" Guard.

---

## Scene 10: Management sends it back (2 min): human to human

**Map:** "Submission" is lit, at management review.

**Who:** the manager

**Show:** "Review the submission for management, then approve it or send it back". Choose "Send back to the SME" and
write the reason. Switch to the SME and show the note on the record's comment thread. Then the SME sends it again,
and the manager chooses "Approve it for the agency", which is signed.

**Callouts**

- **[Person decides]** "A send-back is a note, not a signature", on the required reason
- **[Person decides]** "An approval is signed", on the signature

**Say**

> Sending work back isn't signing anything: it's a move with a required note. The note lands on the record's thread,
> the SME is told, and the history keeps who sent it back and why. Approving is different: that's a signed decision.

**Whitepaper:** §5.2. A Gate may "pause the workflow, request human approval, escalate". The EU AI Act's human
oversight (Article 14), as §5.2 cites it: the person can "decide not to use it … or reverse it".

---

## Scene 11: Release, under document control (3 min): change management

**Map:** "Submission" is lit, at the document controller's approval.

**Who:** the document controller

**Show:** "Approve the submission's documents for release". Open a document: it's locked. Add a comment in the file,
then try to change a word and show the refusal, "In review, only comments are kept." Then approve, which is signed.
Show the documents released.

**Callouts**

- **[Automation]** "Locked in review: comments only", on the refusal
- **[Automation]** "Nobody approves their own work", on the approval (it's refused for anyone who wrote or revised
  the documents)
- **[Person decides]** "The signature covers the file as read", on the signature

**Say**

> Once the documents are in review, they're locked. The reviewer can comment in the file but can't change the text,
> so the signature covers exactly what they read. And Nova keeps separation of duties: whoever wrote or revised a
> document can't approve it. Approving releases every document in the package.

**Whitepaper:** §5.6. "An Op is not complete unless it declares how its work will be verified". Here that's a signed
release.

---

## Scene 12: Revisions and history (3 min): change management and audit

**Map:** document control is lit, at "Released".

**Who:** the document controller

**Show:** the staged released document → the "Revisions" tab, newest first, each with its release date. Open an
earlier revision: show "what has changed since", and the file opening read-only with a SUPERSEDED watermark. Choose
"Revise" and show "What changes, and why", then cancel.

Then the submission → its "History" tab, walked from top to bottom, and its "Signatures" tab. Then Settings → Audit →
"Track", "Who may do what" and "Access report".

**Callouts**

- **[Automation]** "One revision in force, every one kept", on the Revisions tab
- **[Person decides]** "A new revision starts with a reason", on "What changes, and why"
- **[Automation]** "Person or agent, on every line", on History

**Say**

> This is change management as a quality system expects it. There's one revision in force. Every earlier revision is
> kept and readable, with what changed since, and marked as superseded. A new revision starts with a reason, and
> while it's being written, everyone else still reads the released one.
>
> Here's everything we just did, in order: the agent's drafts, the lead's decisions, the edits, the send-back and its
> reason, the signatures. Each line says whether a person or an agent did it. Across the whole organization: every
> action, signed and chained so it can't be quietly changed; who may do what; and who opened, changed or exported
> each file.

**Whitepaper:**

- §5.3: "Tracks are the evidence substrate of accountable AI". And "Evidence is not for sale": Nova's history stays
  inside the organization.
- §7.6: the "audit log browser". §4.3: Frames are "versioned, audited, owned", which these released documents are.

---

## Scene 13: Close (1 to 2 min)

**Show:** the workflow map, with every stage ticked.

**Say**

> One month, one process, start to end. A schedule started it, an agent did the first read and the first draft,
> people decided and signed, documents were revised and released under control, and every step is on the record.
> That's the accountability plane from your paper, on real work.
>
> `[EDIT: what's next, and the ask. For example: moving the work engine into Tapas, with Nova as the document
> viewer, decided 2026-12-15. Cut this if it's not for this audience.]`

**Be honest about what isn't built yet** (`[EDIT: keep as a closing slide, or keep for questions]`):

| Whitepaper idea | In Nova today |
|---|---|
| Frames shared across organizations, with inheritance and a marketplace | Not built. Context is per organization. Layering inside one organization goes core → modules → overlay. |
| Nebi packaging of Cogs, Ops and Guards | Not built. Modules and overlays install into one Nova, and Nova ships as a container image. |
| Guard libraries as separate, shareable artifacts | Partly built. Checks are code in a module or an overlay, not separate packages. |
| Consensus and drift Guards | Not built. |
| Confidence-based Gates | Not built. Gates are by risk level and groups, not by model confidence. |

---

## Terms: Nova and the whitepaper

### The terms you use, and the whitepaper idea under each

| Your term | On screen in Nova | Whitepaper term | How they relate |
|---|---|---|---|
| **Agent** | "SBIR analyst agent" (an agent's name ends in "agent"). It's a Team member of kind Agent. | **Cog** (§4.4). As an employed actor: "a Cog engaged through an Op, given identity and memory by the Hub" (§4.2). | An agent has a model, skills, groups, a risk limit and a sponsor. That's the Cog's model, context, tools and permissions, with the Hub's identity attached. |
| **Prompts** | "Skills" ("what agents know how to do"). A prompt block shows "Prompt given to the agent". | Part of a **Frame** (§4.3: "Prompts", "Skills"). | Owned, versioned and approved by a policy owner. |
| *(context)* | Released documents in the document spaces, which the agent reads as its sources | **Frames** and **Organizational Memory** (§3.4) | They're owned, revised and approved: the "intentional and human-accountable context" of §3.4. |
| **Workflows** | "Workflows". Stages on a strip, with moves between them. | **Ops** (§4.5) | Versioned, installed by a module or an overlay, and started by a button, an event or a schedule. |
| **Scheduled tasks** | "On schedule" on a workflow's page. "Check for new topics" runs monthly on the 1st at 09:00. | Op "Triggerable … as a scheduled job" (§4.5) | |
| **Batches** | "SBIR batch": one month's topics | The record of one scheduled run of an **Op**, and what it produced | Each batch is a controlled document, so its review, its decisions and its summary are kept as a released record. |
| **Decisions** | A step shows as "a decision that is signed", and the dialog says "Your decision". Approvals are signed. Send back, return and decline are moves with a required note. | **Gates** (§5.2) | "Guards check. Gates decide." |
| *(checks)* | Refusals in plain words: a required field, a {REQUIRES INPUT} mark that is left, "only comments are kept", "not by" whoever wrote it | **Guards** (§5.1) | Schema checks are the "Schema Guard". Separation of duties and permissions are the "Policy Guard". A person's review is the "Expert Guard". |
| **Permissions** | "Who may do what", groups, and the access schemes (what a group may view, create, edit, delete or move) | Cog "governance parameters" (§4.4) and Hub "user and role management" (§7.6) | |
| **History** | A record's "History" tab | **Track** for one Op run or record (§5.3) | |
| **Audit** | Settings → "Audit": "Track", "Who may do what", "Access report", "Process analytics" | **Tracks**, plus the "audit log browser" (§7.6) | |
| **Revisions** | The "Revisions" tab, "Revision 2", "Revise", "Superseded" | Frame and Op "Versioned" (§4.3 and §4.5). Track "human approvals, edits, or overrides" (§5.3). | |
| *(the organization's Nova)* | The organization. ("Hub" is only a name in the code.) | **Intelligence Hub** (§3.3) | It runs inside the organization's perimeter, with local models by default and hosted models only where allowed. |

### Naming sweep: what Nova's screens say now

I checked the labels in `nova/web`, `modules/dms` and `overlays/openteams` against your terms and against the
glossary in `docs/customizing.md` ("The words people read"). Most of them line up. Four don't, and they're for you to
decide. I haven't changed any code.

1. **The audit page is called "Track".** Settings → Audit → "Track" ("everything that happened, signed and chained").
   The Access report's breadcrumb and the Signatures table's column also say "Track". A record's own tab says
   "History". So a viewer sees the business word in one place and the whitepaper's word in another.
   Options: rename the page to "Audit trail" and keep "Track" out of the screens, or keep "Track" on purpose as the
   one whitepaper word, and say so in the demo. `[EDIT: decide]`
2. **"Prompts" isn't a word on screen.** The screens say "Skills", "Blocks" and "Prompt given to the agent". In the
   demo, say "skills, which are the agent's prompts". Or add "prompts" to the Skills page's description.
   `[EDIT: decide]`
3. **"Permissions" isn't a word on screen.** The screens say "Who may do what", groups and schemes. Also, "Access
   report" is about file access (who opened, changed or exported a file), not permissions. So avoid saying "access"
   for permissions in the demo.
4. **"Guard" shows up in some module help text** (`modules/dms/module.json` summaries such as "held to them by the
   dms-template-values guard"). Ids, keys and code names (`gate`, `guard`, `track`, `Hub`) are not in scope: the
   glossary leaves them as they are.

Consistent already, with no change needed: "revision" (documents) against "version" (workflows, types and skills),
"decision", "workflow", "SBIR batch", "History", "Revisions", "Signatures", and agents named "… agent".
