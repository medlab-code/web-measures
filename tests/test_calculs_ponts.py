# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : ponts, tabliers, chutes, creux, relief et profils sur pont."""

import json
import math
import types
import unittest

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
import web_chutes
from aide_calculs import App, Chutes, Pose, _chutes, app, edges_on
from core import host, roads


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

        # Pont entièrement contenu dans une grande surface d'eau (aucun bord croisé) -> « eau »
        box = lambda r: [geo(-r, -r), geo(r, -r), geo(r, r), geo(-r, r), geo(-r, -r)]
        calc = Chutes()
        calc._bdtopo = lambda layer, cell: [{"properties": {}, "geometry": {"type": "Polygon", "coordinates": [box(80.0)]}}] \
            if layer == "surface_hydrographique" else []
        self.assertEqual(calc._bottom_under([(0.0, -200.0), (0.0, 200.0)], 200.0, True, -10.0, 10.0, lon, lat), "eau")

        # Pont entièrement à l'intérieur d'un trou (île) d'une surface d'eau -> « sec »
        calc = Chutes()
        calc._bdtopo = lambda layer, cell: [{"properties": {}, "geometry": {"type": "Polygon", "coordinates": [box(80.0), box(25.0)]}}] \
            if layer == "surface_hydrographique" else []
        self.assertEqual(calc._bottom_under([(0.0, -200.0), (0.0, 200.0)], 200.0, True, -10.0, 10.0, lon, lat), "sec")

        # MultiPolygon dont le second polygone contient le pont -> « eau »
        far_box = [geo(150.0, 150.0), geo(180.0, 150.0), geo(180.0, 180.0), geo(150.0, 180.0), geo(150.0, 150.0)]
        calc = Chutes()
        calc._bdtopo = lambda layer, cell: [{"properties": {}, "geometry": {"type": "MultiPolygon", "coordinates": [[far_box], [box(80.0)]]}}] \
            if layer == "surface_hydrographique" else []
        self.assertEqual(calc._bottom_under([(0.0, -200.0), (0.0, 200.0)], 200.0, True, -10.0, 10.0, lon, lat), "eau")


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
        old = precision.fetch_terrain, host.fetch_json
        try:
            for order in (["LiDAR HD", "RGE ALTI"], ["RGE ALTI", "LiDAR HD"]):
                sources = iter(order)
                asked = []

                def fake_fetch(pts, done, s=sources):
                    src = next(s)
                    done([100.0 if src == "LiDAR HD" else 99.5] * len(pts), src, None)

                precision.fetch_terrain = fake_fetch
                host.fetch_json = lambda url, done, timeout_ms=None, asked=asked: (asked.append(url), done(
                    {"elevations": [{"z": 99.5}] * (url.split("lon=")[1].split("&")[0].count("|") + 1)}, None))
                a = Chutes()
                got = []
                a._terrain([(5.0 + k * 1e-5, 47.0) for k in range(a.FALL_POINTS + 10)], lambda *r, out=got: out.append(r))
                zs, source, _error = got[0]
                self.assertEqual(source, "RGE ALTI")
                self.assertEqual(len(asked), 1)  # seul le paquet LiDAR HD est relu ; celui déjà en RGE ALTI est réutilisé
                self.assertTrue(all(z == 99.5 for z in zs) and len(zs) == a.FALL_POINTS + 10)
        finally:
            precision.fetch_terrain, host.fetch_json = old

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
        """#59 : photo du CD21 du 10/06/2025, position vérifiée, écart RTK − sol 2,06 m : la monture (1,90 m) prime, l'écart RTK − sol
        n'est qu'une borne ; autre producteur : 2,06 m « altitude GPS » ; sans rien : le réglage."""
        verified = {"count": 20, "precise": True, "lidar": True, "height": 2.06, "spread": 0.03}
        item = {"collection": "s", "providers": [{"id": Pose.FLEET_PRODUCER}], "properties": {"datetime": "2025-06-10T10:00:00Z"}}
        a = self.app(verified, item=item)
        self.assertEqual(a.camera_of(item, verified), (1.9, "monture", 0.04))
        self.assertEqual(a.camera_of(item, verified, sequence_only=True)[:2], (1.9, "monture"))
        self.assertEqual(a.chutes._fall_camera()[:2], (1.9, "monture"))
        self.assertEqual(a.camera_of(item, verified, mount=False), (2.06, "altitude GPS", 0.03))
        other = dict(item, providers=[{"id": "autre"}])
        self.assertEqual(a.camera_of(other, verified), (2.06, "altitude GPS", 0.03))
        self.assertEqual(a.camera_of(other, None), (1.9, None, 0.15))
        used = a.pose._camera_used(item)  # infobulle du réglage « Hauteur de caméra »
        self.assertEqual((used["height"], used["source"]), (1.9, "monture"))
        self.assertIn("Hauteur utilisée pour cette photo : 1,90 m (profil CD21 2025, Renault Clio 5 blanche)", used["text"])
        self.assertIn("écart RTK − sol LiDAR, une borne", a.pose._camera_used(other)["text"])
        self.assertIn("(réglage)", self.app(None, item=other).pose._camera_used(other)["text"])

    def test_monture(self):
        """Photo du CD21 sans hauteur mesurée ni calée (sur un pont, 13/11/2026) : la monture de sa date, sans rien demander ;
        aussi pour les objets posés au sol, et dans l'export ; pas pour la vue du dessus (mount=False)."""
        declared = {"count": 0, "precise": True, "lidar": False, "height": None}
        item = {"collection": "s", "providers": [{"id": Pose.FLEET_PRODUCER}], "properties": {"datetime": "2025-08-01T10:00:00Z"}}
        a = self.app(declared, item=item)
        self.assertEqual(a.chutes._fall_camera(), (2.04, "monture", 0.04))
        self.assertEqual(a._camera_height(), 2.04)
        self.assertEqual(a._camera_height(mount=False), 1.9)
        item["properties"]["datetime"] = "2025-06-01T10:00:00Z"
        self.assertEqual(a.camera_of(item, declared)[:2], (1.9, "monture"))
        other = dict(item, providers=[{"id": "autre"}])
        self.assertIsNone(self.app(declared, item=other).chutes._fall_camera())  # autre producteur : à demander, comme avant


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
