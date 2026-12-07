# MC Mod Auto-Updater (AI Agent Skill)

An **AI Agent Skill** (built for Antigravity, Claude Code, Codex, Cursor, Gemini CLI, and other Agent Skills-compatible agents) that automatically updates Minecraft mods and verifies every batch inside an **isolated, muted Windows hidden desktop**—without opening any launcher, stealing mouse/keyboard focus, or playing background audio.

> **Designed purely for AI Agents**: Users install this Skill into their AI agent and trigger it via `/mc-mod-auto-updater` or natural language. The bundled Python scripts under `scripts/` are internal helpers invoked automatically by the Agent—no manual CLI usage is required.

## What the Agent Does for You

1. **Launcher-Agnostic Instance Discovery**: Locates your Minecraft instance (`mods/`, `logs/`, `crash-reports/`, version JSON, libraries, assets, natives, and Java runtime) across Axolotl, Prism/MultiMC, Modrinth App, PCL2, or standard `.minecraft` layouts. If multiple instances exist, the Agent lists them and asks you to choose first.
2. **Three-Tier Update Scanning & Dependency Audit**:
   - **API Bulk Scan**: Modrinth SHA-1 bulk lookup (zero config) + CurseForge MurmurHash2 fingerprint batch lookup when `CURSEFORGE_API_KEY` is configured locally.
   - **Smart Prompting**: If `CURSEFORGE_API_KEY` is not detected and non-Modrinth mods exist, the Agent notifies you so you can either point it to your existing custom env variable name, set `CURSEFORGE_API_KEY`, or let it fall back automatically.
   - **Web Search & Built-in Browser Fallback**: Checks CurseForge Files tabs / GitHub Releases via web search or the Agent's built-in browser when no CurseForge key is used.
   - Checks `neoforge.mods.toml` / `mods.toml` / `fabric.mod.json` and Jar-in-Jar bundles for duplicate mod IDs, reverse dependency upper bounds, and risk tiers (`safe` vs `risky`).
3. **Safe Backup, Silent Hidden-Desktop Testing & Auto-Rollback**:
   - Backs up every replaced `.jar` before applying updates in cohesive batches.
   - Launches Minecraft directly on an independent invisible Windows desktop (`CreateDesktopW` + `SW_HIDE`, full hardware OpenGL acceleration for Sodium/Iris/Veil/Distant Horizons) with `ALSOFT_DRIVERS=null` so audio stays **completely muted** without editing `options.txt`.
   - Monitors `logs/latest.log` and `crash-reports/` in real time, parses dependency/incompatibility/Mixin/stack-trace errors automatically, isolates and rolls back any incompatible mod, and finishes with a clean verification pass.

## Installation

### Via `npx skills` (Recommended)

```bash
npx skills add HadesScience/mc-mod-auto-updater -g
```

### Manual Installation

Copy `skills/mc-mod-auto-updater/` into your agent's global skills folder:

- **Antigravity**: `~/.gemini/config/skills/mc-mod-auto-updater/`
- **Claude Code**: `~/.claude/skills/mc-mod-auto-updater/`
- **Cursor**: `~/.cursor/skills/mc-mod-auto-updater/`
- **OpenAI Codex**: `~/.codex/skills/mc-mod-auto-updater/`

## Usage

Open your Minecraft instance folder (or provide its path) in your AI agent and run:

```text
/mc-mod-auto-updater
```

Or simply ask in natural language, e.g.:
- *"Update all compatible mods in this modpack and verify them silently on a Windows hidden desktop."*
- *"帮我更新这个整合包的模组，静音隐藏桌面测试，直到所有兼容模组都更到最新。"*

## Optional: CurseForge API Key Setup

Modrinth works with zero setup. For fast, automated batch scanning of CurseForge-only mods, get a free **Core API Key** (`$2a$10$...`) from [CurseForge Developer Console](https://console.curseforge.com/) → **API Keys** *(note: do not use the Profile PAT `cfc_pat_...`)*, and save it to your local environment as `CURSEFORGE_API_KEY`:

```powershell
# Windows PowerShell (use single quotes so '$' inside the key is not expanded)
[Environment]::SetEnvironmentVariable('CURSEFORGE_API_KEY', 'YOUR_API_KEY_HERE', 'User')

# Verify without printing the key
[bool]$env:CURSEFORGE_API_KEY
```

- **Privacy**: Your key stays strictly in your local environment and is **never printed, logged, or committed**.
- **Using a different variable name or System/Machine scope?** No problem—when the Agent prompts you that `CURSEFORGE_API_KEY` was not found, simply tell it which environment variable name you used (or ask it to continue via web search / built-in browser).

## Requirements

- An AI Agent with local terminal execution capability (and optionally a built-in browser tool)
- Python 3.10+ (standard library only — zero `pip` packages required)
- Windows 10/11 for `CreateDesktopW` hidden-desktop isolation

## License

MIT
