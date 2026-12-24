# Next-session handoff — Dependabot + upstream-sync consolidation (one PR)

Date: 2026-12-24. Branch: `arena/a1a3b2be-odysseus-fork-but-api-dev`
(base `main` @ `ec6bcdb0`). This file did not exist on any branch when the
consolidation started; it is created here so the next session inherits the
recipe instead of re-deriving it.

## TL;DR — how 5 PRs + 4 issues became 1 PR without conflicts

**Never merge the five PRs into `main` separately, and never apply the
Dependabot diffs onto old `main` files.** All four Dependabot branches are
based on pre-sync `main` @ `ec6bcdb0`, while PR #27 (upstream sync) touches
every file they touch. Merged separately they either conflict after #27 lands
or silently revert upstream pins.

Instead, on one branch, in this order:

1. **Merge PR #27's branch first** (`arena/11068fbe-…`, head `6c7f03df`).
   It is the only divergent-content PR; everything else is a version bump.
   Keep its upstream merge commit `6456ebf4` (second parent `57c3bcea`) —
   merge commit on landing, never squash/rebase (see `UPSTREAM_SYNC.md`).
2. **Merge each Dependabot branch on top, one at a time**, resolving the
   (few, mechanical) conflicts in favour of *newer version on top of the
   synced file*. Order used here: #29 Actions → #28 npm → #30 pip → #25 Docker.
3. Open **one** PR from the combined branch. Because each old PR's head
   commit is now an ancestor (second parent of a merge commit) of the
   combined branch, GitHub marks #25/#27/#28/#29/#30 **merged automatically**
   when the combined PR merges — no manual closing, no lost provenance.
   Comment "superseded by #<new PR>" on each old PR for humans.

## What actually conflicted, and the resolution

| Step | File(s) | Conflict | Resolution |
|---|---|---|---|
| #27 | — | none (single-sided vs `main`) | plain `--no-ff` merge |
| #29 Actions | `.github/workflows/ci.yml` (2 hunks) | upstream added `Compute shard identifier` / `Prepare offline wheel test backends` steps directly above the bumped `uses:` lines | keep upstream steps, take Dependabot SHA+version (`setup-python` v7.1.0, `setup-node` v7.2.0) |
| #29 Actions | `ci.yml`, `native-test-suites.yml` (upstream-only jobs/files Dependabot never saw) | old SHAs still present | swept the same old→new SHA pairs from #29 across **all** workflows; verified every `SHA ↔ # vX.Y.Z` comment pair by script |
| #28 npm | `package.json` | upstream added `"dompurify": "3.5.1"` next to the three bumped deps | Dependabot bumps (`bombadil ^0.9.0`, `@playwright/test ^1.66.1`, `acorn 8.19.2`) **plus** keep `dompurify` |
| #28 npm | `package-lock.json` | both sides changed | **never hand-merge a lockfile**: `git checkout --ours`, then `npm install --package-lock-only --ignore-scripts`. Result = Dependabot's lock + `dompurify`/`@types/trusted-types`; `npm ci --dry-run` passes |
| #28 npm | `tests/bombadil-spec.ts` | Bombadil 0.9 breaking change: `ScrollUp`/`ScrollDown` replaced by one `Scroll` | migrated to `{ Scroll: { origin, delta: { x: 0, y: ±300 } } }` (+300 down / −300 up, per 0.9.0 `dist/browser/index.d.ts`) |
| #30 pip | `requirements.txt` (certifi/httpcore/pydantic/pydantic-settings block) | upstream had itself raised `pydantic-settings` to `>=2.14.2` | take Dependabot's higher floors wholesale (all ≥ upstream's) |
| #30 pip | `requirements-dev.txt` | upstream added `httpx2` + `playwright==1.62.0` below the bumped `pytest-xdist` line | `pytest-xdist>=3.9.0` **and** keep upstream lines; also aligned Python `playwright==1.66.1` with the JS `@playwright/test ^1.66.1` bump (PyPI latest is 1.66.1; Dependabot missed the Python pin) |
| #30 pip | `requirements.txt` `mcp<2 → mcp<3` | **deliberately reverted — see below** | kept `mcp<2` |
| #25 Docker | `Dockerfile` `FROM` line | upstream `python:3.14.10-slim` vs Dependabot `python:3.15.1-slim` | initially `3.15.1-slim`, then **fallback taken** after CI: see deviation 2 below |
| #1 | `Odysseus API model team kit.zip` (repo root) | duplicate of tracked source | removed — see below |

## Deliberate deviations from the Dependabot PRs (read before re-opening them)

1. **`mcp` cap kept at `<2` (PR #30 deviation).** #30 was a grouped bump that
   relaxed `mcp<2` to `mcp<3`. Latest MCP on PyPI is 2.4.1, and the comment
   directly above the pin states the built-in servers use the v1 low-level
   `Server` decorator API and v2 is a breaking rewrite to be adopted only
   when the servers are migrated together. Accepting `<3` would install the
   breaking line on fresh installs. Kept `<2` with an explanatory comment in
   `requirements.txt`. This needs a dedicated migration PR, not a grouped bump.
2. **Docker base reverted to `3.14.10-slim` (PR #25 partially declined).**
   The combined branch first took Dependabot's `3.15.1-slim`, and CI's
   `container-trivy` build failed at `pip install -r requirements.txt`.
   Root cause (verified against PyPI on 2026-12-24): the native wheels for
   this requirement set exist for cp314 but not cp315 — e.g.
   `pydantic-core` 2.41.5, `onnxruntime` 1.32.0 (pulled in by `fastembed`)
   and `tokenizers` 1.0.0 all ship manylinux cp314 x86_64 wheels and zero
   cp315 ones, so pip cannot install them on 3.15. No test pins the base
   version. Fix: `FROM` line back to upstream's `3.14.10-slim` (with an
   explanatory comment in the `Dockerfile`); every pip bump from #30 stays,
   since they install fine on 3.14. Dependabot will re-propose 3.15.x —
   ignore/revisit only once cp315 wheels for the above exist.
3. **Python `playwright` aligned to `1.66.1`** (see table). Beyond #30's
   scope, justified by #28's JS bump to the same version.
4. **Issue #1 ZIP removal.** The tracked source tree has been the source of
   truth for a long time; the remaining root ZIP duplicated the extracted
   tree at `planning/Odysseus API model team kit/`. Verified byte-identical
   (51 zip entries = 38 files, 0 missing / 0 differing / 0 extra), so the ZIP
   was removed and path-pinned in `.gitignore` (recoverable from git history,
   e.g. `f48aa82d`). This follows `ZIP_EVALUATION_AND_SYNC_REPORT.md:124`.

## Issue mapping (what the combined PR closes)

| Issue | Disposition |
|---|---|
| #24 Upstream sync conflict @ `57c3bcea` | **Closes** — combined branch contains merge `6456ebf4` with second parent `57c3bcea`; landing on `main` satisfies "main contains 57c3bcea" |
| #14 Sync fork from upstream dev @ `9712a540` | **Closes (superseded)** — `9712a540` is an ancestor of the synced `57c3bcea`; syncing to the later tip covers the request |
| #1 Track source tree instead of only ZIP | **Closes** — source tree tracked; duplicate root ZIP removed (above) |
| #16 Upstream-sync tracking issue | **Keep open — `Part of #16` only.** Its own body says "keep it open; if closed, the next sync PR opens a new one" |

## Verification done on the combined branch

- `python .github/scripts/upstream_sync.py --check-only` → **29/29 PASS**
  (same gate as PR #27; re-run after all merges).
- All workflow YAML parses; no conflict markers anywhere
  (`grep -rn '<<<<<<<'` clean); every bumped action's SHA↔version comment
  pair verified against #29's targets.
- `npm ci --dry-run` passes against the regenerated lockfile.
- `litellm>=1.100.4` security pin untouched (`tests/test_litellm_pin_advisories.py`
  requirements); no test pins the other version floors changed here.
- **Not run here:** full pytest (sandbox Python is 3.11.2; the suite needs
  ≥3.11.5 — pre-existing, noted in PR #27). CI on the combined PR is the
  real gate for the full suite and the Docker build — and it did its job:
  the first combined head failed `container-trivy` at the pip-install step
  on Python 3.15.1, which is how the cp315-wheel gap (deviation 2) was
  caught; after the fallback, `container-trivy` passes.
- **CI state at consolidation time (combined-PR head `84b77710`):** passing —
  Trivy (advisory), hadolint, zizmor, actionlint, gitleaks, JS syntax,
  Python syntax, native-node + Chromium regressions (4/4), SearXNG, pytest
  shards 1/6 + 4/6. Failing — pytest shards 2/6, 3/6, 6/6 (identical on
  PR #27 itself, i.e. inherited upstream-sync redness), 5/6 (passed once on
  #27, failed twice on the combined branch — **unresolved delta, needs the
  failed-test names from the job log**), and the advisory `pip-audit` job
  (also failing on #27; known `continue-on-error` noise per `SESSION_HANDOFF.md`).
  Most `>=` floors in #30 already resolved to the same latest versions on
  #27's fresh installs, so the only behavioural deltas in the pytest jobs
  are Python `playwright` 1.62.0→1.66.1 (now matching the JS browser
  revision; launch check passes) and `pytest-xdist` ≥3.9 (not used by the
  shard jobs, which run without `-n`). Compare shard-for-shard against #27
  before attributing a failure to the Dependabot bumps.

## After the combined PR merges

1. Confirm GitHub auto-marked #25/#27/#28/#29/#30 merged (heads are ancestors).
   If any shows still-open, close it manually with "Superseded by #<combined>".
2. Watch the first post-merge runs: `container-trivy` (Docker build on the
   `3.14.10-slim` base — see deviation 2 for why it is not 3.15.1 yet),
   `upstream-sync` (should see `57c3bcea` in `main` and close #24 itself),
   and Dependabot (should **not** recreate #28/#29/#30 bumps; it may re-propose
   `mcp` alone — that is the migration decision above, not a regression).
3. Remaining open work is unchanged from `SESSION_HANDOFF.md` §3 (live
   `POST /api/hermes/run` boot test, Track B items in `WORKLIST.md`).
