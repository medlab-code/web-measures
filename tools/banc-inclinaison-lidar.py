#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Banc chiffré d'unification des 3 méthodes LiDAR HD d'inclinaison (étape 1).

Compare sur un échantillon multi-séquences de photos réelles (vérité terrain : verticales
autotilt.estimate non fragiles) :
- 4 grilles LiDAR HD : G15 (3 × 1,6 m, 15 pts), G5x16 (5 × 1,6 m, 15 pts),
  G25 (5 × 3 m, 25 pts), G55 (5 × 3 m, 55 pts) ;
- la part du dévers ROLL_SHARE (1.0 vs 0.7) et la régression empirique roll_v ~ a * devers + b ;
- l'estimateur d'offset (moyenne, médiane, moyenne tronquée 2σ) en leave-one-out par séquence ;
- l'impact du filtre core/relief.py.
"""

import argparse
import io
import json
import math
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

from core import autotilt, calibration, host, metadata, precision, relief

API = "https://panoramax.ign.fr/api"
G5x16 = [(a, c) for a in (-2.5, -1.25, 0.0, 1.25, 2.5) for c in (-0.8, 0.0, 0.8)]
G25 = [(a, c) for a in (-2.5, -1.25, 0.0, 1.25, 2.5) for c in (-1.5, -0.75, 0.0, 0.75, 1.5)]
G55 = [(a * 0.5, c) for a in range(-5, 6) for c in (-1.5, -0.8, 0.0, 0.8, 1.5)]
GRIDS = {"G15": calibration.LIDAR_GRID, "G5x16": G5x16, "G25": G25, "G55": G55}
MIN_GAP_GEOPF = 0.28  # s entre deux requêtes Géoplateforme (< 5 req/s)
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _decode_band(data, width, elev_min, elev_max):
    """Décodage Pillow/NumPy de la bande centrale (identique à py/web_worker.py)."""
    try:
        img = Image.open(io.BytesIO(data))
        w, h = img.size
        if w > width:
            img.draft("L", (width, round(width * h / w)))
    except Exception:  # noqa: BLE001
        return None
    full_w, full_h = img.size
    if full_w < 2 * full_h - 2:
        return None
    w = min(width, full_w)
    h = round(w * full_h / full_w)
    img = img.convert("L")
    if img.size != (w, h):
        img = img.resize((w, h), Image.Resampling.BILINEAR)
    row0, row1 = int((90 - elev_max) / 180 * h), int((90 - elev_min) / 180 * h)
    band = np.asarray(img.crop((0, row0, w, row1)), dtype=np.float32)
    return band, row0, h, w


def load_mire_entries():
    """Lit {id, type, sequence, date, vehicule} depuis tests/mire-calage.js."""
    text = (ROOT / "tests" / "mire-calage.js").read_text(encoding="utf-8")
    pat = re.compile(
        r'\{\s*id:\s*"([^"]+)",\s*type:\s*"([^"]+)",\s*sequence:\s*"([^"]+)",'
        r'\s*date:\s*"([^"]+)",\s*vehicule:\s*"([^"]+)"'
    )
    return [
        {"id": m[1], "type": m[2], "sequence": m[3], "date": m[4], "vehicule": m[5]}
        for m in pat.finditer(text)
    ]


def load_sequence_ids():
    """Extrait toutes les séquences candidates de tests/mire-calage.js + inclinaison-terrain.html."""
    text = (ROOT / "tests" / "mire-calage.js").read_text(encoding="utf-8")
    seqs = []
    seen = set()
    for line in text.splitlines():
        if line.startswith("//") and ("Captur" in line or "Clio" in line or line.startswith("//     ")):
            for u in UUID_RE.findall(line):
                if u not in seen:
                    seen.add(u)
                    seqs.append(u)
    for m in re.finditer(r'sequence:\s*"([^"]+)"', text):
        if m[1] not in seen:
            seen.add(m[1])
            seqs.append(m[1])
    extra = "7633c2aa-31fd-4caf-b51d-922f18132920"
    if extra not in seen:
        seqs.append(extra)
    return seqs


def fetch_bytes(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "web-measures-banc/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class GeoRateLimiter:
    def __init__(self, gap=MIN_GAP_GEOPF):
        self.gap = gap
        self.last = 0.0

    def get_json(self, url):
        for attempt in range(4):
            wait = self.gap - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            try:
                return json.loads(fetch_bytes(url, timeout=20).decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        return None


def load_cache(path):
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("seq_items", {})
        return data
    return {"items": {}, "verticals": {}, "lidar": {}, "seq_items": {}}


def save_cache(path, cache):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def fetch_item(seq, pid, cache, cache_path):
    if pid not in cache["items"]:
        url = f"{API}/collections/{seq}/items/{pid}"
        cache["items"][pid] = json.loads(fetch_bytes(url).decode("utf-8"))
        save_cache(cache_path, cache)
    return cache["items"][pid]


def compute_verticals(item, cache, cache_path):
    pid = item["id"]
    if pid in cache["verticals"]:
        return cache["verticals"][pid]
    heading = metadata.item_heading(item)
    href = ((item.get("assets") or {}).get("hd") or {}).get("href")
    if heading is None or not href:
        cache["verticals"][pid] = None
    else:
        data = fetch_bytes(href, timeout=60)
        est = autotilt.estimate(data, heading)
        if est:
            f, r = calibration.tilt_components(est["up"], heading)
            cache["verticals"][pid] = {
                "pitch": f, "roll": r, "sigma": est["sigma"],
                "fragile": bool(est.get("fragile")), "reason": est.get("fragile_reason"),
                "edges": est.get("edges"), "count": est.get("count"),
            }
        else:
            cache["verticals"][pid] = None
    save_cache(cache_path, cache)
    return cache["verticals"][pid]


def sample_sequences(seq_ids, cache, cache_path, per_seq=18, target_ok=10):
    """Échantillonne des photos régulièrement espacées sur chaque séquence."""
    host.decode_band = _decode_band
    entries = []
    seen = set()
    for sidx, seq in enumerate(seq_ids, 1):
        if seq not in cache["seq_items"]:
            url = f"{API}/collections/{seq}/items?limit=100"
            try:
                feats = json.loads(fetch_bytes(url).decode("utf-8")).get("features") or []
            except Exception as exc:  # noqa: BLE001
                print(f"[seq {sidx}/{len(seq_ids)}] {seq[:8]} erreur: {exc}", flush=True)
                continue
            cache["seq_items"][seq] = feats
            save_cache(cache_path, cache)
        feats = cache["seq_items"][seq]
        if not feats:
            continue
        stride = max(4, len(feats) // max(per_seq, 1))
        picked = feats[::stride][:per_seq]
        ok_count = 0
        for item in picked:
            pid = item["id"]
            if pid not in cache["items"]:
                cache["items"][pid] = item
            vert = compute_verticals(item, cache, cache_path)
            if vert and not vert["fragile"]:
                ok_count += 1
                if pid not in seen:
                    seen.add(pid)
                    entries.append({"id": pid, "sequence": seq, "vehicule": seq[:8]})
            if ok_count >= target_ok:
                break
        print(f"[seq {sidx}/{len(seq_ids)}] {seq[:8]} items={len(feats)} ok={ok_count}", flush=True)
    return entries


def collect_sample(entries, cache, cache_path):
    """Complète les altitudes LiDAR HD (y compris G5x16 si absent du cache) pour les photos non fragiles."""
    host.decode_band = _decode_band
    geo = GeoRateLimiter()
    samples = []
    for ent in entries:
        pid, seq = ent["id"], ent["sequence"]
        item = fetch_item(seq, pid, cache, cache_path)
        lon, lat = (float(v) for v in item["geometry"]["coordinates"][:2])
        heading = metadata.item_heading(item)
        if heading is None:
            continue
        vert = compute_verticals(item, cache, cache_path)
        if not vert or vert["fragile"]:
            continue

        rec = cache["lidar"].get(pid) or {}
        updated = False
        for name, grid in GRIDS.items():
            if name not in rec:
                pts = calibration.lidar_points(lon, lat, heading, grid)
                rec[name] = precision._ground(geo.get_json(precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
                updated = True
        if "relief_z" not in rec:
            r_pts = relief.zone_points(lon, lat, heading)
            rec["relief_z"] = precision._ground(geo.get_json(precision.lidar_url(r_pts, precision.LIDAR_RESOURCE)))
            updated = True
        if updated:
            cache["lidar"][pid] = rec
            save_cache(cache_path, cache)

        slopes = {}
        for name, grid in GRIDS.items():
            z = rec.get(name)
            slopes[name] = calibration.lidar_slopes(z, grid) if z and None not in z else None
        rz = rec.get("relief_z")
        diag = relief.diagnose(heading, rz) if rz and len(rz) == len(relief.zone_offsets(heading)) else None
        samples.append({
            **ent, "lon": lon, "lat": lat, "heading": heading,
            "vert": vert, "slopes": slopes, "relief": diag,
        })
    return samples


def linreg(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 1e-12:
        return None
    a = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    b = my - a * mx
    return a, b


def centered_reg(subset, grid_name):
    """Régression centrée par séquence (élimine l'offset de monture propre à chaque séquence)."""
    by_seq = {}
    for s in subset:
        by_seq.setdefault(s["sequence"], []).append(s)
    dx, dy = [], []
    for grp in by_seq.values():
        if len(grp) < 2:
            continue
        mx = sum(s["slopes"][grid_name][1] for s in grp) / len(grp)
        my = sum(s["vert"]["roll"] for s in grp) / len(grp)
        for s in grp:
            dx.append(s["slopes"][grid_name][1] - mx)
            dy.append(s["vert"]["roll"] - my)
    return linreg(dx, dy)


def _trim2s(vals):
    if len(vals) < 4:
        return sum(vals) / len(vals)
    med = statistics.median(vals)
    sd = statistics.pstdev(vals)
    if sd <= 1e-9:
        return med
    kept = [v for v in vals if abs(v - med) <= 2.0 * sd]
    return sum(kept) / len(kept) if kept else med


def loo_eval(group, grid_name, roll_share, estimator):
    """Validation croisée leave-one-out sur un groupe de photos valides."""
    ep, er = [], []
    for i, test in enumerate(group):
        train = [g for j, g in enumerate(group) if j != i]
        if len(train) < 2:
            continue
        dp = [t["vert"]["pitch"] - t["slopes"][grid_name][0] for t in train]
        dr = [
            t["vert"]["roll"] - math.degrees(math.atan(roll_share * math.tan(math.radians(t["slopes"][grid_name][1]))))
            for t in train
        ]
        if estimator == "median":
            off_p, off_r = statistics.median(dp), statistics.median(dr)
        elif estimator == "trim2s":
            off_p, off_r = _trim2s(dp), _trim2s(dr)
        else:
            off_p, off_r = sum(dp) / len(dp), sum(dr) / len(dr)
        pred_p = test["slopes"][grid_name][0] + off_p
        pred_r = math.degrees(math.atan(roll_share * math.tan(math.radians(test["slopes"][grid_name][1])))) + off_r
        ep.append(abs(test["vert"]["pitch"] - pred_p))
        er.append(abs(test["vert"]["roll"] - pred_r))
    return ep, er


def stats_summary(vals):
    if not vals:
        return "n=0"
    s = sorted(vals)
    p90 = s[min(len(s) - 1, math.floor(0.9 * len(s)))]
    rms = math.sqrt(sum(v * v for v in s) / len(s))
    return f"med={statistics.median(s):.2f}° p90={p90:.2f}° max={s[-1]:.2f}° rms={rms:.2f}°"


def print_report(samples):
    usable = [s for s in samples if all(s["slopes"][g] is not None for g in GRIDS)]
    clean = [s for s in usable if s["relief"] and not s["relief"]["reasons"]]
    by_seq = {}
    for s in usable:
        by_seq.setdefault(s["sequence"], []).append(s)

    print("\n=== RÉSUMÉ ÉCHANTILLON MULTI-SÉQUENCES ===")
    print(f"Photos non fragiles + LiDAR HD complet : {len(usable)} sur {len(by_seq)} séquences distinctes")
    print(f"Dont relief sain (core/relief.py) : {len(clean)}")
    if usable:
        dev = [s["slopes"]["G25"][1] for s in usable]
        print(f"Plage dévers (G25) : min={min(dev):+.2f}° max={max(dev):+.2f}° stdev={statistics.pstdev(dev):.2f}°")

    print("\n=== DÉTAIL PAR SÉQUENCE ===")
    for seq, grp in sorted(by_seq.items(), key=lambda kv: -len(kv[1])):
        dev = [s["slopes"]["G25"][1] for s in grp]
        reg = linreg(dev, [s["vert"]["roll"] for s in grp]) if len(grp) >= 4 else None
        atxt = f"a={reg[0]:.2f}" if reg else "a=-"
        print(f"  {seq[:8]} : n={len(grp):2d}  dévers=[{min(dev):+.2f}°, {max(dev):+.2f}°]  {atxt}")

    for label, subset in (("Tous LiDAR+vert", usable), ("Relief sain seul", clean)):
        print(f"\n=== RÉGRESSION roll_verticales vs devers_LiDAR ({label}, n={len(subset)}) ===")
        for g in ("G15", "G5x16", "G25", "G55"):
            xs = [s["slopes"][g][1] for s in subset]
            ys = [s["vert"]["roll"] for s in subset]
            reg = linreg(xs, ys)
            creg = centered_reg(subset, g)
            gtxt = f"global a={reg[0]:.3f} b={reg[1]:+.3f}°" if reg else "global n/a"
            ctxt = f"centrée_seq a={creg[0]:.3f}" if creg else "centrée_seq n/a"
            print(f"  {g:5s}: {gtxt} | {ctxt}")

    for label, subset in (("Tous LiDAR+vert", usable), ("Relief sain seul", clean)):
        seq_map = {}
        for s in subset:
            seq_map.setdefault(s["sequence"], []).append(s)
        groups = [g for g in seq_map.values() if len(g) >= 4]
        n_eval = sum(len(g) for g in groups)
        print(f"\n=== LEAVE-ONE-OUT PAR SÉQUENCE >= 4 ({label}, {len(groups)} séquences, {n_eval} photos) ===")
        for gname in ("G15", "G5x16", "G25", "G55"):
            for share in (1.0, 0.7):
                for est in ("mean", "median", "trim2s"):
                    all_p, all_r = [], []
                    for grp in groups:
                        ep, er = loo_eval(grp, gname, share, est)
                        all_p.extend(ep)
                        all_r.extend(er)
                    print(f"  {gname:5s} share={share:.1f} {est:6s} | pitch: {stats_summary(all_p)} | roll: {stats_summary(all_r)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--per-seq", type=int, default=18, help="Photos max échantillonnées par séquence")
    ap.add_argument("--target-ok", type=int, default=10, help="Photos non fragiles visées par séquence")
    ap.add_argument("--cache", type=Path, default=Path("/tmp/banc-inclinaison-lidar-cache.json"))
    args = ap.parse_args()
    cache = load_cache(args.cache)
    seq_ids = load_sequence_ids()
    entries = sample_sequences(seq_ids, cache, args.cache, per_seq=args.per_seq, target_ok=args.target_ok)
    samples = collect_sample(entries, cache, args.cache)
    print_report(samples)


if __name__ == "__main__":
    main()
