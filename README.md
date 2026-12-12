<p align="center">
  <img src="./assets/logo.svg" alt="MC Mod Auto-Updater Logo" width="120" />
</p>

<h1 align="center">MC Mod Auto-Updater</h1>

<p align="center">
  <strong>English</strong> | <a href="./README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Agent%20Skill-Compatible-blue" alt="Agent Skill Compatible" />
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20(stdlib%20only)-3776AB" alt="Python 3.10+ stdlib only" />
  <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License" />
</p>

An **AI Agent Skill** for Antigravity, Claude Code, Cursor, OpenAI Codex, Gemini CLI, and other Agent Skills-compatible agents. It automatically scans, updates, and verifies Minecraft modpacks inside an **isolated, muted Windows hidden desktop**—without opening any launcher, stealing mouse/keyboard focus, or playing background audio.

> **Designed purely for AI Agents**: Install this skill into your AI agent and trigger it via `/mc-mod-auto-updater` or natural language. The Python scripts under `skills/mc-mod-auto-updater/scripts/` are internal helpers invoked automatically by the agent—no manual CLI workflow is required.

---

## Key Highlights

- **Axolotl Launcher Native MCP Integration + Launcher-Agnostic Fallback**: Automatically detects **Axolotl Launcher** instances (`axolotl_config.json` / `.axolotl/`). When the companion [`axolotl` skill & MCP setup](https://github.com/HadesScience/axolotl-launcher-skill) is available, all mod installs, updates, switches, removals, and rollbacks are routed through Axolotl Launcher's native MCP tools so launcher metadata and `.old` rollback backups stay 100% in sync (no `missing` ghost entries). For Prism/MultiMC, Modrinth App, PCL2, standard `.minecraft`, or offline launchers, it seamlessly falls back to direct on-disk operation without touching any launcher UI. If multiple instances are detected, the agent lists them and asks you to choose first.
- **True Hidden-Desktop Launch Verification (`CreateDesktopW`)**: Launches Minecraft on an independent invisible Windows desktop (`STARTUPINFO.lpDesktop` + `SW_HIDE`). Unlike minimizing a window (which collapses the OpenGL framebuffer to `0x0`), full hardware OpenGL/WGL acceleration remains active—so **Sodium, Iris, Veil, and Distant Horizons** initialize shaders normally without ever appearing on your screen or stealing focus.
- **Completely Muted (`ALSOFT_DRIVERS=null`)**: Forces OpenAL Soft onto its silent `No Output` driver without modifying `options.txt`. Title-screen sound/music events (`PlaySoundEvent`, `MusicManager`) still execute and surface crashes, while your speakers stay completely quiet.
- **Three-Tier Update Scanning**:
  1. **Modrinth Bulk SHA-1 API** — zero configuration.
  2. **CurseForge MurmurHash2 Fingerprint Batch API** — automatically enabled when `CURSEFORGE_API_KEY` is configured locally.
  3. **Smart Prompt + Web Search / Built-in Browser Fallback** — if no CurseForge key is detected and non-Modrinth mods exist, the agent prompts you before falling back to web search or its built-in browser.
- **Static Dependency & Jar-in-Jar Audit**: Reads `neoforge.mods.toml`, `mods.toml`, `fabric.mod.json`, and embedded `META-INF/jarjar/` bundles to catch duplicate mod IDs, reverse dependency upper bounds, and embedded library conflicts before launching.
- **Atomic Backup, Crash Parsing & Auto-Rollback**: Backs up every replaced `.jar` before applying cohesive batches, monitors `logs/latest.log` and `crash-reports/` in real time, isolates breaking mods (including binary search on multi-mod batches), rolls them back cleanly, and finishes with a final clean verification pass.
- **Optional Disposable World-Entry Deep Test**: After the 12-second title-screen verification passes, the agent offers an optional in-world test using Minecraft's `--quickPlaySingleplayer`. It **never reads, lists, or touches any existing save**—instead, it generates a brand-new lightweight superflat test world strictly inside the conversation's temporary/scratch directory, mounts it via a temporary NTFS junction during the test, runs a background Win32 `ClipCursor` guard (plus unconditional `ClipCursor(None)` on exit) so GLFW mouse grabs never trap your cursor on the main desktop, and automatically deletes both afterward.

---

## How It Works

```mermaid
flowchart TD
    A["1. Discover Instance<br/>(mods, logs, version JSON, libs, Java)"] --> B["2. Three-Tier Scan & Static Audit<br/>Modrinth SHA-1 + CurseForge / Browser Fallback<br/>Dependency Bounds & Jar-in-Jar Check"]
    B --> C["3. Stage & Batch Apply<br/>(Axolotl MCP Native Plan/Execute<br/>or Direct-Disk SHA-1 Swap + Backup)"]
    C --> D["4. Hidden-Desktop Muted Launch<br/>(CreateDesktopW + ALSOFT_DRIVERS=null)"]
    D --> E{"Title Screen<br/>+ Settle Pass?"}
    E -- "Crash / Error" --> F["Parse Crash & Latest Log<br/>Add Missing Dep or Bisect & Rollback"]
    F --> D
    E -- "Pass" --> G{"More Batches?"}
    G -- "Yes" --> C
    G -- "No" --> H["5. Final Duplicate Check<br/>& 12s Clean Title-Screen Pass"]
    H --> I{"User Opts In to<br/>World-Entry Deep Test?"}
    I -- "Yes" --> J["Generate Brand-New Temp World in Scratch Dir<br/>NTFS Junction + --quickPlaySingleplayer<br/>Auto-Cleanup & Report"]
    I -- "No" --> K["Final Verification Report"]
```

---

## Supported Loaders & Instance Layouts

| Category | Supported |
| :--- | :--- |
| **Mod Loaders** | NeoForge, Forge, Fabric |
| **Instance Layouts** | Axolotl Launcher (native MCP preferred when available), Prism Launcher / MultiMC, Modrinth App, PCL2, standard `.minecraft` |
| **Update Sources** | Modrinth (API), CurseForge (Core API / Web Search / Built-in Browser), GitHub Releases (fallback) |

---

## Installation

### Option 1: Ask Your AI Agent to Install (Copy & Paste Prompt, Recommended)

Copy and paste the following prompt directly into your AI Agent (Antigravity, Claude Code, Cursor, OpenAI Codex, OpenCode, etc.):

```text
Please install the "mc-mod-auto-updater" Agent Skill from https://github.com/HadesScience/mc-mod-auto-updater into your global skills directory:
1. If `npx` is available, you can run `npx skills add HadesScience/mc-mod-auto-updater -g`; otherwise clone or download the repository to a temporary folder and copy `skills/mc-mod-auto-updater/` into your global skills directory (e.g., `~/.gemini/config/skills/mc-mod-auto-updater/`, `~/.claude/skills/mc-mod-auto-updater/`, `~/.cursor/skills/mc-mod-auto-updater/`, `~/.codex/skills/mc-mod-auto-updater/`, or `~/.config/opencode/skills/mc-mod-auto-updater/`).
2. Remove any temporary download/clone files when done.
3. Verify that `SKILL.md`, `references/workflow-details.md`, and all 5 Python scripts under `scripts/` are installed cleanly, and confirm when `/mc-mod-auto-updater` is ready to use.
```

### Option 2: Via `npx skills`

```bash
npx skills add HadesScience/mc-mod-auto-updater -g
```

### Option 3: Manual Installation

Copy `skills/mc-mod-auto-updater/` into your agent's global skills directory:

| AI Agent | Global Skills Directory |
| :--- | :--- |
| **Antigravity** | `~/.gemini/config/skills/mc-mod-auto-updater/` |
| **Claude Code** | `~/.claude/skills/mc-mod-auto-updater/` |
| **Cursor** | `~/.cursor/skills/mc-mod-auto-updater/` |
| **OpenAI Codex** | `~/.codex/skills/mc-mod-auto-updater/` |
| **OpenCode** | `~/.config/opencode/skills/mc-mod-auto-updater/` |

---

## Usage

Open your Minecraft instance folder (or provide its path) in your AI agent and invoke the skill:

```text
/mc-mod-auto-updater
```

*(In OpenAI Codex, use `$mc-mod-auto-updater`.)*

Or ask directly in natural language:

- *"Update all compatible mods in this modpack and verify them silently on a Windows hidden desktop."*
- *"Only apply safe patch updates for now, and list risky updates separately."*
- *"Test beta/alpha updates too and roll back anything that breaks."*
- *"帮我更新这个整合包的模组，静音隐藏桌面测试，直到所有兼容模组都更到最新。"*

At the end of a run, the agent reports:
1. **Updated & verified mods** (`old version -> new version`, plus any newly installed required dependencies).
2. **Rolled-back / skipped mods** with the exact root-cause diagnostics from `logs/latest.log` or `crash-reports/`.
3. **Backup directory path** so you can manually restore any original `.jar` at any time.

---

## Optional: CurseForge API Key Setup

Modrinth works with **zero configuration**. For fast, automated batch scanning of CurseForge-only mods, you can configure a free **CurseForge Core API Key**:

1. Open the [CurseForge Developer Console](https://console.curseforge.com/) and go to **API Keys** (in the left sidebar).
2. Copy your **Core API Key** (starts with `$2a$10$...`).
   > **Important**: Do **not** use the **Profile API Key** (`cfc_pat_...`) under *Settings → Profile*. The fingerprint batch endpoint (`api.curseforge.com/v1/fingerprints/432`) requires the `x-api-key` Core API Key.
3. Save it to your local environment as `CURSEFORGE_API_KEY`:

```powershell
# Windows PowerShell — MUST use single quotes ('...') so PowerShell does not expand '$' inside the key
[Environment]::SetEnvironmentVariable('CURSEFORGE_API_KEY', 'PASTE_YOUR_CORE_API_KEY_HERE', 'User')

# Open a new terminal (or reload env) and verify without printing the key
[bool][Environment]::GetEnvironmentVariable('CURSEFORGE_API_KEY', 'User')
```

- **Privacy**: Your key stays strictly in your local environment and is **never printed, logged, or committed**.
- **Used a different variable name or System/Machine scope?** No problem. When `CURSEFORGE_API_KEY` is not detected and non-Modrinth mods are present, the agent will prompt you—simply tell it the variable name you used (or ask it to continue via web search / built-in browser).

---

## Repository Structure

```text
mc-mod-auto-updater/
├── README.md                                  # English documentation
├── README.zh-CN.md                            # Chinese documentation (简体中文)
├── LICENSE                                    # MIT License
└── skills/
    └── mc-mod-auto-updater/
        ├── SKILL.md                           # Main Agent Skill instructions & workflow
        ├── references/
        │   └── workflow-details.md            # Risk rubric, batching/bisection & crash patterns
        └── scripts/                           # Internal helper scripts invoked by the Agent
            ├── discover_instances.py          # Launcher-agnostic instance & Java discovery
            ├── scan_updates.py                # Modrinth + CurseForge scanner & static dep audit
            ├── swap_mods.py                   # SHA-1 staging, atomic backup, apply & rollback
            ├── launch_hidden_test.py          # Win32 CreateDesktopW + muted OpenAL test harness
            └── parse_crash.py                 # Crash report & latest.log root-cause extractor
```

---

## Requirements & Notes

- **AI Agent**: Any Agent Skills-compatible agent with local shell execution (and optionally a built-in browser for no-key CurseForge fallback).
- **Python**: Python 3.10+ (standard library only — **zero `pip` dependencies**).
- **OS**: Windows 10/11 for Win32 `CreateDesktopW` hidden-desktop isolation.
  - If the agent runs inside an already-isolated/sandboxed Windows desktop where `CreateDesktopW` returns `ERROR_ACCESS_DENIED`, `launch_hidden_test.py` automatically falls back to launching directly in that isolated desktop.
- **Self-Updating Mods**: Mods with built-in auto-updaters (e.g., Distant Horizons) may drop a second `.jar` on launch; Step 5 automatically runs a duplicate-ID audit before the final verification pass.
- **Anti-Bot / CAPTCHA**: When using the no-key browser fallback, if CurseForge displays a human-verification check, the agent pauses and asks you to complete it (or switch to `CURSEFORGE_API_KEY`) rather than attempting to bypass it.

---

## License

[MIT](./LICENSE) © 2026 HadesScience
