# Mod Update Risk Rubric & Troubleshooting Reference

## 1. Risk Classification Rubric

| Tier | Criteria | Default Action |
| :--- | :--- | :--- |
| **Safe** | Same `major.minor` patch bump (`x.y.z` -> `x.y.z+1`), `release` channel, bugfix/perf changelog, no upper-bound reverse dependencies, no shader/renderer/core-API overhaul | Batch-apply first |
| **Medium Risk** | Minor version bump (`x.y` -> `x.y+1`), recipe/tag changes, core library with multiple addons (e.g. Moonlight Lib, Ars Nouveau, Distant Horizons) | Group with sibling addons and test in hidden desktop |
| **High Risk** | Major version bump (`1.x` -> `2.x`), codebase rewrite, `beta`/`alpha`/`SNAPSHOT` channel, renderer/Sodium/Iris stack | Test in small isolated batches; roll back immediately on any incompatibility |

## 2. Batching & Bisection Strategy

- **Group tightly coupled mods together**:
  - Library + dependents (e.g. `Balm` + `Waystones`, `Petrolpark` + `Petrol's Parts` + `JEI`).
  - Ecosystem bundles (e.g. `Ars Nouveau` + `Ars Elemental` + `Sauce`).
  - Rendering stack (e.g. `Sodium` + `Sodium Extra` + `Reese's Sodium Options` + `Iris`).
- **Bisect on failure**: If a 6-mod batch fails without naming a single culprit in the stack trace, roll back 3 mods and re-test. Most failures are isolated in at most 2–3 launches.

## 3. Common Failure Patterns Caught by Hidden-Desktop Testing

| Log / Crash Pattern | Typical Cause | Resolution |
| :--- | :--- | :--- |
| `Unsupported installed optional dependencies` / `Missing or unsupported mandatory dependencies` | Updated mod raised minimum version of a dependency (e.g., `jei`) | Update the dependency (and any new transitive lib like `mezz_config`), or roll back the mod |
| `Incompatibilities between mods: Mod 'X' is incompatible with 'Y'` | Hard incompatibility, often against a **Jar-in-Jar** embedded mod (e.g., `sable` bundling `veil`, `superbwarfare` bundling `simplebedrockmodel`) | Roll back `X` and any addons pinned to `X` |
| `IllegalStateException: Cannot get config value before config is loaded` | Client event handler (e.g., `PlaySoundEvent` during title-screen music) reads a server/unloaded config before joining a world | Roll back the offending mod named in the stack trace |
| `Duplicate client extensions registration` | Either a real duplicate mod jar, or a parallel-loading race in a Registrate mixin (e.g., `Azimuth` `RegistrateOTERFix`) | Verify zero duplicate mod IDs; retry once to distinguish race vs deterministic bug |
| Duplicate jar after launch (e.g., `DistantHorizons-3.4.0-1.21.1.jar`) | Mod built-in auto-updater downloaded a second copy under a different filename | Remove the duplicate jar and re-run duplicate check + final launch test |

## 4. Windows Hidden Desktop Notes

- `launch_hidden_test.py` uses Win32 `CreateDesktopW` to create a temporary invisible desktop (`MCAutoTest_<pid>`) and starts `java.exe` with `STARTUPINFO.lpDesktop` pointing to it.
- Full hardware OpenGL / WGL acceleration works on a hidden Windows desktop (unlike `SW_MINIMIZE`, which collapses framebuffer dimensions to `0x0`), allowing Sodium, Iris, Veil, and Distant Horizons to initialize shaders normally while keeping the user's screen completely undisturbed.
- If the script is already running inside an isolated/sandboxed Windows desktop (where `CreateDesktopW` may return `ERROR_ACCESS_DENIED`), it automatically falls back to launching directly in the current isolated desktop.

## 5. Optional Disposable World-Entry Deep Test

- Offered to the user **after** the 12-second title-screen clean verification succeeds.
- **Never reads, lists, clones, or touches any existing save** under `<game_dir>/saves/`.
- Synthesizes a brand-new minimal superflat `level.dat` inside the conversation's temporary/scratch directory (`--world-temp-dir`), mounts it briefly via a Win32 NTFS directory junction (`mklink /J` — no admin rights required) under `<game_dir>/saves/__mc_autotest_tmp_<pid>`, and launches with Minecraft 1.20+ `--quickPlaySingleplayer`.
- Waits for `joined the game` / `logged in with entity id` plus `--world-settle` (default 15s) to catch world-gen, block-entity/entity tick, server-config, and in-world rendering crashes, then automatically unmounts the junction (`os.rmdir`) and deletes the temporary world in `finally:`.
- **Win32 `ClipCursor` Guard**: Because `ClipCursor` is scoped to the Windows Window Station (`WinSta0`) rather than per-desktop, a background `CursorClipGuard` thread polls `GetClipCursor` every 50 ms during `--test-world` and immediately calls `ClipCursor(None)` if GLFW grabs the mouse, and `kill_and_cleanup()` unconditionally releases `ClipCursor(None)` on exit so the user's cursor is never trapped.

## 6. Axolotl Launcher Native MCP Mode

When `discover_instances.py` detects an Axolotl Launcher instance (`launcher == "axolotl"` via `axolotl_config.json`, `.axolotl/`, or an Axolotl Launcher profiles path) **and** the local `axolotl` skill + `axolotl` MCP server (`http://127.0.0.1:5219/mcp`) are available:

- **Why use native MCP instead of direct `swap_mods.py`?**
  - Directly replacing or deleting `.jar` files in an Axolotl-managed `mods/` directory leaves orphaned `missing: true` ghost entries in Axolotl Launcher's content database and desynchronizes native `.resource-*-0.old` rollback backups, which can cause subsequent in-launcher version switches to fail.
- **Operation mapping**:
  - **Discover & check running game**: `get_launcher_info` → `start_session` → `instance_list` → `process_list` → `content_list`
  - **Check updates / versions**: `resource_check_updates`, `resource_list_releases` (still combine with `scan_updates.py` for static reverse-dependency & Jar-in-Jar conflict auditing)
  - **Update / switch / install**: `resource_prepare_update` / `resource_prepare_switch` / `resource_prepare_install` → poll `operations_get` → `resource_execute_changes` / `resource_execute_plan` → poll `operations_get` + `install_job_get`
  - **Rollback breaking update**: `resource_history_list` → `resource_history_rollback` (when `backup_available: true`) or `resource_prepare_switch` → `resource_execute_changes`
  - **Disable / remove**: `content_set_enabled`, `content_remove`
  - **Session cleanup**: Always call `end_session` after completing (or aborting) a batch.
- **Hidden-desktop launch testing still applies**: After each Axolotl MCP batch completes (and while no launcher-managed game process is running), run `launch_hidden_test.py` and `parse_crash.py` as usual for silent verification.
