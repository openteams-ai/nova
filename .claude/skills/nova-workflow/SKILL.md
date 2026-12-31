---
name: nova-workflow
description: How work moves through this repository, from an issue to a merged pull request. Covers planning an issue, the "Planned" and "Reviewed" labels, carrying out a reviewed plan, branches and worktrees, signed commits, small PRs, the critical tests before a merge and every test each night, fixing CI failures, reviewing and fast-forward merging, and signing what is posted to GitHub. Use it whenever asked to plan an issue, post a plan, execute or pick up an issue, fix a batch of issues, open or merge a PR, get CI green, or ship a change to openteams-ai/nova, even when the request doesn't say "workflow". Not for what the code itself must do (AGENTS.md), a new module (add-module) or a new overlay (add-overlay).
---

# How work moves through Nova

Nova is the public repository `openteams-ai/nova`. Its local git remote is named `github`. This skill covers the path a
change takes, from an issue to `main`. What the code must do is in `AGENTS.md`, which you should read first and follow.
This skill does not repeat it.

## 1. Issues: plan, then wait for "Reviewed"

An issue moves through two labels:

| Label | Set by | Means |
|---|---|---|
| `Planned` | whoever posted the plan (an agent) | The issue has a plan in a comment, ready for the owner to read. |
| `Reviewed` | the owner, only | The owner has read the plan and approved it. Now it may be carried out. |

**Planning an issue** (when asked to "plan" or "post a plan to" an issue):

1. Read the issue and its comments: `gh issue view N -R openteams-ai/nova --json title,body,labels,comments`.
2. Read the code it names on current `main`, in a detached worktree, not the main checkout (see §2). Name real files,
   functions, tests and scripts in the plan. Don't guess them.
3. Write the plan as one issue comment, for an agent that will carry it out later without this conversation:
   - **What's there now:** the files and functions to read first.
   - **To settle:** each open question from the issue, with a recommended answer and why. Name any the owner must
     confirm. If one answer depends on something unproven (how an outside tool behaves), make a first spike phase
     that settles it, and give the fallback.
   - **Phases:** each one small enough for its own PR. Say what each changes and which tests it adds.
   - **Done when:** what a person can check at the end. Include a walk on a running Nova when the change shows on
     a page.
4. Post it with `gh issue comment N -R openteams-ai/nova --body-file <file>`, signed (§6), and add the label:
   `gh issue edit N -R openteams-ai/nova --add-label Planned`.
5. Stop there. **Don't start the work until the issue carries `Reviewed`.** If you're asked to carry out an issue
   that is `Planned` but not `Reviewed`, say so and ask. The owner may have edited the plan or replied to it, so read
   the latest comments before starting.

**Carrying out a reviewed plan:** follow the plan's phases. Its "To settle" answers are decided; don't reopen them.
When the code shows that a plan step can't work as written, stop and say so on the issue, rather than quietly doing
something else. Refer to the issue in each PR (`Part of #N`, or `Closes #N` on the last one).

## 2. Branches and worktrees

- Never commit to `main` directly. Every change goes on its own branch, in a worktree under `.claude/worktrees/<name>`,
  started from `github/main`:
  `git fetch github && git worktree add -b <branch> .claude/worktrees/<branch> github/main`.
  Symlink the main checkout's `.venv` into the worktree.
- The main checkout may be on someone else's branch, with uncommitted work. Don't switch, merge, reset or stash there.
  Before any merge in any checkout, run `git branch --show-current` and `git status`.
- Commit only when the task or an approved plan calls for it (AGENTS.md).

## 3. Commits and PRs

- **Every commit is signed and signed off:** `git commit -S -s`, and `git merge -S --signoff` for merges. With
  `git merge`, `-s` means `--strategy`, so spell out `--signoff`. Never rewrite pushed history to add signatures.
- End commit messages with the `Co-Authored-By` line AGENTS.md gives.
- **Small PRs, one concern each**, so they can be read later. A large lane (a new feature, a removal) is its own PR.
  Small related fixes may share one PR as separate commits, staying around a few hundred lines.
- **Scan before pushing.** The repository is public. Check what the branch adds for secrets, email addresses,
  personal names and home-directory paths: `git diff github/main...HEAD`.
- **Keep the core and modules generic.** Nothing about one client goes in `nova/` or `modules/` (code, help, comments,
  changelogs). A guard test enforces this.
- Push over HTTPS with the GitHub CLI's credentials (SSH push prompts for a passphrase):
  `git -c credential.helper= -c credential.helper='!gh auth git-credential' push github <branch>`.
- Open the PR with `gh pr create --repo openteams-ai/nova --base main --head <branch> --body-file <file>`. The body
  says what changed and why, and how it was tested, and is signed (§6).
- `gh pr edit` and `gh issue edit --body` fail on this repo (a classic-Projects deprecation). To change a PR body or
  a comment, use the REST API:
  `gh api -X PATCH repos/openteams-ai/nova/pulls/N -f body=...` (or `.../issues/comments/ID`).
- A change that needs an unmerged PR goes on a branch stacked on it, as its own PR. Base it on the earlier branch,
  then retarget it to `main` once the earlier one merges.

## 4. Tests: the critical ones before a merge, every test each night

- **Two kinds.** Plain `pytest` runs the unit tests, which need no server. `pytest --integration` runs the integration tests
  too (marked `@pytest.mark.integration`), on a real MongoDB, with a browser, Collabora, docker and helm. Which kind a new test
  is, and what to do when the stand-in database refuses something: `AGENTS.md`, "Checks before you finish".
- **What lets a change merge:** `pytest --critical --integration` (the files of `tests/critical.txt` and the test files
  the branch added or changed), green on GitHub Actions (`.github/workflows/tests.yml`) for the PR.
- **Every night every test runs.** A failure of the night (the open issue labelled `nightly`) is mended first the next
  morning, before anything new is merged.
- For every test before the merge (a change to the store, to the browser code, to how tests run):
  `gh workflow run tests.yml --repo openteams-ai/nova --ref <branch>`.
- **Spot checks while building.** `pytest --near --integration` chooses them from the diff: the tests of the changed test
  files, and the nearest that use each changed thing (`AGENTS.md`, "Checks before you finish"). Only the nightly run runs
  every test. Add the files or `-k` it can't tell from the diff: the tests that list the overlay's or a module's parts exactly
  (expected actions and skills, sidebar views, the access table, the definitions layout). Targeted runs stop at the first failure (pytest `-x`). A full run (`scripts/test-parallel.sh` with no
  files named, with or without `--critical`, or CI) runs to the end and lists every failure, so all of them get fixed in one pass.
  `NOVA_TEST_ALL=1` makes a targeted run go to the end;
  `NOVA_TEST_FAST=1` locally, or `gh workflow run tests.yml --ref <branch> -f fast=true` on CI, makes a full run stop
  at the first failure (`-f coverage=true` always runs everything).
- Locally, integration tests run against `scripts/test-mongo.sh`; leave other sessions' containers alone.
- **Wait for CI without polling.** Get the run id with `gh run list --repo openteams-ai/nova --branch <branch> -L 1`.
  Then run `gh run watch <id> --repo openteams-ai/nova --interval 120 --exit-status` as a background command and wait to
  be told it ended.
  - Never check more often than every 2 minutes, and never in a shell wait loop. Fast polling has used up the
    account's GitHub API allowance before, which locked out every session.
  - `gh api rate_limit` shows what's left.
- **Reading failures:**
  1. Download the run's logs: `gh run download <id> --repo openteams-ai/nova -D <dir>`.
  2. Find the failing tests: `grep -rhE '^(FAILED|ERROR) ' <dir>`.
  3. Compare them with `main`'s latest run, so failures that were already there aren't blamed on the branch.
- **No flaky tests.** A test that fails and then passes on a rerun has a bug. Find the source of variation and fix it
  the same day:
  - the clock: use `clock.real()`, and in tests `frozen_clock`
  - cache times
  - sort ties: rows get time-ordered ids from `nova/ids.py`
  - shared state
  - browser waits: go through `tests/chrome_helper.py`
  - threads that were never joined
- **Every new test is proven.** Break the line it guards, watch the test fail, then restore the line. A change that
  removes tests must not leave live core code untested. Check with the coverage mode:
  `gh workflow run tests.yml --repo openteams-ai/nova --ref <branch> -f coverage=true`.

## 5. Working in parallel with sub-agents

For a multi-phase plan or a batch of issues:

- **Build every phase or issue that can start now, all at once.** Each one is its own lane: a sub-agent in its own
  worktree and branch, owning its files. Integrate them, then test once in bulk (CI on the PRs, plus one walk at the
  end). Don't check in after each phase unless the plan asks for it.
- **Models:** sub-agents that change code (build, fix, merge-fix) run on Sonnet. Research, walks and review run on
  Opus. Pass the model explicitly, because a call that names no model falls back to Sonnet.
- **Every brief carries the same rules:**
  - the frozen decisions
  - the files the lane owns
  - `git commit -S -s`
  - keep core and modules generic
  - deterministic tests that are proven to fail without the fix
  - CI checks no more than every 2 minutes
  - sign anything posted to GitHub
  - never merge
- **Fixing CI failures:**
  1. Split the failures into lanes by file, with one fixer per lane, each in a worktree branched from the PR head.
  2. Merge the lanes into the PR branch with `git merge -S --signoff`, push, and let CI run again.
  3. If a round doesn't shrink the failures, stop and report the count and the trend, with options: fix and stop,
     check only the fixes, or go on. Don't chain rounds silently.
- Read each lane's diff yourself before integrating, not only its summary.

## 6. Review, merge and sign

- **Review:** read the whole diff and the CI result. `spectre-ns` can't approve its own PR, so post the review as a
  signed PR comment: `gh pr comment N --repo openteams-ai/nova --body-file <file>`.
- **Merge by fast-forward**, once the PR's run is green (§4) and no failure of the night is open. First stop any agent still working on the branch, and check that the
  branch head is the commit you reviewed. Then run:
  `git fetch . <branch>:main && git -c credential.helper= -c credential.helper='!gh auth git-credential' push github main`.
  GitHub then marks the PR merged.
  - If `main` moved on, rebase or merge `main` into the branch, signed, and let CI run again first.
  - A PR may merge red only when every failure is shown to be already on `main` and isn't a flake. Say so in the
    review comment.
  - Sub-agents never merge.
- **Sign every post.** Every issue, issue comment, PR comment and review ends with the line
  `— Claude (via Claude Code)`. A PR body ends with that line, then the Claude Code attribution line.
- **Clean up:** remove the lane worktrees and their branches, and delete throwaway remote branches. If the issue is
  done, comment on it with the PRs that closed it (signed).
