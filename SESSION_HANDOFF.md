# Session Handoff

## Current state — 2027-01-02 (UTC), PR #43 merged with one red gate (owner decision)

| | |
|---|---|
| Branch | `arena/ad007235-odysseus-fork-but-api-dev` → **merged into `main`** (merge commit; PR #43) |
| Base | `main` @ `58b8d7d`; upstream sync merge `73689073` (dev @ `63875932c6`) on top |
| Upstream baseline | upstream `odysseus-dev/odysseus` `dev` @ `63875932c6`; **52 commits behind since** (tip `1f033110`, releases 1.0.8/1.0.9) |
| Merge method | merge commit, base `main` (per fork rule; never squash/rebase sync PRs) |
| Merged as | `6f98c0c3` — **PR #43 MERGED 2027-01-02T08:09:21Z** |
| CI at merge | 29 pass · 1 skipping · **1 fail (`Python tests (pytest 3/6)`, deterministic)** |
| Follow-ups | issue **#44** (sixth-sync conflict, 5 files) · `Deploy GitHub Pages` red on `main` · **USER-ONLY tasks — see §2a** |
| Tracked as | **Later-session + user-only fixes** — see §3 and WORKLIST.md "Later session" |

The owner explicitly approved merging with the shard-3/6 CSS snapshot check red,
with the fix deferred to a later session and everything broken recorded here and
in `WORKLIST.md` / `CHANGELOG.md` / `CSS_SNAPSHOT_BASELINE_FINDINGS.md` / `UPSTREAM_SYNC.md`.

## 1. What this branch was

Fifth upstream sync (see `UPSTREAM_SYNC.md` sync log, 2026-01-01 row, annotated
2027-01-02) plus the fork's own work since PR #42:

- `7c76af35` feat(setup): one-command native install, port default 7011 everywhere
- `e7d9f7de` fix(lint): restore ruff F821/F811 gate
- `86a950fa` fix(ci): close two pre-existing gates red on `main` (gitleaks fixture + env reference)
- `f6e279e9` docs: improvement review, opencode architecture study, native port guard
- `3433fe88` / `89e46803` fix(tests) + converge pytest gates onto the downstream tree
- `741ef5b3` docs(sync): record the fifth-sync pytest-gate deterministic fixes
- `1cef8a1a` / `989bcc03` docs(sync): handoff/worklist/changelog/findings (incl. the
  recurring `pull_request_target` startup_failure note)

## 2. What is red / broken right now (all known, none fixed at merge)

1. **`Python tests (pytest 3/6)` — FAILURE, deterministic across 3 runs.**
   Failing test: `tests/test_css_computed_style_snapshot.py::test_computed_styles_match_the_committed_baseline`
   (`computed styles moved against tests/css_snapshot/baseline.json`, all 72
   variants; `login/body` included). Root cause: HEAD carries upstream's
   `18c35e51` baseline (`9445247d7eee4d64`, Playwright 1.63-era Chromium), which
   cannot reproduce under today's fork CI (Playwright 1.66.1 / Chrome 161); the
   fork's own CI-matched baseline from PR #42 (`d66bed59079bbf3f`) is equally
   unusable here (~6,100 CSS lines and 9 inventory entries moved since).
   Run occurrences: `53218990064` (attempts 1–2), `53268850856` (docs push; job
   `164964605768`, step "pytest (shard 3/6)", 07:54:54Z→08:04:03Z).
   **Fix:** re-record on a CI-equivalent machine — `python scripts/css_snapshot.py --write-baseline`
   (see §3). Evidence: `CSS_SNAPSHOT_BASELINE_FINDINGS.md`.
2. **`ci / PR checks` (`.github/workflows/pr-description-check.yml`, `pull_request_target`) —
   `startup_failure` in ~0 s on every push.** Seen on `53218987449` and
   `53268669044`. Not in `statusCheckRollup`, no logs, no merge-blocking effect,
   but red on every push until root-caused. Suspected repo-level restriction on
   `pull_request_target` (app token gets 403 on `actions/permissions`); needs
   owner eyes in Settings → Actions. Not a code bug as far as anyone can tell.
3. **Sixth sync — upstream moved on, automation hit a conflict, nothing was pushed.**
   The post-merge `main` push (`53270406067`, 2027-01-02T08:11) tried to sync
   `source/dev @ 1f033110` into `main` and **conflicted in 5 files**:
   `routes/cookbook_routes.py`, `src/llm_core.py`, `static/index.html`, `static/sw.js`,
   `tests/test_chat_skeleton_ascii.py`. The automation opened conflict issue
   **#44** (`Upstream sync conflict: freeforall1932-design/odysseus-fork-but-api dev @ 1f033110`)
   with per-file playbook; resolution requires a **new branch**
   (`sync/manual-1f033110` per the issue), so it cannot be done on this session's
   branch — run it as its own session. Upstream tip `1f033110` carries releases
   1.0.8 (`134d35a7`) and 1.0.9 (`b6b6d326`) + ~50 Ajax/task/agent fixes. None of
   the 52 commits touches `static/css/`, `tests/css_snapshot/`,
   `scripts/css_snapshot.py`, `.github/workflows`, or the Playwright pin — a
   baseline recorded against this tree stays valid across the sixth sync.
4. **`Deploy GitHub Pages` — red on `main` push** (run `53270406113`, 2027-01-02T08:09Z,
   25 s): fails in `actions/configure-pages` ("Not Found"). Almost certainly the
   repo's GitHub Pages site is not enabled/configured (deployment/config issue,
   not code). **Owner-only fix** — see §2a.

## 2a. USER-ONLY (owner) tasks — things nobody can do from this sandbox

Do these (any order except where noted):

- [ ] **Re-record the CSS snapshot baseline** on your machine (this sandbox cannot
  reach the Chromium CDN): `git checkout main && git pull && npm ci &&
  npx playwright install chromium && python scripts/css_snapshot.py --write-baseline`
  → verify `--check` prints `computed styles match the baseline` → commit
  `tests/css_snapshot/baseline.json` (push via PR per convention, merge commit) →
  confirm shard 3/6 green on `main`. *Unblocks the only failing gate on `main`.*
- [ ] **GitHub Pages**: fix `Deploy GitHub Pages` (Settings → Pages — enable it and
  point Source at the right branch/path, or retire the workflow if Pages is unused;
  the failure is in `configure-pages`, before any build). Red on every push until fixed.
- [ ] **`pull_request_target` startup_failure** (`ci / PR checks`): check
  Settings → Actions → permissions for this repo (app token gets 403 on
  `actions/permissions`). If the repo restricts `pull_request_target`, either allow
  it for this workflow or retire it; do not weaken its scripts just to turn it green.
- [ ] **Sixth sync conflict (issue #44)**: needs its own session/branch
  (`sync/manual-1f033110`), merge PR with a merge commit. Assign to an agent session
  with full-repo write access, or resolve per the playbook in issue #44. Do not fold
  it into anything else.
- [ ] After each fix on `main`, confirm the post-merge CI run (`gh run list --branch main`)
  ends with shard 3/6 green and Pages green (once configured).
- [ ] Decide whether `Android`/Firebase/`Deploy` workflows should exist at all on
  this fork (if Pages is unused, say so and the workflow can be removed in the next
  sync PR — do not disable gates ad hoc).
4. **Chromium application regressions (1/4) (2/4) (3/4)** pending on the last run at
   the time of writing; (4/4) passed. Expected green; confirm via `gh pr checks 43`
   or the post-merge `main` run.
5. **`pip-audit (advisory)`** passes now; advisory job, `continue-on-error`, do not chase.
6. Local-sandbox limitations unchanged (Python 3.11.2 vs floor 3.11.5; no Chromium;
   `tmux` stub; undiagnosed local-only
   `test_email_reader_text_edits.py::test_cut_and_joined_mail_stays_text` — does not
   appear in CI failures; treat as sandbox-only).

## 3. Later-session order of operations (do these before relying on CI)

1. **Re-record the CSS baseline** in a Chromium-161 environment (owner's machine):

   ```bash
   git checkout main && git pull
   npm ci && npx playwright install chromium
   python scripts/css_snapshot.py --write-baseline
   python scripts/css_snapshot.py --check          # must print "computed styles match the baseline"
   git add tests/css_snapshot/baseline.json
   git commit -m "test(css): re-record baseline after the fifth sync (Chromium 161)"
   git push origin main   # or PR, per repo convention
   ```

   Then confirm shard 3/6 is green on `main`.
2. **Sixth upstream sync** (52 commits, `63875932c6..1f033110`): let the
   `upstream-sync.yml` automation open its PR (it runs on pushes to `main`) or run
   the fast path in `UPSTREAM_SYNC.md`. Conflicts expected: none in the CSS/snapshot
   area (untouched). After it merges, `gh pr checks` for its run is the oracle.
3. **Sixth sync (issue #44)** — dedicated session on a fresh `sync/manual-1f033110`
   branch; resolve the 5 conflicted files per the issue playbook; `upstream_sync.py
   --check-only`; PR into `main` with a merge commit.
4. **Root-cause `ci / PR checks` startup_failure** — owner checks repo Settings →
   Actions for `pull_request_target` restrictions.
5. **Fix `Deploy GitHub Pages`** — owner enables/configures Pages (or the workflow is
   retired via a reviewed PR if unused).
6. **Unrun/unverified backlog** (full list in WORKLIST.md): full-boot smoke with real
   keys; end-to-end agent-team boot; `test_email_reader_text_edits.py` local anomaly
   (only if it reproduces on CI/main); upstream CI health remains unverifiable
   (runs are `null`/`cancelled`).

## 4. Do / don't

- `main` now contains PR #43 including this document set. The **first** task in the
  next session must be §3.1 (baseline re-record). Until it lands, `main` is red on
  shard 3/6 and that gate carries no signal.
- Do not hand-edit `baseline.json`; do not skip/weaken the snapshot test; do not
  edit workflows to pass gates; do not squash/rebase a sync PR.
- The local-only `app.py` diagnostic shim (`ODYSSEUS_UNTESTED_INTERPRETER_DIAGNOSTIC=1`)
  stays out of every commit — verify `git status` shows nothing but intended files.
- Never cite upstream CI as evidence (nothing runs there).
- Drive copies of the failing junit/logs live in folder `0AA6uBUWjc482Uk9PVA` (owner's Drive).

## 5. Files in this handoff set

- `SESSION_HANDOFF.md` — this file
- `WORKLIST.md` — "Fifth sync" section updated; see "Later session" checklist
- `CHANGELOG.md` — "Known issues" records the accepted red-at-merge decision
- `UPSTREAM_SYNC.md` — sync log annotated with the red + deferral
- `CSS_SNAPSHOT_BASELINE_FINDINGS.md` — full failure forensics and remedy
