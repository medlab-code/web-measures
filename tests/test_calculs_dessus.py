# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : vue du dessus, plateforme, carrefours."""

import json
import math
import re
import types
import unittest
from pathlib import Path
from typing import ClassVar

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
import web_largeur
import web_profils
from aide_calculs import App, Chutes, Pose, app, crossings
from core import calibration, roads, triangulation


class VueDessus(unittest.TestCase):
    """Pose de la photo pour la vue du dessus (App.birdeye_pose)."""

    def app_on(self, field_of_view):
        class Cal:
            auto: ClassVar[dict] = {}
            position = staticmethod(lambda *a: None)
            pose = staticmethod(lambda *a: {"offset": 1.5})
            tilt = staticmethod(lambda pic, photo_only=False, hand=False: {"up": (0.0, 0.1, 0.99), "sigma": 0.2})
            camera = staticmethod(lambda seq: None)
            @classmethod
            def set_bridge_photo(cls, pic, on):
                (cls.bridge_pics.add if on else cls.bridge_pics.discard)(pic)

        Cal.bridge_pics = set()

        class Tilts:
            pending = staticmethod(lambda pic, photo_only=False: False)

        a = App.__new__(App)
        a.calibration, a.tilts, a.quality = Cal, Tilts, {"precise": True, "lidar": True, "height": 2.4, "spread": 0.02}
        a.item = {"id": "p", "collection": "s", "geometry": {"coordinates": [5.0, 47.0, 300.0]},
                  "properties": {"view:azimuth": 40, "pers:interior_orientation": {"field_of_view": field_of_view}}}
        a.tool = types.SimpleNamespace(camera_height=2.1)
        a.roads, a.neighbours, a._bridge_waiting_items = roads.RoadAxisProvider(), {}, {}
        a.roads._sections[roads._cell(5.0, 47.0)] = []  # tronçons BD TOPO de la maille : aucun
        a.chutes = Chutes(a)
        a.chutes.fall_cells = {roads._cell(5.0, 47.0): []}
        a.largeur = web_largeur.Largeur(a)
        a.pose = Pose(None)
        a.pose.app = a
        a.pose.birdeye_items, a.pose.birdeye_checks = [dict(a.item, id="v", geometry={"coordinates": [5.0, 47.00005]})], (Tilts,)
        a.pose.birdeye_loose, a.pose.birdeye_far_items = {}, []
        return a

    def test_defaut_de_roulis(self):
        """Défaut de roulis de la caméra (profil de campagne) : CD21, campagnes 2025 et 2026 (jusqu'au 11/06) ; ni avant, ni après, ni ailleurs."""
        a = Pose()
        photo = lambda producer, date: {"providers": [{"id": producer}], "properties": {"datetime": date}}
        self.assertEqual(a._roll_defect(photo(Pose.FLEET_PRODUCER, "2025-07-03T10:53:25Z")), 1.0)  # penché à droite de 1° (convention du véhicule)
        for producer, date in ((Pose.FLEET_PRODUCER, "2024-12-31T23:00:00Z"), (Pose.FLEET_PRODUCER, "2026-06-12T09:00:00Z"),
                               ("autre", "2025-07-03T10:53:25Z")):
            self.assertEqual(a._roll_defect(photo(producer, date)), 0.0)
        self.assertEqual(a._roll_defect({}), 0.0)  # sans producteur ni date

    def test_contours_connus_egaux_aux_cles_de_vehicle_outlines(self):
        """KNOWN_OUTLINES (py/web_profils.py) = clés de VEHICLE_OUTLINES (src/dessus-terrain.js) ; contour inconnu refusé."""
        src = (Path(__file__).resolve().parent.parent / "src" / "dessus-terrain.js").read_text(encoding="utf-8")
        block = re.search(r"VEHICLE_OUTLINES\s*=\s*\{([^}]*)\}", src).group(1)
        self.assertEqual(set(web_profils.KNOWN_OUTLINES), set(re.findall(r'"([^"]+)"\s*:', block)))
        profile = web_profils.CAMPAIGN_PROFILES[0]
        self.assertTrue(any("contour inconnu" in p for p in web_profils.check_profiles([dict(profile, outline="captur")])))

    def test_profils_de_campagne(self):
        """Table des profils datés (#70) : valide ; contrôle qui détecte champ manquant et chevauchement ; profil par producteur et date
        (Renault Clio 5 blanche jusqu'au 23/06/2025, Renault Captur bleu du 24/06 au 09/07, Renault Captur bicolore dès le 10/07, Renault Clio 5 blanche 2026) ; rien ailleurs (#75)."""
        profiles = web_profils.CAMPAIGN_PROFILES
        self.assertEqual(web_profils.check_profiles(profiles), [])
        broken = [dict(profiles[0], first="2025-03-01"), dict(profiles[1], first="2025-03-01")]  # deux périodes du même producteur se chevauchent
        self.assertTrue(any("chevauchent" in p for p in web_profils.check_profiles(broken)))
        self.assertTrue(any("champ manquant (height)" in p for p in web_profils.check_profiles([{**profiles[0], "height": None}])))
        self.assertTrue(any("n'est pas avant" in p for p in web_profils.check_profiles([dict(profiles[0], end="2025-01-01")])))
        a = Pose()
        photo = lambda producer, date: {"providers": [{"id": producer}], "properties": {"datetime": date}}
        low, high = (a._profile(photo(Pose.FLEET_PRODUCER, d)) for d in ("2025-06-23T12:39:00Z", "2025-06-24T12:12:00Z"))
        self.assertEqual((low["id"], low["height"], low["roll"]), ("cd21-2025-renault-clio5-blanche", 1.90, 1.0))
        self.assertEqual((high["id"], high["height"], high["roll"], high["height_sigma"], high["roll_sigma"]), ("cd21-2025-renault-captur-bleu", 2.04, 1.0, 0.04, 1.0))
        self.assertEqual(a._mount_height(photo(Pose.FLEET_PRODUCER, "2025-06-23T12:39:00Z")), (1.9, 0.04))
        self.assertEqual(a._fleet_mount(photo(Pose.FLEET_PRODUCER, "2025-06-24T00:00:00Z")), 2.04)
        for producer, date in (("autre", "2025-07-03T10:53:25Z"), (Pose.FLEET_PRODUCER, "2024-12-31T23:00:00Z"), (Pose.FLEET_PRODUCER, "2026-06-12T00:00:00Z")):
            self.assertIsNone(web_profils.profile_of(photo(producer, date)))
        self.assertIsNone(web_profils.profile_of({}))
        p26 = web_profils.profile_of(photo(Pose.FLEET_PRODUCER, "2026-06-11T08:00:00Z"))  # fiche 2026 (Renault Clio 5 blanche, fin exclue au 12/06)
        self.assertEqual((p26["id"], p26["height"]), ("cd21-2026-renault-clio5-blanche", 1.9))
        self.assertIsNone(web_profils.profile_of(photo(Pose.FLEET_PRODUCER, "2026-06-12T08:00:00Z")))
        self.assertEqual(web_profils.profile_of(photo(Pose.FLEET_PRODUCER, "2025-12-31T10:00:00Z"))["id"], "cd21-2025-renault-captur-bicolore")
        for date, ident, vehicle in (("2025-06-23", "cd21-2025-renault-clio5-blanche", "Renault Clio 5 blanche"), ("2025-07-08", "cd21-2025-renault-captur-bleu", "Renault Captur bleu (1re génération probable)"),
                                     ("2025-07-10", "cd21-2025-renault-captur-bicolore", "Renault Captur bicolore (2019)"), ("2026-06-11", "cd21-2026-renault-clio5-blanche", "Renault Clio 5 blanche")):
            p = web_profils.profile_of(photo(Pose.FLEET_PRODUCER, date + "T10:00:00Z"))
            self.assertEqual((p["id"], p["vehicle"]), (ident, vehicle))
        # contour du véhicule masqué : par véhicule (#76), même contour pour les deux Clio 5 blanches
        self.assertEqual([web_profils.profile_of(photo(Pose.FLEET_PRODUCER, d + "T10:00:00Z"))["outline"] for d in ("2025-06-23", "2025-07-08", "2025-07-10", "2026-06-11")],
                         ["clio5-blanche", "captur-bleu", "captur-bicolore", "clio5-blanche"])
        info = a._profile_info(photo(Pose.FLEET_PRODUCER, "2025-08-01T10:00:00Z"))
        self.assertEqual(info["outline"], "captur-bicolore")
        self.assertEqual((info["label"], info["first"], info["end"]), ("CD21 2025, Renault Captur bicolore (2019)", "2025-07-10", "2026-01-01"))

    def test_profils_par_sequence(self):
        """Champ optionnel `sequences` (#77) : prime sur les dates pour différencier plusieurs véhicules le même jour."""
        base = web_profils.CAMPAIGN_PROFILES[0]
        p_date = dict(base, id="par-date", first="2025-06-01", end="2025-06-05", height=1.93)
        p_seq_a = dict(base, id="seq-a", first="2025-06-02", end="2025-06-03", height=2.07, sequences=["seq-1", "seq-2"])
        p_seq_b = dict(base, id="seq-b", first="2025-06-02", end="2025-06-03", height=2.20, sequences=["seq-3"])
        table = (p_date, p_seq_a, p_seq_b)
        self.assertEqual(web_profils.check_profiles(table), [])
        item = lambda seq: {"providers": [{"id": base["producer"]}], "collection": seq, "properties": {"datetime": "2025-06-02T10:00:00Z"}}
        self.assertEqual(web_profils.profile_of(item("seq-1"), table)["id"], "seq-a")
        self.assertEqual(web_profils.profile_of(item("seq-3"), table)["id"], "seq-b")
        self.assertEqual(web_profils.profile_of(item("seq-autre"), table)["id"], "par-date")
        in_props = {"properties": {"datetime": "2025-07-08T10:00:00Z", "providers": [{"id": Pose.FLEET_PRODUCER}]}}
        self.assertEqual(web_profils.profile_of(in_props)["id"], "cd21-2025-renault-captur-bleu")
        a_pose = self.app_on(360)
        pose_item = {
            "id": "p-props", "collection": "s",
            "geometry": {"type": "Point", "coordinates": [5.0, 47.0]},
            "properties": {
                "view:azimuth": 0.0, "datetime": "2025-07-08T10:00:00Z",
                "pers:interior_orientation": {"field_of_view": 360},
                "providers": [{"id": Pose.FLEET_PRODUCER}],
            },
        }
        self.assertTrue(a_pose.pose._birdeye_of(pose_item, lambda _pic: False)["fleet"])
        self.assertTrue(any("séquence en double" in e for e in web_profils.check_profiles([p_seq_a, dict(p_seq_b, sequences=["seq-1"])])))
        self.assertTrue(any("liste non vide" in e for e in web_profils.check_profiles([dict(p_seq_a, sequences=[])])))

    def test_roulis_vehicule_convention(self):
        """Roulis du véhicule : positif = penché à droite ; le cœur a la convention inverse (verticale penchée à droite = caméra à gauche),
        changée en un seul endroit (roulis_vehicule_depuis_camera). Le défaut CD21 2025 (+1°) donne la même verticale qu'avant (-1° du cœur)."""
        from web_pose import roulis_vehicule_depuis_camera as convert
        self.assertEqual((convert(1.0), convert(-0.5), convert(None)), (-1.0, 0.5, None))
        self.assertEqual(repr(convert(0.0)), "0.0")  # pas de -0.0
        # véhicule penché à droite de 1° : la verticale vraie paraît penchée de 1° vers la gauche sur la photo (roulis du cœur -1°)
        up = calibration.up_from_components(0.0, convert(web_profils.CAMPAIGN_PROFILES[0]["roll"]), 90.0)
        self.assertAlmostEqual(calibration.tilt_components(up, 90.0)[1], -1.0, places=9)
        # le panneau de calage rend le roulis dans la convention du véhicule : verticale vue penchée de 0,5° à droite = véhicule à gauche
        self.assertAlmostEqual(convert(calibration.tilt_components(calibration.up_from_components(1.0, 0.5, 0.0), 0.0)[1]), -0.5, places=9)

    def test_pose(self):
        pose = json.loads(self.app_on(360).birdeye_pose())
        self.assertEqual((pose["lon"], pose["heading"], pose["offset"], pose["height"]), (5.0, 40.0, 1.5, 2.4))
        self.assertEqual((pose["up"], pose["sigma"], pose["height_sigma"]), ([0.0, 0.1, 0.99], 0.2, 0.05))
        self.assertEqual([(n["pic"], n["lat"], n["relative_sigma"]) for n in pose["neighbours"]], [("v", 47.00005, 0.05)])

    def test_pose_impossible(self):
        """birdeye_impossible : vrai pour la photo affichée sans pose (pas 360°), faux avec pose ou pour une autre photo."""
        flat, ok = self.app_on(90), self.app_on(360)
        self.assertEqual(flat.birdeye_pose(), "null")
        self.assertTrue(flat.birdeye_impossible("p"))
        self.assertFalse(flat.birdeye_impossible("autre"))  # autre photo affichée : pose pas encore prête
        self.assertFalse(ok.birdeye_impossible("p"))

    def test_voisines_a_deux_pas(self):
        """Photos à deux pas (birdeye_far) : leur pose à part (far), sans inclinaison attendue ; aucune par défaut."""
        a = self.app_on(360)
        self.assertEqual(json.loads(a.birdeye_pose())["far"], [])
        a.birdeye_far(json.dumps([dict(a.item, id="w", geometry={"coordinates": [5.0, 47.0001]})]))
        far = json.loads(a.birdeye_pose())["far"]
        self.assertEqual([(p["pic"], p["lat"], p["pending"]) for p in far], [("w", 47.0001, False)])

    def test_flotte_cd21(self):
        """Photo du CD21 (producteur) signalée à la vue du dessus (hauteur par monture) ; autre producteur : non."""
        a = self.app_on(360)
        self.assertFalse(json.loads(a.birdeye_pose())["fleet"])
        a.item["providers"] = [{"id": Pose.FLEET_PRODUCER, "roles": ["producer"]}]
        self.assertTrue(json.loads(a.birdeye_pose())["fleet"])
        pose = json.loads(a.birdeye_pose())  # #59 : la pose donne la source de la hauteur et l'écart RTK − sol à part (étiquette de la vue du dessus)
        self.assertEqual((pose["height_source"], pose["rtk_height"]), ("altitude GPS", 2.4))
        self.assertIsNone(json.loads(a.birdeye_pose())["mount"])  # sans date : pas de monture
        a.item.setdefault("properties", {})["datetime"] = "2025-07-07T05:56:32Z"
        self.assertEqual(json.loads(a.birdeye_pose())["mount"], 2.04)  # monture d'après la date, hors pont aussi
        # second véhicule dès le 24/06/2025 (hauteur lue 2,04 m le 25/06 : f533e240-7d37-40ef-babc-1d37140dc5d2, 2,10 m le 27/06)
        for date, mount in (("2025-06-23T12:39:00Z", 1.9), ("2025-06-24T12:12:00Z", 2.04), ("2025-06-25T09:34:30Z", 2.04)):
            a.item["properties"]["datetime"] = date
            self.assertEqual(json.loads(a.birdeye_pose())["mount"], mount, date)

    def test_butee_zone_mesurable(self):
        """Option « Limiter à la zone mesurable » : la pose donne la butée lointaine de la droite de largeur (une seule source, Largeur._nose_range) :
        nez (NOSE_DISTANCE, 4,5 m pour tous les véhicules) plus NOSE_FAR_DEFAULT sans photo suivante connue, au moins NOSE_FAR_MIN (11 m) ; voisines comprises."""
        a = self.app_on(360)
        pose = json.loads(a.birdeye_pose())
        self.assertEqual(pose["width_depth"], 11.0)  # nez 4,5 m + 6 m = 10,5 m : relevé à 11 m
        self.assertEqual(web_largeur.NOSE_DISTANCE, 4.5)
        self.assertEqual(pose["width_depth"], round(a.largeur._nose_range()[1], 2))
        self.assertEqual([n["width_depth"] for n in pose["neighbours"]], [pose["width_depth"]])
        self.assertEqual(pose["width_reach"], web_largeur.NOSE_REACH)  # portée latérale de la droite, même source
        a.item["providers"] = [{"id": Pose.FLEET_PRODUCER, "roles": ["producer"]}]
        a.item.setdefault("properties", {})["datetime"] = "2025-07-07T05:56:32Z"  # Captur bleu : nez à 4,5 m, comme tous les véhicules
        self.assertEqual(json.loads(a.birdeye_pose())["width_depth"], 11.0)  # nez 4,5 m + 6 m = 10,5 m : relevé à 11 m
        a.largeur._nose_gap = lambda item=None: 8.0  # suivante à 8 m : butée au-delà de 11 m gardée (4,5 + 8 + 1)
        self.assertEqual(json.loads(a.birdeye_pose())["width_depth"], 13.5)
        a.item["properties"]["datetime"] = "2025-07-14T08:00:00Z"  # Captur bicolore : nez à 4,5 m aussi (4,5 + 8 + 1)
        self.assertEqual(json.loads(a.birdeye_pose())["width_depth"], 13.5)

    def test_hors_360(self):
        self.assertEqual(self.app_on(90).birdeye_pose(), "null")

    def test_pont(self):
        """Photo marquée sur un pont par le cœur (tronçon en pont à 8 m au plus, dans le sens de la séquence) : signalée, hauteur de
        caméra hors sol LiDAR (le réglage), voisine marquée de même ; photo non marquée à 18 m d'un pont (remblai) : pas de
        sol plat, terrain LiDAR gardé, avec l'emprise du pont à écarter (deck)."""
        def pose_with(side, start=-20.0, end=20.0):  # tronçon en pont parallèle au cap de la photo (40°), side m à droite, de start à end m en long
            a = self.app_on(360)
            h = math.radians(40.0)
            line = [list(triangulation._geographic(side * math.cos(h) + t * math.sin(h), -side * math.sin(h) + t * math.cos(h), 5.0, 47.0))
                    for t in (start, end)]
            a.roads._sections[roads._cell(5.0, 47.0)] = [{"level": 1, "line": line}]
            return json.loads(a.birdeye_pose())
        near = pose_with(2)
        self.assertEqual((near["bridge"], near["height"], near["neighbours"][0]["height"], near["deck"]), (True, 2.1, 2.1, []))
        shoulder = pose_with(10)  # à 10 m de l'axe : hors de la portée de 8 m du cœur (non marquée), mais sol plat (15 m, voir test_sol_plat_pres_d_un_pont)
        self.assertEqual((shoulder["bridge"], shoulder["height"], shoulder["neighbours"][0]["height"]), (False, 2.4, 2.4))
        self.assertEqual(shoulder["deck"], [])
        shoulder = pose_with(18)  # à 18 m : relief gardé, avec l'emprise du pont à écarter
        self.assertEqual((shoulder["bridge"], shoulder["flat"], len(shoulder["deck"])), (False, False, 1))
        self.assertEqual(shoulder["deck_half"], roads.DECK_HALF_WIDTH)
        mixed = pose_with(5)  # photo dessus, sa voisine à 8,6 m de l'axe : hauteur seulement pour la photo marquée
        self.assertEqual((mixed["bridge"], mixed["height"], mixed["neighbours"][0]["height"]), (True, 2.1, 2.4))
        ahead = pose_with(0.0, 20.0, 60.0)  # pont commençant 20 m devant la photo, dans l'axe : approche, pas dessus
        self.assertEqual((ahead["bridge"], ahead["height"], len(ahead["deck"])), (False, 2.4, 1))
        crossing = pose_with(0.0, -20.0, 20.0)
        self.assertEqual(crossing["bridge"], True)

    def test_sol_plat_pres_d_un_pont(self):
        """Pont BD TOPO à 15 m au plus de la photo à vol d'oiseau (avant, sur ou après, tablier le plus proche) : sol supposé plat
        (flat), sans marquage « sur un pont » au-delà de 8 m, sans emprise à écarter ; à 30 m : relief gardé."""
        def pose_with(side, start=-20.0, end=20.0):
            a = self.app_on(360)
            h = math.radians(40.0)
            line = [list(triangulation._geographic(side * math.cos(h) + t * math.sin(h), -side * math.sin(h) + t * math.cos(h), 5.0, 47.0))
                    for t in (start, end)]
            a.roads._sections[roads._cell(5.0, 47.0)] = [{"level": 1, "line": line}]
            return json.loads(a.birdeye_pose())
        on = pose_with(2)
        self.assertEqual((on["bridge"], on["flat"], on["deck"], on["flat_radius"]), (True, True, [], roads.BRIDGE_FLAT_RADIUS))
        side = pose_with(10)  # remblai à 10 m de l'axe : non marqué, mais pont à moins de 15 m
        self.assertEqual((side["bridge"], side["flat"], side["deck"]), (False, True, []))
        before = pose_with(0.0, 12.0, 50.0)  # pont commençant 12 m devant la photo
        self.assertEqual((before["bridge"], before["flat"]), (False, True))
        after = pose_with(0.0, -50.0, -12.0)  # pont fini 12 m derrière
        self.assertEqual(after["flat"], True)
        far = pose_with(30)
        self.assertEqual((far["bridge"], far["flat"]), (False, False))
        self.assertEqual(pose_with(0.0, 20.0, 60.0)["flat"], False)  # tablier à 20 m devant : relief
        self.assertEqual(self.app_on(360).birdeye_pose().count('"flat": false'), 1)  # aucun pont : relief

    def test_pont_detecte_dans_la_ligne_d_etat(self):
        """Mode « sur un pont » activé d'après la BD TOPO : la ligne « Position » le dit (« sur un pont (détecté) »), pas sinon."""
        a = App.__new__(App)
        a.bridge = False
        self.assertEqual(a._bridge_note("Position GPS vérifiée (±0,10 m)"), "Position GPS vérifiée (±0,10 m)")
        a.bridge = True
        self.assertEqual(a._bridge_note("Position GPS vérifiée (±0,10 m)"), "Position GPS vérifiée (±0,10 m) · sur un pont (détecté)")

    def test_pont_monture_cd21(self):
        """CD21 sur un pont, hauteur de séquence inconnue : monture d'après la date de prise de vue, pas le réglage
        (1,90 m par défaut : bandes de passage piéton à 0,44 m, f2a245d0-aeea-4249-ba9c-fad83b442a23 et
        7dcdccf9-3c52-4c54-bc5b-de72740a7967) ; date hors campagne : le réglage."""
        def pose_on(date):
            a = self.app_on(360)
            a.item["providers"] = [{"id": Pose.FLEET_PRODUCER}]
            a.item.setdefault("properties", {})["datetime"] = date
            h = math.radians(40.0)
            line = [list(triangulation._geographic(t * math.sin(h), t * math.cos(h), 5.0, 47.0)) for t in (-20.0, 20.0)]
            a.roads._sections[roads._cell(5.0, 47.0)] = [{"level": 1, "line": line}]
            return json.loads(a.birdeye_pose())
        self.assertEqual([(p["height"], p["height_sigma"]) for p in (pose_on("2025-05-28T05:40:22Z"), pose_on("2025-07-07T05:56:32Z"))],
                         [(1.9, 0.04), (2.04, 0.04)])
        self.assertEqual(pose_on("2024-05-28T05:40:22Z")["height"], 2.1)
        low, high = pose_on("2025-05-28T05:40:22Z"), pose_on("2025-07-07T05:56:32Z")  # montures et profil transmis à la vue (src/dessus.js)
        self.assertEqual((low["mounts"], low["mount_sigma"], low["profile"]["id"]), ([1.9, 2.04], 0.04, "cd21-2025-renault-clio5-blanche"))
        self.assertEqual(high["profile"]["label"], "CD21 2025, Renault Captur bleu")
        self.assertIsNone(pose_on("2024-05-28T05:40:22Z")["profile"])
        p26 = pose_on("2026-06-11T08:00:00Z")  # fiche 2026 : sigma de la fiche (0,05) ; hors campagne connue : le plus grand du producteur
        self.assertEqual((p26["height"], p26["mount_sigma"], p26["profile"]["id"]), (1.9, 0.05, "cd21-2026-renault-clio5-blanche"))
        self.assertEqual(pose_on("2024-05-28T05:40:22Z")["mount_sigma"], 0.05)

    def test_verticales_moins_sures(self):
        """Verticales refusées pour les mesures (±0,42° > autotilt.MAX_SIGMA) : renvoyées à part par
        web_tilt.estimate, et prises par la vue du dessus faute d'inclinaison retenue (giratoire b47b4351,
        08/11/2026 : roulis du véhicule penché en virage, que la pente de la route ignore)."""
        import web_tilt
        loose = {"up": (0.0, -0.052, 0.9986), "tilt": 3.0, "count": 73, "sigma": 0.42, "auto": True}
        saved = web_tilt.host.decode_band, web_tilt.autotilt.segments, web_tilt.autotilt.fit
        web_tilt.host.decode_band = lambda *a: ("bande", 0, 1, 1)
        web_tilt.autotilt.segments = lambda *a: []
        web_tilt.autotilt.fit = lambda pairs, heading=None, **_kw: loose
        try:
            res = web_tilt.estimate(b"", 0.0)
        finally:
            web_tilt.host.decode_band, web_tilt.autotilt.segments, web_tilt.autotilt.fit = saved
        self.assertEqual((res["reason"], res["loose"]["sigma"]), (web_tilt.FEW_EDGES, 0.42))
        a = self.app_on(360)
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False, hand=False: None)
        a.pose.birdeye_loose = {"p": res["loose"]}
        pose = json.loads(a.birdeye_pose())
        self.assertEqual((pose["up"], pose["sigma"]), ([0.0, -0.052, 0.9986], 0.42))
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False, hand=False: {"up": (0.0, -0.016, 0.9999), "sigma": 0.5})  # relais par le terrain
        self.assertEqual(json.loads(a.birdeye_pose())["sigma"], 0.42)
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False, hand=False: {"up": (0.0, 0.0, 1.0), "sigma": 0.2})  # calage plus sûr : gardé
        self.assertEqual(json.loads(a.birdeye_pose())["sigma"], 0.2)

    def test_voisine_sans_inclinaison(self):
        """Analyse d'une voisine finie sans inclinaison (verticales et LiDAR en échec) : la page est
        prévenue, sinon la vue l'attend sans fin (D33, 08/11/2026)."""
        class Checker:
            def check(self, item, cal, done):
                done()

        a = self.app_on(360)
        a.pose.birdeye_checks, calls = (Checker(),), []
        a.notify = lambda: calls.append(1)
        a.birdeye_neighbours(json.dumps(a.pose.birdeye_items))
        self.assertEqual(calls, [1])

    def test_voisines_sans_inclinaison(self):
        """birdeye_neighbours(..., check=False) : enregistre les fiches pour le tangage sur les raccords
        sans lancer l'estimation d'inclinaison sur les voisines (pending reste faux)."""
        class Checker:
            pending = lambda self, _pic: False

            def check(self, *_args):
                raise AssertionError("check ne doit pas être appelé")

        a = self.app_on(360)
        a.pose.birdeye_checks = (Checker(),)
        neighbour = dict(a.item, id="v", geometry={"coordinates": [5.0, 47.0001]})
        a.birdeye_neighbours(json.dumps([neighbour]), check=False)
        pose = json.loads(a.birdeye_pose())
        self.assertEqual([n["pic"] for n in pose["neighbours"]], ["v"])
        self.assertFalse(pose["neighbours"][0]["pending"])


class Plateforme(unittest.TestCase):
    """Dévers de la plateforme (web_app.platform_slope, ticket #38)."""

    def test_un_seul_sens(self):
        out = web_app.platform_slope(crossings(lambda x, a: -0.03 * x))
        self.assertEqual(out["type"], "sens")
        self.assertAlmostEqual(out["pente"], 3.0)

    def test_toit(self):
        out = web_app.platform_slope(crossings(lambda x, a: -0.025 * abs(x)))
        self.assertEqual((out["type"], out["pente"]), ("toit", 2.5))
        self.assertLess(out["gauche"], 0)
        self.assertGreater(out["droite"], 0)

    def test_toit_dissymetrique_et_cuvette(self):
        self.assertEqual(web_app.platform_slope(crossings(lambda x, a: -(0.05 if x > 0 else -0.01) * x))["type"], "demi")
        self.assertEqual(web_app.platform_slope(crossings(lambda x, a: 0.025 * abs(x)))["type"], "demi")

    def test_travers_trop_differents(self):
        out = web_app.platform_slope(crossings(lambda x, a: -0.01 * a * x))  # de -10 % à +10 %
        self.assertEqual(out, {"type": "indetermine"})
        toit = web_app.platform_slope(crossings(lambda x, a: -(0.025 + (0.01 if a > 0 else 0) * a) * abs(x)))
        self.assertEqual(toit, {"type": "indetermine"})

    def test_trop_peu_de_travers(self):
        self.assertEqual(web_app.platform_slope(crossings(lambda x, a: 0.0, along=(0, 5))), {"type": "indetermine"})

    def test_chaussees_separees(self):
        # une chaussée plate, l'autre à 2,5 %, séparateur surélevé de 1 à 2 m : exclu du calcul
        z = lambda x, a: 1.0 if 1 < x < 2 else (0.0 if x <= 1 else -0.025 * (x - 2))
        out = web_app.platform_slope(crossings(z, width=10.0, between=[1.0, 2.0]))
        self.assertEqual(out["type"], "demi")
        self.assertAlmostEqual(out["gauche"], 0.0)
        self.assertAlmostEqual(out["droite"], 2.5)


class Carrefours(unittest.TestCase):
    """Profil en long : seules les voies carrossables nommées sont citées (App._chained, ticket #38)."""

    def voie(self, name, **props):
        lon, lat = 5.0, 47.0
        return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[lon, lat], [lon, lat + 0.001]]},
                "properties": dict({"cpx_numero": name, "nature": "Route à 1 chaussée", "prive": False,
                                    "acces_vehicule_leger": "Libre"}, **props)}

    def cites(self, *features):
        road = lambda a, b: {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[a, 47.0], [b, 47.0]]},
                             "properties": {"cpx_numero": "D1", "nature": "Route à 1 chaussée"}}
        sections = roads.parse_sections({"features": [road(4.999, 5.0), road(5.0, 5.001), *features]})
        line = [web_app.triangulation._local(p[0], p[1], 5.0, 47.0) for p in sections[0]["line"]]
        _, ends, _ = app._chained(line, sections[0], sections, 5.0, 47.0)
        return [name for _, kind, names in ends if kind == "carrefour" for name in names]

    def test_voies_citees(self):
        self.assertEqual(self.cites(self.voie("R DE LA RUEE")), ["R DE LA RUEE"])
        self.assertEqual(self.cites(self.voie("D18", nature="Route à 2 chaussées")), ["D18"])

    def test_voies_ecartees(self):
        for props in ({"nature": "Route empierrée"}, {"nature": "Chemin"}, {"nature": "Sentier"}, {"nature": "Escalier"}, {"prive": True},
                      {"acces_vehicule_leger": "Restreint aux ayants droit"}):
            self.assertEqual(self.cites(self.voie("VOIE", **props)), [], props)

    def test_chemin_classe_route(self):
        # photo 9b97c187 : « CHE DE L ARGENTALET », 3,5 m, en « Route à 1 chaussée » ; seul le nom le dit chemin
        for name in ("CHE DE L ARGENTALET", "CHEM DES VIGNES", "CHEMIN DU LAVOIR"):
            self.assertEqual(self.cites(self.voie(None, nom_collaboratif_gauche=name)), [], name)
        self.assertEqual(self.cites(self.voie(None, nom_collaboratif_gauche="RTE DE VILLERIN")), ["RTE DE VILLERIN"])
        self.assertEqual(self.cites(self.voie(None, nom_collaboratif_gauche="CHEMINOTS")), ["CHEMINOTS"])
        self.assertEqual(self.cites(self.voie("D70", nom_collaboratif_gauche="CHE DE DIJON")), ["D70"])  # numérotée : gardée
