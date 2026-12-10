# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de calibration.py : inclinaison, hauteur de caméra, recalage du cap et de la position."""

import math
import re
import unittest
from pathlib import Path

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


def vertical_object(up, yaw, dist, height=6.0, camera=2.0):
    """Clics (pied, sommet) vus par la caméra inclinée sur un objet vertical."""
    return (seen(up, yaw, math.degrees(math.atan2(-camera, dist))),
            seen(up, yaw, math.degrees(math.atan2(height - camera, dist))))


def angle_between(a, b):
    return math.degrees(math.acos(min(1.0, calibration._dot(a, b))))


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


class Tilt(unittest.TestCase):
    # tilt_from_verticals amortit légèrement le calcul (1e-6) : quelques millionièmes de degré d'écart
    def test_two_objects(self):
        up = tilted_up(2.5, 70.0)
        result = calibration.tilt_from_verticals([vertical_object(up, 10, 8), vertical_object(up, 100, 12)])
        self.assertLess(angle_between(result["up"], up), 1e-4)
        self.assertAlmostEqual(result["tilt"], 2.5, places=4)
        self.assertAlmostEqual(result["toward"], 70.0, places=4)
        self.assertFalse(result["partial"])
        self.assertLess(result["residual"], 1e-4)

    def test_one_object_is_partial(self):
        up = tilted_up(2.0, 0.0)
        result = calibration.tilt_from_verticals([vertical_object(up, 90, 10)])
        self.assertTrue(result["partial"])
        self.assertIsNone(result["residual"])
        # Un objet à l'est corrige la pente vue de côté dans sa direction (nord-sud), ici toute l'inclinaison
        self.assertAlmostEqual(result["tilt"], 2.0, places=4)

    def test_errors(self):
        up = (0.0, 0.0, 1.0)
        bottom, top = vertical_object(up, 0, 10)
        with self.assertRaises(CalibrationError):  # sommet avant le pied
            calibration.tilt_from_verticals([(top, bottom)])
        with self.assertRaises(CalibrationError):  # pied et sommet sur deux objets différents
            calibration.tilt_from_verticals([(bottom, (top[0] + 60, top[1]))])
        far = tilted_up(15.0, 0.0)
        with self.assertRaises(CalibrationError):  # inclinaison invraisemblable
            calibration.tilt_from_verticals([vertical_object(far, 10, 8), vertical_object(far, 100, 8)])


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
    """Calibration.tilt : un seul ordre de priorité (décision de l'auteur, 10/12/2026) : réglage à la main (vue du dessus, puis clics),
    verticales, fiche de la séquence avec la pente LiDAR, modèle LiDAR (sans fiche), raccords (seulement demandés), route seule, rien.
    Les sources de l'hôte sont rangées par ses crochets ground_tilt, sheet_tilt, has_sheet, seam_tilt, campaign_tilt."""

    def setUp(self):
        self.cal = calibration.Calibration()
        self.cal.auto["p"] = {"sequence": "s", "heading": 0.0, "lidar": None,
                              "verticals": {"up": tilted_up(1.0, 90.0), "count": 5, "sigma": 0.2}}
        self.hosts = {"ground_tilt": ("vue du dessus (réglée à la main)", 0.8, {}), "sheet_tilt": ("route (LiDAR HD) + profil", 0.9, {"fallback": True}),
                      "seam_tilt": ("tangage lu sur les raccords", 0.2, {}), "campaign_tilt": ("roulis de campagne", 2.0, {"fallback": True})}
        for hook, (source, sigma, extra) in self.hosts.items():
            setattr(self.cal, hook, lambda pic, a=source, b=sigma, e=extra: calibration.tilt_entry(tilted_up(3.0, 90.0), b, a, **e))
        self.cal.set_seam_pitch(True)
        self.two_objects = [vertical_object(tilted_up(1.0, 90.0), 10, 8), vertical_object(tilted_up(1.0, 90.0), 100, 12)]

    def source(self, photo_only=False):
        return (self.cal.tilt("p", photo_only=photo_only) or {}).get("source")

    def lidar_sequence(self, sheet):
        """Photo p sans verticales, d'une séquence dont les autres photos donnent un modèle LiDAR ; sheet : la photo a une fiche (has_sheet)."""
        cal = self.cal
        cal.auto["p"]["verticals"] = None
        cal.auto["p"]["lidar"] = (1.0, 0.5)
        for i, pic in enumerate(("q1", "q2", "q3", "q4")):
            cal.auto[pic] = {"sequence": "s", "heading": 0.0, "lidar": (0.2 * i, 0.1 * i),
                             "verticals": {"up": calibration.up_from_components(0.2 * i + 0.3, 0.1 * i - 0.1, 0.0), "count": 4, "sigma": 0.3}}
        cal.has_sheet = lambda pic: sheet
        cal._models = {}  # cache du modèle de la séquence : les entrées ont été posées à la main

    def test_each_rank(self):
        cal = self.cal
        self.assertEqual(self.source(), "vue du dessus (réglée à la main)")  # 1 : réglage à la main de la vue du dessus
        cal.ground_tilt = None
        for bottom, top in self.two_objects:
            cal.add_vertical("p", bottom, top)
        self.assertEqual(self.source(), "clics")  # 1 : clics, sous le réglage à la main
        cal.clear_tilt("p")
        self.assertEqual(self.source(), "verticales")  # 2 : devant la fiche, les raccords et la route
        cal.auto["p"]["verticals"] = None
        self.assertEqual(self.source(), "route (LiDAR HD) + profil")  # 3 : la fiche, devant les raccords
        cal.sheet_tilt = None
        self.assertEqual(self.source(), "tangage lu sur les raccords")  # 5, puisque demandé
        cal.seam_tilt = None
        t = cal.tilt("p")
        self.assertEqual((t["source"], t["sigma"], t["fallback"]), ("roulis de campagne", 2.0, True))  # 6
        cal.campaign_tilt = None
        self.assertIsNone(cal.tilt("p"))  # 7

    def test_hand_over_everything(self):
        """Le réglage à la main de la vue du dessus passe devant les clics et les verticales, le reste suit l'ordre."""
        cal = self.cal
        for bottom, top in self.two_objects:
            cal.add_vertical("p", bottom, top)
        self.assertEqual(self.source(), "vue du dessus (réglée à la main)")
        self.assertEqual(self.source(photo_only=True), "clics")  # photo_only : sans les sources de l'hôte

    def test_lidar_model_without_sheet_only(self):
        """Rang 4 : le modèle LiDAR de la séquence sert sans fiche, derrière les verticales et devant les raccords ; avec une fiche
        (has_sheet), il n'est jamais pris, même sans pente lisible pour la fiche : les raccords, puis la route seule, suivent."""
        cal = self.cal
        cal.ground_tilt = cal.sheet_tilt = None
        self.lidar_sequence(sheet=False)
        self.assertEqual(self.source(), "lidar")  # 4, devant les raccords (5) et la route seule (6)
        self.assertEqual(self.source(photo_only=True), "lidar")
        cal.has_sheet = lambda pic: True  # fiche présente, mais sa route n'est pas lisible (sheet_tilt None)
        self.assertEqual(self.source(), "tangage lu sur les raccords")  # le modèle n'est pas pris
        self.assertIsNone(self.cal.tilt("p", photo_only=True))
        cal.set_seam_pitch(False)
        self.assertEqual(self.source(), "roulis de campagne")  # ni modèle ni raccords : la route seule
        # le modèle reste un témoin de la confiance, même avec une fiche
        self.assertIn("lidar", [x["source"] for x in cal.tilt_sources("p")])

    def test_sheet_before_lidar_model(self):
        cal = self.cal
        cal.ground_tilt = None
        self.lidar_sequence(sheet=True)
        self.assertEqual(self.source(), "route (LiDAR HD) + profil")  # la fiche prime, le modèle n'est pas pris
        cal.has_sheet = lambda pic: False
        cal.sheet_tilt = None
        self.assertEqual(self.source(), "lidar")

    def test_verticals_before_sheet(self):
        cal = self.cal
        cal.ground_tilt = None
        self.assertEqual(self.source(), "verticales")  # la fiche (3) ne passe pas devant les verticales fiables de la photo
        cal.set_auto_off("p", True)
        self.assertEqual(self.source(), "route (LiDAR HD) + profil")

    def test_seam_rank(self):
        """Rang 5 (tangage lu sur les raccords, hôte `seam_tilt`) : seulement si l'utilisateur l'a demandé (set_seam_pitch, éteint par
        défaut), derrière les clics, les verticales, la fiche et le modèle LiDAR, devant la route seule ; absent de photo_only ; un objet
        cliqué est complété par lui."""
        cal = self.cal
        cal.ground_tilt = cal.sheet_tilt = None
        cal.set_seam_pitch(False)
        self.assertFalse(calibration.Calibration().seam_pitch)  # éteint par défaut
        self.assertEqual(self.source(), "verticales")
        cal.auto["p"]["verticals"] = None
        self.assertEqual(self.source(), "roulis de campagne")  # non demandé : jamais pris, même lu
        cal.set_seam_pitch(True)
        self.assertEqual(self.source(), "tangage lu sur les raccords")  # demandé : devant la route seule (6)
        self.assertIsNone(cal.tilt("p", photo_only=True))  # ne vient pas de la photo : jamais relu par la vue du dessus
        self.lidar_sequence(sheet=False)
        self.assertEqual(self.source(), "lidar")  # le modèle LiDAR (4) reste devant les raccords (5)
        cal.has_sheet = None
        cal.auto["p"]["lidar"] = None
        cal.seam_tilt = lambda pic: None  # pas de lecture : l'ordre d'avant
        self.assertEqual(self.source(), "roulis de campagne")
        cal.seam_tilt = lambda pic: calibration.tilt_entry(tilted_up(2.0, 0.0), 0.2, "tangage lu sur les raccords")
        cal.add_vertical("p", *vertical_object(tilted_up(1.0, 90.0), 10, 8))
        self.assertEqual(self.source(), "clics + tangage lu sur les raccords")
        self.assertEqual(calibration.tilt_family("tangage lu sur les raccords"), "mixte")
        self.assertEqual(calibration.tilt_family("route (LiDAR HD) + profil"), "constante")

    def test_one_object_completed_by_next_source(self):
        cal = self.cal
        cal.ground_tilt = None
        cal.add_vertical("p", *self.two_objects[0])
        self.assertEqual(self.source(), "clics + verticales")
        cal.auto.clear()
        self.assertEqual(self.source(), "clics + route (LiDAR HD) + profil")  # a priori : la suite de la liste (la fiche)
        cal.sheet_tilt = cal.seam_tilt = cal.campaign_tilt = None
        self.assertEqual(self.source(), "clics")  # seul, comme avant

    def test_photo_only_ignores_host_sources(self):
        self.assertEqual(self.source(photo_only=True), "verticales")
        self.cal.auto.clear()
        self.assertIsNone(self.cal.tilt("p", photo_only=True))


class VerticalReport(unittest.TestCase):
    """Jugement des verticales tracées à la main, retrait d'une verticale, purge."""
    UP = tilted_up(1.5, 20.0)
    YAWS = (0, 70, 140, 210, 280)

    def good(self, n):
        return [vertical_object(self.UP, y, 8 + 2 * k) for k, y in enumerate(self.YAWS[:n])]

    def bad(self, extra=3.0):
        """Verticale tracée avec une erreur de `extra`° sur le sommet."""
        pied, sommet = vertical_object(self.UP, 35, 9)
        return (pied, (sommet[0] + extra, sommet[1]))

    def test_consistent_verticals_are_good(self):
        report = calibration.vertical_report(self.good(5), 90.0)
        self.assertEqual([r["verdict"] for r in report["rows"]], ["bon"] * 5)
        self.assertEqual(report["outliers"], [])
        self.assertAlmostEqual(report["tilt"]["tilt"], 1.5, delta=0.01)

    def test_outlier_is_found(self):
        report = calibration.vertical_report(self.good(4) + [self.bad()], 90.0)
        self.assertEqual(report["outliers"], [4])
        self.assertEqual(report["rows"][4]["verdict"], "aberrante")
        self.assertGreater(report["rows"][4]["effect"], 0.1)  # la retirer change l'inclinaison

    def test_removing_outlier_restores_tilt(self):
        cal = calibration.Calibration()
        for v in self.good(4) + [self.bad()]:
            cal.add_vertical("p", *v)
        self.assertGreater(angle_between(cal.tilt("p")["up"], self.UP), 0.1)
        self.assertEqual(cal.remove_verticals("p", cal.vertical_report("p")["outliers"]), 1)
        self.assertEqual(len(cal.verticals["p"]), 4)
        self.assertLess(angle_between(cal.tilt("p")["up"], self.UP), 0.01)

    def test_too_few_verticals_not_judged(self):
        report = calibration.vertical_report(self.good(2), None)
        self.assertEqual([r["verdict"] for r in report["rows"]], [None, None])
        self.assertIsNone(report["pitch"])
        three = calibration.vertical_report(self.good(2) + [self.bad()], None)
        self.assertNotIn("aberrante", [r["verdict"] for r in three["rows"]])  # à 3, jamais aberrante

    def test_remove_last_clears_tilt(self):
        cal = calibration.Calibration()
        cal.add_vertical("p", *self.good(1)[0])
        cal.remove_verticals("p", [0])
        self.assertNotIn("p", cal.verticals)
        self.assertIsNone(cal.tilt("p"))
        self.assertIsNone(cal.vertical_report("p"))

    def test_clear_all_tilts(self):
        cal = calibration.Calibration()
        cal.add_vertical("p", *self.good(1)[0])
        cal.add_vertical("q", *self.good(2)[1])
        self.assertEqual(cal.clear_all_tilts(), 2)
        self.assertEqual(cal.verticals, {})
        self.assertIsNone(cal.tilt("q"))


class AutoOff(unittest.TestCase):
    """Calcul automatique par les verticales écarté pour une photo (set_auto_off) : la source suivante de l'ordre prend le relais."""
    UP = tilted_up(1.5, 20.0)

    def setUp(self):
        self.cal = cal = calibration.Calibration()
        cal.auto["p"] = {"sequence": "s", "heading": 0.0, "verticals": {"up": list(self.UP), "count": 6, "sigma": 0.2}, "lidar": None}
        cal.campaign_tilt = lambda pic: calibration.tilt_entry(tilted_up(1.0, 90.0), 2.0, "roulis de campagne", fallback=True)

    def test_off_skips_verticals(self):
        self.assertEqual(self.cal.tilt("p")["source"], "verticales")
        self.cal.set_auto_off("p", True)
        self.assertEqual(self.cal.tilt("p")["source"], "roulis de campagne")  # pas de verticales (2) : la suite de l'ordre
        self.cal.auto["p"]["verticals"] = None
        self.assertEqual(self.cal.tilt("p")["source"], "roulis de campagne")
        self.cal.set_auto_off("p", False)
        self.assertEqual(self.cal.tilt("p")["source"], "roulis de campagne")

    def test_manual_still_wins_and_saved(self):
        self.cal.add_vertical("p", *vertical_object(self.UP, 0, 8))
        self.cal.add_vertical("p", *vertical_object(self.UP, 90, 8))
        self.assertEqual(self.cal.tilt("p")["source"], "clics")  # deux verticales à la main : devant l'automatique
        self.cal.set_auto_off("p", True)
        other = calibration.Calibration()
        other.load(self.cal.to_dict())
        self.assertEqual(other.auto_off, {"p"})
        other.set_auto_off("p", False)
        merged = calibration.Calibration()
        merged.merge(self.cal.to_dict())
        self.assertEqual(merged.auto_off, {"p"})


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
        cal.add_vertical("p1", *vertical_object(up, 90, 8))  # inclinaison calée ensuite
        cal.add_vertical("p1", *vertical_object(up, 180, 8))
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
        up = tilted_up(3.0, 70.0)
        self.cal.add_vertical("p1", *vertical_object(up, 20.0, 8.0))
        self.cal.add_vertical("p1", *vertical_object(up, 110.0, 8.0))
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
        cal.add_vertical("p1", *vertical_object(up, 10, 8))
        cal.add_vertical("p1", *vertical_object(up, 100, 8))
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
        old.add_vertical("p1", *vertical_object(tilted_up(4.0, 0.0), 90, 8))
        old.add_vertical("p2", *vertical_object(tilted_up(1.0, 0.0), 90, 8))
        old.heights["s1"], old.heights["s2"] = [(1.5, 0.05)], [(2.5, 0.05)]
        cal = calibration.Calibration()
        cal.add_vertical("p1", *vertical_object(tilted_up(2.0, 0.0), 90, 8))  # refait depuis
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
        for data in (None, "x", {"format": 99}, {"format": 1, "verticals": {"p": [[1]]}},
                     {"format": 1, "landmarks": {"s": [{"pic": "p"}]}}):
            cal.load(data)  # ne lève pas d'exception
            self.assertEqual(cal.verticals, {})
            self.assertEqual(cal.landmarks, {})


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
        cal.auto_off.add("p0")  # seul reste le roulis par défaut de la campagne, une constante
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
        self.assertEqual([fam(n) for n in ("clics", "clics + verticales", "verticales")], ["image"] * 3)
        self.assertEqual([fam(n) for n in ("lidar", "vue du dessus", "vue du dessus (réglée à la main)", "terrain web")], ["terrain"] * 4)
        self.assertEqual(fam("roulis de campagne"), "constante")
        self.assertEqual(fam("clics + lidar"), "mixte")
