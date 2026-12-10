# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests sans réseau de tools/ajustement_fenetre.py (ticket #77) : panoramas synthétiques d'une route bombée, à montage connu."""

import datetime
import importlib.util
import io
import itertools
import math
import multiprocessing
import shutil
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

from core import calibration


def _load_tool():
    spec = importlib.util.spec_from_file_location("ajustement_fenetre", ROOT / "tools" / "ajustement_fenetre.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


aj = _load_tool()
calage = aj.calage

ROAD_HEADING = 30.0  # degrés
FWD = (math.sin(math.radians(ROAD_HEADING)), math.cos(math.radians(ROAD_HEADING)))
RIGHT = (math.cos(math.radians(ROAD_HEADING)), -math.sin(math.radians(ROAD_HEADING)))
CAMERA_HEIGHT = 2.0
TRUE_PITCH, TRUE_ROLL = 0.7, 0.5  # montage (convention des profils)
OFFSET = 1.5  # m : la caméra roule à droite de l'axe de la route
PHOTOS = 6
SPACING = 5.0
WIDTH, HEIGHT = 2048, 1024
VIEW_RES = 0.05  # vue du dessus plus grossière qu'en production (3 cm) : essais plus rapides


def _along(x, y):
    return x * FWD[0] + y * FWD[1]


def _across(x, y):
    return x * RIGHT[0] + y * RIGHT[1]


def road(x, y):
    """Relief : pente en long de 1 %, bombé de 2,5 % de part et d'autre de l'axe."""
    return 0.01 * _along(x, y) - 0.025 * np.abs(_across(x, y))


class Texture:
    """Sol texturé : bruit lissé (grain de quelques centimètres) et marquages (axe en tirets, deux rives)."""

    def __init__(self, seed=7, lo=(-40.0, -40.0), hi=(60.0, 70.0), step=0.025):
        rng = np.random.default_rng(seed)
        self.lo, self.step = lo, step
        shape = (round((hi[1] - lo[1]) / step), round((hi[0] - lo[0]) / step))
        self.noise = calage._box_filter_2d(rng.normal(0.0, 1.0, shape).astype(np.float32), 2) * 4.0

    def __call__(self, x, y):
        v = 110.0 + 25.0 * aj._bilinear(self.noise, (x - self.lo[0]) / self.step - 0.5, (y - self.lo[1]) / self.step - 0.5, wrap_x=False)
        s, c = _along(x, y), _across(x, y)
        dash = np.where(np.mod(s, 6.0) < 3.0, 1.0, 0.0) * (np.abs(c) < 0.075)
        edge = (np.abs(np.abs(c) - 3.0) < 0.06)
        return v + 90.0 * dash + 90.0 * edge


def true_cameras(rng):
    """Positions et caps vrais (route), puis ceux annoncés : GPS décalé de ±2 cm, caps bruités de ±0,3°."""
    true = []
    for k in range(PHOTOS):
        s = SPACING * k
        true.append((s * FWD[0] + OFFSET * RIGHT[0], s * FWD[1] + OFFSET * RIGHT[1]))
    given = [(x + rng.uniform(-0.02, 0.02), y + rng.uniform(-0.02, 0.02)) for x, y in true]
    heads = [ROAD_HEADING + rng.uniform(-0.3, 0.3) for _ in true]
    return true, given, heads


def render_panorama(x, y, heading, up, terrain, texture):
    """Panorama équirectangulaire (niveaux de gris, 8 bits) d'une caméra en (x, y) à CAMERA_HEIGHT du relief `terrain`, de verticale vraie `up`
    et de cap `heading` : le sol vu entre -50° et -3° d'élévation, le reste uniforme."""
    img = np.full((HEIGHT, WIDTH), 128, dtype=np.uint8)
    rows = np.arange(int(HEIGHT * (0.5 + 3 / 180)), int(HEIGHT * (0.5 + 50 / 180)))
    el = np.radians(90.0 - (rows + 0.5) / HEIGHT * 180.0)
    az = np.radians(heading + ((np.arange(WIDTH) + 0.5) / WIDTH - 0.5) * 360.0)
    el_g, az_g = np.meshgrid(el, az, indexing="ij")
    photo = np.stack([np.sin(az_g) * np.cos(el_g), np.cos(az_g) * np.cos(el_g), np.sin(el_g)], axis=-1).reshape(-1, 3)
    world = photo @ calage._rotation_matrix(up)  # M^T r
    z0 = float(terrain.height(x, y))
    hit = aj._intersect(np.tile([x, y, z0 + CAMERA_HEIGHT], (len(world), 1)), world, terrain, max_range=30.0)
    ok = np.isfinite(hit[:, 0])
    val = np.full(len(world), 128.0)
    val[ok] = texture(hit[ok, 0], hit[ok, 1])
    img[rows[0]:rows[-1] + 1, :] = np.clip(val, 0, 255).reshape(len(rows), WIDTH).astype(np.uint8)
    return img


def window_terrain(cameras, step):
    xs, ys = [c[0] for c in cameras], [c[1] for c in cameras]
    return aj.Terrain.from_function(road, min(xs) - 30, max(xs) + 30, min(ys) - 30, max(ys) + 30, step)


class Scene:
    """Fenêtre synthétique : photos prêtes pour `fit_window` (caps et positions annoncés bruités)."""

    def __init__(self, roll=TRUE_ROLL, terrain_func=None, roll_offsets=None):
        """`roll_offsets` : écart de roulis (degrés) de chaque photo, ajouté à `roll` (termes dynamiques imposés)."""
        rng = np.random.default_rng(3)
        true, given, heads = true_cameras(rng)
        fine = window_terrain(true, 0.1)
        texture = Texture()
        self.photos = []
        for k, ((tx, ty), (gx, gy), h_given) in enumerate(zip(true, given, heads)):
            slopes = aj.window_slopes(fine, tx, ty, ROAD_HEADING)
            roll_k = roll + (roll_offsets[k] if roll_offsets is not None else 0.0)
            up = calage.expected_up(slopes, ROAD_HEADING, {"pitch": TRUE_PITCH, "pitch_sigma": 0.0, "roll": roll_k}, calibration.LIDAR_ROLL_SHARE)
            img = render_panorama(tx, ty, ROAD_HEADING, up, fine, texture)
            self.photos.append({"id": f"p{len(self.photos)}", "x": gx - given[0][0], "y": gy - given[0][1], "heading": h_given, "image": img})
        # le terrain et les photos sont dans le repère local de la fenêtre (origine : première photo annoncée)
        gx0, gy0 = given[0]
        xs, ys = [g[0] - gx0 for g in given], [g[1] - gy0 for g in given]
        self.terrain = aj.Terrain.from_function(lambda x, y: road(x + gx0, y + gy0), min(xs) - 30, max(xs) + 30, min(ys) - 30, max(ys) + 30, 1.0)


def half_blind(photos):
    """Mêmes photos dont tout ce qui est derrière la caméra est effacé (gris uniforme) : seules des observations devant."""
    out = []
    for p in photos:
        img = p["image"].copy()
        img[:, :WIDTH // 4] = 128
        img[:, 3 * WIDTH // 4:] = 128
        out.append({**p, "image": img})
    return out


_SCENE = None


def scene():
    global _SCENE
    if _SCENE is None:
        _SCENE = Scene()
    return _SCENE


class IntersectionTests(unittest.TestCase):
    def test_plane(self):
        hit = aj.intersect_ground((0.0, 0.0, 2.0), (1.0, 0.0, -1.0), aj.PlaneTerrain(0.0))
        self.assertAlmostEqual(hit[0], 2.0, places=6)
        self.assertAlmostEqual(hit[2], 0.0, places=6)

    def test_no_crossing(self):
        flat = aj.PlaneTerrain(0.0)
        self.assertIsNone(aj.intersect_ground((0.0, 0.0, 2.0), (1.0, 0.0, 0.2), flat))  # monte
        self.assertIsNone(aj.intersect_ground((0.0, 0.0, 2.0), (1.0, 0.0, -0.05), flat))  # touche à 40 m

    def test_tilted_ground(self):
        terrain = aj.Terrain.from_function(lambda x, y: 0.1 * x, -30, 30, -30, 30)
        hit = aj.intersect_ground((0.0, 0.0, 2.0), (1.0, 0.0, -1.0), terrain)
        # 2 - t = 0.1 t (direction non normalisée : t en abscisse)
        self.assertAlmostEqual(hit[0], 2.0 / 1.1, places=5)
        self.assertAlmostEqual(hit[2], 0.1 * hit[0], places=5)

    def test_crowned_road(self):
        terrain = aj.Terrain.from_function(lambda x, y: -0.025 * np.abs(y), -30, 30, -30, 30)
        for direction in ((0.3, 1.0, -0.9), (0.3, -1.0, -0.9)):
            hit = aj.intersect_ground((0.0, 1.5, 2.0), direction, terrain)
            self.assertIsNotNone(hit)
            self.assertAlmostEqual(hit[2], float(terrain.height(hit[0], hit[1])), places=3)
        # côté droit : 2 - 0,9 t / n = -0,025 (1,5 + t / n), n = norme de la direction
        n = math.sqrt(0.3 ** 2 + 1 + 0.9 ** 2)
        t = (2.0 + 0.025 * 1.5) / (0.9 / n - 0.025 / n)
        hit = aj.intersect_ground((0.0, 1.5, 2.0), (0.3, 1.0, -0.9), terrain)
        self.assertAlmostEqual(hit[1], 1.5 + t / n, places=3)

    def test_arrays(self):
        pts = aj.intersect_ground(np.array([[0.0, 0.0, 2.0], [0.0, 0.0, 2.0]]), np.array([[1.0, 0.0, -1.0], [1.0, 0.0, 1.0]]), aj.PlaneTerrain(0.0))
        self.assertAlmostEqual(pts[0, 0], 2.0, places=6)
        self.assertTrue(np.isnan(pts[1]).all())


class ConventionRoulisTests(unittest.TestCase):
    """Le roulis du module est celui des fiches de campagne : positif = véhicule penché à droite (cœur : l'inverse)."""

    def test_expected_up_sign(self):
        flat = (0.0, 0.0)
        for roll in (0.8, -0.6):
            up = calage.expected_up(flat, 90.0, {"pitch": 0.0, "pitch_sigma": 0.0, "roll": roll}, calibration.LIDAR_ROLL_SHARE)
            forward, right = calibration.tilt_components(up, 90.0)
            self.assertAlmostEqual(forward, 0.0, places=6)
            self.assertAlmostEqual(right, 0.0 - roll, places=6)  # le cœur compte l'inverse (web_pose.roulis_vehicule_depuis_camera, qui exige Pyodide)

    def test_recovers_negative_profile_roll(self):
        """Scène fabriquée à partir d'un roulis de fiche négatif (véhicule penché à gauche) : le module rend le même roulis, même signe."""
        sc = Scene(roll=-0.6)
        res = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        self.assertTrue(res["ok"], res["reason"])
        self.assertAlmostEqual(res["roll"], -0.6, delta=0.2)


class FenetreTests(unittest.TestCase):
    def fit(self, photos=None, terrain=None, **kw):
        sc = scene()
        return aj.fit_window(photos or sc.photos, terrain or sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, **kw)

    def test_recovers_mount(self):
        res = self.fit()
        self.assertTrue(res["ok"], res["reason"])
        self.assertAlmostEqual(res["pitch"], TRUE_PITCH, delta=0.1)
        self.assertAlmostEqual(res["roll"], TRUE_ROLL, delta=0.2)
        self.assertGreater(res["n_obs"], 100)
        self.assertLess(res["rms"], 0.05)
        self.assertGreater(res["ahead"], 10)
        self.assertGreater(res["behind"], 10)

    def test_flat_ground_is_biased(self):
        """Même scène ajustée avec un sol plan : le roulis est faussé (la bombe de la route compte pour du roulis) et les résidus restent
        vingt fois plus grands. Le tangage, lui, n'est pas faussé dans cette scène (pente en long constante)."""
        sc = scene()
        relief = self.fit()
        plane = self.fit(terrain=aj.PlaneTerrain(float(sc.terrain.height(0.0, 0.0))))
        self.assertGreater(abs(plane["roll"] - TRUE_ROLL), abs(relief["roll"] - TRUE_ROLL) + 0.3)
        self.assertGreater(plane["rms"], 5 * relief["rms"])

    def test_free_height(self):
        res = aj.fit_window(scene().photos, scene().terrain, pitch=0.0, roll=0.0, height=2.15, free_height=True, res=VIEW_RES)
        self.assertAlmostEqual(res["height"], CAMERA_HEIGHT, delta=0.03)
        self.assertAlmostEqual(res["pitch"], TRUE_PITCH, delta=0.15)

    def test_one_side_refused(self):
        res = aj.fit_window(half_blind(scene().photos), scene().terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        self.assertFalse(res["ok"])
        self.assertIn("un seul côté", res["reason"])

    def test_few_observations_refused(self):
        blank = [{**p, "image": np.full_like(p["image"], 128)} for p in scene().photos]
        res = aj.fit_window(blank, scene().terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        self.assertFalse(res["ok"])
        self.assertEqual(res["n_obs"], 0)

    def test_rms_refused(self):
        """Écart robuste trop grand : refus (seuil abaissé sous l'écart de la scène)."""
        self.assertTrue(self.fit()["ok"])
        with mock.patch.object(aj, "MAX_RMS", 0.001):
            res = self.fit()
        self.assertFalse(res["ok"])
        self.assertIn("écart robuste", res["reason"])

    def test_roll_uncertainty_refused(self):
        with mock.patch.object(aj, "MAX_SIGMA_ROLL", 0.001):
            res = self.fit()
        self.assertFalse(res["ok"])
        self.assertIn("incertitude du roulis", res["reason"])

    def test_false_matches_do_not_refuse(self):
        """20 % de fausses correspondances (directions de la photo j décalées de 1 à 4°) : le rms brut grossit, l'écart robuste reste faible,
        la fenêtre est retenue et le montage est retrouvé ; le détail par tranche de distance est rendu."""
        real = aj.collect_observations
        rng = np.random.default_rng(11)

        def corrupted(rig, res=aj.VIEW_RES):
            obs = real(rig, res)
            bad = rng.random(len(obs["i"])) < 0.2
            for key in ("az_j", "el_j"):
                obs[key] = obs[key] + np.where(bad, rng.uniform(1.0, 4.0, len(bad)) * rng.choice([-1.0, 1.0], len(bad)), 0.0)
            return obs

        with mock.patch.object(aj, "collect_observations", corrupted):
            res = self.fit()
        self.assertTrue(res["ok"], res["reason"])
        self.assertAlmostEqual(res["pitch"], TRUE_PITCH, delta=0.1)
        self.assertAlmostEqual(res["roll"], TRUE_ROLL, delta=0.2)
        self.assertGreater(res["rms"], 2 * res["rms_robust"])
        self.assertLess(res["rms_robust"], aj.MAX_RMS)
        self.assertGreater(res["outlier_share"], 0.1)
        self.assertEqual(len(res["bands"]), len(aj.RMS_BANDS))

    def test_default_limits(self):
        self.assertEqual(aj.MAX_RMS, 0.13)
        self.assertEqual(aj.MAX_SIGMA_ROLL, 0.5)

    def test_weighted_median(self):
        self.assertEqual(aj.weighted_median([1.0, 2.0, 10.0], [1.0, 1.0, 5.0]), 10.0)
        self.assertEqual(aj.weighted_median([1.0, 2.0, 3.0], [1.0, 1.0, 1.0]), 2.0)

    def test_day_summary(self):
        results = [{"ok": True, "pitch": 0.2, "roll": 1.0, "height": 2.07, "sigma_pitch": 0.05, "sigma_roll": 0.1},
                   {"ok": True, "pitch": 0.4, "roll": 1.2, "height": 2.05, "sigma_pitch": 0.2, "sigma_roll": 0.2},
                   {"ok": False, "reason": "refus", "n_obs": 3}]
        summary = aj.day_summary(results)
        self.assertEqual(summary["n"], 2)
        self.assertEqual(summary["pitch"], 0.2)  # la fenêtre la plus précise pèse plus
        self.assertAlmostEqual(summary["pitch_spread"], 0.2 / math.sqrt(2))
        self.assertAlmostEqual(summary["pitch_sem"], summary["pitch_spread"] / math.sqrt(2))
        self.assertAlmostEqual(summary["height_spread"], 0.02 / math.sqrt(2))
        self.assertIn("erreur de la moyenne", aj.summary_text(summary))
        self.assertIsNone(aj.day_summary([results[2]]))


PRODUCER = "8f943f10-a781-4e03-a18c-de035be6f6f8"
BASE_PROFILE = {"id": "base", "outline": "captur-bleu", "label": "CD21 2025, Renault Captur bleu", "producer": PRODUCER,
                "vehicle": "Renault Captur bleu", "camera": "imajbox", "first": "2025-06-24", "end": "2025-07-10", "height": 2.07,
                "height_sigma": 0.04, "roll": 1.0, "roll_sigma": 1.0, "pitch": 0.2, "pitch_sigma": 0.3, "method": "m", "provenance": "p"}


def _windows(pitch, roll, n, height=2.04, jitter=0.1):
    """n fenêtres retenues autour de (tangage, roulis), dispersion symétrique."""
    return [{"ok": True, "pitch": pitch + jitter * ((k % 3) - 1), "roll": roll + jitter * ((k % 3) - 1), "height": height + 0.01 * ((k % 3) - 1),
             "sigma_pitch": 0.1, "sigma_roll": 0.1} for k in range(n)]


def _seq(sid, start, pitch, roll, n, day="2025-06-24", vehicle="captur-bleu", **kw):
    return {"id": sid, "day": day, "start": f"{day}T{start}:00Z", "vehicle": vehicle, "photos": 100, "length": 300.0, "target": 8,
            "windows": _windows(pitch, roll, n, **kw), "profile": BASE_PROFILE, "fiche": (0.2, 1.0)}


class SequenceProfileTest(unittest.TestCase):
    def test_target(self):
        self.assertEqual(aj.windows_target(50), 4)
        self.assertEqual(aj.windows_target(280), 8)
        self.assertEqual(aj.windows_target(5000), 12)

    def test_candidate_order(self):
        order = aj.candidate_order(12, 4)
        self.assertEqual(sorted(order), list(range(12)))
        self.assertEqual(order[:4], [1, 4, 7, 10])
        self.assertEqual(aj.candidate_order(3, 5), [0, 1, 2])

    def test_repose_detection(self):
        a = {"pitch": 0.40, "roll": 0.2, "pitch_sem": 0.03, "roll_sem": 0.05}
        self.assertFalse(aj.repose_between(a, {**a, "pitch": 0.50, "roll": 0.5}))
        self.assertTrue(aj.repose_between(a, {**a, "pitch": 0.60}))  # 0,20 > 0,15
        self.assertFalse(aj.repose_between(a, {**a, "roll": 2.0}))  # le roulis seul ne coupe plus
        big = {**a, "pitch_sem": 0.2}
        self.assertFalse(aj.repose_between(big, {**big, "pitch": 0.95}))  # 3 x racine(0,2² + 0,2²) = 0,85 > 0,55

    def test_groups_and_repose(self):
        seqs = [_seq("s1", "08:00", 0.40, 0.2, 6), _seq("s2", "09:00", 0.45, 0.25, 5), _seq("s3", "14:00", -0.20, 0.2, 6)]
        out, groups = aj.assess_sequences(seqs)
        self.assertEqual([s["group"] for s in out], ["2025-06-24-captur-bleu-1"] * 2 + ["2025-06-24-captur-bleu-2"])
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["sequences"], ["s1", "s2"])
        self.assertAlmostEqual(groups[0]["pitch"], 0.42, delta=0.05)
        self.assertTrue(all(s["origin"] == "mesurée" for s in out))

    def test_roll_alone_does_not_split_group(self):
        seqs = [_seq("s1", "08:00", 0.40, 0.2, 6), _seq("s2", "09:00", 0.42, 1.2, 6)]
        _out, groups = aj.assess_sequences(seqs)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["sequences"], ["s1", "s2"])
        self.assertAlmostEqual(groups[0]["roll"], 0.7, delta=0.05)  # moyenne sur toutes les fenêtres du groupe
        self.assertAlmostEqual(groups[0]["roll_err"], groups[0]["roll_sd"] / math.sqrt(12))

    def test_insufficient_takes_day_value(self):
        seqs = [_seq("s1", "08:00", 0.40, 0.2, 6), _seq("s2", "09:00", 0.40, 0.2, 2), _seq("s3", "10:00", 0.40, 0.2, 3)]
        out, groups = aj.assess_sequences(seqs)
        self.assertEqual([s["status"] for s in out], ["mesurée", "insuffisante", "insuffisante"])
        self.assertEqual(len(groups), 1)
        self.assertEqual(out[1]["origin"], "journée")  # 6 + 2 + 3 fenêtres : la journée est suffisante
        self.assertAlmostEqual(out[1]["pitch"], 0.40, delta=0.05)

    def test_insufficient_after_repose_takes_neighbour_group(self):
        seqs = [_seq("s1", "08:00", 0.40, 0.2, 6), _seq("s2", "10:00", -0.30, 0.2, 6), _seq("s3", "11:00", -0.30, 0.2, 1)]
        out, groups = aj.assess_sequences(seqs)
        self.assertEqual(len(groups), 2)
        self.assertEqual(out[2]["origin"], "groupe voisin")
        self.assertEqual(out[2]["group"], groups[1]["key"])

    def test_nothing_measured_falls_back(self):
        out, groups = aj.assess_sequences([_seq("s1", "08:00", 0.4, 0.2, 1), _seq("s2", "09:00", 0.4, 0.2, 2, day="2025-06-25")])
        self.assertEqual([s["origin"] for s in out], ["fiche", "fiche"])
        self.assertEqual((out[0]["pitch"], out[0]["roll"]), (0.2, 1.0))
        self.assertEqual(len(groups), 2)
        self.assertEqual(aj.proposed_profiles(groups, aj.vehicle_heights(out), [BASE_PROFILE], out), [])

    def test_day_group_without_measured_sequence(self):
        out, groups = aj.assess_sequences([_seq("s1", "08:00", 0.4, 0.2, 3), _seq("s2", "09:00", 0.4, 0.2, 3)])
        self.assertEqual([s["origin"] for s in out], ["journée", "journée"])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["sequences"], ["s1", "s2"])

    def test_vehicle_height(self):
        seqs = [_seq("s1", "08:00", 0.4, 0.2, 6, height=2.04), _seq("s2", "08:00", 0.4, 0.2, 6, day="2025-07-10", vehicle="captur-bicolore", height=2.10)]
        heights = aj.vehicle_heights(seqs)
        self.assertAlmostEqual(heights["captur-bleu"]["height"], 2.04)
        self.assertAlmostEqual(heights["captur-bicolore"]["height"], 2.10)
        self.assertEqual(heights["captur-bleu"]["n"], 6)
        self.assertAlmostEqual(heights["captur-bleu"]["sem"], heights["captur-bleu"]["sd"] / math.sqrt(6))

    def test_proposals_accepted_by_check_profiles(self):
        from web_profils import check_profiles, profile_of
        seqs = [_seq("seq-a", "08:00", 0.43, 0.22, 6), _seq("seq-b", "14:00", -0.20, 0.2, 6)]
        out, groups = aj.assess_sequences(seqs)
        proposals = aj.proposed_profiles(groups, aj.vehicle_heights(out), [BASE_PROFILE], out)
        self.assertEqual(len(proposals), 2)
        self.assertEqual(aj.check_proposals(proposals, [BASE_PROFILE]), [])
        self.assertEqual(check_profiles([BASE_PROFILE] + proposals), [])
        first = proposals[0]
        self.assertEqual(first["sequences"], ["seq-a"])
        self.assertEqual(first["height"], 2.04)
        self.assertEqual(first["outline"], "captur-bleu")
        self.assertAlmostEqual(first["pitch"] / aj.ATTITUDE_ROUND, round(first["pitch"] / aj.ATTITUDE_ROUND))
        item = {"collection": "seq-b", "providers": [{"id": PRODUCER}], "properties": {"datetime": "2025-06-24T12:00:00Z"}}
        self.assertEqual(profile_of(item, [BASE_PROFILE] + proposals)["id"], proposals[1]["id"])
        # une fiche proposée qui oublierait un champ obligatoire serait refusée
        broken = {k: v for k, v in proposals[0].items() if k != "height"}
        self.assertTrue(aj.check_proposals([broken], [BASE_PROFILE]))

    def test_report_mentions_full_uuid(self):
        sid = "7d66f208-acb4-46f6-bb23-65d8717557a7"
        out, groups = aj.assess_sequences([_seq(sid, "08:00", 0.4, 0.2, 6)])
        text = aj.report_markdown(out, groups, aj.vehicle_heights(out), [], [], ["2025-06-24"], "hd")
        self.assertIn(sid, text)
        self.assertIn("aucun problème", text)

    def test_raw_cache_refit(self):
        """Observations brutes : sauvegarde, relecture, réajustement sans images donnent le même résultat que l'ajustement d'origine."""
        import tempfile
        sc = scene()
        res = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        raw = res.pop("raw")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "obs" / "obs-x-hd.npz"
            aj.save_raw(path, raw, {"jour": "2025-06-24", "vehicule": "captur-bleu", "depart": (0.0, 0.0, CAMERA_HEIGHT)})
            back = aj.load_raw(path)
        self.assertEqual(back["jour"], "2025-06-24")
        self.assertEqual(back["vehicule"], "captur-bleu")
        again = aj.refit_window(back)
        for key in ("pitch", "roll", "height"):
            self.assertAlmostEqual(again[key], res[key], delta=1e-6)
        self.assertEqual(again["ok"], res["ok"])
        self.assertEqual(again["reason"], res["reason"])

    def test_raw_cache_plane_terrain(self):
        res = aj.fit_window(scene().photos, aj.PlaneTerrain(0.0), pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        again = aj.refit_window(res["raw"])
        self.assertAlmostEqual(again["pitch"], res["pitch"], delta=1e-6)

    def test_bin_residuals(self):
        az = [-175.0, -172.0, 5.0, 185.0]
        rows = aj.bin_residuals(az, [0.03, 0.01, 0.0, 0.02], [0.0, 0.0, 0.04, 0.0], ["a", "a", "a", "b"])
        by = {(r["vehicle"], r["lo"]): r for r in rows}
        first = by[("a", -180.0)]
        self.assertEqual(first["n"], 2)
        self.assertAlmostEqual(first["radial"], 2.0)
        self.assertAlmostEqual(by[("a", 0.0)]["tangential"], 4.0)
        self.assertAlmostEqual(by[("b", -180.0)]["abs"], 2.0)  # 185° revient à -175°


    def test_result_store_two_instances_append_to_same_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.jsonl"
            a, b = aj.ResultStore(path), aj.ResultStore(path)
            a.put("a|hd|libre", {"ok": True, "pitch": 0.1})
            b.put("b|hd|libre", {"ok": False, "reason": "écartée : dévers"})
            a.put("c|hd|libre", {"ok": True, "pitch": 0.3})
            tout = aj.ResultStore(path)
            self.assertEqual(sorted(tout.data), ["a|hd|libre", "b|hd|libre", "c|hd|libre"])
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 3)

    def test_shared_rate_limiter_spaces_calls(self):
        gap = 0.2
        geo = aj.SharedGeoRateLimiter(multiprocessing.Lock(), multiprocessing.Value("d", 0.0, lock=False), gap=gap)
        geo.wait()
        t0 = time.monotonic()
        geo.wait()
        self.assertGreaterEqual(time.monotonic() - t0, gap - 0.01)
        other = aj.SharedGeoRateLimiter(geo.lock, geo.shared_last, gap=gap)  # autre « processus » : même instant partagé
        t1 = time.monotonic()
        other.wait()
        self.assertGreaterEqual(time.monotonic() - t1, gap - 0.01)

    def test_run_window_keep_curve_ignores_cross_slope(self):
        feats = self._curved_feats()
        geo = mock.Mock()
        geo.get_json.side_effect = OSError("pas de réseau")
        sc = scene()
        fitted = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        fitted["ok"] = True
        banked = aj.Terrain.from_function(lambda x, y: 0.10 * x, -80, 80, -80, 80)  # dévers 10 %, au-dessus de MAX_CROSS_PCT
        with mock.patch.object(aj, "load_terrain", return_value=banked), mock.patch.object(aj, "load_image", return_value=np.zeros((4, 8, 3))), \
                mock.patch.object(aj, "fit_window", return_value=fitted) as fit, tempfile.TemporaryDirectory() as d:
            kept, _ = aj.run_window(feats, "http://api", "hd", True, geo, d, [], keep_curve=True)
            plain, _ = aj.run_window(feats, "http://api", "hd", True, geo, d, [])
        fit.assert_called_once()
        self.assertGreater(kept["courbe"], 3)
        self.assertTrue(kept["ok_hors_courbe"])
        self.assertTrue(plain["reason"].startswith("écartée : virage"), plain)

    def test_run_window_straight_banked_still_discarded(self):
        n = 5
        feats = [{"id": f"u-{k}", "geometry": {"coordinates": [5.0, 47.0 + k * 0.00005]}, "properties": {"view:azimuth": 0.0}} for k in range(n)]
        banked = aj.Terrain.from_function(lambda x, y: 0.10 * x, -80, 80, -80, 80)
        geo = mock.Mock()
        geo.get_json.side_effect = OSError("pas de réseau")
        with mock.patch.object(aj, "load_terrain", return_value=banked), mock.patch.object(aj, "load_image") as image, \
                tempfile.TemporaryDirectory() as d:
            res, _ = aj.run_window(feats, "http://api", "hd", True, geo, d, [], keep_curve=True)
        self.assertTrue(res["reason"].startswith("écartée : dévers"), res)
        image.assert_not_called()

    @staticmethod
    def _winding_items():
        """Séquence synthétique : ligne droite (30 photos, 6 m), virage à 90° vers l'est, ligne droite, virage à 90° vers le nord."""
        pts = [(5.0, 47.0 + k * 0.00005) for k in range(30)]
        pts += [(5.0 + k * 0.00007, pts[-1][1]) for k in range(1, 30)]
        pts += [(pts[-1][0], pts[-1][1] + k * 0.00005) for k in range(1, 30)]
        return [{"id": f"{k:036d}", "geometry": {"coordinates": list(c)},
                 "properties": {"view:azimuth": 0.0, "datetime": f"2025-06-24T08:{k // 60:02d}:{k % 60:02d}+00:00"}} for k, c in enumerate(pts)]

    def test_curve_windows_only_bends_without_overlap(self):
        items = self._winding_items()
        index = {f["id"]: k for k, f in enumerate(items)}
        chosen = aj.curve_windows(items, 6)
        self.assertGreaterEqual(len(chosen), 2)
        self.assertLessEqual(len(chosen), 6)
        for feats in chosen:
            self.assertGreater(aj.window_bend(feats), aj.calage.MAX_BEND_DEG)
        for a, b in itertools.pairwise(chosen):
            self.assertGreater(index[b[0]["id"]], index[a[-1]["id"]])
        few = aj.curve_windows(items, 1)
        self.assertEqual(len(few), 1)
        self.assertEqual(aj.curve_windows(items, 0), [])
        self.assertEqual(aj.curve_windows(items[:25], 6), [])  # ligne droite seule

    def test_courbes_seules_run_day_computes_only_chosen_windows(self):
        items = self._winding_items()
        chosen = aj.curve_windows(items, 6)
        wanted = {f[0]["id"] for f in chosen}
        calls = []

        def fake_run(feats, api, quality, free, geo, cache, profiles, log=None, no_filter=False, keep_curve=False):
            calls.append((feats[0]["id"], keep_curve))
            return {"ok": False, "courbe": 12.0, "reason": "écartée : virage"}, None

        args = types.SimpleNamespace(api="http://api", cache="/nonexistent", results_cache=None, out="/nonexistent", une_sequence=False,
                                     courbes_seules=True, courbes=6, refit=False, sd=False, bande=False)
        with mock.patch.object(aj, "cached_items", return_value=items), mock.patch.object(aj, "run_window", side_effect=fake_run), \
                mock.patch.object(aj.web_profils, "profile_of", return_value={"outline": "clio", "roll": 0.0}), \
                mock.patch.object(aj, "ResultStore", return_value=aj.ResultStore(None)):
            seqs = aj.run_day("2025-06-24", [{"id": "s1"}], args, [], time.time() + 100, geo=object())
        self.assertEqual({c[0] for c in calls}, wanted)
        self.assertTrue(all(c[1] for c in calls))
        self.assertEqual((len(seqs), seqs[0]["curves"]), (1, len(chosen)))
        redo = aj.curves_to_redo(seqs, ["2025-06-24", "2025-06-25"], 6)
        self.assertEqual(redo[0]["raison"], f"peu de courbes exploitables ({len(chosen)} sur 6)")
        self.assertEqual(redo[1]["raison"], "aucune séquence exploitable")

    def test_courbes_seules_une_sequence_takes_next_sequences(self):
        items = self._winding_items()
        lengths = {"a": 900.0, "b": 800.0, "c": 700.0, "d": 600.0}
        calls = []

        def fake_curves(cid, its, wanted, *a):
            calls.append((cid, wanted))
            return 1, 1, False

        args = types.SimpleNamespace(api="http://api", cache="/nonexistent", results_cache=None, out="/nonexistent", une_sequence=True,
                                     courbes_seules=True, courbes=2)
        with mock.patch.object(aj, "cached_items", side_effect=lambda api, cid, cache: [{**f, "cid": cid} for f in items]), \
                mock.patch.object(aj, "run_curves", side_effect=fake_curves), \
                mock.patch.object(aj, "sequence_length", side_effect=lambda its: (lengths[its[0]["cid"]], None, None)), \
                mock.patch.object(aj.web_profils, "profile_of", return_value={"outline": "clio", "roll": 0.0}), mock.patch.object(aj, "ResultStore"):
            seqs = aj.run_day("2025-06-24", [{"id": k} for k in lengths], args, [], time.time() + 100, geo=object())
        self.assertEqual(calls, [("a", 2), ("b", 1)])  # 1 courbe par séquence : la deuxième suffit
        self.assertEqual((len(seqs), seqs[0]["curves"]), (1, 2))

    def test_run_window_discards_steep_slope_before_loading_images(self):
        n = 5
        feats = [{"id": f"u-{k}", "geometry": {"coordinates": [5.0, 47.0 + k * 0.00005]}, "properties": {"view:azimuth": 0.0}} for k in range(n)]
        steep = aj.Terrain.from_function(lambda x, y: 0.15 * y, -60, 60, -60, 80)  # 15 % en long, au-dessus de MAX_SLOPE_PCT
        geo = mock.Mock()
        geo.get_json.side_effect = OSError("pas de réseau")  # jonction : aucun tronçon connu
        with mock.patch.object(aj, "load_terrain", return_value=steep), mock.patch.object(aj, "load_image_band") as band, \
                mock.patch.object(aj, "load_image") as image, tempfile.TemporaryDirectory() as d:
            res, profile = aj.run_window(feats, "http://api", "bande", True, geo, d, [])
        self.assertTrue(res["reason"].startswith("écartée : pente"), res)
        self.assertIsNone(profile)
        band.assert_not_called()
        image.assert_not_called()

    @staticmethod
    def _curved_feats(n=7):
        """Fenêtre dont la trace tourne de 90° au milieu (virage bien au-delà de MAX_BEND_DEG)."""
        pts = [(5.0, 47.0 + k * 0.00005) for k in range(n // 2 + 1)]
        pts += [(5.0 + k * 0.00007, pts[-1][1]) for k in range(1, n - len(pts) + 1)]
        return [{"id": f"00000000-0000-0000-0000-00000000000{k}", "geometry": {"coordinates": list(c)},
                 "properties": {"view:azimuth": 0.0, "datetime": f"2025-06-24T08:00:{k:02d}+00:00"}} for k, c in enumerate(pts)]

    def test_run_window_bend_discarded_without_keep_curve(self):
        feats = self._curved_feats()
        geo = mock.Mock()
        geo.get_json.side_effect = OSError("pas de réseau")
        with mock.patch.object(aj, "load_terrain") as terrain, tempfile.TemporaryDirectory() as d:
            res, profile = aj.run_window(feats, "http://api", "hd", True, geo, d, [])
        self.assertTrue(res["reason"].startswith("écartée : virage"), res)
        self.assertNotIn("courbe", res)
        self.assertIsNone(profile)
        terrain.assert_not_called()

    def test_run_window_keep_curve_saves_observations(self):
        feats = self._curved_feats()
        geo = mock.Mock()
        geo.get_json.side_effect = OSError("pas de réseau")
        sc = scene()
        fitted = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        flat = aj.PlaneTerrain(0.0)
        fitted["ok"] = True
        with mock.patch.object(aj, "load_terrain", return_value=flat), mock.patch.object(aj, "load_image", return_value=np.zeros((4, 8, 3))), \
                mock.patch.object(aj, "fit_window", return_value=fitted), tempfile.TemporaryDirectory() as d:
            res, _ = aj.run_window(feats, "http://api", "hd", True, geo, d, [], keep_curve=True)
            back = aj.load_raw(aj.raw_path(d, feats[0]["id"], "hd"))
        self.assertFalse(res["ok"])
        self.assertTrue(res["ok_hors_courbe"])
        self.assertGreater(res["courbe"], 3)
        self.assertTrue(res["reason"].startswith("écartée : virage"), res)
        self.assertTrue(back["courbe"])
        self.assertGreater(back["virage"], 3)
        self.assertEqual(list(back["dates"]), [f["properties"]["datetime"] for f in feats])

    def test_save_raw_dates_without_pickle(self):
        res = aj.fit_window(scene().photos, aj.PlaneTerrain(0.0), pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        dates = ["2025-06-24T08:00:00+00:00", "2025-06-24T08:00:03+00:00"]
        with tempfile.TemporaryDirectory() as d:
            aj.save_raw(Path(d) / "a.npz", res["raw"], {"dates": dates, "virage": None})
            aj.save_raw(Path(d) / "b.npz", res["raw"])
            a, b = aj.load_raw(Path(d) / "a.npz"), aj.load_raw(Path(d) / "b.npz")
        self.assertEqual(list(a["dates"]), dates)
        self.assertTrue(math.isnan(a["virage"]))
        self.assertFalse(a["courbe"])
        self.assertEqual(len(b["dates"]), 0)

    def test_run_sequence_refit_curve_not_kept(self):
        feats = self._curved_feats()
        res = aj.fit_window(scene().photos, aj.PlaneTerrain(0.0), pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        args = types.SimpleNamespace(sd=False, bande=False, refit=True, courbes=6, api="http://api")
        logs = []
        with tempfile.TemporaryDirectory() as d:
            aj.save_raw(aj.raw_path(d, feats[0]["id"], "hd"), res["raw"], {"virage": 12.3, "courbe": True})
            with mock.patch.object(aj, "pick_window", return_value=feats):
                kept, tried, curves, _, _ = aj.run_sequence("seq", feats, 1, args, None, d, [], aj.ResultStore(None), time.time() + 100, logs.append)
        self.assertEqual((kept, tried, curves), ([], 0, 1))
        self.assertTrue(any("en courbe (12,3°)" in m for m in logs), logs)

    def _run_extension(self, accept_base):
        """`run_sequence` sur 1000 m (un mètre par photo, 12 candidates pour 4 visées) ; `accept_base` : la grille de base est-elle acceptée ?"""
        import bisect
        n_cand, target, length = 12, 4, 1000.0
        base = {f"w{bisect.bisect_left([float(k) for k in range(1000)], (c + 0.5) / n_cand * length)}" for c in range(n_cand)}
        seen = []

        def fake_window(feats, *a, **k):
            seen.append(feats[0]["id"])
            return ({"ok": accept_base if feats[0]["id"] in base else True, "reason": "refusée", "pitch": 0.0}, None)

        args = types.SimpleNamespace(sd=False, bande=False, refit=False, courbes=0, api="http://api")
        logs = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(aj, "sequence_length", return_value=(length, list(range(1000)), [float(k) for k in range(1000)])), \
                mock.patch.object(aj, "pick_window", side_effect=lambda items, start: [{"id": f"w{start}"}]), \
                mock.patch.object(aj, "run_window", side_effect=fake_window):
            out = aj.run_sequence("seq", [{}] * 1000, target, args, None, d, [], aj.ResultStore(None), time.time() + 100, logs.append)
        return out, seen, base, logs

    def test_run_sequence_extends_when_too_few(self):
        (kept, _, _, interrupted, extended), seen, base, logs = self._run_extension(False)
        self.assertTrue(extended)
        self.assertFalse(interrupted)
        self.assertEqual(len(kept), 4)
        self.assertLessEqual(len(seen), 2 * 12)
        self.assertEqual(sum(1 for w in seen if w in base), 12)  # toute la grille de base d'abord, puis seulement des positions nouvelles
        self.assertTrue(any("recherche étendue (×2)" in m for m in logs), logs)

    def test_run_sequence_no_extension_when_target_reached(self):
        (kept, _, _, _, extended), seen, base, logs = self._run_extension(True)
        self.assertFalse(extended)
        self.assertEqual(len(kept), 4)
        self.assertTrue(all(w in base for w in seen))
        self.assertFalse(any("étendue" in m for m in logs), logs)

    def test_sequences_to_redo(self):
        def seq(sid, kept, target, **kw):
            return {"id": sid, "day": "2026-01-01", "vehicle": "clio", "photos": 100, "length": 500.0, "target": target,
                    "windows": [{}] * kept, "tried": 9, "extended": False, "interrupted": False, **kw}
        seqs = [seq("a" * 36, 8, 8), seq("b" * 36, 3, 8, extended=True), seq("c" * 36, 5, 8, interrupted=True)]
        redo = aj.sequences_to_redo(seqs, ["2026-01-01", "2026-01-02"])
        self.assertEqual([r["id"] for r in redo], ["b" * 36, "c" * 36, None])
        self.assertEqual(redo[0]["raison"], "trop peu de fenêtres retenues (3 sur 8, après extension ×2)")
        self.assertEqual((redo[0]["kept"], redo[0]["tried"], redo[0]["extended"]), (3, 9, True))
        self.assertTrue(redo[1]["interrupted"])
        self.assertIn("interrompue (échéance)", redo[1]["raison"])
        self.assertEqual((redo[2]["day"], redo[2]["raison"]), ("2026-01-02", "aucune séquence exploitable"))
        self.assertEqual(aj.sequences_to_redo(seqs[:1], ["2026-01-01"]), [])
        self.assertIn("Aucune.", aj.redo_markdown([]))
        self.assertIn("b" * 36, aj.redo_markdown(redo))

    def _run_day_une_sequence(self, specs, accept):
        """`run_day --une-sequence` sans réseau. `specs` : {id: (véhicule, longueur en m)} ; `accept(id_séquence, position)` : la fenêtre est-elle retenue ?
        Rend (séquences, appels de run_sequence : (id, cible, positions maximales, extension fine))."""
        calls = []
        lengths = {sid: v[1] for sid, v in specs.items()}
        profiles = {sid: {"outline": v[0], "roll": 0.0} for sid, v in specs.items()}
        args = types.SimpleNamespace(api="http://api", cache="/nonexistent", results_cache=None, out="/nonexistent", une_sequence=True)

        def fake_items(api, cid, cache):
            return [{"properties": {"datetime": f"2025-06-24T{list(specs).index(cid) + 8:02d}:00:00Z"}, "cid": cid}] * 12

        def fake_run(cid, items, target, *a, extend=True, max_positions=None, fine_only=False, n_cand=None, seen=None):
            calls.append((cid, target, max_positions, fine_only))
            count = n_cand or aj.candidate_count(lengths[cid], target)
            count = min(count, max_positions) if max_positions is not None else count
            kept = [{"ok": True, "height": 1.9, "pitch": 0.0, "roll": 0.0}] * min(target, accept(cid, count))
            return kept, count, 0, False, fine_only

        with mock.patch.object(aj, "cached_items", side_effect=fake_items), \
                mock.patch.object(aj, "sequence_length", side_effect=lambda items: (lengths[items[0]["cid"]], None, None)), \
                mock.patch.object(aj.web_profils, "profile_of", side_effect=lambda item, profs: profiles[item["cid"]]), \
                mock.patch.object(aj.web_profils, "pitch_of", return_value=(0.0,)), \
                mock.patch.object(aj, "run_sequence", side_effect=fake_run), \
                mock.patch.object(aj, "ResultStore"):
            seqs = aj.run_day("2025-06-24", [{"id": sid} for sid in specs], args, [], time.time() + 100, geo=object())
        return seqs, calls

    def test_une_sequence_longest_per_vehicle(self):
        specs = {"s1": ("clio", 300.0), "s2": ("clio", 800.0), "s3": ("captur", 500.0)}
        seqs, calls = self._run_day_une_sequence(specs, lambda cid, count: 99)
        self.assertEqual([c[0] for c in calls], ["s2", "s3"])  # s1 (plus courte de la Clio) n'est pas calculée
        self.assertEqual({s["id"]: s["groupe"] for s in seqs}, {"s2": "2025-06-24|clio", "s3": "2025-06-24|captur"})
        self.assertFalse(any(s["complement"] for s in seqs))
        self.assertEqual(aj.sequences_to_redo(seqs, ["2025-06-24"]), [])

    def test_une_sequence_complement_and_budget(self):
        specs = {"s1": ("clio", 420.0), "s2": ("clio", 400.0), "s3": ("clio", 300.0), "s4": ("clio", 200.0)}
        # s1 : cible 12, 14 positions (420 m / 30) ; il en retient 5. Budget 28 : s2 (cible 7, 13 positions) en retient 1 ; s3 (cible 6) n'a plus qu'une position permise.
        seqs, calls = self._run_day_une_sequence(specs, lambda cid, count: {"s1": 5, "s2": 1}.get(cid, 0))
        self.assertEqual(calls[0], ("s1", 12, None, False))
        self.assertEqual(calls[1][:2], ("s2", 7))
        self.assertEqual((calls[1][2], calls[2][2]), (14, 1))
        self.assertEqual(calls[2][:2], ("s3", 6))
        self.assertIsNone(next((c for c in calls if c[0] == "s4"), None))  # budget épuisé : s4 n'est pas calculée
        positions = 14 + sum(min(aj.candidate_count({"s2": 400.0, "s3": 300.0}[c[0]], c[1]), c[2]) for c in calls[1:] if not c[3])
        self.assertLessEqual(positions, 2 * 14)
        # Compléments fusionnés dans la première séquence (même montage) : une seule séquence dans `seqs`, avec leurs fenêtres.
        self.assertEqual([(s["id"], s["complement"], s["target"], len(s["windows"])) for s in seqs], [("s1", False, 12, 6)])
        self.assertEqual(seqs[0]["complements"], ["s2", "s3"])
        redo = aj.sequences_to_redo(seqs, ["2025-06-24"])
        self.assertEqual(len(redo), 1)
        r = redo[0]
        self.assertEqual((r["id"], r["complements"], r["target"], r["kept"], r["autres_sequences"]), ("s1", ["s2", "s3"], 12, 6, ["s4"]))
        self.assertEqual(r["raison"], "trop peu de fenêtres retenues (6 sur 12, avec 2 séquences de complément, volume ×2 atteint)")
        self.assertIn("s4", aj.redo_markdown(redo))

    def test_une_sequence_single_sequence_extends_fine_grid(self):
        seqs, calls = self._run_day_une_sequence({"s1": ("clio", 420.0)}, lambda cid, count: 5)
        self.assertEqual(calls[0], ("s1", 12, None, False))
        self.assertEqual(calls[1], ("s1", 7, 14, True))  # manque 7, au plus les 14 positions restantes de la grille fine
        self.assertEqual(len(calls), 2)
        self.assertEqual((len(seqs), len(seqs[0]["windows"]), seqs[0]["extended"]), (1, 10, True))
        redo = aj.sequences_to_redo(seqs, ["2025-06-24"])
        self.assertEqual((redo[0]["kept"], redo[0]["complements"], redo[0]["extended"]), (10, [], True))
        self.assertEqual(redo[0]["raison"], "trop peu de fenêtres retenues (10 sur 12, volume ×2 atteint)")

    def test_sequences_to_redo_group_interrupted(self):
        seq = {"id": "a" * 36, "day": "2026-01-01", "vehicle": "clio", "photos": 100, "length": 500.0, "target": 8, "windows": [{}] * 8, "tried": 8,
               "extended": False, "interrupted": True, "groupe": "2026-01-01|clio", "complement": False, "autres": ["b" * 36]}
        redo = aj.sequences_to_redo([seq], ["2026-01-01"])
        self.assertEqual([r["interrupted"] for r in redo], [True])
        self.assertEqual(redo[0]["autres_sequences"], ["b" * 36])

    def test_result_store_roundtrip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.jsonl"
            aj.ResultStore(path).put("a|hd|libre", {"ok": True, "pitch": np.float64(0.3), "dist": (1.0, 2.0)})
            self.assertEqual(aj.ResultStore(path).get("a|hd|libre")["pitch"], 0.3)


class BandeTests(unittest.TestCase):
    """Chargement de la seule bande utile d'un panorama HD (tuiles) : lignes, rangées de tuiles, garde-fou, assemblage."""

    def test_band_rows_contains_rows_of_limits(self):
        h = 6144
        first, last = aj.band_rows(h)
        for el in (aj.EL_MAX, aj.VEHICLE_ELEVATION):
            v = (0.5 - el / 180.0) * h - 0.5
            self.assertGreaterEqual(math.floor(v) - aj.BAND_MARGIN_PX, first)
            self.assertLessEqual(math.floor(v) + 1 + aj.BAND_MARGIN_PX, last)
        self.assertEqual((first, last), (3171, 3893))
        self.assertEqual(aj.band_rows(10, margin_px=50), (0, 9))  # bornée à l'image

    def test_band_tile_rows(self):
        self.assertEqual(aj.band_tile_rows(768, aj.band_rows(6144), 8), (4, 5))
        self.assertEqual(aj.band_tile_rows(768, (0, 6143), 8), (0, 7))

    def test_out_of_band_points_are_nan(self):
        """Sans lecture hors bande : une image dont les lignes hors bande sont à 0 et marquées hors bande donne les mêmes observations
        et le même ajustement que l'image entière ; sans marque, ces lignes seraient lues comme du noir."""
        sc = scene()
        rows = aj.band_rows(HEIGHT)
        cut = []
        for p in sc.photos:
            img = p["image"].copy()
            img[:rows[0]] = 0
            img[rows[1] + 1:] = 0
            cut.append({**p, "image": img, "rows": rows})
        rig_full, rig_cut = (aj.Rig(ph, sc.terrain) for ph in (sc.photos, cut))
        for rig in (rig_full, rig_cut):
            rig.pitch, rig.roll, rig.height = 0.0, 0.0, CAMERA_HEIGHT
        a, b = (aj.collect_observations(r, res=VIEW_RES) for r in (rig_full, rig_cut))
        self.assertGreater(len(a["i"]), 100)
        for key in a:
            np.testing.assert_array_equal(a[key], b[key])
        full = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        part = aj.fit_window(cut, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        for key in ("pitch", "roll", "n_obs", "rms"):
            self.assertEqual(full[key], part[key])
        # le garde-fou : un point de la bande valide est lu, un point juste hors bande rend NaN
        rig = aj.Rig(cut, sc.terrain)
        el_in = 90.0 - (0.5 * (rows[0] + rows[1]) + 0.5) / HEIGHT * 180.0
        el_out = 90.0 - (rows[1] + 3.5) / HEIGHT * 180.0
        az = np.array([10.0])
        self.assertTrue(np.isfinite(rig.sample(0, az, np.array([el_in]))).all())
        self.assertTrue(np.isnan(rig.sample(0, az, np.array([el_out]))).all())

    def test_assemble_band_with_fake_downloader(self):
        grid = {"template": "http://t/{TileCol}_{TileRow}.jpg", "cols": 3, "rows": 4, "tile_w": 8, "tile_h": 6}
        asked = []

        def fetch(url):
            asked.append(url)
            c, r = (int(x) for x in url.rsplit("/", 1)[1][:-4].split("_"))
            buf = io.BytesIO()
            Image.fromarray(np.full((6, 8), 10 * r + c + 1, dtype=np.uint8)).save(buf, "PNG")
            return buf.getvalue()

        img = aj.assemble_band(grid, (1, 2), fetch)
        self.assertEqual(img.shape, (24, 24))
        self.assertEqual(len(asked), 6)
        self.assertEqual(int(img[6, 0]), 11)
        self.assertEqual(int(img[17, 23]), 23)
        self.assertEqual(int(img[:6].max()), 0)
        self.assertEqual(int(img[18:].max()), 0)

    def test_load_image_band_downloads_tiles_into_empty_cache(self):
        """Cache vide (ni recadré ni HD entière) : les tuiles de la bande sont téléchargées et gardées dans <cache>/tuiles."""
        import tempfile
        feat = {"id": "u-2", "asset_templates": {"tiles": {"href": "http://t/{TileCol}_{TileRow}.jpg"}},
                "properties": {"tiles:tile_matrix_sets": {"geovisio": {"tileMatrix": [
                    {"matrixWidth": 2, "matrixHeight": 8, "tileWidth": 768, "tileHeight": 768}]}}}}
        asked = []

        def fetch(url, timeout=None):
            asked.append(url)
            buf = io.BytesIO()
            Image.fromarray(np.full((768, 768), 7, dtype=np.uint8)).save(buf, "PNG")
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as d, mock.patch.object(aj.calage, "_fetch_bytes", fetch), \
                mock.patch.object(aj.shutil, "which", return_value=None):  # sans jpegtran : chemin des tuiles
            img, rows = aj.load_image_band(feat, d)
            self.assertEqual((img.shape, rows), ((6144, 1536), (3072, 4607)))
            self.assertEqual(sorted(asked), ["http://t/0_4.jpg", "http://t/0_5.jpg", "http://t/1_4.jpg", "http://t/1_5.jpg"])
            self.assertEqual(len(list((Path(d) / "tuiles").glob("*.jpg"))), 4)
            asked.clear()
            aj.load_image_band(feat, d)  # deuxième lecture : depuis le cache des tuiles
            self.assertEqual(asked, [])

    @unittest.skipUnless(shutil.which("jpegtran"), "jpegtran absent")
    def test_load_image_band_crops_downloaded_hd_with_jpegtran(self):
        """Cache vide, jpegtran présent : l'HD entière est téléchargée une fois, découpée, et seul le recadré est gardé (lignes identiques)."""
        rng = np.random.default_rng(3)
        pixels = rng.integers(0, 256, size=(6144 // 8, 1536 // 8, 3), dtype=np.uint8).repeat(8, axis=0).repeat(8, axis=1)
        buf = io.BytesIO()
        Image.fromarray(pixels, "RGB").save(buf, "JPEG", quality=90, subsampling=2)  # 4:2:0 : MCU de 16 lignes
        data = buf.getvalue()
        entiere = np.asarray(Image.open(io.BytesIO(data)).convert("L"))
        feat = {"id": "u-3", "assets": {"hd": {"href": "http://t/hd.jpg"}}, "asset_templates": {"tiles": {"href": "http://t/{TileCol}_{TileRow}.jpg"}},
                "properties": {"tiles:tile_matrix_sets": {"geovisio": {"tileMatrix": [
                    {"matrixWidth": 2, "matrixHeight": 8, "tileWidth": 768, "tileHeight": 768}]}}}}
        asked = []

        def fetch(url, timeout=None):
            asked.append(url)
            self.assertEqual(url, "http://t/hd.jpg")
            return data

        with tempfile.TemporaryDirectory() as d, mock.patch.object(aj.calage, "_fetch_bytes", fetch):
            img, rows = aj.load_image_band(feat, d)
            self.assertEqual((img.shape, rows), ((6144, 1536), (3072, 4607)))
            self.assertEqual(asked, ["http://t/hd.jpg"])
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["img-u-3-bande-3072-4607-6144.jpg"])
            first, last = aj.band_rows(6144)
            np.testing.assert_array_equal(img[first:last + 1], entiere[first:last + 1])
            asked.clear()
            aj.load_image_band(feat, d)  # deuxième lecture : depuis le recadré du cache
            self.assertEqual(asked, [])

    def test_band_tile_span_and_cropped_jpeg(self):
        import tempfile
        grid = {"cols": 16, "rows": 8, "tile_w": 768, "tile_h": 768}
        self.assertEqual(aj.band_tile_span(grid, 6144), (3072, 4607))
        feat = {"id": "u-1"}
        with tempfile.TemporaryDirectory() as d:
            band = np.arange(1536 * 8, dtype=np.uint32).reshape(1536, 8) % 251
            Image.fromarray(band.astype(np.uint8)).save(Path(d) / "img-u-1-bande-3072-4607-6144.jpg", quality=100)
            img, rows = aj.load_image_band(feat, d)
            self.assertEqual((img.shape, rows), ((6144, 8), (3072, 4607)))
            self.assertEqual(int(img[:3072].max()), 0)
            self.assertGreater(int(img[3072:4608].max()), 0)
            # bande recadrée trop étroite pour band_rows : ignorée
            Image.fromarray(band[:100].astype(np.uint8)).save(Path(d) / "img-u-2-bande-3300-3399-6144.jpg")
            self.assertIsNone(aj._cropped_band({"id": "u-2"}, d))

    def test_tile_grid_and_fallback(self):
        feat = {"properties": {"tiles:tile_matrix_sets": {"geovisio": {"tileMatrix": [
            {"matrixHeight": 8, "matrixWidth": 16, "tileHeight": 768.0, "tileWidth": 768.0}]}}},
            "asset_templates": {"tiles": {"href": "http://t/{TileCol}_{TileRow}.jpg"}}}
        grid = aj.tile_grid(feat)
        self.assertEqual((grid["cols"], grid["rows"], grid["tile_w"], grid["tile_h"]), (16, 8, 768, 768))
        self.assertIsNone(aj.tile_grid({"properties": {}}))


def _items_trajectoire(points, temps):
    """Fiches STAC synthétiques : positions locales (est, nord) en mètres autour de (5, 47), heures en secondes (au millième)."""
    t0 = datetime.datetime(2025, 7, 10, 8, 0, 0, tzinfo=datetime.UTC)
    items = []
    for k, ((x, y), t) in enumerate(zip(points, temps)):
        lon, lat = aj.triangulation.geographic(x, y, 5.0, 47.0)
        items.append({"id": f"{k:036d}", "geometry": {"coordinates": [lon, lat]},
                      "properties": {"datetime": (t0 + datetime.timedelta(seconds=float(t))).isoformat()}})
    return items


DT_PHOTO = 0.28  # s : une photo toutes les 0,28 s


class AccelerationsTests(unittest.TestCase):
    """`photo_accelerations` : lignes droites, freinage, cercles, trous, arrêts (scènes à réponse connue)."""

    def interieur(self, acc, items, marge=6):
        return [acc[f["id"]] for f in items[marge:-marge]]

    def test_ligne_droite_vitesse_constante(self):
        t = np.arange(60) * DT_PHOTO
        items = _items_trajectoire([(0.0, 10.0 * s) for s in t], t)
        for a_long, a_lat in aj.photo_accelerations(items).values():
            self.assertAlmostEqual(a_long, 0.0, places=4)
            self.assertAlmostEqual(a_lat, 0.0, places=4)

    def test_freinage_uniforme(self):
        """Cap est, 20 m/s puis -1,5 m/s² : a_long = -1,5/g et rien en latéral ; le même freinage vers l'ouest donne la même valeur."""
        t = np.arange(40) * DT_PHOTO
        s = 20.0 * t - 0.75 * t ** 2
        for signe in (1.0, -1.0):
            items = _items_trajectoire([(signe * d, 0.0) for d in s], t)
            for a_long, a_lat in self.interieur(aj.photo_accelerations(items), items):
                self.assertAlmostEqual(a_long, -1.5 / aj.GRAVITY, places=3)
                self.assertAlmostEqual(a_lat, 0.0, places=3)

    def test_acceleration_positive(self):
        t = np.arange(40) * DT_PHOTO
        items = _items_trajectoire([(0.0, 5.0 * s + 1.0 * s * s) for s in t], t)  # cap nord, +2 m/s²
        for a_long, _ in self.interieur(aj.photo_accelerations(items), items):
            self.assertAlmostEqual(a_long, 2.0 / aj.GRAVITY, places=3)

    def test_cercle_signe_a_droite_et_a_gauche(self):
        """Rayon 50 m à 10 m/s : a_lat = v²/(gR), positive dans un virage à droite (centre à droite), négative à gauche ; a_long nulle."""
        rayon, v = 50.0, 10.0
        t = np.arange(60) * DT_PHOTO
        theta = v * t / rayon
        attendu = v * v / rayon / aj.GRAVITY
        for signe in (1.0, -1.0):  # +1 : virage à droite (cap nord, centre à l'est) ; -1 : à gauche
            items = _items_trajectoire([(signe * rayon * (1.0 - math.cos(a)), rayon * math.sin(a)) for a in theta], t)
            for a_long, a_lat in self.interieur(aj.photo_accelerations(items), items):
                self.assertAlmostEqual(a_lat, signe * attendu, delta=0.03 * attendu)
                self.assertAlmostEqual(a_long, 0.0, delta=0.01)

    def test_basse_vitesse_fenetre_elargie(self):
        """Croisement au ralenti : photos toutes les 0,64 s (3 seulement sur ±0,75 s) ; freinage de -0,3 m/s² mesuré quand même, sur les deux
        voisines de chaque côté ; espacées de 1 s, la fenêtre élargie dépasserait ±1,5 s : pas d'accélération."""
        t = np.arange(30) * 0.64
        items = _items_trajectoire([(0.0, 8.0 * x - 0.15 * x * x) for x in t], t)
        flagged = set()
        acc = aj.photo_accelerations(items, flagged=flagged)
        for a_long, a_lat in self.interieur(acc, items, marge=3):
            self.assertAlmostEqual(a_long, -0.3 / aj.GRAVITY, places=3)
            self.assertAlmostEqual(a_lat, 0.0, places=3)
        t2 = np.arange(12) * 1.0
        items2 = _items_trajectoire([(0.0, 5.0 * x) for x in t2], t2)
        flagged2 = set()
        aj.photo_accelerations(items2, flagged=flagged2)
        self.assertEqual(len(flagged2), len(items2))

    def test_trou_et_arret(self):
        """Pas d'accélération à travers un trou de 3 s ni un arrêt (photos signalées) ; loin de là, le freinage reste mesuré."""
        t = np.arange(120) * DT_PHOTO
        keep = [k for k in range(len(t)) if not 3.0 < t[k] < 6.0]  # trou de 3 s dans les heures, à vitesse constante de 12 m/s
        items = [_items_trajectoire([(0.0, 12.0 * x) for x in t], t)[k] for k in keep]
        flagged = set()
        acc = aj.photo_accelerations(items, flagged=flagged)
        autour = [f["id"] for f, k in zip(items, keep) if 2.0 < t[k] < 7.0]
        self.assertTrue(all(acc[i] == (0.0, 0.0) for i in autour))
        self.assertTrue(flagged >= set(autour[:1]) and len(flagged) < len(items))
        # arrêt : freinage de 12 m/s à l'arrêt en 10 s (a = -1,2 m/s²), puis immobile
        t2 = np.arange(100) * DT_PHOTO
        d = np.where(t2 < 10.0, 12.0 * t2 - 0.6 * t2 ** 2, 12.0 * 10.0 - 0.6 * 100.0)
        items2 = _items_trajectoire([(0.0, x) for x in d], t2)
        flagged2 = set()
        acc2 = aj.photo_accelerations(items2, flagged=flagged2)
        self.assertEqual(acc2[items2[-1]["id"]], (0.0, 0.0))
        self.assertIn(items2[-1]["id"], flagged2)
        self.assertNotIn(items2[10]["id"], flagged2)
        self.assertAlmostEqual(acc2[items2[10]["id"]][0], -1.2 / aj.GRAVITY, places=3)


class TermesDynamiquesTests(unittest.TestCase):
    def test_signes_et_offsets(self):
        acc = {"a": (-0.3, 0.2), "b": (0.1, -0.1)}
        pitch, roll = aj.window_offsets(["a", "b"], acc, 3.1, -4.0)
        self.assertAlmostEqual(pitch[0], -0.93)  # freinage : le nez plonge, le tangage baisse
        self.assertAlmostEqual(roll[0], -0.8)  # virage à droite : la caisse penche à gauche, le roulis baisse
        self.assertAlmostEqual(roll[1], 0.4)
        self.assertIsNone(aj.window_offsets(["a"], acc, 0.0, 0.0))

    def test_sans_offsets_comportement_inchange_au_bit_pres(self):
        sc = scene()
        res = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES, keep_raw=True)
        raw = res.pop("raw")
        rig = aj.Rig(sc.photos, sc.terrain, 0.3, -0.2, CAMERA_HEIGHT)
        zero = aj.Rig(sc.photos, sc.terrain, 0.3, -0.2, CAMERA_HEIGHT, offsets=(np.zeros(len(sc.photos)), np.zeros(len(sc.photos))))
        for k in range(len(sc.photos)):
            self.assertTrue(np.array_equal(rig.matrix(k, 0.3, -0.2, 31.0), zero.matrix(k, 0.3, -0.2, 31.0)))
        sans, zeros = aj.refit_window(raw), aj.refit_window(raw, offsets=(np.zeros(len(sc.photos)), np.zeros(len(sc.photos))))
        for key in ("pitch", "roll", "height", "rms", "rms_robust", "n_obs"):
            self.assertEqual(sans[key], zeros[key], key)

    def test_roulis_dynamique_retrouve(self):
        """Roulis réel = roulis du montage + kr × a_lat photo par photo : sans les termes le roulis global est faux, avec le bon kr il est constant et juste."""
        kr = -4.0
        a_lat = np.array([0.05, 0.15, 0.25, 0.30, 0.20, 0.10])
        sc = Scene(roll_offsets=kr * a_lat)
        sans = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES)
        avec = aj.fit_window(sc.photos, sc.terrain, pitch=0.0, roll=0.0, height=CAMERA_HEIGHT, res=VIEW_RES,
                             offsets=(np.zeros(len(a_lat)), kr * a_lat))
        self.assertAlmostEqual(avec["roll"], TRUE_ROLL, delta=0.2)
        self.assertGreater(abs(sans["roll"] - TRUE_ROLL), abs(avec["roll"] - TRUE_ROLL) + 0.15)
        self.assertLess(avec["rms"], sans["rms"])


if __name__ == "__main__":
    unittest.main()
