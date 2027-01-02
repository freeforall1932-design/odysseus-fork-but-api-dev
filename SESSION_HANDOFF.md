# Session Handoff

## Current state — 2027-01-02, fifth upstream sync on PR #43 (not merged)

| | |
|---|---|
| Branch | `arena/ad007235-odysseus-fork-but-api-dev` |
| Base | `main` @ `58b8d7d`; upstream sync merge `73689073` (dev @ `63875932c6`) on top |
| Upstream baseline | upstream `odysseus-dev/odysseus` `dev` @ `63875932c6` (895 commits since `69f79a0c`) |
| PR | **#43** — open, base `main`, merge with a **merge commit**; never squash/rebase |
| CI | 1 red (`pytest (shard 3/6)`), everything else green on the 2027-01-01 push |

Everything below is on this branch. Do not merge until the one red check is green
(see §3). PR base stays `main` — do not retarget to `dev`.

## 1. What this branch is

Fifth upstream sync (see `UPSTREAM_SYNC.md` sync log, 2027-01-01 row) plus the
fork's own work since PR #42:

- `7c76af35` feat(setup): one-command native install, port default 7011 everywhere
- `e7d9f7de` fix(lint): restore ruff F821/F811 gate (`import re` + `# noqa: F811` convention)
- `86a950fa` fix(ci): close the two pre-existing gates red on `main` — gitleaks fixture + env reference
- `f6e279e9` docs: improvement review, opencode architecture study, native port guard
- `3433fe88` / `89e46803` fix(tests) + test: converge the pytest gates onto the downstream tree
- `741ef5b3` docs(sync): record the fifth-sync pytest-gate deterministic fixes
- Merge `73689073`: upstream `dev` @ `63875932c6` (release-1.0.4 line, #7663 → #7803),
  ~1,576 files, +134,896/−43,413 including the merge. 35 conflicts resolved by hand
  (see `UPSTREAM_SYNC.md` for the file-by-file table; `tests/css_snapshot/baseline.json`
  took **upstream's** baseline).

## 2. Verification status

- `upstream_sync.py --check-only`: 29/29 PASS (recorded at merge time).
- Targeted suites green in-sandbox at merge time: 609 llm_core-family, 147 browser/tool-policy,
  327 authority, 81 hermes/key-pool, provider/auto/council/route batches.
- `npm ci` OK with downstream pins (Playwright 1.66.1, dompurify 3.5.2, bombadil ^0.9.0, acorn 8.19.2).
- App boot diagnostic OK (sandbox Python 3.11.2 vs the 3.11.5 floor — diagnostic only, see §5).
- CI (`gh pr checks 43`): all shards green except **pytest shard 3/6**
  (run `53218990064`, step 20 `pytest -q -rs --shard 3/6`, failed twice — attempt 1
  2027-01-02T06:59Z±, attempt 2 07:13:36Z → 07:23:09Z; job `164951628551`).
  Deterministic, single test, see §3.
- Chromium regression shards (4), native Node, portability, gitleaks, actionlint,
  Trivy, pip-audit (advisory, `continue-on-error`): green or documented-red.
- Uninvestigated, now **twice with identical signature**: `ci / PR checks`
  (`.github/workflows/pr-description-check.yml`, `pull_request_target`) ends
  `startup_failure` in ~0 s on every push — runs `53218987449` (2027-01-01 push)
  and `53268669044` (docs push). `gh run view` reports "This run likely failed
  because of a workflow file issue"; logs are absent; job-level API is empty.
  The run never enters the PR's `statusCheckRollup`, so it does not block the
  merge formally, but it is a real red run on every push. Suspected: repo-level
  restriction on `pull_request_target` (the same repo returns 403 for
  `actions/permissions` via this app token, so verify as owner) — needs owner
  eyes in Settings → Actions, not a code change.

## 3. The one red gate — CSS computed-style snapshot

**Failing test:** `tests/test_css_computed_style_snapshot.py::test_computed_styles_match_the_committed_baseline`
— `AssertionError: computed styles moved against tests/css_snapshot/baseline.json`
(all 72 variants; ~49 element keys incl. `login/body`; digest changed).

**Conclusion (high confidence):** the in-tree baseline is upstream's record from
`18c35e51` (Playwright 1.63-era Chromium), which replaced/was preferred over the
fork's PR #42 baseline (`d66bed59079bbf3f…`, recorded 2026-12-30 with Playwright
1.66.1 = Chrome 161, matching today's CI) in merge `73689073`. The branch's CSS
deltas vs the record touch no failing selector; `login.html` has no external
stylesheets at all, so no cascade argument explains `login/body`. The drift is the
stale/mismatched baseline, not a fork regression. Full evidence and the exact
remedy commands are in `CSS_SNAPSHOT_BASELINE_FINDINGS.md` (untracked→committed
with this file) and the junit/log copies the owner uploaded to Drive
(folder `0AA6uBUWjc482Uk9PVA`, 2027-01-02T07:33Z).

**Remedy (documented by the harness itself):** on a machine whose Chromium matches
CI (1.66.1 / Chrome 161):

```bash
npm ci && npx playwright install chromium
python scripts/css_snapshot.py --write-baseline
git add tests/css_snapshot/baseline.json && git commit
```

then re-check `gh pr checks 43`. This was **not** run — no Chromium is reachable
from the dev sandbox (browser download blocked) and the baseline must be recorded
on a CI-equivalent environment. Owner elected to do it later; nothing else in this
branch changes it.

## 4. Known limitations & environmental artifacts (not code defects)

- Sandbox Python is 3.11.2 < the repo's 3.11.5 floor → `app.py` carries an
  **uncommitted, local-only** diagnostic shim (`ODYSSEUS_UNTESTED_INTERPRETER_DIAGNOSTIC=1`
  warns instead of aborting) so import-time diagnostics can run. **Never commit it.**
- Playwright Chromium is not installable in this sandbox → all browser/snapshot
  tests are unverifiable locally; CI is the oracle.
- Local reproduction of shard 3/6 surfaced only one unexplained failure:
  `tests/test_email_reader_text_edits.py::test_cut_and_joined_mail_stays_text`
  (branch-added via the sync, `node --input-type=module` exits 1 at `[eval1]:5:32`).
  It does **not** appear in CI (attempt-2 junit lists only the snapshot test), so
  treat as a local-environment artifact; do not "fix" without a CI repro.
- soupsieve 4.1.6 + Python 3.11.2 artifacts, ext4 stale-inode oddities, missing
  `bubblewrap`/tmux — all sandbox-local, all confirmed environmental.
- 44 of 371 shard-3 files don't exist on `main`; ~126 intersect this branch's changes;
  43 require Chromium/playwright/node/tmux and were not locally runnable.

## 5. Unrun / unfinished work (see WORKLIST.md §"Fifth sync…" for the checklist)

- **CSS baseline re-record + CI re-check** — the merge blocker.
- Startup-failure run `53218987449` — undiagnosed.
- Upstream `dev` CI health — unknown (upstream runs are `null`/`cancelled`; cannot be cited as evidence either way).
- `pip-audit (advisory)` is red by design (`continue-on-error: true`), upstream pin `soupsieve>=4.0.0` pulls Python ≥3.11.5 inside pip-audit's faked env — do not chase.
- End-to-end boot with real keys (`uvicorn app:app` + `POST /api/hermes/run`) — tracked since the previous handoff, still open.
- Track B follow-ups (B3/B4/B7/B8/B9/B10/B11/B13) — unchanged from WORKLIST.md.

## 6. Do / don't

- Push only to `arena/ad007235-odysseus-fork-but-api-dev`; open/merge PRs only from here.
- Merge PR #43 with a **merge commit**; never squash/rebase; do not retarget base; do not merge until §3 is green.
- Do not weaken PR body, gates, or the snapshot test; do not edit workflows to pass; fix the code or re-record per §3 with the owner's go-ahead.
- Do not commit: `app.py` shim, `CSS_SNAPSHOT_BASELINE_FINDINGS.md` decisions, `/tmp` artifacts, Drive-downloaded CI zips (moved to `/tmp/shard3-ci/`).
- `gh pr checks 43` is the CI oracle; artifact/job-log downloads are blocked from the sandbox — ask the owner for files instead of retrying `gh api` downloads.

## 7. Files in this handoff set

- `SESSION_HANDOFF.md` — this file (rewritten for the fifth sync / PR #43)
- `WORKLIST.md` — checklist appended ("Fifth sync — leftover, unfinished, unrun")
- `UPSTREAM_SYNC.md` — fifth-sync row annotated with the CI red + remedy pointer
- `CHANGELOG.md` — created; seeded with this sync
- `CSS_SNAPSHOT_BASELINE_FINDINGS.md` — full failure forensics for §3
