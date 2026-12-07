# Install the software factory

You are a coding agent installing this factory into the user's project. Copy
what's generic, adapt what's repo-specific, verify it, and report. Work in the
project's root.

The source is the repository `spacewitch123/software-factory`. Fetch it
with the user's `gh` login into a temporary folder outside the project:

```bash
SRC="$(mktemp -d)/software-factory"
gh repo clone spacewitch123/software-factory "$SRC" -- --depth 1
```

If the user pointed you at a local folder instead, use that as `$SRC`.

Ask the user two questions before you start:

1. **Where do this project's issues live: GitHub issues or Linear?** For
   Linear, also ask for the team key (the prefix of its issue ids, `ENG` in
   `ENG-123`) and, if the team covers several products, the project. Code and pull requests stay on GitHub either way.
2. **Commit the factory to the project, or keep it on this machine only?**
   Shared repos often shouldn't carry it. The answer changes steps 2 and 4
   (see "Local-only install").

## 0. Check the project

Stop and tell the user if any of these fail:

- It's a git repo with an `origin` on GitHub, and `gh auth status` shows a user
  who can push to it and manage its labels.
- Its default branch (`gh repo view --json defaultBranchRef`) exists on
  `origin`.
- `claude --version` is 2.1.257 or later (the intake agent runs on Fable).
- For Linear: `LINEAR_API_KEY` is set in the shell that runs Claude Code. If
  not, ask the user to create a personal API key in Linear (Settings → Security
  & access → Personal API keys) and add `export LINEAR_API_KEY=...` to their
  shell profile themselves. Never write the key into the project, a config
  file or a commit, and never ask them to paste it to you.
- `python3 --version` is 3.10 or later. The scripts use only the standard
  library.
- `agent-browser --version` works. The builder and the UX and UI reviewers use
  it to look at pages. If it's missing, ask the user, then
  `npm install -g agent-browser && agent-browser install` (it downloads Chrome).
- None of the files in step 1 already exist. If one does, show the user the
  clash and ask before overwriting.

## 1. Copy

Copy these files to the same paths in the project, unchanged:

```
.claude/skills/factory/SKILL.md
.claude/agents/intake.md
.claude/agents/spec-writer.md
.claude/agents/builder.md
.claude/agents/reviewer-code.md
.claude/agents/reviewer-security.md
.claude/agents/reviewer-ux.md
.claude/agents/reviewer-ui.md
.claude/agents/approver.md
factory/config.json
factory/checks.sh
factory/bin/job
factory/bin/gate
factory/bin/route
factory/bin/tracker.py
factory/dashboard.html
```

```bash
for f in <the paths above>; do
  mkdir -p "$(dirname "$f")" && cp "$SRC/$f" "$f"
done
chmod +x factory/checks.sh factory/bin/job factory/bin/gate factory/bin/route
```

Don't copy `README.md`, `DESIGN.md`, `INSTALL.md`, `LICENSE`, `examples/`,
`tests/`, `.github/` or `docs/`. They describe the reference, not the user's project.

## 2. Adapt

**`factory/checks.sh`.** Replace the placeholder with the project's real
checks: install dependencies if a fresh worktree needs them, then lint,
typecheck, tests and build, whichever the project has. If tests or the build
need a gitignored env file, link the main checkout's (the helper at the top of
`checks.sh`). If tests share one local database, add the lock helper, so two
jobs' gates never run against it at once. Find them in
`AGENTS.md`, `CLAUDE.md`, `package.json` scripts, `Makefile`, `pyproject.toml`
and CI config. The script runs with a job's worktree as its working directory.
It must be non-interactive, must not rewrite files (no `--fix`, no
`--update-snapshots`), and must exit non-zero on any failure. Keep
`set -euo pipefail`.

**`factory/config.json`.**

- `base_branch`: the default branch.
- `merge_method`: `merge`, `squash` or `rebase`, one the repo allows
  (`gh api repos/{owner}/{repo} --jq '{allow_merge_commit, allow_squash_merge, allow_rebase_merge}'`).
- `protected_paths`: keep the factory entries and don't add the project's
  tests. Drop `.github/workflows/*` only if the user wants factory jobs to
  change CI. Features legitimately change existing tests (a new required field
  changes every fixture), and a protected test blocks the job with no way
  through. The code reviewer catches weakened or special-cased tests instead.
  Add a path only when no job should ever change it. They are fnmatch
  patterns, so `*` also matches `/`.
- `ports`: move `base` if the project already uses ports 5100–5199.
- `checks_timeout_seconds`: time `checks.sh` on the base branch in step 3 and
  raise the limit if one run takes more than a third of it.
- Leave `concurrency`, `auto_merge`, `max_rounds`, `max_cost_usd`, `routing`,
  `surface_reviewers` and `prices_usd_per_mtok` as they are unless the user asks.

**Agents.** The checklists are general on purpose. Tailor them to the stack
without changing their structure, file names, first-line formats or one-line
replies:

- `reviewer-security.md`: this project's hot spots (its auth, its data access
  rules, its payment and webhook code, where user input meets queries or HTML).
- `reviewer-ui.md`: where the design tokens, theme and shared components live.
- `reviewer-ux.md`: the kinds of users the app has.
- `approver.md`: what a human must always see in this project, added to the
  ESCALATE list.
- `intake.md`: one line under **Decide** saying what the project is for, so
  intake can tell what belongs.

**`AGENTS.md`** (or `CLAUDE.md`, whichever the project uses; create `AGENTS.md`
if neither exists). Every agent reads it. Make sure it says:

- how to set up a fresh checkout (install dependencies, env files to copy);
- how to start the dev server on a given port, if the project has one;
- the validation commands, matching `factory/checks.sh`.

Then add a short section:

```markdown
## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve, one PR per issue. State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.
```

**`.gitignore`.** Append these two lines:

```gitignore
/factory/jobs/
/.worktrees/
```

`factory/jobs/` is runtime state (job metadata, specs, reviews, check logs)
local to the machine running the factory. Each job's worktree is a full
checkout in `.worktrees/<job-id>`. Neither belongs in the repo. Everything you
copied in step 1 does: the skill in `.claude/skills/factory/`, the agents in
`.claude/agents/` and the rest of `factory/` are part of the project and get
committed, so ignore only these two paths, never `.claude/` or `factory/`.

**Tracker.** In `factory/config.json`, set `tracker` to `github` or `linear`.
For Linear, set `linear.team` to the team key. If that team holds more than
this product (check its projects with the user), set `linear.project` to this
repo's project name, or the factory will take other products' issues. Leave
`linear.api_key_env` as `LINEAR_API_KEY` unless the user keeps the key under
another name.

With Linear, the factory comments on the Linear issue, moves its labels, and
moves it to the team's first Done state when the PR merges. The PR body says
`Closes ENG-123`, so if the user has Linear's GitHub integration, the PR also
shows on the issue. The integration is optional.

**Labels.** Ask the user first: this changes their GitHub repo or Linear team.
Then create them in the tracker:

```bash
factory/bin/job setup-labels
```

## Local-only install

When the user wants the factory on this machine only, keep every factory file
out of the project's history:

- Don't touch `.gitignore`, `AGENTS.md` or `CLAUDE.md`. Append the paths to
  `.git/info/exclude` instead, which git never shares:

  ```gitignore
  /factory/
  /.worktrees/
  /.claude/skills/factory/
  /.claude/agents/intake.md
  /.claude/agents/spec-writer.md
  /.claude/agents/builder.md
  /.claude/agents/reviewer-code.md
  /.claude/agents/reviewer-security.md
  /.claude/agents/reviewer-ux.md
  /.claude/agents/reviewer-ui.md
  /.claude/agents/approver.md
  ```

- It still works: the scripts and agents run from the main checkout, so the
  job worktrees don't need the files.
- Put what you would have added to `AGENTS.md` (setup, ports, demo accounts)
  into the agents' own instructions instead.
- Set `concurrency` to 1 if jobs would share a local dev database.
- Skip step 3's committable check and step 4's commit. The labels still go on
  GitHub, and jobs still push `factory/*` branches and open PRs there: ask
  before creating the labels.
- Tools that don't read git's ignore files (some linters) will see
  `.worktrees/` in the main checkout. Tell the user which ones.

## 3. Verify

1. In the project root, on the current branch, `bash factory/checks.sh` exits 0.
   If it fails there, the factory can never pass a job: fix the
   script (not the project) or tell the user what's broken.
2. `factory/bin/job queue` runs without an error.
3. Each file in `.claude/agents/` has only these frontmatter keys: `name`,
   `description`, `tools`, `model`, and `hooks` on the builder. Claude Code
   ignores unknown keys without a warning, so a typo silently changes behaviour.
4. `python3 -m json.tool factory/config.json` succeeds.
5. `git check-ignore factory/jobs/x .worktrees/x` prints both paths, and
   `git status --porcelain --untracked-files=all` lists every file from step 1
   (the skill, the agents and `factory/`) as committable.

## 4. Hand over

Stay on the branch the user is on: don't create or check out another branch.
Commit the install there with a one-line message and show the user the diff.
Ask before pushing: the factory branches every job from `origin/<base_branch>`,
so the install must be on that branch there before the first run.

Then tell the user, in a few lines:

- Label one or two small issues `factory`, then run `/factory run` in Claude
  Code from the project root.
- Every job ends as a PR that waits for them: approved ones labeled
  `factory:ready-to-merge`, the rest labeled `factory:needs-human` with a
  question. Approve one by merging it on GitHub, or tell the factory what to change with
  `/factory <anything>`. Automatic merging stays off until they set
  `auto_merge` to true, after they've checked enough PRs to trust it.
- Intake runs on Fable, once per issue. Depending on their plan, Fable can
  bill to usage credits rather than the plan's included usage.
- A job stops and asks them once it has cost `max_cost_usd` (API-equivalent).
- It runs one job at a time (`concurrency: 1`), because the Opus builder uses
  most of each job's usage. Raise it only if their plan has room.
