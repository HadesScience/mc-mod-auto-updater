---
name: mc-mod-auto-updater
description: >-
  Minecraft mod update, dependency/conflict analysis, and automated Windows
  hidden-desktop launch testing workflow. Automatically delegates mod mutations
  to the Axolotl Launcher skill & local `axolotl` MCP server when an Axolotl
  Launcher instance is detected (to keep launcher metadata and rollback backups
  in sync), and works launcher-agnostically on disk for all other launchers.
  Use when the user asks to update Minecraft mods (NeoForge/Forge/Fabric),
  check Modrinth or CurseForge updates, test mod updates silently in the
  background on a Windows hidden desktop, automatically parse crash logs, or
  bisect and roll back incompatible mod updates until all compatible mods are
  up to date.
---

# Minecraft Mod Auto-Updater (Hidden-Desktop Verified)

Update Minecraft mods safely—automatically routing mod changes through the **Axolotl Launcher** `axolotl` skill & local `axolotl` MCP server whenever an Axolotl Launcher instance is detected, or operating directly on disk without any launcher otherwise—and verify every batch by launching Minecraft inside an isolated **Windows hidden desktop** (`CreateDesktopW`), monitoring `logs/latest.log` and `crash-reports/`, and automatically isolating and rolling back any breaking update.

## Core Principles

1. **Axolotl Launcher Native MCP First (When Detected)**:
   - If the target instance is managed by **Axolotl Launcher (美西螈启动器)**—e.g. `discover_instances.py` reports `"launcher": "axolotl"`, `axolotl_config.json` or `.axolotl/` exists in the instance directory, or the path resides under an Axolotl Launcher profiles folder—**first check whether the `axolotl` skill and local `axolotl` MCP server are installed and reachable** (e.g. read-only `get_launcher_info`).
   - When both are available, **load and follow the `axolotl` skill** and perform all mod installs, updates, version switches, enable/disable toggles, removals, and rollbacks exclusively through `axolotl` MCP tools instead of editing `mods/` directly via `swap_mods.py`. Bypassing Axolotl Launcher on disk leaves stale `missing: true` ghost entries in the launcher database and desynchronizes native `.old` rollback backups.
   - If Axolotl Launcher is not detected, or the `axolotl` skill / MCP server is unavailable or offline, seamlessly fall back to the launcher-agnostic direct-disk workflow (`swap_mods.py`).
2. **No UI Automation**: Never automate launcher GUI windows. Locate the Minecraft instance directory (`mods/`, `logs/`, `crash-reports/`), version JSON, libraries, assets, natives, and Java runtime directly on disk (or query instance/content metadata via `axolotl` MCP when in Axolotl mode).
3. **Confirm Instance First**: Run [discover_instances.py](./scripts/discover_instances.py). If more than one instance is found, present the list to the user and ask which instance to update before touching any files.
4. **Never Lose Original Jars**: In Axolotl MCP mode, native update/switch jobs automatically retain verified local rollback backups (`resource_history_list` / `resource_history_rollback`). In direct-disk mode, every replaced `.jar` is moved to a backup directory via [swap_mods.py](./scripts/swap_mods.py) before the new `.jar` is placed. Never delete original jars without a backup.
5. **Hidden-Desktop & Muted Launch Testing**: Always run tests via [launch_hidden_test.py](./scripts/launch_hidden_test.py). It launches Minecraft on an independent Windows hidden desktop (`CreateDesktopW`, or the current isolated desktop if already sandboxed) so no game window ever appears on screen or steals mouse/keyboard focus, and sets `ALSOFT_DRIVERS=null` by default so OpenAL Soft initializes silently (still catching `PlaySoundEvent` / `MusicManager` crashes without outputting any audio to speakers or editing `options.txt`).
6. **Verify Baseline First**: Before updating risky mods, confirm the current instance reaches the main menu cleanly (or note any pre-existing errors).

## Workflow

### Step 1: Discover Instance & Environment

Run the discovery script from the workspace or a user-specified directory:

```bash
python scripts/discover_instances.py --search "<path_or_cwd>"
```

- If multiple instances are discovered, **stop and ask the user** which instance to target.
- Verify the resolved paths: `launcher`, `axolotl_instance_id`, `game_dir`, `mods_dir`, `logs_dir`, `crash_dir`, `version_json`, `libraries_dir`, `assets_dir`, `natives_dir`, `java_exe`, `mc_version`, and `loader`.
- **Check Axolotl Launcher Mode**: If `launcher == "axolotl"` (or `axolotl_config.json` / `.axolotl/` is present):
  1. Check if the `axolotl` skill and `axolotl` MCP server are available by reading the `axolotl` skill instructions and calling read-only `get_launcher_info`.
  2. If reachable, enable **Axolotl MCP Mode** for Steps 2–5 (always follow the `axolotl` skill's `start_session` → `operations_get`/`install_job_get` → `end_session` lifecycle, and confirm no game process is running via `process_list` before mutating mods).
  3. If unreachable or not installed, inform the user briefly (optionally mentioning that direct disk edits may leave `missing` entries in Axolotl Launcher) and fall back to direct-disk mode.

### Step 2: Scan Updates & Analyze Dependencies

Run the dual-source Modrinth + CurseForge scanner and local metadata analyzer:

```bash
python scripts/scan_updates.py \
  --mods-dir "<mods_dir>" \
  --mc-version "<mc_version>" \
  --loader "<loader>" \
  --channel release \
  --out "<work_dir>/scan_report.json" \
  --candidates-out "<work_dir>/candidates.json"
```

- **Three-Tier Scanning Modes**:
  1. **API Bulk Scan (Default & Fastest)**:
     - **Modrinth**: Automatically scanned in bulk via SHA-1 hashes (no key needed).
     - **CurseForge**: Automatically reads `CURSEFORGE_API_KEY` from the local environment (check Process, User, and System/Machine scopes on Windows without ever printing the key). When `curseforge_api_configured: true`, unresolved jars are matched in bulk via CurseForge's MurmurHash2 fingerprint API (`POST /v1/fingerprints/432`) and merged directly into `scan_report.json` and `candidates.json`.
  2. **Prompt the User When `CURSEFORGE_API_KEY` Is Missing**:
     - If `curseforge_api_configured: false` and `unresolved_mods` is non-empty, **inform the user** before falling back and briefly offer three choices:
       1. Tell the agent if they already saved a CurseForge API key under a different environment variable name (so the agent can pass it via `--cf-api-key` from that env var without printing it).
       2. Configure `CURSEFORGE_API_KEY` locally (free at `https://console.curseforge.com/` → **API Keys**, not Profile PAT) for fast automated CurseForge scanning.
       3. Continue without a key using **Web Search** or the **Built-in Browser** to check the remaining CurseForge mods.
  3. **Web Search & Built-in Browser Fallback (No CurseForge Key)**:
     - Use `unresolved_mods` (`mod_id`, `display_name`, `current_version`, `display_url`, `curseforge_fingerprint`) to search CurseForge / GitHub Releases via web search.
     - When web search is incomplete or a CurseForge **Files** tab requires dynamic filtering by MC version & loader, invoke the agent's **built-in browser** (or browser subagent) to inspect the Files page, extract `fileId` and `fileName`, and build the CDN entry (`https://edge.forgecdn.net/files/<fileId // 1000>/<fileId % 1000>/<fileName>`) for `candidates.json`.
     - If a site presents a human-verification / anti-bot challenge in the browser, pause and ask the user to complete it (or switch to `CURSEFORGE_API_KEY`); never attempt to bypass CAPTCHAs or anti-bot checks.
- Use `--channel all` when the user wants beta/alpha updates tested too (e.g., "update every mod that works to the latest").
- Review `scan_report.json`:
  - **Duplicate mod IDs**: Resolve before testing.
  - **Dependency bounds**: Check `reverse_deps` (whether other installed mods cap a library's upper version) and `jarjar_providers` (embedded libraries like `veil` or `simplebedrockmodel` that can conflict with renderer updates such as Sodium).
  - **Risk tiers**: Separate `safe` (patch/bugfix releases, unbounded reverse deps) from `risky` (major/minor jumps, rewrites, beta/alpha, rendering/shader/core-lib updates). See [references/workflow-details.md](./references/workflow-details.md) for the full risk rubric.

If the user only wants **safe updates**, apply only `safe` candidates and report `risky` candidates in chat. If the user wants **all working updates tested in the background**, proceed through Steps 3–5.

### Step 3: Stage & Apply in Cohesive Batches

Group updates into cohesive batches (typically 3–7 mods per batch; keep tightly coupled ecosystems together, e.g., Ars Nouveau + Ars Elemental + Sauce, or Sodium + Sodium Extra + Reese's Sodium Options, or Petrol's Parts + Petrolpark + JEI):

- **In Axolotl MCP Mode (Preferred when Axolotl Launcher is detected)**:
  - Follow the `axolotl` skill's **Plan → Review → Execute** workflow rather than running `swap_mods.py`:
    1. Use `content_list` / `resource_check_updates` / `resource_list_releases` to map target mods to exact `entry_id` and `release_id` values.
    2. Prepare updates/switches/installs via `resource_prepare_update`, `resource_prepare_switch`, or `resource_prepare_install` and poll `operations_get` to inspect the plan.
    3. Execute the reviewed plan via `resource_execute_changes` or `resource_execute_plan`, polling `operations_get` and `install_job_get` until every job reaches `succeeded`.
    4. Use `content_set_enabled` / `content_remove` for disabling or removing mods (never delete files directly from `mods/`).
    5. Release launcher control with `end_session` once the batch finishes (or before exiting).
  - For mods unavailable from sources supported by Axolotl MCP (e.g., manual GitHub Releases), clearly note them or only fall back to `swap_mods.py` if the user explicitly approves.

- **In Direct-Disk Mode (All other launchers or when Axolotl MCP is unavailable)**:

```bash
# Stage downloads and verify file sizes / SHA-1
python scripts/swap_mods.py stage --manifest "<work_dir>/candidates.json" --stage-dir "<work_dir>/stage"

# Apply one batch (backs up old jars automatically)
python scripts/swap_mods.py apply \
  --manifest "<work_dir>/candidates.json" \
  --mods-dir "<mods_dir>" \
  --stage-dir "<work_dir>/stage" \
  --backup-dir "<work_dir>/backups" \
  --keys mod_a mod_b mod_c
```

### Step 4: Launch & Verify on Windows Hidden Desktop

Run the standalone hidden-desktop test harness:

```bash
python scripts/launch_hidden_test.py \
  --game-dir "<game_dir>" \
  --version-json "<version_json>" \
  --libraries-dir "<libraries_dir>" \
  --assets-dir "<assets_dir>" \
  --natives-dir "<natives_dir>" \
  --java "<java_exe>" \
  --max-mem-mb 8192 \
  --timeout 260 \
  --settle 12
```

- **Success criteria**:
  - `RESULT=SUCCESS`: Game finishes loading resources/shaders, reaches the title screen, survives the settle window (catching title-screen music/tick crashes such as premature config reads), and exits cleanly when terminated.
  - No new crash report in `crash-reports/`.
- **Failure handling**:
  Run [parse_crash.py](./scripts/parse_crash.py) immediately on the crash report and `logs/latest.log`:

```bash
python scripts/parse_crash.py --game-dir "<game_dir>"
```

  1. **Missing/outdated dependency** (e.g., `petrolpark` requires newer `jei` + `mezz_config`): Check if the dependency has a compatible update, add it to the batch, and re-test.
  2. **Hard incompatibility** (e.g., `sodium` incompatible with bundled `veil` or `simplebedrockmodel`): Roll back that mod (and any addons strictly pinned to it) and record the exact reason.
  3. **Mod bug or Mixin crash** (e.g., `Cannot get config value before config is loaded` in a specific mod): Roll back the offending mod immediately.
  4. **Intermittent parallel-loading race** (e.g., duplicate Registrate registration from a non-thread-safe mixin): Confirm by re-running once before blaming the batch.
  5. **Unclear culprit in a multi-mod batch**: Binary-search (roll back half the batch and re-test) until the exact culprit is isolated.

Rollback:
- **In Axolotl MCP Mode**: Query `resource_history_list` for the updated `entry_id` and call `resource_history_rollback` (when `backup_available: true`), or switch back to the prior release via `resource_prepare_switch` → `resource_execute_changes` (or `resource_prepare_install` + `content_remove` if needed), polling `operations_get` / `install_job_get` until `succeeded`.
- **In Direct-Disk Mode**:

```bash
python scripts/swap_mods.py rollback \
  --manifest "<work_dir>/candidates.json" \
  --mods-dir "<mods_dir>" \
  --backup-dir "<work_dir>/backups" \
  --keys bad_mod_key
```

### Step 5: Final Clean Verification, Optional World-Entry Deep Test & Report

1. Re-run `scan_updates.py --check-dups-only` to verify **zero duplicate mod IDs** (watch out for mods with self-updaters like Distant Horizons leaving a second jar behind).
2. Run one final `launch_hidden_test.py` pass (`--settle 12`) after all rollbacks/cleanups to confirm the exact final `mods/` folder reaches the title screen and survives the 12-second settle window cleanly.
3. **Offer Optional Disposable World-Entry Deep Test (After 12s Verification Passes)**:
   - Once the 12-second title-screen verification passes, present the summary and **ask the user** whether they want to run an optional **in-world deep verification** (catches world-gen, block-entity/entity tick, server-config, and in-world rendering crashes).
   - **Never touch existing saves**: Do not read, list, clone, or open any existing player save. If the user opts in, run `launch_hidden_test.py` with `--test-world` and `--world-temp-dir` pointing to the **current conversation's temporary/scratch directory** (e.g., `<conversation_temp_dir>/world_test`):

```bash
python scripts/launch_hidden_test.py \
  --game-dir "<game_dir>" \
  --version-json "<version_json>" \
  --libraries-dir "<libraries_dir>" \
  --assets-dir "<assets_dir>" \
  --natives-dir "<natives_dir>" \
  --java "<java_exe>" \
  --test-world \
  --world-temp-dir "<conversation_temp_dir>/world_test" \
  --world-settle 15 \
  --timeout 360
```

   - **Strict Save Isolation & Cursor Protection**: The script synthesizes a brand-new, lightweight disposable superflat `level.dat` strictly inside `<conversation_temp_dir>/world_test`, mounts it briefly via a temporary NTFS directory junction (`__mc_autotest_tmp_<pid>`), launches Minecraft with `--quickPlaySingleplayer`, runs a background Win32 `ClipCursor` guard (plus unconditional `ClipCursor(None)` on exit) so GLFW mouse grabs never trap the user's cursor, waits for `WORLD_JOINED_AT` + `--world-settle` seconds, and automatically removes both the junction and the temporary world in `finally:`.
   - If the in-world test crashes, run `parse_crash.py`, isolate/roll back the offending mod, and re-verify cleanly.
4. Present a structured summary to the user:
   - Updated & verified mods (old version → new version, plus any newly added required dependencies)
   - Rolled-back / skipped mods with exact root-cause diagnostics from logs
   - Title-screen (12s) and optional in-world deep test results
   - Backup folder location for easy manual recovery
