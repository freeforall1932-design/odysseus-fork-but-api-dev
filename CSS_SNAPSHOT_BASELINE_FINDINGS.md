# CSS computed-style snapshot test — why PR #43 shard 3/6 is red

**Date:** 2027-01-02 (UTC, matches CI log timestamps)
**Branch:** `arena/ad007235-odysseus-fork-but-api-dev` @ `89e46803` (PR #43, base `main`)
**Failing check:** `pytest (shard 3/6)` — run `53218990064`, step 20 (`pytest -q -rs --shard 3/6`), deterministic across both attempts.
**Failing test (the only one):** `tests/test_css_computed_style_snapshot.py::test_computed_styles_match_the_committed_baseline`

This file is an untracked diagnostic note. It is **not** part of PR #43 and must not be
committed unless you decide to keep it.

## Symptom (from the CI artifacts, downloaded from the user's Drive copies)

`AssertionError: computed styles moved against tests/css_snapshot/baseline.json.`

- `elements`: 49 drifted keys (e.g. `app-shell/cookbook-modal`, `app-shell/memory-modal`,
  `app-shell/settings-modal`, `app-shell/theme-modal`, `app-shell/search-overlay`,
  `app-shell/rename-session-modal`, `app-shell/custom-preset-modal`,
  `bench/.msg-ai`, `bench/.msg-user`, `bench/.modal`, `bench/.memory-item`,
  `bench/.cal-day`, `bench/.cal-event-item`, `bench/.sidebar-header`,
  `bench/.ge-layers-list`, `bench/.ge-topbar`, `bench/.hwfit-serve-topline`,
  `bench/.ask-user-card`, `bench/.session-skeleton-bubble.is-user`,
  `bench/.styled-confirm-box .modal-footer`, `login/body`, …)
- `variants`: **all 72** (3 pages × 24 variants — desktop/laptop/tablet/phone × dark/light × comfortable/compact/spacious).
- `digest_changed`: true. Full failure text is reproduced in the junit report
  (`pytest-report.xml` in the `pytest-junit-3-6.zip` artifact) and in the job log
  (`1_Python tests (pytest 3_6).txt`, and `20_pytest (shard 3_6).txt`).

## Why this is almost certainly NOT a cascade regression from this branch

1. **`login/body` cannot be affected by this branch's CSS at all.** `static/login.html`
   has no external `<link rel="stylesheet">`; its only diff vs the baseline record
   (`18c35e51`) is a JavaScript `fetch` body change (`simple_menu: true`). No CSS a
   cascade argument could use reaches that element. Something that is not the cascade
   explains at least this part of the drift — and the harness hashes whole variant
   payloads, so one moved value flips a variant and its element hash.
2. **No failing selector is touched by any CSS delta in the range.**
   `git diff 18c35e51..89e46803 -- static/css | grep -E '^\+'` matches none of
   `.msg-ai`, `.msg-user`, `.cal-day`, `.cal-event-item`, `.memory-item`, `.modal`,
   `.sidebar-header`, `.ask-user-card`, `.ge-*`, `.hwfit-serve-*`, `.styled-confirm-box`,
   `.session-skeleton-bubble`, etc. (the full list of `+` properties was swept).
3. The CSS deltas since the baseline was recorded are small and known:
   - `18c35e51..63875932c6` (upstream dev since the record):
     - `01-agent-chat.css`: execution-policy / plan-mode / chat-context-meter rework (#7651, #7654)
     - `05-documents.css`: `@media (max-width: 768px)` `.commands-off-notice` block
     - none of these selectors appear in the failing list.
   - Fork delta vs upstream tip (`git diff 63875932c6..89e46803 -- static/css`):
     `01-agent-chat.css` **+6 lines only** (new `.msg .role .key-resumed-marker` rule — unused by the inventory).
4. **The baseline at HEAD is upstream's, recorded with different tooling.**
   - HEAD `tests/css_snapshot/baseline.json` == upstream `63875932c6` blob
     (`digest 9445247d7eee4d64…`), recorded at `18c35e51` ("test(css): record the
     styles after the #7625 merge").
   - The fork's `main` (`58b8d7d`, PR #42) carries a **different** baseline created there
     (added in the PR #42 merge, digest `d66bed59079bbf3f…`) after the fork bumped
     Playwright **1.63.0 → 1.66.1** (`package-lock.json`; Chromium 161.0.8219.4).
   - CI today runs on GitHub Ubuntu 24.04 with `npm ci` → Playwright 1.66.1 →
     Chrome for Testing 161.0.8219.4. The in-tree baseline was captured with the
     Playwright/Chromium of 18c35e51. Cross-Chromium computed-value serialization
     differences (e.g. `color-mix()` results, `light-dark()`) would produce exactly
     this signature: a broad but partial element set, **every** variant flipped,
     deterministic across fresh CI machines.
   - The merge `73689073` ("Merge upstream fork … dev @ 63875932c6 into main") is
     where the fork's PR #42 baseline was replaced by upstream's stale copy.
5. Determinism: both CI attempts failed step 20 only; attempt-2 junit lists this
   single test with the drift above (attempt-1 junit was not downloaded — GitHub
   artifact blob download is blocked from this sandbox; the Drive copy you uploaded
   was used instead). Determinism across fresh VMs also rules out machine randomness.

## What is NOT the problem

- Not the fork's CSS, JS, or HTML (`static/js/*`, `static/sw.js`: +2/−1, `chat.js`
  +65 — none feed the snapshot's measured selectors via cascade).
- Not the workflow file (`ci.yml` unchanged in this branch vs main).
- Not the harness (`scripts/css_snapshot.py`, `tests/test_css_computed_style_snapshot.py`,
  `inventory.json` — HEAD == upstream tip).
- No evidence the branch introduced a real cascade regression.

## The remedy (not applied — needs your confirmation)

Re-record the baseline in the CI-like environment:

```bash
npm ci
npx playwright install chromium   # blocked in this sandbox; fine on your machine / in CI
python scripts/css_snapshot.py --write-baseline
git add tests/css_snapshot/baseline.json
```

then push and watch `gh pr checks 43`. This is the harness's own documented remedy
("If the change is intended, re-record …") and matches fork precedent (PR #42 recorded
a fork-specific baseline after the Playwright bump). Risk to accept knowingly:
re-recording blesses whatever the capture produces on the recording machine; it does
not prove absence of a *future* cascade regression — that is what the harness then
guards. Do this only on a machine whose Chromium matches CI's (1.66.1 / Chrome 161),
otherwise the baseline may not reproduce on CI and the test goes red again.

Alternative evidence to gather first if you want certainty about *which property* moved:
`python scripts/css_snapshot.py --dump after.json` on HEAD vs `git stash && … --dump before.json`
— needs a working Chromium, so it has to happen on your machine, not here.

## Standing decisions (unchanged)

- Do **not** weaken or skip the test; do **not** edit the workflow/config gates.
- PR #43 is not to be merged; base stays `main`; merge method merge-commit only.
- Local-only `app.py` diagnostic shim (`ODYSSEUS_UNTESTED_INTERPRETER_DIAGNOSTIC=1`)
  remains uncommitted and must stay out of PR #43.
- CI-fix commits are in scope; unrelated refactors are not.
- `baseline.json` must not be hand-edited (only via `--write-baseline`).

## Status / next step — 2027-01-02

CI re-ran on the docs push (run `53268850856`): shard 3/6 red a third time at step
"pytest (shard 3/6)" (job `164964605768`, 07:54:54Z→08:04:03Z), `login/body` drift
unchanged; everything else green/pending. Determinism confirmed across three
independent runs.

**Owner decided to merge PR #43 with this check red (2027-01-02); the fix is deferred
to a later session.** First task next session: re-record on a CI-equivalent machine
(`npm ci && npx playwright install chromium && python scripts/css_snapshot.py --write-baseline`),
then confirm shard 3/6 green on `main`. Sixth sync (52 upstream commits, `63875932c6..1f033110`)
to follow; it touches no CSS/snapshot/harness files, so the re-recorded baseline stays valid.
