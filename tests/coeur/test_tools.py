# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de core/tools.py : clic et visée depuis une photo, état de l'inclinaison,
triangulateur sans carte, axe de la séquence."""

import math
import unittest
from unittest import mock

from support import LAT0, LON0, bearing, module, point

tools = module("core.tools")
calibration = module("core.calibration")
metadata = module("core.metadata")


def item(pic="p1", sequence="s1", lon=LON0, lat=LAT0, azimuth=30.0, accuracy=4.0, altitude=None):
    props = {"view:azimuth": azimuth, "quality:horizontal_accuracy": accuracy}
    if altitude is not None:
        props["exif"] = {"Exif.GPSInfo.GPSAltitude": str(altitude)}
    return {"id": pic, "collection": sequence, "geometry": {"type": "Point", "coordinates": [lon, lat, 0]},
            "properties": props}


class PhotoClick(unittest.TestCase):
    def test_uncalibrated(self):
        cal = calibration.Calibration()
        c = tools.photo_click(item(), 370.0, -5.0, cal, pos=[0.1, -0.08])
        self.assertEqual(c["pic"], "p1")
        self.assertEqual(c["sequence"], "s1")
        self.assertAlmostEqual(c["raw"][0], 10.0)
        self.assertAlmostEqual(c["yaw"], 10.0)  # sans calage : direction brute
        self.assertAlmostEqual(c["elev"], -5.0)
        self.assertEqual((c["lon"], c["lat"]), (LON0, LAT0))
        self.assertEqual(c["accuracy"], 4.0)
        self.assertEqual(c["axis"], 30.0)
        self.assertEqual(c["axis_source"], "orientation de la photo")
        self.assertEqual(c["pos"], [0.1, -0.08])

    def test_sequence_axis_and_verified_accuracy(self):
        quality = {"precise": True, "accuracy": 0.1}
        with mock.patch.object(tools.host, "ngf_altitude", return_value=None):
            c = tools.photo_click(item(), 10.0, -5.0, calibration.Calibration(), quality, axis=95.0)
        self.assertEqual((c["axis"], c["axis_source"]), (95.0, "séquence"))
        self.assertEqual(c["accuracy"], 0.1)
        self.assertEqual(c["gps_accuracy"], 0.1)

    def test_no_ngf_altitude_per_click(self):
        """Altitude NGF de la caméra plus lue à chaque clic (elle ne servait qu'à une branche morte de
        MeasureTool.camera_info, retirée le 15/11/2026)."""
        ngf = mock.Mock(return_value=250.0)
        with mock.patch.object(tools.host, "ngf_altitude", ngf):
            c = tools.photo_click(item(altitude=300.0), 0.0, -5.0, calibration.Calibration(),
                                  {"precise": True, "accuracy": 0.1})
        ngf.assert_not_called()
        self.assertNotIn("camera_alt", c)

    def test_no_position(self):
        self.assertIsNone(tools.photo_click({"id": "p"}, 0.0, 0.0, calibration.Calibration()))

    def test_sighting(self):
        s = tools.photo_sighting(item(), 45.0, -8.0, calibration.Calibration())
        self.assertEqual((s["pic"], s["lon"], s["lat"], s["accuracy"]), ("p1", LON0, LAT0, 4.0))
        self.assertAlmostEqual(s["heading"], 45.0)
        self.assertAlmostEqual(s["elev"], -8.0)
        self.assertEqual((s["alt"], s["ground"], s["elev_error"]), (None, None, None))  # pas de 3D
        self.assertEqual(s["raw"], [45.0, -8.0])  # direction brute, pour la recalculer (session._recompute)
        self.assertEqual(s["gps"], [LON0, LAT0])

    def test_sighting_3d(self):
        # Position vérifiée et sol LiDAR : altitude de la caméra et du sol sous elle
        quality = {"precise": True, "accuracy": 0.1, "lidar": True, "height": 2.2}
        with mock.patch.object(tools.host, "ngf_altitude", return_value=250.0):
            s = tools.photo_sighting(item(altitude=300.0), 45.0, -8.0, calibration.Calibration(), quality)
            self.assertEqual((s["alt"], s["ground"]), (250.0, 247.8))
            s = tools.photo_sighting(item(altitude=300.0), 45.0, -8.0, calibration.Calibration(),
                                     dict(quality, lidar=None))
            self.assertEqual((s["alt"], s["ground"]), (250.0, None))


class TiltState(unittest.TestCase):
    def test_states(self):
        cal = calibration.Calibration()
        self.assertEqual(tools.tilt_state(cal, "p1"), ("inclinaison non calée", True))
        self.assertEqual(tools.tilt_state(cal, "p1", pending=True), ("inclinaison en cours de calcul…", False))
        self.assertEqual(tools.tilt_state(cal, None), ("inclinaison non calée", True))


class CalibrationText(unittest.TestCase):
    class Cal:
        def __init__(self, tilt):
            self._tilt = tilt
            self.landmarks = {}

        def tilt(self, pic):
            return self._tilt

        def camera(self, sequence):
            return None

        def pose(self, sequence, lon, lat):
            return None

    def test_tilt_without_count(self):
        """Inclinaison donnée par l'hôte (vue du dessus) : pas de nombre de photos, donc pas de « None » dans le texte."""
        tilt = calibration.tilt_entry((0.0, 0.0, 1.0), 1.5, "vue du dessus")
        text = tools.calibration_text(self.Cal(tilt), "p1", "s1", LON0, LAT0)
        self.assertNotIn("None", text)
        self.assertNotIn("modèle vérifié", text)
        self.assertIn("±1,5°", text)

    def test_tilt_names_its_source(self):
        """La phrase nomme la vraie source, avec le nom de l'interface, pas le terrain IGN."""
        for source, name in (("vue du dessus", "route (vue du dessus)"), ("verticales (seuil élargi)", "verticales (seuil élargi)"),
                             ("roulis de campagne", "roulis par défaut")):
            text = tools.calibration_text(self.Cal(calibration.tilt_entry((0.0, 0.0, 1.0), 1.5, source)), "p1", "s1", LON0, LAT0)
            self.assertIn("inclinaison 0,0° estimée par " + name + " (±1,5°)", text)
            self.assertNotIn("terrain IGN", text)
            self.assertNotIn("None", text)

    def test_tilt_unknown_source(self):
        text = tools.calibration_text(self.Cal(calibration.tilt_entry((0.0, 0.0, 1.0), 1.5, "autre")), "p1", "s1", LON0, LAT0)
        self.assertIn("inclinaison 0,0° estimée (±1,5°)", text)

    def test_tilt_with_count(self):
        tilt = dict(calibration.tilt_entry((0.0, 0.0, 1.0), 0.5, "lidar"), count=12)
        text = tools.calibration_text(self.Cal(tilt), "p1", "s1", LON0, LAT0)
        self.assertIn("modèle vérifié sur 12 photos de la séquence", text)
        self.assertIn("estimée par la pente et le dévers du terrain IGN", text)


class TriangulatorWithoutMap(unittest.TestCase):
    def test_two_sightings(self):
        tri = tools.Triangulator()
        target = point(0.0, 20.0)
        for east in (-10.0, 10.0):
            lon, lat = point(east, 0.0)
            tri.add({"pic": "p{}".format(east), "lon": lon, "lat": lat,
                     "heading": bearing((lon, lat), target), "accuracy": 2.0, "precise": False})
        self.assertAlmostEqual(tri.result["lon"], target[0], places=6)
        self.assertAlmostEqual(tri.result["lat"], target[1], places=6)
        values = tri.attributes()
        self.assertEqual(values["nb_visees"], 2)
        self.assertEqual(values["photos"], "p-10.0,p10.0")
        self.assertIn("2 visées", tri.status())

    def test_weak_crossing_warning(self):
        # Visées presque alignées, en plan : avertissement ; en 3D (altitudes RTK, sol) : non
        target = point(3.0, 13.0)
        def tri(three_d):
            t = tools.Triangulator()
            t.ground = True
            for north in (0.0, 5.0):
                lon, lat = point(0.0, north)
                elev = -math.degrees(math.atan2(2.2, math.hypot(3.0, 13.0 - north)))
                t.add({"pic": "p{}".format(north), "lon": lon, "lat": lat, "heading": bearing((lon, lat), target),
                       "accuracy": 0.1, "precise": True, "elev": elev, "alt": 302.2 if three_d else None,
                       "ground": 300.0, "elev_error": 0.2})
            return t.status()
        self.assertIn("presque alignées", tri(False))
        text = tri(True)
        self.assertNotIn("presque alignées", text)
        self.assertIn("inclinaison des visées (altitudes RTK, sol tiré des photos)", text)

    def test_ground_read_at_point(self):
        # Point au sol en 3D : altitude du MNT LiDAR HD lue à sa position, point recalculé avec
        # elle ; une seule lecture tant que le point ne bouge pas
        asked, changed = [], []
        t = tools.Triangulator()
        t.ground = True
        t.ground_lookup = lambda lon, lat, done: (asked.append((lon, lat)), done(300.0))
        t.ground_changed = lambda: changed.append(1)
        target = point(3.0, 13.0)
        for north in (0.0, 5.0):
            lon, lat = point(0.0, north)
            elev = -math.degrees(math.atan2(2.2, math.hypot(3.0, 13.0 - north)))
            t.add({"pic": "p{}".format(north), "lon": lon, "lat": lat, "heading": bearing((lon, lat), target),
                   "accuracy": 0.1, "precise": True, "elev": elev, "alt": 302.2, "ground": 300.0, "elev_error": 0.2})
        self.assertEqual(t.result["ground_source"], "lidar")
        self.assertIn("sol LiDAR HD au point", t.status())
        self.assertEqual(len(asked), 1)
        self.assertEqual(changed, [1])
        t.recompute()  # même point : pas de nouvelle lecture
        self.assertEqual(len(asked), 1)
        t.clear()
        self.assertIsNone(t.ground_z)

    def test_no_result(self):
        tri = tools.Triangulator()
        self.assertIsNone(tri.attributes())
        self.assertIn("Viser", tri.status())


class SequenceAxis(unittest.TestCase):
    def test_between_neighbours(self):
        a, b = item(lon=point(0, -5)[0], lat=point(0, -5)[1]), item(lon=point(5, 0)[0], lat=point(5, 0)[1])
        self.assertAlmostEqual(metadata.sequence_axis(item(), a, b), 45.0, delta=0.1)
        self.assertAlmostEqual(metadata.sequence_axis(item(), None, b), 90.0, delta=0.1)
        self.assertIsNone(metadata.sequence_axis(item(), None, None))


if __name__ == "__main__":
    unittest.main()
