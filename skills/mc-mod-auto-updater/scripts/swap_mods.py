#!/usr/bin/env python3
"""Stage, apply (with automatic backup), and roll back Minecraft mod updates."""

import argparse
import hashlib
import json
import os
import shutil
import urllib.request
from pathlib import Path


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fp:
        while chunk := fp.read(65536):
            h.update(chunk)
    return h.hexdigest()


def cmd_stage(manifest: dict, stage_dir: Path, keys: list[str] | None):
    stage_dir.mkdir(parents=True, exist_ok=True)
    target_keys = keys if keys else list(manifest.keys())
    for k in target_keys:
        item = manifest[k]
        dest = stage_dir / item["new"]
        expected_size = item.get("size")
        expected_sha1 = item.get("sha1")

        valid = dest.is_file() and (expected_size is None or dest.stat().st_size == expected_size)
        if valid and expected_sha1:
            valid = (sha1_file(dest) == expected_sha1)

        if not valid:
            print(f"[stage] Downloading {item['new']} ...", flush=True)
            req = urllib.request.Request(item["url"], headers={"User-Agent": "MCModAutoUpdater/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
                out.write(resp.read())
            if expected_size is not None and dest.stat().st_size != expected_size:
                raise RuntimeError(f"Size mismatch for {item['new']}: got {dest.stat().st_size}, expected {expected_size}")
            if expected_sha1 and sha1_file(dest) != expected_sha1:
                raise RuntimeError(f"SHA-1 mismatch for {item['new']}")
        print(f"[stage] OK {k}: {item['new']}", flush=True)


def cmd_apply(manifest: dict, mods_dir: Path, stage_dir: Path, backup_dir: Path, keys: list[str]):
    backup_dir.mkdir(parents=True, exist_ok=True)
    for k in keys:
        item = manifest[k]
        old_name = item.get("old")
        new_name = item["new"]
        stg_p = stage_dir / new_name
        if not stg_p.is_file():
            raise FileNotFoundError(f"Staged file missing: {stg_p}. Run 'stage' first.")

        if old_name:
            old_p = mods_dir / old_name
            bak_p = backup_dir / old_name
            if old_p.is_file():
                shutil.move(str(old_p), str(bak_p))
        new_p = mods_dir / new_name
        shutil.copy2(str(stg_p), str(new_p))
        print(f"[apply] {k}: {old_name or '(new dep)'} -> {new_name}", flush=True)


def cmd_rollback(manifest: dict, mods_dir: Path, backup_dir: Path, keys: list[str]):
    for k in keys:
        item = manifest[k]
        old_name = item.get("old")
        new_name = item["new"]
        new_p = mods_dir / new_name
        if new_p.is_file():
            new_p.unlink()
        if old_name:
            bak_p = backup_dir / old_name
            old_p = mods_dir / old_name
            if bak_p.is_file() and not old_p.is_file():
                shutil.move(str(bak_p), str(old_p))
        print(f"[rollback] {k}: {new_name} -> {old_name or '(removed)'}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Stage, apply, and roll back Minecraft mod updates safely.")
    ap.add_argument("action", choices=["stage", "apply", "rollback"])
    ap.add_argument("--manifest", required=True, help="Path to candidates.json")
    ap.add_argument("--mods-dir", help="Path to instance mods/ folder (required for apply/rollback)")
    ap.add_argument("--stage-dir", default="./stage", help="Directory for downloaded jars")
    ap.add_argument("--backup-dir", default="./backups", help="Directory for backed-up old jars")
    ap.add_argument("--keys", nargs="*", help="Candidate keys to operate on")
    args = ap.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if args.action == "stage":
        cmd_stage(manifest, Path(args.stage_dir), args.keys)
    elif args.action == "apply":
        if not args.mods_dir or not args.keys:
            ap.error("apply requires --mods-dir and --keys")
        cmd_apply(manifest, Path(args.mods_dir), Path(args.stage_dir), Path(args.backup_dir), args.keys)
    elif args.action == "rollback":
        if not args.mods_dir or not args.keys:
            ap.error("rollback requires --mods-dir and --keys")
        cmd_rollback(manifest, Path(args.mods_dir), Path(args.backup_dir), args.keys)


if __name__ == "__main__":
    main()
