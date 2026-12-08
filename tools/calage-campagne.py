#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Outil CLI de calage par campagne (ticket #77) : découpe en journées, mesures et propositions de profils.

Calcule par journée pour un producteur Panoramax (CD21 par défaut) :
1. tangage et roulis de la caméra par rapport à la route (verticales non fragiles ``autotilt.estimate``
   comparées au MNT LiDAR HD ``G5x16`` avec ``ROLL_SHARE = 0,7`` et filtre ``core/relief.py``) ;
2. hauteur de caméra par parallaxe entre photos voisines reprojetées sur le plan incliné LiDAR HD avec
   l'inclinaison vraie connue ;
3. signature visuelle du véhicule dans le bas des panoramas SD (couleur carrosserie, contour, asymétrie) ;
4. contrôle indicatif ``RTK − sol LiDAR HD`` (simple témoin comparatif, sujet à dérive RTK, voir #88).

Limites assumées : aucune valeur n'est inventée. Une grandeur sans mesure dans un segment (hauteur, roulis, tangage) reprend
la valeur et l'incertitude de la fiche existante qui couvre le segment, ou, sans fiche, une valeur par défaut à incertitude
large (hauteur 1,95 ± 0,10 m, roulis 0 ± 1,5°) ou un tangage inconnu ; la fiche le dit dans `method`, liste les grandeurs
dans `unmeasured` et l'outil avertit sur stderr. Les paires de parallaxe sans verticales mesurées utilisent les pentes LiDAR HD
sous la photo et le tangage et le roulis du profil existant (`expected_up`), jamais caméra de niveau ni sol plat ; sans pente,
la paire est écartée. Le nom de contour proposé est une clé de VEHICLE_OUTLINES (src/dessus-terrain.js) ; si deux véhicules
partagent le contour (Captur bleu ou bicolore), il est laissé à l'auteur. Par défaut, toutes les séquences de chaque journée
sont analysées (`--max-seqs 0`), avec la pagination des photos ; le cache d'une journée garde les réglages qui changent le résultat.

Puis détecte les ruptures (hauteur, tangage, roulis, couleur, contour) et génère des propositions de
fiches ``donnees/profils-campagnes.json`` validées par ``web_profils.check_profiles``.

Exemples d'utilisation (CD21) :
    python3 tools/calage-campagne.py --check
    python3 tools/calage-campagne.py --only-missing --propose -
    python3 tools/calage-campagne.py --days 2025-05-23 2025-07-01 --propose /tmp/propositions.json
    python3 tools/calage-campagne.py --days 2025-05-23 2025-07-01 --no-fetch

Généralisation hors CD21 :
- Producteur et instance Panoramax : passer ``--producer <UUID>`` et ``--api <URL_API_STAC>``.
  L'UUID d'un producteur figure dans le champ ``providers[].id`` de n'importe quelle fiche STAC ou dans
  l'URL ``{api}/users/{uuid}/collection``.
- Bande carrosserie (``--car-elev-min`` / ``--car-elev-max``) : par défaut ``-45°`` à ``-28°`` (bande
  entre le logo nadir du CD21 à ``-48°`` et l'horizon). Adapter selon le masque/logo nadir du véhicule.
- MNT et géoïde : les calculs terrain utilisent l'API altimétrique IGN (``ign_lidar_hd_mnt_mono_wld``)
  et la grille ``donnees/fr_ign_RAF20.tif`` (France métropolitaine uniquement). Hors France ou sans LiDAR HD,
  ``--no-lidar`` ou l'ajout d'un autre fournisseur altimétrique serait nécessaire.
- Part du dévers en roulis (``--roll-share``) : ``0,7`` par défaut pour caméra solidaire du véhicule (imajbox).
  Pour une caméra stabilisée à l'horizontale ou un autre montage, vérifier la pente empirique sur les données
  (``tools/banc-inclinaison-lidar.py``) et ajuster ``roll_share``.
- Hypothèse « 1 véhicule / 1 montage par journée » : si un producteur publie plusieurs véhicules le
  même jour sous un même UUID, l'outil compare les signatures visuelles **par séquence Panoramax**
  (`collection`), sépare les séquences incompatibles et propose alors des fiches discriminées
  par le champ `"sequences"` (qui prime sur les dates dans `py/web_profils.py`, voir `--by-sequence`
  ou les alertes multi-véhicules). Le contour seul ne sépare PAS la Clio du Captur (0,6° d'écart
  médian entre les références) : il ne sert qu'à contrôler la plausibilité (`!` au-delà de 1,5° de
  toute référence). Les vrais discriminants sont la **chrominance** du capot et du toit arrière
  (insensible à l'ombre et au soleil) et la hauteur par parallaxe. Un groupe peu étayé (moins de
  2 séquences et de 12 images SD) est rattaché au groupe majoritaire pour éviter de fragmenter
  une journée mono-véhicule.
"""

import argparse
import datetime as dt
import io
import json
import math
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

import geoid
import web_profils
from core import autotilt, calibration, host, metadata, precision, relief, triangulation

DEFAULT_API = "https://panoramax.ign.fr/api"
DEFAULT_CACHE = ROOT / ".cache" / "calage-campagne"
ELEVATION_URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
MIN_GAP_GEOPF = 0.30  # s entre deux requêtes Géoplateforme (< 5 req/s)

# Seuils par défaut de détection de rupture entre deux journées consécutives
BREAK_HEIGHT_M = 0.08
BREAK_PITCH_DEG = 0.45
BREAK_ROLL_DEG = 0.60
BREAK_CHROMA = 0.06  # distance de chrominance (r/s, g/s, b/s) : insensible à l'ombre et au soleil
BREAK_OUTLINE_DEG = 1.8
OUTLINE_WARN_DEG = 1.5
OUTLINE_BAND, OUTLINE_BAND_UP, OUTLINE_FLOOR = 6.0, 2.5, -47.0  # comme readOutline (src/dessus.js)
MIN_SIG_PHOTOS = 6  # images SD au moins pour comparer deux contours
MIN_GROUP_SEQS, MIN_GROUP_PHOTOS = 2, 12  # journée multi-véhicules : groupes assez étayés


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


class GeoRateLimiter:
    """Limiteur de débit pour les requêtes vers Géoplateforme."""

    def __init__(self, gap=MIN_GAP_GEOPF):
        self.gap = gap
        self.last = 0.0

    def wait(self):
        delay = self.gap - (time.monotonic() - self.last)
        if delay > 0:
            time.sleep(delay)
        self.last = time.monotonic()

    def get_json(self, url):
        for attempt in range(4):
            self.wait()
            try:
                return _fetch_json(url, timeout=20)
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        return None

    def post_elevations(self, pts):
        out = []
        for k in range(0, len(pts), 250):
            chunk = pts[k:k + 250]
            self.wait()
            body = json.dumps({
                "lon": "|".join(f"{lon:.7f}" for lon, _ in chunk),
                "lat": "|".join(f"{lat:.7f}" for _, lat in chunk),
                "resource": precision.LIDAR_RESOURCE,
                "zonly": "true",
            }).encode("utf-8")
            res = _fetch_json(ELEVATION_URL, data=body, headers={"Content-Type": "application/json"}, timeout=25)
            zs = [float(v) if v is not None and float(v) > -1000 else None for v in res.get("elevations", [])]
            out.extend(zs)
        return out


def _fetch_bytes(url, timeout=30):
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "web-measures-calage/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception:
            if attempt == 3:
                raise
            time.sleep(0.8 * (attempt + 1))
    return b""


def _fetch_json(url, data=None, headers=None, timeout=30):
    for attempt in range(4):
        try:
            hdrs = {"User-Agent": "web-measures-calage/1.0", **(headers or {})}
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt == 3:
                raise
            time.sleep(0.8 * (attempt + 1))
    return {}


def list_producer_collections(producer, api=DEFAULT_API):
    """Liste toutes les collections d'un producteur Panoramax, groupées par date AAAA-MM-JJ."""
    url = f"{api.rstrip('/')}/users/{producer}/collection?limit=100"
    by_date = defaultdict(list)
    while url:
        data = _fetch_json(url)
        for link in data.get("links") or []:
            if link.get("rel") != "child":
                continue
            href = link.get("href", "")
            cid = link.get("id") or href.rstrip("/").split("/")[-1]
            dt_str = ((link.get("extent") or {}).get("temporal") or {}).get("interval", [[None]])[0][0]
            date = dt_str[:10] if dt_str else None
            if date:
                by_date[date].append({"id": cid, "date": date, "title": link.get("title")})
        url = next((lk["href"] for lk in (data.get("links") or []) if lk.get("rel") == "next"), None)
    return dict(sorted(by_date.items()))


def missing_days(dates, profiles, producer):
    """Dates de `dates` non couvertes par un profil `[first, end[` de `producer`."""
    periods = [(p["first"], p["end"]) for p in profiles if p["producer"] == producer]
    return sorted(d for d in dates if not any(first <= d < end for first, end in periods))


def missing_collections(by_date, profiles, producer):
    """Séquences `(date, id)` non couvertes par `web_profils.profile_of` (tient compte de `sequences` et des dates)."""
    out = []
    for date in sorted(by_date):
        for c in by_date[date]:
            item = {
                "collection": c["id"],
                "providers": [{"id": producer}],
                "properties": {"datetime": f"{date}T12:00:00Z"},
            }
            if web_profils.profile_of(item, profiles) is None:
                out.append({"date": date, "id": c["id"]})
    return out


_REF_OUTLINES_CACHE = None


def load_reference_outlines():
    """Lit OUTLINES (classes « 1.93 » et « 2.07 » : hauteur du véhicule) dans src/dessus-terrain.js et les sous-échantillonne
    à 32 secteurs. Les références gardent un nom de classe : le nom de contour d'une fiche (clé de VEHICLE_OUTLINES) se choisit
    ensuite par `outline_names_for`."""
    global _REF_OUTLINES_CACHE
    if _REF_OUTLINES_CACHE is not None:
        return _REF_OUTLINES_CACHE
    src = (ROOT / "src" / "dessus-terrain.js").read_text(encoding="utf-8")
    refs = {}
    for key in ("1.93", "2.07"):
        m = re.search(rf"{re.escape(key)}:\s*\[([^\]]+)\]", src)
        if m:
            vals = [float(v.strip()) for v in m.group(1).split(",") if v.strip()]
            if len(vals) >= 32:
                step = len(vals) / 32
                refs[key] = [round(vals[int(k * step)], 2) for k in range(32)]
    _REF_OUTLINES_CACHE = refs
    return refs


def load_vehicle_outlines(src=None):
    """Clés de VEHICLE_OUTLINES (src/dessus-terrain.js) -> classe de contour (« 1.93 », « 2.07 »), lues par expression régulière."""
    if src is None:
        src = (ROOT / "src" / "dessus-terrain.js").read_text(encoding="utf-8")
    block = re.search(r"VEHICLE_OUTLINES\s*=\s*\{([^}]*)\}", src)
    if not block:
        return {}
    return {name: cls for name, cls in re.findall(r'"([^"]+)"\s*:\s*OUTLINES\[([\d.]+)\]', block.group(1))}


def outline_names_for(cls, existing=None, vehicle_outlines=None):
    """(nom de contour, remarque) pour la classe de contour `cls` : la clé de VEHICLE_OUTLINES si elle est seule, sinon celle de la
    fiche existante si elle est de cette classe ; (None, remarque) si le choix revient à l'auteur ; (None, None) sans classe."""
    vo = load_vehicle_outlines() if vehicle_outlines is None else vehicle_outlines
    names = [n for n, c in vo.items() if c == cls]
    if not cls or not names:
        return None, None
    if len(names) == 1:
        return names[0], None
    current = (existing or {}).get("outline")
    if current in names:
        return current, None
    return None, f"contour {cls.replace('.', ',')} m : {' ou '.join(names)}, à choisir"


def match_outline(outline, refs=None):
    """Compare un contour (32 élévations) aux contours de référence et renvoie {name (classe « 1.93 » ou « 2.07 »), diff_deg, alert}."""
    refs = load_reference_outlines() if refs is None else refs
    if not outline or not refs:
        return None
    best_name, best_diff = None, math.inf
    for name, ref in refs.items():
        if len(ref) != len(outline):
            continue
        diff = float(statistics.median(abs(a - b) for a, b in zip(outline, ref)))
        if diff < best_diff:
            best_name, best_diff = name, diff
    if best_name is None:
        return None
    best_diff = round(best_diff, 2)
    return {"name": best_name, "diff_deg": best_diff, "alert": best_diff >= OUTLINE_WARN_DEG}


def _box_filter_2d(arr, radius):
    """Filtre moyenne glissante séparable 2D (pur NumPy, bords prolongés)."""
    k = 2 * radius + 1
    pad = np.pad(arr, ((radius, radius), (radius, radius)), mode="edge")
    cs = np.cumsum(pad, axis=0, dtype=np.float64)
    v = np.empty((pad.shape[0] - k + 1, pad.shape[1]), dtype=np.float64)
    v[0] = cs[k - 1]
    v[1:] = cs[k:] - cs[:-k]
    v /= k
    cs2 = np.cumsum(v, axis=1, dtype=np.float64)
    out = np.empty(arr.shape, dtype=np.float32)
    out[:, 0] = cs2[:, k - 1] / k
    out[:, 1:] = (cs2[:, k:] - cs2[:, :-k]) / k
    return out


def _rotation_matrix(up, offset_deg=0.0):
    """Matrice 3x3 envoyant un vecteur vrai (est, nord, haut) vers le repère photo (identique à src/dessus-terrain.js)."""
    o = math.radians(offset_deg)
    co, so = math.cos(o), math.sin(o)
    heading = np.array([[co, -so, 0.0], [so, co, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    ux, uy, uz = (float(v) for v in (up or (0.0, 0.0, 1.0)))
    s = math.hypot(ux, uy)
    if s < 1e-12:
        return heading
    kx, ky, c = uy / s, -ux / s, uz
    t = 1.0 - c
    tilt = np.array([
        [c + t * kx * kx, t * kx * ky, -s * ky],
        [t * kx * ky, c + t * ky * ky, s * kx],
        [s * ky, -s * kx, c],
    ], dtype=np.float64)
    return tilt @ heading


def _project_plane_to_pano(img_gray, E, N, z_sol, cx, cy, z_cam, heading_deg, up):
    """Reprojette le panorama équirectangulaire `img_gray` sur le maillage (E, N, z_sol)."""
    H_img, W_img = img_gray.shape
    vx = E - cx
    vy = N - cy
    vz = z_sol - z_cam
    norm = np.sqrt(vx * vx + vy * vy + vz * vz)
    norm = np.maximum(norm, 1e-9)
    m = _rotation_matrix(up)
    rx = (m[0, 0] * vx + m[0, 1] * vy + m[0, 2] * vz) / norm
    ry = (m[1, 0] * vx + m[1, 1] * vy + m[1, 2] * vz) / norm
    rz = np.clip((m[2, 0] * vx + m[2, 1] * vy + m[2, 2] * vz) / norm, -1.0, 1.0)
    az = np.degrees(np.arctan2(rx, ry))
    el = np.degrees(np.arcsin(rz))
    u_px = (((az - heading_deg) / 360.0 + 0.5) % 1.0) * W_img
    v_px = (0.5 - el / 180.0) * H_img
    ix = np.clip(np.round(u_px).astype(np.int32), 0, W_img - 1)
    iy = np.clip(np.round(v_px).astype(np.int32), 0, H_img - 1)
    return img_gray[iy, ix]


def parallax_on_plane(img1, h1, up1, img2, h2, up2, dE, dN, slopes_deg=(0.0, 0.0), init_height=1.95):
    """Mesure la hauteur de caméra (m) par parallaxe entre deux panoramas consécutifs sur plan incliné.

    `up1` / `up2` : verticales vraies (repère photo). `slopes_deg` : `(pente_long, devers)` du sol sous 1.
    Retourne `(height, ncc)` ou `None` si la base est hors [2, 12] m, la corrélation < 0,25 ou non convergée.
    """
    base = math.hypot(dE, dN)
    if base < 2.0 or base > 12.0:
        return None
    u = (dE / base, dN / base)
    S, reach = 512, 14.0
    M = 2.0 * reach / S
    xs = (np.arange(S) + 0.5) * M - reach
    E, N = np.meshgrid(xs, xs)

    rad1 = math.radians(h1)
    along = E * math.sin(rad1) + N * math.cos(rad1)
    across = E * math.cos(rad1) - N * math.sin(rad1)
    z_sol = along * math.tan(math.radians(slopes_deg[0])) + across * math.tan(math.radians(slopes_deg[1]))

    al2 = dE * math.sin(rad1) + dN * math.cos(rad1)
    ac2 = dE * math.cos(rad1) - dN * math.sin(rad1)
    z_sol2 = al2 * math.tan(math.radians(slopes_deg[0])) + ac2 * math.tan(math.radians(slopes_deg[1]))

    r1 = np.hypot(E, N)
    r2 = np.hypot(E - dE, N - dN)
    al_u = E * u[0] + N * u[1] - base / 2.0
    ac_u = np.abs(E * u[1] - N * u[0])
    keep = (r1 > 3.5) & (r2 > 3.5) & (r1 < 12.0) & (r2 < 12.0) & (ac_u < 6.0) & (np.abs(al_u) < 8.0)
    if not np.any(keep):
        return None

    height = float(init_height)
    max_q = round(1.5 / M)
    max_lat = 0.45
    settled = False
    ncc_best = 0.0

    for _ in range(5):
        p1 = _project_plane_to_pano(img1, E, N, z_sol, 0.0, 0.0, height, h1, up1)
        p2 = _project_plane_to_pano(img2, E, N, z_sol, dE, dN, z_sol2 + height, h2, up2 or up1)
        gA = (_box_filter_2d(p1, 1) - _box_filter_2d(p1, 8)) * keep
        gB = _box_filter_2d(p2, 1) - _box_filter_2d(p2, 8)
        aa = float(np.sum(gA * gA))
        if aa <= 1e-6:
            return None
        # Corrélation croisée 2D par FFT réelle
        fa = np.fft.rfft2(gA)
        fb = np.fft.rfft2(gB)
        corr = np.fft.irfft2(fb * np.conj(fa), s=(S, S))
        # Normalisation approchée sur fenêtre valide (on évalue la vraie NCC sur le voisinage du pic)
        best_c = -1e18
        best_qy = 0
        best_qx = 0
        for qy in range(-max_q, max_q + 1):
            for qx in range(-max_q, max_q + 1):
                if abs(qx * M * u[1] - qy * M * u[0]) > max_lat:
                    continue
                val = float(corr[qy % S, qx % S])
                if val > best_c:
                    best_c = val
                    best_qx, best_qy = qx, qy

        # Affinage NCC exact sur ±2 px autour du pic brut
        ky_idx, kx_idx = np.where(keep)
        vals_a = gA[ky_idx, kx_idx]
        scores = {}
        best_ncc = -1.0
        bx, by = best_qx, best_qy
        for qy in range(best_qy - 2, best_qy + 3):
            for qx in range(best_qx - 2, best_qx + 3):
                yy = ky_idx + qy
                xx = kx_idx + qx
                ok = (yy >= 0) & (yy < S) & (xx >= 0) & (xx < S)
                va = vals_a[ok]
                vb = gB[yy[ok], xx[ok]]
                denom = math.sqrt(float(np.sum(va * va)) * float(np.sum(vb * vb)))
                s = float(np.sum(va * vb)) / denom if denom > 0 else 0.0
                scores[(qx, qy)] = s
                if s > best_ncc:
                    best_ncc = s
                    bx, by = qx, qy

        def _quad_sub(l, c, r):
            d = l - 2.0 * c + r
            return 0.0 if abs(d) < 1e-12 else max(-0.5, min(0.5, (l - r) / (2.0 * d)))

        sx = bx + _quad_sub(scores.get((bx - 1, by), best_ncc), best_ncc, scores.get((bx + 1, by), best_ncc))
        sy = by + _quad_sub(scores.get((bx, by - 1), best_ncc), best_ncc, scores.get((bx, by + 1), best_ncc))
        shift = (sx * u[0] + sy * u[1]) * M
        k = 1.0 - shift / base
        if k <= 0.5 or k >= 1.5:
            return None
        next_h = height / k
        ncc_best = best_ncc
        if abs(next_h - height) < 0.015:
            height = next_h
            settled = True
            break
        height = next_h

    if not settled or ncc_best < 0.25 or not 1.5 <= height <= 2.6:
        return None
    return round(height, 3), round(ncc_best, 3)


def vehicle_signature(sd_bytes_list, elev_color_min=-40.0, elev_color_max=-29.0, refs=None):
    """Signature visuelle du véhicule depuis une liste d'images SD : contour 32 secteurs (gradient RGB + fermeture
    morphologique), correspondance aux contours connus, couleurs capot/toit arrière et asymétrie."""
    W, H = 512, 256
    acc = None
    n = 0
    for raw in sd_bytes_list:
        try:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except (OSError, ValueError) as exc:
            print(f"Signature : image ignorée ({exc})", file=sys.stderr)
            continue
        iw, ih = img.size
        if iw < 2 * ih - 2:
            continue
        img = img.resize((W, H), Image.Resampling.BILINEAR)
        arr = np.asarray(img, dtype=np.float64)
        acc = arr if acc is None else acc + arr
        n += 1
    if n < 2 or acc is None:
        return None
    mean_img = acc / n

    # Couleur carrosserie sur le secteur capot avant (u in [0.46, 0.54], [elev_color_min, elev_color_max])
    r_top = max(0, min(H - 1, int((90.0 - elev_color_max) / 180.0 * H)))
    r_bot = max(r_top + 1, min(H, int((90.0 - elev_color_min) / 180.0 * H)))
    c_left, c_right = int(0.46 * W), max(int(0.46 * W) + 1, int(0.54 * W))
    hood_patch = mean_img[r_top:r_bot, c_left:c_right, :]
    hood_rgb = [round(float(np.median(hood_patch[:, :, c])), 1) for c in range(3)]

    # Couleur toit arrière (u in [0.0, 0.04] U [0.96, 1.0], [-42°, -30°]) : distingue Captur bleu vs bicolore
    rr_top = max(0, min(H - 1, int((90.0 - (-30.0)) / 180.0 * H)))
    rr_bot = max(rr_top + 1, min(H, int((90.0 - (-42.0)) / 180.0 * H)))
    w_edge = max(1, int(0.04 * W))
    roof_patch = np.concatenate((mean_img[rr_top:rr_bot, :w_edge, :], mean_img[rr_top:rr_bot, -w_edge:, :]), axis=1)
    roof_rgb = [round(float(np.median(roof_patch[:, :, c])), 1) for c in range(3)]

    # Contour du véhicule (même logique que readOutline dans src/dessus.js) entre -18° et -47°
    r_hi = max(2, int((90.0 - (-18.0)) / 180.0 * H))
    r_lo = min(H - 3, int((90.0 - (-47.0)) / 180.0 * H))
    diff = mean_img[r_hi + 2:r_lo + 2, :, :] - mean_img[r_hi - 2:r_lo - 2, :, :]
    grad = np.sqrt(np.sum(diff * diff, axis=2))
    rows = np.empty(W, dtype=np.float64)
    ref_list = [r for r in (refs or {}).values() if len(r) == 32]
    n_rows = grad.shape[0]
    for x in range(W):
        g = grad[:, x]
        lo_i, hi_i = 0, n_rows
        if ref_list:  # recherche bornée par colonne autour des contours connus (comme readOutline, src/dessus.js)
            k = x * 32 // W
            top_elev = max(r[k] for r in ref_list) + OUTLINE_BAND_UP
            bot_elev = max(min(r[k] for r in ref_list) - OUTLINE_BAND, OUTLINE_FLOOR)
            lo_i = max(0, int((90.0 - top_elev) / 180.0 * H) - r_hi)
            hi_i = min(n_rows, int((90.0 - bot_elev) / 180.0 * H) - r_hi + 1)
            if hi_i - lo_i < 4:
                lo_i, hi_i = 0, n_rows
        gw = g[lo_i:hi_i]
        strong = 0.45 * float(np.max(gw))
        peaks = np.where((gw[1:-1] >= strong) & (gw[1:-1] >= gw[:-2]) & (gw[1:-1] >= gw[2:]))[0] + 1
        idx = int(peaks[0]) if len(peaks) else int(np.argmax(gw))
        rows[x] = r_hi + lo_i + idx

    # Médiane sur 9 colonnes cycliques puis fermeture morphologique sur ±6 colonnes (±4,2°)
    smooth_r = np.array([np.median(np.take(rows, range(x - 4, x + 5), mode="wrap")) for x in range(W)])
    eroded = np.array([np.min(np.take(smooth_r, range(x - 6, x + 7), mode="wrap")) for x in range(W)])
    closed = np.array([np.max(np.take(eroded, range(x - 6, x + 7), mode="wrap")) for x in range(W)])
    step_sec = W // 32
    outline_raw = []
    for k in range(32):
        chunk = np.take(closed, range(k * step_sec - 2, k * step_sec + 3), mode="wrap")
        top_row = float(np.min(chunk))
        elev = 90.0 - (top_row + 0.5) / H * 180.0
        outline_raw.append(round(elev, 2))
    asym = [outline_raw[k] - outline_raw[(32 - k) % 32] for k in range(1, 16)]
    outline = [round(max(outline_raw[k], outline_raw[(32 - k) % 32]), 2) for k in range(32)]
    return {
        "n": n,
        "hood_rgb": hood_rgb,
        "roof_rgb": roof_rgb,
        "outline": outline,
        "asymmetry": round(float(statistics.median(asym)), 2),
        "outline_match": match_outline(outline, refs),
    }


def chroma(rgb):
    """Chrominance (r/s, g/s, b/s) d'une couleur RVB : neutralise l'intensité (ombre, soleil)."""
    s = float(sum(rgb)) or 1.0
    return [v / s for v in rgb]


def chroma_distance(c0, c1):
    return math.hypot(*(a - b for a, b in zip(chroma(c0), chroma(c1))))


def same_vehicle(sig_a, sig_b):
    """Vrai si deux signatures véhicule sont compatibles : chrominance du capot et du toit arrière ; contour comparé
    seulement si les deux signatures reposent sur assez d'images (il ne sépare pas la Clio du Captur : 0,6° d'écart)."""
    if not sig_a or not sig_b:
        return True
    for key in ("hood_rgb", "roof_rgb"):
        c0, c1 = sig_a.get(key), sig_b.get(key)
        if c0 and c1 and chroma_distance(c0, c1) >= BREAK_CHROMA:
            return False
    o0, o1 = sig_a.get("outline"), sig_b.get("outline")
    enough = min(sig_a.get("n", MIN_SIG_PHOTOS), sig_b.get("n", MIN_SIG_PHOTOS)) >= MIN_SIG_PHOTOS
    return not (enough and o0 and o1 and len(o0) == len(o1)
                and statistics.median(abs(a - b) for a, b in zip(o0, o1)) >= BREAK_OUTLINE_DEG)


def cluster_day_sequences(seq_entries):
    """Regroupe les séquences d'une même journée par véhicule compatible (same_vehicle). Garde-fou : un groupe trop peu
    étayé (moins de MIN_GROUP_SEQS séquences et de MIN_GROUP_PHOTOS images SD) est rattaché au groupe majoritaire."""
    clusters = []
    for entry in seq_entries:
        sig = entry.get("signature")
        placed = False
        for grp in clusters:
            if same_vehicle(grp[0].get("signature"), sig):
                grp.append(entry)
                placed = True
                break
        if not placed:
            clusters.append([entry])
    if len(clusters) < 2:
        return clusters

    def photos(grp):
        return sum((e.get("signature") or {}).get("n", MIN_GROUP_PHOTOS) for e in grp)

    solid = [g for g in clusters if len(g) >= MIN_GROUP_SEQS or photos(g) >= MIN_GROUP_PHOTOS]
    weak = [g for g in clusters if g not in solid]
    if not weak:
        return clusters
    main = max(solid or clusters, key=lambda g: (len(g), photos(g)))
    for g in weak:
        if g is not main:
            print(f"Avertissement : groupe peu étayé ({', '.join(e['id'][:8] for e in g)}) rattaché au groupe majoritaire", file=sys.stderr)
            main.extend(g)
    return [g for g in clusters if g in solid or g is main]


def _aggregate_signatures(sigs, refs=None):
    valid = [s for s in sigs if s]
    if not valid:
        return None
    hoods = [s["hood_rgb"] for s in valid if s.get("hood_rgb")]
    roofs = [s.get("roof_rgb") for s in valid if s.get("roof_rgb")]
    outlines = [s.get("outline") for s in valid if s.get("outline")]
    asyms = [s.get("asymmetry") for s in valid if s.get("asymmetry") is not None]
    hood_rgb = [round(float(statistics.median(c[i] for c in hoods)), 1) for i in range(3)] if hoods else None
    roof_rgb = [round(float(statistics.median(c[i] for c in roofs)), 1) for i in range(3)] if roofs else None
    outline = [round(float(statistics.median(o[i] for o in outlines)), 2) for i in range(len(outlines[0]))] if outlines else None
    asym = round(float(statistics.median(asyms)), 2) if asyms else 0.0
    return {
        "n": sum(s.get("n", 0) for s in valid),
        "hood_rgb": hood_rgb,
        "roof_rgb": roof_rgb,
        "outline": outline,
        "asymmetry": asym,
        "outline_match": match_outline(outline, refs),
    }


def _trimmed_stats(vals, unit_digits=2):
    if not vals:
        return None
    med = statistics.median(vals)
    sd = statistics.pstdev(vals) if len(vals) > 1 else 0.0
    if len(vals) >= 4 and sd > 1e-9:
        kept = [v for v in vals if abs(v - med) <= 2.0 * sd] or vals
    else:
        kept = vals
    return {
        "n": len(vals),
        "med": round(float(statistics.median(kept)), unit_digits),
        "std": round(float(statistics.pstdev(kept)) if len(kept) > 1 else 0.0, unit_digits),
    }


def expected_up(slopes, heading, profile, roll_share):
    """Verticale vraie attendue (repère de la photo) pour une photo sans verticales mesurées : pentes LiDAR HD `slopes`
    (pente en long, dévers) et profil de campagne existant (tangage, roulis). Convention du cœur (`tilt_components`) :
    avant = pente en long + tangage du profil ; droite = roulis du dévers (`lidar_roll`) + (0 - roulis du profil), le roulis du
    profil étant positif véhicule penché à droite (`web_pose.roulis_vehicule_depuis_camera`). Sans profil : tangage et roulis 0."""
    pitch, _ = web_profils.pitch_of(profile)
    roll_profile = float((profile or {}).get("roll") or 0.0)
    forward = slopes[0] + pitch
    right = calibration.lidar_roll(slopes[1], roll_share) + (0.0 - roll_profile)
    return calibration.up_from_components(forward, right, heading)


def fetch_sequence_items(api, collection_id, page_limit=500):
    """Toutes les photos d'une séquence : `/collections/{id}/items?limit=100`, en suivant les liens `next` (pagination)."""
    url = f"{api.rstrip('/')}/collections/{collection_id}/items?limit=100"
    feats, seen = [], set()
    while url and url not in seen and len(seen) < page_limit:
        seen.add(url)
        data = _fetch_json(url)
        feats.extend(data.get("features") or [])
        url = next((lk.get("href") for lk in (data.get("links") or []) if lk.get("rel") == "next"), None)
    return feats


def _analyze_group(date, grp, g_idx, multi_vehicle, args, geo, geoid_grid, sd_cache, refs, profiles=None):
    """Calcule verticales+LiDAR, parallaxe et RTK−sol pour un groupe homogène de séquences d'une journée."""
    profiles = web_profils.CAMPAIGN_PROFILES if profiles is None else profiles
    all_feats = [f for entry in grp for f in entry["feats"]]
    if not all_feats:
        return None

    stride = max(1, len(all_feats) // max(args.max_photos, 1))
    picked = all_feats[::stride][:args.max_photos]

    d_pitches, d_rolls, vert_records = [], [], []

    def get_sd(feat):
        pid = feat["id"]
        if pid not in sd_cache:
            href = ((feat.get("assets") or {}).get("sd") or {}).get("href")
            sd_cache[pid] = _fetch_bytes(href, timeout=30) if href else None
        return sd_cache[pid]

    for feat in picked:
        heading = metadata.item_heading(feat)
        hd_href = ((feat.get("assets") or {}).get("hd") or {}).get("href")
        if heading is None or not hd_href:
            continue
        hd_bytes = _fetch_bytes(hd_href, timeout=60)
        est = autotilt.estimate(hd_bytes, heading)
        if not est or est.get("fragile"):
            continue
        lon, lat = (float(v) for v in feat["geometry"]["coordinates"][:2])
        pts = calibration.lidar_points(lon, lat, heading, calibration.LIDAR_GRID)
        z_grid = precision._ground(_fetch_json_geo(geo, precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
        if not z_grid:
            continue
        slopes = calibration.lidar_slopes(z_grid, calibration.LIDAR_GRID)
        if not slopes:
            continue
        rz_pts = relief.zone_points(lon, lat, heading)
        rz = precision._ground(_fetch_json_geo(geo, precision.lidar_url(rz_pts, precision.LIDAR_RESOURCE)))
        if not rz or len(rz) != len(relief.zone_offsets(heading)):
            continue
        if relief.diagnose(heading, rz)["reasons"]:
            continue

        vp, vr = calibration.tilt_components(est["up"], heading)
        dp = vp - slopes[0]
        # Même convention que web_pose.roulis_vehicule_depuis_camera(x) = 0.0 - x (positif = véhicule penché à droite)
        dr = 0.0 - (vr - calibration.lidar_roll(slopes[1], args.roll_share))
        d_pitches.append(dp)
        d_rolls.append(dr)
        vert_records.append((feat, est["up"], slopes, heading))
        if len(vert_records) >= args.target_vert:
            break

    par_heights = []
    pair_candidates = list(vert_records)
    if len(pair_candidates) < args.parallax_pairs:
        for feat in picked:
            if all(feat["id"] != r[0]["id"] for r in pair_candidates):
                hd = metadata.item_heading(feat)
                if hd is not None:
                    pair_candidates.append((feat, None, None, hd))
            if len(pair_candidates) >= args.parallax_pairs:
                break

    for feat, up1, slopes1, h1 in pair_candidates[:args.parallax_pairs]:
        next_href = metadata.item_link(feat, "next")
        if not next_href:
            continue
        try:
            f2 = _fetch_json(next_href)
        except Exception as exc:  # noqa: BLE001
            print(f"Parallaxe : voisine ignorée ({exc})", file=sys.stderr)
            continue
        h2 = metadata.item_heading(f2)
        if h2 is None:
            continue
        if up1 is not None:
            hd2_href = ((f2.get("assets") or {}).get("hd") or {}).get("href")
            if not hd2_href:
                continue
            est2 = autotilt.estimate(_fetch_bytes(hd2_href, timeout=60), h2)
            if not est2 or est2.get("fragile"):
                continue
            up2 = est2["up"]
        else:
            # Pas de verticales mesurées : ni caméra de niveau ni sol plat. Pentes LiDAR HD sous la photo 1, tangage et roulis
            # du profil existant ; sans pentes, la paire est écartée.
            lon1, lat1 = (float(v) for v in feat["geometry"]["coordinates"][:2])
            pts = calibration.lidar_points(lon1, lat1, h1, calibration.LIDAR_GRID)
            z_grid = precision._ground(_fetch_json_geo(geo, precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
            slopes1 = calibration.lidar_slopes(z_grid, calibration.LIDAR_GRID) if z_grid else None
            if not slopes1:
                print(f"Parallaxe : paire écartée (pas de pente LiDAR HD sous {feat['id']})", file=sys.stderr)
                continue
            profile = web_profils.profile_of(feat, profiles)
            if profile is None or profile.get("pitch") is None:
                print(f"Parallaxe : {feat['id']} sans profil ou sans tangage connu : tangage 0 supposé", file=sys.stderr)
            up1 = expected_up(slopes1, h1, profile, args.roll_share)
            up2 = expected_up(slopes1, h2, profile, args.roll_share)
        b1, b2 = get_sd(feat), get_sd(f2)
        if not b1 or not b2:
            continue
        lon1, lat1 = (float(v) for v in feat["geometry"]["coordinates"][:2])
        lon2, lat2 = (float(v) for v in f2["geometry"]["coordinates"][:2])
        dE, dN = triangulation.local(lon2, lat2, lon1, lat1)
        im1 = np.asarray(Image.open(io.BytesIO(b1)).convert("L"), dtype=np.float32)
        im2 = np.asarray(Image.open(io.BytesIO(b2)).convert("L"), dtype=np.float32)
        res = parallax_on_plane(im1, h1, up1, im2, h2, up2, dE, dN, slopes1)
        if res:
            par_heights.append(res[0])

    rtk_step = max(1, len(all_feats) // 20)
    rtk_pts = []
    for feat in all_feats[::rtk_step][:20]:
        try:
            lon, lat = (float(v) for v in feat["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError):
            continue
        ngf = geoid.ngf_altitude(geoid_grid, lon, lat, metadata.item_altitude(feat))
        if ngf is not None:
            rtk_pts.append((lon, lat, ngf))
    rtk_heights = []
    if rtk_pts:
        zs = geo.post_elevations([(lon, lat) for lon, lat, _ in rtk_pts])
        for (_, _, ngf), z in zip(rtk_pts, zs):
            if z is not None and 0.5 <= ngf - z <= 4.0:
                rtk_heights.append(ngf - z)

    sig = _aggregate_signatures([e.get("signature") for e in grp], refs)
    models = sorted({e["camera_model"] for e in grp if e.get("camera_model")})
    return {
        "date": date,
        "group": g_idx,
        "multi_vehicle_day": multi_vehicle,
        "producer": args.producer,
        "sequences": [e["id"] for e in grp],
        "sequence_signatures": [
            {
                "id": e["id"],
                "sample_photo": e.get("sample_photo"),
                "outline_match": (e.get("signature") or {}).get("outline_match"),
                "hood_rgb": (e.get("signature") or {}).get("hood_rgb"),
                "roof_rgb": (e.get("signature") or {}).get("roof_rgb"),
            }
            for e in grp
        ],
        "sample_photos": [e["sample_photo"] for e in grp if e.get("sample_photo")][:2] or [f["id"] for f in picked[:2]],
        "camera_model": ", ".join(models) if models else None,
        "height": _trimmed_stats(par_heights, 3),
        "pitch": _trimmed_stats(d_pitches, 2),
        "roll": _trimmed_stats(d_rolls, 2),
        "rtk": _trimmed_stats(rtk_heights, 3),
        "signature": sig,
    }


CACHE_VERSION = 5
CACHE_SETTINGS = ("max_photos", "target_vert", "parallax_pairs", "outline_photos", "max_seqs", "roll_share", "car_elev_min", "car_elev_max")


def cache_settings(args):
    """Réglages qui changent le résultat d'une journée : enregistrés avec le cache, comparés à la relecture."""
    return {k: getattr(args, k) for k in CACHE_SETTINGS}


def load_day_cache(cache_file, args):
    """(groupes, message) du cache d'une journée : groupes None si absent, d'une autre version ou calculé avec d'autres réglages
    (le message le dit) ; avec `--no-fetch`, des réglages différents ne bloquent pas la relecture (message seul)."""
    if not cache_file.exists():
        return None, None
    cached = json.loads(cache_file.read_text(encoding="utf-8"))
    if cached.get("version") != CACHE_VERSION:
        return None, "cache d'une autre version, recalcul"
    old, new = cached.get("settings") or {}, cache_settings(args)
    diff = sorted(k for k in new if old.get(k) != new[k])
    if diff and not args.no_fetch:
        return None, f"réglages différents du cache ({', '.join(diff)}), recalcul"
    if diff:
        return cached.get("groups") or [], f"réglages différents du cache ({', '.join(diff)}), cache relu tel quel (--no-fetch)"
    return cached.get("groups") or [], None


def analyze_day(date, col_infos, args, geo, geoid_grid, profiles=None):
    """Analyse chaque séquence d'une journée, regroupe par véhicule et calcule les métriques par groupe."""
    cache_file = Path(args.cache) / args.producer / f"{date}.json"
    groups, message = load_day_cache(cache_file, args)
    if message:
        print(f"{date} : {message}", file=sys.stderr)
    if groups is not None:
        return groups
    if args.no_fetch:
        return []

    host.decode_band = _decode_band
    refs = load_reference_outlines()
    sd_cache = {}

    def get_sd(feat):
        pid = feat["id"]
        if pid not in sd_cache:
            href = ((feat.get("assets") or {}).get("sd") or {}).get("href")
            sd_cache[pid] = _fetch_bytes(href, timeout=30) if href else None
        return sd_cache[pid]

    seq_cols = col_infos if args.max_seqs <= 0 else col_infos[:args.max_seqs]
    skipped = [c["id"] for c in col_infos[len(seq_cols):]]
    seq_entries = []
    for c in seq_cols:
        feats = fetch_sequence_items(args.api, c["id"])
        if not feats:
            continue
        step_sig = max(1, len(feats) // max(args.outline_photos, 1))
        sd_samples = [raw for feat in feats[::step_sig][:args.outline_photos] if (raw := get_sd(feat))]
        sig = vehicle_signature(sd_samples, args.car_elev_min, args.car_elev_max, refs)
        exif = ((feats[0].get("properties") or {}).get("exif")) or {}
        cam_model = " ".join(str(exif.get(k) or "").strip() for k in ("Exif.Image.Make", "Exif.Image.Model")).strip() or None
        seq_entries.append({
            "id": c["id"],
            "feats": feats,
            "signature": sig,
            "sample_photo": feats[0]["id"],
            "camera_model": cam_model,
        })
    if not seq_entries:
        return []

    clusters = cluster_day_sequences(seq_entries)
    multi = len(clusters) > 1
    if multi and skipped:
        print(f"{date} : plusieurs véhicules détectés mais {len(skipped)} séquence(s) non analysée(s) (--max-seqs {args.max_seqs}), "
              f"elles retomberaient sur la fiche de la période : {', '.join(skipped)}", file=sys.stderr)
    groups = []
    for g_idx, grp in enumerate(clusters, 1):
        unit = _analyze_group(date, grp, g_idx, multi, args, geo, geoid_grid, sd_cache, refs, profiles)
        if unit:
            groups.append(unit)

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps({"version": CACHE_VERSION, "date": date, "settings": cache_settings(args), "groups": groups}, ensure_ascii=False, indent=2), encoding="utf-8")
    return groups


def _fetch_json_geo(geo, url):
    try:
        return geo.get_json(url)
    except Exception:  # noqa: BLE001
        return None


def detect_break(prev_day, cur_day):
    """Liste des raisons de rupture détectées entre `prev_day` et `cur_day` (vide si compatibles)."""
    reasons = []
    h0 = (prev_day.get("height") or {}).get("med")
    h1 = (cur_day.get("height") or {}).get("med")
    if h0 is not None and h1 is not None and abs(h1 - h0) >= BREAK_HEIGHT_M:
        reasons.append(f"hauteur ({h0:.2f} -> {h1:.2f} m)")
    p0 = (prev_day.get("pitch") or {}).get("med")
    p1 = (cur_day.get("pitch") or {}).get("med")
    if p0 is not None and p1 is not None and abs(p1 - p0) >= BREAK_PITCH_DEG:
        reasons.append(f"tangage ({p0:+.2f}° -> {p1:+.2f}°)")
    r0 = (prev_day.get("roll") or {}).get("med")
    r1 = (cur_day.get("roll") or {}).get("med")
    if r0 is not None and r1 is not None and abs(r1 - r0) >= BREAK_ROLL_DEG:
        reasons.append(f"roulis ({r0:+.2f}° -> {r1:+.2f}°)")
    c0 = (prev_day.get("signature") or {}).get("hood_rgb")
    c1 = (cur_day.get("signature") or {}).get("hood_rgb")
    if c0 and c1 and chroma_distance(c0, c1) >= BREAK_CHROMA:
        reasons.append("couleur véhicule")
    rf0 = (prev_day.get("signature") or {}).get("roof_rgb")
    rf1 = (cur_day.get("signature") or {}).get("roof_rgb")
    if rf0 and rf1 and chroma_distance(rf0, rf1) >= BREAK_CHROMA:
        reasons.append("couleur toit arrière")
    o0 = (prev_day.get("signature") or {}).get("outline")
    o1 = (cur_day.get("signature") or {}).get("outline")
    if o0 and o1 and len(o0) == len(o1):
        diff = statistics.median(abs(a - b) for a, b in zip(o0, o1))
        if diff >= BREAK_OUTLINE_DEG:
            reasons.append(f"contour ({diff:.1f}°)")
    return reasons


def _next_day(date_str):
    return (dt.date.fromisoformat(date_str) + dt.timedelta(days=1)).isoformat()


def segment_days(day_reports):
    """Découpe les unités (journées ou groupes par véhicule) en segments homogènes avec motifs de rupture."""
    ordered = sorted((r for r in day_reports if r), key=lambda r: (r["date"], r.get("group", 1)))
    if not ordered:
        return []
    segments = [{"days": [ordered[0]], "break_reasons": []}]
    for cur in ordered[1:]:
        prev = segments[-1]["days"][-1]
        if prev.get("multi_vehicle_day") or cur.get("multi_vehicle_day"):
            reasons = detect_break(prev, cur) or [f"journée multi-véhicules ({cur['date']} g{cur.get('group', 1)})"]
            segments.append({"days": [cur], "break_reasons": reasons})
            continue
        reasons = detect_break(prev, cur)
        if reasons:
            segments.append({"days": [cur], "break_reasons": reasons})
        else:
            segments[-1]["days"].append(cur)
    for seg in segments:
        seg["first"] = seg["days"][0]["date"]
        seg["end"] = _next_day(seg["days"][-1]["date"])
    return segments


def _fallback(cover, name, label, default, default_sigma, unmeasured, notes):
    """(valeur, sigma) d'une grandeur sans mesure : celles de la fiche `cover` si elle la donne, sinon la valeur par défaut à
    incertitude large ; ajoute `name` à `unmeasured` et la phrase pour `method` à `notes`."""
    unmeasured.append(name)
    accord = "e" if label == "hauteur" else ""
    if cover is not None and cover.get(name) is not None:
        notes.append(f"{label} non mesuré{accord} : reprise de la fiche {cover['id']}")
        return float(cover[name]), float(cover[f"{name}_sigma"])
    notes.append(f"{label} non mesuré{accord} : valeur par défaut")
    return default, default_sigma


def build_proposals(segments, producer, vehicle="Véhicule à identifier", camera="caméra 360°", outline=None, by_sequence=False, existing=None,
                    vehicle_outlines=None):
    """Génère des fiches candidates conformes à `donnees/profils-campagnes.json` et validées par `check_profiles`.

    Aucune valeur inventée : une grandeur (hauteur, roulis, tangage) sans mesure dans le segment reprend la valeur et l'incertitude
    de la fiche `existing` qui couvre le segment (dite dans `method`) ; sans fiche, une valeur par défaut à incertitude large
    (hauteur ±0,10 m, roulis ±1,5°) ou un tangage inconnu (None). Les grandeurs non mesurées sont listées dans `unmeasured`
    et signalées sur stderr."""
    existing = web_profils.CAMPAIGN_PROFILES if existing is None else existing
    proposals = []
    for idx, seg in enumerate(segments, 1):
        days = seg["days"]
        hs = [d["height"]["med"] for d in days if (d.get("height") or {}).get("med") is not None]
        h_stds = [d["height"]["std"] for d in days if (d.get("height") or {}).get("std") is not None]
        ps = [d["pitch"]["med"] for d in days if (d.get("pitch") or {}).get("med") is not None]
        p_stds = [d["pitch"]["std"] for d in days if (d.get("pitch") or {}).get("std") is not None]
        rs = [d["roll"]["med"] for d in days if (d.get("roll") or {}).get("med") is not None]
        r_stds = [d["roll"]["std"] for d in days if (d.get("roll") or {}).get("std") is not None]

        seqs = sorted({s for d in days for s in (d.get("sequences") or [])})
        first_seq = next((s for s in (days[0].get("sequences") or []) if s), None)
        cover = web_profils.profile_of({"collection": first_seq, "providers": [{"id": producer}],
                                        "properties": {"datetime": f"{days[0]['date']}T12:00:00Z"}}, existing)
        unmeasured, notes = [], []

        if hs:
            height = round(float(statistics.median(hs)), 2)
            height_sigma = round(max(0.04, float(statistics.median(h_stds)) if h_stds else 0.05), 2)
        else:
            height, height_sigma = _fallback(cover, "height", "hauteur", 1.95, 0.10, unmeasured, notes)
        if rs:
            roll = round(float(statistics.median(rs)), 2)
            roll_sigma = round(max(0.3, float(statistics.median(r_stds)) if r_stds else 0.5), 2)
        else:
            roll, roll_sigma = _fallback(cover, "roll", "roulis", 0.0, 1.5, unmeasured, notes)
        if ps:
            pitch = round(float(statistics.median(ps)), 2)
            pitch_sigma = round(max(0.25, float(statistics.median(p_stds)) if p_stds else 0.3), 2)
        elif cover is not None and cover.get("pitch") is not None:
            pitch, pitch_sigma = _fallback(cover, "pitch", "tangage", None, None, unmeasured, notes)
        else:
            unmeasured.append("pitch")
            notes.append("tangage non mesuré : laissé inconnu")
            pitch = pitch_sigma = None

        witnesses = []
        for d in days:
            witnesses.extend(d.get("sample_photos") or [])
            if len(witnesses) >= 2:
                break

        use_seqs = bool(seqs and (by_sequence or any(d.get("multi_vehicle_day") for d in days)))
        models = sorted({d["camera_model"] for d in days if d.get("camera_model")})
        matches = [((d.get("signature") or {}).get("outline_match") or {}) for d in days]
        matched = next((m.get("name") for m in matches if m.get("name") and not m.get("alert")), None)
        outline_name, outline_note = (outline, None) if outline else outline_names_for(matched, cover, vehicle_outlines)
        if outline_note:
            notes.append(outline_note)

        entry = {
            "id": f"{producer[:8]}-{seg['first']}-p{idx}",
            "label": f"{producer[:8]} ({seg['first']}..{days[-1]['date']})",
            "producer": producer,
            "vehicle": vehicle,
            "camera": models[0] if len(models) == 1 else camera,
            "first": seg["first"],
            "end": seg["end"],
            "height": height,
            "height_sigma": height_sigma,
            "roll": roll,
            "roll_sigma": roll_sigma,
            "pitch": pitch,
            "pitch_sigma": pitch_sigma,
            "method": (
                f"calage automatique ({len(days)} u., tools/calage-campagne.py) : "
                "parallaxe sur plan LiDAR HD (hauteur), verticales non fragiles vs LiDAR HD G5x16 (tangage, roulis), "
                "vérification contour & couleur par séquence"
                + "".join(f" ; {n}" for n in notes)
            ),
            "provenance": (
                f"du {seg['first']} au {days[-1]['date']}, photos témoins : "
                + (", ".join(witnesses[:2]) if witnesses else "aucune")
            ),
        }
        if use_seqs:
            entry["sequences"] = seqs
        if outline_name:
            entry["outline"] = outline_name
        if unmeasured:
            entry["unmeasured"] = unmeasured
            print(f"Avertissement : {entry['id']} : non mesuré ({', '.join(unmeasured)}), "
                  f"voir « method » : {' ; '.join(notes)}", file=sys.stderr)
        proposals.append(entry)

    problems = web_profils.check_profiles(proposals)
    if problems:
        raise ValueError("Propositions invalides : " + " ; ".join(problems))
    return proposals


def print_report(by_date, reports, segments, missing_cols):
    """Affiche un bilan Markdown clair par unité (journée ou groupe de séquences), ruptures et alertes multi-véhicules."""
    missing_dates = sorted({m["date"] for m in missing_cols})
    print(f"Journées publiées : {len(by_date)} ({len(missing_cols)} séquence(s) non couverte(s) sur {len(missing_dates)} journée(s))")
    if missing_dates:
        print("Non couvertes :", ", ".join(missing_dates))
    if not reports:
        return
    print("\n| Date (grp) | Séq. | Hauteur | Tangage | Roulis | Contour | Capot / Toit RVB | RTK − sol | Témoin |")
    print("|---|---:|---:|---:|---:|---|---|---:|---|")
    for r in sorted(reports, key=lambda x: (x["date"], x.get("group", 1))):
        tag = f"{r['date']} (g{r['group']})" if r.get("multi_vehicle_day") else r["date"]
        nseq = len(r.get("sequences") or [])
        h = f"{r['height']['med']:.3f} m (n={r['height']['n']})" if r.get("height") else "—"
        p = f"{r['pitch']['med']:+.2f}° ±{r['pitch']['std']:.2f}" if r.get("pitch") else "—"
        ro = f"{r['roll']['med']:+.2f}° ±{r['roll']['std']:.2f}" if r.get("roll") else "—"
        m = (r.get("signature") or {}).get("outline_match")
        out_str = f"{m['name']} ({m['diff_deg']:.1f}°{' !' if m.get('alert') else ''})" if m else "—"
        hood = (r.get("signature") or {}).get("hood_rgb")
        roof = (r.get("signature") or {}).get("roof_rgb")
        fmt_rgb = lambda c: ",".join(str(round(v)) for v in c) if c else "—"
        col = f"{fmt_rgb(hood)} / {fmt_rgb(roof)}"
        rtk = f"{r['rtk']['med']:.3f} m" if r.get("rtk") else "—"
        wit = (r.get("sample_photos") or ["—"])[0][:8]
        print(f"| {tag} | {nseq} | {h} | {p} | {ro} | {out_str} | {col} | {rtk} | `{wit}` |")

    multi = [r for r in reports if r.get("multi_vehicle_day")]
    if multi:
        print("\n### Alertes multi-véhicules (discrimination par séquence)")
        for r in multi:
            print(f"- **{r['date']} groupe {r['group']}** : séquences {', '.join(s[:8] for s in r['sequences'])}")

    print("\n### Segmentation proposée")
    for idx, seg in enumerate(segments, 1):
        br = f" — rupture après précédent : {', '.join(seg['break_reasons'])}" if seg["break_reasons"] else ""
        print(f"{idx}. **{seg['first']} → {seg['end']}** ({len(seg['days'])} u.){br}")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Outil de calage par campagne (ticket #77).")
    p.add_argument("--producer", default=web_profils.FLEET_PRODUCER, help="UUID producteur Panoramax (défaut : CD21)")
    p.add_argument("--api", default=DEFAULT_API, help="Racine de l'API STAC Panoramax")
    p.add_argument("--check", action="store_true", help="Vérifie rapidement les séquences non couvertes puis quitte")
    p.add_argument("--only-missing", action="store_true", help="Ne calcule que les journées contenant des séquences absentes")
    p.add_argument("--from", dest="date_from", help="Première date incluse (AAAA-MM-JJ)")
    p.add_argument("--to", dest="date_to", help="Dernière date incluse (AAAA-MM-JJ)")
    p.add_argument("--days", nargs="+", help="Liste explicite de journées (AAAA-MM-JJ)")
    p.add_argument("--max-seqs", type=int, default=0, help="Nombre maximal de séquences analysées par journée (0 = toutes)")
    p.add_argument("--max-photos", type=int, default=14, help="Photos échantillonnées par groupe")
    p.add_argument("--target-vert", type=int, default=8, help="Photos verticales non fragiles visées par groupe")
    p.add_argument("--parallax-pairs", type=int, default=6, help="Paires de parallaxe visées par groupe")
    p.add_argument("--outline-photos", type=int, default=12, help="Photos SD par séquence pour la signature véhicule")
    p.add_argument("--by-sequence", action="store_true", help="Génère des fiches avec le champ sequences même sans multi-véhicules")
    p.add_argument("--car-elev-min", type=float, default=-40.0, help="Élévation basse bande couleur carrosserie (°)")
    p.add_argument("--car-elev-max", type=float, default=-29.0, help="Élévation haute bande couleur carrosserie (°)")
    p.add_argument("--roll-share", type=float, default=calibration.LIDAR_ROLL_SHARE, help="Part du dévers en roulis")
    p.add_argument("--cache", default=str(DEFAULT_CACHE), help="Dossier de cache disque par journée")
    p.add_argument("--no-fetch", action="store_true", help="Relit uniquement le cache disque sans appel réseau")
    p.add_argument("--propose", help="Chemin JSON des propositions (ou '-' pour stdout)")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    profiles = web_profils.load_profiles()

    if args.no_fetch:
        cache_dir = Path(args.cache) / args.producer
        by_date = {}
        dates = sorted(p.stem for p in cache_dir.glob("*.json")) if cache_dir.exists() else []
        missing_cols = []
    else:
        by_date = list_producer_collections(args.producer, args.api)
        dates = sorted(by_date)
        missing_cols = missing_collections(by_date, profiles, args.producer)

    missing_dates = sorted({m["date"] for m in missing_cols})
    if args.check:
        print(f"Producteur {args.producer} : {len(dates)} journée(s) publiée(s), {len(missing_cols)} séquence(s) non couverte(s) sur {len(missing_dates)} journée(s).")
        if missing_dates:
            print("À traiter :", ", ".join(missing_dates))
        return 0

    selected = list(dates)
    if args.only_missing:
        selected = [d for d in selected if d in set(missing_dates)]
    if args.date_from:
        selected = [d for d in selected if d >= args.date_from]
    if args.date_to:
        selected = [d for d in selected if d <= args.date_to]
    if args.days:
        wanted = set(args.days)
        selected = [d for d in selected if d in wanted]

    geoid_grid = geoid.Grid((ROOT / "donnees" / "fr_ign_RAF20.tif").read_bytes())
    geo = GeoRateLimiter()
    reports = []
    for d in selected:
        reports.extend(analyze_day(d, by_date.get(d, []), args, geo, geoid_grid, profiles))

    segments = segment_days(reports)
    print_report(by_date or {d: [] for d in dates}, reports, segments, missing_cols)

    if args.propose and segments:
        proposals = build_proposals(segments, args.producer, by_sequence=args.by_sequence, existing=profiles)
        text = json.dumps({"version": 1, "profiles": proposals}, ensure_ascii=False, indent=2)
        if args.propose == "-":
            print("\n### Propositions JSON\n" + text)
        else:
            Path(args.propose).write_text(text, encoding="utf-8")
            print(f"\nPropositions écrites dans {args.propose}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
