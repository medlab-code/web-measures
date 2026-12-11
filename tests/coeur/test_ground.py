# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de ground.py : direction d'un pixel, lancer de rayon sur le terrain, hauteur."""

import math
import unittest

from support import LAT0, LON0, module

ground = module("core.ground")
GroundError = ground.GroundError


def elev_to(drop, dist):
    """Élévation (degrés) d'un point situé `drop` m plus haut que la caméra, à `dist` m."""
    return math.degrees(math.atan2(drop, dist))


class Intersect(unittest.TestCase):
    def test_flat(self):
        for dist in (2.0, 10.0, 35.0):
            s, z = ground.intersect(ground.flat_profile(), 2.0, elev_to(-2.0, dist))
            self.assertAlmostEqual(s, dist, places=6)
            self.assertAlmostEqual(z, 0.0, places=6)

    def test_slope(self):
        profile = [(0.0, 100.0), (60.0, 106.0)]  # pente de 10 % qui monte
        s, z = ground.intersect(profile, 2.0, 0.0)  # visée horizontale à 102 m
        self.assertAlmostEqual(s, 20.0, places=6)
        self.assertAlmostEqual(z, 102.0, places=6)

    def test_broken_profile(self):
        profile = [(0.0, 0.0), (10.0, 0.0), (20.0, 3.0), (60.0, 3.0)]  # talus de 3 m
        s, z = ground.intersect(profile, 2.0, 0.0)
        self.assertAlmostEqual(s, 10.0 + 10.0 * 2 / 3, places=6)
        self.assertAlmostEqual(z, 2.0, places=6)

    def test_anchored(self):
        profile = [(0.0, 100.4), (60.0, 106.4)]
        self.assertEqual(ground.anchored(profile, 100.0), [(0.0, 100.0), (60.0, 106.0)])
        self.assertIs(ground.anchored(profile, None), profile)

    def test_no_ground(self):
        with self.assertRaises(GroundError):
            ground.intersect(ground.flat_profile(), 2.0, 5.0)
        with self.assertRaises(GroundError):  # au-delà de MAX_DISTANCE
            ground.intersect(ground.flat_profile(), 2.0, elev_to(-2.0, ground.MAX_DISTANCE + 10))


class Foot(unittest.TestCase):
    H = 1.9

    def aim(self, dist):
        return elev_to(-self.H, dist)

    def foot(self, dist, profile=None, **kw):
        args = {"sigma_elev": 0.0, "sigma_height": 0.0, "sigma_ground": 0.0}
        args.update(kw)
        return ground.foot(profile, self.H, self.aim(dist), **args)

    def test_flat(self):
        r = self.foot(10.0)
        self.assertAlmostEqual(r["distance"], 10.0, places=6)
        self.assertFalse(r["far"])

    def test_slope(self):
        profile = [(0.5 * i, 0.05 * 0.5 * i) for i in range(61)]
        r = self.foot(10.0, profile)
        self.assertAlmostEqual(r["distance"], 1.9 / (0.19 + 0.05), places=4)
        self.assertGreater(abs(r["distance"] - self.foot(10.0)["distance"]), 2.0)

    def test_uncertainty(self):
        e10 = self.foot(10.0, sigma_elev=0.3)["parts"]["elev"]
        e5 = self.foot(5.0, sigma_elev=0.3)["parts"]["elev"]
        expected = 10.0 ** 2 / self.H * math.radians(0.3)
        self.assertAlmostEqual(e10 / expected, 1.0, delta=0.1)
        self.assertTrue(3.5 < e10 / e5 < 4.5)

    def test_far(self):
        self.assertFalse(self.foot(11.0)["far"])
        self.assertTrue(self.foot(13.0)["far"])

    def test_above_horizon(self):
        with self.assertRaises(GroundError):
            ground.foot(None, self.H, 2.0, 0.3, 0.05)

    def test_failed_variant(self):
        profile = [(0.5 * i, 0.0) for i in range(22)]  # jusqu'à 10,5 m
        r = self.foot(10.0, profile, sigma_elev=1.0)
        self.assertIsNone(r["sigma"])
        self.assertIsNone(r["parts"]["elev"])
        self.assertAlmostEqual(r["distance"], 10.0, places=6)

    def test_ground_z(self):
        r = self.foot(10.0, [(0.0, 200.0), (60.0, 200.0)], ground_z=200.0)
        self.assertAlmostEqual(r["distance"], 10.0, places=6)
        self.assertAlmostEqual(r["z"], 200.0, places=6)


class MeasureHeight(unittest.TestCase):
    def click(self, elev, yaw=45.0, pic="p1"):
        return {"lon": LON0, "lat": LAT0, "yaw": yaw, "elev": elev, "pic": pic}

    def test_pole(self):
        base, top = self.click(elev_to(-2.0, 10.0)), self.click(elev_to(3.0, 10.0))
        result = ground.measure_height(2.0, base, top)
        self.assertAlmostEqual(result["value"], 5.0, places=6)
        self.assertAlmostEqual(result["ranges"][0], 10.0, places=6)
        self.assertGreater(result["uncertainty"], 0.0)

    def test_wall_clicked_aside(self):
        # Sommet à 20° de côté, sur le plan vertical face à la caméra passant par le pied
        reach = 10.0 / math.cos(math.radians(20))
        base, top = self.click(elev_to(-2.0, 10.0)), self.click(elev_to(3.0, reach), yaw=65.0)
        self.assertAlmostEqual(ground.measure_height(2.0, base, top)["value"], 5.0, places=6)

    def test_errors(self):
        base = self.click(elev_to(-2.0, 10.0))
        with self.assertRaises(GroundError):
            ground.measure_height(2.0, base, self.click(10.0, pic="p2"))
        with self.assertRaises(GroundError):
            ground.measure_height(2.0, base, self.click(-20.0))
        with self.assertRaises(GroundError):
            ground.measure_height(2.0, base, self.click(10.0, yaw=150.0))


if __name__ == "__main__":
    unittest.main()
