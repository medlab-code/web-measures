# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Services du navigateur pour le cœur de calcul (voir core/host.py), dans Pyodide.

- Réseau : fetch du navigateur (pyodide.http.pyfetch), en tâche asyncio ; le rappel est
  appelé à l'arrivée de la réponse, comme avec QgsNetworkAccessManager dans le plugin.
- Altitude NGF : grille RAF20 de l'IGN (voir geoid.py), chargée par load_geoid.
- Calculs lourds (inclinaison automatique, capture HD) : dans un second Pyodide, en
  arrière-plan (Web Worker, voir src/calcul.js), qui décode aussi les photos (Pillow).
"""

import asyncio
import json
import traceback

import geoid
from core import host
from pyodide.ffi import to_js
from pyodide.http import pyfetch

API_URL = "https://api.panoramax.xyz/api"
TIMEOUT_MS = 30000  # délai par défaut d'une requête sans délai propre (images : le double), pas d'attente sans fin
# La cadence et les reprises sur le service d'altimétrie IGN (et le cache géographie) sont gérées
# une seule fois côté page par window.fetch (src/app.js : altiFetch, patientFetch).

_local_run = host.run_task  # calcul sur place, sans arrière-plan (valeur par défaut du cœur)
_geoid = None  # grille RAF20, une fois chargée
_remote = None  # fonction JS (module, fonction, arguments) -> promesse du résultat (texte JSON)


class Reply:
    """Requête en cours : abort() l'abandonne sans appeler son rappel."""

    def __init__(self, task):
        self.task = task

    def abort(self):
        self.task.cancel()


async def _fetch(url, timeout_ms):
    request = pyfetch(url)
    return await (asyncio.wait_for(request, timeout_ms / 1000.0) if timeout_ms else request)


async def _get(url, callback, as_json, timeout_ms):
    timeout_ms = timeout_ms or (TIMEOUT_MS if as_json else 2 * TIMEOUT_MS)
    try:
        response = await _fetch(url, timeout_ms)
        if not response.ok:
            result = (None, f"HTTP {response.status}")
        elif as_json:
            result = (await response.json(), None)
        else:
            result = (await response.bytes(), None)
    except asyncio.CancelledError:
        return  # abandonnée (voir Reply.abort)
    except TimeoutError:
        result = (None, f"pas de réponse en {timeout_ms / 1000.0:.0f} s")
    except Exception as exc:  # noqa: BLE001 — réseau, CORS, JSON illisible
        result = (None, str(exc) or exc.__class__.__name__)
    try:
        callback(*result)
    except Exception:  # noqa: BLE001 — erreur du rappel : signalée dans la console, pas avalée
        traceback.print_exc()  # erreur du rappel : signalée dans la console, pas avalée


def fetch(url, callback, prefer_cache=False, timeout_ms=None):
    return Reply(asyncio.ensure_future(_get(url, callback, False, timeout_ms)))


def fetch_json(url, callback, prefer_cache=False, timeout_ms=None):
    return Reply(asyncio.ensure_future(_get(url, callback, True, timeout_ms)))


def ngf_altitude(lon, lat, ellipsoidal):
    return geoid.ngf_altitude(_geoid, lon, lat, ellipsoidal)


async def _run(function, args, done):
    try:
        args = [to_js(a) if isinstance(a, (bytes, bytearray)) else a for a in args]
        sent = _remote(function.__module__, function.__name__, to_js(args))
        try:
            text = await sent
        except asyncio.CancelledError:  # abandonnée (Reply.abort) : retirée de la file du worker si elle n'y est pas encore partie
            sent.cancel()
            raise
        result = json.loads(text) if text else None
    except Exception:  # noqa: BLE001 — tâche worker échouée : repli sur None
        traceback.print_exc()
        result = None
    done(result)


def run_task(function, args, done):
    """function(*args) en arrière-plan : src/calcul.js aiguille (module, nom) vers le cœur Rust compilé en WebAssembly,
    dans un Web Worker (src/worker-calcul.js ; web_tilt.estimate et core.autotilt.estimate seulement ; arguments
    et résultat simples : nombres, textes, octets, listes, dicts), puis done(résultat ou None).
    Rend un Reply : abort() l'abandonne sans appeler done."""
    if _remote is None:
        return _local_run(function, args, done)
    return Reply(asyncio.ensure_future(_run(function, args, done)))


async def load_geoid(url=geoid.URL, data=None):
    """Charge la grille du géoïde (altitude NGF, fichier du site) ; sans elle, pas d'altitude GPS de la caméra."""
    global _geoid
    try:
        if data is not None:
            if hasattr(data, "to_py"):
                data = data.to_py()
            _geoid = geoid.Grid(bytes(data))
        else:
            response = await pyfetch(url)
            if response.ok:
                _geoid = geoid.Grid(await response.bytes())
    except Exception:  # noqa: BLE001 — chargement géoïde échoué : géré par le retour booléen
        traceback.print_exc()
    return _geoid is not None


def install(remote=None, api_url=API_URL):
    """remote : exécution en arrière-plan (voir run_task), ou None (pas d'arrière-plan)."""
    global _remote
    _remote = remote
    host.install(fetch=fetch, fetch_json=fetch_json, ngf_altitude=ngf_altitude, run_task=run_task,
                 api_url=api_url)
