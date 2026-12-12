#!/usr/bin/env python3
"""Discover Minecraft instances (mods, logs, version JSON, libraries, assets, natives, Java)
without invoking any launcher.
"""

import argparse
import json
import os
import re
import shutil
from pathlib import Path


def detect_from_configs(game_dir: Path) -> dict:
    info = {
        "name": game_dir.name,
        "launcher": "unknown",
        "axolotl_instance_id": None,
        "mc_version": None,
        "loader": None,
        "loader_version": None,
    }

    # 1. Axolotl Launcher config
    ax = game_dir / "axolotl_config.json"
    if ax.is_file():
        info["launcher"] = "axolotl"
        try:
            d = json.loads(ax.read_text(encoding="utf-8", errors="replace"))
            info["name"] = d.get("name") or info["name"]
            info["axolotl_instance_id"] = d.get("instance_id")
            cs = d.get("content_set") or {}
            info["mc_version"] = cs.get("game_version")
            info["loader"] = cs.get("loader")
            info["loader_version"] = cs.get("loader_version")
        except Exception:
            pass
    elif (game_dir / ".axolotl").is_dir() or "axolotl launcher" in str(game_dir.resolve()).lower():
        info["launcher"] = "axolotl"

    # 2. Prism / MultiMC mmc-pack.json
    mmc = game_dir.parent / "mmc-pack.json"
    if not mmc.is_file():
        mmc = game_dir / "mmc-pack.json"
    if mmc.is_file() and not info["mc_version"]:
        if info["launcher"] == "unknown":
            info["launcher"] = "prism_multimc"
        try:
            d = json.loads(mmc.read_text(encoding="utf-8", errors="replace"))
            for c in d.get("components", []):
                uid = c.get("uid", "")
                if uid == "net.minecraft":
                    info["mc_version"] = c.get("version")
                elif "neoforge" in uid:
                    info["loader"] = "neoforge"
                    info["loader_version"] = c.get("version")
                elif "minecraftforge" in uid:
                    info["loader"] = "forge"
                    info["loader_version"] = c.get("version")
                elif "fabric-loader" in uid:
                    info["loader"] = "fabric"
                    info["loader_version"] = c.get("version")
        except Exception:
            pass

    # 3. Modrinth App profile.json
    prof = game_dir / "profile.json"
    if prof.is_file() and not info["mc_version"]:
        if info["launcher"] == "unknown":
            info["launcher"] = "modrinth"
        try:
            d = json.loads(prof.read_text(encoding="utf-8", errors="replace"))
            info["name"] = d.get("name") or info["name"]
            info["mc_version"] = d.get("game_version")
            info["loader"] = d.get("loader")
            info["loader_version"] = d.get("loader_version")
        except Exception:
            pass

    # 4. Fallback: inspect logs/latest.log
    log_file = game_dir / "logs" / "latest.log"
    if log_file.is_file() and (not info["mc_version"] or not info["loader"]):
        try:
            head = log_file.read_text(encoding="utf-8", errors="replace")[:8192]
            if not info["loader"]:
                m = re.search(r"Detected mod loader (NeoForge|Forge|Fabric)\s+([\w\.\-+]+)", head, re.I)
                if m:
                    info["loader"] = m.group(1).lower()
                    info["loader_version"] = m.group(2)
                elif "FabricLoader" in head:
                    info["loader"] = "fabric"
            if not info["mc_version"]:
                m = re.search(r"--fml\.mcVersion,\s*([\d\.]+)|Minecraft\s+([\d\.]+)", head)
                if m:
                    info["mc_version"] = m.group(1) or m.group(2)
        except Exception:
            pass

    return info


def find_meta_root(game_dir: Path) -> Path | None:
    """Walk ancestors and sibling folders to locate libraries/assets/versions root."""
    candidates = [game_dir]
    cur = game_dir
    for _ in range(4):
        if cur.parent == cur:
            break
        cur = cur.parent
        candidates.append(cur)
        candidates.append(cur / "meta")
        candidates.append(cur / ".minecraft")

    for c in candidates:
        if (c / "libraries").is_dir() and (c / "assets").is_dir():
            return c
    return None


def find_version_json(game_dir: Path, meta_root: Path | None, mc_ver: str | None, loader_ver: str | None) -> Path | None:
    search_dirs = [game_dir]
    if meta_root:
        search_dirs.append(meta_root / "versions")
        search_dirs.append(meta_root)
    if (game_dir.parent / "versions").is_dir():
        search_dirs.append(game_dir.parent / "versions")

    jsons: list[Path] = []
    for sd in search_dirs:
        if not sd.is_dir():
            continue
        for p in sd.glob("*.json"):
            if p.name not in ("axolotl_config.json", "profile.json", "mmc-pack.json", "usercache.json", "usernamecache.json", "patchouli_data.json"):
                jsons.append(p)
        for sub in sd.iterdir():
            if sub.is_dir():
                cand = sub / f"{sub.name}.json"
                if cand.is_file():
                    jsons.append(cand)

    # Prefer exact match on both mc_ver and loader_ver
    best = None
    best_score = -1
    for j in jsons:
        name = j.stem.lower()
        score = 0
        if mc_ver and mc_ver.lower() in name:
            score += 2
        if loader_ver and loader_ver.lower() in name:
            score += 4
        if score > best_score:
            try:
                data = json.loads(j.read_text(encoding="utf-8", errors="replace"))
                if "mainClass" in data and "libraries" in data:
                    best = j
                    best_score = score
            except Exception:
                pass
    return best


def find_natives_dir(game_dir: Path, meta_root: Path | None, version_id: str | None) -> Path | None:
    candidates = []
    if meta_root and version_id:
        candidates.append(meta_root / "natives" / version_id)
    for p in game_dir.glob("*-natives"):
        if p.is_dir():
            candidates.append(p)
    if (game_dir / "natives").is_dir():
        candidates.append(game_dir / "natives")
    for c in candidates:
        if c.is_dir():
            return c
    return None


def find_java_runtimes() -> list[str]:
    found = []
    seen = set()
    roots = [
        Path(r"C:\Program Files\Java"),
        Path(r"C:\Program Files\Eclipse Adoptium"),
        Path(r"C:\Program Files\Microsoft"),
        Path(r"C:\Program Files\Zulu"),
        Path(os.path.expanduser("~")) / ".jdks",
    ]
    for r in roots:
        if r.is_dir():
            for exe in r.rglob("java.exe"):
                s = str(exe)
                if s.lower() not in seen:
                    seen.add(s.lower())
                    found.append(s)
    w = shutil.which("java")
    if w and w.lower() not in seen:
        found.append(w)
    # Prefer Java 21 first
    found.sort(key=lambda x: (0 if "21" in x else (1 if "17" in x else 2), x))
    return found


def discover(search_roots: list[Path], max_depth: int = 4) -> list[dict]:
    instances = []
    seen_dirs = set()

    def walk(path: Path, depth: int):
        if depth > max_depth or not path.is_dir():
            return
        if (path / "mods").is_dir():
            rp = str(path.resolve())
            if rp.lower() not in seen_dirs:
                seen_dirs.add(rp.lower())
                meta = detect_from_configs(path)
                meta_root = find_meta_root(path)
                vjson = find_version_json(path, meta_root, meta["mc_version"], meta["loader_version"])
                vid = vjson.stem if vjson else None
                natives = find_natives_dir(path, meta_root, vid)
                log_cfg = (meta_root / "log_configs" / "client-1.12.xml") if meta_root else None
                jar_count = sum(1 for f in (path / "mods").iterdir() if f.is_file() and f.name.endswith(".jar"))
                instances.append({
                    "name": meta["name"],
                    "launcher": meta["launcher"],
                    "axolotl_instance_id": meta["axolotl_instance_id"],
                    "game_dir": str(path.resolve()),
                    "mods_dir": str((path / "mods").resolve()),
                    "logs_dir": str((path / "logs").resolve()),
                    "crash_dir": str((path / "crash-reports").resolve()),
                    "enabled_jar_count": jar_count,
                    "mc_version": meta["mc_version"],
                    "loader": meta["loader"],
                    "loader_version": meta["loader_version"],
                    "meta_root": str(meta_root.resolve()) if meta_root else None,
                    "version_json": str(vjson.resolve()) if vjson else None,
                    "libraries_dir": str((meta_root / "libraries").resolve()) if meta_root else None,
                    "assets_dir": str((meta_root / "assets").resolve()) if meta_root else None,
                    "natives_dir": str(natives.resolve()) if natives else None,
                    "log_config": str(log_cfg.resolve()) if (log_cfg and log_cfg.is_file()) else None,
                })
            return  # Don't recurse inside an instance directory
        try:
            for child in path.iterdir():
                if child.is_dir() and child.name not in (".git", "libraries", "assets", "natives", "caches", "node_modules"):
                    walk(child, depth + 1)
        except PermissionError:
            pass

    for sr in search_roots:
        walk(sr, 0)
    return instances


def main():
    ap = argparse.ArgumentParser(description="Discover Minecraft instances without a launcher.")
    ap.add_argument("--search", nargs="*", default=["."], help="Directories to scan for Minecraft instances")
    ap.add_argument("--max-depth", type=int, default=4, help="Maximum directory recursion depth")
    args = ap.parse_args()

    roots = [Path(s).resolve() for s in args.search]
    instances = discover(roots, max_depth=args.max_depth)
    javas = find_java_runtimes()

    result = {
        "instance_count": len(instances),
        "needs_user_selection": len(instances) > 1,
        "instances": instances,
        "java_candidates": javas,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
