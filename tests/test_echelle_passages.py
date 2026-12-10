# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests sans réseau de tools/echelle_passages.py (ticket #77) : passage piéton synthétique de période 1,00 m, vu d'une caméra décentrée."""

import importlib.util
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))

import test_ajustement_fenetre as base

spec = importlib.util.spec_from_file_location("echelle_passages", ROOT / "tools" / "echelle_passages.py")
ep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep)
aj = base.aj


class Zebra(base.Texture):
    """Sol texturé avec un passage piéton : bandes de 0,50 m tous les 1,00 m en travers, de 6 à 14 m devant la caméra, de -5 à +3,5 m de l'axe."""

    def __call__(self, x, y):
        v = super().__call__(x, y)
        s, c = base._along(x, y), base._across(x, y)
        bands = (np.mod(c + 5.0, 1.0) < 0.5) & (c > -5.0) & (c < 3.5) & (s > 6.0) & (s < 14.0)
        return v + 80.0 * bands


def synthetic_photo(heights=base.CAMERA_HEIGHT):
    x, y = base.OFFSET * base.RIGHT[0], base.OFFSET * base.RIGHT[1]
    terrain = base.window_terrain([(x, y)], 0.1)
    slopes = aj.window_slopes(terrain, x, y, base.ROAD_HEADING)
    up = aj.calage.expected_up(slopes, base.ROAD_HEADING, {"pitch": base.TRUE_PITCH, "pitch_sigma": 0.0, "roll": base.TRUE_ROLL}, base.calibration.LIDAR_ROLL_SHARE)
    img = base.render_panorama(x, y, base.ROAD_HEADING, up, terrain, Zebra())
    return {"id": "p", "x": x, "y": y, "heading": base.ROAD_HEADING, "image": img}, terrain


class EchelleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.photo, cls.terrain = synthetic_photo()

    def measure(self, height=base.CAMERA_HEIGHT, roll=base.TRUE_ROLL):
        rig = aj.Rig([self.photo], self.terrain, base.TRUE_PITCH, roll, height)
        return ep.measure(rig, 0)[0]

    def test_window_period(self):
        x = (np.arange(200) + 0.5) * ep.RES
        profile = 100.0 + 40.0 * (np.mod(x / 1.03, 1.0) < 0.5)
        period, r2 = ep.window_period(profile)
        self.assertAlmostEqual(period, 1.03, delta=0.02)
        self.assertGreater(r2, 0.6)
        self.assertEqual(ep.window_period(np.full(200, 90.0))[0], None)
        butee = 100.0 + 40.0 * (np.mod(x / 1.3, 1.0) < 0.5)  # période hors plage : pic en butée, rejeté
        self.assertIsNone(ep.window_period(butee)[0])

    def test_true_mount_gives_unit_scale(self):
        sides = self.measure()
        self.assertTrue(sides["left"]["ok"], sides["left"]["reason"])
        self.assertAlmostEqual(sides["left"]["scale"], 1.0, delta=0.015)
        self.assertFalse(sides["right"]["ok"])  # 2 m de passage à droite de la caméra : moins de 3 bandes
        self.assertAlmostEqual(ep.mean_scale(sides), sides["left"]["scale"])

    def test_height_too_high_stretches(self):
        """Une hauteur trop forte de 5 % allonge les bandes d'environ 5 %."""
        sides = self.measure(height=base.CAMERA_HEIGHT * 1.05)
        self.assertTrue(sides["left"]["ok"], sides["left"]["reason"])
        self.assertAlmostEqual(sides["left"]["scale"], 1.05, delta=0.02)

    def test_no_stripes_refused(self):
        photo = {**self.photo, "image": np.full_like(self.photo["image"], 120)}
        rig = aj.Rig([photo], self.terrain, base.TRUE_PITCH, base.TRUE_ROLL, base.CAMERA_HEIGHT)
        sides = ep.measure(rig, 0)[0]
        self.assertFalse(sides["left"]["ok"])
        self.assertIsNone(ep.mean_scale(sides))


if __name__ == "__main__":
    unittest.main()
