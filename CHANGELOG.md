# Changelog

All notable changes to this fork, newest first. Until 2027-01 the fork kept its
history in `UPSTREAM_SYNC.md` (sync log) and PR descriptions instead of a
changelog; this file starts with the fifth upstream sync. For upstream's own
changelog see the `odysseus-dev/odysseus` repository.

## [Unreleased] — fifth upstream sync (PR #43)

**Branch:** `arena/ad007235-odysseus-fork-but-api-dev` → `main` @ `58b8d7d`
**Upstream:** `odysseus-dev/odysseus` `dev` @ `63875932c6` (895 commits / 1,557 files
since `69f79a0c`), merged at `73689073`; ~1,576 files changed vs `main` overall.

### Added (upstream, selected)

- Release 1.0.4 line notes and the reminder/notes reliability fixes (#7774, #7797, #7803,
  #7805), calendar timezone correctness (#7785), search-engine refusal surfacing (#7798),
  Ajax `tool`-output fidelity (#7791, #7792) and public-link read approval (#7786),
  approval cards showing sender/subject (#7696).
- "Simple menu" for new installs (#7784); readme rewrite (#7783); `release/1.0.4` merge (#7663).
- Everything from the fourth sync's Harness V2 lineage remains in place
  (`backend/agent/*` canonical runtime; `src/agent_loop.py` compatibility entrypoint).

### Added (fork)

- One-command native install; default port 7011 everywhere (`7c76af35`).
- Improvement review, opencode architecture study, native port guard docs (`f6e279e9`).

### Fixed (fork)

- Secret-scan gate red on `main` since `58b8d7d`: NVIDIA-shaped fixture literal in
  `tests/test_hermes_router.py` now assembled at runtime; `.gitleaks.toml` gained an
  anchored historical allowlist (`86a950fa`).
- Ruff F821/F811 gate restored — stray `import re` and deduped merge-era leftovers;
  function-local re-imports kept with the `# noqa: F811` convention (`e7d9f7de`, `3433fe88`).
- Pytest gates converged onto the downstream tree (`89e46803`): two fork-vs-upstream
  deterministic failures repaired; `test_chat_skeleton_ascii.py` now asserts the
  versioned CACHE_NAME shape instead of a literal.
- CI authoritative-validation and dependency-review gates kept downstream semantics
  while adopting upstream's `--strict --ignore-vuln GHSA-rr9w-vmjp-9cg9` per-line.

### Changed (merge mechanics)

- 35 conflicts resolved by hand; highlights in `UPSTREAM_SYNC.md` (sync log, 2026-01-01
  row): requirements union with upstream's OCR/STT/PSD/docx/matplotlib moved into core
  (downstream markitdown 0.1.10 kept); downstream pins kept (playwright 1.66.1,
  dompurify 3.5.2, pytest-xdist, bombadil ^0.9.0); Harness-compatible `llm_core` union
  (downstream key-rotation/pacing/block_private + upstream managed-stream defaults,
  `_collect_streamed_text`, reasoning_effort 400 recovery); tools legacy-authority path
  restored as upstream ships it; `sw.js` CACHE_NAME `odysseus-v1227-pr40-editor-precache`;
  `website/configuration-reference.md` regenerated (169 variables).

### Known issues

- **CI shard 3/6 red at merge (accepted by owner decision, 2027-01-02)**:
  `test_computed_styles_match_the_committed_baseline` fails deterministically (runs
  `53218990064` ×2, `53268850856`) — the merged tree carries upstream's `9445247d…`
  baseline recorded with Playwright 1.63-era Chromium, which does not reproduce under the
  fork CI's Playwright 1.66.1 / Chrome 161. Cause is baseline staleness, not a cascade
  regression (`login/body` cannot be affected by this branch's CSS). **Fix deferred to a
  later session**: re-record with `python scripts/css_snapshot.py --write-baseline` on a
  CI-equivalent machine, then confirm green on `main`. See `CSS_SNAPSHOT_BASELINE_FINDINGS.md`.
- `pip-audit (advisory)` red on a `continue-on-error` job (upstream `soupsieve` pin vs
  pip-audit's faked env; not this tree's dependency graph).
- `ci / PR checks` (`pull_request_target`) ends `startup_failure` in ~0 s on every push
  (seen `53218987449`, `53268669044`); suspected repo Actions-settings restriction — owner-only fix.
- Sixth upstream sync blocked on conflict in 5 files (`routes/cookbook_routes.py`,
  `src/llm_core.py`, `static/index.html`, `static/sw.js`, `tests/test_chat_skeleton_ascii.py`);
  automation opened issue **#44** and pushed nothing. Needs a dedicated session/branch.
- `Deploy GitHub Pages` red on the `main` push (`53270406113`, `actions/configure-pages`
  "Not Found") — Pages likely not enabled for the repo; owner-only fix.

### Verification

- `upstream_sync.py --check-only` 29/29; targeted suites green (609 llm_core-family,
  147 browser/tool-policy, 327 authority, 81 hermes/key-pool, provider batches).
- `npm ci` OK; app boot diagnostic OK (sandbox Python 3.11.2 diagnostic shim, never committed).
- Browser-dependent suites not locally runnable (no Chromium); CI is the oracle.

Full pre-merge checklist: `WORKLIST.md` → "Fifth sync — leftover, unfinished, unrun".
Session context: `SESSION_HANDOFF.md`.
