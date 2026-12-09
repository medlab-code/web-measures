# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais rapides des calculs propres à l'application (py/web_app.py), sans navigateur ni réseau :
python3 -m unittest discover -s tests (quelques secondes). Pyodide est remplacé par un faux module."""

import csv
import io
import json
import math
import re
import sys
import types
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

for name in ("pyodide", "pyodide.ffi", "pyodide.http"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["pyodide.ffi"].to_js = lambda *a, **k: None
sys.modules["pyodide.http"].pyfetch = None
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "py"))

import web_app
import web_chutes
import web_largeur
import web_pose
import web_profils
import web_tilt
from core import autotilt, calibration, capture, host, precision, roads, triangulation

HOST = {name: getattr(host, name) for name in host.SERVICES}  # cœur sans hôte : pas de réseau, calcul immédiat

App = web_app.App
Chutes = web_chutes.Chutes
Pose = web_pose.Pose
app = Chutes()  # seulement les constantes de la classe


def _chutes(**host):
    """Composant Chutes muni d'un hôte minimal (self.app) pour les essais hors Session."""
    defaults = {"item": None, "quality": None, "notify": lambda: None, "status": lambda: None,
                "_axis": lambda *a: None, "tool": types.SimpleNamespace(camera_height=2.0)}
    return Chutes(types.SimpleNamespace(**(defaults | host)))


def crossings(z, width=3.0, along=(-10, -5, 0, 5, 10), between=None):
    """Travers d'une plateforme de ±width m tous les 0,5 m, altitude z(x, le long) ; x positif à droite."""
    drawn = []
    for a in along:
        for name, sign in (("gauche", -1), ("droit", 1)):
            offsets = [k * 0.5 for k in range(int(width / 0.5) + 1)]
            drawn.append({"le_long": a, "cote": name, "bord": width, "separateur": between if sign == 1 else None,
                          "points": [[o, z(sign * o, a)] for o in offsets]})
    return drawn


class LongueurCarte(unittest.TestCase):
    """Longueurs mesurées sur la vue du dessus : liste des résultats, effacement, retour, export."""

    def test_cycle(self):
        a = App(lambda *args: None)
        a.set_mode("carte")
        self.assertEqual((a.mode, a.map_mode, a._can_undo()), ("tri", True, False))
        a.add_map_length(5.0, 47.0, 5.0001, 47.0, 7.6, 0.38, "p,q")
        a.add_map_length(5.0, 47.0, 5.0, 47.0001, 11.1, 0.56, "p")
        first_export = a.export_geojson()
        rows = [r for r in json.loads(a.results()) if r["kind"] == "longueur"]
        self.assertEqual([r["text"] for r in rows], ["↔ 7,60 m ± 0,38 m (carte)", "↔ 11,10 m ± 0,56 m (carte)"])
        a.set_comment("longueur", 1, "bord à bord")
        records = [attrs for _, attrs in a._records() if attrs["type"].startswith("longueur")]
        self.assertEqual([(r["valeur_m"], r["photo_ref"], r["commentaire"]) for r in records], [(7.6, "p", ""), (11.1, "p", "bord à bord")])
        with mock.patch("web_app.datetime") as dt:
            dt.now.return_value.isoformat.return_value = "2099-01-01T00:00:00"
            self.assertEqual([r["date_mesure"] for _, r in a._records()],
                             [f["properties"]["date_mesure"] for f in json.loads(first_export)["features"]])
        self.assertIn("longueur sur la carte", a.export_csv())
        self.assertEqual(sum(f["properties"]["label"] == "7,60 m" for f in json.loads(a.map_geojson())["features"]), 1)
        a.undo()  # Effacer : la dernière
        self.assertEqual([v["valeur_m"] for v in a.map_lengths], [7.6])
        a.redo()  # Refaire
        self.assertEqual(len(a.map_lengths), 2)
        a.add_map_length(5.0, 47.0, 5.001, 47.0, 75.8, None, "")  # bout hors de la vue : fond de carte seul
        self.assertEqual(json.loads(a.results())[-1]["text"], "↔ 75,80 m hors vue (carte)")
        self.assertEqual([(attrs["type"], attrs["incert_m"]) for _, attrs in a._records()][-1],
                         ("longueur sur la carte (hors vue du dessus)", None))
        a.undo()
        a.delete_result("longueur", 0)
        self.assertEqual([v["valeur_m"] for v in a.map_lengths], [11.1])
        a.clear_all()
        self.assertEqual((a.map_lengths, a.has_results()), ([], False))


class SurfaceCarte(unittest.TestCase):
    """Surface tracée sur la carte (App.add_map_area) : un carré de 10 m de côté."""

    def test_carre(self):
        a = App(lambda *args: None)
        a.set_mode("carte")
        lon, lat = 5.0, 47.0
        x, y = triangulation._geographic(10.0, 0.0, lon, lat), triangulation._geographic(10.0, 10.0, lon, lat)
        z = triangulation._geographic(0.0, 10.0, lon, lat)
        a.add_map_area(json.dumps([[lon, lat], list(x), list(y), list(z)]))
        row = next(r for r in json.loads(a.results()) if r["kind"] == "longueur")
        self.assertEqual(row["text"], "▱ 100,0 m² (carte)")
        (ends, attrs), = [rec for rec in a._records() if rec[1]["type"] == "surface sur la carte"]
        self.assertEqual((attrs["surface_m2"], attrs["valeur_m"], ends[0], ends[-1]), (100.0, 40.0, ends[0], ends[0]))
        self.assertIn("100,0 m²", [f["properties"]["label"] for f in json.loads(a.map_geojson())["features"]])
        a.undo()
        self.assertEqual(a.map_lengths, [])


class ExportCsv(unittest.TestCase):
    """Export CSV des mesures (App.export_csv) : colonnes lieu et lien_photo en fin de tableau."""

    def test_lieu_et_lien_photo(self):
        a = App(lambda *args: None)
        lon, lat = 5.041234, 47.321987
        a.add_nose_width(lon, lat, 5.0413, 47.3220, 6.8, 0.12, "photo-uuid-1", "vue du dessus")
        a.add_map_area(json.dumps([[5.0, 47.0], [5.0001, 47.0], [5.0001, 47.0001]]))

        old_api = host.api_url
        try:
            host.api_url = "https://api.panoramax.xyz/api"
            places = json.dumps({f"{lon:.5f},{lat:.5f}": "D905 – PR 12 +0100 ; Semur-en-Auxois"})
            rows = list(csv.reader(io.StringIO(a.export_csv(places), newline=""), delimiter=";"))
            header = rows[0]
            self.assertEqual(header[-2:], ["lieu", "lien_photo"])
            i_lieu, i_lien = header.index("lieu"), header.index("lien_photo")
            self.assertEqual(rows[1][i_lieu], "D905 – PR 12 +0100 ; Semur-en-Auxois")
            self.assertEqual(rows[1][i_lien], "https://api.panoramax.xyz/#focus=pic&pic=photo-uuid-1")
            self.assertEqual((rows[2][i_lieu], rows[2][i_lien]), ("", ""))

            host.api_url = "https://panoramax.ign.fr/api"
            rows_ign = list(csv.reader(io.StringIO(a.export_csv(), newline=""), delimiter=";"))
            self.assertEqual(rows_ign[1][i_lien], "https://panoramax.ign.fr/#focus=pic&pic=photo-uuid-1")
            self.assertEqual(rows_ign[1][i_lieu], "")
        finally:
            host.api_url = old_api


class LargeurVisionneuse(unittest.TestCase):
    """« Valider la mesure » de la largeur dans la visionneuse (App.add_nose_width) : gardée avec les longueurs, hors du mode carte."""

    def test_garder(self):
        a = App(lambda *args: None)
        a.add_nose_width(5.0, 47.0, 5.0001, 47.0, 7.4, 0.1, "photo-1", "vue du dessus")
        self.assertEqual([r["text"] for r in json.loads(a.results()) if r["kind"] == "longueur"], ["↔ 7,40 m ± 0,10 m (visionneuse)"])
        (ends, attrs), = a._records()
        self.assertEqual((attrs["type"], attrs["valeur_m"], attrs["photo_ref"], attrs["inclinaison_source"], len(ends)),
                         ("largeur dans la visionneuse", 7.4, "photo-1", "vue du dessus", 2))
        self.assertTrue(a.has_results())
        a.clear_all()
        self.assertEqual((a.map_lengths, a.has_results()), ([], False))

    def test_annuler_retablir(self):
        a = App(lambda *args: None)
        a.add_map_length(5.0, 47.0, 5.001, 47.0, 70.0, 0.5, "photo-0") if hasattr(a, "add_map_length") else a.map_lengths.append(
            {"ends": [[5.0, 47.0], [5.001, 47.0]], "valeur_m": 70.0, "incert_m": 0.5, "photos": "photo-0", "commentaire": ""})
        a.add_nose_width(5.0, 47.0, 5.0001, 47.0, 7.4, 0.1, "photo-1")
        texts = lambda: [r["text"] for r in json.loads(a.results()) if r["kind"] == "longueur" and "visionneuse" in r["text"]]
        a.set_nose_tool(False)
        self.assertEqual(len(a.map_lengths), 2)
        a.set_nose_tool(True)
        self.assertTrue(json.loads(a.state())["can_undo"])
        a.undo()
        self.assertEqual((texts(), len(a.map_lengths), a.nose_widths()), ([], 1, 0))
        self.assertFalse(json.loads(a.state())["can_undo"])
        a.redo()
        self.assertEqual((len(texts()), len(a.map_lengths), a.nose_widths()), (1, 2, 1))


class VueDessus(unittest.TestCase):
    """Pose de la photo pour la vue du dessus (App.birdeye_pose)."""

    def app_on(self, field_of_view):
        class Cal:
            auto: ClassVar[dict] = {}
            auto_off: ClassVar[set] = set()
            position = staticmethod(lambda *a: None)
            pose = staticmethod(lambda *a: {"offset": 1.5})
            tilt = staticmethod(lambda pic, photo_only=False: {"up": (0.0, 0.1, 0.99), "sigma": 0.2})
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
        self.assertEqual((low["id"], low["height"], low["roll"]), ("cd21-2025-renault-clio5-blanche", 1.93, 1.0))
        self.assertEqual((high["id"], high["height"], high["roll"], high["height_sigma"], high["roll_sigma"]), ("cd21-2025-renault-captur-bleu", 2.07, 1.0, 0.04, 1.0))
        self.assertEqual(a._mount_height(photo(Pose.FLEET_PRODUCER, "2025-06-23T12:39:00Z")), (1.93, 0.04))
        self.assertEqual(a._fleet_mount(photo(Pose.FLEET_PRODUCER, "2025-06-24T00:00:00Z")), 2.07)
        for producer, date in (("autre", "2025-07-03T10:53:25Z"), (Pose.FLEET_PRODUCER, "2024-12-31T23:00:00Z"), (Pose.FLEET_PRODUCER, "2026-06-12T00:00:00Z")):
            self.assertIsNone(web_profils.profile_of(photo(producer, date)))
        self.assertIsNone(web_profils.profile_of({}))
        p26 = web_profils.profile_of(photo(Pose.FLEET_PRODUCER, "2026-06-11T08:00:00Z"))  # fiche 2026 (Renault Clio 5 blanche, fin exclue au 12/06)
        self.assertEqual((p26["id"], p26["height"]), ("cd21-2026-renault-clio5-blanche", 1.93))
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
        self.assertEqual(json.loads(a.birdeye_pose())["mount"], 2.07)  # monture d'après la date, hors pont aussi
        # second véhicule dès le 24/06/2025 (hauteur lue 2,04 m le 25/06 : f533e240-7d37-40ef-babc-1d37140dc5d2, 2,10 m le 27/06)
        for date, mount in (("2025-06-23T12:39:00Z", 1.93), ("2025-06-24T12:12:00Z", 2.07), ("2025-06-25T09:34:30Z", 2.07)):
            a.item["properties"]["datetime"] = date
            self.assertEqual(json.loads(a.birdeye_pose())["mount"], mount, date)

    def test_butee_zone_mesurable(self):
        """Option « Limiter à la zone mesurable » : la pose donne la butée lointaine de la droite de largeur (une seule source, Largeur._nose_range) :
        nez du véhicule selon la monture plus NOSE_FAR_DEFAULT sans photo suivante connue ; voisines comprises."""
        a = self.app_on(360)
        pose = json.loads(a.birdeye_pose())
        self.assertEqual(pose["width_depth"], round(web_largeur.NOSE_DISTANCE_DEFAULT + web_largeur.NOSE_FAR_DEFAULT, 2))
        self.assertEqual(pose["width_depth"], round(a.largeur._nose_range(a.pose._fleet_mount(a.item))[1], 2))
        self.assertEqual([n["width_depth"] for n in pose["neighbours"]], [pose["width_depth"]])
        self.assertEqual(pose["width_reach"], web_largeur.NOSE_REACH)  # portée latérale de la droite, même source
        a.item["providers"] = [{"id": Pose.FLEET_PRODUCER, "roles": ["producer"]}]
        a.item.setdefault("properties", {})["datetime"] = "2025-07-07T05:56:32Z"  # monture de 2,07 m : nez à 4,8 m
        self.assertEqual(json.loads(a.birdeye_pose())["width_depth"], round(4.8 + web_largeur.NOSE_FAR_DEFAULT, 2))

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
                         [(1.93, 0.04), (2.07, 0.04)])
        self.assertEqual(pose_on("2024-05-28T05:40:22Z")["height"], 2.1)
        low, high = pose_on("2025-05-28T05:40:22Z"), pose_on("2025-07-07T05:56:32Z")  # montures et profil transmis à la vue (src/dessus.js)
        self.assertEqual((low["mounts"], low["mount_sigma"], low["profile"]["id"]), ([1.9, 1.93, 2.04, 2.07], 0.04, "cd21-2025-renault-clio5-blanche"))  # dont 1,90 et 2,04 : fiches par séquence
        self.assertEqual(high["profile"]["label"], "CD21 2025, Renault Captur bleu")
        self.assertIsNone(pose_on("2024-05-28T05:40:22Z")["profile"])
        p26 = pose_on("2026-06-11T08:00:00Z")  # fiche 2026 : sigma de la fiche (0,05) ; hors campagne connue : le plus grand du producteur
        self.assertEqual((p26["height"], p26["mount_sigma"], p26["profile"]["id"]), (1.93, 0.05, "cd21-2026-renault-clio5-blanche"))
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
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False: None)
        a.pose.birdeye_loose = {"p": res["loose"]}
        pose = json.loads(a.birdeye_pose())
        self.assertEqual((pose["up"], pose["sigma"]), ([0.0, -0.052, 0.9986], 0.42))
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False: {"up": (0.0, -0.016, 0.9999), "sigma": 0.5})  # relais par le terrain
        self.assertEqual(json.loads(a.birdeye_pose())["sigma"], 0.42)
        a.calibration.tilt = staticmethod(lambda pic, photo_only=False: {"up": (0.0, 0.0, 1.0), "sigma": 0.2})  # calage plus sûr : gardé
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


class BordsChausseesSeparees(unittest.TestCase):
    """Route à chaussées séparées : chaque profil porte l'axe de l'autre chaussée de son côté (autre_axe), pour borner le bord ; il valait celui du dernier travers lu, pour tous."""

    def test_autre_axe_par_travers(self):
        lon, lat = 5.0, 47.0
        calc = _chutes()

        def terrain(points, done):  # plat, séparateur surélevé de 4 à 7 m, talus au-delà de l'autre chaussée
            local = [web_app.triangulation._local(p[0], p[1], lon, lat) for p in points]
            done([(0.2 if 4.0 < x < 7.0 else 0.0) - 0.5 * max(0.0, abs(x - 5.5) - 12.0) for x, _ in local],
                 web_app.triangulation.LIDAR_NAME, None)
        calc._terrain = terrain
        key = ("photo", 10, True)
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 6.0, 0.0, lon, lat,
                            twin=[([(11.0, -200.0), (11.0, 200.0)], 7.0)])
        profils = calc.edges[key]["profile"]["profils"]
        twin_side = [e for e in profils if e["separateur"]]
        other_side = [e for e in profils if not e["separateur"]]
        self.assertTrue(twin_side and other_side)
        self.assertTrue(all(e["autre_axe"] == 11.0 for e in twin_side), sorted({e["autre_axe"] for e in twin_side}))
        self.assertTrue(all(e["autre_axe"] is None for e in other_side))


class BordsMain(unittest.TestCase):
    """Bords recalés à la main (App.use_manual_edges) : relus sans relire le terrain, et primant sur le relief."""

    def calc(self):
        lon, lat = 5.0, 47.0
        calc = _chutes()
        self.reads = []

        def terrain(points, done):  # plat jusqu'à 6 m de l'axe, puis talus à 50 %
            self.reads.append(1)
            local = [web_app.triangulation._local(p[0], p[1], lon, lat) for p in points]
            done([-0.5 * max(0.0, abs(x) - 6.0) for x, _ in local], web_app.triangulation.LIDAR_NAME, None)
        calc._terrain = terrain
        key = ("photo", 17, False)
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 6.0, 0.0, lon, lat)
        return calc, key

    def test_bord_a_la_main(self):
        calc, key = self.calc()
        before = calc.edges[key]["profile"]
        self.assertEqual(before["manuel"], [])
        calc.use_manual_edges(json.dumps(before["repere"]), json.dumps({"droit": 8.0, "gauche": 5.0}))
        after = calc.edges[key]["profile"]
        self.assertEqual(after["manuel"], ["droit", "gauche"])
        for cote, bord in (("droit", 8.0), ("gauche", 5.0)):
            entries = [e for e in after["profils"] if e["cote"] == cote]
            self.assertTrue(entries and all(e["bord"] == bord and e["manuel"] for e in entries), cote)
        # la plateforme et la chute se relisent depuis les nouveaux bords : chute plus faible, le talus ayant déjà descendu de 1 m
        self.assertLess(after["resultats"]["droit"]["chute"][0], before["resultats"]["droit"]["chute"][0])
        self.assertEqual(len(self.reads), 1)  # sans relire le terrain
        # bords automatiques : retour aux bords calculés
        calc.use_manual_edges(json.dumps(before["repere"]), "{}")
        back = calc.edges[key]["profile"]
        self.assertEqual(back["manuel"], [])
        self.assertTrue(all(abs(e["bord"] - 6.0) <= 1.0 and not e["manuel"] for e in back["profils"] if e["cote"] == "droit"))
        self.assertEqual(back["profils"], before["profils"])
        self.assertEqual(len(self.reads), 1)

    def test_accotements(self):
        """Accotement : 3 m depuis le bord par défaut, largeur recalée à la main gardée si le bord bouge, remise à zéro avec les bords."""
        calc, key = self.calc()
        before = calc.edges[key]["profile"]
        frame = json.dumps(before["repere"])
        self.assertEqual(before["accotements"], {"gauche": {"largeur": 3.0, "manuel": False}, "droit": {"largeur": 3.0, "manuel": False}})
        calc.use_manual_shoulders(frame, json.dumps({"droit": 1.25}))
        after = calc.edges[key]["profile"]
        self.assertEqual(after["accotements"], {"gauche": {"largeur": 3.0, "manuel": False}, "droit": {"largeur": 1.25, "manuel": True}})
        self.assertEqual(after["resultats"], before["resultats"])  # repère dessiné : aucune mesure ne change
        self.assertEqual(len(self.reads), 1)  # sans relire le terrain
        calc.use_manual_edges(frame, json.dumps({"droit": 8.0}))  # le bord bouge : l'accotement garde sa largeur
        moved = calc.edges[key]["profile"]
        self.assertEqual(moved["accotements"]["droit"], {"largeur": 1.25, "manuel": True})
        self.assertEqual(moved["manuel"], ["droit"])
        with self.assertRaises(ValueError):
            calc.use_manual_shoulders(frame, json.dumps({"gauche": 0.05}))
        calc.use_manual_edges(frame, "{}")  # bords automatiques : accotements à 3 m aussi
        back = calc.edges[key]["profile"]
        self.assertEqual(back["manuel"], [])
        self.assertEqual(back["accotements"], before["accotements"])

    def test_talus_recale(self):
        """Talus recalé : dévers entre le haut et le pied imposés (m depuis le bord), une seule pente, chute inchangée, suit le bord, remis à zéro avec les bords."""
        calc, key = self.calc()
        before = calc.edges[key]["profile"]
        frame = json.dumps(before["repere"])
        auto = before["resultats"]["droit"]["devers"]
        self.assertEqual(before["talus_manuels"], [])
        self.assertFalse(auto[9])
        self.assertGreater(auto[4], 2.0)  # talus calculé : tout le versant
        calc.use_manual_talus(frame, json.dumps({"droit": {"haut": 0.5, "pied": 2.5}}))
        after = calc.edges[key]["profile"]
        dev = after["resultats"]["droit"]["devers"]
        self.assertEqual(after["talus_manuels"], ["droit"])
        self.assertTrue(dev[9])
        self.assertEqual((dev[1], dev[3], dev[6]), (0.5, 2.5, []))
        self.assertAlmostEqual(dev[0], 0.5, places=2)  # 1 m de dénivelé sur 2 m
        self.assertAlmostEqual(dev[4], 1.0, places=2)
        self.assertEqual(dev[2], auto[2])  # même travers
        self.assertAlmostEqual(dev[7] - dev[8], 1.0, places=2)
        self.assertEqual(after["resultats"]["droit"]["chute"], before["resultats"]["droit"]["chute"])
        self.assertEqual(after["resultats"]["gauche"], before["resultats"]["gauche"])  # l'autre côté reste calculé
        self.assertEqual(len(self.reads), 1)  # sans relire le terrain
        calc.use_manual_edges(frame, json.dumps({"droit": 8.0}))  # le bord bouge : haut et pied le suivent
        moved = calc.edges[key]["profile"]["resultats"]["droit"]["devers"]
        self.assertEqual((moved[1], moved[3], moved[9]), (0.5, 2.5, True))
        self.assertLess(moved[7], dev[7])  # altitude du haut relue 2 m plus loin
        for bad in ({"haut": -1, "pied": 2}, {"haut": 1, "pied": 1.05}, {"haut": 1, "pied": 99}):
            with self.assertRaises(ValueError):
                calc.use_manual_talus(frame, json.dumps({"gauche": bad}))
        with self.assertRaises(ValueError):  # dans la portée mais hors du terrain lu : refusé, état et résultat inchangés
            calc.use_manual_talus(frame, json.dumps({"gauche": {"haut": 1, "pied": 15}}))
        self.assertNotIn("gauche", calc.taluses.get(tuple(tuple(p) for p in before["repere"]), {}))
        self.assertEqual(calc.edges[key]["profile"]["resultats"]["droit"]["devers"], moved)
        self.assertFalse(calc.edges[key]["profile"]["resultats"]["gauche"]["devers"][9])
        calc.use_manual_edges(frame, "{}")  # bords automatiques : talus calculés
        back = calc.edges[key]["profile"]
        self.assertEqual(back["talus_manuels"], [])
        self.assertEqual(back["resultats"], before["resultats"])

    def test_lecture_d_une_largeur_perimee_jetee(self):
        """Réglette changée pendant la lecture du terrain : la lecture arrivée après est jetée (pas de calcul inutile, rien de gardé)."""
        lon, lat = 5.0, 47.0
        calc = _chutes()
        calc.edges_asked = {"photo": (30.0, Chutes.EDGE_ALONG)}
        calc._terrain = lambda points, done: done([0.0] * len(points), web_app.triangulation.LIDAR_NAME, None)
        calc._compute_edges(("photo", 17, False), [(0.0, -200.0), (0.0, 200.0)], 200.0, 6.0, 0.0, lon, lat)
        self.assertNotIn(("photo", 17, False), calc.edges)
        calc.edges_asked["photo"] = (17.0, Chutes.EDGE_ALONG)  # distance redemandée : lue et gardée
        calc._compute_edges(("photo", 17, False), [(0.0, -200.0), (0.0, 200.0)], 200.0, 6.0, 0.0, lon, lat)
        self.assertIn("profile", calc.edges[("photo", 17, False)])

    def test_bords_trop_proches(self):
        calc, key = self.calc()
        frame = json.dumps(calc.edges[key]["profile"]["repere"])
        calc.use_manual_edges(frame, json.dumps({"gauche": 0.05, "droit": 0.05}))  # exactement 0,10 m : accepté
        for bad in ({"gauche": 0.04, "droit": 0.05}, {"droit": -1.0}):
            with self.assertRaises(ValueError, msg=bad):
                calc.use_manual_edges(frame, json.dumps(bad))


class BordsTalus(unittest.TestCase):
    """Bord, chute et dévers sur des talus de géométrie connue (App._compute_edges, terrain synthétique sans bruit) : le bord
    tombait 0,5 m avant la rupture (fenêtre de 1 m qui la voit avant d'y arriver), le dévers comptait le plat du haut et du
    fond (talus à 50 % lu à 33 %)."""

    def profile(self, start, slope, depth, kerb=0.0):
        """Plat jusqu'à start m de l'axe, marche de kerb m, talus de pente slope sur depth m de haut, puis fond plat."""
        lon, lat = 5.0, 47.0
        calc = _chutes()

        def z(x):
            a = abs(x)
            return 0.0 if a <= start else -kerb - min(depth, (a - start) * slope)
        calc._terrain = lambda points, done: done(
            [z(web_app.triangulation._local(p[0], p[1], lon, lat)[0]) for p in points], web_app.triangulation.LIDAR_NAME, None)
        key = ("photo", 14, False)  # réglette depuis le milieu : 10 m au-delà des bords à ±4 m
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 8.0, 0.0, lon, lat)
        profile = calc.edges[key]["profile"]
        bord = next(e for e in profile["profils"] if e["cote"] == "droit" and e["le_long"] == 0)["bord"]
        return bord, profile["resultats"]["droit"]

    def test_bord_a_la_rupture(self):
        for start, slope, depth in ((4.0, 0.5, 1.0), (4.0, 0.2, 1.0), (4.0, 1.0, 2.0), (4.5, 0.5, 3.0)):
            bord, _ = self.profile(start, slope, depth)
            self.assertAlmostEqual(bord, start, delta=0.01, msg=(start, slope, depth))
        for start in (4.1, 4.25, 4.4):  # entre deux points (pas de 0,5 m) : le dernier point de la chaussée
            bord, _ = self.profile(start, 0.5, 1.0)
            self.assertAlmostEqual(bord, 4.0, delta=0.01, msg=start)

    def test_bordure(self):
        bord, r = self.profile(4.0, 0.5, 1.0, kerb=0.15)
        self.assertAlmostEqual(bord, 4.0, delta=0.01)
        self.assertAlmostEqual(r["chute"][0], 1.15, delta=0.01)

    def test_devers_du_talus(self):
        for slope, depth in ((0.5, 1.0), (0.2, 1.0), (1.0, 2.0), (0.5, 3.0)):
            _, r = self.profile(4.0, slope, depth)
            self.assertAlmostEqual(r["chute"][0], depth, delta=0.01)
            self.assertAlmostEqual(r["devers"][0], slope, delta=0.02, msg=(slope, depth))
            self.assertAlmostEqual(r["devers"][4], depth, delta=0.05)  # hauteur du talus (pied à EDGE_FLAT près)
            self.assertFalse(r["devers"][5])

    # D70, photo 7af95369-e007-4f15-b189-a908a82a78c7, côté droit, coupe de la photo (MNT LiDAR HD, du bord à +2 m, tous les 0,5 m) :
    # versant boisé de 55 à 60 %, plus raide vers le bas (pointe à 148 % sur 1 m), au-dessus du ruisseau qui passe sous la route
    D70_VERSANT = (319.83, 319.83, 319.81, 319.77, 319.76, 319.74, 319.7, 319.65, 319.65, 319.54, 319.47, 319.37, 319.36, 319.09,
                   319.09, 318.78, 318.4, 317.77, 317.44, 317.09, 317.09, 316.56, 316.19, 315.88, 315.2, 315.2, 314.83, 314.55, 314.27,
                   313.97, 313.4, 313.4, 313.04, 312.5, 312.23, 311.93, 311.29, 310.13, 310.13, 308.97, 309.02, 309.0, 309.02, 309.05,
                   309.0, 309.0, 308.98, 308.96, 309.14)

    def talus(self, ground):
        """Talus (dévers, parties) du côté droit d'un terrain z(x) dont le bord de chaussée est à 4 m (plat avant)."""
        res = edges_on(lambda x, y: ground(x), zone=30)
        r = res["profile"]["resultats"]["droit"]
        return r["devers"], r["chute"]

    def test_talus_en_deux_parties(self):  # le haut du talus au bord, non à +12 m ; deux pentes nettes
        def ground(x):
            k = (x - 4.0) / 0.5
            return 319.83 if k <= 0 else self.D70_VERSANT[min(int(k), len(self.D70_VERSANT) - 1)] if k >= len(self.D70_VERSANT) - 1 else (
                self.D70_VERSANT[int(k)] + (self.D70_VERSANT[int(k) + 1] - self.D70_VERSANT[int(k)]) * (k - int(k)))
        devers, chute = self.talus(ground)
        self.assertAlmostEqual(chute[0], 10.9, delta=0.2)
        self.assertLess(devers[1], 4.0)  # haut du talus : près du bord (était à 12 m)
        self.assertAlmostEqual(devers[4], chute[0], delta=0.6)  # même hauteur que la chute
        self.assertAlmostEqual(devers[0], 0.64, delta=0.04)  # pente d'ensemble hauteur / distance (était 89 %)
        first, second = devers[6]
        self.assertAlmostEqual(first[0], 0.45, delta=0.1)
        self.assertGreater(second[0], 0.75)
        self.assertGreater(second[0], 1.8 * first[0])
        self.assertAlmostEqual(first[1], devers[1], delta=0.01)
        self.assertAlmostEqual(first[2], second[1], delta=0.01)
        self.assertAlmostEqual(second[2], devers[3], delta=0.01)
        self.assertAlmostEqual(first[3] + second[3], devers[4], delta=0.01)
        self.assertAlmostEqual(first[6], devers[7], delta=0.01)  # altitudes : du haut du talus au pied, par parties jointives
        self.assertAlmostEqual(first[7], second[6], delta=0.01)
        self.assertAlmostEqual(second[7], devers[8], delta=0.01)

    def test_talus_simple_une_seule_partie(self):  # 52 % (côté gauche de la même photo) : une pente, valeur inchangée
        devers, _ = self.talus(lambda x: -0.52 * (x - 4.0) if 4.0 < x < 18.0 else 0.0 if x <= 4.0 else -7.28)
        self.assertAlmostEqual(devers[0], 0.52, delta=0.02)
        self.assertEqual(devers[6], [])

    def test_talus_bruite_sans_rupture(self):  # bruit du MNT (±5 cm) sur une pente régulière : pas de découpage
        noise = [0.04, -0.05, 0.02, -0.03, 0.05, -0.02, 0.0, 0.03, -0.05, 0.04, -0.01, 0.02, -0.04, 0.05, -0.03, 0.01, 0.03, -0.02]
        devers, _ = self.talus(lambda x: -0.55 * (x - 4.0) + noise[int((x - 4.0) / 0.5) % len(noise)] if 4.0 < x < 16.0
                               else 0.0 if x <= 4.0 else -6.6)
        self.assertAlmostEqual(devers[0], 0.55, delta=0.05)
        self.assertEqual(devers[6], [])

    def test_devers_avec_altitudes_du_haut_et_du_pied(self):  # #93 (c) : la page trace la droite avec ces altitudes, sans relire le travers
        _, r = self.profile(4.0, 0.5, 3.0)
        self.assertAlmostEqual(r["devers"][7], 0.0, delta=0.01)  # haut du talus : le plat de la chaussée
        self.assertAlmostEqual(r["devers"][8], -3.0, delta=0.05)  # pied : le fond
        devers, _ = self.talus(lambda x: -0.52 * (x - 4.0) if 4.0 < x < 18.0 else 0.0 if x <= 4.0 else -7.28)
        self.assertAlmostEqual(devers[7] - devers[8], devers[4], delta=0.01)  # hauteur = écart des altitudes
        for k in (7, 8):
            self.assertIsNotNone(devers[k])

    def test_mur(self):  # mur de 2 m (P18) : paroi quasi verticale, pas de pourcentage
        _, r = self.profile(4.0, 20.0, 2.0)
        self.assertAlmostEqual(r["chute"][0], 2.0, delta=0.01)
        self.assertTrue(r["devers"][5])


def edges_on(z, width=8.0, twin=None, zone=14, axis_x=None, ends=([], None, []), along=None, quality=None, rtk=()):  # zone depuis le milieu : 10 m au-delà de bords à ±4 m
    """Bords (App._compute_edges) sur un terrain synthétique z(x, y), en m : x vers la droite de la photo, y le long de la
    route (photo en y = 0) ; axe BD TOPO en x = 0, profil depuis l'axe ; axis_x : axe en x = axis_x, profil depuis la
    caméra (séquence RTK), en x = 0 ; twin : autre chaussée [(ligne, largeur)] ; along : coupes retenues (toutes par défaut) ;
    quality : vérification de la séquence (écart RTK − sol : « height ») ; rtk : [(x, y, altitude NGF)] des photos de la séquence.
    Rend self.edges[clé]."""
    lon, lat = 5.0, 47.0
    calc = _chutes(quality=quality)
    calc._terrain = lambda points, done: done(
        [z(*web_app.triangulation._local(p[0], p[1], lon, lat)) for p in points], web_app.triangulation.LIDAR_NAME, None)
    key = ("photo", zone, axis_x is not None) + ((tuple(along),) if along else ())
    ax = axis_x or 0.0
    calc._compute_edges(key, [(ax, -200.0), (ax, 200.0)], 200.0, width, 0.0, lon, lat, twin=twin, ends=ends, rtk=rtk)
    return calc.edges[key]


class CoupesRetenues(unittest.TestCase):
    """Options avancées du profil : coupes à ±5 et ±10 m retenues (App.set_edge_along). Une coupe écartée n'est ni lue ni dessinée
    et n'entre dans aucun résultat : sans les coupes à ±10 m, chute, dévers et plateforme ne dépendent plus d'elles."""

    @staticmethod
    def scene(x, y):
        """Route de 8 m, bords à ±4 m. Coupes à moins de 9 m de la photo : dévers de 2 %, fossé de 1 m ; coupes à ±10 m : dévers
        de 6 %, fossé de 2 m (talus à 50 % des deux côtés)."""
        far = abs(y) >= 9.0
        dev, depth = (0.06, 2.0) if far else (0.02, 1.0)
        a = abs(x)
        edge = -dev * math.copysign(4.0, x)
        return -dev * x if a <= 4.0 else edge - min(depth, (a - 4.0) * 0.5)

    def test_chute_sans_les_coupes_a_10_m(self):
        everything = edges_on(self.scene)["profile"]
        self.assertEqual(sorted({e["le_long"] for e in everything["profils"]}), [-10.0, -5.0, 0.0, 5.0, 10.0])
        self.assertEqual(everything["coupes"], [-10.0, -5.0, 0.0, 5.0, 10.0])
        self.assertAlmostEqual(everything["resultats"]["droit"]["chute"][0], 2.0, delta=0.05)  # fossé des coupes à ±10 m
        self.assertEqual(abs(everything["resultats"]["droit"]["chute"][3]), 10.0)
        near = edges_on(self.scene, along=(-5.0, 0.0, 5.0))["profile"]
        self.assertEqual(sorted({e["le_long"] for e in near["profils"]}), [-5.0, 0.0, 5.0])
        self.assertAlmostEqual(near["resultats"]["droit"]["chute"][0], 1.0, delta=0.05)  # plus rien de ±10 m
        self.assertLessEqual(abs(near["resultats"]["droit"]["chute"][3]), 5.0)

    def test_plateforme_sans_les_coupes_a_10_m(self):
        self.assertEqual(edges_on(self.scene)["profile"]["plateforme"]["type"], "indetermine")  # 2 % et 6 % : travers trop différents
        near = edges_on(self.scene, along=(-5.0, 0.0, 5.0))["profile"]["plateforme"]
        self.assertEqual(near["type"], "sens")
        self.assertAlmostEqual(near["pente"], 2.0, delta=0.1)

    def test_coupe_de_la_photo_seule(self):  # moins de 3 travers : le dévers reste calculé, depuis les travers retenus
        res = edges_on(self.scene, along=(0.0,))
        self.assertEqual({e["le_long"] for e in res["profile"]["profils"]}, {0.0})
        self.assertEqual(res["profile"]["plateforme"]["type"], "sens")
        self.assertAlmostEqual(res["profile"]["resultats"]["droit"]["chute"][0], 1.0, delta=0.05)
        self.assertIn("±0 m", res["title"])

    def test_choix_des_coupes(self):
        calc = _chutes(item={"id": "photo"})
        calc.edge_zone = 10.0
        calc.edge_along = Chutes.EDGE_ALONG
        calc.set_edge_along("[-5, 5]")  # la coupe de la photo est toujours gardée
        self.assertEqual(calc.edge_along, (-5.0, 0.0, 5.0))
        self.assertTrue(calc.edges_ready())
        calc.request_edges()
        self.assertFalse(calc.edges_ready())
        calc.set_edge_along("[-10, -5, 0, 5, 10]")  # coupes changées : le calcul est à refaire
        self.assertTrue(calc.edges_ready())
        with self.assertRaises(ValueError):
            calc.set_edge_along("[7]")

    def test_lecture_perimee_jetee_si_coupes_changees(self):
        lon, lat = 5.0, 47.0
        calc = _chutes()
        calc.edges_asked = {"photo": (17.0, (0.0,))}  # coupes demandées depuis : cette lecture est périmée
        calc._terrain = lambda points, done: done([0.0] * len(points), web_app.triangulation.LIDAR_NAME, None)
        key = ("photo", 17, False, Chutes.EDGE_ALONG)
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 6.0, 0.0, lon, lat)
        self.assertNotIn(key, calc.edges)

    def test_bords_a_la_main_gardes(self):  # bord recalé : il reste, plateforme et chute sont refaites avec les coupes retenues
        lon, lat = 5.0, 47.0
        calc = _chutes()
        calc._terrain = lambda points, done: done(
            [self.scene(*web_app.triangulation._local(p[0], p[1], lon, lat)) for p in points], web_app.triangulation.LIDAR_NAME, None)
        key = ("photo", 14, False, (-5.0, 0.0, 5.0))
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 8.0, 0.0, lon, lat)
        profile = calc.edges[key]["profile"]
        calc.use_manual_edges(json.dumps(profile["repere"]), json.dumps({"droit": 3.0}))
        after = calc.edges[key]["profile"]
        self.assertEqual(after["manuel"], ["droit"])
        self.assertEqual(after["coupes"], [-5.0, 0.0, 5.0])
        self.assertEqual({e["le_long"] for e in after["profils"]}, {-5.0, 0.0, 5.0})
        self.assertTrue(all(e["bord"] == 3.0 for e in after["profils"] if e["cote"] == "droit"))


class BordsCarrefour(unittest.TestCase):
    """Carrefour avec une voie nommée près de la photo : bords signalés peu sûrs (D16 d946f2cf-cddc-4476-a414-35aee429c05a)."""

    def test_carrefour_proche(self):
        res = edges_on(lambda x, y: 0.0, ends=([((0.0, 6.0), "carrefour", ["D18"])], "D16", []))
        self.assertEqual({k: v for k, v in res["profile"]["carrefour"].items() if k != "texte"}, {"d": 6.0, "avec": ["D18"]})
        self.assertTrue(res["profile"]["carrefour"]["texte"].startswith("Carrefour avec la D18 6 m devant"))
        self.assertTrue(res["text"].startswith("Carrefour avec la D18 6 m devant : bords peu sûrs"), res["text"])

    def test_carrefour_loin_ou_fin(self):
        for ends in ([((0.0, -20.0), "carrefour", ["D18"])], [((0.0, 3.0), "fin", ["D18"])]):
            res = edges_on(lambda x, y: 0.0, ends=(ends, "D16", []))
            self.assertIsNone(res["profile"]["carrefour"], ends)
            self.assertNotIn("Carrefour", res["text"])


class BordsCas(unittest.TestCase):
    """Cas types des bords de route sur terrain synthétique."""

    TWIN = (([(11.0, -200.0), (11.0, 200.0)], 7.0),)  # autre chaussée à droite, axe à 11 m

    @staticmethod
    def entry(res, side, along=0.0):
        return next(e for e in res["profile"]["profils"] if e["cote"] == side and e["le_long"] == along)

    def test_plain_pied(self):  # pas de rupture : demi-largeur type, aucune chute
        res = edges_on(lambda x, y: 0.0)
        for side in ("gauche", "droit"):
            e = self.entry(res, side)
            self.assertEqual((e["bord"], e["relief"], e["voisins"]), (4.0, False, False))
        self.assertEqual(res["profile"]["resultats"], {})
        self.assertIn("largeur type", res["title"])

    def test_butte(self):  # le terrain remonte de 1 m : lecture arrêtée, pas de chute
        res = edges_on(lambda x, y: min(1.5, (x - 5.0) * 0.5) if x > 5.0 else 0.0)
        e = self.entry(res, "droit")
        self.assertAlmostEqual(e["bord"], 5.0, delta=0.01)
        self.assertIsNotNone(e["arret"])
        self.assertNotIn("droit", res["profile"]["resultats"])
        self.assertIn("pas de chute avant le terrain qui remonte de 1 m", res["text"])

    def test_reglette_depuis_le_milieu(self):  # descente de 30 % dès 4 m : réglette à 8 m du milieu, lue jusqu'à 4 m du bord
        res = edges_on(lambda x, y: -(x - 4.0) * 0.3 if x > 4.0 else 0.0, zone=8)
        self.assertIn("Côté droit : chute ≥ 1,2 m", res["text"])

    def test_mur_sous_la_route(self):  # P18 : mur de 2 m, écrit sans pourcentage
        res = edges_on(lambda x, y: -2.0 if x > 4.1 else 0.0)
        self.assertIn("Côté droit : chute 2,0 m", res["text"])
        self.assertIn("paroi quasi verticale (mur, enrochement) sur 2,0 m de haut", res["text"])
        self.assertNotIn("dévers du talus", res["text"])

    def test_descente_jusqu_au_bout(self):  # plus bas au bout du profil : « chute ≥ »
        res = edges_on(lambda x, y: -(x - 4.0) * 0.3 if x > 4.0 else 0.0)
        chute, devers = res["profile"]["resultats"]["droit"]["chute"], res["profile"]["resultats"]["droit"]["devers"]
        self.assertTrue(chute[2])
        self.assertAlmostEqual(devers[0], 0.3, delta=0.01)
        self.assertIn("Côté droit : chute ≥ 3,0 m", res["text"])

    def test_fosse_peu_profond(self):  # 30 cm : sous FALL_MIN, pas de chute
        res = edges_on(lambda x, y: -0.3 if 4.0 < x < 7.0 else 0.0)
        self.assertTrue(self.entry(res, "droit")["relief"])
        self.assertEqual(res["profile"]["resultats"], {})

    def test_bord_loin_des_autres(self):  # rupture à 8 m sur un seul travers, à 4 m ailleurs : ramené à la médiane
        res = edges_on(lambda x, y: -0.5 if x > (8.0 if 2.5 < y < 7.5 else 4.0) else 0.0)
        e = self.entry(res, "droit", 5.0)
        self.assertEqual((e["bord"], e["relief"], e["voisins"]), (4.0, False, True))

    def test_separateur_a_marches(self):  # surélevé ou en creux, de 4 à 7 m : entre les deux marches
        for h in (0.2, -0.2):
            res = edges_on(lambda x, y, h=h: (h if 4.0 < x < 7.0 else 0.0) - 0.5 * max(0.0, abs(x - 5.5) - 12.0), twin=self.TWIN)
            e = self.entry(res, "droit")
            self.assertEqual(e["separateur_relief"], "marches", h)
            self.assertEqual(e["separateur"], [4.25, 6.75], h)  # milieu des pas de 0,5 m où le terrain saute
            self.assertAlmostEqual(e["bord"], 17.5, delta=0.01)  # bord extérieur de l'autre chaussée

    def test_glissieres_dos_a_dos(self):  # pic d'un point (assise des glissières) : séparateur en bosse
        res = edges_on(lambda x, y: (0.1 if 5.4 < x < 5.6 else 0.0) - 0.5 * max(0.0, abs(x - 5.5) - 12.0), twin=self.TWIN)
        e = self.entry(res, "droit")
        self.assertEqual((e["separateur_relief"], e["separateur"]), ("bosse", [5.1, 5.9]))

    def test_distance_au_bord_ecrite(self):  # P15 : 0,5 m s'écrivait « 0 m » (arrondi au pair de Python)
        res = edges_on(lambda x, y: -0.6 if x > 4.0 else 0.0)
        self.assertEqual(res["profile"]["resultats"]["droit"]["chute"][1], 0.5)
        self.assertIn("chute 0,6 m (±0,1 m) à 0,5 m du bord", res["text"])
        res = edges_on(lambda x, y: -0.6 if x > 14.0 else 0.0, zone=20)  # 10 m et plus : au mètre, arrondi comme la page
        self.assertEqual(res["profile"]["resultats"]["droit"]["chute"][1], 10.5)
        self.assertIn("à 11 m du bord", res["text"])  # 10,5 : « 10 » au pair, « 11 » dans la légende du graphique

    def test_plan_d_eau_plus_large_que_la_portee(self):
        """a9e6570e-7718-4c2b-95d7-8f786b463093 (#93 d) : le plan d'eau commence à 10,7 m à droite et dépasse les 45 m du
        travers : une seule traversée, fermée au bout du travers (et non écartée) ; un étang entièrement dedans : deux."""
        lon, lat = 5.0, 47.0
        geo = lambda x, y: list(web_app.triangulation._geographic(x, y, lon, lat))
        frame = (0.0, 0.0, 1.0, 0.0)  # origine et unité vers la droite (est)
        for xs, want in (((10.7, 200.0), [{"de": 10.7, "a": 45.0, "nature": "Retenue"}]),
                         ((10.0, 20.0), [{"de": 10.0, "a": 20.0, "nature": "Retenue"}]),
                         ((-200.0, 200.0), [{"de": -45.0, "a": 45.0, "nature": "Retenue"}])):
            ring = [geo(xs[0], -50.0), geo(xs[1], -50.0), geo(xs[1], 50.0), geo(xs[0], 50.0), geo(xs[0], -50.0)]
            calc = Chutes()
            calc._bdtopo = lambda layer, cell, ring=ring: [{"properties": {"nature": "Retenue", "position_par_rapport_au_sol": "0"},
                                                            "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}] \
                if layer == "surface_hydrographique" else []
            self.assertEqual(calc._water_across(frame, lon, lat), want)


class BordsBombement(unittest.TestCase):
    """Profil depuis la caméra, dans sa voie à 1,75 m à droite de l'axe : de l'autre côté, la recherche du bord franchit le
    sommet du bombement ou le changement de dévers d'une voie à l'autre, qu'elle prenait pour le bord (piste P16 ; D104
    a04557c8-3b4d-4184-8b3e-ff7ed9fa4197, D70 229abfcd-868c-4eca-bfc1-3979ca94d28f)."""

    @staticmethod
    def left(res):
        return next(e for e in res["profile"]["profils"] if e["cote"] == "gauche" and e["le_long"] == 0)

    @staticmethod
    def ditch(z_road, edge, axis=-1.75):
        """Terrain : chaussée z_road(x) jusqu'à edge m de l'axe (en x = axis) des deux côtés, puis fossé de 1 m à 50 %."""
        def z(x, y):
            a = abs(x - axis)
            if a <= edge:
                return z_road(x)
            top = z_road(axis + edge if x > axis else axis - edge)
            return top - min(1.0, (a - edge) * 0.5)
        return z

    def test_toit(self):  # 4,5 % de chaque côté du sommet : bord gauche au vrai bord, à 5,5 m de la caméra (2 m avant)
        res = edges_on(self.ditch(lambda x: -0.045 * abs(x + 1.75), 3.75), width=7.5, axis_x=-1.75)
        self.assertEqual((self.left(res)["bord"], self.left(res)["relief"]), (5.5, True))
        self.assertIn("gauche", res["profile"]["resultats"])
        self.assertAlmostEqual(res["profile"]["resultats"]["gauche"]["chute"][0], 1.0, delta=0.05)

    def test_devers_par_voie(self):  # même sens, 1 % sous la caméra, 9,5 % sur l'autre voie (D70 : 3 et 8 à 11 %)
        res = edges_on(self.ditch(lambda x: 0.01 * x if x > -1.75 else -0.0175 + 0.095 * (x + 1.75), 3.75), width=7.5, axis_x=-1.75)
        self.assertEqual(self.left(res)["bord"], 5.5)

    def test_route_etroite(self):  # 5 m, voies de 2,5 m, caméra à 1,5 m de l'axe : bombement franchi, bord à 4 m
        res = edges_on(self.ditch(lambda x: -0.045 * abs(x + 1.5), 2.5, axis=-1.5), width=5.0, axis_x=-1.5)
        self.assertEqual(self.left(res)["bord"], 4.0)

    # D70 229abfcd-868c-4eca-bfc1-3979ca94d28f : 5 m BD TOPO, 12 m réels, fossé en V court : bord à 7,5 m
    def test_plus_large_que_la_bd_topo(self):
        def z(x, y):
            a = abs(x + 1.5)
            if a <= 6.0:
                return -0.045 * a
            return -0.27 - (0.6 * (a - 6.0) / 0.75 if a <= 6.75 else max(0.0, 0.6 - (a - 6.75) * 0.5))
        res = edges_on(z, width=5.0, axis_x=-1.5)
        self.assertEqual(self.left(res)["bord"], 7.5)

    # Travers relevés (MNT LiDAR HD, côté opposé à la caméra), bord d'enrobé de l'analyse fine : D24
    # 556607c2-418b-4878-848b-c9eaa438f820 (4,11 m), D17
    # ab10b6f3-30af-4a2f-a950-1e6930dd4555 (3,49 m) ; le bord du relief tombait sur la chaussée (1,5 et 2 m)
    D24 = ((0, 197.95), (0.5, 197.96), (1, 198.02), (1.5, 198.02), (2, 198.1), (2.5, 198.1), (3, 198.12), (3.5, 198.09), (4, 198.13),
           (4.5, 198.11), (5, 198.03), (5.5, 197.86), (6, 197.36), (6.5, 197.36), (7, 197.5), (7.5, 197.53), (8, 197.53), (8.5, 197.54),
           (9, 197.54), (9.5, 197.51), (10, 197.5), (10.5, 197.52), (11, 197.52), (11.62, 197.51))
    D17 = ((0, 504.82), (0.5, 504.84), (1, 504.81), (1.5, 504.81), (2, 504.81), (2.5, 504.76), (3, 504.76), (3.5, 504.72), (4, 504.72),
           (4.5, 504.59), (5, 504.43), (5.5, 504.24), (6, 503.89), (6.5, 503.89), (7, 503.86), (7.5, 503.89), (8, 503.85), (8.5, 503.82),
           (9.12, 503.83), (9.75, 503.82), (10.38, 503.78), (11, 503.79), (11.62, 503.72))

    def test_travers_releves(self):
        for points, axis, half, paved in ((self.D24, 2.32, 2.75, 4.11), (self.D17, 0.78, 2.0, 3.49)):
            offsets, z = [p[0] for p in points], [p[1] for p in points]
            reach = half + axis + app.EDGE_SEARCH
            before = app._edge_border(z, offsets, reach)  # sans l'axe : bombement pris pour le bord
            after = app._edge_border(z, offsets, reach, 0.0, axis)
            self.assertLess(offsets[before], paved - 1.0)
            self.assertGreaterEqual(offsets[after], paved - 0.25, (points[0], offsets[after]))

    def test_voie_unique(self):  # 3 m, caméra sur l'axe, accotement à 10 % sur 1,5 m puis fossé : le bord reste au bord
        def z(x, y):  # (près de l'axe, sur une seule voie, la rupture n'est pas prise pour un bombement)
            a = abs(x)
            return 0.0 if a <= 1.5 else -0.1 * (a - 1.5) if a <= 3.0 else -0.15 - min(1.0, (a - 3.0) * 0.5)
        res = edges_on(z, width=3.0, axis_x=0.0)
        self.assertEqual(self.left(res)["bord"], 1.5)

    def test_sans_bombement(self):  # chaussée plate : rien ne change, bord à 5,5 m
        res = edges_on(self.ditch(lambda x: 0.0, 3.75), width=7.5, axis_x=-1.75)
        self.assertEqual(self.left(res)["bord"], 5.5)


class BordsVoisins(unittest.TestCase):
    """Travers sans rupture de pente ramené au bord médian des autres (App._edge_reads) : d'après les travers voisins, pas
    « rupture de pente » (il était compté comme trouvé dans le relief)."""

    def test_travers_plat_parmi_des_marches(self):
        lon, lat = 5.0, 47.0
        calc = _chutes()

        def terrain(points, done):  # à droite, marche de 30 cm à 4 m de l'axe, sauf sur le travers à +5 m (plat)
            local = [web_app.triangulation._local(p[0], p[1], lon, lat) for p in points]
            done([-0.3 if x > 4.0 and not 2.5 < y < 7.5 else 0.0 for x, y in local], web_app.triangulation.LIDAR_NAME, None)
        calc._terrain = terrain
        key = ("photo", 10, False)
        calc._compute_edges(key, [(0.0, -200.0), (0.0, 200.0)], 200.0, 8.0, 0.0, lon, lat)
        res = calc.edges[key]
        droit = {e["le_long"]: e for e in res["profile"]["profils"] if e["cote"] == "droit"}
        plat = droit[5.0]
        self.assertEqual((plat["relief"], plat.get("voisins")), (False, True))
        self.assertEqual(plat["bord"], droit[0.0]["bord"])  # position : la médiane des autres (voulue)
        self.assertTrue(all(e["relief"] and not e.get("voisins") for a, e in droit.items() if a != 5.0))
        self.assertIn("relief sur 4 travers sur 5, 1 d'après les travers voisins", res["title"])
        gauche = [e for e in res["profile"]["profils"] if e["cote"] == "gauche"]  # plat partout : largeur type
        self.assertTrue(gauche and not any(e["relief"] or e.get("voisins") for e in gauche))


class Creux(unittest.TestCase):
    """Profil en long : tablier des ponts (App._bridged)."""

    def test_gorge_plus_large_que_le_pont(self):
        # route plate, brèche de 8 m de profondeur ; pont BD TOPO absent : plongée de plus de 20 %
        pts = [(d, 0.0) for d in range(-10, 12, 2)] + [(12, -6), (14, -8), (16, -7), (18, -5), (20, -3), (22, -1),
                                                         (24, 0.1), (26, 0.2)]
        out, dips = app._bridged(pts)
        self.assertEqual(dips, [(10, 24)])  # appuis en haut des parois
        self.assertTrue(all(z >= -0.01 for _, z in out))

    def test_creux_peu_profond_sous_un_pont(self):
        # vallon suivi par la route, petit creux (11 %) sous un pont BD TOPO plus court que la brèche (92e3faf1)
        z = {-42: 2.15, -40: 2.05, -38: 1.9, -36: 1.6, -34: 1.3, -32: 1.05, -30: 0.9, -28: 1.3, -26: 1.4, -24: 1.3}
        pts = sorted(z.items()) + [(d, 1.2 - 0.05 * (d + 22)) for d in range(-22, 12, 2)] \
            + [(d, -0.4 + 0.06 * (d - 10)) for d in range(12, 52, 2)]
        out, dips = app._bridged(pts, [(-37, -31)])
        self.assertEqual(dips, [(-38, -26)])
        self.assertEqual(dict(out)[0], dict(pts)[0])  # le vallon de la route reste tel quel
        self.assertEqual(app._bridged(pts)[1], [])  # sans pont ni plongée : pas de creux

    def test_creux_ouvert_au_bout(self):
        pts = [(-4, -6), (-2, -3), (0, 0), (2, 0), (4, 0.1)]
        self.assertEqual(app._bridged(pts)[0], [(0, 0), (2, 0), (4, 0.1)])


class PontsTablier(unittest.TestCase):
    """Profil en long : tablier des ponts de la BD TOPO (App._deck), le fond du LiDAR gardé à part. Route droite le long de y, photo en
    y = 0, fenêtre de ±50 m ; pont de 144 m (y de −72 à 72) comme celui d'Auxonne : plus long que la fenêtre et que DIP_SPAN."""

    HALF, ARCH = 72.0, 1.45  # demi-longueur du pont ; flèche de l'arc du tablier (m)
    GAP = 1.9  # écart RTK − sol de la séquence

    def deck(self, y):  # tablier en arc : 187,5 m aux culées, 188,95 m à la clé
        return 187.5 + self.ARCH * (1 - (y / self.HALF) ** 2)

    def scene(self, hole=None):
        def z(x, y):
            if hole is not None and y > hole:
                return None
            return 181.7 if abs(y) < self.HALF else 187.5  # sous le pont : le lit de la rivière
        return z

    def profil(self, rtk=True, precise=True, **kw):
        photos = [(0.0, float(y), self.deck(y) + self.GAP) for y in range(-70, 71, 5)] if rtk else []
        quality = {"precise": precise, "lidar": True, "height": self.GAP}
        works = [(1, (0.0, -self.HALF), (0.0, 0.0)), (1, (0.0, 0.0), (0.0, self.HALF))]  # deux tronçons chaînés
        return edges_on(kw.pop("z", None) or self.scene(**kw), ends=([], "D905", works), quality=quality, rtk=photos)["profile"]["en_long"]

    def test_tablier_rtk_en_arc(self):
        long = self.profil()
        pont, = [o for o in long["ouvrages"] if o["type"] == "pont"]
        self.assertEqual((pont["de"], pont["a"], pont["tablier"]), (-72.0, 72.0, "rtk"))
        for d, z in long["points"]:
            self.assertAlmostEqual(z, self.deck(d), delta=0.03, msg=d)  # partout, y compris sous la fenêtre des culées
        self.assertEqual(min(d for d, _ in long["points"]), -50.0)
        self.assertLess(abs(long["max"][0]), 3.0)  # montée de l'arc, pas la rampe de 30 m du fond
        self.assertTrue(all(z < 183 for _, z in pont["relief"]))  # le fond brut du LiDAR est gardé à part

    def test_repli_droite_sans_rtk(self):
        for long in (self.profil(rtk=False), self.profil(precise=False)):  # pas de photo, ou écart RTK − sol non vérifié
            pont, = [o for o in long["ouvrages"] if o["type"] == "pont"]
            self.assertEqual(pont["tablier"], "droite")
            for d, z in long["points"]:
                self.assertAlmostEqual(z, 187.5, delta=0.01)  # droite entre les terrains hors des culées (lus au-delà de la fenêtre)
            self.assertAlmostEqual(long["pente"], 0.0, delta=0.05)

    def test_un_bout_illisible_pente_de_l_approche(self):
        def z(x, y):
            if y > 73.0:
                return None  # pas de terrain au-delà de la culée est
            return 150.0 + 0.03 * y if y < -self.HALF else 80.0
        long = self.profil(rtk=False, z=z)
        pont, = [o for o in long["ouvrages"] if o["type"] == "pont"]
        self.assertEqual(pont["tablier"], "pente")
        want = lambda d: 150.0 + 0.03 * (-75.0) + 0.03 * (d + 75.0)  # prolongé à 3 % depuis le terrain à 3 m de la culée ouest
        for d, v in long["points"]:
            self.assertAlmostEqual(v, want(d), delta=0.05, msg=d)
        self.assertAlmostEqual(long["pente"], 3.0, delta=0.1)

    def test_petit_pont_voisin_sans_fausse_pente(self):
        def z(x, y):  # route à 100 m ; petit pont de 12 m à l'ouest, grand pont qui commence à 8 m (fond 20 m plus bas)
            return 80.0 if -48.0 < y < -36.0 or 8.0 < y < 152.0 else 100.0
        works = [(1, (0.0, -48.0), (0.0, -36.0)), (1, (0.0, 8.0), (0.0, 152.0))]
        long = edges_on(z, ends=([], "D905", works))["profile"]["en_long"]
        self.assertEqual([o["tablier"] for o in long["ouvrages"]], ["droite", "droite"])
        for d, v in long["points"]:
            self.assertAlmostEqual(v, 100.0, delta=0.01, msg=d)
        self.assertEqual(long["max"][0], 0.0)
        self.assertEqual(max(d for d, _ in long["points"]), 50.0)  # le profil n'est pas coupé au pont

    def test_creux_sans_pont_bd_topo_toujours_comble(self):
        def z(x, y):
            return 90.0 if 10.0 < y < 20.0 else 100.0
        long = edges_on(z)["profile"]["en_long"]
        self.assertEqual([o["type"] for o in long["ouvrages"]], ["creux"])
        self.assertTrue(all(abs(v - 100.0) < 0.01 for _, v in long["points"]))

    def test_fond_eau_ou_terrain(self):
        lon, lat = 5.0, 47.0
        geo = lambda x, y: list(web_app.triangulation._geographic(x, y, lon, lat))
        for y, want in ((0.0, "eau"), (50.0, "sec")):  # cours d'eau sous le pont, ou hors de lui
            calc = Chutes()
            calc._bdtopo = lambda layer, cell, y=y: [{"properties": {}, "geometry": {"type": "LineString", "coordinates": [geo(-30.0, y), geo(30.0, y)]}}] \
                if layer == "troncon_hydrographique" else []
            self.assertEqual(calc._bottom_under([(0.0, -200.0), (0.0, 200.0)], 200.0, True, -10.0, 10.0, lon, lat), want)
        calc._bdtopo = lambda layer, cell: None  # BD TOPO pas encore lue
        self.assertIsNone(calc._bottom_under([(0.0, -200.0), (0.0, 200.0)], 200.0, True, -10.0, 10.0, lon, lat))


class Route(unittest.TestCase):
    """Route prolongée par les tronçons voisins de même nom (App._chained)."""

    LON, LAT = 5.0, 47.3

    def section(self, name, *xy, level=0):
        k = 1 / (111320 * math.cos(math.radians(self.LAT)))
        return {"name": name, "level": level, "drivable": True, "line": [(self.LON + x * k, self.LAT + y / 111320) for x, y in xy]}

    def test_prolongement_fin_et_carrefour(self):
        photo = self.section("D16", (-20, 0), (0, 0))
        suite = self.section("D16", (0, 0), (30, 0))
        branche = self.section("D16", (0, 0), (0, 40))  # autre branche de la D16 à 90° : pas prise
        voie = self.section("D18", (30, 0), (30, 50))  # la D16 s'arrête sur la D18
        line, ends, works = app._chained([(-20, 0), (0, 0)], photo, [photo, suite, branche, voie], self.LON, self.LAT)
        self.assertAlmostEqual(line[-1][0], 30, delta=0.5)
        kinds = {(round(p[0]), kind): names for p, kind, names in ends}
        self.assertEqual(kinds[(30, "fin")], ["D18"])
        self.assertEqual(works, [])


class Selection(unittest.TestCase):
    """Croix sous le clic : décidée par la page en pixels (App._nearest, cross_hit)."""

    def test_croix_vue_par_la_page(self):
        a = App.__new__(App)
        click = {"raw": [100.0, -10.0]}
        far = [("hauteur", [{"abs_yaw": 104.0, "elev": -10.0}])]  # à 4° (environ 3,9° sur la sphère)
        a.cross_hit = None
        self.assertIsNone(a._nearest(click, far))  # sans la page : 1° au plus
        a.cross_hit = True
        self.assertEqual(a._nearest(click, far), ("hauteur", 0))  # la page a vu la croix (zoom fort)
        a.cross_hit = False
        self.assertIsNone(a._nearest(click, [("hauteur", [{"abs_yaw": 100.2, "elev": -10.0}])]))  # à 0,2° : pas vue
        a._picks = []  # pick_points : les candidats sont relevés, rien n'est choisi
        self.assertIsNone(a._nearest(click, far))
        self.assertEqual(a._picks, far[0][1])
        a._picks = None
        self.assertIsNone(a._with_cross(True, lambda: None))
        self.assertIsNone(a.cross_hit)  # remise à zéro après le clic


class Terrain(unittest.TestCase):
    """Lecture du terrain par paquets (App._terrain) : une seule source pour tout le profil."""

    def test_sources_melees_relues_en_rge_alti(self):
        precision, host = web_app.precision, web_app.host
        sources = iter(["LiDAR HD", "RGE ALTI"])  # 2e paquet : un point manquait en LiDAR HD
        old = precision.fetch_terrain, host.fetch_json
        asked = []
        precision.fetch_terrain = lambda pts, done: done([100.0] * len(pts), next(sources), None)
        host.fetch_json = lambda url, done, timeout_ms=None: (asked.append(url), done(
            {"elevations": [{"z": 99.5}] * (url.split("lon=")[1].split("&")[0].count("|") + 1)}, None))
        try:
            a = Chutes()
            got = []
            a._terrain([(5.0 + k * 1e-5, 47.0) for k in range(a.FALL_POINTS + 10)], lambda *r: got.append(r))
        finally:
            precision.fetch_terrain, host.fetch_json = old
        zs, source, _error = got[0]
        self.assertEqual(source, "RGE ALTI")
        self.assertEqual(len(asked), 2)  # les deux paquets relus en RGE ALTI
        self.assertTrue(all(z == 99.5 for z in zs) and len(zs) == a.FALL_POINTS + 10)

    def test_reponse_incomplete_pas_decalee(self):
        precision = web_app.precision
        old = precision.fetch_terrain
        precision.fetch_terrain = lambda pts, done: done([100.0] * (len(pts) - 1), "LiDAR HD", None)  # une altitude perdue
        try:
            a, got = Chutes(), []
            a._terrain([(5.0, 47.0), (5.0001, 47.0)], lambda *r: got.append(r))
        finally:
            precision.fetch_terrain = old
        self.assertEqual(got[0][0], [None, None])


class Pannes(unittest.TestCase):
    """Échec d'un service : pas gardé pour la session, redemandé après FALL_RETRY s (App._bdtopo)."""

    def test_bdtopo_redemandee(self):
        host, asked = web_app.host, []
        old = host.fetch_json
        host.fetch_json = lambda url, done, timeout_ms=None: (asked.append(url), done(None, "HTTP 503"))
        try:
            a = _chutes()
            self.assertEqual(a._bdtopo("construction_lineaire", (0, 0)), [])
            self.assertEqual(a._bdtopo("construction_lineaire", (0, 0)), [])  # pas tout de suite
            a.bdtopo_retry[("construction_lineaire", (0, 0))] = 0.0  # délai écoulé
            a._bdtopo("construction_lineaire", (0, 0))
        finally:
            host.fetch_json = old
        self.assertEqual(len(asked), 2)

    def test_troncons_redemandes(self):
        # tronçons d'une maille en échec : plus « BD TOPO injoignable » jusqu'au rechargement de la page
        host, asked = web_app.host, []
        old = host.fetch_json
        host.fetch_json = lambda url, done, timeout_ms=None: (asked.append(url), done(None, "HTTP 503"))
        try:
            a = _chutes()
            self.assertIsNone(a._fall_sections(5.0, 47.0))
            self.assertIsNone(a._fall_sections(5.0, 47.0))  # pas tout de suite
            a.fall_retry[next(iter(a.fall_retry))] = 0.0  # délai écoulé
            a._fall_sections(5.0, 47.0)
        finally:
            host.fetch_json = old
        self.assertEqual(len(asked), 2)


class Tablier(unittest.TestCase):
    """Hauteur de chute : altitude du tablier entre les photos du pont (web_app._deck_at)."""

    def test_pont_pente_interpole(self):
        # pont de 40 m en pente de 5 % (photos tous les 10 m, rangs désordonnés) : bord à 4 m de l'axe, à mi-chemin
        decks = [(20, 0, 101.0, 3), (0, 0, 100.0, 1), (10, 0, 100.5, 2), (30, 0, 101.5, 4), (40, 0, 102.0, 5)]
        self.assertAlmostEqual(web_app._deck_at(decks, 15, 4), 100.75)
        self.assertAlmostEqual(web_app._deck_at(decks, 33, -4), 101.65)
        self.assertAlmostEqual(web_app._deck_at(decks, -5, 4), 100.0)  # avant la première photo : la sienne

    def test_une_seule_photo(self):
        self.assertEqual(web_app._deck_at([(0, 0, 250.0, 7)], 12, 3), 250.0)


class ChuteTablier(unittest.TestCase):
    """Hauteur de chute sans points classés pont dans le nuage (App._compute_fall) : bord du tablier dans le relief quand le
    MNT LiDAR HD le contient (tablier classé sol : D114 sur le ruisseau de la Gironde, photo
    e375c98e-31c5-426a-ba93-c63ac344d675), sinon la demi-largeur type (la largeur BD TOPO n'est plus lue)."""

    def fall(self, z, source="séquence", error=0.05):
        lon, lat = 5.0, 47.0
        geo = lambda x, y: web_app.triangulation._geographic(x, y, lon, lat)
        chain = [{"line": [geo(0.0, -15.0), geo(0.0, 15.0)], "level": 1, "width": 7.0, "importance": "3",
                  "nature": "Route à 1 chaussée", "name": "D1"}]
        photos = {"features": [{"collection": "c", "geometry": {"coordinates": list(geo(0.0, y))},
                                "properties": {"geovisio:rank_in_collection": k, "exif": {"Exif.GPSInfo.GPSAltitude": "101.9"}}}
                               for k, y in enumerate((-10.0, 0.0, 10.0))]}
        saved = host.fetch_json, host.ngf_altitude
        host.fetch_json = lambda url, done, *a, **k: done(photos, None)
        host.ngf_altitude = lambda lon, lat, altitude: altitude  # tablier : 101,9 − 1,9 = 100 m
        self.addCleanup(lambda: (setattr(host, "fetch_json", saved[0]), setattr(host, "ngf_altitude", saved[1])))
        calc = _chutes()
        calc._terrain = lambda points, done: done(
            [z(web_app.triangulation._local(p[0], p[1], lon, lat)[0]) for p in points], web_app.triangulation.LIDAR_NAME, None)
        key = ("c", (0.0, 0.0), (1.9, source, error))
        calc._compute_fall(key, chain, {"collection": "c"}, lon, lat)
        return calc.falls[key]

    def test_sigma_rtk_dérive_verticale(self):  # #88 : hauteur calée ou réglée, l'altitude RTK compte pour 0,15 m (0,10 m : « ±0,1 m »)
        res = self.fall(lambda x: 100.0 if abs(x) <= 4.0 else 96.0, source="réglage", error=0.0)
        self.assertIn("(±0,2 m), RTK", res["text"])

    def test_tablier_dans_le_mnt(self):  # tablier à 4 m de l'axe, rive à 0,5 m sous lui, chenal de 4 m étroit juste au-delà
        def z(x):
            a = abs(x)
            return 100.0 if a <= 4.0 else 96.0 if 4.75 < a < 5.25 else 99.5 if a <= 4.75 else 99.0
        res = self.fall(z)
        self.assertIn("max : 4,0 m", res["text"])  # au bord + 1 m (5 m) ; demi-largeur BD TOPO + 1 m (4,5 m) : 1 m seulement
        self.assertIn("trouvés dans le relief", res["title"])

    def test_tablier_absent_du_mnt(self):  # MNT au fond franchi : demi-largeur type (6 m en importance 3), 2 m de chute
        res = self.fall(lambda x: 98.0)
        self.assertIn("max : 2,0 m", res["text"])
        self.assertIn("demi-largeur type", res["title"])


class LibelleDuPont(unittest.TestCase):
    """Libellé du pont et de ce qu'il franchit (App.status, App._crossed) : numéro de route sans doublon, cours d'eau
    sans nom omis s'il y en a de nommés, énumération « a, b et c »."""

    def test_numero_sans_doublon(self):
        n = web_chutes._numero
        self.assertEqual(n("D905/D905"), "D905")
        self.assertEqual(n("D905/D980"), "D905/D980")
        self.assertEqual(n("D905"), "D905")
        self.assertEqual(web_chutes._road_label("D905/D905"), "la D905")

    def test_enumeration(self):
        e = web_chutes._enumerate
        self.assertEqual(e(["du canal", "de l'Armançon", "de la Brenne"]), "du canal, de l'Armançon et de la Brenne")
        self.assertEqual(e(["a", "b"]), "a et b")
        self.assertEqual(e(["a"]), "a")

    def crossed(self, names):
        lon, lat = 5.0, 47.0
        geo = lambda x, y: web_app.triangulation._geographic(x, y, lon, lat)
        chain = [{"line": [geo(0.0, -30.0), geo(0.0, 30.0)], "level": 1}]
        rivers = [{"geometry": {"type": "LineString", "coordinates": [list(geo(-20.0, 5.0 * k)), list(geo(20.0, 5.0 * k))]},
                   "properties": {"cpx_toponyme_de_cours_d_eau": name, "position_par_rapport_au_sol": "0"}}
                  for k, name in enumerate(names)]
        calc = Chutes()
        calc._bdtopo = lambda layer, cell: rivers if layer == "troncon_hydrographique" else []
        return calc._crossed(chain, [], lon, lat)

    def test_cours_d_eau(self):
        self.assertEqual(self.crossed(["Canal de Bourgogne", None, "l'Armançon", None]),
                         "Au-dessus du canal de Bourgogne et de l'Armançon")
        self.assertEqual(self.crossed([None, None]), "Au-dessus d'un cours d'eau")
        self.assertEqual(self.crossed(["Canal de Bourgogne", "l'Armançon", "la Brenne", "l'Armançon"]),
                         "Au-dessus du canal de Bourgogne, de l'Armançon et de la Brenne")


class LargeurType(unittest.TestCase):
    """Largeur type de chaussée par importance BD TOPO (App._road_width, piste P17)."""

    def test_largeurs(self):
        w = Chutes()._road_width
        self.assertEqual(w({"importance": "2"}), 7.0)
        self.assertEqual(w({"importance": "4"}), 5.5)
        self.assertEqual(w({"importance": "2", "nature": "Route à 2 chaussées"}), 7.0)
        self.assertEqual(w({"importance": "9"}), 6.0)


class ChuteLidar(unittest.TestCase):
    """Hauteur de chute par le nuage LiDAR (App.use_bridge_lidar)."""

    def app(self):
        return _chutes()

    def test_reponses(self):
        a = self.app()
        a.use_bridge_lidar("p", json.dumps({"height": 5.234, "below": "eau"}))
        self.assertIn("max : 5,2 m (±0,1 m), LiDAR", a.lidar_falls["p"]["text"])
        self.assertIn("l'eau", a.lidar_falls["p"]["title"])
        a.use_bridge_lidar("bas", json.dumps({"height": 0.2, "below": "sol"}))
        self.assertIn("non mesurée", a.lidar_falls["bas"]["text"])
        a.use_bridge_lidar("vide", json.dumps({"keys": {}}))  # tablier, rien de lu dessous
        self.assertIn("non mesurée", a.lidar_falls["vide"]["text"])

    def test_secours_par_le_gps(self):
        a = self.app()
        a.use_bridge_lidar("sans", json.dumps({"none": True}))
        self.assertEqual(a.lidar_falls["sans"], {})  # pas de nouvel essai
        a.use_bridge_lidar("panne", json.dumps({"error": True}))
        self.assertNotIn("text", a.lidar_falls["panne"])
        self.assertIn("retry_at", a.lidar_falls["panne"])


class CameraPont(unittest.TestCase):
    """Hauteur de caméra du tablier (App._fall_camera) : séquence, sinon calée, sinon la monture du CD21 d'après la date,
    sinon le réglage accepté."""

    def app(self, quality, calibrated=None, item=None):
        a = App.__new__(App)
        a.quality, a.item = quality, item or {"collection": "s"}
        a.calibration = types.SimpleNamespace(camera=lambda seq: calibrated)
        a.tool = types.SimpleNamespace(camera_height=1.9)
        a.status = lambda: None
        a.pose = Pose(None)
        a.pose.app = a
        a.chutes = Chutes(a)
        return a

    def test_ordre(self):
        self.assertEqual(self.app({"count": 20, "lidar": True, "height": 2.02, "spread": 0.02}).chutes._fall_camera()[:2],
                         (2.02, "séquence"))
        declared = {"count": 0, "lidar": True, "height": 3.1}  # photo de précision déclarée : sol sous elle
        self.assertEqual(self.app(declared, {"height": 1.95, "sigma": 0.1}).chutes._fall_camera()[:2], (1.95, "calée"))
        a = self.app(declared)
        self.assertIsNone(a.chutes._fall_camera())  # à demander
        a.use_fall_setting()
        self.assertEqual(a.chutes._fall_camera()[:2], (1.9, "réglage"))

    def test_monture_avant_ecart_rtk(self):
        """#59 : photo du CD21 du 10/06/2025, position vérifiée, écart RTK − sol 2,06 m : la monture (1,93 m) prime, l'écart RTK − sol
        n'est qu'une borne ; autre producteur : 2,06 m « altitude GPS » ; sans rien : le réglage."""
        verified = {"count": 20, "precise": True, "lidar": True, "height": 2.06, "spread": 0.03}
        item = {"collection": "s", "providers": [{"id": Pose.FLEET_PRODUCER}], "properties": {"datetime": "2025-06-10T10:00:00Z"}}
        a = self.app(verified, item=item)
        self.assertEqual(a.camera_of(item, verified), (1.93, "monture", 0.04))
        self.assertEqual(a.camera_of(item, verified, sequence_only=True)[:2], (1.93, "monture"))
        self.assertEqual(a.chutes._fall_camera()[:2], (1.93, "monture"))
        self.assertEqual(a.camera_of(item, verified, mount=False), (2.06, "altitude GPS", 0.03))
        other = dict(item, providers=[{"id": "autre"}])
        self.assertEqual(a.camera_of(other, verified), (2.06, "altitude GPS", 0.03))
        self.assertEqual(a.camera_of(other, None), (1.9, None, 0.15))
        used = a.pose._camera_used(item)  # infobulle du réglage « Hauteur de caméra »
        self.assertEqual((used["height"], used["source"]), (1.93, "monture"))
        self.assertIn("Hauteur utilisée pour cette photo : 1,93 m (profil CD21 2025, Renault Clio 5 blanche)", used["text"])
        self.assertIn("écart RTK − sol LiDAR, une borne", a.pose._camera_used(other)["text"])
        self.assertIn("(réglage)", self.app(None, item=other).pose._camera_used(other)["text"])

    def test_monture(self):
        """Photo du CD21 sans hauteur mesurée ni calée (sur un pont, 13/11/2026) : la monture de sa date, sans rien demander ;
        aussi pour les objets posés au sol, et dans l'export ; pas pour la vue du dessus (mount=False)."""
        declared = {"count": 0, "precise": True, "lidar": False, "height": None}
        item = {"collection": "s", "providers": [{"id": Pose.FLEET_PRODUCER}], "properties": {"datetime": "2025-08-01T10:00:00Z"}}
        a = self.app(declared, item=item)
        self.assertEqual(a.chutes._fall_camera(), (2.07, "monture", 0.04))
        self.assertEqual(a._camera_height(), 2.07)
        self.assertEqual(a._camera_height(mount=False), 1.9)
        item["properties"]["datetime"] = "2025-06-01T10:00:00Z"
        self.assertEqual(a.camera_of(item, declared)[:2], (1.93, "monture"))
        other = dict(item, providers=[{"id": "autre"}])
        self.assertIsNone(self.app(declared, item=other).chutes._fall_camera())  # autre producteur : à demander, comme avant


class SourcesPage(unittest.TestCase):
    """Fichiers que la page charge (src/calcul.js) : ticket #62, plus de py/sources.js."""

    def test_liste_des_fichiers_python_de_la_page(self):
        racine = Path(__file__).resolve().parent.parent
        code = (racine / "src" / "calcul.js").read_text(encoding="utf-8")
        bloc = re.search(r"const PY_FILES = \[(.*?)\];", code, re.DOTALL).group(1)
        listes = sorted(re.findall(r'"([^"]+\.py)"', bloc))
        presents = sorted(str(f.relative_to(racine / "py")) for f in (racine / "py").rglob("*.py"))
        # Tous les fichiers de py/ sont chargés, aucune exception
        self.assertEqual(listes, presents)

    def test_profils_campagnes_json_charge_par_la_page(self):
        racine = Path(__file__).resolve().parent.parent
        code = (racine / "src" / "calcul.js").read_text(encoding="utf-8")
        self.assertIn(web_profils.PROFILES_FILE, code)
        self.assertTrue((racine / web_profils.PROFILES_FILE).is_file())
        loaded = web_profils.load_profiles()
        self.assertEqual(loaded, web_profils.CAMPAIGN_PROFILES)
        self.assertEqual(web_profils.check_profiles(loaded), [])


class GrilleGeoide(unittest.TestCase):
    """Grille du géoïde servie avec le site (ticket #62) : le fichier est là et se décode, sans réseau."""

    def test_fichier_local_decode(self):
        import asyncio

        import web_host
        from geoid import URL, Grid
        self.assertEqual(URL, "donnees/fr_ign_RAF20.tif")
        raw = (Path(__file__).resolve().parent.parent / URL).read_bytes()
        grille = Grid(raw)
        self.assertTrue(40 < grille.undulation(5.04, 47.32) < 55)  # Dijon : environ 48 m
        self.assertTrue(asyncio.run(web_host.load_geoid(data=raw)))
        self.assertTrue(40 < web_host.ngf_altitude(5.04, 47.32, 300.0) < 260)


class Parcours(unittest.TestCase):
    """Mesures de bout en bout dans App, comme les pages d'essai du navigateur (essai-rtk, essai-largeur,
    essai-releve, navigateur) mais sans réseau : deux photos 360° à 6 m l'une de l'autre sur une route nord-sud, sol plat, caméra
    à 1,9 m ; les clics visent des points connus (cap et élévation en radians, repère de la photo)."""

    CAMERA = 1.9
    NORTH: ClassVar[dict] = {"p1": 0.0, "p2": 6.0}
    A, B = (5.0, 3.0, 0.0), (5.0, 7.0, 0.0)  # au sol, à 5 m à l'est (est, nord, z en m)

    def setUp(self):
        self.app = App(lambda *args: None)
        host.install(**HOST)  # App installe le réseau du navigateur : retiré

    def tearDown(self):
        host.install(**HOST)

    def show(self, pic, date="2026-01-01T00:00:00Z", producer=None):
        lon, lat = triangulation._geographic(0.0, self.NORTH[pic], 5.0415, 47.3220)
        self.app.set_picture(json.dumps({
            "id": pic, "collection": "s1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "providers": [{"id": producer}] if producer else [],
            "properties": {"view:azimuth": 0, "datetime": date,
                           "pers:interior_orientation": {"field_of_view": 360}}, "links": []}))
        self.app.set_active(True)

    def aim(self, pic, t, pitch=None):
        """Clic depuis la photo pic vers t (est, nord, z), ou à l'élévation pitch."""
        dx, dy = t[0], t[1] - self.NORTH[pic]
        return self.app.click(math.atan2(dx, dy), math.atan2(t[2] - self.CAMERA, math.hypot(dx, dy)) if pitch is None else pitch)

    def sighted(self, t, pitch=None):
        """Visées de t depuis les deux photos, puis point gardé (bouton « Valider »)."""
        for pic in ("p1", "p2"):
            self.show(pic)
            self.aim(pic, t, pitch)
        return self.app.keep_point()

    def metres(self, text):
        return float(re.search(r"(\d+,\d+) m", text).group(1).replace(",", "."))

    def test_incertitude_non_calculable(self):
        """Une variante de la mesure qui échoue : incertitude non calculable (None), jamais « inf » : texte, étiquette, résultats,
        exports (GeoJSON strict : null, CSV : case vide)."""
        from core import geometry, measures
        valeur = measures.Measure._value

        def echoue(m, **variante):
            if variante:
                raise geometry.GeometryError("variante impossible")
            return valeur(m)

        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.35)
        with mock.patch.object(measures.Measure, "_value", echoue):
            status = self.aim("p2", self.A, pitch=0.3)
            self.assertIsNone(a.tool.measures()[-1].result["uncertainty"])
            self.assertRegex(status, r"^Hauteur : \d+,\d\d m \(incertitude non calculable\) · ")
            self.assertRegex(json.loads(a.state())["height"]["texte"], r"^\d+,\d\d m \(incertitude non calculable\)$")
            a.validate_height()
            sortie = [a.results(), a.export_geojson(), a.export_csv(), a.state()]
        self.assertNotRegex(" ".join(sortie).lower(), r"\binf|nan")
        etiquette = next(r["text"] for r in json.loads(a.results()) if r["kind"] == "mesure")
        self.assertRegex(etiquette, r"^↕ [A-Z]? ?\d+,\d\d m$")

        def interdit(constante):
            raise AssertionError(constante)
        features = json.loads(a.export_geojson(), parse_constant=interdit)["features"]
        hauteur = next(f["properties"] for f in features if f["properties"]["type"] == "hauteur")
        self.assertIsNone(hauteur["incert_m"])
        self.assertNotIn("±", hauteur["etiquette"])
        lignes = [ligne.split(";") for ligne in a.export_csv().splitlines()]
        colonne = lignes[0].index("incert_m")
        self.assertEqual([ligne[colonne] for ligne in lignes[1:] if "hauteur" in ligne], [""])

    def hauteur_au_sommet(self, pitch):
        """Point A visé de p1 et p2 à -0,14 rad, p2 affichée, sommet cliqué à l'élévation pitch (radians) : état de l'App."""
        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.14)
        self.aim("p2", self.A, pitch=pitch)
        return a

    def test_sommet_trop_pres_de_la_verticale(self):
        """Sommet à plus de 80° au-dessus de l'horizon : clic refusé (message dans la bulle), aucune mesure ni export."""
        from core import measures
        for pitch in (1.5, 1.5707):  # 85,9° et 90° : 83 m et 60 534 m avant le garde-fou
            a = self.hauteur_au_sommet(pitch)
            self.assertEqual([m for m in a.tool.measures() if m.result], [])
            texte = a.take_refusal()
            self.assertIn("Sommet trop près de la verticale : mesurez depuis une photo plus éloignée de l'objet.", texte)
            self.assertNotIn("\"hauteur\"", a.export_geojson())
            self.assertEqual(a.take_refusal(), "")
        # juste sous la limite (79,9°) : pas refusé pour ce motif (peut l'être pour imprécision)
        a = self.hauteur_au_sommet(math.radians(79.9))
        self.assertNotIn("trop près de la verticale", a.status() + a.take_refusal())
        self.assertEqual(measures.MAX_TOP_ELEVATION, 80.0)

    def clic_hauteur_incertitude(self, facteur=None):
        """Hauteur de 6 cm au sommet cliqué de côté ; facteur : incertitude forcée à facteur fois la valeur (None : réelle)."""
        from unittest import mock

        from core import geometry, measures
        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.14)  # pied à -8,0° ; sommet à -7,1° : 6 cm, ±7 cm (1,1 fois la valeur)
        if facteur is None:
            a.click(math.atan2(5.0, -3.0) + 0.3, math.radians(-7.1))
        else:
            with mock.patch.object(measures.Measure, "_spread", lambda m: facteur * m.quantity(
                    geometry.decompose(*m.points()[0], m.axis))):
                a.click(math.atan2(5.0, -3.0) + 0.3, math.radians(-7.1))
        return a

    def test_mesure_trop_imprecise(self):
        """Incertitude au-delà de 1,5 fois la valeur : clic refusé, le sommet reste à viser (pas de mesure gardée) ;
        entre 1 et 1,5 fois : acceptée (un objet à 5 m sans calage a déjà environ 0,8 fois)."""
        from core import measures
        self.assertEqual(measures.MAX_RELATIVE_UNCERTAINTY, 1.5)
        a = self.clic_hauteur_incertitude(1.6)
        self.assertEqual([m for m in a.tool.measures() if m.result], [])
        texte = a.take_refusal()
        self.assertRegex(texte, r"Mesure trop imprécise \(±\d+,\d\d m pour \d+,\d\d m\) : visez depuis une photo plus proche ou mieux placée\.")
        incert, valeur = (float(x.replace(",", ".")) for x in re.search(r"±(\d+,\d+) m pour (\d+,\d+) m", texte).groups())
        self.assertGreater(incert, 1.5 * valeur - 0.01)

    def test_mesure_imprecise_entre_une_et_une_et_demie_fois(self):
        """Incertitude réelle (environ 1,1 fois la valeur) puis forcée à 1,4 fois : mesure gardée, sans refus."""
        for facteur in (None, 1.4):
            a = self.clic_hauteur_incertitude(facteur)
            self.assertEqual(a.take_refusal(), "")
            mesures = [m for m in a.tool.measures() if m.result]
            self.assertEqual(len(mesures), 1)
            r = mesures[0].result
            self.assertGreater(r["uncertainty"], r["value"])
            self.assertLess(r["uncertainty"], 1.5 * r["value"])
            self.tearDown(), self.setUp()

    def test_incertitude_triangulee_non_calculable(self):
        """Point triangulé d'incertitude infinie : None (non calculable), ni « inf » ni Infinity dans les textes et les exports."""
        a = self.app
        a.set_mode("height")
        normal, appels = triangulation._normal, []

        def singuliere(rays, weights):  # covariance finale singulière (la résolution se fait avant) : incertitude infinie
            appels.append(1)
            return (1.0, 0.0, 0.0, 0.0, 0.0) if len(appels) > triangulation.ITERATIONS else normal(rays, weights)

        with mock.patch.object(triangulation, "_normal", singuliere):
            texte = self.sighted(self.A, pitch=-0.35)
            self.assertIsNone(a.ref_point["uncertainty"])
            self.assertIn("incertitude non calculable", texte)
            self.aim("p2", self.A, pitch=0.3)
            m = a.tool.measures()[-1]
            self.assertIsNone(m.reference["uncertainty"])
            self.assertIsNone(m.result["uncertainty"])
            self.assertRegex(a.status(), r"calée sur le point triangulé P?\w* ?\(incertitude non calculable\)")
            a.validate_height()
            sortie = [a.results(), a.export_geojson(), a.export_csv(), a.state(), a.status()]
        self.assertNotRegex(" ".join(sortie).lower(), r"\binf|nan")

        def interdit(constante):
            raise AssertionError(constante)
        for f in json.loads(a.export_geojson(), parse_constant=interdit)["features"]:
            self.assertNotEqual(f["properties"].get("incert_m"), float("inf"))

    def test_hauteur_depuis_A(self):
        a = self.app
        a.set_mode("height")
        self.assertIn("c'est le pied", self.sighted(self.A, pitch=-0.35))  # pied : visées à -0,35 rad
        foot = [f for f in json.loads(a.map_geojson())["features"] if f["properties"]["kind"] == "triangule"][-1]
        d = math.hypot(*triangulation._local(*foot["geometry"]["coordinates"], *triangulation._geographic(0.0, 6.0, 5.0415, 47.3220)))
        cross = next(m for m in json.loads(a.viewer_marks()) if len(m["points"]) == 1
                     and not m.get("guide") and not m.get("sighting") and not m.get("vertical"))
        a.click(*cross["points"][0][:2], True)  # clic sur la croix de A : sélection, Entrée : désélection
        self.assertTrue(json.loads(a.state())["point_sel"])
        a.finish_point()
        self.assertFalse(json.loads(a.state())["point_sel"])
        status = self.aim("p2", self.A, pitch=0.3)  # sommet
        self.assertTrue(status.startswith("Hauteur :"), status)
        self.assertAlmostEqual(self.metres(status), d * (math.tan(0.3) + math.tan(0.35)), delta=0.02)
        self.assertEqual([r for r in json.loads(a.results()) if r["kind"] == "mesure"], [])  # hauteur en attente : pas dans Mesures tant qu'elle n'est pas validée
        a.validate_height()
        self.show("p1")
        self.aim("p1", self.A, pitch=0.2)  # hauteur faite : autre clic refusé
        self.assertEqual(sum(r["text"].startswith("↕") for r in json.loads(a.results())), 1)
        a.new_measure()  # « Nouvelle mesure depuis A »
        self.assertTrue(self.aim("p1", self.A, pitch=0.2).startswith("Hauteur :"))

    def height_p2(self):
        """Hauteur du point A faite depuis p2 (pied -0,35 rad, sommet 0,3 rad), laissée en attente."""
        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.35)
        self.show("p2")
        self.assertTrue(self.aim("p2", self.A, pitch=0.3).startswith("Hauteur :"))
        return a

    def test_hauteur_valider_la_mesure(self):
        """Hauteur terminée = résultat en attente : hors de Mesures, du compteur et des exports ; seule « Valider la mesure »
        (App.validate_height) l'y envoie, une seule fois ; recalée avant la validation, elle est mise à jour."""
        a = self.height_p2()
        hauteurs = lambda: [r for r in json.loads(a.results()) if r["kind"] == "mesure"]
        card = json.loads(a.state())["height"]
        self.assertEqual((card["validee"], card["nom"]), (False, "B"))
        self.assertEqual((hauteurs(), [t["type"] for _, t in a._records()]), ([], ["point triangulé"]))  # A est gardé, pas la hauteur
        self.assertEqual([f["properties"]["type"] for f in json.loads(a.export_geojson())["features"]], ["point triangulé"])
        self.assertTrue(a.map_geojson())  # toujours dessinée
        # recalage du sommet avant validation : la valeur en attente change
        before = self.metres(card["texte"])
        a.tool.selected = (a.tool.done[-1], 1)
        self.aim("p2", self.A, pitch=0.4)
        after = json.loads(a.state())["height"]
        self.assertGreater(self.metres(after["texte"]), before)
        self.assertEqual(hauteurs(), [])
        self.assertEqual(a.validate_height(), "Hauteur gardée : {} m.".format(after["texte"].split(" m")[0]))
        self.assertEqual(len(hauteurs()), 1)
        self.assertTrue(json.loads(a.state())["height"]["validee"])
        self.assertEqual([t["type"] for _, t in a._records() if t["type"] == "hauteur"], ["hauteur"])
        a.validate_height()  # déjà validée : pas de doublon
        self.assertEqual(len(hauteurs()), 1)
        self.assertEqual(len([1 for _, t in a._records() if t["type"] == "hauteur"]), 1)

    def test_hauteur_sans_validation_abandonnee(self):
        """Nouvelle mesure, autre photo, autre outil, mesure arrêtée : la hauteur non validée est abandonnée, sans fenêtre."""
        for leave in (lambda a: a.new_measure(), lambda a: a.new_reference(), lambda a: self.show("p1"),
                      lambda a: a.set_mode("releve"), lambda a: a.set_active(False)):
            self.setUp()
            a = self.height_p2()
            self.assertEqual(len(a.tool.measures()), 1)
            leave(a)
            self.assertEqual((a.tool.measures(), [r for r in json.loads(a.results()) if r["kind"] == "mesure"]), ([], []))
        # une hauteur validée, elle, reste (nouvelle mesure puis abandon de la seconde seulement)
        self.setUp()
        a = self.height_p2()
        a.validate_height()
        a.new_measure()
        self.assertTrue(self.aim("p2", self.A, pitch=0.2).startswith("Hauteur :"))
        self.assertEqual(len(a.tool.measures()), 2)
        a.set_mode("tri")
        self.assertEqual(len(a.tool.measures()), 1)
        self.assertEqual(sum(r["kind"] == "mesure" for r in json.loads(a.results())), 1)

    def test_hauteur_effacer_retire_la_hauteur_en_attente(self):
        a = self.height_p2()
        a.undo()
        self.assertEqual([m for m in a.tool.measures() if m.result], [])
        self.assertIsNone(json.loads(a.state())["height"])

    def test_hauteur_arret_vide_point_reference(self):
        """Arrêter le mode Hauteur libère le point de référence dès qu'une mesure y est prise (ticket #91),
        mais le garde tant qu'aucune hauteur n'a été mesurée depuis lui."""
        a = self.app
        a.set_mode("height")
        self.sighted(self.A, pitch=-0.35)
        # Aucune hauteur encore mesurée : désactiver pour changer de photo garde le point de référence
        a.set_active(False)
        self.assertIsNotNone(a.ref_point)
        # Sommet visé depuis p2 : la hauteur est mesurée
        self.show("p2")
        self.assertTrue(self.aim("p2", self.A, pitch=0.3).startswith("Hauteur :"))
        a.validate_height()
        self.assertEqual(sum(r["text"].startswith("↕") for r in json.loads(a.results())), 1)
        # Désactiver le mode Hauteur libère le point de référence sans effacer la mesure faite
        a.set_active(False)
        self.assertIsNone(a.ref_point)
        self.assertFalse(a.measure_done)
        self.assertFalse(a.ref_sel)
        self.assertEqual(sum(r["text"].startswith("↕") for r in json.loads(a.results())), 1)
        # En rallumant sur une photo déjà visée (p1) : plus de guide vertical ni de hauteur ; ailleurs (p3 à 120 m) : rien du tout
        self.show("p1")
        self.assertFalse(any(m.get("vertical") for m in json.loads(a.viewer_marks())))
        lon3, lat3 = triangulation._geographic(0.0, 120.0, 5.0415, 47.3220)
        a.set_picture(json.dumps({
            "id": "p3", "collection": "s1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon3, lat3]},
            "properties": {"view:azimuth": 0, "datetime": "2026-01-01T00:00:00Z",
                           "pers:interior_orientation": {"field_of_view": 360}}, "links": []}))
        a.set_active(True)
        self.assertEqual(json.loads(a.viewer_marks()), [])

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

    def test_releve(self):
        a = self.app
        a.set_mode("releve")
        self.sighted(self.A)
        a.set_releve(0, json.dumps({"distance_bord_m": 2.4, "essence": "tilleul"}))
        self.show("p2")
        self.aim("p2", self.B)  # une seule visée : gardé sur cette photo
        self.assertGreater(json.loads(a.state())["single_m"], 0)
        a.keep_single()
        a.set_releve(1, json.dumps({"distance_bord_m": 3, "essence": "chêne", "etat": "penché"}))
        first, second = json.loads(a.export_geojson(True))["features"]
        self.assertEqual((first["properties"]["distance_bord_m"], first["properties"]["essence"], first["properties"]["nb_visees"]),
                         (2.4, "tilleul", 2))
        self.assertEqual((second["properties"]["etat"], second["properties"]["nb_visees"], first["properties"].get("etat")),
                         ("penché", 1, None))
        target = triangulation._geographic(self.B[0], self.B[1], 5.0415, 47.3220)
        self.assertLess(math.hypot(*triangulation._local(*second["geometry"]["coordinates"], *target)), 0.05)
        self.assertEqual(json.loads(a.export_geojson())["features"], [])  # mesures sans les objets relevés
        a.set_mode("tri")
        a.clear_all()  # « Tout effacer » hors relevé : objets relevés gardés
        self.assertEqual(len(json.loads(a.export_geojson(True))["features"]), 2)

    def test_tout_effacer_objet_vertical_en_cours(self):
        """« Tout effacer » efface les clics non validés de l'objet vertical, sans toucher aux calages validés."""
        a = self.app
        a.set_mode("tilt")
        self.show("p1")
        a.click(0.62, -0.12)
        a.click(0.64, 0.35)
        self.assertTrue(json.loads(a.state())["can_clear"])
        a.clear_all()
        self.assertEqual(a.tilt_clicks, [])
        self.assertFalse(json.loads(a.state())["can_clear"])

    def test_tout_effacer_grise_sans_effet_hors_releve(self):
        """Un objet relevé reste hors du mode relevé : « Tout effacer » y est grisé, et actif dans le mode relevé."""
        a = self.app
        a.set_mode("releve")
        self.sighted(self.A)
        self.assertTrue(json.loads(a.state())["can_clear"])
        a.set_mode("height")
        self.assertFalse(json.loads(a.state())["can_clear"])
        a.clear_all()
        self.assertTrue(a.has_releve())
        a.set_mode("releve")
        self.assertTrue(json.loads(a.state())["can_clear"])

    def test_couche(self):
        """Couche importée : point et ligne proches projetés dans la photo (à plat, sans LiDAR HD), point lointain écarté."""
        a = self.app
        self.show("p1")
        here = lambda east, north: list(triangulation._geographic(east, north, 5.0415, 47.3220))
        self.assertEqual(a.set_overlay(json.dumps([
            {"id": 0, "geometry": {"type": "Point", "coordinates": here(5.0, 3.0)}},
            {"id": 1, "geometry": {"type": "LineString", "coordinates": [here(5.0, 3.0), here(0.0, 3.0)]}},
            {"id": 2, "geometry": {"type": "Point", "coordinates": here(500.0, 0.0)}}])), 3)
        marks = json.loads(a.overlay_marks())
        self.assertEqual([(m["id"], m["kind"]) for m in marks], [(1, "ligne"), (0, "point")])  # du plus proche au plus loin
        yaw, pitch = marks[1]["points"][0]
        self.assertAlmostEqual(yaw, math.atan2(5.0, 3.0), places=6)
        self.assertAlmostEqual(pitch, -math.atan2(self.CAMERA, math.hypot(5.0, 3.0)), places=6)
        a.set_overlay("[]")
        self.assertEqual(a.overlay_marks(), "[]")

    def test_couche_attend_le_sol_de_la_camera(self):
        """Couche : rien de dessiné tant que le sol de la caméra se lit (pas de saut) ; sans réponse, objets à plat."""
        a, host = self.app, web_app.host
        waiting, old = [], host.fetch_json
        host.fetch_json = lambda url, done, timeout_ms=None: waiting.append((done, timeout_ms))
        try:
            self.show("p1")
            here = lambda east, north: list(triangulation._geographic(east, north, 5.0415, 47.3220))
            a.set_overlay(json.dumps([{"id": 0, "geometry": {"type": "Point", "coordinates": here(5.0, 3.0)}}]))
            self.assertEqual(a.overlay_marks(), "[]")
            done, timeout_ms = waiting[-1]
            self.assertEqual(timeout_ms, a.OVERLAY_TIMEOUT_MS)
            done(None, "pas de réponse en 5 s")  # délai dépassé : à plat
            _yaw, pitch = json.loads(a.overlay_marks())[0]["points"][0]
            self.assertAlmostEqual(pitch, -math.atan2(self.CAMERA, math.hypot(5.0, 3.0)), places=6)
        finally:
            host.fetch_json = old

    def test_couche_sol_garde_entre_photos(self):
        """Sol LiDAR HD de la couche gardé par sommet : la photo voisine ne relit que sa caméra ; objet sur le sol."""
        a, host = self.app, web_app.host
        asked = []
        old = host.fetch_json
        host.fetch_json = lambda url, done, timeout_ms=None: done({"features": []}, None) if "lon=" not in url else (
            asked.append(url), done({"elevations": [{"z": 200.0}] * (url.split("lon=")[1].split("&")[0].count("|") + 1)}, None))
        try:
            self.show("p1")
            here = lambda east, north: list(triangulation._geographic(east, north, 5.0415, 47.3220))
            a.set_overlay(json.dumps([{"id": 0, "geometry": {"type": "LineString", "coordinates": [here(5.0, 3.0), here(5.0, 30.0)]}}]))
            a.overlay_marks()
            first = asked[-1].split("lon=")[1].split("&")[0].count("|") + 1
            self.assertGreater(first, 2)  # caméra et sommets (ligne redécoupée)
            self.show("p2")
            before = len(asked)
            marks = json.loads(a.overlay_marks())
            self.assertEqual(len(asked), before + 1)
            self.assertEqual(asked[-1].split("lon=")[1].split("&")[0].count("|") + 1, 1)  # caméra de p2 seulement
            a.overlay_marks()
            self.assertEqual(len(asked), before + 1)  # tout est connu : plus de lecture
            _yaw, pitch = marks[0]["points"][0]  # sol de niveau avec la caméra : comme à plat
            self.assertAlmostEqual(pitch, -math.atan2(self.CAMERA, math.hypot(5.0, 3.0 - 6.0)), places=6)
        finally:
            host.fetch_json = old

    def test_point_au_dessus_du_sol(self):
        """Étiquette de la parcelle visée : point de la carte à 1,50 m du sol (sol de niveau), dans la photo ; à la
        hauteur de la caméra, il est à l'horizon."""
        a = self.app
        self.show("p1")
        at = triangulation._geographic(5.0, 3.0, 5.0415, 47.3220)
        p = json.loads(a.view_point(*at, 1.5))
        self.assertAlmostEqual(p["yaw"], math.atan2(5.0, 3.0), places=6)
        self.assertAlmostEqual(p["pitch"], -math.atan2(self.CAMERA - 1.5, math.hypot(5.0, 3.0)), places=6)
        self.assertAlmostEqual(json.loads(a.view_point(*at, self.CAMERA))["pitch"], 0.0, places=9)
        # Sol lu sous la caméra et sous le point (LiDAR HD) : point 1 m plus bas, étiquette d'autant plus basse
        old, redrawn = precision.fetch_terrain, []
        precision.fetch_terrain = lambda points, done, timeout_ms=None: done([300.0, 299.0], "LiDAR HD", None)
        a.notify = lambda: redrawn.append(1)
        try:
            far = triangulation._geographic(5.0, 3.5, 5.0415, 47.3220)  # autre point : pas encore lu
            p = json.loads(a.view_point(*far, 1.5))
        finally:
            precision.fetch_terrain = old
        self.assertEqual(redrawn, [1])
        self.assertAlmostEqual(p["pitch"], -math.atan2(self.CAMERA - 1.5 + 1.0, math.hypot(5.0, 3.5)), places=6)

    def test_calage_objet_trop_court(self):
        """Calage manuel : un objet dont le sommet est à moins de 3° au-dessus du pied n'est pas validable : consigne
        avec la raison et la valeur, bouton grisé (tilt_ready faux), refus posé, rien d'enregistré ; à 5°, accepté."""
        a = self.app
        a.set_mode("tilt")
        self.show("p1")
        a.click(0.62, -0.12)
        a.click(0.62, -0.12 + math.radians(1.5))
        state = json.loads(a.state())
        self.assertTrue(state["tilt_placed"])
        self.assertFalse(state["tilt_ready"])
        text = a.status()
        self.assertIn("Sommet trop proche du pied (1,5° ; au moins 3°)", text)
        a.validate_tilt()
        self.assertIn("Sommet trop proche du pied", a.take_refusal())
        self.assertEqual(a.take_refusal(), "")  # une seule fois
        self.assertEqual(json.loads(a.calibration_json()).get("verticals", {}).get("p1", []), [])
        self.assertTrue(json.loads(a.state())["tilt_placed"])  # clics gardés, croix déplaçable
        a.click(0.62, -0.12 + math.radians(1.5), True)  # sélection de la croix du sommet
        a.click(0.62, -0.12 + math.radians(5.0))
        state = json.loads(a.state())
        self.assertTrue(state["tilt_ready"])
        self.assertIn("1 objet calé", a.validate_tilt())
        self.assertEqual(a.take_refusal(), "")
        self.assertEqual(len(json.loads(a.calibration_json())["verticals"]["p1"]), 1)

    def test_calage_objet_vertical(self):
        """Calage : pied, sommet, sommet sélectionné sur sa croix puis déplacé, validation (navigateur.html)."""
        a = self.app
        a.set_mode("tilt")
        self.show("p1")
        a.click(0.62, -0.12)
        a.click(0.64, 0.35)
        marks = lambda: [m["points"] for m in json.loads(a.viewer_marks()) if m.get("calage")]
        self.assertEqual(marks(), [[[0.62, -0.12, False], [0.64, 0.35, False]]])
        a.click(0.64 + 0.0029, 0.35, False)  # la page n'a pas vu de croix (à 10 px au zoom fort) : pas de sélection
        self.assertFalse(marks()[0][1][2])
        a.click(0.64, 0.35, True)  # sur la croix : sélectionné
        self.assertTrue(marks()[0][1][2])
        a.click(0.625, 0.35)  # nouvelle position
        self.assertEqual(marks()[0][1], [0.625, 0.35, False])
        self.assertIn("1 objet calé", a.validate_tilt())
        self.assertEqual(marks(), [])  # croix effacées après validation
        self.assertEqual(len(json.loads(a.calibration_json())["verticals"]["p1"]), 1)
        other = App(lambda *args: None)  # calage gardé dans le navigateur, relu au chargement
        host.install(**HOST)
        self.assertTrue(other.load_calibration(a.calibration_json()))
        self.assertEqual(json.loads(other.calibration_json())["verticals"], json.loads(a.calibration_json())["verticals"])

    def test_effacer_retablir(self):
        a = self.app
        a.set_mode("tri")
        self.sighted(self.A)
        self.sighted(self.B)
        kept = lambda: [f for f in json.loads(a.map_geojson())["features"] if f["properties"]["kind"] == "triangule"]
        self.assertEqual(len(kept()), 2)
        self.assertEqual(a.undo(), "Point B effacé.")
        self.assertEqual(len(kept()), 1)
        self.assertEqual(a.redo(), "Rétabli.")
        self.assertEqual(len(kept()), 2)

    def test_bandes_triangulees(self):
        """Passage piéton : coins des bandes (0,50 m, de 8 à 11 m devant la première, à 1,5 m au moins de l'axe des
        photos : dans l'axe, visées parallèles) triangulés depuis les deux photos ; largeur de chaque bande au millimètre."""
        self.app.set_mode("tri")
        corners = lambda: [f["geometry"]["coordinates"] for f in json.loads(self.app.map_geojson())["features"]
                           if f["properties"]["kind"] == "triangule"]
        origin = (5.0415, 47.3220)
        for k, left in enumerate((-4.0, -3.0, -2.0, 1.5, 2.5, 3.5)):  # hors de l'axe des photos : visées presque parallèles
            for north in (8.0, 11.0):
                self.sighted((left, north, 0.0))
                a = corners()[-1]
                self.sighted((left + 0.5, north, 0.0))
                b = corners()[-1]
                ea, na = triangulation._local(*a[:2], *origin)
                eb, nb = triangulation._local(*b[:2], *origin)
                self.assertAlmostEqual(eb - ea, 0.5, delta=0.001, msg=f"bande {k}, à {north} m")
                self.assertAlmostEqual(nb - na, 0.0, delta=0.001)
                self.assertAlmostEqual(ea, left, delta=0.002)

    def test_droite_nez(self):
        """Droite au sol devant le nez (App.nose_line) : sol plat, photo non inclinée, cap 0 : un point à x m à droite de l'axe,
        d m devant, est au cap atan2(x, d) et à l'élévation -atan(H / hypot(x, d)) ; positif = à droite."""
        self.show("p1")
        line = json.loads(self.app.nose_line(5.0))
        self.assertEqual((line["d"], line["hauteur"], line["roulis_campagne"]), (5.0, self.CAMERA, 0.0))
        offsets = [p[0] for p in line["points"]]
        self.assertEqual((offsets[0], offsets[-1], len(offsets)), (-12.0, 12.0, 481))
        for x, yaw, pitch in line["points"]:
            self.assertAlmostEqual(yaw, math.atan2(x, 5.0), delta=1e-5)
            self.assertAlmostEqual(pitch, -math.atan(self.CAMERA / math.hypot(x, 5.0)), delta=1e-5)
        here = self.app.item["geometry"]["coordinates"][:2]
        a = triangulation._local(*line["lonlat"][0], *here)
        b = triangulation._local(*line["lonlat"][1], *here)
        self.assertAlmostEqual(math.hypot(*a), math.hypot(12.0, 5.0), delta=0.02)
        self.assertAlmostEqual(math.hypot(*b), math.hypot(12.0, 5.0), delta=0.02)
        axis = math.radians(self.app.largeur._nose_axis())
        along = (b[0] - a[0]) * math.sin(axis) + (b[1] - a[1]) * math.cos(axis)  # droite perpendiculaire à l'axe
        self.assertLess(abs(math.degrees(math.asin(along / math.hypot(b[0] - a[0], b[1] - a[1])))), 1.0)
        self.assertGreater(next(p[1] for p in line["points"] if p[0] == 3.0), 0)  # à droite : cap relatif positif
        self.assertEqual(json.loads(self.app.nose_line())["d"], 5.0)  # défaut : 5 m devant la caméra
        self.assertEqual(json.loads(self.app.nose_line())["d_min"], 4.5)  # butée près hors CD21
        self.assertIn("error", json.loads(App(lambda *args: None).nose_line()))  # sans photo
        host.install(**HOST)

    def test_droite_nez_rotation(self):
        """Rotation à la main de la droite : 0° identique à l'ancien résultat ; 30° (sens trigonométrique vu du dessus) autour du
        point au droit de la caméra : ce point ne bouge pas, le côté droit avance de x·sin 30°, la droite a la direction tournée."""
        self.show("p1")
        base = json.loads(self.app.nose_line(5.0))
        self.assertEqual(json.loads(self.app.nose_line(5.0, 0.0)), base)
        turned = json.loads(self.app.nose_line(5.0, 30.0))
        self.assertEqual(turned["points"][240], base["points"][240])  # x = 0
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        for x in (4.0, -4.0):
            k = 240 + round(x / 0.05)
            _, yaw, pitch = turned["points"][k]
            right, forward = x * c, 5.0 + x * s
            self.assertAlmostEqual(yaw, math.atan2(right, forward), delta=1e-5)
            self.assertAlmostEqual(pitch, -math.atan(self.CAMERA / math.hypot(right, forward)), delta=1e-5)
        here = self.app.item["geometry"]["coordinates"][:2]
        a = triangulation._local(*turned["lonlat"][0], *here)
        b = triangulation._local(*turned["lonlat"][1], *here)
        axis = math.radians(self.app.largeur._nose_axis())
        along = (b[0] - a[0]) * math.sin(axis) + (b[1] - a[1]) * math.cos(axis)  # avancée du côté droit, vers l'avant
        self.assertAlmostEqual(math.degrees(math.asin(along / math.hypot(b[0] - a[0], b[1] - a[1]))), 30.0, delta=1.0)
        self.assertEqual(json.loads(self.app.nose_line(5.0, 90.0))["points"], json.loads(self.app.nose_line(5.0, 45.0))["points"])

    def test_droite_nez_relief(self):
        """Droite au nez sur le relief LiDAR HD : pente en long de 5 % (vers l'avant, cap 0) et dévers de 2 % (vers l'est) ; un point
        à x m à droite, d m devant, a un sol à dz = 0,05 d + 0,02 x au-dessus de celui de la caméra : élévation -atan2(H - dz, distance
        horizontale), cap inchangé. Relief en lecture : sol plat jusqu'à son arrivée, droite alors refaite ; relief indisponible :
        sol plat (ancien résultat)."""
        self.show("p1")
        flat = json.loads(self.app.nose_line(5.0))
        self.assertEqual((flat["sol"], flat["sol_sigma"], flat["sol_en_lecture"]), ("plat (relief indisponible)", None, False))
        self.assertNotIn("sol_dz", flat)
        here = self.app.item["geometry"]["coordinates"][:2]
        waiting, old = [], web_app.precision.fetch_terrain

        def terrain(points, done):  # MNT synthétique : 100 m + 5 % vers le nord + 2 % vers l'est ; la réponse arrive plus tard
            def east_north(p):
                return triangulation._local(p[0], p[1], *here)
            waiting.append(lambda: done([100.0 + 0.05 * east_north(p)[1] + 0.02 * east_north(p)[0] for p in points], "LiDAR HD", None))

        web_app.precision.fetch_terrain = terrain
        try:
            self.app.largeur.nose_ground.clear()
            first = json.loads(self.app.nose_line(5.0))
            self.assertTrue(first["sol_en_lecture"])
            self.assertEqual(first["points"], flat["points"])  # en attendant : sol plat
            waiting.pop()()
            line = json.loads(self.app.nose_line(5.0))
            pending_far = json.loads(self.app.nose_line(7.0))
            self.assertTrue(pending_far["sol_en_lecture"])
            self.assertEqual(pending_far["sol_dz"], line["sol_dz"])  # relief précédent gardé en attendant la réponse
            waiting.pop()()
            done_far = json.loads(self.app.nose_line(7.0))
            self.assertFalse(done_far["sol_en_lecture"])
        finally:
            web_app.precision.fetch_terrain = old
        self.assertEqual((line["sol"], line["sol_sigma"], line["sol_en_lecture"]), ("LiDAR HD", 0.08, False))
        for x, yaw, pitch in line["points"]:
            dz = 0.05 * 5.0 + 0.02 * x
            self.assertAlmostEqual(yaw, math.atan2(x, 5.0), delta=1e-5)
            self.assertAlmostEqual(pitch, -math.atan2(self.CAMERA - dz, math.hypot(x, 5.0)), delta=2e-4)
        self.assertGreater(max(abs(a[2] - b[2]) for a, b in zip(flat["points"], line["points"])), 0.03)  # 25 cm sur 1,9 m
        dz = dict(line["sol_dz"])
        self.assertAlmostEqual(dz[-3.0], 0.25 - 0.06, delta=0.01)
        self.assertAlmostEqual(dz[4.0], 0.25 + 0.08, delta=0.01)
        host.install(**HOST)

    def test_droite_nez_verticales(self):
        """Droite au nez : la verticale lue dans la photo (verticales à seuil élargi de la vue du dessus, birdeye_loose) change la
        projection de la droite ; sans elle, rien de changé (source « aucune »)."""
        self.show("p1")
        before = json.loads(self.app.nose_line(5.0))
        self.assertEqual(before["inclinaison_source"], "aucune")
        r = math.tan(math.radians(-3.5))
        norm = math.sqrt(1 + r * r)
        self.app.pose.birdeye_loose["p1"] = {"up": [r / norm, 0.0, 1 / norm], "sigma": 0.3}  # cap 0 : penchée de 3,5° vers l'ouest
        after = json.loads(self.app.nose_line(5.0))
        self.assertEqual((after["inclinaison_source"], after["inclinaison_sigma"]), ("verticales (seuil élargi)", 0.3))
        gap = max(abs(a[2] - b[2]) for a, b in zip(before["points"], after["points"]))
        self.assertGreater(gap, 0.02)  # pitch à 12 m de côté : environ 3,5° x sin(angle) = plusieurs centièmes de radian
        host.install(**HOST)

    def test_droite_nez_vue_du_dessus(self):
        """Droite au nez : l'inclinaison tirée de la route par la vue du dessus (birdeye_tilt_set) passe avant les verticales, pour sa
        photo seulement ; « réglée à la main » signalé ; « null » la retire ; rien de changé (faux) si la valeur est la même."""
        self.show("p1")
        r = math.tan(math.radians(-3.5))
        norm = math.sqrt(1 + r * r)
        self.app.pose.birdeye_loose["p1"] = {"up": [r / norm, 0.0, 1 / norm], "sigma": 0.3}
        loose = json.loads(self.app.nose_line(5.0))
        r = math.tan(math.radians(2.0))
        norm = math.sqrt(1 + r * r)
        tilt = json.dumps({"up": [r / norm, 0.0, 1 / norm], "sigma": 0.8, "manual": False})
        self.assertTrue(self.app.birdeye_tilt_set("p1", tilt))
        self.assertFalse(self.app.birdeye_tilt_set("p1", tilt))
        self.assertFalse(self.app.birdeye_tilt_set("autre", "null"))
        line = json.loads(self.app.nose_line(5.0))
        self.assertEqual((line["inclinaison_source"], line["inclinaison_sigma"]), ("vue du dessus", 0.8))
        self.assertGreater(max(abs(a[2] - b[2]) for a, b in zip(loose["points"], line["points"])), 0.02)
        self.assertTrue(self.app.birdeye_tilt_set("p1", tilt.replace("false", "true")))
        self.assertEqual(json.loads(self.app.nose_line(5.0))["inclinaison_source"], "vue du dessus (réglée à la main)")
        self.assertTrue(self.app.birdeye_tilt_set("p1", "null"))  # vue du dessus revenue aux verticales
        self.assertEqual(json.loads(self.app.nose_line(5.0)), loose)
        self.app.birdeye_tilt_set("p2", tilt)  # une autre photo : sans effet sur celle-ci
        self.assertEqual(json.loads(self.app.nose_line(5.0)), loose)
        host.install(**HOST)

    def test_droite_nez_hauteur_et_sol_de_la_vue_du_dessus(self):
        """Droite au nez : la hauteur de la couche de la vue du dessus (monture, parallaxe) passe avant l'altitude GPS, et son terrain
        lissé remplace le MNT brut (écart de largeur de 7 % : 1,80 m au lieu de 1,93 m, creux de la chaussée) ; sans elle, rien ne change
        pour les autres photos."""
        self.show("p1")
        before = json.loads(self.app.nose_line(5.0))
        lon, lat = self.app.item["geometry"]["coordinates"][:2]
        n = 31
        z = [0.0] * (n * n)
        for j in range(n):
            for i in range(n):
                z[j * n + i] = 0.02 * (i - 15)  # sol qui monte de 2 cm par mètre vers l'est
        tilt = {"up": None, "sigma": 0.5, "manual": False, "height": 1.93, "height_sigma": 0.04,
                "ground": {"lon": lon, "lat": lat, "n": n, "step": 1.0, "z": z, "ref": 0.0}}
        self.assertTrue(self.app.birdeye_tilt_set("p1", json.dumps(tilt)))
        line = json.loads(self.app.nose_line(5.0))
        self.assertEqual((line["hauteur"], line["hauteur_source"], line["sigma_h"]), (1.93, "vue du dessus", 0.04))
        self.assertEqual(line["sol"], "LiDAR HD (vue du dessus)")
        self.assertFalse(line["sol_en_lecture"])
        dz = {x: v for x, v in line["sol_dz"]}
        self.assertAlmostEqual(dz[3.0] - dz[-3.0], 0.12 * abs(math.sin(math.radians(self.app.largeur._nose_axis() + 90))), delta=0.02)
        self.assertEqual(json.loads(self.app.nose_line(5.0))["inclinaison_source"], before["inclinaison_source"])  # up absent : pas de route
        called = []
        old_fetch = web_app.precision.fetch_terrain
        web_app.precision.fetch_terrain = lambda *args: called.append(args)
        try:
            self.app.largeur.nose_ground.clear()
            flat_tilt = {"up": None, "sigma": 0.5, "manual": False, "height": 1.93, "height_sigma": 0.04, "ground": None, "flat": True}
            self.assertTrue(self.app.birdeye_tilt_set("p1", json.dumps(flat_tilt)))
            flat_line = json.loads(self.app.nose_line(5.0))
            self.assertEqual((flat_line["sol"], flat_line["sol_en_lecture"]), ("plat (vue du dessus)", False))
            self.assertNotIn("sol_dz", flat_line)
            self.assertEqual(called, [])
        finally:
            web_app.precision.fetch_terrain = old_fetch
        self.assertTrue(self.app.birdeye_tilt_set("p1", "null"))
        self.assertEqual(json.loads(self.app.nose_line(5.0))["hauteur"], before["hauteur"])
        host.install(**HOST)

    @staticmethod
    def _up(roll):
        """Verticale penchée de roll° vers la droite d'un cap nord (comme groundUp de src/dessus.js)."""
        r = math.tan(math.radians(roll))
        norm = math.sqrt(1 + r * r)
        return [r / norm, 0.0, 1 / norm]

    def test_ordre_inclinaison(self):
        """Un seul ordre d'inclinaison (Calibration.tilt) pour les mesures et la droite au nez, un cas par rang : 1 réglage de la
        vue du dessus, 2 clics, 3 verticales, 4 LiDAR, 5 verticales à seuil élargi, 6 roulis par défaut de la campagne seul, 7 rien."""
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
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))
        self.assertEqual(source(), "clics + verticales")  # 2 : un objet complété par les verticales
        cal.add_vertical(pic, (100.0, -11.3), (100.0, 21.8))
        self.assertEqual(source(), "clics")  # 2 : deux objets
        self.assertTrue(a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False})))  # 1
        self.assertEqual((source(), cal.tilt(pic)["sigma"]), ("vue du dessus", 0.8))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": True}))
        self.assertEqual(source(), "vue du dessus (réglée à la main)")
        self.assertEqual(cal.tilt(pic, photo_only=True)["source"], "clics")  # la vue du dessus ne relit pas son propre réglage
        a.birdeye_tilt_set(pic, "null")
        cal.clear_tilt(pic)
        del cal.auto[pic]
        a.pose.birdeye_loose.clear()
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # photo seule : ni roulis par défaut de la campagne ni seuil élargi
        self.assertEqual(source(), "roulis de campagne")
        self.show(pic)  # même photo hors campagne : rien
        self.assertIsNone(cal.tilt(pic))

    @staticmethod
    def _share(cross, share=0.7):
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
        """Rang 6 : défaut de campagne + 70 % du dévers du LiDAR HD (route qui monte à droite de 2° : véhicule penché à gauche, roulis
        négatif) ; le dévers est écarté sur un pont et avec le terrain RGE ALTI ; rangs 1 à 5 inchangés."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        want = self._share(2.0)
        self.assertAlmostEqual(want, -1.4, delta=0.01)  # penché à gauche : négatif
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        self.assertEqual(self._roll_of(pic), ("roulis de campagne", 1.0))  # sans dévers : le défaut seul
        self._lidar(pic, 2.0)
        source, roll = self._roll_of(pic)
        self.assertEqual(source, "roulis de campagne")
        self.assertAlmostEqual(roll, 1.0 + want, places=6)  # CD21 2025 : défaut + part du dévers
        self.assertAlmostEqual(a.pose._roll_default(a.item, pic), 1.0 + want, places=9)
        self.assertTrue(cal.tilt(pic)["fallback"])
        self.assertEqual(cal.tilt(pic)["sigma"], calibration.UNCALIBRATED)
        self.assertEqual(a.pose._roll_label(a.item), "roulis par défaut (70 % du dévers + campagne 2025)")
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
        self.app.calibration._tilts.clear()
        self.app.pose._flat_ground = lambda pose: False  # pas de pont à moins de BRIDGE_FLAT_RADIUS (BD TOPO non interrogée ici)

    @staticmethod
    def _ground_up(slope, cross, pitch=0.0, defect=0.0, share=0.7):
        """Verticale vraie vue de la caméra, cap nord : groundUp de src/dessus.js (tangentes ajoutées), d'après la pente et le dévers (degrés)."""
        ga = math.tan(math.radians(slope)) + math.tan(math.radians(pitch))
        gs = -(math.tan(math.radians(defect)) - share * math.tan(math.radians(cross)))
        n = math.sqrt(ga * ga + gs * gs + 1)
        return [gs / n, ga / n, 1 / n]

    def test_route_au_rang_6(self):
        """Rang 6 « route (LiDAR HD) + profil » : pente LiDAR sous la caméra + tangage du profil, 70 % du dévers + défaut de roulis, incertitude
        ROUTE_* ; même verticale que la vue du dessus par la route (groundUp). Conditions : sol LiDAR HD, ni pont ni pont proche, relief non
        douteux ; sinon, le rang 6 d'avant (« roulis de campagne », UNCALIBRATED)."""
        a, cal, pic = self.app, self.app.calibration, "p1"
        self.show(pic, "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)  # CD21 monture haute : défaut de roulis +1°, tangage +0,2°
        self._route(pic, 3.0, 2.0)
        t = cal.tilt(pic)
        self.assertEqual((t["source"], t["fallback"], t["sigma"]), ("route (LiDAR HD) + profil", True, 1.17))
        self.assertEqual((t["sigma_pitch"], t["sigma_roll"]), (0.5, 1.17))
        for got, want in zip(t["up"], self._ground_up(3.0, 2.0, pitch=0.2, defect=1.0)):
            self.assertAlmostEqual(got, want, places=5)  # la vue du dessus par la route : la même verticale, à la précision des angles près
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
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})  # verticales à seuil élargi (5) : devant la route
        self.assertEqual(cal.tilt(pic)["source"], "verticales (seuil élargi)")
        a.pose.birdeye_loose.clear()
        cal.add_vertical(pic, (10.0, -11.3), (10.0, 21.8))  # un objet à la main : complété par la route
        self.assertEqual(cal.tilt(pic)["source"], "clics + route (LiDAR HD) + profil")
        self.assertIn("à la main, avec route (LiDAR HD) + profil", a.pose._tilt_line()[0])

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
            self.assertAlmostEqual(got, want, places=5)
        self.assertFalse(a.birdeye_tilt_set(pic, json.dumps({"up": None, "sigma": 0.5, "manual": False, "pitch_read": 0.45})))  # rien de changé
        self.assertIn("tangage lu sur les raccords", a.pose._tilt_line()[0])
        self.assertEqual(cal.tilt(pic, photo_only=True), None)  # la vue du dessus ne relit pas ce qu'elle a produit
        cal.auto[pic]["verticals"] = {"up": self._up(1.0), "count": 5, "sigma": 0.2}
        cal._tilts.clear()
        self.assertEqual(cal.tilt(pic)["source"], "verticales")  # les verticales de la photo restent devant
        cal.auto[pic]["verticals"] = None
        cal._tilts.clear()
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
        self.assertEqual(json.loads(a.calage_manuel())["pitch_label"], a.pose._pitch_label(a.item))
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
        self.assertEqual([(p["pitch"], p["pitch_sigma"]) for p in profiles.values() if p.get("sequences")], [(0.75, 0.1), (0.35, 0.1), (-0.15, 0.1), (-0.85, 0.1)])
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
        self.assertEqual(a.pose._roll_label(a.item), "roulis par défaut (70 % du dévers)")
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
        """Ligne d'état : la source (vue du dessus, seuil élargi, roulis par défaut de la campagne seul) et son incertitude."""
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
        a.pose._set_loose(pic, {"up": self._up(2.0), "sigma": 0.4})
        self.assertEqual(a.pose._tilt_line(), ("inclinaison calée par les verticales de la photo, seuil élargi (±0,4°)", False))
        a.birdeye_tilt_set(pic, json.dumps({"up": self._up(3.0), "sigma": 0.8, "manual": False}))
        self.assertEqual(a.pose._tilt_line(), ("inclinaison calée dans la vue du dessus (±0,8°)", False))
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

    def test_droite_nez_roulis_campagne(self):
        """Droite au nez, photo du CD21 en 2025 sans autre inclinaison : roulis par défaut de la campagne seul (-1°), comme avant l'ordre unique
        (verticale penchée de -1° vers la droite du cap, untilt inverse) ; source et incertitude annoncées."""
        self.show("p1", "2025-07-03T10:53:25Z", Pose.FLEET_PRODUCER)
        line = json.loads(self.app.nose_line(5.0))
        self.assertEqual((line["inclinaison_source"], line["inclinaison_sigma"], line["roulis_campagne"]),
                         ("roulis de campagne", calibration.UNCALIBRATED, 1.0))  # véhicule penché de 1° à droite
        self.assertIn("tangage +0,2° de la campagne", line["tangage_libelle"])  # monture haute 2025 : tangage du profil
        up = calibration.up_from_components(0.2, -1.0, 0.0)  # la verticale du cœur : penchée de 1° à gauche, de 0,2° vers l'avant (profil)
        for x, yaw, pitch in line["points"][::40]:
            bearing, elev = math.degrees(math.atan2(x, 5.0)), -math.degrees(math.atan2(line["hauteur"], math.hypot(x, 5.0)))
            want_yaw, want_pitch = calibration.untilt(up, bearing % 360, elev, inverse=True)
            self.assertAlmostEqual(yaw, math.radians((want_yaw + 540) % 360 - 180), delta=1e-5)
            self.assertAlmostEqual(pitch, math.radians(want_pitch), delta=1e-5)

    def test_droite_nez_profondeur(self):
        """Droite glissée en profondeur : distance bornée par le nez (près) et par le nez + écart à la photo suivante + 1 m (loin),
        nez + 6 m sans suivante connue ; le centre de la droite est à la distance demandée, perpendiculaire à l'axe ; les
        décalages latéraux restent des mètres (la table des points ne change pas de décalages)."""
        self.show("p1")
        line = json.loads(self.app.nose_line(9.0))
        self.assertEqual((line["d_min"], line["d_max"], line["d"]), (4.5, 10.5, 9.0))  # sans suivante : nez + 6 m
        self.assertEqual(json.loads(self.app.nose_line(2.0))["d"], 4.5)  # plus près que le nez : butée
        self.assertEqual(json.loads(self.app.nose_line(99.0))["d"], 10.5)
        self.assertEqual(json.loads(self.app.nose_line())["d"], 5.0)  # défaut : 5 m
        for x, yaw, pitch in line["points"][::60]:
            self.assertAlmostEqual(yaw, math.atan2(x, 9.0), delta=1e-5)
            self.assertAlmostEqual(pitch, -math.atan(self.CAMERA / math.hypot(x, 9.0)), delta=1e-5)
        here = self.app.item["geometry"]["coordinates"][:2]
        a = triangulation._local(*line["lonlat"][0], *here)
        b = triangulation._local(*line["lonlat"][1], *here)
        self.assertAlmostEqual(((a[1] + b[1]) / 2), 9.0, delta=0.05)  # centre à 9 m devant (cap 0)
        lon, lat = triangulation._geographic(0.0, 7.0, *here)  # suivante à 7 m : butée lointaine 4,5 + 7 + 1
        self.app.item["links"] = [{"rel": "next", "href": "http://x/items/n1"}]
        self.app.neighbours["n1"] = {"id": "n1", "geometry": {"type": "Point", "coordinates": [lon, lat]}}
        line = json.loads(self.app.nose_line(50.0))
        self.assertAlmostEqual(line["d_max"], 12.5, delta=0.05)
        self.assertAlmostEqual(line["d"], line["d_max"], delta=1e-9)

    def test_droite_nez_virage(self):
        """Droite au nez dans un virage : séquence sur un cercle de 20 m de rayon, photos tous les 5 m ; la droite est radiale
        (perpendiculaire à la trajectoire) là où elle est tracée, pas à la photo (écart de 13° avec l'ancien calcul)."""
        radius, step = 20.0, 5.0
        origin = (5.0415, 47.3220)

        def feature(k):
            a = k * step / radius  # angle parcouru (rad), sens horaire vu de dessus : cap = a
            lon, lat = triangulation._geographic(radius * (1 - math.cos(a)), radius * math.sin(a), *origin)
            links = [{"rel": "prev", "href": f"http://x/items/c{k - 1}"}, {"rel": "next", "href": f"http://x/items/c{k + 1}"}]
            return {"id": f"c{k}", "collection": "s1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {"view:azimuth": math.degrees(a) % 360, "datetime": "2026-01-01T00:00:00Z",
                                   "pers:interior_orientation": {"field_of_view": 360}}, "links": links}
        for k in range(-1, 2):  # précédente et suivante seulement : θ1 se déduit de la corde
            self.app.neighbours[f"c{k}"] = feature(k)
        self.app.set_picture(json.dumps(feature(0)))
        self.app.set_active(True)
        line = json.loads(self.app.nose_line())
        d = line["d"]
        theta0 = self.app.largeur._nose_axis()
        self.assertAlmostEqual(theta0, 0.0, delta=0.5)
        here = self.app.item["geometry"]["coordinates"][:2]
        a = triangulation._local(*line["lonlat"][0], *here)
        b = triangulation._local(*line["lonlat"][1], *here)
        direction = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))  # direction de la droite (est = 0°, sens trigonométrique)
        centre = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        self.assertAlmostEqual(math.hypot(centre[0], centre[1] - d), 0.0, delta=0.05)  # centre à d devant la photo
        radial = math.degrees(math.atan2(centre[1], centre[0] - radius))  # du centre de l'anneau (à l'est) au centre de la droite
        diff = abs((direction - radial + 90) % 180 - 90)  # écart modulo 180° entre la droite et le rayon
        self.assertLess(diff, 2.0)
        self.assertAlmostEqual(abs(line["virage"]), math.degrees(d / radius), delta=2.0)  # 13° environ
        # ancien calcul : droite perpendiculaire à l'axe de la photo (est-ouest), soit 13° du rayon
        self.assertGreater(abs((0.0 - radial + 90) % 180 - 90), 10.0)

    def test_releve_recharge(self):
        """Relevé gardé dans le navigateur (releve_json), remis au rechargement (load_releve)."""
        self.app.set_mode("releve")
        self.sighted(self.A)
        self.app.set_releve(0, json.dumps({"essence": "tilleul"}))
        other = App(lambda *args: None)
        host.install(**HOST)
        other.load_releve(self.app.releve_json())
        self.assertEqual([f["properties"]["essence"] for f in json.loads(other.export_geojson(True))["features"]], ["tilleul"])


class ProfilSurPont(unittest.TestCase):
    """Option « Autoriser le profil sur les ponts » (App.set_edge_bridges) : décochée, sur un pont et à ses abords
    (roads.BRIDGE_FLAT_RADIUS) le profil n'est pas calculé (profil_bloque : fenêtre sans calcul, aucune lecture de terrain) ; cochée, il l'est
    comme ailleurs et porte le drapeau « pont » (avertissement du graphique)."""

    @staticmethod
    def calc(deck_x=0.0, road_x=30.0):
        """Photo en (5, 47) ; pont (niveau 1) d'axe x = deck_x, route au sol d'axe x = road_x, toutes deux orientées nord-sud."""
        lon, lat = 5.0, 47.0
        metre = 1 / 111320.0 / math.cos(math.radians(lat))

        def feature(x, level):
            return {"type": "Feature", "properties": {"cpx_numero": "D1", "nature": "Route à 1 chaussée", "importance": "4",
                                                      "position_par_rapport_au_sol": level},
                    "geometry": {"type": "LineString", "coordinates": [[lon + x * metre, lat - 0.002], [lon + x * metre, lat + 0.002]]}}
        sections = roads.parse_sections({"features": [feature(deck_x, "1"), feature(road_x, "0")]})
        calc = _chutes(
            item={"id": "photo", "geometry": {"coordinates": [lon, lat]}, "properties": {"view:azimuth": 0}},
            _axis=lambda item: 0.0)
        calc.edge_zone, calc.edge_along, calc.edge_bridges = 10.0, Chutes.EDGE_ALONG, False
        calc._fall_sections = lambda lon, lat: sections
        calc._track_line = lambda item, lon, lat: []
        calc._water_across = lambda *a: []
        calc._bridge_fall = lambda *a: {"text": "Pont\nHauteur de chute : 3 m", "title": ""}
        # le MNT donne le fond franchi (6 m plus bas) sous les 20 m du pont, pas le tablier
        calc._terrain = lambda points, done: done(
            [-0.02 * x - (6.0 if abs(y) < 10.0 and abs(x - deck_x) < 8.0 else 0.0)
             for x, y in (web_app.triangulation._local(p[0], p[1], lon, lat) for p in points)], web_app.triangulation.LIDAR_NAME, None)
        return calc

    def test_decochee_pas_de_profil_sur_le_pont(self):
        calc = self.calc()
        calc.request_edges()
        res = calc.fall()
        self.assertTrue(res["profil_bloque"])  # le bouton ouvre la fenêtre sans calcul ; la hauteur de chute du pont reste
        self.assertNotIn("edges", res)
        self.assertIn("Hauteur de chute", res["text"])
        self.assertEqual(calc.edges, {})  # aucune lecture de terrain

    def test_decochee_pas_de_profil_aux_abords(self):
        calc = self.calc(deck_x=12.0, road_x=0.0)  # pont à 12 m : au-delà de BRIDGE_REACH, en deçà de BRIDGE_FLAT_RADIUS
        calc.request_edges()
        res = calc.fall()
        self.assertTrue(res["profil_bloque"] and res["abords"])
        self.assertNotIn("profile", res)
        self.assertEqual(calc.edges, {})

    def test_cochee_profil_calcule_avec_drapeau(self):
        calc = self.calc()
        calc.set_edge_bridges(True)
        res = calc.fall()  # profil pas encore demandé : la hauteur de chute reste, avec la possibilité du profil
        self.assertTrue(res["profil_possible"])
        self.assertNotIn("edges", res)
        self.assertNotIn("profil_bloque", res)
        calc.request_edges()
        calc.fall()  # calcul lancé (ici sans attente), résultat à l'appel suivant
        res = calc.fall()
        self.assertTrue(res["edges"])
        profile = res["profile"]
        self.assertTrue(profile["pont"])
        self.assertTrue(profile["profils"])
        self.assertTrue(any(o["type"] == "pont" for o in profile["en_long"]["ouvrages"]))  # le pont de la photo est un ouvrage de la route
        calc.set_edge_bridges(False)  # décochée de nouveau : retour au message
        res = calc.fall()
        self.assertTrue(res["profil_bloque"])
        self.assertNotIn("edges", res)

    def test_cochee_abords_profil_avec_drapeau(self):
        calc = self.calc(deck_x=12.0, road_x=0.0)
        calc.set_edge_bridges(True)
        calc.request_edges()
        calc.fall()
        res = calc.fall()
        self.assertTrue(res["edges"])
        self.assertTrue(res["profile"]["pont"])

    def test_loin_du_pont_pas_de_drapeau(self):
        calc = self.calc(deck_x=60.0, road_x=0.0)
        calc.request_edges()
        calc.fall()
        self.assertFalse(calc.fall()["profile"]["pont"])


class ProfilSurTablier(unittest.TestCase):
    """Profil en travers d'une photo prise sur un tablier relevé par le RTK (App._deck_under, profile["tablier"]) : la plateforme est
    à l'altitude du tablier, non sur le terrain sous le pont ; bords à la largeur type, chutes et dévers non mesurés."""

    HALF, GAP = 72.0, 1.9

    @staticmethod
    def deck(y):
        return 187.5 + 1.45 * (1 - (y / 72.0) ** 2)  # arc : 188,95 m à la clé, au droit de la photo

    def scene(self, x, y):  # fond franchi à 181,7 m, avec un fossé d'un mètre au-delà de ±4,5 m ; hors du pont, le terrain à 187,5 m
        if abs(y) >= self.HALF:
            return 187.5
        return 181.7 - (1.0 if abs(x) > 4.5 else 0.0)

    def profil(self, works=None, rtk=True, **kw):
        works = works if works is not None else [(1, (0.0, -self.HALF), (0.0, 0.0)), (1, (0.0, 0.0), (0.0, self.HALF))]
        photos = [(0.0, float(y), self.deck(y) + self.GAP) for y in range(-70, 71, 5)] if rtk else []
        quality = {"precise": True, "lidar": True, "height": self.GAP}
        return edges_on(self.scene, ends=([], "D905", works), quality=quality, rtk=photos, **kw)

    def test_tablier_rtk(self):
        res = self.profil()
        profile = res["profile"]
        self.assertAlmostEqual(profile["tablier"]["z"], self.deck(0.0), delta=0.05)
        self.assertEqual((profile["tablier"]["source"], profile["tablier"]["de"], profile["tablier"]["a"]), ("rtk", -72.0, 72.0))
        for entry in profile["profils"]:  # bords à la demi-largeur type (4 m), supposés
            self.assertAlmostEqual(abs(entry["bord"]), 4.0, delta=0.01)
            self.assertFalse(entry["relief"] or entry["manuel"])
        self.assertEqual(profile["resultats"], {})  # ni chute ni dévers lus sur le fond
        self.assertIsNone(profile["plateforme"])
        self.assertIn("Sur le tablier", res["text"])
        self.assertNotIn("Côté", res["text"])  # aucune ligne de chute ni de dévers

    def test_sans_tablier_comme_avant(self):
        # tablier en « droite » (pas de photo RTK) : le dessin d'avant, chute lue sur le terrain sous le pont
        profile = self.profil(rtk=False)["profile"]
        self.assertNotIn("tablier", profile)
        self.assertAlmostEqual(profile["resultats"]["droit"]["chute"][0], 1.0, delta=0.1)

    def test_abords_pas_de_tablier(self):
        profile = self.profil(works=[(1, (0.0, 12.0), (0.0, 80.0))])["profile"]  # pont qui commence à 12 m de la photo
        self.assertNotIn("tablier", profile)



class TestCacheChutes(unittest.TestCase):
    def test_cache_put_eviction_lru(self):
        cache = {}
        web_chutes.Chutes._cache_put(cache, "a", 1, 2)
        web_chutes.Chutes._cache_put(cache, "b", 2, 2)
        web_chutes.Chutes._cache_put(cache, "a", 10, 2)  # « a » devient le plus récent
        web_chutes.Chutes._cache_put(cache, "c", 3, 2)   # « b » doit être évincé
        self.assertEqual(cache, {"a": 10, "c": 3})


class TestOptimisationsPyodide(unittest.TestCase):
    def test_view_projector_equivaut_view_of(self):
        s = App(lambda: None)
        s.item = {
            "id": "p1", "collection": "seq1",
            "geometry": {"coordinates": [4.3, 47.5]},
            "properties": {"view:azimuth": 120.0},
        }
        for tilt in (None, {"up": (0.03, -0.04, 0.99875)}):
            s.calibration.tilt = lambda _pic, t=tilt: t
            s.calibration.pose = lambda _seq, _lon, _lat: {"offset": 3.5}
            proj = s._view_projector()
            for b, e in ((0.0, 0.0), (125.0, -10.0), (295.0, 15.0)):
                ref = s._view_of(b, e)
                yaw, pitch = proj(b, e)
                self.assertAlmostEqual(yaw, ref["yaw"], places=10)
                self.assertAlmostEqual(pitch, ref["pitch"], places=10)

    def test_capture_render_view_float32(self):
        import numpy as np
        src = np.full((32, 64, 3), 180, dtype=np.uint8)
        out = capture.render_view(src, 0.0, True, 0.0, 0.0, 60.0, width=16, height=12, up=(0.01, -0.02, 0.99975))
        self.assertEqual(out.dtype, np.float32)
        self.assertEqual(out.shape, (12, 16, 3))
        self.assertTrue(np.allclose(out, 180.0, atol=1e-3))

    def test_web_tilt_estimate_sans_mutation_globale(self):
        before = (autotilt.MIN_SEGMENTS, autotilt.MAX_SIGMA, calibration.MAX_TILT)
        with mock.patch.object(host, "decode_band", return_value=(None, 0, 100, 200, 0.0)), \
             mock.patch.object(autotilt, "segments", return_value=[]):
            res = web_tilt.estimate(b"fake", 0.0)
        self.assertEqual(res, {"reason": web_tilt.FEW_EDGES})
        self.assertEqual((autotilt.MIN_SEGMENTS, autotilt.MAX_SIGMA, calibration.MAX_TILT), before)

    def test_calibration_inverse3_matrice_singuliere(self):
        self.assertIsNone(calibration._inverse3([[1.0, 2.0, 3.0], [2.0, 4.0, 6.0], [0.0, 1.0, 0.0]]))


if __name__ == "__main__":
    unittest.main()
