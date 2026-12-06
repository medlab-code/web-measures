// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Carte : fonds IGN, filaire Panoramax (même style que le plugin QGIS), mesures, visées,
// curseur de vue, photo la plus proche d'un clic, filtre des photos, instance Panoramax.

import { Couche } from "./couche.js";
import { ErreurClaire } from "./erreurs.js";

const Carte = (() => {
  const META_API = "https://api.panoramax.xyz/api";
  const GEOPF = "https://data.geopf.fr";
  const ORANGE = "#ff6f00";
  const ROUGE = "#e53935";  // trait d'une mesure, visées : comme dans le plugin
  const JAUNE = "#ffeb00";  // points cliqués
  const CURSEUR = "#0078ff";  // curseur de vue
  const VISEE = "#1b9e3e";  // parcelle cadastrale visée par la ligne de cap
  const SOUS_CAMERA = "#f2c200";  // parcelle cadastrale où se tient la caméra
  const VERT_PR = "#2e7d32";  // points de repère (PR) des routes

  let apiUrl = META_API;  // instance courante (voir setInstance)
  const tilesUrl = () => `${apiUrl}/map/{z}/{x}/{y}.mvt`;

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
  // everywhere : sur tous les fonds ; sinon (communes) avec le fond « orthophoto avec noms » seulement
  const adminOn = (level) => level.everywhere || adminNames;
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
  const ROADS_LAYERS = ["voies-lisere", "voies", "numerotees-lisere", "numerotees", "numerotees-cartouches", "voies-cartouches"];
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
  /** Taille de texte du style IGN (nombre ou paliers { stops }) multipliée par NAMES_SCALE. */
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
  let expressYear = Math.max(...EXPRESS_YEARS);
  const ATTRIBUTION_PANORAMAX = '<a href="https://panoramax.fr">Panoramax</a>';
  const EMPTY = { type: "FeatureCollection", features: [] };
  const kind = (...kinds) => ["in", ["get", "kind"], ["literal", kinds]];

  /** Options : vectorPlan, Plan IGN vectoriel au lieu de ses images ; background, fond de départ (nom normalisé, ou null). */
  let mapOptions = { vectorPlan: false, background: null };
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
  /** Style d'une couche d'images au départ : visible selon le fond de départ s'il est connu, sinon (comportement
   * d'origine) le Plan IGN seul. */
  const startLayout = (id) => {
    const name = mapOptions.background ?? "plan";
    return { visibility: imageLayerShown(id, name, mapOptions.vectorPlan) ? "visible" : "none" };
  };
  // cadastre du Plan IGN vectoriel, jamais dessiné (celui du réglage « Cadastre » suffit) : parcelles, sections et leurs
  // numéros ; numéros d'adresse gardés
  const PLAN_PARCELS = ["parcellaire_parcelle", "parcellaire_section", "toponyme_parcellaire_parcelle", "toponyme_parcellaire_section"];
  /** Style de départ de la carte (MapLibre) : sources (fonds en images, filaire Panoramax, cadastre, limites,
   * couche, mesures) et couches dans l'ordre d'affichage ; les fonds vectoriels s'ajoutent ensuite. Une fonction :
   * il lit des constantes déclarées plus bas (CADASTRE_MINZOOM…). Les couches d'images sont visibles ou non dès le
   * départ selon le fond demandé à createMap (option background) : pas de tuiles du Plan IGN téléchargées pour rien ;
   * sans cette option, le Plan IGN en images est visible. */
  function baseStyle() {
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
          type: "vector", tiles: [tilesUrl()], minzoom: 0, maxzoom: 15, attribution: ATTRIBUTION_PANORAMAX,
        },
        mesures: { type: "geojson", data: EMPTY },
        precedents: { type: "geojson", data: EMPTY },  // résultats de la session précédente (showPrevious)
        nez: { type: "geojson", data: EMPTY },  // droite de la largeur dans la visionneuse et ses deux bords (showNez)
        travers: { type: "geojson", data: EMPTY },  // travers du profil de la photo, fenêtre du profil ouverte (showTravers)
        couche: { type: "geojson", data: EMPTY },  // couche importée (showOverlay)
        pr: { type: "geojson", data: EMPTY },
        // Cadastre (#36, réglage « Cadastre sur la carte », voir setCadastre) : Parcellaire Express en tuiles vectorielles
        // (parcelles dès le zoom 15 ; bâtiments, bornes et points d'étiquette dès le zoom 17), nettes à tout zoom
        cadastre: { type: "vector", tiles: [`${GEOPF}/tms/1.0.0/PCI/{z}/{x}/{y}.pbf`], minzoom: 5, maxzoom: 19,
          attribution: ATTRIBUTION_IGN },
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
            "icon-padding": 60, "icon-image": ["concat", "cartouche:|", ["get", "texte"]],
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
            "icon-image": ["concat", "cartouche:", ["coalesce", ["get", "cpx_numero_route_europeenne"], ""], "|",
              ["coalesce", ["get", "cpx_numero"], ""]],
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
        {  // largeur dans la visionneuse (src/nez.js) : droite verte ou rouge sans liseré (gestes de src/nez.js : profondeur, rotation, perpendiculaire), bords en petits traits rouges perpendiculaires (taille écran) ; pas interactifs
          id: "nez-droite", type: "line", source: "nez", filter: ["==", ["geometry-type"], "LineString"],
          paint: {  // verte (photo calée) ou rouge (pas encore) ; prolongement de chaque côté (moitié de la longueur) plus fin et atténué
            "line-color": ["coalesce", ["get", "couleur"], "#39ff14"], "line-width": ["case", ["boolean", ["get", "prolongement"], false], 1.5, 2.5],
            "line-opacity": ["case", ["boolean", ["get", "prolongement"], false], 0.6, 1],
          },
        },
        {
          id: "nez-bords", type: "symbol", source: "nez", filter: ["all", ["==", ["geometry-type"], "Point"], ["==", ["get", "role"], "bord"]],
          layout: {
            "icon-image": "nez-bord", "icon-rotate": ["get", "angle"], "icon-rotation-alignment": "map",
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

  /** Carte MapLibre dans container ; center, zoom : vue de départ (par défaut la Côte-d'Or) ; rotation : faux pour une carte toujours orientée
   * nord en haut (ni glisser du clic droit, ni deux doigts, ni clavier, ni boussole : l'application principale) ;
   * background : fond mémorisé, appliqué dès le style de départ aux couches d'images (le Plan IGN en images n'est
   * alors pas chargé quand un autre fond est choisi) ; setBackground reste à appeler au « load » (fonds vectoriels, noms,
   * voies, limites). Sans lui, le Plan IGN en images est visible au départ. */
  function createMap(container, { vectorPlan = false, center = [5.04, 47.32], zoom = 9, rotation = true, background = null } = {}) {
    mapOptions = { vectorPlan, background: background == null ? null : backgroundName(background) };
    const el = typeof container === "string" ? document.getElementById(container) : container;
    const ownerWindow = () => el?.ownerDocument?.defaultView || window;
    const map = new maplibregl.Map({
      container,
      attributionControl: false,  // ajouté replié ci-dessous
      center,
      zoom,
      maxZoom: 24,  // 0,6 cm par pixel : la Bird Eye (1,5 cm par pixel) se vise de près ; les fonds de carte sont agrandis
      maxPitch: 0,  // carte toujours vue d'aplomb : le clic droit glissé ne l'incline plus
      pitchWithRotate: false,
      pixelRatio: ownerWindow().devicePixelRatio || 1,
      maxCanvasSize: [8192, 8192],  // au-delà de 4096 px physiques (multi-écrans, 4K), MapLibre abaissait pixelRatio et floutait la carte
      style: baseStyle(),
    });
    // Multi-écrans (ex. Windows à 100 % et 125 % / 150 %) et carte détachée : ResizeObserver ne voit pas changer
    // devicePixelRatio, et MapLibre lit celui de la fenêtre principale au lieu de celle où se trouve réellement #carte.
    let watchedWin = null, dprMedia = null;
    function watchDpr() {
      dprMedia?.removeEventListener("change", onDprChange);
      watchedWin = ownerWindow();
      dprMedia = watchedWin.matchMedia?.(`(resolution: ${watchedWin.devicePixelRatio || 1}dppx)`) || null;
      dprMedia?.addEventListener("change", onDprChange, { once: true });
    }
    function syncPixelRatio(forceResize = false) {
      if (map._removed) return;
      const win = ownerWindow(), ratio = win.devicePixelRatio || 1;
      if (map.getPixelRatio() !== ratio) map.setPixelRatio(ratio);
      else if (forceResize) map.resize();
      if (win !== watchedWin || !dprMedia) watchDpr();
    }
    function onDprChange() {
      dprMedia = null;
      syncPixelRatio();
    }
    watchDpr();
    const onWinResize = () => syncPixelRatio();
    window.addEventListener("resize", onWinResize);
    map.syncPixelRatio = syncPixelRatio;
    map.once("remove", () => {
      dprMedia?.removeEventListener("change", onDprChange);
      window.removeEventListener("resize", onWinResize);
    });
    map.on("styleimagemissing", (e) => {
      if (e.id === "nez-bord" && !map.hasImage("nez-bord")) map.addImage("nez-bord", edgeTickImage(), { pixelRatio: 2 });
      if (e.id === "croix" && !map.hasImage("croix")) map.addImage("croix", crossImage(), { pixelRatio: 2 });
      if (e.id.startsWith("cartouche:") && !map.hasImage(e.id)) {
        map.addImage(e.id, cartoucheImage(e.id.slice("cartouche:".length)), { pixelRatio: 2 });
      }
      if (e.id.startsWith("parcelle:") && !map.hasImage(e.id))
        map.addImage(e.id, parcelImage(e.id.slice("parcelle:".length)), { pixelRatio: 2 });
    });
    if (!rotation) {
      map.dragRotate.disable();
      map.touchZoomRotate.disableRotation();
      map.keyboard.disableRotation();
    }
    // Pas de boutons de zoom (+/−) : la molette et le pincement suffisent (la page principale) ; le groupe reste, vide, et reçoit les
    // boutons ajoutés par les autres fichiers (échange, détacher, filaire, Bird Eye).
    map.addControl(new maplibregl.NavigationControl({ showZoom: rotation, showCompass: rotation }), "top-left");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    // Attributions repliées derrière le bouton ⓘ (et le choix du fond qui s'y trouve) : MapLibre les déplie
    // d'office à la création et quand des sources arrivent (classe maplibregl-compact-show) ; repliées dès
    // l'ajout, puis à « load » et au premier « idle ». Un clic sur ⓘ les ouvre et les referme comme avant.
    const replierAttributions = () => {
      const attrib = map.getContainer().querySelector(".maplibregl-ctrl-attrib");
      if (!attrib?.classList.contains("maplibregl-compact-show")) return;
      attrib.classList.remove("maplibregl-compact-show");
      attrib.setAttribute("open", "");  // état « replié » de MapLibre (voir _toggleAttribution)
    };
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    replierAttributions();
    map.once("load", replierAttributions);
    map.once("idle", replierAttributions);
    map.once("load", () => loadedMaps.add(map));  // voir whenLoaded
    return map;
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

  /** Croix jaune d'un point cliqué, cernée de sombre (18 pixels, dessinée au double). */
  /** Cartouches d'une route, "européens|numéros" (numéros séparés par « / ») : les européens à
   * gauche des autres, comme sur les panneaux. Lettre, numéro (espacés s'il a au plus deux
   * chiffres, comme dans l'IISR : « D 28 », « N106 ») et suffixe en minuscule italique. */
  function cartoucheImage(spec) {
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
    canvas.width = Math.ceil(width) + 2;
    canvas.height = height + 2;
    let x = 1;
    for (const p of pieces) {
      const style = CARTOUCHES[p.letter] || CARTOUCHES.C;
      ctx.beginPath();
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

  /** Affiche ou masque le filaire des voies et ses cartouches. */
  function setRoadsVisible(map, shown) {
    for (const id of ROADS_LAYERS) map.setLayoutProperty(id, "visibility", shown ? "visible" : "none");
  }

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

  /** Petit trait vertical rouge (rouge des poignées de la photo, src/nez.js), sans liseré : bord de la largeur dans la visionneuse,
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

  function setBackground(map, name) {
    name = backgroundName(name);
    const vector = name === "ofm" ? "ofm" : name === "plan" && mapOptions.vectorPlan ? "planv" : null;
    for (const [key, base] of Object.entries(vectorBases)) {
      for (const id of base.ids) map.setLayoutProperty(id, "visibility", key === vector ? "visible" : "none");
    }
    if (vector) loadVector(map, vector, () => vectorShown === vector);
    vectorShown = vector;
    // Teinte orange des parcelles allégée sur le jaune des parcelles du Plan IGN vectoriel (PARCEL_GROUND)
    map.setPaintProperty("cadastre-parcelles", "fill-opacity", vector === "planv" ? PARCEL_TINT_ON_PLAN : PARCEL_TINT);
    for (const id of BACKGROUNDS) {
      if (id === "noms" || id === "ofm") continue;  // pas une couche d'images : l'orthophoto et les noms par-dessus
      map.setLayoutProperty(id, "visibility", imageLayerShown(id, name, mapOptions.vectorPlan) ? "visible" : "none");
    }
    namesShown = name === "noms";
    if (namesShown) loadNames(map);
    // Orthophoto avec noms : avec les voies et les limites des communes (départements et métropoles : tous les fonds)
    setRoadsVisible(map, namesShown);
    setAdminVisible(map, namesShown);
    for (const id of namesIds) map.setLayoutProperty(id, "visibility", namesShown ? "visible" : "none");
    loadMilestones(map);
  }

  let vectorShown = null;  // fond vectoriel affiché (clé de VECTOR_BASES), ou null
  const vectorBases = {};  // clé -> { ids : couches ajoutées, loading }
  // Bâtiments des fonds vectoriels (Plan IGN, OpenFreeMap), masqués avec le cadastre dès CADASTRE_BATIMENTS_ZOOM : ceux du
  // cadastre, un peu décalés, les doubleraient ; dessinés en dessous (le cadastre n'en a pas)
  const BUILDING_LAYERS = ["bati_surf", "building"], buildingMax = new Map();  // couche -> zoom maximal de son style
  const buildingZoom = (map, id) => map.setLayerZoomRange(id, map.getLayer(id).minzoom ?? 0,
    cadastreOn ? Math.min(buildingMax.get(id), CADASTRE_BATIMENTS_ZOOM) : buildingMax.get(id));
  /** Ajoute (une fois) les couches d'un fond vectoriel, au-dessus des fonds en images et sous tout le reste ; shown() :
   * encore choisi à leur arrivée. */
  function loadVector(map, key, shown) {
    const base = vectorBases[key] ??= { ids: [], loading: null };
    base.loading ??= (async () => {
      try {
        const def = VECTOR_BASES[key], style = await (await fetch(def.style)).json();
        const spriteUrl = typeof style.sprite === "string" ? style.sprite : style.sprite[0].url;
        // MapLibre refuse un sprite déjà présent (même identifiant ou même URL : « all the sprites' URLs must be unique »)
        if (!map.getSprite().some((sprite) => sprite.id === key || sprite.url === spriteUrl)) map.addSprite(key, spriteUrl);
        // Pictogrammes nommés par le style mais absents de ses images (OpenFreeMap : bicycle_parking, gate…) : image vide
        map.on("styleimagemissing", ({ id }) => {
          if (id.startsWith(`${key}:`) && !map.hasImage(id)) map.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) });
        });
        const sources = {};
        for (const [name, source] of Object.entries(style.sources)) {
          if (source.type !== "vector") continue;  // relief ombré des petites échelles (OpenFreeMap) : sans
          const id = `${key}-${name}`;
          map.addSource(id, source.tiles
            ? { type: "vector", tiles: source.tiles, scheme: source.scheme, maxzoom: def.maxzoom ?? 14, attribution: def.attribution }
            : { type: "vector", url: source.url, attribution: def.attribution });
          sources[name] = id;
        }
        /** Nom d'image du style préfixé de la clé : nom, nom à jetons ("{class}_11") ou expression (sorties d'un step
         * ou d'un interpolate sur le zoom traitées une à une : le zoom n'est permis qu'au sommet). */
        const prefixed = (image) => {
          if (typeof image === "string") {
            const parts = image.split(/\{([^}]+)\}/).map((part, i) => (i % 2 ? ["to-string", ["get", part]] : part))
              .filter((part) => part !== "");
            if (!parts.length) return "";
            if (parts.length === 1 && typeof parts[0] === "string") return `${key}:${image}`;
            image = parts.length === 1 ? parts[0] : ["concat", ...parts];
          } else if (Array.isArray(image) && image[0] === "step") {
            return [...image.slice(0, 2), prefixed(image[2]), ...image.slice(3).map((v, i) => (i % 2 ? prefixed(v) : v))];
          } else if (image?.stops) return { ...image, stops: image.stops.map(([z, v]) => [z, prefixed(v)]) };
          return ["let", "i", image,
            ["case", ["==", ["to-string", ["var", "i"]], ""], "", ["concat", `${key}:`, ["to-string", ["var", "i"]]]]];
        };
        for (const layer of style.layers) {
          if (layer.type !== "background" && !sources[layer.source]) continue;
          if (PLAN_PARCELS.includes(layer["source-layer"])) continue;
          const id = `${key}-${layer.id}`;
          // Couches arrêtées au dernier zoom des tuiles (Plan IGN : 18, routes comprises) : gardées au-delà, tuiles agrandies
          const { maxzoom: styleMax, ...kept } = layer;
          const maxzoom = def.maxzoom && styleMax >= def.maxzoom ? undefined : styleMax;
          const layout = { ...layer.layout, visibility: shown() ? "visible" : "none" };
          if (layout["text-size"] != null || layer.type === "symbol")
            layout["text-size"] ??= 16;
          if (Array.isArray(layout["text-font"]) && def.font)
            layout["text-font"] = layout["text-font"].map((f) => (typeof f === "string" ? def.font(f) : f));
          if (layout["icon-image"] != null) layout["icon-image"] = prefixed(layout["icon-image"]);
          const paint = { ...layer.paint };  // motifs (cimetières, marais du Plan IGN) : images du même style
          for (const name of ["fill-pattern", "line-pattern"]) if (paint[name] != null) paint[name] = prefixed(paint[name]);
          const placed = { ...kept, ...(maxzoom != null && { maxzoom }), id,
            ...(layer.source && { source: sources[layer.source] }), layout, paint };
          map.addLayer(placed, "cadastre-parcelles");
          base.ids.push(id);
          if (key === "planv" && layer.id === "bckgrd") {  // fond blanc du Plan IGN : parcelles en jaune léger juste dessus
            map.addLayer({ ...PARCEL_GROUND, id: "planv-parcelles-fond", layout: { visibility: layout.visibility } }, "cadastre-parcelles");
            base.ids.push("planv-parcelles-fond");
          }
          if (BUILDING_LAYERS.includes(layer["source-layer"])) {
            buildingMax.set(id, maxzoom ?? 24);
            buildingZoom(map, id);
          }
        }
      } catch (error) {
        console.warn(`Fond vectoriel ${key} indisponible :`, error);
        base.loading = null;  // nouvel essai au prochain choix du fond
        map.fire("fondindisponible");  // l'application prévient l'utilisateur (une fois par échec : un seul chargement à la fois)
      }
    })();
  }

  /** Affiche ou masque le filaire Panoramax (séquences et photos). */
  function setNetworkVisible(map, shown) {
    for (const id of NETWORK_LAYERS) map.setLayoutProperty(id, "visibility", shown ? "visible" : "none");
  }

  let namesShown = false;
  let namesIds = [];  // couches des noms, une fois chargées
  // biome-ignore lint/correctness/noUnusedVariables: lue par ??= (chargement une seule fois)
  let namesLoading = null;

  /** Ajoute (une fois) les couches de noms du Plan IGN vectoriel, sous le filaire et les mesures. */
  function loadNames(map) {
    namesLoading ??= (async () => {
      try {
        const style = await (await fetch(NAMES_STYLE)).json();
        const { tiles, scheme } = Object.values(style.sources)[0];
        map.setGlyphs(style.glyphs);
        map.setSprite(style.sprite);
        map.addSource("noms", { type: "vector", tiles, scheme, minzoom: 0, maxzoom: 18, attribution: ATTRIBUTION_IGN });
        for (const layer of style.layers) {
          if (layer.type !== "symbol" || !NAMES_LAYERS.includes(layer["source-layer"])) continue;
          if ((layer.maxzoom ?? 24) <= 5) continue;  // pays, continent
          const id = "noms-" + layer.id;
          // Les noms de communes et les numéros de route s'arrêtent au zoom 16 à 18 dans le
          // style IGN : on les garde jusqu'au plus grand zoom de la carte, où l'on mesure
          const big = (layer.maxzoom ?? 24) > 13;
          map.addLayer({
            ...layer, id, source: "noms", maxzoom: big ? 24 : layer.maxzoom,
            layout: {
              ...layer.layout, visibility: namesShown ? "visible" : "none",
              ...(layer.layout?.["text-size"] != null && { "text-size": scaledSize(layer.layout["text-size"]) }),
            },
          }, "grille");
          namesIds.push(id);
        }
      } catch (error) {
        console.warn("Noms du Plan IGN indisponibles :", error);
        namesLoading = null;  // nouvel essai au prochain choix du fond
        map.fire("fondindisponible");
      }
    })();
  }

  /** Ortho-express au plus près de l'année `year` (celle de la photo) parmi les années qui
   * couvrent l'endroit (lon, lat) : une tuile demandée par année candidate, de la plus proche
   * à la plus lointaine, réponses gardées par maille. Retourne l'année retenue (null si aucune
   * ne couvre l'endroit : la couche est alors celle de l'année la plus proche, vide ici). */
  const expressCover = new Map();  // "année maille" -> couverte ?
  let expressRequest = 0;  // n° de la dernière demande : une réponse plus ancienne ne change plus la couche

  async function setExpressYear(map, year, lon, lat) {
    const request = ++expressRequest;
    const order = [...EXPRESS_YEARS].sort((a, b) => Math.abs(a - year) - Math.abs(b - year) || b - a);
    let chosen = null;
    for (const y of order) {
      if (await expressCovers(y, lon, lat)) {
        chosen = y;
        break;
      }
    }
    const shown = chosen ?? order[0];
    if (request === expressRequest && shown !== expressYear) {
      expressYear = shown;
      whenLoaded(map, () => map.getSource("express").setTiles([wmts(EXPRESS_LAYERS[shown], "image/jpeg")]));
    }
    return chosen;
  }

  async function expressCovers(year, lon, lat) {
    const z = 14, n = 2 ** z;
    const x = Math.floor((lon + 180) / 360 * n);
    const r = lat * Math.PI / 180;
    const y = Math.floor((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * n);
    const key = `${year} ${x} ${y}`;
    if (!expressCover.has(key)) {
      const url = wmts(EXPRESS_LAYERS[year], "image/jpeg").replace("{z}", z).replace("{y}", y).replace("{x}", x);
      try {
        const response = await fetch(url);
        if (expressCover.size >= 500) expressCover.delete(expressCover.keys().next().value);
        expressCover.set(key, response.ok && (response.headers.get("content-type") || "").startsWith("image/"));
      } catch {
        return false;  // service injoignable : pas gardé, redemandé plus tard
      }
    }
    return expressCover.get(key);
  }

  // Instance Panoramax -------------------------------------------------------------------

  /** Instances connues du méta-catalogue : [[nom, adresse du site]], triées. */
  async function instances() {
    const response = await fetch(`${META_API}/instances`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    return (data.instances || []).filter((i) => i.url).map((i) => [i.name || i.url, i.url])
      .sort((a, b) => a[0].toLowerCase().localeCompare(b[0].toLowerCase()));
  }

  /** Carte prête (style chargé) : fn tout de suite, sinon à son chargement. */
  // Cartes dont le style a fini son premier chargement : isStyleLoaded() redevient faux pendant le chargement des tuiles
  // ou un ajout de couches (fond vectoriel), alors que « load » ne revient plus (le filtre attendait sans fin)
  const loadedMaps = new WeakSet();
  function whenLoaded(map, fn) {
    if (loadedMaps.has(map) || map.isStyleLoaded()) fn();
    else map.once("load", fn);
  }

  /** Bascule sur une instance (adresse de son site), ou sur le méta-catalogue (""). */
  function setInstance(map, base) {
    let site = (base || "").replace(/\/+$/, "");
    if (site.endsWith("/api")) site = site.slice(0, -4);
    const nextUrl = site ? `${site}/api` : META_API;
    if (nextUrl !== apiUrl) {
      apiUrl = nextUrl;
      photoCache.clear();
      photoInFlight.clear();
    }
    const url = tilesUrl();
    whenLoaded(map, () => map.getSource("panoramax").setTiles([url]));
    return apiUrl;
  }

  // Filtre des photos (même critères que le plugin, voir core/filters.py) ------------------

  let lastFilter = {};  // dernier filtre des photos, pour le réappliquer quand la séquence change
  let sequenceFilter = null;  // identifiant de la séquence seule affichée (filtre « Séquence »), ou null

  function setFilter(map, f) {
    lastFilter = f;
    if (!loadedMaps.has(map) && !map.isStyleLoaded()) {  // MapLibre refuse un filtre avant le chargement du style
      map.once("load", () => setFilter(map, f));
      return;
    }
    const tileTypes = { 360: "equirectangular", flat: "flat" };
    for (const [layer, dateField] of [["sequences", "date"], ["photos", "ts"]]) {
      const parts = ["all"];
      if (f.since) parts.push([">=", ["to-string", ["get", dateField]], f.since]);
      if (f.kind) parts.push(["==", ["get", "type"], tileTypes[f.kind]]);
      if (f.max_gps != null) {
        parts.push(["has", "gps_accuracy"], ["<=", ["to-number", ["get", "gps_accuracy"], 1e9], f.max_gps]);
      }
      if (f.producer) parts.push(["==", ["get", "account_id"], f.producer[0]]);
      if (sequenceFilter) {  // séquence : propriété « id » des lignes ; photos : « sequences » (liste JSON) ou « first_sequence »
        parts.push(layer === "sequences" ? ["==", ["to-string", ["get", "id"]], sequenceFilter]
          : ["any", ["==", ["to-string", ["get", "first_sequence"]], sequenceFilter],
            ["in", sequenceFilter, ["to-string", ["get", "sequences"]]]]);
      }
      map.setFilter(layer, parts.length > 1 ? parts : null);
    }
    // Grille (vue de loin) : comptes de photos par type seulement ; producteur, date ou précision GPS demandés, elle
    // compterait aussi les photos filtrées : masquée (comme les séquences de loin, sans ces propriétés dans leurs tuiles)
    const grid = f.producer || f.since || f.max_gps != null || sequenceFilter ? ["boolean", false]
      : f.kind ? [">", ["to-number", ["get", f.kind === "360" ? "nb_360_pictures" : "nb_flat_pictures"], 0], 0] : null;
    map.setFilter("grille", grid);
  }

  const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

  /**
   * Identifiant de séquence (UUID, lien Panoramax le contenant, ou UUID d'une photo : sa séquence est lue dans sa fiche)
   * et emprise de la séquence ([ouest, sud, est, nord] ou null) ; lève une ErreurClaire (message lisible) si la séquence est introuvable.
   */
  async function resolveSequence(text) {
    const found = String(text || "").match(UUID);
    if (!found) throw new ErreurClaire("Identifiant de séquence invalide : collez un UUID (ou un lien Panoramax qui en contient un).");
    let id = found[0].toLowerCase();
    const get = async (url) => {
      try { return await fetch(url); } catch { throw new ErreurClaire("Instance Panoramax injoignable."); }
    };
    let response = await get(`${apiUrl}/collections/${id}`);
    if (!response.ok) {  // peut-être une photo : sa fiche donne la séquence (collection)
      const search = await get(`${apiUrl}/search?ids=${id}`);
      const collection = search.ok ? (await search.json()).features?.[0]?.collection : null;
      if (!collection) throw new ErreurClaire("Séquence introuvable sur l'instance choisie (Filtre › Instance).");
      id = collection;
      response = await get(`${apiUrl}/collections/${id}`);
    }
    const bbox = response.ok ? (await response.json()).extent?.spatial?.bbox?.[0] : null;
    return { id, bbox: bbox?.length >= 4 ? bbox : null };
  }

  /** Ne montre plus que la séquence `id` (lignes et photos de la carte) ; null : retire le filtre. */
  function setSequence(map, id) {
    sequenceFilter = id || null;
    setFilter(map, lastFilter);
  }

  // Points de repère (PR) des routes, avec le fond « orthophoto avec noms » : BD TOPO, zone affichée, à partir de PR_MINZOOM ; leur
  // étiquette (marqueur HTML, sans police à charger) à partir de PR_LABEL_ZOOM ---------------

  const PR_MINZOOM = 13;
  const PR_LABEL_ZOOM = PR_MINZOOM;  // bornes dès que les points paraissent
  const prLabels = [];
  let prTimer = null, prAsked = 0, prKey = "";
  let milestonesOn = true;  // réglage « Bornes des PR sur la carte » (setMilestones)

  /** Limites administratives chargées à la volée : pour chaque niveau affiché au zoom courant,
   * la zone vue (élargie) est demandée au WFS si aucune zone déjà chargée ne la contient ;
   * entités gardées par jeu de données (petite échelle ou précis) et par identifiant. */
  const adminCache = new Map();  // "jeu:couche" -> { boxes: [[o, s, e, n]], features: Map }
  const ADMIN_BOXES_MAX = 64, ADMIN_FEATURES_MAX = 4000;
  let adminNames = false, adminTimer = null;  // adminNames : fond « orthophoto avec noms » (limites des communes)

  function showAdmin(map) {
    map.on("moveend", () => {
      clearTimeout(adminTimer);
      adminTimer = setTimeout(() => loadAdmin(map), 300);
    });
  }

  function setAdminVisible(map, names) {
    adminNames = names;
    for (const level of ADMIN_LEVELS) {
      for (const id of ["admin-" + level.id, `admin-${level.id}-lisere`])
        map.setLayoutProperty(id, "visibility", adminOn(level) ? "visible" : "none");
    }
    loadAdmin(map);
  }

  function loadAdmin(map) {
    const zoom = map.getZoom();
    const b = map.getBounds();
    const view = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
    for (const level of ADMIN_LEVELS) {
      if (zoom < level.minzoom || !adminOn(level)) continue;
      const dataset = adminDataset(level, zoom);
      adminFetch(`${dataset}:${level.layer}`, view, level.properties || "cleabs,nom_officiel,geometrie", (features) => {
        // jeu de données encore celui du zoom courant
        if (adminDataset(level, map.getZoom()) === dataset) {
          map.getSource("admin-" + level.id)?.setData({ type: "FeatureCollection", features });
        }
      });
    }
  }

  /** Entités de la couche WFS `key` autour de la zone vue `view` : passées à `show` tout de
   * suite (celles déjà connues) puis à l'arrivée de la réponse, si la zone n'était pas chargée. */
  function adminFetch(key, view, properties, show) {
    if (!adminCache.has(key)) adminCache.set(key, { boxes: [], features: new Map() });
    const entry = adminCache.get(key);
    const all = () => show([...entry.features.values()]);
    const inside = (box) => box[0] <= view[0] && box[1] <= view[1] && box[2] >= view[2] && box[3] >= view[3];
    if (!entry.boxes.some(inside)) {
      // Zone vue élargie de moitié de chaque côté : petits déplacements sans nouvelle requête
      const w = view[2] - view[0], h = view[3] - view[1];
      const box = [view[0] - w / 2, view[1] - h / 2, view[2] + w / 2, view[3] + h / 2];
      entry.boxes.push(box);
      if (entry.boxes.length > ADMIN_BOXES_MAX) entry.boxes.shift();
      const params = new URLSearchParams({
        SERVICE: "WFS", VERSION: "2.0.0", REQUEST: "GetFeature", TYPENAMES: key,
        OUTPUTFORMAT: "application/json", SRSNAME: "EPSG:4326", COUNT: "1000", PROPERTYNAME: properties,
        BBOX: `${box[1]},${box[0]},${box[3]},${box[2]},urn:ogc:def:crs:EPSG::4326`,
      });
      fetch(`${GEOPF}/wfs/ows?${params}`)
        .then((response) => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return response.json();
        })
        .then((data) => {
          for (const f of data.features || []) {
            const id = f.properties?.cleabs ?? f.id;
            entry.features.delete(id);
            entry.features.set(id, f);
          }
          while (entry.features.size > ADMIN_FEATURES_MAX) {
            entry.features.delete(entry.features.keys().next().value);
          }
          all();
        })
        .catch((error) => {
          console.warn(`Limites administratives (${key}) :`, error);
          entry.boxes.splice(entry.boxes.indexOf(box), 1);  // à redemander
        });
    }
    all();  // entités déjà connues tout de suite (changement de zoom)
  }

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
  let cadastreOn = false, cadastreFollow = false;

  /** Cadastre affiché ou non sur la carte (réglage « Cadastre »). */
  function setCadastre(map, on) {
    cadastreOn = on;
    // pas whenLoaded (voir setMilestones) : « load » peut être passé alors que le style se dit « pas chargé »
    const apply = () => {
      for (const id of ["cadastre-parcelles", "cadastre", "cadastre-camera-fond", "cadastre-camera", "cadastre-vise-fond",
        "cadastre-vise", "cadastre-batiments", "cadastre-bornes", "cadastre-sections"]) {
        map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
      }
      for (const id of buildingMax.keys()) buildingZoom(map, id);
      if (!cadastreFollow) {
        cadastreFollow = true;
        // WFS du cadastre injoignable : parcelle visée lue sur les tuiles de la carte, recherchée de nouveau à leur arrivée
        map.on("sourcedata", (e) => {
          if (e.sourceId === "cadastre" && e.isSourceLoaded && parcelsNear.features === "carte") { sceneCache = null; aimCadastre(map); }
        });
      }
      aimCadastre(map);
    };
    try { apply(); } catch { map.once("load", apply); }
  }

  // Parcelle visée : la première que coupe la ligne de cap en partant de la caméra (celle où se tient la caméra, cour
  // ou chemin privé, écartée : elle est allumée à part, en jaune), jusqu'à CADASTRE_VISEE m : au-delà, la photo ne
  // montre plus assez la parcelle pour s'en servir (limites du plan à 1,5 m près en Côte-d'Or). Recherchée sur les
  // parcelles lues autour de la caméra (loadParcels), à chaque rotation de la vue (une fois par image au plus).
  const CADASTRE_VISEE = 50;
  // aimListener : averti de la parcelle visée ({ idu, section, numero, at : [lon, lat] du milieu de sa partie vue
  // directement, entre ses limites gauche et droite (parcelMiddle) }, ou null), à chaque changement de parcelle visée
  // ou de caméra : ce point ne bouge pas quand la vue tourne dans la même parcelle
  let aimFrame = 0, aimedKey = "", aimedNow = null, aimListener = null;
  function aimCadastre(map) {
    if (aimFrame) return;
    aimFrame = requestAnimationFrame(() => {
      aimFrame = 0;
      const { aimed, own, scene } = cadastreOn ? aimedParcel(map) : { aimed: null, own: "" };
      const key = `${aimed?.idu}|${own}|${lastView?.[0]?.join(",") || ""}`;
      if (key === aimedKey || !map.getLayer("cadastre-vise")) return;
      aimedKey = key;
      for (const id of ["cadastre-vise-fond", "cadastre-vise"]) map.setFilter(id, ["==", ["get", "idu"], aimed?.idu || ""]);
      for (const id of ["cadastre-camera-fond", "cadastre-camera"]) map.setFilter(id, ["==", ["get", "idu"], own]);
      if (aimed) aimed.at = parcelMiddle(scene, lastView[1], aimed.idu);  // une fois par parcelle et position de caméra
      aimedNow = aimed;
      aimListener?.(aimed);
    });
  }
  /** Parcelle visée (voir aimCadastre), ou null. */
  const aimedParcelNow = () => aimedNow;
  /** Parcelles de la vue (lastView) : { aimed : visée, à moins de CADASTRE_VISEE m ({ idu, section, numero, at }, ou null),
   * own : idu de celle où se tient la caméra, ou "" }. La parcelle de la caméra se lit aussi sans cap (Bird Eye). */
  // Scène des parcelles gardée tant que la caméra ne bouge pas et qu'aucune tuile du cadastre n'arrive (sourcedata) : une
  // rotation de la vue ne refait que la visée (firstParcel), pas la lecture de toutes les parcelles chargées à chaque image
  let sceneCache = null;
  function aimedParcel(map) {
    const [lonlat, heading] = lastView || [];
    if (!lonlat) return { aimed: null, own: "" };
    const key = lonlat.join(",");
    if (parcelsNear.key !== key) loadParcels(map, lonlat, key);
    const features = parcelsNear.features !== "carte" ? parcelsNear.features
      : map.getZoom() >= CADASTRE_MINZOOM ? map.querySourceFeatures("cadastre", { sourceLayer: "parcelle" }) : [];
    if (!features) return { aimed: null, own: "" };  // parcelles en cours de lecture
    if (sceneCache?.key !== key) sceneCache = { key, scene: parcelScene(features, lonlat) };
    const scene = sceneCache.scene, own = [...scene.around][0] || "";
    const hit = heading == null ? null : firstParcel(scene, heading);
    if (!hit) return { aimed: null, own };
    const { idu, t, props } = hit;
    return { own, scene, aimed: { idu, section: String(props.section ?? "").replace(/^0+(?=.)/, ""),
      numero: String(props.numero ?? ""), at: scene.lonlatAt(heading, t) } };
  }
  // Parcelles autour de la caméra, lues au WFS du cadastre (Parcellaire Express : mêmes idu que les tuiles du PCI), une fois
  // par position : étiquette de la parcelle visée quel que soit le zoom de la carte (pas de tuiles du cadastre sous
  // CADASTRE_MINZOOM, ni hors de la vue). features : null pendant la lecture, "carte" si le WFS ne répond pas (tuiles de la carte)
  let parcelsNear = { key: "", features: null };
  async function loadParcels(map, lonlat, key) {
    parcelsNear = { key, features: null };
    const d = (CADASTRE_VISEE + 10) / 111320, dx = d / Math.cos(lonlat[1] * Math.PI / 180), [lon, lat] = lonlat;
    const params = new URLSearchParams({
      SERVICE: "WFS", VERSION: "2.0.0", REQUEST: "GetFeature", TYPENAMES: "CADASTRALPARCELS.PARCELLAIRE_EXPRESS:parcelle",
      OUTPUTFORMAT: "application/json", SRSNAME: "EPSG:4326", COUNT: "1000",
      BBOX: `${lat - d},${lon - dx},${lat + d},${lon + dx},urn:ogc:def:crs:EPSG::4326`,
    });
    let features;
    try {
      const response = await fetch(`${GEOPF}/wfs/ows?${params}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      features = (await response.json()).features || [];
    } catch {
      features = "carte";
    }
    if (parcelsNear.key !== key) return;  // caméra déjà ailleurs
    parcelsNear.features = features;
    sceneCache = null;
    aimCadastre(map);
  }
  /** Côtés des parcelles (features GeoJSON) proches de la caméra (lonlat), en m depuis elle (est, nord), et parcelles où elle se tient
   * (around) ; lonlatAt(cap, t) : point à t m dans ce cap. */
  function parcelScene(features, lonlat) {
    const kx = 111320 * Math.cos(lonlat[1] * Math.PI / 180), ky = 111320;  // m par degré (à 0,3 % près : sans effet ici)
    const around = new Set(), segments = [];
    for (const f of features) {
      const idu = f.properties?.idu, g = f.geometry;
      if (!idu || !g) continue;
      const polygons = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
      for (const rings of polygons) {
        const local = rings.map((ring) => ring.map(([lon, lat]) => [(lon - lonlat[0]) * kx, (lat - lonlat[1]) * ky]));
        const xs = local[0].map((p) => p[0]), ys = local[0].map((p) => p[1]);
        const gap = Math.hypot(Math.max(0, Math.min(...xs), -Math.max(...xs)), Math.max(0, Math.min(...ys), -Math.max(...ys)));
        if (gap > CADASTRE_VISEE) continue;  // tout entière au-delà de la portée
        let inside = false;
        for (const ring of local) {
          for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            const [ax, ay] = ring[j], [bx, by] = ring[i];
            if ((ay > 0) !== (by > 0) && 0 < ax + (bx - ax) * (0 - ay) / (by - ay)) inside = !inside;  // caméra dedans ?
            segments.push({ idu, props: f.properties, ax, ay, ex: bx - ax, ey: by - ay });
          }
        }
        if (inside) around.add(idu);
      }
    }
    const lonlatAt = (heading, t) => [lonlat[0] + t * Math.sin(heading * Math.PI / 180) / kx,
      lonlat[1] + t * Math.cos(heading * Math.PI / 180) / ky];
    return { around, segments, lonlatAt, kx, ky };
  }
  /** Première parcelle que coupe la visée au cap heading, à CADASTRE_VISEE m au plus, hors celles de la caméra :
   * { idu, t (m), props }, ou null. */
  function firstParcel(scene, heading) {
    const dx = Math.sin(heading * Math.PI / 180), dy = Math.cos(heading * Math.PI / 180);
    let best = null;
    for (const { idu, props, ax, ay, ex, ey } of scene.segments) {
      // croisement du rayon (t dx, t dy), t ≥ 0, avec le côté a + u e, 0 ≤ u ≤ 1
      const den = dx * ey - dy * ex;
      if (!den || scene.around.has(idu)) continue;
      const t = (ax * ey - ay * ex) / den, u = (ax * dy - ay * dx) / den;
      if (t >= 0 && t <= CADASTRE_VISEE && u >= 0 && u <= 1 && t < (best?.t ?? Infinity)) best = { idu, t, props };
    }
    return best;
  }
  /** Milieu de la partie de la parcelle idu vue directement de la caméra, vue au cap heading : [lon, lat] du milieu du
   * segment qui joint ses deux limites latérales, là où la visée cesse de la rencontrer en première (parcelle voisine,
   * domaine public, ou rien à portée), cherchées à 0,01° près ; chaque limite prise sur le bord de la parcelle. */
  function parcelMiddle(scene, heading, idu) {
    const sees = (cap) => firstParcel(scene, cap)?.idu === idu;
    const [a, b] = [-1, 1].map((side) => {
      let good = heading, bad = null;
      for (let turn = 1; turn <= 180; turn++) {
        if (!sees(heading + side * turn)) { bad = heading + side * turn; break; }
        good = heading + side * turn;
      }
      while (bad != null && Math.abs(bad - good) > 0.01) {  // limite entre le dernier cap qui la voit et le premier qui ne la voit plus
        const mid = (good + bad) / 2;
        if (sees(mid)) good = mid; else bad = mid;
      }
      const t = firstParcel(scene, good).t;
      return [t * Math.sin(good * Math.PI / 180), t * Math.cos(good * Math.PI / 180)];
    });
    const [x, y] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    return scene.lonlatAt(Math.atan2(x, y) * 180 / Math.PI, Math.hypot(x, y));
  }

  function showMilestones(map) {
    map.on("moveend", () => {
      clearTimeout(prTimer);
      prTimer = setTimeout(() => loadMilestones(map), 300);
    });
    whenLoaded(map, () => loadMilestones(map));
  }

  /** Points de repère et bornes affichés ou non, sur tous les fonds. */
  function setMilestones(map, on) {
    milestonesOn = on;
    loadMilestones(map);  // pas whenLoaded : style « pas chargé » pendant le chargement des tuiles, « load » déjà passé
  }

  async function loadMilestones(map) {
    const zoom = map.getZoom();
    const b = map.getBounds();
    // Zone chargée arrondie (et un peu élargie) : petits déplacements sans nouvelle requête
    const r = (v, up) => (up ? Math.ceil(v * 200) : Math.floor(v * 200)) / 200;
    const box = [r(b.getWest(), false), r(b.getSouth(), false), r(b.getEast(), true), r(b.getNorth(), true)];
    // Tous les fonds, selon le réglage : décoché, ni points ni bornes (pas de requête non plus)
    const key = milestonesOn && zoom >= PR_MINZOOM ? box.join(",") + (zoom >= PR_LABEL_ZOOM ? "+" : "") : "";
    if (key === prKey) return;
    prKey = key;
    const ticket = ++prAsked;
    let features = [], sections = new Map();
    if (key) {
      const wfs = (layer, extra = {}) => new URLSearchParams({
        SERVICE: "WFS", VERSION: "2.0.0", REQUEST: "GetFeature", TYPENAMES: `BDTOPO_V3:${layer}`,
        OUTPUTFORMAT: "application/json", SRSNAME: "EPSG:4326", COUNT: "1000",
        BBOX: `${box[1]},${box[0]},${box[3]},${box[2]},urn:ogc:def:crs:EPSG::4326`, ...extra,
      });
      // Sections de PR (tracé de la route, sens des PR croissants) : bornes posées à côté de la voie
      const sectionsAsked = zoom < PR_LABEL_ZOOM ? Promise.resolve([])
        : fetch(`${GEOPF}/wfs/ows?${wfs("section_de_points_de_repere", { PROPERTYNAME: "identifiant_de_section,geometrie" })}`)
          .then((response) => (response.ok ? response.json() : { features: [] }))
          .then((data) => data.features || [])
          .catch(() => []);  // sans elles, bornes au-dessus du point
      try {
        const response = await fetch(`${GEOPF}/wfs/ows?${wfs("point_de_repere")}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        features = ((await response.json()).features || [])
          .filter((f) => /^\d+$/.test(String(f.properties?.numero)));  // ni début ni fin de section
        for (const section of await sectionsAsked) sections.set(section.properties.identifiant_de_section, section.geometry);
      } catch (error) {
        console.warn("Points de repère :", error);
        prKey = null;  // à redemander (et pas "" : celle d'un zoom trop faible, qui n'effacerait rien)
        return;
      }
    }
    if (ticket !== prAsked) return;  // zone déjà quittée
    const seen = new Set();  // un seul PR par section, route et numéro (côtés droit et gauche) : deux sections d'une même route
    features = features.filter((f) => {  // (D905 côté Côte-d'Or et côté Yonne) gardent chacune leur borne
      const id = `${f.properties.identifiant_de_section} ${f.properties.route} ${f.properties.numero}`;
      return !seen.has(id) && seen.add(id);
    });
    map.getSource("pr")?.setData({ type: "FeatureCollection", features });
    for (const marker of prLabels.splice(0)) marker.remove();
    if (zoom < PR_LABEL_ZOOM) return;
    for (const f of features) {
      // Borne de PR (comme la borne E53 de l'IISR) : tête en demi-cercle à la couleur du réseau,
      // corps blanc portant le numéro du PR
      const element = document.createElement("div");
      element.className = "borne-pr";
      element.dataset.reseau = String(f.properties.route).charAt(0);
      const head = document.createElement("span");
      head.className = "tete";  // sans texte : la couleur dit le réseau
      const body = document.createElement("span");
      body.className = "corps";
      body.textContent = f.properties.numero;
      element.append(head, body);
      // Sens de la route au PR (vers les PR croissants) et côté de la borne : celui du PR,
      // à droite pour une route à une seule chaussée (côté « U ») ; centrée à côté de la voie
      // (placeBornes), ou au-dessus du point sans sens connu
      const direction = sectionDirection(sections.get(f.properties.identifiant_de_section), f.geometry.coordinates);
      const marker = new maplibregl.Marker(direction ? { element, anchor: "center" } : { element, anchor: "bottom", offset: [0, -4] })
        .setLngLat(f.geometry.coordinates).addTo(map);
      if (direction) marker.borne = { direction, left: f.properties.cote === "G" };
      marker.section = f.properties.identifiant_de_section;
      prLabels.push(marker);
    }
    markActiveBornes();
    placeBornes(map);
    if (!bornesFollow) {
      bornesFollow = true;
      map.on("zoom", () => placeBornes(map));
      map.on("rotate", () => placeBornes(map));
    }
  }

  let bornesFollow = false;

  // Section de PR de la route de la photo (Lieu.describe, parts.section) : ses bornes restent en couleur et passent
  // au-dessus des autres, désaturées ; sans section (pas de photo, hors route, pas de PR) aucune n'est désaturée.
  // La carte détachée est la même carte déplacée : même état.
  let activeSection = "";

  /** Section de PR active ("" : aucune), appliquée aux bornes affichées et à celles chargées ensuite. */
  function setActiveSection(section) {
    activeSection = section || "";
    markActiveBornes();
  }

  function markActiveBornes() {
    for (const marker of prLabels) {
      const element = marker.getElement();
      element.classList.toggle("hors-route", !!activeSection && marker.section !== activeSection);
      element.classList.toggle("route-active", !!activeSection && marker.section === activeSection);
    }
  }
  const BORNE_ROAD_HALF_WIDTH = 6;  // m : demi-largeur de voie supposée, la borne est posée au-delà
  const BORNE_GAP = 18;  // px : du bord de la voie au centre de la borne

  /** Direction (en degrés de longitude et de latitude) du tronçon de `geometry` le plus proche
   * de `point`, dans le sens de saisie (PR croissants) ; null sans géométrie. */
  function sectionDirection(geometry, [lon, lat]) {
    if (!geometry) return null;
    const lines = geometry.type === "MultiLineString" ? geometry.coordinates : [geometry.coordinates];
    const k = Math.cos((lat * Math.PI) / 180);
    let best = null, bestDist = Infinity;
    for (const line of lines) {
      for (let i = 1; i < line.length; i++) {
        const [ax, ay] = line[i - 1], [bx, by] = line[i];
        const dx = (bx - ax) * k, dy = by - ay, len2 = dx * dx + dy * dy;
        if (!len2) continue;
        const t = Math.max(0, Math.min(1, (((lon - ax) * k) * dx + (lat - ay) * dy) / len2));
        const ex = (ax + t * (bx - ax) - lon) * k, ey = ay + t * (by - ay) - lat;
        const dist = ex * ex + ey * ey;
        if (dist < bestDist) {
          bestDist = dist;
          best = [bx - ax, by - ay];
        }
      }
    }
    return best;
  }

  /** Décale chaque borne perpendiculairement à la route, hors de la voie, selon le zoom et
   * l'orientation de la carte. */
  function placeBornes(map) {
    for (const marker of prLabels) {
      if (!marker.borne) continue;
      const at = marker.getLngLat();
      const p = map.project(at);
      const q = map.project([at.lng + marker.borne.direction[0], at.lat + marker.borne.direction[1]]);
      const len = Math.hypot(q.x - p.x, q.y - p.y) || 1;
      const ux = (q.x - p.x) / len, uy = (q.y - p.y) / len;  // sens de la route à l'écran (y vers le bas)
      const [nx, ny] = marker.borne.left ? [uy, -ux] : [-uy, ux];  // côté gauche ou droit
      const distance = BORNE_ROAD_HALF_WIDTH / metresPerPixel(map, at.lat) + BORNE_GAP;
      marker.setOffset([nx * distance, ny * distance]);
    }
  }

  // Mesures --------------------------------------------------------------------------------

  // Étiquettes : marqueurs HTML (pas de police de caractères à charger)
  const labels = [];
  let shownMeasures = null;  // dernières mesures dessinées : suivent une poignée glissée

  /** Couche importée (GeoJSON en WGS 84, properties._couleur et _etiquette_carte), ou null : retirée.
   * Étiquettes à partir du zoom OVERLAY_LABEL_ZOOM, sur les objets de la vue (OVERLAY_LABEL_MAX au plus). */
  const OVERLAY_LABEL_ZOOM = 16, OVERLAY_LABEL_MAX = 200;
  let overlay = null, overlayLabels = [], overlayBound = false;
  function showOverlay(map, geojson) {
    overlay = geojson;
    const set = () => map.getSource("couche")?.setData(geojson || EMPTY);
    set();
    if (!loadedMaps.has(map)) map.once("load", set);
    if (!overlayBound) {
      overlayBound = true;
      map.on("moveend", () => overlayLabelsFor(map));
    }
    overlayLabelsFor(map);
  }
  function overlayLabelsFor(map) {
    for (const marker of overlayLabels.splice(0)) marker.remove();
    if (!overlay || map.getZoom() < OVERLAY_LABEL_ZOOM) return;
    const bounds = map.getBounds();
    // Comme dans la visionneuse : de la plus proche de la photo affichée (sinon du centre de la carte)
    // à la plus lointaine
    const from = lastView?.[0] || map.getCenter().toArray();
    const found = [];
    for (const f of overlay.features) {
      const text = f.properties._etiquette_carte;
      if (!text) continue;
      const positions = (c) => (typeof c[0] === "number" ? [c.slice(0, 2)] : c.flatMap(positions));  // x, y (z ignoré)
      const pts = positions(f.geometry.coordinates);
      const at = pts[Math.floor(pts.length / 2)];
      if (!at || !bounds.contains(at)) continue;
      found.push({ f, at, d: Math.min(...pts.map((p) => metresBetween(p, from))) });
    }
    found.sort((a, b) => a.d - b.d);
    // Axes des voies BD TOPO chargées, en pixels : les étiquettes s'en écartent (awayFromRoad)
    const axes = [];
    for (const road of map.getSource("voies") ? map.querySourceFeatures("voies", { sourceLayer: "troncon_de_route" }) : []) {
      const g = road.geometry;
      for (const line of g.type === "LineString" ? [g.coordinates] : g.type === "MultiLineString" ? g.coordinates : []) {
        const px = line.map((c) => map.project(c));
        for (let i = 1; i < px.length; i++) axes.push([px[i - 1], px[i]]);
      }
    }
    for (const { f, at } of found.slice(0, OVERLAY_LABEL_MAX)) {
      const element = document.createElement("div");  // ancre : MapLibre place l'élément, l'étiquette s'y décale
      const label = Object.assign(document.createElement("div"),
        { className: "etiquette couche", textContent: f.properties._etiquette_carte });
      label.style.color = Couche.clair(f.properties._couleur);
      element.append(label);
      overlayLabels.push(new maplibregl.Marker({ element, ...awayFromRoad(map.project(at), axes) }).setLngLat(at).addTo(map));
    }
    requestAnimationFrame(() => declutterOverlayLabels(map));
  }

  /**
   * Place d'une étiquette de la couche au point p (pixels) : du côté opposé à l'axe de voie le plus
   * proche (segments en pixels, à ROAD_REACH px au plus), écartée de ROAD_GAP px perpendiculairement à
   * lui ; sans voie proche (ou hors du zoom des voies), au-dessus de la pastille. Options d'un Marker.
   */
  const ROAD_REACH = 60, ROAD_GAP = 12;
  function awayFromRoad(p, axes) {
    let best = null;
    for (const [a, b] of axes) {
      const dx = b.x - a.x, dy = b.y - a.y, len2 = dx * dx + dy * dy;
      const t = len2 ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2)) : 0;
      const qx = a.x + t * dx, qy = a.y + t * dy, d = Math.hypot(p.x - qx, p.y - qy);
      if (d < ROAD_REACH && (!best || d < best.d)) best = { d, dx, dy, nx: p.x - qx, ny: p.y - qy };
    }
    if (!best) return { offset: [0, -20] };
    // Sur l'axe même : côté gauche de la voie, au hasard du sens du tronçon
    let [nx, ny] = best.d > 0.5 ? [best.nx / best.d, best.ny / best.d] : [best.dy, -best.dx].map((v) => v / Math.hypot(best.dx, best.dy));
    if (!Number.isFinite(nx)) [nx, ny] = [0, -1];
    // Ancre du côté du point : l'étiquette s'étend loin de la voie
    const v = Math.abs(ny) > 0.38 ? (ny > 0 ? "top" : "bottom") : "", h = Math.abs(nx) > 0.38 ? (nx > 0 ? "left" : "right") : "";
    return { anchor: [v, h].filter(Boolean).join("-"), offset: [nx * ROAD_GAP, ny * ROAD_GAP] };
  }

  /** Étiquettes de la couche sur la carte, dans l'ordre de proximité : chacune remontée au-dessus des
   * étiquettes déjà placées (mesures comprises), masquée s'il faudrait la remonter de plus de
   * OVERLAY_MAX_LIFT fois sa hauteur (comme dans la visionneuse, voir mesure.js declutterLabels). */
  function declutterOverlayLabels(map) {
    const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom + 2 && a.bottom + 2 > b.top;
    // Écritures groupées avant les lectures pour éviter les recalculs de mise en page en boucle
    for (const marker of overlayLabels) {
      const label = marker.getElement().firstChild;
      label.style.transform = "";
      label.style.visibility = "";
    }
    const placed = labels.map((m) => m.getElement().getBoundingClientRect()).filter((r) => r.width);
    const rects = overlayLabels.map((m) => {
      const label = m.getElement().firstChild;
      return { label, rect: label.getBoundingClientRect() };
    });
    for (const { label, rect } of rects) {
      const limit = OVERLAY_MAX_LIFT * rect.height;
      let shift = 0, r = rect;
      for (let other = placed.find((p) => hit(r, p)); other && -shift <= limit; other = placed.find((p) => hit(r, p))) {
        shift -= r.bottom + 2 - other.top;
        r = { left: rect.left, right: rect.right, top: rect.top + shift, bottom: rect.bottom + shift };
      }
      if (-shift > limit) {
        label.style.visibility = "hidden";
        continue;
      }
      label.style.transform = `translateY(${shift}px)`;
      placed.push(r);
    }
  }
  const OVERLAY_MAX_LIFT = 1.5;


  /** Résultats de la session précédente (export GeoJSON gardé), ou null : retirés. */
  function showPrevious(map, geojson) {
    const set = () => map.getSource("precedents")?.setData(geojson || EMPTY);
    set();
    if (!loadedMaps.has(map)) map.once("load", set);  // avant le chargement, la source peut être refaite vide
  }

  /** Droite de la largeur dans la visionneuse (src/nez.js) : geojson (LineString et deux Point), ou null pour la retirer. */
  function showNez(map, geojson) {
    const set = () => map.getSource("nez")?.setData(geojson || EMPTY);
    set();
    if (geojson && !loadedMaps.has(map)) map.once("load", set);
  }

  /** Travers du profil de la photo (Profil.mapTrace) tant que la fenêtre du profil est ouverte : geojson, ou null pour l'effacer. */
  function showTravers(map, geojson) {
    const set = () => map.getSource("travers")?.setData(geojson || EMPTY);
    set();
    if (geojson && !loadedMaps.has(map)) map.once("load", set);
  }

  // Curseurs des bords recalés à la main (profil en travers, toujours présents fenêtre ouverte) : un petit trait perpendiculaire à la droite de coupe
  // par bord, glissé le long d'elle seulement (projection du pointeur sur la droite, sans aimant) ; zone de prise invisible plus
  // large que le trait (voir .bord-curseur dans style.css)
  // Curseurs des accotements (verts, plus fins) : même mécanisme, leur propre liste
  const bordCurseurs = [], accotementCurseurs = [];

  /** Curseurs des bords du travers du profil sur la carte, ou aucun si spec est null. spec : { repere : [origine, point à 1 m à
   * droite] ([lon, lat]), x : { côté : position (m, < 0 à gauche) }, couleur, limite(côté, x) : position permise la plus proche,
   * texte(côté, x) : repère affiché pendant le glissement, deplace(côté, x) : au lâcher ou 300 ms après la dernière molette }. */
  function showBords(map, spec) {
    curseursTravers(map, spec, bordCurseurs, "bord", "Bord");
  }

  /** Curseurs des accotements du travers (mêmes réglages que showBords, même spec ; trait vert plus fin, classe « accotement-curseur »). */
  function showAccotements(map, spec) {
    curseursTravers(map, spec, accotementCurseurs, "accotement-curseur", "Accotement");
  }

  /** Curseurs glissés le long de la droite de coupe : liste (celle des curseurs posés, vidée d'abord), classe CSS ajoutée à
   * « bord-curseur », nom pour l'accessibilité et l'infobulle. */
  function curseursTravers(map, spec, list, extraClass, nom) {
    for (const marker of list.splice(0)) marker.remove();
    if (!spec) return;
    const [o, p] = spec.repere, k = 111320, c = Math.cos(o[1] * Math.PI / 180);
    const [ux, uy] = [(p[0] - o[0]) * c * k, (p[1] - o[1]) * k], norm2 = ux * ux + uy * uy;
    const at = (x) => [o[0] + x * (p[0] - o[0]), o[1] + x * (p[1] - o[1])];  // lon, lat à x m à droite de l'origine
    const along = (lngLat) => (((lngLat.lng - o[0]) * c * k) * ux + ((lngLat.lat - o[1]) * k) * uy) / norm2;  // x du pointeur projeté sur la droite
    const bearing = Math.atan2(ux, uy) * 180 / Math.PI;  // cap de la droite de coupe (degrés, depuis le nord, vers l'est)
    for (const side of Object.keys(spec.x)) {
      const element = document.createElement("div");
      element.className = `bord-curseur ${extraClass}`;
      element.style.setProperty("--curseur", spec.couleur);
      element.dataset.cote = side;
      element.setAttribute("role", "slider");
      element.setAttribute("aria-label", `${nom} ${side}`);
      element.title = `Glisser ${nom === "Bord" ? "le bord" : "l'accotement"} ${side} le long de la droite de coupe`;
      const marker = new maplibregl.Marker({ element, rotation: bearing + 90, rotationAlignment: "map", pitchAlignment: "map" })
        .setLngLat(at(spec.x[side])).addTo(map);
      let drag = null, readout = null;
      const point = (event) => {
        const box = map.getCanvasContainer().getBoundingClientRect();
        return map.unproject([event.clientX - box.left, event.clientY - box.top]);
      };
      for (const type of ["mousedown", "touchstart", "dblclick", "click"]) element.addEventListener(type, (event) => event.stopPropagation());
      element.addEventListener("pointerdown", (event) => {
        if (event.button) return;
        event.preventDefault();
        event.stopPropagation();
        try { element.setPointerCapture(event.pointerId); } catch { /* pointeur synthétique (essais) : sans capture */ }
        drag = { grab: along(point(event)) - spec.x[side], x: spec.x[side], moved: false };  // écart de prise : le trait ne saute pas
        element.classList.add("saisi");
        readout = new maplibregl.Marker({ element: Object.assign(document.createElement("div"), { className: "bord-repere" }), offset: [0, -30] })
          .setLngLat(at(drag.x)).addTo(map);
        readout.getElement().textContent = spec.texte(side, drag.x);
      });
      element.addEventListener("pointermove", (event) => {
        if (!drag) return;
        drag.x = spec.limite(side, along(point(event)) - drag.grab);
        drag.moved = true;
        marker.setLngLat(at(drag.x));
        readout.setLngLat(at(drag.x)).getElement().textContent = spec.texte(side, drag.x);
      });
      const release = () => {
        if (!drag) return;
        const done = drag;
        drag = null;
        element.classList.remove("saisi");
        readout?.remove();
        readout = null;
        if (done.moved) spec.deplace(side, done.x);
      };
      element.addEventListener("pointerup", release);
      element.addEventListener("pointercancel", release);
      // Molette au survol du curseur (et seulement là : ailleurs, la carte zoome) : réglage fin le long de la droite, sens fixe
      // (vers le bas : à droite du profil, vers le haut : à gauche, quelle que soit l'orientation de la carte), 1 cm par cran,
      // 10 cm avec Maj. Un cran de souris (100 px, ou 3 lignes) = un pas ; le pavé tactile s'accumule (un pas par 100 px).
      // mêmes limites qu'au glissement ; le repère en mètres reste affiché ; un seul recalcul (deplace) 300 ms après le dernier cran
      let wheel = null, accumulated = 0;
      element.addEventListener("wheel", (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (drag) return;
        const raw = event.deltaY || event.deltaX;  // Maj : certains navigateurs passent le défilement en horizontal
        accumulated += event.deltaMode === 1 ? raw * 100 / 3 : event.deltaMode === 2 ? raw * 100 : raw;
        const notches = Math.trunc(accumulated / 100);
        accumulated -= notches * 100;
        if (!wheel) wheel = { x: spec.x[side], readout: null, timer: null };
        if (notches) wheel.x = spec.limite(side, wheel.x + notches * (event.shiftKey ? 0.1 : 0.01));
        if (!wheel.readout) {
          wheel.readout = new maplibregl.Marker({ element: Object.assign(document.createElement("div"), { className: "bord-repere" }), offset: [0, -30] })
            .setLngLat(at(wheel.x)).addTo(map);
        }
        marker.setLngLat(at(wheel.x));
        wheel.readout.setLngLat(at(wheel.x)).getElement().textContent = spec.texte(side, wheel.x);
        clearTimeout(wheel.timer);
        wheel.timer = setTimeout(() => {
          const done = wheel;
          wheel = null;
          accumulated = 0;
          done.readout.remove();
          if (done.x !== spec.x[side] && element.isConnected) spec.deplace(side, done.x);
        }, 300);
      }, { passive: false });
      list.push(marker);
    }
  }

  let measuresMap = null, measuresKey = "";

  function showMeasures(map, geojson) {
    const raw = typeof geojson === "string" ? geojson : null;
    const key = raw ?? JSON.stringify(geojson);
    const source = map.getSource("mesures");
    if (map === measuresMap && key === measuresKey && source) return;
    measuresMap = source ? map : null;
    measuresKey = source ? key : "";
    const data = raw ? JSON.parse(raw) : geojson;
    shownMeasures = data;
    source?.setData(data);
    for (const marker of labels.splice(0)) marker.remove();
    sublabels.length = 0;
    stacked.length = 0;
    labelMap = map;
    for (const feature of data.features) {
      const { label, sublabel, kind: featureKind } = feature.properties;
      const coords = feature.geometry.type === "Point" ? feature.geometry.coordinates
        : middle(feature.geometry.coordinates);
      if (label) {
        const element = document.createElement("div");
        // Triangulation : fond d'une autre couleur, pour les points gardés
        element.className = "etiquette" + ({ triangule: " tri-point" }[featureKind] || "");
        element.textContent = label;
        const marker = new maplibregl.Marker({ element, offset: labelOffset(element) }).setLngLat(coords).addTo(map);
        labels.push(marker);
        stacked.push(marker);
        if (feature.geometry.type === "LineString") {  // largeur : à côté du trait (voir besideLine)
          const line = feature.geometry.coordinates;
          lineEnds.set(marker, [line[0], line[line.length - 1]]);
        }
      }
      if (sublabel) {  // sous le trait, couchée le long de celui-ci (voir placeSublabels)
        const element = document.createElement("div");
        element.className = "ancre";
        element.innerHTML = '<div class="etiquette sous"></div>';
        element.firstChild.textContent = sublabel;
        const marker = new maplibregl.Marker({ element }).setLngLat(coords).addTo(map);
        const line = feature.geometry.coordinates;
        labels.push(marker);
        sublabels.push({ marker, text: element.firstChild, a: line[0], b: line[line.length - 1] });
      }
    }
    if (!sublabelsBound) {
      sublabelsBound = true;
      map.on("move", () => placeSublabels(map));
      map.on("moveend", () => declutter());
    }
    placeSublabels(map);
    declutter();
  }

  // Étiquettes des mesures sans chevauchement : une étiquette qui en recouvre une autre déjà
  // placée est écartée encore, autant de fois que nécessaire (recalculé après chaque
  // déplacement ou zoom de la carte). Mesures au-dessus de leur point, points triangulés
  // dessous : le pied d'une hauteur est souvent sur son point de référence.
  const LABEL_OFFSET = 26;  // écart au point : dégage la croix de mesure (18 px)
  const LINE_GAP = 5;  // px entre le trait et le bord de l'étiquette posée à côté de lui
  const CROSS_RADIUS = 10;  // px : demi-taille de la croix d'un point de mesure, et marge
  const stacked = [];
  const lineEnds = new WeakMap();  // étiquette d'un trait -> ses deux bouts [lon, lat]
  let labelMap = null;

  /** Placement d'une étiquette : direction (vecteur unitaire à l'écran) et écart au point. Étiquette
   * d'un trait (largeur, distance) : horizontale, à côté de son milieu, dans la direction
   * perpendiculaire au trait (côté haut), juste assez loin pour ne toucher ni le trait ni ses
   * bouts ; posée au-dessus du milieu, elle cachait le bout d'un trait court ou oblique. */
  function besideLine(marker) {
    const element = marker.getElement();
    const ends = lineEnds.get(marker);
    if (!ends || !labelMap) return { dir: [0, labelSide(element)], gap: LABEL_OFFSET };
    const pa = labelMap.project(ends[0]), pb = labelMap.project(ends[1]);
    const length = Math.hypot(pb.x - pa.x, pb.y - pa.y);
    if (length < 1) return { dir: [0, -1], gap: LABEL_OFFSET };
    let nx = -(pb.y - pa.y) / length, ny = (pb.x - pa.x) / length;
    if (ny > 0 || (ny === 0 && nx < 0)) [nx, ny] = [-nx, -ny];  // vers le haut (ou la droite)
    const w = element.offsetWidth / 2, h = element.offsetHeight / 2;
    let gap = w * Math.abs(nx) + h * Math.abs(ny) + LINE_GAP;
    // Trait court : écartée encore tant qu'elle touche la croix d'un bout
    const mx = (pa.x + pb.x) / 2, my = (pa.y + pb.y) / 2;
    const touches = (p) => Math.abs(p.x - mx - nx * gap) < w + CROSS_RADIUS && Math.abs(p.y - my - ny * gap) < h + CROSS_RADIUS;
    while (gap < 80 && (touches(pa) || touches(pb))) gap += 2;
    return { dir: [nx, ny], gap };
  }

  /** Sens de l'étiquette : -1 au-dessus (mesures), 1 dessous (points triangulés). */
  const labelSide = (element) => (element.classList.contains("tri-point") ? 1 : -1);
  const labelOffset = (element) => [0, labelSide(element) * LABEL_OFFSET];

  function declutter() {
    const items = stacked.map((marker) => ({ marker, element: marker.getElement(), ...besideLine(marker) }));
    for (const item of items) item.marker.setOffset([item.dir[0] * item.gap, item.dir[1] * item.gap]);
    for (const item of items) item.rect = item.element.getBoundingClientRect();
    const placed = [];
    for (const { marker, dir, gap, rect: base } of items) {
      let rect = base, d = gap, k = 0;
      for (let step = 1; step <= 10 && placed.some((p) => overlaps(p, rect)); step++) {
        k = step;
        d = gap + step * (base.height + 2);
        const dx = dir[0] * (d - gap), dy = dir[1] * (d - gap);
        rect = { left: base.left + dx, right: base.right + dx, top: base.top + dy, bottom: base.bottom + dy, height: base.height };
      }
      if (k > 0) marker.setOffset([dir[0] * d, dir[1] * d]);
      placed.push(rect);
    }
  }

  function overlaps(a, b) {
    return a.left < b.right + 2 && b.left < a.right + 2 && a.top < b.bottom + 2 && b.top < a.bottom + 2;
  }

  // Étiquettes sous un trait : suivent son angle à l'écran, lisibles de gauche à droite, et
  // n'apparaissent que si le trait fait au moins deux fois leur largeur (sinon elles cachent tout)
  const sublabels = [];
  let sublabelsBound = false;

  function placeSublabels(map) {
    const items = sublabels.map(({ marker, text, a, b }) => {
      const pa = map.project(a), pb = map.project(b);
      let angle = Math.atan2(pb.y - pa.y, pb.x - pa.x) * 180 / Math.PI;
      if (angle > 90) angle -= 180;
      if (angle < -90) angle += 180;
      return { marker, text, angle, length: Math.hypot(pb.x - pa.x, pb.y - pa.y), width: text.offsetWidth };
    });
    for (const { marker, text, angle, length, width } of items) {
      marker.setRotation(angle);
      text.style.visibility = length >= 2 * width ? "visible" : "hidden";
    }
  }

  /** Image de la carte telle qu'affichée (vue Bird Eye, traits des mesures, tracé en cours), avec par-dessus ce que la carte
   * pose en HTML : étiquettes des mesures et longueur en cours (à leur place, couleur, police et inclinaison), échelle et
   * attribution des sources. Promesse d'un PNG (Blob). `nue` : sans l'échelle ni le cadre de l'attribution (contrôles de la carte), pour le bouton
   * de capture, mais avec la mention des sources en petit, discrète, en bas à droite ; les étiquettes des mesures, posées en HTML par-dessus le canevas, y sont reportées. */
  async function capture(map, { nue = false } = {}) {
    const canvas = map.getCanvas(), container = map.getContainer(), box = container.getBoundingClientRect();
    // tampon WebGL lu pendant un rendu (sinon vide)
    const out = await new Promise((resolve) => {
      map.once("render", () => {
        const copy = Object.assign(document.createElement("canvas"), { width: canvas.width, height: canvas.height });
        copy.getContext("2d").drawImage(canvas, 0, 0);
        resolve(copy);
      });
      map.triggerRepaint();
    });
    const g = out.getContext("2d"), k = canvas.width / container.clientWidth;
    const angleOf = (el) => {  // inclinaison cumulée (setRotation des marqueurs, transform CSS)
      let angle = 0;
      for (let e = el; e && e !== container; e = e.parentElement) {
        const t = getComputedStyle(e).transform;
        if (t && t !== "none") { const m = new DOMMatrix(t); angle += Math.atan2(m.b, m.a); }
      }
      return angle;
    };
    const draw = (el, text = el.textContent) => {
      const st = getComputedStyle(el), r = el.getBoundingClientRect();
      if (!text || st.display === "none" || st.visibility === "hidden" || !r.width) return;
      if (r.right < box.left || r.left > box.right || r.bottom < box.top || r.top > box.bottom) return;
      const w = el.offsetWidth * k, h = el.offsetHeight * k;
      g.save();
      g.translate(((r.left + r.right) / 2 - box.left) * k, ((r.top + r.bottom) / 2 - box.top) * k);
      g.rotate(angleOf(el));
      g.fillStyle = st.backgroundColor;
      g.beginPath();
      g.roundRect(-w / 2, -h / 2, w, h, (parseFloat(st.borderTopLeftRadius) || 0) * k);
      g.fill();
      g.fillStyle = st.color;
      g.font = `${st.fontStyle} ${st.fontWeight} ${parseFloat(st.fontSize) * k}px ${st.fontFamily}`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillText(text, 0, 0);
      g.restore();
    };
    // Curseur de vue (croix, cône, ligne de cap) : marqueur SVG posé sur la carte, redessiné ici à sa position projetée
    if (viewMarker?._map && lastView) {
      const [lonlat, heading, fov] = lastView, at = map.project(lonlat), reach = Math.hypot(canvas.clientWidth, canvas.clientHeight);
      g.save();
      g.translate(at.x * k, at.y * k);
      g.scale(k, k);
      g.rotate(((heading ?? 0) + map.getBearing()) * Math.PI / 180);
      if (heading != null) {
        const half = Math.min(fov || 90, 170) / 2 * Math.PI / 180, r = 70;
        g.beginPath();
        g.moveTo(0, 0);
        g.lineTo(-r * Math.sin(half), -r * Math.cos(half));
        g.arc(0, 0, r, -Math.PI / 2 - half, -Math.PI / 2 + half);
        g.closePath();
        g.globalAlpha = 0.25; g.fillStyle = CURSEUR; g.fill();
        g.globalAlpha = 1; g.strokeStyle = CURSEUR; g.lineWidth = 1.5; g.stroke();
        g.globalAlpha = 0.6; g.lineWidth = 2;
        g.beginPath(); g.moveTo(0, 0); g.lineTo(0, -reach); g.stroke();
        g.globalAlpha = 1;
      }
      g.lineCap = "round";
      for (const [color, width] of [["#ffffff", 6], [CURSEUR, 3]]) {
        g.strokeStyle = color; g.lineWidth = width;
        g.beginPath(); g.moveTo(-8, 0); g.lineTo(8, 0); g.moveTo(0, -8); g.lineTo(0, 8); g.stroke();
      }
      g.restore();
    }
    container.querySelectorAll(".maplibregl-marker .etiquette, .maplibregl-marker.etiquette, .dessus-etiquette").forEach((el) => draw(el));
    // échelle : trait encadré et sa longueur, comme MapLibre
    const scale = nue ? null : container.querySelector(".maplibregl-ctrl-scale");
    if (scale) {
      const r = scale.getBoundingClientRect(), x = (r.left - box.left) * k, y = (r.top - box.top) * k, w = r.width * k, h = r.height * k;
      g.fillStyle = "rgba(255, 255, 255, 0.75)";
      g.fillRect(x, y, w, h);
      g.strokeStyle = "#333";
      g.lineWidth = 2 * k;
      g.beginPath();
      g.moveTo(x, y); g.lineTo(x, y + h); g.lineTo(x + w, y + h); g.lineTo(x + w, y);
      g.stroke();
      g.fillStyle = "#333";
      g.font = `${10 * k}px sans-serif`;
      g.textAlign = "left";
      g.textBaseline = "middle";
      g.fillText(scale.textContent, x + 4 * k, y + h / 2);
    }
    // sources (licences) : en bas à droite
    const credit = (container.querySelector(".maplibregl-ctrl-attrib-inner")?.textContent || "").replace(/\s+/g, " ").trim();
    if (credit && nue) {  // image nue : mention discrète (blanc translucide, contour sombre), sans cadre ni fond
      const dpr = (container.ownerDocument?.defaultView || window).devicePixelRatio || 1;
      g.save();
      g.font = `${10 * dpr}px sans-serif`;
      g.textAlign = "right";
      g.textBaseline = "alphabetic";
      g.lineJoin = "round";
      g.lineWidth = 2 * dpr;
      g.strokeStyle = "rgba(0, 0, 0, 0.5)";
      g.fillStyle = "rgba(255, 255, 255, 0.7)";
      g.strokeText(credit, out.width - 4 * dpr, out.height - 4 * dpr);
      g.fillText(credit, out.width - 4 * dpr, out.height - 4 * dpr);
      g.restore();
    } else if (credit) {
      g.font = `${11 * k}px sans-serif`;
      const pad = 4 * k, tw = g.measureText(credit).width;
      g.fillStyle = "rgba(255, 255, 255, 0.8)";
      g.fillRect(out.width - tw - 2 * pad, out.height - 16 * k, tw + 2 * pad, 16 * k);
      g.fillStyle = "#333";
      g.textAlign = "right";
      g.textBaseline = "middle";
      g.fillText(credit, out.width - pad, out.height - 8 * k);
    }
    return new Promise((resolve) => out.toBlob(resolve, "image/png"));
  }

  // Poignées : points des mesures à glisser pour les recaler.
  // Recréées seulement quand elles changent, et jamais pendant un glisser (le marqueur saisi
  // disparaîtrait avec le recalage en cours).
  const handles = [];
  let handlesKey = "";
  let dragging = false;
  let onMoved = null;

  function showHandles(map, list, moved) {
    onMoved = moved;
    const raw = typeof list === "string" ? list : null;
    const key = raw ?? JSON.stringify(list);
    if (dragging || key === handlesKey) return;
    handlesKey = key;
    const points = raw ? JSON.parse(raw) : list;
    for (const marker of handles.splice(0)) marker.remove();
    points.forEach(([lon, lat], index) => {
      const element = document.createElement("div");
      element.className = "poignee";
      element.title = "Glisser pour recaler ce point sur la carte";
      const marker = new maplibregl.Marker({ element, draggable: true }).setLngLat([lon, lat]).addTo(map);
      let from = [lon, lat];
      marker.on("dragstart", () => { dragging = true; });
      marker.on("drag", () => {  // la croix du point, ses traits et son étiquette suivent
        const { lng, lat: newLat } = marker.getLngLat();
        follow(map, from, [lng, newLat]);
        from = [lng, newLat];
      });
      marker.on("dragend", () => {
        dragging = false;
        handlesKey = "";  // redessinées d'après le recalage
        const { lng, lat: newLat } = marker.getLngLat();
        onMoved(index, lng, newLat);
      });
      handles.push(marker);
    });
  }

  /** Pendant un glisser : tout ce qui est dessiné en `from` (croix, bouts de traits,
   * étiquette d'une hauteur) passe en `to`, avant le recalcul au lâcher. */
  function follow(map, from, to) {
    if (!shownMeasures) return;
    measuresKey = "";
    const same = (c) => Math.abs(c[0] - from[0]) < 1e-9 && Math.abs(c[1] - from[1]) < 1e-9;
    const move = (c) => same(c) ? to : c;
    for (const feature of shownMeasures.features) {
      const g = feature.geometry;
      g.coordinates = g.type === "Point" ? move(g.coordinates) : g.coordinates.map(move);
    }
    map.getSource("mesures")?.setData(shownMeasures);
    for (const marker of labels) {
      const { lng, lat } = marker.getLngLat();
      if (same([lng, lat])) marker.setLngLat(to);
    }
  }

  function middle(coords) {
    const a = coords[0], b = coords[coords.length - 1];
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  }

  // Curseur de vue -------------------------------------------------------------------------

  let viewMarker = null, viewShape = "";

  /** Photo affichée et vue : cap (degrés), champ horizontal (degrés), ou heading null. Cône
   * de 70 pixels et axe jusqu'au bord de la carte, quelle que soit l'échelle (cross faux : sans la croix de la caméra) : image SVG posée
   * sur la carte (marqueur HTML), tournée au cap de la vue. Tourner la vue ne redessine pas la
   * carte, seule l'image tourne (une couche GeoJSON la faisait redessiner à chaque image). */
  function showView(map, lonlat, heading, fov, cross = true) {
    if (!lonlat) {
      viewMarker?.remove();
      viewMarker = null;
      lastView = null;
      if (cadastreOn) aimCadastre(map);  // plus de vue : plus de parcelle visée
      return;
    }
    if (!viewMarker) {
      const element = document.createElement("div");
      element.className = "curseur-vue";
      viewMarker = new maplibregl.Marker({ element, rotationAlignment: "map", pitchAlignment: "map" });
      viewShape = "";
      if (!map.__vueSize) {  // axe jusqu'au bord : redessiné quand la carte change de taille
        map.__vueSize = true;
        map.on("resize", () => { viewShape = ""; if (lastView) showView(map, ...lastView); });
      }
    }
    lastView = [lonlat, heading, fov, cross];
    const canvas = map.getCanvas();
    const reach = Math.ceil(Math.hypot(canvas.clientWidth, canvas.clientHeight) || 1000);  // carte pas encore mise en page
    const half = Math.min(fov || 90, 170) / 2;
    const shape = `${heading != null}|${Math.round(half * 10)}|${reach}|${cross}`;
    if (shape !== viewShape) {  // champ ou taille changés : image refaite
      viewShape = shape;
      const r = 70, rad = (d) => (d * Math.PI) / 180;
      const point = (angle, length) => `${(length * Math.sin(rad(angle))).toFixed(1)} ${(-length * Math.cos(rad(angle))).toFixed(1)}`;
      const cone = heading == null ? "" : `<path d="M0 0L${point(-half, r)}A${r} ${r} 0 0 1 ${point(half, r)}Z"
          fill="${CURSEUR}" fill-opacity="0.25" stroke="${CURSEUR}" stroke-width="1.5"/>
        <line x1="0" y1="0" x2="0" y2="${-reach}" stroke="${CURSEUR}" stroke-width="2" stroke-opacity="0.6"/>`;
      // croix : pas une pastille de la couche
      viewMarker.getElement().innerHTML = `<svg width="${2 * reach}" height="${2 * reach}"
        viewBox="${-reach} ${-reach} ${2 * reach} ${2 * reach}">${cone}
        ${cross ? `<path d="M-8 0H8M0 -8V8" stroke="#ffffff" stroke-width="6" stroke-linecap="round"/>
        <path d="M-8 0H8M0 -8V8" stroke="${CURSEUR}" stroke-width="3" stroke-linecap="round"/>` : ""}</svg>`;
    }
    viewMarker.setLngLat(lonlat).setRotation(heading ?? 0);
    if (!viewMarker._map) viewMarker.addTo(map);
    if (cadastreOn) aimCadastre(map);
  }
  let lastView = null;

  // Photo la plus proche d'un clic --------------------------------------------------------

  function metresBetween(a, b) {
    const rad = Math.PI / 180;
    const x = (b[0] - a[0]) * rad * Math.cos((a[1] + b[1]) / 2 * rad);
    const y = (b[1] - a[1]) * rad;
    return Math.hypot(x, y) * 6371008.8;
  }

  function metresPerPixel(map, lat) {
    return 40075016.686 * Math.cos(lat * Math.PI / 180) / (512 * 2 ** map.getZoom());
  }

  /**
   * Photo (fiche STAC) la plus proche du point, dans un rayon de radius m, sinon adapté à l'échelle (10 à 150 m),
   * parmi celles qui passent le filtre `accept` (fiche -> booléen).
   */
  async function nearestPhoto(map, lng, lat, accept = () => true, radius = null) {
    return (await photosNear(map, lng, lat, accept, radius))[0] || null;
  }

  /** Photos qui passent le filtre `accept` autour du point, de la plus proche à la plus lointaine,
   * dans un carré de `radius` m de demi-côté (par défaut adapté à l'échelle : 10 à 150 m) ; limit : photos demandées
   * au plus (SEARCH_LIMIT par défaut). */
  async function photosNear(map, lng, lat, accept = () => true, radius = null, limit = SEARCH_LIMIT) {
    radius ??= Math.min(150, Math.max(10, 15 * metresPerPixel(map, lat)));
    const dlat = radius / 111320;
    const dlon = radius / (111320 * Math.cos(lat * Math.PI / 180));
    const bbox = [lng - dlon, lat - dlat, lng + dlon, lat + dlat].map((v) => v.toFixed(7)).join(",");
    const search = async (limit) => {
      const response = await fetch(`${apiUrl}/search?bbox=${bbox}&limit=${limit}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const features = (await response.json()).features || [];
      const found = features.filter((f) => accept(f))
        .map((feature) => ({ feature, d: metresBetween([lng, lat], feature.geometry.coordinates) }))
        .sort((a, b) => a.d - b.d).map((f) => f.feature);
      return { found, full: features.length >= limit };
    };
    // 50 photos suffisent d'ordinaire ; si le filtre les écarte toutes et qu'il y en a d'autres
    // (réponse pleine, zone dense), une seconde recherche plus large (lourde : faite seulement là)
    let { found, full } = await search(limit);
    if (!found.length && full) ({ found } = await search(SEARCH_LIMIT_FILTERED));
    return found;
  }
  const SEARCH_LIMIT = 50, SEARCH_LIMIT_FILTERED = 1000;

  const PHOTO_CACHE_MAX = 200;
  const photoCache = new Map();  // `${apiUrl}|${id}` -> fiche STAC (ordre LRU)
  const photoInFlight = new Map();  // requêtes photoById en cours

  /** Fiche STAC d'une photo, par son identifiant (cache LRU en mémoire et déduplication des requêtes). */
  function photoById(id) {
    const key = `${apiUrl}|${id}`;
    if (photoCache.has(key)) {
      const found = photoCache.get(key);
      photoCache.delete(key);
      photoCache.set(key, found);
      return Promise.resolve(found);
    }
    const pending = photoInFlight.get(key);
    if (pending) return pending;
    const req = (async () => {
      const response = await fetch(`${apiUrl}/search?ids=${encodeURIComponent(id)}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const feature = (data.features || [])[0] || null;
      if (feature) {
        if (photoCache.size >= PHOTO_CACHE_MAX) photoCache.delete(photoCache.keys().next().value);
        photoCache.set(key, feature);
      }
      return feature;
    })().finally(() => {
      if (photoInFlight.get(key) === req) photoInFlight.delete(key);
    });
    photoInFlight.set(key, req);
    return req;
  }

  const ESSAIS_PHOTO_ALEATOIRE = 10;  // tirages avant de renoncer (un tirage tombe souvent hors filtre)

  /**
   * Photo (fiche STAC) tirée au hasard sur l'instance courante, parmi celles qui passent le filtre `accept`
   * (fiche -> booléen). Respecte le filtre par séquence (`sequence`, sinon `sequenceFilter` actif sur la carte),
   * la date minimale (`since`), le type (`kind`), la précision GPS (`maxGps`) et le producteur (`producer`).
   * Par essai (`ESSAIS_PHOTO_ALEATOIRE` au plus) : sélection d'une séquence dans l'intervalle réel des dates de
   * création (ou de la séquence imposée), puis d'un instant au hasard dans sa durée, puis d'une photo parmi
   * celles retournées qui passent `accept` ; rend null si aucun essai n'aboutit.
   */
  async function randomPhoto(accept, { since = null, kind = null, maxGps = null, producer = null, sequence = sequenceFilter } = {}) {
    const get = async (path, params = {}) => {
      const qs = Object.keys(params).length ? `?${new URLSearchParams(params)}` : "";
      const response = await fetch(`${apiUrl}/${path}${qs}`);
      if (!response.ok) {
        // Détail donné par l'API (« message »), s'il y en a un
        let detail = "";
        try { detail = (await response.json()).message || ""; } catch { /* corps absent ou illisible */ }
        throw new Error(`HTTP ${response.status}${detail ? ` : ${detail}` : ""}`);
      }
      return response.json();
    };
    const sinceMs = since ? Date.parse(since) : null;
    const temporalBounds = (collection) => {
      const [from, to] = ((collection?.extent?.temporal?.interval || [])[0] || []).map((d) => Date.parse(d));
      if (!(to >= from)) return null;
      if (sinceMs != null && to < sinceMs) return null;
      return [from, to];
    };
    const pickInCollection = async (collectionId, [from, to], limit = 20, atStart = false) => {
      const lo = sinceMs != null ? Math.max(from, sinceMs) : from;
      const at = atStart ? lo : lo + Math.random() * (to - lo);
      const features = (await get("search", {
        collections: collectionId, datetime: `${new Date(at).toISOString()}/..`, sortby: "+ts", limit,
      })).features || [];
      const accepted = features.filter((f) => accept(f));
      return accepted.length ? accepted[Math.floor(Math.random() * accepted.length)] : null;
    };

    // Cas 1 : filtre par séquence actif sur la carte
    if (sequence) {
      const collection = await get(`collections/${encodeURIComponent(sequence)}`);
      const bounds = temporalBounds(collection);
      if (!bounds) return null;
      for (let attempt = 0; attempt < ESSAIS_PHOTO_ALEATOIRE; attempt++) {
        const lastAttempt = attempt === ESSAIS_PHOTO_ALEATOIRE - 1;
        const feature = await pickInCollection(sequence, bounds, lastAttempt ? 100 : 20, lastAttempt);
        if (feature) return feature;
      }
      return null;
    }

    // Cas 2 : tirage sur l'instance (avec ou sans producteur)
    const listCollections = async (extra) => {
      if (producer && apiUrl !== META_API) {
        const data = await get(`users/${encodeURIComponent(producer)}/collection`, extra);
        return (data.links || []).filter((l) => l.rel === "child");
      }
      const params = { ...extra };
      if (producer) {
        const byProvider = `provider_id = '${producer}'`;
        params.filter = params.filter ? `${byProvider} AND ${params.filter}` : byProvider;
      }
      return (await get("collections", params)).collections || [];
    };
    const [first, last] = await Promise.all([
      listCollections({
        limit: 1, sortby: "+created",
        ...(sinceMs != null ? { filter: `created > '${new Date(sinceMs - 1000).toISOString()}'` } : {}),
      }),
      listCollections({ limit: 1, sortby: "-created" }),
    ]);
    if (!first[0] || !last[0]) return null;
    const start = Date.parse(first[0].created);
    const end = Date.parse(last[0].created);
    if (!(end >= start)) return null;

    const matchesKindSummary = (collection) => {
      if (!kind) return true;
      const list = collection.summaries?.["pers:interior_orientation"];
      if (!Array.isArray(list) || !list.length) return true;  // inconnu au niveau séquence : tranché photo par photo
      return list.some((o) => ((Number(o?.field_of_view) || 0) >= 360) === (kind === "360"));
    };

    for (let attempt = 0; attempt < ESSAIS_PHOTO_ALEATOIRE; attempt++) {
      const created = new Date(start - 1000 + Math.random() * (end - start + 1000)).toISOString();
      const candidates = (await listCollections({
        limit: 10, sortby: "+created", filter: `created > '${created}'`,
      })).filter((c) => temporalBounds(c) && matchesKindSummary(c));
      if (!candidates.length) continue;
      const gpsCandidates = maxGps != null
        ? candidates.filter((c) => c["quality:horizontal_accuracy"] != null && Number(c["quality:horizontal_accuracy"]) <= maxGps)
        : [];
      const pool = gpsCandidates.length ? gpsCandidates : candidates;
      const collection = pool[Math.floor(Math.random() * pool.length)];
      const feature = await pickInCollection(collection.id, temporalBounds(collection));
      if (feature) return feature;
    }
    return null;
  }

  return {
    PANORAMAX_API: META_API, GEOPF, OFM_STYLE: VECTOR_BASES.ofm.style,
    createMap, setBackground, setNetworkVisible, showAdmin, setExpressYear, instances, setInstance, setFilter, resolveSequence, setSequence,
    showMeasures, showPrevious, showNez, showTravers, showBords, showAccotements, showOverlay, showHandles, showView, showMilestones, setMilestones, setActiveSection, setCadastre,
    onAim: (fn) => { aimListener = fn; }, aimedParcel: aimedParcelNow, apiUrl: () => apiUrl,
    capture, nearestPhoto, photosNear, photoById, randomPhoto, metresBetween,
  };
})();

export { Carte };
