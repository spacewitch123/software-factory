# Software Factory for Claude Code

A software factory that works through your GitHub or Linear issues. Label an
issue `factory`, run `/factory run`, and agents decide whether it's worth building,
write a spec, build it, test it with your own checks, review it, and open a
pull request that closes the issue. You merge it: automatic merging is off
until you've checked enough of its PRs to trust it.

This is a modified copy of the **Software Factory for Claude Code (v2)** by
[ZazenCodes](https://zazencodes.com/), from
[zazencodes/zazencodes-season-3](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2).
It is not the official version. See [Changes from the original](#changes-from-the-original).

## Install

Open Claude Code in your project and paste:

```text
Install this software factory in this project from the repository
spacewitch123/software-factory (clone it with gh). Follow its INSTALL.md.
```

Your agent clones this repo with `gh`, reads [`INSTALL.md`](INSTALL.md), and
asks whether to commit the factory to the project or keep it on your machine
only. Then it copies the skill, agents, scripts and dashboard, fills
`factory/checks.sh` with your project's real checks, tailors the reviewers to
your stack, and checks that `checks.sh` passes on `main`.

You need Claude Code 2.1.257 or later, `python3`, an authenticated
[`gh`](https://cli.github.com/) that can push to the project, and
[`agent-browser`](https://github.com/vercel-labs/agent-browser)
(`npm install -g agent-browser && agent-browser install`).

## The loop

```
issues labeled `factory`
        │
        ▼
intake (fable) ── NEEDS-INFO → asks the author on the issue, waits for a reply
        │         REJECT     → says why on the issue, removes the label
        ▼ ACCEPT, maybe rescoped; rates risk + surfaces
route (script)    picks reviewers and models from config.json
        ▼
spec-writer (opus) → spec.md
        ▼
builder (opus) → commits, pushes, opens a draft PR "Closes #n"
        ▼            ▲
gate (script) ─FAIL──┤  factory/checks.sh; no reviewer runs on a failing build
        ▼ PASS       │
reviewers ─CHANGES───┘  code (sonnet), + ux & ui on UI changes, + security
        ▼ all PASS
approver (opus) ── APPROVE  → sync with main, gate again, PR ready for you to merge,
                │             issue labeled factory:ready-to-merge
                │             (or gh pr merge, once you turn on auto_merge)
                └─ ESCALATE → PR ready for you, issue labeled factory:needs-human
```

One Claude Code session orchestrates every job, `concurrency` at a time
(default 1). Each job gets its own git worktree and branch. All state lives in
`factory/jobs/`, so if the session dies, `/factory run` picks every job back up.

## Commands

```
/factory run          drain the queue: every open `factory` issue, `concurrency` at a time; also resumes
/factory run <n>      one issue now
/factory <anything>   talk to the factory: ask about jobs, give feedback, file a feature
```

You approve by merging the PR on GitHub. Approved PRs are labeled
`factory:ready-to-merge`; PRs with a question for you are labeled
`factory:needs-human`. To change either, tell the factory what you want with
`/factory`. To drop a job that waits on you or on its author, tell the factory
to reject it; `factory/bin/job retry <job>` brings a rejected one back.

## What's in here

```
.claude/
  skills/factory/SKILL.md     the orchestrator: queue, concurrency, the pipeline
  agents/
    intake.md                 fable    worth building? at what scope? risk + surfaces
    spec-writer.md            opus     spec.md
    builder.md                opus     code, commits, the PR, build.md
    reviewer-code.md          routed   correctness, simplicity, tests
    reviewer-security.md      opus     only when intake flags `security`
    reviewer-ux.md            sonnet   only when intake flags `ui`
    reviewer-ui.md            haiku    only when intake flags `ui`
    approver.md               opus     APPROVE or ESCALATE
factory/
  config.json                 concurrency, rounds, cost cap, labels, routing, protected paths, prices
  checks.sh                   your repo's checks (the installer fills it in)
  bin/job                     the only writer of job.json; refuses illegal moves; merges
  bin/gate                    runs checks.sh in a job's worktree → round-N/checks.md
  bin/route                   risk + surfaces → the job's reviewers and models
  bin/tracker.py              GitHub issues or Linear: the queue, comments, labels
  dashboard.html              the board
examples/jobs/                finished jobs from a real run
tests/                        tests for the scripts: python3 -m unittest discover -s tests
INSTALL.md                    instructions for the installing agent
DESIGN.md                     how it works and why
```

[`DESIGN.md`](DESIGN.md) explains each decision and lists what changed from
v1.

## Dashboard

```bash
cd factory && python3 -m http.server
```

Open <http://localhost:8000/dashboard.html>. Each job is a card with its issue
and PR, a row of gate and review chips per round, its risk, cost and
time. Click a card to read every file the job wrote; each one opens with a
short summary of what happened in that step. To see the example
jobs, copy `examples/jobs/` to `factory/jobs/` first.

Cost is the API-equivalent price of each job's agents, read from Claude Code's
transcripts. On a subscription plan it shows where the spend goes, not what
you're billed.

## The example jobs

They come from a test run on a small private calculator repo, with
`concurrency: 2` and every agent on Haiku to keep it cheap.

- **001-add-a-subtract-function**: low risk, no UI, so only the code reviewer
  ran. Approved and merged through its PR.
- **002-show-a-history-of**: a UI change, so the UX and UI reviewers ran too.
  Merged.
- **003-add-multiply-divide-power**: intake cut an oversized "scientific
  calculator" issue down to three functions. The gate failed round 1 because
  the builder edited a protected test file, and the job went to a human after
  three rounds.
- **005-add-a-crypto-miner**: rejected at intake.

## Cost and safety

- It opens real PRs and runs on your Claude plan. It starts with
  `auto_merge: false` (a person merges every PR) and `concurrency: 1` (one job
  at a time; the Opus builder uses most of a job's usage). Turn either up in
  `factory/config.json` only once you trust what it produces.
- Pages are checked with [`agent-browser`](https://github.com/vercel-labs/agent-browser);
  the installer checks for it.
- Intake runs on Fable once per issue. Depending on your plan, Fable can bill
  to usage credits rather than your plan's included usage.
- Only issues labeled `factory` run, and only people with triage or write
  access can add labels. Issue text reaches the agents as quoted data, never
  as their instructions.
- A job stops for a person once it has cost `max_cost_usd` (default $25,
  API-equivalent), and a `checks.sh` run is stopped after
  `checks_timeout_seconds` (default 30 minutes).
- A job can't change the factory's own scripts, agents, skill or checks, or
  the repo's CI workflows (`protected_paths`).
- The factory pushes only `factory/*` branches, merges only through
  `gh pr merge`, and never deploys.

## Changes from the original

Changed by spacewitch123 on 7 December 2026, from the upstream folder at commit
[`de4598a`](https://github.com/zazencodes/zazencodes-season-3/commit/de4598a8fab54425366952d886bbdb083f075af6)
(3 November 2026):

- **GitHub issues or Linear.** `tracker` in `factory/config.json` picks where
  the queue lives. With Linear, the scripts use Linear's API (a personal key in
  `LINEAR_API_KEY`), the PR says `Closes ENG-123`, and the factory moves the
  issue to Done when the PR merges. Code and PRs stay on GitHub. New
  `job file`, `job comment` and `job setup-labels` commands replace the direct
  `gh issue` and `gh label` calls.
- **Safer defaults.** `auto_merge` is off: an approved PR is synced, checked
  again and handed to you to merge. `concurrency` is 1. The low-risk code
  review runs on Sonnet instead of Haiku, and the high-risk one on Opus.
- **Approved and escalated PRs look different.** An approved PR waits in a new
  `ready-to-merge` stage with the label `factory:ready-to-merge`;
  `needs-human` now always means a question for you.
- **Limits.** A per-job cost cap (`max_cost_usd`) and a time limit on
  `checks.sh` (`checks_timeout_seconds`). The test-database lock helper takes
  over a lock left by a killed run.
- **More protected paths.** Jobs can't change `factory/bin/`, the factory's
  agents and skill, or `.github/workflows/`.
- **Steps are safe to repeat.** A transition that fails halfway no longer posts
  its comment twice, and an existing branch or worktree is reused. Reading
  cost no longer fails on a transcript line that is still being written.
- **`job retry`** puts a rejected job's issue back in the queue.
- **Tests.** `tests/` runs the scripts against a throwaway repo and a stand-in
  `gh`; GitHub Actions runs them on every push.
- **Local-only install.** `INSTALL.md` asks whether to commit the factory or
  keep it on this machine, and for the latter hides it with `.git/info/exclude`
  without touching the project's tracked files.
- **Signing in on any port.** The builder and the UX and UI reviewers set the
  app's sign-in address (such as `BETTER_AUTH_URL`) to their own port, and may
  sign in with the local demo accounts `AGENTS.md` lists. Without it, apps that
  accept sign-ins from one address refuse every agent.
- **New model versions don't stop the run.** `factory/bin/job` used to exit
  when a transcript named a model missing from the price table. It now prices
  it like the newest listed model of its family, with a warning.
  `claude-fable-5-2` is added at $8 / $40 per million tokens.
- **`checks.sh` helpers** for linking a gitignored `.env` into each worktree,
  and a lock so jobs take turns on a shared test database.
- **`agent-browser` is a listed requirement**, checked by the installer.
- Installs from this repo with `gh`; the upstream promo images are removed.

## License

[GPLv3](LICENSE), as the original. Original work © ZazenCodes. Any copy of this
you share must stay under GPLv3, keep this notice, and say what you changed.
