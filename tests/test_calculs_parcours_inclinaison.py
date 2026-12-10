# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : parcours de bout en bout, ordre et rangs de l'inclinaison, roulis, tangage, calage."""

import json
import math
from typing import ClassVar
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_profils
from aide_calculs import App, Parcours, Pose
from core import calibration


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
        self.assertEqual(json.loads(a.calage_manuel())["confidence"]["state"], "desaccord")

    @staticmethod
    def _up(roll):
        """Verticale penchée de roll° vers la droite d'un cap nord (comme groundUp de src/dessus.js)."""
        r = math.tan(math.radians(roll))
        norm = math.sqrt(1 + r * r)
        return [r / norm, 0.0, 1 / norm]

    def test_ordre_inclinaison(self):
        """Un seul ordre d'inclinaison (Calibration.tilt) pour les mesures et la droite au nez, un cas par rang : 1 réglage de la
        vue du dessus ou clics, 2 verticales, 3 fiche, 4 modèle LiDAR sans fiche, 5 raccords demandés, 6 route seule, 7 rien (décision de l'auteur,
        10/12/2026 ; les rangs 3 à 5 ont leurs essais plus bas et dans tests/coeur/test_calibration.py)."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        source = lambda: (cal.tilt(pic) or {}).get("source")
        self.show(pic)
        self.assertEqual((cal.tilt(pic), source()), (None, None))  # 7 : rien (UNCALIBRATED)
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        t = cal.tilt(pic)  # 6 : roulis par défaut de la campagne (+1°, penché à droite ; -1° pour le cœur) et tangage du profil (monture haute : +0,2°)
        self.assertEqual((t["source"], t["sigma"], t["fallback"]), ("roulis de campagne", calibration.UNCALIBRATED, True))
        for got, want in zip(t["up"], calibration.up_from_components(0.2, -1.0, 0.0)):
            self.assertAlmostEqual(got, want, places=6)
        self.assertTrue(a.pose._has_sheet(pic))  # la séquence a une fiche (profil de campagne) : le modèle LiDAR ne s'appliquerait pas
        self.assertIsNone(a.pose._sheet_tilt(pic))  # 3 : fiche, mais pas de pente LiDAR lisible : la route seule (6) reste
        cal.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": {"up": self._up(1.0), "count": 5, "sigma": 0.2}, "lidar": None}
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("verticales", 0.2))  # 3
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))
        self.assertEqual(source(), "clics + verticales")  # 1 : un objet complété par les verticales
        cal.add_vertical(pic, (100.0, -11.3), (100.0, 21.8))
        self.assertEqual(source(), "clics")  # 1 : deux objets
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False})))
        self.assertEqual(source(), "clics")  # la route de la vue du dessus, non réglée à la main, ne passe pas en tête
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True})))  # 1
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("vue du dessus (réglée à la main)", 0.8))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True}))
        self.assertEqual(source(), "vue du dessus (réglée à la main)")
        self.assertEqual(cal.tilt(pic, photo_only=True)["source"], "clics")  # la vue du dessus ne relit pas son propre réglage
        a.birdeye_tilt_set(pic, "null")
        cal.clear_tilt(pic)
        del cal.auto[pic]
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # photo seule : ni fiche ni roulis par défaut de la campagne
        self.assertEqual(source(), "roulis de campagne")
        self.show(pic)  # même photo hors campagne : rien
        self.assertIsNone(cal.tilt(pic))

    @staticmethod
    def _share(cross, share=1.0):
        """Part du dévers en roulis du véhicule (degrés, positif : à droite) : route qui monte vers la droite -> penché à gauche."""
        return -math.degrees(math.atan(share * math.tan(math.radians(cross))))

    def _lidar(self, pic, cross, source="LiDAR HD"):
        self.app.calibration.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": None, "lidar": [0.0, cross], "lidar_source": source}
        self.app.calibration._tilts.clear()  # (l'arrivée réelle passe par set_auto, qui prévient)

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

    SLOPE_OK: ClassVar[dict] = {"valid": 1.0, "rms": 0.01, "slope": 3.0, "rupture": 0.2, "reasons": []}

    def _route(self, pic, slope, cross, source="LiDAR HD", relief=SLOPE_OK):
        """Entrée automatique de la photo : pente et dévers du LiDAR HD, diagnostic du relief (None : pas lu)."""
        self.app.calibration.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": None, "lidar": [slope, cross],
                                          "lidar_source": source, "relief": relief}
        self.app.calibration._tilts.clear()
        self.app.pose._flat_ground = lambda pose: False  # pas de pont à moins de BRIDGE_FLAT_RADIUS (BD TOPO non interrogée ici)

    @staticmethod
    def _ground_up(slope, cross, pitch=0.0, defect=0.0, share=1.0):
        """Verticale vraie vue de la caméra, cap nord : groundUp de src/dessus.js (tangentes ajoutées), d'après la pente et le dévers (degrés)."""
        ga = math.tan(math.radians(slope)) + math.tan(math.radians(pitch))
        gs = -(math.tan(math.radians(defect)) - share * math.tan(math.radians(cross)))
        n = math.sqrt(ga * ga + gs * gs + 1)
        return [gs / n, ga / n, 1 / n]

    def test_route_au_rang_6(self):
        """Rang 3 (fiche) et 6 (sans fiche) « route (LiDAR HD) + profil » : pente LiDAR sous la caméra + tangage du profil, 100 % du dévers + défaut de roulis, incertitude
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
            cal._tilts.clear()
            t = cal.tilt(pic)
            self.assertEqual((name, t["source"], t["sigma"]), (name, *old))
        self._route(pic, 3.0, 2.0)
        cal.set_bridge_photo(pic, True)  # photo sur un pont
        self.assertEqual(cal.tilt(pic)["source"], "roulis de campagne")
        cal.set_bridge_photo(pic, False)
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")
        cal.auto[pic]["verticals"] = {"up": self._up(2.0), "count": 5, "sigma": 0.2}  # verticales fiables de la photo (2) : devant la fiche (3)
        self.assertEqual(cal.tilt(pic)["source"], "verticales")
        cal.auto[pic]["verticals"] = None
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))  # un objet à la main : complété par la route
        self.assertEqual(cal.tilt(pic)["source"], "clics + route (LiDAR HD) + profil")
        self.assertIn("à la main, avec route (LiDAR HD) + profil", a.pose._tilt_line()[0])

    def test_tangage_lu_sur_les_raccords(self):
        """Rang 5, SEULEMENT si l'utilisateur l'a demandé (Calibration.set_seam_pitch) : tangage lu par la vue du dessus sur les raccords
        (birdeye_tilt_set, pitch_read), relatif à la route (pente LiDAR HD ajoutée), roulis de la route ; devant la route seule (6), derrière
        les verticales de la photo, le modèle LiDAR et la fiche (une photo avec fiche ne le prend jamais) ; mesures de la photo recalculées à
        l'arrivée de la lecture ; sans route lisible (RGE ALTI, relief douteux), rien."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)  # sans fiche
        self._route(pic, 3.0, 2.0)
        read = json.dumps({"up": None, "sigma": 0.5, "manual": False, "pitch_read": 0.45})
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")  # sans lecture
        self.assertTrue(a.birdeye_tilt_set(pic, read))  # la lecture arrive
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")  # non demandée : jamais prise (éteint par défaut)
        self.assertFalse(cal.seam_pitch)
        cal.set_seam_pitch(True)
        t = cal.tilt(pic)
        self.assertEqual((t["source"], t["sigma"], t["sigma_pitch"]), ("tangage lu sur les raccords", 1.17, Pose.RACCORD_PITCH_SIGMA))
        self.assertNotIn("fallback", t)
        for got, want in zip(t["up"], self._ground_up(3.0, 2.0, pitch=0.45)):  # +0,45° lu
            self.assertAlmostEqual(got, want, places=4)
        self.assertFalse(a.birdeye_tilt_set(pic, read))  # rien de changé
        self.assertIn("tangage lu sur les raccords", a.pose._tilt_line()[0])
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # la vue du dessus ne relit pas ce qu'elle a produit
        cal.auto[pic]["verticals"] = {"up": self._up(1.0), "count": 5, "sigma": 0.2}
        cal._tilts.clear()
        self.assertEqual(cal.tilt(pic)["source"], "verticales")  # les verticales de la photo restent devant
        cal.auto[pic]["verticals"] = None
        cal._tilts.clear()
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": True})))  # plus de lecture : réglage à la main
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")
        a.birdeye_tilt_set(pic, read)
        a.birdeye_tilt_set(pic, "null")  # la vue du dessus n'a plus rien pour la photo : la lecture reste
        self.assertEqual(cal.tilt(pic)["source"], "tangage lu sur les raccords")
        self._route(pic, 3.0, 2.0, relief=dict(self.SLOPE_OK, reasons=["relief irrégulier (14 cm)"]))  # relief douteux : pente non fiable
        self.assertEqual(cal.tilt(pic)["source"], "roulis de campagne")
        self._route(pic, 3.0, 2.0, source="RGE ALTI")
        self.assertIsNone(cal.tilt(pic))  # sans fiche ni dévers lisible : rien
        # avec une fiche (profil de campagne), elle prime sur les raccords : même demandés
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self._route(pic, 3.0, 2.0)
        self.assertEqual(cal.tilt(pic)["source"], "route (LiDAR HD) + profil")
        for got, want in zip(cal.tilt(pic)["up"], self._ground_up(3.0, 2.0, pitch=0.2, defect=1.0)):  # +0,2° du profil, pas les +0,45° lus
            self.assertAlmostEqual(got, want, places=4)

    def test_tangage_du_profil_au_rang_6(self):
        """Rang 6 : le tangage du profil de campagne (relatif à la route, + = caméra relevée vers l'avant) s'ajoute faute de tangage lu ;
        0 sans profil (cas inchangé) ; jamais ajouté à un tangage lu (verticales) ; étiquette « tangage … de la campagne »."""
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
        self.assertEqual(json.loads(a.calage_manuel())["pitch_label"], a.pose._pitch_label(a.item))
        cal.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": {"up": self._up(2.0), "count": 5, "sigma": 0.2}, "lidar": None}
        self.assertAlmostEqual(pitch_of(), 0.0, places=6)  # tangage lu (verticales) : rien ajouté
        del cal.auto[pic]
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
        """Fusion profil de campagne + séquence : 1 seule photo verticale sur une séquence avec profil donne un modèle LiDAR, témoin de la confiance
        (la photo, qui a une fiche, ne le retient pas)."""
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
        # p_tgt a une fiche (profil de campagne) : le modèle LiDAR n'est pas pris (décision du 10/12/2026), la photo prend la fiche ou la route seule ;
        # le modèle reste un témoin de la confiance (tilt_sources)
        self.assertNotEqual(a.calibration.tilt("p_tgt")["source"], "lidar")
        self.assertIn("lidar", [x["source"] for x in a.calibration.tilt_sources("p_tgt", 0.0)])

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

    def test_roulis_par_defaut_verticales_et_clics(self):
        """Verticales de la photo (rang 3) : le dévers n'est pas ajouté ; clics à la main + rang 6 : le roulis par défaut sert de repère
        (« clics + roulis de campagne »)."""
        cal, pic = self.app.calibration, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self._lidar(pic, 2.0)
        cal.auto[pic]["verticals"] = {"up": self._up(1.0), "count": 5, "sigma": 0.2}
        cal._tilts.clear()
        self.assertEqual(self._roll_of(pic)[0], "verticales")
        self.assertAlmostEqual(self._roll_of(pic)[1], -1.0, places=6)  # _up(1) : verticale à droite = caméra à droite, roulis véhicule -1
        cal.auto[pic]["verticals"] = None
        cal._tilts.clear()
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))  # un objet à la main, complété par le rang suivant : le roulis par défaut
        self.assertEqual(cal.tilt(pic)["source"], "clics + roulis de campagne")

    def test_calage_manuel_panneau(self):
        """Panneau du calage manuel : rapport, traits numérotés, retrait d'une verticale, aberrantes, purge."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)
        self.assertIsNone(json.loads(a.calage_manuel())["manual"])
        for yaw in (0.0, 70.0, 140.0, 210.0):
            cal.add_vertical(pic, (yaw, -11.3), (yaw, 21.8))
        cal.add_vertical(pic, (35.0, -11.3), (38.0, 21.8))  # tracée de travers
        report = json.loads(a.calage_manuel())["manual"]
        self.assertEqual(report["count"], 5)
        self.assertEqual(report["outliers"], [4])
        a.calage_panel(True, 4, -1)
        marks = [m for m in json.loads(a.viewer_marks()) if m.get("trace")]
        self.assertEqual([(m["label"], m["sel"]) for m in marks], [("1", False), ("2", False), ("3", False), ("4", False), ("5", True)])
        self.assertEqual(marks[4]["trace"], App.CALAGE_COLORS["aberrante"])
        y, p = (marks[0]["points"][6][0], marks[0]["points"][6][1])
        self.assertEqual(a.calage_pick(y, p), 0)  # clic sur le trait 1
        self.assertEqual(a.calage_pick(y + 0.5, p), -1)  # loin de tout trait
        version = a.calibration_version
        a.calage_drop_outliers()
        self.assertEqual(len(cal.verticals[pic]), 4)
        self.assertGreater(a.calibration_version, version)  # recalcul et enregistrement
        a.calage_remove(0)
        self.assertEqual(len(cal.verticals[pic]), 3)
        a.calage_purge_photo()
        self.assertNotIn(pic, cal.verticals)
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))
        cal.add_vertical("p2", (10.0, -11.3), (10.0, 21.8))
        a.calage_purge_all()
        self.assertEqual(cal.verticals, {})
        self.assertIsNone(cal.tilt(pic))

    def test_calage_auto_reinitialiser(self):
        """Panneau : verticales automatiques comptées, « Réinitialiser » les ignore (le LiDAR prend le relais), « Rétablir »."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic)
        up = calibration.up_from_components(1.0, 0.5, 0.0)
        cal.auto[pic] = {"sequence": "s1", "heading": 0.0, "verticals": {"up": list(up), "count": 7, "sigma": 0.2}, "lidar": None}
        info = json.loads(a.calage_manuel())
        self.assertIsNone(info["auto"]["fragile"])  # ancienne entrée, sans indicateurs de qualité
        text, _alert = a.pose._tilt_line()
        self.assertNotIn("fragile", text)
        quality = {"edges": 5, "gap": 200.0, "sigma_pitch": 0.1, "sigma_roll": 0.05, "fragile": True, "fragile_reason": "peu d'arêtes distinctes"}
        cal.set_auto(pic, calibration._auto_entry({**cal.auto[pic], "verticals": {"up": list(up), "count": 7, "sigma": 0.2, **quality}}))
        auto = json.loads(a.calage_manuel())["auto"]
        self.assertEqual((auto["edges"], auto["segments"], auto["gap"], auto["fragile_reason"]), (5, 7, 200.0, "peu d'arêtes distinctes"))
        self.assertIn(", fragile : peu d'arêtes distinctes", a.pose._tilt_line()[0])
        cal.auto[pic]["verticals"] = {"up": list(up), "count": 7, "sigma": 0.2}
        info = json.loads(a.calage_manuel())
        self.assertEqual((info["retained"]["source"], info["auto"]["count"], info["auto"]["available"], info["auto"]["off"]),
                         ("verticales", 7, True, False))
        self.assertAlmostEqual(info["retained"]["pitch"], 1.0, places=2)
        self.assertAlmostEqual(info["retained"]["roll"], -0.5, places=2)  # verticale vue à droite : véhicule penché à gauche
        version = a.calibration_version
        a.calage_auto_off(True)
        self.assertGreater(a.calibration_version, version)
        info = json.loads(a.calage_manuel())
        self.assertTrue(info["auto"]["off"])
        self.assertIsNone(info["retained"])  # ni LiDAR ni roulis par défaut de la campagne ici : rien
        again = calibration.Calibration()
        again.load(json.loads(a.calibration_json()))  # gardé avec le calage
        self.assertEqual(again.auto_off, {pic})
        a.calage_auto_off(False)
        self.assertEqual(json.loads(a.calage_manuel())["retained"]["source"], "verticales")

    def test_ordre_inclinaison_ligne_etat(self):
        """Ligne d'état : la source (réglage à la main de la vue du dessus, roulis par défaut de la campagne seul) et son incertitude."""
        a, pic = self.app, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        a.tilts.pending = lambda p: False
        a.set_mode("tilt")  # en hauteur et en relevé, le calcul automatique n'est pas lancé (test_inclinaison_pas_automatique)
        a.set_active(False)
        text, alert = a.pose._tilt_line()  # verticales pas encore cherchées : pas « non calée »
        self.assertIn("calculée à l'activation de la mesure", text)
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
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False}))
        self.assertTrue(a.pose._tilt_line()[1])  # la route de la vue du dessus, non réglée à la main, ne devient pas l'inclinaison retenue
        self.assertIn("non calée", a.pose._tilt_line()[0])
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True}))
        self.assertEqual(a.pose._tilt_line()[0], "inclinaison calée dans la vue du dessus (à la main) (±0,8°)")

    def test_inclinaison_pas_automatique(self):
        """Hauteur et relevé d'objets : l'inclinaison automatique de la photo n'est lancée ni à l'activation de « Mesure » ni au clic ;
        elle l'est toujours en calage vertical (à la demande). Sans elle, la ligne d'état dit pourquoi et les autres sources servent."""
        a, pic, asked = self.app, "p1", []
        a.tilts.check = lambda item, cal, done=None: asked.append(item["id"])
        a.set_mode("height")
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)  # active la mesure
        a.set_active(True)
        self.aim(pic, self.A)
        self.assertEqual(asked, [])
        text, _ = a.pose._tilt_line()
        self.assertIn("calcul automatique non lancé", a.pose._tilt_reason())
        self.assertEqual([v for n, v in a._lights(pic) if n == "Inclinaison"], ["non"])  # ni « avant » ni attente
        self.assertIn("roulis par défaut de la campagne 2025", text)  # la campagne sert à la place
        a.set_mode("releve")
        a.set_active(True)
        self.assertEqual(asked, [])
        a.set_mode("tilt")  # à la demande : calage vertical
        a.set_active(True)
        self.assertEqual(asked, [pic])
        a.set_mode("height")  # déjà calculée : gardée pour la hauteur
        a.calibration.auto[pic] = {"verticals": {"up": list(self._up(1.0)), "count": 7, "sigma": 0.2}}
        self.assertEqual(a.calibration.tilt(pic)["source"], "verticales")

    def test_mesures_suivent_la_vue_du_dessus(self):
        """Les mesures déjà faites (ici une visée) se recalculent quand la vue du dessus change l'inclinaison de la photo (comme à
        l'arrivée de l'inclinaison automatique) quand elle est réglée à la main, et reprennent leur valeur quand elle la retire."""
        a = self.app
        a.set_mode("height")
        self.show("p1")
        self.aim("p1", self.A)
        sight = lambda: (a.triangulator.sightings[0]["heading"], a.triangulator.sightings[0]["elev"])
        before = sight()
        a.birdeye_tilt_set("p1", json.dumps({"up": self._up(4.0), "sigma": 0.8, "manual": False}))
        self.assertEqual(sight(), before)  # la route de la vue du dessus, non réglée à la main, ne change pas les mesures
        a.birdeye_tilt_set("p1", json.dumps({"up": self._up(4.0), "sigma": 0.8, "manual": True}))
        self.assertNotEqual(sight(), before)
        a.birdeye_tilt_set("p1", "null")
        self.assertEqual(sight(), before)
