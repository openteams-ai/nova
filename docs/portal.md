# The booking portal

The portal lets the people an organization serves book online and send the organization documents. It is a process of its own, the only part meant to face
the internet. Nova itself, where the staff work, stays inside.

The portal process has no database and none of Nova's secrets. It does not hold the MongoDB URI or
`NOVA_SECRET`. It talks to Nova over a private link, acting as the `portal.member` service (`portal` in
an overlay's `pack.json`), with a token whose scope is `portal`. That token opens Nova's `/api/portal/` and nothing else,
and no other token opens `/api/portal/`. Everything the portal does is kept on Nova's side, in `nova/portal.py`:
the codes, the sessions, the counts, the answers to forms, the bookings and the track. The portal keeps the
session Nova gave in the person's cookie, without reading it.

```
browser ──TLS──> nginx ──> portal serve (127.0.0.1:8210) ──private link──> nova serve (127.0.0.1:8200) ──> MongoDB
                           pages only: no DB, no secret        /api/portal/ with the portal token
```

## Running it

### Next to a dev install

Run these two steps on one machine:

```sh
nova serve --dev                                   # Nova, http://127.0.0.1:8200/
nova token portal --as sophie --portal > portal.token  # once: the portal member's token (sophie is its sponsor)
nova portal serve --dev --token-file portal.token  # the portal, http://127.0.0.1:8210/
```

A dev portal shows the sign-in code on screen, marked dev-only, because nothing sends it. It only listens on this
machine. It refuses any request that has an `X-Forwarded-For` header or a Host other than localhost, so it cannot be
put behind a proxy by mistake. It works only with a dev install: Nova gives the code only when it is served with
`--dev` itself, and the portal refuses to start if the two disagree.

### For real

Nova's private listener should be reachable only from the portal's host, over a private network or a WireGuard
link. Set the token in `NOVA_PORTAL_TOKEN`, or give its file with `--token-file`:

```sh
NOVA_PORTAL_TOKEN=$(cat /etc/nova/portal.token) \
  nova portal serve --hub http://10.0.0.2:8200 --public-origin https://book.example.ca
```

The portal checks Nova at start. It refuses to start if Nova refuses its token or the portal is closed (see
below). It never binds 8080, 9980 or 11434.

Limits on the listener:

- a 64 KB body, refused before it is read. The one exception is files a signed-in person sends from the portal's
  own pages to `/send/<upload>`, which may be about 19 MB (`PortalApp.body_limit`, below);
- a 30 second socket timeout, so a slow client does not hold a thread;
- POSTs only from `public_origin`;
- Secure, HttpOnly, SameSite=Strict cookies;
- a CSP that allows no scripts and no framing.

Every page works without JavaScript.

### nginx in front

The proxy must overwrite `X-Forwarded-For` rather than append to it, because the address it sends is what the
portal counts.

```nginx
server {
    listen 443 ssl http2;
    server_name book.example.ca;
    ssl_certificate     /etc/letsencrypt/live/book.example.ca/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/book.example.ca/privkey.pem;
    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;
    client_max_body_size 64k;

    location / {
        proxy_pass http://127.0.0.1:8210;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 30s;
    }
    location /send/ {                # files a person sends: the portal itself reads them only when signed in
        client_max_body_size 20m;
        proxy_pass http://127.0.0.1:8210;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 60s;
    }
}
server {
    listen 80;
    server_name book.example.ca;
    return 301 https://$host$request_uri;
}
```

Set `portal.public_origin` to `"https://book.example.ca"` in the overlay, or pass `--public-origin`. The portal then
accepts only forms posted from that address.

## What it does, as whom

The portal acts as the `portal.member`. The organization puts that member in a group whose lists let it create or edit only what the portal makes
(contact details, intake, messages and bookings) and view no private record. It makes only five kinds of change:

- **A booking or a request** starts the kind's workflow about the person (`hub.engine.start`), the
  organization's own, as it does for a request from the desk.
- **A cancellation** moves the visit to `cancel_to` (`cancelled`) through `hub.update_record`. Nova allows the
  move only where the visit's lifecycle has it as a move made by people (`planned → cancelled`) and the workflow is
  waiting on it (`checked-in` waits until the visit is cancelled), so that run moves on in the same transaction. The
  portal never writes a status any other way.
- **Someone new** gets a record with `portal.register.pending` values (`"active": false`), and the intake workflow
  starts about it.
- **A file a person sends** becomes a record of the upload's type about them (`Portal.upload`), made through
  `hub.create_record`, so its type's own workflow takes it in as it does any record made. An organization
  that takes in documents gives each upload a type (a `ReceivedDocument`, say) whose workflow sorts and reads it, and
  a question about it comes to the person as a message on the portal.
- **What anyone asks** (an ask: an enquiry, signed in or not) becomes a record of the ask's type (`Portal.ask`), made
  through `hub.create_record`, so its type's own workflow takes it in: an organization that takes questions gives
  them a type (a `LessonRequest`, say) whose workflow has an agent read each and a person answer it.

The code makes and cancels bookings in exactly one place each: `Portal._book` and `Portal._cancel` in
`nova/portal.py`.

What a person sees of a booking is when it is, with whom, the kind in the portal's words, and the state in the
lifecycle's words. They never see why.

A record of theirs is called there what Nova calls it, without the name of any other record in it that isn't theirs, one about another person
or about nobody (a course, a kind of boat). So a type whose records a portal lists needs a `title` that is enough without them, with what
names another record in brackets: `"{season} enrolment[ with {buddy}]"`.

### Records that are limited to some people

A record can be limited to some people and groups (*Who may see or change one record: a limit* in `docs/customizing.md`). Nobody who signs
in here is ever on such a limit, so a record that has one on who may see it, or is kept in something that has one, isn't there for them:

- It is on no list: no visit, request, checklist, or record that a form can be about. It counts for nothing (`max_upcoming`), and
  another record whose name has it in it is named without it.
- Its address typed by hand, and the answer to a form that was about it, say what they say for something that never was.
- The time of a limited visit is still taken: nobody is offered it.

Their **own** record is another matter. Who among the staff may open it says nothing of the person, so a limit on it does not stop them from
signing in, and neither does a private space it is in. They see what isn't limited: nothing that is kept in their record. What they ask for or
send there is made as the portal's member, who may not open their record then, so it is refused ("This cannot be done online. Call the
organization."). The reason is on the track. To let them go on, put a group of the portal's member on the limit as well: what they send is
taken in, and they are told only that it came.

**What they send about a limited record starts with the same limit.** A paper they send, and whatever the work that a form of theirs starts makes,
is limited as their own record is; and a paper also as each limited record of theirs whose checklist still asks for something, for
it may be meant for that one, though the list is not shown here any more. Of several limits, only who is on every one of them sees it. Whoever may
limit the paper lifts that where it was about something else.

Where nobody who can sign in is on every one of them, nobody may open what came in. The organization's owner and the policy owners get a notice that
something did, and when, and not what it is, from whom or about what. The owner puts one person on it (**Limits nobody can open**, in Setup under
Audit), who has to be on any limit further up as well. For what comes in next, whoever is on those limits puts one person on all of them.

What the organization sends *them* about a limited record is held in the outbox ([Workflows](workflows.md#messagesend-to-someone-outside-the-organization)).

Before a limit is set, `portal.shows(hub, record, asker)` says who sees the record, or anything kept in it, here now.

## Signing in (people on file only)

1. The person gives their identifier (the subject type's `base.identifier`; for example a member number) and
   whatever else the organization asks with it (`portal.identity.check`: a date of birth, given as day, month and year,
   which the browser fills from `bday-*`; nothing, where the code that follows is enough).
   - The answer is the same whether or not anyone matches, and whether or not a code went out.
   - Only an active record is found. A registration not yet accepted is not.
2. A one-time code (6 digits, 10 minutes by default) goes to the outbox, addressed to the contact on file
   (`portal.code.channel`).
   - The code and the sign-in token are kept only as hashes.
   - Each try spends one of the code's 5 attempts in a single atomic update, guarded on the code being unused, with
     attempts left and not expired. Only then is the code compared.
   - A right code is marked used by a conditional update, so tries made at once open one session.
   - Once the code is used or expires, its words are removed from the outbox message and the message is
     `withdrawn`, a final status, so a connector attached later never sends it.
3. Counting. Lockouts use the same mechanism as the staff sign-in.
   - Failures are counted per address (5), and IPv6 is counted by its /64.
   - Every attempt counts against the identifier typed (10, from any address), right or wrong. The count is hashed,
     and it locks whether or not anyone has that identifier.
   - Codes sent to one record are capped at 3 a quarter hour and 10 a day. Past the cap, the person gets the same
     answer and nothing is sent. The withheld sends become one `portal.code_withheld` event per window, with its
     count.
   - All sign-ins and registrations together are capped at `portal.per_minute` (default 60). Past that, everyone
     is told to try again in a minute.

`nova tick`, and the clock in `nova serve`, sweep spent codes (their messages withdrawn), ended
sessions, old counts and old form answers.

**No message provider is connected.** Codes wait on the outbox, so a real portal works only once a connector
delivers them, and that provider must keep the data in Canada.

## Someone new

**Register** (`/new`) is a request to join, not a sign-up.

- The record is made with `portal.register.pending` (`"active": false`), so nobody can sign in as it
  or book for it.
- The organization's intake workflow (`intake_workflow`) starts about it. Someone at the front desk accepts the person
  (`accept`), and only then does the `activate` step set `"active": true`.
- Registration is counted per address and against the per-minute ceiling.
- Duplicates are not detected online; the intake review catches them.

## Forms: one answer, after a redirect

Every form that changes something (book, cancel, register, send) carries its own token. Nova runs it at most once and
keeps the answer. The portal then redirects to `/done/<id>`, which:

- is the same page however often the form is sent or reloaded, and only for the person who sent it;
- while Nova is still working, says so and refreshes itself (a meta refresh, no script);
- has a title that says what happened: **Booked**, **Request sent**, **Not booked** (with what happens next),
  **Cancelled** or **Sent** (with the names of the files kept).

If the same request reaches the workflow twice, for example from a second tab, the workflow's `one_open_same`
(the same reason within `one_open_within`) refuses the second start. Nova answers with the open request's own
outcome (`Duplicate.run`).

Cancelling is a link, **Cancel this visit**, to a confirm page. Nothing is cancelled by a GET.

## When the portal is closed

Nova's `/api/portal/` answers 503, and the portal shows "Online booking is closed for now. Call the organization."
(`wording.closed`), in any of these cases:

- **The overlay has a problem** (`pack_problem`). For example, `pack.json` changed on disk and the change has
  not yet been reviewed and upgraded.
- **A workflow the portal starts is not an active definition in Nova**, or the definition in force no longer
  takes what the kind asks.

`portal` is one of the overlay's pinned settings. A change to it on an existing Nova install waits for `nova overlay
review` and `overlay upgrade` by two policy owners, like any other overlay setting (the organization's owner may do both alone, marked "approved alone by the owner"). A Nova install that pinned its settings before
`portal` was a setting takes it from disk only if the files are exactly the ones put into force. Otherwise it
starts with no portal until the upgrade.

## `portal` in the overlay

It is checked when the overlay loads, and a mistake stops the load with a clear problem
(`nova/portal.py: check_config`). Modules may add kinds under `portal.kinds` and uploads under
`portal.uploads`.

| Key | |
|---|---|
| `member` | the service member the portal acts as |
| `title`, `welcome`, `contact_line` | the portal's own words |
| `privacy` | required; shown on every page |
| `public_origin` | the https address people use (behind a proxy) |
| `per_minute` | sign-ins and registrations from everyone in a minute (default 60) |
| `wording.*` | `booking sent no_match duplicate clash requested booked registered cancelled working too_many at_limit over_limit busy failed closed visit_next request_next no_cancel_soon no_cancel about choose_about nothing_about uploaded upload_limit choose_files notice_first noticed front home coming_up nothing_coming choose sign_in sign_in_send asked ask_here` |
| `over_limit.workflow`, `over_limit.input` | what takes a person's own words once they are at a kind's limit (below) |
| `subject` | which of the organization's `subjects` signs in here; required when there are several |
| `identity.type` | the type whose records sign in: the portal's subject (the default) or a type under it, such as `Individual` under `Client`. Records of every type under it sign in too, each as its own type, and a person who registers online is made as this type, so it may be abstract only when no one registers online |
| `identity.check` | up to three fields of that type a person gives with their identifier, each `{field, label, help, autocomplete}`; a date or a line of text, and the record must hold the same. None asks for the identifier and the code alone. `autocomplete` is what a browser may fill it from (`bday`, `tel`, `email`, `name`, `given-name`, `family-name`, `organization`, `postal-code`, `street-address`, `off`); `bday` also makes a date a date of birth, from 1900 to today |
| `identity.identifier_label`, `inputmode` | the identifier's label; `numeric` for a number card |
| `identity.digits`, `identifier_help` | how many digits the identifier has, and the help line under it. The form checks each date (day 1 to 31, a month, a 4-digit year, a day that exists) and the digit count before anything is asked of Nova, and keeps what was typed |
| `code` | `channel`, `minutes` (2 to 30), `length` (6 to 10) |
| `register.fields`, `register.pending`, `intake_workflow` | the form for someone new, the values that keep them a request, and the workflow that takes them in. A field is a name, or `{field, label, help, required, autocomplete}` in the portal's words (`"required": true` only adds to what the type requires) |
| `session_minutes` | 5 to 120, default 30 |
| `uploads.<id>` | what a signed-in person may send (below) |
| `asks.<id>` | what anyone may send without signing in, such as an enquiry (below). A module may add one |

Each `portal.kinds.<id>` takes these keys.

**What the kind is and what it starts:**

- `label`, `description`.
- `mode`: `book` (booked once the workflow's step says so) or `request` (someone at the organization arranges it).
- `workflow`: started about the person. One of the portal member's groups must be on the workflow's Start list (`access.workflows.<id>.start`). Its record type is the
  subject type, or it makes its own record about the person (`new_record`).
- `inputs`: fixed inputs.

**What it is about:**

- `"about": { type, when, input }`: the kind answers for one of the person's own records, and they choose which.
  `type` is a record type about the subject type (it has a `"rel": "subject"` reference to it), `when` is an `expr`
  condition over `record.<field>` and `today` that says which of theirs it is for (say, those waiting for them), and
  `input` is the workflow's reference input the chosen record goes to.

  ```json
  {
    "portal": {
      "kinds": {
        "approve-return": {
          "about": { "type": "Return", "when": "record.status == 'with-client'", "input": "about" }
        }
      }
    }
  }
  ```

- The form lists the person's records of that type where `when` holds now, each by its title, as radio buttons; a
  single one is chosen already. With none, the form says so (`nothing_about`) and has no button. On sending, Nova
  checks again that the record chosen is one the person is offered now, whatever the page sent (`choose_about`),
  and the workflow's engine checks that the record is about the person.

**Its times:**

- `roles` (the groups), `minutes`, `horizon_days`, `max_slots`: whose free time is offered, how long a visit is, how far ahead,
  and how many times one day offers (default 60).
- The form asks its questions first, then lists the working days in the horizon that have free time. Choosing a
  day shows the form again, with what was written kept, and that day's times grouped by the person who gives them.
  Nothing is sent until the person presses the form's own button (Enter presses it too). If the time has gone by
  then, the form comes back with that day's times free now.
- `slot`: `required`, `optional` or `none`. The input the time goes to is `slot_input` (default `slot`).

**What it asks:**

- `questions`: the workflow's inputs to ask, each `{input, label, help, choices}`.
- Help comes only from here; the workflow's help is written for staff.
- `choices` gives each choice in the person's words. A required choice starts on a blank "Choose one".

- `booked`: for a kind with `"mode": "book"`, the step whose output says `when`.

**Its bookings:**

- `booking_kind`: the bookings' kind, so the person's view can name them.
- `max_upcoming`: how many open bookings or requests of this kind a person may have (default 2). Their page and
  the form say so up front (`at_limit`), and the form then offers no times. What they write is not lost: it starts
  `portal.over_limit`'s workflow with their words in its `input`, for a person to read, and without an `over_limit`
  the request is refused (`too_many`).
- `cancel_to`, `cancel_before_hours`: cancelling online moves the visit to this state, at least this many hours
  ahead. It must be a state the record type's lifecycle reaches by a move people make.

The time a person picks is checked again when they submit. If it has been taken, the form comes back with fresh
times.

## Sending documents (`portal.uploads.<id>`)

A signed-in person may send the organization files: a PDF, or a photo of each page of a paper document. Their page
lists each upload under **Send us documents**, at `/send/<id>`, with one file input that takes several files. Each
file becomes a record of the upload's type about them, and that type's own workflow takes it in. Nothing sent lies
unread, because Nova refuses an upload whose type starts no workflow.

```json
{
  "portal": {
    "uploads": {
      "slips": {
        "label": "Send us your documents",
        "description": "Everything for your return, as PDFs or photos. Several slips scanned together in one PDF are fine.",
        "type": "ReceivedDocument",
        "file": "file",
        "values": { "status": "received", "source": "portal" },
        "today": ["received_on"],
        "max_files": 20,
        "per_day": 100
      }
    }
  }
}
```

| Key | |
|---|---|
| `label`, `description` | what the person sees it as (`label` is required) |
| `type` | the record type each file becomes. It must be about the type that signs in (a `"rel": "subject"` reference to it or a type above it), not abstract, name a workflow of the organization, and have one of the portal member's groups on the Create list of its scheme (`access.schemes`) |
| `file` | the type's attachment field for one file: not a list, not `"by": "workflow"` |
| `values` | the fields each record gets as they are. A choice must be one of the field's choices. The file, the subject and the `today` fields are the portal's to set |
| `today` | the type's date fields set to the day the file was sent |
| `accept` | `pdf`, `picture` or both (the default) |
| `max_files` | files sent at once, 1 to 20 (default 5) |
| `per_day` | files one person may send of this upload in 24 hours, 1 to 500 (default 20). Past it the page says `upload_limit` and nothing is kept |
| `notice` | what is done with what they send, which a person reads before they first send one, at most 1,200 characters (below) |

When Nova starts the portal, it also checks the upload against Nova's own type: every field it names must
exist, and a record sent with its `values` must start the type's workflow (its `workflow.when` holds).

**What is kept.** Nova reads what each file is from its own first bytes, never from its name or what the
browser called it. A PDF starts `%PDF-`; a picture is PNG, JPEG or WebP (`filetext.picture_type`); a bank's export
is a CSV table (text, at least two rows as wide as the first: `filetext.csv_type`) or an OFX/QFX file (its
`OFXHEADER:` or an XML `<OFX>`: `filetext.ofx_type`), each taken only by an upload whose `accept` names it.
Each file may be at most 10 MB (`UPLOAD_FILE`, what Nova reads and a model is shown whole). Every file is checked before any is
kept: a file that is not a document the upload takes, or is too large, is named on the page with what is wrong,
the page says "Nothing was sent. Choose your files again.", and no file of that send is kept. A file sent with no
name is named `file-<n>.<ext>` by what it is.

**Who makes the record.** The portal's member, through `hub.create_record`, so the type's checks, the access lists and
the track all apply. The record's subject is the signed-in person; the person cannot name another one.

**A notice read once.** An upload with a `notice` shows it above the files, with a box to tick ("I have read this.",
`wording.noticed`). This is how the organization says, for example, that the figures read from the documents are worked on
by a model off the premises (the documents themselves are read here, and never sent).

- **Until the box is ticked**, nothing is kept, and the page says `notice_first`.
- **Once it is ticked**, `portal.notice_read` goes on the track: the person, the upload, and the SHA-256 of the
  notice's words with the spaces evened out. The person is not asked again.
- **A reworded notice** has another digest, so everyone reads it again before they next send one.
- **Through the API**, `Portal.notices_due` lists what is due. Nova's `session` operation returns it as
  `notices`, and the `upload` operation takes `noticed: true`.

**The body.** The portal refuses any body over 64 KB before it is read (`MAX_FORM`), except a POST to
`/send/<id>` that comes from the portal's own pages with a session cookie Nova accepts
(`PortalApp.body_limit`, given to the listener as `max_body`). Those may be up to `UPLOAD_BODY`, about 19 MB in
all, so that the files in base64 still fit Nova's own 26 MB limit (`MAX_BODY`). A stranger's large body is never
read. The portal sends the files to Nova's `upload` operation as `"files": [{name, data}]`, each in base64.

The send is a form like any other: it carries the session's form token and its own submit token, so a second tap or
a reload keeps the files once, and `/done/<id>` shows **Sent** with the names kept, **Send more**, and **Your
bookings**.

## What anyone may ask (`portal.asks.<id>`)

Anyone may send the organization a question without signing in: an enquiry from someone who is not a client yet. The
home page lists each ask under **Write to us** (`wording.ask_here`), at `/ask/<id>`. What they send becomes a record
of the ask's type, written as the portal's member, and that type's own workflow takes it in. A sailing school's own
(`portal.asks.lessons` in `tests/packs/sailing-school/pack.json`; shortened here):

```json
{
  "portal": {
    "asks": {
      "lessons": {
        "label": "Ask about lessons",
        "type": "LessonRequest",
        "fields": [
          { "field": "name", "label": "Your name", "required": true },
          { "field": "email", "label": "Your email", "required": true, "help": "where we reply" },
          { "field": "message", "label": "What you would like to learn", "required": true },
          { "field": "consent", "label": "What we may email you", "required": true, "choices": { "implied": "Only a reply to this", "express": "A reply, and the organization's news" } }
        ],
        "today": ["received", "consent_date"],
        "done": "Thank you. We have your message, and a coach will reply.",
        "values": {
          "title": "Lessons for {{ask.name}}",
          "source": "The portal's lesson form",
          "consent_source": "They asked through the portal's lesson form on {{today}}"
        }
      }
    }
  }
}
```

| Key | |
|---|---|
| `label`, `description` | what the person sees it as (`label` is required) |
| `type` | the record type each one becomes: not abstract, naming a workflow of the organization (nothing sent lies unread), with one of the portal member's groups on its Create list |
| `fields` | the type's fields a person fills in: a name, or `{field, label, help, required, choices}`. Help comes only from here (none when the ask gives none): the type's help is written for staff. Only words (`string`, `text`) or a choice, never a field a workflow or a move writes, nor the type's state. `choices` gives the words for each of the field's choices they may pick, and only those may be picked |
| `values` | the fields each record gets, as they are or with `{{ask.<field>}}` (what they wrote in an asked field) and `{{today}}` |
| `today` | the type's date fields set to the day it was sent |
| `done` | what the page says once it is sent (default `wording.asked`) |

Nova checks an ask when it starts the portal. Every field must exist, and a field the type requires must be
asked or given. An ask in the organization's own `portal` must name a type its member may make a record of. An ask a module adds
is offered only once the organization puts the portal's member in a group on its type's Create list (the sailing school gives
its portal `sail-intake`). Until then it is not listed and `/ask/<id>` is not found.

**Its sponsor reaches as far.** The portal member's sponsor issues its token, so they must reach what it writes.
An administrator who sponsors it may not reach what it files. A member admin names someone
who may as its sponsor first, and that person issues the portal's token
(`nova token client-portal --as <them> --portal`).

**What is kept.** Each field is trimmed: a line to 200 characters, a text to 4,000, control characters removed. An
empty required field, or a choice that is not offered, is refused with the problem on the page, and what they wrote
is kept in the form. Asks from one address are counted as registrations are (five in the lockout window), and count
towards everyone's `per_minute` ceiling. The form carries a submit token, so a second tap or a reload files it once.
`/done/<id>` shows `done`, never the record it became.

## Gaps

- `booking.book` books the calendar's slot length, not the kind's `minutes`. They are equal where the organization sets them so.
- Until a code is used or expires, staff who may view its scheme (`organization.message_class`, `messages` by default) can read it in the outbox.
