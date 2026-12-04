# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essai à base de modèle (Hypothesis, RuleBasedStateMachine) : enchaîne au hasard les actions d'un utilisateur sur
l'App pilotée sans navigateur (classe Parcours de test_calculs.py : deux photos 360° et une troisième à 120 m,
sol plat) et vérifie des invariants après chaque action.

Actions : importer ou retirer une couche, changer de photo, mesurer (clics, garder, annuler, rétablir), et réseau
simulé : le faux hôte ne répond pas tout de suite aux lectures d'altitude de la couche (_overlay_ground), il garde
les rappels ; des règles distinctes en délivrent un (succès, erreur, délai dépassé) ou tous, parfois après un
retrait ou un réimport de la couche. Après chaque action, la page redessine la photo : overlay_marks().

Rapide : quelques secondes dans python3 -m unittest discover -s tests. Sans Hypothesis (pip install --user
hypothesis), l'essai est sauté.

Étendu à toute l'API que la page appelle (grep « etat.app. » dans src/) : modes (hauteur, tri, calage vertical,
relevé, carte), « Mesure » activée ou non, garder / annuler / rétablir / tout effacer / retirer un résultat,
commentaires, longueurs, surfaces et largeurs de la carte, relevé (objets, champs, relecture), exports, calage
enregistré (écriture, relecture, fusion, texte illisible), hauteur de caméra, pont, filtre de photos. Tout le
réseau est simulé : toute lecture (altitudes, recherche de photos, routes, images) reste en attente, puis une
règle la livre (succès, erreur, délai dépassé, réponse vide), souvent après un changement de photo.

Invariants après chaque pas : aucune exception (rappels compris, et celles que le cœur avale par
traceback.print_exc) ; toutes les sorties JSON s'analysent strictement (ni NaN ni Infinity) ; valeurs numériques
plausibles ; boutons grisés si et seulement s'ils n'ont pas d'effet (Annuler, Rétablir, Tout effacer, Exporter) ;
export = exactement les mesures gardées ; aller-retour de photo cohérent.

Longue chasse (3000 à 5000 exemples, 60 pas) : ESSAIS_LONGS=1 python3 -m unittest discover -s tests -p test_etats.py
(ESSAIS_EXEMPLES=n et ESSAIS_PAS=n règlent le nombre d'exemples et de pas). Par défaut : 15 exemples de 25 pas (environ 3 s). Mesuré : 0,2 s par exemple de 40 pas, davantage
quand les suites s'allongent ; 4000 exemples de 60 pas demandent plus d'une heure : lancer plusieurs processus en parallèle
(chacun tire d'autres suites au hasard).
Un échec réduit par Hypothesis est affiché avec la suite minimale des règles.

Bugs probables déjà trouvés et mis de côté pour poursuivre la chasse : voir BUGS_CONNUS plus bas ; ESSAIS_BUGS=1
les réactive tous (l'essai échoue alors, c'est voulu : il montre les bugs de l'application)."""

import csv
import io
import json
import math
import os
import traceback
import unittest
from unittest import mock

import test_calculs
from test_calculs import triangulation

try:
    from hypothesis import settings
    from hypothesis import strategies as st
    from hypothesis.stateful import (
        RuleBasedStateMachine,
        initialize,
        invariant,
        precondition,
        rule,
    )
except ImportError:  # pragma: no cover
    st = None

if st is None:
    @unittest.skip("Hypothesis n'est pas installé (pip install --user hypothesis) : essai à base de modèle sauté")
    class EtatsApp(unittest.TestCase):
        def test_etats(self):
            pass
else:
    PHOTOS = ("p1", "p2", "p3")
    NORD = {"p1": 0.0, "p2": 6.0, "p3": 120.0}  # position des photos sur la route (m vers le nord)
    PORTEE = 95.0  # m : un objet dont un sommet est plus près est sûrement dans la portée de la couche (100 m)
    LONGS = os.environ.get("ESSAIS_LONGS") == "1"
    EXEMPLES = int(os.environ.get("ESSAIS_EXEMPLES") or (4000 if LONGS else 15))
    PAS = int(os.environ.get("ESSAIS_PAS") or (60 if LONGS else 25))

    # Bugs probables de l'application trouvés par cet essai, gardés ici pour poursuivre la chasse : l'invariant ou la
    # règle concernés est alors sauté. ESSAIS_BUGS=1 les réactive tous (l'essai échoue : il montre les bugs).
    BUGS_CONNUS = {
        # Incertitude infinie quand une variante de la mesure échoue (py/core/measures.py:322 « return float("inf") ») :
        # « ± inf m » dans le texte (measures.py:408, web_app.py results) et Infinity dans l'export GeoJSON (_records, num()).
        "incert_infinie",
        # Aucune borne sur la valeur d'une hauteur : un sommet cliqué presque au zénith (87°-90°) donne 83 m (1,5 rad) ou
        # 60 534 m (1,5707 rad), gardé, affiché et exporté tel quel (py/core/measures.py quantity / _value, web_app.py click).
        "hauteur_aberrante",
        # « Tout effacer » (App.clear_all, web_app.py:757) laisse l'objet vertical du calage en cours (tilt_clicks) alors que
        # can_clear (web_app.py:~1285, _can_clear) le compte : bouton actif sans effet.
        "tout_effacer_objet_vertical",
        # Idem pour les objets relevés hors du mode relevé : clear_all les garde (web_app.py:757-765), _can_clear les compte
        # (web_app.py:~1287, self.points) : « Tout effacer » actif sans effet.
        "tout_effacer_releve",
    }

    def actif(nom):
        return os.environ.get("ESSAIS_BUGS") == "1" or nom not in BUGS_CONNUS

    def geo(est, nord):
        return list(triangulation._geographic(est, nord, 5.0415, 47.3220))

    def sommet(est, nord, z):
        return geo(est, nord) + ([z] if z is not None else [])

    # JSON strict et valeurs plausibles ------------------------------------------------------------------------------
    POSITIFS = {"valeur_m", "incert_m", "horiz_m", "dist_photo_m", "camera_m", "dist_max_m", "gps_m", "ecart_m"}
    SIGNES = {"vert_m", "travers_m", "long_route_m"}

    def strict(texte, nom):
        """json.loads sans NaN, Infinity ni nombre qui déborde (1e999)."""
        assert isinstance(texte, str), (nom, type(texte))

        def interdit(c):
            if c == "Infinity" and not actif("incert_infinie"):
                return math.inf
            raise AssertionError(f"{nom} : {c} dans le JSON")

        def flottant(t):
            v = float(t)
            assert math.isfinite(v), f"{nom} : nombre infini {t}"
            return v
        return json.loads(texte, parse_constant=interdit, parse_float=flottant)

    def coordonnees(c, nom):
        if isinstance(c, list) and c and isinstance(c[0], (int, float)):
            assert -180 <= c[0] <= 180 and -90 <= c[1] <= 90, f"{nom} : coordonnées hors du globe {c}"
        elif isinstance(c, list):
            for e in c:
                coordonnees(e, nom)

    def plausible(x, nom):
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if k in POSITIFS:
                        if v == math.inf and not actif("incert_infinie"):
                            continue
                        if v >= 1000 and k in ("valeur_m", "incert_m", "horiz_m", "vert_m", "dist_photo_m") and not actif("hauteur_aberrante"):
                            continue
                        assert 0 <= v < 1000, f"{nom} : {k} = {v} implausible"
                    elif k in SIGNES:
                        if abs(v) >= 1000 and not actif("hauteur_aberrante"):
                            continue
                        assert abs(v) < 1000, f"{nom} : {k} = {v} implausible"
                    elif k == "surface_m2":
                        assert 0 <= v < 1e8, f"{nom} : {k} = {v} implausible"
                elif k == "coordinates":
                    coordonnees(v, nom)
                plausible(v, nom + "." + k)
        elif isinstance(x, list):
            for e in x:
                plausible(e, nom)

    # Objets de la couche, en mètres (est, nord) autour de la route, avec z (NGF), sans z, ou z = 0 (« pas d'altitude »)
    altitudes = st.sampled_from([None, None, 0, 250.0])
    proches = st.tuples(st.floats(-30, 30), st.floats(-20, 80), altitudes)
    lointains = st.tuples(st.floats(400, 600), st.floats(-300, 300), altitudes)
    points = st.builds(lambda s: ("point", [s]), st.one_of(proches, proches, lointains))
    lignes = st.builds(lambda a, b: ("ligne", [a, b]), proches, st.one_of(proches, lointains))
    couches = st.lists(st.one_of(points, lignes), min_size=1, max_size=4)

    MODES_PAGE = ("height", "tri", "tilt", "releve", "carte")  # liste Mode de la page
    cap_ = st.floats(-math.pi, math.pi, allow_nan=False)
    site_ = st.floats(-1.57, 1.57, allow_nan=False)
    croix = st.sampled_from([None, None, True, False])  # on_cross : la page a vu une croix sous le pointeur, ou non

    class Etats(RuleBasedStateMachine):
        def __init__(self):
            super().__init__()
            self.p = test_calculs.Parcours("setUp")
            self.nord = dict(NORD)
            self.p.NORTH = self.nord
            self.p.setUp()
            self.app = self.p.app
            self.hote = test_calculs.web_app.host
            self.fetch_json, self.fetch = self.hote.fetch_json, self.hote.fetch
            self.hote.fetch_json, self.hote.fetch = self.fausse_lecture, self.faux_octets
            self.app.notify = self.rafraichir_apres_notify
            self.attente = []  # lectures d'altitude de la couche : [génération, nombre de points, rappel]
            self.autres = []  # toutes les autres lectures (JSON ou octets) : [url, rappel, octets ?]
            self.generation = 0  # une par import ou retrait de la couche
            self.objets = []  # couche courante : (genre, [(est, nord, z)])
            self.photo = None
            self.en_dessin = False  # vrai pendant overlay_marks : lectures venant de la couche
            self.dernier_effacement = None  # (empreinte avant, empreinte après) du dernier « Annuler », tant que rien d'autre
            self.dessin = "[]"
            self.avalees = []  # exceptions que le cœur avale (traceback.print_exc) : un échec de l'essai
            self.patch = mock.patch.object(traceback, "print_exc", lambda *a, **k: self.avalees.append(traceback.format_exc()))
            self.patch.start()
            afficher = self.p.show

            def montrer(pic, *args, **kwargs):
                afficher(pic, *args, **kwargs)
                self.photo = pic
            self.p.show = montrer

        def teardown(self):
            self.patch.stop()
            self.hote.fetch_json, self.hote.fetch = self.fetch_json, self.fetch
            self.p.tearDown()

        # Faux réseau ------------------------------------------------------------------------------------
        def fausse_lecture(self, url, done, timeout_ms=None, prefer_cache=False):
            if self.en_dessin and "lon=" in url:
                n = url.split("lon=")[1].split("&")[0].count("|") + 1
                self.attente.append([self.generation, n, done])
            else:
                self.autres.append([url, done, False])

        def faux_octets(self, url, done, prefer_cache=False, timeout_ms=None):
            self.autres.append([url, done, True])

        def fiche_stac(self, pic):
            lon, lat = triangulation._geographic(0.0, self.nord[pic], 5.0415, 47.3220)
            return {"id": pic, "collection": "s1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "assets": {"hd": {"href": "https://exemple.test/" + pic + "-hd.jpg"}, "sd": {"href": "https://exemple.test/" + pic + "-sd.jpg"}},
                    "properties": {"view:azimuth": 0, "datetime": "2026-01-01T00:00:00Z",
                                   "pers:interior_orientation": {"field_of_view": 360}}, "links": []}

        def reponse(self, url, octets, issue):
            """(données, erreur) du faux service pour l'URL : issue « succes », « vide », « erreur » ou « delai »."""
            if issue == "erreur":
                return None, "HTTP 500"
            if issue == "delai":
                return None, "pas de réponse en 5 s"
            if octets:
                return (b"" if issue == "vide" else b"\xff\xd8 pas une image"), None
            if issue == "vide":
                return {}, None
            if "lon=" in url:  # altitudes du sol (LiDAR HD, RGE ALTI)
                n = url.split("lon=")[1].split("&")[0].count("|") + 1
                return {"elevations": [250.0 + 0.1 * k for k in range(n)]}, None
            if "/search" in url:
                return {"type": "FeatureCollection", "features": [self.fiche_stac(p) for p in PHOTOS]}, None
            return {"type": "FeatureCollection", "features": []}, None

        def dessiner(self):
            """Le redessin de la photo (src/mesure.js) : overlay_marks, dont les lectures vont dans self.attente."""
            self.en_dessin = True
            try:
                self.dessin = self.app.overlay_marks()
            finally:
                self.en_dessin = False
            strict(self.dessin, "overlay_marks")
            return self.dessin

        def rafraichir_apres_notify(self, *args):
            self.dessiner()

        def en_attente_courante(self):
            return [a for a in self.attente if a[0] == self.generation]

        def touche(self):
            """Une action a changé l'état : « Rétablir » ne rendrait plus l'état d'avant."""
            self.dernier_effacement = None

        def empreinte(self):
            """Tout ce qu'un geste de la page peut changer de visible, sans les valeurs recalculées."""
            a = self.app
            t = a.tool
            return (a._redo_state(), a.results(), json.loads(a.releve_json())["points"], a.ref_sel, a.tilt_sel, t.selected is None,
                    len(a.calibrator.clicks), sum(len(v) for v in a.calibration.verticals.values()),
                    [(r["properties"]["type"], r["properties"].get("valeur_m"))
                     for r in strict(a.export_geojson(), "export")["features"]])

        @initialize()
        def photo_de_depart(self):
            self.p.show("p1")

        # Couche ------------------------------------------------------------------------------------------
        @rule(couche=couches)
        def importer_couche(self, couche):
            self.generation += 1
            self.objets = couche
            n = self.app.set_overlay(json.dumps([
                {"id": i, "geometry": {"type": "Point", "coordinates": sommet(*pts[0])} if genre == "point"
                 else {"type": "LineString", "coordinates": [sommet(*s) for s in pts]}}
                for i, (genre, pts) in enumerate(couche)]))
            assert n == len(couche), (n, couche)
            self.dessiner()

        @rule()
        def retirer_couche(self):
            self.generation += 1
            self.objets = []
            self.app.set_overlay("[]")
            self.dessiner()

        @rule()
        def rafraichir(self):
            self.dessiner()

        # Photo ------------------------------------------------------------------------------------------
        @rule(photo=st.sampled_from(PHOTOS))
        def changer_de_photo(self, photo):
            self.p.show(photo)
            self.touche()
            self.dessiner()

        @rule(photo=st.sampled_from(PHOTOS))
        def aller_et_retour(self, photo):
            """Autre photo puis retour : ce qui est gardé reste, la mesure en cours aussi (hors hauteur en attente)."""
            a = self.app
            ici = self.photo
            avant = (a.results(), a.releve_json(), len(a.points), len(a.map_lengths), a.mode, a.active,
                     (a.ref_point or {}).get("name"), len(a.triangulator.sightings), a.releve, a.map_mode)
            self.sans_activer(photo)
            self.sans_activer(ici)
            apres = (a.results(), a.releve_json(), len(a.points), len(a.map_lengths), a.mode, a.active,
                     (a.ref_point or {}).get("name"), len(a.triangulator.sightings), a.releve, a.map_mode)
            if actif("aller_retour"):
                assert avant == apres, ("aller-retour de photo", avant, apres)
            self.touche()
            self.dessiner()

        def sans_activer(self, pic):
            """Photo affichée comme la page le fait : set_picture seul (Parcours.show active aussi « Mesure »)."""
            item = self.fiche_stac(pic)
            item["providers"] = []
            self.app.set_picture(json.dumps(item))
            self.photo = pic

        @rule(photo=st.sampled_from(PHOTOS))
        def changer_de_photo_sans_mesure(self, photo):
            self.sans_activer(photo)
            self.touche()
            self.dessiner()

        # Modes et « Mesure » ----------------------------------------------------------------------------------
        @rule(mode=st.sampled_from(MODES_PAGE))
        def changer_de_mode(self, mode):
            self.app.set_mode(mode)
            self.touche()
            assert self.app.releve == (mode == "releve") and self.app.map_mode == (mode == "carte"), mode
            assert self.app.mode == {"releve": "tri", "carte": "tri"}.get(mode, mode)

        @rule(on=st.booleans())
        def activer_la_mesure(self, on):
            self.app.set_active(on)
            self.touche()
            assert self.app.active == (on and not self.app.map_mode)

        @rule(valeur=st.floats(0.3, 6.0, allow_nan=False))
        def hauteur_de_camera(self, valeur):
            self.app.set_camera_height(valeur)
            self.touche()

        @rule(on=st.booleans())
        def sur_un_pont(self, on):
            self.app.set_bridge(on)
            self.touche()

        # Mesure -----------------------------------------------------------------------------------------
        @precondition(lambda self: self.photo is not None)
        @rule(cap=cap_, site=site_, sur_croix=croix)
        def cliquer(self, cap, site, sur_croix):
            self.app.click(cap, site, sur_croix)
            self.touche()

        @precondition(lambda self: self.photo is not None)
        @rule(cap=cap_, site=site_, sur_croix=croix)
        def clic_droit(self, cap, site, sur_croix):
            self.app.select_point(cap, site, sur_croix)
            self.touche()

        @precondition(lambda self: self.photo in ("p1", "p2"))
        @rule(cible=st.sampled_from(["A", "B"]))
        def viser_un_point_connu(self, cible):
            self.p.aim(self.photo, getattr(self.p, cible))
            self.touche()

        @rule(pied=st.floats(-0.6, -0.1), sommet=st.floats(0.05, 0.8))
        def hauteur_complete(self, pied, sommet):
            """Le parcours de la page : point de référence visé de deux photos, puis sommet."""
            self.app.set_mode("height")
            self.p.sighted(self.p.A, pitch=pied)
            self.p.show("p2")
            self.p.aim("p2", self.p.A, pitch=sommet)
            self.touche()

        @rule(pied=st.floats(-0.6, -0.1), sommet=st.floats(0.05, 0.8), garder=st.booleans())
        def hauteur_gardee(self, pied, sommet, garder):
            """Hauteur terminée, puis « Valider la mesure » (ou non), puis un second sommet."""
            self.hauteur_complete(pied, sommet)
            if garder:
                self.app.validate_height()
                self.app.new_measure()
                self.p.aim("p2", self.p.A, pitch=sommet / 2)
                self.app.validate_height()

        @rule(cap=st.floats(-3.0, 3.0), pied=st.floats(-0.5, -0.05), haut=st.floats(0.1, 0.9), valider=st.booleans())
        def calage_vertical(self, cap, pied, haut, valider):
            """Objet vertical du calage manuel : pied, sommet, puis « Valider l'objet vertical »."""
            self.app.set_mode("tilt")
            self.p.show(self.photo or "p1")
            self.app.click(cap, pied)
            self.app.click(cap + 0.001, pied + haut)
            if valider:
                self.app.validate_tilt()
            self.touche()

        @rule(sommet=st.floats(0.05, 0.8))
        def autre_sommet(self, sommet):
            """« Nouvelle mesure depuis A » puis un autre sommet."""
            self.app.new_measure()
            if self.photo in ("p1", "p2"):
                self.p.aim(self.photo, self.p.A, pitch=sommet)
            self.touche()

        @precondition(lambda self: self.photo is not None)
        @rule()
        def garder_le_point(self):
            self.app.keep_point()
            self.touche()

        @rule()
        def valider_la_hauteur(self):
            self.app.validate_height()
            self.touche()

        @rule()
        def nouveau_point_de_reference(self):
            self.app.new_reference()
            self.touche()

        @rule(touche=st.sampled_from(["left", "right", "up", "down", "autre"]))
        def molette(self, touche):
            self.app.nudge_point(touche)
            self.touche()

        @rule()
        def entree(self):
            self.app.finish_point()
            self.touche()

        @rule(rang=st.integers(0, 10), dlon=st.floats(-1e-4, 1e-4), dlat=st.floats(-1e-4, 1e-4))
        def glisser_une_poignee(self, rang, dlon, dlat):
            poignees = strict(self.app.handles(), "handles")
            if poignees:
                lon, lat = poignees[rang % len(poignees)]
                self.app.move_handle(rang % len(poignees), lon + dlon, lat + dlat)
                self.touche()

        @rule()
        def valider_l_objet_vertical(self):
            self.app.validate_tilt()
            self.touche()

        @precondition(lambda self: self.photo is not None)
        @rule()
        def annuler(self):
            a = self.app
            avant, effacable = self.empreinte(), a._can_undo()
            assert strict(a.state(), "state")["can_undo"] == effacable
            a.undo()
            apres = self.empreinte()
            if actif("annuler_grise") and effacable:
                assert apres != avant, "« Annuler » possible mais sans effet : " + str(avant)
            if actif("annuler_actif") and not effacable:
                assert apres == avant, ("« Annuler » grisé mais il a eu un effet", avant, apres)
            # en calage vertical, « Annuler » n'est pas rétablissable (Ctrl+Y, web_app.py REDO : calage non rétabli)
            rejouable = apres != avant and strict(a.state(), "state")["can_redo"]
            self.dernier_effacement = (avant, apres) if rejouable else None

        @precondition(lambda self: self.photo is not None)
        @rule()
        def retablir(self):
            a = self.app
            etat = self.dernier_effacement
            possible = strict(a.state(), "state")["can_redo"]
            avant = self.empreinte()
            a.redo()
            apres = self.empreinte()
            if actif("retablir_grise"):
                assert (apres != avant) == possible, ("« Rétablir » : indicateur", possible, avant, apres)
            if etat is not None and actif("retablir_identique"):  # rien n'a changé depuis « Annuler » : Ctrl+Y rend l'état d'avant
                assert apres == etat[0], ("annuler puis rétablir", etat[0], apres)
            self.dernier_effacement = None

        @precondition(lambda self: self.photo is not None)
        @rule()
        def tout_effacer(self):
            a = self.app
            avant, peut = self.empreinte(), strict(a.state(), "state")["can_clear"]
            en_cours = bool(a.tilt_clicks)
            garde = any("releve" in p[2] for p in a.points) and not a.releve
            a.clear_all()
            apres = self.empreinte()
            self.touche()
            assert a.points == [] or all("releve" in p[2] for p in a.points)
            assert not a.tool.measures() and not a.map_lengths
            if actif("tout_effacer_grise") and (actif("tout_effacer_objet_vertical") or not en_cours) \
                    and (actif("tout_effacer_releve") or not garde):
                assert (apres != avant) == peut, ("« Tout effacer » : indicateur", peut, avant, apres)

        @rule(rang=st.integers(0, 20), fantome=st.booleans())
        def retirer_un_resultat(self, rang, fantome):
            a = self.app
            lignes = strict(a.results(), "results")
            if not lignes or fantome:
                a.delete_result(["mesure", "point", "longueur"][rang % 3], rang * 7919)  # identifiant périmé : sans effet
                a.delete_result("longueur", -1)
                a.delete_result("point", -1)
                self.touche()
                return
            ligne = lignes[rang % len(lignes)]
            avant = len(strict(a.export_geojson(), "export")["features"]) + len(a.points) * 0
            a.delete_result(ligne["kind"], ligne["id"])
            self.touche()
            if ligne["kind"] != "point" or not ligne.get("releve"):
                assert len(strict(a.export_geojson(), "export")["features"]) == avant - 1, ("résultat retiré", ligne)
            assert ligne["id"] not in [r["id"] for r in strict(a.results(), "results") if r["kind"] == "mesure"]

        @rule(rang=st.integers(0, 20), texte=st.sampled_from(["", "ok", "é;\"x\"\n", "a" * 300]), fantome=st.booleans())
        def commenter(self, rang, texte, fantome):
            a = self.app
            lignes = strict(a.results(), "results")
            if not lignes or fantome:
                a.set_comment("point", rang + 50, texte)
                a.set_comment("longueur", -2, texte)
                a.set_comment("mesure", 1, texte)
                return
            ligne = lignes[rang % len(lignes)]
            a.set_comment(ligne["kind"], ligne["id"], texte)
            assert [r["comment"] for r in strict(a.results(), "results") if (r["kind"], r["id"]) == (ligne["kind"], ligne["id"])] == [texte]
            if not ligne.get("releve"):  # le commentaire est exporté
                assert texte in [f["properties"].get("commentaire") for f in strict(a.export_geojson(), "export")["features"]], (
                    "commentaire absent de l'export", ligne, texte)
            else:
                assert texte in [f["properties"].get("commentaire") for f in strict(a.export_geojson(True), "export")["features"]], (
                    "commentaire absent de l'export du relevé", ligne, texte)

        # Carte : longueurs, surfaces, largeur de la visionneuse ----------------------------------------------
        @rule(dlon=st.floats(1e-5, 1e-3), dlat=st.floats(-1e-3, 1e-3), valeur=st.floats(0.1, 300), sigma=st.one_of(st.none(), st.floats(0.01, 5)))
        def longueur_sur_la_carte(self, dlon, dlat, valeur, sigma):
            self.app.add_map_length(5.0415, 47.322, 5.0415 + dlon, 47.322 + dlat, valeur, sigma, "p1,p2")
            self.touche()

        @rule(ring=st.lists(st.tuples(st.floats(-5e-4, 5e-4), st.floats(-5e-4, 5e-4)), min_size=3, max_size=6))
        def surface_sur_la_carte(self, ring):
            self.app.add_map_area(json.dumps([[5.0415 + x, 47.322 + y] for x, y in ring]))
            self.touche()

        @rule(valeur=st.floats(0.5, 20), sigma=st.floats(0.01, 2))
        def largeur_de_la_visionneuse(self, valeur, sigma):
            self.app.add_nose_width(5.0415, 47.322, 5.0416, 47.322, valeur, sigma, self.photo or "p1", "")
            self.touche()

        @rule(on=st.booleans())
        def outil_largeur(self, on):
            self.app.set_nose_tool(on)
            self.touche()

        # Relevé ------------------------------------------------------------------------------------------
        @rule()
        def releve_vise_deux_photos(self):
            self.app.set_mode("releve")
            self.p.sighted(self.p.B)
            self.touche()

        @rule(cible=st.sampled_from(["A", "B"]))
        def releve_une_visee(self, cible):
            self.app.set_mode("releve")
            self.p.show("p1")
            self.p.aim("p1", getattr(self.p, cible))
            self.app.keep_single()
            self.touche()

        @rule(dlon=st.floats(-1e-4, 1e-4), dlat=st.floats(-1e-4, 1e-4))
        def releve_pose_sur_la_carte(self, dlon, dlat):
            self.app.keep_map(5.0415 + dlon, 47.322 + dlat)
            self.touche()

        @rule(rang=st.integers(-1, 6), champs=st.dictionaries(st.sampled_from(["etat", "type", "n"]), st.one_of(st.text(max_size=5), st.integers(0, 9), st.none()), max_size=3))
        def releve_champs(self, rang, champs):
            self.app.set_releve(rang, json.dumps(champs))
            self.touche()

        @rule()
        def releve_vider(self):
            self.app.clear_releve()
            self.touche()

        @rule()
        def releve_relu(self):
            """releve_json, relevé vidé, puis load_releve : mêmes objets."""
            a = self.app
            texte = a.releve_json()
            avant = strict(texte, "releve_json")["points"]
            a.clear_releve()
            a.load_releve(texte)
            apres = strict(a.releve_json(), "releve_json")["points"]
            self.touche()
            if actif("releve_relu"):
                assert apres == avant, ("relevé relu", avant, apres)

        # Calage enregistré, filtre, divers -------------------------------------------------------------------------
        @rule()
        def calage_relu(self):
            a = self.app
            texte = a.calibration_json()
            strict(texte, "calibration_json")
            assert a.load_calibration(texte) is True
            assert a.calibration_json() == texte or not actif("calage_relu"), ("calage relu", texte, a.calibration_json())
            avant = a.merge_calibration(texte)
            assert avant >= 0 and a.calibration_json() == texte or not actif("calage_relu"), "fusion de son propre calage"
            self.touche()

        @rule(texte=st.sampled_from(["", "null", "{}", "[]", "5", "\"x\"", "{\"format\": 99}", "{\"format\": 1, \"verticals\": 3}",
                                     "{\"format\": 1, \"landmarks\": {\"s\": [{}]}}", "pas du json"]))
        def calage_illisible(self, texte):
            a = self.app
            avant = a.calibration_json()
            ok = a.load_calibration(texte)
            assert isinstance(ok, bool)
            a.load_calibration(avant)
            a.merge_calibration(texte)
            self.touche()

        @rule(rang=st.integers(0, 5))
        def calage_panneau(self, rang):
            a = self.app
            a.calage_panel(True, rang, rang)
            strict(a.calage_manuel(), "calage_manuel")
            a.calage_pick(0.1 * rang, 0.1)
            a.calage_remove(rang)
            a.calage_drop_outliers()
            a.calage_auto_off(rang % 2 == 0)
            a.calage_panel(False)
            self.touche()

        @rule(purge=st.sampled_from(["photo", "toutes"]))
        def calage_purge(self, purge):
            (self.app.calage_purge_photo if purge == "photo" else self.app.calage_purge_all)()
            self.touche()

        @rule(depuis=st.sampled_from(["", "2025-01-01", "2030-01-01"]), kind=st.sampled_from(["", "360", "flat"]), gps=st.sampled_from([None, 2, 0.1]))
        def filtre_de_photos(self, depuis, kind, gps):
            a = self.app
            a.set_filter(json.dumps({"since": depuis, "kind": kind, "max_gps": gps}))
            a.filter_matches(json.dumps(self.fiche_stac("p1")))
            a.filter_text()
            a.set_filter("")
            a.producer()

        @rule()
        def prendre_les_alertes(self):
            a = self.app
            strict(a.take_frame(), "take_frame")
            strict(a.take_bridge_alert(), "take_bridge_alert")
            for f in (a.take_goto, a.take_rtk_alert, a.take_aim_frame):
                f()

        @rule(dlon=st.floats(-1e-3, 1e-3), dlat=st.floats(-1e-3, 1e-3), haut=st.floats(0, 20))
        def point_de_la_carte_dans_la_photo(self, dlon, dlat, haut):
            r = strict(self.app.view_point(5.0415 + dlon, 47.322 + dlat, haut), "view_point")
            self.dessiner()
            plausible(r, "view_point")


        @rule(nord=st.floats(-50, 150), azimut=st.floats(0, 360), fov=st.sampled_from([360, 360, 180, 120, None]),
              date=st.sampled_from(["2026-01-01T00:00:00Z", "2024-06-24T10:00:00Z", None]),
              producteur=st.sampled_from([None, "cd21", "autre"]), activer=st.booleans())
        def photo_variee(self, nord, azimut, fov, date, producteur, activer):
            """Photo d'un autre cap, d'un autre champ, d'une autre date ou d'un autre producteur."""
            pic = f"v{len(self.nord)}"
            self.nord[pic] = nord
            item = self.fiche_stac(pic)
            item["properties"]["view:azimuth"] = azimut
            if fov is None:
                del item["properties"]["pers:interior_orientation"]
            else:
                item["properties"]["pers:interior_orientation"]["field_of_view"] = fov
            if date is None:
                del item["properties"]["datetime"]
            else:
                item["properties"]["datetime"] = date
            item["providers"] = [{"id": producteur}] if producteur else []
            self.app.set_picture(json.dumps(item))
            if activer:
                self.app.set_active(True)
            self.photo = pic
            self.touche()
            self.dessiner()

        @rule(cap=st.floats(-math.pi, math.pi), site=st.sampled_from([-1.5707963267948966, 1.5707963267948966, 0.0, 1.5, -1.5]))
        def clic_au_zenith_ou_a_l_horizon(self, cap, site):
            self.app.click(cap, site)
            self.touche()

        # Vue du dessus, droite de largeur, profils, pont --------------------------------------------------------------
        @rule(distance=st.one_of(st.none(), st.floats(0, 60)), rotation=st.floats(-90, 90), relief=st.booleans())
        def droite_de_largeur(self, distance, rotation, relief):
            plausible(strict(self.app.nose_line(distance, rotation, relief), "nose_line"), "nose_line")
            self.touche()

        @rule(voisines=st.lists(st.sampled_from(PHOTOS), max_size=2), loin=st.lists(st.sampled_from(PHOTOS), max_size=2))
        def vue_du_dessus(self, voisines, loin):
            a = self.app
            a.birdeye_neighbours(json.dumps([self.fiche_stac(p) for p in voisines]))
            a.birdeye_far(json.dumps([self.fiche_stac(p) for p in loin]))
            a.birdeye_request()
            if self.photo:
                a.birdeye_impossible(self.photo)
            self.touche()

        @rule(zone=st.floats(5, 60), coupes=st.lists(st.sampled_from([0.0, -25.0, 25.0, -10.0, 10.0]), max_size=4), ponts=st.booleans())
        def profils(self, zone, coupes, ponts):
            a = self.app
            a.set_edge_zone(zone)
            a.set_edge_bridges(ponts)
            try:
                a.set_edge_along(json.dumps(coupes))
            except ValueError:
                pass  # coupe inconnue : refusée comme le dit la docstring
            a.request_edges()
            assert a.edges_ready() is False or not a.item, "« Profils » encore actif juste après son appui"
            a.set_edge_zone(zone + 1)
            assert a.edges_ready() == bool(a.item), "« Profils » grisé après un changement de largeur"
            self.touche()

        @rule(on=st.booleans())
        def inclinaison_par_le_terrain(self, on):
            self.app.set_terrain_relay(on)
            self.touche()

        @rule(reponse=st.sampled_from(['{"none": true}', '{"error": "illisible"}', '{"height": 7.5, "below": 4.0}', '{"height": -3, "below": 0}']),
              cle=st.sampled_from(["pont1", "pont2"]))
        def pont_et_chute(self, reponse, cle):
            a = self.app
            a.use_bridge_lidar(cle, reponse)
            a.use_fall_setting()
            a.leave_bridge()
            self.touche()

        @rule()
        def releve_sauvegarde(self):
            self.sauvegarde = self.app.releve_json()

        @rule()
        def releve_importe_plus_tard(self):
            """Relevé gardé plus tôt (navigateur ou fichier), importé comme la page : relevé vidé, puis load_releve."""
            a = self.app
            a.clear_releve()
            a.load_releve(getattr(self, "sauvegarde", ""))
            self.touche()

        @rule(couche=st.lists(st.sampled_from([
            {"type": "MultiPoint", "coordinates": [[5.0415, 47.322], [5.0416, 47.3221, 250]]},
            {"type": "Polygon", "coordinates": [[[5.0415, 47.322], [5.0417, 47.322], [5.0417, 47.3222], [5.0415, 47.322]]]},
            {"type": "MultiLineString", "coordinates": [[[5.0415, 47.322], [5.0417, 47.322]], [[5.04, 47.32]]]},
            {"type": "MultiPolygon", "coordinates": [[[[5.0415, 47.322], [5.0417, 47.322], [5.0417, 47.3222]]]]},
            {"type": "Point", "coordinates": []}, {"type": "GeometryCollection"}, None]), min_size=1, max_size=3))
        def couche_exotique(self, couche):
            self.generation += 1
            self.objets = [("point", [(9e5, 9e5, None)])]  # loin : les invariants de portée ne s'appliquent qu'aux couches simples
            self.app.set_overlay(json.dumps([{"id": i, "geometry": g} for i, g in enumerate(couche)]))
            self.dessiner()

        # Réponses du réseau simulé ------------------------------------------------------------------------
        def livrer(self, rang, reponse):
            _, n, done = self.attente.pop(rang % len(self.attente))
            data, erreur = reponse(n)
            done(data, erreur)

        @precondition(lambda self: self.attente)
        @rule(rang=st.integers(0, 50), z=st.floats(150, 400), avec_dict=st.booleans(), trous=st.booleans())
        def livrer_un_succes(self, rang, z, avec_dict, trous):
            def reponse(n):
                valeurs = [z + k for k in range(n)]
                if trous:  # hors couverture : -99999 (altitude absente)
                    valeurs[::2] = [-99999.0] * len(valeurs[::2])
                return {"elevations": [{"z": v} for v in valeurs] if avec_dict else valeurs}, None
            self.livrer(rang, reponse)

        @precondition(lambda self: self.attente)
        @rule(rang=st.integers(0, 50), vide=st.booleans())
        def livrer_une_erreur(self, rang, vide):
            self.livrer(rang, lambda n: ({"elevations": []}, None) if vide else (None, "HTTP 500"))

        @precondition(lambda self: self.attente)
        @rule(rang=st.integers(0, 50))
        def livrer_un_delai_depasse(self, rang):
            self.livrer(rang, lambda n: (None, "pas de réponse en 5 s"))

        @precondition(lambda self: self.attente)
        @rule(delai=st.booleans())
        def livrer_tout(self, delai):
            while self.attente:
                self.livrer(0, (lambda n: (None, "pas de réponse en 5 s")) if delai
                            else (lambda n: ({"elevations": [200.0 + k for k in range(n)]}, None)))

        @rule(issue=st.sampled_from(["succes", "vide", "erreur", "delai"]))
        def vider_le_reseau(self, issue):
            """Toutes les lectures répondues, y compris celles que les réponses relancent : plus rien ne doit rester « en cours »
            (le bug de la couche qui attendait sans fin)."""
            a = self.app
            for _ in range(4):  # relectures après réponse
                for _ in range(200):
                    if self.attente:
                        self.livrer(0, (lambda n: ({"elevations": [200.0 + k for k in range(n)]}, None)) if issue == "succes"
                                    else (lambda n: ({"elevations": []}, None)) if issue == "vide"
                                    else (lambda n: (None, "HTTP 500" if issue == "erreur" else "pas de réponse en 5 s")))
                    elif self.autres:
                        url, done, octets = self.autres.pop(0)
                        done(*self.reponse(url, octets, issue))
                    else:
                        break
                self.dessiner()
                a.nose_line()
                a.birdeye_pose()
                a.fall_json()
                a.state()
                if not self.attente and not self.autres:
                    break
            self.touche()
            if actif("lectures_sans_fin") and not self.attente and not self.autres:
                etat = strict(a.state(), "state")
                assert "en cours" not in etat["quality"], ("lecture sans fin", etat["quality"])
                assert "en cours" not in strict(a.fall_json(), "fall_json").get("text", "") if isinstance(strict(a.fall_json(), "fall_json"), dict) else True
                ligne = strict(a.nose_line(), "nose_line")
                assert not ligne.get("sol_en_lecture"), ("relief jamais lu", ligne.get("sol_en_lecture"))
                assert not a.overlay_asked

        @precondition(lambda self: self.autres)
        @rule(rang=st.integers(0, 50), issue=st.sampled_from(["succes", "succes", "erreur", "delai", "vide"]))
        def livrer_une_autre_lecture(self, rang, issue):
            url, done, octets = self.autres.pop(rang % len(self.autres))
            data, erreur = self.reponse(url, octets, issue)
            done(data, erreur)
            self.touche()

        @precondition(lambda self: self.autres)
        @rule(issue=st.sampled_from(["succes", "erreur", "delai", "vide"]), inverse=st.booleans())
        def livrer_toutes_les_autres(self, issue, inverse):
            """Toutes les lectures en attente, dans l'ordre ou à l'envers (réponses tardives dans le désordre)."""
            while self.autres:
                url, done, octets = self.autres.pop(-1 if inverse else 0)
                data, erreur = self.reponse(url, octets, issue)
                done(data, erreur)
            self.touche()

        # Invariants --------------------------------------------------------------------------------------
        def proche(self):
            """Y a-t-il un objet de la couche sûrement à portée de la photo affichée ?"""
            if self.photo is None:
                return False
            return any(math.hypot(e, n - self.nord[self.photo]) < PORTEE for _, pts in self.objets for e, n, _z in pts)

        @invariant()
        def aucune_exception_avalee(self):
            assert not self.avalees, "exception avalée par le cœur :\n" + "\n".join(self.avalees)

        @invariant()
        def couche_retiree_rien_a_dessiner(self):
            if not self.objets:
                assert self.dessiner() == "[]"

        @invariant()
        def couche_proche_dessinee_quand_tout_est_lu(self):
            """Le bug signalé : la couche ne s'affiche plus dans la photo après plusieurs cycles importer/retirer."""
            if not self.proche():
                return
            dessin = self.dessiner()  # redessin : peut lancer des lectures, alors la couche attend à bon droit
            if not self.en_attente_courante():
                assert json.loads(dessin), (
                    f"couche proche, aucune lecture en attente, rien de dessiné ({len(self.objets)} objets, photo {self.photo})")

        @invariant()
        def lectures_en_cours_suivies(self):
            """Plus de lecture en attente pour la couche courante : plus de sommet « en cours de lecture »."""
            if not self.en_attente_courante():
                assert not self.app.overlay_asked, f"overlay_asked sans lecture en attente : {self.app.overlay_asked}"

        @invariant()
        def lectures_demandees_pas_perdues(self):
            """Chaque sommet demandé a une lecture en attente de la couche courante (sinon il le resterait pour toujours)."""
            demandes = sum(a[1] for a in self.en_attente_courante())
            assert len(self.app.overlay_asked) == demandes, (len(self.app.overlay_asked), demandes)

        @invariant()
        def sorties_json_saines(self):
            """Toutes les sorties que la page lit : JSON strict, valeurs plausibles."""
            a = self.app
            for nom in ("state", "results", "viewer_marks", "map_geojson", "calibration_json", "releve_json", "handles",
                        "height_axis", "pick_points", "focus", "calage_manuel"):
                if nom == "map_geojson" and not actif("map_geojson"):
                    continue
                plausible(strict(getattr(a, nom)(), nom), nom)
            plausible(strict(a.birdeye_pose(), "birdeye_pose"), "birdeye_pose")
            plausible(strict(a.nose_line(), "nose_line"), "nose_line")
            plausible(strict(a.fall_json(), "fall_json"), "fall_json")
            for releve in (False, True):
                plausible(strict(a.export_geojson(releve), "export_geojson"), "export_geojson")
            for k, (_, _, v) in enumerate(a.points):
                if "releve" not in v:
                    plausible(strict(a.fiche(k), "fiche"), "fiche")
                    plausible(strict(a.fiche_frame(k), "fiche_frame"), "fiche_frame")
            texte = a.export_csv()
            if texte:
                lignes = list(csv.reader(io.StringIO(texte, newline=""), delimiter=";"))
                n = len(strict(a.export_geojson(), "export")["features"])
                assert len(lignes) == n + 1, ("CSV : nombre de lignes", len(lignes), n)
                assert all(len(ligne) == len(lignes[0]) for ligne in lignes), "CSV : colonnes inégales"
            low = a.export_csv().lower()
            for mot in (";nan;", ";inf;", ";-inf;"):
                assert mot not in low or not actif("incert_infinie"), "CSV : " + mot

        @invariant()
        def noms_et_numeros_uniques(self):
            a = self.app
            noms = [p[2]["nom"] for p in a.points]
            assert len(noms) == len(set(noms)), ("noms de points en double", noms)
            ids = [p[2]["id"] for p in a.points if "releve" in p[2]]
            assert len(ids) == len(set(ids)), ("numéros d'objets relevés en double", ids)

        @invariant()
        def etat_numerique(self):
            """Hauteur en attente : texte « n,nn m ± n,nn m » fini."""
            carte = strict(self.app.state(), "state")["height"]
            if carte and actif("incert_infinie"):
                assert "nan" not in carte["texte"].lower() and "inf" not in carte["texte"].lower(), carte

        @invariant()
        def export_egal_aux_mesures_gardees(self):
            a = self.app
            features = strict(a.export_geojson(), "export")["features"]
            gardees = [m for m in a.tool.measures() if m.result and a._kept(m)]
            normaux = [p for p in a.points if "releve" not in p[2]]
            attendu = len(gardees) + len(normaux) + len(a.map_lengths)
            assert len(features) == attendu, ("export", len(features), len(gardees), len(normaux), len(a.map_lengths))
            types = sorted(f["properties"]["type"] for f in features)
            assert types.count("point triangulé") == len(normaux)
            # l'indicateur du bouton « Exporter » : actif si et seulement s'il y a quelque chose
            assert a.has_results() == (attendu > 0), ("has_results", a.has_results(), attendu)
            assert bool(a.export_csv()) == (attendu > 0), "CSV vide / non vide"
            releves = [p for p in a.points if "releve" in p[2]]
            assert a.has_releve() == bool(releves)
            assert len(strict(a.export_geojson(True), "export")["features"]) == len(releves), "export du relevé"
            assert a.nose_widths() == sum(v.get("origine") == "visionneuse" for v in a.map_lengths)
            lignes = strict(a.results(), "results")
            assert sum(r["kind"] == "longueur" for r in lignes) == len(a.map_lengths)
            assert sum(r["kind"] == "point" for r in lignes) <= len(a.points)  # les points des mesures n'y figurent pas toujours
            assert sum(r["kind"] == "mesure" for r in lignes) == len(gardees), "résultats : mesures non gardées affichées"

        @invariant()
        def boutons_coherents(self):
            """Grisé si et seulement s'il n'a pas d'effet (état de la page, sans rien changer)."""
            a = self.app
            etat = strict(a.state(), "state")
            if actif("tout_effacer_grise"):
                if a.has_results():
                    assert etat["can_clear"], "résultats à effacer, « Tout effacer » grisé"
                if not etat["can_clear"]:
                    assert not a.has_results() and not a.has_releve()
            assert etat["can_redo"] == (bool(a.redo_stack) and a._redo_state() == a.redo_key)

        @invariant()
        def mesures_coherentes(self):
            a = self.app
            assert len(a.points) >= 0 and len(a.tool.measures()) >= 0
            if strict(a.state(), "state")["can_redo"]:
                assert not a.measure_done or a.redo_stack  # rétablir a quelque chose à rétablir
            for m in a.tool.measures():
                if m.result:
                    v = m.result["value"]
                    assert math.isfinite(v) and (0 <= v < 1000 or not actif("hauteur_aberrante")), ("valeur de mesure implausible", m.label(), v)
                    u = m.result["uncertainty"]
                    assert (u == math.inf and not actif("incert_infinie")) or (math.isfinite(u) and (
                        0 <= u < 1000 or not actif("hauteur_aberrante"))), (
                        "incertitude implausible", m.label(), u)

    Etats.TestCase.settings = settings(max_examples=EXEMPLES, stateful_step_count=PAS, deadline=None, database=None,
                                       suppress_health_check=list(__import__("hypothesis").HealthCheck))

    class EtatsApp(Etats.TestCase):
        """Machine d'états de la couche importée et des mesures, réseau simulé."""
