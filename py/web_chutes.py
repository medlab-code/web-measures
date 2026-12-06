# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Hauteurs de chute et dévers, sortis de web_app.py : sur un pont (ticket #15) et sur les bords de route hors pont
(ticket #31), avec leurs utilitaires (ponts de la BD TOPO, profil de la plateforme, noms des voies et de l'eau).
Composant de web_app.App (self.chutes)."""

import itertools
import json
import math
import re
import time

from core import host, measures, metadata, precision, roads, tools, triangulation

# Mots laissés en minuscules dans un nom remis en forme (sauf au début) : « Pont de France »
_SMALL_WORDS = {"de", "du", "des", "la", "le", "les", "et", "en", "sur", "sous", "aux", "à"}


def _bridge_name(text):
    """Nom de pont tiré du nom d'un tronçon BD TOPO en majuscules (« PONT DE FRANCE » -> « Pont de
    France »), ou None s'il ne nomme pas un ouvrage (nom de la rue qui passe dessus)."""
    words = (text or "").strip().lower().split()
    if not words or words[0] not in ("pont", "viaduc", "passerelle"):
        return None
    return _title(words)


def _title(words, first=True):
    """Mots en minuscules remis en forme d'un nom : capitales sauf petits mots (_SMALL_WORDS)."""
    def word(w, first):
        if "'" in w:  # d'or -> d'Or
            head, tail = w.split("'", 1)
            return (head.capitalize() if first else head) + "'" + word(tail, False)
        if not first and w in _SMALL_WORDS:
            return w
        return "-".join(part.capitalize() for part in w.split("-"))

    return " ".join(word(w, first and k == 0) for k, w in enumerate(words))


# Voies de la BD TOPO (nom en abréviations, « R DE PARIS ») : nom en clair, avec son article
_STREETS = {"R": "la rue", "AV": "l'avenue", "BD": "le boulevard", "CHE": "le chemin", "CHEM": "le chemin",
            "RTE": "la route", "PL": "la place", "IMP": "l'impasse", "ALL": "l'allée", "QU": "le quai",
            "QUAI": "le quai", "CRS": "le cours", "PROM": "la promenade", "FG": "le faubourg", "VC": "la voie communale"}


def _numero(name):
    """Numéro de route sans doublon : la BD TOPO répète parfois le numéro (« D905/D905 » → « D905 ») ; des numéros
    différents (« D905/D980 ») restent joints par « / », dans l'ordre. Un nom sans « / » est rendu tel quel."""
    return "/".join(dict.fromkeys(part.strip() for part in (name or "").split("/") if part.strip())) or (name or "")


def _enumerate(items):
    """Énumération française : virgules, « et » seulement avant le dernier élément (« du canal, de l'Armançon et de la
    Brenne »)."""
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " et " + items[-1] if items else ""


def _road_label(name):
    """Route franchie, avec son article : « l'A6 », « la D905 », « la rue de Paris », sinon « une route »."""
    name = _numero(name)
    if re.match(r"[A-Z]+\d", name or ""):
        return ("l'" if name[0] in "AEIOUY" else "la ") + name
    words = (name or "").split()
    if len(words) > 1 and name.isupper() and words[0] in _STREETS:
        return _STREETS[words[0]] + " " + _title([w.lower() for w in words[1:]], first=False)
    return "une route"


# Cours d'eau nommés sans article par la BD TOPO (« Canal de Bourgogne ») : genre du nom commun
_WATERS = {"canal": "le", "ruisseau": "le", "bief": "le", "fossé": "le", "fleuve": "le", "torrent": "le",
           "ru": "le", "rû": "le", "bras": "le", "déversoir": "le", "aqueduc": "le", "étang": "le",
           "rivière": "la", "rigole": "la", "noue": "la", "dérivation": "la", "ravine": "la", "source": "la"}


def _water_label(name):
    """Cours d'eau franchi, avec son article : « l'Armançon » (déjà dans la BD TOPO), « le canal de
    Bourgogne », « la rivière … », « l'étang … » ; sans nom commun connu, le nom tel quel."""
    article = re.match(r"(l'|la |le |les )", name, re.IGNORECASE)
    if article:  # article en minuscule en milieu de phrase : « de la Vouge »
        return article.group(1).lower() + name[article.end():]
    first, _, rest = name.partition(" ")
    article = _WATERS.get(first.lower())
    if article is None:
        return name
    noun = first.lower() + (" " + rest if rest else "")
    return ("l'" if noun[0] in "aeiouyéèêh" else article + " ") + noun


def _of(label):
    """« de » devant un nom avec article : de l'Armançon, de la D905, du chemin…, d'une route ; d'Ouche."""
    for article, of in (("le ", "du "), ("les ", "des "), ("un ", "d'un "), ("une ", "d'une ")):
        if label.startswith(article):
            return of + label[len(article):]
    if label[:1].lower() in "aeiouyéèêh" and not label.startswith("l'"):
        return "d'" + label  # nom propre sans article : d'Ouche
    return "de " + label


def _distance(metres, whole=False):
    """Distance au bord écrite : au décimètre sous 10 m, au mètre au-delà (ou si whole), arrondie au plus proche comme dans
    la page (profil.js, dist) : « 0,5 m » et non « 0 m », « 11 m » pour 10,5 et non « 10 m » (format arrondit au pair)."""
    digits = 0 if whole or metres >= 9.95 else 1
    return measures._num(math.floor(metres * 10 ** digits + 0.5) / 10 ** digits, digits)


def _line_slope(points):
    """Pente (%, positive si le terrain descend vers les x croissants) de la droite des moindres carrés, ou None sous 3 points."""
    if len(points) < 3:
        return None
    mx, mz = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
    sxx = sum((p[0] - mx) ** 2 for p in points)
    return -100 * sum((p[0] - mx) * (p[1] - mz) for p in points) / sxx if sxx else None


def _spread(values):
    """Écart type des valeurs."""
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


PLATFORM_MIN_CROSSINGS = 3  # travers exploitables au moins


PLATFORM_SPREAD = 1.0  # points : écart entre travers au-delà duquel le dévers n'est pas déterminé


PLATFORM_SIDE_MIN = 0.8  # points : moitiés de sens opposés seulement si chacune penche au moins de cela


PLATFORM_TWIN_GAP = 1.0  # points : chaussées séparées : un chiffre par chaussée dès cet écart


PLATFORM_ROOF_GAP = 1.0  # points : toit symétrique, pente moyenne affichée, jusqu'à cet écart entre ses deux pentes


def platform_slope(drawn, minimum=PLATFORM_MIN_CROSSINGS):
    """Dévers de la plateforme (ticket #38) d'après les travers du profil (entrées de App._compute_edges), en %, positif
    s'il descend vers la droite : droite ajustée sur chaque moitié (chaque chaussée, séparateur exclu) et sur l'ensemble,
    moyennées sur les travers. Retourne {"type": ...} : "sens" (pente), "toit" (pente moyenne, gauche, droite), "demi"
    (gauche, droite) ou "indetermine" : travers trop différents (voir docs/CALCULS.md, 8.7). minimum : travers exploitables au
    moins (PLATFORM_MIN_CROSSINGS ; moins si l'auteur n'a gardé que quelques coupes : App.set_edge_along)."""
    crossings = {}
    for entry in drawn:
        sign = -1 if entry["cote"] == "gauche" else 1
        c = crossings.setdefault(entry["le_long"], {"points": set(), "edges": {}, "between": None})
        c["points"].update((sign * o, z) for o, z in entry["points"])
        c["edges"][entry["cote"]] = sign * entry["bord"]
        if entry.get("separateur"):
            c["between"] = sorted(sign * v for v in entry["separateur"])
    whole, left, right, twin = [], [], [], False
    for c in crossings.values():
        if len(c["edges"]) < 2:
            continue
        low, high = c["edges"]["gauche"], c["edges"]["droit"]
        twin = twin or bool(c["between"])
        a, b = c["between"] or ((low + high) / 2, (low + high) / 2)
        points = [p for p in c["points"] if low <= p[0] <= high]
        slopes = (_line_slope([p for p in points if p[0] <= a or p[0] >= b]), _line_slope([p for p in points if p[0] <= a]),
                  _line_slope([p for p in points if p[0] >= b]))
        if None not in slopes:
            whole.append(slopes[0])
            left.append(slopes[1])
            right.append(slopes[2])
    if len(whole) < minimum:
        return {"type": "indetermine"}
    mean = lambda values: sum(values) / len(values)
    s, g, d = mean(whole), mean(left), mean(right)
    opposed = g * d < 0 and min(abs(g), abs(d)) >= PLATFORM_SIDE_MIN
    if opposed or (twin and abs(g - d) >= PLATFORM_TWIN_GAP):
        if max(_spread(left), _spread(right)) > PLATFORM_SPREAD:
            return {"type": "indetermine"}
        sides = {"gauche": round(g, 2), "droite": round(d, 2)}
        if opposed and g < 0 < d and abs(abs(g) - abs(d)) <= PLATFORM_ROOF_GAP:  # chaque moitié descend vers son bord
            return dict(sides, type="toit", pente=round((abs(g) + abs(d)) / 2, 2))
        return dict(sides, type="demi")
    if _spread(whole) > PLATFORM_SPREAD:
        return {"type": "indetermine"}
    return {"type": "sens", "pente": round(s, 2)}


def _ign_bridges(data):
    """Ponts nommés de la BD TOPO (constructions linéaires de nature « Pont ») : [(ligne, nom)]."""
    out = []
    for feat in data.get("features") or []:
        props, geom = feat.get("properties") or {}, feat.get("geometry") or {}
        if props.get("nature") == "Pont" and props.get("toponyme"):
            coords = geom.get("coordinates") or []
            for line in coords if geom.get("type") == "MultiLineString" else [coords]:
                out.append(([tuple(p[:2]) for p in line], props["toponyme"]))
    return out


# Natures de la BD TOPO : nom d'une voie sans numéro ni nom (roads.parse_sections) ; ces voies ne sont pas citées aux carrefours
_WAY_KINDS = {"Route à 1 chaussée": "une route", "Route à 2 chaussées": "une route", "Route empierrée": "un chemin empierré",
              "Chemin": "un chemin", "Sentier": "un sentier", "Rond-point": "un rond-point", "Bretelle": "une bretelle",
              "Type autoroutier": "une voie rapide", "Piste cyclable": "une piste cyclable", "Escalier": "un escalier"}


def _deck_at(decks, x, y):
    """Altitude du tablier en (x, y) (repère local, m) d'après les photos de la séquence prises sur le pont, decks
    [(x, y, altitude, rang)] : point ramené sur le segment le plus proche entre deux photos consécutives (rangs) et
    altitude interpolée entre elles (pont long et pentu) ; une seule photo : son altitude."""
    path = sorted(decks, key=lambda d: d[3])
    if len(path) == 1:
        return path[0][2]
    best = None
    for a, b in itertools.pairwise(path):
        dx, dy = b[0] - a[0], b[1] - a[1]
        u = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / ((dx * dx + dy * dy) or 1.0)))
        d = math.hypot(a[0] + u * dx - x, a[1] + u * dy - y)
        if best is None or d < best[0]:
            best = (d, a[2] + u * (b[2] - a[2]))
    return best[1]


def _crossing(a, b, c, d):
    """Point (x, y) où les segments [a, b] et [c, d] se coupent ou se touchent (sommet commun : la BD TOPO
    en met un au croisement de deux niveaux), ou None (pas de contact, ou parallèles)."""
    den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
    if not den:
        return None
    t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
    u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
    eps = 1e-9
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])) if -eps <= t <= 1 + eps and -eps <= u <= 1 + eps else None


def _nearest_name(bridges, lon, lat, reach):
    """Nom du pont le plus proche de (lon, lat), à reach m au plus de sa ligne, ou None."""
    best = None
    for line, name in bridges or []:
        pts = [triangulation.local(p[0], p[1], lon, lat) for p in line]
        for (ax, ay), (bx, by) in zip(pts, pts[1:] or pts):  # distance du point (0, 0) au segment
            t = max(0.0, min(1.0, -(ax * (bx - ax) + ay * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2 or 1.0)))
            d = math.hypot(ax + t * (bx - ax), ay + t * (by - ay))
            if d <= reach and (best is None or d < best[0]):
                best = (d, name)
    return best and best[1]


class Chutes:
    """Chutes sur un pont et bords de route, détenue par web_app.App (self.chutes)."""

    def __init__(self, app=None):
        self.app = app
        self.fall_cells = {}  # maille -> tronçons BD TOPO avec leur largeur (hauteur de chute, voir fall)
        self.falls = {}  # (séquence, pont) -> hauteur de chute calculée (dict text, title) ou en cours
        self.lidar_falls = {}  # tronçon du pont -> réponse du nuage LiDAR (use_bridge_lidar)
        self.edges = {}  # (photo, largeur examinée, caméra, coupes retenues) -> chute et dévers des bords de route (voir _edges)
        self.edges_redo = {}  # repère du profil -> (clé de self.edges, calcul à refaire sans relire le terrain)
        self.manual = {}  # repère du profil -> bords recalés à la main (use_manual_edges), par côté, m depuis l'origine
        self.shoulders = {}  # repère du profil -> largeur des accotements recalés à la main (use_manual_shoulders), par côté, m depuis le bord
        self.taluses = {}  # repère du profil -> talus recalés à la main (use_manual_talus), par côté, (haut, pied) en m depuis le bord
        self.edges_asked = {}  # photo -> (largeur examinée, coupes retenues) au dernier appui sur « Profils »
        self.long_rtk = {}  # photo -> [(x, y, altitude NGF)] des photos de sa séquence alentour (_track_line)
        self.long_tracks = {}  # photo -> trajectoire de la caméra autour d'elle (_track_line), None pendant la lecture
        self.edge_zone = self.EDGE_ZONE
        self.edge_bridges = False  # profil autorisé sur les ponts (options avancées du profil, set_edge_bridges)
        self.edge_along = self.EDGE_ALONG  # coupes retenues (options avancées du profil, set_edge_along)
        self.bdtopo = {}  # (couche BD TOPO, maille) -> objets lus (voir _bdtopo)
        self.fall_error = {}  # maille -> raison du dernier échec de lecture des tronçons (dite dans le message)
        self.fall_retry = {}  # maille -> instant du nouvel essai après un échec de lecture des tronçons
        self.bdtopo_retry = {}  # (couche BD TOPO, maille) -> instant du nouvel essai après un échec
        self.fall_setting = False  # l'utilisateur accepte le réglage « Hauteur de caméra » pour la hauteur de chute

    # Hauteur de chute sur un pont (ticket #15) ---------------------------------------------
    # m au-delà du bord de la chaussée, de chaque côté : du pied du garde-corps jusqu'au fond, à
    # l'écart du tablier (le MNT, interpolé sous lui, y descend en pente douce : ticket #27)
    FALL_SIDES = (1.0, 3.0, 6.0, 10.0)
    FALL_STEP = 2.0  # m entre deux travers le long du pont (plus si le pont est long)
    FALL_REQUESTS = 6  # requêtes au plus au service d'altimétrie pour les coupes du pont (FALL_POINTS points chacune)
    FALL_DECK_TOL = 0.5  # m : terrain sous l'axe à cela près du tablier (GPS) : tablier classé sol, compris dans le MNT
    FALL_POINTS = 160  # points par requête au service d'altimétrie (longueur de l'adresse ; voir _terrain)
    FALL_MIN = 0.5  # m : en dessous, terrain non distingué du tablier (végétation, buse)
    FALL_WIDTH = 6.0  # m : largeur type d'une route d'importance inconnue (_road_width)
    # Largeur type de la chaussée (m) par importance BD TOPO, pour les bords de route (_road_width) : la largeur BD TOPO n'est
    # qu'une valeur par catégorie, pas fiable (piste P17). Valeurs prudentes choisies par l'auteur le 20/11/2026 : les médianes
    # de l'analyse fine (9 m en 1-2, 6,5 m en 3, 6 m en 4) comptaient trottoirs et gravier (P21) ; à refaire sur des largeurs
    # vérifiées à la main. ROAD_TWIN par chaussée d'une route à chaussées séparées ; 3,5 m : voie unique
    ROAD_WIDTHS, ROAD_TWIN = {"1": 7.0, "2": 7.0, "3": 6.0, "4": 5.5, "5": 3.5}, 7.0
    FALL_TOUCH = 1.0  # m : tronçons en pont bout à bout (un pont coupé en plusieurs tronçons)
    FALL_RETRY = 60.0  # s avant de refaire un calcul qui a échoué (service injoignable)
    FALL_LIDAR_REACH = 10.0  # m : dessous cherché à cette distance du tablier (DECK_REACH de src/nuage.js)
    FALL_NO_RTK = ("Hauteur de chute non calculée : la position GPS de cette séquence n'est pas vérifiée RTK. "
                   "L'altitude du tablier, tirée de l'altitude GPS de la caméra, serait fausse de plusieurs mètres.")

    def fall(self):
        """Photo prise sur un pont (BD TOPO) : hauteur de chute la plus grande sur toute la longueur du
        pont ({text, title}), son explication sans RTK vérifié, ou l'attente de son calcul ; hors d'un
        pont, chute et dévers des bords de la route (_edges, ticket #31). D'abord le nuage LiDAR HD (Nuage.bridgeFall, lu par la
        page : champ « lidar » ; use_bridge_lidar), même valeur sur tout le pont, sans GPS. Sans points classés pont, ou nuage
        illisible : tablier = altitude GPS RTK (NGF) moins hauteur de caméra, aux photos de la séquence
        prises sur le pont (la plus proche de chaque point) ; dessous : MNT LiDAR HD (RGE ALTI en
        secours), le point le plus bas en travers du pont, de 1 à 10 m au-delà du bord du tablier, des deux côtés (FALL_SIDES ;
        bord lu dans le relief si le MNT contient le tablier, sinon la demi-largeur type ; sous un tablier absent du MNT,
        celui-ci est interpolé à sa hauteur). Option « Autoriser le profil sur les ponts » (set_edge_bridges), pont ou abords
        (roads.flat_ground) : décochée, ni lecture de terrain ni profil, seulement profil_bloque (le bouton ouvre la fenêtre, qui dit
        pourquoi et propose la case) ; cochée, le profil des bords (_edges) une fois demandé, sinon ce qui précède avec profil_possible."""
        item = self.app.item or {}
        try:
            lon, lat = (float(v) for v in item["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError):
            return None
        sections = self._fall_sections(lon, lat)
        if sections is None and item.get("id") in self.edges_asked:
            why = self.fall_error.get(roads._cell(lon, lat))
            return {"text": "Bords de route\nCalcul impossible (BD TOPO injoignable{})".format(" : " + why if why else ""),
                    "title": "", "edges": True}
        if not sections or sections is roads.PENDING:
            return None
        axis = self.app._axis(item)
        sec = roads.on_bridge(sections, lon, lat, metadata.item_heading(item) if axis is None else axis)
        near = sec is not None or roads.flat_ground(sections, lon, lat)  # sur un pont, ou à ses abords (BRIDGE_FLAT_RADIUS)
        if not near:
            return self._edges(item, sections, lon, lat)
        if not self.edge_bridges:  # profil désactivé près d'un pont : la fenêtre s'ouvre sans calcul (profil_bloque), avec la case pour l'autoriser
            if sec is None:
                return {"text": "", "title": "", "profil_bloque": True, "abords": True}
            return dict(self._bridge_fall(item, sections, sec, lon, lat) or {"text": "", "title": ""}, profil_bloque=True)
        res = self._edges(item, sections, lon, lat, sec)  # option cochée : profil comme ailleurs (profile["pont"] : avertissement du graphique)
        if res is not None or sec is None:
            return res
        res = self._bridge_fall(item, sections, sec, lon, lat)  # profil pas encore demandé : la hauteur de chute reste
        return dict(res, profil_possible=True) if res else res

    def _bridge_fall(self, item, sections, sec, lon, lat):
        """Photo sur le pont sec : nom, ce qu'il franchit et hauteur de chute (voir fall)."""
        chain = self._bridge_chain(sections, sec)
        # Nom du pont (BD TOPO), et sa route : « Pont de France (D905) », sinon « Pont de la D111 »,
        # « Pont de l'A38 » (élision devant une voyelle)
        name = next((c["bridge_name"] for c in chain if c.get("bridge_name")), None) or self._named_bridge(lon, lat)
        road = next((_numero(c["name"]) for c in chain if re.match(r"[A-Z]+\d", c.get("name") or "")), None)
        of_road = road and ("Pont de l'" if road[0] in "AEIOUY" else "Pont de la ") + road
        bridge = f"{name} ({road})" if name and road else name or of_road or "Pont"
        over = self._crossed(chain, sections, lon, lat)  # « Au-dessus de l'Armançon », sous le nom
        bridge += "\n" + over if over else ""
        lidar_key = "{:.6f},{:.6f}".format(*min(p for c in chain for p in c["line"]))
        lidar = self.lidar_falls.get(lidar_key)
        if lidar is None or time.monotonic() >= lidar.get("retry_at", float("inf")):
            return {"text": bridge + "\nHauteur de chute : lecture du nuage LiDAR HD", "title": "",
                    "lidar": {"key": lidar_key, "lon": lon, "lat": lat, "chain": [list(p[:2]) for c in chain for p in c["line"]]}}
        if "text" in lidar:
            return {"text": bridge + "\n" + lidar["text"], "title": lidar["title"]}
        if self.app.quality is None:
            return {"text": bridge + "\nHauteur de chute : vérification de la position GPS en cours", "title": ""}
        if not self.app.quality.get("precise"):
            return {"text": bridge + "\n" + self.FALL_NO_RTK, "title": ""}
        camera = self._fall_camera()
        if camera is None:  # ni mesurée ni calée : le réglage, seulement si l'utilisateur l'accepte
            return {"text": bridge + "\nHauteur de chute : hauteur de caméra inconnue sur ce pont", "title": self.FALL_ASK,
                    "ask": f"Calculer avec « Hauteur de caméra » ({measures._num(self.app.tool.camera_height, 2)} m, réglage)"}
        key = (item.get("collection"), min(p for c in chain for p in c["line"]), camera)
        res = self.falls.get(key)
        if res is None or time.monotonic() >= res.get("retry_at", float("inf")):
            res = self._cache_put(self.falls, key, {"text": "Hauteur de chute : calcul en cours", "title": ""}, self.FALLS_MAX)
            self._compute_fall(key, chain, item, lon, lat)
        return {"text": bridge + "\n" + res["text"], "title": res["title"]}

    def use_bridge_lidar(self, key, answer):
        """Réponse de Nuage.bridgeFall pour le pont key (JSON) : { height, below } ; { none } : pas de points classés pont, ou
        { error } : nuage illisible (nouvel essai après FALL_RETRY s) ; dans ces deux cas, la méthode par l'altitude GPS."""
        found = json.loads(answer)
        if found.get("error"):
            self.lidar_falls[key] = {"retry_at": time.monotonic() + self.FALL_RETRY}
        elif found.get("none"):
            self.lidar_falls[key] = {}
        elif found.get("height") is None or found["height"] < self.FALL_MIN:
            self.lidar_falls[key] = {"text": "Hauteur de chute non mesurée : le terrain sous le pont ne se distingue "
                                             "pas du tablier (végétation, buse ?)", "title": ""}
        else:
            sigma = math.hypot(triangulation.LIDAR_ERROR, triangulation.LIDAR_ERROR)
            self.lidar_falls[key] = {
                "text": "Hauteur de chute max : {} m (±{} m), LiDAR".format(measures._num(found["height"], 1), measures._num(sigma, 1)),
                "title": ("Plus grande hauteur entre le tablier (points du nuage LiDAR HD classés pont) et {} sous le pont "
                          "ou à côté, jusqu'à {} m du tablier ; même valeur sur tout le pont. Au-dessus de l'eau : niveau "
                          "au relevé, pas le fond.").format("l'eau" if found["below"] == "eau" else "le sol",
                                                           measures._num(self.FALL_LIDAR_REACH, 0))}
        return self.app.status()

    # Hauteur de caméra du tablier : calée pour la séquence, sinon monture du CD21 d'après la date, sinon mesurée sur la séquence
    # vérifiée (médiane de l'altitude RTK moins le sol LiDAR, photos du pont écartées ; borne, voir camera_of). Une photo de précision déclarée n'a que sa propre hauteur, altitude moins
    # le sol sous elle : sur un pont, le fond franchi (plausible encore sur un pont bas) ; le réglage « Hauteur de caméra » prend sa
    # place, seulement si l'utilisateur l'accepte (use_fall_setting)
    FALL_ASK = ("La hauteur de caméra n'est ni calée, ni celle d'une monture connue, ni mesurée sur la séquence (précision "
                "déclarée dans la photo : sa hauteur est prise au-dessus du sol sous elle, ici le fond franchi). Le calcul peut utiliser le réglage "
                "« Hauteur de caméra » (réglage) : la hauteur de chute en dépend directement.")

    def _fall_camera(self):
        """(hauteur de caméra en m, sa source, son incertitude en m) pour le tablier, ou None (à demander) :
        calée, monture du CD21 d'après la date, puis écart RTK − sol sur la séquence (même ordre que camera_of) ; sinon le
        réglage, si l'utilisateur l'accepte."""
        h, source, sigma = self.app.camera_of(self.app.item, self.app.quality, sequence_only=True)
        if source is None and not self.fall_setting:
            return None
        return round(h, 3), {"altitude GPS": "séquence", None: "réglage"}.get(source, source), sigma

    def use_fall_setting(self):
        """Bouton de l'encadré du pont : la hauteur de chute utilise le réglage « Hauteur de caméra » (pour la session)."""
        self.fall_setting = True
        return self.app.status()

    def _fall_sections(self, lon, lat):
        """Tronçons BD TOPO de la maille du point, avec leur importance et leur nature (la largeur BD TOPO n'est plus lue :
        voir _road_width), lues ici : ceux du cœur (roads) ne les gardent pas. roads.PENDING pendant la lecture, None si la BD
        TOPO n'a pas répondu (nouvel essai FALL_RETRY s après, comme _bdtopo : une panne passagère de la Géoplateforme ne
        prive plus de bords de route jusqu'au rechargement de la page)."""
        cell = roads._cell(lon, lat)
        if cell in self.fall_cells and time.monotonic() < self.fall_retry.get(cell, float("inf")):
            return self.fall_cells[cell]
        self._cache_put(self.fall_cells, cell, roads.PENDING, self.FALL_CELLS_MAX)
        self.fall_retry.pop(cell, None)

        def done(data, error):
            out = None
            if not error:
                out = []
                for feat in (data or {}).get("features") or []:
                    props = feat.get("properties") or {}
                    out += [dict(sec, importance=str(props.get("importance") or ""), nature=props.get("nature"),
                                 bridge_name=_bridge_name(props.get("nom_collaboratif_gauche")))
                            for sec in roads.parse_sections({"features": [feat]})]
            self._cache_put(self.fall_cells, cell, out, self.FALL_CELLS_MAX)
            if error:
                self.fall_retry[cell] = time.monotonic() + self.FALL_RETRY
                self.fall_error[cell] = str(error)
            self.app.notify()

        host.fetch_json(roads.wfs_url(cell), done, timeout_ms=15000)
        return self.fall_cells[cell]

    BRIDGE_REACH = 25.0  # m au plus entre la photo et le pont nommé (bord du tablier)
    CROSS_END = 2.0  # m : contact aussi près d'un bout du pont, raccordement et non franchissement

    def _named_bridge(self, lon, lat):
        """Nom du pont le plus proche de la photo (BRIDGE_REACH m au plus) quand le tronçon ne le nomme pas
        (il porte le nom de la rue) : ouvrage « Pont » de la BD TOPO (constructions linéaires), une requête
        par maille comme les tronçons ; None sinon, pendant la lecture ou si la BD TOPO n'a pas répondu."""
        found = self._bdtopo("construction_lineaire", roads._cell(lon, lat))
        return _nearest_name(_ign_bridges({"features": found or []}), lon, lat, self.BRIDGE_REACH)

    def _bdtopo(self, layer, cell):
        """Objets GeoJSON d'une couche de la BD TOPO dans la maille (et MARGIN m autour), lus comme les
        tronçons : liste, None pendant la lecture, [] si la BD TOPO n'a pas répondu (nouvel essai FALL_RETRY s après)."""
        key = (layer, cell)
        if key not in self.bdtopo or time.monotonic() >= self.bdtopo_retry.get(key, float("inf")):
            self._cache_put(self.bdtopo, key, None, self.BDTOPO_MAX)
            self.bdtopo_retry.pop(key, None)

            def done(data, error):
                features = [] if error else (data or {}).get("features") or []
                self._cache_put(self.bdtopo, key, features, self.BDTOPO_MAX)
                if error:
                    self.bdtopo_retry[key] = time.monotonic() + self.FALL_RETRY
                if features:
                    self.app.notify()

            host.fetch_json(roads.wfs_url(cell).replace("troncon_de_route", layer), done, timeout_ms=15000)
        return self.bdtopo[key]

    def _crossed(self, chain, sections, lon, lat):
        """Ce que le pont (chain) franchit, d'après la BD TOPO : cours d'eau, sinon voies ferrées et routes
        plus basses, dont la ligne croise la sienne ; « Au-dessus de l'Armançon », « Au-dessus de la voie
        ferrée et de la D905 », « Au-dessus du canal de Bourgogne, de l'Armançon et de la Brenne » (cours d'eau sans nom omis
        s'il y en a des nommés, doublons retirés), ou None (rien trouvé, ou lecture en cours)."""
        cell, level = roads._cell(lon, lat), max(c["level"] for c in chain)
        deck = [[triangulation.local(p[0], p[1], lon, lat) for p in c["line"]] for c in chain]
        ends = [p for seg in deck for p in (seg[0], seg[-1])]
        ends = [p for p in ends if sum(math.hypot(p[0] - q[0], p[1] - q[1]) < self.FALL_TOUCH for q in ends) == 1]

        def crosses(line):  # contact avec le pont ailleurs qu'à ses bouts (routes qui s'y raccordent)
            pts = [triangulation.local(p[0], p[1], lon, lat) for p in line]
            for seg in deck:
                for a, b in itertools.pairwise(seg):
                    for c, d in itertools.pairwise(pts):
                        x = _crossing(a, b, c, d)
                        if x and all(math.hypot(x[0] - e[0], x[1] - e[1]) > self.CROSS_END for e in ends):
                            return True
            return False

        def lines(feat):
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates") or []
            return coords if geom.get("type") == "MultiLineString" else [coords]

        def below(feat):
            try:
                return int((feat.get("properties") or {}).get("position_par_rapport_au_sol") or 0) < level
            except (TypeError, ValueError):
                return True

        labels, unnamed = [], False
        for feat in self._bdtopo("troncon_hydrographique", cell) or []:
            if below(feat) and any(crosses(line) for line in lines(feat)):
                name = (feat.get("properties") or {}).get("cpx_toponyme_de_cours_d_eau")
                if name:
                    labels.append(_water_label(name))
                else:
                    unnamed = True
        if unnamed and not labels:  # cours d'eau sans nom : omis dès qu'un cours d'eau nommé est franchi
            labels.append("un cours d'eau")
        if not labels:  # cours d'eau franchi : lui seul (routes et voies ferrées des berges en plus)
            for feat in self._bdtopo("troncon_de_voie_ferree", cell) or []:
                if below(feat) and any(crosses(line) for line in lines(feat)):
                    labels.append("la voie ferrée")
            labels += [_road_label(sec["name"]) for sec in sections
                       if sec["level"] < level and sec not in chain and crosses(sec["line"])]
        labels = list(dict.fromkeys(labels))
        return "Au-dessus " + _enumerate(_of(x) for x in labels) if labels else None

    def _bridge_chain(self, sections, first):
        """Tronçons en pont bout à bout avec first : le pont entier."""
        chain = [first]
        grown = True
        while grown:
            grown = False
            ends = [p for c in chain for p in (c["line"][0], c["line"][-1])]
            for sec in sections:
                if sec["level"] > 0 and sec not in chain and any(
                        tools._metres(p, q) < self.FALL_TOUCH for p in (sec["line"][0], sec["line"][-1]) for q in ends):
                    chain.append(sec)
                    grown = True
        return chain

    def _compute_fall(self, key, chain, item, lon, lat):
        """Calcul de la hauteur de chute du pont (chain), rangé dans self.falls[key], puis notify() ; key[2] : hauteur de
        caméra (_fall_camera)."""
        camera, camera_source, camera_error = key[2]
        lines = [[triangulation.local(p[0], p[1], lon, lat) for p in c["line"]] for c in chain]
        total = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for line in lines for a, b in itertools.pairwise(line))
        # Coupes en travers du pont, de l'axe BD TOPO vers chaque côté, un point tous les EDGE_STEP m : bord du tablier cherché
        # dans le relief jusqu'à la demi-largeur type + EDGE_SEARCH m, dessous lu jusqu'à FALL_SIDES[-1] m au-delà
        cuts = []  # (largeur type / 2, distances, points (x, y) en m depuis la photo), une coupe par côté et par station
        widths = [self._road_width(c) / 2 for c in chain]
        far = max(widths) + self.EDGE_SEARCH + self.FALL_SIDES[-1]
        offsets = [k * self.EDGE_STEP for k in range(int(far / self.EDGE_STEP) + 1)]
        step = max(self.FALL_STEP, 2 * len(offsets) * total / (self.FALL_REQUESTS * self.FALL_POINTS))
        for half, line in zip(widths, lines):
            length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in itertools.pairwise(line))
            n = max(1, round(length / step))
            for k in range(n + 1):
                s = k * length / n
                (x, y), a, b = roads._at(line, s), roads._at(line, s - 1.0), roads._at(line, s + 1.0)
                t = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
                nx, ny = -(b[1] - a[1]) / t, (b[0] - a[0]) / t
                cuts += [(half, offsets, [(x + side * o * nx, y + side * o * ny) for o in offsets]) for side in (-1, 1)]
        samples = [p for _, _, pts in cuts for p in pts]
        reach = max(math.hypot(x, y) for x, y in samples) + 10.0

        def failed(reason="service injoignable", retry=True):
            self._cache_put(self.falls, key, {
                "text": f"Hauteur de chute : calcul impossible ({reason})", "title": "",
                "retry_at": time.monotonic() + self.FALL_RETRY if retry else float("inf")}, self.FALLS_MAX)
            self.app.notify()

        def got_photos(data, error):
            if error:
                return failed()
            decks = []  # (x, y, altitude du tablier) aux photos de la séquence prises sur le pont
            for feat in (data or {}).get("features") or []:
                try:
                    plon, plat = (float(v) for v in feat["geometry"]["coordinates"][:2])
                except (KeyError, TypeError, ValueError):
                    continue
                ngf = host.ngf_altitude(plon, plat, metadata.item_altitude(feat))
                if ngf is None or feat.get("collection") != item.get("collection") or \
                        roads.on_bridge(chain, plon, plat) is None:
                    continue
                rank = (feat.get("properties") or {}).get("geovisio:rank_in_collection")
                decks.append(triangulation.local(plon, plat, lon, lat) + (ngf - camera, rank if isinstance(rank, int) else 0))
            if not decks:
                return failed("pas d'altitude GPS de la séquence sur le pont")  # grille du géoïde pas encore lue ?
            self._terrain([triangulation._geographic(x, y, lon, lat) for x, y in samples],
                          lambda ground, source, error: got_ground(decks, ground, source, error))

        def got_ground(decks, ground, source, error):
            if error:
                return failed()
            best, relief, start = None, 0, 0
            for half, offs, pts in cuts:
                zs = (ground or [])[start:start + len(offs)]
                start += len(offs)
                if len(zs) < len(offs):
                    continue
                # Bord du tablier : dans le relief si le MNT le contient (tablier classé sol, petits ponts : terrain sous l'axe
                # au niveau du tablier), comme le bord d'une route ; sinon (MNT au fond franchi) la demi-largeur type
                i = None
                if zs[0] is not None and abs(zs[0] - _deck_at(decks, *pts[0])) <= self.FALL_DECK_TOL:
                    i = self._edge_border(zs, offs, half + self.EDGE_SEARCH)
                relief += i is not None
                edge = offs[i] if i is not None else half
                for d in self.FALL_SIDES:
                    k = min(range(len(offs)), key=lambda j: abs(offs[j] - (edge + d)))
                    if zs[k] is None:
                        continue
                    deck = _deck_at(decks, *pts[k])
                    if best is None or deck - zs[k] > best[0]:
                        best = (deck - zs[k], math.hypot(*pts[k]))
            if best is None:
                return failed("pas de modèle de terrain sous le pont", retry=False)
            if best[0] < self.FALL_MIN:
                self._cache_put(self.falls, key, {
                    "text": "Hauteur de chute non mesurée : le terrain sous le pont ne se distingue "
                            "pas du tablier (végétation, buse ?)", "title": ""}, self.FALLS_MAX)
                return self.app.notify()
            terrain = triangulation.RGE_ALTI_ERROR if source == "RGE ALTI" else triangulation.LIDAR_ERROR
            # Mesurée sur la séquence : tablier = altitude RTK moins (altitude RTK moins sol LiDAR) des photos voisines, le
            # biais vertical du GPS s'annule ; restent la dispersion de cette hauteur et le sol sous ces photos. Calée ou
            # réglage : l'altitude RTK elle-même compte (VERIFIED_ACCURACY), avec l'incertitude de la hauteur
            if camera_source == "séquence":
                sigma = math.hypot(camera_error, triangulation.LIDAR_ERROR, terrain)
            else:
                sigma = math.hypot(precision.VERIFIED_ACCURACY, camera_error, terrain)
            self._cache_put(self.falls, key, {
                "text": f"Hauteur de chute max : {measures._num(best[0], 1)} m (±{measures._num(sigma, 1)} m), RTK",
                "title": ("Plus grande hauteur entre le tablier (altitude GPS RTK moins hauteur de caméra) et le "
                          "terrain sous le pont ({}), le long des deux bords jusqu'à {} m de la chaussée, à {} m de la photo. Bords "
                          "du tablier : {}. Au-dessus de l'eau : niveau au relevé, pas le fond. Hauteur de caméra : {} m ({}).").format(
                    source, measures._num(self.FALL_SIDES[-1], 0), measures._num(best[1], 0),
                    f"trouvés dans le relief (tablier compris dans le modèle de terrain) sur {relief} coupes sur {len(cuts)}"
                    if relief else "demi-largeur type de la route de part et d'autre de l'axe BD TOPO (tablier absent du modèle "
                    "de terrain)", measures._num(camera, 2),
                    {"séquence": "écart RTK − sol LiDAR, médiane de la séquence", "calée": "calée pour la séquence",
                     "monture": "véhicule du CD21 d'après la date", "réglage": "réglage « Hauteur de caméra »"}[camera_source])},
                self.FALLS_MAX)
            self.app.notify()

        host.fetch_json(metadata.search_url(lon, lat, reach, 100, item.get("collection"), host.api_url), got_photos)

    # Hauteur de chute et dévers des bords de route, hors pont (ticket #31) -----------------------
    # Calcul lancé seulement par le bouton « Profils » de la page (request_edges), pour la photo
    # affichée. Travers de part et d'autre de la route, à EDGE_ALONG m de la photo le long du tronçon,
    # depuis la caméra (séquence vérifiée RTK ; sinon l'axe BD TOPO) ;
    # chute et dévers jusqu'à edge_zone m du milieu de la chaussée (réglette de la page, _edge_falls) ; terrain MNT LiDAR HD (RGE ALTI en secours). Bord : rupture de
    # pente du terrain (EDGE_BREAK), sinon la médiane des travers voisins (EDGE_CONSENSUS), sinon la demi-largeur
    # type (_road_width). Référence : le terrain au bord, pas l'altitude GPS.
    EDGE_ZONE = 10.0  # m examinés par défaut de part et d'autre du milieu de la chaussée (réglette ; 20/11/2026, auteur)
    EDGE_ZONE_MIN = 1.0  # m au-delà du bord examinés au moins, réglette plus courte que la demi-largeur de la chaussée
    EDGE_ALONG = (-10.0, -5.0, 0.0, 5.0, 10.0)  # m le long de la route, depuis la photo (toutes les coupes ; set_edge_along en retient)
    EDGE_WINDOW = 2.0  # m en travers : pente lue entre deux points au moins aussi écartés (bruit du MNT ±5 cm)
    EDGE_TALUS = 0.10  # pente vers le bas (sur EDGE_WINDOW m) d'une descente : en dessous, plat
    # Talus : de son haut (le bord de la plateforme, sans le plat qui le précède) à son pied, une seule pente d'ensemble, calculée
    # comme la chute (hauteur / distance). Découpé en deux parties (« talus » puis « paroi » si elle est très raide) quand deux droites
    # ajustées aux points du terrain, et non des pentes locales (bruit du MNT), rendent une rupture nette entre deux pentes
    TALUS_RAPPORT = 2.0  # la partie raide a au moins cette fois la pente de l'autre
    TALUS_MIN_HAUT = 1.0  # m : dénivelé d'au moins, de chaque partie (un accotement en pente douce de moins n'est pas une partie)
    TALUS_MIN_PART = 0.25  # et au moins cette part de la hauteur du talus (un accotement ou un pied court n'est pas une partie)
    TALUS_MIN_LONG = 2.0  # m : longueur horizontale d'au moins, de chaque partie (EDGE_WINDOW)
    TALUS_GAIN = 0.75  # écart quadratique de deux droites au plus cette part de celui d'une seule droite (bruit : 0,9 et plus)
    TALUS_SIGMAS = 3.0  # écart des pentes ajustées d'au moins ce nombre de fois leur incertitude (issue des résidus)
    TALUS_PAROI = 1.0  # pente (100 %, 45°) d'une partie à partir de laquelle on l'appelle « paroi », et non « talus »
    EDGE_FLAT = 0.05  # m : pied du talus, et point le plus bas de la chute, le plus proche du bord à cela près du plus bas
    EDGE_STEP = 0.5  # m entre deux points du profil, de l'origine jusqu'où la chute peut être lue (_edge_profiles)
    EDGE_SEARCH = 3.0  # m au-delà du bord BD TOPO où la rupture de pente est encore cherchée
    EDGE_BREAK = 0.08  # écart de pente sur 1 m à celle de la chaussée sous l'origine : bord (bombement : ~0,05)
    EDGE_HOLD = 3  # pas consécutifs où l'écart doit tenir : un seul pas de 1 m tient du bruit du MNT (±5 cm)
    EDGE_NEAR = 1.5  # m : pas de bord plus près de l'origine (le véhicule occupe sa voie ; demi-voie sur l'axe)
    EDGES_REDO_MAX = 50  # profils gardés avec leur terrain, pour use_manual_edges sans relecture
    FALL_CELLS_MAX = 200
    BDTOPO_MAX = 300
    EDGES_MAX = 100
    FALLS_MAX = 200
    LONG_TRACKS_MAX = 200
    LONG_RTK_MAX = 200

    @staticmethod
    def _cache_put(cache, key, value, limit):
        """Range value dans cache sous key en évitant le dépassement de limit (ordre LRU/FIFO)."""
        cache.pop(key, None)
        cache[key] = value
        while len(cache) > limit:
            cache.pop(next(iter(cache)))
        return value
    EDGE_RISE = 1.0  # m : terrain remonté d'autant au-dessus du bord (talus, butte) : lecture arrêtée, derrière n'est pas une chute
    # Dévers du talus au-delà (56°) : paroi quasi verticale (mur, enrochement), écrite sans pourcentage. Le MNT adoucit les
    # parois (un mur de 2 m y fait 100 à 200 %) et le pas de 0,5 m plafonne à 400 % : le chiffre serait une fausse précision
    WALL_SLOPE = 1.5
    # Chaussées séparées (autoroute, voie express : un tronçon BD TOPO par sens, ticket #34) : tronçon de même nom, au sol,
    # parallèle (TWIN_ANGLE° près), son axe à TWIN_MIN à TWIN_REACH m de celui de la photo en travers ; de son côté, la
    # plateforme va jusqu'au bord extérieur de l'autre chaussée (séparateur de chaussée, ou terre-plein central, compris)
    TWIN_MIN, TWIN_REACH, TWIN_ANGLE = 4.0, 40.0, 30.0
    TWIN_LENGTHWISE = 2.0  # m : axe de l'autre chaussée en travers du point, pas au bout d'un tronçon décalé le long
    TWIN_SEARCH = 6.0  # m de plus où le bord extérieur de l'autre chaussée est cherché (largeurs BD TOPO souvent trop
    # faibles sur ces routes : 5 m pour deux voies)
    # Marche du terrain (bordure, séparateur surélevé ou en creux) : au moins STEP_Z m sur un pas de EDGE_STEP m, et encore
    # STEP_HOLD m sur trois pas (pas un seul point du MNT qui saute, ±5 cm)
    STEP_Z, STEP_HOLD = 0.05, 0.04
    STEP_SHARP = 0.5  # après un bombement, pas voisins d'une marche : moins de la moitié de son saut (_edge_step)
    SEPARATOR_WIDTH = (0.5, 10.0)  # m : largeurs possibles d'un séparateur de chaussée trouvé dans le relief
    SEPARATOR_NEAR = 4.0  # m au plus entre son milieu et celui que donne la BD TOPO
    # Profil en long : terrain sur ±LONG_REACH m le long du tronçon, tous les LONG_STEP m ; pente moyenne (moindres carrés)
    # et la plus forte sur LONG_WINDOW m
    LONG_REACH, LONG_STEP, LONG_WINDOW = 50, 2, 10
    LONG_JUNCTION = 30.0  # m : repères de carrefour avec la même voie plus proches : un seul carrefour (îlot séparateur)
    # m le long de la route : carrefour avec une voie nommée aussi près de la photo, bords signalés peu sûrs (la chaussée
    # s'y élargit, le bord n'y est pas continu : pas de bonne réponse, D16 d946f2cf-cddc-4476-a414-35aee429c05a, auteur,
    # 20/11/2026) ; les travers vont jusqu'à 10 m (EDGE_ALONG), la voie qui arrive a quelques mètres de large
    JUNCTION_NEAR = 12.0
    # Creux du profil en long : le MNT n'a pas les ponts (fond franchi), et le tronçon BD TOPO en pont est souvent plus court
    # que la brèche, ou absent ; une route ne plonge pas de plus de DIP_SLOPE (15 % au plus), le terrain qui le fait est sous
    # un ouvrage, comblé d'un bord à l'autre (_bridged)
    DIP_SLOPE = 0.2
    # Tablier : enveloppe haute du terrain, cordes de DIP_SPAN m au plus (le fond d'un creux plus large n'est pas un pont) ;
    # gardée là où elle passe à plus de DIP_TOL m du terrain et recouvre un pont de la route ou une plongée de DIP_SLOPE
    DIP_SPAN, DIP_TOL = 40.0, 0.1
    # Tablier d'un pont de la BD TOPO (_deck), dans l'ordre : altitudes RTK des photos de la séquence situées sur le pont (altitude NGF
    # moins l'écart RTK − sol de la séquence, à RTK_LATERAL m au plus de l'axe, 2 photos au moins) ; sinon la droite entre le terrain
    # lu à BRIDGE_MARGIN m hors de chaque bout (même au-delà de la fenêtre : BRIDGE_READS, lu à part) ; sinon, un bout illisible, le tablier
    # prolongé à la pente des BRIDGE_APPROACH m d'approche de l'autre
    BRIDGE_MARGIN, BRIDGE_APPROACH, RTK_LATERAL, RTK_MIN = 3.0, 20.0, 8.0, 2
    EDGE_CONSENSUS = 3.0  # m : bord (ou séparateur) d'un travers plus loin de la médiane des autres : ramené à elle
    # Bombement (piste P16) : rupture à CROWN_NEAR m au plus de l'axe BD TOPO, suivie d'une pente de CROWN_SLOPE au plus qui
    # tient sur CROWN_HOLD m : sommet du bombement ou changement de dévers d'une voie à l'autre, pas le bord (_edge_border) ;
    # chaussée de CROWN_WIDTH m au moins (largeur type : deux voies possibles ; sur une voie unique, le bord peut être près de
    # l'axe) ; le bord est alors cherché CROWN_SEARCH m plus loin (chaussées plus larges que leur type : D70
    # 229abfcd-868c-4eca-bfc1-3979ca94d28f, 9,3 m)
    CROWN_NEAR, CROWN_SLOPE, CROWN_HOLD, CROWN_WIDTH, CROWN_SEARCH = 1.25, 0.10, 1.5, 4.0, 3.0
    # Séparateur étroit sans marches (glissières dos à dos, muret : le MNT n'en garde que l'assise) : pic de 1 ou 2 points au
    # moins PEAK_Z m au-dessus des points voisins, au même endroit (PEAK_SPREAD m près) sur PEAK_TRAVERS travers au moins
    PEAK_Z, PEAK_SPREAD, PEAK_TRAVERS, PEAK_HALF = 0.04, 1.0, 2, 0.4

    def set_edge_zone(self, metres):
        """Réglette du bouton « Profils » : distance (m) examinée de part et d'autre du milieu de la chaussée au prochain appui
        (le résultat déjà affiché reste celui de sa largeur)."""
        self.edge_zone = float(metres)
        self.app.notify()

    def set_edge_along(self, alongs):
        """Options avancées du profil : coupes retenues (JSON : liste de distances le long de la route, parmi EDGE_ALONG), au
        prochain calcul (request_edges). La coupe de la photo (0) est toujours gardée ; une distance inconnue : ValueError.
        Les coupes écartées ne sont ni lues ni dessinées, et n'entrent dans aucun résultat (bords, plateforme, dévers, chute,
        talus) : une seule méthode de calcul, avec moins de travers."""
        wanted = {float(v) for v in json.loads(alongs)}
        if wanted - set(self.EDGE_ALONG):
            raise ValueError(f"coupe inconnue : {sorted(wanted - set(self.EDGE_ALONG))}")
        self.edge_along = tuple(a for a in self.EDGE_ALONG if a == 0.0 or a in wanted)
        self.app.notify()

    def set_edge_bridges(self, allowed):
        """Option « Autoriser le profil sur les ponts » (décochée par défaut) : sur un pont (tronçon BD TOPO en pont à roads.BRIDGE_REACH m, dans
        le sens de la séquence) et à ses abords (roads.BRIDGE_FLAT_RADIUS m, roads.flat_ground), le profil des bords n'est calculé que si elle est
        cochée, comme ailleurs ; le résultat porte alors profile["pont"] (avertissement du graphique)."""
        self.edge_bridges = bool(allowed)
        self.app.notify()

    def request_edges(self):
        """Bouton « Profils » : calcul pour la photo affichée, la largeur de la réglette et les coupes retenues (voir _edges)."""
        if self.app.item:
            self.edges_asked[self.app.item.get("id")] = (self.edge_zone, self.edge_along)
            self.app.notify()

    def edges_ready(self):
        """Le bouton « Profils » aurait un effet : photo affichée, pas déjà calculée à cette largeur et avec ces coupes."""
        return bool(self.app.item) and self.edges_asked.get(self.app.item.get("id")) != (self.edge_zone, self.edge_along)

    def _edges(self, item, sections, lon, lat, deck=None):
        """Photo hors pont (ou sur le pont deck, option « Autoriser le profil sur les ponts », set_edge_bridges) où le bouton « Profils » a été pressé : chute et dévers des deux bords de la route
        la plus proche (roads.MAX_DISTANCE m au plus), {text, title, edges}, l'attente du calcul ou sa raison
        d'échouer ; None sans appui sur le bouton pour cette photo."""
        asked = self.edges_asked.get(item.get("id"))
        if asked is None:
            return None
        zone, along = asked

        def told(text):
            return {"text": "Bords de route\n" + text, "title": "", "edges": True}

        # Tronçons des mailles voisines aussi (±LONG_REACH m et plus) : la route prolongée (_chained) sort de la maille de la
        # photo ; doublons (un tronçon lu dans deux mailles) fusionnés
        reach = self.LONG_REACH + 10.0
        dlon, dlat = triangulation.deg_box(lat, reach)
        merged, seen = [], set()
        for cell in {roads._cell(lon + i * dlon, lat + j * dlat) for i in (-1, 0, 1) for j in (-1, 0, 1)}:
            corner = (cell[0] * roads.CELL + 1e-9, cell[1] * roads.CELL + 1e-9)
            more = sections if cell == roads._cell(lon, lat) else self._fall_sections(*corner)
            if more is roads.PENDING:
                return told("Calcul en cours")
            for sec in more or []:
                tag = (sec.get("name"), sec.get("level"), tuple(sec["line"][0]), tuple(sec["line"][-1]))
                if tag not in seen:
                    seen.add(tag)
                    merged.append(sec)
        sections = merged

        # Route de la photo : le tronçon au sol le plus proche parmi ceux orientés comme la route parcourue (à ROAD_TURN°
        # près, sens de la trajectoire de la caméra au droit de la photo, sinon son cap) ; à un carrefour, la voie qui
        # croise peut passer plus près ; aucun ainsi orienté : le plus proche
        track = self.long_tracks.get(item.get("id"))
        heading = metadata.item_heading(item)
        if track and len(track) >= 2:
            k0 = track.index((0.0, 0.0))
            p, q = track[max(0, k0 - 1)], track[min(len(track) - 1, k0 + 1)]
            heading = math.degrees(math.atan2(q[0] - p[0], q[1] - p[1]))
        near, aligned, on_deck = None, None, None
        deck_tag = deck and (deck.get("name"), deck.get("level"), tuple(deck["line"][0]), tuple(deck["line"][-1]))
        for sec in sections:
            is_deck = bool(deck) and (sec.get("name"), sec.get("level"), tuple(sec["line"][0]), tuple(sec["line"][-1])) == deck_tag
            if sec.get("level", 0) != 0 and not is_deck:
                continue  # pont ou tunnel (sauf celui de la photo, quand le profil sur les ponts est autorisé)
            line = [triangulation.local(p[0], p[1], lon, lat) for p in sec["line"]]
            d, s = roads.project(line, 0.0, 0.0)
            if d > roads.MAX_DISTANCE:
                continue
            a, b = roads._at(line, s - roads.TANGENT), roads._at(line, s + roads.TANGENT)
            course = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))
            if is_deck:
                on_deck = (d, s, line, sec)
            if near is None or d < near[0]:
                near = (d, s, line, sec)
            if (heading is None or roads._axis_diff(course, heading) <= self.ROAD_TURN) and (aligned is None or d < aligned[0]):
                aligned = (d, s, line, sec)
        near = on_deck or aligned or near  # sur un pont, la route est le pont, pas la voie franchie dessous
        if near is None:
            return told(f"Pas de route de la BD TOPO à moins de {measures._num(roads.MAX_DISTANCE, 0)} m de la photo")
        _, s, line, sec = near
        deck_line = line
        line, ends, works = self._chained(line, sec, sections, lon, lat)  # prolongé par les tronçons voisins de la même route
        if on_deck:
            works.append((sec["level"], deck_line[0], deck_line[-1]))  # le pont de la photo est un ouvrage de la route (tablier du profil en long)
        s = roads.project(line, 0.0, 0.0)[1]
        # Autres chaussées possibles (voir TWIN_REACH) : [(tronçon en mètres locaux, largeur)], vérifiées travers par
        # travers (_compute_edges) : un tronçon voisin de la même chaussée, dans son prolongement, n'en est pas une
        twin = []
        for other in sections:
            if other is sec or other.get("level", 0) != 0 or not sec.get("name") or other.get("name") != sec.get("name"):
                continue
            other_line = [triangulation.local(p[0], p[1], lon, lat) for p in other["line"]]
            if roads.project(other_line, 0.0, 0.0)[0] <= self.TWIN_REACH:
                twin.append((other_line, self._road_width(other)))
        camera = bool(self.app.quality and self.app.quality.get("precise"))  # position RTK : profils depuis la caméra
        key = (item.get("id"), zone, camera, along)
        res = self.edges.get(key)
        if res is None or time.monotonic() >= res.get("retry_at", float("inf")):
            track = self._track_line(item, lon, lat)  # profil en long le long de la trajectoire de la caméra
            if track is None:
                return told("Calcul en cours")
            if track is False:  # pas de repli silencieux sur l'axe BD TOPO : nouvel essai plus tard
                res = self._cache_put(self.edges, key, {"text": "Calcul impossible (service injoignable)", "title": "",
                                                        "retry_at": time.monotonic() + self.FALL_RETRY}, self.EDGES_MAX)
            else:
                res = self._cache_put(self.edges, key, {"text": "Calcul en cours", "title": ""}, self.EDGES_MAX)
                self._compute_edges(key, line, s, self._road_width(sec), metadata.item_heading(item), lon, lat, twin, track,
                                    (ends, sec.get("name"), works), self.long_rtk.get(item.get("id"), []))
        road = sec.get("name") if re.match(r"[A-Z]+\d", sec.get("name") or "") else None
        profile = res.get("profile")
        if profile:  # eau de la BD TOPO sur le travers de la photo (lue à part : None pendant la lecture)
            profile = dict(profile, eau=self._water_across(res["frame"], lon, lat),
                           pont=bool(on_deck) or roads.flat_ground(sections, lon, lat))  # sur un pont ou à ses abords (BRIDGE_FLAT_RADIUS)
            if profile.get("en_long"):  # fond sous les ponts : eau ou terrain (lu à part comme l'eau du travers)
                profile["en_long"] = dict(profile["en_long"], ouvrages=[
                    dict(o, fond=self._bottom_under(line, s, profile["avant"], o["de"], o["a"], lon, lat)) if o.get("relief") else o
                    for o in profile["en_long"]["ouvrages"]])
        return {"text": "Bords de route" + (f" ({road})" if road else "") + "\n" + res["text"],
                "title": res["title"], "edges": True, "profile": profile, "road": road}

    def _road_width(self, sec):
        """Largeur type de la chaussée du tronçon sec (m) d'après sa catégorie BD TOPO (ROAD_WIDTHS, ROAD_TWIN), pas d'après sa
        largeur BD TOPO (piste P17)."""
        if sec.get("nature") in ("Route à 2 chaussées", "Type autoroutier"):
            return self.ROAD_TWIN
        return self.ROAD_WIDTHS.get(sec.get("importance") or "", self.FALL_WIDTH)

    ROAD_TURN = 45.0  # degrés au plus entre le tronçon de la photo et la route parcourue (_edges)
    CHAIN_TURN = 60.0  # degrés de déviation au plus d'un tronçon à l'autre en prolongeant la route
    CHAIN_REACH, CHAIN_TOUCH = 60.0, 2.0  # m ajoutés au plus de chaque côté ; bouts de tronçons qui se touchent

    def _bridge_spans(self, works, along_of):
        """Ponts de la route [(de, à)] le long d'elle (d croissant) : tronçons en pont de ses ouvrages (works), ceux qui se touchent
        (à CHAIN_TOUCH m près) réunis en un seul pont ; seules leurs extrémités comptent (le tablier est une droite ou les photos)."""
        spans = sorted(sorted((along_of(a), along_of(b))) for level, a, b in works if level > 0)
        merged = []
        for lo, hi in spans:
            if merged and lo <= merged[-1][1] + self.CHAIN_TOUCH:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        return [(lo, hi) for lo, hi in merged]

    def _bridge_reads(self, spans, lengthwise):
        """Distances d (m le long de la route) du terrain à lire en plus de la fenêtre, pour les ponts qui y entrent : à BRIDGE_MARGIN m
        hors de chaque bout et, de là, tous les 10 m sur BRIDGE_APPROACH m (pente de l'approche si le bout est illisible), hors de ce
        que la fenêtre lit déjà."""
        covered = (lengthwise[0], lengthwise[-1]) if lengthwise else None
        out = []
        for lo, hi in spans:
            if lo > self.LONG_REACH or hi < -self.LONG_REACH:
                continue
            for end, way in ((lo - self.BRIDGE_MARGIN, -1), (hi + self.BRIDGE_MARGIN, 1)):
                for k in range(int(self.BRIDGE_APPROACH // 10) + 1):
                    d = round(end + way * 10 * k, 2)
                    if not (covered and covered[0] <= d <= covered[1]) and d not in out:
                        out.append(d)
        return out[:24]

    def _ground_at(self, d, pts, extra):
        """Altitude du terrain à la distance d : lue à part (extra, _bridge_reads) ou interpolée entre deux points voisins de la
        fenêtre (pts) ; None s'il n'y en a pas (hors de la fenêtre, trou de lecture)."""
        if round(d, 2) in extra:
            return extra[round(d, 2)]
        for (d0, z0), (d1, z1) in itertools.pairwise(pts):
            if d0 <= d <= d1:
                return z0 + (z1 - z0) * (d - d0) / (d1 - d0) if 0 < d1 - d0 <= 2 * self.LONG_STEP + 1e-6 else None
        return None

    def _deck(self, lo, hi, pts, extra, rtk):
        """Tablier du pont (lo, hi) : (de, à, altitude de d, source) ou None sans aucun bout lisible. Sources, par ordre de préférence :
        « rtk » (RTK_MIN photos au moins sur le pont, rtk : [(d, altitude du sol sous la caméra)] : altitudes jointes de l'une à
        l'autre, raccordées au terrain lu à BRIDGE_MARGIN m hors de chaque bout), « droite » (droite entre ces deux terrains), « pente »
        (un seul bout lisible : tablier prolongé à la pente des BRIDGE_APPROACH m d'approche)."""
        m = self.BRIDGE_MARGIN
        za, zb = self._ground_at(lo - m, pts, extra), self._ground_at(hi + m, pts, extra)
        on = sorted({(round(d, 1), z) for d, z in rtk if lo <= d <= hi})
        anchors, source = None, None
        if len(on) >= self.RTK_MIN:
            anchors, source = ([(lo - m, za)] if za is not None else []) + on + ([(hi + m, zb)] if zb is not None else []), "rtk"
        elif za is not None and zb is not None:
            anchors, source = [(lo - m, za), (hi + m, zb)], "droite"
        if anchors:
            def level(d):
                if d <= anchors[0][0]:
                    return anchors[0][1]
                for (d0, z0), (d1, z1) in itertools.pairwise(anchors):
                    if d <= d1:
                        return z0 + (z1 - z0) * (d - d0) / ((d1 - d0) or 1.0)
                return anchors[-1][1]
            return lo - m, hi + m, level, source
        for end, z0, way in ((lo - m, za, 1), (hi + m, zb, -1)):  # un seul bout lisible : pente de son approche, prolongée sur le pont
            if z0 is None:
                continue
            near = [(d, z) for d, z in sorted(list(pts) + list(extra.items())) if 0 <= -way * (d - end) <= self.BRIDGE_APPROACH]
            if len(near) < 3:
                continue
            md, mz = sum(d for d, _ in near) / len(near), sum(z for _, z in near) / len(near)
            slope = sum((d - md) * (z - mz) for d, z in near) / (sum((d - md) ** 2 for d, _ in near) or 1.0)
            level = lambda d, end=end, z0=z0, slope=slope: z0 + slope * (d - end)
            return (end, hi + m, level, "pente") if way == 1 else (lo - m, end, level, "pente")
        return None

    def _bridged(self, pts, bridges=()):
        """Profil en long [(d, z)] sans ses creux (le MNT n'a pas les ponts : il donne le fond franchi).
        1. Enveloppe haute du terrain par des cordes de DIP_SPAN m au plus : là où elle passe à plus de DIP_TOL m au-dessus,
        un creux, dont les bouts (le terrain touche la corde) sont les culées ; gardé s'il recouvre un pont de la route
        (bridges : [(de, à)], souvent plus court que la brèche) ou une plongée de plus de DIP_SLOPE d'un point au suivant
        (pont absent de la BD TOPO).
        2. Plongée de plus de DIP_SLOPE qui reste : droite du bord jusqu'au point où le terrain revient au niveau de la route
        (pas plus bas que DIP_SLOPE depuis le bord), poussé jusqu'en haut de la remontée ; dans les deux sens, un creux
        ouvert au bout du profil (pas d'autre bord) y est coupé.
        Rend (profil, [(de, à)] des creux comblés)."""
        slope, out, dips = self.DIP_SLOPE, list(pts), []
        top = [(z, None) for _, z in out]  # plus haute corde au-dessus de chaque point : (altitude, (bout, bout))
        for i, (da, za) in enumerate(out):
            for j in range(i + 2, len(out)):
                db, zb = out[j]
                if db - da > self.DIP_SPAN:
                    break
                for k in range(i + 1, j):
                    z = za + (zb - za) * (out[k][0] - da) / (db - da)
                    if z > top[k][0]:
                        top[k] = (z, (i, j))
        lift = [t - z for (t, _), (_, z) in zip(top, out)]
        steep = lambda a, b: abs(out[b][1] - out[a][1]) > slope * (out[b][0] - out[a][0])
        k = 1
        while k < len(out) - 1:
            if lift[k] <= self.DIP_TOL:
                k += 1
                continue
            core = k
            while k < len(out) - 1 and lift[k] > self.DIP_TOL:
                k += 1
            # creux : la corde la plus haute au-dessus de son point le plus profond, d'une culée (appui) à l'autre
            deep = max(range(core, k), key=lambda m: lift[m])
            a, b = top[deep][1]
            # appuis rapprochés tant que le point suivant est sur la corde (à DIP_TOL près) : la route, pas encore le creux
            def on(m, a, b, pts=out):
                return pts[m][1] >= (pts[a][1] + (pts[b][1] - pts[a][1]) * (pts[m][0] - pts[a][0])
                                      / (pts[b][0] - pts[a][0])) - self.DIP_TOL
            while a + 1 < deep and on(a + 1, a, b):
                a += 1
            while b - 1 > deep and on(b - 1, a, b):
                b -= 1
            lo, hi = out[a][0], out[b][0]
            if any(b0 <= hi and b1 >= lo for b0, b1 in bridges) or any(steep(m, m + 1) for m in range(a, b)):
                (da, za), (db, zb) = out[a], out[b]
                out = out[:a + 1] + [(d, za + (zb - za) * (d - da) / (db - da)) for d, _ in out[a + 1:b]] + out[b:]
                lift[a:b] = [0.0] * (b - a)
                dips.append((lo, hi))
                k = max(k, b)
        for rev in (False, True):
            if rev:
                out = [(-d, v) for d, v in reversed(out)]
            k = 0
            while k < len(out) - 1:
                (da, za), (db, zb) = out[k], out[k + 1]
                if za - zb <= slope * (db - da):
                    k += 1
                    continue
                j = next((j for j in range(k + 2, len(out)) if out[j][1] >= za - slope * (out[j][0] - da)), None)
                if j is None:
                    out = out[:k + 1]
                    break
                while j < len(out) - 1 and out[j + 1][1] - out[j][1] > slope * (out[j + 1][0] - out[j][0]):
                    j += 1
                d1, z1 = out[j]
                out = out[:k + 1] + [(d, za + (z1 - za) * (d - da) / (d1 - da)) for d, _ in out[k + 1:j]] + out[j:]
                dips.append((-d1, -da) if rev else (da, d1))
                k = j
            if rev:
                out = [(-d, v) for d, v in reversed(out)]
        return out, dips

    def _chained(self, line, sec, sections, lon, lat):
        """Ligne du tronçon de la photo (mètres locaux) prolongée à chaque bout par les tronçons au sol de la même route
        (même nom) qui s'y raccordent, jusqu'à CHAIN_REACH m de plus : le profil en long et les travers ne s'arrêtent pas
        au bout du tronçon. Un seul voisin pris par bout (le premier trouvé) ; sans nom ou sans voisin, la ligne telle quelle.
        Rend aussi les points remarquables de cette route : [(point, "fin" ou "carrefour", voies nommées qui s'y raccordent)],
        « fin » au bout de la ligne prolongée (la route s'arrête, ou continue sous un autre nom), « carrefour » là où une
        voie carrossable nommée (numéro ou nom, pas une simple nature ; roads.parse_sections) s'y raccorde sans
        l'interrompre. Les tronçons en pont ou en tunnel de la route en font partie : leurs bouts sont rendus à part,
        [(niveau, bout, bout)] (le MNT y est le fond franchi ou le dessus du tunnel, pas la chaussée)."""
        touch = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1]) <= self.CHAIN_TOUCH
        if not sec.get("name"):
            return line, [], []
        others = [[triangulation.local(p[0], p[1], lon, lat) for p in o["line"]] for o in sections
                  if o is not sec and o.get("name") == sec["name"]]
        levels = [o.get("level", 0) for o in sections if o is not sec and o.get("name") == sec["name"]]
        works = []  # ouvrages de la route : (niveau, bout, bout)
        foreign = [(o.get("name") or "", [triangulation.local(p[0], p[1], lon, lat) for p in (o["line"][0], o["line"][-1])])
                   for o in sections if o.get("level", 0) == 0 and o.get("name") != sec["name"] and o.get("drivable")]
        joints = [line[0], line[-1]]  # bouts des tronçons de la route mis bout à bout
        out = list(line)
        for at_end in (True, False):
            added, used = 0.0, set()
            while added < self.CHAIN_REACH:
                tip, back = (out[-1], out[-2]) if at_end else (out[0], out[1])
                way = (tip[0] - back[0], tip[1] - back[1])  # sens de la route en sortant par ce bout
                # le tronçon qui la continue le plus dans l'alignement (à un nœud, plusieurs tronçons du même nom peuvent
                # partir : l'autre branche d'une intersection, un pont…), à moins de CHAIN_TURN° de déviation
                best = None
                for k, o in enumerate(others):
                    if k in used or not (touch(o[0], tip) or touch(o[-1], tip)):
                        continue
                    o = o if touch(o[0], tip) else o[::-1]  # part du bout touché
                    v = (o[1][0] - o[0][0], o[1][1] - o[0][1])
                    turn = (way[0] * v[0] + way[1] * v[1]) / ((math.hypot(*way) * math.hypot(*v)) or 1.0)
                    if turn >= math.cos(math.radians(self.CHAIN_TURN)) and (best is None or turn > best[0]):
                        best = (turn, k, o)
                if best is None:
                    break
                _, k, o = best
                used.add(k)
                if levels[k]:
                    works.append((levels[k], o[0], o[-1]))
                joints.append(o[-1])
                o = o[1:]
                added += sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip([tip] + o, o))
                out = out + o if at_end else o[::-1] + out
        ends = []
        for j in joints:
            names = sorted({n for n, tips in foreign if n and n not in _WAY_KINDS and any(touch(t, j) for t in tips)})
            if touch(j, out[0]) or touch(j, out[-1]):  # bout de la ligne prolongée : la route s'arrête là
                ends.append((j, "fin", names))
            elif names:
                ends.append((j, "carrefour", names))
        return out, ends, works

    WATER_REACH = 45.0  # m de part et d'autre de l'origine du travers où l'eau de la BD TOPO est cherchée

    @staticmethod
    def _water_kept(props):
        """Objet d'eau de la BD TOPO à garder : ni souterrain ni fictif (tronçon à travers un lac)."""
        try:
            return int(props.get("position_par_rapport_au_sol") or 0) >= 0 and not props.get("fictif")
        except (TypeError, ValueError):
            return not props.get("fictif")

    def _bottom_under(self, line, s, forward, lo, hi, lon, lat):
        """Ce que le LiDAR donne sous le pont (lo, hi) de la route : « eau » si un cours d'eau ou une surface d'eau de la BD TOPO
        croise la route entre ses bouts, « sec » sinon ; None pendant la lecture de la BD TOPO."""
        cell = roads._cell(lon, lat)
        lines, surfaces = self._bdtopo("troncon_hydrographique", cell), self._bdtopo("surface_hydrographique", cell)
        if lines is None or surfaces is None:
            return None
        steps = max(1, math.ceil((hi - lo) / 2.0))
        road = [roads._at(line, s + (1 if forward else -1) * (lo + (hi - lo) * k / steps)) for k in range(steps + 1)]
        for feat in lines + surfaces:
            props, geom = feat.get("properties") or {}, feat.get("geometry") or {}
            if not self._water_kept(props):
                continue
            coords = geom.get("coordinates") or []
            kind = geom.get("type")
            rings = ([coords] if kind == "LineString" else coords if kind in ("MultiLineString", "Polygon")
                     else [r for poly in coords for r in poly] if kind == "MultiPolygon" else [])
            for ring in rings:
                pts = [triangulation.local(q[0], q[1], lon, lat) for q in ring]
                if any(_crossing(a, b, c, d) for a, b in itertools.pairwise(road) for c, d in itertools.pairwise(pts)):
                    return "eau"
        return "sec"

    def _water_across(self, frame, lon, lat):
        """Eau de la BD TOPO sur le travers de la photo (frame : origine et unité vers la droite, mètres locaux) : cours
        d'eau croisés ({"x", "nom", "nature"}) et plans ou surfaces d'eau traversés ({"de", "a", "nature"}), en m vers la
        droite ; None pendant la lecture. Souterrains et tronçons fictifs (à travers un lac) écartés. Une surface qui
        recouvre un bout du travers (lac plus large que WATER_REACH) est fermée à ce bout."""
        ox, oy, rx, ry = frame
        a, b = (ox - self.WATER_REACH * rx, oy - self.WATER_REACH * ry), (ox + self.WATER_REACH * rx, oy + self.WATER_REACH * ry)
        cell = roads._cell(lon, lat)
        lines, surfaces = self._bdtopo("troncon_hydrographique", cell), self._bdtopo("surface_hydrographique", cell)
        if lines is None or surfaces is None:
            return None
        across = lambda p: round((p[0] - ox) * rx + (p[1] - oy) * ry, 1)

        kept = self._water_kept

        def cuts(ring):  # abscisses où le travers coupe la ligne (ou l'anneau) ring, en lon, lat
            pts = [triangulation.local(q[0], q[1], lon, lat) for q in ring]
            return [across(x) for c, d in itertools.pairwise(pts) for x in [_crossing(a, b, c, d)] if x]

        def inside(p, rings):  # point p (mètres locaux) dans la surface, anneaux en lon, lat (règle pair-impair)
            odd = False
            for ring in rings:
                pts = [triangulation.local(q[0], q[1], lon, lat) for q in ring]
                for c, d in itertools.pairwise(pts):
                    if (c[1] > p[1]) != (d[1] > p[1]) and p[0] < c[0] + (p[1] - c[1]) / (d[1] - c[1]) * (d[0] - c[0]):
                        odd = not odd
            return odd

        out = []
        for feat in lines:
            props, geom = feat.get("properties") or {}, feat.get("geometry") or {}
            if not kept(props):
                continue
            coords = geom.get("coordinates") or []
            for line in coords if geom.get("type") == "MultiLineString" else [coords]:
                for x in cuts(line):
                    out.append({"x": x, "nom": props.get("cpx_toponyme_de_cours_d_eau"), "nature": props.get("nature")})
        for feat in surfaces:
            props, geom = feat.get("properties") or {}, feat.get("geometry") or {}
            if not kept(props):
                continue
            coords = geom.get("coordinates") or []
            rings = [ring for poly in (coords if geom.get("type") == "MultiPolygon" else [coords]) for ring in poly]
            xs = sorted(x for ring in rings for x in cuts(ring))
            # un bout du travers dans l'eau (plan d'eau qui dépasse la portée) : la traversée seule se ferme à ce bout
            reach = round(self.WATER_REACH, 1)
            if inside(a, rings):
                xs.insert(0, -reach)
            if inside(b, rings):
                xs.append(reach)
            out += [{"de": xs[k], "a": xs[k + 1], "nature": props.get("nature")} for k in range(0, len(xs) - 1, 2)]
        return out

    def _track_line(self, item, lon, lat):
        """Trajectoire de la caméra autour de la photo : positions des photos de la même séquence, de rangs qui se suivent
        (un trou d'une photo admis), en mètres locaux, dans le sens de la photo, la photo à (0, 0) ; [] si moins de 3
        photos ou rang inconnu (profil en long sur l'axe BD TOPO) ; None pendant la lecture ; False si Panoramax n'a pas
        répondu (relue à l'appel suivant)."""
        key = item.get("id")
        if self.long_tracks.get(key, False) is not False:
            return self.long_tracks[key]
        self._cache_put(self.long_tracks, key, None, self.LONG_TRACKS_MAX)
        seq, rank0 = item.get("collection"), (item.get("properties") or {}).get("geovisio:rank_in_collection")

        def done(data, error):
            out = []
            if not error:  # altitudes RTK des photos de la séquence (tablier des ponts) : lues avec la trajectoire, sans autre requête
                found = {}
                for feat in [item] + list((data or {}).get("features") or []):
                    try:
                        if feat.get("collection") == seq:
                            plon, plat = (float(v) for v in feat["geometry"]["coordinates"][:2])
                            ngf = host.ngf_altitude(plon, plat, metadata.item_altitude(feat))
                            if ngf is not None:
                                found[feat.get("id")] = (*triangulation.local(plon, plat, lon, lat), ngf)
                    except (KeyError, TypeError, ValueError):
                        continue
                self._cache_put(self.long_rtk, key, list(found.values()), self.LONG_RTK_MAX)
            if not error and seq is not None and isinstance(rank0, int):
                at = {rank0: (0.0, 0.0)}
                for feat in (data or {}).get("features") or []:
                    rank = (feat.get("properties") or {}).get("geovisio:rank_in_collection")
                    try:
                        if feat.get("collection") == seq and isinstance(rank, int) and rank != rank0:
                            at[rank] = triangulation.local(*(float(v) for v in feat["geometry"]["coordinates"][:2]), lon, lat)
                    except (KeyError, TypeError, ValueError):
                        continue
                ranks = [rank0]
                for step in (1, -1):  # de proche en proche, un trou d'une photo admis
                    r = rank0
                    while True:
                        r = next((r + step * g for g in (1, 2) if r + step * g in at), None)
                        if r is None:
                            break
                        ranks.append(r)
                ranks.sort()
                out = [at[r] for r in ranks]
                heading, k = metadata.item_heading(item), ranks.index(rank0)
                if len(out) >= 3 and heading is not None:
                    a, b = out[max(0, k - 1)], out[min(len(out) - 1, k + 1)]
                    if abs((math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) - heading + 180) % 360 - 180) > 90:
                        out = out[::-1]  # dans le sens de la photo
                else:
                    out = []
            self._cache_put(self.long_tracks, key, False if error else out, self.LONG_TRACKS_MAX)
            self.app.notify()

        host.fetch_json(metadata.search_url(lon, lat, self.LONG_REACH + 15, 100, seq, host.api_url), done)
        return None

    def _compute_edges(self, key, line, s, width, heading, lon, lat, twin=None, track=None, ends=None, rtk=()):
        """Calcul des bords (voir _edges), rangé dans self.edges[key], puis notify() ; twin : autre chaussée
        (tronçon, largeur) d'une route à chaussées séparées, ou None ; rtk : [(x, y, altitude NGF)] des photos de la séquence
        (_track_line), dont l'altitude RTK donne le tablier des ponts (_deck). Étapes : travers à lire (_edge_profiles), profil en
        long (_long_samples), puis, le terrain lu, bords et séparateurs (_edge_reads) et chutes et dévers (_edge_falls)."""
        if ends is None:
            ends = ([], None, [])
        _, zone, camera, *kept = key  # clé de _edges ; sans 4e élément (appel direct), toutes les coupes
        along = kept[0] if kept else tuple(self.EDGE_ALONG)  # coupes retenues (set_edge_along)
        x, y, nx, ny = self._line_frame(line, s)
        shift = -(x * nx + y * ny) if camera else 0.0  # origine à gauche de l'axe (m) : la caméra est en (0, 0)
        a, b = roads._at(line, s - roads.TANGENT), roads._at(line, s + roads.TANGENT)
        course = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))  # sens du tronçon
        forward = heading is None or abs((course - heading + 180) % 360 - 180) <= 90
        sides = (("droit", -1), ("gauche", 1)) if forward else (("droit", 1), ("gauche", -1))
        # Repère du travers de la photo pour l'analyse fine (src/nuage.js) : son origine et le point à 1 m à droite
        right = dict(sides)["droit"]
        across0 = (x + shift * nx, y + shift * ny, right * nx, right * ny)  # pour l'eau de la BD TOPO (_water_across)
        frame0 = [triangulation._geographic(x + shift * nx + k * right * nx, y + shift * ny + k * right * ny, lon, lat)
                  for k in (0, 1)]
        frame_key = tuple(tuple(round(v, 8) for v in p) for p in frame0)
        profiles, samples = self._edge_profiles(line, s, (width or self.FALL_WIDTH) / 2, zone, shift, sides, twin, along)
        lengthwise, long_samples, followed = self._long_samples(line, s, shift, forward, track)
        samples += long_samples

        def along_of(p):  # distance d'une fin de tronçon le long de la route BD TOPO (la caméra a pu couper le carrefour)
            return (1 if forward else -1) * (roads.project(line, p[0], p[1])[1] - s)

        # Terrain aux bouts des ponts, hors de la fenêtre (le pont peut être plus long qu'elle), lu à la suite du profil en long
        ahead, length = (1 if forward else -1), sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in itertools.pairwise(line))
        reads = [d for d in self._bridge_reads(self._bridge_spans(ends[2], along_of), lengthwise) if 0 <= s + ahead * d <= length]
        for d in reads:
            px, py, qx, qy = self._line_frame(line, s + ahead * d)
            samples.append((px + shift * qx, py + shift * qy))
        # Photos de la séquence sur la route : altitude du sol sous elles (RTK moins l'écart RTK − sol de la séquence), si vérifiée
        quality = getattr(self.app, "quality", None) or {}
        gap = quality["height"] if quality.get("precise") and quality.get("lidar") is True and quality.get("height") is not None else None
        on_road = [(along_of((x, y)), z - gap) for x, y, z in rtk if gap is not None and roads.project(line, x, y)[0] <= self.RTK_LATERAL]

        def got_ground(ground, source, error):
            if self.edges_asked.get(key[0], (zone, along)) != (zone, along):  # réglette ou coupes changées depuis : lecture périmée, jetée (refaite si le choix revient)
                self.edges.pop(key, None)
                return self.app.notify()
            if error or not source:
                self._cache_put(self.edges, key, {"text": "Calcul impossible ({})".format(
                    "service injoignable" if error else "pas de modèle de terrain ici"), "title": "",
                    "retry_at": time.monotonic() + self.FALL_RETRY if error else float("inf")}, self.EDGES_MAX)
                return self.app.notify()
            self._cache_put(self.edges_redo, frame_key, (key, lambda: got_ground(ground, source, None)),
                            self.EDGES_REDO_MAX)
            manual = self.manual.get(frame_key, {})  # bords recalés à la main (use_manual_edges) : priment
            shoulders = {side: {"largeur": self.shoulders.get(frame_key, {}).get(side, self.SHOULDER_DEFAULT),
                                "manuel": side in self.shoulders.get(frame_key, {})} for side in ("gauche", "droit")}
            # Profil en long (derniers points lus) : pente moyenne, montée > 0 dans le sens de la photo, et la plus forte
            tail = len(ground) - len(reads)  # le terrain des bouts de ponts est lu après le profil en long
            pts = [(d, v) for d, v in zip(lengthwise, ground[tail - len(lengthwise):tail]) if v is not None] if lengthwise else []
            grade = self._long_profile(pts, ends, along_of, followed, {round(d, 2): v for d, v in zip(reads, ground[tail:]) if v is not None},
                                       on_road)
            deck = self._deck_under(grade)  # photo sur un tablier relevé par le RTK : le terrain du travers est celui du fond franchi
            read, twins = self._edge_reads(profiles, ground, sides, manual)
            if deck:  # bords à la largeur type (hypothèse), sauf ceux recalés à la main ; chutes et dévers non mesurés (voir _deck_under)
                for r in read:
                    if r[1] not in manual:
                        r[5], r[10] = None, False
            found, borders, stops, drawn = self._edge_falls(read, sides, manual, zone, self.taluses.get(frame_key, {}))
            if deck:
                found, stops = {name: [None, None] for name in found}, {name: [] for name in stops}
                for entry in drawn:
                    entry["arret"] = None
            terrain = triangulation.RGE_ALTI_ERROR if source == "RGE ALTI" else triangulation.LIDAR_ERROR
            sigma = math.hypot(terrain, terrain)  # deux altitudes du même MNT
            origin = "la caméra" if camera else "l'axe BD TOPO"
            lines, seen, shown = self._edges_sides(sides, borders, found, stops, drawn, twins, sigma, origin)
            junction = self._junction_near(ends, along_of)
            self._cache_put(self.edges, key, {
                "frame": across0,
                "profile": {"origine": "caméra" if camera else "axe", "source": source, "erreur": round(sigma, 2),
                            "repere": [[round(v, 8) for v in p] for p in frame0],
                            "avant": forward,  # le_long > 0 des travers : sens de la photo (True) ou sens contraire (G5, tracé sur la carte)
                            "axe": round(-shift * right, 2),  # axe de la chaussée de la photo, en m vers la droite
                            "zone": zone, "coupes": list(along), "fenetre": self.EDGE_WINDOW, "remontee": self.EDGE_RISE, "profils": drawn,
                            "plateforme": platform_slope(drawn, min(PLATFORM_MIN_CROSSINGS, len(along))) if source == triangulation.LIDAR_NAME and not deck else None,  # RGE ALTI trop imprécis ; sur un tablier, le terrain n'est pas la plateforme
                            **({"tablier": deck} if deck else {}),
                            "manuel": sorted(manual),  # côtés dont le bord a été recalé à la main
                            "accotements": shoulders,  # largeur depuis le bord de chaussée (repère dessiné, sans effet sur les mesures)
                            "talus_manuels": sorted(self.taluses.get(frame_key, {})),  # côtés dont le talus a été recalé (use_manual_talus)
                            "resultats": shown, "arrets": {name: sorted(v)[len(v) // 2] for name, v in stops.items() if v},
                            "en_long": grade, "carrefour": junction},
                "text": (self._junction_text(junction) + "\n" if junction else "") + (self.DECK_TEXT if deck else "\n".join(lines) or f"Aucun bord ne descend de {measures._num(self.FALL_MIN, 1)} m ou plus jusqu'à {measures._num(zone, 0)} m du milieu de la chaussée") + ("\nPente en long : {} de {} % sur {} m{}".format(
                        "montée" if grade["pente"] >= 0 else "descente", measures._num(abs(grade["pente"]), 1),
                        measures._num(grade["points"][-1][0] - grade["points"][0][0], 0),
                        ", jusqu'à {} % sur {} m".format(measures._num(abs(grade["max"][0]), 1), self.LONG_WINDOW)
                        if grade["max"] else "") if grade else ""),
                "title": self._edges_title(source, origin, zone, seen, along)}, self.EDGES_MAX)
            self.app.notify()

        self._terrain([triangulation._geographic(x, y, lon, lat) for x, y in samples], got_ground)

    DECK_TEXT = "Sur le tablier : chutes et dévers non mesurés (voir la hauteur de chute du pont)"

    @staticmethod
    def _deck_under(grade):
        """Tablier sur lequel est prise la photo, d'après le profil en long (grade, _long_profile) : {z, source, de, a}, ou None.
        Un pont du profil en long qui couvre d = 0 (la photo, ou l'axe sous elle) et dont le tablier vient du RTK des photos
        (source « rtk » : altitude mesurée, non déduite du terrain). Un tablier en « droite » ou « pente » (déduit du terrain
        des abords), un pont qui ne couvre pas d = 0 (abords) ou l'absence de profil en long : None, le travers est dessiné comme
        ailleurs. z : altitude du tablier sous la photo, lue sur les points du profil en long (le tablier y remplace le fond)."""
        if not grade:
            return None
        bridge = next((o for o in grade["ouvrages"] if o["type"] == "pont" and o.get("tablier") == "rtk" and o["de"] <= 0 <= o["a"]), None)
        pts = grade["points"]
        if bridge is None or not pts or not pts[0][0] <= 0 <= pts[-1][0]:
            return None
        for (d0, z0), (d1, z1) in itertools.pairwise(pts):
            if d0 <= 0 <= d1:
                z = z0 + (z1 - z0) * (0 - d0) / ((d1 - d0) or 1.0)
                return {"z": round(z, 2), "source": "rtk", "de": bridge["de"], "a": bridge["a"]}
        return None

    @staticmethod
    def _line_frame(line, at):
        """Point de l'axe et normale à gauche du sens du tronçon, à l'abscisse at : (x, y, nx, ny)."""
        (x, y), p, q = roads._at(line, at), roads._at(line, at - 1.0), roads._at(line, at + 1.0)
        t = math.hypot(q[0] - p[0], q[1] - p[1]) or 1.0
        return x, y, -(q[1] - p[1]) / t, (q[0] - p[0]) / t

    def _twin_across(self, twin, x, y, nx, ny, along_x, along_y):
        """Axe de l'autre chaussée (twin, voir _compute_edges) sur le travers du point (x, y) de l'axe : (décalage en m le
        long de la normale, demi-largeur) de la plus proche, ou None (pas d'autre chaussée, pas parallèle, pas en travers,
        trop près ou trop loin)."""
        best = None
        for other, other_width in twin or []:
            _, s2 = roads.project(other, x, y)
            (qx, qy), p, q = roads._at(other, s2), roads._at(other, s2 - 1.0), roads._at(other, s2 + 1.0)
            t = math.hypot(q[0] - p[0], q[1] - p[1]) or 1.0
            cos = abs(((q[0] - p[0]) * along_x + (q[1] - p[1]) * along_y) / t)
            offset = (qx - x) * nx + (qy - y) * ny
            lengthwise = abs((qx - x) * along_x + (qy - y) * along_y)  # bout d'un tronçon dans le prolongement
            if (cos >= math.cos(math.radians(self.TWIN_ANGLE)) and lengthwise <= self.TWIN_LENGTHWISE
                    and self.TWIN_MIN <= abs(offset) <= self.TWIN_REACH and (best is None or abs(offset) < abs(best[0]))):
                best = (offset, (other_width or self.FALL_WIDTH) / 2)
        return best

    def _edge_profiles(self, line, s, half, zone, shift, sides, twin, along_all=None):
        """Travers à lire (along_all, par défaut EDGE_ALONG), de chaque côté : (profils [(le long, côté, bord BD TOPO depuis l'origine, distances
        depuis l'origine, axe de l'autre chaussée, séparateur BD TOPO, portée, axe de la chaussée ou None)], points à lire
        (m, repère de la photo))."""
        profiles = []
        samples = []
        for along in along_all or self.EDGE_ALONG:
            # shortcut: _at borne aux bouts de la ligne prolongée (_chained) : au-delà, les travers s'y superposent
            x, y, nx, ny = self._line_frame(line, s + along)
            other = self._twin_across(twin, x, y, nx, ny, ny, -nx)  # sens du tronçon : normale tournée d'un quart de tour à droite
            for name, sign in sides:
                guess = max(self.EDGE_NEAR, half - sign * shift)
                beyond, between = 0.0, None  # autre chaussée de ce côté : bord cherché au-delà de son axe (m depuis
                # l'origine) ; séparateur de chaussée d'après la BD TOPO, du bord de la chaussée de la photo à celui de l'autre
                if other and other[0] * sign > 0:
                    beyond = sign * other[0] - sign * shift
                    if beyond - other[1] > guess:
                        between = (guess, beyond - other[1])
                    guess = beyond + other[1]
                reach = guess + self.EDGE_SEARCH + (self.TWIN_SEARCH if beyond else 0)  # bord cherché jusque-là
                # axe BD TOPO de la chaussée de la photo, en m depuis l'origine de ce côté (négatif : de l'autre côté) ; s'il est
                # de ce côté, un bombement peut prolonger la recherche de CROWN_SEARCH m : pas de EDGE_STEP m jusque-là aussi
                axis = -sign * shift if 2 * half >= self.CROWN_WIDTH else None
                fine = reach + (self.CROWN_SEARCH if axis is not None and axis > 0 else 0)
                # au pas de EDGE_STEP m (résolution du MNT LiDAR HD) jusqu'où la chute peut être lue (_edge_falls : zone m du
                # milieu de la chaussée, le bord de ce côté avant fine, l'autre à l'origine ou au-delà : zone + fine / 2 au plus),
                # EDGE_ZONE_MIN m au moins au-delà de fine. Avant le 20/11/2026 : 16 points au-delà de fine, espacés de zone / 16
                # (1,9 m à 30 m : dévers du talus faussé)
                far = max(fine + self.EDGE_ZONE_MIN, zone + fine / 2)
                offsets = [k * self.EDGE_STEP for k in range(int(far / self.EDGE_STEP + 1e-6) + 1)]
                profiles.append((along, name, guess, offsets, beyond, between, reach, axis))
                samples += [(x + (shift + sign * o) * nx, y + (shift + sign * o) * ny) for o in offsets]
        return profiles, samples

    def _long_samples(self, line, s, shift, forward, track):
        """Profil en long, d > 0 dans le sens de la photo : le long de la trajectoire de la caméra (track, _track_line : là
        où elle a roulé, sol sous elle) ; sans elle, sur l'axe BD TOPO prolongé par les tronçons voisins (_chained), à la
        même distance de l'axe que l'origine (l'axe peut s'écarter de la voie de quelques mètres) ; borné aux bouts.
        Rend (distances d, points à lire, ce qui a été suivi)."""
        samples = []
        if track and len(track) >= 3:
            k0 = track.index((0.0, 0.0))
            cum = [0.0]
            for p, q in itertools.pairwise(track):
                cum.append(cum[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
            cum = [c - cum[k0] for c in cum]
            lengthwise = [d for d in range(-self.LONG_REACH, self.LONG_REACH + 1, self.LONG_STEP) if cum[0] <= d <= cum[-1]]
            for d in lengthwise:
                j = max(1, next((j for j in range(1, len(cum)) if cum[j] >= d), len(cum) - 1))
                t = (d - cum[j - 1]) / ((cum[j] - cum[j - 1]) or 1.0)
                (x0, y0), (x1, y1) = track[j - 1][:2], track[j][:2]
                samples.append((x0 + t * (x1 - x0), y0 + t * (y1 - y0)))
            return lengthwise, samples, "trajectoire de la caméra"
        ahead = 1 if forward else -1
        length = sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in itertools.pairwise(line))
        lengthwise = [d for d in range(-self.LONG_REACH, self.LONG_REACH + 1, self.LONG_STEP) if 0 <= s + ahead * d <= length]
        for d in lengthwise:
            px, py, qx, qy = self._line_frame(line, s + ahead * d)
            samples.append((px + shift * qx, py + shift * qy))
        return lengthwise, samples, "axe BD TOPO"

    @staticmethod
    def _edge_slope(z, offsets, i, span):
        """Pente vers le bas en s'éloignant, de i au premier point à span m au moins (None sans altitude)."""
        j = next((j for j in range(i + 1, len(offsets)) if offsets[j] - offsets[i] >= span - 1e-6), None)
        return None if j is None or z[i] is None or z[j] is None else (z[i] - z[j]) / (offsets[j] - offsets[i])

    def _edge_step(self, z, offsets, i, sharp=False):
        """Marche du terrain juste après le point i (voir STEP_Z) : +1 en montant, -1 en descendant, 0 sinon. sharp : plus
        abrupte que les pas voisins (STEP_SHARP), pour la recherche dans l'autre voie après un bombement (_edge_border) : une
        pente soutenue de plus de 10 % (dévers en courbe) ou un défaut de la chaussée y fait aussi 5 cm par pas sans être le
        bord. Pas ailleurs : bordures et séparateurs, adoucis par le MNT, ne sont pas nets (piste P16)."""
        if i < 1 or i + 2 >= len(offsets) or offsets[i + 1] - offsets[i] > self.EDGE_STEP + 1e-6:
            return 0
        if None in (z[i - 1], z[i], z[i + 1], z[i + 2]):
            return 0
        jump, held = z[i + 1] - z[i], z[i + 2] - z[i - 1]
        if sharp and max(abs(z[i] - z[i - 1]), abs(z[i + 2] - z[i + 1])) >= self.STEP_SHARP * abs(jump):
            return 0
        if abs(jump) >= self.STEP_Z and abs(held) >= self.STEP_HOLD and jump * held > 0:
            return 1 if jump > 0 else -1
        return 0

    def _edge_border(self, z, offsets, reach, beyond=0.0, axis=None):
        """Indice du bord : premier point, à EDGE_NEAR m au moins de l'origine (chaussées séparées : au-delà de
        l'axe de l'autre chaussée, à beyond m), d'où la pente sur 1 m s'écarte de plus de EDGE_BREAK de celle de
        la chaussée sous l'origine (ou sous l'axe de l'autre), dans le même sens sur EDGE_HOLD pas, ou d'où le
        terrain marque une marche (bordure, accotement plus bas : STEP_Z), jusqu'à reach m ; sinon None (le bord BD
        TOPO). La pente sur 1 m voit la rupture jusqu'à 1 m avant elle : le bord avance d'un pas tant que la pente de
        ce pas reste celle de la chaussée (à EDGE_BREAK près), soit le dernier point de la chaussée (0,5 m plus tôt
        sinon : piste P7 de docs/analyses/pistes-profil.md).
        Bombement (piste P16) : une rupture à CROWN_NEAR m au plus de l'axe BD TOPO (axis, m depuis l'origine de ce côté),
        suivie d'une pente de chaussée (voir _crown_slope), est le sommet du bombement ou le changement de dévers d'une
        voie à l'autre, que la recherche franchit depuis la caméra : la pente qui suit devient la référence, une seule
        fois, et le bord est cherché CROWN_SEARCH m plus loin ; sans autre rupture ensuite, le bord est cette première rupture."""
        slope = self._edge_slope
        start = min(range(len(offsets)), key=lambda k: abs(offsets[k] - beyond))
        road = slope(z, offsets, start, 1.0)
        crown = None  # rupture prise pour un bombement : le bord si aucune autre ne suit
        i = start
        while i + 1 < len(offsets):
            i += 1
            if road is None or offsets[i] > reach:
                break
            if offsets[i] < max(self.EDGE_NEAR, beyond) - 1e-6:
                continue
            d = [slope(z, offsets, k, 1.0) for k in range(i, i + self.EDGE_HOLD)]
            if self._edge_step(z, offsets, i, sharp=crown is not None):
                # marche : une pente de plus de 10 % sur un pas en fait une aussi (bombement prononcé, D70
                # 229abfcd-868c-4eca-bfc1-3979ca94d28f)
                j = i
            elif None not in d and (all(v - road > self.EDGE_BREAK for v in d) or all(road - v > self.EDGE_BREAK for v in d)):
                # dans la fenêtre de 1 m, un point au plus encore sur la chaussée (pas de EDGE_STEP m)
                j = i + 1
                if not (j < len(offsets) and offsets[j] - offsets[i] <= self.EDGE_STEP + 1e-6 and offsets[j] <= reach
                        and z[i] is not None and z[j] is not None
                        and abs((z[i] - z[j]) / (offsets[j] - offsets[i]) - road) <= self.EDGE_BREAK):
                    j = i
            else:
                continue
            after = (self._crown_slope(z, offsets, j, reach)
                     if crown is None and axis is not None and abs(offsets[j] - axis) <= self.CROWN_NEAR + 1e-6 else None)
            if after is None:
                return j
            crown, (i, road) = j, after
            reach += self.CROWN_SEARCH
            i -= 1  # reprise au premier point après le bombement
        return crown

    def _crown_slope(self, z, offsets, j, reach):
        """Après une rupture au point j : (indice du point à EDGE_STEP m au-delà, sa pente sur 1 m) si la pente y est une
        pente de chaussée (CROWN_SLOPE au plus) qui tient à EDGE_BREAK près sur CROWN_HOLD m, avant reach ; sinon None."""
        k0 = next((k for k in range(j + 1, len(offsets)) if offsets[k] - offsets[j] >= self.EDGE_STEP - 1e-6), None)
        if k0 is None or offsets[k0] + self.CROWN_HOLD > reach + 1e-6:
            return None
        s0 = self._edge_slope(z, offsets, k0, 1.0)
        if s0 is None or abs(s0) > self.CROWN_SLOPE:
            return None
        for k in range(k0 + 1, len(offsets)):
            if offsets[k] + 1.0 > offsets[k0] + self.CROWN_HOLD + 1e-6:
                break
            s = self._edge_slope(z, offsets, k, 1.0)
            if s is None or abs(s - s0) > self.EDGE_BREAK:
                return None
        return k0, s0

    def _edge_peaks(self, z, offsets, between, beyond):
        """Pics étroits (voir PEAK_Z) avant l'axe de l'autre chaussée, à SEPARATOR_NEAR m au plus du milieu BD TOPO
        du séparateur : leurs positions en m depuis l'origine."""
        mid, out = (between[0] + between[1]) / 2, []
        for k in range(1, len(offsets) - 2):
            if offsets[k] >= beyond or abs(offsets[k] - mid) > self.SEPARATOR_NEAR:
                continue
            if offsets[k + 1] - offsets[k] > self.EDGE_STEP + 1e-6 or None in z[k - 1:k + 3]:
                continue
            if z[k] - z[k - 1] >= self.PEAK_Z and z[k] - z[k + 1] >= self.PEAK_Z:
                out.append(offsets[k])
            elif (abs(z[k + 1] - z[k]) < self.PEAK_Z and z[k] - z[k - 1] >= self.PEAK_Z
                  and z[k + 1] - z[k + 2] >= self.PEAK_Z):  # deux points de large
                out.append((offsets[k] + offsets[k + 1]) / 2)
        return out

    def _edge_separator(self, z, offsets, between, beyond):
        """Séparateur de chaussée trouvé dans le relief : (début, fin) en m depuis l'origine, entre deux marches de
        sens contraires (surélevé : montée puis descente ; en creux : l'inverse), avant l'axe de l'autre chaussée,
        large de SEPARATOR_WIDTH, au milieu le plus proche de celui de la BD TOPO (between, SEPARATOR_NEAR m au
        plus) ; None sinon."""
        steps = []  # (m depuis l'origine, sens), une seule par suite de marches de même sens
        for i in range(len(offsets)):
            if offsets[i] >= beyond:
                break
            k = self._edge_step(z, offsets, i)
            if k and not (steps and steps[-1][1] == k and offsets[i] - steps[-1][2] <= self.EDGE_STEP + 1e-6):
                steps.append((offsets[i] + self.EDGE_STEP / 2, k, offsets[i]))
            elif k:
                steps[-1] = steps[-1][:2] + (offsets[i],)
        mid, best = (between[0] + between[1]) / 2, None
        for (a, ka, _), (b, kb, _) in itertools.pairwise(steps):
            if ka == kb or not self.SEPARATOR_WIDTH[0] <= b - a <= self.SEPARATOR_WIDTH[1]:
                continue
            gap = abs((a + b) / 2 - mid)
            if gap <= self.SEPARATOR_NEAR and (best is None or gap < best[0]):
                best = (gap, a, b)
        return best and best[1:]

    def _edge_reads(self, profiles, ground, sides, manual):
        """Bord et séparateur de chaque travers lus sur le terrain (ground, dans l'ordre des profils) : 1er passage travers par
        travers, puis, côté par côté, ceux qui s'écartent de la médiane des travers trouvés dans le relief (une marche dans
        l'autre chaussée, un bord flou) y sont ramenés, comme ceux sans rupture de pente (bord d'après les travers
        voisins, pas trouvé dans leur relief) ; bord recalé à la main (manual) : il l'emporte. Rend (lectures [le
        long, côté, bord BD TOPO, distances, altitudes, indice du bord, séparateur, son origine, pics, axe de l'autre
        chaussée, bord ramené à la médiane], nombre de travers par côté où l'autre chaussée est comprise)."""
        twins = {name: 0 for name, _ in sides}  # côté -> travers où l'autre chaussée est comprise
        read = []
        start = 0
        for along, name, guess, offsets, beyond, between, reach, axis in profiles:
            z = ground[start:start + len(offsets)]
            start += len(offsets)
            if z[0] is None:
                continue
            twins[name] += beyond > 0
            found_sep = between and self._edge_separator(z, offsets, between, beyond)
            i = self._edge_border(z, offsets, reach, beyond, axis)
            read.append([along, name, guess, offsets, z, i, found_sep or between, "marches" if found_sep else None,
                         self._edge_peaks(z, offsets, between, beyond) if between else [], beyond, False])
        for name, _ in sides:
            mine = [r for r in read if r[1] == name]
            edges = sorted(r[3][r[5]] for r in mine if r[5] is not None)
            seps = [r[6] for r in mine if r[7]]
            if not seps:  # pas de séparateur à deux marches : un pic étroit qui revient d'un travers à l'autre
                tops = sorted(p for r in mine for p in r[8])
                groups = [[q for q in tops if abs(q - p) <= self.PEAK_SPREAD] for p in tops]
                group = max(groups, key=len, default=[])
                if len({r[0] for r in mine if any(abs(q - p) <= self.PEAK_SPREAD for q in group for p in r[8])}) >= self.PEAK_TRAVERS:
                    top = group[len(group) // 2]
                    seps = [(top - self.PEAK_HALF, top + self.PEAK_HALF)]
                    for r in mine:
                        if r[6]:
                            r[6], r[7] = seps[0], "bosse"
            med = edges[(len(edges) - 1) // 2] if len(edges) >= 3 else None  # médiane basse : le bord le plus proche
            sep_med = [sorted(v[k] for v in seps)[len(seps) // 2] for k in (0, 1)] if seps else None
            for r in mine:
                if med is not None and (r[5] is None or abs(r[3][r[5]] - med) > self.EDGE_CONSENSUS):
                    r[5], r[10] = min(range(len(r[3])), key=lambda k: abs(r[3][k] - med)), True
                if sep_med and r[6] and (not r[7] or max(abs(r[6][k] - sep_med[k]) for k in (0, 1)) > self.EDGE_CONSENSUS):
                    r[6], r[7] = sep_med, "marches"
                if name in manual:  # bord recalé à la main : il remplace celui du relief
                    r[5] = min(range(len(r[3])), key=lambda k: abs(r[3][k] - manual[name]))
        return read, twins

    def _edge_falls(self, read, sides, manual, zone, taluses=None):
        """Chute et dévers de chaque côté depuis les bords lus (_edge_reads), jusqu'à zone m du milieu de la chaussée (entre
        les deux bords du travers), soit zone moins la demi-largeur au-delà du bord, EDGE_ZONE_MIN m au moins. Rend (côté ->
        [(chute, à m du bord, bout du profil, travers), (dévers : pente moyenne du talus (médiane des travers), haut du talus
        à m du bord, travers, pied du talus à m du bord, hauteur du talus, ses deux parties s'il a une rupture nette de pente)], bords [(m depuis l'origine, relief, d'après les travers voisins)], côté -> distances au
        bord où le terrain remonte de EDGE_RISE, profils pour le graphique de la page (bouton « Graphiques »)). manual : côté ->
        bord recalé à la main (m depuis l'origine), qui remplace celui du relief. taluses : côté -> (haut, pied) du talus recalé à
        la main (use_manual_talus), m depuis le bord : il remplace le talus calculé, lu sur le travers de ce dernier (à défaut,
        celui de la chute) entre ces deux points ; sans effet sans talus calculé ni chute de ce côté."""
        taluses = taluses or {}
        ground = {}  # (côté, travers) -> (altitudes, distances au bord) jusqu'à la portée lue, avant l'arrêt du terrain qui remonte
        found = {name: [None, None] for name, _ in sides}
        candidates = {name: [] for name, _ in sides}  # talus de chaque travers
        borders = {name: [] for name, _ in sides}
        stops = {name: [] for name, _ in sides}
        drawn = []
        def edge_of(r):  # bord du travers r, m depuis l'origine (main, sinon relief, sinon largeur type)
            k = r[5] if r[5] is not None else min(range(len(r[3])), key=lambda j: abs(r[3][j] - r[2]))
            return manual.get(r[1], r[3][k])
        edges_at = {(r[0], r[1]): edge_of(r) for r in read}
        for along, name, guess, offsets, z, i, between, sep_relief, _, beyond, moved in read:
            relief = i is not None and not moved  # trouvé dans le relief de ce travers, pas ramené à la médiane des autres
            if i is None:
                i = min(range(len(offsets)), key=lambda k: abs(offsets[k] - guess))
            borders[name].append((offsets[i], relief, moved))
            entry = {"le_long": along, "cote": name, "bord": round(manual.get(name, offsets[i]), 2), "relief": relief,
                     "voisins": moved, "manuel": name in manual, "arret": None,
                     "separateur": [round(v, 2) for v in between] if between else None,
                     "autre_axe": round(beyond, 2) if beyond else None,  # axe de l'autre chaussée, m depuis l'origine
                     "separateur_relief": sep_relief if between else None,  # "marches", "bosse" ou None (BD TOPO)
                     "points": [[round(o, 2), round(v, 2)] for o, v in zip(offsets, z) if v is not None]}
            drawn.append(entry)
            # jusqu'à zone m du milieu de la chaussée : au-delà du bord, zone moins sa demi-largeur (l'autre bord absent : l'origine)
            other = next((edge for (a, n), edge in edges_at.items() if a == along and n != name), 0.0)
            past = max(self.EDGE_ZONE_MIN, zone - (edges_at[(along, name)] + other) / 2)
            kept = [k for k in range(i, len(offsets)) if offsets[k] - offsets[i] <= past + 1e-6]
            zz, oo = [z[k] for k in kept], [offsets[k] - offsets[i] for k in kept]
            if zz[0] is None:
                continue
            ground[(name, along)] = (zz, oo)
            # Terrain qui remonte de EDGE_RISE au-dessus du bord : lecture arrêtée (on ne passe pas la butte)
            cut = next((k for k, v in enumerate(zz) if v is not None and v - zz[0] >= self.EDGE_RISE), None)
            end = oo[-1]  # bout du profil : le terrain y descend peut-être encore
            if cut is not None:
                stops[name].append(oo[cut])
                entry["arret"] = round(offsets[i] + oo[cut], 2)
                zz, oo, end = zz[:cut], oo[:cut], float("inf")
            # point le plus bas le plus proche du bord (à 5 cm près) : le pied du talus
            low = max(((zz[0] - v, o) for v, o in zip(zz, oo) if v is not None),
                      key=lambda c: (round(c[0] / self.EDGE_FLAT), -c[1]))
            if found[name][0] is None or low[0] > found[name][0][0]:
                found[name][0] = low + (end, along)
            # Dévers : talus de ce travers (le plus haut, FALL_MIN m de haut au moins), du haut au pied : pente moyenne
            # hauteur / distance, comme la chute. Pentes sur EDGE_WINDOW m d'au moins EDGE_TALUS, voir _taluses
            slopes = [self._edge_slope(zz, oo, j, self.EDGE_WINDOW) or 0 for j in range(len(oo))]
            tall = [t for t in self._taluses(zz, oo, slopes) if t[3] >= self.FALL_MIN]
            if tall:
                mean, top, foot, height, parts, z_top, z_foot = max(tall, key=lambda t: t[3])
                candidates[name].append((mean, top, along, foot, height, parts, z_top, z_foot))
        # Un talus par côté : celui du travers de la chute (même point bas, même hauteur : les deux chiffres portent sur le même
        # terrain), non plus le plus raide de tous, qui favorisait un segment court et raide d'un travers bruité ; à défaut (aucun
        # talus sur ce travers), la médiane des travers, pour la pente moyenne
        for name, cands in candidates.items():
            if cands:
                fall = found[name][0]
                same = [c for c in cands if fall and c[2] == fall[3]]
                found[name][1] = same[0] if same else sorted(cands, key=lambda c: c[0])[len(cands) // 2]
            if name in taluses:
                fall = found[name][0]
                cross = found[name][1][2] if found[name][1] else fall[3] if fall else None
                manual_talus = self._manual_talus(cross, *ground[(name, cross)], *taluses[name]) if (name, cross) in ground else None
                if manual_talus:
                    found[name][1] = manual_talus
        return found, borders, stops, drawn

    def _manual_talus(self, cross, zz, oo, top, foot):
        """Talus recalé à la main, du haut (top) au pied (foot), m depuis le bord, sur le travers (altitudes zz, distances oo) :
        même forme qu'un candidat d'_edge_falls : (pente moyenne = hauteur / distance, comme le talus calculé, haut, travers cross,
        pied, hauteur, [] (une seule pente), altitude du haut, altitude du pied, True). Altitudes lues par interpolation entre les points mesurés voisins. None si un des deux points sort du terrain lu
        ou si le haut n'est pas plus haut que le pied."""
        pts = [(o, v) for o, v in zip(oo, zz) if v is not None]

        def at(d):
            for (o0, v0), (o1, v1) in itertools.pairwise(pts):
                if o0 - 1e-6 <= d <= o1 + 1e-6:
                    return v0 + (v1 - v0) * (d - o0) / ((o1 - o0) or 1.0)
            return None

        z_top, z_foot = at(top), at(foot)
        if z_top is None or z_foot is None or z_top - z_foot <= 0 or foot - top <= 0:
            return None
        height = z_top - z_foot
        return (height / (foot - top), top, cross, foot, height, [], z_top, z_foot, True)

    def _edges_sides(self, sides, borders, found, stops, drawn, twins, sigma, origin):
        """Bords, chutes et dévers de chaque côté (voir _compute_edges) : (lignes du texte, bords trouvés pour l'infobulle,
        résultats par côté pour le graphique de la page)."""
        lines, seen, shown = [], [], {}
        for name, _ in sides:
            if borders[name]:
                by_relief = sum(r for _, r, _ in borders[name])
                by_others = sum(m for _, _, m in borders[name])  # ramenés à la médiane des autres travers
                seen.append("côté {} à {} m de {} ({}{}{})".format(
                    name, measures._num(sorted(o for o, _, _ in borders[name])[len(borders[name]) // 2], 1), origin,
                    f"relief sur {by_relief} travers sur {len(borders[name])}" if by_relief
                    else "largeur type", f", {by_others} d'après les travers voisins" if by_others else "",
                    ", au-delà du séparateur de chaussée ({}) et de l'autre chaussée".format(
                        "trouvé dans le relief" if any(e.get("separateur_relief") for e in drawn if e["cote"] == name)
                        else "d'après la BD TOPO") if twins[name] else ""))
            fall, slope_max = found[name]
            stop = sorted(stops[name])[len(stops[name]) // 2] if stops[name] else None
            if fall is None or fall[0] < self.FALL_MIN:
                if stop is not None:
                    lines.append(f"Côté {name} : pas de chute avant le terrain qui remonte de {measures._num(self.EDGE_RISE, 0)} m, à {_distance(stop)} m du bord")
                continue
            beyond = fall[1] >= fall[2] - 1e-6  # le plus bas au bout du profil : le terrain descend encore
            text = "Côté {} : chute {}{} m (±{} m) {} {} m du bord".format(
                name, "≥ " if beyond else "", measures._num(fall[0], 1), measures._num(sigma, 1),
                "au-delà de" if beyond else "à", _distance(fall[1], whole=beyond))  # au-delà : le bout du profil, au mètre
            wall = bool(slope_max) and slope_max[0] >= self.WALL_SLOPE
            parts = [[round(p, 3), round(a, 2), round(b, 2), round(h, 2), p >= self.WALL_SLOPE, p >= self.TALUS_PAROI,
                      round(za, 2), round(zb, 2)] for p, a, b, h, za, zb in slope_max[5]] if slope_max else []
            if parts:  # deux pentes nettes : « talus 45 % sur 7 m de haut, puis paroi 121 % sur 3 m de haut »
                text += ", " + ", puis ".join("{}{} sur {} m de haut".format(
                    "paroi quasi verticale (mur, enrochement)" if q[4] else "{} {} %".format("paroi" if q[5] else "talus",
                    measures._num(100 * q[0], 0)), "" if q[4] else f" ({measures._num(math.degrees(math.atan(q[0])), 0)}°)",
                    measures._num(q[3], 1)) for q in parts)
            elif wall:
                text += f", paroi quasi verticale (mur, enrochement) sur {measures._num(slope_max[4], 1)} m de haut"
            elif slope_max and slope_max[0] > 0:
                text += ", dévers du talus{} {} % ({}°) sur {} m de haut".format(
                    " recalé" if len(slope_max) > 8 else "",
                    measures._num(100 * slope_max[0], 0), measures._num(math.degrees(math.atan(slope_max[0])), 0),
                    measures._num(slope_max[4], 1))
            lines.append(text)
            # devers : [pente, haut, travers, pied, hauteur, paroi quasi verticale, parties, altitude du haut, altitude du pied, recalé à la main] ;
            # parties : [] ou deux fois [pente, haut, pied, hauteur, paroi quasi verticale, « paroi » (pente d'au moins
            # TALUS_PAROI), altitude du haut, altitude du pied]. Les altitudes sont celles des points lus : la page y trace la
            # droite sans relire le travers, dont le dessin peut ne pas couvrir le pied (bords recalés, cadre imposé)
            shown[name] = {"chute": [round(fall[0], 2), round(fall[1], 2), beyond, fall[3]],
                           "devers": [round(slope_max[0], 3), round(slope_max[1], 2), slope_max[2],
                                      round(slope_max[3], 2), round(slope_max[4], 2), wall, parts,
                                      round(slope_max[6], 2), round(slope_max[7], 2), len(slope_max) > 8]
                           if slope_max and slope_max[0] > 0 else None}
        return lines, seen, shown

    def _edges_title(self, source, origin, zone, seen, along):
        """Infobulle des bords : méthode, puis les bords trouvés (seen) ; along : coupes retenues."""
        return ("Terrain ({}) en travers de la route, depuis {} jusqu'à {} m du milieu de la chaussée (1 m au moins au-delà du bord), "
                "sur ±{} m le long de la route ; côtés vus dans le sens de la photo. Bord : rupture de pente "
                "ou marche du terrain (bordure), sinon demi-largeur type de la catégorie de la route (importance BD TOPO) ; dès 3 travers trouvés "
                "dans le relief, un travers sans rupture ou au bord à plus de {} m de leur médiane prend cette "
                "médiane (d'après les travers voisins) ; chaussées séparées : "
                "bord extérieur de l'autre chaussée, séparateur de chaussée compris (entre deux marches du "
                "terrain, sinon d'après la BD TOPO). Chute : plus grande descente sous le "
                "terrain du bord, lue jusqu'à ce que le terrain remonte de {} m au-dessus du bord (talus, "
                "butte). Dévers : pente moyenne du talus le plus raide, de son haut à son pied (pente sur {} m "
                "repassée sous {} %). Bords trouvés : {}.").format(
            source, origin, measures._num(zone, 0), measures._num(max(abs(a) for a in along), 0),
            measures._num(self.EDGE_CONSENSUS, 0), measures._num(self.EDGE_RISE, 0),
            measures._num(self.EDGE_WINDOW, 0),
            measures._num(100 * self.EDGE_TALUS, 0), " ; ".join(seen) or "aucun")

    def _junction_near(self, ends, along_of):
        """Carrefour avec une voie nommée (ends, voir _chained) à JUNCTION_NEAR m au plus de la photo le long de la route, le
        plus proche : {"d" : m dans le sens de la photo, "avec" : voies, "texte" : ligne de l'encadré}, ou None."""
        near = [(along_of(p), names) for p, kind, names in ends[0] if kind == "carrefour"]
        near = [(d, names) for d, names in near if abs(d) <= self.JUNCTION_NEAR]
        if not near:
            return None
        d, names = min(near, key=lambda e: abs(e[0]))
        out = {"d": round(d, 1), "avec": names}
        out["texte"] = self._junction_text(out)  # pour le graphique et sa légende (src/profil.js)
        return out

    @staticmethod
    def _junction_text(junction):
        """Ligne de l'encadré pour un carrefour proche (_junction_near)."""
        where = ("au droit de la photo" if abs(junction["d"]) < 1 else "{} m {}".format(
            measures._num(abs(junction["d"]), 0), "devant" if junction["d"] > 0 else "derrière"))
        names = _enumerate(_road_label(n) for n in junction["avec"]) or "une autre voie"
        return f"Carrefour avec {names} {where} : bords peu sûrs (la chaussée s'y élargit, pas de bord continu)"

    def _long_profile(self, pts, ends, along_of, followed, extra=None, rtk=None):
        """Profil en long de la route sous la photo (pts : [(d en m dans le sens de la photo, altitude)]) : fins de la route
        et carrefours avec une voie nommée (ends, voir _chained), ponts de la BD TOPO remplacés par leur tablier (_deck), creux sans
        pont comblés (_bridged), tunnels ; pente moyenne et la plus forte sur LONG_WINDOW m, sur le profil corrigé (le tablier, pas le
        fond franchi). None avec moins de 5 points. along_of(p) : position d'un point le long de la route. extra : {d: altitude} du
        terrain lu hors de la fenêtre aux bouts des ponts (_bridge_reads) ; rtk : [(d, altitude du sol sous la caméra)] des photos
        de la séquence sur la route, dont l'altitude RTK sert au tablier."""
        # Fin de la route de la photo et carrefours avec une voie nommée, le long d'elle ; au-delà d'une fin, pas de profil
        # (la caméra a pu continuer sur une autre route)
        cuts = []
        for p, kind, names in ends[0]:
            d = round(along_of(p), 1)
            if -self.LONG_REACH - 1 <= d <= self.LONG_REACH + 1 and all(abs(d - e["d"]) > 1 for e in cuts):
                cuts.append({"d": d, "type": kind, "voie": ends[1], "avec": names})
        # Carrefour à îlot séparateur : la voie qui arrive y est faite d'un tronçon par sens, qui touchent la route en deux
        # points proches ; un seul repère au milieu (LONG_JUNCTION m au plus entre eux, même voie)
        cuts.sort(key=lambda e: e["d"])
        merged = []
        for e in cuts:
            last = merged[-1] if merged else None
            if (last and e["type"] == last["type"] == "carrefour" and set(e["avec"]) & set(last["avec"])
                    and e["d"] - last["d0"] <= self.LONG_JUNCTION):
                last["d"] = round((last["d0"] + e["d"]) / 2, 1)
                last["avec"] = sorted(set(last["avec"]) | set(e["avec"]))
            else:
                merged.append(dict(e, d0=e["d"]))
        cuts = [{k: v for k, v in e.items() if k != "d0"} for e in merged]
        for e in cuts:
            if e["type"] == "fin":
                pts = [(d, v) for d, v in pts if (d <= e["d"] + 1e-6 if e["d"] > 0 else d >= e["d"] - 1e-6)]
        cuts = [e for e in cuts if pts and pts[0][0] - 1 <= e["d"] <= pts[-1][0] + 1]
        # Ponts de la BD TOPO : tablier à la place du fond franchi (_deck), quelle que soit la longueur du pont ; le fond du LiDAR est gardé
        # à part (« relief », pour le dessin). Pont sans tablier possible (aucun bout lisible), creux sans pont BD TOPO : _bridged
        raw, spans, undone = list(pts), [], []
        extra = extra or {}
        for lo, hi in self._bridge_spans(ends[2], along_of):
            if not raw or hi < raw[0][0] or lo > raw[-1][0]:
                continue
            deck = self._deck(lo, hi, raw, extra, rtk or [])
            if deck is None:
                undone.append((lo, hi))
                continue
            first, last, level, source = deck
            pts = [(d, level(d)) if first <= d <= last else (d, v) for d, v in pts]
            spans.append({"de": round(lo, 1), "a": round(hi, 1), "type": "pont", "tablier": source,
                          "relief": [[d, round(v, 2)] for d, v in raw if max(first, lo - self.BRIDGE_MARGIN) <= d <= min(last, hi + self.BRIDGE_MARGIN)]})
        # Creux sans pont BD TOPO (le MNT n'a pas les ponts absents de la BD TOPO) : terrain remplacé par la droite d'un bord à l'autre
        pts, dips = self._bridged(pts, undone)
        spans += [{"de": round(lo, 1), "a": round(hi, 1),
                   "type": "pont" if any(b0 <= hi and b1 >= lo for b0, b1 in undone) else "creux"} for lo, hi in dips]
        # Tunnels de la route : le MNT y donne le dessus, remplacé par la droite d'une tête à l'autre
        for level, a, b in ends[2]:
            lo, hi = sorted((along_of(a), along_of(b)))
            before = [(d, v) for d, v in pts if d <= lo + 1e-6]
            after = [(d, v) for d, v in pts if d >= hi - 1e-6]
            if level > 0 or not pts or hi < pts[0][0] or lo > pts[-1][0]:
                continue
            if before and after:
                (d0, z0), (d1, z1) = before[-1], after[0]
                pts = [(d, z0 + (z1 - z0) * (d - d0) / ((d1 - d0) or 1.0)) if d0 < d < d1 else (d, v) for d, v in pts]
            else:  # tunnel au bout du profil, une seule tête : pas de terrain dessus
                pts = [(d, v) for d, v in pts if not lo < d < hi]
            spans.append({"de": round(lo, 1), "a": round(hi, 1), "type": "tunnel"})
        grade = None
        if len(pts) >= 5:
            md, mz = sum(d for d, _ in pts) / len(pts), sum(v for _, v in pts) / len(pts)
            mean = sum((d - md) * (v - mz) for d, v in pts) / (sum((d - md) ** 2 for d, _ in pts) or 1.0)
            windows = [((b[1] - a[1]) / (b[0] - a[0]), a[0], b[0]) for k, a in enumerate(pts) for b in pts[k + 1:]
                       if abs(b[0] - a[0] - self.LONG_WINDOW) < 1e-6]  # (pente, de, à) sur LONG_WINDOW m
            steep = max(windows, key=lambda c: abs(c[0]), default=None)
            grade = {"points": [[d, round(v, 2)] for d, v in pts], "pente": round(100 * mean, 1), "suivi": followed,
                     "fins": sorted(cuts, key=lambda e: e["d"]), "ouvrages": spans,
                     "max": [round(100 * steep[0], 1), steep[1], steep[2]] if steep else None}
        return grade

    def _taluses(self, zz, oo, slopes):
        """Talus d'un travers, depuis le bord : [(pente moyenne, haut et pied en m du bord, hauteur, parties, altitude du haut,
        altitude du pied)]. Un talus est une
        suite de pentes sur EDGE_WINDOW m (slopes, une par point) d'au moins EDGE_TALUS. Les fenêtres de EDGE_WINDOW m débordent
        sur le plat du haut et du fond : le haut avance tant que le pas suivant descend de moins de EDGE_TALUS / 2, le pied
        est le premier point à EDGE_FLAT m du plus bas (jusqu'au bout de la dernière fenêtre en pente) ; sinon le talus
        compte ces plats et sa pente est minorée (50 % lu à 33 % : piste P8 de docs/analyses/pistes-profil.md). Le talus va du haut
        au pied, entier : une pointe de pente locale (versant bruité) ne le raccourcit pas. Sa pente moyenne est hauteur / distance,
        comme la chute. parties : _split_talus, [] s'il n'a qu'une pente."""
        out, k = [], 0
        while k < len(oo):
            if slopes[k] < self.EDGE_TALUS:
                k += 1
                continue
            top = k
            while k < len(oo) and slopes[k] >= self.EDGE_TALUS:
                k += 1
            last = next((j for j in range(k - 1, len(oo)) if oo[j] - oo[k - 1] >= self.EDGE_WINDOW - 1e-6), len(oo) - 1)
            foot = min((j for j in range(top, last + 1) if zz[j] is not None), key=lambda j: zz[j])
            foot = next(j for j in range(top, foot + 1) if zz[j] is not None and zz[j] <= zz[foot] + self.EDGE_FLAT)
            while (top + 1 < foot and zz[top] is not None and zz[top + 1] is not None
                   and zz[top] - zz[top + 1] < self.EDGE_TALUS / 2 * (oo[top + 1] - oo[top])):
                top += 1
            height = zz[top] - zz[foot]
            out.append((height / (oo[foot] - oo[top]) if foot > top else 0, oo[top], oo[foot], height,
                        self._split_talus(zz, oo, top, foot), zz[top], zz[foot]))
        return out

    @staticmethod
    def _line_fit(pts):
        """Droite des moindres carrés de pts [(x, z)] : (pente descendante, somme des carrés des écarts, incertitude de la pente)."""
        n = len(pts)
        mx, mz = sum(x for x, _ in pts) / n, sum(v for _, v in pts) / n
        sxx = sum((x - mx) ** 2 for x, _ in pts)
        slope = sum((x - mx) * (v - mz) for x, v in pts) / sxx if sxx else 0.0
        sse = sum((v - mz - slope * (x - mx)) ** 2 for x, v in pts)
        return -slope, sse, math.sqrt(sse / n / sxx) if sxx else float("inf")

    def _split_talus(self, zz, oo, top, foot):
        """Rupture nette entre deux pentes d'un talus (points top à foot) : [(pente, haut, pied, hauteur, altitude du haut,
        altitude du pied)] de ses deux parties,
        ou [] s'il n'en a qu'une. Comme Profil.cassure (profil en long de la page) : deux droites ajustées aux moindres carrés,
        séparées en un point mesuré, la meilleure coupure parmi celles qui sont nettes ; nette si chaque partie a au moins TALUS_MIN_HAUT m de
        dénivelé (et TALUS_MIN_PART de celui du talus) et TALUS_MIN_LONG m de long, si la plus raide a au moins TALUS_RAPPORT fois la pente de l'autre, si l'écart des
        deux droites aux points est d'au plus TALUS_GAIN fois celui d'une seule, et si leurs pentes diffèrent de TALUS_SIGMAS
        fois leur incertitude (pas du bruit). Les pentes rendues sont hauteur / distance, comme celle du talus entier."""
        idx = [j for j in range(top, foot + 1) if zz[j] is not None]
        pts = [(oo[j], zz[j]) for j in idx]
        if len(pts) < 6:
            return []
        whole = self._line_fit(pts)[1]
        best = None
        high_min = max(self.TALUS_MIN_HAUT, self.TALUS_MIN_PART * (pts[0][1] - pts[-1][1]))
        for c in range(2, len(pts) - 2):  # coupure sur un point mesuré, commun aux deux parties
            left, right = pts[:c + 1], pts[c:]
            if (left[-1][0] - left[0][0] < self.TALUS_MIN_LONG - 1e-6 or right[-1][0] - right[0][0] < self.TALUS_MIN_LONG - 1e-6
                    or left[0][1] - left[-1][1] < high_min or right[0][1] - right[-1][1] < high_min):
                continue
            (sa, ssa, ua), (sb, ssb, ub) = self._line_fit(left), self._line_fit(right)
            chords = [(left[0][1] - left[-1][1]) / (left[-1][0] - left[0][0]), (right[0][1] - right[-1][1]) / (right[-1][0] - right[0][0])]
            low, high = sorted(chords)
            if (low <= 0 or high < self.TALUS_RAPPORT * low or ssa + ssb > self.TALUS_GAIN ** 2 * whole
                    or abs(sb - sa) < self.TALUS_SIGMAS * math.hypot(ua, ub)):
                continue
            if best is None or ssa + ssb < best[0]:
                best = (ssa + ssb, [(chords[0], left[0][0], pts[c][0], left[0][1] - left[-1][1], left[0][1], left[-1][1]),
                                    (chords[1], pts[c][0], right[-1][0], right[0][1] - right[-1][1], right[0][1], right[-1][1])])
        return best[1] if best else []

    def _terrain(self, points, done):
        """precision.fetch_terrain par paquets de FALL_POINTS points (une requête chacun), l'un après l'autre ;
        done(altitudes, source, erreur). Une seule source pour des altitudes comparées entre elles : chaque paquet choisit
        la sienne (LiDAR HD, RGE ALTI s'il y manque un point) ; si l'un est passé en RGE ALTI, tous sont relus en RGE ALTI."""
        out, sources = [], []
        chunks = [points[k:k + self.FALL_POINTS] for k in range(0, len(points), self.FALL_POINTS)]

        def step(k):
            def got(ground, source, error):
                if error or not source:
                    return done(None, source, error)
                out.extend(ground if len(ground) == len(chunks[k]) else [None] * len(chunks[k]))  # incomplète : pas décalée
                sources.append(source)
                if k + 1 < len(chunks):
                    return step(k + 1)
                if len(set(sources)) == 1:
                    return done(out, source, None)
                relay(0, [])  # sources mêlées

            precision.fetch_terrain(chunks[k], got)

        def relay(k, zs):  # tous les paquets en RGE ALTI
            def got(data, error):
                if error:
                    return done(None, None, error)
                z = precision._ground(data) if data else []
                zs.extend(z if len(z) == len(chunks[k]) else [None] * len(chunks[k]))  # réponse incomplète : pas décalée
                if k + 1 < len(chunks):
                    return relay(k + 1, zs)
                done(zs, "RGE ALTI", None)

            host.fetch_json(precision.lidar_url(chunks[k], precision.RGE_RESOURCE), got, timeout_ms=precision.TIMEOUT_MS)

        step(0)

    MANUAL_GAP = 0.10  # m : écart minimal entre les deux bords recalés à la main (gauche + droit, mesurés depuis l'origine)

    def use_manual_edges(self, frame, edges):
        """Bords recalés à la main (curseurs de la carte) pour le profil de repère frame (JSON de profile.repere) :
        edges, en JSON, m depuis l'origine par côté (« gauche », « droit ») ; un côté absent garde son bord calculé, « {} » les
        remet tous (bords automatiques). Ils priment sur le relief : plateforme, dévers, chute et dévers du talus, sans relire le terrain. Perdus avec le repère du profil
        (autre photo ou autre coupe). Distances négatives ou bords à moins de MANUAL_GAP m l'un de l'autre : ValueError."""
        frame = tuple(tuple(p) for p in json.loads(frame))
        wanted = {side: float(v) for side, v in json.loads(edges).items() if side in ("gauche", "droit")}
        if any(v < 0 for v in wanted.values()):
            raise ValueError("bord à distance négative de l'origine")
        if len(wanted) == 2 and sum(wanted.values()) < self.MANUAL_GAP - 1e-9:
            raise ValueError(f"bords à moins de {self.MANUAL_GAP} m l'un de l'autre")
        if wanted:
            self.manual[frame] = wanted
        else:
            self.manual.pop(frame, None)
            self.shoulders.pop(frame, None)  # bords automatiques : accotements remis à SHOULDER_DEFAULT aussi
            self.taluses.pop(frame, None)  # et talus recalés remis au calcul
        self._redo_edges(frame)

    SHOULDER_DEFAULT = 3.0  # m : largeur de l'accotement par défaut, depuis le bord de chaussée (vers l'extérieur)
    SHOULDER_MIN = 0.10  # m : largeur minimale d'un accotement recalé à la main

    def use_manual_shoulders(self, frame, widths):
        """Accotements recalés à la main (curseurs verts de la carte) pour le profil de repère frame (JSON de profile.repere) :
        widths, en JSON, largeur en m par côté (« gauche », « droit »), mesurée depuis le bord de chaussée du même côté vers
        l'extérieur ; un côté absent garde SHOULDER_DEFAULT (ou sa largeur déjà imposée), « {} » les remet tous à
        SHOULDER_DEFAULT. Largeur gardée, pas une position : l'accotement suit son bord si celui-ci bouge. Repère dessiné et
        mesuré seulement : aucune chute ni aucun dévers n'en dépend. Largeur de moins de SHOULDER_MIN m : ValueError."""
        frame = tuple(tuple(p) for p in json.loads(frame))
        wanted = {side: float(v) for side, v in json.loads(widths).items() if side in ("gauche", "droit")}
        if any(v < self.SHOULDER_MIN - 1e-9 for v in wanted.values()):
            raise ValueError(f"accotement de moins de {self.SHOULDER_MIN} m")
        if wanted:
            self.shoulders[frame] = {**self.shoulders.get(frame, {}), **wanted}
        else:
            self.shoulders.pop(frame, None)
        self._redo_edges(frame)

    TALUS_MANUAL_MIN = 0.10  # m : distance minimale entre le haut et le pied d'un talus recalé à la main

    def use_manual_talus(self, frame, taluses):
        """Talus recalés à la main (poignées rouges de la carte) pour le profil de repère frame (JSON de profile.repere) :
        taluses, en JSON, {côté : {"haut" : m, "pied" : m}} depuis le bord du même côté (comme le dévers rendu : il suit le bord
        s'il bouge) ; un côté absent garde son talus calculé (ou déjà imposé), « {} » les remet tous au calcul. Le dévers est la
        droite entre ces deux points sur le travers du talus calculé (hauteur / distance, altitudes interpolées entre les points
        lus), en une seule pente ; la chute ne change pas. Sans relire le terrain. Points hors du terrain lu ou haut pas plus haut que le pied : ValueError, rien n'est gardé. Haut négatif, pied à moins de TALUS_MANUAL_MIN m
        du haut ou au-delà de la portée lue : ValueError. Perdus avec le repère du profil et avec « Bords automatiques »."""
        frame = tuple(tuple(p) for p in json.loads(frame))
        wanted = {side: (float(v["haut"]), float(v["pied"])) for side, v in json.loads(taluses).items() if side in ("gauche", "droit")}
        redo = self.edges_redo.get(frame)
        zone = redo[0][1] if redo else None
        for top, foot in wanted.values():
            if top < 0 or foot < top + self.TALUS_MANUAL_MIN - 1e-9:
                raise ValueError(f"talus de moins de {self.TALUS_MANUAL_MIN} m ou haut avant le bord")
            if zone is not None and foot > zone + 1e-9:
                raise ValueError("pied du talus au-delà de la portée lue")
        before = self.taluses.get(frame)
        if wanted:
            self.taluses[frame] = {**(before or {}), **wanted}
        else:
            self.taluses.pop(frame, None)
        self._redo_edges(frame)
        key = redo[0] if redo else None
        profile = self.edges.get(key, {}).get("profile") if key else None
        refused = [side for side in wanted if profile and not ((profile["resultats"].get(side) or {}).get("devers") or [0] * 10)[9]]
        if refused:  # points hors du terrain lu, ou haut pas plus haut que le pied : rien n'est gardé, le talus calculé revient
            if before is None:
                self.taluses.pop(frame, None)
            else:
                self.taluses[frame] = before
            self._redo_edges(frame)
            raise ValueError("talus recalé impossible : points hors du terrain lu, ou haut pas plus haut que le pied")

    def _redo_edges(self, frame):
        """Calcul des bords du profil de repère frame refait depuis ses bords imposés à la main, sans relire le terrain s'il
        vient d'être calculé ; les autres largeurs examinées sont recalculées à la demande."""
        redo = self.edges_redo.get(frame)
        for key, res in list(self.edges.items()):  # autre largeur examinée : recalculée à la demande
            profile = res.get("profile")
            if profile and tuple(tuple(p) for p in profile["repere"]) == frame and (not redo or key != redo[0]):
                del self.edges[key]
        if redo:
            redo[1]()

    def fall_json(self):
        """Hauteur de chute (voir fall), en JSON : demandée par la page hors lecture de la séquence
        (sinon une lecture BD TOPO par maille de 100 m traversée)."""
        return json.dumps(self.fall())
