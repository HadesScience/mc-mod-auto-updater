#!/usr/bin/env python3
"""Launch a Minecraft instance directly (no launcher) inside an isolated Windows
hidden desktop (CreateDesktopW) with OpenAL muted (ALSOFT_DRIVERS=null), monitor
startup logs & crash reports, and cleanly terminate when verified or crashed.
"""

import argparse
import ctypes
from ctypes import wintypes
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Win32 Hidden Desktop helpers (Windows only, stdlib ctypes)
# ---------------------------------------------------------------------------
IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    DESKTOP_ALL_ACCESS = 0x000F01FF
    STARTF_USESHOWWINDOW = 0x00000001
    STARTF_USESTDHANDLES = 0x00000100
    SW_HIDE = 0
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    CREATE_NO_WINDOW = 0x08000000
    CREATE_UNICODE_ENVIRONMENT = 0x00000400

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    user32.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    ]
    user32.CreateDesktopW.restype = wintypes.HANDLE

    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL

    user32.ClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
    user32.ClipCursor.restype = wintypes.BOOL

    user32.GetClipCursor.argtypes = [ctypes.POINTER(wintypes.RECT)]
    user32.GetClipCursor.restype = wintypes.BOOL

    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int

    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79

    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL

    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL


def _build_env_block(env: dict[str, str]):
    """Build a NUL-terminated UTF-16LE environment block for CreateProcessW."""
    block = "".join(f"{k}={v}\0" for k, v in env.items()) + "\0"
    return ctypes.create_unicode_buffer(block)


def release_cursor_clip() -> bool:
    """Release any Win32 ClipCursor confinement (shared across WinSta0 desktops)."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(user32.ClipCursor(None))
    except Exception:
        return False


class CursorClipGuard:
    """Background guard that immediately releases Win32 ClipCursor locks caused by
    Minecraft/GLFW grabbing the mouse inside a hidden desktop (--test-world).
    On Windows, ClipCursor is scoped to the Window Station (WinSta0), not per-desktop.
    """

    def __init__(self, interval: float = 0.05):
        self.interval = interval
        self.release_count = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        if not IS_WINDOWS:
            return
        self._thread = threading.Thread(target=self._run, name="CursorClipGuard", daemon=True)
        self._thread.start()

    def _run(self):
        rect = wintypes.RECT()
        while not self._stop.is_set():
            try:
                if user32.GetClipCursor(ctypes.byref(rect)):
                    virt_w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
                    virt_h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
                    clip_w = rect.right - rect.left
                    clip_h = rect.bottom - rect.top
                    if virt_w > 0 and virt_h > 0 and (clip_w < virt_w or clip_h < virt_h):
                        if user32.ClipCursor(None):
                            self.release_count += 1
            except Exception:
                pass
            self._stop.wait(self.interval)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        release_cursor_clip()


class HiddenProcess:
    """Wrapper unifying Win32 CreateDesktopW process and subprocess.Popen fallback."""

    def __init__(self, cmd: list[str], cwd: str, env: dict[str, str], stdout_path: str, use_hidden_desktop: bool = True):
        self.pid: int = 0
        self._proc: subprocess.Popen | None = None
        self._hprocess = None
        self._hthread = None
        self._hdesk = None
        self.desktop_mode = "fallback"
        self._stdout_fp = open(stdout_path, "w", encoding="utf-8")

        if IS_WINDOWS and use_hidden_desktop:
            desk_name = f"MCAutoTest_{os.getpid()}_{int(time.time())}"
            hdesk = user32.CreateDesktopW(desk_name, None, None, 0, DESKTOP_ALL_ACCESS, None)
            if hdesk:
                si = STARTUPINFOW()
                si.cb = ctypes.sizeof(STARTUPINFOW)
                si.lpDesktop = desk_name
                si.dwFlags = STARTF_USESHOWWINDOW
                si.wShowWindow = SW_HIDE

                pi = PROCESS_INFORMATION()
                cmdline = subprocess.list2cmdline(cmd)
                env_buf = _build_env_block(env)
                ok = kernel32.CreateProcessW(
                    None,
                    ctypes.create_unicode_buffer(cmdline),
                    None,
                    None,
                    False,
                    CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
                    ctypes.byref(env_buf),
                    cwd,
                    ctypes.byref(si),
                    ctypes.byref(pi),
                )
                if ok:
                    self._hdesk = hdesk
                    self._hprocess = pi.hProcess
                    self._hthread = pi.hThread
                    self.pid = int(pi.dwProcessId)
                    self.desktop_mode = f"hidden_desktop:{desk_name}"
                    return
                else:
                    user32.CloseDesktop(hdesk)

        # Fallback: launch in current desktop (e.g. already inside an isolated desktop)
        si_sub = None
        flags = 0
        if IS_WINDOWS:
            si_sub = subprocess.STARTUPINFO()
            si_sub.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si_sub.wShowWindow = SW_HIDE
            flags = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW

        self._proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=self._stdout_fp,
            stderr=subprocess.STDOUT,
            startupinfo=si_sub,
            creationflags=flags,
        )
        self.pid = self._proc.pid
        self.desktop_mode = "current_hidden_window"

    def poll(self) -> int | None:
        if self._proc is not None:
            return self._proc.poll()
        if self._hprocess:
            code = wintypes.DWORD(0)
            if kernel32.GetExitCodeProcess(self._hprocess, ctypes.byref(code)):
                if code.value == 259:  # STILL_ACTIVE
                    return None
                return int(code.value)
        return None

    def kill_and_cleanup(self):
        if self.poll() is None and self.pid:
            if IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            elif self._proc is not None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except Exception:
                    self._proc.kill()
        if self._hthread:
            kernel32.CloseHandle(self._hthread)
            self._hthread = None
        if self._hprocess:
            kernel32.CloseHandle(self._hprocess)
            self._hprocess = None
        if self._hdesk:
            user32.CloseDesktop(self._hdesk)
            self._hdesk = None
        # Always release ClipCursor after terminating the hidden process so a
        # force-killed GLFW window never leaves the user's cursor trapped.
        release_cursor_clip()
        if self._stdout_fp:
            try:
                self._stdout_fp.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Version JSON command builder
# ---------------------------------------------------------------------------
def rule_allows_windows(rules) -> bool:
    if not rules:
        return True
    allowed = False
    for r in rules:
        if r.get("features"):
            return False
        os_rule = r.get("os")
        match = True
        if os_rule:
            name = os_rule.get("name")
            arch = os_rule.get("arch")
            if name and name != "windows":
                match = False
            if arch and arch not in ("amd64", "x86_64"):
                match = False
        if match:
            allowed = (r.get("action") == "allow")
    return allowed


def build_command(args, quick_play_world: str | None = None) -> list[str]:
    vjson_path = Path(args.version_json)
    vdata = json.loads(vjson_path.read_text(encoding="utf-8"))
    version_id = vdata.get("id") or vjson_path.stem
    vjar_path = vjson_path.with_suffix(".jar")

    libs_dir = Path(args.libraries_dir)
    cp_entries = []
    seen_cp = set()

    for lib in vdata.get("libraries", []):
        if lib.get("include_in_classpath") is False:
            continue
        if not rule_allows_windows(lib.get("rules")):
            continue
        art = (lib.get("downloads") or {}).get("artifact") or {}
        rel_path = art.get("path")
        if not rel_path:
            # Maven coordinate fallback (group:artifact:version[:classifier])
            parts = lib.get("name", "").split(":")
            if len(parts) >= 3:
                grp, art_name, ver = parts[0].replace(".", "/"), parts[1], parts[2]
                cls = f"-{parts[3]}" if len(parts) >= 4 else ""
                rel_path = f"{grp}/{art_name}/{ver}/{art_name}-{ver}{cls}.jar"
            else:
                continue
        if "natives-windows-arm64" in rel_path or "natives-windows-x86" in rel_path:
            continue
        full_p = str((libs_dir / rel_path.replace("/", os.sep)).resolve())
        if os.path.isfile(full_p) and full_p not in seen_cp:
            seen_cp.add(full_p)
            cp_entries.append(full_p)

    if vjar_path.is_file() and str(vjar_path.resolve()) not in seen_cp:
        cp_entries.append(str(vjar_path.resolve()))

    repl = {
        "${natives_directory}": str(Path(args.natives_dir).resolve()),
        "${library_directory}": str(libs_dir.resolve()),
        "${classpath_separator}": ";" if IS_WINDOWS else ":",
        "${classpath}": (";" if IS_WINDOWS else ":").join(cp_entries),
        "${version_name}": version_id,
        "${launcher_name}": "MCModAutoUpdater",
        "${launcher_version}": "1.0",
        "${auth_player_name}": args.username,
        "${game_directory}": str(Path(args.game_dir).resolve()),
        "${assets_root}": str(Path(args.assets_dir).resolve()),
        "${assets_index_name}": vdata.get("assets", "17"),
        "${auth_uuid}": "00000000-0000-0000-0000-000000000000",
        "${auth_access_token}": "0",
        "${clientid}": "0",
        "${auth_xuid}": "0",
        "${user_type}": "msa",
        "${version_type}": "release",
        "${resolution_width}": "1280",
        "${resolution_height}": "720",
    }

    def sub(s: str) -> str:
        for k, v in repl.items():
            s = s.replace(k, v)
        return s

    jvm_args = [
        f"-Xmx{args.max_mem_mb}M",
        f"-Xms{min(2048, args.max_mem_mb)}M",
        "-XX:+UnlockExperimentalVMOptions",
        "-XX:+UseG1GC",
        "-XX:G1NewSizePercent=20",
        "-XX:G1ReservePercent=20",
        "-XX:MaxGCPauseMillis=50",
        "-XX:G1HeapRegionSize=32M",
    ]
    if args.log_config and os.path.isfile(args.log_config):
        jvm_args.append(f"-Dlog4j.configurationFile={Path(args.log_config).resolve()}")

    for item in (vdata.get("arguments") or {}).get("jvm", []):
        if isinstance(item, str):
            jvm_args.append(sub(item))
        elif isinstance(item, dict) and rule_allows_windows(item.get("rules")):
            val = item["value"]
            if isinstance(val, list):
                jvm_args.extend(sub(x) for x in val)
            else:
                jvm_args.append(sub(val))

    game_args = []
    for item in (vdata.get("arguments") or {}).get("game", []):
        if isinstance(item, str):
            game_args.append(sub(item))
        elif isinstance(item, dict) and rule_allows_windows(item.get("rules")):
            val = item["value"]
            if isinstance(val, list):
                game_args.extend(sub(x) for x in val)
            else:
                game_args.append(sub(val))

    if quick_play_world:
        game_args.extend(["--quickPlaySingleplayer", quick_play_world])

    return [args.java] + jvm_args + [vdata["mainClass"]] + game_args


def _nbt_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _nbt_tag(tag_type: int, name: str, payload: bytes) -> bytes:
    return struct.pack(">B", tag_type) + _nbt_str(name) + payload


def _nbt_compound(name: str, entries: list[bytes]) -> bytes:
    return _nbt_tag(10, name, b"".join(entries) + b"\x00")


def write_minimal_test_level_dat(world_dir: Path, level_name: str = "MCAutoTestWorld"):
    """Synthesize a minimal valid Minecraft 1.20+/1.21+ superflat level.dat
    using pure stdlib (gzip + struct). Never reads or touches any user save.
    """
    # Tag types: 1=Byte, 3=Int, 4=Long, 8=String, 9=List, 10=Compound
    layers = [
        b"".join([
            _nbt_tag(8, "block", _nbt_str("minecraft:bedrock")),
            _nbt_tag(3, "height", struct.pack(">i", 1)),
            b"\x00",
        ]),
        b"".join([
            _nbt_tag(8, "block", _nbt_str("minecraft:dirt")),
            _nbt_tag(3, "height", struct.pack(">i", 2)),
            b"\x00",
        ]),
        b"".join([
            _nbt_tag(8, "block", _nbt_str("minecraft:grass_block")),
            _nbt_tag(3, "height", struct.pack(">i", 1)),
            b"\x00",
        ]),
    ]
    layers_list = struct.pack(">Bi", 10, len(layers)) + b"".join(layers)

    flat_settings = _nbt_compound("settings", [
        _nbt_tag(8, "biome", _nbt_str("minecraft:plains")),
        _nbt_tag(1, "features", struct.pack(">b", 0)),
        _nbt_tag(1, "lakes", struct.pack(">b", 0)),
        _nbt_tag(9, "layers", layers_list),
        _nbt_tag(9, "structure_overrides", struct.pack(">Bi", 8, 0)),
    ])
    overworld_gen = _nbt_compound("generator", [
        _nbt_tag(8, "type", _nbt_str("minecraft:flat")),
        flat_settings,
    ])
    overworld_dim = _nbt_compound("minecraft:overworld", [
        _nbt_tag(8, "type", _nbt_str("minecraft:overworld")),
        overworld_gen,
    ])
    dimensions = _nbt_compound("dimensions", [overworld_dim])
    world_gen = _nbt_compound("WorldGenSettings", [
        _nbt_tag(1, "bonus_chest", struct.pack(">b", 0)),
        _nbt_tag(1, "generate_features", struct.pack(">b", 0)),
        _nbt_tag(4, "seed", struct.pack(">q", 123456789)),
        dimensions,
    ])
    now_ms = int(time.time() * 1000)
    data_compound = _nbt_compound("Data", [
        _nbt_tag(1, "allowCommands", struct.pack(">b", 1)),
        _nbt_tag(3, "DataVersion", struct.pack(">i", 3465)),  # 1.20.1; DFU upgrades cleanly to 1.21.x+
        _nbt_tag(1, "Difficulty", struct.pack(">b", 0)),
        _nbt_tag(3, "GameType", struct.pack(">i", 1)),  # Creative
        _nbt_tag(1, "hardcore", struct.pack(">b", 0)),
        _nbt_tag(1, "initialized", struct.pack(">b", 0)),
        _nbt_tag(4, "LastPlayed", struct.pack(">q", now_ms)),
        _nbt_tag(8, "LevelName", _nbt_str(level_name)),
        _nbt_tag(3, "version", struct.pack(">i", 19133)),
        world_gen,
    ])
    root_nbt = _nbt_compound("", [data_compound])
    world_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(world_dir / "level.dat", "wb") as fp:
        fp.write(root_nbt)


class TempWorldMount:
    """Generate a brand-new disposable superflat test world strictly inside an
    external temporary directory (e.g. conversation scratch dir) and mount it
    into <game_dir>/saves/ via a temporary NTFS directory junction (Windows) or
    symlink (POSIX). Never reads, lists, or touches any existing user save.
    """

    def __init__(self, game_dir: Path, temp_root: Path, keep_temp: bool = False):
        self.game_dir = game_dir
        self.temp_root = temp_root
        self.keep_temp = keep_temp
        self.temp_world_dir: Path | None = None
        self.junction_path: Path | None = None
        self.junction_name: str = ""

    def setup(self) -> str:
        self.temp_root.mkdir(parents=True, exist_ok=True)
        tag = f"{os.getpid()}_{int(time.time())}"
        self.temp_world_dir = (self.temp_root / f"mc_temp_world_{tag}").resolve()
        write_minimal_test_level_dat(self.temp_world_dir, level_name=f"MCAutoTest_{tag}")

        saves_dir = self.game_dir / "saves"
        saves_dir.mkdir(parents=True, exist_ok=True)
        self.junction_name = f"__mc_autotest_tmp_{os.getpid()}"
        self.junction_path = saves_dir / self.junction_name
        if self.junction_path.exists() or self.junction_path.is_symlink():
            self._remove_junction()

        if IS_WINDOWS:
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(self.junction_path), str(self.temp_world_dir)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            if res.returncode != 0:
                shutil.rmtree(self.temp_world_dir, ignore_errors=True)
                raise RuntimeError(f"Failed to create NTFS junction: {res.stderr or res.stdout}")
        else:
            os.symlink(self.temp_world_dir, self.junction_path, target_is_directory=True)

        return self.junction_name

    def _remove_junction(self):
        if not self.junction_path:
            return
        try:
            if IS_WINDOWS:
                # os.rmdir removes ONLY the NTFS junction reparse point, never its target
                if self.junction_path.exists():
                    os.rmdir(self.junction_path)
            else:
                if self.junction_path.is_symlink():
                    self.junction_path.unlink()
        except Exception:
            if IS_WINDOWS:
                subprocess.run(
                    ["cmd", "/c", "rmdir", str(self.junction_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

    def cleanup(self):
        self._remove_junction()
        if self.temp_world_dir and not self.keep_temp:
            shutil.rmtree(self.temp_world_dir, ignore_errors=True)


def read_shared(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def is_menu_ready(log_text: str) -> bool:
    """Detect that Minecraft finished resource/shader loading and reached TitleScreen."""
    if re.search(r"Game took [\d\.]+ seconds to start", log_text):
        # If Veil is installed, wait for its vanilla shader upload too
        if "[Veil/]" in log_text:
            return "Finished uploading vanilla shaders" in log_text
        return True
    # Generic fallback for packs without ModernFix
    if "OpenAL initialized" in log_text and re.search(r"Created:\s+\d+x\d+x\d+\s+minecraft:textures/atlas/blocks\.png-atlas", log_text):
        return True
    return False


def is_world_ready(log_text: str) -> bool:
    """Detect that the integrated server started and the player joined the singleplayer world."""
    if re.search(r"\bjoined the game\b", log_text):
        return True
    if re.search(r"logged in with entity id \d+", log_text):
        return True
    return False


def main():
    ap = argparse.ArgumentParser(description="Launch Minecraft in an isolated Windows hidden desktop with audio muted.")
    ap.add_argument("--game-dir", required=True)
    ap.add_argument("--version-json", required=True)
    ap.add_argument("--libraries-dir", required=True)
    ap.add_argument("--assets-dir", required=True)
    ap.add_argument("--natives-dir", required=True)
    ap.add_argument("--java", required=True)
    ap.add_argument("--log-config", default="")
    ap.add_argument("--max-mem-mb", type=int, default=8192)
    ap.add_argument("--timeout", type=int, default=260)
    ap.add_argument("--settle", type=int, default=12, help="Seconds to stay on title screen to catch post-load crashes")
    ap.add_argument("--username", default="LocalTester")
    ap.add_argument("--no-mute", action="store_true", help="Disable ALSOFT_DRIVERS=null muting")
    ap.add_argument("--no-hidden-desktop", action="store_true", help="Disable CreateDesktopW hidden desktop")
    ap.add_argument("--stdout-log", default="", help="Optional path to capture JVM stdout/stderr")
    ap.add_argument(
        "--test-world",
        action="store_true",
        help="Generate a brand-new disposable superflat test world in --world-temp-dir and join it via --quickPlaySingleplayer (never touches existing saves)",
    )
    ap.add_argument(
        "--world-temp-dir",
        default="",
        help="Directory to store the temporary generated world (e.g. conversation scratch dir; never touches existing saves)",
    )
    ap.add_argument(
        "--world-settle",
        type=int,
        default=15,
        help="Seconds to stay in-world after joining to catch tick/render/server crashes",
    )
    ap.add_argument(
        "--keep-temp-world",
        action="store_true",
        help="Keep the temporary generated world in --world-temp-dir after the test (junction in saves/ is always removed)",
    )
    args = ap.parse_args()

    game_dir = Path(args.game_dir)
    log_path = game_dir / "logs" / "latest.log"
    crash_dir = game_dir / "crash-reports"
    stdout_log = args.stdout_log or str(game_dir / "logs" / "hidden_test_stdout.log")

    world_mount: TempWorldMount | None = None
    quick_play_world: str | None = None
    if args.test_world:
        temp_root = Path(args.world_temp_dir) if args.world_temp_dir else Path(tempfile.gettempdir()) / "mc_mod_auto_updater_worlds"
        world_mount = TempWorldMount(
            game_dir=game_dir,
            temp_root=temp_root,
            keep_temp=args.keep_temp_world,
        )
        quick_play_world = world_mount.setup()
        print(f"WORLD_TEMP_DIR={world_mount.temp_world_dir}", flush=True)
        print(f"WORLD_JUNCTION={world_mount.junction_path}", flush=True)

    cmd = build_command(args, quick_play_world=quick_play_world)
    env = os.environ.copy()
    if not args.no_mute:
        # OpenAL Soft null backend: SoundEngine & PlaySoundEvent still work normally,
        # catching audio-triggered crashes without outputting any sound to speakers!
        env["ALSOFT_DRIVERS"] = "null"

    start_ts = time.time()
    old_crashes = set(os.listdir(crash_dir)) if crash_dir.is_dir() else set()

    proc: HiddenProcess | None = None
    cursor_guard: CursorClipGuard | None = None
    menu_at = None
    world_at = None
    try:
        if quick_play_world and IS_WINDOWS:
            cursor_guard = CursorClipGuard()
            cursor_guard.start()

        proc = HiddenProcess(
            cmd=cmd,
            cwd=str(game_dir),
            env=env,
            stdout_path=stdout_log,
            use_hidden_desktop=not args.no_hidden_desktop,
        )
        print(f"LAUNCHED_PID={proc.pid}", flush=True)
        print(f"DESKTOP_MODE={proc.desktop_mode}", flush=True)
        print(f"MUTED={not args.no_mute}", flush=True)
        print(f"TEST_MODE={'world_entry' if quick_play_world else 'title_screen'}", flush=True)

        while time.time() - start_ts < args.timeout:
            rc = proc.poll()
            cur_crashes = set(os.listdir(crash_dir)) if crash_dir.is_dir() else set()
            new_crashes = sorted(cur_crashes - old_crashes)

            if new_crashes:
                cf = crash_dir / new_crashes[-1]
                print("RESULT=CRASHED", flush=True)
                print(f"CRASH_FILE={cf}", flush=True)
                for line in read_shared(cf).splitlines()[:35]:
                    print(line)
                return 2

            if rc is not None:
                print(f"RESULT=EXITED_EARLY rc={rc}", flush=True)
                for line in read_shared(log_path).splitlines()[-25:]:
                    print(line)
                return 3

            if log_path.is_file() and log_path.stat().st_mtime >= start_ts - 2:
                txt = read_shared(log_path)
                if menu_at is None and is_menu_ready(txt):
                    menu_at = time.time() - start_ts
                    print(f"MENU_REACHED_AT={menu_at:.1f}s", flush=True)

                if quick_play_world:
                    if world_at is None:
                        if is_world_ready(txt):
                            world_at = time.time() - start_ts
                            print(f"WORLD_JOINED_AT={world_at:.1f}s", flush=True)
                    else:
                        if (time.time() - start_ts) - world_at >= args.world_settle:
                            print("RESULT=SUCCESS", flush=True)
                            print(f"TOTAL_ELAPSED={time.time() - start_ts:.1f}s", flush=True)
                            return 0
                else:
                    if menu_at is not None and (time.time() - start_ts) - menu_at >= args.settle:
                        print("RESULT=SUCCESS", flush=True)
                        print(f"TOTAL_ELAPSED={time.time() - start_ts:.1f}s", flush=True)
                        return 0

            time.sleep(2)

        print("RESULT=TIMEOUT", flush=True)
        return 4
    finally:
        if proc is not None:
            proc.kill_and_cleanup()
        if cursor_guard is not None:
            cursor_guard.stop()
            print(f"CURSOR_CLIP_RELEASES={cursor_guard.release_count}", flush=True)
        else:
            release_cursor_clip()
        if world_mount is not None:
            time.sleep(0.5)
            world_mount.cleanup()
            print("WORLD_CLEANUP=DONE", flush=True)


if __name__ == "__main__":
    sys.exit(main())
