# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Inclinaison automatique avec la raison d'un échec (ticket #29), sans toucher au cœur.

autotilt.estimate ne dit pas pourquoi il échoue : estimate refait son calcul et, s'il échoue,
le refait sans les seuils de autotilt.fit (nombre de segments, incertitude, inclinaison
maximale) pour savoir lequel a refusé. Référence Python : en ligne, ce calcul est fait par le cœur Rust
(rust/mesures-core, WebAssembly) dans un Web Worker (web_host.run_task, src/worker-calcul.js) ; ce fichier sert
aux essais et aux outils (tools/cas-autotilt.py).
"""

import math

from core import autotilt, calibration, host

FEW_EDGES = "pas assez d'arêtes verticales dans la photo"  # raison la plus courante (campagne)
# Vue du dessus : verticales refusées pour les mesures (incertitude au-delà de autotilt.MAX_SIGMA) mais gardées jusqu'à
# LOOSE_SIGMA (degrés), mieux que la pente de la route (±1°, sans le véhicule penché en virage). Giratoire b47b4351
# (08/11/2026) : 73 segments à ±0,42°, roulis de 3,0° contre 0,95° par la route ; largeur 8,06 m pour 8,0 m mesurés
# sur le terrain (9,08 m par la route).
LOOSE_SIGMA = 0.5


def estimate(data, azimuth):
    """Comme autotilt.estimate, mais un échec rend {"reason": texte court} au lieu de None, avec
    "loose" ({up, sigma}) si les verticales passent à LOOSE_SIGMA près (vue du dessus seulement)."""
    band = host.decode_band(data, autotilt.WIDTH, autotilt.ELEV_MIN, autotilt.ELEV_MAX)
    if band is None:
        return {"reason": "photo HD illisible"}
    pairs = autotilt.segments(*band, azimuth)
    loose = autotilt.fit(pairs, azimuth, min_segments=3, max_sigma=math.inf, max_tilt=90.0)
    if loose is None:
        return {"reason": FEW_EDGES}
    # Dans l'ordre des refus de autotilt.fit ; arêtes trop peu nombreuses ou trop imprécises : même
    # texte pour l'utilisateur
    if loose["count"] >= autotilt.MIN_SEGMENTS and loose["sigma"] <= autotilt.MAX_SIGMA:
        if loose["tilt"] <= calibration.MAX_TILT:
            return loose
        return {"reason": "inclinaison trouvée trop forte"}
    if loose["count"] >= autotilt.MIN_SEGMENTS and loose["sigma"] <= LOOSE_SIGMA and loose["tilt"] <= calibration.MAX_TILT:
        return {"reason": FEW_EDGES, "loose": {"up": list(loose["up"]), "sigma": loose["sigma"], "count": loose["count"],
                                                     **{k: loose.get(k) for k in autotilt.QUALITY}}}
    return {"reason": FEW_EDGES}

