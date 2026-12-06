#!/usr/bin/env python3
"""Scan a Minecraft mods/ folder for Modrinth updates, duplicate mod IDs,
reverse dependency version bounds, and Jar-in-Jar embedded libraries.
"""

import argparse
import hashlib
import json
import os
import re
import urllib.request
import zipfile
from pathlib import Path


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fp:
        while chunk := fp.read(65536):
            h.update(chunk)
    return h.hexdigest()


def parse_mod_metadata(jar_path: Path) -> dict:
    meta = {"mod_id": None, "version": None, "deps": [], "jarjar": []}
    try:
        with zipfile.ZipFile(jar_path) as z:
            names = z.namelist()
            # Jar-in-Jar embedded jars
            meta["jarjar"] = [n for n in names if n.startswith("META-INF/jarjar/") and n.endswith(".jar")]

            # NeoForge / Forge TOML
            for toml_name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if toml_name in names:
                    txt = z.read(toml_name).decode("utf-8", errors="replace")
                    m_id = re.search(r'\[\[mods\]\].*?modId\s*=\s*"([^"]+)"', txt, re.S)
                    m_ver = re.search(r'\[\[mods\]\].*?version\s*=\s*"([^"]+)"', txt, re.S)
                    if m_id:
                        meta["mod_id"] = m_id.group(1)
                    if m_ver:
                        meta["version"] = m_ver.group(1)
                    for blk in re.split(r"\[\[dependencies\.[^\]]+\]\]", txt)[1:]:
                        dm = re.search(r'modId\s*=\s*"([^"]+)"', blk)
                        vr = re.search(r'versionRange\s*=\s*"([^"]+)"', blk)
                        tp = re.search(r'type\s*=\s*"([^"]+)"', blk)
                        if dm:
                            meta["deps"].append({
                                "mod_id": dm.group(1),
                                "range": vr.group(1) if vr else "*",
                                "type": tp.group(1) if tp else "required",
                            })
                    return meta

            # Fabric JSON
            if "fabric.mod.json" in names:
                d = json.loads(z.read("fabric.mod.json").decode("utf-8", errors="replace"))
                meta["mod_id"] = d.get("id")
                meta["version"] = d.get("version")
                for dep_id, dep_rng in (d.get("depends") or {}).items():
                    meta["deps"].append({"mod_id": dep_id, "range": str(dep_rng), "type": "required"})
    except Exception as e:
        meta["error"] = str(e)
    return meta


def classify_risk(old_fn: str, new_ver: str, vtype: str, changelog: str, bounded_rdeps: list) -> tuple[str, list[str]]:
    reasons = []
    if vtype != "release":
        reasons.append(f"non-release channel ({vtype})")
    if bounded_rdeps:
        reasons.append(f"bounded reverse deps: {bounded_rdeps}")

    # Extract numeric version tuples for major/minor jump check
    m_old = re.search(r"(?:^|[-_v])(\d+)\.(\d+)(?:\.(\d+))?", old_fn.replace("1.21.1", "").replace("1.20.1", ""))
    m_new = re.search(r"(?:^|[-_v])(\d+)\.(\d+)(?:\.(\d+))?", new_ver.replace("1.21.1", "").replace("1.20.1", ""))
    if m_old and m_new:
        o_maj, o_min = int(m_old.group(1)), int(m_old.group(2))
        n_maj, n_min = int(m_new.group(1)), int(m_new.group(2))
        if n_maj != o_maj:
            reasons.append(f"major version jump ({o_maj}.x -> {n_maj}.x)")
        elif n_min != o_min:
            reasons.append(f"minor version jump ({o_maj}.{o_min} -> {n_maj}.{n_min})")

    cl_low = (changelog or "").lower()
    for kw in ("rewrite", "overhaul", "breaking", "eradicated", "recipe", "api version"):
        if kw in cl_low:
            reasons.append(f"changelog mentions '{kw}'")

    return ("risky" if reasons else "safe"), reasons


def query_modrinth_updates(hashes: dict[str, str], mc_version: str, loader: str) -> dict:
    payload = json.dumps({
        "hashes": list(hashes.keys()),
        "algorithm": "sha1",
        "loaders": [loader],
        "game_versions": [mc_version],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.modrinth.com/v2/version_files/update",
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "MCModAutoUpdater/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    ap = argparse.ArgumentParser(description="Scan Minecraft mods for duplicates, dependency bounds, and Modrinth updates.")
    ap.add_argument("--mods-dir", required=True, help="Path to instance mods/ folder")
    ap.add_argument("--mc-version", default="1.21.1", help="Minecraft version (e.g., 1.21.1)")
    ap.add_argument("--loader", default="neoforge", help="Mod loader (neoforge, forge, fabric, quilt)")
    ap.add_argument("--channel", choices=["release", "beta", "all"], default="all", help="Allowed release channels")
    ap.add_argument("--check-dups-only", action="store_true", help="Only check duplicate mod IDs and corrupt jars")
    ap.add_argument("--out", help="Optional path to write JSON report")
    ap.add_argument("--candidates-out", help="Optional path to write swap_mods.py candidates manifest JSON")
    args = ap.parse_args()

    mods_dir = Path(args.mods_dir)
    jars = sorted(p for p in mods_dir.iterdir() if p.is_file() and p.name.endswith(".jar"))

    seen_modids: dict[str, str] = {}
    duplicates = []
    corrupt = []
    reverse_deps: dict[str, list[dict]] = {}
    jarjar_providers: dict[str, list[str]] = {}
    file_modid: dict[str, str] = {}

    for jp in jars:
        m = parse_mod_metadata(jp)
        if "error" in m:
            corrupt.append({"file": jp.name, "error": m["error"]})
            continue
        mid = m["mod_id"]
        if mid:
            file_modid[jp.name] = mid
            if mid in seen_modids:
                duplicates.append({"mod_id": mid, "files": [seen_modids[mid], jp.name]})
            else:
                seen_modids[mid] = jp.name
        for dep in m["deps"]:
            reverse_deps.setdefault(dep["mod_id"], []).append({
                "from_file": jp.name,
                "range": dep["range"],
                "type": dep["type"],
            })
        if m["jarjar"]:
            jarjar_providers[jp.name] = m["jarjar"]

    if args.check_dups_only:
        print(json.dumps({
            "jar_count": len(jars),
            "unique_mod_ids": len(seen_modids),
            "duplicates": duplicates,
            "corrupt": corrupt,
        }, ensure_ascii=False, indent=2))
        return

    hashes = {sha1_file(jp): jp.name for jp in jars}
    mr_res = query_modrinth_updates(hashes, args.mc_version, args.loader)

    updates = []
    candidates = {}
    unresolved = []

    for h, cur_fn in hashes.items():
        v = mr_res.get(h)
        if not v:
            unresolved.append(cur_fn)
            continue
        vtype = v.get("version_type", "release")
        if args.channel == "release" and vtype != "release":
            continue
        if args.channel == "beta" and vtype == "alpha":
            continue
        primary = next((f for f in v["files"] if f.get("primary")), v["files"][0])
        new_h = primary["hashes"]["sha1"]
        if new_h == h:
            continue

        mid = file_modid.get(cur_fn)
        rdeps = reverse_deps.get(mid, []) if mid else []
        bounded = [r for r in rdeps if r["range"] not in ("*", "[0,)") and not r["range"].endswith(",)") and not r["range"].endswith(", )")]
        tier, reasons = classify_risk(cur_fn, v["version_number"], vtype, v.get("changelog") or "", bounded)

        key = re.sub(r"[^a-z0-9_]+", "_", (mid or Path(cur_fn).stem).lower()).strip("_")
        entry = {
            "key": key,
            "mod_id": mid,
            "old_file": cur_fn,
            "new_file": primary["filename"],
            "new_version": v["version_number"],
            "channel": vtype,
            "risk": tier,
            "risk_reasons": reasons,
            "project_id": v["project_id"],
            "version_id": v["id"],
            "url": primary["url"],
            "size": primary["size"],
            "sha1": new_h,
            "dependencies": v.get("dependencies", []),
        }
        updates.append(entry)
        candidates[key] = {
            "old": cur_fn,
            "new": primary["filename"],
            "url": primary["url"],
            "size": primary["size"],
            "sha1": new_h,
            "version": v["version_number"],
        }

    report = {
        "jar_count": len(jars),
        "unique_mod_ids": len(seen_modids),
        "duplicates": duplicates,
        "corrupt": corrupt,
        "update_count": len(updates),
        "safe_count": sum(1 for u in updates if u["risk"] == "safe"),
        "risky_count": sum(1 for u in updates if u["risk"] == "risky"),
        "updates": sorted(updates, key=lambda x: (0 if x["risk"] == "safe" else 1, x["old_file"].lower())),
        "unresolved_on_modrinth": sorted(unresolved),
    }

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.candidates_out:
        Path(args.candidates_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.candidates_out).write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
