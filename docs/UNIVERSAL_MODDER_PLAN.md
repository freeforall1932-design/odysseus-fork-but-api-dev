# universal-modder → Odysseus: integration plan

**Status:** plan only, no code. Requested 2026-12-14 ("use the project above as reference for
later"); the orchestrator/council work takes priority, so this is written down first and built
when approved.

**Source:** `freeforall1932-design/universal-modder` — *"Point Claude at any game. Skills, tools
and the fal MCP that let Claude Code mod almost any PC game you own: recon, reverse engineering,
fal-generated art/3D/audio, in-game testing, showcase videos."*

What it is, structurally: a **skill pack plus an MCP server**, not an app. The value is in the
*workflow* (recon → locate → extract → modify → verify in-game) and in the MCP tool surface that
makes each step repeatable. Odysseus already has the runtime those skills assume — an agent loop
with tools, MCP servers, approvals and a workspace — plus something Claude Code does not have: a
paced multi-model router and an agent team. So the integration is "import the workflow, adapt the
tools", not "vendor the repo".

---

## 1. What transfers cleanly (and where it lands)

| universal-modder idea | Odysseus surface it maps onto | Gap to close |
|---|---|---|
| **Skills as instructions** (procedures the model follows: recon, dump, patch, test) | `manage_skills` + the skills panel (`routes/skills_routes.py`); skills are already injectable into the agent prompt | Skills are currently app-level, not "workflow packs" with per-skill tool allowlists. Small addition: a skill may declare `required_tools` / `preferred_models`. |
| **Recon (enumerate binaries, configs, save formats)** | `bash`, `grep`, `glob`, `read_file` (`BUILTIN_TOOL_DESCRIPTIONS`) | Needs a *bounded* recon helper: hash + type + size inventory of a target dir, written to a workspace report, so the model reasons over a table instead of 40 tool calls. |
| **Reverse engineering (disassembly / decompile)** | MCP server, invoked as `mcp__{server_id}__{tool_name}` (`src/mcp_manager.py`) | A Ghidra-style MCP server is the missing piece — see the `ghidra-mcp` reference. Do **not** implement RE in-process. |
| **Binary editing / patching** | `apply_patch` (workspace-confined) + `bash` | Patches must be reversible: write a `.bak` + a manifest with hashes before touching a game file. |
| **fal-generated art / 3D / audio** | `generate_image` today; a `fal` MCP server for the rest | Needs an `api_call`-style integration or a small MCP server; must respect the same key handling as other providers (`.env`, never logged). |
| **In-game testing / showcase video** | `ui_control` + `inspect_media` (video frames, clips, speed changes) + `transcribe_media` | The modder assumes it can *drive* the game; Odysseus should not automate input by default (anti-cheat and safety). Keep it to **observe + record + report**, with launching games as an explicit, opt-in tool. |

## 2. What does *not* transfer

- **The Claude-Code-specific glue** (slash commands, subagent prompts, hook scripts). Odysseus
  has its own agent loop, tool policy, approvals and MCP manager; re-implementing that glue would
  be a second runtime.
- **Any bundled binaries or game assets.** Never vendored — licence and size both say no.
- **Unattended game automation.** Changes the threat model (anti-cheat, ToS). If it is ever
  added it is behind the existing exact-approval flow (`src/tool_approvals.py`) and off by
  default.

## 3. Proposed phasing

**Phase 0 — reconnaissance help (S, no new deps)**
`src/modding_recon.py`: `inventory(path)` → `{file: {sha256, size, kind, magic}}`, capped and
workspace-confined, plus `report.md` rendering. Exposed as a tool `modding_inventory`. Tests:
confined paths, capped file count, stable hashes.
*Why first:* it removes the most tool calls from the loop (fewer requests = fewer 429s), and it
is pure Python.

**Phase 1 — reversible patching (S)**
`apply_patch` gains `--backup` semantics for files outside the workspace's source tree: write
`<file>.odysseus-bak.<timestamp>` and append to `modding/manifest.json` (path, before/after
hash). One tool to restore (`modding_restore`). Tests: patch → restore round-trip, hash match.

**Phase 2 — MCP-first RE and asset generation (M)**
Register the external MCP servers rather than writing adapters: a Ghidra MCP server for RE and a
fal MCP server for assets. Requirements from our side:
- lazy tool loading (do not dump 200 tools into the prompt — `ghidra-mcp`'s own lesson),
- per-tool timeouts + one retry (Track E5), so a hung server cannot wedge the loop,
- tool annotations (`readOnlyHint` / `destructiveHint`) so plan mode and approvals stay honest —
  the manager already reads them (`mcp_tool_is_readonly`).

**Phase 3 — skill pack (M)**
Ship `skills/modding/*.md` as *instructions only*: recon, identify-engine, patch-with-backup,
verify-in-game, produce-showcase. Each declares `required_tools` and a preferred model tier (RE
reasoning → Tier A, asset prompts → Tier C). No code, so it stays auditable and editable.

**Phase 4 — the agent-team fit (S, reuses Track A)**
A modding run is a natural agent-team task: **architect** (plan the patch), **implementer** (do
it in the sandbox copy), **reviewer** (verify + list risks). That is A1–A8 with a different
prompt pack — `run_team` already takes roles, so this is a preset, not new plumbing.

## 4. Safety rules (non-negotiable, from the brief)

1. **Never touch the installed game directly.** All work happens in a workspace copy; the user
   applies the result.
2. **Reversible or refused.** Every write outside a scratch dir has a backup + manifest entry.
3. **No credential or save-data exfiltration.** The PII scrubber (`src/hermes_pii.py`) already
   covers keys/tokens; saves can contain account ids, so modding tasks default to
   `HERMES_PII_SCRUB=1` even on paid endpoints.
4. **No anti-cheat circumvention, no online-game modification.** Offline, single-player, owned
   copies only — stated in the skill pack, enforced by a refusal prompt.
5. **Model choice matters for RE.** Binary/reasoning work stays on Tier A (1M context); never
   send extracted binaries to `:free` endpoints.

## 5. What I need before building

- Confirmation that Phase 0–1 is wanted now (pure Python, ~1 day) versus waiting for Track E.
- Which MCP servers you actually have (Ghidra? fal?) so the plan targets real tools instead of
  guesses.
- A target game + workspace to test against — otherwise Phase 0–1 can only be unit-tested.
