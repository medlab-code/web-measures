# SPDX-License-Identifier: GPL-2.0-or-later
# © Cédric COCHART
"""Aides communes des essais de calcul (tests/test_calculs_*.py) : faux Pyodide, chemin de py/, hôte sans réseau,
composants de test, photos synthétiques et classe de base Parcours (mesures de bout en bout dans App).
Pas de préfixe test_ : unittest discover ne le prend pas pour un module d'essais."""

import json
import math
import re
import sys
import types
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

for name in ("pyodide", "pyodide.ffi", "pyodide.http"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["pyodide.ffi"].to_js = lambda *a, **k: None
sys.modules["pyodide.http"].pyfetch = None
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "py"))

import web_app
import web_chutes
import web_pose
from core import host, triangulation

HOST = {name: getattr(host, name) for name in host.SERVICES}  # cœur sans hôte : pas de réseau, calcul immédiat

App = web_app.App
Chutes = web_chutes.Chutes
Pose = web_pose.Pose

app = Chutes()  # seulement les constantes de la classe


def _chutes(**host):
    """Composant Chutes muni d'un hôte minimal (self.app) pour les essais hors Session."""
    defaults = {"item": None, "quality": None, "notify": lambda: None, "status": lambda: None,
                "_axis": lambda *a: None, "tool": types.SimpleNamespace(camera_height=2.0)}
    return Chutes(types.SimpleNamespace(**(defaults | host)))


def crossings(z, width=3.0, along=(-10, -5, 0, 5, 10), between=None):
    """Travers d'une plateforme de ±width m tous les 0,5 m, altitude z(x, le long) ; x positif à droite."""
    drawn = []
    for a in along:
        for name, sign in (("gauche", -1), ("droit", 1)):
            offsets = [k * 0.5 for k in range(int(width / 0.5) + 1)]
            drawn.append({"le_long": a, "cote": name, "bord": width, "separateur": between if sign == 1 else None,
                          "points": [[o, z(sign * o, a)] for o in offsets]})
    return drawn


def edges_on(z, width=8.0, twin=None, zone=14, axis_x=None, ends=([], None, []), along=None, quality=None, rtk=()):  # zone depuis le milieu : 10 m au-delà de bords à ±4 m
    """Bords (App._compute_edges) sur un terrain synthétique z(x, y), en m : x vers la droite de la photo, y le long de la
    route (photo en y = 0) ; axe BD TOPO en x = 0, profil depuis l'axe ; axis_x : axe en x = axis_x, profil depuis la
    caméra (séquence RTK), en x = 0 ; twin : autre chaussée [(ligne, largeur)] ; along : coupes retenues (toutes par défaut) ;
    quality : vérification de la séquence (écart RTK − sol : « height ») ; rtk : [(x, y, altitude NGF)] des photos de la séquence.
    Rend self.edges[clé]."""
    lon, lat = 5.0, 47.0
    calc = _chutes(quality=quality)
    calc._terrain = lambda points, done: done(
        [z(*web_app.triangulation._local(p[0], p[1], lon, lat)) for p in points], web_app.triangulation.LIDAR_NAME, None)
    key = ("photo", zone, axis_x is not None) + ((tuple(along),) if along else ())
    ax = axis_x or 0.0
    calc._compute_edges(key, [(ax, -200.0), (ax, 200.0)], 200.0, width, 0.0, lon, lat, twin=twin, ends=ends, rtk=rtk)
    return calc.edges[key]


class Parcours(unittest.TestCase):
    """Mesures de bout en bout dans App, comme les pages d'essai du navigateur (essai-rtk, essai-largeur,
    essai-releve, navigateur) mais sans réseau : deux photos 360° à 6 m l'une de l'autre sur une route nord-sud, sol plat, caméra
    à 1,9 m ; les clics visent des points connus (cap et élévation en radians, repère de la photo)."""

    CAMERA = 1.9
    NORTH: ClassVar[dict] = {"p1": 0.0, "p2": 6.0}
    A, B = (5.0, 3.0, 0.0), (5.0, 7.0, 0.0)  # au sol, à 5 m à l'est (est, nord, z en m)

    def setUp(self):
        self.app = App(lambda *args: None)
        host.install(**HOST)  # App installe le réseau du navigateur : retiré
        # Sommet posé par un clic (chemin gardé pour les tests de calcul) : le curseur le remplace dans l'application
        self.no_cursor = mock.patch.object(App, "_cursor_ready", return_value=False)
        self.no_cursor.start()
        self.addCleanup(self.no_cursor.stop)

    def tearDown(self):
        host.install(**HOST)

    def show(self, pic, date="2026-01-01T00:00:00Z", producer=None):
        lon, lat = triangulation._geographic(0.0, self.NORTH[pic], 5.0415, 47.3220)
        self.app.set_picture(json.dumps({
            "id": pic, "collection": "s1", "type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "providers": [{"id": producer}] if producer else [],
            "properties": {"view:azimuth": 0, "datetime": date,
                           "pers:interior_orientation": {"field_of_view": 360}}, "links": []}))
        self.app.set_active(True)

    def aim(self, pic, t, pitch=None):
        """Clic depuis la photo pic vers t (est, nord, z), ou à l'élévation pitch."""
        dx, dy = t[0], t[1] - self.NORTH[pic]
        return self.app.click(math.atan2(dx, dy), math.atan2(t[2] - self.CAMERA, math.hypot(dx, dy)) if pitch is None else pitch)

    def sighted(self, t, pitch=None):
        """Visées de t depuis les deux photos, puis point gardé (bouton « Valider »)."""
        for pic in ("p1", "p2"):
            self.show(pic)
            self.aim(pic, t, pitch)
        return self.app.keep_point()

    def metres(self, text):
        return float(re.search(r"(\d+,\d+) m", text).group(1).replace(",", "."))
