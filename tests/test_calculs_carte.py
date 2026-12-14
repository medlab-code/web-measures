# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : mesures sur la carte, export CSV, largeur de la visionneuse, fichiers de la page, géoïde et optimisations Pyodide."""

import csv
import io
import json
import re
import unittest
from pathlib import Path
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_chutes
import web_profils
import web_tilt
from aide_calculs import App
from core import autotilt, calibration, capture, host, triangulation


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
        # Vérification exacte de l'ondulation décodée à une position connue de RAF20
        self.assertAlmostEqual(grille.undulation(3.0, 46.5), 48.2, delta=2.0)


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
            s.calibration.tilt = lambda _pic, hand=False, t=tilt: t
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
