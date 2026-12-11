# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : parcours de bout en bout, hauteur, relevé, couche et calage d'objet."""

import json
import math
import re
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
from aide_calculs import App, Parcours
from core import precision, triangulation


class ParcoursHauteur(Parcours):
    """Parcours de bout en bout : hauteur, relevé, couche, calage d'objet vertical (voir Parcours dans aide_calculs.py)."""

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
        self.assertEqual(hauteur["methode_pied"], "triangulé")
        self.assertEqual([f["properties"]["methode_pied"] for f in features if f["properties"]["type"] == "point triangulé"], ["triangulé"])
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


class PiedSurCercle(Parcours):
    """Hauteur sur une seule photo RTK : pied posé sur un cercle au sol centré sur la caméra (Session.circle_height, #81)."""

    RAYON, POTEAU = 9.24, 3.95

    def photo_rtk(self, precise=True):
        """Photo p1 affichée, hauteur active, position RTK vérifiée (ou non)."""
        a = self.app
        a.set_mode("height")
        self.show("p1")
        a.quality = {"precise": precise, "accuracy": 0.02, "lidar": False, "height": None} if precise is not None else None
        return a

    def angles(self, rayon=None, poteau=None):
        """(élévation du pied, du sommet) en radians pour un poteau à rayon m, de poteau m de haut, sol plat."""
        r = rayon or self.RAYON
        return math.atan2(-self.CAMERA, r), math.atan2((poteau or self.POTEAU) - self.CAMERA, r)

    def test_poteau_sur_sol_plat(self):
        """Poteau de 3,95 m à 9,24 m : hauteur retrouvée, pied à 9,24 m de la caméra, incertitude raisonnable, rien d'autre posé."""
        a = self.photo_rtk()
        self.assertTrue(a.circle_state()["ok"])
        pied, sommet = self.angles()
        yaw = math.radians(30)
        a.circle_height(self.RAYON, yaw, sommet, pied)
        mesure = a.tool.measures()[-1]
        self.assertTrue(mesure.result, a.status())
        self.assertAlmostEqual(mesure.result["value"], self.POTEAU, delta=0.05)  # calage de la photo non calée : ~1 cm ; marge 5 cm
        self.assertTrue(0.05 < mesure.result["uncertainty"] < 1.0, mesure.result["uncertainty"])
        ref = a.ref_point
        self.assertEqual((ref["circle"], ref["sightings"]), (self.RAYON, []))
        lon, lat, _ = a.points[-1]
        x, y = triangulation.local(lon, lat, *a.item["geometry"]["coordinates"][:2])  # point par rapport à la caméra
        self.assertAlmostEqual(math.hypot(x, y), self.RAYON, delta=0.01)
        self.assertAlmostEqual(math.degrees(math.atan2(x, y)), 30, delta=0.1)  # cap de la visée du sommet
        self.assertEqual(a.points[-1][2]["methode_pied"], "photo RTK")
        self.assertEqual(len(a.points), 1)
        self.assertFalse(json.loads(a.state())["new_measure"])  # pied sur un cercle : jamais verrouillé
        a.viewer_marks()  # marques sans visées : pas d'erreur

    def test_sommets_suivants_depuis_le_meme_pied(self):
        """Pied posé sur le cercle : chaque sommet cliqué ensuite donne une nouvelle hauteur depuis ce pied, sans
        « Nouvelle mesure depuis A » ; le point de référence ne change pas (seul « Nouveau point de référence » le change)."""
        a = self.photo_rtk()
        pied, sommet = self.angles()
        yaw = math.radians(30)
        a.circle_height(self.RAYON, yaw, sommet, pied)
        ref = a.ref_point
        _, panneau = self.angles(poteau=2.5)
        a.click(yaw, panneau)
        hauteurs = [m for m in a.tool.measures() if m.result]
        self.assertEqual(len(hauteurs), 2, a.status())
        self.assertAlmostEqual(hauteurs[-1].result["value"], 2.5, delta=0.05)
        self.assertIs(a.ref_point, ref)
        self.assertEqual(len(a.points), 1)
        self.assertFalse(a.circle_state()["ok"])  # nouveau cercle : « Nouveau point de référence » d'abord

    def test_pied_deplacable_sur_la_carte(self):
        """Le pied posé sur le cercle est une poignée de la carte comme celui d'une hauteur ordinaire (move_handle)."""
        a = self.photo_rtk()
        pied, sommet = self.angles()
        a.circle_height(self.RAYON, math.radians(30), sommet, pied)
        poignees = json.loads(a.handles())
        self.assertEqual(len(poignees), 1)  # hauteur : seul le pied se recale, le sommet en découle
        avant = a.tool.measures()[-1].result["value"]
        a.move_handle(0, poignees[0][0] + 0.00001, poignees[0][1])  # pied déplacé d'environ 0,8 m
        apres = a.tool.measures()[-1]
        self.assertNotEqual(apres.result["value"], avant, a.status())

    def test_methode_pied_dans_les_exports(self):
        """Colonne « methode_pied » des exports : « photo RTK » pour la hauteur et son point, « recalé sur la carte » une fois le
        pied déplacé à la main ; une hauteur triangulée (autre classe) porte « triangulé »."""
        a = self.photo_rtk()
        pied, sommet = self.angles()
        a.circle_height(self.RAYON, math.radians(30), sommet, pied)
        a.validate_height()

        def methodes():
            features = json.loads(a.export_geojson())["features"]
            return {f["properties"]["type"]: f["properties"]["methode_pied"] for f in features}
        self.assertEqual(methodes(), {"hauteur": "photo RTK", "point triangulé": "photo RTK"})
        lignes = [ligne.split(";") for ligne in a.export_csv().splitlines()]
        self.assertEqual([ligne[lignes[0].index("methode_pied")] for ligne in lignes[1:]], ["photo RTK", "photo RTK"])
        poignees = json.loads(a.handles())
        a.move_handle(0, poignees[0][0] + 0.00001, poignees[0][1])
        self.assertEqual(methodes(), {"hauteur": "recalé sur la carte", "point triangulé": "photo RTK"})

    def test_trace_du_cercle(self):
        """Tracé du cercle (App.circle_line) : sol plat, élévation -atan(H / r) à tous les caps ; au-delà de 12 m « far » ; erreur sans photo."""
        a = self.photo_rtk()
        cercle = json.loads(a.circle_line(9.0))
        self.assertEqual((cercle["r"], cercle["max"], cercle["far"], len(cercle["points"])), (9.0, 12.0, False, 180))
        for cap, yaw, pitch in cercle["points"]:
            self.assertAlmostEqual(pitch, -math.atan(self.CAMERA / 9.0), delta=1e-5)
        self.assertEqual([p[0] for p in cercle["points"]][:3], [0, 2, 4])
        self.assertTrue(json.loads(a.circle_line(12.5))["far"])
        self.assertFalse(json.loads(a.circle_line(12.0))["far"])
        self.assertIn("error", json.loads(App(lambda *args: None).circle_line()))

    def test_refus_trop_loin(self):
        """À 13 m : refus au message clair, rien de posé."""
        a = self.photo_rtk()
        pied, sommet = self.angles(13.0)
        texte = a.circle_height(13.0, 0.0, sommet, pied)
        self.assertIn("plus de 12 m", texte)
        self.assertIn("triangulez", texte)
        self.assertEqual((a.ref_point, a.points), (None, []))

    def test_refus_rayon_ou_pied_aberrant(self):
        a = self.photo_rtk()
        pied, sommet = self.angles()
        self.assertIn("trop petit", a.circle_height(0.1, 0.0, sommet, pied))
        self.assertIn("trop petit", a.circle_height(float("nan"), 0.0, sommet, pied))
        self.assertIn("au-dessus de l'horizon", a.circle_height(5.0, 0.0, sommet, 0.1))
        self.assertEqual((a.ref_point, a.points), (None, []))

    def test_refus_photo_non_rtk(self):
        for quality in (None, False):
            a = self.photo_rtk(precise=quality)
            etat = a.circle_state()
            self.assertFalse(etat["ok"])
            self.assertIn("RTK non vérifiée", etat["reason"])
            pied, sommet = self.angles()
            self.assertIn("RTK non vérifiée", a.circle_height(self.RAYON, 0.0, sommet, pied))
            self.assertIsNone(a.ref_point)

    def test_refus_sur_un_pont(self):
        a = self.photo_rtk()
        a.set_bridge(True)
        etat = a.circle_state()
        self.assertFalse(etat["ok"])
        self.assertIn("pont", etat["reason"])
        pied, sommet = self.angles()
        self.assertIn("pont", a.circle_height(self.RAYON, 0.0, sommet, pied))
        self.assertIsNone(a.ref_point)

    def test_etat_exposee_et_raisons(self):
        """« circle » dans l'état : grisé hors hauteur, sans photo, ou une fois un point de référence posé."""
        a = self.app
        self.assertFalse(json.loads(a.state())["circle"]["ok"])  # ni mesure ni photo
        a = self.photo_rtk()
        etat = json.loads(a.state())["circle"]
        self.assertEqual((etat["ok"], etat["reason"], etat["max"]), (True, "", 12.0))
        a.set_mode("tri")
        self.assertFalse(a.circle_state()["ok"])
        a.set_mode("height")
        pied, sommet = self.angles()
        a.circle_height(self.RAYON, 0.0, sommet, pied)
        self.assertIn("Nouveau point de référence", a.circle_state()["reason"])
        a.new_reference()
        self.assertTrue(a.circle_state()["ok"])

    def test_recalcul_du_point_sans_visees(self):
        """Recalculer le point posé sur un cercle ne le déplace pas ni ne plante."""
        a = self.photo_rtk()
        pied, sommet = self.angles()
        a.circle_height(self.RAYON, 0.0, sommet, pied)
        avant = (a.ref_point["lon"], a.ref_point["lat"])
        a.recompute_reference()
        self.assertEqual(avant, (a.ref_point["lon"], a.ref_point["lat"]))
