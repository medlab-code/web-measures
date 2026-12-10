#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Outil CLI de calage par campagne (ticket #77) : découpe en journées, mesures et propositions de profils.

Calcule par journée (ou par groupe de séquences d'un même véhicule) pour un producteur Panoramax (CD21 par défaut) :
1. hauteur de caméra par parallaxe entre photos voisines reprojetées sur le plan incliné LiDAR HD (inclinaison attendue :
   pentes LiDAR HD et fiche existante) ;
2. tangage de la caméra par rapport à la route lu sur les raccords entre photos voisines (même principe que `learnPitch` de
   `src/dessus.js`, ±0,2° : voir `seam_pitch`), hauteur fixée à la hauteur mesurée de la journée (médiane, au moins 3 paires),
   sinon à celle de la fiche existante ; même convention que le champ `pitch` des profils ;
3. roulis du montage (caméra par rapport à la carrosserie) par la symétrie gauche-droite du contour du véhicule dans le bas
   des panoramas (`roll_from_contour`, médiane des photos de la journée). Ce n'est PAS le roulis par rapport à la route du
   profil (la mire des passages piétons est environ 1° au-dessus) : il sert à détecter un changement de montage (rupture
   au-delà de 0,4°) ; le `roll` des fiches proposées reste celui de la fiche existante (noté dans `method`) ;
4. signature de couleur du véhicule (capot, toit arrière) dans le bas des panoramas SD, seule base de la discrimination des
   véhicules (le contour n'y entre plus : il coupait à tort une même Clio en deux, 23/06/2025) ;
5. en source secondaire, tangage et roulis par les verticales non fragiles (`autotilt.estimate`) comparées au MNT LiDAR HD
   `G5x16` (`ROLL_SHARE = 0,7` (alors), filtre `core/relief.py`), qui ne donnent rien sur la campagne CD21 de 2025 ;
6. contrôle indicatif ``RTK − sol LiDAR HD`` (simple témoin comparatif, sujet à dérive RTK, voir #88).

Zones douteuses écartées pour toute mesure (la photo est écartée, avec une raison comptée dans le rapport de l'unité) : ombres
d'arbres ou fort contraste du sol reprojeté (`ground_contrast`, OMBRE_MAX_CV), croisements, îlots et giratoires d'après la BD TOPO
(`junction_reason`), fortes pentes et dévers du LiDAR HD, virages marqués d'après la trajectoire (`bend_angle`), en plus des
raisons de `core/relief.py`. Les échecs de parallaxe sont comptés par cause (base hors [2, 12] m, corrélation < 0,25, pas de
convergence, hauteur hors bornes, LiDAR absent). Tous les seuils sont provisoires, à caler sur les valeurs du rapport.

Limites assumées : aucune valeur n'est inventée. Une grandeur sans mesure dans un segment (hauteur, roulis, tangage) reprend
la valeur et l'incertitude de la fiche existante qui couvre le segment, ou, sans fiche, une valeur par défaut à incertitude
large (hauteur 1,95 ± 0,10 m, roulis 0 ± 1,5°) ou un tangage inconnu ; la fiche le dit dans `method`, liste les grandeurs
dans `unmeasured` et l'outil avertit sur stderr. Les paires de parallaxe utilisent les pentes LiDAR HD sous la photo et le
tangage et le roulis du profil existant (`expected_up`), jamais caméra de niveau ni sol plat ; sans pente, la paire est écartée.
Le nom de contour proposé (clé de VEHICLE_OUTLINES, src/dessus-terrain.js) vient seulement de la fiche existante qui couvre le
segment ; sans elle il est absent et `method` le dit. Par défaut, toutes les séquences de chaque journée sont analysées
(`--max-seqs 0`), avec la pagination des photos ; le cache d'une journée garde les réglages qui changent le résultat.

Puis détecte les ruptures (hauteur, tangage, roulis, roulis du montage, couleur) et génère des propositions de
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
- Part du dévers en roulis (``--roll-share``) : ``1,0`` par défaut (0,7 avant le 10/12/2026) pour caméra solidaire du véhicule (imajbox).
  Pour une caméra stabilisée à l'horizontale ou un autre montage, vérifier la pente empirique sur les données
  (``tools/banc-inclinaison-lidar.py``) et ajuster ``roll_share``.
- Hypothèse « 1 véhicule / 1 montage par journée » : si un producteur publie plusieurs véhicules le
  même jour sous un même UUID, l'outil compare les signatures de couleur **par séquence Panoramax**
  (`collection`) à la signature agrégée du groupe, sépare les séquences incompatibles et propose alors des fiches
  discriminées par le champ `"sequences"` (qui prime sur les dates dans `py/web_profils.py`, voir `--by-sequence`
  ou les alertes multi-véhicules). Les vrais discriminants sont la **chrominance** du capot et du toit arrière
  (insensible à l'ombre et au soleil) et la hauteur par parallaxe ; le contour, qui varie d'une photo à l'autre,
  n'en est pas un. Un groupe peu étayé (moins de 2 séquences et de 12 images SD) est rattaché au groupe
  majoritaire pour éviter de fragmenter une journée mono-véhicule.
"""

import argparse
import datetime as dt
import io
import json
import math
import os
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
from core import (
    autotilt,
    calibration,
    host,
    metadata,
    precision,
    relief,
    roads,
    triangulation,
)

DEFAULT_API = "https://panoramax.ign.fr/api"
DEFAULT_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "web-measures" / "calage-campagne"
ELEVATION_URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
MIN_GAP_GEOPF = 0.30  # s entre deux requêtes Géoplateforme (< 5 req/s)

# Seuils par défaut de détection de rupture entre deux journées consécutives
BREAK_HEIGHT_M = 0.08
BREAK_PITCH_DEG = 0.45
BREAK_ROLL_DEG = 0.60
BREAK_CHROMA = 0.06  # distance de chrominance (r/s, g/s, b/s) : insensible à l'ombre et au soleil
BREAK_MOUNT_ROLL_DEG = 0.40  # roulis du montage (contour) : écart entre deux unités
OUTLINE_BAND, OUTLINE_BAND_UP, OUTLINE_FLOOR = 6.0, 2.5, -47.0  # comme readOutline (src/dessus.js)
# Zones douteuses (toutes provisoires, à caler sur le rapport) : la photo est écartée de toute mesure
OMBRE_MAX_CV = 0.25  # coefficient de variation (écart-type / moyenne) de la luminance du sol reprojeté, lissée à grande échelle
JUNCTION_RADIUS = 30.0  # m autour de la photo : tronçons BD TOPO regardés
JUNCTION_NEAR = 25.0  # m : un tronçon autre que celui de la photo à moins de cette distance compte pour un carrefour
JUNCTION_MIN_OTHERS = 2  # tronçons autres que celui de la photo (le plus proche) à moins de JUNCTION_NEAR : carrefour
JUNCTION_NATURES = ("Rond-point", "Bretelle", "Route à 2 chaussées")  # nature d'un tronçon à moins de JUNCTION_RADIUS : zone écartée
MAX_SLOPE_PCT = 6.0  # % : pente en long LiDAR HD au-delà de laquelle la photo est écartée
MAX_CROSS_PCT = 5.0  # % : dévers LiDAR HD
MAX_BEND_DEG = 3.0  # degrés : changement de direction de la trajectoire autour de la photo
MIN_BEND_GAP = 2.0  # m : photos plus proches l'une de l'autre, on prend la suivante pour mesurer la direction
MOUNT_MIN_SIN = 0.5  # le roulis se lit sur les azimuts où |sin| ≥ cette valeur (30° à 150° de l'avant)
MOUNT_MIN_COLUMNS = 0.3  # part des paires de colonnes lisibles au moins pour qu'une photo donne un roulis de montage
SEAM_PITCH_MAX = 2.0  # degrés : tangage lu sur les raccords au-delà duquel la lecture est jugée aberrante (PITCH_MAX de src/dessus.js)
MIN_HEIGHT_PAIRS = 3  # paires au moins pour fixer la hauteur du tangage à celle mesurée de la journée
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
    à 32 secteurs : elles ne servent plus qu'à borner la recherche du contour du véhicule par colonne (`contour_elevations`)."""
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


def ground_contrast(p, keep):
    """Contraste du sol reprojeté `p` (luminance, grille de `parallax_on_plane`) dans la zone `keep` : coefficient de variation
    (écart-type / moyenne) de la luminance passée par `_box_filter_2d(p, 8)` (grande échelle : le grain du sol, qui sert à la
    corrélation, disparaît ; les ombres d'arbres et les plages sombres ou claires restent). Fort : zone d'ombres ou de contraste."""
    lum = _box_filter_2d(p, 8)[keep]
    if lum.size == 0:
        return 0.0
    mean = float(np.mean(lum))
    return float(np.std(lum)) / mean if mean > 1e-6 else 0.0


def _best_shift(gA, gB, keep, u, M, max_q, max_lat):
    """Décalage de `gB` par rapport à `gA` (sol reprojeté, filtré passe-bande, `gA` nul hors `keep`) : corrélation croisée par FFT,
    pic cherché à `max_q` pixels près et à `max_lat` m au plus en travers de la direction `u`, puis affinage par la corrélation
    normalisée (NCC) exacte sur ±2 px et interpolation parabolique. Rend (sx, sy, ncc) en pixels (x : est, y : nord), ou None."""
    S = gA.shape[0]
    fa = np.fft.rfft2(gA)
    fb = np.fft.rfft2(gB)
    corr = np.fft.irfft2(fb * np.conj(fa), s=(S, S))
    best_c = -1e18
    best_qy = best_qx = 0
    for qy in range(-max_q, max_q + 1):
        for qx in range(-max_q, max_q + 1):
            if abs(qx * M * u[1] - qy * M * u[0]) > max_lat:
                continue
            val = float(corr[qy % S, qx % S])
            if val > best_c:
                best_c = val
                best_qx, best_qy = qx, qy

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
            sc = float(np.sum(va * vb)) / denom if denom > 0 else 0.0
            scores[(qx, qy)] = sc
            if sc > best_ncc:
                best_ncc = sc
                bx, by = qx, qy

    def _quad_sub(l, c, r):
        d = l - 2.0 * c + r
        return 0.0 if abs(d) < 1e-12 else max(-0.5, min(0.5, (l - r) / (2.0 * d)))

    sx = bx + _quad_sub(scores.get((bx - 1, by), best_ncc), best_ncc, scores.get((bx + 1, by), best_ncc))
    sy = by + _quad_sub(scores.get((bx, by - 1), best_ncc), best_ncc, scores.get((bx, by + 1), best_ncc))
    return sx, sy, best_ncc


def parallax_on_plane(img1, h1, up1, img2, h2, up2, dE, dN, slopes_deg=(0.0, 0.0), init_height=1.95, max_cv=OMBRE_MAX_CV):
    """Mesure la hauteur de caméra (m) par parallaxe entre deux panoramas consécutifs sur plan incliné.

    `up1` / `up2` : verticales vraies (repère photo). `slopes_deg` : `(pente_long, devers)` du sol sous 1.
    Rend `{"height", "ncc", "contrast"}` (contraste : `ground_contrast` du sol reprojeté) ou `{"error": cause}` : base hors
    [2, 12] m, zone vide, sol sans texture, ombres ou contraste (contraste au-dessus de `max_cv`), pas de convergence,
    corrélation < 0,25, hauteur hors bornes."""
    base = math.hypot(dE, dN)
    if base < 2.0 or base > 12.0:
        return {"error": "base hors [2, 12] m"}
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
        return {"error": "zone vide"}

    height = float(init_height)
    max_q = round(1.5 / M)
    max_lat = 0.45
    settled = False
    ncc_best = 0.0
    contrast = None

    for _ in range(5):
        p1 = _project_plane_to_pano(img1, E, N, z_sol, 0.0, 0.0, height, h1, up1)
        p2 = _project_plane_to_pano(img2, E, N, z_sol, dE, dN, z_sol2 + height, h2, up2 or up1)
        if contrast is None:
            contrast = ground_contrast(p1, keep)
            if contrast > max_cv:
                return {"error": "ombres ou contraste", "contrast": contrast}
        gA = (_box_filter_2d(p1, 1) - _box_filter_2d(p1, 8)) * keep
        gB = _box_filter_2d(p2, 1) - _box_filter_2d(p2, 8)
        if float(np.sum(gA * gA)) <= 1e-6:
            return {"error": "sol sans texture", "contrast": contrast}
        found = _best_shift(gA, gB, keep, u, M, max_q, max_lat)
        sx, sy, best_ncc = found
        shift = (sx * u[0] + sy * u[1]) * M
        k = 1.0 - shift / base
        if k <= 0.5 or k >= 1.5:
            return {"error": "pas de convergence", "contrast": contrast}
        next_h = height / k
        ncc_best = best_ncc
        if abs(next_h - height) < 0.015:
            height = next_h
            settled = True
            break
        height = next_h

    if not settled:
        return {"error": "pas de convergence", "contrast": contrast}
    if ncc_best < 0.25:
        return {"error": "corrélation < 0,25", "contrast": contrast}
    if not 1.5 <= height <= 2.6:
        return {"error": "hauteur hors bornes", "contrast": contrast}
    return {"height": round(height, 3), "ncc": round(ncc_best, 3), "contrast": round(contrast, 3)}


def seam_pitch(main, others, slopes_deg, height, up_of, max_cv=OMBRE_MAX_CV):
    """Tangage de la caméra par rapport à la route (degrés ; positif : caméra relevée vers l'avant, comme le champ `pitch` des profils)
    lu sur les raccords entre la photo `main` et ses voisines `others`, hauteur de caméra `height` fixée.

    Méthode de `learnPitch` (src/dessus.js) : si le tangage supposé est faux de δ, chaque point du sol est reporté avec une
    erreur proportionnelle à (x² + H²) δ / H (x : distance à la caméra). Entre la principale (en 0) et une voisine placée à
    `a` m en avant sur la route, le décalage de la voisine par rapport à la principale vaut e + (a² − 2 a t) δ / H en un point
    de la route situé à t m en avant de la principale : une pente en t de e − 2 a δ / H (décalage mesuré dans le repère de la photo), où e (erreur de hauteur, de position)
    ne dépend pas de la voisine ; comme `learnPitch` (échelle de chaque raccord, droite ajustée sur la position de la voisine,
    devant et derrière), on ajuste cette pente sur a et on en tire δ = H g / 2 (g : pente de la droite ; le signe est fixé par l'essai synthétique, `up_from_components` : positif = caméra relevée vers l'avant). Ici la pente est mesurée par
    la corrélation du sol reprojeté (celle de `parallax_on_plane`) sur deux fenêtres de part et d'autre du milieu des deux
    caméras, au lieu du recalage à six termes de `alignJoin` (src/dessus-cv.js).

    `main` : {"img", "h", "up"...} ; chaque voisine : {"img", "h", "dE", "dN"} (position par rapport à la principale, m). `up_of(cap, pitch)` :
    verticale vraie de la photo pour le tangage supposé `pitch` (pentes LiDAR HD et roulis du profil compris). Deux passes : la
    seconde repart du tangage de la première. Rend {"pitch", "n" (voisines), "contrast"} ou {"error": cause}."""
    S, reach = 512, 14.0
    M = 2.0 * reach / S
    xs = (np.arange(S) + 0.5) * M - reach
    E, N = np.meshgrid(xs, xs)
    h0 = main["h"]
    rad0 = math.radians(h0)
    fwd = (math.sin(rad0), math.cos(rad0))
    t_grid = E * fwd[0] + N * fwd[1]
    c_grid = E * fwd[1] - N * fwd[0]
    tan_l, tan_c = math.tan(math.radians(slopes_deg[0])), math.tan(math.radians(slopes_deg[1]))
    z_sol = t_grid * tan_l + c_grid * tan_c
    ahead = [o for o in others if o["dE"] * fwd[0] + o["dN"] * fwd[1] > 0]
    behind = [o for o in others if o["dE"] * fwd[0] + o["dN"] * fwd[1] < 0]
    if not ahead or not behind:
        return {"error": "voisines d'un seul côté"}
    max_q = round(1.5 / M)
    pitch = 0.0
    contrast = None
    for _ in range(2):
        points = []
        for o in others:
            a = o["dE"] * fwd[0] + o["dN"] * fwd[1]
            base = math.hypot(o["dE"], o["dN"])
            if base < 2.0 or base > 12.0:
                continue
            ac = o["dE"] * fwd[1] - o["dN"] * fwd[0]
            z2 = a * tan_l + ac * tan_c
            r1 = np.hypot(E, N)
            r2 = np.hypot(E - o["dE"], N - o["dN"])
            common = (r1 > 3.5) & (r2 > 3.5) & (r1 < 12.0) & (r2 < 12.0) & (np.abs(c_grid) < 6.0)
            if not np.any(common):
                continue
            p1 = _project_plane_to_pano(main["img"], E, N, z_sol, 0.0, 0.0, height, h0, up_of(h0, pitch))
            p2 = _project_plane_to_pano(o["img"], E, N, z_sol, o["dE"], o["dN"], z2 + height, o["h"], up_of(o["h"], pitch))
            if contrast is None:
                contrast = ground_contrast(p1, common)
                if contrast > max_cv:
                    return {"error": "ombres ou contraste", "contrast": contrast}
            g1 = _box_filter_2d(p1, 1) - _box_filter_2d(p1, 8)
            g2 = _box_filter_2d(p2, 1) - _box_filter_2d(p2, 8)
            mid = a / 2.0
            shifts = []
            for side in (1.0, -1.0):  # fenêtres devant et derrière le milieu des deux caméras
                win = common & (side * (t_grid - mid) > 1.0)
                if not np.any(win):
                    break
                gA = g1 * win
                if float(np.sum(gA * gA)) <= 1e-6:
                    break
                found = _best_shift(gA, g2, win, fwd, M, max_q, 0.45)
                if found is None or found[2] < 0.25:
                    break
                sx, sy, _ = found
                shifts.append(((sx * fwd[0] + sy * fwd[1]) * M, float(np.mean(t_grid[win]))))
            if len(shifts) == 2:
                (sa, ta), (sb, tb) = shifts
                points.append((a, (sa - sb) / (ta - tb)))
        if not any(pt[0] > 0 for pt in points) or not any(pt[0] < 0 for pt in points):
            return {"error": "corrélation < 0,25", "contrast": contrast}
        mean_a = sum(pt[0] for pt in points) / len(points)
        mean_s = sum(pt[1] for pt in points) / len(points)
        var = sum((pt[0] - mean_a) ** 2 for pt in points)
        g = sum((pt[0] - mean_a) * (pt[1] - mean_s) for pt in points) / var
        pitch += math.degrees(g * height / 2.0)
        if abs(pitch) > 3 * SEAM_PITCH_MAX:
            break
    if abs(pitch) > SEAM_PITCH_MAX:
        return {"error": "tangage hors bornes", "contrast": contrast}
    return {"pitch": round(pitch, 3), "n": len(points), "contrast": round(contrast or 0.0, 3)}


def vehicle_signature(sd_bytes_list, elev_color_min=-40.0, elev_color_max=-29.0):
    """Signature de couleur du véhicule depuis une liste d'images SD : couleurs médianes du capot avant et du toit arrière
    sur l'image moyenne. Le contour n'en fait plus partie (il ne discrimine pas les véhicules, voir `same_vehicle`)."""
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
    return {"n": n, "hood_rgb": hood_rgb, "roof_rgb": roof_rgb}


def contour_elevations(arr, refs=None):
    """Élévation (degrés) du haut du véhicule dans chaque colonne d'un panorama RVB (tableau H x W x 3, plus large que haut du
    double), au sous-pixel : bord le plus haut assez marqué (45 % du plus fort) du gradient vertical entre -18° et -47°, dans la
    bande de ±6° autour des contours de référence `refs` s'ils sont donnés (comme readOutline, src/dessus.js). Médiane sur
    ±0,6° d'azimut. Rend un tableau de W valeurs."""
    H, W = arr.shape[:2]
    r_hi = max(2, int((90.0 - (-18.0)) / 180.0 * H))
    r_lo = min(H - 3, int((90.0 - OUTLINE_FLOOR) / 180.0 * H))
    diff = arr[r_hi + 2:r_lo + 2, :, :] - arr[r_hi - 2:r_lo - 2, :, :]
    grad = np.sqrt(np.sum(diff * diff, axis=2))
    n_rows = grad.shape[0]
    ref_list = [r for r in (refs or {}).values() if len(r) == 32]
    rows = np.empty(W, dtype=np.float64)
    for x in range(W):
        g = grad[:, x]
        lo_i, hi_i = 0, n_rows
        if ref_list:
            k = x * 32 // W
            top_elev = max(r[k] for r in ref_list) + OUTLINE_BAND_UP
            bot_elev = max(min(r[k] for r in ref_list) - OUTLINE_BAND, OUTLINE_FLOOR)
            lo_i = max(0, int((90.0 - top_elev) / 180.0 * H) - r_hi)
            hi_i = min(n_rows, int((90.0 - bot_elev) / 180.0 * H) - r_hi + 1)
            if hi_i - lo_i < 4:
                lo_i, hi_i = 0, n_rows
        gw = g[lo_i:hi_i]
        if len(gw) < 5:
            rows[x] = np.nan
            continue
        strong = 0.45 * float(np.max(gw))
        peaks = np.where((gw[1:-1] >= strong) & (gw[1:-1] >= gw[:-2]) & (gw[1:-1] >= gw[2:]))[0] + 1
        idx = int(peaks[0]) if len(peaks) else int(np.argmax(gw))
        lo, hi = max(0, idx - 2), min(len(gw), idx + 3)  # centre de gravité du pic : sous-pixel
        w = gw[lo:hi]
        centre = float(np.sum(w * np.arange(lo, hi)) / np.sum(w)) if np.sum(w) > 0 else float(idx)
        rows[x] = r_hi + lo_i + centre
    half = max(1, W // 160)
    smooth = np.array([np.nanmedian(np.take(rows, range(x - half, x + half + 1), mode="wrap")) for x in range(W)])
    return 90.0 - (smooth + 0.5) / H * 180.0


def roll_from_contour(elev):
    """Roulis du montage (degrés) de la caméra par rapport à la carrosserie, par la symétrie gauche-droite du contour du
    véhicule `elev` (une élévation par colonne, `contour_elevations`, l'avant au centre de l'image). Une caméra penchée de r° à
    droite (positif : comme le roulis du véhicule dans l'application, `web_pose.roulis_vehicule_depuis_camera` : « penché à droite »)
    voit la carrosserie plus haute de r·sin(azimut) vers la droite, plus basse vers la gauche : à l'azimut a (vers la droite
    positif), `elev(a) − elev(−a) = 2 r sin a`. Médiane de `(elev(a) − elev(−a)) / (2 sin a)` sur les paires de colonnes où
    |sin a| ≥ MOUNT_MIN_SIN (ajustement robuste : une pièce asymétrique de la carrosserie, antenne, rétroviseur, n'y change rien).
    Rend (roulis, nombre de paires lues) ou None si trop peu de paires sont lisibles."""
    W = len(elev)
    xs = np.arange(W // 2, W)
    az = np.radians(((xs + 0.5) / W - 0.5) * 360.0)
    sin = np.sin(az)
    mirror = W - 1 - xs
    ok = (np.abs(sin) >= MOUNT_MIN_SIN) & np.isfinite(elev[xs]) & np.isfinite(elev[mirror])
    total = int(np.sum(np.abs(sin) >= MOUNT_MIN_SIN))
    if total == 0 or int(np.sum(ok)) < MOUNT_MIN_COLUMNS * total:
        return None
    vals = (elev[xs][ok] - elev[mirror][ok]) / (2.0 * sin[ok])
    return round(float(np.median(vals)), 3), int(np.sum(ok))


def mount_roll_of_image(raw, refs=None):
    """Roulis du montage lu sur une image SD (octets) : redimensionnée à 1024 x 512 (0,35° par ligne), contour au sous-pixel.
    None si l'image n'est pas un panorama ou si le contour est illisible."""
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except (OSError, ValueError):
        return None
    iw, ih = img.size
    if iw < 2 * ih - 2:
        return None
    arr = np.asarray(img.resize((1024, 512), Image.Resampling.BILINEAR), dtype=np.float64)
    res = roll_from_contour(contour_elevations(arr, refs))
    return res[0] if res else None


def chroma(rgb):
    """Chrominance (r/s, g/s, b/s) d'une couleur RVB : neutralise l'intensité (ombre, soleil)."""
    s = float(sum(rgb)) or 1.0
    return [v / s for v in rgb]


def chroma_distance(c0, c1):
    return math.hypot(*(a - b for a, b in zip(chroma(c0), chroma(c1))))


def same_vehicle(sig_a, sig_b):
    """Vrai si deux signatures véhicule sont compatibles : chrominance du capot et du toit arrière seulement. Le contour n'y entre
    pas : il variait de 2° d'une séquence à l'autre pour une même Clio (23/06/2025), alors que la chrominance reste sous
    BREAK_CHROMA ; il ne sépare pas non plus la Clio du Captur (0,6° d'écart)."""
    if not sig_a or not sig_b:
        return True
    for key in ("hood_rgb", "roof_rgb"):
        c0, c1 = sig_a.get(key), sig_b.get(key)
        if c0 and c1 and chroma_distance(c0, c1) >= BREAK_CHROMA:
            return False
    return True


def cluster_day_sequences(seq_entries):
    """Regroupe les séquences d'une même journée par véhicule compatible : chaque séquence est comparée à la signature AGRÉGÉE du
    groupe (médiane des signatures déjà réunies, `_aggregate_signatures`), pas à son premier élément. Garde-fou : un groupe trop
    peu étayé (moins de MIN_GROUP_SEQS séquences et de MIN_GROUP_PHOTOS images SD) est rattaché au groupe majoritaire."""
    clusters = []
    for entry in seq_entries:
        sig = entry.get("signature")
        placed = False
        for grp in clusters:
            if same_vehicle(_aggregate_signatures([e.get("signature") for e in grp]), sig):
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


def _aggregate_signatures(sigs):
    """Signature agrégée (médiane par canal des couleurs, nombre d'images additionné) des signatures `sigs` ; None sans signature."""
    valid = [s for s in sigs if s]
    if not valid:
        return None
    hoods = [s["hood_rgb"] for s in valid if s.get("hood_rgb")]
    roofs = [s.get("roof_rgb") for s in valid if s.get("roof_rgb")]
    return {
        "n": sum(s.get("n", 0) for s in valid),
        "hood_rgb": [round(float(statistics.median(c[i] for c in hoods)), 1) for i in range(3)] if hoods else None,
        "roof_rgb": [round(float(statistics.median(c[i] for c in roofs)), 1) for i in range(3)] if roofs else None,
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


def junction_reason(sections, lon, lat):
    """Raison d'écarter une photo prise en (lon, lat) à cause d'un croisement, d'un îlot ou d'un giratoire d'après les tronçons BD TOPO
    `sections` (`roads.parse_sections`, avec leur `nature`), ou None. Écartée si un tronçon de nature « Rond-point », « Bretelle » ou
    « Route à 2 chaussées » (JUNCTION_NATURES) passe à moins de JUNCTION_RADIUS m, ou si au moins JUNCTION_MIN_OTHERS tronçons de
    voie carrossable au sol, autres que celui de la photo (le plus proche), passent à moins de JUNCTION_NEAR m (carrefour)."""
    dists = []
    for sec in sections or []:
        line = [triangulation.local(pt[0], pt[1], lon, lat) for pt in sec["line"]]
        d, _ = roads.project(line, 0.0, 0.0)
        if d <= JUNCTION_RADIUS:
            dists.append((d, sec))
    for _, sec in sorted(dists, key=lambda x: x[0]):
        if sec.get("nature") in JUNCTION_NATURES:
            return f"croisement ou giratoire ({sec['nature'].lower()})"
    ground = sorted(((d, sec) for d, sec in dists if sec.get("drivable") and sec.get("level", 0) == 0), key=lambda x: x[0])
    others = [d for d, _ in ground[1:] if d <= JUNCTION_NEAR]
    if len(others) >= JUNCTION_MIN_OTHERS:
        return "croisement ou giratoire (carrefour)"
    return None


def bend_angle(before, here, after, min_gap=MIN_BEND_GAP):
    """Changement de direction (degrés, positif) de la trajectoire autour de la photo prise en `here` = (lon, lat) : angle entre le
    trajet de la photo précédente à celle-ci et le trajet de celle-ci à la suivante. `before` et `after` : positions (lon, lat) des
    photos voisines de plus en plus éloignées ; la première à plus de `min_gap` m est prise (des photos très proches donneraient une
    direction bruitée). None s'il n'y en a pas de chaque côté."""
    def first_far(points):
        for lon, lat in points:
            x, y = triangulation.local(lon, lat, here[0], here[1])
            if math.hypot(x, y) >= min_gap:
                return x, y
        return None

    b, a = first_far(before), first_far(after)
    if b is None or a is None:
        return None
    d_in = math.atan2(-b[0], -b[1])  # de la précédente vers la photo
    d_out = math.atan2(a[0], a[1])
    return abs(math.degrees((d_out - d_in + math.pi) % (2 * math.pi) - math.pi))


class Tally:
    """Compte, par mesure, les photos ou paires essayées, retenues et écartées par raison (rapport de l'unité)."""

    def __init__(self):
        self.data = {}

    def _m(self, measure):
        return self.data.setdefault(measure, {"essais": 0, "retenues": 0, "ecartes": {}})

    def tried(self, measure):
        self._m(measure)["essais"] += 1

    def kept(self, measure):
        self._m(measure)["retenues"] += 1

    def rejected(self, measure, reason):
        m = self._m(measure)
        m["ecartes"][reason] = m["ecartes"].get(reason, 0) + 1


def _lonlat(feat):
    """(lon, lat) d'une photo STAC, ou None."""
    try:
        return tuple(float(v) for v in feat["geometry"]["coordinates"][:2])
    except (KeyError, TypeError, ValueError):
        return None


def neighbour_chain(feat, rel, fetch, want=2, max_hops=5):
    """Photos voisines de `feat` dans le sens `rel` (« prev » ou « next »), de proche en proche, jusqu'à en avoir `want` à plus de
    2 m de `feat` (ou `max_hops` lectures). `fetch(href)` lit une photo STAC (None en cas d'échec). Rend la liste dans l'ordre."""
    origin = _lonlat(feat)
    out, far, cur = [], 0, feat
    for _ in range(max_hops):
        href = metadata.item_link(cur, rel)
        if not href:
            break
        cur = fetch(href)
        if not cur:
            break
        out.append(cur)
        pos = _lonlat(cur)
        if origin and pos and math.hypot(*triangulation.local(pos[0], pos[1], origin[0], origin[1])) >= 2.0:
            far += 1
            if far >= want:
                break
    return out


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


def _norm_reason(reason):
    """Raison sans le détail chiffré entre parenthèses (« pente forte (6 %) » -> « pente forte »), pour les compter ensemble."""
    return reason.split(" (")[0]


def spread_order(n):
    """Indices 0..n-1 dans un ordre qui répartit régulièrement les premiers (bit-reversal) : les k premiers indices couvrent
    toute la plage au lieu de s'entasser au début."""
    if n <= 0:
        return []
    size = 1
    while size < n:
        size *= 2
    bits = max(1, (size - 1).bit_length())
    out, seen = [], set()
    for k in sorted(range(size), key=lambda k: int(format(k, f"0{bits}b")[::-1], 2)):
        i = k * n // size
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def select_parallax_pairs(feats, want_pairs, zone_ok, next_chain, distance, max_candidates=None, ranks=("k+1", "k+2")):
    """Paires de parallaxe : pour chaque photo candidate (tirée sur toutes les photos `feats`, réparties régulièrement) qui passe
    `zone_ok(feat)`, une paire avec la suivante (k+1) et une avec celle d'après (k+2), tant que l'écart `distance(feat, voisine)`
    reste dans [2, 12] m. `next_chain(feat)` rend les voisines suivantes dans l'ordre. S'arrête à `want_pairs` paires ou après
    `max_candidates` photos examinées (défaut : 5 fois le nombre de photos nécessaire). Rend [(photo, rang, voisine)]."""
    pairs = []
    if want_pairs <= 0:
        return pairs
    limit = max_candidates if max_candidates is not None else max(10, 5 * ((want_pairs + len(ranks) - 1) // len(ranks)))
    for examined, idx in enumerate(spread_order(len(feats))):
        if len(pairs) >= want_pairs or examined >= limit:
            break
        feat = feats[idx]
        if not zone_ok(feat):
            continue
        chain = next_chain(feat)
        for r, rank in enumerate(ranks):
            if r < len(chain) and 2.0 <= distance(feat, chain[r]) <= 12.0 and len(pairs) < want_pairs:
                pairs.append((feat, rank, chain[r]))
    return pairs


def _analyze_group(date, grp, g_idx, multi_vehicle, args, geo, geoid_grid, sd_cache, refs, profiles=None):
    """Calcule hauteur, tangage (raccords), roulis du montage, verticales (secondaires) et RTK−sol pour un groupe homogène de séquences
    d'une journée. Chaque photo passe d'abord les filtres de zones douteuses (`zone`), les photos écartées sont comptées par raison."""
    profiles = web_profils.CAMPAIGN_PROFILES if profiles is None else profiles
    all_feats = [f for entry in grp for f in entry["feats"]]
    if not all_feats:
        return None

    if getattr(args, "photos", None):
        picked = list(all_feats)
    else:
        stride = max(1, len(all_feats) // max(args.max_photos, 1))
        picked = all_feats[::stride][:args.max_photos]
    tally = Tally()
    json_cache, sections_cache, zones, chains = {}, {}, {}, {}
    contrasts = []

    def fetch(href):
        if href not in json_cache:
            try:
                json_cache[href] = _fetch_json(href)
            except Exception as exc:  # noqa: BLE001
                print(f"Voisine ignorée ({exc})", file=sys.stderr)
                json_cache[href] = None
        return json_cache[href]

    def get_sd(feat):
        pid = feat["id"]
        if pid not in sd_cache:
            href = ((feat.get("assets") or {}).get("sd") or {}).get("href")
            sd_cache[pid] = _fetch_bytes(href, timeout=30) if href else None
        return sd_cache[pid]

    def gray(feat):
        raw = get_sd(feat)
        return np.asarray(Image.open(io.BytesIO(raw)).convert("L"), dtype=np.float32) if raw else None

    def sections_near(lon, lat):
        cell = roads._cell(lon, lat)
        if cell not in sections_cache:
            data = _fetch_json_geo(geo, roads.wfs_url(cell))
            sections_cache[cell] = roads.parse_sections(data) if data is not None else None
        return sections_cache[cell]

    def chain_of(feat):
        pid = feat["id"]
        if pid not in chains:
            chains[pid] = (neighbour_chain(feat, "prev", fetch), neighbour_chain(feat, "next", fetch))
        return chains[pid]

    def zone(feat):
        """(pentes LiDAR HD sous la photo, raison d'écarter la photo ou None) : virage, croisement, pente, dévers, relief."""
        pid = feat["id"]
        if pid not in zones:
            zones[pid] = _zone_of(feat)
        return zones[pid]

    only = bool(getattr(args, "photos", None))  # mode --photos : aucun filtre de zone (seules les pentes LiDAR sont nécessaires)

    def _zone_of(feat):
        heading, pos = metadata.item_heading(feat), _lonlat(feat)
        if heading is None or pos is None:
            return None, "cap ou position inconnus"
        if only:
            pts = calibration.lidar_points(pos[0], pos[1], heading, calibration.LIDAR_GRID)
            z_grid = precision._ground(_fetch_json_geo(geo, precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
            slopes = calibration.lidar_slopes(z_grid, calibration.LIDAR_GRID) if z_grid else None
            return (slopes, None) if slopes else (None, "LiDAR absent")
        prev, nxt = chain_of(feat)
        angle = bend_angle([_lonlat(f) for f in prev if _lonlat(f)], pos, [_lonlat(f) for f in nxt if _lonlat(f)])
        if angle is not None and angle > MAX_BEND_DEG:
            return None, f"virage > {MAX_BEND_DEG:g}°".replace(".", ",")
        sections = sections_near(*pos)
        if sections is None:
            print(f"BD TOPO injoignable près de {feat['id']} : filtre des croisements non appliqué", file=sys.stderr)
        else:
            reason = junction_reason(sections, *pos)
            if reason:
                return None, reason
        pts = calibration.lidar_points(pos[0], pos[1], heading, calibration.LIDAR_GRID)
        z_grid = precision._ground(_fetch_json_geo(geo, precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
        slopes = calibration.lidar_slopes(z_grid, calibration.LIDAR_GRID) if z_grid else None
        if not slopes:
            return None, "LiDAR absent"
        if abs(100.0 * math.tan(math.radians(slopes[0]))) > MAX_SLOPE_PCT:
            return None, f"pente en long > {MAX_SLOPE_PCT:g} %".replace(".", ",")
        if abs(100.0 * math.tan(math.radians(slopes[1]))) > MAX_CROSS_PCT:
            return None, f"dévers > {MAX_CROSS_PCT:g} %".replace(".", ",")
        rz = precision._ground(_fetch_json_geo(geo, precision.lidar_url(relief.zone_points(pos[0], pos[1], heading), precision.LIDAR_RESOURCE)))
        if not rz or len(rz) != len(relief.zone_offsets(heading)):
            return None, "LiDAR absent"
        diag = relief.diagnose(heading, rz)["reasons"]
        if diag:
            return None, "relief : " + diag[0]
        return slopes, None

    def usable(measure, feat):
        """Essai d'une mesure sur la photo : (pentes, None) si elle passe les filtres de zone, sinon (None, raison) comptée."""
        tally.tried(measure)
        slopes, reason = zone(feat)
        if reason:
            tally.rejected(measure, _norm_reason(reason))
            return None, reason
        return slopes, None

    def neighbours(feat, rel, want):
        """Voisines de la photo dans le sens `rel` à plus de 2 m et à 12 m au plus (base de `parallax_on_plane`), les `want` premières."""
        origin, chain = _lonlat(feat), chain_of(feat)[0 if rel == "prev" else 1]
        out = []
        for f in chain:
            pos = _lonlat(f)
            if pos and origin and 2.0 <= math.hypot(*triangulation.local(pos[0], pos[1], origin[0], origin[1])) <= 12.0:
                out.append(f)
        return out[:want]

    # 1. Hauteur : parallaxe sur le plan LiDAR HD entre une photo et les deux suivantes (k+1, k+2), inclinaison attendue du profil existant
    par_heights, par_by_rank = [], {}

    def pos_distance(a, b):
        pa, pb = _lonlat(a), _lonlat(b)
        return math.hypot(*triangulation.local(pb[0], pb[1], pa[0], pa[1])) if pa and pb else float("inf")

    def zone_ok(feat):
        _, reason = usable("hauteur", feat)
        if not reason:
            tally.kept("hauteur")
        return not reason

    if only:
        pairs = select_parallax_pairs(all_feats, len(all_feats), zone_ok, lambda f: chain_of(f)[1], pos_distance,
                                      max_candidates=len(all_feats), ranks=("k+1",))
    else:
        pairs = select_parallax_pairs(all_feats, args.parallax_pairs, zone_ok, lambda f: chain_of(f)[1], pos_distance)
    parallax_detail = []
    for feat, rank, f2 in pairs:
        measure = f"hauteur {rank}"
        tally.tried(measure)
        slopes, _ = zone(feat)
        h1, h2 = metadata.item_heading(feat), metadata.item_heading(f2)
        if h1 is None or h2 is None:
            tally.rejected(measure, "cap inconnu")
            continue
        im1, im2 = gray(feat), gray(f2)
        if im1 is None or im2 is None:
            tally.rejected(measure, "image SD absente")
            continue
        profile = web_profils.profile_of(feat, profiles)
        up1, up2 = expected_up(slopes, h1, profile, args.roll_share), expected_up(slopes, h2, profile, args.roll_share)
        lon1, lat1 = _lonlat(feat)
        lon2, lat2 = _lonlat(f2)
        dE, dN = triangulation.local(lon2, lat2, lon1, lat1)
        res = parallax_on_plane(im1, h1, up1, im2, h2, up2, dE, dN, slopes)
        if res.get("contrast") is not None:
            contrasts.append(res["contrast"])
        if "height" in res:
            par_heights.append(res["height"])
            parallax_detail.append({"photo": feat["id"], "rang": rank, "voisine": f2["id"], "height": round(float(res["height"]), 3)})
            par_by_rank[rank] = par_by_rank.get(rank, 0) + 1
            tally.kept(measure)
        else:
            tally.rejected(measure, res["error"])

    # 2. Tangage sur les raccords, hauteur fixée : mesurée de la journée (au moins MIN_HEIGHT_PAIRS paires), sinon de la fiche existante
    first_profile = web_profils.profile_of(picked[0], profiles) if picked else None
    if len(par_heights) >= MIN_HEIGHT_PAIRS:
        seam_height = {"value": round(float(statistics.median(par_heights)), 3), "source": "mesurée"}
    elif first_profile is not None:
        seam_height = {"value": float(first_profile["height"]), "source": f"fiche {first_profile['id']}"}
    else:
        seam_height = {"value": 1.95, "source": "valeur par défaut"}
    seam_pitches, seam_detail = [], []
    if only:
        seam_feats = picked
    else:  # comme la parallaxe : tirage réparti sur toutes les photos du groupe, jusqu'à `seam_photos` retenues
        limit = max(10, 5 * args.seam_photos)
        seam_feats = (all_feats[i] for i in spread_order(len(all_feats))[:limit])
    for feat in seam_feats:
        if len(seam_pitches) >= args.seam_photos:
            break
        slopes, reason = usable("tangage", feat)
        if reason:
            continue
        ahead, behind = neighbours(feat, "next", 2), neighbours(feat, "prev", 2)
        if not ahead or not behind:
            tally.rejected("tangage", "voisines d'un seul côté ou base hors [2, 12] m")
            continue
        main_img = gray(feat)
        pos = _lonlat(feat)
        others, missing = [], main_img is None
        for f in behind + ahead:
            img, p2 = gray(f), _lonlat(f)
            if img is None or p2 is None or metadata.item_heading(f) is None:
                missing = True
                break
            dE, dN = triangulation.local(p2[0], p2[1], pos[0], pos[1])
            others.append({"img": img, "h": metadata.item_heading(f), "dE": dE, "dN": dN})
        if missing:
            tally.rejected("tangage", "image SD absente")
            continue
        profile = web_profils.profile_of(feat, profiles)
        roll_profile = float((profile or {}).get("roll") or 0.0)

        def up_of(cap, pitch, slopes=slopes, roll_profile=roll_profile):
            return expected_up(slopes, cap, {"pitch": pitch, "pitch_sigma": 0.0, "roll": roll_profile}, args.roll_share)

        res = seam_pitch({"img": main_img, "h": metadata.item_heading(feat)}, others, slopes, seam_height["value"], up_of)
        if res.get("contrast") is not None:
            contrasts.append(res["contrast"])
        if "pitch" in res:
            seam_pitches.append(res["pitch"])
            seam_detail.append({"photo": feat["id"], "pitch": round(float(res["pitch"]), 3), "voisines": [f["id"] for f in behind + ahead],
                                "height": seam_height["value"]})
            tally.kept("tangage")
        else:
            tally.rejected("tangage", res["error"])

    # 3. Roulis du montage : symétrie du contour du véhicule dans le bas des panoramas SD
    mount_rolls, mount_roll_detail = [], []
    for feat in picked:
        if len(mount_rolls) >= args.mount_photos:
            break
        _, reason = usable("roulis du montage", feat)
        if reason:
            continue
        raw = get_sd(feat)
        roll = mount_roll_of_image(raw, refs) if raw else None
        if roll is None:
            tally.rejected("roulis du montage", "contour illisible")
            continue
        mount_rolls.append(roll)
        mount_roll_detail.append({"photo": feat["id"], "roll": round(float(roll), 3)})
        tally.kept("roulis du montage")

    # 4. Source secondaire : verticales non fragiles comparées au LiDAR HD (tangage et roulis par rapport à la route)
    d_pitches, d_rolls = [], []
    for feat in ([] if only else picked):
        if len(d_pitches) >= args.target_vert:
            break
        slopes, reason = usable("verticales", feat)
        hd_href = ((feat.get("assets") or {}).get("hd") or {}).get("href")
        if reason:
            continue
        if not hd_href:
            tally.rejected("verticales", "image HD absente")
            continue
        heading = metadata.item_heading(feat)
        est = autotilt.estimate(_fetch_bytes(hd_href, timeout=60), heading)
        if not est or est.get("fragile"):
            tally.rejected("verticales", "verticales fragiles")
            continue
        vp, vr = calibration.tilt_components(est["up"], heading)
        d_pitches.append(vp - slopes[0])
        # Même convention que web_pose.roulis_vehicule_depuis_camera(x) = 0.0 - x (positif = véhicule penché à droite)
        d_rolls.append(0.0 - (vr - calibration.lidar_roll(slopes[1], args.roll_share)))
        tally.kept("verticales")

    rtk_step = max(1, len(all_feats) // 20)
    rtk_pts = []
    for feat in ([] if only else all_feats[::rtk_step][:20]):
        pos = _lonlat(feat)
        if pos is None:
            continue
        ngf = geoid.ngf_altitude(geoid_grid, pos[0], pos[1], metadata.item_altitude(feat))
        if ngf is not None:
            rtk_pts.append((pos[0], pos[1], ngf))
    rtk_heights = []
    if rtk_pts:
        zs = geo.post_elevations([(lon, lat) for lon, lat, _ in rtk_pts])
        for (_, _, ngf), z in zip(rtk_pts, zs):
            if z is not None and 0.5 <= ngf - z <= 4.0:
                rtk_heights.append(ngf - z)

    sig = _aggregate_signatures([e.get("signature") for e in grp])
    models = sorted({e["camera_model"] for e in grp if e.get("camera_model")})
    return {
        "date": date,
        "group": g_idx,
        "multi_vehicle_day": multi_vehicle,
        "producer": args.producer,
        "sequences": [e["id"] for e in grp],
        "sequence_signatures": [
            {"id": e["id"], "sample_photo": e.get("sample_photo"), "hood_rgb": (e.get("signature") or {}).get("hood_rgb"),
             "roof_rgb": (e.get("signature") or {}).get("roof_rgb")}
            for e in grp
        ],
        "sample_photos": [e["sample_photo"] for e in grp if e.get("sample_photo")][:2] or [f["id"] for f in picked[:2]],
        "camera_model": ", ".join(models) if models else None,
        "height": _trimmed_stats(par_heights, 3),
        "height_ranks": {r: par_by_rank.get(r, 0) for r in ("k+1", "k+2")},
        "pitch": _trimmed_stats(seam_pitches, 2),
        "seam_height": seam_height,
        "seam_detail": seam_detail,
        "mount_roll_detail": mount_roll_detail,
        "parallax_detail": parallax_detail,
        "slopes": {pid: [round(v, 3) for v in sl] for pid, (sl, _) in zones.items() if sl},
        "roll_mount": _trimmed_stats(mount_rolls, 2),
        "pitch_vert": _trimmed_stats(d_pitches, 2),
        "roll": _trimmed_stats(d_rolls, 2),
        "contrast": round(float(statistics.median(contrasts)), 3) if contrasts else None,
        "rejects": tally.data,
        "rtk": _trimmed_stats(rtk_heights, 3),
        "signature": sig,
    }


CACHE_VERSION = 8
CACHE_SETTINGS = ("max_photos", "target_vert", "parallax_pairs", "seam_photos", "mount_photos", "outline_photos", "max_seqs", "roll_share", "car_elev_min", "car_elev_max")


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
        sig = vehicle_signature(sd_samples, args.car_elev_min, args.car_elev_max)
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


def _tilt_of(day):
    """(valeur médiane, source) du tangage d'une unité : les raccords d'abord, les verticales à défaut."""
    for key, source in (("pitch", "raccords"), ("pitch_vert", "verticales")):
        med = (day.get(key) or {}).get("med")
        if med is not None:
            return med, source
    return None, None


def detect_break(prev_day, cur_day):
    """Liste des raisons de rupture détectées entre `prev_day` et `cur_day` (vide si compatibles). Le contour n'y entre pas
    (couleur, hauteur, tangage, roulis) ; le roulis du montage (symétrie du contour) y entre : écart d'au moins BREAK_MOUNT_ROLL_DEG."""
    reasons = []
    h0 = (prev_day.get("height") or {}).get("med")
    h1 = (cur_day.get("height") or {}).get("med")
    if h0 is not None and h1 is not None and abs(h1 - h0) >= BREAK_HEIGHT_M:
        reasons.append(f"hauteur ({h0:.2f} -> {h1:.2f} m)")
    (p0, s0), (p1, s1) = _tilt_of(prev_day), _tilt_of(cur_day)
    if p0 is not None and p1 is not None and s0 == s1 and abs(p1 - p0) >= BREAK_PITCH_DEG:
        reasons.append(f"tangage ({p0:+.2f}° -> {p1:+.2f}°)")
    r0 = (prev_day.get("roll") or {}).get("med")
    r1 = (cur_day.get("roll") or {}).get("med")
    if r0 is not None and r1 is not None and abs(r1 - r0) >= BREAK_ROLL_DEG:
        reasons.append(f"roulis ({r0:+.2f}° -> {r1:+.2f}°)")
    m0 = (prev_day.get("roll_mount") or {}).get("med")
    m1 = (cur_day.get("roll_mount") or {}).get("med")
    if m0 is not None and m1 is not None and abs(m1 - m0) >= BREAK_MOUNT_ROLL_DEG:
        reasons.append(f"roulis du montage ({m0:+.2f}° -> {m1:+.2f}°)")
    c0 = (prev_day.get("signature") or {}).get("hood_rgb")
    c1 = (cur_day.get("signature") or {}).get("hood_rgb")
    if c0 and c1 and chroma_distance(c0, c1) >= BREAK_CHROMA:
        reasons.append("couleur véhicule")
    rf0 = (prev_day.get("signature") or {}).get("roof_rgb")
    rf1 = (cur_day.get("signature") or {}).get("roof_rgb")
    if rf0 and rf1 and chroma_distance(rf0, rf1) >= BREAK_CHROMA:
        reasons.append("couleur toit arrière")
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


def _fr(value, digits=2):
    """Nombre signé à la française (« +0,25 »)."""
    return f"{value:+.{digits}f}".replace(".", ",")


def build_proposals(segments, producer, vehicle="Véhicule à identifier", camera="caméra 360°", outline=None, by_sequence=False, existing=None):
    """Génère des fiches candidates conformes à `donnees/profils-campagnes.json` et validées par `check_profiles`.

    Aucune valeur inventée : une grandeur (hauteur, roulis, tangage) sans mesure dans le segment reprend la valeur et l'incertitude
    de la fiche `existing` qui couvre le segment (dite dans `method`) ; sans fiche, une valeur par défaut à incertitude large
    (hauteur ±0,10 m, roulis ±1,5°) ou un tangage inconnu (None). Les grandeurs non mesurées sont listées dans `unmeasured`
    et signalées sur stderr. Le tangage vient des raccords (verticales à défaut). Le roulis est TOUJOURS celui de la fiche existante
    (le roulis du montage, mesuré par le contour, n'est pas le roulis par rapport à la route) ; le roulis du montage est cité dans
    `method` pour information. Le nom de contour vient de l'argument `outline`, sinon de la fiche existante qui couvre le segment."""
    existing = web_profils.CAMPAIGN_PROFILES if existing is None else existing
    proposals = []
    for idx, seg in enumerate(segments, 1):
        days = seg["days"]
        hs = [d["height"]["med"] for d in days if (d.get("height") or {}).get("med") is not None]
        h_stds = [d["height"]["std"] for d in days if (d.get("height") or {}).get("std") is not None]
        pitch_key = "pitch" if any((d.get("pitch") or {}).get("med") is not None for d in days) else "pitch_vert"
        ps = [d[pitch_key]["med"] for d in days if (d.get(pitch_key) or {}).get("med") is not None]
        p_stds = [d[pitch_key]["std"] for d in days if (d.get(pitch_key) or {}).get("std") is not None]
        mounts = [d["roll_mount"]["med"] for d in days if (d.get("roll_mount") or {}).get("med") is not None]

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
        roll, roll_sigma = _fallback(cover, "roll", "roulis", 0.0, 1.5, unmeasured, notes)
        if mounts:
            notes.append(f"roulis du montage mesuré {_fr(statistics.median(mounts))}° (contour, pour information : pas le roulis par rapport à la route)")
        if ps:
            pitch = round(float(statistics.median(ps)), 2)
            pitch_sigma = round(max(0.2 if pitch_key == "pitch" else 0.25, float(statistics.median(p_stds)) if p_stds else 0.3), 2)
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
        outline_name = outline or (cover or {}).get("outline")
        if not outline_name:
            notes.append("nom de contour non proposé : " + (f"la fiche {cover['id']} n'en a pas" if cover else "aucune fiche existante ne couvre le segment"))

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
                "parallaxe sur plan LiDAR HD (hauteur), tangage lu sur les raccords entre photos voisines"
                + ("" if pitch_key == "pitch" else " (sans mesure : verticales non fragiles vs LiDAR HD G5x16)")
                + ", couleur par séquence"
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
    print("\n| Date (grp) | Séq. | Hauteur | Tangage (raccords) | Roulis montage | Contraste sol | Tangage / roulis (verticales) | Capot / Toit RVB | RTK − sol | Témoin |")
    print("|---|---:|---:|---:|---:|---:|---|---|---:|---|")
    fmt_rgb = lambda c: ",".join(str(round(v)) for v in c) if c else "—"
    for r in sorted(reports, key=lambda x: (x["date"], x.get("group", 1))):
        tag = f"{r['date']} (g{r['group']})" if r.get("multi_vehicle_day") else r["date"]
        nseq = len(r.get("sequences") or [])
        hr = r.get("height_ranks") or {}
        h = (f"{r['height']['med']:.3f} m ±{r['height']['std']:.3f} (n={r['height']['n']} ; k+1 : {hr.get('k+1', 0)}, k+2 : {hr.get('k+2', 0)})"
             if r.get("height") else "—")
        p = f"{r['pitch']['med']:+.2f}° ±{r['pitch']['std']:.2f} (n={r['pitch']['n']})" if r.get("pitch") else "—"
        mo = f"{r['roll_mount']['med']:+.2f}° ±{r['roll_mount']['std']:.2f} (n={r['roll_mount']['n']})" if r.get("roll_mount") else "—"
        cv = f"{r['contrast']:.2f}" if r.get("contrast") is not None else "—"
        vert = " / ".join(f"{r[k]['med']:+.2f}° ±{r[k]['std']:.2f}" if r.get(k) else "—" for k in ("pitch_vert", "roll"))
        sig = r.get("signature") or {}
        col = f"{fmt_rgb(sig.get('hood_rgb'))} / {fmt_rgb(sig.get('roof_rgb'))}"
        rtk = f"{r['rtk']['med']:.3f} m" if r.get("rtk") else "—"
        wit = (r.get("sample_photos") or ["—"])[0]
        print(f"| {tag} | {nseq} | {h} | {p} | {mo} | {cv} | {vert} | {col} | {rtk} | `{wit}` |")

    print("\n### Photos et paires écartées (par mesure et par raison)")
    for r in sorted(reports, key=lambda x: (x["date"], x.get("group", 1))):
        tag = f"{r['date']} (g{r['group']})" if r.get("multi_vehicle_day") else r["date"]
        sh = r.get("seam_height")
        print(f"- **{tag}**" + (f" (hauteur des raccords : {sh['value']:.3f} m, {sh['source']})" if sh else ""))
        for measure, m in (r.get("rejects") or {}).items():
            why = ", ".join(f"{reason} : {n}" for reason, n in sorted(m["ecartes"].items(), key=lambda kv: -kv[1])) or "aucune"
            print(f"  - {measure} : {m['essais']} essai(s), {m['retenues']} retenu(s) ; écartés : {why}")

    print("\n### Détail par photo")
    for r in sorted(reports, key=lambda x: (x["date"], x.get("group", 1))):
        tag = f"{r['date']} (g{r['group']})" if r.get("multi_vehicle_day") else r["date"]
        print(f"- **{tag}**")
        slopes = r.get("slopes") or {}

        def sl(pid, slopes=slopes):
            if pid not in slopes:
                return "pente inconnue"
            return f"pente en long {100 * math.tan(math.radians(slopes[pid][0])):+.1f} %, dévers {100 * math.tan(math.radians(slopes[pid][1])):+.1f} %"

        for d in r.get("seam_detail") or []:
            print(f"  - tangage `{d['photo']}` : {d['pitch']:+.3f}° (hauteur {d['height']:.3f} m ; {sl(d['photo'])} ; voisines {', '.join(d['voisines'])})")
        for d in r.get("mount_roll_detail") or []:
            print(f"  - roulis du montage `{d['photo']}` : {d['roll']:+.3f}°")
        for d in r.get("parallax_detail") or []:
            print(f"  - hauteur {d['rang']} `{d['photo']}` : {d['height']:.3f} m (voisine `{d['voisine']}`)")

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
    p.add_argument("--max-photos", type=int, default=20, help="Photos échantillonnées par groupe")
    p.add_argument("--target-vert", type=int, default=8, help="Photos verticales non fragiles visées par groupe")
    p.add_argument("--parallax-pairs", type=int, default=36, help="Paires de parallaxe visées par groupe (photo suivante k+1 et celle d'après k+2)")
    p.add_argument("--seam-photos", type=int, default=30, help="Photos principales visées par groupe pour le tangage sur les raccords")
    p.add_argument("--mount-photos", type=int, default=8, help="Photos visées par groupe pour le roulis du montage (contour)")
    p.add_argument("--outline-photos", type=int, default=12, help="Photos SD par séquence pour la signature de couleur du véhicule")
    p.add_argument("--by-sequence", action="store_true", help="Génère des fiches avec le champ sequences même sans multi-véhicules")
    p.add_argument("--car-elev-min", type=float, default=-40.0, help="Élévation basse bande couleur carrosserie (°)")
    p.add_argument("--car-elev-max", type=float, default=-29.0, help="Élévation haute bande couleur carrosserie (°)")
    p.add_argument("--roll-share", type=float, default=calibration.LIDAR_ROLL_SHARE, help="Part du dévers en roulis")
    p.add_argument("--cache", default=str(DEFAULT_CACHE), help="Dossier de cache disque par journée")
    p.add_argument("--no-fetch", action="store_true", help="Relit uniquement le cache disque sans appel réseau")
    p.add_argument("--photos", nargs="+", metavar="UUID", help="Ne mesure que ces photos (tangage des raccords, roulis du montage, parallaxe avec la suivante), sans filtre de zone ni cache, et imprime le détail")
    p.add_argument("--propose", help="Chemin JSON des propositions (ou '-' pour stdout)")
    return p.parse_args(argv)


def run_photos(args, profiles):
    """Mode `--photos` : ne mesure que ces photos (sans filtre de zone ni cache) et imprime le détail par photo."""
    feats = []
    for pid in args.photos:
        data = _fetch_json(f"{args.api.rstrip('/')}/search?ids={pid}")
        found = (data.get("features") or [])
        if not found:
            print(f"Photo {pid} introuvable", file=sys.stderr)
            continue
        feats.append(found[0])
    if not feats:
        return 1
    host.decode_band = _decode_band
    date = str((feats[0].get("properties") or {}).get("datetime") or "")[:10] or "photos"
    grp = [{"id": "photos", "feats": feats, "signature": None, "sample_photo": feats[0]["id"], "camera_model": None}]
    geoid_grid = geoid.Grid((ROOT / "donnees" / "fr_ign_RAF20.tif").read_bytes())
    unit = _analyze_group(date, grp, 1, False, args, GeoRateLimiter(), geoid_grid, {}, load_reference_outlines(), profiles)
    print_report({date: []}, [unit], [], [])
    return 0


def main(argv=None):
    args = parse_args(argv)
    profiles = web_profils.load_profiles()

    if args.photos:
        return run_photos(args, profiles)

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
