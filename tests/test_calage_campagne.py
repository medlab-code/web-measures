# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests unitaires sans réseau de tools/calage-campagne.py (ticket #77)."""

import importlib.util
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

import web_profils
from core import calibration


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
            "signature": {"hood_rgb": [230.0, 230.0, 230.0], "outline": [-27.0] * 32},
        }
        day2 = {
            "date": "2025-06-23",
            "sample_photos": ["photo-2"],
            "height": {"n": 4, "med": 1.94, "std": 0.03},
            "pitch": {"n": 4, "med": 0.65, "std": 0.25},
            "roll": {"n": 4, "med": 0.95, "std": 0.30},
            "signature": {"hood_rgb": [228.0, 229.0, 231.0], "outline": [-27.1] * 32},
        }
        day3 = {
            "date": "2025-06-24",
            "sample_photos": ["photo-3"],
            "height": {"n": 4, "med": 2.07, "std": 0.04},
            "pitch": {"n": 4, "med": 0.20, "std": 0.25},
            "roll": {"n": 4, "med": 1.00, "std": 0.35},
            "signature": {"hood_rgb": [30.0, 70.0, 180.0], "outline": [-25.0] * 32},
        }
        self.assertEqual(calage.detect_break(day1, day2), [])
        reasons = calage.detect_break(day2, day3)
        self.assertTrue(any("hauteur" in r for r in reasons))
        self.assertTrue(any("tangage" in r for r in reasons))
        self.assertTrue(any("couleur" in r for r in reasons))
        self.assertTrue(any("contour" in r for r in reasons))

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
        refs = calage.load_reference_outlines()
        a = {"n": 12, "outline": refs["1.93"], "hood_rgb": ombre, "roof_rgb": ombre}
        b = {"n": 12, "outline": [v + 1.0 for v in refs["1.93"]], "hood_rgb": soleil, "roof_rgb": soleil}
        c = {"n": 12, "outline": refs["2.07"], "hood_rgb": bleu, "roof_rgb": bleu}
        self.assertTrue(calage.same_vehicle(a, b))
        self.assertFalse(calage.same_vehicle(b, c))
        entries = [{"id": f"s{i}", "signature": s} for i, s in enumerate((a, b, a, b))]
        self.assertEqual(len(calage.cluster_day_sequences(entries)), 1)
        # un groupe isole et peu etaye (n=3, une sequence) est rattache au groupe majoritaire
        weak = {"n": 3, "outline": refs["2.07"], "hood_rgb": bleu, "roof_rgb": bleu}
        merged = calage.cluster_day_sequences(entries[:2] + [{"id": "sw", "signature": weak}])
        self.assertEqual([len(g) for g in merged], [3])

    def test_reference_outlines_same_vehicle_clustering_and_missing_collections(self):
        refs = calage.load_reference_outlines()
        self.assertEqual(set(refs), {"1.93", "2.07"})
        self.assertEqual(len(refs["1.93"]), 32)
        m = calage.match_outline(refs["1.93"], refs)
        self.assertEqual((m["name"], m["diff_deg"], m["alert"]), ("1.93", 0.0, False))

        sig_clio = {"outline": refs["1.93"], "hood_rgb": [220.0, 220.0, 220.0], "roof_rgb": [210.0, 210.0, 210.0]}
        sig_clio_b = {"outline": refs["1.93"], "hood_rgb": [224.0, 222.0, 218.0], "roof_rgb": [212.0, 210.0, 208.0]}
        sig_captur = {"outline": refs["2.07"], "hood_rgb": [35.0, 75.0, 175.0], "roof_rgb": [35.0, 75.0, 175.0]}
        self.assertTrue(calage.same_vehicle(sig_clio, sig_clio_b))
        self.assertFalse(calage.same_vehicle(sig_clio, sig_captur))

        clusters = calage.cluster_day_sequences([
            {"id": "s1", "signature": sig_clio},
            {"id": "s2", "signature": sig_captur},
            {"id": "s3", "signature": sig_clio_b},
        ])
        self.assertEqual([[e["id"] for e in grp] for grp in clusters], [["s1", "s3"], ["s2"]])

        u1 = {
            "date": "2025-06-24", "group": 1, "multi_vehicle_day": True, "sequences": ["s1", "s3"],
            "sample_photos": ["p1"], "height": {"n": 2, "med": 1.93, "std": 0.03},
            "pitch": {"n": 2, "med": 0.7, "std": 0.2}, "roll": {"n": 2, "med": 1.0, "std": 0.3},
            "signature": {**sig_clio, "outline_match": m},
        }
        u2 = {
            "date": "2025-06-24", "group": 2, "multi_vehicle_day": True, "sequences": ["s2"],
            "sample_photos": ["p2"], "height": {"n": 2, "med": 2.07, "std": 0.03},
            "pitch": {"n": 2, "med": 0.2, "std": 0.2}, "roll": {"n": 2, "med": 1.0, "std": 0.3},
            "signature": {**sig_captur, "outline_match": calage.match_outline(refs["2.07"], refs)},
        }
        segs = calage.segment_days([u1, u2])
        self.assertEqual(len(segs), 2)
        props = calage.build_proposals(segs, "prod-uuid-1")
        self.assertEqual(web_profils.check_profiles(props), [])
        self.assertEqual(props[0]["sequences"], ["s1", "s3"])
        self.assertEqual(props[1]["sequences"], ["s2"])

        missing = calage.missing_collections({"2025-06-24": [{"id": "s1"}, {"id": "s9"}]}, props, "prod-uuid-1")
        self.assertEqual(missing, [{"date": "2025-06-24", "id": "s9"}])

    def _unit_segment(self, **mesures):
        day = {"date": "2025-06-22", "sequences": ["seq-1"], "sample_photos": ["photo-1"],
               "signature": {"hood_rgb": [230.0, 230.0, 230.0], "outline": [-27.0] * 32,
                             "outline_match": {"name": "2.07", "diff_deg": 0.2, "alert": False}}, **mesures}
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

    def test_nom_de_contour_parmi_les_cles_de_vehicle_outlines(self):
        vo = calage.load_vehicle_outlines()
        self.assertEqual(vo, {"clio5-blanche": "1.93", "captur-bleu": "2.07", "captur-bicolore": "2.07"})
        self.assertEqual(calage.outline_names_for("1.93", None, vo), ("clio5-blanche", None))
        self.assertEqual(calage.outline_names_for("2.07", {"outline": "captur-bicolore"}, vo), ("captur-bicolore", None))
        name, note = calage.outline_names_for("2.07", {"outline": "clio5-blanche"}, vo)
        self.assertIsNone(name)
        self.assertIn("contour 2,07 m", note)
        mesures = {"height": {"med": 2.07, "std": 0.03}, "roll": {"med": 0.4, "std": 0.3}, "pitch": {"med": 0.7, "std": 0.2}}
        prop = calage.build_proposals(self._unit_segment(**mesures), "prod", existing=[])[0]
        self.assertNotIn("outline", prop)
        self.assertIn("à choisir", prop["method"])
        self.assertEqual(web_profils.check_profiles([prop]), [])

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
            self.assertEqual(calage.CACHE_VERSION, 5)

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
        self.assertIsNotNone(res)
        h_est, ncc = res
        self.assertGreater(ncc, 0.7)
        self.assertLess(abs(h_est - true_height), 0.04)


if __name__ == "__main__":
    unittest.main()
