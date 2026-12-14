# Reference projects (owner's forks — ideas only, no code copied)

Kept for later. Each entry notes what Odysseus takes from it and what it
deliberately does not.

| Project | What it is | Take for Odysseus | Do not take |
|---|---|---|---|
| [universal-modder](https://github.com/freeforall1932-design/universal-modder) | Point Claude at any game: skills, tools, fal MCP for modding/reverse-engineering/art/in-game testing. | MCP tool patterns + skill lifecycle (`docs/skills-lifecycle.md` already references Hermes-agent skills). | Game-specific tooling; Odysseus stays a general workspace. |
| [SillyTavern](https://github.com/freeforall1932-design/SillyTavern) | LLM frontend for power users (presets, lorebooks, group chats, extensions). | Preset/character-card UX ideas for the provider hub; group-chat ≈ council personas. | Full frontend fork; Odysseus keeps its own UI. |
| [chatbox](https://github.com/freeforall1932-design/chatbox) | Powerful AI client (multi-provider chat, MCP, artifacts). | Provider onboarding flow (pick provider → paste key → model list) already in `src/provider_presets.py`; Chatbox AI license support in `src/chatbox_ai.py`. | Client shell; Odysseus is server-first. |
| [ghidra-mcp](https://github.com/freeforall1932-design/ghidra-mcp) | Ghidra MCP server: 200+ tools, lazy loading, convention enforcement, batch ops, Docker. | Lazy tool loading + batch operations for `src/mcp_manager.py`; convention enforcement for tool schemas. | Reverse-engineering domain; Odysseus MCP stays generic. |
| [ChatDev](https://github.com/freeforall1932-design/ChatDev) | ChatDev 2.0: LLM-powered multi-agent collaboration (architect/implementer/reviewer chat chain). | **Direct reference for Track A** (`src/agent_team.py`): role catalogue, sequential runner over one brief, reviewer REVISE loop (A7). | External process orchestration; Odysseus runs roles in-process. |
| [awesome-freellm-apis](https://github.com/freeforall1932-design/awesome-freellm-apis) | 134+ free LLM APIs & keys from 40+ providers; one-click setup for Claude Code/Cursor/Codex. | Free-provider evidence + guard defaults already in `src/provider_presets.py` (`free_evidence`, `guard_rpm`/`guard_rpd`); Hermes tiers (`src/hermes_models.py`) follow the same evidence rules. | Key scraping/aggregation; Odysseus uses BYOK only. |

## How to use this list

When a new feature is scoped, check the matching row first. If the idea
comes from one of these repos, cite it in the PR and keep the license
boundary: ideas and UX patterns are fine; copying implementation code
requires a license check (AGPL-3.0-or-later for Odysseus itself).
