#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ajustement commun des raccords sur une fenêtre de photos consécutives (ticket #77).

Remplace la lecture indirecte du tangage (terme d'échelle des raccords, `learnPitch` de `src/dessus.js`, coefficient empirique,
sol plan) par un ajustement direct : le tangage et le roulis du montage (communs à toute la fenêtre) sont les inconnues d'un
moindres carrés sur des correspondances de points du sol vus par deux photos, avec le relief LiDAR HD réel.

Méthode :
1. Fenêtre : 5 à 7 photos consécutives d'une séquence (25 à 35 m), positions GPS en mètres locaux (origine : la première photo),
   caps, panoramas équirectangulaires en niveaux de gris.
2. Terrain : grille LiDAR HD au pas de 1 m dans un couloir de ±12 m autour de la trajectoire, interpolée en bilinéaire
   (`Terrain`) ; `intersect_ground` croise un rayon avec ce relief (plan local puis itérations de Newton).
3. Correspondances : pour chaque paire (i, j) à 2 à 16 m l'une de l'autre, les deux photos sont rendues en vue du dessus sur
   le relief avec les paramètres courants (zone vue à 4 à 15 m de chacune, couloir de ±6 m, 3 cm), filtrées passe-haut, puis
   appariées par blocs (corrélation normalisée par FFT, parabole sous-pixel, vérification aller-retour). Chaque correspondance
   devient une observation FIXE : direction du pixel dans l'image i, direction du pixel dans l'image j. Le bas du panorama
   (élévation sous -24°, contour du véhicule : `OUTLINES` de `src/dessus-terrain.js` ne monte pas plus haut que -24,3°) est ignoré.
4. Inconnues : tangage et roulis du montage (convention des profils) ; pour chaque photo sauf la première, décalage est et nord
   (a priori ±3 cm) et cap (±0,5°) ; en option la hauteur de caméra commune. Résidu d'une observation : écart horizontal entre
   les points où les deux rayons croisent le relief. Gauss-Newton, jacobienne numérique, poids de Huber, a priori en
   pseudo-observations, 10 itérations au plus.
5. Attitude de la photo i : `expected_up` de `tools/calage-campagne.py` (pentes LiDAR sous la photo, tangage et roulis du montage
   communs), donc le véhicule suit la route.
6. Deux tours : les correspondances sont refaites avec les paramètres du premier ajustement, puis la fenêtre est réajustée.

Refus (`ok` faux, `reason`) : moins de 30 observations, observations d'un seul côté (devant ou derrière le milieu de la paire),
étendue des distances inférieure à 3 m, incertitude du tangage au-dessus de 0,3°, incertitude du roulis au-dessus de 0,5°, écart
robuste des observations au-dessus de 13 cm : 1,4826 x médiane des |composantes| des résidus horizontaux (les fausses correspondances
lointaines, que Huber pondère, gonflent le rms brut mais pas cet écart). Le résultat donne aussi le rms brut, la part d'observations
aberrantes (poids de Huber < 1) et le rms brut et robuste par tranche de distance (`bands`).

Convention du roulis : celle des fiches de campagne (`donnees/profils-campagnes.json`, `web_pose.roulis_vehicule_depuis_camera`) :
positif = véhicule penché à DROITE (côté droit plus bas, vu dans le sens de la marche). Le cœur (`tilt_components`) compte l'inverse
(positif = caméra penchée à gauche) ; la conversion est dans `expected_up` (`0 - roulis de la fiche`), par où le roulis de ce module
entre dans le modèle : il est donc rendu tel quel, sans conversion supplémentaire, dans la convention de la fiche. Le tangage est
positif = caméra penchée vers l'avant (cœur et fiche concordent).

Exemples :
    python3 tools/ajustement_fenetre.py --day 2025-06-24 --windows 8 [--sd | --bande] [--free-height]
    python3 tools/ajustement_fenetre.py --photos UUID [UUID…]
    python3 tools/ajustement_fenetre.py --by-sequence --day 2025-06-24 [--day 2025-07-10 …] --out DOSSIER [--jobs 3]

Profil par séquence (`--by-sequence`, hauteur libre) : la caméra est posée à la main sur le toit (ventouses), sans calage précis, et
refixée probablement chaque jour : la hauteur dépend peu de la pose (elle est mise en commun par véhicule), le tangage et le roulis
changent à chaque pose. Pour chaque séquence des journées données : des fenêtres réparties sur toute sa longueur (min(12, longueur / 35 m),
au moins 4 visées), mêmes filtres de zone et refus que ci-dessus ; médiane pondérée du tangage et du roulis, écart-type entre fenêtres et
erreur de la moyenne. Moins de 4 fenêtres retenues : séquence « insuffisante », elle prend la valeur de sa journée (toutes les séquences
du jour du même véhicule), à défaut la fiche actuelle. Une repose est détectée entre deux séquences successives d'un même jour quand
|Δtangage| > max(0,15°, 3·√(e1² + e2²)) (e : erreur de la moyenne) ; le roulis n'y entre pas : bruité par séquence (écart-type entre
fenêtres de 0,3 à 0,7°), il ne ferait que couper les groupes à tort. Les séquences successives compatibles forment un groupe, dont le
tangage est la moyenne pondérée des séquences et le roulis la moyenne pondérée (1 / sigma²) de toutes les fenêtres retenues du groupe, avec
l'erreur de la moyenne (écart-type entre fenêtres / √n). Sortie : `sortie.md` et `propositions-sequences.json` (fiches à clé `sequences`, au format de
`donnees/profils-campagnes.json`, jamais écrites dans ce fichier). `--jobs N` (défaut 3) : N journées en parallèle (processus) ; un seul
limiteur de débit Géoplateforme est partagé entre eux, et l'échéance `--max-minutes` est commune.
"""

import argparse
import bisect
import concurrent.futures
import datetime
import hashlib
import importlib.util
import io
import itertools
import json
import math
import multiprocessing
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

import web_profils
from core import calibration, metadata, roads, triangulation


def _load_calage():
    spec = importlib.util.spec_from_file_location("calage_campagne", ROOT / "tools" / "calage-campagne.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


calage = _load_calage()

DEFAULT_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "web-measures" / "ajustement-fenetre"
TERRAIN_STEP = 1.0  # m : maille du terrain
TERRAIN_REACH = 12.0  # m : couloir autour de la trajectoire
RAY_RANGE = 18.0  # m : portée horizontale d'un rayon vers le sol
NEWTON_ITERATIONS = 8
PAIR_GAP = (2.0, 16.0)  # m : écart entre deux photos d'une paire
VIEW_RANGE = (4.0, 15.0)  # m : distance au sol à chacune des deux caméras
VIEW_HALF_WIDTH = 6.0  # m : couloir de la vue du dessus
VIEW_RES = 0.03  # m : maille de la vue du dessus
VEHICLE_ELEVATION = -24.0  # degrés : sous cette élévation, le véhicule (OUTLINES) peut cacher le sol
EL_MAX = -3.0  # degrés : au-dessus de cette élévation, ce n'est plus le sol proche (seule la bande EL_MAX à VEHICLE_ELEVATION est lue)
BAND_MARGIN_PX = 2  # lignes ajoutées de part et d'autre de la bande (interpolation bilinéaire et sécurité)
TILE_WORKERS = 8  # téléchargements de tuiles en parallèle (au plus)
MIN_FREE_BYTES = 3 * 1024 ** 3  # règle de l'auteur : toujours au moins 3 Go libres sur le disque du cache (sinon sa session plante)
BLOCK, SEARCH, BLOCK_STEP = 1.44, 1.2, 0.6  # m : bloc, recherche de part et d'autre, pas des blocs (48, 40 et 20 px à 3 cm)
MIN_NCC = 0.4
ROUND_TRIP_PX = 2.0
MIN_BLOCK_VALID = 0.75  # part minimale d'un bloc dans la zone vue des deux photos (la zone commune est étroite)
MIN_TEXTURE = 1e-3  # écart-type minimal d'un bloc (niveaux de gris) pour qu'il compte
PRIOR_POSITION = 0.03  # m
PRIOR_HEADING = 0.5  # degrés
PRIOR_ATTITUDE = 5.0  # degrés : a priori très lâche sur le montage, seulement pour garder la matrice inversible
PRIOR_HEIGHT = 0.3  # m (hauteur libre)
HUBER_K = 1.5
MIN_SIGMA = 0.005  # m : plancher de l'écart-type robuste des résidus
CORRELATION_INFLATION = 4.0  # variance multipliée : les blocs se recouvrent (pas de 20 px pour 48), les paires partagent des photos
MIN_OBS = 30
MIN_SIDE = 5
MIN_SIDE_SHARE = 0.05
MIN_SPREAD = 3.0  # m
MAX_SIGMA_PITCH = 0.3  # degrés
MAX_SIGMA_ROLL = 0.5  # degrés
MAX_RMS = 0.13  # m : écart robuste des observations (1,4826 x médiane des |composantes| des résidus) ; au-delà, le modèle ne tient pas ; plancher réel de 8 à 17 cm de cause inconnue
RMS_BANDS = ((5.0, 8.0), (8.0, 11.0), (11.0, 14.0))  # m : tranches de distance du détail des résidus
MAX_SLOPE_PCT = calage.MAX_SLOPE_PCT
MAX_CROSS_PCT = calage.MAX_CROSS_PCT
WINDOW_MIN_STEP = 4.0  # m : photos plus proches l'une de l'autre sautées pour que la fenêtre couvre 25 à 35 m
WINDOW_PHOTOS = (5, 7)
WINDOW_SPAN = 28.0  # m
SEQ_MIN_WINDOWS = 4  # fenêtres retenues au moins, faute de quoi la séquence est « insuffisante »
SEQ_MAX_WINDOWS = 12
SEQ_WINDOW_LENGTH = 35.0  # m de séquence par fenêtre visée
SEQ_EXTEND_FACTOR = 2  # volume maximal d'une séquence : si trop peu de fenêtres sont retenues, la grille de candidates est affinée jusqu'à ce facteur
SEQ_CANDIDATE_LENGTH = 30.0  # m : écart minimal entre deux fenêtres candidates (elles ne se recouvrent guère)
REPOSE_PITCH, REPOSE_FACTOR = 0.15, 3.0  # degrés ; facteur de l'erreur de la moyenne
ATTITUDE_ROUND = 0.05  # degrés : arrondi du tangage et du roulis des fiches proposées
SEM_FLOOR = 0.02  # degrés : plancher de l'erreur de la moyenne dans les pondérations
PITCH_SIGMA_FLOOR, ROLL_SIGMA_FLOOR = 0.1, 0.2  # degrés : planchers des sigma des fiches proposées


# --- Terrain -------------------------------------------------------------------------------------------------------------------

class Terrain:
    """Relief en grille régulière (mètres locaux) : `z[iy, ix]` est l'altitude en (x0 + ix pas, y0 + iy pas) ; NaN si inconnue."""

    def __init__(self, x0, y0, step, z):
        self.x0, self.y0, self.step = float(x0), float(y0), float(step)
        self.z = np.asarray(z, dtype=np.float64)

    @classmethod
    def from_function(cls, func, xmin, xmax, ymin, ymax, step=TERRAIN_STEP):
        xs = np.arange(math.floor(xmin / step), math.ceil(xmax / step) + 1) * step
        ys = np.arange(math.floor(ymin / step), math.ceil(ymax / step) + 1) * step
        gx, gy = np.meshgrid(xs, ys)
        return cls(xs[0], ys[0], step, func(gx, gy))

    def height(self, x, y, gradient=False):
        """Altitude bilinéaire en (x, y) (NaN hors grille ou près d'un nœud inconnu) ; avec `gradient`, rend aussi (dz/dx, dz/dy)."""
        x, y = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
        ny, nx = self.z.shape
        fx, fy = (x - self.x0) / self.step, (y - self.y0) / self.step
        with np.errstate(invalid="ignore"):
            ix, iy = np.floor(fx), np.floor(fy)
            inside = (ix >= 0) & (ix < nx - 1) & (iy >= 0) & (iy < ny - 1)
        ix = np.where(inside, ix, 0).astype(np.int64)
        iy = np.where(inside, iy, 0).astype(np.int64)
        tx, ty = fx - ix, fy - iy
        z00, z10 = self.z[iy, ix], self.z[iy, ix + 1]
        z01, z11 = self.z[iy + 1, ix], self.z[iy + 1, ix + 1]
        z = (z00 * (1 - tx) + z10 * tx) * (1 - ty) + (z01 * (1 - tx) + z11 * tx) * ty
        z = np.where(inside, z, np.nan)
        if not gradient:
            return z
        gx = ((z10 - z00) * (1 - ty) + (z11 - z01) * ty) / self.step
        gy = ((z01 - z00) * (1 - tx) + (z11 - z10) * tx) / self.step
        return z, np.where(inside, gx, np.nan), np.where(inside, gy, np.nan)


class PlaneTerrain:
    """Sol plan horizontal d'altitude `z0` (comparaison avec le relief réel)."""

    def __init__(self, z0=0.0):
        self.z0 = float(z0)

    def height(self, x, y, gradient=False):
        z = np.full(np.broadcast(np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)).shape, self.z0)
        return (z, np.zeros_like(z), np.zeros_like(z)) if gradient else z


def _intersect(origins, directions, terrain, max_range=RAY_RANGE, iterations=NEWTON_ITERATIONS):
    """Points (n, 3) où les rayons `origins` + t `directions` (tableaux (n, 3)) croisent `terrain` (NaN sans croisement à moins de
    `max_range` m en horizontal). Départ sur le plan horizontal de l'altitude du terrain sous l'origine, puis Newton."""
    o = np.asarray(origins, dtype=np.float64).reshape(-1, 3)
    d = np.asarray(directions, dtype=np.float64).reshape(-1, 3)
    d = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-12)
    dz = d[:, 2]
    dh = np.hypot(d[:, 0], d[:, 1])
    with np.errstate(invalid="ignore", divide="ignore"):
        z0 = terrain.height(o[:, 0], o[:, 1])
        t = np.where(dz < -1e-6, (z0 - o[:, 2]) / dz, np.nan)
        t_max = max_range / np.maximum(dh, 1e-9) * 1.5
        for _ in range(iterations):
            tc = np.clip(t, 0.0, t_max)
            z, gx, gy = terrain.height(o[:, 0] + tc * d[:, 0], o[:, 1] + tc * d[:, 1], gradient=True)
            f = o[:, 2] + tc * dz - z
            fp = dz - (gx * d[:, 0] + gy * d[:, 1])
            t = np.where(np.abs(fp) > 1e-6, tc - f / fp, np.nan)
        tc = np.clip(t, 0.0, t_max)
        z = terrain.height(o[:, 0] + tc * d[:, 0], o[:, 1] + tc * d[:, 1])
        f = o[:, 2] + tc * dz - z
        ok = np.isfinite(t) & np.isfinite(f) & (np.abs(f) < 2e-3) & (t > 0) & (t * dh <= max_range)
    pts = o + t[:, None] * d
    pts[~ok] = np.nan
    return pts


def intersect_ground(origin, direction, terrain):
    """Croisement d'un rayon (origine et direction en mètres locaux, haut = +z) avec le relief `terrain` : (x, y, z), ou None si
    le rayon ne descend pas ou ne touche pas le sol à moins de 18 m (en horizontal) ; avec des tableaux (n, 3), rend un tableau
    (n, 3) (NaN sans croisement)."""
    o, d = np.asarray(origin, dtype=np.float64), np.asarray(direction, dtype=np.float64)
    if o.ndim == 1 and d.ndim == 1:
        pt = _intersect(o[None, :], d[None, :], terrain)[0]
        return None if np.isnan(pt).any() else (float(pt[0]), float(pt[1]), float(pt[2]))
    o, d = np.broadcast_arrays(o, d)
    return _intersect(o, d, terrain).reshape(o.shape)


def window_slopes(terrain, x, y, heading):
    """(pente en long, dévers) en degrés du plan ajusté par `calibration.lidar_slopes` sous la photo (x, y, cap), ou None."""
    h = math.radians(heading)
    gx = np.array([x + a * math.sin(h) + c * math.cos(h) for a, c in calibration.LIDAR_GRID])
    gy = np.array([y + a * math.cos(h) - c * math.sin(h) for a, c in calibration.LIDAR_GRID])
    z = terrain.height(gx, gy)
    return calibration.lidar_slopes([None if not math.isfinite(v) else float(v) for v in z])


# --- Images ----------------------------------------------------------------------------------------------------------------------

def _bilinear(img, x, y, wrap_x=True):
    """Valeur bilinéaire de `img` aux coordonnées continues (x, y) (le centre du pixel (0, 0) est en (0, 0)) ; x boucle sur la largeur
    (panorama), NaN hors de la hauteur."""
    h, w = img.shape
    x0, y0 = np.floor(x), np.floor(y)
    tx, ty = (x - x0).astype(np.float32), (y - y0).astype(np.float32)
    with np.errstate(invalid="ignore"):  # coordonnées NaN (rayon sans croisement) : hors image
        y0 = y0.astype(np.int64)
        out_of_range = (y0 < 0) | (y0 >= h - 1)
        y0 = np.clip(y0, 0, h - 2)
        x0 = x0.astype(np.int64)
    xa, xb = (x0 % w, (x0 + 1) % w) if wrap_x else (np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1))
    v = ((img[y0, xa].astype(np.float32) * (1 - tx) + img[y0, xb].astype(np.float32) * tx) * (1 - ty)
         + (img[y0 + 1, xa].astype(np.float32) * (1 - tx) + img[y0 + 1, xb].astype(np.float32) * tx) * ty)
    return np.where(out_of_range, np.nan, v)


def _highpass(p, valid, res):
    """Passe-haut de la vue du dessus : moyenne de 3 px moins moyenne à grande échelle (0,4 m) ; hors zone valide : 0."""
    fill = float(np.mean(p[valid])) if valid.any() else 0.0
    q = np.where(valid, p, fill).astype(np.float32)
    big = max(4, round(0.4 / res))
    g = calage._box_filter_2d(q, 1) - calage._box_filter_2d(q, big)
    return np.where(valid, g, 0.0).astype(np.float32)


def _integral(a):
    s = np.zeros((a.shape[0] + 1, a.shape[1] + 1), dtype=np.float64)
    s[1:, 1:] = np.cumsum(np.cumsum(a, axis=0, dtype=np.float64), axis=1)
    return s


def _rect_sums(integral, y0, x0, size_y, size_x):
    """Sommes sur les rectangles dont le coin haut-gauche est (y0, x0) (tableaux de même forme)."""
    return integral[y0 + size_y, x0 + size_x] - integral[y0, x0 + size_x] - integral[y0 + size_y, x0] + integral[y0, x0]


def match_blocks(a, b, centres, block, search):
    """Corrélation normalisée par blocs : le bloc de `a` (côté `block` px) centré en chaque (cx, cy) entier est cherché dans `b` à
    `search` px de part et d'autre (FFT, puis parabole sous-pixel). Rend (sx, sy, ncc) : décalage dans `b` du centre du bloc, en pixels
    (ncc -1 : bloc sans texture ou hors image). Les centres doivent laisser `block / 2 + search` px de marge."""
    centres = np.asarray(centres, dtype=np.int64).reshape(-1, 2)
    n = len(centres)
    sx = np.zeros(n)
    sy = np.zeros(n)
    ncc = np.full(n, -1.0)
    if n == 0:
        return sx, sy, ncc
    h, w = block // 2, block // 2 + search
    win = block + 2 * search
    size = 1 << max(1, (win - 1).bit_length())
    i1, i2 = _integral(b), _integral(b.astype(np.float64) ** 2)
    ar_t, ar_w = np.arange(block), np.arange(win)
    area = float(block * block)
    for k0 in range(0, n, 64):
        cx, cy = centres[k0:k0 + 64, 0], centres[k0:k0 + 64, 1]
        tpl = a[(cy - h)[:, None, None] + ar_t[None, :, None], (cx - h)[:, None, None] + ar_t[None, None, :]].astype(np.float64)
        tpl -= tpl.mean(axis=(1, 2), keepdims=True)
        norm_t = np.sqrt((tpl ** 2).sum(axis=(1, 2)))
        good = norm_t > MIN_TEXTURE * block
        wnd = np.zeros((len(cx), size, size))
        wnd[:, :win, :win] = b[(cy - w)[:, None, None] + ar_w[None, :, None], (cx - w)[:, None, None] + ar_w[None, None, :]]
        tp = np.zeros((len(cx), size, size))
        tp[:, :block, :block] = tpl
        corr = np.fft.irfft2(np.fft.rfft2(wnd) * np.conj(np.fft.rfft2(tp)), s=(size, size))[:, :2 * search + 1, :2 * search + 1]
        oy, ox = np.meshgrid(np.arange(2 * search + 1), np.arange(2 * search + 1), indexing="ij")
        y0 = (cy - w)[:, None, None] + oy[None]
        x0 = (cx - w)[:, None, None] + ox[None]
        s1 = _rect_sums(i1, y0, x0, block, block)
        s2 = _rect_sums(i2, y0, x0, block, block)
        var = np.maximum(s2 - s1 * s1 / area, 1e-9)
        score = corr / (norm_t[:, None, None] * np.sqrt(var) + 1e-12)
        flat = score.reshape(len(cx), -1)
        best = flat.argmax(axis=1)
        by, bx = np.divmod(best, 2 * search + 1)
        for m in range(len(cx)):
            if not good[m]:
                continue
            c = score[m]
            yb, xb = int(by[m]), int(bx[m])
            fx, fy = float(xb), float(yb)
            if 0 < xb < 2 * search:
                dd = c[yb, xb - 1] - 2 * c[yb, xb] + c[yb, xb + 1]
                if dd < -1e-12:
                    fx += max(-0.5, min(0.5, (c[yb, xb - 1] - c[yb, xb + 1]) / (2 * dd)))
            if 0 < yb < 2 * search:
                dd = c[yb - 1, xb] - 2 * c[yb, xb] + c[yb + 1, xb]
                if dd < -1e-12:
                    fy += max(-0.5, min(0.5, (c[yb - 1, xb] - c[yb + 1, xb]) / (2 * dd)))
            sx[k0 + m], sy[k0 + m], ncc[k0 + m] = fx - search, fy - search, float(c[yb, xb])
    return sx, sy, ncc


# --- Modèle de la fenêtre -----------------------------------------------------------------------------------------------------------

class Rig:
    """Photos de la fenêtre et état courant : positions et caps corrigés, tangage et roulis du montage, hauteur de caméra.

    `photos` : liste de {"id", "x", "y" (m locaux), "heading" (°), "image" (niveaux de gris, tableau 2D)}."""

    def __init__(self, photos, terrain, pitch=0.0, roll=0.0, height=1.95, roll_share=calibration.LIDAR_ROLL_SHARE, use_slopes=True,
                 offsets=None):
        self.photos = photos
        # Termes dynamiques : (écarts de tangage, écarts de roulis) par photo en degrés, ajoutés au tangage et au roulis globaux ; None = aucun
        # (comportement d'avant, au bit près).
        self.offsets = None if offsets is None else (np.asarray(offsets[0], dtype=np.float64), np.asarray(offsets[1], dtype=np.float64))
        self.terrain = terrain
        self.n = len(photos)
        self.given_x = np.array([p["x"] for p in photos], dtype=np.float64)
        self.given_y = np.array([p["y"] for p in photos], dtype=np.float64)
        self.given_psi = np.array([p["heading"] for p in photos], dtype=np.float64)
        self.x, self.y, self.psi = self.given_x.copy(), self.given_y.copy(), self.given_psi.copy()
        self.zt = terrain.height(self.given_x, self.given_y)
        self.pitch, self.roll, self.height = float(pitch), float(roll), float(height)
        self.roll_share = roll_share
        self.slopes = []
        for k in range(self.n):
            sl = window_slopes(terrain, self.given_x[k], self.given_y[k], self.given_psi[k]) if use_slopes else (0.0, 0.0)
            self.slopes.append(sl)

    def usable(self):
        return all(np.isfinite(self.zt)) and all(s is not None for s in self.slopes)

    def matrix(self, k, pitch, roll, psi):
        """Matrice 3x3 (repère vrai est-nord-haut -> repère de la photo k) pour ce montage et ce cap (plus les écarts dynamiques de la photo k)."""
        if self.offsets is not None:
            pitch, roll = pitch + self.offsets[0][k], roll + self.offsets[1][k]
        up = calage.expected_up(self.slopes[k], psi, {"pitch": pitch, "pitch_sigma": 0.0, "roll": roll}, self.roll_share)
        return calage._rotation_matrix(up)

    def look(self, k, pts):
        """(azimut relatif au cap en degrés, élévation en degrés) de points du monde (n, 3) vus de la photo k (état courant)."""
        m = self.matrix(k, self.pitch, self.roll, self.psi[k])
        cam = np.array([self.x[k], self.y[k], self.zt[k] + self.height])
        v = (pts - cam) @ m.T
        v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        az = np.degrees(np.arctan2(v[:, 0], v[:, 1])) - self.psi[k]
        return (az + 180.0) % 360.0 - 180.0, np.degrees(np.arcsin(np.clip(v[:, 2], -1, 1)))

    def sample(self, k, az, el):
        """Niveau de gris de la photo k dans la direction (az, el) ; NaN hors de l'image et, si la photo ne porte qu'une bande de lignes
        (`photo["rows"]` = (première, dernière) ligne valides, incluses), pour tout point dont une des deux lignes de l'interpolation bilinéaire
        sort de la bande : jamais lu comme du noir."""
        photo = self.photos[k]
        img = photo["image"]
        h, w = img.shape
        u = (az / 360.0 + 0.5) % 1.0 * w - 0.5
        v = (0.5 - el / 180.0) * h - 0.5
        out = _bilinear(img, u, v)
        rows = photo.get("rows")
        if rows is not None:
            with np.errstate(invalid="ignore"):
                y0 = np.floor(v)
                out = np.where((y0 >= rows[0]) & (y0 + 1 <= rows[1]), out, np.nan)
        return out


def _ground_points(rig, e, n):
    return np.stack([e, n, rig.terrain.height(e, n)], axis=-1)


def collect_observations(rig, res=VIEW_RES):
    """Correspondances de toutes les paires de la fenêtre (état courant du `rig`) : dictionnaire de tableaux (une ligne par
    observation) {i, j, az_i, el_i, az_j, el_j, t (position le long de la fenêtre par rapport au milieu de la paire), dist (distance à la
    photo i), ncc}. Les directions (azimut relatif au cap courant, élévation) sont figées : elles ne dépendent pas des inconnues."""
    cols = {k: [] for k in ("i", "j", "az_i", "el_i", "az_j", "el_j", "t", "dist", "ncc")}
    span = np.array([rig.x[-1] - rig.x[0], rig.y[-1] - rig.y[0]])
    span = span / max(float(np.hypot(*span)), 1e-9)
    block, search, step = (max(8, round(v / res)) for v in (BLOCK, SEARCH, BLOCK_STEP))
    block -= block % 2
    for i in range(rig.n):
        for j in range(i + 1, rig.n):
            g = float(np.hypot(rig.x[j] - rig.x[i], rig.y[j] - rig.y[i]))
            if not PAIR_GAP[0] <= g <= PAIR_GAP[1]:
                continue
            u = np.array([rig.x[j] - rig.x[i], rig.y[j] - rig.y[i]]) / g
            v = np.array([-u[1], u[0]])
            lo, hi = g - VIEW_RANGE[1], VIEW_RANGE[1]
            margin = search + block // 2  # la grille déborde de la zone pour que la recherche des blocs de bord ait des pixels
            nx, ny = math.ceil((hi - lo) / res) + 2 * margin, math.ceil(2 * VIEW_HALF_WIDTH / res) + 2 * margin
            a0, c0 = lo - margin * res, -VIEW_HALF_WIDTH - margin * res
            aa = a0 + (np.arange(nx) + 0.5) * res
            cc = c0 + (np.arange(ny) + 0.5) * res
            ga, gc = np.meshgrid(aa, cc)
            e = rig.x[i] + ga * u[0] + gc * v[0]
            nn = rig.y[i] + ga * u[1] + gc * v[1]
            pts = _ground_points(rig, e, nn).reshape(-1, 3)
            az_i, el_i = rig.look(i, pts)
            az_j, el_j = rig.look(j, pts)
            r_i = np.hypot(pts[:, 0] - rig.x[i], pts[:, 1] - rig.y[i])
            r_j = np.hypot(pts[:, 0] - rig.x[j], pts[:, 1] - rig.y[j])
            pa = rig.sample(i, az_i, el_i)
            pb = rig.sample(j, az_j, el_j)
            vis_a = np.isfinite(pts[:, 2]) & (el_i > VEHICLE_ELEVATION) & (el_i < EL_MAX) & np.isfinite(pa)
            vis_b = np.isfinite(pts[:, 2]) & (el_j > VEHICLE_ELEVATION) & (el_j < EL_MAX) & np.isfinite(pb)
            zone = (vis_a & vis_b & (r_i >= VIEW_RANGE[0]) & (r_i <= VIEW_RANGE[1]) & (r_j >= VIEW_RANGE[0]) & (r_j <= VIEW_RANGE[1])
                    & (np.abs(gc.ravel()) <= VIEW_HALF_WIDTH))
            shape = (ny, nx)
            ha = _highpass(np.nan_to_num(pa.reshape(shape)), vis_a.reshape(shape), res)
            hb = _highpass(np.nan_to_num(pb.reshape(shape)), vis_b.reshape(shape), res)
            zone = zone.reshape(shape)
            ha_t, hb_t = ha * zone, hb * zone  # gabarits : seulement dans la zone vue des deux photos ; recherche dans toute l'image vue
            cx = np.arange(margin, nx - margin + 1, step)
            cy = np.arange(margin, ny - margin + 1, step)
            mx, my = np.meshgrid(cx, cy)
            centres = np.stack([mx.ravel(), my.ravel()], axis=1)
            integral_ok = _integral(zone.astype(np.float64))
            full = _rect_sums(integral_ok, centres[:, 1] - block // 2, centres[:, 0] - block // 2, block, block) >= MIN_BLOCK_VALID * block * block
            centres = centres[full]
            if len(centres) == 0:
                continue
            sx, sy, ncc = match_blocks(ha_t, hb, centres, block, search)
            keep = ncc >= MIN_NCC
            centres, sx, sy, ncc = centres[keep], sx[keep], sy[keep], ncc[keep]
            if len(centres) == 0:
                continue
            back = np.stack([centres[:, 0] + np.round(sx).astype(np.int64), centres[:, 1] + np.round(sy).astype(np.int64)], axis=1)
            inside = ((back[:, 0] >= margin) & (back[:, 0] <= nx - margin) & (back[:, 1] >= margin) & (back[:, 1] <= ny - margin))
            centres, sx, sy, ncc, back = centres[inside], sx[inside], sy[inside], ncc[inside], back[inside]
            if len(centres) == 0:
                continue
            seen = _rect_sums(integral_ok, back[:, 1] - block // 2, back[:, 0] - block // 2, block, block) >= MIN_BLOCK_VALID * block * block
            bx, by, bncc = match_blocks(hb_t, ha, back, block, search)
            err_x = sx + bx  # le retour doit annuler l'aller
            err_y = sy + by
            good = seen & (bncc >= MIN_NCC) & (np.hypot(err_x, err_y) <= ROUND_TRIP_PX)
            centres, sx, sy, ncc = centres[good], sx[good], sy[good], ncc[good]
            if len(centres) == 0:
                continue
            a_pt = a0 + centres[:, 0] * res
            c_pt = c0 + centres[:, 1] * res
            a_pt2 = a0 + (centres[:, 0] + sx) * res
            c_pt2 = c0 + (centres[:, 1] + sy) * res
            pa_w = _ground_points(rig, rig.x[i] + a_pt * u[0] + c_pt * v[0], rig.y[i] + a_pt * u[1] + c_pt * v[1])
            pb_w = _ground_points(rig, rig.x[i] + a_pt2 * u[0] + c_pt2 * v[0], rig.y[i] + a_pt2 * u[1] + c_pt2 * v[1])
            fin = np.isfinite(pa_w).all(axis=1) & np.isfinite(pb_w).all(axis=1)
            pa_w, pb_w, ncc, a_pt = pa_w[fin], pb_w[fin], ncc[fin], a_pt[fin]
            if len(pa_w) == 0:
                continue
            ai, ei = rig.look(i, pa_w)
            aj, ej = rig.look(j, pb_w)
            mid = np.array([(rig.x[i] + rig.x[j]) / 2, (rig.y[i] + rig.y[j]) / 2])
            cols["i"].append(np.full(len(ai), i))
            cols["j"].append(np.full(len(ai), j))
            cols["az_i"].append(ai)
            cols["el_i"].append(ei)
            cols["az_j"].append(aj)
            cols["el_j"].append(ej)
            cols["t"].append((pa_w[:, 0] - mid[0]) * span[0] + (pa_w[:, 1] - mid[1]) * span[1])
            cols["dist"].append(np.hypot(pa_w[:, 0] - rig.x[i], pa_w[:, 1] - rig.y[i]))
            cols["ncc"].append(ncc)
    return {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in cols.items()}


# --- Ajustement ---------------------------------------------------------------------------------------------------------------------

def _direction(az, el, psi):
    a, e = np.radians(az + psi), np.radians(el)
    return np.stack([np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), np.sin(e)], axis=-1)


class Problem:
    """Moindres carrés d'une fenêtre : paramètres x = [tangage, roulis, (hauteur), puis (dE, dN, dcap) de chaque photo sauf la première]
    (les décalages sont des incréments de l'état courant du `rig`)."""

    def __init__(self, rig, obs, free_height):
        self.rig, self.obs, self.free_height = rig, obs, free_height
        self.n_global = 3 if free_height else 2
        self.size = self.n_global + 3 * (rig.n - 1)
        self.x0 = np.zeros(self.size)
        self.x0[0], self.x0[1] = rig.pitch, rig.roll
        if free_height:
            self.x0[2] = rig.height

    def _state(self, x):
        rig = self.rig
        pitch, roll = x[0], x[1]
        height = x[2] if self.free_height else rig.height
        inc = np.zeros((rig.n, 3))
        inc[1:] = x[self.n_global:].reshape(-1, 3)
        return pitch, roll, height, inc

    def ends(self, x):
        """((points au sol vus de la photo i, de la photo j) chacun (n, 2) en m, tangage, roulis, hauteur, incréments par photo)."""
        rig, obs = self.rig, self.obs
        pitch, roll, height, inc = self._state(x)
        mats = np.stack([rig.matrix(k, pitch, roll, rig.psi[k] + inc[k, 2]) for k in range(rig.n)])
        cam = np.stack([rig.x + inc[:, 0], rig.y + inc[:, 1], rig.zt + height], axis=1)
        ends = []
        for side in ("i", "j"):
            idx = obs[side].astype(np.int64)
            r = _direction(obs["az_" + side], obs["el_" + side], rig.psi[idx] + inc[idx, 2])
            world = np.einsum("nba,nb->na", mats[idx], r)
            ends.append(_intersect(cam[idx], world, rig.terrain)[:, :2])
        return ends, pitch, roll, height, inc

    def residuals(self, x):
        """(écarts horizontaux des observations (n, 2) en m, pseudo-observations de l'a priori normalisées)."""
        rig = self.rig
        ends, pitch, roll, height, inc = self.ends(x)
        diff = ends[0] - ends[1]
        prior = []
        for k in range(1, rig.n):
            prior.extend([(rig.x[k] + inc[k, 0] - rig.given_x[k]) / PRIOR_POSITION, (rig.y[k] + inc[k, 1] - rig.given_y[k]) / PRIOR_POSITION,
                          (rig.psi[k] + inc[k, 2] - rig.given_psi[k]) / PRIOR_HEADING])
        prior.extend([(pitch - self.x0[0]) / PRIOR_ATTITUDE, (roll - self.x0[1]) / PRIOR_ATTITUDE])
        if self.free_height:
            prior.append((height - self.x0[2]) / PRIOR_HEIGHT)
        return diff, np.array(prior)

    def jacobian(self, x, base):
        steps = np.empty(self.size)
        steps[:2] = 0.02
        steps[2:self.n_global] = 0.01
        steps[self.n_global::3] = 0.005
        steps[self.n_global + 1::3] = 0.005
        steps[self.n_global + 2::3] = 0.02
        cols = []
        for p in range(self.size):
            xp = x.copy()
            xp[p] += steps[p]
            d, pr = self.residuals(xp)
            cols.append(np.concatenate([(d - base[0]).ravel(), pr - base[1]]) / steps[p])
        return np.stack(cols, axis=1)


def solve(rig, obs, free_height=False, max_iter=10):
    """Gauss-Newton avec poids de Huber sur les observations de `obs`, à partir de l'état du `rig`. Met `rig` à jour (tangage, roulis, hauteur,
    positions, caps). Rend {pitch, roll, height, sigma_pitch, sigma_roll, rms, n_obs, converged, iterations}."""
    prob = Problem(rig, obs, free_height)
    x = prob.x0.copy()
    finite = np.isfinite(prob.residuals(x)[0]).all(axis=1)  # observations dont les deux rayons touchent le relief au départ
    for key in obs:
        obs[key] = obs[key][finite]
    n_obs = int(finite.sum())
    if n_obs == 0:
        return {"n_obs": 0, "converged": False, "iterations": 0}
    converged = False
    iterations = 0
    cov = None
    for iterations in range(1, max_iter + 1):
        base = prob.residuals(x)
        d, pr = base
        ok = np.isfinite(d).all(axis=1)
        mag = np.hypot(d[:, 0], d[:, 1])
        sigma = max(MIN_SIGMA, float(np.median(mag[ok])) / 1.1774) if ok.any() else MIN_SIGMA
        w = np.where(ok, np.minimum(1.0, HUBER_K * sigma / np.maximum(mag, 1e-12)), 0.0)
        jac = prob.jacobian(x, base)
        row_w = np.concatenate([np.repeat(w, 2) / sigma ** 2, np.ones(len(pr))])
        res_vec = np.concatenate([np.where(ok[:, None], d, 0.0).ravel(), pr])
        # observations en mètres (poids 1/sigma²), a priori déjà normalisés (poids 1) : les deux blocs de jac sont dans leurs unités
        jac = np.nan_to_num(jac)
        a = jac.T @ (jac * row_w[:, None])
        b = jac.T @ (row_w * res_vec)
        a_damped = a + 1e-9 * np.trace(a) / len(a) * np.eye(len(a))
        step = -np.linalg.solve(a_damped, b)
        x = x + step
        cov = np.linalg.inv(a_damped)
        if np.abs(step).max() < 0.002:
            converged = True
            break
    d, pr = prob.residuals(x)
    ok = np.isfinite(d).all(axis=1)
    mag = np.hypot(d[:, 0], d[:, 1])
    sigma = max(MIN_SIGMA, float(np.median(mag[ok])) / 1.1774) if ok.any() else MIN_SIGMA
    w = np.where(ok, np.minimum(1.0, HUBER_K * sigma / np.maximum(mag, 1e-12)), 0.0)
    dof = max(1.0, 2.0 * float(ok.sum()) - prob.size)
    variance = max(1.0, float(np.sum(w * mag ** 2)) / (sigma ** 2 * dof)) * CORRELATION_INFLATION
    cov = cov * variance
    pitch, roll, height, inc = prob._state(x)
    rig.pitch, rig.roll, rig.height = float(pitch), float(roll), float(height)
    rig.x = rig.x + inc[:, 0]
    rig.y = rig.y + inc[:, 1]
    rig.psi = rig.psi + inc[:, 2]
    comp = np.abs(d[ok]).ravel()
    robust = 1.4826 * float(np.median(comp)) if comp.size else None
    bands = []
    for lo, hi in RMS_BANDS:
        sel = ok & (obs["dist"] >= lo) & (obs["dist"] < hi)
        if sel.any():
            bc = np.abs(d[sel]).ravel()
            bands.append((lo, hi, int(sel.sum()), float(math.sqrt(np.mean(mag[sel] ** 2))), 1.4826 * float(np.median(bc))))
        else:
            bands.append((lo, hi, 0, None, None))
    return {"pitch": rig.pitch, "roll": rig.roll, "height": rig.height,
            "rms_robust": robust, "outlier_share": float(np.mean(w[ok] < 1.0)) if ok.any() else None, "bands": bands,
            "sigma_pitch": float(math.sqrt(max(cov[0, 0], 0.0))), "sigma_roll": float(math.sqrt(max(cov[1, 1], 0.0))),
            "sigma_height": float(math.sqrt(max(cov[2, 2], 0.0))) if free_height else None,
            "rms": float(math.sqrt(np.mean(mag[ok] ** 2))) if ok.any() else None, "n_obs": int(ok.sum()),
            "converged": converged, "iterations": iterations}


def fit_window(photos, terrain, pitch=0.0, roll=0.0, height=1.95, free_height=False, rounds=2, roll_share=calibration.LIDAR_ROLL_SHARE,
               res=VIEW_RES, log=None, keep_raw=False, offsets=None):
    """Ajuste le tangage et le roulis du montage (convention des profils) sur une fenêtre de `photos` (voir `Rig`) posées sur `terrain`,
    à partir du montage `pitch`, `roll` et de la hauteur `height` (m) de départ. `rounds` : ajustements successifs, les correspondances
    étant refaites avec les paramètres du précédent. Rend {pitch, roll, height, sigma_pitch, sigma_roll, n_obs, rms, spread (m), dist
    (min, max), ahead, behind, corrections (par photo : dE, dN, dcap), ok, reason}. Avec `keep_raw`, ajoute `raw` : observations du dernier
    tour et état de départ de son ajustement (voir `_raw_state`), pour `refit_window`. `offsets` : écarts dynamiques par photo (voir `Rig`)."""
    rig = Rig(photos, terrain, pitch, roll, height, roll_share, use_slopes=not isinstance(terrain, PlaneTerrain), offsets=offsets)
    if not rig.usable():
        return {"ok": False, "reason": "terrain LiDAR HD incomplet sous les photos", "n_obs": 0}
    out, obs, start = {}, {}, None
    for r in range(rounds):
        obs = collect_observations(rig, res)
        if len(obs["i"]) == 0:
            return {"ok": False, "reason": "aucune correspondance", "n_obs": 0}
        if keep_raw:
            start = _raw_state(rig, free_height)
        out = solve(rig, obs, free_height)
        if log:
            log(f"tour {r + 1} : {out['n_obs']} observations, tangage {out.get('pitch', float('nan')):+.3f}°, roulis {out.get('roll', float('nan')):+.3f}°")
        if out["n_obs"] == 0:
            return {"ok": False, "reason": "aucune correspondance exploitable", "n_obs": 0}
    _assess(out, obs, rig)
    if keep_raw:
        out["raw"] = {**start, **{"obs_" + k: np.array(v) for k, v in obs.items()}}
    return out


def _raw_state(rig, free_height):
    """État du `rig` (avant un ajustement) et terrain, en tableaux et scalaires sérialisables : de quoi refaire cet ajustement sans images."""
    st = {"pitch": rig.pitch, "roll": rig.roll, "height": rig.height, "x": rig.x.copy(), "y": rig.y.copy(), "psi": rig.psi.copy(),
          "given_x": rig.given_x.copy(), "given_y": rig.given_y.copy(), "given_psi": rig.given_psi.copy(), "roll_share": rig.roll_share,
          "use_slopes": not isinstance(rig.terrain, PlaneTerrain),
          "free_height": bool(free_height), "ids": np.array([p["id"] for p in rig.photos])}
    terrain = rig.terrain
    if isinstance(terrain, PlaneTerrain):
        st.update({"terrain_kind": "plane", "terrain_z0": terrain.z0})
    else:
        st.update({"terrain_kind": "grid", "terrain_x0": terrain.x0, "terrain_y0": terrain.y0, "terrain_step": terrain.step, "terrain_z": terrain.z.copy()})
    return st


def _assess(out, obs, rig):
    """Contrôles d'acceptation d'une fenêtre ajustée : complète `out` (spread, dist, ahead, behind, corrections, ok, only_rms, reason)."""
    dist = obs["dist"]
    t = obs["t"]
    ahead, behind = int((t > 1.0).sum()), int((t < -1.0).sum())
    lo, hi = (float(np.percentile(dist, 5)), float(np.percentile(dist, 95))) if len(dist) else (0.0, 0.0)
    out.update({"spread": hi - lo, "dist": (lo, hi), "ahead": ahead, "behind": behind,
                "corrections": [(float(rig.x[k] - rig.given_x[k]), float(rig.y[k] - rig.given_y[k]), float(rig.psi[k] - rig.given_psi[k]))
                                for k in range(rig.n)]})
    reasons = []
    if out["n_obs"] < MIN_OBS:
        reasons.append(f"moins de {MIN_OBS} observations ({out['n_obs']})")
    side_min = max(MIN_SIDE, MIN_SIDE_SHARE * max(1, out["n_obs"]))
    if ahead < side_min or behind < side_min:
        reasons.append(f"observations d'un seul côté (devant {ahead}, derrière {behind})")
    if out["spread"] < MIN_SPREAD:
        reasons.append(f"étendue des distances inférieure à {MIN_SPREAD:g} m ({out['spread']:.1f} m)")
    if out["sigma_pitch"] > MAX_SIGMA_PITCH:
        reasons.append(f"incertitude du tangage supérieure à {MAX_SIGMA_PITCH:g}° ({out['sigma_pitch']:.2f}°)")
    if out["sigma_roll"] > MAX_SIGMA_ROLL:
        reasons.append(f"incertitude du roulis supérieure à {MAX_SIGMA_ROLL:g}° ({out['sigma_roll']:.2f}°)")
    if out["rms_robust"] is not None and out["rms_robust"] > MAX_RMS:
        reasons.append(f"écart robuste supérieur à {100 * MAX_RMS:g} cm ({100 * out['rms_robust']:.1f} cm)")
    out["ok"] = not reasons
    out["only_rms"] = len(reasons) == 1 and reasons[0].startswith("écart robuste")
    out["reason"] = "; ".join(reasons)


# --- Observations brutes en cache (réajustement sans images ni réseau) --------------------------------------------------------------------

OBS_KEYS = ("i", "j", "az_i", "el_i", "az_j", "el_j", "t", "dist", "ncc")


def save_raw(path, raw, extra=None):
    """Écrit `raw` (de `fit_window(keep_raw=True)`) en npz compressé. `extra` : jour, véhicule (None permis), départ (pitch0, roll0, height0)."""
    extra = extra or {}
    data = dict(raw)
    data["jour"] = np.array(str(extra.get("jour") or ""))
    data["vehicule"] = np.array(str(extra.get("vehicule") or ""))
    data["depart"] = np.array(extra.get("depart") or (np.nan, np.nan, np.nan), dtype=np.float64)
    # Pour l'étude des virages et de la vitesse (les anciens npz n'ont pas ces clés) : tableaux sans pickle (chaînes unicode, flottant, booléen).
    data["virage"] = np.array(np.nan if extra.get("virage") is None else extra["virage"], dtype=np.float64)
    data["dates"] = np.array([str(d or "") for d in extra.get("dates") or ()], dtype=np.str_)
    data["courbe"] = np.array(bool(extra.get("courbe")))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as fh:
        np.savez_compressed(fh, **data)
    tmp.replace(path)


def load_raw(path):
    """Relit un npz de `save_raw` : dictionnaire de tableaux, les scalaires (0-d) redevenant des scalaires Python."""
    with np.load(path, allow_pickle=False) as z:
        return {k: (z[k].item() if z[k].ndim == 0 else z[k]) for k in z.files}


def _mark_curve(res, angle):
    """Marque le résultat d'une fenêtre en courbe gardée pour l'étude des virages : jamais retenue dans les fiches (`ok` faux), `ok_hors_courbe` garde
    le verdict d'origine."""
    res["courbe"] = angle
    res["ok_hors_courbe"] = res.get("ok")
    res["ok"] = False
    res["reason"] = f"écartée : virage > {calage.MAX_BEND_DEG:g}° (observations gardées pour l'étude des virages)"
    return res


def _refit(raw, free_height=None, height=None, offsets=None):
    """Cœur de `refit_window` : rend (résultat, rig, observations filtrées)."""
    if raw["terrain_kind"] == "plane":
        terrain = PlaneTerrain(raw["terrain_z0"])
    else:
        terrain = Terrain(raw["terrain_x0"], raw["terrain_y0"], raw["terrain_step"], raw["terrain_z"])
    photos = [{"id": str(pid), "x": float(x), "y": float(y), "heading": float(h), "image": None}
              for pid, x, y, h in zip(raw["ids"], raw["given_x"], raw["given_y"], raw["given_psi"])]
    rig = Rig(photos, terrain, raw["pitch"], raw["roll"], raw["height"] if height is None else height, calibration.LIDAR_ROLL_SHARE, use_slopes=bool(raw["use_slopes"]),
               offsets=offsets)
    rig.x, rig.y, rig.psi = np.array(raw["x"], dtype=np.float64), np.array(raw["y"], dtype=np.float64), np.array(raw["psi"], dtype=np.float64)
    obs = {k: np.array(raw["obs_" + k]) for k in OBS_KEYS}
    free = bool(raw["free_height"]) if free_height is None else bool(free_height)
    out = solve(rig, obs, free)
    if out["n_obs"] == 0:
        return {"ok": False, "reason": "aucune correspondance exploitable", "n_obs": 0}, rig, obs
    _assess(out, obs, rig)
    return out, rig, obs


def refit_window(raw, free_height=None, height=None, offsets=None):
    """Refait l'ajustement final d'une fenêtre depuis ses observations en cache (`load_raw`), sans images : mêmes clés que `fit_window`.
    `free_height` : hauteur libre (défaut : celle de l'ajustement d'origine) ; `height` : hauteur de départ (défaut : celle sauvegardée) ou,
    hauteur non libre, hauteur fixée ; `offsets` : écarts dynamiques par photo (`window_offsets`)."""
    return _refit(raw, free_height, height, offsets)[0]


# --- Termes dynamiques par photo (freinage et virage) -------------------------------------------------------------------------------------

GRAVITY = 9.80665  # m/s²
ACC_SMOOTH_S = 1.5  # s : fenêtre de lissage (±0,75 s) des accélérations
ACC_MAX_GAP = 2.0  # s : écart maximal entre deux photos voisines dans (et autour de) la fenêtre de lissage
ACC_MIN_POINTS = 4  # photos au moins dans la fenêtre de lissage
ACC_MAX_HALF_S = 1.5  # s : demi-fenêtre maximale quand la fenêtre de lissage, trop courte à basse vitesse, est élargie aux voisines
ACC_MIN_SPEED = 1.0  # m/s : en dessous, le véhicule est à l'arrêt et le GPS ne donne plus de direction
KP_MEASURED, KR_MEASURED = 3.1, -4.1  # °/g : régressions de l'étude du 10/12/2026 sur 236 fenêtres (23/06, 24/06, 10/07 et 11/07/2025)


def _photo_time(feat):
    """Heure de la photo en secondes (au millième), ou None."""
    value = (feat.get("properties") or {}).get("datetime")
    try:
        return datetime.datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError):
        return None


def photo_accelerations(items, smooth_s=ACC_SMOOTH_S, flagged=None):
    """Accélérations de chaque photo d'une séquence entière `items` (fiches STAC) : {id: (a_long, a_lat)} en g.

    Définitions (celles de l'étude du 10/12/2026 qui a donné +3,1 °/g de tangage et -4 °/g de roulis) : a_long = dv/dt (positive à
    l'accélération, négative au freinage) ; a_lat = v² × courbure, positive quand l'accélération est vers la droite du sens de marche (virage à
    droite). Avec les conventions des fiches, tangage_k = tangage + kp × a_long (kp > 0 : le nez plonge au freinage) et roulis_k = roulis +
    kr × a_lat (kr < 0 : la caisse penche vers l'extérieur du virage, donc à gauche dans un virage à droite).

    Pour chaque photo, ajustement par moindres carrés d'un mouvement uniformément accéléré x(t), y(t) (repère local métrique) sur les
    photos des `smooth_s` secondes centrées sur elle (élargie à deux voisines de chaque côté, sur ±`ACC_MAX_HALF_S` s au plus, quand elle en
    compte moins de `ACC_MIN_POINTS` : à basse vitesse, aux croisements, les photos prises à la distance s'espacent), heures STAC au millième ; vitesse et accélération du centre, puis projection sur la vitesse
    (long) et sur sa droite (latéral). Pas d'accélération (0, 0) à travers un trou ou un arrêt : moins de `ACC_MIN_POINTS` photos, photos de
    chaque côté absentes, écart de plus de `ACC_MAX_GAP` s entre voisines, vitesse sous `ACC_MIN_SPEED` m/s ou position ou heure absente ; les
    identifiants de ces photos sont ajoutés à `flagged` (ensemble) s'il est donné."""
    out = {f["id"]: (0.0, 0.0) for f in items}
    pts, origin = [], None
    for f in items:
        pos, t = calage._lonlat(f), _photo_time(f)
        if pos is None or t is None:
            continue
        origin = origin or pos
        pts.append((t, *triangulation.local(pos[0], pos[1], origin[0], origin[1]), f["id"]))
    pts.sort(key=lambda p: p[0])
    keep = [p for k, p in enumerate(pts) if k == 0 or p[0] > pts[k - 1][0]]  # deux photos à la même heure : la première
    ids = [p[3] for p in keep]
    t, xy = np.array([p[0] for p in keep]), np.array([[p[1], p[2]] for p in keep])
    bad = set(out) - set(ids)
    half = smooth_s / 2.0
    lo, hi = np.searchsorted(t, t - half, "left"), np.searchsorted(t, t + half, "right")
    for k in range(len(t)):
        a, b = int(lo[k]), int(hi[k])
        if b - a < ACC_MIN_POINTS:  # basse vitesse (photos prises à la distance, plus espacées) : deux voisines de chaque côté, sur ±ACC_MAX_HALF_S au plus
            a, b = min(a, max(k - 2, 0)), max(b, min(k + 3, len(t)))
            if t[b - 1] - t[k] > ACC_MAX_HALF_S or t[k] - t[a] > ACC_MAX_HALF_S:
                a, b = k, k  # trop étalée : pas d'accélération
        if b - a < ACC_MIN_POINTS or a == k or b == k + 1:
            bad.add(ids[k])
            continue
        a2, b2 = max(a - 1, 0), min(b + 1, len(t))  # un voisin de part et d'autre : un trou juste au bord de la fenêtre compte aussi
        dt = np.diff(t[a2:b2])
        if dt.max() > ACC_MAX_GAP or (np.hypot(*np.diff(xy[a2:b2], axis=0).T) / dt).min() < ACC_MIN_SPEED:
            bad.add(ids[k])
            continue
        u = t[a:b] - t[k]
        coef = np.linalg.lstsq(np.stack([np.ones(b - a), u, 0.5 * u * u], axis=1), xy[a:b] - xy[k], rcond=None)[0]
        v, acc = coef[1], coef[2]  # base (1, u, 0,5 u²) : les coefficients sont la position, la vitesse et l'accélération
        speed = float(np.hypot(*v))
        if speed < ACC_MIN_SPEED:
            bad.add(ids[k])
            continue
        out[ids[k]] = (float((acc[0] * v[0] + acc[1] * v[1]) / speed / GRAVITY), float((acc[0] * v[1] - acc[1] * v[0]) / speed / GRAVITY))
    for i in bad:
        out[i] = (0.0, 0.0)
    if flagged is not None:
        flagged.update(bad)
    return out


def window_offsets(ids, acc, kp, kr):
    """Écarts dynamiques (tangage, roulis) en degrés des photos `ids` d'une fenêtre : kp × a_long et kr × a_lat (°/g), ou None sans terme
    (kp et kr nuls, ou accélérations absentes)."""
    if not (kp or kr) or acc is None:
        return None
    values = np.array([acc.get(str(i), (0.0, 0.0)) for i in ids], dtype=np.float64)
    return kp * values[:, 0], kr * values[:, 1]


def acceleration_stats(ids, acc, flagged=()):
    """Accélérations des photos `ids` d'une fenêtre : {a_long, a_lat : [moyenne, minimum, maximum] en g, n_flagged : photos sans accélération}."""
    values = [acc[str(i)] for i in ids if str(i) in acc]
    if not values:
        return None
    out = {name: [float(np.mean(col)), float(np.min(col)), float(np.max(col))] for name, col in (("a_long", [v[0] for v in values]), ("a_lat", [v[1] for v in values]))}
    out["n_flagged"] = sum(1 for i in ids if str(i) in flagged)
    return out


_ACCELERATIONS = {}  # identifiant de séquence -> (accélérations, photos signalées) : par processus


def sequence_accelerations(cid, items=None, api=None, cache=None):
    """(accélérations, photos signalées) de la séquence `cid`, calculées une fois par processus ; `items` : photos déjà chargées (sinon lues du cache)."""
    if cid not in _ACCELERATIONS:
        items = items if items is not None else cached_items(api, cid, cache)
        flagged = set()
        _ACCELERATIONS[cid] = (photo_accelerations(items, flagged=flagged), flagged)
    return _ACCELERATIONS[cid]


def parse_vehicle_heights(text):
    """`--hauteur-vehicule` : « clio5-blanche=1.902,captur-bleu=2.037 » -> {véhicule: hauteur en m} ; « mediane » ou vide -> None."""
    if not text or text.strip() == "mediane":
        return None
    out = {}
    for part in text.split(","):
        name, _, value = part.partition("=")
        out[name.strip()] = float(value.replace(",", "."))
    return out


# --- Données réelles --------------------------------------------------------------------------------------------------------------------

class DisquePlein(RuntimeError):
    """Moins de MIN_FREE_BYTES libres sur le disque du cache : arrêt avant d'écrire."""


def ensure_free_space(path, needed=0):
    """Lève DisquePlein si écrire `needed` octets sous `path` laisserait moins de MIN_FREE_BYTES libres sur son disque."""
    p = Path(path)
    while not p.exists():
        p = p.parent
    free = shutil.disk_usage(p).free
    if free - needed < MIN_FREE_BYTES:
        raise DisquePlein(f"disque du cache presque plein ({free / 1024 ** 3:.1f} Go libres, il en faut au moins "
                          f"{MIN_FREE_BYTES / 1024 ** 3:.0f}) : arrêt avant d'écrire {p}")


def _cache_path(cache, name):
    p = Path(cache)
    p.mkdir(parents=True, exist_ok=True)
    return p / name


def _write_atomic(path, data):
    """Écrit `data` (octets) dans `path` par un fichier temporaire propre au processus puis `os.replace` : deux processus qui écrivent
    en même temps ne laissent jamais un fichier à moitié écrit."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def cached_items(api, collection_id, cache):
    """Photos d'une séquence, triées par date, avec cache disque."""
    path = _cache_path(cache, f"items-{collection_id}.json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    feats = calage.fetch_sequence_items(api, collection_id)
    feats.sort(key=lambda f: str((f.get("properties") or {}).get("datetime") or ""))
    _write_atomic(path, json.dumps(feats).encode("utf-8"))
    return feats


def load_image(feat, quality, cache):
    """Panorama en niveaux de gris (uint8) d'une photo STAC, `quality` « hd » ou « sd », avec cache disque des octets."""
    path = _cache_path(cache, f"img-{feat['id']}-{quality}.jpg")
    if not path.exists():
        href = ((feat.get("assets") or {}).get(quality) or {}).get("href")
        if not href:
            return None
        data = calage._fetch_bytes(href, timeout=90)
        ensure_free_space(path, len(data))
        path.write_bytes(data)
    return np.asarray(Image.open(io.BytesIO(path.read_bytes())).convert("L"))


def band_rows(height, el_hi=EL_MAX, el_lo=VEHICLE_ELEVATION, margin_px=BAND_MARGIN_PX):
    """(première ligne, dernière ligne), incluses, des lignes d'un panorama de `height` lignes que `Rig.sample` peut lire pour des élévations
    de `el_lo` à `el_hi` (degrés) : v = (0,5 - el/180) h - 0,5, lignes floor(v) et floor(v) + 1 (bilinéaire), élargies de `margin_px`
    et bornées à l'image."""
    v_hi = (0.5 - el_hi / 180.0) * height - 0.5  # ligne la plus haute (élévation la plus haute)
    v_lo = (0.5 - el_lo / 180.0) * height - 0.5
    first = math.floor(v_hi) - margin_px
    last = math.floor(v_lo) + 1 + margin_px
    return max(0, first), min(height - 1, last)


def band_tile_rows(tile_height, rows, matrix_height):
    """(première, dernière) rangée de tuiles, incluses, qui couvrent les lignes `rows` = (première, dernière) d'une image."""
    first = max(0, int(rows[0] // tile_height))
    last = min(matrix_height - 1, int(rows[1] // tile_height))
    return first, last


def tile_grid(feat):
    """Grille de tuiles HD d'une fiche STAC : {"template", "cols", "rows", "tile_w", "tile_h"}, ou None si la fiche n'en porte pas."""
    props = feat.get("properties") or {}
    try:
        matrix = props["tiles:tile_matrix_sets"]["geovisio"]["tileMatrix"][0]
        template = feat["asset_templates"]["tiles"]["href"]
        grid = {"template": template, "cols": int(matrix["matrixWidth"]), "rows": int(matrix["matrixHeight"]),
                "tile_w": int(matrix["tileWidth"]), "tile_h": int(matrix["tileHeight"])}
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return grid if grid["cols"] > 0 and grid["rows"] > 0 and grid["tile_w"] > 0 and grid["tile_h"] > 0 else None


def assemble_band(grid, tile_rows, fetch):
    """Image en niveaux de gris (uint8) de la taille de l'image HD entière dont seules les rangées de tuiles `tile_rows` (première, dernière)
    sont remplies (0 ailleurs). `fetch(url)` rend les octets d'une tuile ; téléchargements en parallèle (TILE_WORKERS au plus)."""
    img = np.zeros((grid["rows"] * grid["tile_h"], grid["cols"] * grid["tile_w"]), dtype=np.uint8)
    jobs = [(c, r) for r in range(tile_rows[0], tile_rows[1] + 1) for c in range(grid["cols"])]

    def one(job):
        c, r = job
        url = grid["template"].replace("{TileCol}", str(c)).replace("{TileRow}", str(r))
        return job, np.asarray(Image.open(io.BytesIO(fetch(url))).convert("L"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(TILE_WORKERS, len(jobs))) as pool:
        for (c, r), tile in pool.map(one, jobs):
            th, tw = tile.shape
            y, x = r * grid["tile_h"], c * grid["tile_w"]
            img[y:y + th, x:x + tw] = tile[:grid["tile_h"], :grid["tile_w"]]
    return img


def band_tile_span(feat_or_grid, image_height):
    """(première, dernière) ligne, incluses, des rangées de tuiles entières qui couvrent `band_rows(image_height)` : la bande stockée en
    cache (tuiles ou HD recadrée par jpegtran). `feat_or_grid` : fiche STAC ou grille de `tile_grid`. None sans grille."""
    grid = feat_or_grid if "tile_h" in feat_or_grid else tile_grid(feat_or_grid)
    if grid is None:
        return None
    tile_h = image_height // grid["rows"]
    first, last = band_tile_rows(tile_h, band_rows(image_height), grid["rows"])
    return first * tile_h, (last + 1) * tile_h - 1


def jpegtran_crop(src, dst, largeur, r0, r1):
    """Recadre sans recompression les lignes `r0` à `r1` (incluses) du JPEG `src` vers `dst` avec `jpegtran -crop`. Rend True, ou un message d'erreur."""
    cmd = ["jpegtran", "-crop", f"{largeur}x{r1 - r0 + 1}+0+{r0}", "-copy", "none", "-optimize", "-outfile", str(dst), str(src)]
    try:
        sortie = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        return f"jpegtran : {exc}"
    if sortie.returncode != 0 or not Path(dst).exists():
        return f"jpegtran : {sortie.stderr.strip()[:200]}"
    return True


def _download_cropped(feat, grid, cache):
    """Télécharge l'image HD entière de `feat`, la découpe avec jpegtran sur la bande de `band_tile_span` et ne garde que le recadré
    <cache>/img-<UUID>-bande-<r0>-<r1>-<H>.jpg. Rend (image, lignes) comme `_cropped_band`, ou None (pas de jpegtran, MCU ou grille
    incompatibles, échec de jpegtran, recadré de mauvaise taille) : l'appelant revient alors aux tuiles."""
    href = ((feat.get("assets") or {}).get("hd") or {}).get("href")
    if not href or not shutil.which("jpegtran"):
        return None
    data = calage._fetch_bytes(href, timeout=90)
    try:
        with Image.open(io.BytesIO(data)) as im:
            largeur, hauteur = im.size
            mcu = 8 * int(im.layer[0][2])
    except Exception:  # noqa: BLE001
        return None
    span = band_tile_span(grid, hauteur)
    if span is None or hauteur != grid["rows"] * grid["tile_h"] or span[0] % mcu:
        return None
    r0, r1 = span
    final = _cache_path(cache, f"img-{feat['id']}-bande-{r0}-{r1}-{hauteur}.jpg")
    suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
    original, recadre = final.with_name(f"img-{feat['id']}-hd.jpg{suffix}"), final.with_name(final.name + suffix)
    try:
        ensure_free_space(final, 2 * len(data))
        original.write_bytes(data)
        if jpegtran_crop(original, recadre, largeur, r0, r1) is not True:
            return None
        os.replace(recadre, final)
    finally:
        original.unlink(missing_ok=True)
        recadre.unlink(missing_ok=True)
    with Image.open(final) as im:
        taille = im.size
    if taille != (largeur, r1 - r0 + 1):
        final.unlink(missing_ok=True)
        return None
    return _cropped_band(feat, cache)


def _cropped_band(feat, cache):
    """(image, lignes) lue dans un JPEG HD recadré <cache>/img-<UUID>-bande-<r0>-<r1>-<H>.jpg qui couvre `band_rows(H)`, sinon None."""
    for path in sorted(Path(cache).glob(f"img-{feat['id']}-bande-*-*-*.jpg")):
        try:
            r0, r1, height = (int(v) for v in path.stem.rsplit("-bande-", 1)[1].split("-"))
        except ValueError:
            continue
        need = band_rows(height)
        if r0 > need[0] or r1 < need[1]:
            continue
        band = np.asarray(Image.open(io.BytesIO(path.read_bytes())).convert("L"))
        if band.shape[0] != r1 - r0 + 1:
            continue
        img = np.zeros((height, band.shape[1]), dtype=np.uint8)
        img[r0:r1 + 1] = band
        return img, (r0, r1)
    return None


def load_image_band(feat, cache):
    """(image, lignes valides) d'une photo STAC pour la qualité « bande » : image de la taille de l'HD entière dont seules les lignes
    de `rows` = (première, dernière) (rangées de tuiles entières, `band_tile_span`) sont remplies (0 ailleurs : voir `Rig.sample`).
    Dans l'ordre : 1) JPEG HD recadré du cache (`_cropped_band`) ; 2) HD entière du cache, découpée ; 3) HD entière téléchargée puis
    découpée par jpegtran (`_download_cropped`) : seul le recadré est gardé, jamais l'HD entière ; 4) à défaut (pas de jpegtran, MCU ou
    grille incompatibles, échec), téléchargement des tuiles de la bande (octets JPEG gardés dans <cache>/tuiles/, sans recompression).
    Sans grille de tuiles dans la fiche : HD entière (toutes les lignes). Rend (None, None) si la photo n'a pas d'image."""
    found = _cropped_band(feat, cache)
    if found:
        return found
    grid = tile_grid(feat)
    if grid is None:
        img = load_image(feat, "hd", cache)
        return (None, None) if img is None else (img, (0, img.shape[0] - 1))
    height = grid["rows"] * grid["tile_h"]
    rows = band_tile_span(grid, height)
    tile_rows = (rows[0] // grid["tile_h"], rows[1] // grid["tile_h"])
    full = _cache_path(cache, f"img-{feat['id']}-hd.jpg")
    if full.exists():
        whole = np.asarray(Image.open(io.BytesIO(full.read_bytes())).convert("L"))
        img = np.zeros_like(whole)
        img[rows[0]:rows[1] + 1] = whole[rows[0]:rows[1] + 1]
        return img, rows
    found = _download_cropped(feat, grid, cache)
    if found:
        return found
    folder = _cache_path(cache, "tuiles")
    folder.mkdir(exist_ok=True)  # _cache_path ne crée que le cache lui-même

    def fetch(url):
        name = folder / f"{feat['id']}-{url.rsplit('/', 1)[1]}"
        if name.exists():
            return name.read_bytes()
        data = calage._fetch_bytes(url, timeout=90)
        ensure_free_space(folder, len(data))
        tmp = name.with_name(name.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, name)
        return data

    return assemble_band(grid, tile_rows, fetch), rows


def load_terrain(positions, origin, geo, cache):
    """Terrain LiDAR HD au pas de 1 m dans un couloir de ±12 m autour de la trajectoire `positions` (mètres locaux, origine (lon, lat))."""
    xs, ys = [p[0] for p in positions], [p[1] for p in positions]
    pad = TERRAIN_REACH + 2.0
    x0, y0 = math.floor(min(xs) - pad), math.floor(min(ys) - pad)
    nx, ny = math.ceil(max(xs) + pad) - x0 + 1, math.ceil(max(ys) + pad) - y0 + 1
    key = hashlib.sha1(f"{origin[0]:.6f},{origin[1]:.6f},{x0},{y0},{nx},{ny},{[(round(x, 1), round(y, 1)) for x, y in positions]}".encode()).hexdigest()[:16]
    path = _cache_path(cache, f"terrain-{key}.npy")
    if path.exists():
        return Terrain(x0, y0, TERRAIN_STEP, np.load(path))
    gx, gy = np.meshgrid(x0 + np.arange(nx) * TERRAIN_STEP, y0 + np.arange(ny) * TERRAIN_STEP)
    near = np.full(gx.shape, np.inf)
    segs = list(itertools.pairwise(positions)) or [(positions[0], positions[0])]
    for (ax, ay), (bx, by) in segs:
        dx, dy = bx - ax, by - ay
        length2 = max(dx * dx + dy * dy, 1e-9)
        s = np.clip(((gx - ax) * dx + (gy - ay) * dy) / length2, 0.0, 1.0)
        near = np.minimum(near, np.hypot(gx - (ax + s * dx), gy - (ay + s * dy)))
    mask = near <= TERRAIN_REACH + 1.0
    pts = [triangulation.geographic(float(x), float(y), origin[0], origin[1]) for x, y in zip(gx[mask], gy[mask])]
    zs = geo.post_elevations(pts)
    z = np.full(gx.shape, np.nan)
    z[mask] = [np.nan if v is None else v for v in zs]
    buf = io.BytesIO()
    np.save(buf, z)
    _write_atomic(path, buf.getvalue())
    return Terrain(x0, y0, TERRAIN_STEP, z)


def pick_window(items, start):
    """Fenêtre de 5 à 7 photos de `items` à partir de l'indice `start` : photos gardées si elles sont à au moins 4 m de la précédente
    gardée (les séquences serrées sont sous-échantillonnées), jusqu'à 28 m ou 7 photos. Rend la liste des photos, ou None."""
    kept = []
    for feat in items[start:]:
        pos = calage._lonlat(feat)
        if pos is None or metadata.item_heading(feat) is None:
            continue
        if kept:
            last = calage._lonlat(kept[-1])
            dist = math.hypot(*triangulation.local(pos[0], pos[1], last[0], last[1]))
            if dist > 15.0:
                return None
            if dist < WINDOW_MIN_STEP:
                continue
        kept.append(feat)
        first = calage._lonlat(kept[0])
        if len(kept) >= WINDOW_PHOTOS[1] or (len(kept) >= WINDOW_PHOTOS[0] and math.hypot(*triangulation.local(pos[0], pos[1], first[0], first[1])) >= WINDOW_SPAN):
            break
    if len(kept) < WINDOW_PHOTOS[0]:
        return None
    return kept


def raw_path(cache, first_id, quality):
    """Fichier des observations brutes d'une fenêtre : <cache>/obs/obs-<UUID de la première photo>-<qualité>.npz."""
    return Path(cache) / "obs" / f"obs-{first_id}-{quality}.npz"


def window_bend(feats):
    """Virage maximal (degrés) d'une fenêtre de photos STAC (`calage.bend_angle` en chaque photo intérieure), ou None."""
    lonlats = [calage._lonlat(f) for f in feats]
    angles = [calage.bend_angle(lonlats[:k][::-1], lonlats[k], lonlats[k + 1:]) for k in range(1, len(feats) - 1)]
    angles = [a for a in angles if a is not None]
    return max(angles) if angles else None


def run_window(feats, api, quality, free_height, geo, cache, profiles, log=None, no_filter=False, keep_curve=False):
    """Ajuste une fenêtre de photos STAC (`feats`) : terrain, images, profil de départ, `fit_window`. Rend (résultat, ligne de contexte).
    `keep_curve` : une fenêtre en virage (> `calage.MAX_BEND_DEG`) est quand même ajustée et ses observations gardées (npz), mais son résultat
    est marqué `courbe` et jamais retenu (`_mark_curve`)."""
    first = calage._lonlat(feats[0])
    origin = first
    pos = [triangulation.local(*calage._lonlat(f), *origin) for f in feats]
    # Écarts de zone : virage, croisement, relief (pente, dévers) quand le filtre est actif (la fonction `zone` de l'outil de calage est locale à
    # `_analyze_group` : elle n'est pas réutilisable ; on en reprend ici les seuils et `bend_angle`, `junction_reason`).
    lonlats = [calage._lonlat(f) for f in feats]
    bend = window_bend(feats)  # virage maximal de la fenêtre (degrés)
    curve = None
    if not no_filter:
        if bend is not None and bend > calage.MAX_BEND_DEG:
            if not keep_curve:
                return {"ok": False, "reason": f"écartée : virage > {calage.MAX_BEND_DEG:g}°", "n_obs": 0}, None
            curve = bend
        mid = lonlats[len(lonlats) // 2]
        try:
            data = geo.get_json(roads.wfs_url(roads._cell(*mid)))
            reason = calage.junction_reason(roads.parse_sections(data), *mid)
        except Exception:  # noqa: BLE001
            reason = None
        if reason:
            return {"ok": False, "reason": "écartée : " + reason, "n_obs": 0}, None
    terrain = load_terrain(pos, origin, geo, cache)
    # Pente et dévers avant tout chargement d'image (les images pèsent l'essentiel du temps d'une fenêtre écartée).
    caps = [float("nan") if metadata.item_heading(f) is None else metadata.item_heading(f) for f in feats]
    slopes = [window_slopes(terrain, x, y, cap) for (x, y), cap in zip(pos, caps)]
    if not all(np.isfinite(terrain.height([p[0] for p in pos], [p[1] for p in pos]))) or any(s is None for s in slopes):
        return {"ok": False, "reason": "terrain LiDAR HD incomplet sous les photos", "n_obs": 0}, None
    if not no_filter:
        for sl in slopes:
            if abs(100.0 * math.tan(math.radians(sl[0]))) > MAX_SLOPE_PCT:
                return {"ok": False, "reason": f"écartée : pente en long > {MAX_SLOPE_PCT:g} %".replace(".", ","), "n_obs": 0}, None
            # Fenêtre gardée au titre des courbes : pas de seuil de dévers. Une route en courbe est presque toujours relevée, et le dévers
            # est l'un des effets étudiés avec le virage et la vitesse (constaté le 10/12/2026 : sinon aucune courbe n'est gardée).
            if curve is None and abs(100.0 * math.tan(math.radians(sl[1]))) > MAX_CROSS_PCT:
                return {"ok": False, "reason": f"écartée : dévers > {MAX_CROSS_PCT:g} %".replace(".", ","), "n_obs": 0}, None
    photos = []
    for f, (x, y) in zip(feats, pos):
        if quality == "bande":
            img, rows = load_image_band(f, cache)
        else:
            img, rows = load_image(f, quality, cache), None
        if img is None:
            return {"ok": False, "reason": "image absente", "n_obs": 0}, None
        photos.append({"id": f["id"], "x": x, "y": y, "heading": metadata.item_heading(f), "image": img, "rows": rows})
    profile = web_profils.profile_of(feats[0], profiles)
    pitch0, _ = web_profils.pitch_of(profile)
    roll0 = float((profile or {}).get("roll") or 0.0)
    height0 = float(profile["height"]) if profile else 1.95
    res = fit_window(photos, terrain, pitch0, roll0, height0, free_height, log=log, keep_raw=True)
    raw = res.pop("raw", None)
    if raw is not None:  # observations brutes en cache : `refit_window` et `--residus-azimut` s'en servent
        save_raw(raw_path(cache, feats[0]["id"], quality), raw, {"jour": str((feats[0].get("properties") or {}).get("datetime") or "")[:10],
                                                                 "vehicule": (profile or {}).get("outline"), "depart": (pitch0, roll0, height0),
                                                                 "virage": bend, "courbe": curve is not None,
                                                                 "dates": [(f.get("properties") or {}).get("datetime") for f in feats]})
    res["start"] = {"pitch": pitch0, "roll": roll0, "height": height0}
    if curve is not None:
        _mark_curve(res, curve)
    return res, profile


def _fr(value, digits=2, signed=False):
    if value is None:
        return "—"
    text = f"{value:+.{digits}f}" if signed else f"{value:.{digits}f}"
    return text.replace(".", ",")


def window_line(index, feats, res):
    span = math.hypot(*triangulation.local(*calage._lonlat(feats[-1]), *calage._lonlat(feats[0])))
    if res.get("n_obs", 0) == 0 or "pitch" not in res:
        return f"| {index} | {feats[0]['id']} | {len(feats)} | {span:.0f} | — | — | — | — | — | — | {res.get('reason', '')} |"
    verdict = "oui" if res["ok"] else "non : " + res["reason"]
    return (f"| {index} | {feats[0]['id']} | {len(feats)} | {span:.0f} | {res['n_obs']} | {_fr(res['pitch'], 2, True)} ± {_fr(res['sigma_pitch'])} "
            f"| {_fr(res['roll'], 2, True)} ± {_fr(res['sigma_roll'])} | {_fr(res['height'], 3)} | {_fr(100 * res['rms'], 1)} / {_fr(100 * res['rms_robust'], 1)} / {_fr(100 * res['outlier_share'], 0)} | "
            f"{res['dist'][0]:.1f} à {res['dist'][1]:.1f} | {verdict} |")


TABLE_HEAD = ("| n° | première photo | photos | longueur (m) | observations | tangage (°) | roulis (°, fiche : + = véhicule penché à droite) | hauteur (m) | rms brut / robuste (cm) / aberrantes (%) | distances (m) | retenue |\n"
              "|---|---|---|---|---|---|---|---|---|---|---|")


def band_lines(index, res):
    """Détail par tranche de distance d'une fenêtre : observations, rms brut et robuste (cm)."""
    if not res.get("bands"):
        return []
    parts = [f"{lo:g}–{hi:g} m : {n} obs., brut {_fr(100 * raw, 1)}, robuste {_fr(100 * rob, 1)}" if n else f"{lo:g}–{hi:g} m : aucune"
             for lo, hi, n, raw, rob in res["bands"]]
    return [f"- fenêtre {index} : " + " ; ".join(parts)]


def weighted_median(values, weights):
    """Médiane pondérée (poids positifs) : plus petite valeur dont le poids cumulé atteint la moitié du total."""
    pairs = sorted(zip(values, weights))
    half = sum(w for _, w in pairs) / 2.0
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= half:
            return v
    return pairs[-1][0]


def day_summary(results):
    """Médianes pondérées (1 / sigma²) du tangage, du roulis et de la hauteur (médiane simple) des fenêtres retenues, avec leur dispersion
    entre fenêtres (écart-type) et l'erreur de la moyenne (écart-type / racine de n) : c'est l'incertitude réelle, car les sigma de chaque
    fenêtre (internes) sont bien plus petits que cette dispersion."""
    kept = [r for r in results if r.get("ok")]
    if not kept:
        return None
    wp = [1.0 / max(r["sigma_pitch"], 0.01) ** 2 for r in kept]
    wr = [1.0 / max(r["sigma_roll"], 0.01) ** 2 for r in kept]
    spread = {k: (statistics.stdev([r[k] for r in kept]) if len(kept) > 1 else 0.0) for k in ("pitch", "roll", "height")}
    root_n = math.sqrt(len(kept))
    return {"n": len(kept), "pitch": weighted_median([r["pitch"] for r in kept], wp), "roll": weighted_median([r["roll"] for r in kept], wr),
            "height": statistics.median(r["height"] for r in kept),
            "pitch_spread": spread["pitch"], "roll_spread": spread["roll"], "height_spread": spread["height"],
            "pitch_sem": spread["pitch"] / root_n, "roll_sem": spread["roll"] / root_n, "height_sem": spread["height"] / root_n}


def summary_text(summary, lead=True):
    """Phrase de synthèse d'une journée : valeur, dispersion entre fenêtres (écart-type) et erreur de la moyenne."""
    parts = [f"{name} {_fr(summary[key], digits, key != 'height')}{unit} (écart-type {_fr(summary[key + '_spread'], digits)}, erreur de la moyenne {_fr(summary[key + '_sem'], digits)})"
             for name, key, digits, unit in (("tangage", "pitch", 2, "°"), ("roulis", "roll", 2, "°"), ("hauteur", "height", 3, " m"))]
    return ("\n" if lead else "") + f"{summary['n']} fenêtre(s) retenue(s) : " + ", ".join(parts) + "."


def day_windows(api, producer, day, count, cache):
    """Positions de départ de `count` fenêtres réparties sur la journée : [(séquence, index)], plus des candidates de rechange."""
    by_date = calage.list_producer_collections(producer, api)
    cols = by_date.get(day) or []
    seqs = []
    for c in cols:
        items = cached_items(api, c["id"], cache)
        if len(items) >= 10:
            seqs.append((c["id"], items))
    total = sum(len(i) for _, i in seqs)
    out = []
    if not total:
        return out
    n_cand = count * 4
    for w in range(n_cand):
        pos = int((w + 0.5) / n_cand * total)
        for cid, items in seqs:
            if pos < len(items):
                out.append((cid, items, pos))
                break
            pos -= len(items)
    return out


# --- Profil par séquence ----------------------------------------------------------------------------------------------------------------

def windows_target(length):
    """Nombre de fenêtres visées pour une séquence de `length` m : un pour 35 m, entre 4 et 12."""
    return max(SEQ_MIN_WINDOWS, min(SEQ_MAX_WINDOWS, int(length // SEQ_WINDOW_LENGTH)))


def candidate_order(n_cand, target):
    """Ordre d'essai de `n_cand` positions candidates régulièrement réparties : d'abord `target` positions espacées, puis les autres
    (rechanges si une fenêtre est écartée ou refusée)."""
    first = []
    for k in range(min(target, n_cand)):
        c = int((k + 0.5) * n_cand / min(target, n_cand))
        if c not in first:
            first.append(c)
    return first + [c for c in range(n_cand) if c not in first]


def _sem(sd, n):
    return sd / math.sqrt(n) if n else 0.0


def pool_summary(windows):
    """`day_summary` de fenêtres retenues (liste de résultats) ou None si aucune."""
    return day_summary([{**w, "ok": True} for w in windows])


def repose_between(a, b):
    """Vrai si deux séquences successives (dicts à `pitch`, `pitch_sem`) ont des montages différents : une repose, détectée sur le seul
    tangage (le roulis par séquence est trop bruité)."""
    return abs(b["pitch"] - a["pitch"]) > max(REPOSE_PITCH, REPOSE_FACTOR * math.hypot(a["pitch_sem"], b["pitch_sem"]))


def _weighted_mean(values, sems):
    weights = [1.0 / max(s, SEM_FLOOR) ** 2 for s in sems]
    return sum(v * w for v, w in zip(values, weights)) / sum(weights), math.sqrt(1.0 / sum(weights))


def assess_sequences(seqs):
    """Évalue les séquences (liste de dicts : id, day, start, vehicle, photos, length, target, windows retenues, fiche = (tangage, roulis)),
    triées par jour, véhicule puis début. Ajoute à chacune `summary` (None sans fenêtre retenue), `status` (« mesurée » ou
    « insuffisante »), `pitch`, `roll` (valeur retenue), `pitch_sem`, `roll_sem`, `pitch_sd`, `roll_sd`, `origin` (« mesurée », « journée »,
    « groupe voisin » ou « fiche ») et `group` (clé du groupe). Rend (séquences, groupes) ; groupe : key, day, vehicle, sequences (identifiants),
    pitch, roll, pitch_err, roll_err, pitch_sd, roll_sd, origin, n_windows."""
    seqs = sorted(seqs, key=lambda s: (s["day"], s["vehicle"], s["start"]))
    for s in seqs:
        s["summary"] = pool_summary(s["windows"])
        s["status"] = "mesurée" if s["summary"] and s["summary"]["n"] >= SEQ_MIN_WINDOWS else "insuffisante"
    groups = []
    by_day = {}
    for s in seqs:
        by_day.setdefault((s["day"], s["vehicle"]), []).append(s)
    for (day, vehicle), members in by_day.items():
        pool = pool_summary([w for s in members for w in s["windows"]])
        pool = pool if pool and pool["n"] >= SEQ_MIN_WINDOWS else None
        measured = [s for s in members if s["status"] == "mesurée"]
        for s in measured:
            sm = s["summary"]
            s.update(pitch=sm["pitch"], roll=sm["roll"], pitch_sem=sm["pitch_sem"], roll_sem=sm["roll_sem"],
                     pitch_sd=sm["pitch_spread"], roll_sd=sm["roll_spread"], origin="mesurée")
        day_groups = []
        for s in measured:
            if day_groups and not repose_between(day_groups[-1]["last"], s):
                day_groups[-1]["members"].append(s)
            else:
                day_groups.append({"members": [s]})
            day_groups[-1]["last"] = s
        for k, g in enumerate(day_groups):
            ms = g["members"]
            pitch, pitch_err = _weighted_mean([m["pitch"] for m in ms], [m["pitch_sem"] for m in ms])
            rolls = [w["roll"] for m in ms for w in m["windows"]]
            weights = [1.0 / max(w["sigma_roll"], 0.01) ** 2 for m in ms for w in m["windows"]]
            roll = sum(r * w for r, w in zip(rolls, weights)) / sum(weights)
            roll_sd = statistics.stdev(rolls) if len(rolls) > 1 else 0.0
            g.update(pitch=pitch, roll=roll, pitch_err=pitch_err, roll_err=_sem(roll_sd, len(rolls)),
                     pitch_sd=statistics.fmean(m["pitch_sd"] for m in ms), roll_sd=roll_sd,
                     origin="mesurée", n_windows=sum(m["summary"]["n"] for m in ms))
        if not day_groups:
            if pool:
                day_groups.append({"members": [], "pitch": pool["pitch"], "roll": pool["roll"], "pitch_err": pool["pitch_sem"],
                                   "roll_err": pool["roll_sem"], "pitch_sd": pool["pitch_spread"], "roll_sd": pool["roll_spread"],
                                   "origin": "journée", "n_windows": pool["n"]})
            else:
                fp, fr = members[0]["fiche"]
                day_groups.append({"members": [], "pitch": fp, "roll": fr, "pitch_err": None, "roll_err": None, "pitch_sd": None,
                                   "roll_sd": None, "origin": "fiche", "n_windows": 0})
        # Séquences insuffisantes : valeur de la journée (pool), à défaut la fiche ; rattachées au groupe mesuré précédent (ou au premier).
        for s in members:
            if s["status"] == "mesurée":
                continue
            before = [g for g in day_groups if g["members"] and g["members"][0]["start"] <= s["start"]]
            g = before[-1] if before else day_groups[0]
            if g["origin"] == "fiche" or (not g["members"] and g["origin"] == "journée"):
                src, origin = g, g["origin"]
            elif len(day_groups) > 1:
                src, origin = g, "groupe voisin"
            elif pool:
                src, origin = {"pitch": pool["pitch"], "roll": pool["roll"], "pitch_err": pool["pitch_sem"], "roll_err": pool["roll_sem"],
                               "pitch_sd": pool["pitch_spread"], "roll_sd": pool["roll_spread"]}, "journée"
            else:
                src, origin = {"pitch": s["fiche"][0], "roll": s["fiche"][1], "pitch_err": None, "roll_err": None, "pitch_sd": None,
                               "roll_sd": None}, "fiche"
            s.update(pitch=src["pitch"], roll=src["roll"], pitch_sem=src["pitch_err"], roll_sem=src["roll_err"],
                     pitch_sd=src["pitch_sd"], roll_sd=src["roll_sd"], origin=origin)
            g.setdefault("others", []).append(s)
        for k, g in enumerate(day_groups):
            g["key"] = f"{day}-{vehicle}-{k + 1}"
            g["day"], g["vehicle"] = day, vehicle
            g["sequences"] = [s["id"] for s in sorted(g["members"] + g.get("others", []), key=lambda s: s["start"])]
            if not g["members"]:  # groupe sans séquence mesurée : toutes les séquences du jour y sont rattachées
                g["sequences"] = [s["id"] for s in members]
            for s in g["members"] + g.get("others", []):
                s["group"] = g["key"]
            if not g["members"]:
                for s in members:
                    s["group"] = g["key"]
            g.pop("last", None)
            groups.append(g)
    for g in groups:
        g.pop("members", None)
        g.pop("others", None)
    return seqs, groups


def vehicle_heights(seqs):
    """Hauteur par véhicule (clé `outline`) sur toutes les fenêtres retenues : {véhicule: {n, height, sd, sem}} (médiane, écart-type
    entre fenêtres, erreur de la moyenne)."""
    values = {}
    for s in seqs:
        values.setdefault(s["vehicle"], []).extend(w["height"] for w in s["windows"])
    return {v: {"n": len(h), "height": statistics.median(h), "sd": (statistics.stdev(h) if len(h) > 1 else 0.0),
                "sem": _sem(statistics.stdev(h) if len(h) > 1 else 0.0, len(h))} for v, h in values.items() if h}


def _round_to(value, step):
    return round(round(value / step) * step, 10)


def _ceil_to(value, step):
    return round(math.ceil(value / step - 1e-9) * step, 10)


def proposed_profiles(groups, heights, profiles, seqs):
    """Fiches proposées (format de `donnees/profils-campagnes.json`, clé `sequences`) : une par groupe mesuré ou de journée (pas de fiche
    pour un groupe qui n'a que la fiche actuelle). `profiles` : fiches existantes, dont celle de la date donne véhicule, caméra, contour."""
    by_id = {s["id"]: s for s in seqs}
    out = []
    for g in groups:
        if g["origin"] == "fiche" or g["vehicle"] not in heights:
            continue
        base = by_id[g["sequences"][0]]["profile"]
        h = heights[g["vehicle"]]
        day_after = (datetime.date.fromisoformat(g["day"]) + datetime.timedelta(days=1)).isoformat()
        n_seq = len(g["sequences"])
        pitch_sigma = _ceil_to(max(PITCH_SIGMA_FLOOR, math.hypot(g["pitch_sd"] or 0.0, g["pitch_err"] or 0.0)), ATTITUDE_ROUND)
        roll_sigma = _ceil_to(max(ROLL_SIGMA_FLOOR, math.hypot(g["roll_sd"] or 0.0, g["roll_err"] or 0.0)), ATTITUDE_ROUND)
        method = (f"ajustement commun par séquence (tools/ajustement_fenetre.py --by-sequence, relief LiDAR HD, hauteur libre) : "
                  f"{g['n_windows']} fenêtres retenues sur {n_seq} séquence(s) du {g['day']} ; tangage {_fr(g['pitch'], 2, True)}° "
                  f"(erreur de la moyenne {_fr(g['pitch_err'])}°), roulis {_fr(g['roll'], 2, True)}° (erreur de la moyenne {_fr(g['roll_err'])}°), "
                  f"valeurs arrondies à {_fr(ATTITUDE_ROUND)}° ; hauteur : médiane de {h['n']} fenêtres du véhicule, écart-type "
                  f"{_fr(100 * h['sd'], 1)} cm" + ("" if g["origin"] == "mesurée" else " ; valeur de la journée entière (séquences insuffisantes)"))
        out.append({
            "id": f"cd21-seq-{g['key']}",
            "outline": base["outline"],
            "label": f"{base['label'].replace(' 2025,', '').replace(' 2026,', '')} : séquence(s) du {g['day']} ({g['key'].rsplit('-', 1)[1]})",
            "producer": base["producer"],
            "vehicle": base["vehicle"],
            "camera": base["camera"],
            "first": g["day"],
            "end": day_after,
            "sequences": list(g["sequences"]),
            "height": round(h["height"], 2),
            "height_sigma": max(0.02, _ceil_to(h["sd"], 0.01)),
            "roll": _round_to(g["roll"], ATTITUDE_ROUND),
            "roll_sigma": roll_sigma,
            "pitch": _round_to(g["pitch"], ATTITUDE_ROUND),
            "pitch_sigma": pitch_sigma,
            "method": method,
            "provenance": "proposition générée par tools/ajustement_fenetre.py --by-sequence (ticket #77), à valider avant intégration à "
                          "donnees/profils-campagnes.json ; la caméra est posée à la main sur le toit, le tangage et le roulis valent pour la pose du jour",
        })
    return out


def check_proposals(proposals, profiles):
    """Problèmes de `web_profils.check_profiles` pour les fiches existantes et proposées fusionnées en mémoire."""
    return web_profils.check_profiles(list(profiles) + list(proposals))


def sequence_table(seqs):
    lines = ["| séquence | début | photos | longueur (m) | fenêtres retenues / visées | tangage (°) | écart-type | erreur moy. | roulis (°) | écart-type | erreur moy. | origine | groupe |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in seqs:
        n = s["summary"]["n"] if s["summary"] else 0
        note = " (passe interrompue)" if s.get("interrupted") else ""
        lines.append(f"| {s['id']} | {s['start'][:16].replace('T', ' ')} | {s['photos']} | {s['length']:.0f} | {n} / {s['target']} | "
                     f"{_fr(s['pitch'], 2, True)} | {_fr(s['pitch_sd'])} | {_fr(s['pitch_sem'])} | {_fr(s['roll'], 2, True)} | {_fr(s['roll_sd'])} | "
                     f"{_fr(s['roll_sem'])} | {s['origin']}{' (' + s['status'] + ')' if s['status'] == 'insuffisante' else ''}{note} | {s['group']} |")
    return "\n".join(lines)


def group_table(groups):
    lines = ["| groupe | jour | véhicule | séquences | fenêtres | tangage (°) | erreur | roulis (°) | erreur | origine |", "|---|---|---|---|---|---|---|---|---|---|"]
    for g in groups:
        lines.append(f"| {g['key']} | {g['day']} | {g['vehicle']} | {len(g['sequences'])} | {g['n_windows']} | {_fr(g['pitch'], 2, True)} | {_fr(g['pitch_err'])} | "
                     f"{_fr(g['roll'], 2, True)} | {_fr(g['roll_err'])} | {g['origin']} |")
    return "\n".join(lines)


def height_table(heights):
    lines = ["| véhicule | fenêtres | hauteur (m) | écart-type (cm) | erreur de la moyenne (cm) |", "|---|---|---|---|---|"]
    for v, h in sorted(heights.items()):
        lines.append(f"| {v} | {h['n']} | {_fr(h['height'], 3)} | {_fr(100 * h['sd'], 1)} | {_fr(100 * h['sem'], 1)} |")
    return "\n".join(lines)


def report_markdown(seqs, groups, heights, proposals, problems, days, quality):
    reposes = {}
    for g in groups:
        reposes.setdefault((g["day"], g["vehicle"]), []).append(g)
    repose_lines = [f"- {day} ({vehicle}) : {len(gs)} groupes, {len(gs) - 1} repose(s) détectée(s)" for (day, vehicle), gs in sorted(reposes.items())]
    return "\n".join([
        f"## Profil par séquence ({', '.join(days)}, images {quality.upper()}, hauteur libre)\n",
        ("Tangage et roulis : médiane pondérée des fenêtres retenues de la séquence ; écart-type entre fenêtres ; erreur de la moyenne = écart-type / racine de n. "
         "Convention des fiches : tangage + = caméra relevée vers l'avant, roulis + = véhicule penché à droite.\n"),
        sequence_table(seqs), "\n### Groupes (séquences successives sans repose)\n", group_table(groups), "\n### Reposes\n", "\n".join(repose_lines),
        "\n### Hauteur par véhicule\n", height_table(heights),
        f"\n### Fiches proposées : {len(proposals)} (voir propositions-sequences.json)\n",
        "Vérification par `web_profils.check_profiles` avec les fiches existantes : " + ("aucun problème." if not problems else "problèmes : " + " ; ".join(problems)),
    ]) + "\n"


def sequence_length(items):
    """(longueur en m, indices des photos placées, distances cumulées) d'une séquence triée."""
    idx, cum, last, total = [], [], None, 0.0
    for k, f in enumerate(items):
        pos = calage._lonlat(f)
        if pos is None:
            continue
        if last is not None:
            total += math.hypot(*triangulation.local(pos[0], pos[1], last[0], last[1]))
        last = pos
        idx.append(k)
        cum.append(total)
    return total, idx, cum


class ResultStore:
    """Résultats de fenêtres déjà calculés, en JSON lignes (une passe interrompue ou une passe commune les réutilise). Plusieurs processus
    peuvent ajouter des lignes au même fichier (un `ResultStore` par processus) : chaque ligne est écrite en un seul `os.write` en mode ajout."""

    def __init__(self, path):
        self.path, self.data = Path(path) if path else None, {}
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.data[rec["key"]] = rec["res"]

    def get(self, key):
        return self.data.get(key)

    def put(self, key, res):
        res = json.loads(json.dumps(res, default=float))
        self.data[key] = res
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = (json.dumps({"key": key, "res": res}, ensure_ascii=False) + "\n").encode("utf-8")
            fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o644)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)


def candidate_count(length, target):
    """Nombre de positions candidates (grille de base) d'une séquence de `length` m pour `target` fenêtres visées."""
    return max(target, min(3 * target, int(length // SEQ_CANDIDATE_LENGTH)))


def _window_result(feats, args, geo, cache, profiles, store, log, keep_curve, suffix=""):
    """Résultat d'une fenêtre : dans `store` s'il y est, sinon réajusté depuis les observations en cache (`--refit`) ou calculé par `run_window`.
    Rend None si le calcul échoue (message dans `log`). `suffix` : ajouté à la clé du `store` (le mode `--courbes-seules` ne réutilise pas
    les écarts d'avant, qui ont pu être posés sans `keep_curve`)."""
    quality = _quality(args)
    key = f"{feats[0]['id']}|{quality}|libre{suffix}"
    npz = raw_path(cache, feats[0]["id"], quality)
    refit = getattr(args, "refit", False) and npz.exists()
    kp, kr = getattr(args, "kp", 0.0) or 0.0, getattr(args, "kr", 0.0) or 0.0
    heights = getattr(args, "hauteur_fixe", None)
    if refit:
        key += "|refit" + (f"|kp={kp:g}|kr={kr:g}" if kp or kr else "") + ("|h=" + ",".join(f"{k}={v:.3f}" for k, v in sorted(heights.items())) if heights else "")
    res = store.get(key)
    if res is None and refit:
        raw = load_raw(npz)
        acc = flagged = None
        if feats[0].get("collection") is not None:  # déjà calculées par `run_day` (séquence chargée) : sans coût
            acc, flagged = sequence_accelerations(feats[0]["collection"], api=args.api, cache=cache)
        height = (heights or {}).get(raw.get("vehicule"))
        res = refit_window(raw, free_height=height is None, height=height, offsets=window_offsets(raw["ids"], acc, kp, kr))
        if acc is not None:
            res["accel"] = acceleration_stats(raw["ids"], acc, flagged)
        if raw.get("courbe"):
            _mark_curve(res, float(raw["virage"]))
        store.put(key, res)
    elif res is None:
        try:
            res, _ = run_window(feats, args.api, quality, True, geo, cache, profiles, keep_curve=keep_curve)
        except Exception as exc:  # noqa: BLE001
            log(f"  fenêtre {feats[0]['id']} : {type(exc).__name__} : {exc}")
            return None
        store.put(key, res)
    return res


def curve_windows(items, n):
    """Au plus `n` fenêtres en virage (> `calage.MAX_BEND_DEG`) d'une séquence, sans recouvrement, réparties sur sa longueur, sans réseau.
    Fenêtres candidates : `pick_window` tous les 3 indices de photo, gardées dans l'ordre si leur première photo suit la dernière de la
    précédente retenue ; parmi elles, des indices régulièrement espacés (le plus simple pour couvrir toute la séquence)."""
    index = {f["id"]: k for k, f in enumerate(items)}
    cands, last_end = [], -1
    for start in range(0, len(items), 3):
        if start <= last_end:
            continue
        feats = pick_window(items, start)
        if not feats:
            continue
        bend = window_bend(feats)
        if bend is not None and bend > calage.MAX_BEND_DEG and index[feats[0]["id"]] > last_end:
            cands.append(feats)
            last_end = index[feats[-1]["id"]]
    if n <= 0:
        return []
    if len(cands) <= n:
        return cands
    return [cands[int((i + 0.5) * len(cands) / n)] for i in range(n)]


def run_curves(cid, items, wanted, args, geo, cache, profiles, store, deadline, log):
    """Mode `--courbes-seules` : calcule des fenêtres en courbe d'une séquence (`curve_windows`), toutes avec `keep_curve`.
    Rend (fenêtres en courbe gardées, fenêtres essayées, interrompue)."""
    chosen = curve_windows(items, wanted)
    log(f"{cid} : {len(chosen)} fenêtre(s) en virage choisie(s) pour {wanted} visées")
    kept = tried = 0
    for feats in chosen:
        if time.time() > deadline:
            return kept, tried, True
        res = _window_result(feats, args, geo, cache, profiles, store, log, keep_curve=True, suffix="|courbes")
        if res is None:
            continue
        tried += 1
        if res.get("courbe") is not None:
            kept += 1
            log(f"  fenêtre {feats[0]['id']} en courbe ({_fr(res['courbe'], 1)}°) : observations gardées")
        else:
            log(f"  fenêtre {feats[0]['id']} {res.get('reason')}")
    return kept, tried, False


def run_sequence(cid, items, target, args, geo, cache, profiles, store, deadline, log,
                 extend=True, max_positions=None, fine_only=False, n_cand=None, seen=None):
    """Fenêtres d'une séquence réparties sur sa longueur : jusqu'à `target` retenues. `deadline` : échéance en `time.time()` (commune à tous
    les processus). Si toutes les candidates sont épuisées avec moins de `target` retenues, une grille `SEQ_EXTEND_FACTOR` fois plus fine
    est essayée (au plus `n_cand` positions de plus : le volume ne dépasse jamais `SEQ_EXTEND_FACTOR` fois le volume de base).
    Rend (résultats retenus, essais, fenêtres en courbe gardées, interrompue, étendue).
    `extend` faux : pas d'extension. `max_positions` : au plus ce nombre de positions parcourues par grille. `fine_only` : seulement les positions
    nouvelles de la grille fine (la grille de base a déjà été parcourue, avec `n_cand` positions et l'ensemble `seen` des fenêtres déjà vues)."""
    length, idx, cum = sequence_length(items)
    n_cand = n_cand or candidate_count(length, target)
    kept = []
    seen = set() if seen is None else seen
    state = {"tried": 0, "curves": 0}  # curves : fenêtres en courbe gardées (observations seules, hors fiches)

    def walk(order, n_grid):
        """Essaie les positions `order` d'une grille de `n_grid` positions ; rend vrai si l'échéance est dépassée."""
        for c in order[:max_positions]:
            if len(kept) >= target:
                break
            if time.time() > deadline:
                return True
            at = bisect.bisect_left(cum, (c + 0.5) / n_grid * length)
            pos = idx[min(at, len(idx) - 1)]
            feats = None
            for start in range(pos, min(len(items), pos + 40), 3):
                feats = pick_window(items, start)
                if feats:
                    break
            if not feats or feats[0]["id"] in seen:
                continue
            seen.add(feats[0]["id"])
            res = _window_result(feats, args, geo, cache, profiles, store, log, keep_curve=state["curves"] < getattr(args, "courbes", 0))
            if res is None:
                continue
            if res.get("courbe") is not None:
                state["curves"] += 1
                log(f"  fenêtre {feats[0]['id']} en courbe ({_fr(res['courbe'], 1)}°) : observations gardées")
                continue
            if res.get("reason", "").startswith("écartée"):
                log(f"  fenêtre {feats[0]['id']} {res['reason']}")
                continue
            state["tried"] += 1
            if res.get("ok"):
                kept.append(res)
            else:
                log(f"  fenêtre {feats[0]['id']} refusée : {res.get('reason')}")
        return False

    if not fine_only and walk(candidate_order(n_cand, target), n_cand):
        return kept, state["tried"], state["curves"], True, False
    if len(kept) >= target or SEQ_EXTEND_FACTOR <= 1 or not (extend or fine_only):
        return kept, state["tried"], state["curves"], False, False
    n_fine = SEQ_EXTEND_FACTOR * n_cand
    log(f"{cid} : {len(kept)} retenue(s) sur {target} visées, recherche étendue (×{SEQ_EXTEND_FACTOR})")
    extra = candidate_order(n_fine, n_fine - n_cand)[:n_fine - n_cand]  # positions régulièrement espacées de la grille fine
    interrupted = walk(extra, n_fine)
    return kept, state["tried"], state["curves"], interrupted, True


class SharedGeoRateLimiter(calage.GeoRateLimiter):
    """Limiteur Géoplateforme dont l'instant de la dernière requête est partagé entre processus (`multiprocessing.Value` et verrou) :
    la limite globale (un écart minimal entre deux requêtes) reste la même quel que soit le nombre de processus. Les autres méthodes
    (`get_json`, `post_elevations`) passent par `wait`."""

    def __init__(self, lock, last, gap=calage.MIN_GAP_GEOPF):
        super().__init__(gap)
        self.lock, self.shared_last = lock, last

    def wait(self):
        with self.lock:
            delay = self.gap - (time.monotonic() - self.shared_last.value)  # monotonic : même horloge dans tous les processus (Linux)
            if delay > 0:
                time.sleep(delay)
            self.shared_last.value = time.monotonic()


_SHARED_GEO = None  # (verrou, instant) posé dans chaque processus travailleur par `_init_worker`


CURVES_MORE_SEQUENCES = 2  # --courbes-seules --une-sequence : séquences de plus, au plus, si la plus longue a trop peu de courbes


def _init_worker(lock, last):
    global _SHARED_GEO
    _SHARED_GEO = (lock, last)


def run_day(day, collections, args, profiles, deadline, geo=None):
    """Séquences d'une journée (`collections` : ses collections du producteur) : fenêtres ajustées, une liste de dictionnaires par séquence
    (voir `assess_sequences`). Fonction de niveau module : un processus travailleur peut l'appeler. `deadline` : échéance en `time.time()`.
    Sans `geo`, le limiteur est celui du pool (`_init_worker`), sinon un limiteur ordinaire."""
    if geo is None:
        geo = SharedGeoRateLimiter(*_SHARED_GEO) if _SHARED_GEO else calage.GeoRateLimiter()
    cache = Path(args.cache)
    store = ResultStore(args.results_cache or Path(args.out) / "fenetres.jsonl")
    log = lambda m: print(m if m.startswith(day) else f"{day} {m}", file=sys.stderr, flush=True)
    seqs = []
    loaded = []  # (collection, photos, longueur, fiche) des séquences exploitables
    for c in collections:
        items = cached_items(args.api, c["id"], cache)
        if len(items) < 10:
            continue
        if getattr(args, "refit", False):
            sequence_accelerations(c["id"], items)
        length, _, _ = sequence_length(items)
        profile = web_profils.profile_of(items[0], profiles)
        if profile is None:
            log(f"{c['id']} : aucune fiche pour cette date, ignorée")
            continue
        loaded.append((c, items, length, profile))

    def record(c, items, length, profile, target, res, append=True, **extra):
        kept, tried, curves, interrupted, extended = res
        log(f"  {len(kept)} retenue(s) sur {tried} ajustée(s), {curves} en courbe gardée(s)")
        rec = {"id": c["id"], "day": day, "start": str((items[0].get("properties") or {}).get("datetime") or day),
                     "vehicle": profile["outline"], "photos": len(items), "length": length, "target": target, "windows": kept,
                     "tried": tried, "curves": curves, "extended": extended, "interrupted": interrupted, "profile": profile,
                     "fiche": (web_profils.pitch_of(profile)[0], float(profile.get("roll") or 0.0)), **extra}
        if append:
            seqs.append(rec)
        return rec

    if getattr(args, "courbes_seules", False):
        # Pas de fiche, pas de compléments : seulement des fenêtres en courbe. Avec --une-sequence : la plus longue de chaque groupe (journée et
        # véhicule), puis au plus CURVES_MORE_SEQUENCES suivantes si elle a moins de courbes exploitables que visé.
        wanted = getattr(args, "courbes", 0)
        groups = {}
        for entry in loaded:
            groups.setdefault(entry[3]["outline"] if getattr(args, "une_sequence", False) else entry[0]["id"], []).append(entry)
        for key, group in groups.items():
            group.sort(key=lambda e: -e[2])
            if getattr(args, "une_sequence", False):
                group = group[:1 + CURVES_MORE_SEQUENCES]
            total = tried = 0
            interrupted = False
            used = []
            for c, items, length, profile in group:
                if total >= wanted or interrupted:
                    break
                got, essais, interrupted = run_curves(c["id"], items, wanted - total, args, geo, cache, profiles, store, deadline, log)
                total, tried = total + got, tried + essais
                used.append(c["id"])
            c, items, length, profile = group[0]
            seqs.append({"id": c["id"], "day": day, "vehicle": profile["outline"], "photos": len(items), "length": length, "target": wanted,
                         "curves": total, "tried": tried, "interrupted": interrupted, "sequences": used})
        if not seqs:
            log("aucune séquence exploitable")
        return seqs
    if getattr(args, "une_sequence", False):
        by_vehicle = {}
        for entry in loaded:
            by_vehicle.setdefault(entry[3]["outline"], []).append(entry)
        for vehicle, group in by_vehicle.items():
            group.sort(key=lambda e: -e[2])
            first = group[0]
            key = f"{day}|{vehicle}"
            log(f"{day} {vehicle} : {len(group)} séquence(s), la plus longue {first[0]['id']} ({first[2]:.0f} m)")
            _run_group(key, group, args, geo, cache, profiles, store, deadline, log, record)
        if not seqs:
            log("aucune séquence exploitable")
        return seqs
    for c, items, length, profile in loaded:
        target = windows_target(length)
        log(f"{day} {c['id']} : {len(items)} photos, {length:.0f} m, {target} fenêtres visées ({time.strftime('%H:%M:%S')})")
        record(c, items, length, profile, target,
               run_sequence(c["id"], items, target, args, geo, cache, profiles, store, deadline, log))
    if not seqs:
        log("aucune séquence exploitable")
    return seqs


def _run_group(key, group, args, geo, cache, profiles, store, deadline, log, record):
    """Avec `--une-sequence` : la plus longue séquence d'un groupe (journée et véhicule), puis au besoin les suivantes (cible : le manque), puis
    la grille fine de la première, sans dépasser `SEQ_EXTEND_FACTOR` fois ses positions candidates au total. `group` : séquences triées par
    longueur décroissante ; `record` enregistre le résultat d'une séquence et rend son dictionnaire."""
    c, items, length, profile = group[0]
    target0 = windows_target(length)
    n_cand0 = candidate_count(length, target0)
    budget = SEQ_EXTEND_FACTOR * n_cand0
    log(f"{key} : {c['id']}, {len(items)} photos, {length:.0f} m, {target0} fenêtres visées ({time.strftime('%H:%M:%S')})")
    seen0 = set()
    res = run_sequence(c["id"], items, target0, args, geo, cache, profiles, store, deadline, log, extend=False, seen=seen0)
    rec = record(c, items, length, profile, target0, res, groupe=key, complement=False)
    total, used, interrupted = len(res[0]), n_cand0, res[3]
    computed = 1
    for c2, items2, length2, profile2 in group[1:]:
        missing, left = target0 - total, budget - used
        if missing <= 0 or left <= 0 or interrupted:
            break
        log(f"{key} : {c2['id']} en complément, {missing} fenêtre(s) manquante(s), {left} position(s) au plus")
        res2 = run_sequence(c2["id"], items2, missing, args, geo, cache, profiles, store, deadline, log,
                            extend=False, max_positions=left)
        # Même journée, même véhicule, donc même montage : les fenêtres du complément s'ajoutent à la première séquence (seule dans `seqs`),
        # sinon un complément de moins de SEQ_MIN_WINDOWS fenêtres serait « insuffisant » et ses fenêtres perdues pour la fiche.
        rec2 = record(c2, items2, length2, profile2, missing, res2, append=False)
        rec["windows"] = rec["windows"] + rec2["windows"]
        rec.update(tried=rec["tried"] + rec2["tried"], curves=rec["curves"] + rec2["curves"], interrupted=rec["interrupted"] or rec2["interrupted"])
        rec.setdefault("complements", []).append(c2["id"])
        total += len(res2[0])
        computed += 1
        used += min(left, candidate_count(length2, missing))
        interrupted = res2[3]
    missing, left = target0 - total, budget - used
    if missing > 0 and left > 0 and not interrupted:
        res3 = run_sequence(c["id"], items, missing, args, geo, cache, profiles, store, deadline, log,
                            max_positions=left, fine_only=True, n_cand=n_cand0, seen=seen0)
        # Plus de séquence de complément : les fenêtres de l'extension s'ajoutent à la première séquence.
        rec["windows"] = rec["windows"] + res3[0]
        rec.update(tried=rec["tried"] + res3[1], curves=rec["curves"] + res3[2], extended=True, interrupted=res3[3])
    rec["autres"] = [e[0]["id"] for e in group[computed:]]  # non calculées : à refaire en fractionné si le groupe est insuffisant


def _group_redo(members):
    """Éléments à refaire des groupes (journée et véhicule) d'une passe `--une-sequence` : `members` : séquences calculées, groupées par `groupe`."""
    out = []
    for group in members.values():
        first = next(s for s in group if not s["complement"])
        comps = list(first.get("complements") or [])  # fenêtres déjà fusionnées dans la première séquence (`_run_group`)
        kept = sum(len(s["windows"]) for s in group)
        interrupted = any(s.get("interrupted") for s in group)
        extended = any(s.get("extended") for s in group)
        if interrupted:
            reason = f"interrompue (échéance), {kept} retenue(s) sur {first['target']} visées"
        elif kept < first["target"]:
            more = f", avec {len(comps)} séquence{'s' if len(comps) > 1 else ''} de complément" if comps else ""
            more += f", volume ×{SEQ_EXTEND_FACTOR} atteint" if extended or comps else ""
            reason = f"trop peu de fenêtres retenues ({kept} sur {first['target']}{more})"
        else:
            continue
        out.append({"day": first["day"], "vehicle": first["vehicle"], "id": first["id"], "complements": comps,
                    "target": first["target"], "kept": kept, "tried": sum(s.get("tried", 0) for s in group), "extended": extended,
                    "interrupted": interrupted, "raison": reason, "autres_sequences": list(first.get("autres") or [])})
    return out


def sequences_to_redo(seqs, days):
    """À refaire en fractionné. Sans `--une-sequence` : les séquences qui ont moins de fenêtres retenues que visées (même après l'extension) ou
    qui ont été interrompues. Avec (séquences à clé `groupe`) : les groupes journée et véhicule dont le total retenu est inférieur à la cible de
    leur première séquence, ou dont une séquence a été interrompue. Dans les deux cas, les journées sans aucune séquence exploitable (`id` None).
    `seqs` : dictionnaires de `run_day` ; `days` : journées demandées."""
    out = []
    members = {}
    for s in seqs:
        if "groupe" in s:
            members.setdefault(s["groupe"], []).append(s)
            continue
        kept = len(s["windows"])
        if s.get("interrupted"):
            reason = f"interrompue (échéance), {kept} retenue(s) sur {s['target']} visées"
        elif kept < s["target"]:
            after = f", après extension ×{SEQ_EXTEND_FACTOR}" if s.get("extended") else ""
            reason = f"trop peu de fenêtres retenues ({kept} sur {s['target']}{after})"
        else:
            continue
        out.append({"day": s["day"], "id": s["id"], "vehicle": s["vehicle"], "photos": s["photos"], "length": s["length"], "target": s["target"],
                    "kept": kept, "tried": s.get("tried", 0), "extended": bool(s.get("extended")), "interrupted": bool(s.get("interrupted")),
                    "raison": reason})
    out += _group_redo(members)
    done = {s["day"] for s in seqs}
    for day in dict.fromkeys(days):
        if day not in done:
            out.append({"day": day, "id": None, "vehicle": None, "photos": 0, "length": 0.0, "target": 0, "kept": 0, "tried": 0,
                        "extended": False, "interrupted": False, "raison": "aucune séquence exploitable"})
    return out


def redo_markdown(redo):
    """Section « À refaire en fractionné » de sortie.md."""
    lines = ["\n## À refaire en fractionné\n"]
    if not redo:
        return "\n".join(lines + ["Aucune."]) + "\n"
    lines += [f"- {r['day']} {(r.get('vehicle') + ' ') if r.get('vehicle') and 'complements' in r else ''}{r['id'] or '(journée entière)'} : {r['raison']}"
              + (f" ; autres séquences du groupe : {', '.join(r['autres_sequences'])}" if r.get("autres_sequences") else "") for r in redo]
    return "\n".join(lines) + "\n"


def curves_to_redo(seqs, days, wanted):
    """Séquences (ou groupes) d'une passe `--courbes-seules` qui ont moins de `wanted` courbes gardées, et journées sans séquence exploitable."""
    out = []
    for s in seqs:
        if s["interrupted"]:
            reason = f"interrompue (échéance), {s['curves']} courbe(s) sur {wanted} visées"
        elif s["curves"] < wanted:
            reason = f"peu de courbes exploitables ({s['curves']} sur {wanted})"
        else:
            continue
        out.append({"day": s["day"], "id": s["id"], "vehicle": s["vehicle"], "kept": s["curves"], "target": wanted, "raison": reason})
    done = {s["day"] for s in seqs}
    out += [{"day": d, "id": None, "vehicle": None, "kept": 0, "target": wanted, "raison": "aucune séquence exploitable"}
            for d in dict.fromkeys(days) if d not in done]
    return out


def _curves_report(seqs, days, args, out):
    """Fin d'une passe `--courbes-seules` : sortie.md (courbes gardées par journée et par véhicule) et a-refaire.json ; ni fiche proposée ni
    propositions-sequences.json."""
    wanted = getattr(args, "courbes", 0)
    redo = curves_to_redo(seqs, days, wanted)
    lines = ["# Fenêtres en courbe (--courbes-seules)", "", f"Visées : {wanted} par séquence ; observations dans le cache, jamais retenues pour une fiche.", "",
             "| Journée | Véhicule | Séquence | Courbes gardées | Essayées |", "|---|---|---|---|---|"]
    lines += [f"| {s['day']} | {s['vehicle']} | {s['id']} | {s['curves']} | {s['tried']} |" for s in seqs]
    lines += ["", "## Peu de courbes", ""] + ([f"- {r['day']} {r['id'] or '(journée entière)'} : {r['raison']}" for r in redo] or ["Aucune."])
    text = "\n".join(lines) + "\n"
    (out / "a-refaire.json").write_text(json.dumps({"version": 1, "sequences": redo}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "sortie.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def by_sequence(args, profiles):
    """Passe `--by-sequence` : toutes les séquences des journées `args.day`, `args.jobs` journées en parallèle (processus). Écrit sortie.md
    et propositions-sequences.json dans `args.out`."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 60.0 * args.max_minutes
    by_date = calage.list_producer_collections(args.producer, args.api)
    days = list(dict.fromkeys(args.day))  # une journée donnée deux fois n'est calculée qu'une fois
    if args.refit and args.hauteur_vehicule:  # second tour à hauteur fixée (C) : valeurs données, ou médiane des fenêtres du véhicule de la passe
        args.hauteur_fixe = parse_vehicle_heights(args.hauteur_vehicule)
        if args.hauteur_fixe is None:
            args.hauteur_fixe = _heights_from_rows(scan_days(days, by_date, args, profiles, [(args.kp or 0.0, args.kr or 0.0, None)])[0])
            print(f"Hauteurs fixées (médiane des fenêtres de la passe) : {args.hauteur_fixe}", file=sys.stderr)
    jobs = min(max(1, getattr(args, "jobs", 1)), len(days))
    if jobs <= 1:
        geo = calage.GeoRateLimiter()
        per_day = [run_day(day, by_date.get(day) or [], args, profiles, deadline, geo) for day in days]
    else:
        lock, last = multiprocessing.Lock(), multiprocessing.Value("d", 0.0, lock=False)
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs, initializer=_init_worker, initargs=(lock, last)) as pool:
            futures = [pool.submit(run_day, day, by_date.get(day) or [], args, profiles, deadline) for day in days]
            per_day = [f.result() for f in futures]  # dans l'ordre de --day
    seqs = [s for day_seqs in per_day for s in day_seqs]
    if args.refit:
        print(dynamics_report(days, by_date, args, profiles, out))
    if getattr(args, "courbes_seules", False):
        return _curves_report(seqs, days, args, out)
    redo = sequences_to_redo(seqs, days)
    seqs, groups = assess_sequences(seqs)
    heights = vehicle_heights(seqs)
    proposals = proposed_profiles(groups, heights, profiles, seqs)
    problems = check_proposals(proposals, profiles)
    for p in proposals:  # chaque séquence du groupe doit retrouver sa fiche proposée
        for sid in p["sequences"]:
            item = {"collection": sid, "providers": [{"id": p["producer"]}], "properties": {"datetime": f"{p['first']}T12:00:00Z"}}
            found = web_profils.profile_of(item, list(profiles) + proposals)
            if found is None or found["id"] != p["id"]:
                problems.append(f"{p['id']} : la séquence {sid} ne retrouve pas sa fiche")
    text = report_markdown(seqs, groups, heights, proposals, problems, args.day, _quality(args)) + redo_markdown(redo)
    (out / "a-refaire.json").write_text(json.dumps({"version": 1, "sequences": redo}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "sortie.md").write_text(text, encoding="utf-8")
    (out / "propositions-sequences.json").write_text(json.dumps({"version": 1, "profiles": proposals}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(text)
    return 0


# --- Termes dynamiques : réajustement de toutes les fenêtres en cache, critère de choix de kp et kr ---------------------------------------

MIN_SD_WINDOWS = 3  # fenêtres droites retenues au moins pour qu'une dispersion entre fenêtres compte


def _first_ids(cache, quality):
    """{UUID de la première photo : chemin du npz} des observations en cache de cette qualité."""
    return {p.name[4:40]: p for p in (Path(cache) / "obs").glob(f"obs-*-{quality}.npz")}


def cached_days(cache, quality):
    """Journées (AAAA-MM-JJ) des observations en cache, triées (lecture du seul champ `jour` de chaque npz)."""
    days = set()
    for path in _first_ids(cache, quality).values():
        with np.load(path, allow_pickle=False) as z:
            if "jour" in z.files:
                days.add(str(z["jour"]))
    days.discard("")
    return sorted(days)


def scan_day(day, collections, args, profiles, cells):
    """Réajuste toutes les fenêtres en cache (droites et en courbe) des séquences d'une journée, pour chaque cellule de `cells` (liste de
    (kp, kr, hauteurs par véhicule ou None)). Rend {indice de cellule : liste de lignes {seq, vehicle, courbe, id, ok, pitch, roll, height,
    rms_robust, accel}}. Les séquences sont lues une fois et les observations gardées en mémoire d'une cellule à l'autre."""
    cache = Path(args.cache)
    files = _first_ids(cache, _quality(args))
    out = {k: [] for k in range(len(cells))}
    raws = {}
    for c in collections:
        if not files:
            break
        items = cached_items(args.api, c["id"], cache)
        profile = web_profils.profile_of(items[0], profiles) if items else None
        mine = [fid for fid in (f["id"] for f in items) if fid in files]
        if not mine:
            continue
        acc, flagged = sequence_accelerations(c["id"], items)
        vehicle = (profile or {}).get("outline")
        for fid in mine:
            raw = raws.get(fid)
            if raw is None:
                raw = raws[fid] = load_raw(files.pop(fid))
            vehicle_w = vehicle or raw.get("vehicule")
            for k, (kp, kr, heights) in enumerate(cells):
                height = (heights or {}).get(vehicle_w)
                res = refit_window(raw, free_height=height is None, height=height, offsets=window_offsets(raw["ids"], acc, kp, kr))
                curve = bool(raw.get("courbe"))
                if curve:
                    _mark_curve(res, float(raw["virage"]))
                out[k].append({"seq": c["id"], "day": day, "vehicle": vehicle_w, "courbe": curve, "id": fid,
                               "ok": bool(res.get("ok_hors_courbe") if curve else res.get("ok")), "pitch": res.get("pitch"), "roll": res.get("roll"),
                               "height": res.get("height"), "rms_robust": res.get("rms_robust"), "accel": acceleration_stats(raw["ids"], acc, flagged)})
    return out


def _median(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.median(values) if values else None


def _sd(values):
    values = [v for v in values if v is not None and math.isfinite(v)]
    return statistics.stdev(values) if len(values) >= 2 else None


def sequence_dynamics(rows):
    """Une ligne par séquence : médiane et écart-type (entre fenêtres) du tangage et du roulis des fenêtres droites retenues, médiane de celles
    en courbe (observations exploitables), et écart courbes - droites."""
    seqs = {}
    for r in rows:
        if r["ok"] and r["pitch"] is not None:
            seqs.setdefault(r["seq"], []).append(r)
    out = []
    for seq, rs in seqs.items():
        straight, curves = [r for r in rs if not r["courbe"]], [r for r in rs if r["courbe"]]
        e = {"seq": seq, "day": rs[0]["day"], "vehicle": rs[0]["vehicle"], "n": len(straight), "n_curves": len(curves),
             "pitch": _median([r["pitch"] for r in straight]), "roll": _median([r["roll"] for r in straight]),
             "pitch_sd": _sd([r["pitch"] for r in straight]) if len(straight) >= MIN_SD_WINDOWS else None,
             "roll_sd": _sd([r["roll"] for r in straight]) if len(straight) >= MIN_SD_WINDOWS else None,
             "pitch_curve": _median([r["pitch"] for r in curves]), "roll_curve": _median([r["roll"] for r in curves])}
        both = e["pitch"] is not None and e["pitch_curve"] is not None
        e["d_pitch"] = e["pitch_curve"] - e["pitch"] if both else None
        e["d_roll"] = e["roll_curve"] - e["roll"] if both else None
        out.append(e)
    return sorted(out, key=lambda e: (e["day"], e["vehicle"] or "", e["seq"]))


def vehicle_dynamics(rows):
    """Critère par véhicule (et « tous ») : médiane sur les séquences de la dispersion du tangage et du roulis entre fenêtres droites, médiane de
    l'écart courbes - droites, écart robuste moyen des résidus (cm) des fenêtres exploitables, nombres de séquences et de fenêtres."""
    out = {}
    seqs = sequence_dynamics(rows)
    for vehicle in sorted({e["vehicle"] or "?" for e in seqs}) + ["tous"]:
        es = [e for e in seqs if vehicle == "tous" or (e["vehicle"] or "?") == vehicle]
        rs = [r for r in rows if r["ok"] and r["rms_robust"] is not None and (vehicle == "tous" or (r["vehicle"] or "?") == vehicle)]
        out[vehicle] = {"sequences": len(es), "windows": len(rs), "pitch_sd": _median([e["pitch_sd"] for e in es]), "roll_sd": _median([e["roll_sd"] for e in es]),
                        "d_pitch": _median([e["d_pitch"] for e in es]), "d_roll": _median([e["d_roll"] for e in es]),
                        "rms_cm": 100.0 * statistics.fmean(r["rms_robust"] for r in rs) if rs else None}
    return out


def _heights_from_rows(rows):
    """Hauteur de caméra par véhicule : médiane des fenêtres droites retenues de la passe (hauteur libre)."""
    by = {}
    for r in rows:
        if r["ok"] and not r["courbe"] and r["height"] is not None:
            by.setdefault(r["vehicle"], []).append(r["height"])
    return {v: round(statistics.median(h), 3) for v, h in by.items() if v}


def scan_days(days, by_date, args, profiles, cells):
    """`scan_day` des journées `days`, `args.jobs` processus en parallèle. Rend {indice de cellule : lignes de toutes les journées}."""
    jobs = min(max(1, getattr(args, "jobs", 1)), max(1, len(days)))
    if jobs <= 1:
        results = [scan_day(day, by_date.get(day) or [], args, profiles, cells) for day in days]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(scan_day, day, by_date.get(day) or [], args, profiles, cells) for day in days]
            results = [f.result() for f in futures]
    return {k: [r for res in results for r in res[k]] for k in range(len(cells))}


def _sign(value, digits=2):
    return "—" if value is None else _fr(value, digits, True)


def _plain(value, digits=2):
    return "—" if value is None else _fr(value, digits)


def dynamics_markdown(cells_rows, cells):
    """Rapport par séquence des cellules (kp, kr, hauteurs) : tangage et roulis médians des fenêtres droites et en courbe, écarts-types."""
    lines = ["", "## Termes dynamiques : tangage et roulis par séquence", "",
             ("Médiane des fenêtres droites retenues, médiane des fenêtres en courbe exploitables (observations gardées, hors fiches), écart-type entre "
              "fenêtres droites (au moins trois). Critère : les courbes rejoignent les droites (écart proche de 0) et la dispersion baisse."), ""]
    for k, (kp, kr, heights) in enumerate(cells):
        lines += [f"### kp = {_fr(kp, 2, True)} °/g, kr = {_fr(kr, 2, True)} °/g" + (f", hauteurs fixées {heights}" if heights else ""), "",
                  "| journée | véhicule | séquence | droites | tangage | écart-type | roulis | écart-type | courbes | tangage | roulis | tangage c. − d. | roulis c. − d. |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for e in sequence_dynamics(cells_rows[k]):
            lines.append(f"| {e['day']} | {e['vehicle']} | {e['seq']} | {e['n']} | {_sign(e['pitch'])} | {_plain(e['pitch_sd'])} | {_sign(e['roll'])} | "
                         f"{_plain(e['roll_sd'])} | {e['n_curves']} | {_sign(e['pitch_curve'])} | {_sign(e['roll_curve'])} | {_sign(e['d_pitch'])} | {_sign(e['d_roll'])} |")
        lines += ["", "| véhicule | séquences | fenêtres | dispersion tangage | dispersion roulis | courbes − droites tangage | courbes − droites roulis | écart robuste moyen |",
                  "|---|---|---|---|---|---|---|---|"]
        for vehicle, v in vehicle_dynamics(cells_rows[k]).items():
            lines.append(f"| {vehicle} | {v['sequences']} | {v['windows']} | {_plain(v['pitch_sd'])} | {_plain(v['roll_sd'])} | {_sign(v['d_pitch'])} | "
                         f"{_sign(v['d_roll'])} | {'—' if v['rms_cm'] is None else _fr(v['rms_cm'], 1) + ' cm'} |")
        lines.append("")
    return "\n".join(lines)


def dynamics_report(days, by_date, args, profiles, out):
    """Fin d'une passe `--by-sequence --refit` : réajuste toutes les fenêtres en cache des journées, sans termes dynamiques (référence) puis avec
    `--kp` et `--kr` quand l'un des deux est non nul, hauteurs fixées si `args.hauteur_fixe`. Écrit dynamique.md et dynamique.json dans `out`."""
    kp, kr = args.kp or 0.0, args.kr or 0.0
    heights = getattr(args, "hauteur_fixe", None)
    cells = [(0.0, 0.0, None)] + ([(kp, kr, heights)] if kp or kr or heights else [])
    rows = scan_days(days, by_date, args, profiles, cells)
    text = dynamics_markdown(rows, cells)
    (Path(out) / "dynamique.md").write_text(text, encoding="utf-8")
    (Path(out) / "dynamique.json").write_text(json.dumps({"cells": [[a, b, c] for a, b, c in cells], "rows": [rows[k] for k in range(len(cells))]},
                                                          ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    return text


def parse_grid(text):
    """`--grille-dynamique "kr=0,-2,-4;kp=0,3.1"` -> ([kp…], [kr…]) (kp ou kr absent : [0.0])."""
    values = {"kp": [0.0], "kr": [0.0]}
    for part in text.split(";"):
        name, _, vals = part.partition("=")
        if name.strip() not in values:
            raise ValueError(f"paramètre inconnu dans la grille : {name.strip()!r}")
        values[name.strip()] = [float(v.replace(",", ".")) for v in vals.split(",") if v.strip()]
    return values["kp"], values["kr"]


def grid_dynamics(args, profiles):
    """`--grille-dynamique` : enchaîne les réajustements pour chaque (kp, kr) sur les journées de `--day` (défaut : toutes celles des observations
    en cache), `args.jobs` journées en parallèle, observations lues une fois par journée. Écrit grille-dynamique.md et .json dans `--out`."""
    kps, krs = parse_grid(args.grille_dynamique)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    days = list(dict.fromkeys(args.day or cached_days(args.cache, _quality(args))))
    by_date = calage.list_producer_collections(args.producer, args.api)
    cells = [(kp, kr, None) for kr in krs for kp in kps]
    rows = scan_days(days, by_date, args, profiles, cells)
    vehicles = sorted({r["vehicle"] or "?" for k in rows for r in rows[k]}) + ["tous"]
    lines = ["# Grille des termes dynamiques", "",
             (f"{len(days)} journée(s) ; hauteur libre ; par véhicule : médiane sur les séquences de la dispersion (écart-type entre "
              "fenêtres droites, degrés), médiane de l'écart courbes − droites, écart robuste moyen des résidus."), ""]
    table = {}
    for vehicle in vehicles:
        lines += [f"## {vehicle}", "", "| kp (°/g) | kr (°/g) | séquences | fenêtres | dispersion tangage | dispersion roulis | courbes − droites tangage | courbes − droites roulis | écart robuste |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for k, (kp, kr, _) in enumerate(cells):
            v = vehicle_dynamics(rows[k]).get(vehicle)
            if v is None:
                continue
            table.setdefault(vehicle, []).append({"kp": kp, "kr": kr, **v})
            lines.append(f"| {_fr(kp, 2, True)} | {_fr(kr, 2, True)} | {v['sequences']} | {v['windows']} | {_plain(v['pitch_sd'])} | {_plain(v['roll_sd'])} | {_sign(v['d_pitch'])} | "
                         f"{_sign(v['d_roll'])} | {'—' if v['rms_cm'] is None else _fr(v['rms_cm'], 1) + ' cm'} |")
        lines.append("")
    text = "\n".join(lines) + "\n"
    (out / "grille-dynamique.md").write_text(text, encoding="utf-8")
    (out / "grille-dynamique.json").write_text(json.dumps({"days": days, "table": table}, ensure_ascii=False, default=float) + "\n", encoding="utf-8")
    print(text)
    return 0


# --- Diagnostic : écarts au sol selon l'azimut dans le panorama ------------------------------------------------------------------------

AZIMUT_PAS = 10.0  # degrés


def bin_residuals(az, radial, tangential, vehicles, step=AZIMUT_PAS):
    """Regroupe des écarts par véhicule et par tranche d'azimut relatif au cap (de -180 à 180°, `step` degrés). Entrées : tableaux de même
    longueur (azimut en °, écarts radial et tangentiel en m, véhicule). Rend une liste de {vehicle, lo, hi, n, abs, radial, tangential}
    triée par véhicule puis azimut : médiane de |d| (norme), médianes signées, en cm."""
    az = (np.asarray(az, dtype=np.float64) + 180.0) % 360.0 - 180.0
    radial, tangential = np.asarray(radial, dtype=np.float64), np.asarray(tangential, dtype=np.float64)
    vehicles = np.asarray(vehicles)
    cell = np.minimum(np.floor((az + 180.0) / step).astype(np.int64), round(360.0 / step) - 1)
    rows = []
    for veh in sorted(set(vehicles.tolist())):
        for c in sorted(set(cell[vehicles == veh].tolist())):
            sel = (vehicles == veh) & (cell == c)
            rows.append({"vehicle": veh, "lo": -180.0 + c * step, "hi": -180.0 + (c + 1) * step, "n": int(sel.sum()),
                         "abs": 100.0 * float(np.median(np.hypot(radial[sel], tangential[sel]))),
                         "radial": 100.0 * float(np.median(radial[sel])), "tangential": 100.0 * float(np.median(tangential[sel]))})
    return rows


def window_residuals(raw):
    """Écarts au sol par observation d'une fenêtre à son état final (refit) : (azimut i, azimut j, radial, tangentiel), en ° et en m.
    Radial : composante de (point vu de i - point vu de j) le long de la direction caméra i -> point au sol ; tangentiel : à 90° à gauche."""
    out, rig, obs = _refit(raw)
    if out["n_obs"] == 0:
        return None
    prob = Problem(rig, obs, bool(raw["free_height"]))
    ends = prob.ends(prob.x0)[0]
    diff = ends[0] - ends[1]
    idx = obs["i"].astype(np.int64)
    ray = ends[0] - np.stack([rig.x[idx], rig.y[idx]], axis=1)
    ray = ray / np.maximum(np.linalg.norm(ray, axis=1, keepdims=True), 1e-12)
    radial = np.sum(diff * ray, axis=1)
    tangential = diff[:, 1] * ray[:, 0] - diff[:, 0] * ray[:, 1]
    ok = np.isfinite(radial) & np.isfinite(tangential)
    return obs["az_i"][ok], obs["az_j"][ok], radial[ok], tangential[ok]


def _residus_table(title, rows):
    lines = [f"### {title}", "", r"| Véhicule | Azimut (°) | n | médiane de \|d\| (cm) | radial (cm) | tangentiel (cm) |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['vehicle']} | {r['lo']:+.0f} à {r['hi']:+.0f} | {r['n']} | {_fr(r['abs'], 1)} | {_fr(r['radial'], 1, True)} | {_fr(r['tangential'], 1, True)} |")
    return "\n".join(lines)


def residus_azimut(args):
    """Passe `--residus-azimut` : réajuste les fenêtres de <cache>/obs et écrit residus-azimut.md et residus-azimut.png dans `args.out`."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    days = set(args.day or [])
    parts = {"i": ([], [], [], []), "j": ([], [], [], [])}  # azimut, radial, tangentiel, véhicule
    windows = 0
    for path in sorted((Path(args.cache) / "obs").glob("obs-*.npz")):
        raw = load_raw(path)
        if days and raw.get("jour") not in days:
            continue
        res = window_residuals(raw)
        if res is None:
            continue
        az_i, az_j, radial, tangential = res
        veh = np.full(len(radial), raw.get("vehicule") or "inconnu", dtype=object)
        for side, az in (("i", az_i), ("j", az_j)):
            for lst, arr in zip(parts[side], (az, radial, tangential, veh)):
                lst.append(arr)
        windows += 1
    if not windows:
        print("Aucune observation en cache (lancer d'abord une passe --by-sequence)", file=sys.stderr)
        return 1
    tables = {side: bin_residuals(*[np.concatenate(lst) for lst in parts[side]]) for side in parts}
    text = [f"## Écarts au sol selon l'azimut dans le panorama ({windows} fenêtres)", "",
            ("Écart = point au sol vu de la photo i - point vu de la photo j, à l'état final de chaque fenêtre ; radial le long de la direction "
             "caméra i -> point, tangentiel à 90° à gauche. Azimut relatif au cap (0° = devant), tranches de 10°."), "",
            _residus_table("Azimut dans la photo i", tables["i"]), "", _residus_table("Azimut dans la photo j", tables["j"]), ""]
    (out / "residus-azimut.md").write_text("\n".join(text), encoding="utf-8")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 3, figsize=(16, 8), sharex=True)
    for row, side in enumerate(("i", "j")):
        for col, (key, label) in enumerate((("abs", "médiane de |d| (cm)"), ("radial", "radial (cm)"), ("tangential", "tangentiel (cm)"))):
            ax = axes[row][col]
            for veh in sorted({r["vehicle"] for r in tables[side]}):
                rows = [r for r in tables[side] if r["vehicle"] == veh]
                ax.plot([(r["lo"] + r["hi"]) / 2 for r in rows], [r[key] for r in rows], marker="o", ms=3, label=veh)
            ax.set_title(f"photo {side} : {label}")
            ax.set_xlabel("azimut relatif au cap (°)")
            ax.grid(alpha=0.3)
    axes[0][0].legend()
    fig.tight_layout()
    fig.savefig(out / "residus-azimut.png", dpi=110)
    plt.close(fig)
    print("\n".join(text))
    return 0


def _quality(args):
    """Qualité d'image demandée : « sd », « bande » (bande utile de l'HD : recadré jpegtran ou tuiles) ou « hd »."""
    return "sd" if args.sd else "bande" if getattr(args, "bande", False) else "hd"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Ajustement commun des raccords sur une fenêtre de photos (ticket #77).")
    p.add_argument("--producer", default=web_profils.FLEET_PRODUCER, help="UUID producteur Panoramax (défaut : CD21)")
    p.add_argument("--api", default=calage.DEFAULT_API)
    p.add_argument("--day", action="append", help="Journée AAAA-MM-JJ : fenêtres réparties sur ses séquences (répétable avec --by-sequence)")
    p.add_argument("--by-sequence", action="store_true", help="Profil par séquence des journées données (hauteur libre), avec --out")
    p.add_argument("--out", help="Dossier de sortie de --by-sequence (sortie.md, propositions-sequences.json, fenetres.jsonl)")
    p.add_argument("--results-cache", help="Fichier JSON lignes des fenêtres déjà ajustées, partagé entre passes (défaut : fenetres.jsonl de --out)")
    p.add_argument("--jobs", type=int, default=3, help="Avec --by-sequence : journées calculées en parallèle (processus)")
    p.add_argument("--max-minutes", type=float, default=40.0, help="Durée maximale des ajustements d'une passe --by-sequence")
    p.add_argument("--windows", type=int, default=8, help="Nombre de fenêtres de la journée")
    p.add_argument("--photos", nargs="+", metavar="UUID", help="Une fenêtre autour de ces photos")
    p.add_argument("--sd", action="store_true", help="Images SD au lieu de HD")
    p.add_argument("--bande", action="store_true", help="HD recadrée sur la bande utile : image HD découpée par jpegtran (seul le recadré est gardé), à défaut les tuiles de la bande")
    p.add_argument("--free-height", action="store_true", help="Hauteur de caméra libre (sinon celle de la fiche)")
    p.add_argument("--refit", action="store_true", help="Avec --by-sequence : réajuste depuis les observations en cache (<cache>/obs) au lieu des images")
    p.add_argument("--kp", type=float, default=0.0, help="Avec --refit : tangage par g d'accélération en long (°/g, défaut 0 : sans terme dynamique ; mesuré +3,1)")
    p.add_argument("--kr", type=float, default=0.0, help="Avec --refit : roulis par g d'accélération latérale (°/g, défaut 0 ; mesuré -4)")
    p.add_argument("--hauteur-vehicule", dest="hauteur_vehicule", metavar="mediane|VEHICULE=H,…",
                   help="Avec --refit : second tour à hauteur fixée par véhicule, « mediane » (médiane des fenêtres du véhicule de la passe) ou "
                        "des valeurs : clio5-blanche=1.902,captur-bleu=2.037,captur-bicolore=2.036")
    p.add_argument("--grille-dynamique", dest="grille_dynamique", metavar="\"kr=0,-2,-4,-6;kp=0,1.5,3.1,4.5\"",
                   help="Réajuste les fenêtres en cache pour chaque (kp, kr) et sort le tableau par véhicule (avec --out ; --day facultatif : toutes les journées en cache ; --jobs)")
    p.add_argument("--une-sequence", action="store_true", dest="une_sequence",
                   help="Avec --by-sequence : une seule séquence par journée et par véhicule, la plus longue ; complétée au besoin par les suivantes, volume au plus ×2")
    p.add_argument("--courbes", type=int, default=6, metavar="N",
                   help="Avec --by-sequence : fenêtres en courbe gardées par séquence (observations seules, hors fiches ; 0 : aucune)")
    p.add_argument("--courbes-seules", action="store_true", dest="courbes_seules",
                   help="Avec --by-sequence : seulement des fenêtres en courbe (jusqu'à --courbes par séquence), pour l'étude des virages ; aucune fiche")
    p.add_argument("--residus-azimut", action="store_true",
                   help="Écarts au sol par azimut relatif au cap et par véhicule, depuis <cache>/obs (--out ; --day filtre par jour) : residus-azimut.md et .png")
    p.add_argument("--cache", default=str(DEFAULT_CACHE))
    return p.parse_args(argv)


def photos_window(api, ids, cache):
    """Fenêtre autour des photos `ids` : leur séquence, de la première à la dernière, étendue à 5 photos et 25 m au moins."""
    feats = []
    for pid in ids:
        data = calage._fetch_json(f"{api.rstrip('/')}/search?ids={pid}")
        found = data.get("features") or []
        if not found:
            print(f"Photo {pid} introuvable", file=sys.stderr)
            continue
        feats.append(found[0])
    if not feats:
        return None
    items = cached_items(api, feats[0]["collection"], cache)
    index = {f["id"]: k for k, f in enumerate(items)}
    picks = sorted(index[f["id"]] for f in feats if f["id"] in index)
    if not picks:
        return None
    centre = (picks[0] + picks[-1]) // 2
    for back in range(0, 60, 1):
        win = pick_window(items, max(0, picks[0] - back))
        if win and any(f["id"] in {items[k]["id"] for k in picks} for f in win):
            return win
    return pick_window(items, max(0, centre - 3))


def main(argv=None):
    args = parse_args(argv)
    quality = _quality(args)
    profiles = web_profils.load_profiles()
    geo = calage.GeoRateLimiter()
    cache = Path(args.cache)
    results, lines, details = [], [], []
    if args.grille_dynamique:
        if not args.out:
            print("--grille-dynamique demande --out", file=sys.stderr)
            return 2
        return grid_dynamics(args, profiles)
    if args.residus_azimut:
        if not args.out:
            print("--residus-azimut demande --out", file=sys.stderr)
            return 2
        return residus_azimut(args)
    if args.by_sequence:
        if not args.day or not args.out:
            print("--by-sequence demande --day (une ou plusieurs fois) et --out", file=sys.stderr)
            return 2
        return by_sequence(args, profiles)
    if args.day and len(args.day) > 1:
        print("Plusieurs --day : seulement avec --by-sequence", file=sys.stderr)
        return 2
    if args.photos:
        feats = photos_window(args.api, args.photos, cache)
        if not feats:
            print("Aucune fenêtre trouvée autour de ces photos", file=sys.stderr)
            return 1
        res, _ = run_window(feats, args.api, quality, args.free_height, geo, cache, profiles, log=lambda m: print(m, file=sys.stderr), no_filter=True)
        results.append(res)
        lines.append(window_line(1, feats, res))
        details.extend(band_lines(1, res))
    elif args.day:
        used = 0
        seen = set()
        for cid, items, pos in day_windows(args.api, args.producer, args.day[0], args.windows, cache):
            if used >= args.windows:
                break
            feats = None
            for start in range(pos, min(len(items), pos + 40), 3):
                feats = pick_window(items, start)
                if feats:
                    break
            if not feats or feats[0]["id"] in seen:
                continue
            seen.add(feats[0]["id"])
            try:
                res, _ = run_window(feats, args.api, quality, args.free_height, geo, cache, profiles, log=lambda m: print(m, file=sys.stderr))
            except Exception as exc:  # noqa: BLE001
                print(f"Fenêtre {feats[0]['id']} : {type(exc).__name__} : {exc}", file=sys.stderr)
                continue
            if res.get("reason", "").startswith("écartée"):
                print(f"Fenêtre {feats[0]['id']} {res['reason']}", file=sys.stderr)
                continue
            used += 1
            results.append(res)
            lines.append(window_line(used, feats, res))
            details.extend(band_lines(used, res))
    else:
        print("Donner --day ou --photos", file=sys.stderr)
        return 2
    print(f"## Ajustement commun sur fenêtre ({'SD' if args.sd else 'HD'}, hauteur {'libre' if args.free_height else 'de la fiche'})\n")
    print(TABLE_HEAD)
    print("\n".join(lines))
    if details:
        print("\nRésidus par tranche de distance à la photo i :\n")
        print("\n".join(details))
    summary = day_summary(results)
    if summary:
        print(summary_text(summary))
    else:
        print("\nAucune fenêtre retenue.")
    wide = day_summary([{**r, "ok": True} for r in results if r.get("ok") or r.get("only_rms")])
    if wide and not (summary and wide["n"] == summary["n"]):
        print("Sans le refus sur l'écart robuste : " + summary_text(wide, lead=False))
    print("(Les ± de chaque fenêtre sont des incertitudes internes, optimistes ; l'incertitude réelle est la dispersion entre fenêtres.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
