# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Mesures entre deux points 3D : la hauteur.

Toutes reposent sur le même moteur (geometry.py) : chaque clic devient un point 3D
sur une surface, puis la mesure est une grandeur calculée sur ces points.

- "height" : hauteur d'un objet (pied au sol, sommet dans le plan vertical face à
  la caméra, composante verticale).

La longueur parallèle à la route (distance 3D entre deux points au sol) a été retirée le
21/11/2026 (plus aucun mode ne la proposait). La mesure libre 3D (façade, plans, triangulation 3D entre deux photos) a été retirée le
15/10/2026 : elle donnait des résultats trop incohérents.

Un point peut être recalé après coup sur la carte : sa position horizontale vient
alors de la carte, et son altitude du rayon de visée de la photo à cette distance.
La mesure est recalculée ; pour une hauteur, elle ne dépend plus ni du terrain ni
de la hauteur de caméra. Une hauteur peut aussi être calée sur un point triangulé au
pied de l'objet (anchor) : même calcul, avec l'incertitude de la triangulation.
"""

import math

from . import calibration, geometry, ground, triangulation
from .calibration import AIM_ERROR, MAP_ERROR, UNCALIBRATED

DEFAULT_CAMERA_HEIGHT = 1.9  # hauteur de caméra par défaut (m)


MAX_RELATIVE_UNCERTAINTY = 1.5  # incertitude maximale d'une mesure, en fraction de sa valeur : au-delà, refusée. Pas 1 : dans la
# scène d'essai, un objet à 5 m sans calage a déjà une incertitude d'environ 0,8 fois sa valeur, et un seuil à 1 refuserait
# des hauteurs normales ; 1,5 écarte seulement les mesures sans signification.
MAX_TOP_ELEVATION = 80.0  # sommet d'une hauteur : élévation maximale (degrés au-dessus de l'horizon, repère vrai après calage)
UNC_UNKNOWN = "incertitude non calculable"  # texte d'une incertitude None (voir Measure._spread)


def _num(value, digits=1):
    """Nombre à la française (virgule décimale)."""
    return "{:.{}f}".format(value, digits).replace(".", ",")


def pm(uncertainty, digits=2):
    """« ±x,xx m » d'une incertitude, ou « incertitude non calculable » quand elle est None (voir UNC_UNKNOWN)."""
    return UNC_UNKNOWN if uncertainty is None else f"±{_num(uncertainty, digits)} m"


class NullItem:
    """Dessin d'une mesure sur la carte, quand l'hôte n'en fournit pas (voir MeasureTool.new_item)."""

    def set_data(self, *args, **kwargs):
        pass

    def remove(self):
        pass


SURFACE_NAMES = {"ground": "sol", "vertical": "plan vertical face à la caméra"}
PRESET_SURFACES = {"height": "vertical"}  # surface de chaque mesure
CAMERA_RANGE = (0.5, 4.0)  # hauteur de caméra plausible (m) déduite de l'altitude GPS
CAMERA_SOURCES = {None: 0, "calée": 1, "altitude GPS": 2}  # champ camera_calee de la couche des mesures
# Incertitude de la hauteur de caméra (m) selon sa source : altitude GPS d'une position vérifiée
# (écart-type sur la séquence de Pouilly : 2 cm, plus le LiDAR), sinon valeur saisie (1,7 à 2,2 m
# selon le véhicule) ; une hauteur calée a sa propre incertitude
CAMERA_ERRORS = {"altitude GPS": 0.05, None: 0.15}
# Provenance de la hauteur de caméra dans le texte d'une mesure (« caméra à X m (…) »)
CAMERA_TEXTS = {None: "réglage", "calée": "calée", "monture": "monture du véhicule d'après la date",
                "altitude GPS": "écart RTK − sol LiDAR"}
SELECT_ANGLE = 1.0  # écart maximal (degrés) entre un clic et le repère d'un point pour le sélectionner (session)
ERRORS = (geometry.GeometryError, ground.GroundError)
KIND_NAMES = {"height": "hauteur"}




def _ground_z(clicks):
    """Altitude du sol sous chaque photo : celle du premier clic fait sur la photo, la même
    ensuite pour tous ses clics (le profil d'un clic dépend de la direction visée)."""
    out = {}
    for c in clicks:
        out.setdefault(c.get("pic"), (c.get("profile") or ground.flat_profile())[0][1])
    return out


class Measure:
    """Une mesure entre deux points 3D (voir le module)."""

    def __init__(self, tool, kind, surface):
        self.tool = tool
        self.kind, self.surface = kind, surface
        self.clicks = []  # dicts de tools.photo_click
        # n° de point -> (lon, lat, orientation en degrés) : point recalé sur la carte, qui fixe
        # son plan vertical (passant par lui, de normale horizontale orientée vers la caméra
        # qui l'a visé au moment du recalage)
        self.overrides = {}
        self.aimed = set()  # points visés à nouveau après un recalage : sur le plan calé de la mesure
        # Point triangulé sur lequel la mesure est calée (voir anchor) : lon, lat, uncertainty (m), name
        self.reference = None
        self.lifts = {}  # n° de point -> décalage vertical (m) donné au clavier (voir lift)
        self.result = None
        self.error = None
        self.notice = None  # avertissement sur la source d'altitude
        self.incidence = None  # angle d'incidence le plus rasant sur un plan (degrés)
        self.item = None
        self.fid = None  # entité de la couche des mesures, une fois enregistrée
        self.layer_id = None  # couche de cette entité : un fid ne vaut que dans sa couche

    def needed(self):
        return 2

    def add_click(self, click, notice=None, anchor=None):
        """anchor : (lon, lat, …) d'un point triangulé où poser ce clic avant le calcul : il n'a
        pas à toucher le sol (hors de portée). La mesure terminée est ensuite calée par anchor."""
        if notice:
            self.notice = notice
        idx = len(self.clicks)
        had_override = idx in self.overrides
        old_override = self.overrides.get(idx)
        self.clicks.append(click)
        if anchor:
            lon, lat = anchor[:2]
            x, y = triangulation.local(lon, lat, click["lon"], click["lat"])
            self.overrides[idx] = (lon, lat, math.degrees(math.atan2(x, y)))
        self.compute()
        if self.error:
            error = self.error
            self.clicks.pop()  # clic refusé : on le refait
            if had_override:
                self.overrides[idx] = old_override
            else:
                self.overrides.pop(idx, None)
            self.compute()
            self.error = error

    def relocate(self, index, lon, lat):
        """Recale le point n° index à la position (lon, lat) cliquée sur la carte. Son plan
        vertical est orienté face à la photo qui l'a visé. Sur le plan vertical (hauteur), le
        pied et le sommet se déplacent ensemble, du même décalage : la mesure garde sa forme,
        seule sa place change. Un point glissé à la main remplace le point triangulé (anchor)."""
        state = dict(self.overrides), set(self.aimed), self.reference
        self.reference = None
        for k, (lon_k, lat_k) in self._moved(index, lon, lat).items():
            c = self.clicks[k]
            x, y = triangulation.local(lon_k, lat_k, c["lon"], c["lat"])
            self.overrides[k] = (lon_k, lat_k, math.degrees(math.atan2(x, y)))
            self.aimed.discard(k)  # le point est là où on l'a lâché
        self.compute()
        if self.error:
            error = self.error
            self.overrides, self.aimed, self.reference = state
            self.compute()
            self.error = error

    def anchor(self, lon, lat, uncertainty, name=""):
        """Cale la mesure terminée sur un point triangulé au pied de l'objet (lon, lat ;
        uncertainty : son incertitude en m, ou None si elle n'est pas calculable) : le pied y est recalé comme sur la carte (pied et
        sommet ensemble pour une hauteur), mais l'incertitude de sa position est celle de la
        triangulation, commune à tous les points de la mesure."""
        self.relocate(0, lon, lat)
        if not self.error:
            self.reference = {"lon": lon, "lat": lat, "uncertainty": None if uncertainty is None else float(uncertainty), "name": name}
            self.compute()  # incertitude de la triangulation

    def reject_last(self):
        """Refuse le dernier clic d'une mesure que le calage sur le point triangulé (anchor) a rendue impossible : le clic
        est retiré, le calage aussi (il se refait au prochain clic), l'erreur reste affichée."""
        error = self.error
        idx = len(self.clicks) - 1
        self.clicks.pop()
        self.overrides.pop(idx, None)
        self.aimed.discard(idx)
        self.reference = None
        self.compute()
        self.error = error

    def _moved(self, index, lon, lat):
        """Points déplacés quand le point n° index est lâché en (lon, lat) : {n° : (lon, lat)}.
        Sur le plan vertical, tous ceux de la mesure, du même décalage horizontal."""
        if self.surface != "vertical" or len(self.clicks) < self.needed():
            return {index: (lon, lat)}
        try:
            pts, _, origin, _ = self.points()
        except ERRORS:
            return {index: (lon, lat)}
        x, y = triangulation.local(lon, lat, origin[0], origin[1])
        dx, dy = x - pts[index][0], y - pts[index][1]
        return {k: geometry.to_geographic((p[0] + dx, p[1] + dy, 0.0), origin)[:2] for k, p in enumerate(pts)}

    def reaim(self, index, click):
        """Vise à nouveau le point n° index : le nouveau clic remplace le sien. Si la mesure a
        été calée sur la carte, le point est pris sur son plan calé (profondeur de la carte,
        position fine de la photo), qu'il ait été lui-même recalé ou non ; sinon, sur la
        surface de la mesure."""
        state = list(self.clicks), set(self.aimed), dict(self.lifts)
        self.clicks[index] = click
        self.lifts.pop(index, None)  # le point est là où on l'a visé
        if self.overrides:
            self.aimed.add(index)
        self.compute()
        if self.error:
            error = self.error
            self.clicks, self.aimed, self.lifts = state
            self.compute()
            self.error = error

    def lift(self, index, dz):
        """Monte (dz > 0) ou descend le point n° index de dz m à la verticale, au clavier :
        réglage fin après la visée. Refusé si la mesure devient impossible (sommet sous le pied)."""
        state = dict(self.lifts)
        self.lifts[index] = self.lifts.get(index, 0.0) + dz
        self.compute()
        if self.error:
            error = self.error
            self.lifts = state
            self.compute()
            self.error = error

    # Calcul -------------------------------------------------------------------
    def points(self, clicks=None, overrides=None, camera_delta=None):
        """Points 3D (repère local centré sur le premier clic) des clics complets,
        angle d'incidence le plus rasant sur un plan, origine du repère, et pour
        chaque point le clic dont il vient. camera_delta (photo -> écart de hauteur de caméra,
        m) sert au calcul de l'incertitude."""
        clicks = self.clicks if clicks is None else clicks
        overrides = self.overrides if overrides is None else overrides
        if not clicks:
            return [], None, None, []
        origin = (clicks[0]["lon"], clicks[0]["lat"])
        ground_z = _ground_z(clicks)

        def zof(click):
            return ground_z[click.get("pic")]

        def h(click):
            return self.tool.camera_for(click) + (camera_delta or {}).get(click.get("pic"), 0.0)

        # Plan calé de la mesure, défini par les points glissés sur la carte : vertical, passant
        # par les deux premiers (le mur tracé sur la carte), ou par le seul glissé, face à la
        # photo qui l'avait visé
        anchors = {k: triangulation.local(v[0], v[1], origin[0], origin[1]) + (v[2],)
                   for k, v in overrides.items()}
        anchored = None
        if len(anchors) >= 2:
            (_, a1), (_, a2) = sorted(anchors.items())[:2]
            if math.hypot(a2[0] - a1[0], a2[1] - a1[1]) >= 0.2:
                anchored = geometry.vertical_plane((a1[0], a1[1], 0.0), (a2[0], a2[1], 0.0))
        if anchored is None and anchors:
            x, y, azimuth = min(anchors.items())[1]
            a = math.radians(azimuth)
            anchored = ((x, y, 0.0), (math.sin(a), math.cos(a), 0.0))

        def fixed(k, p, click):
            """Point k visé à nouveau après un recalage : intersection du rayon et du plan calé.
            Recalé sur la carte : à la position de la carte, à l'altitude du rayon de visée."""
            if k in self.aimed and anchored is not None:  # plan calé, pas la surface de la mesure
                return geometry.on_plane(click, h(click), origin, *anchored, ground_z=zof(click))[0]
            if k not in anchors:
                return p
            x, y, _ = anchors[k]
            cam, u = geometry.camera(click, h(click), origin, zof(click))
            reach = math.hypot(x - cam[0], y - cam[1])
            return (x, y, cam[2] + reach * u[2] / max(math.hypot(u[0], u[1]), 1e-9))

        def recaled(k):
            """Point k visé à nouveau dans le plan calé : la surface de la mesure ne sert pas."""
            return k in self.aimed and anchored is not None

        pts, sources, incidence, plane = [], [], None, None
        if self.surface == "ground":
            for c in clicks:
                k = len(pts)
                pts.append(fixed(k, None if recaled(k) else geometry.on_ground(c, h(c), origin, zof(c))[0], c))
                sources.append(c)
        else:  # plan vertical face à la caméra
            # pied posé à la main ou sur le point triangulé : le sol n'intervient pas (portée)
            first = fixed(0, None if 0 in anchors or recaled(0) else
                          geometry.on_ground(clicks[0], h(clicks[0]), origin, zof(clicks[0]))[0], clicks[0])
            cam = geometry.camera(clicks[0], h(clicks[0]), origin, zof(clicks[0]))[0]
            plane = geometry.facing_plane(cam, first)
            planar, pts, sources = clicks[1:], [first], [clicks[0]]
            for c in planar:
                if recaled(len(pts)):
                    pts.append(fixed(len(pts), None, c))
                    sources.append(c)
                    continue
                p, angle = geometry.on_plane(c, h(c), origin, *plane, ground_z=zof(c))
                pts.append(fixed(len(pts), p, c))
                sources.append(c)
                incidence = angle if incidence is None else min(incidence, angle)
        if self.lifts:  # points montés ou descendus au clavier
            pts = [(p[0], p[1], p[2] + self.lifts.get(k, 0.0)) for k, p in enumerate(pts)]
        return pts, incidence, origin, sources

    @property
    def axis(self):
        """Axe de la route retenu (cap en degrés) : direction du véhicule à la caméra, portée par
        le premier clic."""
        return self.clicks[0].get("axis")

    @property
    def axis_source(self):
        return self.clicks[0].get("axis_source")

    def quantity(self, d):
        """Grandeur mesurée d'après la décomposition d (voir geometry.decompose)."""
        if d["vertical"] <= 0:
            raise geometry.GeometryError("Le sommet est sous le pied : cliquez d'abord au pied, puis au "
                                         "sommet.")
        return abs(d["vertical"])

    def _value(self, **variant):
        pts, _, _, _ = self.points(**variant)
        return self.quantity(geometry.decompose(pts[0], pts[1], self.axis))

    def _spread(self):
        """Incertitude de la mesure (m), ou None quand elle n'est pas calculable (l'une des variantes de la mesure échoue :
        affichée « incertitude non calculable », exportée vide) : somme quadratique des écarts dus à chaque source
        d'erreur indépendante, chacune prise à ±1 écart-type :
        - inclinaison de chaque photo, commune à tous ses clics (tangage et roulis) : celle du
          calage appliqué, ou UNCALIBRATED sans calage ;
        - hauteur de caméra de chaque photo (CAMERA_ERRORS, ou celle de la hauteur calée) ;
        - visée de chaque clic (AIM_ERROR) ;
        - position de chaque point recalé sur la carte, façade du cadastre."""
        ref = self._value()
        groups = []  # par source d'erreur : variantes à ±1 écart-type
        for pic in dict.fromkeys(c.get("pic") for c in self.clicks):
            sigma = self._tilt_sigma(pic)
            for comp in ((sigma, 0.0), (0.0, sigma)):
                groups.append([{"clicks": self._tilted_clicks(self.clicks, pic, sign * comp[0], sign * comp[1])}
                               for sign in (-1, 1)])
            dh = self._camera_sigma(pic)
            groups.append([{"camera_delta": {pic: sign * dh}} for sign in (-1, 1)])
        for i in range(len(self.clicks)):
            for key, step in (("elev", AIM_ERROR), ("yaw", AIM_ERROR)):
                variants = []
                for sign in (-1, 1):
                    moved = [dict(x) for x in self.clicks]
                    moved[i][key] += sign * step
                    variants.append({"clicks": moved})
                groups.append(variants)
        if self.reference is not None:  # tous les points calés ensemble sur le point triangulé
            sigma = self.reference["uncertainty"]
            if sigma is None:
                return None  # position du point triangulé non calculable : celle de la mesure aussi
            for dx, dy in ((1, 0), (0, 1)):
                groups.append([{"overrides": {
                    k: triangulation._geographic(sign * dx * sigma, sign * dy * sigma, lon, lat) + (azimuth,)
                    for k, (lon, lat, azimuth) in self.overrides.items()}} for sign in (-1, 1)])
        else:
            for k, (lon, lat, azimuth) in self.overrides.items():
                for dx, dy in ((1, 0), (0, 1)):
                    variants = []
                    for sign in (-1, 1):
                        moved = dict(self.overrides)
                        moved[k] = triangulation._geographic(sign * dx * MAP_ERROR, sign * dy * MAP_ERROR, lon, lat) + (azimuth,)
                        variants.append({"overrides": moved})
                    groups.append(variants)
        total = 0.0
        for variants in groups:
            worst = 0.0
            for variant in variants:
                try:
                    worst = max(worst, abs(self._value(**variant) - ref))
                except ERRORS:
                    return None  # incertitude non calculable (une variante échoue)
            total += worst * worst
        return math.sqrt(total)

    def _tilt_sigma(self, pic):
        """Incertitude (degrés) de l'inclinaison appliquée aux clics de la photo."""
        cal = self.tool.calibration
        tilt = cal.tilt(pic, hand=True) if cal is not None and pic else None
        return tilt["sigma"] if tilt and tilt.get("sigma") is not None else UNCALIBRATED

    def _camera_sigma(self, pic):
        """Incertitude (m) de la hauteur de caméra de la photo, selon sa source."""
        c = next(x for x in self.clicks if x.get("pic") == pic)
        return self.tool.camera_full(c)[2]

    @staticmethod
    def _tilted_clicks(clicks, pic, north, east):
        """Clics de la photo pic vus par une caméra penchée en plus de north° vers le nord et
        east° vers l'est (variation d'inclinaison commune à tous ses clics)."""
        up = calibration.up_from_components(north, east, 0.0)
        out = []
        for c in clicks:
            c = dict(c)
            if c.get("pic") == pic:
                c["yaw"], c["elev"] = calibration.untilt(up, c["yaw"], c["elev"])
            out.append(c)
        return out

    def compute(self):
        self.result, self.error, self.incidence = None, None, None
        try:
            if self.kind == "height" and len(self.clicks) == 2 and self.clicks[0].get("pic") != self.clicks[1].get("pic"):
                raise geometry.GeometryError("Le pied et le sommet doivent être cliqués sur la même photo.")
            if self.kind == "height" and len(self.clicks) == 2 and self.clicks[1]["elev"] > MAX_TOP_ELEVATION:
                # sommet presque au zénith : la hauteur tend vers l'infini (tangente de l'élévation), 1° d'erreur change tout
                raise geometry.GeometryError("Sommet trop près de la verticale : mesurez depuis une photo plus éloignée "
                                             "de l'objet.")
            pts, self.incidence, origin, sources = self.points()
            if len(pts) == 2 and len(self.clicks) == self.needed():
                d = geometry.decompose(pts[0], pts[1], self.axis)
                value = self.quantity(d)
                uncertainty = self._spread()
                if uncertainty is not None and uncertainty > MAX_RELATIVE_UNCERTAINTY * value:  # non significative : refusée
                    raise geometry.GeometryError(f"Mesure trop imprécise (±{_num(uncertainty, 2)} m pour {_num(value, 2)} m) : "
                                                 "visez depuis une photo plus proche ou mieux placée.")
                lonlat = [geometry.to_geographic(p, origin)[:2] for p in pts]
                ranges = []
                for p, c in zip(pts, sources):
                    cx, cy = triangulation.local(c["lon"], c["lat"], origin[0], origin[1])
                    ranges.append(math.hypot(p[0] - cx, p[1] - cy))
                self.result = {"value": value, "decomposition": d, "uncertainty": uncertainty,
                               "ranges": ranges, "points": lonlat, "extra": None, "picks": lonlat,
                               "shifts": self._shifts(pts, origin)}
                if self.kind == "height":
                    self.result["points"] = [lonlat[0]]  # sommet au-dessus du pied
        except ERRORS as exc:
            self.error = str(exc)
        self._draw()

    def _shifts(self, pts, origin):
        """Pour chaque clic, écart (cap, élévation en degrés) entre la direction cliquée et
        celle où la caméra voit le point 3D qui en résulte : nul pour un point resté sur sa
        visée, non nul pour un point recalé de côté sur la carte."""
        ground_z = _ground_z(self.clicks)
        out = []
        for i, c in enumerate(self.clicks):
            p = pts[i]
            z = ground_z[c.get("pic")]
            cam, _ = geometry.camera(c, self.tool.camera_for(c), origin, z)
            vx, vy, vz = p[0] - cam[0], p[1] - cam[1], p[2] - cam[2]
            yaw = math.degrees(math.atan2(vx, vy))
            elev = math.degrees(math.atan2(vz, math.hypot(vx, vy)))
            out.append(((yaw - c["yaw"] + 540) % 360 - 180, elev - c["elev"]))
        return out

    def picks(self):
        """Points recalables sur la carte : [(n° de point, lon, lat)]. Sur le plan vertical
        face à la caméra (hauteur), seul le pied l'est : le sommet en découle."""
        if self.result:
            pts = [(k, p[0], p[1]) for k, p in enumerate(self.result["picks"])]
        else:
            try:
                raw, _, origin, _ = self.points()
            except ERRORS:
                return []
            pts = [(k,) + geometry.to_geographic(p, origin)[:2] for k, p in enumerate(raw)]
        return pts[:1] if self.surface == "vertical" else pts

    # Affichage ----------------------------------------------------------------
    def label(self):
        if not self.result:
            return ""
        symbol = "↕ " if self._vertical() else "↔ "
        unc = self.result["uncertainty"]
        value = f"{symbol}{_num(self.result['value'], 2)} m"
        return value if unc is None else f"{value} ± {_num(unc, 2)} m"

    def _vertical(self):
        return True  # hauteur

    def _draw(self):
        if self.result:
            points, extra = self.result["points"], self.result["extra"]
            label = "{} m".format(_num(self.result["value"], 2))
        else:
            points, extra, label = [p[1:] for p in self.picks()], None, ""
        if self.item is None and points:
            self.item = self.tool.new_item()
        if self.item is not None:
            self.item.set_data(points, label, extra)

    def remove(self):
        if self.item is not None:
            self.item.remove()
            self.item = None

    def point_of_click(self, i):
        """N° du point auquel contribue le clic n° i."""
        return i

    def viewer_marks(self, selected=None):
        """Repères dans la visionneuse (dessinés par src/traits.js) : là où la
        photo voit chaque point 3D, c'est-à-dire à l'endroit cliqué, décalé d'autant que le
        point a été recalé de côté sur la carte. selected : n° du point sélectionné."""
        shifts = (self.result or {}).get("shifts") or [(0.0, 0.0)] * len(self.clicks)
        points = []
        for i, (c, (dyaw, delev)) in enumerate(zip(self.clicks, shifts)):
            pos = c.get("pos") or [None, None]
            raw = c.get("raw") or [c["yaw"], c["elev"]]
            if pos[0] is not None:  # position dans la photo (radians), visionneuse web
                pos = [pos[0] + math.radians(dyaw), pos[1] + math.radians(delev)]
            points.append({"pic": c.get("pic"), "yaw": pos[0], "pitch": pos[1],
                           "abs_yaw": raw[0] + dyaw, "elev": raw[1] + delev,
                           "sel": selected is not None and self.point_of_click(i) == selected})
        return {"points": points, "label": self.label(), "beside": bool(self.result) and self._vertical()}

    def status(self):
        """Résultat (mesure complète) ; les consignes de clic sont dans MeasureTool.status."""
        r = self.result
        value = _num(r["value"], 2)
        unc = pm(r["uncertainty"])
        if self.kind == "height":
            text = "Hauteur : {} m ({}) · objet à {} m".format(value, unc, _num(r["ranges"][0]))
        if self.reference is not None:
            text += " · calée sur le point triangulé {}({})".format(
                self.reference["name"] + " " if self.reference["name"] else "", pm(self.reference["uncertainty"]))
        elif self.overrides:
            text += " · {} point{} recalé{} sur la carte".format(
                len(self.overrides), *(("s", "s") if len(self.overrides) > 1 else ("", "")))
            if self.aimed:
                text += ", dont {} visé{} à nouveau dans son plan".format(
                    len(self.aimed), "s" if len(self.aimed) > 1 else "")
        moved = {k: dz for k, dz in self.lifts.items() if abs(dz) >= 0.005}
        if moved:
            text += " · " + ", ".join("{} {} de {} cm".format(
                "pied" if self.kind == "height" and k == 0 else "sommet" if self.kind == "height" else f"point {k + 1}",
                "monté" if dz > 0 else "descendu", _num(abs(dz) * 100, 0)) for k, dz in sorted(moved.items())) + " au clavier"
        if self.incidence is not None and self.incidence < geometry.GRAZING:
            text += f". Visée rasante sur le plan ({_num(self.incidence, 0)}°) : mesure imprécise, prenez une photo plus en face"
        if self.reference is not None and not self.aimed and len(self.overrides) == len(self.clicks):
            return text + ". Profondeur du point triangulé : terrain et hauteur de caméra sans effet."
        height, source = self.tool.camera_info(self.clicks[0])
        text += ". Terrain : {}, caméra à {} m{}.".format(ground.FLAT, _num(height, 2),
                                                        f" ({CAMERA_TEXTS.get(source, source)})")
        if self.notice:
            text += f" ({self.notice}.)"
        return text + " Point mal placé : glissez-le sur la carte."


class MeasureTool:
    """Mesure en cours, mesures terminées gardées à l'écran et réglages."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.mode = "height"  # "height"
        self.camera_height = DEFAULT_CAMERA_HEIGHT  # hauteur saisie dans le panneau
        self.calibration = None  # calibration.Calibration : hauteur calée par séquence
        self.camera_host = None  # crochet de l'hôte : clic -> (hauteur, source, incertitude) de sa photo, ou None (voir camera_full)
        self.error = None
        self.current = None
        self.done = []  # mesures terminées, gardées à l'écran jusqu'à clear_all
        self.selected = None  # (mesure, n° de point) à viser à nouveau dans la visionneuse

    def new_item(self):
        """Dessin d'une mesure sur la carte : set_data(points, libellé, extras) et remove(). Rien ici : la page dessine la
        carte d'après App.map_geojson."""
        return NullItem()

    # Réglages ---------------------------------------------------------------
    def set_mode(self, mode):
        if mode != self.mode:
            self.finish()
            self.mode = mode

    def set_camera_height(self, value):
        self.camera_height = float(value)
        if self.current is not None:
            self.current.compute()

    def camera_full(self, click):
        """(hauteur de caméra du clic, source, incertitude en m) : celle de la photo du clic, la même que pour les repères, le
        profil et l'export. L'hôte (Session.camera_of, par camera_host(click)) donne, dans l'ordre, calée, monture du profil
        de campagne, écart RTK − sol (« altitude GPS »), réglage ; sans hôte (cœur seul) : calée sinon réglage du panneau
        (source None). Source : "calée", "monture", "altitude GPS" ou None (réglage)."""
        found = self.camera_host(click) if self.camera_host else None
        if found:
            return found
        sequence = click.get("sequence")
        cam = self.calibration.camera(sequence) if self.calibration and sequence else None
        if cam:
            return cam["height"], "calée", cam["sigma"]
        return self.camera_height, None, CAMERA_ERRORS[None]

    def camera_info(self, click):
        """(hauteur de caméra du clic, source) : voir camera_full."""
        return self.camera_full(click)[:2]

    def camera_for(self, click):
        return self.camera_full(click)[0]

    # Clics --------------------------------------------------------------------

    def cancel_selection(self):
        """Annule la sélection d'un point. Retourne True s'il y en avait une."""
        if self.selected is None:
            return False
        self.selected = None
        return True

    def add_click(self, click, notice=None, anchor=None):
        """anchor : (lon, lat, incertitude, nom) du point triangulé sur lequel le clic est posé
        d'emblée (voir Measure.add_click)."""
        self.error = None
        if self.selected is not None:  # visée à nouveau du point sélectionné
            measure, index = self.selected
            self.selected = None
            if notice:
                measure.notice = notice
            measure.reaim(index, click)
            if measure.error:
                return measure.error + " " + (measure.status() if measure.result else "")
            return measure.status()
        if self.current is None or len(self.current.clicks) >= self.current.needed():
            self.finish()  # nouvelle mesure, la précédente reste affichée
            self.current = Measure(self, self.mode, PRESET_SURFACES[self.mode])
        self.current.add_click(click, notice, anchor)
        return self.status()

    def finish(self):
        """Termine la mesure en cours : réussie, elle reste affichée (visionneuse et carte)
        jusqu'à clear_all ; sinon elle est abandonnée."""
        if self.current is not None:
            if self.current.result:
                self.done.append(self.current)
            else:
                self.current.remove()
        self.current, self.selected = None, None

    def clear(self):
        """Efface la mesure en cours (les mesures terminées restent affichées)."""
        if self.current is not None:
            self.current.remove()
        self.current, self.error, self.selected = None, None, None

    def clear_all(self):
        """Efface aussi les mesures terminées."""
        self.clear()
        for m in self.done:
            m.remove()
        self.done = []

    def remove(self):
        self.clear_all()

    def measures(self):
        """Toutes les mesures affichées (terminées, puis en cours)."""
        return self.done + ([self.current] if self.current is not None else [])

    # Recalage sur la carte ----------------------------------------------------
    def handles(self):
        """Poignées déplaçables sur la carte : [(clé, lon, lat)], clé ("point", mesure,
        n° de point)."""
        return [(("point", m, k), lon, lat) for m in self.measures() for k, lon, lat in m.picks()]

    def move_handle(self, key, lon, lat):
        """Recale une poignée à (lon, lat). Retourne le texte à afficher dans le panneau."""
        measure, index = key[1], key[2]
        measure.relocate(index, lon, lat)
        if measure.error:
            return measure.error + " Recalage annulé."
        return measure.status() if measure.result else self.status()

    # Visionneuse ----------------------------------------------------------------
    def _marks(self, m):
        return m.viewer_marks(self.selected[1] if self.selected and self.selected[0] is m else None)

    def viewer_marks(self):
        if self.current is None:
            return {"points": [], "label": "", "beside": False}
        return self._marks(self.current)

    def status(self):
        prefix = (self.error + " ") if self.error else ""
        if self.selected is not None:
            measure, index = self.selected
            where = (" : il sera placé dans le plan calé sur la carte" if measure.overrides else
                     f" : il sera replacé sur la {SURFACE_NAMES[measure.surface]}")
            return (f"Point {index + 1} sélectionné{where}. Cliquez sa position exacte dans la photo (zoomez pour être précis), "
                    "ou « Effacer » pour annuler.")
        m = self.current
        if m is not None and m.result:
            return m.status()
        n = len(m.clicks) if m is not None else 0
        if m is not None and m.error:
            prefix = m.error + " "
        hints = {
            "height": ("Cliquez dans la photo au pied de l'objet, exactement au contact du sol.",
                       "Cliquez au sommet de l'objet, sur la même photo."),
        }[self.mode]
        return prefix + hints[min(n, 1)]
