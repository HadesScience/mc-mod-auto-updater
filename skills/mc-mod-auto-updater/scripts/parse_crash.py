#!/usr/bin/env python3
"""Parse Minecraft crash reports and logs/latest.log to pinpoint dependency errors,
mod incompatibilities, Mixin failures, and offending mod IDs/jars.
"""

import argparse
import json
import re
from pathlib import Path


def parse_logs(game_dir: Path) -> dict:
    log_path = game_dir / "logs" / "latest.log"
    crash_dir = game_dir / "crash-reports"

    latest_crash = None
    if crash_dir.is_dir():
        crashes = sorted(crash_dir.glob("crash-*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
        if crashes:
            latest_crash = crashes[0]

    log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    crash_txt = latest_crash.read_text(encoding="utf-8", errors="replace") if latest_crash else ""

    dep_errors = []
    incompatibilities = []
    mixin_errors = []
    suspected_mods = []

    # 1. NeoForge/FML dependency errors
    for m in re.finditer(
        r"Mod ID:\s*'([^']+)',\s*Requested by:\s*'([^']+)',\s*Expected range:\s*'([^']+)',\s*Actual version:\s*'([^']+)'",
        log_txt,
    ):
        dep_errors.append({
            "required_mod": m.group(1),
            "requested_by": m.group(2),
            "expected_range": m.group(3),
            "actual_version": m.group(4),
        })

    # 2. NeoForge/FML hard incompatibilities
    for m in re.finditer(
        r"Mod '([^']+)' is incompatible with '([^']+)',\s*versions:\s*'([^']+)';\s*Version found:\s*'([^']+)'",
        log_txt,
    ):
        incompatibilities.append({
            "mod": m.group(1),
            "incompatible_with": m.group(2),
            "blocked_versions": m.group(3),
            "found_version": m.group(4),
        })

    # 3. Mixin fatal errors
    for line in log_txt.splitlines():
        if any(k in line for k in ("MixinApplyError", "InvalidInjectionException", "MixinTargetAlreadyLoadedException", "Critical injection failure")):
            mixin_errors.append(line.strip())

    # 4. Extract exception summary and TRANSFORMER/<modid>@... frames from crash report
    exception_line = None
    if crash_txt:
        for line in crash_txt.splitlines():
            if re.match(r"^(?:java\.|net\.|com\.|org\.|io\.).*(?:Exception|Error):", line):
                exception_line = line.strip()
                break
        seen = set()
        for m in re.finditer(r"TRANSFORMER/([a-z0-9_.\-]+)@([^/]+)/([^\s]+)", crash_txt):
            mid = m.group(1)
            if mid not in ("minecraft", "neoforge", "forge") and mid not in seen:
                seen.add(mid)
                suspected_mods.append({"mod_id": mid, "version": m.group(2), "frame": m.group(3)})

    return {
        "latest_crash_file": str(latest_crash) if latest_crash else None,
        "exception": exception_line,
        "dependency_errors": dep_errors,
        "incompatibilities": incompatibilities,
        "mixin_errors": mixin_errors[:10],
        "suspected_mods_from_stack": suspected_mods[:10],
    }


def main():
    ap = argparse.ArgumentParser(description="Analyze Minecraft crash-reports and logs/latest.log.")
    ap.add_argument("--game-dir", required=True, help="Path to Minecraft instance directory")
    args = ap.parse_args()
    print(json.dumps(parse_logs(Path(args.game_dir)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
