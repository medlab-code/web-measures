#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Échelle en travers d'une photo de passage piéton, mesurée sur la vue du dessus rendue sur le relief LiDAR HD (ticket #77).

Contrôle indépendant de `tools/ajustement_fenetre.py` : les bandes d'un passage piéton font 0,50 m, avec des intervalles de 0,50 m, soit une
période de 1,00 m dans le sens travers. Une hauteur de caméra trop forte de x % allonge tout de x % ; un roulis faux rend la gauche différente
de la droite de la caméra.

Méthode :
1. La photo (et ses voisines pour le relief) est rendue en vue du dessus à 2 cm : 15 m devant et derrière la caméra, ±8 m en travers, avec
   les paramètres de montage voulus (fiche ou ajustement). Seul le sol vu entre -24° et -3° d'élévation et à 4 à 15 m de la caméra compte.
2. Par tranche de 2 m le long de la route (pas de 1 m), profil en travers moyen, séparément à gauche et à droite de la caméra.
3. Dans chaque fenêtre de profil de BANDS périodes (4 bandes entières à gauche, 3 à droite où le bord est près ; le motif occupe toute la fenêtre), période de la meilleure sinusoïde entre 0,8 et 1,2 m, un pic en butée étant rejeté
   (transformée de Fourier finement échantillonnée, fenêtre de Hann), gardée si cette sinusoïde explique au moins la moitié de la variance.
4. Échelle d'un côté = médiane des périodes gardées (en m ; 1,00 m attendu). Côté écarté s'il a moins de MIN_WINDOWS fenêtres gardées
   réparties sur au moins MIN_SLABS tranches.

Exemple :
    python3 tools/echelle_passages.py UUID [UUID…] [--ajustements fichier.json] [--png-dir dossier]
où `fichier.json` donne {"AAAA-MM-JJ": {"pitch": °, "roll": °, "height": m}} (roulis en convention des fiches) ; sans lui, seule la fiche.
"""

import argparse
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "py"))

import ajustement_fenetre as aj
import web_profils
from core import metadata, triangulation

calage = aj.calage

PERIOD = 1.0  # m : bande 0,50 m + intervalle 0,50 m
PERIOD_RANGE = (0.8, 1.2)  # m : période cherchée
ALONG = 15.0  # m : portée de la vue le long de la route, devant et derrière
HALF_WIDTH = 8.0  # m : demi-largeur de la vue
RES = 0.02  # m
SLAB, SLAB_STEP = 2.0, 1.0  # m : tranche le long de la route, pas des tranches
BANDS = {-1: 4, 1: 3}  # bandes entières exigées par côté (à droite, la voiture roule près du bord : 3)
WINDOW_STEP = 0.5  # m : pas des fenêtres de profil (largeur de la fenêtre : BANDS[côté] périodes)
NEAR_AXIS = 0.0  # m : le profil commence à cette distance de la caméra
MIN_VALID = 0.8  # part minimale de pixels valides dans une tranche pour qu'une ligne du profil compte
MIN_R2 = 0.5  # part de variance expliquée par la sinusoïde
MIN_QUARTER = 0.7  # amplitude minimale d'une partie de fenêtre par rapport à la plus forte
MIN_WINDOWS, MIN_SLABS = 6, 3
NEIGHBOURS = 3


def render_top(rig, k, res=RES, along=ALONG, half=HALF_WIDTH):
    """Vue du dessus de la photo `k` du `rig` : (image, valide), lignes = travers de -half (gauche) à +half (droite), colonnes = le long de
    la route de -along à +along (le cap de la photo). Pixels invalides (sol inconnu, véhicule, trop près ou trop loin) : NaN et faux."""
    psi = math.radians(rig.psi[k])
    a = np.arange(-along + res / 2, along, res)
    c = np.arange(-half + res / 2, half, res)
    ga, gc = np.meshgrid(a, c)
    e = rig.x[k] + ga * math.sin(psi) + gc * math.cos(psi)
    n = rig.y[k] + ga * math.cos(psi) - gc * math.sin(psi)
    pts = aj._ground_points(rig, e, n).reshape(-1, 3)
    az, el = rig.look(k, pts)
    r = np.hypot(pts[:, 0] - rig.x[k], pts[:, 1] - rig.y[k])
    pix = rig.sample(k, az, el)
    valid = (np.isfinite(pts[:, 2]) & np.isfinite(pix) & (el > aj.VEHICLE_ELEVATION) & (el < aj.EL_MAX)
             & (r >= aj.VIEW_RANGE[0]) & (r <= aj.VIEW_RANGE[1]))
    img = np.where(valid, pix, np.nan).reshape(ga.shape)
    return img, valid.reshape(ga.shape)


def quarters_even(profile, period, res=RES, parts=4):
    """Vrai si la sinusoïde de période `period` a, dans chacune des `parts` parties du profil, au moins MIN_QUARTER fois l'amplitude de la
    partie la plus forte : le motif occupe toute la fenêtre (toutes ses bandes entières), pas seulement une partie."""
    n = len(profile)
    x = (np.arange(n) + 0.5) * res
    ph = 2 * np.pi * x / period
    amps = []
    for q in range(parts):
        sl = slice(q * n // parts, (q + 1) * n // parts)
        basis = np.stack([np.cos(ph[sl]), np.sin(ph[sl]), np.ones(sl.stop - sl.start)], axis=1)
        coef, *_ = np.linalg.lstsq(basis, profile[sl], rcond=None)
        amps.append(math.hypot(coef[0], coef[1]))
    return min(amps) >= MIN_QUARTER * max(amps)


def window_period(profile, res=RES, period_range=PERIOD_RANGE):
    """(période en m, part de variance expliquée) de la meilleure sinusoïde d'un profil sans trou (fenêtre de Hann), ou (None, 0)."""
    n = len(profile)
    x = (np.arange(n) + 0.5) * res
    w = np.hanning(n)
    f = profile - np.average(profile, weights=w)
    sst = float(np.sum(w * f * f))
    if sst < 1e-9:
        return None, 0.0
    periods = np.arange(period_range[0], period_range[1] + 1e-9, 0.002)
    best = (None, 0.0)
    for p in periods:
        ph = 2 * np.pi * x / p
        basis = np.stack([np.cos(ph), np.sin(ph)], axis=1)
        sw = np.sqrt(w)
        coef, *_ = np.linalg.lstsq(basis * sw[:, None], f * sw, rcond=None)
        sse = float(np.sum(w * (f - basis @ coef) ** 2))
        r2 = 1.0 - sse / sst
        if r2 > best[1]:
            best = (float(p), r2)
    if best[0] is not None and (best[0] <= period_range[0] + 0.004 or best[0] >= period_range[1] - 0.004):
        return None, 0.0  # pic en butée : pas une mesure (période hors de la plage ou harmonique)
    return best


def side_scale(img, valid, side, res=RES):
    """Échelle d'un côté (`side` -1 gauche, +1 droite) de la caméra. Rend {scale (période médiane en m), spread (écart interquartile),
    windows, slabs, ok, reason}."""
    ny, nx = img.shape
    centre = ny / 2.0
    rows = np.arange(ny)
    lo = round(centre + (NEAR_AXIS if side > 0 else -HALF_WIDTH) / res)
    hi = round(centre + (HALF_WIDTH if side > 0 else -NEAR_AXIS) / res)
    rows = rows[lo:hi]
    slab, step = round(SLAB / res), round(SLAB_STEP / res)
    nb = BANDS[side]
    win, wstep = round(nb * PERIOD / res), round(WINDOW_STEP / res)
    periods, slabs = [], set()
    for s0 in range(0, nx - slab + 1, step):
        block = img[rows, s0:s0 + slab]
        ok_rows = valid[rows, s0:s0 + slab].mean(axis=1) >= MIN_VALID
        masked = np.where(valid[rows, s0:s0 + slab], block, np.nan)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            prof = np.where(ok_rows, np.nanmean(masked, axis=1), np.nan)
        for w0 in range(0, len(prof) - win + 1, wstep):
            seg = prof[w0:w0 + win]
            if not np.isfinite(seg).all():
                continue
            p, r2 = window_period(seg, res)
            if p is not None and r2 >= MIN_R2 and quarters_even(seg, p, res, nb):
                periods.append(p)
                slabs.add(s0)
    out = {"windows": len(periods), "slabs": len(slabs), "scale": None, "spread": None}
    if len(periods) < MIN_WINDOWS or len(slabs) < MIN_SLABS:
        out.update(ok=False, reason=f"moins de {nb} bandes entières périodiques ({len(periods)} fenêtres sur {len(slabs)} tranches)")
        return out
    q1, q3 = np.percentile(periods, [25, 75])
    out.update(ok=True, reason="", scale=float(np.median(periods)) / PERIOD, spread=float(q3 - q1) / PERIOD)
    return out


def measure(rig, k, res=RES):
    """Échelles gauche et droite de la photo `k` du `rig` : ({"left": …, "right": …}, image de la vue du dessus)."""
    img, valid = render_top(rig, k, res)
    return {"left": side_scale(img, valid, -1, res), "right": side_scale(img, valid, +1, res)}, img


def mean_scale(sides):
    """Moyenne des échelles des côtés retenus, ou None."""
    vals = [s["scale"] for s in sides.values() if s["ok"]]
    return float(np.mean(vals)) if vals else None


def load_photo(api, uuid, cache, geo, profiles):
    """(fiche STAC, rig prêt à mesurer, profil) de la photo `uuid` : le relief est lu sous elle et ses voisines (±NEIGHBOURS)."""
    data = calage._fetch_json(f"{api.rstrip('/')}/search?ids={uuid}")
    found = data.get("features") or []
    if not found:
        return None
    feat = found[0]
    items = aj.cached_items(api, feat["collection"], cache)
    index = {f["id"]: k for k, f in enumerate(items)}
    if uuid not in index:
        return None
    k = index[uuid]
    near = [f for f in items[max(0, k - NEIGHBOURS):k + NEIGHBOURS + 1] if calage._lonlat(f) is not None]
    origin = calage._lonlat(near[0])
    pos = [triangulation.local(*calage._lonlat(f), *origin) for f in near]
    terrain = aj.load_terrain(pos, origin, geo, cache)
    here = near.index(next(f for f in near if f["id"] == uuid))
    img, rows = aj.load_image_band(feat, cache)  # bande utile seule (recadré du cache, HD découpée ou tuiles) : Rig.sample garde le reste invisible
    heading = metadata.item_heading(feat)
    if img is None or heading is None:
        return None
    photo = {"id": uuid, "x": pos[here][0], "y": pos[here][1], "heading": heading, "image": img, "rows": rows}
    return feat, photo, terrain, web_profils.profile_of(feat, profiles)


def run_photo(feat, photo, terrain, params):
    """Mesure une photo avec le montage `params` {pitch, roll, height} : ({"left", "right"}, vue du dessus)."""
    rig = aj.Rig([photo], terrain, params["pitch"], params["roll"], params["height"])
    if not rig.usable():
        return None, None
    return measure(rig, 0)


def _cell(side):
    if not side["ok"]:
        return f"écarté ({side['windows']} fen.)"
    return f"{aj._fr(side['scale'], 3)} (±{aj._fr(side['spread'], 3)}, {side['windows']} fen.)"


def main(argv=None):
    p = argparse.ArgumentParser(description="Échelle en travers des passages piétons sur la vue du dessus (ticket #77).")
    p.add_argument("photos", nargs="+", metavar="UUID")
    p.add_argument("--api", default=calage.DEFAULT_API)
    p.add_argument("--ajustements", help="JSON {AAAA-MM-JJ: {pitch, roll, height}} : montage de l'ajustement commun, par journée")
    p.add_argument("--png-dir", help="Dossier des vues du dessus (PNG)")
    p.add_argument("--cache", default=str(aj.DEFAULT_CACHE))
    args = p.parse_args(argv)
    fits = json.loads(Path(args.ajustements).read_text(encoding="utf-8")) if args.ajustements else {}
    profiles = web_profils.load_profiles()
    geo = calage.GeoRateLimiter()
    cache = Path(args.cache)
    print("| photo | date | gauche (fiche) | droite (fiche) | moyenne (fiche) | gauche (ajust.) | droite (ajust.) | moyenne (ajust.) |\n|---|---|---|---|---|---|---|---|")
    for uuid in args.photos:
        try:
            loaded = load_photo(args.api, uuid, cache, geo, profiles)
        except Exception as exc:  # noqa: BLE001
            print(f"| {uuid} | — | erreur {type(exc).__name__} : {exc} |||||||")
            continue
        if loaded is None:
            print(f"| {uuid} | — | photo introuvable ou sans cap |||||||")
            continue
        feat, photo, terrain, profile = loaded
        day = str((feat.get("properties") or {}).get("datetime") or "")[:10]
        pitch0, _ = web_profils.pitch_of(profile)
        sheet = {"pitch": pitch0, "roll": float((profile or {}).get("roll") or 0.0), "height": float(profile["height"]) if profile else 1.95}
        cells = []
        for label, params in (("fiche", sheet), ("ajust", fits.get(uuid) or fits.get(day))):
            if params is None:
                cells += ["—", "—", "—"]
                continue
            sides, img = run_photo(feat, photo, terrain, params)
            if sides is None:
                cells += ["terrain incomplet", "—", "—"]
                continue
            mean = mean_scale(sides)
            cells += [_cell(sides["left"]), _cell(sides["right"]), aj._fr(mean, 3)]
            if args.png_dir:
                Path(args.png_dir).mkdir(parents=True, exist_ok=True)
                arr = np.nan_to_num(img, nan=0.0)
                Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(Path(args.png_dir) / f"{uuid}-{label}.png")
        print(f"| {uuid} | {day} | " + " | ".join(cells) + " |")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
