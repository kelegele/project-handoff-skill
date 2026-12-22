---
name: project-handoff
description: Install or manage opt-in project handoff for coding agents. Use when the user wants a new-session handoff prompt, shared AGENTS.md instructions, per-project on/off choices, cross-agent handover, or optional local run logs.
license: MIT
homepage: https://kelegele.com
repository: https://github.com/kelegele/project-handoff-skill
author: kelegele (https://github.com/kelegele)
---

# Project handoff

Install the startup instructions when the user asks to set up this workflow. For a project session where the startup instructions are already installed, follow [STARTUP.md](assets/STARTUP.md). Installing the Skill alone does not register a startup action.

## Install the startup instructions

1. Resolve the user's actual home directory and confirm which clients they use. Inspect their existing instruction files and links. Preserve every existing rule.
2. Copy the contents of `assets/` to a stable user-owned directory such as `~/agent-project-handoff/`. Reuse identical files. If destination contents differ, inspect and merge or present the conflict before overwriting.
3. Append a short pointer to the installed `STARTUP.md` to the user's shared `~/AGENTS.md` if an equivalent pointer is absent. Resolve the path to an absolute path for this machine.
4. In each selected client's supported user instruction entry, append a reference asking the agent to read the shared `AGENTS.md` before starting project work. Reuse an existing equivalent reference. Check the installed client and its documentation when its data directory is customized or its entry point is uncertain.

| Client | Default entry |
| --- | --- |
| Codex | `~/.codex/AGENTS.md` |
| Claude Code | `~/.claude/CLAUDE.md` |
| ZCode | `~/.zcode/AGENTS.md` |
| Kimi Code CLI | `~/.kimi-code/AGENTS.md` |
| Pi | `~/.pi/AGENTS.md` |
| DeepSeek Harness | `~/.agents/AGENTS.md` |

5. Read back the pointer chain. Verify on a new session when possible. Distinguish file installation, instruction loading, and actual hook execution in your report.

## Feedback

Found a problem or have an idea? Open an issue at https://github.com/kelegele/project-handoff-skill/issues.

## Project behavior

The project root's `.agent-handoff.json` is the shared choice. Ask once per session if the file is missing. On enable, merge handoff rules and install only compatible optional hooks. On disable, save the false setting. On defer, leave the choice unset. Honor existing valid choices and report invalid settings. Switch an existing choice only at the user's request.

Use the templates in `assets/templates/`. Pi has no hooks config: wire it with the project-local extension template `.pi/extensions/project-handoff.ts` (set `HOOK_SCRIPT` to the shared `agent_hook.py` absolute path; it forwards lifecycle events with `--agent Pi`). Claude Code uses project-level `.claude/settings.json`: merge this system's four events (SessionStart, UserPromptSubmit, Stop, SessionEnd — Claude Code has no Interrupt event, so interrupted runs close via heartbeat recovery) into the existing `hooks` object, preserving unrelated settings such as permissions, and register the command with `--agent ClaudeCode`; first-time execution goes through Claude Code's own hook trust prompt. Kimi Code CLI hooks live in `$KIMI_CODE_HOME/config.toml` (default `~/.kimi-code/config.toml`), not in a project file. Never change that global config as a side effect of project enablement; only an explicit Kimi hook request runs `<installed-script> --kimi-hooks enable`. Use `--kimi-hooks status` to verify and `--kimi-hooks disable` to remove only the managed block. Kimi Work lifecycle compatibility remains unverified; do not assume it shares CLI hooks. Never overwrite existing handoff notes or unrelated hook entries. If a client has no verified lifecycle hook entry point, use file-based handoff. Keep runtime records separate from task completion evidence. DeepSeek Harness (DSH) has no native hooks config: wire automatic records through the official experimental bridge plugin `@deepseek-ai/dsh-hooks-codex`, whose `configPath` points at a user-level copy of `templates/dsh-hooks.json` (`__COMMAND__` replaced with the installed `agent_hook.py --agent DSH` command). That wiring is user-level and serves every project; never change it as a side effect of project enablement — only an explicit DSH hook request installs or edits it. The bridge maps SessionStart, UserPromptSubmit, and Stop; Interrupt and SessionEnd have no bridge mapping yet, so the script's orphan-run recovery still closes those runs. DSH loads `<agentsHome>/AGENTS.md` (default `~/.agents/AGENTS.md`), so the STARTUP.md pointer for it goes there instead of `~/AGENTS.md`.
