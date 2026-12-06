# MC Mod Auto-Updater (Agent Skill)

A launcher-agnostic AI Agent Skill for **updating Minecraft mods and automatically verifying compatibility on an isolated, muted Windows hidden desktop**—without opening or controlling any Minecraft launcher, without stealing mouse/keyboard focus, and without playing background audio.

## Highlights

- **Launcher-Agnostic Auto-Discovery** ([discover_instances.py](./skills/mc-mod-auto-updater/scripts/discover_instances.py)): Scans standard `.minecraft`, Axolotl, Prism/MultiMC, Modrinth App, PCL2, or custom profile folders to locate `mods/`, `logs/`, `crash-reports/`, version JSON, libraries, assets, natives, and Java runtimes. Prompts the user when multiple instances exist.
- **Bulk Update & Dependency Analysis** ([scan_updates.py](./skills/mc-mod-auto-updater/scripts/scan_updates.py)): Uses Modrinth's bulk SHA-1 update API, checks `neoforge.mods.toml` / `mods.toml` / `fabric.mod.json`, detects duplicate mod IDs, reverse dependency upper bounds, and embedded Jar-in-Jar libraries, and triages updates into `safe` vs `risky`.
- **Atomic Apply & Rollback** ([swap_mods.py](./skills/mc-mod-auto-updater/scripts/swap_mods.py)): Verifies download sizes and SHA-1 hashes before staging; automatically backs up replaced `.jar` files for instant one-command rollback.
- **Silent Windows Hidden-Desktop Test Runner** ([launch_hidden_test.py](./skills/mc-mod-auto-updater/scripts/launch_hidden_test.py)):
  - Spawns `java.exe` directly on a temporary invisible Windows desktop via Win32 `CreateDesktopW` (`STARTUPINFO.lpDesktop`) with `SW_HIDE`, so no window appears on screen and mouse/keyboard focus is never stolen—while retaining full hardware OpenGL acceleration for Sodium/Iris/Veil/Distant Horizons.
  - Injects `ALSOFT_DRIVERS=null` so OpenAL Soft runs completely **muted** without modifying `options.txt`, while still firing `SoundEngine` / `MusicManager` events to catch audio-hook crashes.
- **Automatic Crash & Log Analyzer** ([parse_crash.py](./skills/mc-mod-auto-updater/scripts/parse_crash.py)): Extracts FML/NeoForge dependency mismatches, hard mod incompatibilities (including Jar-in-Jar conflicts), Mixin errors, and offending mod stack frames from `crash-reports/` and `logs/latest.log`.

## Installation

### Via `npx skills` (Antigravity / Claude Code / Codex / Cursor)

```bash
npx skills add HadesScience/mc-mod-auto-updater
```

### Manual Installation (Antigravity Global Skill)

Copy `skills/mc-mod-auto-updater` into `~/.gemini/config/skills/mc-mod-auto-updater` (or `.agents/skills/mc-mod-auto-updater` inside a workspace).

## Requirements

- Python 3.10+ (standard library only — **zero external pip packages required**)
- Windows 10/11 for `CreateDesktopW` hidden-desktop isolation (gracefully falls back on other OSes)

## License

MIT
