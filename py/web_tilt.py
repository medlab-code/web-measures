# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Inclinaison automatique avec la raison d'un échec (ticket #29), sans toucher au cœur.

autotilt.estimate ne dit pas pourquoi il échoue : estimate refait son calcul et, s'il échoue,
le refait sans les seuils de autotilt.fit (nombre de segments, incertitude, inclinaison
maximale) pour savoir lequel a refusé. Calculé dans le Pyodide d'arrière-plan
(web_host.run_task), qui a numpy.
"""

import math

from core import autotilt, calibration, host

FEW_EDGES = "pas assez d'arêtes verticales dans la photo"  # raison la plus courante (campagne)

def estimate(data, azimuth):
    """Comme autotilt.estimate, mais un échec rend {"reason": texte court} au lieu de None. Plus de verticales à seuil élargi
    (retirées le 10/12/2026) : seules les verticales fiables de autotilt servent."""
    band = host.decode_band(data, autotilt.WIDTH, autotilt.ELEV_MIN, autotilt.ELEV_MAX)
    if band is None:
        return {"reason": "photo HD illisible"}
    pairs = autotilt.segments(*band, azimuth)
    loose = autotilt.fit(pairs, azimuth, min_segments=3, max_sigma=math.inf, max_tilt=90.0)  # sans les seuils : sert à nommer le refus
    if loose is None:
        return {"reason": FEW_EDGES}
    # Dans l'ordre des refus de autotilt.fit ; arêtes trop peu nombreuses ou trop imprécises : même
    # texte pour l'utilisateur
    if loose["count"] >= autotilt.MIN_SEGMENTS and loose["sigma"] <= autotilt.MAX_SIGMA:
        if loose["tilt"] <= calibration.MAX_TILT:
            return loose
        return {"reason": "inclinaison trouvée trop forte"}
    return {"reason": FEW_EDGES}
