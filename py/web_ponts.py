# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Ponts et hauteurs de chute sur un pont (ticket #15), sortis de web_chutes.py : noms des voies,
des ponts et de l'eau (BD TOPO), lecture des tronçons et couches BD TOPO, et calcul de la hauteur de chute sur un pont.
Classe mère de web_chutes.Chutes."""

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


class Ponts:
    """Ponts et hauteurs de chute sur un pont (ticket #15) ; classe mère de web_chutes.Chutes."""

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

    FALL_CELLS_MAX = 200
    BDTOPO_MAX = 300
    FALLS_MAX = 200

    @staticmethod
    def _cache_put(cache, key, value, limit):
        """Range value dans cache sous key en évitant le dépassement de limit (ordre LRU/FIFO)."""
        cache.pop(key, None)
        cache[key] = value
        while len(cache) > limit:
            cache.pop(next(iter(cache)))
        return value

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
            # réglage : l'altitude RTK elle-même compte (VERIFIED_VERTICAL_ACCURACY, dérive verticale), avec l'incertitude de la hauteur
            if camera_source == "séquence":
                sigma = math.hypot(camera_error, triangulation.LIDAR_ERROR, terrain)
            else:
                sigma = math.hypot(precision.VERIFIED_VERTICAL_ACCURACY, camera_error, terrain)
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
