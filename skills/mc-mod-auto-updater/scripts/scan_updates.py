#!/usr/bin/env python3
"""Scan a Minecraft mods/ folder for Modrinth & CurseForge updates, duplicate mod IDs,
reverse dependency version bounds, and Jar-in-Jar embedded libraries.

CurseForge scanning automatically activates when CURSEFORGE_API_KEY is set in the
local environment (or passed via --cf-api-key). API keys are never logged or written
to output files.
"""

import argparse
import hashlib
import json
import os
import re
import struct
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

CF_LOADER_TYPE = {
    "forge": 1,
    "fabric": 4,
    "quilt": 5,
    "neoforge": 6,
}

CF_RELEASE_TYPE = {
    1: "release",
    2: "beta",
    3: "alpha",
}


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fp:
        while chunk := fp.read(65536):
            h.update(chunk)
    return h.hexdigest()


def curseforge_murmur2(path: Path) -> int:
    """Compute CurseForge's MurmurHash2 (seed=1, 32-bit) ignoring whitespace bytes (9, 10, 13, 32)."""
    raw = path.read_bytes()
    data = bytes(b for b in raw if b not in (9, 10, 13, 32))
    length = len(data)
    m = 0x5BD1E995
    h = (1 ^ length) & 0xFFFFFFFF

    nblocks = length // 4
    for i in range(nblocks):
        k = struct.unpack_from("<I", data, i * 4)[0]
        k = (k * m) & 0xFFFFFFFF
        k ^= (k >> 24)
        k = (k * m) & 0xFFFFFFFF
        h = (h * m) & 0xFFFFFFFF
        h ^= k

    rem = length & 3
    tail_idx = nblocks * 4
    if rem == 3:
        h ^= data[tail_idx + 2] << 16
    if rem >= 2:
        h ^= data[tail_idx + 1] << 8
    if rem >= 1:
        h ^= data[tail_idx]
        h = (h * m) & 0xFFFFFFFF

    h ^= (h >> 13)
    h = (h * m) & 0xFFFFFFFF
    h ^= (h >> 15)
    return h & 0xFFFFFFFF


def parse_mod_metadata(jar_path: Path) -> dict:
    meta = {
        "mod_id": None,
        "display_name": None,
        "version": None,
        "display_url": None,
        "deps": [],
        "jarjar": [],
    }
    try:
        with zipfile.ZipFile(jar_path) as z:
            names = z.namelist()
            meta["jarjar"] = [n for n in names if n.startswith("META-INF/jarjar/") and n.endswith(".jar")]

            # NeoForge / Forge TOML
            for toml_name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                if toml_name in names:
                    txt = z.read(toml_name).decode("utf-8", errors="replace")
                    mod_sec = re.split(r"\[\[dependencies\.", txt)[0]
                    m_id = re.search(r'\[\[mods\]\].*?modId\s*=\s*"([^"]+)"', mod_sec, re.S)
                    m_name = re.search(r'displayName\s*=\s*"([^"]+)"', mod_sec)
                    m_ver = re.search(r'version\s*=\s*"([^"]+)"', mod_sec)
                    m_url = re.search(r'displayURL\s*=\s*"([^"]+)"', mod_sec)
                    if m_id:
                        meta["mod_id"] = m_id.group(1)
                    if m_name:
                        meta["display_name"] = m_name.group(1)
                    if m_ver:
                        meta["version"] = m_ver.group(1)
                    if m_url:
                        meta["display_url"] = m_url.group(1)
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
                meta["display_name"] = d.get("name")
                meta["version"] = d.get("version")
                contact = d.get("contact") or {}
                meta["display_url"] = contact.get("homepage") or contact.get("sources")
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


def cf_cdn_url(file_id: int, file_name: str) -> str:
    return f"https://edge.forgecdn.net/files/{file_id // 1000}/{file_id % 1000}/{urllib.parse.quote(file_name)}"


def query_curseforge_updates(
    fp_map: dict[int, str],
    mc_version: str,
    loader: str,
    channel: str,
    api_key: str,
) -> tuple[list[dict], set[str], str | None]:
    """Match jars via CurseForge fingerprint API and query latest compatible files."""
    if not fp_map:
        return [], set(), None

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-api-key": api_key,
        "User-Agent": "MCModAutoUpdater/1.0",
    }
    try:
        payload = json.dumps({"fingerprints": list(fp_map.keys())}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.curseforge.com/v1/fingerprints/432",
            data=payload,
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8")).get("data") or {}
    except Exception as e:
        return [], set(), f"CurseForge fingerprint lookup failed: {e}"

    loader_id = CF_LOADER_TYPE.get(loader.lower())
    matched_files: set[str] = set()
    cf_updates: list[dict] = []

    for match in data.get("exactMatches") or []:
        cur_file = match.get("file") or {}
        cur_fp = cur_file.get("fileFingerprint")
        cur_fn = fp_map.get(cur_fp)
        if not cur_fn:
            continue
        matched_files.add(cur_fn)

        mod_id_cf = match.get("id")
        cur_file_id = cur_file.get("id")
        if not mod_id_cf:
            continue

        q = {"gameVersion": mc_version, "pageSize": 20}
        if loader_id:
            q["modLoaderType"] = loader_id
        url = f"https://api.curseforge.com/v1/mods/{mod_id_cf}/files?{urllib.parse.urlencode(q)}"
        try:
            freq = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(freq, timeout=20) as fresp:
                files = json.loads(fresp.read().decode("utf-8")).get("data") or []
        except Exception:
            continue

        # Pick newest allowed file
        best = None
        for f in files:
            vtype = CF_RELEASE_TYPE.get(f.get("releaseType"), "release")
            if channel == "release" and vtype != "release":
                continue
            if channel == "beta" and vtype == "alpha":
                continue
            if best is None or (f.get("fileDate", "") > best.get("fileDate", "")):
                best = f

        if not best or best.get("id") == cur_file_id:
            continue
        if best.get("fileFingerprint") == cur_fp:
            continue

        new_fn = best.get("fileName") or ""
        dl_url = best.get("downloadUrl") or cf_cdn_url(best["id"], new_fn)
        sha1 = next((h["value"] for h in (best.get("hashes") or []) if h.get("algo") == 1), None)
        vtype = CF_RELEASE_TYPE.get(best.get("releaseType"), "release")
        cf_updates.append({
            "source": "curseforge",
            "old_file": cur_fn,
            "new_file": new_fn,
            "new_version": best.get("displayName") or new_fn,
            "channel": vtype,
            "project_id": str(mod_id_cf),
            "version_id": str(best["id"]),
            "url": dl_url,
            "size": best.get("fileLength"),
            "sha1": sha1,
            "dependencies": best.get("dependencies") or [],
        })

    return cf_updates, matched_files, None


def main():
    ap = argparse.ArgumentParser(description="Scan Minecraft mods for duplicates, dependency bounds, and Modrinth/CurseForge updates.")
    ap.add_argument("--mods-dir", required=True, help="Path to instance mods/ folder")
    ap.add_argument("--mc-version", default="1.21.1", help="Minecraft version (e.g., 1.21.1)")
    ap.add_argument("--loader", default="neoforge", help="Mod loader (neoforge, forge, fabric, quilt)")
    ap.add_argument("--channel", choices=["release", "beta", "all"], default="all", help="Allowed release channels")
    ap.add_argument("--cf-api-key", default="", help="Optional CurseForge API key (defaults to env CURSEFORGE_API_KEY)")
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
    file_meta: dict[str, dict] = {}

    for jp in jars:
        m = parse_mod_metadata(jp)
        file_meta[jp.name] = m
        if "error" in m:
            corrupt.append({"file": jp.name, "error": m["error"]})
            continue
        mid = m["mod_id"]
        if mid:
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

    if args.check_dups_only:
        print(json.dumps({
            "jar_count": len(jars),
            "unique_mod_ids": len(seen_modids),
            "duplicates": duplicates,
            "corrupt": corrupt,
        }, ensure_ascii=False, indent=2))
        return

    # 1. Modrinth bulk SHA-1 scan
    hashes = {sha1_file(jp): jp.name for jp in jars}
    mr_res = query_modrinth_updates(hashes, args.mc_version, args.loader)

    updates = []
    candidates = {}
    unresolved_mr: list[Path] = []

    def add_update(src: str, cur_fn: str, new_fn: str, new_ver: str, vtype: str, changelog: str,
                   project_id: str, version_id: str, dl_url: str, size: int | None, sha1: str | None, deps: list):
        mid = (file_meta.get(cur_fn) or {}).get("mod_id")
        rdeps = reverse_deps.get(mid, []) if mid else []
        bounded = [
            r for r in rdeps
            if r["range"] not in ("*", "[0,)") and not r["range"].endswith(",)") and not r["range"].endswith(", )")
        ]
        tier, reasons = classify_risk(cur_fn, new_ver, vtype, changelog, bounded)
        key = re.sub(r"[^a-z0-9_]+", "_", (mid or Path(cur_fn).stem).lower()).strip("_")
        updates.append({
            "key": key,
            "source": src,
            "mod_id": mid,
            "old_file": cur_fn,
            "new_file": new_fn,
            "new_version": new_ver,
            "channel": vtype,
            "risk": tier,
            "risk_reasons": reasons,
            "project_id": project_id,
            "version_id": version_id,
            "url": dl_url,
            "size": size,
            "sha1": sha1,
            "dependencies": deps,
        })
        candidates[key] = {
            "source": src,
            "old": cur_fn,
            "new": new_fn,
            "url": dl_url,
            "size": size,
            "sha1": sha1,
            "version": new_ver,
        }

    for h, cur_fn in hashes.items():
        v = mr_res.get(h)
        if not v:
            unresolved_mr.append(mods_dir / cur_fn)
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
        add_update(
            src="modrinth",
            cur_fn=cur_fn,
            new_fn=primary["filename"],
            new_ver=v["version_number"],
            vtype=vtype,
            changelog=v.get("changelog") or "",
            project_id=v["project_id"],
            version_id=v["id"],
            dl_url=primary["url"],
            size=primary["size"],
            sha1=new_h,
            deps=v.get("dependencies", []),
        )

    # 2. CurseForge fingerprint scan (automatic if local CURSEFORGE_API_KEY is present)
    cf_api_key = (args.cf_api_key or os.environ.get("CURSEFORGE_API_KEY") or "").strip()
    cf_configured = bool(cf_api_key)
    cf_error = None
    cf_matched_files: set[str] = set()

    fp_by_file = {jp.name: curseforge_murmur2(jp) for jp in unresolved_mr}
    if cf_configured and unresolved_mr:
        fp_map = {fp: fn for fn, fp in fp_by_file.items()}
        cf_raw_updates, cf_matched_files, cf_error = query_curseforge_updates(
            fp_map, args.mc_version, args.loader, args.channel, cf_api_key
        )
        for u in cf_raw_updates:
            add_update(
                src="curseforge",
                cur_fn=u["old_file"],
                new_fn=u["new_file"],
                new_ver=u["new_version"],
                vtype=u["channel"],
                changelog="",
                project_id=u["project_id"],
                version_id=u["version_id"],
                dl_url=u["url"],
                size=u["size"],
                sha1=u["sha1"],
                deps=u["dependencies"],
            )

    # Build rich unresolved list so agents can look up CurseForge/custom mods without unpacking jars
    unresolved_details = []
    for jp in sorted(unresolved_mr, key=lambda p: p.name.lower()):
        if jp.name in cf_matched_files:
            continue
        m = file_meta.get(jp.name) or {}
        unresolved_details.append({
            "file": jp.name,
            "mod_id": m.get("mod_id"),
            "display_name": m.get("display_name"),
            "current_version": m.get("version"),
            "display_url": m.get("display_url"),
            "curseforge_fingerprint": fp_by_file.get(jp.name),
        })

    report = {
        "jar_count": len(jars),
        "unique_mod_ids": len(seen_modids),
        "duplicates": duplicates,
        "corrupt": corrupt,
        "curseforge_api_configured": cf_configured,
        "curseforge_error": cf_error,
        "update_count": len(updates),
        "safe_count": sum(1 for u in updates if u["risk"] == "safe"),
        "risky_count": sum(1 for u in updates if u["risk"] == "risky"),
        "updates": sorted(updates, key=lambda x: (0 if x["risk"] == "safe" else 1, x["old_file"].lower())),
        "unresolved_mods": unresolved_details,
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
