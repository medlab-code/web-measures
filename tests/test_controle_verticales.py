# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests sans réseau de tools/controle-verticales.py (ticket #77) : journal, conventions d'écart, agrégation par croisement."""

import importlib.util
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

from core import calibration


def _charger():
    spec = importlib.util.spec_from_file_location("controle_verticales", ROOT / "tools" / "controle-verticales.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cv = _charger()

U1 = "a27f8ea4-14c5-41c4-ad94-9e172227725a"
U2 = "c54e0f61-a1a3-478a-b78b-d488fadaa8df"
U3 = "bcd09379-12c2-43ba-91b2-006d5b8d9d74"
JOURNAL = f"""2025-06-30   fenêtre {U1} écartée : croisement ou giratoire (carrefour)
2025-05-22   fenêtre {U2} écartée : dévers > 5 %
2025-05-22   fenêtre {U3} en courbe (9,2°) : observations gardées
2025-06-30   fenêtre {U1} écartée : croisement ou giratoire (carrefour)
2025-05-22 clio5-blanche : 10 séquence(s)
"""


class TestJournal(unittest.TestCase):
    def test_garde_les_croisements_sans_doublon(self):
        self.assertEqual(cv.lire_journal(JOURNAL), [("2025-06-30", U1, "croisement ou giratoire (carrefour)")])

    def test_autre_motif(self):
        self.assertEqual([x[1] for x in cv.lire_journal(JOURNAL, "dévers")], [U2])


class TestEcarts(unittest.TestCase):
    def test_termes_dynamiques_retires(self):
        """Photo prise au freinage (tangage -0,9°) en virage à droite (roulis -0,8°) : l'écart est nul une fois le terme ajouté à la fiche."""
        d_pitch, d_roll = cv.ecarts(0.7 - 0.9, -(1.0 - 0.8), 0.0, 0.0, 0.7, 1.0, dyn_pitch=-0.9, dyn_roll=-0.8)
        self.assertAlmostEqual(d_pitch, 0.0, places=9)
        self.assertAlmostEqual(d_roll, 0.0, places=9)
        sans = cv.ecarts(0.7 - 0.9, -(1.0 - 0.8), 0.0, 0.0, 0.7, 1.0)
        self.assertAlmostEqual(sans[0], -0.9, places=9)

    def test_fiche_exacte_donne_zero(self):
        # Route en pente de 2° et de dévers 1,5° ; fiche : tangage 0,7°, roulis +1,0° (véhicule penché à droite).
        pente, deversement, tangage, roulis = 2.0, 1.5, 0.7, 1.0
        vp = pente + tangage
        vr = calibration.lidar_roll(deversement) - roulis  # convention d'`expected_up` : droite = lidar_roll + (0 - roulis)
        d_pitch, d_roll = cv.ecarts(vp, vr, pente, deversement, tangage, roulis)
        self.assertAlmostEqual(d_pitch, 0.0, places=9)
        self.assertAlmostEqual(d_roll, 0.0, places=9)

    def test_ecart_de_signe_connu(self):
        # Verticales relevées de 0,4° vers l'avant et de 0,3° vers la droite par rapport à la fiche.
        d_pitch, d_roll = cv.ecarts(0.7 + 0.4, -1.0 - 0.3, 0.0, 0.0, 0.7, 1.0)
        self.assertAlmostEqual(d_pitch, 0.4, places=9)
        self.assertAlmostEqual(d_roll, 0.3 - 0.0, places=9)  # vr plus négatif = plus de roulis du véhicule à droite


class TestAgregation(unittest.TestCase):
    def test_statistiques_par_croisement(self):
        base = {"jour": "2025-06-24", "fiche": "f1", "vehicule": "clio", "fiche_pitch": 0.7, "fiche_roll": 1.0}
        lignes = [
            {**base, "croisement": "A", "d_pitch": 1.0, "d_roll": 0.2},
            {**base, "croisement": "A", "d_pitch": 3.0, "d_roll": 0.4},
            {**base, "croisement": "B", "d_pitch": 4.0, "d_roll": -0.1},
            {**base, "croisement": "B", "refus": "aucune verticale"},
            {**base, "croisement": "C", "refus": "verticales fragiles : x"},
        ]
        [a] = cv.agreger(lignes)
        self.assertEqual((a["essayees"], a["retenues"], a["croisements_essayes"], a["croisements"]), (5, 3, 3, 2))
        self.assertAlmostEqual(a["photos_pitch"]["med"], 3.0)
        # Moyennes par croisement : A = 2,0 ; B = 4,0 -> médiane 3,0, écart-type sqrt(2) * 1, erreur = écart-type / sqrt(2)
        cp = a["croisements_pitch"]
        self.assertAlmostEqual(cp["med"], 3.0)
        self.assertAlmostEqual(cp["sd"], math.sqrt(2.0))
        self.assertAlmostEqual(cp["sem"], 1.0)

    def test_un_seul_croisement_sans_ecart_type(self):
        base = {"jour": "j", "fiche": "f", "vehicule": "v", "fiche_pitch": 0.0, "fiche_roll": 0.0}
        [a] = cv.agreger([{**base, "croisement": "A", "d_pitch": 1.0, "d_roll": 1.0}])
        self.assertIsNone(a["croisements_pitch"]["sd"])
        self.assertIn("—", cv.rapport_md([a], "croisement", ["j"]))


class TestUrbain(unittest.TestCase):
    def setUp(self):
        self.CARRE = [[(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0), (0.0, 0.0)]]
        self.TROU = [*self.CARRE, [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0), (1.0, 1.0)]]

    def test_point_dans_polygone(self):
        self.assertTrue(cv.dans_polygone(3.0, 3.0, self.CARRE))
        self.assertFalse(cv.dans_polygone(5.0, 3.0, self.CARRE))
        self.assertFalse(cv.dans_polygone(1.5, 1.5, self.TROU))  # dans le trou
        self.assertTrue(cv.dans_polygone(3.0, 1.5, self.TROU))

    def test_polygones_de_multipolygone(self):
        data = {"features": [{"geometry": {"type": "MultiPolygon", "coordinates": [self.CARRE, [[(10.0, 10.0), (11.0, 10.0), (11.0, 11.0), (10.0, 10.0)]]]}}]}
        polys = cv.polygones_de(data)
        self.assertEqual(len(polys), 2)
        self.assertTrue(cv.en_zone(2.0, 2.0, polys))
        self.assertFalse(cv.en_zone(8.0, 8.0, polys))

    def test_groupes_de_photos_successives(self):
        # Pas 5 : positifs à 10, 15, 20 (un croisement) puis 60 (un autre) puis 100, 105.
        groupes = cv.grouper_croisements([10, 15, 20, 60, 100, 105], 10)
        self.assertEqual(groupes, [(15, [10, 15, 20]), (60, [60]), (105, [100, 105])])
        self.assertEqual(cv.grouper_croisements([], 10), [])

    def test_repartition_du_plafond(self):
        elements = list(range(100))
        gardes = cv.repartir(elements, 4)
        self.assertEqual(gardes, [12, 37, 62, 87])  # sur toute la liste, pas les 4 premiers
        self.assertEqual(cv.repartir([1, 2, 3], 5), [1, 2, 3])


class TestBatiments(unittest.TestCase):
    def test_gauche_droite_selon_le_cap(self):
        lon0, lat0 = 5.0, 47.0
        m = 1.0 / 111000.0  # degrés de latitude par mètre
        mx = m / math.cos(math.radians(lat0))
        # Route vers le nord : l'ouest est à gauche, l'est à droite.
        centres = [(lon0 - 10 * mx, lat0), (lon0 - 20 * mx, lat0 + 5 * m), (lon0 + 12 * mx, lat0 - 3 * m),
                   (lon0 + 15 * mx, lat0 + 10 * m), (lon0 + 18 * mx, lat0), (lon0 + 100 * mx, lat0)]  # le dernier est trop loin
        self.assertEqual(cv.compter_gauche_droite(centres, lon0, lat0, 0.0, 30.0), (2, 3))
        # Route vers le sud : les côtés s'échangent.
        self.assertEqual(cv.compter_gauche_droite(centres, lon0, lat0, 180.0, 30.0), (3, 2))

    def test_raison_batiments(self):
        self.assertIsNone(cv.raison_batiments((8, 12), 8))
        self.assertEqual(cv.raison_batiments((3, 20), 8), "trop peu de bâtiments (3, 20)")
        self.assertIn("inconnus", cv.raison_batiments(None, 8))


class TestBande(unittest.TestCase):
    def test_rangees_alignees_sur_les_blocs(self):
        r0, r1 = cv.rangees_bande(6144, 16)
        self.assertEqual(r0 % 16, 0)
        self.assertEqual((r1 + 1) % 16, 0)
        self.assertLessEqual(r0, int((90 - 45) / 180 * 6144))
        self.assertGreaterEqual(r1, int((90 - 3) / 180 * 6144))


class TestDensite(unittest.TestCase):
    @staticmethod
    def _ligne(g, d, succes, poids=1.0):
        return {"comptes": {str(r): [g, d] for r in cv.RAYONS_ETUDE}, "succes": succes, "poids": poids, "en_zone": True}

    def test_classes_et_taux(self):
        lignes = [self._ligne(0, 5, False), self._ligne(4, 4, True), self._ligne(5, 9, True), self._ligne(4, 6, False), self._ligne(12, 11, True)]
        self.assertEqual(cv.taux_par_classe(lignes, 40, "min"), [("0", 1, 0), ("4-5", 3, 2), ("10+", 1, 1)])
        self.assertEqual(cv.taux_par_classe(lignes, 40, "total"), [("4-5", 1, 0), ("6-9", 1, 1), ("10+", 3, 2)])
        self.assertEqual(cv.classe_de(7), "6-9")

    def test_grille_ponderee(self):
        lignes = [self._ligne(5, 5, True, 1.0), self._ligne(5, 5, False, 1.0), self._ligne(0, 9, False, 2.0)]
        g = {x["seuil"]: x for x in cv.grille_seuils(lignes, 40)}
        self.assertAlmostEqual(g["min(G,D) >= 4"]["part_lancee"], 0.5)
        self.assertAlmostEqual(g["min(G,D) >= 4"]["precision"], 0.5)
        self.assertAlmostEqual(g["min(G,D) >= 4"]["rappel"], 1.0)
        self.assertAlmostEqual(g["G+D >= 4"]["part_lancee"], 1.0)
        self.assertIn("## Rayon 40 m", cv.rapport_densite_md(lignes, ["2025-06-23"]))


if __name__ == "__main__":
    unittest.main()
