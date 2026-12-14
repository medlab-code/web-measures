# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests de autotilt.py et de l'inclinaison automatique du calage (calibration.py).

Les photos sont synthétiques : des arêtes verticales du monde tout autour d'une caméra
inclinée de façon connue, dessinées dans la bande analysée d'une image équirectangulaire.
Le calcul des verticales demande numpy (fourni avec QGIS) : ces tests sont sautés sans lui.
"""

import importlib.util
import json
import math
import unittest
from unittest import mock

from support import LAT0, LON0, module, point
from test_calibration import seen

autotilt = module("core.autotilt")
calibration = module("core.calibration")
HAS_NUMPY = importlib.util.find_spec("numpy") is not None
W, H = 2048, 1024  # image entière (degré : 0,176 px⁻¹)


def band_image(up, azimuths, width=W, height=H):
    """Bande ELEV_MIN..ELEV_MAX d'une photo prise par une caméra de verticale vraie `up`
    (repère de la photo, cap 0 au centre), avec à chaque azimut un pan de mur clair de 3° de
    large (ses deux bords sont des verticales du monde). Retourne (bande, première ligne)."""
    import numpy as np

    row0 = int((90 - autotilt.ELEV_MAX) / 180 * height)
    row1 = int((90 - autotilt.ELEV_MIN) / 180 * height)
    rows = np.arange(row0, row1)
    img = np.full((len(rows), width), 90.0, np.float32)
    xs = np.arange(width)[None, :]

    def edge(a):
        """Colonne (au sous-pixel) de la verticale du monde d'azimut a, sur chaque ligne."""
        pts = [seen(up, a, e) for e in np.linspace(-5.0, 60.0, 40)]
        px = np.array([((yaw + 180) % 360) / 360 * width - 0.5 for yaw, _ in pts])
        py = np.array([(90 - elev) / 180 * height - 0.5 for _, elev in pts])
        order = np.argsort(py)
        return np.interp(rows, py[order], px[order])[:, None]

    for a in azimuths:
        left, right = edge(a), edge(a + 3.0)
        img += 70.0 * np.clip(xs - left + 0.5, 0, 1) * np.clip(right + 0.5 - xs, 0, 1)
    return img, row0


def components(up):
    return calibration.tilt_components(up, 0.0)


@unittest.skipUnless(HAS_NUMPY, "numpy absent")
class Verticals(unittest.TestCase):
    def estimate(self, up, azimuths):
        band, row0 = band_image(up, azimuths)
        return autotilt.fit(autotilt.segments(band, row0, H, W, 0.0))

    def test_tilt_recovered(self):
        for forward, right in ((2.0, -1.0), (-0.5, 1.5), (0.0, 0.0)):
            up = calibration.up_from_components(forward, right, 0.0)
            res = self.estimate(up, range(5, 360, 9))
            self.assertIsNotNone(res)
            f, r = components(res["up"])
            self.assertAlmostEqual(f, forward, delta=0.05)
            self.assertAlmostEqual(r, right, delta=0.05)
            self.assertTrue(res["auto"])
            self.assertLess(res["sigma"], autotilt.MAX_SIGMA)

    def test_correction_levels_the_photo(self):
        # Une arête vue par la caméra inclinée redevient verticale une fois corrigée
        up = calibration.up_from_components(1.5, 1.0, 0.0)
        res = self.estimate(up, range(5, 360, 9))
        bottom, top = seen(up, 120.0, 2.0), seen(up, 120.0, 30.0)
        yaw_b, _ = calibration.untilt(res["up"], *bottom)
        yaw_t, _ = calibration.untilt(res["up"], *top)
        self.assertAlmostEqual((yaw_t - yaw_b + 540) % 360 - 180, 0.0, delta=0.05)

    def test_heading_added(self):
        # Directions brutes : cap de la photo ajouté, comme les clics
        up = calibration.up_from_components(2.0, 0.0, 0.0)
        band, row0 = band_image(up, range(5, 360, 9))
        res = autotilt.fit(autotilt.segments(band, row0, H, W, 90.0))
        f, r = calibration.tilt_components(res["up"], 90.0)
        self.assertAlmostEqual(f, 2.0, delta=0.05)
        self.assertAlmostEqual(r, 0.0, delta=0.05)

    def fit_with_heading(self, up, azimuths, heading=0.0):
        band, row0 = band_image(up, azimuths)
        return autotilt.fit(autotilt.segments(band, row0, H, W, 0.0), heading)

    def test_quality_all_around(self):
        # Murs tout autour : pas fragile, secteur sans arête petit, incertitudes par axe faibles
        up = calibration.up_from_components(1.0, -0.5, 0.0)
        res = self.fit_with_heading(up, range(5, 360, 9))
        self.assertFalse(res["fragile"])
        self.assertIsNone(res["fragile_reason"])
        self.assertLess(res["gap"], 30.0)
        self.assertEqual(res["edges"], 80)  # 40 murs, deux bords chacun
        self.assertAlmostEqual(res["gap"], 6.0, delta=0.5)
        self.assertLessEqual(max(res["sigma_pitch"], res["sigma_roll"]), res["sigma"] + 1e-9)
        self.assertLess(max(res["sigma_pitch"], res["sigma_roll"]), autotilt.FRAGILE_SIGMA)

    def test_quality_one_side(self):
        # Murs groupés dans un secteur de 80° : tout le reste du cercle sans arête
        up = calibration.up_from_components(1.0, -0.5, 0.0)
        res = self.fit_with_heading(up, range(0, 80, 6))
        if res is None:  # refus aussi acceptable : l'indicateur ne sert qu'aux calculs qui aboutissent
            self.skipTest("calcul refusé")
        self.assertGreaterEqual(res["gap"], 270.0)
        self.assertGreater(res["edges"], 20)  # 14 murs, 28 bords : fragile par le secteur vide et non par le compte
        self.assertTrue(res["fragile"])
        self.assertEqual(res["fragile_reason"], "verticales d'un seul côté")

    def test_quality_axes(self):
        # Verticales seulement devant et derrière (cap 0° et 180°) : leur plan contient la
        # verticale vers l'avant, elles contraignent le roulis mais pas le tangage
        up = calibration.up_from_components(0.5, 0.5, 0.0)
        azimuths = [a + d for a in (0, 180) for d in range(-12, 12, 3)]
        res = self.fit_with_heading(up, azimuths)
        if res is None:
            self.skipTest("calcul refusé")
        self.assertGreater(res["sigma_pitch"], 3 * res["sigma_roll"])
        # même photo, cap tourné de 90° : les rôles s'échangent
        turned = autotilt.fit(autotilt.segments(*band_image(up, azimuths), H, W, 0.0), 90.0)
        self.assertGreater(turned["sigma_roll"], 3 * turned["sigma_pitch"])

    def test_refused(self):
        up = calibration.up_from_components(1.0, -0.5, 0.0)
        self.assertIsNone(autotilt.fit([]))
        self.assertIsNone(autotilt.fit([((10.0, 5.0), (10.0, 20.0))] * 30))  # trop peu de segments
        # Un seul pan de mur, ou des arêtes d'un seul côté : une composante est mal contrainte.
        # Le calcul peut aboutir, mais l'incertitude annoncée doit alors couvrir l'erreur.
        for azimuths in ([100.0], [a * 0.5 for a in range(0, 160, 4)]):
            res = self.estimate(up, azimuths)
            if res is not None:
                f, r = components(res["up"])
                self.assertLess(math.hypot(f - 1.0, r + 0.5), 3 * res["sigma"] + 0.02)


class LidarModel(unittest.TestCase):
    def test_components(self):
        for heading in (0.0, 75.0, 250.0):
            up = calibration.up_from_components(1.2, -0.7, heading)
            f, r = calibration.tilt_components(up, heading)
            self.assertAlmostEqual(f, 1.2, places=6)
            self.assertAlmostEqual(r, -0.7, places=6)
        # En montée vers le nord, la verticale vraie penche vers l'avant (nord)
        up = calibration.up_from_components(2.0, 0.0, 0.0)
        self.assertGreater(up[1], 0)
        self.assertAlmostEqual(up[0], 0.0, places=9)

    def test_slopes(self):
        # Sol en montée de 3 % vers l'avant, plus haut de 2 % à droite, avec un caniveau
        z = [100 + 0.03 * a + 0.02 * c + (-0.05 if (a, c) == (0, -calibration.LIDAR_ACROSS) else 0)
             for a, c in calibration.LIDAR_GRID]
        f, r = calibration.lidar_slopes(z)
        self.assertAlmostEqual(f, math.degrees(math.atan(0.03)), places=9)
        self.assertAlmostEqual(r, math.degrees(math.atan(0.02 + 0.05 / 5 / (2 * calibration.LIDAR_ACROSS))),
                               places=9)  # un point bas ne pèse que pour sa part
        pts = calibration.lidar_points(LON0, LAT0, 90.0)
        self.assertEqual(len(pts), 15)
        front = pts[calibration.LIDAR_GRID.index((calibration.LIDAR_ALONG, 0))]
        right = pts[calibration.LIDAR_GRID.index((0, calibration.LIDAR_ACROSS))]
        self.assertGreater(front[0], LON0)  # cap 90 : devant = à l'est
        self.assertAlmostEqual(front[1], LAT0, places=9)
        self.assertLess(right[1], LAT0)  # droite = au sud
        self.assertEqual(pts[calibration.LIDAR_GRID.index((0, 0))], (LON0, LAT0))

    def test_slopes_without_dropped_points(self):
        """Points écartés (sous l'emprise d'un pont) : plan ajusté sur les autres ; trop peu de points : aucune pente."""
        z = [100 + 0.03 * a + 0.02 * c for a, c in calibration.LIDAR_GRID]
        f, r = calibration.lidar_slopes([None if a == calibration.LIDAR_ALONG else h for (a, _), h in zip(calibration.LIDAR_GRID, z)])
        self.assertAlmostEqual(f, math.degrees(math.atan(0.03)), places=9)
        self.assertAlmostEqual(r, math.degrees(math.atan(0.02)), places=9)
        self.assertIsNone(calibration.lidar_slopes([h if a < 0 else None for (a, _), h in zip(calibration.LIDAR_GRID, z)]))  # 6 points
        self.assertIsNone(calibration.lidar_slopes([h if c == 0 else None for (_, c), h in zip(calibration.LIDAR_GRID, z)]))  # 5 points

    def entry(self, forward, right, lidar, heading=30.0, sequence="seq", verticals=True,
              fragile=False, lidar_source="LiDAR HD", relief=None):
        v = ({"up": list(calibration.up_from_components(forward, right, heading)), "count": 120,
              "sigma": 0.08, "fragile": fragile} if verticals else None)
        return {"sequence": sequence, "heading": heading, "verticals": v, "lidar": lidar,
                "lidar_source": lidar_source, "relief": relief}

    def test_model(self):
        entries = [self.entry(f + 0.3, calibration.lidar_roll(r) - 0.2, [f, r])
                   for f, r in ((1.0, 0.5), (-2.0, 1.0), (0.4, -1.1))]
        model = calibration.lidar_model(entries)
        self.assertAlmostEqual(model["offset"][0], 0.3, places=6)
        self.assertAlmostEqual(model["offset"][1], -0.2, places=6)
        self.assertEqual(model["count"], 3)
        self.assertEqual(model["sigma_pitch"], calibration.LIDAR_MIN_SIGMA_PITCH)
        self.assertEqual(model["sigma_roll"], calibration.LIDAR_MIN_SIGMA_ROLL)
        self.assertEqual(model["sigma"], calibration.LIDAR_MIN_SIGMA)
        self.assertIsNone(calibration.lidar_model(entries[:2]))  # trop peu de photos
        # Caméra qui ne suit pas le véhicule (portée à pied) : écarts trop grands
        loose = [self.entry(f, r, [0.0, 0.0]) for f, r in ((1.5, -1.0), (-1.5, 1.2), (0.2, 1.8), (-0.8, -1.6))]
        self.assertIsNone(calibration.lidar_model(loose))

    def test_model_filters_and_prior(self):
        good = [self.entry(f + 0.3, calibration.lidar_roll(r) - 0.2, [f, r])
                for f, r in ((1.0, 0.5), (-2.0, 1.0), (0.4, -1.1))]
        bad = [
            self.entry(5.0, 5.0, [0.0, 0.0], fragile=True),
            self.entry(5.0, 5.0, [0.0, 0.0], lidar_source="RGE ALTI"),
            self.entry(5.0, 5.0, [0.0, 0.0], relief={"reasons": ["pente forte"]}),
        ]
        model = calibration.lidar_model(good + bad)
        self.assertEqual(model["count"], 3)
        self.assertAlmostEqual(model["offset"][0], 0.3, places=6)
        # Fusion bayésienne avec prior dès 1 photo
        prior = {"pitch": 0.7, "pitch_sigma": 0.3, "roll": -1.0, "roll_sigma": 1.0}
        m1 = calibration.lidar_model([self.entry(1.0 + 0.3, calibration.lidar_roll(0.5) - 0.2, [1.0, 0.5])], prior=prior)
        self.assertEqual(m1["count"], 1)
        self.assertTrue(0.3 < m1["offset"][0] < 0.7)
        self.assertTrue(-1.0 < m1["offset"][1] < -0.2)

    def test_priority(self):
        cal = calibration.Calibration()
        for i, (f, r) in enumerate(((1.0, 0.5), (-2.0, 1.0), (0.4, -1.1))):
            cal.set_auto(f"v{i}", self.entry(f + 0.3, calibration.lidar_roll(r) - 0.2, [f, r]))
        # Photo sans verticales : pente et dévers LiDAR (part du dévers), plus le décalage de fixation
        cal.set_auto("p", self.entry(0, 0, [1.5, -0.5], verticals=False))
        t = cal.tilt("p")
        self.assertEqual(t["source"], "lidar")
        f, r = calibration.tilt_components(t["up"], 30.0)
        self.assertAlmostEqual(f, 1.8, places=6)
        self.assertAlmostEqual(r, calibration.lidar_roll(-0.5) - 0.2, places=6)
        # Relief douteux ou RGE ALTI sur la photo cible : pas de prédiction LiDAR
        cal.set_auto("p_rge", self.entry(0, 0, [1.5, -0.5], verticals=False, lidar_source="RGE ALTI"))
        cal.set_auto("p_rel", self.entry(0, 0, [1.5, -0.5], verticals=False, relief={"reasons": ["relief irrégulier"]}))
        self.assertIsNone(cal.tilt("p_rge"))
        self.assertIsNone(cal.tilt("p_rel"))
        self.assertEqual(cal.tilt("v0")["source"], "verticales")
        # Autre séquence, sans modèle : rien
        cal.set_auto("q", self.entry(0, 0, [1.5, -0.5], sequence="autre", verticals=False))
        self.assertIsNone(cal.tilt("q"))
        # Correction appliquée aux clics de mesure
        _yaw, elev = cal.untilted("v0", 30.0, -10.0)
        self.assertNotAlmostEqual(elev, -10.0, places=2)

    def test_bridge_photo_ignores_lidar(self):
        """Photo sur un pont (BD TOPO) : le LiDAR décrit le sol sous l'ouvrage, jamais retenu (inclinaison ni modèle de
        séquence) ; ses verticales restent valables ; la séquence reste calée par les autres photos."""
        cal = calibration.Calibration()
        for i, (f, r) in enumerate(((1.0, 0.5), (-2.0, 1.0), (0.4, -1.1))):
            cal.set_auto(f"v{i}", self.entry(f + 0.3, calibration.lidar_roll(r) - 0.2, [f, r]))
        # Photos sur un pont : verticales et LiDAR (sol sous l'ouvrage) écartés de 1° de plus que les autres
        cal.set_auto("pont", self.entry(1.0 + 1.3, 0.5 - 0.2, [1.0, 0.5]))
        cal.set_auto("pont2", self.entry(0, 0, [3.2, 0.0], verticals=False))
        cal.set_bridge_photo("pont", True)
        cal.set_bridge_photo("pont2", True)
        model = cal.lidar_model("seq")
        self.assertEqual(model["count"], 3)  # les trois ordinaires seulement
        self.assertAlmostEqual(model["offset"][0], 0.3, places=6)
        self.assertIsNone(cal.tilt("pont2"))  # pas de LiDAR : rien (ni seuil élargi ni roulis par défaut de la campagne ici)
        self.assertEqual(cal.tilt("pont")["source"], "verticales")  # verticales valables sur un pont
        # Une photo ordinaire de la même séquence garde le LiDAR
        cal.set_auto("p", self.entry(0, 0, [1.5, -0.5], verticals=False))
        self.assertEqual(cal.tilt("p")["source"], "lidar")
        # Marque conservée à l'enregistrement, retirée par set_bridge_photo(False)
        other = calibration.Calibration()
        other.load(cal.to_dict())
        self.assertIsNone(other.tilt("pont2"))
        other.set_bridge_photo("pont2", False)
        self.assertIsNotNone(other.lidar_model("seq"))

    def test_storage(self):
        cal = calibration.Calibration()
        for i, (f, r) in enumerate(((1.0, 0.5), (-2.0, 1.0), (0.4, -1.1))):
            cal.set_auto(f"v{i}", self.entry(f + 0.3, r - 0.2, [f, r]))
        cal.set_auto("p", self.entry(0, 0, [1.5, -0.5], verticals=False))
        data = cal.to_dict()
        data["auto"]["abime"] = {"heading": "nord"}
        data["auto"]["abime2"] = {"heading": 10, "verticals": {"up": [0, 0]}}
        other = calibration.Calibration()
        other.load(data)
        self.assertEqual(set(other.auto), {"v0", "v1", "v2", "p"})
        self.assertAlmostEqual(other.tilt("p")["tilt"], cal.tilt("p")["tilt"], places=9)
        merged = calibration.Calibration()
        merged.set_auto("v0", self.entry(1.3, 0.3, [1.0, 0.5], heading=31.0))
        merged.merge(data)
        self.assertEqual(merged.auto["v0"]["heading"], 31.0)  # le calage en cours l'emporte
        self.assertEqual(merged.tilt("p")["source"], "lidar")  # modèle recalculé après l'ajout


ITEM = {"id": "pic", "collection": "seq", "geometry": {"coordinates": [LON0, LAT0]},
        "assets": {"hd": {"href": "https://example.org/hd.jpg"}},
        "properties": {"view:azimuth": 30, "pers:interior_orientation": {"field_of_view": 360}}}


class FakeNetwork:
    def __init__(self, lidar_down=False, image=b"jpeg"):
        self.calls, self.lidar_down, self.image = [], lidar_down, image

    def fetch_json(self, url, callback, **kwargs):
        self.calls.append("lidar")
        if self.lidar_down:
            callback(None, "délai dépassé")
        else:
            callback({"elevations": [{"z": 100 + a * 0.2 / 3} for a, _ in calibration.LIDAR_GRID]}, None)

    def fetch(self, url, callback, **kwargs):
        self.calls.append("image")
        callback(self.image, None)


class Checker(unittest.TestCase):
    def check(self, item, cal, network, result=None):
        checker = autotilt.TiltChecker()
        runs = []
        checker.run = lambda function, args, done: runs.append(args) or done(result)
        done = []
        with mock.patch.object(autotilt.host, "fetch_json", network.fetch_json), \
                mock.patch.object(autotilt.host, "fetch", network.fetch), \
                mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(item, cal, lambda: done.append(1))
        self.assertEqual(done, [1])
        return runs

    def test_stored(self):
        cal = calibration.Calibration()
        up = calibration.up_from_components(1.0, 0.0, 30.0)
        runs = self.check(ITEM, cal, FakeNetwork(), {"up": up, "count": 80, "sigma": 0.1})
        self.assertEqual(runs, [(b"jpeg", 30.0)])  # photo et cap transmis au calcul
        entry = cal.auto["pic"]
        self.assertEqual(entry["sequence"], "seq")
        self.assertAlmostEqual(entry["lidar"][0], math.degrees(math.atan(0.2 / 3.0)), places=9)
        self.assertEqual(cal.tilt("pic")["source"], "verticales")
        self.assertEqual(entry["lidar_source"], "LiDAR HD")  # nom de la source du sol gardé (ticket #52 : seul le LiDAR HD donne le dévers)

    def test_ground_source_kept(self):
        """La source du sol (LiDAR HD ou RGE ALTI) est gardée dans l'entrée, y compris après relecture."""
        z = [100 + c * 0.1 for _, c in calibration.LIDAR_GRID]
        for source in ("LiDAR HD", "RGE ALTI"):
            cal = calibration.Calibration()
            with mock.patch.object(autotilt, "fetch_ground", lambda lon, lat, heading, done, s=source: done(z, s, None)):
                self.check(ITEM, cal, FakeNetwork(), None)
            self.assertEqual(cal.auto["pic"]["lidar_source"], source)
            again = calibration.Calibration()
            again.load(json.loads(json.dumps(cal.to_dict())))
            self.assertEqual(again.auto["pic"]["lidar_source"], source)

    def test_relief_kept(self):
        """Diagnostic du relief (core/relief.py) lu avec l'entrée quand l'hôte branche la lecture (TiltChecker.relief) : gardé, relu après
        enregistrement ; relief plan : rien d'anormal, relief bosselé : raisons. Sans LiDAR HD (RGE ALTI) ou sans lecture : pas de diagnostic."""
        z = [100 + c * 0.1 for _, c in calibration.LIDAR_GRID]
        relief = autotilt.relief
        for bumpy, want in ((False, []), (True, "relief irrégulier")):
            cal, checker = calibration.Calibration(), autotilt.TiltChecker()
            checker.relief = lambda lon, lat, heading, done, b=bumpy: done(
                [100 + (0.3 if b and k % 2 else 0.0) for k in range(len(relief.zone_offsets(heading)))])
            runs = []
            checker.run = lambda function, args, done, r=runs: r.append(args) or done(None)
            with mock.patch.object(autotilt, "fetch_ground", lambda lon, lat, heading, done: done(z, "LiDAR HD", None)), \
                    mock.patch.object(autotilt.host, "fetch", FakeNetwork().fetch), mock.patch.object(autotilt, "HAS_NUMPY", True):
                checker.check(ITEM, cal)
            diagnosis = cal.auto["pic"]["relief"]
            self.assertTrue(diagnosis["reasons"] == [] if not bumpy else diagnosis["reasons"][0].startswith(want))
            again = calibration.Calibration()
            again.load(json.loads(json.dumps(cal.to_dict())))
            self.assertEqual(again.auto["pic"]["relief"], diagnosis)
        for source, hook in (("RGE ALTI", True), ("LiDAR HD", False)):  # RGE ALTI : pas de diagnostic ; lecture non branchée : non plus
            cal, checker = calibration.Calibration(), autotilt.TiltChecker()
            checker.relief = (lambda lon, lat, heading, done: done([100.0] * len(relief.zone_offsets(heading)))) if hook else None
            checker.run = lambda function, args, done: done(None)
            with mock.patch.object(autotilt, "fetch_ground", lambda lon, lat, heading, done, s=source: done(z, s, None)), \
                    mock.patch.object(autotilt.host, "fetch", FakeNetwork().fetch), mock.patch.object(autotilt, "HAS_NUMPY", True):
                checker.check(ITEM, cal)
            self.assertIsNone(cal.auto["pic"]["relief"])
        old = calibration.Calibration()  # entrée d'une version précédente : pas de diagnostic
        old.load({"format": calibration.Calibration.FORMAT, "auto": {"p": {"heading": 0, "lidar": [1, 2], "lidar_source": "LiDAR HD"}}})
        self.assertIsNone(old.auto["p"]["relief"])

    def test_nothing_to_do(self):
        cal = calibration.Calibration()
        network = FakeNetwork()
        flat = dict(ITEM, properties={"view:azimuth": 30, "pers:interior_orientation": {"field_of_view": 70}})
        self.check(flat, cal, network)  # photo classique
        no_heading = dict(ITEM, properties={"pers:interior_orientation": {"field_of_view": 360}})
        self.check(no_heading, cal, network)
        cal.set_auto("pic", {"sequence": "seq", "heading": 30.0, "verticals": None, "lidar": None})
        self.check(ITEM, cal, network)  # déjà analysée
        self.assertEqual(network.calls, [])

    def test_deck_points_dropped(self):
        """Photo non marquée au bord d'un pont (remblai, culée à 1 m devant) : les points du LiDAR sous le tablier, plus bas de 3 m,
        sont écartés, la pente du remblai est lue sur les autres ; sans les tronçons, elle serait faussée. Photo marquée : rien lu."""
        roads = autotilt.roads
        h = math.radians(30.0)
        deck = {"type": "Feature", "properties": {"cpx_numero": "D1", "position_par_rapport_au_sol": "1"},
                "geometry": {"type": "LineString", "coordinates": [list(point(t * math.sin(h), t * math.cos(h))) for t in (2.0, 40.0)]}}
        provider = roads.RoadAxisProvider()
        provider._sections[roads._cell(LON0, LAT0)] = roads.parse_sections({"features": [deck]})

        class Network(FakeNetwork):
            def fetch_json(self, url, callback, **kwargs):
                self.calls.append("lidar")
                callback({"elevations": [{"z": 100 + a * 0.2 / 3 - (3.0 if a > 2.0 else 0.0)} for a, _ in calibration.LIDAR_GRID]}, None)

        def lidar(with_roads):
            cal, checker = calibration.Calibration(), autotilt.TiltChecker()
            checker.roads = provider if with_roads else None
            checker.run = lambda function, args, done: done(None)
            with mock.patch.object(autotilt.host, "fetch_json", Network().fetch_json), \
                    mock.patch.object(autotilt.host, "fetch", FakeNetwork().fetch), mock.patch.object(autotilt, "HAS_NUMPY", True):
                checker.check(ITEM, cal, lambda: None)
            return cal.auto["pic"]["lidar"]
        self.assertAlmostEqual(lidar(True)[0], math.degrees(math.atan(0.2 / 3.0)), places=9)
        self.assertGreater(abs(lidar(False)[0] - math.degrees(math.atan(0.2 / 3.0))), 5.0)  # sans l'exclusion : marche de 3 m prise pour une pente

    def test_deck_waits_for_sections(self):
        """Tronçons BD TOPO encore en lecture à l'arrivée du LiDAR : calcul repris à leur arrivée, pas de valeur sans l'exclusion."""
        roads = autotilt.roads
        provider, cal, checker = roads.RoadAxisProvider(), calibration.Calibration(), autotilt.TiltChecker()
        checker.roads, checker.run = provider, lambda function, args, done: done(None)
        sent, network = [], FakeNetwork()
        fetch_json = lambda url, cb, **kw: sent.append(cb) if url.startswith(roads.WFS_URL) else network.fetch_json(url, cb, **kw)
        with mock.patch.object(autotilt.host, "fetch_json", fetch_json), \
                mock.patch.object(autotilt.host, "fetch", network.fetch), mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(ITEM, cal, lambda: None)
            self.assertNotIn("pic", cal.auto)
            sent[0]({"features": []}, None)
        self.assertIn("pic", cal.auto)

    def test_lidar_down_not_kept(self):
        cal = calibration.Calibration()
        self.check(ITEM, cal, FakeNetwork(lidar_down=True), None)
        self.assertNotIn("pic", cal.auto)  # à refaire : le service peut revenir
        self.check(ITEM, cal, FakeNetwork(), None)
        self.assertIsNone(cal.auto["pic"]["verticals"])  # pas de verticales : gardé quand même

    def test_left_photo_abandoned(self):
        """Photo quittée avant la fin : téléchargement interrompu, rien d'enregistré ni calculé ;
        reprise si on y revient."""
        cal, checker, pending, runs, aborted = calibration.Calibration(), autotilt.TiltChecker(), {}, [], []

        class Reply:
            def __init__(self, cb):
                self.cb = cb

            def abort(self):
                aborted.append(1)
                self.cb(None, "Operation canceled")

        def fetch(url, cb, **kw):
            pending["image"] = Reply(cb)
            return pending["image"]

        checker.run = lambda function, args, cb: runs.append(args) or cb(None)
        other = dict(ITEM, id="autre")
        with mock.patch.object(autotilt.host, "fetch_json", lambda url, cb, **kw: pending.__setitem__("lidar", cb)), \
                mock.patch.object(autotilt.host, "fetch", fetch), mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(ITEM, cal)
            first_lidar = pending["lidar"]
            checker.check(other, cal)  # on passe à une autre photo
            self.assertEqual(aborted, [1])
            self.assertFalse(checker.pending("pic"))
            first_lidar({"elevations": [100.0] * len(calibration.LIDAR_GRID)}, None)  # réponse tardive
            self.assertNotIn("pic", cal.auto)
            self.assertEqual(runs, [])
            checker.check(ITEM, cal)  # retour sur la photo : analysée à nouveau
            self.assertTrue(checker.pending("pic"))

    def test_left_photo_compute_abandoned(self):
        """Photo quittée pendant le calcul des verticales en arrière-plan : calcul abandonné (abort : retiré de la
        file du worker s'il n'y est pas encore parti), rien d'enregistré."""
        cal, checker, images, computing, aborted = calibration.Calibration(), autotilt.TiltChecker(), [], [], []

        class Task:
            def abort(self):
                aborted.append(1)

        checker.run = lambda function, args, cb: computing.append(cb) or Task()
        with mock.patch.object(autotilt.host, "fetch_json", lambda url, cb, **kw: None), \
                mock.patch.object(autotilt.host, "fetch", lambda url, cb, **kw: images.append(cb)), \
                mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(ITEM, cal)
            images[0](b"jpeg", None)  # photo HD arrivée : calcul lancé
            self.assertEqual(len(computing), 1)
            checker.check(dict(ITEM, id="autre"), cal)  # on passe à une autre photo
            self.assertEqual(aborted, [1])
            self.assertNotIn("pic", cal.auto)

    def test_requests_shared(self):
        cal, checker, pending, done = calibration.Calibration(), autotilt.TiltChecker(), [], []
        checker.run = lambda function, args, cb: cb(None)
        with mock.patch.object(autotilt.host, "fetch_json", lambda url, cb, **kw: pending.append(cb)), \
                mock.patch.object(autotilt.host, "fetch", lambda url, cb, **kw: pending.append(cb)), \
                mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(ITEM, cal, lambda: done.append("a"))
            self.assertTrue(checker.pending("pic"))
            checker.check(ITEM, cal, lambda: done.append("b"))
        self.assertEqual(len(pending), 2)  # LiDAR et photo, demandés une fois
        pending[0]({"elevations": [100.0] * len(calibration.LIDAR_GRID)}, None)
        self.assertEqual(done, [])
        pending[1](b"jpeg", None)
        self.assertEqual(done, ["a", "b"])
        self.assertFalse(checker.pending("pic"))

    def test_stale_lidar_ignored_and_reentry_isolated(self):
        """got_lidar d'une photo quittée ne lance ni BD TOPO ni relief ; revenir sur la photo avant son retour ne mélange pas les jetons."""
        cal, checker = calibration.Calibration(), autotilt.TiltChecker()
        roads_calls, relief_calls, lidar_cbs, img_cbs = [], [], [], []
        checker.roads = mock.Mock()
        checker.roads.sections.side_effect = lambda lon, lat: roads_calls.append((lon, lat)) or []
        checker.relief = lambda lon, lat, heading, done: relief_calls.append(done)
        checker.run = lambda fn, args, cb: cb(None)
        other = dict(ITEM, id="autre")
        z = [100 + a * 0.2 / 3 for a, _ in calibration.LIDAR_GRID]

        with mock.patch.object(autotilt, "fetch_ground", lambda lon, lat, heading, cb: lidar_cbs.append(cb)), \
                mock.patch.object(autotilt.host, "fetch", lambda url, cb, **kw: img_cbs.append(cb)), \
                mock.patch.object(autotilt, "HAS_NUMPY", True):
            checker.check(ITEM, cal)
            old_lidar = lidar_cbs[0]
            checker.check(other, cal)  # on quitte "pic" avant l'arrivée du LiDAR
            old_lidar(z, "LiDAR HD", None)
            self.assertEqual(roads_calls, [])
            self.assertEqual(relief_calls, [])
            checker.check(ITEM, cal)  # retour rapide sur "pic" (nouveau jeton)
            old_lidar(z, "LiDAR HD", None)  # l'ancien retour est ignoré malgré self.current == "pic"
            self.assertEqual(roads_calls, [])
            self.assertEqual(relief_calls, [])
            lidar_cbs[-1](z, "LiDAR HD", None)  # le nouveau retour est traité normalement
            self.assertEqual(len(roads_calls), 1)
            self.assertEqual(len(relief_calls), 1)
            relief_calls[0]([100.0] * len(autotilt.relief.zone_offsets(30.0)))
            img_cbs[-1](None, None)
        self.assertIn("pic", cal.auto)

    def test_clusters_doublons_azimut(self):
        """Les doublons d'azimut ne doivent pas provoquer de fausse coupe circulaire ni doubler une arête."""
        self.assertEqual(len(autotilt._clusters([0.0, 0.0, 1.0])), 1)
        self.assertEqual(len(autotilt._clusters([45.0, 45.0])), 1)
        self.assertEqual(len(autotilt._clusters([359.5, 0.0, 0.0, 0.5])), 1)
        c = autotilt._clusters([10.0, 10.0, 200.0])
        self.assertEqual(len(c), 2)
        self.assertAlmostEqual(autotilt._gap(c), 190.0)
        self.assertEqual(len(autotilt._clusters([-1e-17, 0.0, 200.0])), 2)

    def test_fit_garde_keep_synchronise_huitieme_iteration(self):
        """IRLS non convergé à la 8e itération : keep reste synchronisé avec (a11, a12, a22, up, sigma)."""
        def res_of(d):
            n = calibration._cross(calibration.vector(0.0, 5.0), calibration.vector(d, 25.0))
            return abs(n[2]) / math.sqrt(calibration._dot(n, n))

        def d_for_res(target):
            lo, hi = 0.0, 20.0
            for _ in range(60):
                mid = 0.5 * (lo + hi)
                if res_of(mid) < target:
                    lo = mid
                else:
                    hi = mid
            return 0.5 * (lo + hi)

        cur = []
        for i in range(24):
            az = (i % 2) * 90.0 + i * 3.7
            d = 0.02 + 0.02 * i
            cur.append(((az, 5.0), (az + d, 25.0)))
            cur.append(((az + 180.0, 5.0), (az + 180.0 + d, 25.0)))
        batch4 = lambda d, off: [((q * 90.0 + off, 5.0), (q * 90.0 + off + d, 25.0)) for q in range(4)]
        test, cuts = list(cur), []
        for _ in range(9):
            rs = sorted(res_of(abs(t[0] - b[0])) for b, t in test)
            cuts.append(3.0 * max(1.4826 * rs[len(rs) // 2], autotilt.FLOOR))
            test.extend(batch4(10.0, 0.0))
        pairs = list(cur)
        for s in range(1, 9):
            r_target = 0.5 * (cuts[s] + cuts[s + 1]) if s < 8 else cuts[8] * 1.15
            pairs.extend(batch4(d_for_res(r_target), 15.0 + s * 7.0))
        got = autotilt.fit(pairs, 0.0, max_sigma=5.0)
        self.assertIsNotNone(got)
        self.assertEqual(got["count"], 52)
        self.assertEqual(got["edges"], len(autotilt._clusters([b[0] for b, _ in pairs[:52]])))


if __name__ == "__main__":
    unittest.main()
