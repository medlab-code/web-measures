# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests unitaires sans réseau de tools/calage-campagne.py (ticket #77)."""

import importlib.util
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

import web_profils
from core import calibration, roads, triangulation


def _load_tool():
    spec = importlib.util.spec_from_file_location("calage_campagne", ROOT / "tools" / "calage-campagne.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


calage = _load_tool()


class CalageCampagneTests(unittest.TestCase):
    def test_missing_days(self):
        profiles = (
            {"producer": "p1", "first": "2025-05-01", "end": "2025-05-05"},
            {"producer": "p2", "first": "2025-05-01", "end": "2025-05-10"},
        )
        dates = ["2025-04-30", "2025-05-01", "2025-05-04", "2025-05-05", "2025-05-06"]
        self.assertEqual(calage.missing_days(dates, profiles, "p1"), ["2025-04-30", "2025-05-05", "2025-05-06"])

    def test_detect_break_segment_days_and_build_proposals(self):
        day1 = {
            "date": "2025-06-22",
            "sample_photos": ["photo-1"],
            "height": {"n": 4, "med": 1.93, "std": 0.03},
            "pitch": {"n": 4, "med": 0.70, "std": 0.20},
            "roll": {"n": 4, "med": 1.00, "std": 0.30},
            "roll_mount": {"n": 6, "med": 0.20, "std": 0.10},
            "signature": {"hood_rgb": [230.0, 230.0, 230.0], "outline": [-27.0] * 32},
        }
        day2 = {
            "date": "2025-06-23",
            "sample_photos": ["photo-2"],
            "height": {"n": 4, "med": 1.94, "std": 0.03},
            "pitch": {"n": 4, "med": 0.65, "std": 0.25},
            "roll": {"n": 4, "med": 0.95, "std": 0.30},
            "roll_mount": {"n": 6, "med": 0.35, "std": 0.10},
            "signature": {"hood_rgb": [228.0, 229.0, 231.0], "outline": [-27.1] * 32},
        }
        day3 = {
            "date": "2025-06-24",
            "sample_photos": ["photo-3"],
            "height": {"n": 4, "med": 2.07, "std": 0.04},
            "pitch": {"n": 4, "med": 0.20, "std": 0.25},
            "roll": {"n": 4, "med": 1.00, "std": 0.35},
            "roll_mount": {"n": 6, "med": -0.30, "std": 0.10},
            "signature": {"hood_rgb": [30.0, 70.0, 180.0], "outline": [-25.0] * 32},
        }
        self.assertEqual(calage.detect_break(day1, day2), [])
        reasons = calage.detect_break(day2, day3)
        self.assertTrue(any("hauteur" in r for r in reasons))
        self.assertTrue(any("tangage" in r for r in reasons))
        self.assertTrue(any("couleur" in r for r in reasons))
        self.assertFalse(any("contour" in r for r in reasons))  # le contour ne discrimine plus
        self.assertTrue(any("roulis du montage" in r for r in reasons))  # 0,35 -> -0,30 : 0,65° >= 0,4°
        self.assertFalse(any("roulis du montage" in r for r in calage.detect_break(day1, day2)))  # 0,15° : sous le seuil

        segs = calage.segment_days([day3, day1, day2])
        self.assertEqual(len(segs), 2)
        self.assertEqual((segs[0]["first"], segs[0]["end"]), ("2025-06-22", "2025-06-24"))
        self.assertEqual((segs[1]["first"], segs[1]["end"]), ("2025-06-24", "2025-06-25"))

        props = calage.build_proposals(segs, "prod-uuid-1")
        self.assertEqual(web_profils.check_profiles(props), [])
        self.assertEqual(props[0]["height"], 1.94)
        self.assertEqual(props[1]["height"], 2.07)
        self.assertIn("photo-1", props[0]["provenance"])

    def test_chroma_ignore_ombre_et_soleil(self):
        ombre, soleil, bleu = [67.0, 72.0, 70.0], [113.0, 117.0, 108.0], [58.0, 92.0, 117.0]
        self.assertLess(calage.chroma_distance(ombre, soleil), calage.BREAK_CHROMA)
        self.assertGreater(calage.chroma_distance(soleil, bleu), calage.BREAK_CHROMA)
        a = {"n": 12, "hood_rgb": ombre, "roof_rgb": ombre}
        b = {"n": 12, "hood_rgb": soleil, "roof_rgb": soleil}
        c = {"n": 12, "hood_rgb": bleu, "roof_rgb": bleu}
        self.assertTrue(calage.same_vehicle(a, b))
        self.assertFalse(calage.same_vehicle(b, c))
        entries = [{"id": f"s{i}", "signature": s} for i, s in enumerate((a, b, a, b))]
        self.assertEqual(len(calage.cluster_day_sequences(entries)), 1)
        # un groupe isole et peu etaye (n=3, une sequence) est rattache au groupe majoritaire
        weak = {"n": 3, "hood_rgb": bleu, "roof_rgb": bleu}
        merged = calage.cluster_day_sequences(entries[:2] + [{"id": "sw", "signature": weak}])
        self.assertEqual([len(g) for g in merged], [3])

    def test_le_contour_ne_coupe_plus_une_meme_journee(self):
        """23/06/2025 : même Clio, contours à 2° d'écart (n >= 6), chrominance du capot et du toit sous BREAK_CHROMA : un seul groupe.
        24/06 contre 10/07 : couleurs trop différentes, deux groupes."""
        capot_a, toit_a = [103.0, 90.0, 77.0], [188.0, 187.0, 181.0]
        capot_b, toit_b = [143.0, 148.0, 130.0], [202.0, 223.0, 232.0]
        self.assertLess(calage.chroma_distance(capot_a, capot_b), calage.BREAK_CHROMA)
        self.assertLess(calage.chroma_distance(toit_a, toit_b), calage.BREAK_CHROMA)
        sa = {"n": 8, "hood_rgb": capot_a, "roof_rgb": toit_a, "outline": [-27.0] * 32}
        sb = {"n": 8, "hood_rgb": capot_b, "roof_rgb": toit_b, "outline": [-29.0] * 32}
        self.assertTrue(calage.same_vehicle(sa, sb))
        entries = [{"id": f"s{i}", "signature": sig} for i, sig in enumerate((sa, sb, sa, sb))]
        self.assertEqual([[e["id"] for e in g] for g in calage.cluster_day_sequences(entries)], [["s0", "s1", "s2", "s3"]])

        s24 = {"n": 12, "hood_rgb": [84.0, 117.0, 120.0], "roof_rgb": [72.0, 125.0, 161.0]}
        s10 = {"n": 12, "hood_rgb": [132.0, 132.0, 120.0], "roof_rgb": [73.0, 93.0, 104.0]}
        self.assertFalse(calage.same_vehicle(s24, s10))
        groups = calage.cluster_day_sequences([{"id": "a", "signature": s24}, {"id": "b", "signature": s10}])
        self.assertEqual([[e["id"] for e in g] for g in groups], [["a"], ["b"]])

    def test_regroupement_compare_a_la_signature_agregee(self):
        """Comparée au premier élément du groupe, la dernière séquence en serait écartée ; comparée à la signature agrégée (médiane
        du groupe), elle y reste."""
        def sig(g):
            return {"n": 12, "hood_rgb": [100.0 + g, 100.0, 100.0 - g], "roof_rgb": [100.0, 100.0, 100.0]}

        entries = [{"id": f"s{i}", "signature": sig(g)} for i, g in enumerate((0.0, 10.0, 10.0, 10.0, 20.0))]
        self.assertFalse(calage.same_vehicle(entries[0]["signature"], entries[4]["signature"]))  # au premier : 0,094
        agg = calage._aggregate_signatures([e["signature"] for e in entries[:4]])
        self.assertEqual((agg["n"], agg["hood_rgb"]), (48, [110.0, 100.0, 90.0]))
        self.assertTrue(calage.same_vehicle(agg, entries[4]["signature"]))  # à l'agrégat : 0,047
        groups = calage.cluster_day_sequences(entries)
        self.assertEqual([len(g) for g in groups], [5])

    def _unit_segment(self, **mesures):
        day = {"date": "2025-06-22", "sequences": ["seq-1"], "sample_photos": ["photo-1"],
               "signature": {"hood_rgb": [230.0, 230.0, 230.0]}, **mesures}
        return [{"days": [day], "first": "2025-06-22", "end": "2025-06-23", "break_reasons": []}]

    def test_valeurs_non_mesurees_reprises_de_la_fiche(self):
        fiche = {"id": "fiche-1", "label": "f", "producer": "prod", "vehicle": "v", "camera": "c", "first": "2025-06-01",
                 "end": "2025-07-01", "height": 2.07, "height_sigma": 0.03, "roll": 0.4, "roll_sigma": 0.5,
                 "pitch": 0.7, "pitch_sigma": 0.2, "method": "m", "provenance": "p", "outline": "captur-bicolore"}
        seg = self._unit_segment()
        with mock.patch.object(sys, "stderr", new=mock.MagicMock()):
            prop = calage.build_proposals(seg, "prod", existing=[fiche])[0]
            sans = calage.build_proposals(seg, "prod", existing=[])[0]
        self.assertEqual((prop["height"], prop["height_sigma"], prop["roll"], prop["roll_sigma"], prop["pitch"], prop["pitch_sigma"]),
                         (2.07, 0.03, 0.4, 0.5, 0.7, 0.2))
        self.assertEqual(prop["unmeasured"], ["height", "roll", "pitch"])
        self.assertIn("hauteur non mesurée : reprise de la fiche fiche-1", prop["method"])
        self.assertIn("roulis non mesuré : reprise de la fiche fiche-1", prop["method"])
        self.assertIn("tangage non mesuré : reprise de la fiche fiche-1", prop["method"])
        self.assertEqual((sans["height_sigma"], sans["roll_sigma"], sans["pitch"], sans["pitch_sigma"]), (0.10, 1.5, None, None))
        self.assertIn("hauteur non mesurée : valeur par défaut", sans["method"])
        self.assertEqual(web_profils.check_profiles([prop]), [])
        self.assertEqual(web_profils.check_profiles([sans]), [])

    def test_nom_de_contour_et_roulis_repris_de_la_fiche(self):
        fiche = {"id": "fiche-1", "label": "f", "producer": "prod", "vehicle": "v", "camera": "c", "first": "2025-06-01",
                 "end": "2025-07-01", "height": 2.07, "height_sigma": 0.03, "roll": 0.4, "roll_sigma": 0.5,
                 "pitch": 0.7, "pitch_sigma": 0.2, "method": "m", "provenance": "p", "outline": "captur-bicolore"}
        mesures = {"height": {"med": 2.07, "std": 0.03, "n": 5}, "pitch": {"med": 0.45, "std": 0.1, "n": 6},
                   "roll": {"med": 1.9, "std": 0.3, "n": 4}, "roll_mount": {"med": -0.5, "std": 0.1, "n": 8}}
        seg = self._unit_segment(**mesures)
        with mock.patch.object(sys, "stderr", new=mock.MagicMock()):
            prop = calage.build_proposals(seg, "prod", existing=[fiche])[0]
            sans = calage.build_proposals(seg, "prod", existing=[])[0]
        self.assertEqual(prop["outline"], "captur-bicolore")  # nom de la fiche qui couvre le segment
        self.assertNotIn("outline", sans)
        self.assertIn("nom de contour non proposé : aucune fiche existante", sans["method"])
        # le roulis proposé est celui de la fiche (jamais celui des verticales ni celui du montage) ; tangage des raccords
        self.assertEqual((prop["roll"], prop["roll_sigma"]), (0.4, 0.5))
        self.assertEqual((sans["roll"], sans["roll_sigma"]), (0.0, 1.5))
        self.assertIn("roll", prop["unmeasured"])
        self.assertEqual((prop["pitch"], prop["pitch_sigma"]), (0.45, 0.2))
        self.assertIn("roulis du montage mesuré -0,50°", prop["method"])
        self.assertIn("tangage lu sur les raccords", prop["method"])
        self.assertEqual(web_profils.check_profiles([prop, ]), [])
        self.assertEqual(web_profils.check_profiles([sans]), [])
        # sans tangage des raccords, les verticales prennent le relais et le disent
        seg_vert = self._unit_segment(height=mesures["height"], pitch_vert={"med": 0.3, "std": 0.2, "n": 3})
        with mock.patch.object(sys, "stderr", new=mock.MagicMock()):
            prop_vert = calage.build_proposals(seg_vert, "prod", existing=[fiche])[0]
        self.assertEqual(prop_vert["pitch"], 0.3)
        self.assertIn("verticales non fragiles", prop_vert["method"])

    def test_roads_garde_la_nature_du_troncon(self):
        data = {"features": [{"properties": {"nature": "Rond-point", "cpx_numero": "D16"},
                              "geometry": {"type": "LineString", "coordinates": [[5, 47], [5.001, 47]]}}]}
        self.assertEqual(roads.parse_sections(data)[0]["nature"], "Rond-point")

    def test_expected_up_pente_nulle_profil_incline(self):
        profile = {"pitch": 0.7, "pitch_sigma": 0.2, "roll": 1.0}
        up = calage.expected_up((0.0, 0.0), 37.0, profile, 0.7)
        avant, droite = calibration.tilt_components(up, 37.0)
        self.assertAlmostEqual(avant, 0.7, places=6)
        self.assertAlmostEqual(droite, calibration.lidar_roll(0.0) - 1.0, places=6)
        avant, droite = calibration.tilt_components(calage.expected_up((1.5, 2.0), 200.0, None, 0.7), 200.0)
        self.assertAlmostEqual(avant, 1.5, places=6)
        self.assertAlmostEqual(droite, calibration.lidar_roll(2.0, 0.7), places=6)

    def test_photos_de_sequence_paginees(self):
        pages = {
            "https://api/collections/c1/items?limit=100": {"features": [{"id": "a"}, {"id": "b"}],
                                                           "links": [{"rel": "next", "href": "https://api/p2"}]},
            "https://api/p2": {"features": [{"id": "c"}], "links": [{"rel": "next", "href": "https://api/p3"}]},
            "https://api/p3": {"features": [{"id": "d"}], "links": []},
        }
        with mock.patch.object(calage, "_fetch_json", side_effect=lambda url, **kw: pages[url]):
            feats = calage.fetch_sequence_items("https://api/", "c1")
        self.assertEqual([f["id"] for f in feats], ["a", "b", "c", "d"])
        self.assertEqual(calage.parse_args([]).max_seqs, 0)

    def test_cache_de_journee_selon_les_reglages(self):
        args = calage.parse_args([])
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "2025-06-22.json"
            self.assertEqual(calage.load_day_cache(f, args), (None, None))
            f.write_text(calage.json.dumps({"version": calage.CACHE_VERSION, "settings": calage.cache_settings(args),
                                            "groups": [{"date": "2025-06-22"}]}), encoding="utf-8")
            self.assertEqual(calage.load_day_cache(f, args), ([{"date": "2025-06-22"}], None))
            autre = calage.parse_args(["--max-photos", "30"])
            groups, message = calage.load_day_cache(f, autre)
            self.assertIsNone(groups)
            self.assertIn("max_photos", message)
            self.assertEqual(calage.CACHE_VERSION, 8)

    def test_parallax_on_plane_synthetic(self):
        """Deux panoramas synthétiques inclinés à hauteur vraie 2,05 m sur pente 3 % donnent ~2,05 m."""
        W, H_img = 1024, 512
        true_height = 2.05
        slope_deg = 1.7
        up = (0.02, 0.01, (1.0 - 0.02**2 - 0.01**2) ** 0.5)
        h_deg = 30.0
        dE, dN = 3.0, 5.2

        # Texture sol synthétique non périodique
        def ground_tex(e, n):
            return 128.0 + 40.0 * np.sin(e * 3.1 + np.cos(n * 2.3)) + 30.0 * np.cos(e * 1.7 - n * 4.1)

        # Générer directement deux panoramas en projetant chaque pixel du bas de l'équirectangulaire vers le plan incliné
        az_cols = ((np.arange(W) + 0.5) / W - 0.5) * 360.0 + h_deg
        el_rows = (0.5 - (np.arange(H_img) + 0.5) / H_img) * 180.0
        az_g, el_g = np.meshgrid(np.radians(az_cols), np.radians(el_rows))
        # Direction dans le repère caméra
        vx_c = np.sin(az_g) * np.cos(el_g)
        vy_c = np.cos(az_g) * np.cos(el_g)
        vz_c = np.sin(el_g)
        # Repère vrai = R^T @ repère caméra
        m_inv = calage._rotation_matrix(up).T
        dx = m_inv[0, 0] * vx_c + m_inv[0, 1] * vy_c + m_inv[0, 2] * vz_c
        dy = m_inv[1, 0] * vx_c + m_inv[1, 1] * vy_c + m_inv[1, 2] * vz_c
        dz = m_inv[2, 0] * vx_c + m_inv[2, 1] * vy_c + m_inv[2, 2] * vz_c

        rad = math.radians(h_deg)
        ua_x, ua_y = math.sin(rad), math.cos(rad)
        tan_s = math.tan(math.radians(slope_deg))
        al2 = dE * ua_x + dN * ua_y
        z_sol2 = al2 * tan_s

        def render_pano(cx, cy, z_cam):
            # Intersection rayon (cx,cy,z_cam) + t*(dx,dy,dz) avec z = ((cx+t*dx)*ua_x + (cy+t*dy)*ua_y) * tan_s
            num = (cx * ua_x + cy * ua_y) * tan_s - z_cam
            den = dz - (dx * ua_x + dy * ua_y) * tan_s
            valid = (den < -0.05) & (num < 0)
            t = np.where(valid, num / np.where(valid, den, -1.0), 1.0)
            e = cx + t * dx
            n = cy + t * dy
            img = np.where(valid & (t < 40.0), ground_tex(e, n), 128.0)
            return img.astype(np.float32)

        im1 = render_pano(0.0, 0.0, true_height)
        im2 = render_pano(dE, dN, z_sol2 + true_height)
        res = calage.parallax_on_plane(im1, h_deg, up, im2, h_deg, up, dE, dN, (slope_deg, 0.0), init_height=1.90)
        self.assertNotIn("error", res)
        self.assertGreater(res["ncc"], 0.7)
        self.assertLess(abs(res["height"] - true_height), 0.04)
        self.assertLess(res["contrast"], calage.OMBRE_MAX_CV)
        # causes d'échec renvoyées : base hors bornes, sol trop contrasté
        self.assertEqual(calage.parallax_on_plane(im1, h_deg, up, im2, h_deg, up, 0.5, 0.5)["error"], "base hors [2, 12] m")
        self.assertEqual(calage.parallax_on_plane(im1, h_deg, up, im2, h_deg, up, dE, dN, (slope_deg, 0.0), max_cv=0.01)["error"],
                         "ombres ou contraste")
        self.assertEqual(calage.parallax_on_plane(np.full_like(im1, 128.0), h_deg, up, im2, h_deg, up, dE, dN)["error"], "sol sans texture")


LON0, LAT0 = 5.0, 47.0


def _pt(x, y):
    """(lon, lat) du point à (x est, y nord) mètres de (LON0, LAT0)."""
    return triangulation.geographic(x, y, LON0, LAT0)


def _sec(xy, nature="Route à 1 chaussée", level=0, drivable=True, name="D16"):
    return {"line": [_pt(x, y) for x, y in xy], "name": name, "level": level, "nature": nature, "drivable": drivable}


class ParallaxPairsTests(unittest.TestCase):
    def test_spread_order_repartit_les_indices(self):
        order = calage.spread_order(10)
        self.assertEqual(sorted(order), list(range(10)))
        self.assertEqual(order[0], 0)
        self.assertGreaterEqual(order[1], 4)
        self.assertEqual(calage.spread_order(0), [])

    def test_selection_k1_k2_zone_et_ecart(self):
        feats = [{"id": f"p{k}", "x": 5.0 * k} for k in range(12)]
        chain = lambda f: [g for g in feats if g["x"] > f["x"]][:2]
        dist = lambda a, b: abs(b["x"] - a["x"])
        bad = {"p0", "p4"}
        pairs = calage.select_parallax_pairs(feats, 6, lambda f: f["id"] not in bad, chain, dist)
        self.assertEqual(len(pairs), 6)
        self.assertTrue(all(f["id"] not in bad for f, _, _ in pairs))
        by_feat = {}
        for f, rank, f2 in pairs:
            by_feat.setdefault(f["id"], []).append((rank, f2["id"]))
        for fid, got in by_feat.items():
            k = int(fid[1:])
            self.assertEqual(got[0], ("k+1", f"p{k + 1}"))
            if len(got) > 1:
                self.assertEqual(got[1], ("k+2", f"p{k + 2}"))
        # écart hors [2, 12] m : k+2 à 15 m écartée, k+1 à 5 m gardée
        near = calage.select_parallax_pairs(feats, 100, lambda f: True, chain, lambda a, b: abs(b["x"] - a["x"]) * 1.5)
        self.assertTrue(all(2.0 <= abs(f2["x"] - f["x"]) * 1.5 <= 12.0 for f, _, f2 in near))
        self.assertFalse(any(rank == "k+2" for _, rank, _ in near))
        # trop peu de candidates : s'arrête
        self.assertEqual(calage.select_parallax_pairs(feats, 10, lambda f: False, chain, dist), [])


class ZonesDouteusesTests(unittest.TestCase):
    def test_ground_contrast_sol_uniforme_et_sol_a_taches(self):
        keep = np.ones((512, 512), dtype=bool)
        rng = np.random.default_rng(1)
        uniforme = (128.0 + rng.normal(0.0, 10.0, (512, 512))).astype(np.float32)  # grain fin : disparaît au lissage
        self.assertLess(calage.ground_contrast(uniforme, keep), 0.05)
        taches = np.full((512, 512), 140.0, dtype=np.float32)
        for y0 in range(0, 512, 128):  # grandes ombres (64 px = 3,5 m) sur un sol clair
            for x0 in range(0, 512, 128):
                taches[y0 + 32:y0 + 96, x0 + 32:x0 + 96] = 40.0
        self.assertGreater(calage.ground_contrast(taches, keep), calage.OMBRE_MAX_CV)
        self.assertEqual(calage.ground_contrast(taches, np.zeros((512, 512), dtype=bool)), 0.0)

    def test_junction_reason(self):
        route = _sec([(0, -80), (0, 80)])
        self.assertIsNone(calage.junction_reason([route], *_pt(0, 0)))
        # un seul autre tronçon à moins de 25 m (la suite de la route, nœud sans carrefour) : pas un carrefour
        suite = _sec([(0, 10), (0, 80)], name="D16")
        self.assertIsNone(calage.junction_reason([_sec([(0, -80), (0, 10)]), suite], *_pt(0, 0)))
        # deux tronçons autres que celui de la photo à moins de 25 m : carrefour
        t1, t2 = _sec([(0, 0), (60, 0)], name="D2"), _sec([(0, 0), (-60, 0)], name="D3")
        self.assertIn("carrefour", calage.junction_reason([route, t1, t2], *_pt(0, 5)))
        # à plus de 25 m (28 m) : pas compté
        loin1, loin2 = _sec([(0, 28), (60, 28)], name="D2"), _sec([(0, 28), (-60, 28)], name="D3")
        self.assertIsNone(calage.junction_reason([route, loin1, loin2], *_pt(0, 0)))
        # natures écartées à moins de 30 m, quelle que soit la distance relative aux autres tronçons
        for nature in ("Rond-point", "Bretelle", "Route à 2 chaussées"):
            self.assertIn(nature.lower(), calage.junction_reason([route, _sec([(20, -20), (20, 20)], nature=nature)], *_pt(0, 0)))
        self.assertIsNone(calage.junction_reason([route, _sec([(40, -20), (40, 20)], nature="Rond-point")], *_pt(0, 0)))
        # un chemin ou un tronçon en pont n'est pas une voie qui croise
        chemin, pont = _sec([(10, -50), (10, 50)], drivable=False), _sec([(15, -50), (15, 50)], level=1)
        self.assertIsNone(calage.junction_reason([route, chemin, pont, _sec([(0, 5), (60, 5)], name="D2")], *_pt(0, 0)))
        self.assertIsNone(calage.junction_reason(None, *_pt(0, 0)))

    def test_bend_angle(self):
        here = _pt(0, 0)
        droit = calage.bend_angle([_pt(0, -5)], here, [_pt(0, 5)])
        self.assertAlmostEqual(droit, 0.0, places=3)
        virage = calage.bend_angle([_pt(0, -5)], here, [_pt(5 * math.sin(math.radians(5)), 5 * math.cos(math.radians(5)))])
        self.assertAlmostEqual(virage, 5.0, places=2)
        gauche = calage.bend_angle([_pt(0, -5)], here, [_pt(-5 * math.sin(math.radians(5)), 5 * math.cos(math.radians(5)))])
        self.assertAlmostEqual(gauche, 5.0, places=2)  # toujours positif
        # photos à moins de 2 m : on prend la suivante (sinon 1 m de bruit donnerait un faux virage)
        proches = calage.bend_angle([_pt(0.3, -1.0), _pt(0, -5)], here, [_pt(0.0, 1.5), _pt(0, 5)])
        self.assertAlmostEqual(proches, 0.0, places=3)
        self.assertIsNone(calage.bend_angle([], here, [_pt(0, 5)]))
        self.assertIsNone(calage.bend_angle([_pt(0, -1)], here, [_pt(0, 5)]))

    def test_chaine_de_voisines(self):
        def photo(pid, y, nxt=None):
            links = [{"rel": "next", "href": nxt}] if nxt else []
            return {"id": pid, "geometry": {"type": "Point", "coordinates": list(_pt(0, y))}, "links": links}

        pages = {"u1": photo("n1", 1.0, "u2"), "u2": photo("n2", 4.0, "u3"), "u3": photo("n3", 8.0, "u4"), "u4": photo("n4", 12.0)}
        origin = photo("p0", 0.0, "u1")
        chain = calage.neighbour_chain(origin, "next", pages.get)
        self.assertEqual([f["id"] for f in chain], ["n1", "n2", "n3"])  # deux voisines à plus de 2 m trouvées
        self.assertEqual(calage.neighbour_chain(origin, "prev", pages.get), [])
        self.assertEqual([f["id"] for f in calage.neighbour_chain(origin, "next", lambda href: pages.get(href) if href != "u2" else None)], ["n1"])

    def test_tally(self):
        t = calage.Tally()
        t.tried("tangage")
        t.tried("tangage")
        t.kept("tangage")
        t.rejected("tangage", "virage")
        t.rejected("tangage", "virage")
        self.assertEqual(t.data, {"tangage": {"essais": 2, "retenues": 1, "ecartes": {"virage": 2}}})
        self.assertEqual(calage._norm_reason("pente forte (6 %)"), "pente forte")


def _ground_tex(e, n):
    return 128.0 + 40.0 * np.sin(e * 3.1 + np.cos(n * 2.3)) + 30.0 * np.cos(e * 1.7 - n * 4.1) + 25.0 * np.sin(e * 7.3 + n * 5.1)


def _render_pano(cx, cy, z_cam, h_deg, up, W=1024, H=512):
    """Panorama équirectangulaire (gris) d'un sol plat texturé vu d'une caméra en (cx, cy, z_cam), dont la verticale vraie est `up`."""
    az = np.radians(((np.arange(W) + 0.5) / W - 0.5) * 360.0 + h_deg)
    el = np.radians((0.5 - (np.arange(H) + 0.5) / H) * 180.0)
    azg, elg = np.meshgrid(az, el)
    v = (np.sin(azg) * np.cos(elg), np.cos(azg) * np.cos(elg), np.sin(elg))
    m_inv = calage._rotation_matrix(up).T
    d = [m_inv[i, 0] * v[0] + m_inv[i, 1] * v[1] + m_inv[i, 2] * v[2] for i in range(3)]
    valid = d[2] < -0.05
    t = np.where(valid, -z_cam / np.where(valid, d[2], -1.0), 1.0)
    return np.where(valid & (t < 40.0), _ground_tex(cx + t * d[0], cy + t * d[1]), 128.0).astype(np.float32)


class TangageRoulisTests(unittest.TestCase):
    def test_tangage_sur_les_raccords_synthetique(self):
        """Trois panoramas d'un sol texturé, caméra relevée de +0,7° vers l'avant (verticale vraie penchée de 0,7° vers l'avant) :
        tangage supposé 0 au départ, lu à 0,1° près ; de même pour -0,5° et 0° (le signe est celui de `pitch` des profils)."""
        h_deg, height = 30.0, 2.0
        fwd = (math.sin(math.radians(h_deg)), math.cos(math.radians(h_deg)))
        up_of = lambda cap, pitch: calibration.up_from_components(pitch, 0.0, cap)
        for true_pitch in (0.7, -0.5, 0.0):
            up = calibration.up_from_components(true_pitch, 0.0, h_deg)
            main = {"img": _render_pano(0.0, 0.0, height, h_deg, up), "h": h_deg}
            others = [{"img": _render_pano(a * fwd[0], a * fwd[1], height, h_deg, up), "h": h_deg, "dE": a * fwd[0], "dN": a * fwd[1]}
                      for a in (-4.5, 4.0)]
            res = calage.seam_pitch(main, others, (0.0, 0.0), height, up_of)
            self.assertNotIn("error", res)
            self.assertAlmostEqual(res["pitch"], true_pitch, delta=0.1)
            self.assertEqual(res["n"], 2)
        # hauteur supposée fausse de 10 % : le tangage lu bouge peu (l'erreur de hauteur est un décalage, pas une pente)
        res = calage.seam_pitch(main, others, (0.0, 0.0), 2.2, up_of)
        self.assertAlmostEqual(res["pitch"], 0.0, delta=0.15)
        # voisines d'un seul côté : pas de lecture
        self.assertEqual(calage.seam_pitch(main, others[1:], (0.0, 0.0), height, up_of)["error"], "voisines d'un seul côté")
        # sol à grandes ombres : écarté avant toute corrélation
        sombre = {**main, "img": np.where(np.sin(np.arange(1024) / 40.0)[None, :] > 0, main["img"], 20.0).astype(np.float32)}
        self.assertEqual(calage.seam_pitch(sombre, others, (0.0, 0.0), height, up_of, max_cv=0.05)["error"], "ombres ou contraste")

    @staticmethod
    def _contour(roll, W=1024):
        """Contour symétrique du véhicule vu par une caméra penchée de `roll`° à droite : élévation -30 + 4 cos(az) + roll sin(az)."""
        az = np.radians(((np.arange(W) + 0.5) / W - 0.5) * 360.0)
        elev = -30.0 + 4.0 * np.cos(az) + roll * np.sin(az)
        return az, elev

    def test_roulis_du_montage_par_symetrie_du_contour(self):
        for roll in (0.5, -0.4, 0.0):
            _, elev = self._contour(roll)
            res = calage.roll_from_contour(elev)
            self.assertAlmostEqual(res[0], roll, delta=0.02)
        # une asymétrie locale (quelques colonnes) ne déplace pas la médiane
        _, elev = self._contour(0.5)
        elev[100:140] += 3.0
        self.assertAlmostEqual(calage.roll_from_contour(elev)[0], 0.5, delta=0.05)
        # trop peu de colonnes lisibles : pas de lecture
        elev[:] = np.nan
        self.assertIsNone(calage.roll_from_contour(elev))

    def test_roulis_du_montage_lu_sur_une_image(self):
        """Image 512 x 1024 : haut du véhicule sombre sous un bord à l'élévation du contour (rampe d'un pixel) : +0,5° retrouvé à 0,1°."""
        H = 512
        for roll in (0.5, -0.5):
            _, elev = self._contour(roll)
            edge = (90.0 - elev) / 180.0 * H  # ligne (continue) du bord
            rows = np.arange(H)[:, None] + 0.5
            ramp = np.clip(edge[None, :] - rows + 0.5, 0.0, 1.0)  # 1 au-dessus du bord (ciel clair), 0 dessous (carrosserie)
            grey = (40.0 + 160.0 * ramp).astype(np.uint8)
            buf = io.BytesIO()
            Image.fromarray(np.stack([grey] * 3, axis=2)).save(buf, format="PNG")
            self.assertAlmostEqual(calage.mount_roll_of_image(buf.getvalue()), roll, delta=0.1)
        self.assertIsNone(calage.mount_roll_of_image(b"pas une image"))
        buf = io.BytesIO()
        Image.new("RGB", (100, 100)).save(buf, format="PNG")
        self.assertIsNone(calage.mount_roll_of_image(buf.getvalue()))  # pas un panorama


class AnalyseDeGroupeTests(unittest.TestCase):
    """_analyze_group de bout en bout, sans réseau : photos alignées sur une route droite, services remplacés."""

    class FakeGeo:
        def __init__(self, nature=None):
            self.nature, self.urls = nature, []

        def get_json(self, url):
            self.urls.append(url)
            if url.startswith(roads.WFS_URL):
                feats = [{"properties": {"nature": self.nature, "cpx_numero": "D16"},
                          "geometry": {"type": "LineString", "coordinates": [list(_pt(10, -100)), list(_pt(10, 100))]}}] if self.nature else []
                return {"features": feats}
            n = url.count("|") // 2 + 1
            return {"elevations": [100.0] * n}

        def post_elevations(self, pts):
            return [98.0] * len(pts)

    @staticmethod
    def _feats(n=7, curve=0.0):
        feats = []
        for k in range(n):
            x = curve * k * k
            feats.append({
                "id": f"p{k}", "geometry": {"type": "Point", "coordinates": list(_pt(x, 4.0 * k))},
                "properties": {"view:azimuth": 0.0, "exif": {}},
                "assets": {"sd": {"href": f"sd{k}"}, "hd": {"href": f"hd{k}"}},
                "links": ([{"rel": "prev", "href": f"item{k - 1}"}] if k else []) + ([{"rel": "next", "href": f"item{k + 1}"}] if k < n - 1 else []),
            })
        return feats

    def _run(self, feats, geo, extra=(), group_ids=None):
        buf = io.BytesIO()
        Image.fromarray(_render_pano(0, 0, 2.0, 0.0, (0.0, 0.0, 1.0)).astype(np.uint8)).convert("RGB").save(buf, format="JPEG")
        by_href = {f"item{k}": f for k, f in enumerate(feats)}
        args = calage.parse_args(["--max-photos", "7", "--parallax-pairs", "2", "--seam-photos", "2", "--mount-photos", "2", "--target-vert", "1", *extra])
        grp = [{"id": "seq", "feats": [f for f in feats if group_ids is None or f["id"] in group_ids], "signature": {"n": 12, "hood_rgb": [100.0, 100.0, 100.0], "roof_rgb": [100.0, 100.0, 100.0]},
                "sample_photo": "p0", "camera_model": None}]
        with mock.patch.object(calage, "_fetch_json", side_effect=lambda url, **kw: by_href[url]), \
                mock.patch.object(calage, "_fetch_bytes", return_value=buf.getvalue()), \
                mock.patch.object(calage.autotilt, "estimate", return_value=None), \
                mock.patch.object(calage.geoid, "ngf_altitude", return_value=100.0):
            return calage._analyze_group("2025-06-23", grp, 1, False, args, geo, None, {}, calage.load_reference_outlines(), [])

    def test_photos_ecartees_comptees_par_raison(self):
        unit = self._run(self._feats(), self.FakeGeo())
        rejects = unit["rejects"]
        self.assertTrue({"hauteur", "tangage", "roulis du montage", "verticales"} <= set(rejects))
        for measure, m in rejects.items():
            self.assertEqual(m["essais"], m["retenues"] + sum(m["ecartes"].values()), measure)
        self.assertEqual(unit["seam_height"], {"value": 1.95, "source": "valeur par défaut"})  # ni hauteur mesurée ni fiche
        self.assertIn("verticales fragiles", rejects["verticales"]["ecartes"])
        for key in ("height", "pitch", "pitch_vert", "roll", "roll_mount", "contrast", "signature", "rtk"):
            self.assertIn(key, unit)
        self.assertEqual(unit["signature"]["hood_rgb"], [100.0, 100.0, 100.0])
        # le rapport s'imprime avec les causes
        with mock.patch.object(sys, "stdout", new=io.StringIO()) as out:
            calage.print_report({"2025-06-23": []}, [unit], calage.segment_days([unit]), [])
        self.assertIn("Photos et paires écartées", out.getvalue())
        self.assertIn("roulis du montage", out.getvalue())
        json.dumps(unit)

    def test_seuils_de_pente_et_nombre_de_photos(self):
        self.assertEqual((calage.MAX_SLOPE_PCT, calage.MAX_CROSS_PCT), (6.0, 5.0))
        self.assertEqual(calage.parse_args([]).seam_photos, 30)

    def test_detail_par_photo(self):
        unit = self._run(self._feats(), self.FakeGeo())
        for key in ("seam_detail", "mount_roll_detail"):
            self.assertIn(key, unit)
        for d in unit["seam_detail"]:
            self.assertEqual(set(d), {"photo", "pitch", "voisines", "height"})
            self.assertTrue(d["photo"].startswith("p") and all(v.startswith("p") for v in d["voisines"]))
        with mock.patch.object(sys, "stdout", new=io.StringIO()) as out:
            calage.print_report({"2025-06-23": []}, [unit], calage.segment_days([unit]), [])
        self.assertIn("Détail par photo", out.getvalue())
        json.dumps(unit)

    def test_option_photos_sans_filtre_de_zone(self):
        feats = self._feats()
        # un giratoire écarterait tout en mode normal ; avec --photos, seules les photos nommées sont mesurées
        unit = self._run(feats, self.FakeGeo(nature="Rond-point"), extra=("--photos", "p2", "p3"), group_ids={"p2", "p3"})
        mesurees = {d["photo"] for d in unit["seam_detail"]} | {d["photo"] for d in unit["mount_roll_detail"]}
        self.assertTrue(mesurees and mesurees <= {"p2", "p3"})
        self.assertNotIn("verticales", unit["rejects"])

    def test_croisement_et_virage_ecartent_toute_mesure(self):
        unit = self._run(self._feats(), self.FakeGeo(nature="Rond-point"))
        for measure, m in unit["rejects"].items():
            self.assertEqual(m["retenues"], 0, measure)
            self.assertTrue(all(r.startswith("croisement ou giratoire") for r in m["ecartes"]), (measure, m["ecartes"]))
        courbe = self._run(self._feats(curve=0.4), self.FakeGeo())  # 0,8 m de décalage par pas : virage de plus de 3° dès les premières photos
        self.assertTrue(any(any(r.startswith("virage") for r in m["ecartes"]) for m in courbe["rejects"].values()))


if __name__ == "__main__":
    unittest.main()
