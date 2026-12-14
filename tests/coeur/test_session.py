# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de core/session.py : enchaînement des mesures appuyées sur des points triangulés,
comme dans l'application web et le plugin (clics en radians dans le repère de la photo).

Scène : deux photos 360° à 6 m l'une de l'autre sur une route nord-sud (cap 0°), cible à
5 m à l'est entre les deux ; sol plat, caméra à 1,9 m. Les clics visent des points connus.
"""

import itertools
import math
import unittest
from unittest import mock

from support import distance, module, point

session = module("core.session")
calibration = module("core.calibration")

CAMERA = 1.9


def photo(pic, north):
    lon, lat = point(0.0, north)
    return {"id": pic, "collection": "s1", "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"view:azimuth": 0, "datetime": "2026-01-01T00:00:00Z",
                           "pers:interior_orientation": {"field_of_view": 360}},
            "links": []}


def direction(from_north, target):
    """(cap relatif à l'image, élévation) en radians, de la photo vers target (est, nord, z)."""
    dx, dy, dz = target[0], target[1] - from_north, target[2] - CAMERA
    return math.atan2(dx, dy), math.atan2(dz, math.hypot(dx, dy))


class Base(unittest.TestCase):
    def setUp(self):
        self.s = session.Session()
        self.s.set_camera_height(CAMERA)
        self.p1, self.p2 = photo("p1", 0.0), photo("p2", 6.0)
        self.s.set_active(True)
        # Sommet posé par un clic (chemin gardé pour les tests de calcul) : le curseur (classe Cursor) le remplace dans l'application
        self.no_cursor = mock.patch.object(session.Session, "_cursor_ready", return_value=False)
        self.no_cursor.start()
        self.addCleanup(self.no_cursor.stop)

    def aim(self, item, north, target):
        self.s.set_picture(item)
        return self.s.click(*direction(north, target))


def linked(*specs):
    """Photos d'une même séquence, reliées par leurs liens prev/next : specs (id, nord)."""
    items = [photo(pic, north) for pic, north in specs]
    for k, item in enumerate(items):
        for rel, other in (("prev", items[k - 1] if k else None), ("next", items[k + 1] if k + 1 < len(items) else None)):
            if other:
                item["links"].append({"rel": rel, "href": "https://x/api/collections/s1/items/" + other["id"]})
    return items


class HandTilt(Base):
    """Photo redressée à la main sur la droite verte de la hauteur (#81) : verticale donnée dans le repère de la photo, tournée du cap du centre."""

    def test_set_and_clear(self):
        item = photo("p1", 0.0)
        item["properties"]["view:azimuth"] = 90
        self.s.set_picture(item)
        a = math.radians(2.0)
        self.s.set_hand_tilt(math.sin(a), 0.0, math.cos(a), forced=True)  # penchée de 2° vers la droite de l'image (cap relatif +90°)
        t = self.s.calibration.tilt("p1")
        self.assertEqual(t["source"], "redressée à la main (droite verte)")
        self.assertAlmostEqual(t["up"][0], 0.0, places=9)  # cap du centre 90° : la droite de l'image est le sud
        self.assertAlmostEqual(t["up"][1], -math.sin(a), places=9)
        self.s.set_hand_tilt(None, None, None)
        self.assertNotEqual((self.s.calibration.tilt("p1") or {}).get("source"), "redressée à la main (droite verte)")

    def test_not_forced_serves_height_only(self):
        """Case décochée : la session (clics de hauteur) utilise la verticale redressée à la main ; la lecture sans hand (vue du
        dessus, largeur) garde la source calculée."""
        item = photo("p1", 0.0)
        self.s.set_picture(item)
        cal = self.s.calibration
        cal.ground_tilt = lambda pic: calibration.tilt_entry((0.0, 0.0, 1.0), 0.3, "vue du dessus")
        a = math.radians(2.0)
        self.s.set_hand_tilt(math.sin(a), 0.0, math.cos(a))  # non forcée
        self.assertEqual(cal.tilt("p1")["source"], "vue du dessus")
        self.assertEqual(cal.tilt("p1", hand=True)["source"], "redressée à la main (droite verte)")
        click = module("core.tools").photo_click(item, 0.0, 0.0, cal, None)  # clic de hauteur (hand=True)
        self.assertEqual(click["elev_error"], calibration.HAND_SIGMA)  # incertitude de la main, pas celle de la vue du dessus (0,3)


class TiltOnClick(Base):
    """Inclinaison automatique lancée au premier clic sur la photo, pas à son arrivée (le calcul
    ferait saccader la vue pendant qu'on cherche l'objet)."""

    def test_started_by_click(self):
        asked = []
        self.s.tilts.check = lambda item, cal, done=None: asked.append(item["id"])
        self.s.set_mode("height")
        self.s.set_picture(self.p1)
        self.assertEqual(asked, [])  # arrivée sur la photo : rien
        self.s.click(*direction(0.0, (4.0, 9.0, 0.0)))
        self.assertEqual(asked, ["p1"])
        self.s.set_picture(self.p2)
        self.assertEqual(asked, ["p1"])


class Cursor(Base):
    """Sommet d'une hauteur posé par le curseur sur la droite verticale du point de référence (plus de visées tracées)."""

    FOOT, TOP = (5.0, 3.0, 0.0), (5.0, 3.0, 4.0)

    def setUp(self):
        super().setUp()
        self.no_cursor.stop()  # le curseur est actif ici
        self.s.set_mode("height")

    def reference(self):
        self.aim(self.p1, 0.0, self.FOOT)
        self.aim(self.p2, 6.0, self.FOOT)
        self.s.keep_point()

    def test_no_sighting_line_traced(self):
        edge = (4.0, 9.0, 0.0)
        self.aim(self.p1, 0.0, edge)
        self.s.set_picture(self.p2)
        self.assertFalse(any(m.get("epipolar") or m.get("vertical") for m in self.s.viewer_marks()))
        self.s.set_mode("tri")
        self.aim(self.p1, 0.0, edge)
        self.s.set_picture(self.p2)
        self.assertFalse(any(m.get("epipolar") for m in self.s.viewer_marks()))

    def test_cursor_up_vanishing_point(self):
        # Sans inclinaison : le point de fuite de la droite est au zénith ; photo penchée : il penche de cet angle, et la droite converge vers lui
        self.reference()
        self.assertAlmostEqual(self.s.height_cursor()["up"]["pitch"], math.pi / 2, places=6)
        calibration = module("core.calibration")
        up = calibration.vector(60.0, 86.0)  # verticale vraie dans le repère de la caméra penchée (4° du zénith)
        self.s.calibration.set_auto("p2", {"sequence": "s", "heading": 0.0, "lidar": None,
                                           "verticals": {"up": list(up), "count": 6, "sigma": 0.2}})
        c = self.s.height_cursor()
        heading = self.s._heading()
        vec = calibration.vector(math.degrees(c["up"]["yaw"]) + heading, math.degrees(c["up"]["pitch"]))
        self.assertAlmostEqual(math.degrees(math.acos(vec[2])), 4.0, places=4)  # à 4° du zénith
        self.assertAlmostEqual(vec[0], up[0], places=6)  # dans le sens de la verticale calée
        self.assertAlmostEqual(vec[1], up[1], places=6)

        def gap(point):  # écart angulaire (rad) à up
            v = calibration.vector(math.degrees(point["yaw"]) + heading, math.degrees(point["pitch"]))
            return math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(v, vec)))))
        k = round(-c["start"] / session.CURSOR_STEP)
        self.assertLess(gap(c["points"][k + 120]), gap(c["points"][k]))  # le point à 12 m est plus près de up que le pied

    def test_cursor_line(self):
        self.assertIsNone(self.s.height_cursor())  # pas de point de référence
        self.reference()
        c = self.s.height_cursor()
        self.assertEqual((c["name"], c["top"], c["editable"]), ("A", None, True))
        self.assertAlmostEqual(c["distance"], math.hypot(5.0, 3.0), places=1)
        pts = c["points"]
        self.assertEqual(c["start"], -session.FOOT_RANGE)
        self.assertEqual(len(pts), 141)  # -2 à 12 m, pas de 0,1 m
        yaw, pitch = direction(6.0, self.FOOT)  # h = 0 : le pied tel que vu depuis cette photo (point 20)
        self.assertAlmostEqual(pts[20]["yaw"], yaw, places=6)
        self.assertAlmostEqual(pts[20]["pitch"], pitch, places=6)
        top_yaw, top_pitch = direction(6.0, (5.0, 3.0, 4.0))  # 4 m au-dessus : au point 60
        self.assertAlmostEqual(pts[60]["pitch"], top_pitch, places=6)
        self.assertAlmostEqual(pts[60]["yaw"], top_yaw, places=6)
        self.assertTrue(all(b["pitch"] > a["pitch"] for a, b in itertools.pairwise(pts)))
        self.s.set_mode("tri")
        self.assertIsNone(self.s.height_cursor())

    def test_set_top_height_creates_then_moves(self):
        self.reference()
        self.s.set_top_height(2.0)
        heights = self.s._heights()
        self.assertEqual(len(heights), 1)
        # Écart de 2 cm : le pied est posé sur le point triangulé (distance 5,8 m), et la verticale vraie suit le sol de la photo
        self.assertAlmostEqual(heights[0].result["value"], 2.0, delta=0.02)
        self.assertAlmostEqual(self.s.height_cursor()["top"], 2.0, delta=0.02)
        self.s.set_top_height(3.5)
        self.assertEqual(self.s._heights(), heights)  # même mesure, déplacée
        self.assertAlmostEqual(heights[0].result["value"], 3.5, delta=0.02)
        self.assertAlmostEqual(self.s.height_cursor()["top"], 3.5, delta=0.02)
        self.s.set_top_height(50.0)  # borné à la longueur de la droite
        self.assertAlmostEqual(heights[0].result["value"], session.VERTICAL_LENGTH, delta=0.2)

    def test_set_foot_height_lowers_foot_of_made_height(self):
        self.reference()
        self.s.set_top_height(2.0)
        heights = self.s._heights()
        self.s.set_foot_height(-0.30)  # pied descendu : le sommet garde sa place, la hauteur grandit
        self.assertEqual(self.s._heights(), heights)  # même mesure, pied visé à nouveau
        self.assertAlmostEqual(heights[0].result["value"], 2.30, delta=0.03)  # 2 cm de la pose + 1 cm de visée
        self.assertAlmostEqual(self.s.height_cursor()["top"], 2.30, delta=0.03)
        self.assertIn("Pied recalé de 30 cm", self.s.message)
        self.s.set_foot_height(-50.0)  # borné à FOOT_RANGE, relatif au pied déjà recalé : 2,3 + 2 = 4,3 m
        self.assertAlmostEqual(heights[0].result["value"], 4.3, delta=0.1)

    def test_set_foot_height_without_height_moves_reference_foot(self):
        self.reference()
        self.s.set_foot_height(0.20)
        self.assertEqual(self.s._heights(), [])
        self.s.set_top_height(1.0)  # 1 m au-dessus du NOUVEAU pied (h = 0 de la droite suit le pied recalé)
        heights = self.s._heights()
        self.assertEqual(len(heights), 1)
        self.assertAlmostEqual(heights[0].result["value"], 1.0, delta=0.03)
        self.assertAlmostEqual(self.s.height_cursor()["top"], 1.0, delta=0.03)

    def test_click_does_not_set_top(self):
        self.reference()
        text = self.s.click(*direction(6.0, self.TOP))
        self.assertEqual(text, session.CURSOR_TEXT)
        self.assertEqual(self.s._heights(), [])
        self.assertIsNone(self.s.tool.current)

    def test_locked_on_other_photo_is_not_editable(self):
        self.reference()
        self.s.set_top_height(2.0)
        self.s.set_picture(self.p1)  # le sommet est posé sur p2 : ici, rien à régler
        c = self.s.height_cursor()
        self.assertEqual((c["top"], c["editable"]), (None, False))
        self.s.set_top_height(1.0)
        self.assertEqual(len(self.s._heights()), 1)
        self.assertTrue(self.s.message.startswith("Hauteur mesurée depuis le point A"), self.s.message)
        self.s.new_measure()  # autre hauteur : le curseur redevient libre
        self.assertTrue(self.s.height_cursor()["editable"])
        self.s.set_top_height(1.0)
        self.assertEqual(len(self.s._heights()), 2)

    def test_new_measure_keeps_previous_top_as_fixed_cursor(self):
        """« Nouvelle mesure depuis A » : le sommet déjà fait reste sur la droite (others), un nouveau curseur est libre."""
        self.reference()
        self.s.set_top_height(2.0)
        self.assertEqual(self.s.height_cursor()["others"], [])
        self.s.new_measure()
        c = self.s.height_cursor()
        self.assertIsNone(c["top"])
        self.assertTrue(c["editable"])
        self.assertEqual(len(c["others"]), 1)
        self.assertAlmostEqual(c["others"][0], 2.0, delta=0.02)
        self.s.set_top_height(3.0)
        c = self.s.height_cursor()
        self.assertEqual(len(self.s._heights()), 2)
        self.assertAlmostEqual(c["top"], 3.0, delta=0.02)
        self.assertAlmostEqual(c["others"][0], 2.0, delta=0.02)

    def test_end_name_provisional_until_validated(self):
        """Le nom du sommet (« B ») est provisoire (pastille grise) tant que la hauteur n'est pas validée, puis définitif."""
        self.reference()
        self.s.set_top_height(2.0)
        m = self.s._heights()[0]
        self.assertEqual(self.s._end_name(m)["provisional"], True)
        m.validated = True
        self.assertEqual(self.s._end_name(m)["provisional"], False)

    def test_fixed_cursor_stays_in_place_after_foot_recalibration(self):
        """Le pied recalé après « Nouvelle mesure depuis A » : le sommet déjà fait garde sa place dans l'image, donc sa hauteur
        au-dessus du NOUVEAU pied grandit (l'ancienne valeur, comptée depuis l'ancien pied, le décalait de 30 cm)."""
        self.reference()
        self.s.set_top_height(2.0)
        old = self.s.height_cursor()
        self.s.new_measure()
        self.s.set_foot_height(-0.30)  # pied descendu de 30 cm : sans hauteur en cours, c'est le pied du point de référence
        c = self.s.height_cursor()
        self.assertEqual(len(c["others"]), 1)
        # tolérance 3 cm : 2 cm de pose du sommet par le curseur + 1 cm de visée (comme test_set_foot_height_lowers_foot_of_made_height)
        self.assertAlmostEqual(c["others"][0], 2.30, delta=0.03)
        # même direction dans l'image qu'avant le recalage : le point à h = 2,30 de la droite recalée est celui à h = 2,00 de l'ancienne
        i_old, i_new = round((2.0 - old["start"]) / 0.1), round((2.30 - c["start"]) / 0.1)
        self.assertAlmostEqual(c["points"][i_new]["pitch"], old["points"][i_old]["pitch"], delta=math.radians(0.1))


class UndoLastPoint(Base):
    """« Effacer » sans rien en cours : le dernier point posé (sommet, A, point gardé)."""

    def test_height_then_reference(self):
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        self.s.click(*direction(6.0, (5.0, 3.0, 4.0)))
        self.assertEqual(len(self.s._heights()), 1)
        self.assertIn("Sommet effacé", self.s.clear())
        self.assertEqual(self.s._heights(), [])
        self.assertTrue(self.s.click(*direction(6.0, (5.0, 3.0, 3.0))).startswith("Hauteur : 3,00 m"))  # sommet recliqué
        self.s.clear()
        self.assertIn("Point de référence A effacé", self.s.clear())  # plus de mesure : A
        self.assertIsNone(self.s.ref_point)
        self.assertEqual(self.s.points, [])
        self.assertTrue(self.s._aiming())
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        self.assertEqual(self.s.ref_point["name"], "A")  # lettre réutilisée

    def test_kept_points(self):
        self.s.set_mode("tri")
        for target in ((5.0, 3.0, 0.0), (5.0, 8.0, 0.0)):
            self.aim(self.p1, 0.0, target)
            self.aim(self.p2, 6.0, target)
            self.s.keep_point()
        self.assertEqual(len(self.s.points), 2)
        self.assertIn("Point B effacé", self.s.clear())
        self.assertEqual(len(self.s.points), 1)
        self.aim(self.p1, 0.0, (5.0, 3.0, 0.0))
        self.s.clear()  # visée en cours : seulement elle
        self.assertEqual(len(self.s.points), 1)


class NameSide(unittest.TestCase):
    """Nom d'une croix posée sur le trait d'une autre mesure : à côté du trait."""

    def test_beside_line(self):
        beside = module("core.session")._beside_line
        r = math.radians
        vertical = ({"yaw": 0.0, "pitch": 0.0}, {"yaw": 0.0, "pitch": r(20)})
        horizontal = ({"yaw": 0.0, "pitch": 0.0}, {"yaw": r(20), "pitch": 0.0})
        self.assertEqual(beside({"yaw": 0.0, "pitch": r(10)}, [vertical]), "right")
        self.assertEqual(beside({"yaw": r(10), "pitch": 0.0}, [horizontal]), "below")
        self.assertIsNone(beside({"yaw": 0.0, "pitch": r(20)}, [vertical]))  # bout du trait
        self.assertIsNone(beside({"yaw": r(3), "pitch": r(10)}, [vertical]))  # à côté


class Guided(Base):
    """Visées guidées : photo de référence, voisines proposées, retour après validation."""

    def test_height(self):
        before, ref, after = linked(("avant", -6.0), ("ref", 0.0), ("apres", 6.0))
        foot = (5.0, 0.0, 0.0)
        self.s.set_mode("height")
        self.assertIsNone(self.s.state()["guide"])
        self.aim(ref, 0.0, foot)
        guide = self.s.state()["guide"]
        self.assertEqual(guide["reference"], "ref")
        self.assertEqual([c["id"] for c in guide["choices"]], ["avant", "apres"])
        self.assertEqual([c["label"] for c in guide["choices"]], ["Photo précédente", "Photo suivante"])
        self.aim(after, 6.0, foot)
        self.assertEqual([c["id"] for c in self.s.state()["guide"]["choices"]], ["avant"])  # de l'autre côté
        # Nommée par rapport à la photo affichée (la suivante de la référence) : 2 photos en arrière
        self.assertEqual(self.s.state()["guide"]["choices"][0]["label"], "3e visée : 2 photos en arrière")
        self.s.set_picture(ref)  # revenu sur la référence : c'est la précédente
        self.assertEqual(self.s.state()["guide"]["choices"][0]["label"], "3e visée : photo précédente")
        self.s.set_picture(photo("ailleurs", 30.0))  # photo hors de la séquence proche
        self.assertEqual(self.s.state()["guide"]["choices"][0]["label"], "3e visée : de l'autre côté de la référence")
        self.s.set_picture(after)
        self.aim(before, -6.0, foot)
        self.assertEqual(self.s.state()["guide"]["choices"], [])
        self.s.keep_point()  # validé depuis la dernière photo visée
        self.assertEqual(self.s.take_goto(), "ref")  # retour sur la photo de référence
        self.assertIsNone(self.s.take_frame())
        self.s.set_picture(ref)
        frame = self.s.take_frame()  # vue cadrée sur A
        self.assertEqual(len(frame), 1)
        self.assertAlmostEqual(frame[0][0], direction(0.0, foot)[0], places=6)
        self.assertIsNone(self.s.take_goto())  # une seule fois
        self.assertIsNone(self.s.state()["guide"])

class Height(Base):
    def test_far_reference_top_not_refused(self):
        # Point de référence triangulé à plus de 60 m (portée du sol) : le pied est le point
        # triangulé, la hauteur n'en dépend pas ; le sommet n'est pas refusé
        far = linked(("f1", 0.0), ("f2", 60.0))
        foot, top = (60.0, 90.0, 0.0), (60.0, 90.0, 4.0)
        self.s.set_mode("height")
        self.aim(far[0], 0.0, foot)
        self.aim(far[1], 60.0, foot)
        self.s.keep_point()
        self.assertGreater(math.hypot(60.0, 30.0), 60.0)
        text = self.s.click(*direction(60.0, top))
        self.assertTrue(text.startswith("Hauteur : "), text)
        self.assertAlmostEqual(self.s._heights()[0].result["value"], 4.0, delta=0.3)

    def test_refused_top_gives_step_message(self):
        # Sommet cliqué derrière la photo : refusé ; take_refusal donne la raison et la consigne
        # de l'étape du sommet (pas celle du pied), une seule fois
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        yaw, pitch = direction(6.0, (5.0, 3.0, 4.0))
        self.assertEqual(self.s.take_refusal(), "")
        self.s.click(yaw + math.pi, 0.3)
        text = self.s.take_refusal()
        self.assertIn("sommet", text)
        self.assertNotIn("au pied de l'objet", text)
        self.assertEqual(self.s.take_refusal(), "")
        text = self.s.click(yaw, pitch)  # clic valable : plus de refus
        self.assertTrue(text.startswith("Hauteur : 4,00 m"), text)
        self.assertEqual(self.s.take_refusal(), "")

    def test_reference_then_top(self):
        foot, top = (5.0, 3.0, 0.0), (5.0, 3.0, 4.0)
        self.s.set_mode("height")
        self.assertTrue(self.s._aiming())
        self.aim(self.p1, 0.0, foot)
        text = self.aim(self.p2, 6.0, foot)
        self.assertIn("2 visées", text)
        self.assertIn("Valider le point triangulé", text)
        self.assertIn("Point de référence A validé", self.s.keep_point())
        self.assertFalse(self.s._aiming())
        names = lambda: [(m["label"], len(m["points"])) for m in self.s.viewer_marks() if m["name"]]
        self.assertEqual(names(), [("A", 1)])  # nom du point de référence à côté de sa croix
        # Seul le sommet se clique : le pied est la visée faite depuis cette photo
        text = self.s.click(*direction(6.0, top))
        self.assertTrue(text.startswith("Hauteur : 4,00 m"), text)
        self.assertIn("calée sur le point triangulé A", text)
        # A toujours au pied, une fois la hauteur faite ; sommet nommé B (provisoire) dans
        # l'étiquette de la hauteur
        self.assertEqual(names(), [("A", 1)])
        self.assertEqual([m["side"] for m in self.s.viewer_marks() if m["name"]], ["below"])  # sous le pied
        self.assertEqual([(m["end"], m["names"]) for m in self.s.viewer_marks() if m["end"]],
                         [({"name": "B", "provisional": True}, ["A", "B"])])
        # Hauteur faite : un autre clic ne mesure pas, seules ses croix s'ajustent
        self.assertEqual(self.s.state()["new_measure"], "A")
        text = self.s.click(*direction(6.0, (5.0, 3.0, 2.0)))
        self.assertTrue(text.startswith("Hauteur mesurée depuis le point A"), text)
        self.assertEqual(len(self.s._heights()), 1)
        # « Nouvelle mesure depuis A » : le même point sert à une autre hauteur, depuis l'autre photo
        self.s.new_measure()
        self.assertIsNone(self.s.state()["new_measure"])
        self.s.set_picture(self.p1)
        text = self.s.click(*direction(0.0, (5.0, 3.0, 2.5)))
        self.assertTrue(text.startswith("Hauteur : 2,50 m"), text)
        self.assertEqual(len(self.s._heights()), 2)
        self.assertEqual([m["end"]["name"] for m in self.s.viewer_marks() if m["end"]], ["B", "C"])

    def test_new_measure_keeps_corrected_foot(self):
        # Pied de la hauteur relevé à la main (↑ ×3) : « Nouvelle mesure depuis A » repart du pied
        # corrigé, sans seconde croix au pied
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        self.s.click(*direction(6.0, (5.0, 3.0, 4.0)))
        first = self.s._heights()[0]
        self.s.click(*direction(6.0, foot))  # clic sur la croix du pied : sélectionné
        self.assertEqual(self.s.tool.selected, (first, 0))
        for _ in range(3):
            self.s.nudge_point("up")
        self.s.finish_point()
        self.assertTrue(self.s.message.startswith("Hauteur : 3,97 m"), self.s.message)
        self.s.new_measure()
        self.s.click(*direction(6.0, (5.0, 3.0, 2.0)))
        second = self.s._heights()[1]
        self.assertTrue(second.result["value"] > 1.96 and second.result["value"] < 1.98, second.result["value"])
        foot1, foot2 = first.viewer_marks()["points"][0], second.viewer_marks()["points"][0]
        self.assertAlmostEqual(foot1["yaw"], foot2["yaw"], places=6)  # une seule croix au pied
        self.assertAlmostEqual(foot1["pitch"], foot2["pitch"], places=6)

    def test_select_and_lift(self):
        foot, top = (5.0, 3.0, 0.0), (5.0, 3.0, 4.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        self.s.click(*direction(6.0, top))
        # Clic sur la croix du sommet : sélectionné ; ↑ ↑ : 2 cm ; Entrée : terminé
        self.s.click(*direction(6.0, top))
        self.assertTrue(self.s.state()["point_sel"])
        self.s.nudge_point("up")
        self.s.nudge_point("up")
        text = self.s.finish_point()
        self.assertTrue(text.startswith("Hauteur : 4,02 m"), text)
        self.assertFalse(self.s.state()["point_sel"])


    def test_vertical_follows_tilt(self):
        # Photo p2 penchée de 4°, inclinaison calée : la droite du curseur passe par la croix du
        # pied et suit un vrai objet vertical vu par la caméra penchée, pas le bord de l'image
        calibration = module("core.calibration")
        up = calibration.vector(60.0, 86.0)  # verticale vraie dans le repère de la caméra penchée

        def seen(target):
            yaw, elev = direction(6.0, target)
            return calibration.untilt(up, math.degrees(yaw), math.degrees(elev), inverse=True)

        def tilted(target):
            yaw, elev = seen(target)
            return math.radians((yaw + 180) % 360 - 180), math.radians(elev)

        self.s.calibration.set_auto("p2", {"sequence": "s", "heading": 0.0, "lidar": None,  # inclinaison de ses verticales
                                           "verticals": {"up": list(up), "count": 6, "sigma": 0.2}})
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.s.set_picture(self.p2)
        self.s.click(*tilted(foot))
        self.s.keep_point()
        self.no_cursor.stop()
        cursor = self.s.height_cursor()
        line = [[p["yaw"], p["pitch"]] for p in cursor["points"]][round(-cursor["start"] / session.CURSOR_STEP):]  # de h = 0
        self.assertAlmostEqual(line[0][0], tilted(foot)[0], places=6)  # depuis la croix du pied
        self.assertAlmostEqual(line[0][1], tilted(foot)[1], places=6)
        for z in (1.0, 2.5, 4.0):  # points du vrai objet vertical : sur la ligne tracée
            yaw, pitch = tilted((5.0, 3.0, z))
            k = min(range(len(line) - 1), key=lambda i: abs(line[i][1] - pitch))
            (y0, p0), (y1, p1) = line[k], line[k + 1]
            t = (pitch - p0) / (p1 - p0)
            self.assertAlmostEqual(y0 + t * (y1 - y0), yaw, delta=math.radians(0.05))
        self.assertGreater(abs(line[-1][0] - line[0][0]), math.radians(0.5))  # penchée dans l'image

    def assert_foot_on_ray(self, height, ref):
        """Pied de la hauteur sur la visée du pied de sa photo, à la profondeur du point ref."""
        triangulation = module("core.triangulation")
        c = height.clicks[0]
        foot = height.overrides[0][:2]
        self.assertEqual((height.reference["lon"], height.reference["lat"]), foot)
        a = math.radians(c["yaw"])
        fx, fy = triangulation._local(*foot, c["lon"], c["lat"])
        rx, ry = triangulation._local(ref["lon"], ref["lat"], c["lon"], c["lat"])
        self.assertLess(abs(fx * math.cos(a) - fy * math.sin(a)), 1e-6)  # sur la visée
        self.assertAlmostEqual(fx * math.sin(a) + fy * math.cos(a), rx * math.sin(a) + ry * math.cos(a), places=6)

    def test_three_sightings_foot_where_aimed(self):
        # Trois visées : le point triangulé est un compromis ; le pied de la hauteur reste là où il
        # a été visé sur la photo de la mesure (cas de la rambarde de Commarin)
        p3 = photo("p3", 12.0)
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.set_picture(p3)
        yaw, pitch = direction(12.0, foot)
        text = self.s.click(yaw + math.radians(2.0), pitch)  # troisième visée un peu à côté
        self.assertIn("écart des visées", text)
        self.s.set_picture(self.p1)
        self.s.keep_point()
        self.s.click(*direction(0.0, (5.0, 3.0, 2.0)))
        height = self.s._heights()[0]
        self.assert_foot_on_ray(height, self.s.ref_point)
        mark = next(m for m in self.s.viewer_marks() if m["label"].startswith("↕"))
        self.assertAlmostEqual(mark["points"][0][0], direction(0.0, foot)[0], places=6)  # croix du pied : la visée

    def test_sighting_on_another_object(self):
        # Troisième visée sur un autre objet (poteau voisin à 2,5 m), photos RTK (±0,1 m) :
        # avertissement ; avec une précision GPS inconnue (3 m supposés), l'écart reste normal
        def rtk(item):
            item["properties"]["quality:horizontal_accuracy"] = 0.1
            return item
        p1, p2, p3 = rtk(photo("p1", 0.0)), rtk(photo("p2", 6.0)), rtk(photo("p3", 12.0))
        self.s.set_mode("height")
        self.aim(p1, 0.0, (5.0, 3.0, 0.0))
        self.aim(p2, 6.0, (5.0, 3.0, 0.0))
        self.s.set_picture(p3)
        text = self.s.click(*direction(12.0, (5.0, 5.5, 0.0)))
        self.assertIn("vise peut-être un autre objet", text)
        self.s.clear_all()
        self.aim(self.p1, 0.0, (5.0, 3.0, 0.0))
        self.aim(self.p2, 6.0, (5.0, 3.0, 0.0))
        self.s.set_picture(photo("p3", 12.0))
        self.assertNotIn("autre objet", self.s.click(*direction(12.0, (5.0, 5.5, 0.0))))

    def tilt(self, pic, toward):
        """Inclinaison automatique de pic arrivée (3° vers toward)."""
        calibration = module("core.calibration")
        self.s.calibration.set_auto(pic, {"sequence": "s1", "heading": 0.0, "lidar": None,
                                          "verticals": {"up": list(calibration.vector(toward, 87.0)),
                                                        "count": 6, "sigma": 0.2}})
        self.s._on_tilt(pic, None)

    def reference_and_height(self):
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, (5.0, 3.0, 0.0))
        self.aim(self.p2, 6.0, (5.0, 3.0, 0.0))
        self.s.keep_point()

    def test_reference_follows_auto_tilt(self):
        # Inclinaison automatique de p2 arrivée après la validation de A, puis après une hauteur
        # appuyée sur A : A reste verrouillé jusqu'à recompute_reference(), qui le retriangule et
        # recale la hauteur sur lui
        self.reference_and_height()
        ref = self.s.ref_point
        start = (ref["lon"], ref["lat"])
        self.tilt("p2", 90.0)
        self.assertEqual((ref["lon"], ref["lat"]), start)  # verrouillé dès la validation
        self.assertIsNotNone(self.s.state()["recompute_ref"])
        self.s.recompute_reference()
        moved = (ref["lon"], ref["lat"])
        self.assertGreater(distance(start, moved), 0.01)
        self.assertEqual(self.s.points[0][:2], moved)  # point gardé (export) aussi
        self.assertIsNone(self.s.state()["recompute_ref"])
        self.s.click(*direction(6.0, (5.0, 3.0, 4.0)))  # hauteur appuyée sur A
        height = self.s._heights()[0]
        self.tilt("p2", 270.0)
        self.assertEqual((ref["lon"], ref["lat"]), moved)  # reste verrouillé tant qu'on ne recalcule pas
        self.s.recompute_reference()
        self.assertGreater(distance(moved, (ref["lon"], ref["lat"])), 0.01)
        self.assert_foot_on_ray(height, ref)  # pied recalé sur le nouveau A
        clicks = [c for c in height.clicks if c["pic"] == "p2"]
        self.assertTrue(clicks)
        for c in clicks:  # clics recorrigés de l'inclinaison
            self.assertNotAlmostEqual(c["elev"], c["raw"][1], places=3)

    def test_reference_moved_by_hand_stays(self):
        self.reference_and_height()
        ref = self.s.ref_point
        ref["moved"] = True  # recalé à la main
        start = (ref["lon"], ref["lat"])
        self.tilt("p2", 90.0)
        self.assertEqual((ref["lon"], ref["lat"]), start)

    def test_manual_calibration_after_measure(self):
        # Inclinaison calée à la main après la hauteur : clics et A recalculés, comme pour
        # l'inclinaison automatique (comme App.merge_calibration pour un calage importé)
        self.reference_and_height()
        self.s.click(*direction(6.0, (5.0, 3.0, 4.0)))
        height, ref = self.s._heights()[0], self.s.ref_point
        start, value = (ref["lon"], ref["lat"]), height.result["value"]
        calibration = module("core.calibration")
        up = calibration.vector(45.0, 86.0)
        self.s.calibration.set_auto("p2", {"sequence": "s", "heading": 0.0, "lidar": None,  # photo penchée, calée par ses verticales
                                           "verticals": {"up": list(up), "count": 6, "sigma": 0.2}})
        self.s._calibration_changed()
        self.assertEqual((ref["lon"], ref["lat"]), start)  # verrouillé tant qu'on ne demande pas le recalcul
        self.assertIsNotNone(self.s.state()["recompute_ref"])
        self.s.recompute_reference()
        self.assertGreater(distance(start, (ref["lon"], ref["lat"])), 0.01)
        self.assertNotAlmostEqual(height.result["value"], value, places=3)

    def test_precision_after_sightings(self):
        # Vérification RTK arrivée après les visées : elles prennent l'altitude des caméras et
        # le sol LiDAR, le point passe en 3D
        from unittest import mock
        tools = module("core.tools")
        self.s.set_mode("height")
        foot = (3.0, 20.0, 0.0)  # loin devant : visées presque alignées (3,6°), calcul 3D utile
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.assertEqual(self.s.triangulator.result["method"], "plan")
        res = {"precise": True, "accuracy": 0.1, "lidar": True, "height": CAMERA, "reason": "", "count": 9,
               "spread": 0.02, "transient": False}
        self.s.precision._results["s1"] = res
        with mock.patch.object(tools.host, "ngf_altitude", lambda lon, lat, h: 300.0 + CAMERA):
            self.s._on_precision("p2", res, None)
        r = self.s.triangulator.result
        self.assertEqual(r["method"], "3d")
        self.assertAlmostEqual(r["z"], 300.0, places=2)
        self.assertLess(distance((r["lon"], r["lat"]), point(3.0, 20.0)), 0.01)
        self.assertEqual(self.s.triangulator.sightings[0]["accuracy"], 0.1)

    def test_lidar_ground_arrives_late(self):
        # Photos RTK : la réponse du LiDAR au point arrive après la validation de A et après la
        # hauteur ; A est recalculé avec elle et la hauteur recalée sur lui
        from unittest import mock
        tools = module("core.tools")
        pending = []
        res = {"precise": True, "accuracy": 0.1, "lidar": True, "height": CAMERA, "reason": "", "count": 9,
               "spread": 0.02, "transient": False}
        self.s.precision._results["s1"] = res
        foot = (3.0, 20.0, 0.0)  # loin devant : visées presque alignées, calcul 3D
        with mock.patch.object(tools.host, "ngf_altitude", lambda lon, lat, h: 300.0 + CAMERA), \
                mock.patch.object(session.host, "fetch_json", lambda url, cb, **kw: pending.append(cb)):
            self.s.set_mode("height")
            self.aim(self.p1, 0.0, foot)
            self.aim(self.p2, 6.0, foot)
            self.assertEqual(self.s.triangulator.result["ground_source"], "photos")
            self.s.keep_point()
            ref = self.s.ref_point
            self.s.click(*direction(6.0, (3.0, 20.0, 4.0)))
            height = self.s._heights()[0]
            before = (ref["lon"], ref["lat"])
            self.assertTrue(pending)
            for cb in pending:  # le sol LiDAR au point : 20 cm plus haut que celui des photos
                cb({"elevations": [{"z": 300.2}]}, None)
            self.assertIsNotNone(ref["ground_z"])
            self.assertAlmostEqual(ref["ground_z"][2], 300.2)
            self.assertEqual((ref["lon"], ref["lat"]), before)
            self.assertIsNotNone(self.s.state()["recompute_ref"])
            self.s.recompute_reference()
        self.assertGreater(distance(before, (ref["lon"], ref["lat"])), 0.05)
        self.assert_foot_on_ray(height, ref)

    def ground_by_resource(self, lidar, rge, order):
        """Visées d'un pied loin devant (3D) sur photos RTK ; sol au point : lidar, rge (altitudes,
        None hors couverture) ; réponses du réseau dans l'ordre order (« fifo », « lifo »)."""
        from unittest import mock
        from urllib.parse import parse_qs, urlsplit
        tools, precision = module("core.tools"), module("core.precision")
        pending = []

        def fetch(url, cb, **kw):
            q = parse_qs(urlsplit(url).query)
            z = lidar if q.get("resource", [""])[0] == precision.LIDAR_RESOURCE else rge
            pending.append(lambda: cb({"elevations": [z if z is not None else -99999] * len(q["lat"][0].split("|"))}
                                      if "lat" in q else {"features": []}, None))
        res = {"precise": True, "accuracy": 0.1, "lidar": True, "height": CAMERA, "reason": "", "count": 9,
               "spread": 0.02, "transient": False}
        self.s.precision._results["s1"] = res
        foot = (3.0, 20.0, 0.0)
        with mock.patch.object(tools.host, "ngf_altitude", lambda lon, lat, h: 300.0 + CAMERA), \
                mock.patch.object(session.host, "fetch_json", fetch):
            self.s.set_mode("height")
            self.aim(self.p1, 0.0, foot)
            self.aim(self.p2, 6.0, foot)
            self.s.keep_point()
            for _ in range(50):
                if not pending:
                    break
                pending.pop(0 if order == "fifo" else -1)()
                if self.s.ref_point and self.s.ref_point.get("recompute_shift") is not None:
                    self.s.recompute_reference()
        return self.s.ref_point

    def test_ground_converges(self):
        # Sol LiDAR 30 cm sous celui des photos : le point recule de plus de GROUND_REUSE m, l'altitude
        # relue à sa nouvelle position le garde là, quel que soit l'ordre des réponses
        tools = module("core.tools")
        far = []
        for order in ("fifo", "lifo"):
            self.setUp()
            ref = self.ground_by_resource(299.7, None, order)
            far.append((ref["lon"], ref["lat"]))
            self.assertGreater(distance(far[-1], point(3.0, 20.0)), tools.GROUND_REUSE, order)
            self.assertLess(distance((ref["ground_z"][0], ref["ground_z"][1]), far[-1]), tools.GROUND_REUSE, order)
        self.assertLess(distance(*far), 0.05)

    def test_rge_alti_without_lidar(self):
        # LiDAR HD pas publié au point : RGE ALTI, moins sûr, dit dans le texte du point
        tri = module("core.triangulation")
        ref = self.ground_by_resource(None, 299.7, "fifo")
        self.assertEqual(ref["ground_z"][3:], (tri.RGE_ALTI_ERROR, "RGE ALTI"))
        self.assertGreater(distance((ref["lon"], ref["lat"]), point(3.0, 20.0)), 0.5)
        r = module("core.tools").solve_on_ground(ref["sightings"], True, ref["ground_z"])
        self.assertEqual(r["ground_name"], "RGE ALTI")

    def test_bridge_ignores_rge_alti(self):
        self.s.set_bridge(True)
        ref = self.ground_by_resource(None, 294.0, "fifo")
        self.assertIsNone(ref.get("ground_z"))
        self.assertLess(distance((ref["lon"], ref["lat"]), point(3.0, 20.0)), 0.01)

    def test_bridge_ignores_lidar(self):
        # Sur un pont, le MNT LiDAR donne la voie franchie, 6 m sous le tablier : A reste sur le
        # sol tiré des photos, sans relire le LiDAR ; l'altitude lue est gardée pour quand on décoche
        from unittest import mock
        tools = module("core.tools")
        pending = []
        res = {"precise": True, "accuracy": 0.1, "lidar": True, "height": CAMERA, "reason": "", "count": 9,
               "spread": 0.02, "transient": False}
        self.s.precision._results["s1"] = res
        foot = (3.0, 20.0, 0.0)
        with mock.patch.object(tools.host, "ngf_altitude", lambda lon, lat, h: 300.0 + CAMERA), \
                mock.patch.object(session.host, "fetch_json", lambda url, cb, **kw: pending.append(cb)):
            self.s.set_mode("height")
            self.aim(self.p1, 0.0, foot)
            self.aim(self.p2, 6.0, foot)
            self.s.keep_point()
            ref = self.s.ref_point
            for cb in pending:
                cb({"elevations": [{"z": 294.0}]}, None)
            self.assertAlmostEqual(ref["ground_z"][2], 294.0)
            self.assertIsNotNone(self.s.state()["recompute_ref"])
            self.s.recompute_reference()
            far = (ref["lon"], ref["lat"])
            self.assertGreater(distance(far, point(3.0, 20.0)), 5.0)  # A rejeté loin derrière
            pending.clear()
            self.s.set_bridge(True)
            self.assertLess(distance((ref["lon"], ref["lat"]), point(3.0, 20.0)), 0.01)
            self.assertFalse(pending)  # pas de nouvelle lecture du LiDAR
            self.assertAlmostEqual(ref["ground_z"][2], 294.0)  # gardée
            self.s.set_bridge(False)
            self.assertTrue(self.s.triangulator.lidar and self.s.calibration.lidar)
            self.assertEqual(self.s._lidar_z(ref), ref["ground_z"])

    def test_locked_reference_uncertainty_none_does_not_crash(self):
        """Point de référence verrouillé avec incertitude None : _recompute_reference ne lève pas TypeError."""
        tools = module("core.tools")
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, (5.0, 3.0, 0.0))
        self.aim(self.p2, 6.0, (5.0, 3.0, 0.0))
        self.s.keep_point()
        self.s.ref_point["locked"] = True
        self.s.ref_point["uncertainty"] = None
        r = {"lon": self.s.ref_point["lon"], "lat": self.s.ref_point["lat"], "uncertainty": None}
        with mock.patch.object(tools, "solve_on_ground", return_value=r):
            self.assertIsNone(self.s._recompute_reference(lambda p: True))
            self.assertIsNone(self.s.ref_point.get("recompute_shift"))
            r_diff = {**r, "uncertainty": 0.5}
        with mock.patch.object(tools, "solve_on_ground", return_value=r_diff):
            self.assertIsNone(self.s._recompute_reference(lambda p: True))
            self.assertEqual(self.s.ref_point.get("recompute_shift"), 0.0)

    def test_bridge_ignores_lidar_tilt(self):
        cal = self.s.calibration
        cal._models["s1"] = {"offset": (0.0, 0.0), "sigma": 0.3, "count": 9}
        cal.auto["p1"] = {"sequence": "s1", "heading": 0.0, "verticals": None, "lidar": [2.0, 0.0]}
        self.assertEqual(cal.tilt("p1")["source"], "lidar")
        self.s.set_bridge(True)
        self.assertIsNone(cal.tilt("p1"))
        self.s.set_bridge(False)
        self.assertEqual(cal.tilt("p1")["source"], "lidar")

    def test_reference_recaled_on_its_vertical(self):
        # Pied A recalé depuis la visionneuse avant la hauteur : il ne quitte pas sa verticale
        foot = (5.0, 3.0, 0.0)
        self.s.set_mode("height")
        self.aim(self.p1, 0.0, foot)
        self.aim(self.p2, 6.0, foot)
        self.s.keep_point()
        self.s.click(*direction(6.0, foot))  # clic sur la croix de A : sélectionné
        self.assertTrue(self.s.state()["point_sel"])
        self.assertTrue(any(p[2] for m in self.s.viewer_marks() for p in m["points"]))
        # Clic un peu à côté, 10 cm plus haut : seule l'élévation compte, le cap reste celui de A
        yaw, pitch = direction(6.0, (5.0, 3.0, 0.10))
        text = self.s.click(yaw + 0.01, pitch)
        self.assertIn("recalé de 10 cm sur sa verticale", text)
        self.s.click(*direction(6.0, (5.0, 3.0, 0.10)))
        self.assertTrue(self.s.state()["point_sel"])
        self.s.nudge_point("left")  # sans effet
        self.s.nudge_point("down")
        self.s.finish_point()
        self.assertFalse(self.s.state()["point_sel"])
        text = self.s.click(*direction(6.0, (5.0, 3.0, 4.0)))
        self.assertTrue(text.startswith("Hauteur : 3,91 m"), text)


class RtkAlert(Base):
    def test_once_per_sequence(self):
        self.s.set_picture(self.p1)
        self.s.quality = None
        self.assertIsNone(self.s.take_rtk_alert())  # vérification en cours
        self.s.quality = {"precise": False, "lidar": None, "transient": True}
        self.assertIsNone(self.s.take_rtk_alert())  # service en panne : pas de conclusion
        self.s.quality = {"precise": False, "lidar": True}  # conclusion : pas de RTK
        self.assertIn("Un GPS avec corrections RTK est requis", self.s.take_rtk_alert())
        self.assertIsNone(self.s.take_rtk_alert())  # déjà signalée
        self.s.set_picture(self.p2)  # même séquence
        self.s.quality = {"precise": False, "lidar": True}
        self.assertIsNone(self.s.take_rtk_alert())
        other = dict(self.p2, collection="s2")
        self.s.set_picture(other)
        self.s.quality = {"precise": True, "lidar": True}
        self.assertIsNone(self.s.take_rtk_alert())  # RTK vérifié
        self.s.quality = {"precise": False, "lidar": True}
        self.s.set_active(False)
        self.assertIsNone(self.s.take_rtk_alert())  # hors mesure : rien
        self.s.set_active(True)
        self.assertIsNotNone(self.s.take_rtk_alert())


class BridgeAlert(Base):
    def setUp(self):
        super().setUp()
        roads = module("core.roads")
        bridge = {"type": "Feature", "properties": {"cpx_numero": "D111", "position_par_rapport_au_sol": "1"},
                  "geometry": {"type": "LineString", "coordinates": [list(point(0.0, -20.0)), list(point(0.0, 30.0))]}}
        for p in (self.p1, self.p2):
            cell = roads._cell(*p["geometry"]["coordinates"])
            self.s.roads._sections[cell] = roads.parse_sections({"features": [bridge]})
        self.far = photo("p3", 100.0)  # 70 m après le pont
        self.near = photo("p4", 45.0)  # 15 m après : photo d'approche, qui vise encore le tablier
        for p in (self.far, self.near):
            cell = roads._cell(*p["geometry"]["coordinates"])
            self.s.roads._sections.setdefault(cell, roads.parse_sections({"features": [bridge]}))

    def test_once_per_bridge(self):
        self.s.set_picture(self.p1)
        alert = self.s.take_bridge_alert()
        self.assertTrue(alert["check"])
        self.assertIn("pont (D111)", alert["text"])
        self.assertIsNone(self.s.take_bridge_alert())  # déjà proposé
        self.s.set_picture(self.p2)  # même pont, 6 m plus loin
        self.assertIsNone(self.s.take_bridge_alert())

    def test_photo_marked_on_opening(self):
        """Photo sur un pont : marquée dès son ouverture, hors mesure (LiDAR écarté) ; démarquée au-delà du pont."""
        self.s.set_active(False)
        self.s.set_picture(self.p1)
        self.assertIn(self.p1["id"], self.s.calibration.bridge_pics)
        self.s.set_picture(self.far)
        self.assertNotIn(self.far["id"], self.s.calibration.bridge_pics)
        self.assertFalse(self.s.bridge)  # la case « Sur un pont » n'est pas cochée pour autant

    def test_neighbour_marked_without_display(self):
        """mark_bridge marque une photo voisine (vue du dessus) sans l'afficher ; marque inchangée, None, pendant la lecture."""
        self.s.set_active(False)
        self.assertTrue(self.s.mark_bridge(self.p2))
        self.assertIn(self.p2["id"], self.s.calibration.bridge_pics)
        self.assertFalse(self.s.mark_bridge(self.far))
        self.assertNotIn(self.far["id"], self.s.calibration.bridge_pics)
        self.s.roads._sections.clear()
        with mock.patch.object(self.s.roads, "bridge", return_value=module("core.roads").PENDING):
            self.assertIsNone(self.s.mark_bridge(self.far))
        self.assertIn(self.far["id"], self.s._bridge_waiting_items)  # refait à l'arrivée des tronçons

    def test_not_when_checked_or_inactive(self):
        self.s.set_picture(self.p1)
        self.s.set_active(False)
        self.assertIsNone(self.s.take_bridge_alert())  # hors mesure
        self.s.set_active(True)
        self.s.set_bridge(True)
        self.assertIsNone(self.s.take_bridge_alert())  # déjà coché
        self.s.set_bridge(False)
        self.assertIsNotNone(self.s.take_bridge_alert())

    def test_leaving_bridge(self):
        self.s.set_picture(self.p1)
        self.s.take_bridge_alert()
        self.s.set_bridge(True)  # « Oui »
        self.assertIsNone(self.s.take_bridge_alert())  # encore sur le pont
        self.s.set_picture(self.near)
        self.assertIsNone(self.s.take_bridge_alert())  # trop près du pont
        self.s.set_picture(self.far)
        alert = self.s.take_bridge_alert()
        self.assertFalse(alert["check"])
        self.assertIn("n'est plus sur un pont", alert["text"])
        self.assertIsNone(self.s.take_bridge_alert())  # une fois par sortie
        self.s.leave_bridge()  # « Oui »
        self.assertFalse(self.s.bridge)
        self.s.set_picture(self.p1)  # retour sur le même pont : proposé de nouveau
        self.assertTrue(self.s.take_bridge_alert()["check"])

    def test_leaving_refused(self):
        self.s.set_bridge(True)
        self.s.set_picture(self.far)
        self.assertFalse(self.s.take_bridge_alert()["check"])  # « Non » : la case reste cochée
        self.s.set_picture(self.p1)
        self.s.set_picture(self.far)
        self.assertIsNone(self.s.take_bridge_alert())  # pas de nouvelle proposition
        self.s.set_bridge(False)
        self.s.set_bridge(True)  # cochée de nouveau : une nouvelle sortie sera proposée
        self.assertFalse(self.s.take_bridge_alert()["check"])

    def test_not_on_ground(self):
        for cell in self.s.roads._sections:
            self.s.roads._sections[cell] = []  # aucun tronçon en pont
        self.s.set_picture(self.p1)
        self.assertIsNone(self.s.take_bridge_alert())


class KeptPoints(Base):
    """Points gardés du mode « tri » du cœur (relevé d'objets) : nommés, sans distance entre eux."""

    def test_points_without_distance(self):
        a, b = (5.0, 3.0, 0.0), (5.0, 7.0, 0.0)
        self.s.set_mode("tri")
        for target in (a, b):
            self.aim(self.p1, 0.0, target)
            self.aim(self.p2, 6.0, target)
            text = self.s.keep_point()
        self.assertIn("Point B gardé", text)
        self.assertNotIn("Distance", text)
        self.assertEqual(sorted(m["label"] for m in self.s.viewer_marks() if m["name"]), ["A", "B"])
        self.assertEqual([r["kind"] for r in self.s.results()], ["point", "point"])

    def test_one_sighting_per_photo(self):
        self.s.set_mode("tri")
        self.aim(self.p1, 0.0, (5.0, 3.0, 0.0))
        text = self.aim(self.p1, 0.0, (5.0, 3.0, 2.0))
        self.assertIn("Visée de cette photo remplacée", text)
        self.assertEqual(len(self.s.triangulator.sightings), 1)


if __name__ == "__main__":
    unittest.main()


class CameraOf(Base):
    """Hauteur de caméra d'une photo (Session.camera_of) : calée, monture du véhicule, écart RTK − sol, puis le réglage (#59)."""

    def test_ordre(self):
        s, item = self.s, {"collection": "s1"}
        measured = {"precise": True, "count": 0, "lidar": True, "height": 2.4, "spread": 0.02}
        self.assertEqual(s.camera_of(item, measured), (2.4, "altitude GPS", 0.02))  # sans monture ni calée : l'écart RTK − sol
        self.assertEqual(s.camera_of(item, measured, sequence_only=True)[1], None)  # photo seule : pas sur la séquence
        self.assertEqual(s.camera_of(item, {"precise": True, "lidar": False, "height": 2.4})[:2], (CAMERA, None))
        s._mount_height = lambda it: (2.07, 0.04)  # véhicule connu (la page : monture du CD21 d'après la date)
        self.assertEqual(s.camera_of(item, None), (2.07, "monture", 0.04))
        self.assertEqual(s.camera_of(item, None, mount=False)[:2], (CAMERA, None))
        s.calibration.camera = lambda seq: {"height": 1.95, "sigma": 0.1} if seq == "s1" else None
        self.assertEqual(s.camera_of(item, None), (1.95, "calée", 0.1))  # calée : avant la monture
        self.assertEqual(s.camera_of(item, measured)[1], "calée")  # calée : avant l'écart RTK − sol
        s.calibration.camera = lambda seq: None
        self.assertEqual(s.camera_of(item, measured), (2.07, "monture", 0.04))  # monture : avant l'écart RTK − sol (borne, #59)
        self.assertEqual(s.camera_of(item, measured, mount=False)[:2], (2.4, "altitude GPS"))  # sans monture : l'écart RTK − sol

    def test_clic_de_sa_photo(self):
        """Les mesures dépendantes de H prennent la hauteur de la photo de chaque clic (monture, écart RTK − sol, calée), pas le
        réglage seul (#59, étape 2) : p1 de monture 2,07 m, p2 sans monture ; texte, source et incertitude suivent."""
        s = self.s
        s._mount_height = lambda it: (2.07, 0.04) if it["id"] == "p1" else None
        s.set_picture(self.p1)
        s.set_picture(self.p2)  # p1 reste connue (photo_items) : son clic garde sa hauteur
        c1 = {"pic": "p1", "sequence": "s1"}
        c2 = {"pic": "p2", "sequence": "s1"}
        self.assertEqual(s.tool.camera_full(c1), (2.07, "monture", 0.04))
        self.assertEqual(s.tool.camera_for(c1), 2.07)  # ancien code : le réglage, 1,90
        self.assertEqual(s.tool.camera_full(c2), (CAMERA, None, 0.15))
        s.calibration.camera = lambda seq: {"height": 1.95, "sigma": 0.1}
        self.assertEqual(s.tool.camera_full(c1), (1.95, "calée", 0.1))
        s.calibration.camera = lambda seq: None
        s.tool.camera_host = None  # cœur seul : réglage
        self.assertEqual(s.tool.camera_full(c1), (CAMERA, None, 0.15))

    def test_measure_overrides_and_reference_rollback(self):
        """Clic refusé avec anchor, reject_last et relocate échoué ne laissent ni override fantôme ni perte de reference."""
        measures_mod = module("core.measures")
        tools = module("core.tools")
        # 1. add_click avec anchor qui échoue nettoie overrides[idx]
        m = measures_mod.Measure(self.s.tool, "height", "vertical")
        p_foot = tools.photo_click(self.p1, *direction(0.0, (5.0, 3.0, 0.0)), self.s.calibration)
        p_bad = tools.photo_click(self.p2, *direction(6.0, (5.0, 3.0, 2.0)), self.s.calibration)  # autre photo -> refusé en hauteur
        lon_a, lat_a = point(5.0, 3.0)
        m.add_click(p_foot, anchor=(lon_a, lat_a))
        self.assertIn(0, m.overrides)
        m.add_click(p_bad, anchor=(lon_a, lat_a))
        self.assertIsNotNone(m.error)
        self.assertEqual(len(m.clicks), 1)
        self.assertNotIn(1, m.overrides)

        # 2. reject_last retire aussi overrides[1] et aimed[1]
        p_top = tools.photo_click(self.p1, *direction(0.0, (5.0, 3.0, 2.0)), self.s.calibration)
        m.add_click(p_top, anchor=(lon_a, lat_a))
        self.assertIn(1, m.overrides)
        m.error = "rejet simulé"
        m.reject_last()
        self.assertEqual(len(m.clicks), 1)
        self.assertNotIn(1, m.overrides)
        self.assertIsNone(m.reference)

        # 3. relocate échoué préserve self.reference
        m.add_click(p_top)
        m.anchor(lon_a, lat_a, 0.05, "A")
        ref_avant = dict(m.reference)
        # Déplacement à l'envers derrière la photo : provoque une erreur géométrique lors de compute()
        lon_derriere, lat_derriere = point(-5.0, -50.0)
        m.relocate(0, lon_derriere, lat_derriere)
        self.assertIsNotNone(m.error)
        self.assertEqual(m.reference, ref_avant)
