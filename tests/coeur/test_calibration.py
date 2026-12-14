# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de calibration.py : inclinaison, hauteur de caméra, recalage du cap et de la position."""

import math
import re
import unittest
from pathlib import Path
from unittest import mock

from support import LAT0, LON0, bearing, distance, module, point

calibration = module("core.calibration")
CalibrationError = calibration.CalibrationError


def tilted_up(tilt, toward):
    """Verticale vraie dans le repère d'une caméra dont le haut penche de `tilt`° vers `toward`."""
    return calibration.vector(toward, 90.0 - tilt)


def seen(up, yaw, elev):
    """Direction vue par la caméra inclinée d'une direction vraie (inverse de untilt)."""
    v = calibration.vector(yaw, elev)
    k = (-up[1], up[0], 0.0)  # zénith × up
    s = math.hypot(k[0], k[1])
    if s < 1e-12:
        return yaw % 360, elev
    k, c = (k[0] / s, k[1] / s, 0.0), up[2]
    kxv, kv = calibration._cross(k, v), calibration._dot(k, v)
    return calibration.angles(tuple(v[i] * c + kxv[i] * s + k[i] * kv * (1 - c) for i in range(3)))


def set_tilt(cal, pic, up, sigma=0.2, sequence="s"):
    """Donne à la photo l'inclinaison `up` par le calcul automatique des verticales de sa fiche (Calibration.auto) : la seule
    source de la photo qui s'enregistre, depuis le retrait du calage vertical manuel (10/12/2026)."""
    cal.set_auto(pic, calibration._auto_entry({"sequence": sequence, "heading": 0.0, "lidar": None,
                                               "verticals": {"up": list(up), "count": 6, "sigma": sigma}}))


class Vectors(unittest.TestCase):
    def test_vector_angles(self):
        for yaw, elev in ((0, 0), (90, 10), (271.5, -35), (359, 80)):
            y, e = calibration.angles(calibration.vector(yaw, elev))
            self.assertAlmostEqual(y, yaw % 360, places=9)
            self.assertAlmostEqual(e, elev, places=9)

    def test_untilt_identity(self):
        y, e = calibration.untilt((0.0, 0.0, 1.0), 123.0, -4.0)
        self.assertAlmostEqual(y, 123.0)
        self.assertAlmostEqual(e, -4.0)

    def test_untilt_inverse(self):
        up = tilted_up(4.0, 200.0)
        for yaw, elev in ((10, 0), (130, -20), (250, 35)):
            self.assertEqual(tuple(round(v, 9) for v in calibration.untilt(up, yaw, elev, inverse=True)),
                             tuple(round(v, 9) for v in seen(up, yaw, elev)))

    def test_untilt_inverts_tilt(self):
        up = tilted_up(3.0, 40.0)
        for yaw, elev in ((0, 0), (130, -20), (250, 15)):
            y, e = calibration.untilt(up, *seen(up, yaw, elev))
            self.assertAlmostEqual(y, yaw, places=9)
            self.assertAlmostEqual(e, elev, places=9)

    def test_inverse3(self):
        m = [[4.0, 1.0, 2.0], [1.0, 3.0, 0.0], [2.0, 0.0, 5.0]]
        inv = calibration._inverse3(m)
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(sum(m[i][k] * inv[k][j] for k in range(3)), float(i == j))


class RollShare(unittest.TestCase):
    """Part du dévers prise en roulis : 1,0 depuis le 10/12/2026 (mesure sur 236 fenêtres de la campagne 2025 ; 0,7 avant)."""

    def test_part_du_devers(self):
        self.assertEqual(calibration.LIDAR_ROLL_SHARE, 1.0)
        for cross in (-3.0, 0.5, 2.0):  # lidar_roll suit le dévers en entier (le signe du roulis du véhicule est celui de web_pose : −lidar_roll)
            self.assertAlmostEqual(calibration.lidar_roll(cross), cross, places=9)
        self.assertAlmostEqual(calibration.lidar_roll(2.0, 0.7), 1.4, delta=0.01)  # une part passée explicitement reste respectée

    def test_copie_de_secours_de_la_vue_du_dessus(self):
        """src/dessus.js garde une copie de la part (ROLL_SHARE_DEFAULT, quand la pose ne la donne pas) : même valeur que le cœur."""
        source = (Path(__file__).resolve().parents[2] / "src" / "dessus.js").read_text(encoding="utf-8")
        found = re.search(r"ROLL_SHARE_DEFAULT\s*=\s*([0-9.]+)", source)
        self.assertIsNotNone(found)
        self.assertEqual(float(found.group(1)), calibration.LIDAR_ROLL_SHARE)


class TiltOrder(unittest.TestCase):
    """Calibration.tilt : un seul ordre de priorité (réglage de la vue du dessus, verticales, LiDAR, verticales à seuil
    élargi, roulis par défaut de la campagne seul, rien), les sources de l'hôte rangées par ses crochets ground_tilt, loose_tilt, campaign_tilt."""

    def setUp(self):
        self.cal = calibration.Calibration()
        self.cal.auto["p"] = {"sequence": "s", "heading": 0.0, "lidar": None,
                              "verticals": {"up": tilted_up(1.0, 90.0), "count": 5, "sigma": 0.2}}
        self.hosts = {"ground_tilt": ("vue du dessus", 0.8), "loose_tilt": ("verticales (seuil élargi)", 0.4),
                      "campaign_tilt": ("roulis de campagne", 2.0)}
        for hook, (source, sigma) in self.hosts.items():
            extra = {"fallback": True} if hook == "campaign_tilt" else {}
            setattr(self.cal, hook, lambda pic, a=source, b=sigma, e=extra: calibration.tilt_entry(tilted_up(3.0, 90.0), b, a, **e))

    def source(self, photo_only=False):
        return (self.cal.tilt("p", photo_only=photo_only) or {}).get("source")

    def test_each_rank(self):
        cal = self.cal
        self.assertEqual(self.source(), "vue du dessus")  # 1
        cal.ground_tilt = None
        self.assertEqual(self.source(), "verticales")  # 3 (le rang 2, verticales à la main, est retiré)
        cal.auto_tilt = lambda pic: calibration.tilt_entry(tilted_up(2.0, 0.0), 0.5, "lidar")
        self.assertEqual(self.source(), "lidar")  # 4
        cal.auto_tilt = lambda pic: None
        self.assertEqual(self.source(), "verticales (seuil élargi)")  # 5, après le LiDAR
        cal.loose_tilt = None
        t = cal.tilt("p")
        self.assertEqual((t["source"], t["sigma"], t["fallback"]), ("roulis de campagne", 2.0, True))  # 6
        cal.campaign_tilt = None
        self.assertIsNone(cal.tilt("p"))  # 7

    def test_seam_rank(self):
        """Rang 3 bis (tangage lu sur les raccords, hôte `seam_tilt`) : devant le LiDAR (4) et tout ce qui suit, derrière les
        verticales de la photo, absent de photo_only."""
        cal = self.cal
        cal.seam_tilt = lambda pic: calibration.tilt_entry(tilted_up(2.0, 0.0), 0.2, "tangage lu sur les raccords")
        cal.ground_tilt = None
        self.assertEqual(self.source(), "verticales")  # 3 : les verticales de la photo passent devant
        cal.auto["p"]["verticals"] = None
        cal.auto_tilt = lambda pic: calibration.tilt_entry(tilted_up(2.0, 0.0), 0.5, "lidar")
        self.assertEqual(self.source(), "tangage lu sur les raccords")  # 3 bis, devant le LiDAR (4), le seuil élargi (5) et la route (6)
        self.assertEqual(self.source(photo_only=True), "lidar")  # ne vient pas de la photo : jamais relu par la vue du dessus
        cal.auto_tilt = lambda pic: None
        self.assertEqual(self.source(), "tangage lu sur les raccords")
        cal.seam_tilt = lambda pic: None  # pas de lecture : l'ordre d'avant
        self.assertEqual(self.source(), "verticales (seuil élargi)")
        self.assertEqual(calibration.tilt_family("tangage lu sur les raccords"), "mixte")
        self.assertEqual(calibration.tilt_family("route (LiDAR HD) + profil"), "constante")

    def test_hand_rank(self):
        """Redressement à la main (#81) non forcé : ignoré par défaut (vue du dessus, largeur), source de rang 0 seulement si l'appelant
        le demande (hand=True : mesure de hauteur) ; absent de photo_only ; plus de dernier recours ; retirable."""
        cal = self.cal
        cal.set_hand_tilt("p", tilted_up(2.0, 0.0))
        self.assertEqual(self.source(), "vue du dessus")  # ignoré
        t = cal.tilt("p", hand=True)
        self.assertEqual((t["source"], t["sigma"]), ("redressée à la main (droite verte)", calibration.HAND_SIGMA))
        self.assertEqual(calibration.tilt_family(t["source"]), "image")
        self.assertEqual(cal.tilt("p", photo_only=True, hand=True)["source"], "verticales")  # absent de photo_only
        cal.ground_tilt = cal.loose_tilt = cal.campaign_tilt = None
        cal.auto["p"]["verticals"] = None
        cal.auto_tilt = lambda pic: None
        self.assertIsNone(cal.tilt("p"))  # plus de dernier recours : sans hand, rien
        cal.set_hand_tilt("p", None)
        self.assertIsNone(cal.tilt("p", hand=True))

    def test_hand_forced(self):
        """Redressement à la main imposé (forced) : rang 0, devant toutes les sources, absent de photo_only, retirable."""
        cal = self.cal
        cal.set_hand_tilt("p", tilted_up(2.0, 0.0), forced=True)
        self.assertEqual(self.source(), "redressée à la main (droite verte)")  # sans hand : imposée à tous les calculs
        self.assertEqual(self.source(photo_only=True), "verticales")
        cal.set_hand_tilt("p", None)
        self.assertEqual(self.source(), "vue du dessus")

    def test_hand_signs(self):
        """Verticale redressée penchée vers l'avant : tangage ; vers la droite : roulis (mêmes conventions que tilt_components)."""
        cal = self.cal
        cal.set_hand_tilt("p", tilted_up(2.0, 40.0), forced=True)  # vers l'avant du cap 40
        pitch, roll = calibration.tilt_components(cal.tilt("p")["up"], 40.0)
        self.assertAlmostEqual(pitch, 2.0, places=6)
        self.assertAlmostEqual(roll, 0.0, places=6)
        cal.set_hand_tilt("p", tilted_up(2.0, 130.0), forced=True)  # vers la droite du cap 40
        pitch, roll = calibration.tilt_components(cal.tilt("p")["up"], 40.0)
        self.assertAlmostEqual(pitch, 0.0, places=6)
        self.assertAlmostEqual(roll, 2.0, places=6)

    def test_photo_only_ignores_host_sources(self):
        self.assertEqual(self.source(photo_only=True), "verticales")
        self.cal.auto.clear()
        self.assertIsNone(self.cal.tilt("p", photo_only=True))


class CameraHeight(unittest.TestCase):
    def click(self, elev, yaw=0.0, pic="p1"):
        return {"lon": LON0, "lat": LAT0, "yaw": yaw, "elev": elev, "pic": pic}

    def test_ground_reference(self):
        h = 2.1  # deux traits au sol à 8 et 11 m : longueur connue 3 m
        clicks = [self.click(math.degrees(math.atan2(-h, d))) for d in (8.0, 11.0)]
        found, sigma = calibration.camera_height("ground", clicks, 3.0)
        self.assertAlmostEqual(found, h, places=6)
        self.assertGreater(sigma, 0.0)

    def test_ground_reference_with_different_profiles(self):
        h = 2.1  # même scène, profil du second clic décalé de 0,5 m sous la caméra
        clicks = [self.click(math.degrees(math.atan2(-h, d))) for d in (8.0, 11.0)]
        clicks[0]["profile"] = [(0.0, 50.0), (60.0, 50.0)]
        clicks[1]["profile"] = [(0.0, 50.5), (60.0, 50.5)]
        found, _ = calibration.camera_height("ground", clicks, 3.0)
        self.assertAlmostEqual(found, h, places=6)

    def test_height_reference(self):
        h = 1.75  # objet de 4 m à 10 m
        clicks = [self.click(math.degrees(math.atan2(-h, 10.0))), self.click(math.degrees(math.atan2(4 - h, 10.0)))]
        found, _ = calibration.camera_height("height", clicks, 4.0)
        self.assertAlmostEqual(found, h, places=6)

    def test_errors(self):
        clicks = [self.click(-10.0), self.click(-8.0)]
        with self.assertRaises(CalibrationError):
            calibration.camera_height("ground", clicks, 0.0)
        with self.assertRaises(CalibrationError):  # longueur impossible avec 0,3 à 6 m
            calibration.camera_height("ground", clicks, 500.0)
        with self.assertRaises(CalibrationError):
            calibration.camera_height("height", [self.click(-10.0), self.click(10.0, pic="p2")], 3.0)

    def test_recomputed_with_current_tilt(self):
        """Hauteur calée sur une photo penchée, avant que son inclinaison soit connue : biaisée ;
        une fois l'inclinaison connue, la hauteur est recalculée à partir des clics bruts."""
        h, up = 2.1, tilted_up(1.5, 0.0)  # caméra penchée de 1,5° vers l'avant (nord)
        clicks = []
        for d in (8.0, 11.0):
            yaw, elev = seen(up, 0.0, math.degrees(math.atan2(-h, d)))
            clicks.append(dict(self.click(elev, yaw), raw=[yaw, elev], sequence="s"))
        cal = calibration.Calibration()
        keep = ("pic", "sequence", "lon", "lat", "gps", "raw", "yaw", "elev", "profile")  # forme des calages gardés
        obs = {"kind": "ground", "known": 3.0, "clicks": [{k: c[k] for k in keep if c.get(k) is not None} for c in clicks]}
        cal.load({"format": cal.FORMAT, "heights": {"s": [obs]}})
        biased = cal.camera("s")["height"]
        self.assertGreater(abs(biased - h), 0.05)
        set_tilt(cal, "p1", up)  # inclinaison connue ensuite
        self.assertAlmostEqual(cal.camera("s")["height"], h, delta=0.01)
        other = calibration.Calibration()  # enregistrement et relecture : clics bruts conservés
        other.load(cal.to_dict())
        self.assertAlmostEqual(other.camera("s")["height"], h, delta=0.01)
        self.assertEqual(other.camera("s")["legacy"], 0)

    def test_legacy_values(self):
        cal = calibration.Calibration()
        cal.load({"format": 1, "heights": {"s": [[2.0, 0.1], [2.2, -1]], "t": [{"kind": "ground"}]}})
        self.assertEqual(cal.heights["s"], [(2.0, 0.1)])  # incertitude invalide ignorée
        self.assertEqual(cal.camera("s")["legacy"], 1)
        self.assertNotIn("t", cal.heights)  # calage illisible ignoré

    def test_weighted_mean(self):
        cal = calibration.Calibration()
        cal.heights["s"] = [(2.0, 0.1), (2.3, 0.2)]
        result = cal.camera("s")
        self.assertAlmostEqual(result["height"], (2.0 / 0.01 + 2.3 / 0.04) / (1 / 0.01 + 1 / 0.04))
        self.assertLess(result["sigma"], 0.1)
        self.assertIsNone(cal.camera("autre"))


class Landmarks(unittest.TestCase):
    """Photo en (0, 0) ; repères autour, vus avec un cap faussé et/ou une position GPS décalée."""

    def setUp(self):
        self.cal = calibration.Calibration()
        self.marks = []

    def add(self, mark, true_photo=(0.0, 0.0), gps=(0.0, 0.0), heading_bias=0.0, survey=False, accuracy=3.0):
        """Repère (est, nord) vu depuis la photo réellement en true_photo, enregistrée en gps,
        avec une caméra dont le cap est faux de heading_bias. Chargé au format gardé (load)."""
        photo = point(*gps)
        yaw = (bearing(point(*true_photo), point(*mark)) - heading_bias) % 360
        mlon, mlat = point(*mark)
        self.marks.append({"pic": "p1", "lon": photo[0], "lat": photo[1], "yaw": yaw, "elev": -2.0,
                           "mlon": mlon, "mlat": mlat, "accuracy": accuracy, "prior": 0.5 if survey else 3.0})
        self.cal.load({"format": self.cal.FORMAT, "landmarks": {"seq": self.marks}})

    def test_single_landmark_heading(self):
        self.add((0, 80), heading_bias=2.0)
        pose = self.cal.pose("seq")
        self.assertGreater(pose["offset"], 1.0)  # rapproché du décalage, freiné par l'a priori
        self.assertLess(pose["offset"], 2.0)
        self.assertFalse(pose["positioned"])
        self.assertIsNone(self.cal.position("seq", *point(0, 0)))

    def test_uncorrect_inverts_correct(self):
        # Inclinaison calée et cap recalé : uncorrect ramène la direction vraie dans la photo
        self.add((0, 80), heading_bias=2.0)
        set_tilt(self.cal, "p1", tilted_up(3.0, 70.0))
        lon, lat = point(0, 0)
        for yaw, elev in ((15.0, -10.0), (200.0, 25.0)):
            raw = self.cal.uncorrect("p1", "seq", yaw, elev, lon, lat)
            y, e = self.cal.correct("p1", "seq", *raw, lon, lat)
            self.assertAlmostEqual((y - yaw + 180) % 360 - 180, 0.0, places=6)
            self.assertAlmostEqual(e, elev, places=6)

    def test_heading_and_position(self):
        marks = [(40, 30), (-35, 40), (-30, -45), (45, -35), (0, 60)]
        for mark in marks:
            self.add(mark, gps=(2.0, -1.5), heading_bias=1.5, accuracy=4.0)
        pose = self.cal.pose("seq")
        self.assertTrue(pose["positioned"])
        self.assertAlmostEqual(pose["offset"], 1.5, delta=0.05)
        lon, lat, sigma = self.cal.position("seq", *point(2.0, -1.5))
        self.assertLess(distance((lon, lat), point(0, 0)), 0.1)
        self.assertLess(sigma, 4.0)
        yaw, elev = self.cal.correct("p1", "seq", 100.0, -3.0, *point(2.0, -1.5))
        self.assertAlmostEqual(yaw, 100.0 + pose["offset"])
        self.assertEqual(elev, -3.0)
        self.assertIsNotNone(self.cal.heading_error("seq"))

    def test_reach(self):
        self.add((0, 80), heading_bias=2.0)
        far = point(0, calibration.REACH + 50)
        self.assertIsNone(self.cal.pose("seq", *far))
        self.assertEqual(self.cal.correct("p1", "seq", 100.0, 0.0, *far), (100.0, 0.0))


class Storage(unittest.TestCase):
    def test_round_trip(self):
        cal = calibration.Calibration()
        up = tilted_up(2.0, 30.0)
        set_tilt(cal, "p1", up)
        cal.heights["s"] = [(2.1, 0.05)]
        mark = point(0, 80)
        cal.landmarks["s"] = [{"pic": "p1", "lon": LON0, "lat": LAT0, "yaw": 1.0, "elev": -2.0,
                               "mlon": mark[0], "mlat": mark[1], "accuracy": 3.0, "prior": 0.5}]
        other = calibration.Calibration()
        other.load(cal.to_dict())
        self.assertEqual(other.to_dict(), cal.to_dict())
        self.assertAlmostEqual(other.tilt("p1")["tilt"], 2.0, places=4)
        self.assertEqual(other.untilted("p1", 50.0, 1.0), cal.untilted("p1", 50.0, 1.0))
        self.assertAlmostEqual(other.pose("s")["offset"], cal.pose("s")["offset"])

    def test_merge_keeps_current(self):
        old = calibration.Calibration()
        set_tilt(old, "p1", tilted_up(4.0, 0.0))
        set_tilt(old, "p2", tilted_up(1.0, 0.0))
        old.heights["s1"], old.heights["s2"] = [(1.5, 0.05)], [(2.5, 0.05)]
        cal = calibration.Calibration()
        set_tilt(cal, "p1", tilted_up(2.0, 0.0))  # refait depuis
        cal.heights["s1"] = [(2.1, 0.05)]
        notified = []
        cal.changed = lambda: notified.append(True)
        self.assertEqual(cal.merge(old.to_dict()), 2)  # p2 et s2
        self.assertAlmostEqual(cal.tilt("p1")["tilt"], 2.0, places=4)  # le calage refait l'emporte
        self.assertAlmostEqual(cal.tilt("p2")["tilt"], 1.0, places=4)
        self.assertEqual(cal.camera("s1")["height"], 2.1)
        self.assertEqual(cal.camera("s2")["height"], 2.5)
        self.assertEqual(notified, [])
        self.assertEqual(cal.merge(None), 0)
        self.assertEqual(cal.merge(old.to_dict()), 0)  # déjà repris

    def test_bad_data(self):
        cal = calibration.Calibration()
        for data in (None, "x", {"format": 99}, {"format": 1, "verticals": {"p": [[1]]}}, {"format": 1, "verticals": "x"},
                     {"format": 1, "landmarks": {"s": [{"pic": "p"}]}}):
            cal.load(data)  # ne lève pas d'exception
            self.assertEqual(cal.landmarks, {})
            self.assertIsNone(cal.tilt("p"))

    def test_old_manual_verticals_ignored(self):
        """Calage enregistré avant le retrait du calage vertical manuel (10/12/2026) : ses verticales à la main (et les photos au calcul
        automatique écarté) sont ignorées sans erreur, comptées dans ignored_verticals, et ne sont plus réécrites ; le reste est repris."""
        old = {"format": 1, "verticals": {"p": [[[10.0, -11.3], [10.0, 21.8]], [[100.0, -11.3], [100.0, 21.8]]], "q": [[[10.0, -11.3], [10.0, 21.8]]]},
               "auto_off": ["p"], "heights": {"s": [[2.0, 0.1]]}, "landmarks": {}, "auto": {}}
        cal = calibration.Calibration()
        cal.load(old)
        self.assertEqual(cal.ignored_verticals, 2)
        self.assertIsNone(cal.tilt("p"))  # ni clics, ni calcul automatique écarté : rien
        self.assertEqual(cal.camera("s")["legacy"], 1)  # le reste est repris
        saved = cal.to_dict()
        self.assertNotIn("verticals", saved)
        self.assertNotIn("auto_off", saved)
        again = calibration.Calibration()
        again.load(saved)
        self.assertEqual(again.ignored_verticals, 0)  # une seule fois : le calage réécrit n'en contient plus
        merged = calibration.Calibration()
        self.assertEqual(merged.merge(old), 1)  # seules les hauteurs sont ajoutées
        self.assertEqual(merged.ignored_verticals, 2)
        self.assertIsNone(merged.tilt("q"))


if __name__ == "__main__":
    unittest.main()


class TiltConfidenceTest(unittest.TestCase):
    """Confiance de l'inclinaison : sources de familles indépendantes, modèle LiDAR sans la photo, seuil adaptatif."""

    OFFSET = (0.3, -0.1)  # décalage de monture : verticales − LiDAR, pour les photos de référence

    def sequence(self, own=(2.0, 1.0), own_lidar_gap=0.0, skew=0.0):
        """Séquence s de 5 photos de cap 0 calées par leurs verticales et le LiDAR. p0 : la photo étudiée, verticales
        (tangage, roulis) = own, LiDAR brut = verticales − OFFSET + own_lidar_gap (+ skew sur son décalage appris)."""
        cal = calibration.Calibration()
        for i, pic in enumerate(["p0", "p1", "p2", "p3", "p4"]):
            f, r = own if pic == "p0" else (0.5 * i, -0.4 * i)
            lidar = (f - self.OFFSET[0] + (own_lidar_gap if pic == "p0" else 0.0),
                     r - self.OFFSET[1] + (skew if pic == "p0" else 0.0))
            cal.auto[pic] = {"sequence": "s", "heading": 0.0, "lidar": lidar,
                             "verticals": {"up": calibration.up_from_components(f, r, 0.0), "count": 4, "sigma": 0.3}}
        return cal

    def test_confirmee(self):
        got = self.sequence().confidence("p0", 0.0)
        self.assertEqual(got["state"], "confirmee")
        self.assertEqual(got["pair"], ("verticales", "lidar"))
        self.assertLess(abs(got["d_pitch"]), 0.05)

    def test_desaccord(self):
        got = self.sequence(own_lidar_gap=1.5, skew=-1.8).confidence("p0", 0.0)
        self.assertEqual(got["state"], "desaccord")
        self.assertGreater(abs(got["d_pitch"]), got["limit_pitch"])
        self.assertGreater(abs(got["d_roll"]), got["limit_roll"])

    def test_leave_one_out(self):
        # p0 s'écarte du décalage des autres photos de 0,8° en tangage : le modèle avec p0 la rapproche de ses verticales
        cal = self.sequence(own_lidar_gap=-0.8)
        with_it = cal.lidar_model("s")["offset"][0]
        lidar = next(s for s in cal.tilt_sources("p0", 0.0) if s["source"] == "lidar")
        self.assertAlmostEqual(with_it, self.OFFSET[0] + 0.8 / 5, places=6)
        # le témoin vaut le LiDAR brut de p0 plus le décalage des QUATRE autres : 2 - 0,8 - 0,3 + 0,3 = 1,2
        self.assertAlmostEqual(lidar["pitch"], 1.2, places=3)
        self.assertNotAlmostEqual(lidar["pitch"], 2.0 - 0.8 - self.OFFSET[0] + with_it, places=2)

    def test_non_verifiable(self):
        cal = self.sequence()
        for pic in ("p1", "p2", "p3", "p4"):
            cal.auto[pic]["lidar"] = None  # modèle impossible : p0 n'a que ses verticales
        cal.campaign_tilt = lambda pic: calibration.tilt_entry(calibration.up_from_components(0.0, 1.0, 0.0), 2.0,
                                                               "roulis de campagne", fallback=True)
        got = cal.confidence("p0", 0.0)
        self.assertEqual(got["state"], "non_verifiable")
        self.assertIsNone(got["pair"])
        self.assertEqual(got["available"], ["verticales", "roulis de campagne"])
        cal.auto["p0"]["verticals"] = None  # seul reste le roulis par défaut de la campagne, une constante
        self.assertEqual(cal.confidence("p0", 0.0)["state"], "non_verifiable")

    def test_pont(self):
        cal = self.sequence()
        cal.route_tilt = lambda pic: calibration.tilt_entry(calibration.up_from_components(2.0, 1.0, 0.0), 0.5, "vue du dessus")
        self.assertEqual(cal.confidence("p0", 0.0)["state"], "confirmee")
        cal.bridge_pics.add("p0")
        got = cal.confidence("p0", 0.0)
        self.assertEqual(got["state"], "pont")
        names = [s["source"] for s in cal.tilt_sources("p0", 0.0)]
        self.assertNotIn("lidar", names)  # jamais de LiDAR sur un pont
        self.assertIn("vue du dessus", names)

    def test_route_temoin_des_verticales(self):
        cal = self.sequence()
        cal.route_tilt = lambda pic: calibration.tilt_entry(calibration.up_from_components(3.5, 1.0, 0.0), 0.5, "vue du dessus")
        cal.auto["p0"]["lidar"] = None
        cal.auto["p0"]["verticals"]["sigma"] = 0.2
        got = cal.confidence("p0", 0.0)
        self.assertEqual(got["state"], "desaccord")
        self.assertEqual(got["pair"], ("verticales", "vue du dessus"))

    def test_seuil_adaptatif(self):
        def pair(sigma, d_pitch, d_roll=0.0):
            retained = {"source": "verticales", "sigma": sigma, "pitch": 0.0, "roll": 0.0}
            witness = {"source": "lidar", "family": "terrain", "sigma": sigma, "pitch": d_pitch, "roll": d_roll}
            return calibration.tilt_confidence([witness], retained)
        self.assertEqual(pair(0.1, 0.6)["state"], "desaccord")  # plancher de 0,5°
        self.assertEqual(pair(0.1, 0.4)["state"], "confirmee")
        self.assertEqual(pair(0.1, 0.0, 0.8)["state"], "desaccord")  # plancher de 0,7° en roulis
        mid = pair(0.3, 0.8)  # 2·√(0,3² + 0,3²) = 0,85° : seuil adapté entre plancher et plafond
        self.assertEqual(mid["state"], "confirmee")
        self.assertAlmostEqual(mid["limit_pitch"], 2 * math.hypot(0.3, 0.3), places=6)

    def test_plafond(self):
        def pair(sigma, d_pitch, d_roll=0.0):
            retained = {"source": "verticales", "sigma": sigma, "pitch": 0.0, "roll": 0.0}
            witness = {"source": "vue du dessus", "family": "terrain", "sigma": sigma, "pitch": d_pitch, "roll": d_roll}
            return calibration.tilt_confidence([witness], retained)
        wide = pair(1.0, 0.65)  # incertitudes de 1° : 2·√2 = 2,83° serait indulgent, plafonné à 1,0° / 1,2°
        self.assertEqual((wide["limit_pitch"], wide["limit_roll"]), (calibration.TILT_AGREE_PITCH_MAX, calibration.TILT_AGREE_ROLL_MAX))
        self.assertEqual(wide["state"], "confirmee")
        self.assertEqual(pair(1.0, 1.1)["state"], "desaccord")
        self.assertEqual(pair(1.0, 0.0, 1.3)["state"], "desaccord")
        self.assertEqual(pair(1.0, 0.0, 1.1)["state"], "confirmee")

    def test_familles(self):
        fam = calibration.tilt_family
        self.assertEqual([fam(n) for n in ("verticales", "verticales (seuil élargi)")], ["image"] * 2)
        self.assertEqual([fam(n) for n in ("lidar", "vue du dessus", "vue du dessus (réglée à la main)", "terrain web")], ["terrain"] * 4)
        self.assertEqual(fam("roulis de campagne"), "constante")
        self.assertEqual(fam("tangage lu sur les raccords"), "mixte")


class CacheEtGardeFous(unittest.TestCase):
    def test_invalidate_cameras_recalcule_avec_nouvelle_inclinaison(self):
        h = 2.1
        clicks = [{"lon": LON0, "lat": LAT0, "yaw": 0.0,
                   "elev": math.degrees(math.atan2(-h, d)), "raw": [0.0, math.degrees(math.atan2(-h, d))],
                   "pic": "p1", "sequence": "s"} for d in (8.0, 11.0)]
        cal = calibration.Calibration()
        cal.load({"format": cal.FORMAT, "heights": {"s": [{"kind": "ground", "known": 3.0, "clicks": clicks}]}})
        avant = cal.camera("s")["height"]
        tilt_extern = calibration.tilt_entry(tilted_up(2.0, 0.0), 0.2, "vue du dessus")
        cal.ground_tilt = lambda pic: tilt_extern if pic == "p1" else None
        self.assertEqual(cal.camera("s")["height"], avant)  # en cache tant qu'on n'invalide pas
        cal.invalidate_cameras()
        self.assertNotAlmostEqual(cal.camera("s")["height"], avant, places=2)

    def test_pose_retourne_none_si_solve_echoue(self):
        cal = calibration.Calibration()
        cal.landmarks["s"] = [{"pic": "p1", "lon": LON0, "lat": LAT0, "yaw": 0.0, "elev": 0.0,
                               "mlon": LON0, "mlat": LAT0, "accuracy": 1.0, "prior": 2.0}]
        with mock.patch.object(cal, "_solve_pose", return_value=None):
            self.assertIsNone(cal.pose("s", LON0, LAT0))

    def test_load_rejette_prior_ou_accuracy_non_positifs(self):
        cal = calibration.Calibration()
        base = {"pic": "p1", "lon": LON0, "lat": LAT0, "yaw": 0.0, "elev": 0.0,
                "mlon": LON0 + 0.001, "mlat": LAT0, "accuracy": 1.0, "prior": 2.0}
        cal.load({"format": cal.FORMAT, "landmarks": {
            "bad_prior": [dict(base, prior=0.0)],
            "bad_acc": [dict(base, accuracy=-1.0)],
            "good": [base],
        }})
        self.assertNotIn("bad_prior", cal.landmarks)
        self.assertNotIn("bad_acc", cal.landmarks)
        self.assertIn("good", cal.landmarks)

    def test_pose_cache_et_invalidation(self):
        cal = calibration.Calibration()
        cal.landmarks["s"] = [
            {"pic": "p1", "lon": LON0, "lat": LAT0, "yaw": 1.0, "elev": 0.0,
             "mlon": LON0, "mlat": LAT0 + 0.001, "accuracy": 2.0, "prior": 2.0},
        ]
        orig = cal._solve_pose
        calls = []

        def tracked(obs):
            calls.append(len(obs))
            return orig(obs)

        with mock.patch.object(cal, "_solve_pose", side_effect=tracked):
            first = cal.pose("s", LON0, LAT0)
            second = cal.pose("s", LON0, LAT0)
            self.assertEqual(len(calls), 1)
            self.assertEqual(first, second)
            # Hors portée REACH -> None sans relancer _solve_pose
            self.assertIsNone(cal.pose("s", *point(0, calibration.REACH + 50)))
            self.assertEqual(len(calls), 1)
            # Ajout d'un repère ou changement d'inclinaison invalide le cache
            cal.landmarks["s"].append({
                "pic": "p2", "lon": LON0, "lat": LAT0, "yaw": 2.0, "elev": 0.0,
                "mlon": LON0 + 0.001, "mlat": LAT0, "accuracy": 2.0, "prior": 2.0,
            })
            updated = cal.pose("s", LON0, LAT0)
            self.assertEqual(len(calls), 2)
            self.assertNotEqual(updated["count"], first["count"])
            set_tilt(cal, "p1", tilted_up(2.0, 90.0))
            cal.pose("s", LON0, LAT0)
            self.assertEqual(len(calls), 3)
            cal.invalidate_cameras()
            cal.pose("s", LON0, LAT0)
            self.assertEqual(len(calls), 4)
