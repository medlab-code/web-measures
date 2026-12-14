# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Inclinaison d'une photo 360° calculée d'après ses verticales, sans clic.

Une caméra montée sur un véhicule penche avec lui (pente de la route, dévers, virages) : 1 à
3° sur les photos imajbox, autant d'erreur de visée. Sur une photo équirectangulaire
de niveau, les arêtes verticales du monde (angles de façades, poteaux, encadrements) restent
verticales dans l'image ; la caméra penchée, elles s'inclinent selon une loi connue.

1. Bandes de BAND_DEG d'élévation, au-dessus de l'horizon (le sol, les véhicules et la
   voiture de prise de vue sont en dessous) : pour chaque pente possible, somme du gradient
   horizontal le long de droites de cette pente (transformée de Radon locale). Une arête
   rectiligne y fait un pic net : sa position et sa pente donnent un segment.
2. Chaque segment impose, comme le ferait un objet vertical,
   que la vraie verticale soit dans le plan qui contient la caméra et le segment. Moindres
   carrés sur des centaines de segments, rejet itératif des segments qui ne sont pas vraiment
   verticaux (arbres, toits, objets penchés).

Validé à Pouilly-en-Auxois (photos imajbox) : une inclinaison imposée de 1° est retrouvée à
0,05° près ; il faut des bâtiments ou des poteaux tout autour (en campagne : pas assez de
verticales, voir terrain_tilt pour l'estimation par le LiDAR HD).

Calculs numpy seuls (sans OpenCV) ; la photo est décodée réduite et rognée à la
bande utile (host.decode_band), en arrière-plan (host.run_task : en ligne, port Rust en WebAssembly).
"""

import importlib.util
import math

from . import calibration, host, metadata, precision, relief, roads

HAS_NUMPY = importlib.util.find_spec("numpy") is not None  # calcul des verticales

ELEV_MIN, ELEV_MAX = 3.0, 45.0  # bande analysée (degrés au-dessus de l'horizon)
BAND_DEG = 2.5  # hauteur d'une bande d'analyse (degrés) : arêtes courtes ou coupées comprises
# Pente maximale retenue (pixels par pixel, ~6,8°) : une verticale vue à 45° au-dessus de
# l'horizon penche de deux fois l'inclinaison de la caméra (jusqu'à 3° sur l'imajbox)
MAX_SLOPE = 0.12
SLOPE_RANGE = 0.13  # pentes calculées, de part et d'autre
SLOPES = 131
WIDTH = 6144  # largeur de travail (photo HD imajbox : 12 288, décodée au demi)
MIN_SEGMENTS = 40
MAX_SIGMA = 0.25  # incertitude maximale acceptée (degrés)
EDGE_BIN = 0.3  # degrés de cap : segments d'une même arête (incertitude)
FLOOR = math.radians(0.05)  # dispersion minimale des segments retenus (radians)
# Seuils de l'indicateur « fragile » (voir fit) : provisoires, à caler sur des photos de référence.
EDGE_MERGE = 1.5  # degrés : pieds dans une même grappe de cette largeur : une même arête (inclinée de 1 à 2°, le pied glisse d'environ tilt·tan(élévation) d'une bande à l'autre)
FRAGILE_GAP = 150.0  # plus grand secteur d'azimut sans arête (degrés) : au-delà, arêtes d'un seul côté
FRAGILE_EDGES = 8  # arêtes distinctes : en dessous, trop peu
FRAGILE_SIGMA = 0.15  # incertitude par axe (degrés), tangage ou roulis


def segments(band, row0, height, width, azimuth):
    """Segments quasi verticaux de la bande : liste de ((cap, élév.) bas, (cap, élév.) haut),
    directions brutes (cap de la photo `azimuth` ajouté, comme les clics)."""
    import numpy as np

    deg = 180.0 / height
    rows = max(8, round(BAND_DEG / deg))
    gx = np.zeros_like(band)
    gx[:, 1:-1] = band[:, 2:] - band[:, :-2]
    slopes = np.linspace(-SLOPE_RANGE, SLOPE_RANGE, SLOPES)
    offs = np.arange(rows) - (rows - 1) / 2.0
    # Somme le long de x + b·(r − milieu), interpolée entre deux colonnes : pour chaque pente,
    # la ligne r est lue décalée de base[r] (poids 1 − frac[r]) et de base[r] + 1 (frac[r]).
    # Les décalages entiers possibles sont peu nombreux : chaque fenêtre est décalée une fois
    # pour chacun, puis chaque pente lit d'un coup ses lignes dans ces copies et en fait la
    # somme pondérée (einsum). Mêmes calculs qu'une ligne après l'autre, en 2 appels à numpy
    # par pente au lieu de 4 par ligne : environ 3 fois plus rapide en Python natif, et bien
    # plus dans le navigateur (Pyodide, où chaque appel coûte cher et où le produit matriciel
    # n'est pas optimisé).
    plan = []
    for b in slopes:
        shift = b * offs
        base = np.floor(shift).astype(int)
        frac = (shift - base).astype(np.float32)
        plan.append((np.stack([base, base + 1]), np.stack([1 - frac, frac])))
    low = min(int(p[0].min()) for p in plan)
    high = max(int(p[0].max()) for p in plan)
    lines = np.arange(rows)
    out = []

    def direction(px, py):
        return ((px + 0.5) / width * 360.0 - 180.0 + azimuth) % 360, 90.0 - (py + 0.5) * deg

    for top in range(0, band.shape[0] - rows + 1, rows // 2):
        win = gx[top:top + rows]
        shifted = np.stack([np.roll(win, -d, axis=1) for d in range(low, high + 1)])  # (décalage, ligne, x)
        acc = np.empty((SLOPES, width), np.float32)
        for k, (shifts, weights) in enumerate(plan):
            acc[k] = np.einsum("kr,krx->x", weights, shifted[shifts - low, lines])
        acc = np.abs(acc)
        best = acc.argmax(axis=0)
        peak = acc[best, np.arange(width)]
        thr = max(5.0 * rows, 4.0 * float(np.median(peak)))
        local = peak >= np.maximum.reduce([np.roll(peak, d) for d in range(-4, 5)])
        yc = row0 + top + (rows - 1) / 2.0
        half = rows / 2.0
        xs = np.nonzero(local & (peak > thr))[0]
        xs = xs[np.abs(slopes[best[xs]]) <= MAX_SLOPE]  # pente dans la plage cherchée
        if not len(xs):
            continue
        for xc, b, ok in zip(*_refine(win, xs, slopes[best[xs]], offs)):
            if ok:
                out.append((direction(xc + b * half, yc + half), direction(xc - b * half, yc - half)))
    return out


def _refine(win, xs, slopes, offs, reach=5):
    """Position et pente précises des arêtes détectées aux colonnes `xs` avec les pentes
    approchées `slopes` : centre du gradient sur chaque ligne (autour de la droite approchée),
    puis droite des moindres carrés. Toutes les arêtes de la fenêtre à la fois (un appel à numpy
    par étape pour toutes, et non par arête : plusieurs fois plus rapide, surtout dans Pyodide).
    Rend (x au milieu de la bande, pente, ok) en tableaux ; ok faux si l'arête n'est pas
    rectiligne ou pas continue sur toute la bande."""
    import numpy as np

    width = win.shape[1]
    a, b = xs.astype(float), slopes.astype(float)
    ok = np.ones(len(xs), bool)
    span = np.arange(-reach, reach + 1)
    lines = np.arange(win.shape[0])[None, :, None]
    for _ in range(3):  # recentrée sur la droite trouvée : moins d'effet de la grille des pixels
        pred = a[:, None] + b[:, None] * offs  # (arête, ligne)
        cols = np.round(pred).astype(int)[:, :, None] + span  # (arête, ligne, colonne voisine)
        g = win[lines, cols % width]
        sign = np.where(g.sum(axis=(1, 2)) >= 0, 1.0, -1.0).astype(win.dtype)
        wts = np.clip(sign[:, None, None] * g, 0, None)
        total = wts.sum(axis=2)
        strong = np.where(total.any(axis=1)[:, None], total > 0.3 * np.median(total, axis=1)[:, None], total > 0)
        ok &= strong.mean(axis=1) >= 0.8  # sinon arête interrompue
        centre = (wts * cols).sum(axis=2) / np.where(strong, total, 1)
        # Droite des moindres carrés sur les lignes nettes (m), écrite directement
        m = strong.astype(float)
        count = np.maximum(m.sum(axis=1), 1)
        om, cm = (m * offs).sum(axis=1) / count, (m * centre).sum(axis=1) / count
        do = (offs - om[:, None]) * m
        den = (do * do).sum(axis=1)
        b = np.where(ok, (do * (centre - cm[:, None])).sum(axis=1) / np.where(den > 0, den, 1), b)
        a = np.where(ok, cm - b * om, a)
    res = centre - (a[:, None] + b[:, None] * offs)
    mean = (m * res).sum(axis=1) / count
    ok &= np.sqrt((m * (res - mean[:, None]) ** 2).sum(axis=1) / count) <= 0.4  # sinon pas rectiligne
    return a, b, ok


QUALITY = ("edges", "gap", "sigma_pitch", "sigma_roll", "fragile", "fragile_reason")  # indicateurs de qualité de fit, gardés avec les verticales


def _clusters(yaws):
    """Positions (degrés, médiane) des arêtes distinctes : azimuts de pied triés sur le cercle, regroupés en grappes de largeur au plus
    EDGE_MERGE (une nouvelle s'ouvre dès qu'un azimut est à plus de EDGE_MERGE du premier de la grappe : pas de chaînage,
    une façade dense compte plusieurs arêtes). Rend une liste triée."""
    az = sorted(m if (m := a % 360) < 360 else 0.0 for a in yaws)
    n = len(az)
    if not n:
        return []
    cut = max(range(n), key=lambda i: az[i + 1] - az[i] if i + 1 < n else az[0] + 360 - az[i])  # coupe au plus grand vide
    az = az[cut + 1:] + [a + 360 for a in az[:cut + 1]]
    groups = [[az[0]]]
    for a in az[1:]:
        if a - groups[-1][0] <= EDGE_MERGE:
            groups[-1].append(a)
        else:
            groups.append([a])
    return [float(g[len(g) // 2]) for g in groups]


def _gap(positions):
    """Plus grand secteur d'azimut (degrés) sans arête, sur le cercle ; 360 pour une seule arête."""
    if len(positions) < 2:
        return 360.0
    return max(b - a for a, b in zip(positions, positions[1:] + [positions[0] + 360]))


def fit(pairs, heading=None, min_segments=None, max_sigma=None, max_tilt=None):
    """Verticale vraie d'après des segments, avec rejet
    itératif des segments qui s'en écartent. Retourne un dict (up, tilt, toward, residual, partial, count,
    voir calibration.tilt_entry) complété de sigma (incertitude, degrés), segments (retenus), auto=True, ou None si les
    segments sont trop peu nombreux ou mal répartis.

    Indicateurs de qualité, sans effet sur l'estimation ni sur les refus : edges (arêtes
    distinctes, regroupées à EDGE_MERGE près : distinct du compte à EDGE_BIN de sigma), gap (plus grand secteur d'azimut sans arête, degrés), sigma_pitch et
    sigma_roll (incertitude par axe, degrés, si le cap `heading` de la photo est donné : la
    covariance sigma²·A⁻¹ de (up_x/up_z, up_y/up_z) projetée sur les axes de
    calibration.tilt_components, avant (sin h, cos h) et droite (cos h, −sin h) ; des arêtes
    seulement devant et derrière contraignent le roulis, pas le tangage), fragile et
    fragile_reason (voir les seuils FRAGILE_*)."""
    normals, yaws = [], []
    for bottom, top in pairs:
        n = calibration._cross(calibration.vector(*bottom), calibration.vector(*top))
        norm = math.sqrt(calibration._dot(n, n))
        if norm > 0:
            normals.append((n[0] / norm, n[1] / norm, n[2] / norm))
            yaws.append(bottom[0])
    keep = list(range(len(normals)))
    up = (0.0, 0.0, 1.0)
    for it in range(8):
        if len(keep) < 3:
            return None
        a11 = a12 = a22 = r1 = r2 = 0.0
        for i in keep:
            nx, ny, nz = normals[i]
            a11 += nx * nx
            a12 += nx * ny
            a22 += ny * ny
            r1 -= nx * nz
            r2 -= ny * nz
        det = a11 * a22 - a12 * a12
        if det <= 0:
            return None
        a, b = (a22 * r1 - a12 * r2) / det, (a11 * r2 - a12 * r1) / det
        up = calibration._unit((a, b, 1.0))
        res = [calibration._dot(normals[i], up) for i in range(len(normals))]
        kept = sorted(abs(res[i]) for i in keep)
        sigma = max(1.4826 * kept[len(kept) // 2], FLOOR)
        new = [i for i in range(len(normals)) if abs(res[i]) < 3 * sigma]
        if new == keep or it == 7:
            break
        keep = new
    min_seg = MIN_SEGMENTS if min_segments is None else min_segments
    lim_sigma = MAX_SIGMA if max_sigma is None else max_sigma
    lim_tilt = calibration.MAX_TILT if max_tilt is None else max_tilt
    if len(keep) < min_seg:
        return None
    # Incertitude : écart-type des segments sur l'information apportée, dans la direction la
    # moins contrainte (segments mal répartis autour de la photo : une composante mal connue)
    # Une arête donne un segment par bande qu'elle traverse : leurs erreurs ne sont pas
    # indépendantes, on compte les arêtes distinctes (cap à EDGE_BIN° près).
    lam = (a11 + a22) / 2 - math.sqrt(((a11 - a22) / 2) ** 2 + a12 * a12)
    edges = len({round(yaws[i] / EDGE_BIN) for i in keep})
    sigma_deg = math.degrees(sigma / math.sqrt(max(lam, 1e-12))) * math.sqrt(len(keep) / max(edges, 1))
    if sigma_deg > lim_sigma:
        return None
    scale = sigma_deg / max(math.degrees(sigma / math.sqrt(max(lam, 1e-12))), 1e-12)  # √(segments/arêtes)
    sigma_pitch = sigma_roll = None
    if heading is not None:
        det = a11 * a22 - a12 * a12
        inv = (a22 / det, -a12 / det, a11 / det)  # A⁻¹ : (xx, xy, yy)
        h = math.radians(heading)

        def axis(ux, uy):
            return math.degrees(sigma * scale * math.sqrt(max(inv[0] * ux * ux + 2 * inv[1] * ux * uy + inv[2] * uy * uy, 0.0)))

        sigma_pitch, sigma_roll = axis(math.sin(h), math.cos(h)), axis(math.cos(h), -math.sin(h))
    positions = _clusters([yaws[i] for i in keep])
    edge_count = len(positions)
    gap = _gap(positions)
    reason = None
    if gap > FRAGILE_GAP:
        reason = "verticales d'un seul côté"
    elif edge_count < FRAGILE_EDGES:
        reason = "peu d'arêtes distinctes"
    elif sigma_pitch is not None and max(sigma_pitch, sigma_roll) > FRAGILE_SIGMA:
        reason = "incertitude élevée sur le " + ("tangage" if sigma_pitch >= sigma_roll else "roulis")
    tilt = math.degrees(math.acos(min(1.0, up[2])))
    if tilt > lim_tilt:
        return None
    return {"up": up, "tilt": tilt, "toward": math.degrees(math.atan2(up[0], up[1])) % 360,
            "residual": math.degrees(sigma), "partial": False, "count": len(keep), "sigma": sigma_deg,
            "auto": True, "edges": edge_count, "gap": gap, "sigma_pitch": sigma_pitch, "sigma_roll": sigma_roll,
            "fragile": reason is not None, "fragile_reason": reason}


def estimate(data, azimuth):
    """Inclinaison de la photo (octets JPEG, cap du centre de l'image) : dict de fit, ou None.
    Photo décodée par l'hôte (host.decode_band), réduite à WIDTH et rognée à la bande utile."""
    band = host.decode_band(data, WIDTH, ELEV_MIN, ELEV_MAX)
    if band is None:
        return None
    return fit(segments(*band, azimuth), azimuth)


def lidar_url(lon, lat, heading):
    """URL des altitudes LiDAR HD sous le véhicule (voir calibration.lidar_points)."""
    return precision.lidar_url(calibration.lidar_points(lon, lat, heading))


def fetch_ground(lon, lat, heading, done):
    """Altitudes du sol sous le véhicule : LiDAR HD, sinon RGE ALTI (precision.fetch_terrain)."""
    precision.fetch_terrain(calibration.lidar_points(lon, lat, heading), done, timeout_ms=None)


def fetch_relief(lon, lat, heading, done):
    """Altitudes LiDAR HD de la zone utile devant la caméra (relief.zone_points) pour le diagnostic du relief : done(altitudes (None hors
    couverture), ou None si le service est injoignable). Une requête, LiDAR HD seulement (pas de RGE ALTI : trop grossier pour le diagnostic)."""
    def got(data, error):
        done(None if error else precision._ground(data))

    host.fetch_json(precision.lidar_url(relief.zone_points(lon, lat, heading), precision.LIDAR_RESOURCE), got, timeout_ms=15000)


def is_360(item):
    """Photo équirectangulaire (360°) ?"""
    props = item.get("properties", {}) or {}
    try:
        if float((props.get("pers:interior_orientation") or {}).get("field_of_view") or 0) >= 360:
            return True
    except (TypeError, ValueError):
        pass
    return (props.get("exif") or {}).get("Xmp.GPano.ProjectionType") == "equirectangular"




class TiltChecker:
    """Inclinaison automatique des photos : verticales de la photo HD (en arrière-plan) et
    pente et dévers du LiDAR HD sous le véhicule. Le résultat est rangé dans le calage
    (Calibration.set_auto), qui le conserve d'une session à l'autre ; une photo déjà
    analysée ne l'est pas à nouveau. Seule la dernière photo demandée est analysée : celle
    qu'on quitte est abandonnée (téléchargement interrompu, rien d'enregistré), elle sera
    reprise si on y revient."""

    def __init__(self):
        self._pending = {}  # photo -> rappels en attente
        self._replies = {}  # photo -> téléchargement de la photo HD, puis calcul des verticales, en cours (abort())
        self._tokens = {}  # photo -> jeton de l'exécution en cours (évite les collisions au retour)
        self.current = None  # dernière photo demandée
        self.run = None  # calcul en arrière-plan : host.run_task, ou celui-ci (tests)
        self.roads = None  # roads.RoadAxisProvider : les points du LiDAR sous l'emprise d'un pont voisin sont écartés (roads.deck_mask)
        self.relief = None  # lecture du relief devant la caméra (fetch_relief) : l'hôte la branche ; None : pas de diagnostic du relief

    def pending(self, pic):
        return pic in self._pending

    def check(self, item, cal, done=None):
        """Lance l'analyse de la photo (fiche STAC) si elle n'a pas encore d'inclinaison automatique ; done() quand elle est rangée dans `cal` (ou abandonnée)."""
        pic = item.get("id")
        callbacks = [done] if done else []
        if pic != self.current:
            self._abandon_others(pic)
        self.current = pic
        if not pic or pic in cal.auto:
            for cb in callbacks:
                cb()
            return
        if pic in self._pending:
            self._pending[pic] += callbacks
            return
        heading = metadata.precise_heading(item)
        heading = metadata.item_heading(item) if heading is None else heading
        try:
            lon, lat = (float(v) for v in item["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError):
            lon = lat = None
        if heading is None or lon is None or not is_360(item):
            for cb in callbacks:
                cb()
            return
        self._pending[pic] = callbacks
        token = object()
        self._tokens[pic] = token
        state = {}

        def active():
            return self.current == pic and self._tokens.get(pic) is token

        def finish():
            if not active():
                return  # photo quittée ou relancée : abandonnée
            if "lidar" not in state or "verticals" not in state:
                return  # l'autre moitié n'est pas encore arrivée
            if state["lidar_error"] and state["verticals"] is None:
                entry = None  # service injoignable : à refaire plus tard
            else:
                entry = {"sequence": item.get("collection"), "heading": float(heading),
                         "verticals": state["verticals"], "lidar": state["lidar"],
                         "lidar_source": state["lidar_source"], "relief": state.get("relief")}
            self._tokens.pop(pic, None)
            for cb in [None] + self._pending.pop(pic, []):
                if cb is None:
                    if entry is not None:
                        cal.set_auto(pic, entry)
                else:
                    cb()

        def got_lidar(ground, source, error):
            if not active():
                return
            z = [] if error else list(ground or [])
            ok = len(z) == len(calibration.LIDAR_GRID) and None not in z
            sections = self.roads.sections(lon, lat) if ok and self.roads is not None and pic not in cal.bridge_pics else None
            if sections is roads.PENDING:  # tronçons en lecture : le sol sous un pont voisin n'est pas encore connu
                return self.roads.when_ready(lambda: got_lidar(ground, source, error))
            if sections:  # photo non marquée sur un pont (remblai) : points sous l'ouvrage écartés, le reste garde le LiDAR
                mask = roads.deck_mask(sections, lon, lat, heading, calibration.lidar_points(lon, lat, heading))
                z = [None if m else h for m, h in zip(mask, z)]
            slopes = calibration.lidar_slopes(z) if ok else None  # None : trop peu de points gardés, source indisponible

            def settle(diagnosis):
                if not active():
                    return
                state["lidar"] = list(slopes) if slopes else None
                state["lidar_source"] = source if slopes else None  # nom de precision.TERRAINS : seul « LiDAR HD » donne le dévers de la route
                state["lidar_error"] = bool(error)
                state["relief"] = diagnosis
                finish()

            if not slopes or source != precision.TERRAINS[0][0] or self.relief is None:
                return settle(None)

            def got_relief(zr):  # relief devant la caméra (LiDAR HD) : diagnostic gardé avec l'entrée (rang 6 de Calibration.tilt)
                if not active():
                    return
                if zr is None or len(zr) != len(relief.zone_offsets(heading)):
                    return settle(None)
                under = None
                if sections:  # points sous l'emprise d'un pont voisin écartés, comme pour la pente
                    under = roads.deck_mask(sections, lon, lat, heading, relief.zone_points(lon, lat, heading))
                settle(relief.summary(relief.diagnose(heading, zr, under)))

            self.relief(lon, lat, heading, got_relief)

        def got_image(data, error):
            if not active():
                return  # photo quittée ou relancée pendant le téléchargement : pas de calcul
            self._replies.pop(pic, None)
            if error or not data:
                analysed(None)
            else:
                task = (self.run or host.run_task)(estimate, (bytes(data), float(heading)), analysed)
                if task is not None and active():  # calcul en arrière-plan en cours : abandonné avec la photo
                    self._replies[pic] = task

        def analysed(res):
            if not active():
                return
            self._replies.pop(pic, None)
            state["verticals"] = ({"up": list(res["up"]), "count": res["count"], "sigma": res["sigma"],
                                   **{k: res.get(k) for k in QUALITY}}
                                  if res else None)
            finish()

        fetch_ground(lon, lat, heading, got_lidar)
        href = ((item.get("assets") or {}).get("hd") or {}).get("href")
        if href and HAS_NUMPY and active():
            reply = host.fetch(href, got_image, prefer_cache=True)
            if reply is not None and active():
                self._replies[pic] = reply
        elif active():
            analysed(None)

    def _abandon_others(self, keep):
        """Abandonne l'analyse des photos autres que `keep` : téléchargements et calculs encore en file
        d'attente interrompus, rappels oubliés, rien d'enregistré."""
        for pic in [p for p in self._pending if p != keep]:
            self._pending.pop(pic, None)
            self._tokens.pop(pic, None)
            reply = self._replies.pop(pic, None)
            try:
                if reply is not None:
                    reply.abort()
            except (AttributeError, RuntimeError):  # déjà terminé ou détruit
                pass
