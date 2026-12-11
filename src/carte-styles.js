// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Styles MapLibre, couches IGN / Panoramax / cadastre et sprites canvas de la carte (src/carte.js).

const GEOPF = "https://data.geopf.fr";
const ORANGE = "#ff6f00";
const ROUGE = "#e53935";  // trait d'une mesure, visées : comme dans le plugin
const JAUNE = "#ffeb00";  // points cliqués
const CURSEUR = "#0078ff";  // curseur de vue
const VISEE = "#1b9e3e";  // parcelle cadastrale visée par la ligne de cap
const SOUS_CAMERA = "#f2c200";  // parcelle cadastrale où se tient la caméra
const VERT_PR = "#2e7d32";  // points de repère (PR) des routes

function wmts(layer, format) {
  return `${GEOPF}/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=${layer}&STYLE=normal` +
    `&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=${format}`;
}

const ATTRIBUTION_IGN = '<a href="https://www.ign.fr">IGN</a>';
const ATTRIBUTION_OFM = '<a href="https://openfreemap.org">OpenFreeMap</a> © <a href="https://www.openmaptiles.org">OpenMapTiles</a>, '
  + 'données © <a href="https://www.openstreetmap.org/copyright">les contributeurs d\'OpenStreetMap</a>';
const BACKGROUNDS = ["plan", "ortho", "noms", "express", "mnt", "mns", "mnh", "ofm"];
// Fonds vectoriels (styles MapLibre publiés) : texte dessiné par le navigateur, net à toute résolution.
// Textes dans les polices de l'IGN, seul serveur de polices de la carte
// (OpenFreeMap : Noto Sans remplacée par Source Sans Pro) ; pictogrammes de chaque style préfixés de sa clé.
const GLYPHS = "https://data.geopf.fr/annexes/ressources/vectorTiles/fonts/{fontstack}/{range}.pbf";
const VECTOR_BASES = {
  // Plan IGN vectoriel (à la place des images du Plan IGN)
  planv: { style: "https://data.geopf.fr/annexes/ressources/vectorTiles/styles/PLAN.IGN/standard.json", maxzoom: 18,
    attribution: ATTRIBUTION_IGN },
  // OpenStreetMap par OpenFreeMap (gratuit, sans clé, en-têtes CORS)
  ofm: { style: "https://tiles.openfreemap.org/styles/liberty", attribution: ATTRIBUTION_OFM,
    font: (f) => f.replace("Noto Sans", "Source Sans Pro") },
};
// Limites administratives (ADMIN EXPRESS de l'IGN, par le WFS) : chaque niveau à partir d'un
// zoom ; géométries de petite échelle vues de loin, plus précises de près (communes : celles de
// la BD TOPO, pour savoir de quel côté d'une limite tombe une mesure)
const ADMIN_LEVELS = [  // du plus fin au plus large : le plus large est dessiné par-dessus ;
  // départements : bleu du logo du Département de la Côte-d'Or ; communes : noir, en tirets (à
  // ne pas confondre avec le filaire des voies)
  { id: "communes", layer: "commune", minzoom: 11, paint: { "line-color": "#000000", "line-width": 1.2, "line-dasharray": [4, 2.5] } },
  // métropoles (EPCI de nature « Métropole ») : vert, un peu plus fin que les départements,
  // dès l'échelle du département
  { id: "metropoles", layer: "epci", minzoom: 7, properties: "cleabs,nom_officiel,nature,geometrie", everywhere: true,
    filter: ["==", ["get", "nature"], "Métropole"], paint: { "line-color": "#16a34a", "line-width": 4 } },
  { id: "departements", layer: "departement", minzoom: 0, everywhere: true,
    paint: { "line-color": "#0082c5", "line-width": 5 } },
];
/** Épaisseur d'un contour (plus `extra` pour le liseré) : 40 % au zoom 5, entière dès le 10. */
const adminWidth = (level, extra) => {
  const w = level.paint["line-width"];
  return ["interpolate", ["linear"], ["zoom"], 5, w * 0.4 + extra * 0.6, 10, w + extra];
};
const ADMIN_NEAR_ZOOM = 12;
const adminDataset = (level, zoom) => (zoom < ADMIN_NEAR_ZOOM ? "ADMINEXPRESS-COG-CARTO-PE.LATEST"
  : level.layer === "commune" ? "ADMINEXPRESS-COG.LATEST" : "ADMINEXPRESS-COG-CARTO.LATEST");
// Filaire des voies : tronçons de route de la BD TOPO (tuiles vectorielles de l'IGN, à partir du
// zoom 15), couleur selon le réseau, numéros dans des cartouches dessinés comme ceux de l'IISR
// (5e partie, annexe 24 ; routes métropolitaines : arrêté de 2018) : fond rouge pour les
// autoroutes et nationales, jaune pour les départementales, cyan pour les métropolitaines, blanc
// à listel noir pour les communales et chemins ruraux, vert pour les itinéraires européens ;
// caractères blancs sur fond foncé, noirs sur fond clair ; suffixe en minuscule italique
// Routes numérotées : tracé du Plan IGN vectoriel (couche des numéros de route : une ligne par
// route, un seul trait pour deux chaussées séparées), à tous les zooms : autoroutes et
// nationales dès le zoom 7, départementales et métropolitaines dès le zoom 10. Autres voies :
// tronçons de la BD TOPO, dès le zoom 15.
const ROADS_TILES = "https://data.geopf.fr/tms/1.0.0/BDTOPO/{z}/{x}/{y}.pbf";
const NUMBERED_TILES = "https://data.geopf.fr/tms/1.0.0/PLAN.IGN/{z}/{x}/{y}.pbf";
const ROADS_MINZOOM = 15;
const CARTOUCHES = {
  A: { fond: "#e2001a", texte: "#ffffff" }, N: { fond: "#e2001a", texte: "#ffffff" },
  D: { fond: "#ffd400", texte: "#000000" }, M: { fond: "#00a3e0", texte: "#ffffff" },
  C: { fond: "#ffffff", texte: "#000000", listel: "#000000" }, R: { fond: "#ffffff", texte: "#000000", listel: "#000000" },
  E: { fond: "#2e9f45", texte: "#ffffff" }, F: { fond: "#2e9f45", texte: "#ffffff" },
};
// Route de la photo en surbrillance (lueur, trait, cartouches agrandis) : vue d'ensemble de la route, pleine jusqu'au
// zoom ROUTE_PHOTO_ZOOM, effacée en fondu jusqu'au zoom suivant ; au-delà, elle masquerait les détails. Choix de l'auteur
// (11/12/2026) : disparition « 15 crans de molette plus tôt » que le zoom 18 d'abord essayé (≈ 0,15 à 0,18 niveau par cran)
const ROUTE_PHOTO_ZOOM = 14.5;
/** Valeur v jusqu'au zoom ROUTE_PHOTO_ZOOM, puis `off` un zoom plus loin (fondu linéaire). */
const routePhotoFade = (v, off = 0) => ["interpolate", ["linear"], ["zoom"], ROUTE_PHOTO_ZOOM, v, ROUTE_PHOTO_ZOOM + 1, off];
// Texte des cartouches de chaque couche (« européens|numéros »), image "cartouche:<texte>" (voir cartoucheImage) ;
// "cartouche-halo:<texte>" : même cartouche cerné de la lueur de la route de la photo (carte.js, emphasizeNumber)
const CARTOUCHE_TEXT = {
  "numerotees-cartouches": ["concat", "|", ["get", "texte"]],
  "voies-cartouches": ["concat", ["coalesce", ["get", "cpx_numero_route_europeenne"], ""], "|", ["coalesce", ["get", "cpx_numero"], ""]],
};
const ROADS_LAYERS = ["voies-lisere", "voies", "numerotees-lisere", "numerotees", "route-photo-lueur", "route-photo",
  "numerotees-cartouches", "voies-cartouches"];
// Couleur du trait : celle du cartouche (premier numéro) ; gris sans numéro
const roadColor = (field) => ["match", ["slice", ["coalesce", ["get", field], ""], 0, 1],
  ["A", "N"], "#e2001a", "D", "#ffd400", "M", "#00a3e0", ["C", "R"], "#ffffff", "#bdbdbd"];
const roadWidth = (extra) => ["interpolate", ["linear"], ["zoom"], 8, 1.5 + extra, 12, 2.5 + extra, 19, 4.5 + extra];

// Filaire Panoramax semi-transparent : le fond (routes, orthophoto) reste visible dessous
const NETWORK_OPACITY = 0.45;
const NETWORK_LAYERS = ["grille", "sequences", "photos"];
// Noms sur l'orthophoto : style « toponymes » du Plan IGN vectoriel (noms blancs détourés de
// noir, conçus pour l'orthophoto), dont on ne garde que les communes et lieux-dits et les
// noms de rues (les numéros de route sont dans les cartouches des voies) ; chargé au premier
// choix de ce fond
const NAMES_STYLE = "https://data.geopf.fr/annexes/ressources/vectorTiles/styles/PLAN.IGN/toponymes.json";
const NAMES_LAYERS = ["toponyme_localite_ponc", "toponyme_routier_odonyme_lin"];
const NAMES_SCALE = 1.3;  // texte agrandi : lisible sur l'orthophoto dans la petite carte
/** Taille de texte d'un style multipliée par k : nombre, fonction à paliers (stops) ou expression (sorties d'un
 * interpolate ou d'un step sur le zoom, qui doit rester au sommet de l'expression). */
const scaledSize = (size, k = NAMES_SCALE) => {
  const times = (v) => (typeof v === "number" ? v * k : ["*", v, k]);
  if (typeof size === "number") return size * k;
  if (size?.stops) return { ...size, stops: size.stops.map(([z, v]) => [z, v * k]) };
  if (!Array.isArray(size)) return size;
  if (size[0] === "interpolate") return [...size.slice(0, 3), ...size.slice(3).map((v, i) => (i % 2 ? times(v) : v))];
  if (size[0] === "step") return [...size.slice(0, 2), times(size[2]), ...size.slice(3).map((v, i) => (i % 2 ? times(v) : v))];
  return times(size);
};
// Ortho-express : une couche par année de vol, produite vite après la prise de vue, qui ne
// couvre que les zones photographiées cette année-là (orthophoto standard dessous)
const EXPRESS_LAYERS = {
  2023: "ORTHOIMAGERY.ORTHOPHOTOS.ORTHO-EXPRESS.2023",
  2024: "ORTHOIMAGERY.ORTHOPHOTOS.ORTHO-EXPRESS.2024",
  2025: "ORTHOIMAGERY.ORTHOPHOTOS.ORTHO-EXPRESS.2025",
  2026: "ORTHOIMAGERY.ORTHOPHOTOS.RVB-EXPRESS.2026",
};
const EXPRESS_YEARS = Object.keys(EXPRESS_LAYERS).map(Number);
const ATTRIBUTION_PANORAMAX = '<a href="https://panoramax.fr">Panoramax</a>';
const EMPTY = { type: "FeatureCollection", features: [] };
const kind = (...kinds) => ["in", ["get", "kind"], ["literal", kinds]];

/** Nom de fond valide : OpenStreetMap France (images) remplacé par OpenFreeMap le 14/11/2026 ; fond inconnu (fond retiré,
 * comme le PCRS) : l'orthophoto avec noms, fond par défaut, comme le choix des réglages (src/reglages.js). */
const backgroundName = (name) => (name === "osm" ? "ofm" : BACKGROUNDS.includes(name) ? name : "noms");
/** Couche d'images id (plan, ortho, express, mnt, mns, mnh) visible pour le fond name ? Pas les fonds « noms » et
 * « ofm » (orthophoto, noms, voies et limites s'ajoutent ailleurs : « noms » montre l'ortho) ; pas le Plan IGN s'il
 * est vectoriel. Une seule règle, pour le style de départ (baseStyle) et pour setBackground. */
function imageLayerShown(id, name, vectorPlan) {
  if (id === "plan" && vectorPlan) return false;
  // Ortho-express : orthophoto standard dessous, là où l'année choisie n'a pas été survolée
  return id === name || (["noms", "express"].includes(name) && id === "ortho");
}
// cadastre du Plan IGN vectoriel, jamais dessiné (celui du réglage « Cadastre » suffit) : parcelles, sections et leurs
// numéros ; numéros d'adresse gardés
const PLAN_PARCELS = ["parcellaire_parcelle", "parcellaire_section", "toponyme_parcellaire_parcelle", "toponyme_parcellaire_section"];

const PR_MINZOOM = 13;
const PR_LABEL_ZOOM = PR_MINZOOM;  // bornes dès que les points paraissent

// Cadastre : parcelles dès CADASTRE_MINZOOM, bornes de limite de propriété et étiquettes dès CADASTRE_BORNES_ZOOM (nombreuses ;
// tuiles vectorielles du PCI : ni bornes ni étiquettes avant le zoom 17)
// parcelles un niveau avant leurs numéros (demande de l'auteur, 16/11/2026 ; zoom 15 avant)
const CADASTRE_MINZOOM = 16, CADASTRE_BORNES_ZOOM = 17, CADASTRE_SECTIONS_ZOOM = 17;
// Plan IGN vectoriel, cadastre allumé ou non : parcelles remplies de jaune léger dès CADASTRE_MINZOOM (deux fois plus
// léger que le jaune du Plan IGN en images à fort zoom, #FFFFDF), sous l'eau, la végétation et les bâtiments ; hors
// parcelles (rues, chemins du domaine public), le blanc du fond
const PARCEL_TINT = 0.12, PARCEL_TINT_ON_PLAN = 0.05;  // opacité de la teinte orange des parcelles (cadastre allumé)
const PARCEL_GROUND = { type: "fill", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
  paint: { "fill-color": "#ffffef" } };
const CADASTRE_BATIMENTS_ZOOM = 17;  // bâtiments dans les tuiles du PCI à partir de ce zoom

/** Style de départ de la carte (MapLibre) : sources (fonds en images, filaire Panoramax, cadastre, limites,
 * couche, mesures) et couches dans l'ordre d'affichage ; les fonds vectoriels s'ajoutent ensuite. */
function baseStyle({ tilesUrl, expressYear, background, vectorPlan }) {
  const startLayout = (id) => ({
    visibility: imageLayerShown(id, background ?? "plan", vectorPlan) ? "visible" : "none",
  });
  return {
    version: 8,
    glyphs: GLYPHS,
    sources: {
      plan: {
        type: "raster", tiles: [wmts("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png")],
        tileSize: 256, maxzoom: 19, attribution: ATTRIBUTION_IGN,
      },
      ortho: {
        type: "raster", tiles: [wmts("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg")],
        tileSize: 256, maxzoom: 20, attribution: ATTRIBUTION_IGN,
      },
      express: {
        type: "raster", tiles: [wmts(EXPRESS_LAYERS[expressYear], "image/jpeg")],
        tileSize: 256, maxzoom: 20, attribution: ATTRIBUTION_IGN,
      },
      // Modèles numériques du LiDAR HD (IGN), en ombrage : terrain (MNT), surface avec le sursol (MNS), hauteur du sursol (MNH)
      mnt: {
        type: "raster", tiles: [wmts("IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE.SHADOW", "image/png")],
        tileSize: 256, maxzoom: 18, attribution: ATTRIBUTION_IGN,
      },
      mns: {
        type: "raster", tiles: [wmts("IGNF_LIDAR-HD_MNS_ELEVATION.ELEVATIONGRIDCOVERAGE.SHADOW", "image/png")],
        tileSize: 256, maxzoom: 18, attribution: ATTRIBUTION_IGN,
      },
      // Modèle Numérique de Hauteur, issu du LiDAR HD (IGN) : estompage de la hauteur du sursol (bâtiments, arbres,
      // talus) au-dessus du sol
      mnh: {
        type: "raster", tiles: [wmts("IGNF_LIDAR-HD_MNH_ELEVATION.ELEVATIONGRIDCOVERAGE.SHADOW", "image/png")],
        tileSize: 256, maxzoom: 18, attribution: ATTRIBUTION_IGN,
      },
      panoramax: {
        type: "vector", tiles: [tilesUrl], minzoom: 0, maxzoom: 15, attribution: ATTRIBUTION_PANORAMAX,
      },
      mesures: { type: "geojson", data: EMPTY },
      precedents: { type: "geojson", data: EMPTY },  // résultats de la session précédente (showPrevious)
      largeur: { type: "geojson", data: EMPTY },  // droite de la largeur dans la visionneuse et ses deux bords (showLargeur)
      travers: { type: "geojson", data: EMPTY },  // travers du profil de la photo, fenêtre du profil ouverte (showTravers)
      couche: { type: "geojson", data: EMPTY },  // couche importée (showOverlay)
      pr: { type: "geojson", data: EMPTY },
      // Cadastre (#36, réglage « Cadastre sur la carte », voir setCadastre) : Parcellaire Express en tuiles vectorielles
      // (parcelles dès le zoom 15 ; bâtiments, bornes et points d'étiquette dès le zoom 17), nettes à tout zoom
      cadastre: { type: "vector", tiles: [`${GEOPF}/tms/1.0.0/PCI/{z}/{x}/{y}.pbf`], minzoom: 5, maxzoom: 19,
        attribution: ATTRIBUTION_IGN },
      "route-photo": { type: "geojson", data: EMPTY },  // linéaire de la route de la photo (carte.js, setRoadLine)
      contour: { type: "geojson", data: EMPTY },  // commune choisie dans la recherche (recherche.js)
      voies: { type: "vector", tiles: [ROADS_TILES], minzoom: ROADS_MINZOOM, maxzoom: 19, attribution: ATTRIBUTION_IGN },
      // tuiles jusqu'au zoom 13 seulement, agrandies au-delà : à partir du zoom 14, le Plan IGN
      // dédouble les routes à chaussées séparées
      numerotees: { type: "vector", tiles: [NUMBERED_TILES], maxzoom: 13, attribution: ATTRIBUTION_IGN },
      ...Object.fromEntries(ADMIN_LEVELS.map((level) => ["admin-" + level.id, { type: "geojson", data: EMPTY }])),
    },
    layers: [
      { id: "plan", type: "raster", source: "plan", layout: startLayout("plan") },
      { id: "ortho", type: "raster", source: "ortho", layout: startLayout("ortho") },
      { id: "express", type: "raster", source: "express", layout: startLayout("express") },
      { id: "mnt", type: "raster", source: "mnt", layout: startLayout("mnt") },
      { id: "mns", type: "raster", source: "mns", layout: startLayout("mns") },
      { id: "mnh", type: "raster", source: "mnh", layout: startLayout("mnh") },
      // Cadastre, sur le fond et sous le filaire (couleurs du Parcellaire Express de l'IGN) : parcelles numérotées teintées (le
      // domaine public, voirie et cours d'eau, n'en a pas : sans teinte), bâtiments, limites des parcelles (pas celles des feuilles)
      {
        id: "cadastre-parcelles", type: "fill", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none" },
        paint: { "fill-color": "#ff8000", "fill-opacity": PARCEL_TINT },
      },
      {
        id: "cadastre-batiments", type: "fill", source: "cadastre", "source-layer": "batiment", layout: { visibility: "none" },
        paint: { "fill-color": "#c17d73", "fill-opacity": 0.45, "fill-outline-color": "#b580ff" },
      },
      {
        id: "cadastre", type: "line", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none" },
        paint: { "line-color": "#ff8000", "line-width": ["interpolate", ["linear"], ["zoom"], 15, 0.6, 18, 1.6, 21, 2.5] },
      },
      // Parcelle où se tient la caméra, en jaune, et parcelle visée : la première que coupe la ligne de cap, à moins de
      // CADASTRE_VISEE m, en vert (aimCadastre)
      {
        id: "cadastre-camera-fond", type: "fill", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none" }, filter: ["==", ["get", "idu"], ""], paint: { "fill-color": SOUS_CAMERA, "fill-opacity": 0.3 },
      },
      {
        id: "cadastre-camera", type: "line", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none", "line-join": "round" }, filter: ["==", ["get", "idu"], ""],
        paint: { "line-color": SOUS_CAMERA, "line-width": ["interpolate", ["linear"], ["zoom"], 15, 2, 18, 3.5, 21, 5] },
      },
      {
        id: "cadastre-vise-fond", type: "fill", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none" }, filter: ["==", ["get", "idu"], ""], paint: { "fill-color": VISEE, "fill-opacity": 0.3 },
      },
      {
        id: "cadastre-vise", type: "line", source: "cadastre", "source-layer": "parcelle", minzoom: CADASTRE_MINZOOM,
        layout: { visibility: "none", "line-join": "round" }, filter: ["==", ["get", "idu"], ""],
        paint: { "line-color": VISEE, "line-width": ["interpolate", ["linear"], ["zoom"], 15, 2, 18, 3.5, 21, 5] },
      },
      // Filaire des voies, sous les limites administratives : voies sans numéro de la BD TOPO
      // (sentiers, escaliers et bacs exclus), puis routes numérotées du Plan IGN
      ...[["voies-lisere", true], ["voies", false]].map(([id, casing]) => ({
        id, type: "line", source: "voies", "source-layer": "troncon_de_route", minzoom: ROADS_MINZOOM,
        filter: ["all", ["!", ["has", "cpx_numero"]],
          ["!", ["in", ["get", "nature"], ["literal", ["Sentier", "Escalier", "Bac ou liaison maritime"]]]]],
        layout: { "line-join": "round", "line-cap": "round" },
        paint: casing ? { "line-color": "#333333", "line-opacity": 0.5, "line-width": roadWidth(1.5) }
          : { "line-color": roadColor("cpx_numero"), "line-opacity": 0.8, "line-width": roadWidth(0) },
      })),
      ...[["numerotees-lisere", true], ["numerotees", false]].map(([id, casing]) => ({
        id, type: "line", source: "numerotees", "source-layer": "toponyme_routier_numero_lin",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: casing ? { "line-color": "#333333", "line-opacity": 0.5, "line-width": roadWidth(1.5) }
          : { "line-color": roadColor("texte"), "line-opacity": 0.8, "line-width": roadWidth(0) },
      })),
      // Linéaire de la route départementale de la photo, dans son département : lueur jaune clair (pulsée
      // à l'apparition, voir pulseRoadLine) sous un trait jaune plus épais que la voie ; sous le filaire Panoramax, qui reste visible
      {
        id: "route-photo-lueur", type: "line", source: "route-photo", layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": "#fff6a0", "line-width": roadWidth(14), "line-blur": 6, "line-opacity": routePhotoFade(0.7) },
      },
      {
        id: "route-photo", type: "line", source: "route-photo", layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": "#ffe600", "line-width": roadWidth(3), "line-opacity": routePhotoFade(1) },
      },
      // Limites administratives : contours des polygones, sous le filaire et les mesures
      // (liseré blanc dessous : lisibles sur l'orthophoto)
      ...ADMIN_LEVELS.flatMap((level) => [
        {
          id: `admin-${level.id}-lisere`, type: "line", source: "admin-" + level.id, minzoom: level.minzoom,
          ...(level.filter && { filter: level.filter }),
          layout: { "line-join": "round" },
          paint: { "line-color": "#ffffff", "line-opacity": 0.6, "line-width": adminWidth(level, 2) },
        },
        {
          id: "admin-" + level.id, type: "line", source: "admin-" + level.id, minzoom: level.minzoom,
          ...(level.filter && { filter: level.filter }),
          layout: { "line-join": "round" },
          paint: { "line-opacity": 0.85, ...level.paint, "line-width": adminWidth(level, 0) },
        },
      ]),
      // Filaire : densité à petite échelle, séquences, puis photos
      {
        id: "grille", type: "circle", source: "panoramax", "source-layer": "grid", maxzoom: 7,
        paint: { "circle-color": ORANGE, "circle-opacity": NETWORK_OPACITY, "circle-radius": 2 },
      },
      {
        id: "sequences", type: "line", source: "panoramax", "source-layer": "sequences", minzoom: 6,
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": ORANGE, "line-opacity": NETWORK_OPACITY,
          "line-width": ["interpolate", ["linear"], ["zoom"], 6, 0.6, 12, 1.5, 17, 3],
        },
      },
      {
        id: "photos", type: "circle", source: "panoramax", "source-layer": "pictures", minzoom: 15,
        paint: {
          // plus petits que le filaire d'origine (3,5)
          "circle-color": ORANGE, "circle-radius": 2.5, "circle-opacity": NETWORK_OPACITY,
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.7, "circle-stroke-opacity": NETWORK_OPACITY,
        },
      },
      // Cartouches des routes numérotées sous le zoom 15 (Plan IGN), puis de la BD TOPO, qui
      // porte aussi les numéros européens
      {
        id: "numerotees-cartouches", type: "symbol", source: "numerotees", "source-layer": "toponyme_routier_numero_lin",
        maxzoom: ROADS_MINZOOM,
        layout: {
          "symbol-placement": "line", "symbol-spacing": 400, "icon-rotation-alignment": "viewport",
          "icon-padding": 60, "icon-image": ["concat", "cartouche:", CARTOUCHE_TEXT["numerotees-cartouches"]],
        },
      },
      // Cartouches des numéros de route (images dessinées à la demande, voir cartoucheImage),
      // droits quel que soit le sens de la route, au-dessus du filaire Panoramax
      {
        id: "voies-cartouches", type: "symbol", source: "voies", "source-layer": "troncon_de_route", minzoom: ROADS_MINZOOM,
        // ni bretelles ni giratoires (un échangeur en serait couvert) ; marge autour de chaque
        // cartouche : deux cartouches proches (chaussées séparées, tronçons voisins) ne
        // s'affichent pas ensemble
        filter: ["all", ["any", ["has", "cpx_numero"], ["has", "cpx_numero_route_europeenne"]],
          ["!", ["in", ["get", "nature"], ["literal", ["Bretelle", "Rond-point"]]]]],
        layout: {
          "symbol-placement": "line", "symbol-spacing": 400, "icon-rotation-alignment": "viewport",
          "icon-padding": 60,
          "icon-image": ["concat", "cartouche:", CARTOUCHE_TEXT["voies-cartouches"]],
        },
      },
      // Contour de la commune choisie dans la recherche de lieux : liseré blanc, tirets
      {
        id: "contour-halo", type: "line", source: "contour",
        paint: { "line-color": "#ffffff", "line-width": 4, "line-opacity": 0.8 },
      },
      {
        id: "contour", type: "line", source: "contour",
        paint: { "line-color": "#3949ab", "line-width": 2, "line-dasharray": [3, 2] },
      },
      // Points de repère des routes (voir showMilestones), sous le curseur et les mesures
      {
        id: "pr", type: "circle", source: "pr", minzoom: PR_MINZOOM,
        paint: {
          "circle-color": VERT_PR, "circle-radius": ["interpolate", ["linear"], ["zoom"], 13, 2.5, 17, 4.5],
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 1,
        },
      },
      {
        id: "cadastre-bornes", type: "circle", source: "cadastre", "source-layer": "borne_limite_propriete",
        minzoom: CADASTRE_BORNES_ZOOM,
        layout: { visibility: "none" },
        paint: { "circle-color": "#ffffff", "circle-radius": 3, "circle-stroke-color": "#ff4fd8", "circle-stroke-width": 1.5 },
      },
      // Section et numéro de chaque parcelle, à son point d'étiquette (localisant) : image dessinée à la demande
      // (parcelImage), de taille fixe à l'écran ; celles qui se chevauchent sont masquées
      {
        id: "cadastre-sections", type: "symbol", source: "cadastre", "source-layer": "localisant", minzoom: CADASTRE_SECTIONS_ZOOM,
        layout: { visibility: "none",
          "icon-image": ["concat", "parcelle:", ["get", "section"], "|", ["get", "numero"]], "icon-padding": 1 },
      },
      // Couche importée (GeoJSON) : couleur de chaque objet (Couche.style), sous les mesures
      {
        id: "couche-traits", type: "line", source: "couche", filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": ["get", "_couleur"], "line-width": 2.5 },
      },
      {
        id: "couche-points", type: "circle", source: "couche", filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-color": ["get", "_couleur"], "circle-radius": 5, "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 1.5 },
      },
      // Résultats de la session précédente, en lecture seule : gris, sous ceux de la session
      {
        id: "precedents-traits", type: "line", source: "precedents", filter: ["==", ["geometry-type"], "LineString"],
        paint: { "line-color": "#757575", "line-width": 3, "line-dasharray": [2, 1] },
      },
      {
        id: "precedents-points", type: "circle", source: "precedents", filter: ["==", ["geometry-type"], "Point"],
        paint: { "circle-color": "#757575", "circle-opacity": 0.6, "circle-radius": 5,
          "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 },
      },
      // Mesures, visées et points (voir web_app.App.map_geojson)
      {
        id: "visees-halo", type: "line", source: "mesures", filter: kind("visee"),
        paint: { "line-color": "#ffffff", "line-opacity": 0.8, "line-width": 4 },
      },
      {
        id: "visees", type: "line", source: "mesures", filter: kind("visee"),
        paint: { "line-color": ROUGE, "line-width": 2, "line-dasharray": [3, 2] },
      },
      {
        id: "traits", type: "line", source: "mesures", filter: kind("mesure"),
        paint: { "line-color": ROUGE, "line-width": 3 },
      },
      {  // point triangulé gardé (point de référence d'une hauteur) : disque plus large que la
        // croix de mesure, dessiné dessous, pour rester visible autour d'elle
        id: "triangules", type: "circle", source: "mesures", filter: kind("triangule"),
        paint: {
          "circle-color": ROUGE, "circle-opacity": 0.6, "circle-radius": 6.5,
          "circle-stroke-color": ROUGE, "circle-stroke-width": 1.5,
        },
      },
      {  // croix jaunes, comme dans la visionneuse (image fournie à la demande, voir crossImage)
        id: "points", type: "symbol", source: "mesures", filter: kind("point"),
        layout: { "icon-image": "croix", "icon-allow-overlap": true, "icon-ignore-placement": true },
      },
      {
        id: "cibles", type: "circle", source: "mesures", filter: kind("cible"),
        paint: { "circle-color": "rgba(0, 0, 0, 0)", "circle-radius": 7, "circle-stroke-width": 2.5, "circle-stroke-color": ROUGE },
      },
      {  // largeur dans la visionneuse (src/largeur.js) : droite verte ou rouge sans liseré (gestes de src/largeur.js : profondeur, rotation, perpendiculaire), bords en petits traits rouges perpendiculaires (taille écran) ; pas interactifs
        id: "largeur-droite", type: "line", source: "largeur", filter: ["==", ["geometry-type"], "LineString"],
        paint: {  // verte (photo calée) ou rouge (pas encore) ; prolongement de chaque côté (moitié de la longueur) plus fin et atténué
          "line-color": ["coalesce", ["get", "couleur"], "#39ff14"], "line-width": ["case", ["boolean", ["get", "prolongement"], false], 1.5, 2.5],
          "line-opacity": ["case", ["boolean", ["get", "prolongement"], false], 0.6, 1],
        },
      },
      {
        id: "largeur-bords", type: "symbol", source: "largeur", filter: ["all", ["==", ["geometry-type"], "Point"], ["==", ["get", "role"], "bord"]],
        layout: {
          "icon-image": "largeur-bord", "icon-rotate": ["get", "angle"], "icon-rotation-alignment": "map",
          "icon-allow-overlap": true, "icon-ignore-placement": true,
        },
      },
      {  // liseré clair sous le trait du travers : lisible sur la photo aérienne comme sur la carte
        id: "travers-lisere", type: "line", source: "travers", filter: ["in", ["get", "role"], ["literal", ["travers", "voisin", "devers"]]],
        paint: { "line-color": ["get", "fond"], "line-width": ["case", ["==", ["get", "role"], "devers"], 8, ["==", ["get", "role"], "voisin"], 4, 6.5], "line-opacity": 0.75 },
      },
      {  // travers du profil (src/profil.js, mapTrace) : couleurs du graphique portées par chaque objet ; pas interactifs
        id: "travers-ligne", type: "line", source: "travers", filter: ["in", ["get", "role"], ["literal", ["travers", "voisin", "devers"]]],
        paint: { "line-color": ["get", "couleur"], "line-width": ["case", ["==", ["get", "role"], "devers"], 5, ["==", ["get", "role"], "voisin"], 2, 3.5] },
      },
      {
        id: "travers-points", type: "circle", source: "travers", filter: ["in", ["get", "role"], ["literal", ["chute"]]],
        paint: { "circle-radius": 6, "circle-color": ["get", "couleur"], "circle-stroke-width": 2, "circle-stroke-color": ["get", "fond"] },
      },
    ],
  };
}

/** Étiquette d'une parcelle, "section|numéro" : section ("0C" : « C », zéros de tête retirés comme sur le plan) au-dessus
 * du numéro, même police, violet des numéros du Parcellaire Express, liseré blanc (dessinée au double). */
function parcelImage(spec) {
  const [section, number] = spec.split("|");
  // 13,75 px : 25 % de plus que les 11 px d'abord retenus (lisibilité)
  const lines = [section.replace(/^0+(?=.)/, ""), number], scale = 2, font = `600 ${13.75 * scale}px sans-serif`, line = 16 * scale;
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
  ctx.font = font;
  canvas.width = Math.ceil(Math.max(...lines.map((t) => ctx.measureText(t).width))) + 6 * scale;
  canvas.height = line * lines.length + 2 * scale;
  ctx.font = font;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.lineWidth = 3 * scale;
  ctx.strokeStyle = "#ffffff";
  ctx.fillStyle = "#6a00ff";
  lines.forEach((t, i) => {
    ctx.strokeText(t, canvas.width / 2, scale + line * (i + 0.5));
    ctx.fillText(t, canvas.width / 2, scale + line * (i + 0.5));
  });
  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

/** Cartouches d'une route, "européens|numéros" (numéros séparés par « / ») : les européens à
 * gauche des autres, comme sur les panneaux. Lettre, numéro (espacés s'il a au plus deux
 * chiffres, comme dans l'IISR : « D 28 », « N106 ») et suffixe en minuscule italique. */
function cartoucheImage(spec, halo = false) {
  const [european, numbers] = spec.split("|");
  const parts = [european, numbers].flatMap((list) => list.split("/").map((n) => n.replace(/\s+/g, "")).filter(Boolean))
    .filter((n, i, all) => all.indexOf(n) === i)  // BD TOPO : numéro parfois en double (« D905/D905 »)
    .map((n) => /^([A-Z])(\d+)([A-Z]*)$/.exec(n) || [n, n, "", ""]);
  const scale = 2, height = 17 * scale, gap = 3 * scale, pad = 4 * scale, squeeze = 0.86;  // caractères resserrés
  const bold = `700 ${12 * scale}px Inter, sans-serif`, italic = `italic 700 ${12 * scale}px Inter, sans-serif`;
  const ctx = document.createElement("canvas").getContext("2d");
  const pieces = parts.map(([, letter, digits, suffix]) => {
    const main = letter + (digits && digits.length <= 2 ? " " : "") + digits;
    ctx.font = bold;
    const mainWidth = ctx.measureText(main).width * squeeze;
    ctx.font = italic;
    const suffixWidth = suffix ? ctx.measureText(suffix.toLowerCase()).width * squeeze + scale : 0;
    return { letter, main, suffix: suffix.toLowerCase(), mainWidth, width: mainWidth + suffixWidth + 2 * pad };
  });
  const width = Math.max(1, pieces.reduce((sum, p) => sum + p.width, 0) + gap * (pieces.length - 1));
  const canvas = ctx.canvas;
  const margin = halo ? 7 * scale : 0;  // place de la lueur autour du cartouche
  canvas.width = Math.ceil(width) + 2 + 2 * margin;
  canvas.height = height + 2 + 2 * margin;
  ctx.translate(margin, margin);
  let x = 1;
  for (const p of pieces) {
    const style = CARTOUCHES[p.letter] || CARTOUCHES.C;
    ctx.beginPath();
    if (halo) {  // lueur jaune clair de la route de la photo (#fff6a0) : cartouche élargi et flouté, dessous
      const g = 3 * scale;
      ctx.save();
      Object.assign(ctx, { filter: `blur(${2 * scale}px)`, fillStyle: "#fff6a0", globalAlpha: 0.95 });
      ctx.beginPath();
      ctx.roundRect(x - g, 1 - g, p.width + 2 * g, height + 2 * g, 6 * scale);
      ctx.fill();
      ctx.restore();
      ctx.beginPath();
    }
    ctx.roundRect(x, 1, p.width, height, 3 * scale);
    ctx.fillStyle = style.fond;
    ctx.fill();
    ctx.lineWidth = style.listel ? 1.5 * scale : 1;
    ctx.strokeStyle = style.listel || "rgba(0, 0, 0, 0.35)";  // fonds sans listel : fin contour, lisible sur la carte
    ctx.stroke();
    ctx.fillStyle = style.texte;
    ctx.textBaseline = "middle";
    ctx.save();
    ctx.translate(x + pad, 1 + height / 2 + scale / 2);
    ctx.scale(squeeze, 1);
    ctx.font = bold;
    ctx.fillText(p.main, 0, 0);
    if (p.suffix) {
      ctx.font = italic;
      ctx.fillText(p.suffix, p.mainWidth / squeeze + scale, 0);
    }
    ctx.restore();
    x += p.width + gap;
  }
  return ctx.getImageData(0, 0, canvas.width, canvas.height);
}

/** Croix jaune d'un point cliqué, cernée de sombre (18 pixels, dessinée au double). */
function crossImage() {
  const size = 36, canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d");
  const c = size / 2, arm = 16;
  for (const [color, width] of [["rgba(0, 0, 0, 0.7)", 8], [JAUNE, 4]]) {
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(c - arm, c); ctx.lineTo(c + arm, c);
    ctx.moveTo(c, c - arm); ctx.lineTo(c, c + arm);
    ctx.stroke();
  }
  return ctx.getImageData(0, 0, size, size);
}

/** Petit trait vertical rouge (rouge des poignées de la photo, src/largeur.js), sans liseré : bord de la largeur dans la visionneuse,
 * tourné perpendiculairement à la droite par icon-rotate ; 19,5 px à l'écran quel que soit le zoom (13 px avant le 21/11/2026,
 * ×1,5). Canvas 4 × 39 à pixelRatio 2 : trait rouge de 4 px de canvas (2 px écran) sur toute la hauteur. */
function edgeTickImage() {
  const w = 4, h = 39, canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ff1f3d";
  ctx.fillRect(0, 0, w, h);
  return ctx.getImageData(0, 0, w, h);
}

export {
  CARTOUCHE_TEXT, ROUTE_PHOTO_ZOOM, routePhotoFade,
  ADMIN_LEVELS, ADMIN_NEAR_ZOOM, ATTRIBUTION_IGN, ATTRIBUTION_OFM, ATTRIBUTION_PANORAMAX,
  BACKGROUNDS, CADASTRE_BATIMENTS_ZOOM, CADASTRE_BORNES_ZOOM, CADASTRE_MINZOOM, CADASTRE_SECTIONS_ZOOM,
  CARTOUCHES, CURSEUR, EMPTY, EXPRESS_LAYERS, EXPRESS_YEARS, GEOPF, GLYPHS, JAUNE,
  NAMES_LAYERS, NAMES_SCALE, NAMES_STYLE, NETWORK_LAYERS, NETWORK_OPACITY, NUMBERED_TILES,
  ORANGE, PARCEL_GROUND, PARCEL_TINT, PARCEL_TINT_ON_PLAN, PLAN_PARCELS, PR_LABEL_ZOOM, PR_MINZOOM,
  ROADS_LAYERS, ROADS_MINZOOM, ROADS_TILES, ROUGE, SOUS_CAMERA, VECTOR_BASES, VERT_PR, VISEE,
  adminDataset, adminWidth, backgroundName, baseStyle, cartoucheImage, crossImage, edgeTickImage,
  imageLayerShown, kind, parcelImage, roadColor, roadWidth, scaledSize, wmts,
};
