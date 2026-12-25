# Reference projects (owner's forks — ideas only, no code copied)

Kept for later. Each entry notes what Odysseus takes from it and what it
deliberately does not.

| Project | What it is | Take for Odysseus | Do not take |
|---|---|---|---|
| [universal-modder](https://github.com/freeforall1932-design/universal-modder) | Point Claude at any game: skills, tools, fal MCP for modding/reverse-engineering/art/in-game testing. | MCP tool patterns + skill lifecycle (`docs/skills-lifecycle.md` already references Hermes-agent skills). | Game-specific tooling; Odysseus stays a general workspace. Plan: `docs/UNIVERSAL_MODDER_PLAN.md`. |
| [SillyTavern](https://github.com/freeforall1932-design/SillyTavern) | LLM frontend for power users (presets, lorebooks, group chats, extensions). | Preset/character-card UX ideas for the provider hub; group-chat ≈ council personas. | Full frontend fork; Odysseus keeps its own UI. |
| [chatbox](https://github.com/freeforall1932-design/chatbox) | Powerful AI client (multi-provider chat, MCP, artifacts). | Provider onboarding flow (pick provider → paste key → model list) already in `src/provider_presets.py`; Chatbox AI license support in `src/chatbox_ai.py`. | Client shell; Odysseus is server-first. |
| [ghidra-mcp](https://github.com/freeforall1932-design/ghidra-mcp) | Ghidra MCP server: 200+ tools, lazy loading, convention enforcement, batch ops, Docker. | Lazy tool loading + batch operations for `src/mcp_manager.py`; convention enforcement for tool schemas. | Reverse-engineering domain; Odysseus MCP stays generic. |
| [ChatDev](https://github.com/freeforall1932-design/ChatDev) | ChatDev 2.0: LLM-powered multi-agent collaboration (architect/implementer/reviewer chat chain). | **Direct reference for Track A** (`src/agent_team.py`): role catalogue, sequential runner over one brief, reviewer REVISE loop (A7). | External process orchestration; Odysseus runs roles in-process. |
| [awesome-freellm-apis](https://github.com/freeforall1932-design/awesome-freellm-apis) | 134+ free LLM APIs & keys from 40+ providers; one-click setup for Claude Code/Cursor/Codex. | Free-provider evidence + guard defaults already in `src/provider_presets.py` (`free_evidence`, `guard_rpm`/`guard_rpd`); Hermes tiers (`src/hermes_models.py`) follow the same evidence rules. | Key scraping/aggregation; Odysseus uses BYOK only. |

## Assessed, not adopted (2026-12-14)

**[Decepticon](https://github.com/BitterSecurity/Decepticon)** (Apache-2.0) — "Autonomous Hacking
Agent for Red Team": 16 specialist agents over LangGraph, a Kali sandbox on its own network,
persistent tmux shells for interactive tools, RoE/OPPLAN gating, a Neo4j attack graph, an MCP
server (`decepticon mcp serve`), a pip SDK, and a **LiteLLM** gateway with tier-based
credential-aware fallbacks (eco / max / test profiles).

| Use it as | Verdict |
|---|---|
| A **paced model backend** for its agents — point its `DECEPTICON_LLM__PROXY_URL` at our `serve_gateway()` instead of the providers directly | **Best fit.** Its agents then inherit our pacer, tiers and `:free` daily caps instead of bursting NVIDIA/OpenRouter. Needs a check that its `onboard` accepts a custom OpenAI-compatible base URL. |
| An **MCP server** registered in Odysseus (`mcp__decepticon__*`) | Good fit — `src/mcp_manager.py` already speaks stdio, reads tool annotations, and gates dispatch through policy + approvals. Opt-in, admin-only, disabled by default. |
| A **design reference** | Take: per-agent model tiers (eco/max/test ≈ our Tier A/B/C), a fresh context window per objective, tmux prompt-detection for interactive tools (a real gap in `src/hermes_tools.py`), and the Blue Cell defensive lane (fits our own pending security audit). |
| A **feature to rebuild inside Odysseus** | **No.** 16 agents, C2 (Sliver), BloodHound and an XBOW benchmark are their scope, not ours. |

Safety: it is offensive tooling that shells out to real attack tooling and runs a C2 server.
Never install it on the same host as a personal Odysseus holding API keys, never point it at a
network you do not own, and keep any Odysseus-side integration behind an explicit authorization
gate. Its own README carries the same disclaimer.

**Decision (user, 2026-12-14): the two connection points are a separate add-on product, not a
feature of Odysseus.** Prototype plan: [`docs/DECEPTICON_ADDON_PLAN.md`](DECEPTICON_ADDON_PLAN.md).

## LiteLLM supply-chain and advisory sources (checked 2026-12-14)

Read while deciding the `litellm` pin (see `docs/LITELLM_PIN_RESEARCH.md`):

| Source | Takeaway |
|---|---|
| [LiteLLM security update, March 2026](https://docs.litellm.ai/blog/security-update-march-2026) | `1.82.7`/`1.82.8` were compromised on 2026-03-24 (stolen PyPI token via Trivy); both removed from PyPI; Docker image and source installs unaffected. |
| [Snyk analysis](https://snyk.io/blog/poisoned-security-scanner-backdooring-litellm/) | Timeline: `1.82.7` at 10:39 UTC, `1.82.8` at 10:52 UTC, quarantine ~13:38 UTC. Detection hashes for the two malicious files. |
| [Endor Labs](https://www.endorlabs.com/learn/teampcp-isnt-done) | Payload detail: credential harvester, K8s lateral movement, `sysmon.service` persistence, AES+RSA exfil to `models.litellm.cloud`. |
| [The Hacker News](https://thehackernews.com/2026/03/teampcp-backdoors-litellm-versions.html) | Vendor consensus (Endor, JFrog) and the remediation checklist. |
| [Cycode](https://cycode.com/blog/lite-llm-supply-chain-attack/) | Chain of compromise: Trivy (Mar 19) → KICS → LiteLLM; the `.pth` startup vector explained. |
| `gh api advisories?ecosystem=pip&affects=litellm` | 45 advisory records; 20 still open at `1.82.9`, 0 open from `1.100.4`. |
| [LiteLLM router docs](https://docs.litellm.ai/docs/router/learn/reliability), [strategy table](https://docs.litellm.ai/docs/router/learn/strategies), [config reference](https://docs.litellm.ai/docs/router/api_reference/configuration) | `rpm`/`rpd` are routing weights unless `optional_pre_call_checks=["enforce_model_rate_limits"]`; `num_retries` defaults to 2; no min-interval exists. Drives Track E1. |

## How to use this list

When a new feature is scoped, check the matching row first. If the idea
comes from one of these repos, cite it in the PR and keep the license
boundary: ideas and UX patterns are fine; copying implementation code
requires a license check (AGPL-3.0-or-later for Odysseus itself).
