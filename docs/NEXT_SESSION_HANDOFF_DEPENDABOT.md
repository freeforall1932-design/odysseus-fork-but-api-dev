# Next-session handoff: PR #25 and remaining open work

## User’s requested order

Inventory the open issues/PRs, then work through the oldest open PR first. Keep unrelated dependency updates separate. **Do not merge anything until the relevant fix is verified and required checks pass.** The user asked to leave the unresolved work for the next session and will point that session at this branch.

## Critical checkout/branch state

- Required session branch: `arena/11068fbe-odysseus-fork-but-api-dev` (PR #27, base `main`).
- At last inspection, local `HEAD` was still base commit `ec6bcdb02a922215be2469c37ef2ba1f65d36b0e`; PR #27’s remote head was `6c7f03df470bbf5ee18c6167810dc6577880babe`.
- The working tree had **1,333 dirty/untracked paths**. Do not reset, clean, checkout, or overwrite those paths. Do not switch/create/push another branch; Arena requires all work on the current branch.
- A fetch created/updated the remote-tracking ref `origin/arena/11068fbe-odysseus-fork-but-api-dev` at `6c7f03df`. The fetch did not modify worktree files. Recheck status and PR head before acting.
- No PRs/issues were modified, merged, or closed in this session.

## First task: oldest other PR, #25

**PR #25:** https://github.com/freeforall1932-design/odysseus-fork-but-api-dev/pull/25

- Dependabot branch: `dependabot/docker/python-3.15.1-slim`, head `f7d4e638fb6d33f355bf56ac68e726e5bcd8860a`; only diff is Dockerfile base `python:3.14.9-slim` → `python:3.15.1-slim`.
- Pytest shards passed; `Trivy (image scan, advisory)` failed at the **Build image** step, before Trivy scanning. GitHub annotation says the Docker build failed during `pip install -r requirements.txt` (exit 1). Actions log download failed with EOF, so the exact remote pip trace was unavailable.
- Reproduced dependency incompatibility using the `requirements.txt` from `origin/main` and pip’s target-platform resolver: `faster-whisper` requires `onnxruntime`; pip found **no `onnxruntime` distribution/wheel for CPython 3.15**. The same probe succeeds for CPython 3.14 (`onnxruntime 1.32.0` wheel available).
- This is not a Trivy vulnerability finding. Do not merge the image bump as-is.
- Safe next step: determine whether project policy should (a) hold Python 3.15 until `onnxruntime` publishes compatible support, or (b) deliberately make `faster-whisper` unavailable on Python 3.15 and document/test that feature loss. Do not silently remove/mark the dependency optional merely to green the image build. Since PR #25 is Dependabot-owned and the session may not edit its branch, keep work on the required Arena branch; report a clear recommendation or ask whether the PR should be closed/held if direct branch edits are required.

## Remaining open PRs, after #25

All should remain separate unless a clear dependency or overlap is proven. Inspect their latest head/checks before proceeding; statuses can change.

- **#28** npm dependency group (package.json/package-lock.json): latest observed one pytest shard and advisory pip-audit failed; 11 checks passed, 2 skipped.
- **#29** GitHub Actions dependency group: latest observed advisory pip-audit failed; 14 checks passed, 2 skipped.
- **#30** Python dependency group (requirements files): latest observed all four pytest shards and advisory pip-audit failed.

Investigate each failed check/log, identify a real compatibility/security issue versus generic advisory failure, and avoid merging until required gates are green. Do not combine these bot PRs with PR #27.

## PR #27 status / review notes

**PR #27:** https://github.com/freeforall1932-design/odysseus-fork-but-api-dev/pull/27

- At latest observation: head `6c7f03df470bbf5ee18c6167810dc6577880babe`; status `UNSTABLE`, mergeable, with four failed checks, 21 pass, two skipped. Pytest shards 2/6, 3/6, 6/6 and `pip-audit (advisory)` were failing; logs/annotations were not sufficiently diagnostic. Recheck latest run rather than assuming this remains current.
- Two code-review concerns to verify/fix if still present:
  1. `src/llm_core.py`: `_pace_dispatch()` maps local `DailyCapExceeded` directly to HTTP 429 before provider response rotation, so an alternate pooled key may not be tried when the pacer itself marks the current key capped. Decide desired policy and add a focused test.
  2. `.github/workflows/dependency-review.yml`: audits are sequential under `set -e`; a nonzero result on the first manifest can prevent the later manifests from being audited. Run all manifests while preserving aggregate failure status, if complete coverage is intended.
- PR #27 is also the intended downstream resolution for the upstream sync at `57c3bcea`; do not squash/rebase the upstream merge history if its resolution depends on that ancestry. Do not merge until required checks pass and the actual PR head is present in a safe checkout.

## Four open issues inventoried

- **#1** “Track the project source tree instead of only the ZIP archive.” The repository now has a full source tree; likely resolved, but confirm intent before closing.
- **#14** manual upstream sync request at `9712a540`. Appears superseded by PR #27’s later sync at `57c3bcea`; confirm before closing as superseded.
- **#16** automated sync tracking issue. Its own text explicitly says to keep it open; no action.
- **#24** automated upstream-sync conflict at `57c3bcea`; overlaps PR #27. Its documented resolution requires a merge commit and preserving the listed conflict rules. Recheck whether #27 resolves it before closing.

## Immediate safe sequence

1. Recheck local branch/head/status and remote PR #27 head. Preserve the 1,333 dirty/untracked paths; do not bulk reset/clean.
2. Diagnose PR #25 via current reliable source: confirm `faster-whisper → onnxruntime` Python 3.15 support from package metadata and decide whether to hold the bump or make an explicit compatibility policy change. The reproduction already established no 3.15 distribution and a 3.14 wheel.
3. Since the user asked for #25 first and then the next oldest, proceed #28, #29, #30 in order only after reporting the #25 finding. Keep all bot PRs separate.
4. Revisit PR #27’s failed checks and review concerns separately. Do not merge a PR with failing required checks.
5. Close issues only after verifying they are actually resolved/superseded; leave #16 open.
