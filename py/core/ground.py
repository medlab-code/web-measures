# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Mesures sur une photo par lancer de rayon sur le terrain.

La caméra est à une hauteur connue au-dessus du sol. Un clic donne une
direction (cap, élévation) ; on suit ce rayon jusqu'à ce qu'il passe sous le
terrain, décrit par un profil d'altitudes le long de la visée (MNT ou service
d'altimétrie). Sans profil, le sol est supposé plat et horizontal. On en déduit
la position des points au sol (utilisée par geometry.py pour toutes les mesures)
et la hauteur d'un objet, pied puis sommet (utilisée par le calage de la hauteur
de caméra, avec le même modèle que les mesures). Elle sert aussi à poser le pied d'une
hauteur sur une seule photo (foot, #81) : la visée du pied est prolongée jusqu'au relief
LiDAR lu le long de la visée, avec l'incertitude de profondeur correspondante.

La précision chute vite avec la distance (une erreur d'inclinaison de 0,5°
déplace un point situé à 15 m de plus d'un mètre) : réservé aux objets proches.
Module sans dépendance, testé seul (tests/coeur/).
"""

import math

from .triangulation import LIDAR_ERROR, offset

PITCH_ERROR = 0.5  # erreur d'inclinaison supposée (degrés) pour l'incertitude affichée
MAX_DISTANCE = 60.0  # longueur du profil de terrain et portée maximale d'une mesure
FLAT = "sol plat"
# Distance (m) au-delà de laquelle le pied posé sur une seule photo n'est plus assez sûr en profondeur
# (essai tests/essai-profondeur.html du 10/12/2026 : écart médian 0,36 m à 5-10 m, 0,20 m à 10-12 m,
# rien de mesuré au-delà).
FOOT_MAX_DISTANCE = 12.0


class GroundError(ValueError):
    """Clic inexploitable (message destiné à l'utilisateur)."""


def flat_profile():
    """Profil d'un sol plat et horizontal (altitude relative 0)."""
    return [(0.0, 0.0), (MAX_DISTANCE, 0.0)]


def intersect(profile, camera_height, elevation):
    """Premier point où le rayon passe sous le terrain.

    profile : [(distance horizontale en m, altitude du terrain)], trié, depuis 0
    (sous la caméra). Retourne (distance, altitude du sol). Le terrain est
    linéaire entre deux échantillons : l'intersection y est exacte.
    """
    z_cam = profile[0][1] + camera_height
    slope = math.tan(math.radians(elevation))
    prev_s, prev_f = profile[0][0], camera_height
    for s, z in profile[1:]:
        f = z_cam + s * slope - z  # hauteur du rayon au-dessus du terrain
        if f <= 0:
            s_hit = prev_s + (s - prev_s) * prev_f / (prev_f - f)
            k = (s_hit - prev_s) / (s - prev_s) if s > prev_s else 0.0
            z_prev = z_cam + prev_s * slope - prev_f
            return s_hit, z_prev + k * (z - z_prev)
        prev_s, prev_f = s, f
    raise GroundError(f"Le point visé ne touche pas le sol dans les {MAX_DISTANCE:.0f} m : cliquez sur le sol, "
                      "plus près de la photo.")


def anchored(profile, ground_z):
    """Profil décalé verticalement pour que le sol sous la caméra soit à ground_z.

    Le profil d'un clic est la droite de pente du terrain dans la direction visée : son
    altitude sous la caméra varie d'une direction à l'autre (quelques décimètres). Tous les
    clics d'une même photo doivent partir de la même caméra : sinon chaque point est calculé
    depuis une hauteur différente, ce qui fausse les dénivelés et décale son repère dans la
    visionneuse. ground_z None : profil inchangé."""
    if ground_z is None:
        return profile
    dz = ground_z - profile[0][1]
    return [(s, z + dz) for s, z in profile]


def foot(profile, camera_height, elevation, sigma_elev, sigma_height, ground_z=None,
         sigma_ground=LIDAR_ERROR, max_distance=FOOT_MAX_DISTANCE):
    """Pied d'une hauteur posé sur une seule photo : visée prolongée jusqu'au relief.

    Retourne {"distance": s (m), "z": altitude du sol au pied, "sigma": incertitude de la
    profondeur (m) ou None, "parts": {"elev", "height", "ground"} (m, None si non calculable),
    "far": s > max_distance}. « far » ne refuse rien : la décision revient à l'appelant.
    Visée au-dessus de l'horizon ou sans sol : GroundError (message de intersect).

    L'incertitude vient de trois sources, chacune par variation (demi-écart maximal des
    deux sens) : l'élévation ± sigma_elev (degrés), la hauteur de caméra ± sigma_height, et
    le sol au pied ± sigma_ground (modélisé comme un décalage de la hauteur de caméra du
    même montant : le sol LiDAR sous la caméra est compté dans sigma_height). Le total est
    la somme quadratique. L'erreur de profondeur croît à peu près comme d²/H·σ_e (d distance,
    H hauteur de caméra, σ_e en radians). Une variante qui ne touche plus le sol rend la part
    concernée et sigma à None (« non calculable »), jamais inf. Méthode et essai de viabilité :
    docs/calculs/02-point-hauteur-releve-pont.md, § 3.1.
    """
    prof = anchored(profile or flat_profile(), ground_z)
    s, z = intersect(prof, camera_height, elevation)

    def half_range(dh, de):
        try:
            hi = intersect(prof, camera_height + dh, elevation + de)[0]
            lo = intersect(prof, camera_height - dh, elevation - de)[0]
        except GroundError:
            return None
        return abs(hi - lo) / 2

    parts = {"elev": half_range(0.0, sigma_elev), "height": half_range(sigma_height, 0.0),
             "ground": half_range(sigma_ground, 0.0)}
    values = list(parts.values())
    sigma = None if None in values else math.sqrt(sum(v * v for v in values))
    return {"distance": s, "z": z, "sigma": sigma, "parts": parts, "far": s > max_distance}


def _ground_point(camera_height, click, ground_z=None):
    s, z = intersect(anchored(click.get("profile") or flat_profile(), ground_z), camera_height, click["elev"])
    return s, offset(click["lon"], click["lat"], click["yaw"], s), z


def _spread(fn, clicks):
    """Écart maximal du résultat quand chaque élévation varie de ±PITCH_ERROR."""
    ref = fn(clicks)
    worst = 0.0
    for i in range(len(clicks)):
        for sign in (-1, 1):
            moved = [dict(c) for c in clicks]
            moved[i]["elev"] += sign * PITCH_ERROR
            try:
                worst = max(worst, abs(fn(moved) - ref))
            except GroundError:
                return float("inf")
    return worst


MAX_TOP_OFFSET = 45.0  # écart de cap maximal entre le pied et le sommet d'un objet (degrés)


def measure_height(camera_height, base, top):
    """Hauteur d'un objet : clic au pied (au sol) puis au sommet, sur la même photo.

    Le sommet est pris dans le plan vertical face à la caméra qui passe par le pied :
    pour un objet fin (poteau), c'est à la même distance que le pied ; pour un mur
    face à la caméra, le sommet peut être cliqué un peu de côté. Même modèle que
    measures.py (plan vertical face à la caméra, voir geometry.py).
    """
    if base.get("pic") != top.get("pic"):
        raise GroundError("Le pied et le sommet doivent être cliqués sur la même photo.")
    profile = base.get("profile") or flat_profile()

    def height(clicks):
        b, t = clicks
        s, z_ground = intersect(profile, camera_height, b["elev"])
        offset_angle = (t["yaw"] - b["yaw"] + 540) % 360 - 180
        if abs(offset_angle) > MAX_TOP_OFFSET:
            raise GroundError("Le sommet est trop à côté du pied : cliquez-le au-dessus du pied.")
        reach = s / math.cos(math.radians(offset_angle))  # distance horizontale jusqu'au plan
        z_top = profile[0][1] + camera_height + reach * math.tan(math.radians(t["elev"]))
        return z_top - z_ground

    d, p, _ = _ground_point(camera_height, base)
    h = height([base, top])
    if h <= 0:
        raise GroundError("Le sommet est sous le pied : cliquez d'abord au pied, puis au sommet.")
    return {"points": [p], "ranges": [d], "value": h, "uncertainty": _spread(height, [base, top])}
