# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : parcours de bout en bout, ordre et rangs de l'inclinaison, roulis, tangage, calage."""

import json
import math
from typing import ClassVar
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
import web_host
import web_profils
from aide_calculs import Parcours, Pose
from core import calibration, host, triangulation


class ParcoursInclinaison(Parcours):
    """Parcours de bout en bout : inclinaison des photos (voir Parcours dans aide_calculs.py)."""

    def test_confiance_inclinaison_des_mesures(self):
        """Chaque mesure garde la confiance de l'inclinaison de sa photo : mention dans les résultats, colonnes des exports ;
        la route annoncée par la vue du dessus (champ route, même quand les verticales priment) sert de témoin."""
        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.35)
        self.aim("p2", self.A, pitch=0.3)
        a.validate_height()
        a.calibration.auto["p2"] = {"sequence": "s1", "heading": 0.0, "lidar": None, "verticals": {
            "up": calibration.up_from_components(1.0, 0.5, 0.0), "count": 4, "sigma": 0.3}}
        a._calibration_changed({"p2"})
        mention = next(r["confiance"] for r in json.loads(a.results()) if r["kind"] == "mesure")
        self.assertEqual(mention, "inclinaison non vérifiable")  # verticales seules : une seule famille
        self.assertIn(";non_verifiable;", a.export_csv())
        route = {"up": list(calibration.up_from_components(3.0, 0.5, 0.0)), "sigma": 0.5}
        a.birdeye_tilt_set("p2", json.dumps({"up": None, "sigma": 0.3, "route": route, "height": None, "ground": None}))
        feature = json.loads(a.export_geojson())["features"][0]["properties"]
        with mock.patch("web_app.datetime") as dt:
            dt.now.return_value.isoformat.return_value = "2099-01-01T00:00:00"
            self.assertEqual(json.loads(a.export_geojson())["features"][0]["properties"]["date_mesure"], feature["date_mesure"])
        self.assertEqual(feature["confiance_inclinaison"], "desaccord")
        self.assertIsNone(feature["profil"])  # photo hors campagne connue ; colonne ajoutée en dernier (#70)
        header = a.export_csv().splitlines()[0].split(";")
        self.assertEqual(header[header.index("ecart_roulis") + 1], "profil")  # juste après les colonnes précédentes : rien de décalé
        self.assertAlmostEqual(feature["ecart_tangage"], 2.0, delta=0.05)
        self.assertEqual(next(r["confiance"] for r in json.loads(a.results()) if r["kind"] == "mesure"), "inclinaison en désaccord")
        self.assertEqual(json.loads(a.calage_info())["confidence"]["state"], "desaccord")

    @staticmethod
    def _up(roll):
        """Verticale penchée de roll° vers la droite d'un cap nord (comme groundUp de src/dessus.js)."""
        r = math.tan(math.radians(roll))
        norm = math.sqrt(1 + r * r)
        return [r / norm, 0.0, 1 / norm]

    def test_ordre_inclinaison(self):
        """Un seul ordre d'inclinaison (Calibration.tilt) pour les mesures et la droite au nez, un cas par rang : 1 réglage de la
        vue du dessus, 3 verticales (le rang 2, clics à la main, est retiré), 4 LiDAR, 5 verticales à seuil élargi, 6 roulis par défaut de la campagne seul, 7 rien."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        source = lambda: (cal.tilt(pic) or {}).get("source")
        self.show(pic)
        self.assertEqual((cal.tilt(pic), source()), (None, None))  # 7 : rien (UNCALIBRATED)
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        t = cal.tilt(pic)  # 6 : roulis par défaut de la campagne (+1°, penché à droite ; -1° pour le cœur) et tangage du profil (monture haute : +0,2°)
        self.assertEqual((t["source"], t["sigma"], t["fallback"]), ("roulis de campagne", calibration.UNCALIBRATED, True))
        for got, want in zip(t["up"], calibration.up_from_components(0.2, -1.0, 0.0)):
            self.assertAlmostEqual(got, want, places=6)
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})  # 5 : verticales à seuil élargi, avant le roulis par défaut de la campagne
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("verticales (seuil élargi)", 0.4))
        self.assertNotIn("fallback", cal.tilt(pic))
        core = cal.auto_tilt
        cal.auto_tilt = lambda p: calibration.tilt_entry(self._up(-0.5), 0.6, "lidar")  # 4 : LiDAR, avant le seuil élargi
        self.assertEqual(source(), "lidar")
        cal.auto_tilt = core
        cal.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": {"up": self._up(1.0), "count": 5, "sigma": 0.2}, "lidar": None}
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("verticales", 0.2))  # 3
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False})))  # 1
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("vue du dessus", 0.8))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True}))
        self.assertEqual(source(), "vue du dessus (réglée à la main)")
        self.assertEqual(cal.tilt(pic, photo_only=True)["source"], "verticales")  # la vue du dessus ne relit pas son propre réglage
        a.birdeye_tilt_set(pic, "null")
        del cal.auto[pic]
        a.pose.birdeye_loose.clear()
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # photo seule : ni roulis par défaut de la campagne ni seuil élargi
        self.assertEqual(source(), "roulis de campagne")
        self.show(pic)  # même photo hors campagne : rien
        self.assertIsNone(cal.tilt(pic))

    @staticmethod
    def _share(cross, share=1.0):
        """Part du dévers en roulis du véhicule (degrés, positif : à droite) : route qui monte vers la droite -> penché à gauche."""
        return -math.degrees(math.atan(share * math.tan(math.radians(cross))))

    def _lidar(self, pic, cross, source="LiDAR HD"):
        self.app.calibration.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": None, "lidar": [0.0, cross], "lidar_source": source}

    def _roll_of(self, pic):
        """Roulis du véhicule (degrés, positif : à droite) retenu au rang 6, lu dans la verticale du cœur (cap nord, convention du cœur)."""
        t = self.app.calibration.tilt(pic)
        return None if t is None else (t["source"], round(-math.degrees(math.atan2(t["up"][0], t["up"][2])), 9))

    def test_roulis_par_defaut_devers(self):
        """Rang 6 : défaut de campagne + 100 % du dévers du LiDAR HD (route qui monte à droite de 2° : véhicule penché à gauche, roulis
        négatif) ; le dévers est écarté sur un pont et avec le terrain RGE ALTI ; rangs 1 à 5 inchangés."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        want = self._share(2.0)
        self.assertAlmostEqual(want, -2.0, delta=0.01)  # penché à gauche : négatif
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self.assertEqual(self._roll_of(pic), ("roulis de campagne", 1.0))  # sans dévers : le défaut seul
        self._lidar(pic, 2.0)
        source, roll = self._roll_of(pic)
        self.assertEqual(source, "roulis de campagne")
        self.assertAlmostEqual(roll, 1.0 + want, places=6)  # CD21 2025 : défaut + part du dévers
        self.assertAlmostEqual(a.pose._roll_default(a.item, pic), 1.0 + want, places=9)
        self.assertTrue(cal.tilt(pic)["fallback"])
        self.assertEqual(cal.tilt(pic)["sigma"], calibration.UNCALIBRATED)
        self.assertEqual(a.pose._roll_label(a.item), "roulis par défaut (100 % du dévers + campagne 2025)")
        cal.set_bridge_photo(pic, True)  # pont : le sol sous l'ouvrage n'est pas la route
        self.assertEqual(self._roll_of(pic), ("roulis de campagne", 1.0))
        self.assertEqual(a.pose._roll_label(a.item), "roulis par défaut de la campagne 2025 seul")
        cal.set_bridge_photo(pic, False)
        self._lidar(pic, 2.0, "RGE ALTI")  # terrain RGE ALTI : trop grossier pour le dévers
        self.assertEqual(self._roll_of(pic), ("roulis de campagne", 1.0))
        self._lidar(pic, 2.0, None)  # entrée d'une version précédente : source inconnue
        self.assertEqual(self._roll_of(pic), ("roulis de campagne", 1.0))
        self._lidar(pic, 2.0, "RGE ALTI")
        self.assertIn("terrain RGE ALTI", a.pose._roll_why(a.item))
        self._lidar(pic, 2.0)
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})  # 5 : verticales à seuil élargi, avant le rang 6
        self.assertEqual(self._roll_of(pic)[0], "verticales (seuil élargi)")
        self.assertAlmostEqual(self._roll_of(pic)[1], -2.0, places=6)  # inchangé : le dévers n'y est pas ajouté
        a.pose.birdeye_loose.clear()

    SLOPE_OK: ClassVar[dict] = {"valid": 1.0, "rms": 0.01, "slope": 3.0, "rupture": 0.2, "reasons": []}

    def _route(self, pic, slope, cross, source="LiDAR HD", relief=SLOPE_OK):
        """Entrée automatique de la photo : pente et dévers du LiDAR HD, diagnostic du relief (None : pas lu)."""
        self.app.calibration.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": None, "lidar": [slope, cross],
                                          "lidar_source": source, "relief": relief}
        self.app.pose._flat_ground = lambda pose: False  # pas de pont à moins de BRIDGE_FLAT_RADIUS (BD TOPO non interrogée ici)

    @staticmethod
    def _ground_up(slope, cross, pitch=0.0, defect=0.0, share=1.0):
        """Verticale vraie vue de la caméra, cap nord : groundUp de src/dessus.js (tangentes ajoutées), d'après la pente et le dévers (degrés)."""
        ga = math.tan(math.radians(slope)) + math.tan(math.radians(pitch))
        gs = -(math.tan(math.radians(defect)) - share * math.tan(math.radians(cross)))
        n = math.sqrt(ga * ga + gs * gs + 1)
        return [gs / n, ga / n, 1 / n]

    def test_route_au_rang_6(self):
        """Rang 6 « route (LiDAR HD) + profil » : pente LiDAR sous la caméra + tangage du profil, 100 % du dévers + défaut de roulis, incertitude
        ROUTE_* ; même verticale que la vue du dessus par la route (groundUp). Conditions : sol LiDAR HD, ni pont ni pont proche, relief non
        douteux ; sinon, le rang 6 d'avant (« roulis de campagne », UNCALIBRATED)."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)  # CD21 monture haute : défaut de roulis +1°, tangage +0,2°
        self._route(pic, 3.0, 2.0)
        t = cal.tilt(pic)
        self.assertEqual((t["source"], t["fallback"], t["sigma"]), ("route (LiDAR HD) + profil", True, 1.17))
        self.assertEqual((t["sigma_pitch"], t["sigma_roll"]), (0.5, 1.17))
        for got, want in zip(t["up"], self._ground_up(3.0, 2.0, pitch=0.2, defect=1.0)):
            self.assertAlmostEqual(got, want, places=4)  # la vue du dessus par la route : la même verticale, à la précision des angles près (1e-5 de plus d'écart avec le roulis de 1°, 100 % du dévers)
        pitch, roll = calibration.tilt_components(t["up"], 0.0)
        self.assertAlmostEqual(pitch, math.degrees(math.atan(math.tan(math.radians(3.0)) + math.tan(math.radians(0.2)))), places=6)
        self.assertAlmostEqual(-roll, 1.0 + self._share(2.0), places=5)  # roulis du véhicule : défaut + part du dévers
        text = a.pose._tilt_line()
        self.assertTrue(text[1])
        self.assertIn("route (LiDAR HD) + profil", text[0])
        self.assertIn("tangage +3,2°", text[0])
        self.show(pic)  # sans profil : la pente seule, roulis de la part du dévers
        self._route(pic, 3.0, 2.0)
        t = cal.tilt(pic)
        self.assertEqual(t["source"], "route (LiDAR HD) + profil")
        for got, want in zip(t["up"], self._ground_up(3.0, 2.0)):
            self.assertAlmostEqual(got, want, places=5)
        # conditions non remplies : le rang 6 d'avant
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        old = ("roulis de campagne", calibration.UNCALIBRATED)
        for name, setup in (
                ("RGE ALTI", lambda: self._route(pic, 3.0, 2.0, source="RGE ALTI")),
                ("source inconnue", lambda: self._route(pic, 3.0, 2.0, source=None)),
                ("relief douteux", lambda: self._route(pic, 3.0, 2.0, relief=dict(self.SLOPE_OK, reasons=["pente forte (9 %)"]))),
                ("relief non lu", lambda: self._route(pic, 3.0, 2.0, relief=None)),
                ("pont proche", lambda: (self._route(pic, 3.0, 2.0), setattr(a.pose, "_flat_ground", lambda pose: True))),
                ("ponts inconnus", lambda: (self._route(pic, 3.0, 2.0), setattr(a.pose, "_flat_ground", lambda pose: None)))):
            setup()
            t = cal.tilt(pic)
            self.assertEqual((name, t["source"], t["sigma"]), (name, *old))
        self._route(pic, 3.0, 2.0)
        cal.set_bridge_photo(pic, True)  # photo sur un pont
        self.assertEqual(cal.tilt(pic)["source"], "roulis de campagne")
        cal.set_bridge_photo(pic, False)
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})  # verticales à seuil élargi (5) : devant la route
        self.assertEqual(cal.tilt(pic)["source"], "verticales (seuil élargi)")
        a.pose.birdeye_loose.clear()
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")

    def test_tangage_lu_sur_les_raccords(self):
        """Rang 3 bis : tangage lu par la vue du dessus sur les raccords (birdeye_tilt_set, pitch_read), relatif à la route (pente LiDAR HD
        ajoutée, pas le tangage du profil), roulis de la route ; devant le LiDAR et la route (6), derrière les verticales de la photo ;
        mesures de la photo recalculées à l'arrivée de la lecture ; sans route lisible (RGE ALTI, relief douteux), rien."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self._route(pic, 3.0, 2.0)
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")  # sans lecture
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": False, "pitch_read": 0.45})))  # la lecture arrive
        t = cal.tilt(pic)
        self.assertEqual((t["source"], t["sigma"], t["sigma_pitch"]), ("tangage lu sur les raccords", 1.17, Pose.RACCORD_PITCH_SIGMA))
        self.assertNotIn("fallback", t)
        for got, want in zip(t["up"], self._ground_up(3.0, 2.0, pitch=0.45, defect=1.0)):  # +0,45° lu, sans le +0,2° du profil
            self.assertAlmostEqual(got, want, places=4)
        self.assertFalse(a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": False, "pitch_read": 0.45})))  # rien de changé
        self.assertIn("tangage lu sur les raccords", a.pose._tilt_line()[0])
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # la vue du dessus ne relit pas ce qu'elle a produit
        cal.auto[pic]["verticals"] = {"up": self._up(1.0), "count": 5, "sigma": 0.2}
        self.assertEqual(cal.tilt(pic)["source"], "verticales")  # les verticales de la photo restent devant
        cal.auto[pic]["verticals"] = None
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": True})))  # plus de lecture : réglage à la main
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")
        a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": False, "pitch_read": 0.45}))
        a.birdeye_tilt_set(pic, "null")  # la vue du dessus n'a plus rien pour la photo : la lecture reste
        self.assertEqual(cal.tilt(pic)["source"], "tangage lu sur les raccords")
        self._route(pic, 3.0, 2.0, relief=dict(self.SLOPE_OK, reasons=["relief irrégulier (14 cm)"]))  # relief douteux : pente non fiable
        self.assertEqual(cal.tilt(pic)["source"], "roulis de campagne")
        self._route(pic, 3.0, 2.0, source="RGE ALTI")
        self.assertEqual(cal.tilt(pic)["source"], "roulis de campagne")

    def test_tangage_du_profil_au_rang_6(self):
        """Rang 6 : le tangage du profil de campagne (relatif à la route, + = caméra relevée vers l'avant) s'ajoute faute de tangage lu ;
        0 sans profil (cas inchangé) ; jamais ajouté à un tangage lu (verticales, seuil élargi) ; étiquette « tangage … de la campagne »."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        pitch_of = lambda: round(calibration.tilt_components(cal.tilt(pic)["up"], 0.0)[0], 6)
        for date, want in (("2025-05-28T05:40:22Z", 0.7), ("2025-07-03T10:53:25Z", 0.2), ("2026-06-11T08:00:00Z", 0.4)):
            self.show(pic, date, Pose.FLEET_PRODUCER)
            self.assertEqual(a.pose._pitch_default(a.item)[0], want)
            self.assertAlmostEqual(pitch_of(), want, places=5)
            self.assertTrue(cal.tilt(pic)["fallback"])
            self.assertEqual(cal.tilt(pic)["sigma"], calibration.UNCALIBRATED)  # la pente de la route n'est pas lue : l'incertitude reste
        self.show(pic, "2025-05-28T05:40:22Z", Pose.FLEET_PRODUCER)
        self.assertEqual(a.pose._pitch_label(a.item), "tangage +0,7° de la campagne (profil, ±0,3°)")
        self.assertIn("tangage +0,7° de la campagne", a.pose._tilt_line()[0])
        self.assertEqual(json.loads(a.calage_info())["pitch_label"], a.pose._pitch_label(a.item))
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})  # tangage lu (verticales à seuil élargi) : rien ajouté
        self.assertAlmostEqual(pitch_of(), 0.0, places=6)
        a.pose.birdeye_loose.clear()
        self.show(pic)  # sans profil : tangage inconnu, comme avant
        self.assertEqual((a.pose._pitch_default(a.item), a.pose._pitch_label(a.item)), ((0.0, None), "tangage inconnu"))
        self._lidar(pic, 2.0)
        self.assertAlmostEqual(pitch_of(), 0.0, places=6)
        self.show(pic, "2025-05-28T05:40:22Z", Pose.FLEET_PRODUCER)
        self.assertEqual(json.loads(a.birdeye_pose())["pitch_default"], 0.7)  # transmis à la vue du dessus (réglette, src/dessus.js)
        self.assertEqual(json.loads(a.birdeye_pose())["pitch_default_sigma"], 0.3)

    def test_profils_tangage(self):
        """Profils : tangage et incertitude vont ensemble ; CD21 : +0,7 ± 0,3 (Renault Clio 5 blanche 2025 et 2026), +0,2 ± 0,3 (Renault Captur)."""
        profiles = {p["id"]: p for p in web_profils.CAMPAIGN_PROFILES}
        self.assertEqual([(p["pitch"], p["pitch_sigma"]) for p in profiles.values() if not p.get("sequences")], [(0.7, 0.3), (0.2, 0.3), (0.2, 0.3), (0.4, 0.3)])
        # fiches par séquence (#77, ajustement commun du 09/12/2026) : 23/06, 24/06, 10/07, 11/07/2025
        validated = ("cd21-seq-2025-06-23-clio5-blanche-1", "cd21-seq-2025-06-24-captur-bleu-1", "cd21-seq-2025-07-10-captur-bicolore-1",
                     "cd21-seq-2025-07-11-captur-bicolore-1")
        self.assertEqual([(profiles[k]["pitch"], profiles[k]["pitch_sigma"]) for k in validated], [(0.75, 0.1), (0.35, 0.1), (-0.15, 0.1), (-0.85, 0.1)])
        # autres journées (passe de campagne du 10/12/2026, première version) : tangage mesuré, incertitude de 0,1 à 0,3° (écart-type entre fenêtres)
        others = [p for k, p in profiles.items() if p.get("sequences") and k not in validated]
        self.assertEqual(len(others), 36)
        self.assertTrue(all(abs(p["pitch"]) <= 2 and 0.1 <= p["pitch_sigma"] <= 0.3 for p in others))
        self.assertEqual(web_profils.pitch_of(None), (0.0, None))
        self.assertEqual(web_profils.pitch_of(dict(profiles["cd21-2025-renault-clio5-blanche"], pitch=None, pitch_sigma=None)), (0.0, None))
        self.assertTrue(any("vont ensemble" in p for p in web_profils.check_profiles([dict(profiles["cd21-2025-renault-clio5-blanche"], pitch_sigma=None)])))

    def test_lidar_prior_fusion_profil_sequence(self):
        """Fusion profil de campagne + séquence : 1 seule photo verticale sur une séquence avec profil suffit à caler via LiDAR."""
        a = self.app
        it1 = {"id": "p_ref", "collection": "seq_prior", "providers": [{"id": Pose.FLEET_PRODUCER}],
               "properties": {"datetime": "2026-06-11T10:00:00Z", "view:azimuth": 0.0}}
        it2 = {"id": "p_tgt", "collection": "seq_prior", "providers": [{"id": Pose.FLEET_PRODUCER}],
               "properties": {"datetime": "2026-06-11T10:01:00Z", "view:azimuth": 0.0}}
        a.photo_items.update({"p_ref": it1, "p_tgt": it2})
        a.calibration.set_auto("p_ref", {
            "sequence": "seq_prior", "heading": 0.0,
            "verticals": {"up": list(calibration.up_from_components(1.4, -0.3, 0.0)), "count": 50, "sigma": 0.1},
            "lidar": [1.0, 0.0], "lidar_source": "LiDAR HD", "relief": {"reasons": []},
        })
        a.calibration.set_auto("p_tgt", {
            "sequence": "seq_prior", "heading": 0.0, "verticals": None,
            "lidar": [0.5, 0.0], "lidar_source": "LiDAR HD", "relief": {"reasons": []},
        })
        self.assertEqual(a.calibration.tilt("p_tgt")["source"], "lidar")

    def test_set_terrain_relay_injects_and_clears(self):
        """Relais terrain : décocher retire les références injectées (relay_pics) de calibration.auto et invalide _models."""
        a = self.app
        entry = {"sequence": "seq_relay", "heading": 0.0,
                 "verticals": {"up": list(calibration.up_from_components(1.0, 0.0, 0.0)), "count": 40, "sigma": 0.1},
                 "lidar": [0.5, 0.0], "lidar_source": "LiDAR HD"}
        a.pose.relay_pics.add("p_rel")
        a.pose.relay_entries["p_rel"] = entry
        a.pose.set_terrain_relay(True)
        self.assertIn("p_rel", a.calibration.auto)
        a.pose.set_terrain_relay(False)
        self.assertNotIn("p_rel", a.calibration.auto)
        self.assertEqual(a.calibration._models, {})

    def test_roulis_par_defaut_hors_campagne(self):
        """Hors CD21 : défaut 0, la part du dévers seule ; sans dévers disponible, rien (rang 7)."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)
        self.assertIsNone(cal.tilt(pic))
        self._lidar(pic, 2.0)
        source, roll = self._roll_of(pic)
        self.assertEqual(source, "roulis de campagne")
        self.assertAlmostEqual(roll, self._share(2.0), places=6)
        self.assertEqual(a.pose._roll_label(a.item), "roulis par défaut (100 % du dévers)")
        self._lidar(pic, -2.0)  # route qui monte à gauche : penché à droite, positif
        self.assertAlmostEqual(self._roll_of(pic)[1], -self._share(2.0), places=6)
        self._lidar(pic, 2.0, "RGE ALTI")
        self.assertIsNone(cal.tilt(pic))
        self._lidar(pic, 2.0)
        cal.set_bridge_photo(pic, True)
        self.assertIsNone(cal.tilt(pic))
        text = a.pose._tilt_line()[0]
        self.assertNotIn("dévers", text)

    def test_roulis_par_defaut_verticales(self):
        """Verticales de la photo (rang 3) : le dévers n'est pas ajouté."""
        cal, pic = self.app.calibration, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self._lidar(pic, 2.0)
        cal.auto[pic]["verticals"] = {"up": self._up(1.0), "count": 5, "sigma": 0.2}
        self.assertEqual(self._roll_of(pic)[0], "verticales")
        self.assertAlmostEqual(self._roll_of(pic)[1], -1.0, places=6)  # _up(1) : verticale à droite = caméra à droite, roulis véhicule -1

    def test_ancien_calage_vertical_manuel_ignore(self):
        """Calage enregistré avec des verticales à la main (mode retiré le 10/12/2026) : chargé sans erreur, verticales ignorées, une ligne
        d'avis (calibration_ignored), réécrit sans elles ; de même pour un fichier importé (merge_calibration) ; un calage sans clics : pas d'avis."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)
        old = {"format": 1, "verticals": {pic: [[[10.0, -11.3], [10.0, 21.8]], [[100.0, -11.3], [100.0, 21.8]]]},
               "auto_off": [pic], "landmarks": {}, "heights": {"s": [[2.0, 0.1]]}, "auto": {}}
        self.assertEqual(a.calibration_ignored(), "")
        self.assertTrue(a.load_calibration(json.dumps(old)))
        self.assertEqual(a.calibration_ignored(), "Calage vertical manuel retiré : verticales enregistrées ignorées.")
        self.assertIsNone(cal.tilt(pic))
        self.assertNotIn("verticals", json.loads(a.calibration_json()))
        self.assertEqual(json.loads(a.calibration_json())["heights"], {"s": [[2.0, 0.1]]})  # le reste est repris
        self.assertTrue(a.load_calibration(a.calibration_json()))
        self.assertEqual(a.calibration_ignored(), "")  # réécrit : plus d'avis
        self.assertEqual(a.merge_calibration(json.dumps(dict(old, heights={}))), 0)
        self.assertEqual(a.calibration_ignored(), "Calage vertical manuel retiré : verticales enregistrées ignorées.")
        self.assertEqual(a.merge_calibration("pas du JSON"), -1)

    def test_calage_auto_panneau(self):
        """Panneau d'information : verticales automatiques comptées, indicateurs de qualité, inclinaison retenue."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)
        up = calibration.up_from_components(1.0, 0.5, 0.0)
        cal.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": {"up": list(up), "count": 7, "sigma": 0.2}, "lidar": None}
        info = json.loads(a.calage_info())
        self.assertIsNone(info["auto"]["fragile"])  # ancienne entrée, sans indicateurs de qualité
        text, _alert = a.pose._tilt_line()
        self.assertNotIn("fragile", text)
        quality = {"edges": 5, "gap": 200.0, "sigma_pitch": 0.1, "sigma_roll": 0.05, "fragile": True, "fragile_reason": "peu d'arêtes distinctes"}
        cal.set_auto(pic, calibration._auto_entry({**cal.auto[pic], "verticals": {"up": list(up), "count": 7, "sigma": 0.2, **quality}}))
        auto = json.loads(a.calage_info())["auto"]
        self.assertEqual((auto["edges"], auto["segments"], auto["gap"], auto["fragile_reason"]), (5, 7, 200.0, "peu d'arêtes distinctes"))
        self.assertIn(", fragile : peu d'arêtes distinctes", a.pose._tilt_line()[0])
        cal.auto[pic]["verticals"] = {"up": list(up), "count": 7, "sigma": 0.2}
        info = json.loads(a.calage_info())
        self.assertEqual((info["retained"]["source"], info["auto"]["count"], info["auto"]["available"]), ("verticales", 7, True))
        self.assertAlmostEqual(info["retained"]["pitch"], 1.0, places=2)
        self.assertAlmostEqual(info["retained"]["roll"], -0.5, places=2)  # verticale vue à droite : véhicule penché à gauche

    def test_ordre_inclinaison_ligne_etat(self):
        """Ligne d'état : la source (vue du dessus, seuil élargi, roulis par défaut de la campagne seul) et son incertitude."""
        a, pic = self.app, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        a.tilts.pending = lambda p: False
        a.set_mode("carte")  # mode sans calcul automatique
        a.set_active(False)
        text, alert = a.pose._tilt_line()  # verticales pas encore cherchées : pas « non calée »
        self.assertIn("pas calculée dans ce mode", text)
        self.assertNotIn("non calée", text)
        self.assertFalse(alert)
        self.assertNotIn("ok", [v for n, v in a._lights(pic) if n == "Inclinaison"])
        a.pose.tilt_reasons[pic] = "pas assez de bords"  # calcul fait, sans résultat
        text, alert = a.pose._tilt_line()
        self.assertIn("non calée : roulis par défaut de la campagne 2025 seul", text)
        self.assertIn("roulis par défaut de la campagne 2025 seul", text)
        self.assertIn("±2,0°", text)
        self.assertTrue(alert)
        self.assertNotIn("ok", [v for n, v in a._lights(pic) if n == "Inclinaison"])  # pas une inclinaison calée
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})
        self.assertEqual(a.pose._tilt_line(), ("inclinaison calée par les verticales de la photo, seuil élargi (±0,4°)", False))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False}))
        self.assertEqual(a.pose._tilt_line(), ("inclinaison calée dans la vue du dessus (±0,8°)", False))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True}))
        self.assertEqual(a.pose._tilt_line()[0], "inclinaison calée dans la vue du dessus (à la main) (±0,8°)")

    def serve_buildings(self, left, right, error=False):
        """Hôte qui sert la requête BD TOPO des bâtiments (photo p1, cap 0) : `left` bâtiments à l'ouest, `right` à l'est ;
        error : service injoignable. Rend la liste des requêtes faites."""
        asked = []

        def square(east, north):
            lon, lat = triangulation.geographic(east, north, 5.0415, 47.3220)
            d = 0.00001
            return {"geometry": {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}}
        data = {"features": [square(-8.0 - 3 * k, 2.0 * k) for k in range(left)] + [square(8.0 + 3 * k, 2.0 * k) for k in range(right)]}

        def fetch_json(url, done, prefer_cache=False, timeout_ms=None):
            if "batiment" not in url:  # autres services : sans réponse
                return done(None, "pas d'accès réseau")
            asked.append(url)
            done(None, "HTTP 503") if error else done(data, None)
        host.install(fetch_json=fetch_json)
        return asked

    def test_inclinaison_agglomeration_dense(self):
        """Hauteur et relevé d'objets comme la mesure : l'inclinaison automatique est lancée à l'activation et au clic, mais seulement
        avec au moins 3 bâtiments de chaque côté à moins de 30 m ; sous le seuil, non lancée (la ligne d'état dit pourquoi, voyant « non ») ;
        BD TOPO injoignable : lancée quand même ; une seule requête de bâtiments par photo."""
        a, pic, asked = self.app, "p1", []
        a.tilts.check = lambda item, cal, done=None: asked.append(item["id"])
        a.tilts.pending = lambda p: False
        for mode in ("height", "releve"):
            asked.clear()
            a.set_mode(mode)
            requests = self.serve_buildings(3, 4)
            a.density.clear()
            self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)  # active la mesure
            self.aim(pic, self.A)
            self.assertEqual(asked, [pic] * 2, mode)  # activation, puis clic (le cœur n'a rien gardé : mock)
            self.assertEqual(len(requests), 1, mode)
            self.assertEqual(a.density[pic], (3, 4))
            requests = self.serve_buildings(2, 6)
            a.density.clear()
            asked.clear()
            a.set_active(False)
            a.set_active(True)
            self.aim(pic, self.A)
            self.assertEqual(asked, [], mode)
            self.assertEqual(len(requests), 1, mode)
            self.assertIn("calcul automatique non lancé : peu de bâtiments (2 gauche, 6 droite à moins de 30 m ; il en faut 3 de chaque côté)",
                          a.pose._tilt_reason())
            self.assertEqual([v for n, v in a._lights(pic) if n == "Inclinaison"], ["non"])  # ni « avant » ni attente
            self.assertIn("roulis par défaut de la campagne 2025", a.pose._tilt_line()[0])  # la campagne sert à la place
            requests = self.serve_buildings(0, 0, error=True)
            a.density.clear()
            a.set_active(False)
            a.set_active(True)
            self.assertEqual(asked, [pic], mode)  # BD TOPO injoignable : calcul lancé
            self.assertEqual(len(requests), 1, mode)
            a.density.clear()
            asked.clear()
        a.set_mode("height")  # déjà calculée : gardée pour la hauteur
        a.calibration.auto[pic] = {"verticals": {"up": list(self._up(1.0)), "count": 7, "sigma": 0.2}}
        self.assertEqual(a.calibration.tilt(pic)["source"], "verticales")

    def test_inclinaison_comptage_en_cours(self):
        """Comptage des bâtiments en cours : voyant « attente », raison dite, pas de seconde requête ; à l'arrivée, le calcul est lancé si dense."""
        a, pic, asked, waiting = self.app, "p1", [], []
        a.tilts.check = lambda item, cal, done=None: asked.append(item["id"])
        a.tilts.pending = lambda p: False
        host.install(fetch_json=lambda url, done, prefer_cache=False, timeout_ms=None: waiting.append(done) if "batiment" in url else done(None, "x"))
        a.set_mode("height")
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self.aim(pic, self.A)
        self.assertEqual((len(waiting), asked), (1, []))
        self.assertEqual(a.pose._tilt_reason(), "comptage des bâtiments en cours")
        self.assertEqual([v for n, v in a._lights(pic) if n == "Inclinaison"], ["attente"])
        waiting[0]({"features": []}, None)  # aucun bâtiment : peu bâti
        self.assertEqual(asked, [])
        self.assertTrue(a._tilt_not_dense(pic))

    def test_mesures_suivent_la_vue_du_dessus(self):
        """Les mesures déjà faites (ici une visée) se recalculent quand la vue du dessus change l'inclinaison de la photo (comme à
        l'arrivée de l'inclinaison automatique), et reprennent leur valeur quand elle la retire."""
        a = self.app
        a.set_mode("height")
        self.show("p1")
        self.aim("p1", self.A)
        sight = lambda: (a.triangulator.sightings[0]["heading"], a.triangulator.sightings[0]["elev"])
        before = sight()
        a.birdeye_tilt_set("p1", json.dumps({"up": self._up(4.0), "sigma": 0.8, "manual": False}))
        self.assertNotEqual(sight(), before)
        a.birdeye_tilt_set("p1", "null")
        self.assertEqual(sight(), before)

    def test_run_tilt_retourne_tache_pour_annulation(self):
        """Pose._run_tilt doit retourner la tâche Worker afin que TiltChecker.abort() l'annule si la photo est quittée."""
        task = object()
        with mock.patch.object(web_host, "run_task", return_value=task):
            ret = self.app.pose._run_tilt(lambda *a: None, (b"jpeg", 0.0), lambda r: None)
        self.assertIs(ret, task)

    def test_campaign_tilt_sans_fiche_stac(self):
        """Pose._campaign_tilt ne doit pas lever AttributeError quand la fiche STAC n'est pas encore chargée."""
        a = self.app
        a.calibration.lidar = True
        a.calibration.auto["inconnue"] = {"lidar": [0.0, 2.5], "lidar_source": "LiDAR HD", "heading": 90.0}
        entry = a.pose._campaign_tilt("inconnue")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.get("fallback"))

    def test_find_refs_ignore_photo_sans_cap(self):
        """_find_refs doit ignorer une photo de zone sans cap ni géométrie complète sans bloquer le relais."""
        a = self.app
        ring = [[5.04, 47.32], [5.05, 47.32], [5.05, 47.33], [5.04, 47.33], [5.04, 47.32]]
        zones = {"features": [{"properties": {"nature": "Quartier"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}]}
        photos = {"features": [
            {"id": "sans-cap", "collection": "seq1", "geometry": {"type": "Point", "coordinates": [5.045, 47.325]},
             "assets": {"hd": {"href": "https://exemple/sans-cap.jpg"}}},
            {"id": "sans-coords", "collection": "seq1", "geometry": {"type": "Point", "coordinates": []},
             "assets": {"hd": {"href": "https://exemple/sans-coords.jpg"}}},
        ]}
        results = []
        fetched = []
        host.install(
            fetch_json=lambda url, done, **_kw: done(zones if "zone_d_habitation" in url else photos, None),
            fetch=lambda url, done, **_kw: (fetched.append(url), done(b"", "unused")),
        )
        item = {"id": "p0", "collection": "seq1", "geometry": {"type": "Point", "coordinates": [5.0415, 47.3220]}}
        a.pose._sequence_model(item, lambda ok, reason: results.append((ok, reason)))
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0][0])
        self.assertEqual(fetched, [])

    def test_other_portions_404_non_transitoire(self):
        """RankPrecisionChecker._other_portions : HTTP 404 en fin de séquence ne marque pas transient=True."""
        checker = web_app.RankPrecisionChecker()
        checker._items["seq-404"] = {
            "links": [{"rel": "collection", "href": "https://exemple.fr/api/collections/seq-404"}],
            "properties": {"geovisio:rank_in_collection": 200},
        }
        failed = {"precise": False, "reason": "écart GPS"}
        out = []
        with mock.patch.object(web_app.host, "fetch_json", lambda url, done: done(None, "HTTP 404")):
            checker._other_portions("seq-404", 5.0, 47.0, failed, out.append)
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0].get("transient", False))

        out_err = []
        with mock.patch.object(web_app.host, "fetch_json", lambda url, done: done(None, "HTTP 503")):
            checker._other_portions("seq-404", 5.0, 47.0, failed, out_err.append)
        self.assertEqual(len(out_err), 1)
        self.assertTrue(out_err[0].get("transient", False))
