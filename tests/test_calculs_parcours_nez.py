# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Essais de calcul : parcours de bout en bout, droite au nez du véhicule, relevé rechargé."""

import json
import math
from unittest import mock

import aide_calculs  # noqa: F401  (installe le faux Pyodide et le chemin de py/ avant les imports ci-dessous)
import web_app
import web_largeur
from aide_calculs import HOST, App, Parcours, Pose
from core import calibration, host, precision, triangulation


class ParcoursNez(Parcours):
    """Parcours de bout en bout : droite au nez et relevé rechargé (voir Parcours dans aide_calculs.py)."""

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
        nez + 6 m sans suivante connue, jamais moins de 11 m ; le centre de la droite est à la distance demandée, perpendiculaire à l'axe ; les
        décalages latéraux restent des mètres (la table des points ne change pas de décalages)."""
        self.show("p1")
        line = json.loads(self.app.nose_line(9.0))
        self.assertEqual((line["d_min"], line["d_max"], line["d"]), (4.5, 11.0, 9.0))  # sans suivante : nez + 6 m = 10,5 m, relevé à 11 m
        self.assertEqual(json.loads(self.app.nose_line(2.0))["d"], 4.5)  # plus près que le nez : butée
        self.assertEqual(json.loads(self.app.nose_line(99.0))["d"], 11.0)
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

    def test_nose_ground_reessaie_apres_erreur_reseau(self):
        """_nose_ground réessaie après GROUND_RETRY_DELAY sur erreur réseau, mais garde None si hors couverture."""
        self.show("p1")
        now = [100.0]
        calls = []

        def fake_fetch(points, done):
            calls.append(len(points))
            done(None, None, "HTTP 503" if len(calls) == 1 else None) if len(calls) <= 2 else done([100.0] * len(points), "LiDAR HD", None)

        with mock.patch.object(web_largeur.time, "monotonic", lambda: now[0]), \
                mock.patch.object(precision, "fetch_terrain", fake_fetch):
            # 1er appel : erreur réseau -> None, retry_at = 160
            self.assertEqual(self.app.largeur._nose_ground(5.0415, 47.3220, 0.0, 0.0, 5.0), (None, False))
            self.assertEqual(len(calls), 1)
            # Avant expiration : pas de nouvelle requête
            now[0] = 150.0
            self.assertEqual(self.app.largeur._nose_ground(5.0415, 47.3220, 0.0, 0.0, 5.0), (None, False))
            self.assertEqual(len(calls), 1)
            # Après GROUND_RETRY_DELAY : nouvelle requête ; si zs manque sans erreur -> None définitif
            now[0] = 161.0
            self.assertEqual(self.app.largeur._nose_ground(5.0415, 47.3220, 0.0, 0.0, 5.0), (None, False))
            self.assertEqual(len(calls), 2)
            now[0] = 300.0
            self.assertEqual(self.app.largeur._nose_ground(5.0415, 47.3220, 0.0, 0.0, 5.0), (None, False))
            self.assertEqual(len(calls), 2)
