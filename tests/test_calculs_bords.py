# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : bords de chaussée (coupes, talus, bombement, carrefours, voisins)."""

import json
import math
import unittest
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
from aide_calculs import Chutes, _chutes, app, edges_on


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


class TrajectoireErreurReseau(unittest.TestCase):
    """Échec Panoramax dans _track_line : renvoie False une fois à _edges (retry_at) sans boucler sur fetch_json."""

    def test_erreur_async_ne_boucle_pas(self):
        lon, lat = 5.0, 47.0
        calc = _chutes()
        calc.edges_asked["photo"] = (14, 15.0)
        calc._fall_sections = lambda *a: []
        item = {"id": "photo", "collection": "s1", "geometry": {"coordinates": [lon, lat]},
                "properties": {"view:azimuth": 0.0, "geovisio:rank_in_collection": 1}}
        sec = {"name": "D1", "level": 0, "width": 6.0, "line": [(lon, lat - 0.002), (lon, lat + 0.002)]}
        callbacks = []

        with mock.patch.object(web_app.host, "fetch_json", side_effect=lambda url, cb: callbacks.append(cb)):
            premiere = calc._edges(item, [sec], lon, lat)
            self.assertEqual(premiere["text"], "Bords de route\nCalcul en cours")
            self.assertEqual(len(callbacks), 1)
            callbacks[0](None, "erreur HTTP 503")
            deuxieme = calc._edges(item, [sec], lon, lat)
            troisieme = calc._edges(item, [sec], lon, lat)
            self.assertIn("service injoignable", deuxieme["text"])
            self.assertIn("service injoignable", troisieme["text"])
            self.assertEqual(len(callbacks), 1)

