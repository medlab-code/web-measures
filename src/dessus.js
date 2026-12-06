// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Vue du dessus : le sol de la photo 360° reprojeté sur la mini-carte. Chaque point du terrain
// (MNT LiDAR HD, sinon plan horizontal) reçoit le pixel de la photo la plus proche qui le voit, compte
// tenu de la hauteur de la caméra, de son inclinaison et du cap (voir App.birdeye_pose). Les photos
// précédente et suivante couvrent le sol caché par le véhicule. Seuls les points réellement au sol
// sont à leur place : poteaux et autres objets s'étalent.

import { Attente } from "./attente.js";
import { CalageOrtho, RAIL_HALF_LEN } from "./calage-ortho.js";
import { Lieu } from "./lieu.js";
import { Nuage } from "./nuage.js";
import { Services } from "./services.js";
import { echec } from "./erreurs.js";
import {
  BEND, JOIN_REACH, LINE_REACH, MAX_HEIGHT, MIN_HEIGHT, MIN_NCC,
  REACH, SIZE, alignJoin, allocSums, bendField, boxBlur, highPass,
  lineField, linesPitch, median, orthoShift, parallax,
  prepareRasterSums, roadHeading,
} from "./dessus-cv.js";
import {
  CAR, EITHER, HEIGHT_ALERT, LOWEST, OUTLINES, SHADE, STEP,
  TERRAIN_SMOOTH, TERRAIN_SMOOTH_ACROSS, VEHICLE_OUTLINES, diagnoseRelief,
  fillUnderDeck, groundLevel, groundSlopes, groundUp, heightLine, hidden,
  levelOf, measureError as measureErrorOf, meshSide, number, outlineAt,
  profileLine, reliefLine, roadAxis, rotation, shownError as shownErrorOf,
  smoothTerrain, sourceOf as sourceOfPoint, toLocal, toLonLat, toRad,
  uncertainty, underDeck, view, zoneRect,
} from "./dessus-terrain.js";

// Convention du roulis du véhicule, dans tout ce fichier et dans le code qui lui parle (py/web_pose.py : profils de campagne, pose.roll_defect) :
// positif = véhicule penché à DROITE (côté droit plus bas, vu dans le sens de la marche), négatif = à gauche. Le cœur de calcul
// (py/core/calibration.py, repris du plugin QGIS) a la convention inverse ; elle est changée en un seul endroit, côté Python
// (roulis_vehicule_depuis_camera, py/web_pose.py), jamais ici. Voir docs/CALCULS.md.

const Dessus = (() => {
  const SURE = 10;  // m : grisé au-delà (0,6° d'inclinaison y déplacent déjà un point de 45 cm)
  // px : côté de l'image affichée, 1,5 cm par pixel ; la photo est plus fine jusqu'à 10 m (12 288 px : 0,5 cm en travers et
  // 2,6 cm le long à 10 m, 0,2 et 0,5 cm à 4 m), les voisines (NEAR_LIMIT) deux fois moins
  const SHOWN_SIZE = 2048, FINE_SIZE = 4096;  // FINE_SIZE : « Haute résolution », 0,7 cm par pixel (zoom 24 de la carte)
  const ALTI_CHUNK = 300;  // points par requête d'altitude en GET, si le POST échoue (longueur de l'adresse : environ 6,5 Ko)
  // Contour lu sur la séquence elle-même (readOutline), d'abord : d'autres montages existent (15/07/2025, 3e222d68 : caméra plus
  // en arrière, rétroviseurs 7 à 9° plus près de l'avant). Moyenne de OUTLINE_PHOTOS photos SD de la séquence : le sol y est
  // flou, le véhicule net. Par colonne, le bord le plus haut assez marqué (OUTLINE_EDGE fois le plus fort) entre OUTLINE_BAND
  // degrés au-dessus et au-dessous des contours relevés et OUTLINE_FLOOR (logo du CD21 sous le véhicule) : le haut du capot
  // plutôt que l'essuie-glace. Gardé par séquence dans ce navigateur (OUTLINES_KEY).
  // OUTLINE_FLOOR : au-dessus du haut du logo (-48,3°), dont le bord blanc sur la carrosserie noire écraserait les autres
  const OUTLINE_PHOTOS = 12, OUTLINE_BAND = 6, OUTLINE_BAND_UP = 2.5, OUTLINE_EDGE = 0.45, OUTLINE_FLOOR = -47, OUTLINE_MARGIN = 1.5;
  const OUTLINES_KEY = "web-measures/dessus-contours-4";  // -4 : plancher sur le contour du profil véhicule (pas Clio 5)
  const NEAR_LIMIT = 6144;  // px : largeur des photos voisines, qui ne servent que près de leur caméra (mémoire graphique)
  // m : zone idéale d'une largeur, en face de la caméra (essai du 08/11 : écart à l'orthophoto ≤ 1,5 % jusqu'à 4 m en long, 2 % au-delà)
  const BEST = { along: 4, wide: 8 };
  const MIN_LENGTH = 0.05;  // m : longueur (ou aire, m²) en deçà de laquelle une mesure sur la carte est nulle
  const HEIGHT_SIGMA = 0.05;  // m : hauteur de caméra lue sur le décalage entre photos voisines (essai de 28 paires)
  // m : hauteur par l'altitude RTK moins le sol, au moins : 12 cm d'écart avec le décalage entre photos sur le giratoire
  // b47b4351 (2,06 contre 1,94 m, stable sur 15 photos), alors que l'écart entre photos de la séquence n'est que de 2 cm
  const RTK_SIGMA = 0.1;
  const GROUND_SIGMA = 1;  // degrés : inclinaison déduite de la route, sans verticales à lire (voir docs/CALCULS.md)
  // Sol supposé plat (pose.flat, décision du cœur : py/core/roads.py, BRIDGE_FLAT_RADIUS) : un pont BD TOPO à 15 m au plus de la
  // photo à vol d'oiseau (avant, sur ou après l'ouvrage), car le relief y donne le fond de la vallée, pas le tablier. Plan
  // horizontal à la hauteur de caméra (voir dropTerrain) ; l'inclinaison de la caméra s'applique comme ailleurs, et les mesures
  // de la vue du dessus s'y font. Photo marquée « sur un pont » (pose.bridge : tronçon BD TOPO en pont à 8 m au plus dans le
  // sens de la séquence) : en plus, hauteur et inclinaison sans LiDAR. Tablier supposé plan et horizontal
  // à la place du terrain LiDAR (voir dropTerrain) : la pente du tablier (jusqu'à 3 %, 1,7°)
  // échappe à l'inclinaison par la route. Une photo non marquée (remblai qui mène au tablier) garde le LiDAR, sauf sous l'emprise
  // de l'ouvrage (pose.deck, voir underDeck)
  const DECK_SIGMA = 1.5;  // degrés
  const LIDAR_SIGMA = 0.02, FLAT_SIGMA = 0.1;  // m : écart du sol au terrain utilisé (résidu LiDAR ; sol supposé plat)
  const ELEVATION_URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json";
  const LIDAR_RESOURCE = "ign_lidar_hd_mnt_mono_wld";
  const IMAGE_ID = "dessus-image", LINE_ID = "dessus-traits";

  const currentZone = (layers) => (zoneOn ? zoneRect(layers) : null);
  const sourceOf = (point, layers, zone = currentZone(layers)) => sourceOfPoint(point, layers, zone);
  const measureError = (a, b, layers, sigmaGround, zone = currentZone(layers)) => measureErrorOf(a, b, layers, sigmaGround, zone);
  const shownError = (a, b, layers, sigmaGround, zone = currentZone(layers)) => shownErrorOf(a, b, layers, sigmaGround, zone);

  // Véhicule penché en virage : environ LEAN degrés par m/s² d'accélération latérale (5° par g), que l'inclinaison tirée de
  // la route ignore ; ajouté à son incertitude, sans corriger la vue (giratoire b47b4351, 4,4 m/s² : bord à 8 m décalé de
  // 1,3 m avec la route, juste avec les verticales qui voient 2° de plus). Courbure et vitesse : photos précédente et suivante.
  const LEAN = 0.5;
  /** Accélération latérale (m/s², valeur absolue) au passage de la photo, ou 0 (trajectoire inconnue, arrêt). */
  async function lateralOf(photo, pose, signal) {
    const links = (photo.links || []).filter((l) => l.rel === "prev" || l.rel === "next");
    if (links.length < 2) return 0;
    const items = await Promise.all(links.map((l) => fetch(l.href, { signal }).then((r) => (r.ok ? r.json() : null))));
    const points = [photo, ...items].filter((item) => item?.geometry && item.properties?.datetime)
      .map((item) => ({ at: toLocal(...item.geometry.coordinates.slice(0, 2), pose), t: Date.parse(item.properties.datetime) / 1000 }))
      .sort((p, q) => p.t - q.t);
    if (points.length < 3) return 0;
    const [a, b, c] = points, ab = Math.hypot(b.at[0] - a.at[0], b.at[1] - a.at[1]), bc = Math.hypot(c.at[0] - b.at[0], c.at[1] - b.at[1]);
    const ac = Math.hypot(c.at[0] - a.at[0], c.at[1] - a.at[1]), dt = c.t - a.t;
    if (ab < 1 || bc < 1 || ab > 15 || bc > 15 || dt <= 0) return 0;
    const curvature = 2 * Math.abs((b.at[0] - a.at[0]) * (c.at[1] - b.at[1]) - (b.at[1] - a.at[1]) * (c.at[0] - b.at[0])) / (ab * bc * ac);
    return ((ab + bc) / dt) ** 2 * curvature;
  }

  /** Altitudes brutes LiDAR HD d'une grille carrée de ±reach m (lignes du sud au nord, colonnes d'ouest en est, maille STEP)
   * autour de la photo : en une seule requête POST (2 601 points pour ±25 m : 1 à 2 s, contre 18 requêtes GET de 150 points,
   * une à la fois, que le quota de 5 requêtes/s du service faisait attendre 20 à 30 s) ; si le POST échoue, en GET par blocs de
   * ALTI_CHUNK points (la file de app.js espace les requêtes). Mêmes points, mêmes altitudes dans les deux cas. */
  async function fetchGrid(pose, reach) {
    const n = 2 * reach / STEP + 1, points = [];
    for (let j = 0; j < n; j++) {
      for (let i = 0; i < n; i++) points.push(toLonLat(-reach + i * STEP, -reach + j * STEP, pose));
    }
    const lon = (list) => list.map((p) => p[0].toFixed(7)).join("|"), lat = (list) => list.map((p) => p[1].toFixed(7)).join("|");
    try {
      const response = await fetch(ELEVATION_URL, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lon: lon(points), lat: lat(points), resource: LIDAR_RESOURCE, zonly: "true" }),  // « true » en chaîne : un booléen donne 400
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const z = (await response.json()).elevations.map(Number);
      if (z.length === points.length) return z;
      throw new Error("réponse incomplète");
    } catch (error) {
      console.warn("Altitudes en une requête impossibles, lues par blocs :", error);
    }
    const z = [];
    for (let k = 0; k < points.length; k += ALTI_CHUNK) {
      const chunk = points.slice(k, k + ALTI_CHUNK);
      const response = await fetch(`${ELEVATION_URL}?lon=${lon(chunk)}&lat=${lat(chunk)}&resource=${LIDAR_RESOURCE}&zonly=true`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      z.push(...(await response.json()).elevations.map(Number));
    }
    return z;
  }
  // Grilles brutes déjà lues (promesses), par position et portée : la même lecture sert la vue (±REACH), le tangage sur les
  // lignes (±LINES_WIDE, qui contient la vue : même maille, même centre) et l'activation de « Largeur dans la visionneuse »
  // (prefetch). Indépendante de l'annulation d'une vue : une lecture lancée n'est pas perdue. Huit au plus.
  const grids = new Map();
  function readGrid(pose, reach) {
    const key = `${pose.lon.toFixed(7)},${pose.lat.toFixed(7)},${reach}`;
    if (!grids.has(key)) {
      if (grids.size >= 8) grids.delete(grids.keys().next().value);
      const promise = fetchGrid(pose, reach);
      promise.catch(() => grids.delete(key));  // échec : relu au prochain appel
      grids.set(key, promise);
    }
    return grids.get(key);
  }

  /** Altitudes LiDAR HD du maillage (lignes du sud au nord, colonnes d'ouest en est), lissées, ou null s'il en manque une ;
   * exception si le service ne répond pas. across : portée du lissage en travers (voir smoothTerrain). Extraites de la grille
   * de ±LINES_WIDE m (readGrid), une seule lecture pour toutes les portées. */
  async function readTerrain(pose, signal, reach = REACH, across = TERRAIN_SMOOTH_ACROSS) {
    const big = Math.max(reach, LINES_WIDE), all = await readGrid(pose, big);
    if (signal?.aborted) throw signal.reason ?? new DOMException("Annulé", "AbortError");
    const n = 2 * big / STEP + 1, m = 2 * reach / STEP + 1, off = (big - reach) / STEP, z = [];
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) z.push(all[(j + off) * n + i + off]);
    const under = underDeck(pose, m, reach);
    if (!z.every((v, k) => v > -1000 || under?.[k] >= 0)) return null;
    if (under && !fillUnderDeck(z, under, m, reach, pose.deck)) return null;
    const mesh = smoothTerrain(z, pose.heading, across);
    mesh.level = smoothTerrain(z, pose.heading, TERRAIN_SMOOTH);  // pour la route sous le véhicule (voir levelOf)
    return mesh;
  }

  /** Diagnostic du relief LiDAR HD autour de la photo (grille brute en mémoire, voir readGrid) ; exception si le service ne répond pas. */
  async function readRelief(pose) {
    const big = Math.max(REACH, LINES_WIDE), all = await readGrid(pose, big);
    const n = 2 * big / STEP + 1, m = 2 * REACH / STEP + 1, off = (big - REACH) / STEP, z = [];
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) z.push(all[(j + off) * n + i + off]);
    return diagnoseRelief(z, m, pose.heading, underDeck(pose, m, REACH));
  }

  const IMAGE_STALL = 15;  // s : requête d'image sans réponse abandonnée, puis reprise

  /** Grille de tuiles HD d'une fiche STAC (sinon l'image SD ou HD entière). */
  function tilesOf(feature) {
    const matrix = feature.properties?.["tiles:tile_matrix_sets"]?.geovisio?.tileMatrix?.[0];
    const sd = feature.assets?.sd?.href || "";
    const template = feature.asset_templates?.tiles?.href
      || (/\/sd\.jpg$/.test(sd) ? sd.replace(/sd\.jpg$/, "tiles/{TileCol}_{TileRow}.jpg") : "");
    return matrix && template
      ? { template, cols: matrix.matrixWidth, rows: matrix.matrixHeight, size: matrix.tileWidth }
      : { image: sd || feature.assets?.hd?.href, cols: 1, rows: 1, size: 2048 };
  }

  /** Image (ImageBitmap) de l'adresse url, reprise en cas de panne passagère jusqu'à l'annulation par signal. */
  async function fetchImage(url, signal) {
    for (let attempt = 1; ; attempt++) {
      let response = null, blob = null;
      try {
        const timeout = AbortSignal.timeout(IMAGE_STALL * 1000);
        response = await fetch(url, { signal: signal ? AbortSignal.any([timeout, signal]) : timeout });
        if (response.ok) blob = await response.blob();
      } catch (error) {
        if (signal?.aborted) throw error;
      }
      if (blob) return createImageBitmap(blob);
      if (response && !response.ok && response.status < 500 && response.status !== 429 && attempt >= 2) {
        throw new Error(`serveur d'images, ${url.split("/").slice(2, 3)} : HTTP ${response.status}`);
      }
      await new Promise((resolve) => setTimeout(resolve, Math.min(5000, 500 * 2 ** attempt)));
      if (signal?.aborted) throw new DOMException("Téléchargement arrêté", "AbortError");
    }
  }

  /** Moitié basse du panorama sur un canevas : { canvas, top (part du panorama au-dessus) }. tiles : voir tilesOf. */
  async function loadPano(tiles, limit, signal) {
    const { cols, rows, template, image } = tiles, first = Math.floor(rows / 2);
    const jobs = [];
    for (let r = image ? 0 : first; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const url = image || template.replace("{TileCol}", c).replace("{TileRow}", r);
        jobs.push(fetchImage(url, signal).then((bitmap) => ({ bitmap, c, r })));
      }
    }
    const settled = await Promise.allSettled(jobs);
    const failed = settled.find((r) => r.status === "rejected");
    if (failed) {
      for (const r of settled) if (r.status === "fulfilled") r.value.bitmap.close();
      throw failed.reason;
    }
    const parts = settled.map((r) => r.value), { width, height } = parts[0].bitmap;
    const scale = Math.min(1, limit / (cols * width));
    const canvas = document.createElement("canvas");
    const top = image ? 0.5 : first / rows;  // image entière : sa moitié haute reste hors du canevas
    canvas.width = Math.round(cols * width * scale);
    canvas.height = Math.round(rows * height * (1 - top) * scale);
    const context = canvas.getContext("2d");
    try {
      for (const { bitmap, c, r } of parts) {
        context.drawImage(bitmap, c * width * scale, (r * height - top * rows * height) * scale, width * scale, height * scale);
      }
    } finally {
      for (const { bitmap } of parts) bitmap.close();
    }
    return { canvas, top };
  }

  /** Contour du véhicule (128 élévations, marge comprise, comme OUTLINES) lu sur les photos de la séquence de photo, ou null. */
  async function readOutline(photo, signal, base = null) {
    let items = [];
    for (const api of Services.sequenceApis(photo)) {
      try {
        const response = await fetch(`${api}/items?limit=500`, { signal });
        if (response.ok) { items = (await response.json()).features || []; break; }
      } catch (error) { if (signal.aborted) throw error; }
    }
    const urls = items.map((f) => f.assets?.sd?.href).filter(Boolean), step = urls.length / OUTLINE_PHOTOS;
    const picked = urls.length < OUTLINE_PHOTOS ? urls : [...Array(OUTLINE_PHOTOS)].map((_, i) => urls[Math.floor(i * step)]);
    const bitmaps = (await Promise.allSettled(picked.map((url) => fetchImage(url, signal))))
      .filter((r) => r.status === "fulfilled").map((r) => r.value);
    const W = 1024, H = 512, canvas = new OffscreenCanvas(W, H), context = canvas.getContext("2d");
    let n = 0;
    try {
      if (signal.aborted) throw new DOMException("Interrompu", "AbortError");
      for (const bitmap of bitmaps) {
        if (bitmap.width === 2 * bitmap.height) {  // panorama entier seulement
          context.globalAlpha = 1 / ++n;  // moyenne au fil des photos (dessin par la carte graphique)
          context.drawImage(bitmap, 0, 0, W, H);
        }
      }
    } finally {
      for (const bitmap of bitmaps) bitmap.close();
    }
    if (n < OUTLINE_PHOTOS / 2) return null;
    const { data } = context.getImageData(0, 0, W, H), rowOf = (e) => -e * H / 180 - 0.5 + H / 2;
    const rows = new Float32Array(W);
    for (let x = 0; x < W; x++) {
      const u = (x + 0.5) / W, r0 = Math.max(2, Math.floor(rowOf(outlineAt(EITHER, u) + OUTLINE_BAND_UP)));
      const r1 = Math.min(H - 3, Math.floor(rowOf(Math.max(outlineAt(LOWEST, u) - OUTLINE_BAND, OUTLINE_FLOOR))));
      const grad = [];
      for (let y = r0; y < r1; y++) {  // bord horizontal : écart de couleur entre 2 lignes au-dessus et au-dessous
        const a = 4 * ((y - 2) * W + x), b = 4 * ((y + 2) * W + x);
        grad.push(Math.hypot(data[b] - data[a], data[b + 1] - data[a + 1], data[b + 2] - data[a + 2]));
      }
      const strong = OUTLINE_EDGE * Math.max(...grad);
      let idx = grad.findIndex((v, i) => i > 0 && i + 1 < grad.length && v >= strong && v >= grad[i - 1] && v >= grad[i + 1]);
      if (idx < 0) idx = grad.indexOf(Math.max(...grad));
      rows[x] = r0 + idx;
    }
    // Forme d'un véhicule : médiane sur 9 colonnes (bords isolés dans l'herbe) ; fermeture sur ±12 colonnes (4°) : une encoche
    // étroite, impossible sur une carrosserie, est comblée sans gonfler le reste (15/07/2025, 3e222d68 : triangles sombres) ;
    // symétrie gauche-droite : de chaque côté, le plus haut des deux
    const ring = (list, r, pick) => list.map((_, x) => pick(...[...Array(2 * r + 1)].map((__, d) => list[(x + d - r + W) % W])));
    const smooth = rows.map((_, x) => median([...Array(9)].map((__, d) => rows[(x + d - 4 + W) % W])));
    const closed = ring(ring(smooth, 12, Math.min), 12, Math.max);  // lignes : le plus petit est le plus haut
    const shape = closed.map((v, x) => Math.min(v, closed[W - 1 - x]));  // avant au milieu, arrière aux bords : x <-> W - 1 - x
    const outline = [...Array(128)].map((_, k) => {
      const top = Math.min(...[...Array(9)].map((__, d) => shape[(8 * k + d - 4 + W) % W]));
      // côtés : le bas des portières touche presque le logo, hors de la recherche ; 1° au-dessus de son bas au moins ; jamais
      // sous le plus bas des contours relevés (même Renault Clio)
      return Math.round(Math.min(Math.max(-(top + 0.5 - H / 2) * 180 / H + OUTLINE_MARGIN, OUTLINE_FLOOR + 1, (base || LOWEST)[k]),
        EITHER[k] + OUTLINE_BAND_UP) * 10) / 10;
    });
    // fermeture sur ±2 valeurs (±5,6°) : pas d'encoche d'une ou deux valeurs (rétroviseurs, 7e0cd23d), puis symétrie
    const close = (o, pick) => o.map((_, k) => pick(...[-2, -1, 0, 1, 2].map((d) => o[(k + d + 128) % 128])));
    const filled = close(close(outline, Math.max), Math.min);
    return filled.map((v, k) => Math.max(v, filled[(128 - k) % 128]));
  }

  const VERTEX = `#version 300 es
    in vec3 ground;
    out vec3 world;
    uniform float reach;
    void main() { world = ground; gl_Position = vec4(ground.xy / reach, 0.0, 1.0); }`;
  // Chaque photo est dessinée à son tour ; la profondeur (erreur attendue, voir tiltError) garde la plus précise
  const FRAGMENT = `#version 300 es
    precision highp float;
    in vec3 world;
    layout(location = 0) out vec4 color;
    layout(location = 1) out vec4 picked;
    uniform sampler2D pano;
    uniform mat3 turn;
    uniform vec3 camera;
    const vec2 frameCentre = vec2(0.0);
    uniform vec4 car;  // sin et cos du cap, centre et demi-longueur du véhicule ; demi-largeur à part
    uniform vec4 band;  // axe de la route (est, nord), demi-longueur et demi-largeur de la bande gardée
    uniform vec4 zone;  // « Limiter à la zone mesurable » : axe de la route (est, nord), demi-longueur et demi-largeur du rectangle gardé autour de la photo affichée (zone.z = 0 : sans limite, avec fondu)
    uniform float wide, masked, heading, top, reach, sure, height, sigma, shade;
    uniform float outline[128];  // contour du véhicule dans le panorama (OUTLINES), si hasOutline ; sinon ellipse (car, wide)
    uniform int hasOutline;
    uniform vec4 fix;  // recalage sur la principale (voir alignJoin) : décalage le long et en travers, tangage, lacet
    uniform vec2 fixMore;  // et échelle, roulis
    uniform sampler2D bend;  // écarts restants (est, nord, m) sur ±reach, si hasBend (voir bendField)
    uniform int hasBend;
    // 2 : photo seule sans son véhicule ni son grisé, opaque (voir renderBlended) ; 3 : numéro de la photo gagnante ; 4 : gris et
    // sol sûr pour les raccords (voir readRaster)
    uniform int stage;
    uniform float index, joinReach;
    const float PI = 3.14159265358979;
    void main() {
      vec2 rel = world.xy - camera.xy, f = car.xy, side = vec2(-car.y, car.x);  // repère de la photo : avant, gauche
      float u0 = dot(rel, f), v0 = dot(rel, side);
      vec2 moved = rel
        + (fix.x + fix.z * (height * height + u0 * u0) / height + fix.w * v0 + fixMore.x * u0 + fixMore.y * u0 * v0 / height) * f
        + (fix.y + fix.z * u0 * v0 / height - fix.w * u0 + fixMore.x * v0 + fixMore.y * (height * height + v0 * v0) / height) * side;
      if (hasBend == 1) moved += texture(bend, world.xy / (2.0 * reach) + 0.5).xy;
      vec3 ray = vec3(moved, world.z - camera.z);  // shortcut: altitude du point non déplacée (quelques cm de déplacement)
      float dist = length(ray.xy);
      if (dist > reach || length(world.xy - frameCentre) > reach) discard;  // une voisine ne déborde pas du cercle de la vue
      if (abs(dot(world.xy, band.xy)) > band.z || abs(world.x * band.y - world.y * band.x) > band.w) discard;
      if (zone.z > 0.0 && (abs(dot(world.xy, zone.xy)) > zone.z || abs(world.x * zone.y - world.y * zone.x) > zone.w)) discard;  // hors du rectangle : net, quelle que soit la photo
      vec3 v = normalize(turn * ray);
      float u = (atan(v.x, v.y) - heading) / (2.0 * PI) + 0.5;
      float along = (ray.x * car.x + ray.y * car.y - car.z) / car.w, across = (ray.x * car.y - ray.y * car.x) / wide;
      bool hidden, near = along * along + across * across < 1.0;  // sol caché par le véhicule (voir hidden) ; près de lui (CAR)
      float buried = index < 1.5 ? 1.0 : 0.5;
      if (hasOutline == 1) {
        float x = fract(u) * 128.0;
        int k = int(x) % 128;
        float elev = degrees(asin(clamp(v.z, -1.0, 1.0)));
        float lim = mix(outline[k], outline[(k + 1) % 128], fract(x));
        hidden = elev < lim;
        buried = clamp((lim - elev) / 90.0, 0.0, 1.0);
      } else {
        hidden = near;
      }
      // photo affichée (index 1) devant tout hors de son véhicule : elle n'est pas retouchée ; voisines sous ce véhicule
      // seulement, la plus précise (erreur attendue, voir sourceOf) ; sol caché partout : en dernier recours, la photo la moins
      // enfoncée dans son masque (bord de marge d'une voisine plutôt que nadir/logo de la photo affichée)
      float error = (height * height + dist * dist) / height * sigma / 50.0 * (near ? shade : 1.0);
      gl_FragDepth = masked > 0.5 && hidden ? 0.80 + 0.19 * buried : index < 1.5 ? 0.0 : 0.01 + 0.49 * min(error, 1.0);
      float a = fract(u), b = fract(u + 0.5) - 0.5;  // la coupure du panorama ne doit pas faire choisir un niveau flou
      float w = ((0.5 - asin(clamp(v.z, -1.0, 1.0)) / PI) - top) / (1.0 - top);
      vec3 c = texture(pano, vec2(fwidth(a) < fwidth(b) ? a : b, w)).rgb;
      // grisé au-delà de sure m de la photo affichée (centre de la vue) : une voisine plus précise peut fournir un point proche
      // d'elle mais à plus de sure m de sa propre caméra (14f7bc5a : taches transparentes à 7 m) ; photo seule : sa caméra
      float far = zone.z > 0.0 ? 0.0 : smoothstep(sure, reach, masked > 0.5 ? length(world.xy - frameCentre) : dist);  // rectangle net : ni grisé ni transparence
      color = vec4(mix(c, vec3(dot(c, vec3(0.3, 0.59, 0.11))), far), 1.0 - 0.5 * far);
      picked = vec4(index / 255.0, 0.0, 0.0, 1.0);
      if (stage == 2) { if (hidden || far > 0.02) discard; color.a = 1.0; }
      if (stage == 3) color = picked;
      if (stage == 4) color.a = !hidden && dist < joinReach ? 1.0 : 0.0;  // couleur gardée, alpha : sol sûr
    }`;

  let gl = null, program = null, programLocs = null, meshCache = null;
  function context() {
    if (gl) return gl;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = SIZE;
    gl = canvas.getContext("webgl2", { preserveDrawingBuffer: true, premultipliedAlpha: false });
    if (!gl) throw new Error("WebGL 2 indisponible");
    program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    const u = (name) => gl.getUniformLocation(program, name);
    programLocs = {
      ground: gl.getAttribLocation(program, "ground"),
      reach: u("reach"), sure: u("sure"), wide: u("wide"), shade: u("shade"), joinReach: u("joinReach"),
      masked: u("masked"), stage: u("stage"), band: u("band"), bend: u("bend"), zone: u("zone"),
      hasBend: u("hasBend"), index: u("index"), fix: u("fix"), fixMore: u("fixMore"), turn: u("turn"),
      camera: u("camera"), car: u("car"), hasOutline: u("hasOutline"), outline: u("outline"),
      height: u("height"), sigma: u("sigma"), heading: u("heading"), top: u("top"),
    };
    return gl;
  }

  /** Texture du panorama (le canevas intermédiaire est libéré) : { texture, top }. */
  function panoTexture({ canvas, top }) {
    const g = context(), texture = g.createTexture();
    g.bindTexture(g.TEXTURE_2D, texture);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, canvas);
    g.generateMipmap(g.TEXTURE_2D);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.REPEAT);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE);
    const anisotropy = g.getExtension("EXT_texture_filter_anisotropic");  // le sol lointain est très comprimé en long
    if (anisotropy) g.texParameterf(g.TEXTURE_2D, anisotropy.TEXTURE_MAX_ANISOTROPY_EXT, 16);
    canvas.width = canvas.height = 0;
    return { texture, top };
  }

  /** Dessine la vue : canevas de size px (SIZE par défaut), nord en haut, ±REACH m autour de la caméra de layers[0].
   * layers : [{ pano, pose }] (photo principale d'abord) ; terrain : altitudes du maillage (voir readTerrain), ou null pour
   * un plan horizontal ; frame : pose de la photo qui centre l'image et le maillage (par défaut, la principale) ; band : axe
   * de la route (vecteur unitaire est, nord) pour ne garder que la bande de la zone idéale (BEST), ou null ; zone : rectangle de
   * zoneRect pour ne garder que lui, net (sans grisé ni transparence), toutes photos confondues, ou null (image affichée seulement,
   * pas les rendus de calcul des raccords, qui gardent leur fondu et leurs zones communes). */
  function render(layers, terrain, frame = layers[0].pose, band = null, size = SIZE, stage = 0, into = null, reach = REACH, zone = null) {
    const g = context(), L = programLocs;
    if (!into && g.canvas.width !== size) g.canvas.width = g.canvas.height = size;
    g.bindFramebuffer(g.FRAMEBUFFER, into ? into.frame : null);  // into : cible (voir target), sinon le canevas
    // maillage du terrain, sinon plan (mis en cache tant que le terrain et la portée ne changent pas)
    const n = terrain ? meshSide(terrain) : 2 * reach / STEP + 1;
    if (!meshCache) meshCache = { vertexBuffer: g.createBuffer(), indexBuffer: g.createBuffer(), terrain: undefined, reach: undefined, n: 0, count: 0 };
    if (meshCache.terrain !== terrain || meshCache.reach !== reach || meshCache.n !== n) {
      const R = (n - 1) * STEP / 2, base = terrain ? terrain[(n * n - 1) / 2] : 0;
      const vertices = new Float32Array(3 * n * n);
      for (let j = 0, k = 0; j < n; j++) {
        for (let i = 0; i < n; i++, k++) {
          vertices[3 * k] = -R + i * STEP;
          vertices[3 * k + 1] = -R + j * STEP;
          vertices[3 * k + 2] = terrain ? terrain[k] - base : 0;
        }
      }
      g.bindBuffer(g.ARRAY_BUFFER, meshCache.vertexBuffer);
      g.bufferData(g.ARRAY_BUFFER, vertices, g.STATIC_DRAW);
      if (meshCache.n !== n) {
        const indices = new Uint16Array(6 * (n - 1) * (n - 1));
        for (let j = 0, k = 0; j < n - 1; j++) {
          for (let i = 0; i < n - 1; i++, k += 6) {
            const c = j * n + i;
            indices[k] = c; indices[k + 1] = c + 1; indices[k + 2] = c + n;
            indices[k + 3] = c + 1; indices[k + 4] = c + n + 1; indices[k + 5] = c + n;
          }
        }
        g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, meshCache.indexBuffer);
        g.bufferData(g.ELEMENT_ARRAY_BUFFER, indices, g.STATIC_DRAW);
        meshCache.n = n;
        meshCache.count = indices.length;
      }
      meshCache.terrain = terrain;
      meshCache.reach = reach;
    }
    g.useProgram(program);
    g.viewport(0, 0, size, size);
    g.clearColor(0, 0, 0, 0);
    g.clearDepth(1);
    g.enable(g.DEPTH_TEST);
    g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
    g.bindBuffer(g.ARRAY_BUFFER, meshCache.vertexBuffer);
    g.enableVertexAttribArray(L.ground);
    g.vertexAttribPointer(L.ground, 3, g.FLOAT, false, 0, 0);
    g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, meshCache.indexBuffer);
    const main = frame;
    g.uniform1f(L.reach, reach);
    g.uniform1f(L.sure, SURE);
    g.uniform1f(L.wide, CAR.wide);
    g.uniform1f(L.shade, SHADE);
    g.uniform1f(L.joinReach, rasterReach);
    g.uniform1f(L.masked, layers.length > 1 ? 1 : 0);  // photo seule : son véhicule plutôt qu'un trou
    g.uniform1i(L.stage, stage);
    // band : axe de la route [est, nord], et demi-longueur, demi-largeur gardées (par défaut la zone idéale, BEST)
    g.uniform4f(L.band, band ? band[0] : 0, band ? band[1] : 1, band ? band[2] ?? BEST.along : 1e6,
      band ? band[3] ?? BEST.wide : 1e6);
    g.uniform1i(L.bend, 1);
    g.uniform4f(L.zone, zone ? zone.axis[0] : 0, zone ? zone.axis[1] : 0, zone ? zone.along : 0, zone ? zone.across : 0);
    g.activeTexture(g.TEXTURE0);
    for (const [k, { pano, pose, fix, bend }] of layers.entries()) {
      g.uniform1i(L.hasBend, bend ? 1 : 0);
      if (bend) {
        g.activeTexture(g.TEXTURE1);
        g.bindTexture(g.TEXTURE_2D, bendTexture(bend));
        g.activeTexture(g.TEXTURE0);
      }
      g.uniform1f(L.index, k + 1);
      const [tu, tv, pitch, yaw, scale, roll] = fix || [0, 0, 0, 0, 0, 0];
      g.uniform4f(L.fix, tu, tv, pitch, yaw);
      g.uniform2f(L.fixMore, scale, roll);
      const m = rotation(pose), [east, north] = toLocal(pose.lon, pose.lat, main), h = pose.heading * toRad;
      g.uniformMatrix3fv(L.turn, false, [0, 1, 2].flatMap((c) => m.map((row) => row[c])));
      g.uniform3f(L.camera, east, north, (terrain ? groundLevel(levelOf(terrain), [east, north], pose.heading) : 0) + pose.height);
      g.uniform4f(L.car, Math.sin(h), Math.cos(h), CAR.ahead, CAR.long);
      g.uniform1i(L.hasOutline, pose.outline ? 1 : 0);
      if (pose.outline) g.uniform1fv(L.outline, pose.outline);
      g.uniform1f(L.height, pose.height);
      g.uniform1f(L.sigma, pose.sigma * toRad);
      g.uniform1f(L.heading, pose.heading * toRad);
      g.uniform1f(L.top, pano.top);
      g.bindTexture(g.TEXTURE_2D, pano.texture);
      g.drawElements(g.TRIANGLES, meshCache.count, g.UNSIGNED_SHORT, 0);
    }
    g.bindFramebuffer(g.FRAMEBUFFER, null);
    return g.canvas;
  }

  const bendTextures = new Map(), BEND_TEXTURES_MAX = 32;  // champ (bendField) -> texture, cache LRU borné
  function bendTexture(field) {
    const g = context();
    if (bendTextures.has(field)) {
      const texture = bendTextures.get(field);
      bendTextures.delete(field);
      bendTextures.set(field, texture);
      return texture;
    }
    const texture = g.createTexture();
    g.bindTexture(g.TEXTURE_2D, texture);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA16F, BEND, BEND, 0, g.RGBA, g.FLOAT, field);  // filtrable : bilinéaire
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE);
    bendTextures.set(field, texture);
    if (bendTextures.size > BEND_TEXTURES_MAX) {
      const oldest = bendTextures.keys().next().value;
      g.deleteTexture(bendTextures.get(oldest));
      bendTextures.delete(oldest);
    }
    return texture;
  }

  /** Cible de dessin hors du canevas : texture RGBA de size px (avec ses niveaux réduits si levels), profondeur. */
  function target(size, levels = 1) {
    const g = context(), texture = g.createTexture(), frame = g.createFramebuffer(), depth = g.createRenderbuffer();
    g.bindTexture(g.TEXTURE_2D, texture);
    g.texStorage2D(g.TEXTURE_2D, levels, g.RGBA8, size, size);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);  // lue pixel à pixel (texelFetch)
    g.bindRenderbuffer(g.RENDERBUFFER, depth);
    g.renderbufferStorage(g.RENDERBUFFER, g.DEPTH_COMPONENT24, size, size);
    g.bindFramebuffer(g.FRAMEBUFFER, frame);
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, texture, 0);
    g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, depth);
    g.bindFramebuffer(g.FRAMEBUFFER, null);
    const free = () => { g.deleteTexture(texture); g.deleteFramebuffer(frame); g.deleteRenderbuffer(depth); };
    return { texture, frame, free };
  }

  /** Cible double (rendu et numéro de photo gagnante en une passe, MRT). */
  function dualTarget(size) {
    const g = context(), texture = g.createTexture(), winner = g.createTexture(), frame = g.createFramebuffer(), depth = g.createRenderbuffer();
    for (const tex of [texture, winner]) {
      g.bindTexture(g.TEXTURE_2D, tex);
      g.texStorage2D(g.TEXTURE_2D, 1, g.RGBA8, size, size);
      g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);
    }
    g.bindRenderbuffer(g.RENDERBUFFER, depth);
    g.renderbufferStorage(g.RENDERBUFFER, g.DEPTH_COMPONENT24, size, size);
    g.bindFramebuffer(g.FRAMEBUFFER, frame);
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, texture, 0);
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT1, g.TEXTURE_2D, winner, 0);
    g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, depth);
    g.drawBuffers([g.COLOR_ATTACHMENT0, g.COLOR_ATTACHMENT1]);
    g.bindFramebuffer(g.FRAMEBUFFER, null);
    const free = () => { g.deleteTexture(texture); g.deleteTexture(winner); g.deleteFramebuffer(frame); g.deleteRenderbuffer(depth); };
    return { texture, winner, frame, free };
  }

  // Fondu des raccords : la luminosité lente d'une photo dépend de l'angle du soleil, le même sol paraît plus clair sur l'une que
  // sur l'autre. Les voisines, sous le véhicule de la photo affichée, prennent sa bande basse (LOW px, flou de LOW_SIGMA m) :
  // écart de teinte lu là où les deux voient le sol, étendu dessous (FILL_SIGMA m) ; détail fin gardé. La photo affichée n'est
  // pas retouchée.
  const LOW = 256, LOW_SIGMA = 1, FILL_SIGMA = 3;
  let faithful = null;
  /** Relecture des pixels fidèle : Firefox (resistFingerprinting) la remplace par du bruit, d'où des taches de couleur. */
  function readsBack() {
    if (faithful !== null) return faithful;
    const g = context(), px = new Uint8Array(4 * 16 * 16);
    g.clearColor(1 / 255, 120 / 255, 200 / 255, 1);
    g.clear(g.COLOR_BUFFER_BIT);
    g.readPixels(0, 0, 16, 16, g.RGBA, g.UNSIGNED_BYTE, px);
    faithful = px.every((v, k) => v === [1, 120, 200, 255][k % 4]);
    if (!faithful) console.warn("Vue du dessus : relecture des pixels faussée par le navigateur, raccords non fondus");
    return faithful;
  }

  // Mélange final (renderBlended) : image dessinée plus l'écart de teinte de la photo gagnante, si c'est une voisine
  const BLEND_VERTEX = `#version 300 es
    in vec2 corner;
    void main() { gl_Position = vec4(corner, 0.0, 1.0); }`;
  const BLEND = `#version 300 es
    precision highp float;
    out vec4 color;
    uniform sampler2D shown, winner, shift1, shift2;  // shift : écart de teinte de chaque voisine (LOW x LOW, 0-255)
    uniform float scale;  // px de l'image par case basse
    vec3 at(sampler2D grid, vec2 p) {  // bilinéaire entre les centres des cases basses
      vec2 f = clamp(p / scale - 0.5, 0.0, ${LOW - 1}.0), t = f - floor(f);
      ivec2 a = ivec2(floor(f)), b = min(a + 1, ivec2(${LOW - 1}));
      return mix(mix(texelFetch(grid, a, 0).rgb, texelFetch(grid, ivec2(b.x, a.y), 0).rgb, t.x),
                 mix(texelFetch(grid, ivec2(a.x, b.y), 0).rgb, texelFetch(grid, b, 0).rgb, t.x), t.y);
    }
    void main() {
      ivec2 p = ivec2(gl_FragCoord.xy);
      vec4 c = texelFetch(shown, p, 0);
      int l = int(texelFetch(winner, p, 0).r * 255.0 + 0.5);
      vec3 s = l == 2 ? at(shift1, gl_FragCoord.xy) : l == 3 ? at(shift2, gl_FragCoord.xy) : vec3(0.0);
      color = vec4(c.rgb + s / 255.0, c.a);
    }`;
  let blend = null, blendLocs = null, blendCorners = null;
  function blendProgram() {
    if (blend) return blend;
    const g = context();
    blend = g.createProgram();
    for (const [type, source] of [[g.VERTEX_SHADER, BLEND_VERTEX], [g.FRAGMENT_SHADER, BLEND]]) {
      const shader = g.createShader(type);
      g.shaderSource(shader, source);
      g.compileShader(shader);
      if (!g.getShaderParameter(shader, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(shader));
      g.attachShader(blend, shader);
    }
    g.linkProgram(blend);
    if (!g.getProgramParameter(blend, g.LINK_STATUS)) throw new Error(g.getProgramInfoLog(blend));
    blendLocs = {
      corner: g.getAttribLocation(blend, "corner"),
      shown: g.getUniformLocation(blend, "shown"),
      winner: g.getUniformLocation(blend, "winner"),
      shift1: g.getUniformLocation(blend, "shift1"),
      shift2: g.getUniformLocation(blend, "shift2"),
      scale: g.getUniformLocation(blend, "scale"),
    };
    blendCorners = g.createBuffer();
    g.bindBuffer(g.ARRAY_BUFFER, blendCorners);
    g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
    return blend;
  }

  let blendPx = null, blendIn = null, blendTmpA = null, blendTmpB = null, blendMask = null, blendW = null, blendV = null, blendGrid = null;
  let blendReadFb = null, blendAlone = null, blendBoth = null;
  const blendShiftTex = [];
  /** Comme render, raccords fondus : tout par la carte graphique, sauf les bandes basses (LOW x LOW), lues et floutées ici.
   * shortcut: deux voisines au plus (précédente et suivante), à étendre si la vue en prend davantage */
  function renderBlended(layers, terrain, frame = layers[0].pose, band = null, size = SIZE, zone = null) {
    if (layers.length < 2 || layers.length > 3 || !readsBack()) return render(layers, terrain, frame, band, size, 0, null, REACH, zone);
    const g = context(), lowRender = Math.min(size, LOW * 2), lowLevel = Math.log2(lowRender / LOW), k = size / LOW, L2 = LOW * LOW;
    blendPx ??= new Uint8Array(4 * L2);
    blendIn ??= new Float32Array(L2);
    blendTmpA ??= new Float32Array(L2);
    blendTmpB ??= new Float32Array(L2);
    blendMask ??= new Float32Array(L2);
    blendW ??= new Float32Array(L2);
    blendV ??= new Float32Array(L2);
    blendGrid ??= new Float32Array(4 * L2);
    const radius = (sigma) => Math.max(1, Math.round(sigma * LOW / (2 * REACH) / 1.7));  // 3 boîtes : σ ≈ 1,7 r
    const blur = (a, r, out) => {
      boxBlur(a, r, LOW, blendTmpA);
      boxBlur(blendTmpA, r, LOW, blendTmpB);
      return boxBlur(blendTmpB, r, LOW, out);
    };
    const px = blendPx, inp = blendIn, mask = blendMask;
    // Bande basse de chaque photo seule (hors de son véhicule) : rendue à 512 px puis réduite à LOW px par mipmap
    blendReadFb ??= g.createFramebuffer();
    if (!blendAlone || blendAlone.size !== lowRender || blendAlone.levels !== lowLevel + 1) {
      blendAlone?.target.free();
      blendAlone = { size: lowRender, levels: lowLevel + 1, target: target(lowRender, lowLevel + 1) };
    }
    const read = blendReadFb, alone = blendAlone.target, rLow = radius(LOW_SIGMA), rFill = radius(FILL_SIGMA);
    const low = layers.map((layer) => {
      render([layer], terrain, frame, band, lowRender, 2, alone);
      if (lowLevel > 0) {
        g.bindTexture(g.TEXTURE_2D, alone.texture);
        g.generateMipmap(g.TEXTURE_2D);
        g.bindTexture(g.TEXTURE_2D, null);
      }
      g.bindFramebuffer(g.FRAMEBUFFER, read);
      g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, alone.texture, lowLevel);
      g.readPixels(0, 0, LOW, LOW, g.RGBA, g.UNSIGNED_BYTE, px);  // lignes du sud au nord
      for (let q = 0; q < L2; q++) inp[q] = px[4 * q + 3] / 255;
      blur(inp, rLow, mask);
      return [0, 1, 2].map((c) => {
        for (let q = 0; q < L2; q++) inp[q] = px[4 * q + c];
        const v = blur(inp, rLow, new Float32Array(L2));
        for (let q = 0; q < L2; q++) v[q] = mask[q] > 0.05 ? v[q] / mask[q] : NaN;
        return v;
      });
    });
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, null, 0);
    g.bindFramebuffer(g.FRAMEBUFFER, null);
    // Écart de chaque voisine à la photo affichée, étendu sous le véhicule (un seul flou du masque par voisine : identique sur R, V, B)
    const shifts = low.slice(1).map((color, idx) => {
      const grid = blendGrid;
      grid.fill(0);
      for (let q = 0; q < L2; q++) inp[q] = !Number.isNaN(low[0][0][q]) && !Number.isNaN(color[0][q]) ? 1 : 0;
      const w = blur(inp, rFill, blendW);
      for (let c = 0; c < 3; c++) {
        for (let q = 0; q < L2; q++) {
          const d = low[0][c][q] - color[c][q];
          inp[q] = Number.isNaN(d) ? 0 : d;
        }
        const v = blur(inp, rFill, blendV);
        for (let q = 0; q < L2; q++) grid[4 * q + c] = w[q] > 1e-3 ? v[q] / w[q] : 0;
      }
      if (!blendShiftTex[idx]) {
        const texture = g.createTexture();
        g.bindTexture(g.TEXTURE_2D, texture);
        g.texImage2D(g.TEXTURE_2D, 0, g.RGBA32F, LOW, LOW, 0, g.RGBA, g.FLOAT, grid);
        g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);
        g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, g.NEAREST);
        blendShiftTex[idx] = texture;
      } else {
        g.bindTexture(g.TEXTURE_2D, blendShiftTex[idx]);
        g.texSubImage2D(g.TEXTURE_2D, 0, 0, 0, LOW, LOW, g.RGBA, g.FLOAT, grid);
      }
      return blendShiftTex[idx];
    });
    if (!blendBoth || blendBoth.size !== size) {
      blendBoth?.target.free();
      blendBoth = { size, target: dualTarget(size) };
    }
    const both = blendBoth.target;
    render(layers, terrain, frame, band, size, 0, both, REACH, zone);
    // Mélange sur le canevas
    if (g.canvas.width !== size) g.canvas.width = g.canvas.height = size;
    const prog = blendProgram(), BL = blendLocs;
    g.useProgram(prog);
    g.viewport(0, 0, size, size);
    g.disable(g.DEPTH_TEST);
    g.bindBuffer(g.ARRAY_BUFFER, blendCorners);
    g.enableVertexAttribArray(BL.corner);
    g.vertexAttribPointer(BL.corner, 2, g.FLOAT, false, 0, 0);
    [both.texture, both.winner, ...shifts, shifts[0]].slice(0, 4).forEach((texture, unit) => {
      g.activeTexture(g.TEXTURE0 + unit);
      g.bindTexture(g.TEXTURE_2D, texture);
    });
    g.uniform1i(BL.shown, 0);
    g.uniform1i(BL.winner, 1);
    g.uniform1i(BL.shift1, 2);
    g.uniform1i(BL.shift2, 3);
    g.uniform1f(BL.scale, k);
    g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
    for (let unit = 0; unit < 4; unit++) {
      g.activeTexture(g.TEXTURE0 + unit);
      g.bindTexture(g.TEXTURE_2D, null);
    }
    g.activeTexture(g.TEXTURE0);
    return g.canvas;
  }

  // Hauteur de la caméra, lue sur le décalage entre photos voisines ------------------------
  // Avec une hauteur fausse dans un rapport k, le sol projeté depuis deux caméras distantes de b se décale de b(1 - k) : le

  let rasterRgba = null, rasterGray = null, grainFine = null, grainWide = null;
  /** Grain du sol vu par une photo seule, dans le repère de frame : détail fin (lignes du sud au nord) et pixels valides. */
  function readGrain(layer, terrain, frame, height) {
    const g = context(), n = SIZE * SIZE;
    rasterRgba ??= new Uint8Array(4 * n);
    rasterGray ??= new Float32Array(n);
    grainFine ??= new Float32Array(n);
    grainWide ??= new Float32Array(n);
    render([{ pano: layer.pano, pose: { ...layer.pose, height } }], terrain, frame);
    g.readPixels(0, 0, SIZE, SIZE, g.RGBA, g.UNSIGNED_BYTE, rasterRgba);
    const rgba = rasterRgba, gray = rasterGray, valid = new Uint8Array(n);
    for (let k = 0; k < n; k++) {
      gray[k] = rgba[4 * k] + rgba[4 * k + 1] + rgba[4 * k + 2];
      valid[k] = rgba[4 * k + 3] > 50 ? 1 : 0;
    }
    boxBlur(gray, 1, SIZE, grainFine);
    boxBlur(gray, 8, SIZE, grainWide);
    const grain = new Float32Array(n);
    for (let k = 0; k < n; k++) grain[k] = grainFine[k] - grainWide[k];
    return { grain, valid };
  }


  /** Hauteurs de caméra (m) lues entre la photo principale et ses voisines, ou null. Chaque mesure est refaite à la hauteur
   * trouvée (partir de trop loin dégrade la corrélation) et gardée si elle se stabilise. Il faut le terrain et l'inclinaison
   * de chaque photo. */
  function estimateHeight(main, others, terrain) {
    if (!terrain || !main.pose.up || main.pose.groundTilt) return null;
    const M = 2 * REACH / SIZE, values = [];
    let mainAtStart = null;
    for (const other of others) {
      if (!other.pose.up || other.pose.groundTilt) continue;
      const [dE, dN] = toLocal(other.pose.lon, other.pose.lat, main.pose), base = Math.hypot(dE, dN);
      if (base < 2 || base > 12) continue;
      const u = [dE / base, dN / base], keep = [];
      for (let j = 0; j < SIZE; j += 4) {
        for (let i = 0; i < SIZE; i += 4) {
          const e = (i + 0.5) * M - REACH, n = (j + 0.5) * M - REACH, al = e * u[0] + n * u[1] - base / 2;
          const ac = Math.abs(e * u[1] - n * u[0]);
          if (ac < 7 && Math.abs(al) < 9 && !hidden(e, n, main.pose) && !hidden(e - dE, n - dN, other.pose)) keep.push(j * SIZE + i);
        }
      }
      let height = main.pose.height, last = null, settled = false;
      for (let pass = 0; pass < 3; pass++) {
        const a = pass === 0 ? (mainAtStart ??= readGrain(main, terrain, main.pose, height)) : readGrain(main, terrain, main.pose, height);
        const b = readGrain(other, terrain, main.pose, height);
        const seen = keep.filter((k) => a.valid[k]);
        last = parallax(a, b, seen, u);
        if (!last) break;
        const k = 1 - (last.east * u[0] + last.north * u[1]) / base, next = height / k;
        settled = Math.abs(next - height) < 0.02;
        height = next;
        if (settled || height < MIN_HEIGHT || height > MAX_HEIGHT) break;
      }
      if (settled && last.ncc >= MIN_NCC && height >= MIN_HEIGHT && height <= MAX_HEIGHT) values.push(height);
    }
    return values.length ? values : null;
  }

  // Calage sur l'orthophoto (essai) ----------------------------------------------------------------
  // Lignes de peinture repérées à la fois sur l'orthophoto et sur la vue d'une photo seule, dans le repère de la route : leur
  // direction relative donne le cap et le tangage (terme en distance à la caméra), leur position commune le décalage latéral.
  // Le roulis n'est pas calé : il se confond avec un écart de largeur (essai du 07/11/2026, docs/CALCULS.md).
  const ORTHO_URL = "https://data.geopf.fr/wms-r/wms", ORTHO_LAYER = "ORTHOIMAGERY.ORTHOPHOTOS";  // 20 cm, la plus récente

  /** Orthophoto autour de la pose : fonction (est, nord en m) -> gris (0-765), ou NaN hors image. */
  async function readOrtho(pose, signal) {
    const [w, s] = toLonLat(-REACH - 1, -REACH - 1, pose), [e, n] = toLonLat(REACH + 1, REACH + 1, pose), px = 640;
    const url = `${ORTHO_URL}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&STYLES=&FORMAT=image/jpeg&CRS=EPSG:4326&LAYERS=${ORTHO_LAYER}`
      + `&WIDTH=${px}&HEIGHT=${px}&BBOX=${s},${w},${n},${e}`;  // WMS 1.3.0 en EPSG:4326 : latitude d'abord
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error(`orthophoto : HTTP ${response.status}`);
    const bitmap = await createImageBitmap(await response.blob()), canvas = new OffscreenCanvas(px, px), c = canvas.getContext("2d");
    c.drawImage(bitmap, 0, 0, px, px);
    const data = c.getImageData(0, 0, px, px).data, [x0, y0] = toLocal(w, s, pose), [x1, y1] = toLocal(e, n, pose);
    return (east, north) => {
      const x = (east - x0) / (x1 - x0) * px - 0.5, y = (y1 - north) / (y1 - y0) * px - 0.5;
      if (x < 0 || y < 0 || x >= px - 1 || y >= px - 1) return NaN;
      const i = Math.floor(x), j = Math.floor(y), u = x - i, v = y - j;
      const g = (a, b) => data[4 * (b * px + a)] + data[4 * (b * px + a) + 1] + data[4 * (b * px + a) + 2];  // gris (R + V + B)
      return (g(i, j) * (1 - u) + g(i + 1, j) * u) * (1 - v) + (g(i, j + 1) * (1 - u) + g(i + 1, j + 1) * u) * v;
    };
  }

  /** Vue d'une photo seule (réglages en cours), même convention que readOrtho. */
  function readView(layer, terrain, frame, reach = REACH, size = SIZE) {
    const g = context(), rgba = new Uint8Array(4 * size * size);
    render([layer], terrain, frame, null, size, 0, null, reach);
    g.readPixels(0, 0, size, size, g.RGBA, g.UNSIGNED_BYTE, rgba);  // lignes du sud au nord
    const M = 2 * reach / size;
    return (east, north) => {
      const x = (east + reach) / M - 0.5, y = (north + reach) / M - 0.5;
      if (x < 0 || y < 0 || x >= size - 1 || y >= size - 1) return NaN;
      const i = Math.round(x), j = Math.round(y), k = 4 * (j * size + i);
      return rgba[k + 3] > 100 ? rgba[k] + rgba[k + 1] + rgba[k + 2] : NaN;
    };
  }


  // Tangage lu sur les lignes en long d'une photo seule ------------------------------------
  // Une erreur de tangage δ change l'échelle de la vue en travers selon la distance le long : 1 + a δ / H (a : le long, devant
  // positif). Deux lignes parallèles (rives, axe) s'y écartent devant et se resserrent derrière : la pente m de chaque ligne
  // (s = p + m a + c a², s en travers) vaut q + κ p, q commun (cap, courbe), κ = δ / H. Environ 7 % d'écartement à 8 m pour
  // 1° et 2 m de hauteur, contre 4,8 % par degré sur les raccords (learnPitch), et sans voisine. Le roulis change l'échelle

  // Raccords entre photos, recalés par corrélation --------------------------------------------
  // Une voisine qui ne s'accorde pas avec la principale fait une marche au raccord. Les deux photos sont dessinées seules ;
  // dans leur zone commune sûre (hors véhicule et reflets, à moins de 11 m de chaque caméra), des blocs de 1,4 m sont
  // cherchés de l'une à l'autre par corrélation (grain, marquages, plaques). Un bloc ne donne que les directions où le pic
  // est net : une ligne en long fixe le travers seulement. La pose relative de la voisine (décalage, tangage, roulis,
  // lacet, échelle) est ajustée hors du raccord, vérifiée au raccord. Essai du 07/11/2026 : écart médian au raccord de
  // 10,8 à 2,9 cm sur 38 raccords de route, de 17,6 à 3,9 cm sur 14 en ville (passages piétons), tous améliorés.

  /** Photo seule dessinée (réglages en cours, sans recalage) : gris (0-255) passe-haut, sûr (0/1), lignes du sud au nord. */
  let rasterReach = 11;  // m : portée du sol sûr de readRaster (JOIN_REACH ; LINE_REACH pour les lignes)
  function readRaster(layer, terrain, frame, keepFix = false, reach = JOIN_REACH) {
    rasterReach = reach;
    const g = context(), n = SIZE * SIZE;
    rasterRgba ??= new Uint8Array(4 * n);
    rasterGray ??= new Float32Array(n);
    const rgba = rasterRgba, gray = rasterGray, safe = new Uint8Array(n);
    // gris et sol sûr (hors véhicule, à moins de JOIN_REACH m)
    render([{ ...layer, fix: keepFix ? layer.fix : null, bend: null }], terrain, frame, null, SIZE, 4);
    g.readPixels(0, 0, SIZE, SIZE, g.RGBA, g.UNSIGNED_BYTE, rgba);
    for (let k = 0; k < n; k++) {
      gray[k] = (rgba[4 * k] + rgba[4 * k + 1] + rgba[4 * k + 2]) / 3;
      safe[k] = rgba[4 * k + 3] > 127 ? 1 : 0;
    }
    return { high: highPass(gray), safe };
  }

  let mainSums = null;

  /** Recalage de chaque voisine sur la principale : Map (photo -> fix), et le bilan affiché. */
  async function alignJoins() {
    const mine = shown, [main, ...others] = readyLayers(), key = joinKey(), begun = performance.now();
    mine.joining = true;
    say("Raccords en cours");
    await new Promise((resolve) => setTimeout(resolve));  // l'image déjà faite s'affiche d'abord
    const joins = new Map(), results = [], rests = [], farResults = [];
    let pitchChanged = false;
    try {
      if (shown === mine && others.length) {
        const ax = roadAxis([main, ...others]), raster = readRaster(main, mine.terrain, main.pose);
        mainSums ??= allocSums();
        const mainPrep = prepareRasterSums(raster, mainSums);
        for (const other of others) {
          await new Promise((resolve) => setTimeout(resolve));
          if (shown !== mine) return;
          const found = alignJoin(main, other, [raster, readRaster(other, mine.terrain, main.pose)], ax, mainPrep);
          if (found?.fix) joins.set(other.pose.pic, found.fix);
          rests.push(found?.rest || null);
          if (found) delete found.rest;
          results.push(found);
        }
        if (main.pose.groundTilt) {
          for (const other of readyFar()) {  // à deux pas : raccord lu pour le tangage seulement (inutile hors route)
            await new Promise((resolve) => setTimeout(resolve));
            if (shown !== mine) return;
            farResults.push({ other, r: alignJoin(main, other, [raster, readRaster(other, mine.terrain, main.pose)], ax, mainPrep) });
          }
        }
        pitchChanged = learnPitch(main, [...others.map((other, k) => ({ other, r: results[k] })), ...farResults]);
        if (!pitchChanged) {
          for (const [k, other] of others.entries()) {
            const found = results[k];
            if (!found) continue;
            await new Promise((resolve) => setTimeout(resolve));
            if (shown !== mine) return;
            // lignes calées au bord du masque, sur la voisine recalée (ou brute) ; à défaut, écarts restants des blocs
            const lines = lineField(main, other, raster, readRaster({ ...other, fix: found.fix }, mine.terrain, main.pose, true, LINE_REACH), ax, hidden);
            found.bend = lines || (rests[k] ? bendField(rests[k]) : null);
          }
        }
      }
    } catch (error) {
      console.warn("Raccords de la vue du dessus :", error);  // l'image reste sans recalage
    } finally {
      mine.joining = false;
    }
    if (shown !== mine) return;
    // tangage de la photo changé : raccords refaits avec lui
    if (pitchChanged) return showImage();
    const done = results.filter((r) => r?.fix), cm = (v) => number(100 * v, 1);
    mine.joins = { key, map: joins, results, seams: new Map(others.map((o, k) => [o.pose.pic, results[k]])),
      ms: performance.now() - begun };
    mine.joinText = !others.length ? "" : done.length
      ? `raccords recalés ${done.length}/${others.length} (écart ${done.map((r) => `${cm(r.before)} → ${cm(r.after)}`).join(", ")} cm)`
      : `raccords non recalés (${results.some(Boolean) ? "sans gain sûr" : "pas assez de sol net en commun"})`;
    const farDone = farResults.filter(({ r }) => r?.fix).length;
    if (farResults.length) mine.joinText += `, ${farDone}/${farResults.length} à deux pas (tangage)`;
    await showImage();
  }
  // Réglages dont dépend le recalage : à refaire s'ils changent
  const joinKey = () => JSON.stringify([rollOffset, verticalsOn, readyLayers().map((l) => [l.pose.pic, l.pose.height,
    pitchFor(l.pose.pic), l.pose.outline?.reduce((a, b) => a + b, 0)])]);

  // Sur la mini-carte -----------------------------------------------------------------------
  // shown : { pic, sequence, height, estimated, estimating, key, pose, features, panos (photo -> texture), loading, terrain,
  // sigmaGround, terrainFailed, url }
  let map = null, shown = null;
  // Image décalée en travers pour se poser sur l'orthophoto (option d'essai, décochée par défaut, voir locate) : le GPS est à suspecter avant elle
  // (D33 : séquence du 04/07/2025 décalée de 0,75 m, celle du 20/06/2025 sur l'orthophoto à 2 cm près)
  const withPosition = () => positionOn && !shown?.silent;
  const positionOn = false;  // désactivé (case « Position calée sur l'orthophoto » retirée)
  const CLOSE_PX = 10;  // px : clic à cette distance d'un sommet de la surface en cours = surface refermée
  const SHIFT_MIN = 0.3;  // m : écart en deçà duquel la position GPS est gardée (lignes repérées à quelques cm, orthophoto à 20 cm)
  // Photos voisines (interrupteur « Véhicule masqué », éteint par défaut) : lues, analysées, dessinées sous le véhicule et
  // recalées sur la principale (alignJoin), tangage de la séquence lu sur les raccords ; sinon la photo affichée seule
  let neighboursOn = false;
  // Calage sans affichage (silent, pour « Largeur dans la visionneuse » : Dessus.update(…, silent)) : mêmes calculs que Bird Eye (terrain,
  // verticales, tangage lu sur les lignes), sans voisines ni position sur l'orthophoto (réglages d'affichage), sans image sur la carte
  const withNeighbours = () => neighboursOn && !shown?.silent;
  // « Bords gardés » (éteint par défaut) : vue entière sur ±REACH m, sans la découpe à ±BEST.wide m de l'axe de la route
  let edgesOn = false;
  // « Limiter à la zone mesurable » (éteint par défaut, demande de l'auteur, 28/11/2026) : au loin la vue est floue, ce qui gêne les
  // calages à la main sur l'orthophoto : la vue est coupée net (sans le fondu de SURE à REACH) à un rectangle centré sur la photo
  // principale, de la zone de « Largeur dans la visionneuse » (pose.width_depth et width_reach, plus MARGE_ZONE
  // le long de l'axe, devant comme derrière), les voisines, plus proches, prennent le relais. Choix retenu dans le navigateur ; clé
  // hors « web-measures/dessus- » : « Sans cache (essais) » ne l'efface pas.
  const ZONE_KEY = "web-measures/zone-mesurable";
  let zoneOn = false;
  // « Sol plat » (éteint par défaut, demande de l'auteur, 26/11/2026) : la vue et ses mesures se projettent sur le sol plat
  // (plan horizontal à la hauteur de caméra), sans relief LiDAR HD ni RGE ALTI, comme près d'un pont. Choix retenu dans le
  // navigateur ; clé hors « web-measures/dessus- » : « Sans cache (essais) » ne l'efface pas. Prédicat unique : flatGround.
  const FLAT_KEY = "web-measures/sol-plat", FLAT_TITLE = "Projette la vue et ses mesures sur un sol plat (plan horizontal à la hauteur de caméra), sans le relief du LiDAR HD ni du RGE ALTI. Éteint par défaut ; choix retenu dans ce navigateur. Imposé près d'un pont (à moins de 15 m).";
  let flatOption = false;
  // « Calage par les verticales » : coché d'office pour une photo en zone d'habitation (Lieu.inTown), décoché ailleurs (sur 3
  // essais de l'auteur, 10/11/2026, la vue était meilleure inclinée par la route hors agglomération ; en ville, photo de
  // référence de Pouilly-en-Auxois : raccords recalés avec les verticales, pas avec la route) ; changé à la main pour la photo
  let verticalsOn = false;
  let abort = null, measuringOn = false, fine = false, trace = [], tool = "longueur", hover = null, live = null;  // trace : points posés ; live : valeur affichée au pointeur
  // Roulis ajouté et tangage ajouté (degrés), réglés à la main (options d'essai) et retenus par séquence dans le
  // navigateur : la fixation de la caméra ne change pas au cours d'une séquence (A38 du 09/10/2025 : même tangage à deux endroits)
  // ROLL_SHARE_DEFAULT : part du dévers prise en roulis (70 %, donnée par la pose : roll_share, py/web_pose.py ROLL_SHARE, qui s'en sert aussi pour le roulis par défaut des mesures ; fixe depuis le 26/11/2026 : le réglage est un roulis ajouté, en degrés,
  // comme le tangage ; 0° donne exactement l'ancien réglage par défaut). Réglage de la séquence : clé « rollDeg » (l'ancienne
  // clé « roll », en part du dévers, est ignorée).
  const ROLL_SHARE_DEFAULT = 0.7, ROLL_PITCH_LIMIT = 3, DEFAULT_ROLL = 0, DEFAULT_PITCH = 0, SETTINGS_KEY = "web-measures/dessus-reglages";
  const rollShareOf = (pose) => pose?.roll_share ?? ROLL_SHARE_DEFAULT;
  /** Tangage par défaut de la caméra (degrés, positif : relevée vers l'avant, relatif à la route) : celui du profil de campagne de la
   * photo (pose.pitch_default, py/web_profils.py), 0 sans profil. Valeur de départ de la réglette quand aucun tangage n'est lu : un
   * tangage lu (raccords, lignes) ou réglé à la main le remplace, il ne s'y ajoute jamais (les deux sont absolus, relatifs à la route). */
  const pitchDefaultOf = (pose) => pose?.pitch_default ?? DEFAULT_PITCH;
  // pitchManual : tangage réglé à la main en usage (manualPitch : sa valeur, retenue par séquence) ; il ne sert qu'en dernier,
  // faute de tangage lu (autoPitch), sauf « Forcer le réglage à la main » (pitchForced, demande de l'auteur, 13/11/2026)
  let rollOffset = DEFAULT_ROLL, pitchOffset = DEFAULT_PITCH, pitchManual = false, manualPitch, pitchForced = false;
  const readSettings = () => {
    try { return JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}; } catch { return {}; }  // stockage absent ou illisible
  };
  // Hauteur de caméra par séquence : la caméra ne bouge pas, mais l'altitude GPS RTK moins le sol LiDAR varie d'une photo à
  // l'autre (A38, une séquence : 1,83 à 2,36 m) ; la médiane des photos vues (vérifiées RTK) sert à toutes, gardée dans le
  // navigateur comme le roulis et le tangage
  const HEIGHTS_KEY = "web-measures/dessus-hauteurs", HEIGHTS_MIN = 3;
  const readHeights = () => {
    try { return JSON.parse(localStorage.getItem(HEIGHTS_KEY)) || {}; } catch { return {}; }
  };
  /** Hauteur de la photo affichée ajoutée à sa séquence (photo vérifiée seulement) ; { height, count } de la séquence, ou null. */
  function sequenceHeight(sequence, pose) {
    const all = readHeights(), kept = all[sequence] || {};
    if (pose && !pose.bridge && pose.relative_sigma <= 0.05 && pose.rtk_height >= MIN_HEIGHT
      && pose.rtk_height <= MAX_HEIGHT && !(pose.pic in kept)) {  // rtk_height : écart RTK − sol de la photo, quelle que soit la hauteur retenue
      kept[pose.pic] = Math.round(pose.rtk_height * 1000) / 1000;
      const pics = Object.keys(kept);
      if (pics.length > 60) delete kept[pics[0]];  // les plus anciennes d'abord
      all[sequence] = kept;
      try { localStorage.setItem(HEIGHTS_KEY, JSON.stringify(all)); } catch { /* sans stockage : pour cette page seulement */ }
    }
    const values = Object.values(kept);
    return values.length >= HEIGHTS_MIN ? { height: median(values), count: values.length } : null;
  }

  /** Réglage de la séquence affichée gardé ; les valeurs par défaut, et le tangage des raccords, ne sont pas gardés. */
  function keepSettings() {
    if (!shown) return;
    const all = readSettings();
    if (rollOffset === DEFAULT_ROLL && manualPitch === undefined && !pitchForced) delete all[shown.sequence];
    else all[shown.sequence] = { rollDeg: rollOffset, ...(manualPitch !== undefined ? { pitch: manualPitch } : {}),
      ...(pitchForced ? { forced: true } : {}) };
    try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(all)); } catch { /* sans stockage : pour cette page seulement */ }
  }
  /** Tangage lu pour la photo, du plus sûr au moins sûr : { pitch (degrés), text (barre d'état) } ou null. Avec « Véhicule
   * masqué », celui de la photo lu sur ses raccords ; puis la médiane de la séquence lue sur les lignes (LINES_SEQUENCE photos
   * au moins), celui de la photo lu sur ses lignes sur 25 m (pas sur 10 m : à plus de 1° deux fois) ; enfin, avec « Véhicule
   * masqué », la médiane des raccords de la séquence. */
  function autoPitch(sequence, pic) {
    const own = withNeighbours() ? photoPitch(sequence, pic) : undefined, lines = readLines()[sequence] || {};
    const values = Object.values(lines).map((v) => v.p ?? v);
    const joined = withNeighbours() && sequencePitch(sequence), round = (v) => Math.round(v * 20) / 20;
    if (own !== undefined) return { pitch: round(own), text: "lu sur les raccords de la photo" };
    if (values.length >= LINES_SEQUENCE)
      return { pitch: round(median(values)), text: `de la séquence, lu sur ses lignes (${values.length} photos)` };
    if (lines[pic]?.wide) return { pitch: round(lines[pic].p), text: "lu sur les lignes de la photo (25 m)" };
    if (joined)
      return { pitch: joined.pitch, text: `de la séquence, lu sur les raccords (${joined.count} photo${joined.count > 1 ? "s" : ""})` };
    return null;
  }
  /** Réglage retenu pour la séquence (ou par défaut ; tangage : forcé à la main, sinon lu (autoPitch), sinon réglé à la main,
   * sinon celui du profil de campagne (pitchDefaultOf, 0 sans profil)), curseurs compris. */
  function applySettings(sequence, pic) {
    const kept = readSettings()[sequence], auto = autoPitch(sequence, pic);
    const inLimits = (v) => v === undefined ? v : Math.max(-ROLL_PITCH_LIMIT, Math.min(ROLL_PITCH_LIMIT, v));  // retenu avec d'anciennes bornes
    rollOffset = inLimits(kept?.rollDeg) ?? DEFAULT_ROLL;
    manualPitch = inLimits(kept?.pitch);
    pitchForced = Boolean(kept?.forced);
    pitchManual = manualPitch !== undefined && (pitchForced || !auto);
    pitchOffset = pitchManual ? manualPitch : auto ? auto.pitch : pitchDefaultOf(shown?.pose);
    showRoll();
    showShare(null);  // dévers de la nouvelle photo : au retour de showImage
    showPitch();
  }
  /** Roulis en clair : valeur signée et côté où penche le véhicule (positif : à droite, négatif : à gauche). */
  const signedDeg = (v) => `${v > 0 ? "+" : ""}${number(v, 2)}°`;  // degrés signés, sans le côté
  const rollText = (v) => `${v > 0 ? "+" : ""}${number(v, 2)}°${v ? ` (penché à ${v > 0 ? "droite" : "gauche"})` : ""}`;
  const rollShown = signedDeg;  // à côté de la réglette : degrés signés seulement (largeur stable, chiffres tabulaires) ; le sens est dans l'infobulle
  const showRoll = () => {
    $("#dessus-devers").value = rollOffset;
    $("#dessus-devers-valeur").textContent = rollShown(rollOffset);
    showHand();
  };
  /** « À la main » : tangage forcé (pitchForced : réglette touchée, ou calage sur l'orthophoto) ou roulis ajouté (rollOffset non nul).
   * Marque les réglettes concernées et grise « RAZ » quand il n'y a rien à remettre (état recalculé à chaque changement). */
  function showHand() {
    $("#dessus-tangage").closest("label").classList.toggle("main", pitchForced);
    $("#dessus-devers").closest("label").classList.toggle("main", rollOffset !== DEFAULT_ROLL);
    $("#dessus-raz").disabled = $("#dessus-reglages").hidden || !(pitchForced || rollOffset !== DEFAULT_ROLL);
  }
  /** Part du dévers retenue en roulis (ROLL_SHARE du dévers mesuré sous la caméra), en degrés signés, affichée au-dessus de la réglette ;
   * « — » sans terrain LiDAR HD (pas de dévers) ou terrain pas encore arrivé. layer : couche de la photo affichée. */
  function showShare(layer) {
    const terrain = layer && shown && onLidar(shown) ? shown.terrain : null;
    const share = terrain ? -Math.atan(rollShareOf(layer.pose) * groundSlopes(levelOf(terrain), layer.at, layer.pose.heading)[1]) / toRad : null;
    $("#dessus-part-devers").textContent = share === null ? "—" : signedDeg(Math.round(share * 100) / 100);
  }
  const showPitch = () => {
    $("#dessus-tangage-force").checked = pitchForced;
    $("#dessus-tangage").value = pitchOffset;
    $("#dessus-tangage-valeur").textContent = `${pitchOffset > 0 ? "+" : ""}${number(pitchOffset, 2)}°`;
    showHand();
  };

  // Tangage lu sur les raccords : une erreur de tangage de la photo affichée y paraît comme une échelle de signe opposé devant
  // et derrière (environ 1,8 L / H par radian, L : écart entre photos ; avant moins arrière). Retenu par photo dans le
  // navigateur et appliqué à cette photo : il bouge sur une bosse ou un creux, que le plan de la route sous le véhicule ne suit
  // pas (demande de l'auteur, 09/11/2026). Une photo sans le sien (pas de voisine devant et derrière) prend la médiane de la
  // séquence : fixation de la caméra, stable par séquence (08/11/2026 : +0,45 à +0,57°, +0,27 à +0,49°, -0,13 à -0,38°).
  const PITCHES_KEY = "web-measures/dessus-tangages", PITCH_STEP = 0.1;  // degrés : écart en deçà duquel la vue n'est pas refaite
  const PITCH_MAX = 2, PITCH_PASSES = 3;  // degrés : au-delà, lecture écartée ; vues refaites au plus 3 fois par photo
  const readPitches = () => {
    try { return JSON.parse(localStorage.getItem(PITCHES_KEY)) || {}; } catch { return {}; }
  };
  // Tangage lu sur les lignes et les bords de la route (linesPitch), absolu, par photo, gardé dans le navigateur ; lecture gardée
  // si ses lignes extrêmes sont à LINES_SPREAD m au moins l'une de l'autre (D33 : lignes à 4,9 à 5,6 m, lectures de -0,7 à
  // +2,2° d'une photo à l'autre ; A38, RD 1074 à 6,5 m et plus : à 0,2° près des raccords). Seule la médiane de la séquence
  // sert, dès LINES_SEQUENCE photos : une photo seule s'est trompée de plus de 1° (RD 1074,
  // 81049c82-2ea6-481f-b0d0-a6a1864e5ea0 : +1,3° pour +0,15° dans
  // la séquence ; D33, 7969fd3b-8c81-4f88-880b-c333b76e3586 : +1,6°, lignes à 7,9 m).
  const LINES_KEY = "web-measures/dessus-tangages-lignes", LINES_SPREAD = 6, LINES_SEQUENCE = 3, LINES_WIDE = 25;
  const readLines = () => {
    try { return JSON.parse(localStorage.getItem(LINES_KEY)) || {}; } catch { return {}; }
  };
  /** Tangage de la photo affichée lu sur ses lignes (vue par la route seulement), seulement faute de tangage lu sur ses
   * raccords (raccords en échec, ou sans « Véhicule masqué » ; demande de l'auteur, 13/11/2026), retenu ; tangage lu refait
   * (autoPitch) et vue refaite s'il change d'au moins PITCH_STEP (au plus PITCH_PASSES fois par photo). Lu sur ±LINES_WIDE m
   * avec le terrain LiDAR HD de cette portée : 1,5 à 2 fois plus stable que sur 10 m (A38 : -0,36 ± 0,09° contre
   * -0,50 ± 0,16°, raccords -0,3 à -0,4° ; RD 1074 : +0,15 ± 0,09° contre +0,17 ± 0,14° ; petite RD : +0,5 ± 0,37°, raccords
   * +0,5°) ; sur sol plat au-delà de 15 m, décalé de +0,3 à +0,4° (pente lointaine). Sinon sur 10 m. */
  function learnLines() {
    const mine = shown, [main] = readyLayers(), alone = { ...main, fix: null, bend: null };
    if (onLidar(mine) && mine.wideTerrain === undefined) {  // terrain sur ±LINES_WIDE m lu d'abord (une fois par photo)
      mine.wideTerrain = "reading";
      readTerrain(mine.pose, abort.signal, LINES_WIDE, TERRAIN_SMOOTH)
        .then((z) => z && smoothTerrain(z, mine.pose.heading, TERRAIN_SMOOTH)).catch(() => null).then((terrain) => {
        if (shown !== mine) return;
        mine.wideTerrain = terrain;
        showImage();
      });
      return;
    }
    if (mine.wideTerrain === "reading") return;
    mine.linesAt = pitchOffset;  // lecture faite avec ce tangage
    let found = null, wideRead = false;
    if (Array.isArray(mine.wideTerrain)) {
      const wide = readView(alone, mine.wideTerrain, main.pose, LINES_WIDE, 2048);
      found = linesPitch(wide, roadHeading(wide, main.pose.heading), main.pose.height, LINES_WIDE);
      wideRead = Boolean(found);
    }
    if (!found) {  // sans LiDAR, ou rien de lu sur 25 m (route sinueuse) : sur 10 m, avec le terrain de la vue
      const view = readView(alone, mine.terrain, main.pose);
      found = linesPitch(view, roadHeading(view, main.pose.heading), main.pose.height);
    }
    if (found && !flatOption && found.spread >= LINES_SPREAD && Math.abs(pitchOffset + found.pitch) <= PITCH_MAX) {
      const all = readLines(), kept = all[mine.sequence] || {};
      kept[mine.pic] = { p: Math.round((pitchOffset + found.pitch) * 100) / 100, wide: wideRead };  // wide : lu sur 25 m
      const pics = Object.keys(kept);
      if (pics.length > 60) delete kept[pics[0]];  // les plus anciennes d'abord
      all[mine.sequence] = kept;
      try { localStorage.setItem(LINES_KEY, JSON.stringify(all)); } catch { /* sans stockage : pour cette page seulement */ }
    }
    mine.linesFound = found;
    const auto = pitchManual ? null : autoPitch(mine.sequence, mine.pic);
    mine.linePasses = (mine.linePasses || 0) + 1;
    if (auto && Math.abs(auto.pitch - pitchOffset) >= PITCH_STEP && mine.linePasses <= PITCH_PASSES) {
      pitchOffset = auto.pitch;
      showPitch();
    }
    return showImage();
  }
  /** Tangage d'une photo lu sur ses propres raccords (degrés), ou undefined. */
  const photoPitch = (sequence, pic) => readPitches()[sequence]?.[pic];
  /** Tangage appliqué à une photo : réglé à la main, sinon celui de la photo affichée, sinon le sien (raccords), sinon celui
   * de la photo affichée. Pas la médiane de la séquence : elle compte la photo affichée, que chaque passe réenregistre ; les
   * voisines changeaient alors à chaque passe et les raccords repartaient sans fin (RD 1074, 09/11/2026). */
  const pitchFor = (pic) => pitchManual || !shown || pic === shown.pic ? pitchOffset
    : photoPitch(shown.sequence, pic) ?? pitchOffset;
  /** Tangage de la séquence lu sur les raccords : { pitch (degrés, au 0,05° près), count }, ou null. */
  function sequencePitch(sequence) {
    const values = Object.values(readPitches()[sequence] || {});
    return values.length ? { pitch: Math.round(median(values) * 20) / 20, count: values.length } : null;
  }
  /** Tangage de la photo affichée lu sur ses raccords (pairs : { other, r : résultat d'alignJoin }, voisines et photos à deux
   * pas), retenu pour elle ; vrai si son tangage change assez pour refaire la vue (au plus PITCH_PASSES fois). L'échelle de
   * chaque raccord vaut e + 0,9 δ a / H (a : position de la voisine le long, devant positif ; e commun) : droite ajustée, une
   * voisine devant et une derrière au moins. Photos à deux pas (10 m) : signal double, lecture moins souvent manquée. */
  function learnPitch(main, pairs) {
    const both = pairs.filter(({ r }) => r?.fix);  // recalages appliqués seulement
    if (both.length < 2 || !main.pose.groundTilt || !pairs.every(({ other }) => other.pose.groundTilt)) return false;
    const h = main.pose.heading * toRad, along = both.map(({ other }) => other.at[0] * Math.sin(h) + other.at[1] * Math.cos(h));
    if (!along.some((a) => a > 0) || !along.some((a) => a < 0)) return false;  // devant et derrière
    const ma = along.reduce((t, a) => t + a, 0) / along.length, mw = both.reduce((t, { r }) => t + r.w[4], 0) / both.length;
    const slope = both.reduce((t, { r }, k) => t + (along[k] - ma) * (r.w[4] - mw), 0) / along.reduce((t, a) => t + (a - ma) ** 2, 0);
    const residual = slope * main.pose.height / 0.9 / toRad;
    const own = Math.round((pitchOffset + residual) * 100) / 100;
    if (Math.abs(own) > PITCH_MAX) return false;  // lecture aberrante (raccord mal conditionné) : ni gardée ni appliquée
    const all = readPitches(), kept = all[shown.sequence] || {};
    kept[main.pose.pic] = own;
    const pics = Object.keys(kept);
    if (pics.length > 60) delete kept[pics[0]];  // les plus anciennes d'abord
    all[shown.sequence] = kept;
    try { localStorage.setItem(PITCHES_KEY, JSON.stringify(all)); } catch { /* sans stockage : pour cette page seulement */ }
    shown.pitchPasses = (shown.pitchPasses || 0) + 1;
    if (pitchManual || shown.pitchPasses > PITCH_PASSES || Math.abs(own - pitchOffset) < PITCH_STEP) return false;
    pitchOffset = Math.round(own * 20) / 20;
    showPitch();
    return true;
  }
  let swapViews = () => {};  // échange de la carte et de la visionneuse (app.js)
  // Dans la carte d'abord (ses éléments propres : détachée, elle est dans le document d'une autre fenêtre), sinon dans la page : les réglages de
  // Bird Eye et son état sont dans l'onglet Informations de la page, carte attachée ou détachée
  const $ = (selector) => map?.getContainer().querySelector(selector) || document.querySelector(selector);
  let etat = "", etatResult = null;
  /** Résumé de la fiche (#dessus-resume) : véhicule du profil de campagne (pose.profile.vehicle) et hauteur de caméra appliquée
   * (shown.heightInfo[0]), lus aux variables du calcul, pas dans le texte. Tangage et dévers sont dans « Cette photo ». */
  function summaryText() {
    const height = shown.heightInfo?.[0], vehicle = shown.pose.profile?.vehicle;
    return [vehicle, height != null ? `caméra ${number(height, 2)} m` : "caméra —"].filter(Boolean).join(" · ");
  }
  const say = (text, result = null) => {
    const label = $("#dessus-etat"), resume = $("#dessus-resume");
    etat = text;
    etatResult = result;
    label.textContent = text;
    resume.textContent = "";
    resume.title = text;  // diagnostic complet en infobulle (et dans #dessus-etat, caché, lu par les essais)
    const add = (line) => {
      const span = Object.assign(document.createElement("span"), { className: line.alert ? "relief-doute" : "relief-info", textContent: line.text });
      return span;
    };
    const profil = text && shown ? profileLine(shown.pose.profile) : null;  // profil de campagne appliqué (#70)
    if (profil) {
      const span = Object.assign(document.createElement("span"), { className: "relief-info", textContent: profil.text, title: profil.title });
      label.append(span);
    }
    const hauteurs = text && shown?.heightInfo ? heightLine(...shown.heightInfo) : null;  // hauteurs côte à côte (#59)
    if (hauteurs) {
      label.append(Object.assign(document.createElement("span"), { className: hauteurs.alert ? "relief-doute" : "relief-info",
        textContent: hauteurs.text, title: hauteurs.title }));
    }
    const line = text && shown && !flatGround(shown.pose) ? reliefLine(shown.relief) : null;  // diagnostic du relief (#67)
    if (line) label.append(Object.assign(document.createElement("span"), { className: line.alert ? "relief-doute" : "relief-info", textContent: line.text }));
    // Résumé visible : les trois valeurs une fois la vue calculée, sinon le message d'attente ou d'échec tel quel ; en dessous,
    // seulement ce qui doit rester vu (en cours, relief ou hauteurs douteux)
    if (!text) return;
    if (!result || !shown) {
      resume.textContent = text;
      return;
    }
    resume.append(summaryText());
    if (result.progress) resume.append(add({ text: result.progress, alert: false }));
    if (line?.alert) resume.append(add(line));
    if (hauteurs?.alert) resume.append(add(hauteurs));
  };
  // Étape en cours -> texte du panneau d'état (say) et libellé de la pastille d'attente (minuscule initiale : Attente la met en
  // majuscule quand l'étape est la ligne principale). Le contour du véhicule et les photos voisines forment une seule étape de pastille.
  const PROGRESS_TEXT = {
    tangage: "tangage en cours", hauteur: "hauteur de caméra en calcul", raccords: "raccords en cours",
    position: "position en cours", contour: "contour du véhicule en cours", voisines: "photos voisines en cours",
  };
  const WAIT_STEPS = {
    lecture: "lecture de la photo et du terrain", tangage: "tangage", hauteur: "hauteur de caméra", raccords: "assemblage des photos",
    position: "calage sur l'orthophoto", contour: "masquage du véhicule", voisines: "masquage du véhicule", inclinaison: "inclinaison",
  };
  // Attente au centre de la carte (Attente, ticket #56), en plus de la barre d'état (bilan, inchangé) : une par vue, du premier calcul (ou du
  // calcul relancé par un réglage : view.waitMessage) jusqu'à ce qu'il ne reste rien en cours (showImage) ; croix si la lecture échoue.
  // Pas d'animation pour le calage seul (view.silent : la vue n'est pas sur la carte ; « Largeur dans la visionneuse » a la sienne).
  function wait(view, message = "") {  // sans message : l'étape en cours est la ligne principale de la pastille
    if (view && !view.silent) view.attente ??= Attente.start(map.getContainer(), { icone: Attente.icones.faucon, message });
  }
  /** Fin de l'attente de la vue : ok (vue finie), texte d'échec (croix), ou rien (abandon : vue changée, éteinte). */
  function stopWait(view, issue = null, failed = false) {
    if (!view?.attente) return;
    if (failed) view.attente.echec(issue);
    else if (issue === "ok") view.attente.ok();
    else view.attente.fin();
    view.attente = null;
  }
  /** Réglage qui refait l'image : attente nommée d'après lui (« Tangage », « Roulis », « Calage orthophoto »), seulement si la vue est posée. */
  function redo(message) {
    if (!shown?.corners) return;
    shown.waitMessage = message;
    showImage();
  }

  const busy = () => shown.estimating || shown.joining || shown.locating || shown.pose.pending
    || (withNeighbours() && (outlines.get(shown.sequence) === "reading" || shown.features === null || shown.loading.size > 0
      || shown.pose.neighbours.some((p) => p.pending)));
  /** Photos prêtes à dessiner, la principale d'abord (seule sans « Véhicule masqué »). */
  const readyLayers = () => [shown.pose, ...(withNeighbours() ? shown.pose.neighbours.filter((p) => !p.pending) : [])]
    .filter((pose) => shown.panos.has(pose.pic))
    .map(layerOf);
  /** Photos à deux pas prêtes (avec « Véhicule masqué », inclinées par la route : terrain LiDAR HD) : raccords pour le tangage
   * seulement (learnPitch), pas dessinées. */
  const readyFar = () => (withNeighbours() && onLidar(shown)
    ? (shown.pose.far || []).filter((pose) => shown.panos.has(pose.pic)).map(layerOf) : []);
  /** Incertitude (degrés) du tangage par défaut du profil de campagne (pose.pitch_default_sigma), seulement tant qu'il est celui en
   * usage : ni tangage lu, ni réglage à la main ; 0 sinon. */
  const pitchDefaultSigma = (pose) => (pose.pitch_default && !pitchManual && !autoPitch(shown.sequence, shown.pic) ? pose.pitch_default_sigma ?? 0 : 0);
  /** Couche d'une photo (pose) dans la vue affichée : position, inclinaison (verticales, sinon route), hauteur, contour. */
  function layerOf(pose) {
    const at = toLocal(pose.lon, pose.lat, shown.pose), ground = onLidar(shown) ? GROUND_SIGMA : DECK_SIGMA;
    // virage : véhicule penché ; verticales écartées : incertitude de la route
    const leveled = (pose.up && verticalsOn) || !shown.terrain ? pose : {
      ...pose, groundTilt: true,
      up: groundUp(levelOf(shown.terrain), at, pose.heading, rollShareOf(pose), pitchFor(pose.pic), (pose.roll_defect || 0) + rollOffset),
      sigma: Math.hypot(pose.up ? ground : Math.min(pose.sigma, ground), LEAN * (shown.lateral || 0), pitchDefaultSigma(pose)),
    };
    // raccord de la voisine
    const seam = shown.joins && shown.joins.key === shown.joinKeyNow ? shown.joins.seams?.get(pose.pic) : undefined;
    const fix = withNeighbours() && shown.joins && shown.joins.key === shown.joinKeyNow ? shown.joins.map.get(pose.pic) : undefined;
    const parallax = withNeighbours() ? shown.height : null;  // lue avec les voisines : sans « Véhicule masqué », ignorée
    // hauteur : décalage entre photos, sinon RTK moins le sol (de la séquence, ou de la photo)
    const mount = shown.pose.fleet ? shown.pose.mount : null;  // CD21 : véhicule d'après la date (profil de campagne, py/web_profils.py)
    const fitted = shown.pose.height_source === "calée";  // hauteur calée pour la séquence : avant la monture, la lecture et l'écart RTK − sol (#59)
    const height = fitted ? { height: leveled.height, height_sigma: leveled.height_sigma }
      : mount ? { height: mount, height_sigma: shown.pose.mount_sigma }
      : parallax && shown.pose.fleet ? { height: mountOf(parallax), height_sigma: shown.pose.mount_sigma }  // CD21 hors campagne connue
      : parallax ? { height: parallax, height_sigma: HEIGHT_SIGMA }
      : { height: shown.sequenceHeight?.height ?? leveled.height, height_sigma: Math.max(leveled.height_sigma, RTK_SIGMA) };
    const read = withNeighbours() ? outlines.get(shown.sequence) : null;  // CD21 : contour lu sur la séquence, sinon celui du véhicule (profil), puis de sa hauteur de caméra
    const outline = !shown.pose.fleet ? null : Array.isArray(read) ? read : VEHICLE_OUTLINES[shown.pose.profile?.outline]
      ?? (mount ? OUTLINES[mount] : parallax ? OUTLINES[mountOf(parallax)] : EITHER);  // véhicule du profil d'abord, sinon sa hauteur
    const bend = withNeighbours() ? seam?.bend ?? undefined : undefined;  // lignes calées (lineField) ou écarts restants (bendField)
    return { pose: { ...leveled, ...height, outline }, pano: shown.panos.get(pose.pic), at, fix, seam, bend };
  }

  /** Mode « Mesure sur la carte » (app.js) : curseur, carte et visionneuse échangées, sans toucher au zoom. */
  function setMeasuring(on) {
    if (on && CalageOrtho.active()) CalageOrtho.close(false);
    if (on === measuringOn) return;
    measuringOn = on;
    trace = [];
    // Croix par une classe (règle CSS « mesure-carte-active »), pas par le style en ligne : la droite ↔ (nez.js) pose puis vide ce
    // style en ligne, qui effaçait la croix et rendait la main de MapLibre
    map.getCanvasContainer().classList.toggle("mesure-carte-active", on);
    // Liseré jaune de la vue qui reçoit les clics de mesure (règle partagée avec la visionneuse, style.css) ; pas de message
    // « Navigation désactivée » : le glisser-déplacer et la molette restent actifs sur la carte
    map.getContainer().classList.toggle("mesure-carte-liseree", on);
    // Double clic de la mesure = fin de tracé, pas zoom ; rétabli à la fin sauf si la droite ↔ (nez.js) le tient coupé (survol)
    if (on) map.doubleClickZoom.disable();
    else if (!map.getContainer().classList.contains("nez-droite-survol")) map.doubleClickZoom.enable();
    swapViews(on);  // carte en grand ; son cadrage et son zoom ne bougent pas
    drawTrace();
  }

  /** Longueur du départ au point (lon, lat) : { length, error, photos }. Un bout hors de la vue (contrôle sur le fond de
   * carte, l'orthophoto) : longueur sur la carte seule, sans incertitude (error null) ni photo. */
  /** Décalage de l'image (est, nord, m) : celui de l'orthophoto si l'option est cochée. */
  const shiftOf = () => (withPosition() && shown?.shift && Math.hypot(...shown.shift) > SHIFT_MIN ? shown.shift : [0, 0]);
  /** Point de la carte dans le repère de la photo (est, nord, m), image décalée comprise. */
  const localOf = (point) => { const [e, n] = toLocal(...point, shown.pose), [de, dn] = shiftOf(); return [e - de, n - dn]; };
  /** Surface (m²) du polygone de points [lon, lat] : plan local du premier sommet, comme App.add_map_area. */
  function areaOf(ring) {
    const local = ring.map((p) => toLocal(...p, { lon: ring[0][0], lat: ring[0][1] }));
    return Math.abs(local.reduce((sum, [x1, y1], k) => { const [x2, y2] = local[(k + 1) % local.length]; return sum + x1 * y2 - x2 * y1; }, 0)) / 2;
  }
  function lengthTo(point) {
    if (!shown) {  // pas de vue du dessus : longueur sur le fond de carte seul
      const [e, n] = toLocal(...point, { lon: trace[0][0], lat: trace[0][1] });
      return { length: Math.hypot(e, n), error: null, photos: "" };
    }
    const layers = readyLayers(), a = localOf(trace[0]), b = localOf(point);
    const la = sourceOf(a, layers), lb = sourceOf(b, layers), length = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (!la || !lb) return { length, error: null, photos: "" };
    return { length, error: shownError(a, b, layers, shown.sigmaGround), photos: [...new Set([la.pose.pic, lb.pose.pic])].join(",") };
  }
  const lengthText = ({ length, error }) => `${number(length, 2)} m ${error === null ? "(hors vue)" : `±${number(error, 2)}`}`;

  /** Segment en cours de tracé : départ, trait jusqu'au pointeur et sa longueur. Les longueurs faites sont dessinées
   * avec les autres mesures (App.map_geojson). */
  function drawTrace() {
    const area = tool === "surface", next = hover || trace[trace.length - 1];  // surface : contour refermé sur le premier point
    const data = { type: "FeatureCollection", features: trace.length ? [
      ...trace.map((p) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: p } })),
      { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [...trace, next, ...(area ? [trace[0]] : [])] } }] : [] };
    if (!map.getSource(LINE_ID)) {
      map.addSource(LINE_ID, { type: "geojson", data });
      map.addLayer({ id: LINE_ID, type: "line", source: LINE_ID, filter: ["==", "$type", "LineString"],
        paint: { "line-color": "#e53935", "line-width": 2, "line-dasharray": [3, 2] } });
      map.addLayer({ id: `${LINE_ID}-points`, type: "circle", source: LINE_ID, filter: ["==", "$type", "Point"],
        paint: { "circle-radius": 3, "circle-color": "#e53935", "circle-stroke-color": "#fff", "circle-stroke-width": 1 } });
    } else {
      map.getSource(LINE_ID).setData(data);
    }
    const found = !trace.length || !hover ? null
      : area ? (trace.length > 1 && areaOf([...trace, hover]) >= MIN_LENGTH ? { text: `${number(areaOf([...trace, hover]), 1)} m²` } : null)
        : lengthTo(hover).length >= MIN_LENGTH ? { text: lengthText(lengthTo(hover)) } : null;
    if (!found) {
      live?.remove();
      live = null;
      return;
    }
    if (!live) {
      const element = Object.assign(document.createElement("div"), { className: "dessus-etiquette" });
      live = new maplibregl.Marker({ element, offset: [0, -14] });
    }
    live.getElement().textContent = found.text;
    live.setLngLat(hover).addTo(map);
  }

  function setup(theMap, swap) {
    map = theMap;
    swapViews = swap;
    map.on("mousemove", (event) => {
      hover = [event.lngLat.lng, event.lngLat.lat];
      if (measuringOn && trace.length) drawTrace();
    });
    const pitch = $("#dessus-tangage"), degrees = (v) => `${v > 0 ? "+" : ""}${number(Number(v), 2)}°`;
    pitch.addEventListener("input", () => { $("#dessus-tangage-valeur").textContent = degrees(pitch.value); });
    // Toucher la réglette (glissement, molette, clavier) passe le tangage à la main : même effet que l'ancien « Forcer le tangage à la main »,
    // dont l'interrupteur (#dessus-tangage-force) reste, caché, porteur de l'état pour les essais
    pitch.addEventListener("change", () => {
      manualPitch = Number(pitch.value);
      pitchForced = true;
      keepSettings();
      if (shown) applySettings(shown.sequence, shown.pic);
      redo("Tangage");
    });
    $("#dessus-tangage-force").addEventListener("change", (event) => {
      pitchForced = event.target.checked;
      if (pitchForced && manualPitch === undefined) manualPitch = pitchOffset;  // part du tangage lu
      keepSettings();
      if (shown) applySettings(shown.sequence, shown.pic);
      redo("Tangage");
    });
    pitch.addEventListener("dblclick", () => {  // retour de cette réglette au calcul (lu, sinon profil)
      pitchForced = false;
      manualPitch = undefined;
      keepSettings();
      if (shown) applySettings(shown.sequence, shown.pic);
      redo("Tangage");
    });
    $("#dessus-raz").addEventListener("click", () => {  // tout recaler comme par défaut : tangage et roulis calculés, calage sur l'orthophoto annulé (il ne tient qu'en ces deux réglages)
      pitchForced = false;
      manualPitch = undefined;
      rollOffset = DEFAULT_ROLL;
      keepSettings();
      if (shown) applySettings(shown.sequence, shown.pic);
      redo("Remise à zéro");
    });
    const share = $("#dessus-devers");
    // Molette sur une réglette : un cran = un pas (step), vers le haut = plus ; la vue se refait comme au lâcher d'un glissement
    // (« change »), une fois la molette arrêtée pour ne pas recalculer à chaque cran. Pavés tactiles : petits deltaY cumulés
    // jusqu'à un cran (100 px, ou 1 ligne) ; réglette grisée : sans effet.
    for (const slider of [pitch, share]) {
      let sum = 0, timer;
      slider.addEventListener("wheel", (event) => {
        event.preventDefault();  // ni la page ni le panneau ne défilent
        if (slider.disabled) return;
        sum += event.deltaY * (event.deltaMode === 1 ? 100 : event.deltaMode === 2 ? 800 : 1);  // lignes, pages, pixels
        const clicks = Math.trunc(-sum / 100);
        if (!clicks) return;
        sum += clicks * 100;
        const step = Number(slider.step) || 0.05, digits = 4;
        const value = Number(slider.value) + clicks * step, min = Number(slider.min), max = Number(slider.max);
        slider.value = Math.max(min, Math.min(max, Number(value.toFixed(digits))));
        slider.dispatchEvent(new Event("input"));
        clearTimeout(timer);
        timer = setTimeout(() => slider.dispatchEvent(new Event("change")), 250);
      }, { passive: false });
    }
    share.addEventListener("input", () => { $("#dessus-devers-valeur").textContent = rollShown(Number(share.value)); });
    share.addEventListener("dblclick", () => {  // retour au réglage par défaut (0°)
      share.value = DEFAULT_ROLL;
      share.dispatchEvent(new Event("change"));
    });
    share.addEventListener("change", () => {  // au lâcher : une image par réglage
      rollOffset = Number(share.value);
      $("#dessus-devers-valeur").textContent = rollShown(rollOffset);
      keepSettings();
      redo("Roulis");
    });
    $("#dessus-bords").addEventListener("change", (event) => {
      edgesOn = event.target.checked;
      redo("Bords gardés");
    });
    try { zoneOn = localStorage.getItem(ZONE_KEY) === "1"; } catch { /* sans stockage : décoché */ }
    $("#dessus-zone").checked = zoneOn;
    $("#dessus-zone").addEventListener("change", (event) => {
      zoneOn = event.target.checked;
      try { localStorage.setItem(ZONE_KEY, zoneOn ? "1" : "0"); } catch { /* pour cette page seulement */ }
      cancelStart();  // le départ a été pris sur l'autre image
      redo("Zone mesurable");
    });
    // « Sol plat » : choix retenu ; la vue est refaite sur le sol plat, ou le relief relu s'il est décoché
    try { flatOption = localStorage.getItem(FLAT_KEY) === "1"; } catch { /* sans stockage : décoché */ }
    showFlatBox(null);
    $("#dessus-plat").addEventListener("change", (event) => {
      flatOption = event.target.checked;
      try { localStorage.setItem(FLAT_KEY, flatOption ? "1" : "0"); } catch { /* pour cette page seulement */ }
      cancelStart();  // le départ a été pris sur l'autre sol
      if (!shown) return;
      if (flatGround(shown.pose)) {
        if (shown.terrain === flatDeck) return;
        dropTerrain(shown);
        redo("Sol plat");
      } else if (shown.terrain === flatDeck) {
        shown.waitMessage = "Relief";
        rereadTerrain(shown);
      }
    });
    // État de Bird Eye (sous-titre de sa fiche, onglet Informations) : toujours déplié ; l'interrupteur « Afficher les informations » n'est plus
    // proposé (élément gardé, caché et coché) mais, décoché, il replierait encore l'état
    const stateSwitch = $("#dessus-infos");
    const foldState = (folded) => {
      $("#dessus-etat").classList.toggle("replie", folded);
      $("#dessus-resume").classList.toggle("replie", folded);
      stateSwitch.checked = !folded;
    };
    foldState(false);
    stateSwitch.addEventListener("change", () => foldState(!stateSwitch.checked));
    $("#dessus-replier").addEventListener("click", (event) => {
      const folded = $("#dessus-reglages").classList.toggle("replie");
      event.currentTarget.setAttribute("aria-expanded", String(!folded));
      event.currentTarget.textContent = folded ? "▾" : "▴";
      event.currentTarget.title = folded ? "Déplier les réglages" : "Replier les réglages";
    });
    $("#dessus-verticales").addEventListener("change", (event) => {
      verticalsOn = event.target.checked;
      cancelStart();  // le départ a été pris sur l'autre image
      redo("Verticales");
    });
    $("#dessus-voisines").addEventListener("change", (event) => {
      neighboursOn = event.target.checked;
      if (shown) applySettings(shown.sequence, shown.pic);  // tangage lu sur les raccords : seulement avec les voisines
      if (shown) loadNeighbours(abort.signal);
      cancelStart();  // le départ a été pris sur l'autre image
      redo(event.target.checked ? "Masquage du véhicule" : "");
    });
    $("#dessus-sans-cache").addEventListener("change", (event) => {
      noCache = event.target.checked;
      if (!noCache || !shown) return;
      const { photo, pose, features } = shown;  // vue refaite sans rien de retenu
      abort?.abort();
      removeImage();
      forget(shown);
      shown = null;
      clearCache();
      update(photo, pose, features);
    });
    $("#dessus-fine").addEventListener("change", (event) => {
      fine = event.target.checked;
      redo("Haute résolution");
    });
    CalageOrtho.setup($("#calage-ortho-barre"), {
      getContext: () => {
        if (!shown?.corners || shown.silent) return null;
        const layers = readyLayers();
        if (!layers[0]?.pose?.groundTilt) return null;
        return {
          map,
          pose: shown.pose,
          layers,
          axis: roadAxis(layers),
          shift: shiftOf(),
          height: layers[0].pose.height,
          rollOffset,
          pitchOffset,
          manualPitch,
          pitchForced,
          autoPitch: autoPitch(shown.sequence, shown.pic),
          toLocal,
          toLonLat,
          limit: ROLL_PITCH_LIMIT,
        };
      },
      onPreview: (params) => previewTilt(params),
      onApply: ({ rollOffset: r, manualPitch: mp, pitchForced: pf }) => {
        if (map.getLayer(IMAGE_ID)) map.setPaintProperty(IMAGE_ID, "raster-opacity", 1);
        rollOffset = r;
        manualPitch = mp;
        pitchForced = pf;
        keepSettings();
        if (shown) {
          applySettings(shown.sequence, shown.pic);
          redo("Calage orthophoto");
        }
      },
      onCancel: (saved) => {
        if (map.getLayer(IMAGE_ID)) map.setPaintProperty(IMAGE_ID, "raster-opacity", 1);
        if (saved) {
          rollOffset = saved.rollOffset;
          manualPitch = saved.manualPitch;
          pitchForced = saved.pitchForced;
          keepSettings();
          if (shown) applySettings(shown.sequence, shown.pic);
        }
        if (!closingPhoto && shown?.panos.has(shown.pic) && !shown.silent) showImage();
      },
    });
    $("#dessus-caler-ortho").addEventListener("click", () => CalageOrtho.open());
  }

  /** Outil de la mesure sur la carte : « longueur » (deux clics) ou « surface » (contour, refermé en recliquant le dernier
   * point ou le premier). Le tracé en cours est abandonné. */
  function setTool(name) {
    tool = name;
    trace = [];
    drawTrace();
  }

  /** Clic sur la carte en mesure. Longueur : départ, puis arrivée, rend { kind, a, b ([lon, lat]), length, error (m, null
   * hors de la vue), photos }. Surface : sommets, rend { kind, ring } au clic sur le dernier ou le premier sommet (≥ 3 posés).
   * Sinon null (point posé, ou refusé : arrivée sur le départ, sommet sur le précédent). */
  function addPoint(lngLat) {
    if (CalageOrtho.active()) return null;
    const point = [lngLat.lng, lngLat.lat], here = map.project(point);
    const near = (q) => Math.hypot(here.x - map.project(q).x, here.y - map.project(q).y) < CLOSE_PX;
    if (tool === "surface") {
      if (trace.length >= 3 && (near(trace[0]) || near(trace[trace.length - 1]))) {
        const done = { kind: "surface", ring: trace };
        trace = [];
        drawTrace();
        return done;
      }
      if (trace.length && near(trace[trace.length - 1])) return null;
      trace.push(point);
      drawTrace();
      return null;
    }
    if (!trace.length) {
      trace = [point];
      drawTrace();
      return null;
    }
    const done = { kind: "longueur", a: trace[0], b: point, ...lengthTo(point) };
    if (done.length < MIN_LENGTH) return null;  // second clic au même endroit : départ gardé
    trace = [];
    drawTrace();
    return done;
  }

  /** Tracé en cours retiré : en entier (Échap, image changée), ou son dernier point seul (all faux : Effacer, Ctrl+Z). Faux s'il
   * n'y en avait pas. */
  function cancelStart(all = true) {
    if (!trace.length) return false;
    trace = all ? [] : trace.slice(0, -1);
    drawTrace();
    return true;
  }

  let closingPhoto = false;
  function closeCalageForChange() {
    if (!CalageOrtho.active()) return;
    closingPhoto = true;
    try { CalageOrtho.close(false); } finally { closingPhoto = false; }
  }

  /** Image retirée de la carte ; la vue (photos, calculs) reste. */
  function removeImage() {
    closeCalageForChange();
    const orthoBtn = $("#dessus-caler-ortho");
    if (orthoBtn) orthoBtn.disabled = true;
    if (map.getLayer(IMAGE_ID)) map.removeLayer(IMAGE_ID);
    if (map.getSource(IMAGE_ID)) map.removeSource(IMAGE_ID);
  }
  /** Vue jetée : image et photos libérées (mémoire graphique). */
  function forget(view) {
    stopWait(view);
    if (!gl || !view) return;
    view.panos.forEach((pano) => gl.deleteTexture(pano.texture));
    for (const r of view.joins?.results || []) {
      if (r?.bend && bendTextures.has(r.bend)) {
        gl.deleteTexture(bendTextures.get(r.bend));
        bendTextures.delete(r.bend);
      }
    }
  }
  // Bird Eye éteinte : la dernière vue gardée (photos, terrain, hauteur, raccords, position) pour la rallumer sur la même
  // photo sans rien refaire, le temps de la session ; jetée dès qu'une autre photo est montrée
  let parked = null;
  // Calculs des photos déjà vues dans la session (photo -> terrain, hauteur lue, raccords, position), repris en y revenant ; les photos
  // elles-mêmes sont relues (mémoire graphique). Raccords : gardés pour les mêmes réglages et voisines (voir joinKey)
  const computed = new Map(), COMPUTED_MAX = 200;
  let noCache = false;  // « Sans cache (essais) » : tout est recalculé à chaque photo montrée, même déjà vue
  /** Oublie ce que Bird Eye a retenu : navigateur (sauf les réglages faits à la main) et session. */
  function clearCache() {
    try {
      for (const key of Object.keys(localStorage))
        if (key.startsWith("web-measures/dessus-") && key !== SETTINGS_KEY) localStorage.removeItem(key);
    } catch { /* sans stockage : rien à vider */ }
    outlines.clear();
    computed.clear();
    forget(parked);
    parked = null;
  }
  function remember(view) {
    if (!view?.panos.has(view.pic)) return;  // photo et terrain pas encore lus
    computed.delete(view.pic);
    computed.set(view.pic, {
      terrain: view.terrain, wideTerrain: view.wideTerrain === "reading" ? undefined : view.wideTerrain,
      terrainFailed: view.terrainFailed, estimated: view.estimated && !view.estimating,
      joins: view.joins, joinText: view.joinText, shift: view.shift, calage: view.calage,
      located: view.located, locatedWith: view.locatedWith, placed: view.placed, lateral: view.lateral,
    });
    if (computed.size > COMPUTED_MAX) computed.delete(computed.keys().next().value);  // la plus ancienne
  }

  // Hauteurs de caméra lues sur le décalage entre photos (estimateHeight), retenues par photo dans le navigateur ; la médiane
  // sert à toute la séquence, même vue photo seule, avant l'altitude RTK moins le sol LiDAR (giratoire b47b4351 : 1,94 m par le
  // décalage contre 2,06 m par le RTK sur 15 photos, largeur mesurée sur le terrain conforme à environ 1,90 m)
  const PARALLAX_KEY = "web-measures/dessus-parallaxes";
  const readParallax = () => {
    try { return JSON.parse(localStorage.getItem(PARALLAX_KEY)) || {}; } catch { return {}; }
  };
  /** Hauteur de la séquence lue entre photos (médiane), ou null. */
  const sequenceParallax = (sequence) => median(Object.values(readParallax()[sequence] || {}).flat()) ?? null;
  const parallaxCount = (sequence) => Object.keys(readParallax()[sequence] || {}).length;
  // Photos du CD21 (pose.fleet) : imajbox sur sangle, trois véhicules (Renault Clio 5 blanche 1,93 m, Renault Captur bleu et bicolore 2,07 m : la hauteur suit le véhicule, #75). Hauteurs lues entre
  // photos sur 36 vues (08/11/2026) : 1,90 à 1,95 m du 28/05 au 23/06/2025, 2,05 à 2,07 m le 03/07 (2,15 le 07/07 ; dispersé en
  // octobre, 2,04 à 2,34 m) ; l'altitude RTK moins le sol reste vers 2,05-2,10 m tout du long (antenne fixe, caméra plus basse
  // sur la Renault Clio 5). La séquence prend la hauteur de véhicule la plus proche de sa hauteur lue, même par la seule inclinaison de
  // la route (verticales et route concordent au cm près là où les deux existent). Depuis le 13/11/2026, la hauteur vient
  // d'abord de la date de prise de vue (pose.mount, profil de campagne de py/web_profils.py) : la hauteur lue se joue à quelques cm du seuil de
  // 2,00 m (f2a245d0-aeea-4249-ba9c-fad83b442a23, 07/07/2025 : 2,03 ou 1,98 m selon le terrain) ; lue entre photos
  // seulement hors campagne connue.
  // Hauteurs mesurées sur les véhicules : non disponibles (prises de vue faites par un prestataire), piste abandonnée le 13/11/2026
  // Les hauteurs possibles viennent de la pose (pose.mounts : hauteurs des profils du CD21 de py/web_profils.py, triées ; pose.mount_sigma :
  // leur incertitude), jamais recopiées ici ; seuls les contours (OUTLINES) sont indexés par hauteur
  const mountOf = (h) => shown.pose.mounts.reduce((a, b) => (Math.abs(b - h) < Math.abs(a - h) ? b : a));

  /** Inclinaison par la route, pour le message d'état : part du dévers prise en roulis, défaut de la caméra, virage,
   * tangage (réglé à la main, ou lu : auto), roulis propre à la séquence, puis l'incertitude. */
  function roadTiltText(main, auto) {
    const notes = [`roulis à ${Math.round(rollShareOf(main) * 100)} % du dévers`];
    if (rollOffset) notes.push(`roulis réglé à la main ${rollText(rollOffset)}`);
    if (main.roll_defect) notes.push(`${number(main.roll_defect, 1)}° de défaut de la caméra (campagne)`);
    if (LEAN * (shown.lateral || 0) >= 0.5) notes.push(`virage : véhicule penché jusqu'à ${number(LEAN * shown.lateral, 1)}°`);
    if (pitchOffset || pitchManual || auto) {
      const how = pitchManual ? ` réglé à la main${pitchForced ? " (forcé)" : ""}` : auto ? ` ${auto.text}` : main.pitch_default ? " de la campagne (profil)" : "";
      notes.push(`tangage ${pitchOffset > 0 ? "+" : ""}${number(pitchOffset, 1)}°${how}`);
    }
    if (readSettings()[shown.sequence]?.rollDeg !== undefined && rollOffset !== DEFAULT_ROLL) notes.push("roulis de la séquence");
    return `inclinaison de la route (${notes.join(", ")}), ±${number(main.sigma, 1)}°`;
  }

  /** D'où vient la hauteur de caméra, pour la ligne « Hauteur » de l'étiquette : { label, rtk } (rtk : la hauteur est un écart RTK − sol,
   * donc pas répétée à part) ; parallax : hauteur lue entre photos, ou null. */
  function heightOrigin(parallax) {
    const vehicle = shown.pose.profile?.vehicle;
    const source = shown.pose.height_source;
    if (source === "calée") return { label: "calée pour la séquence", rtk: false };
    if (shown.pose.fleet && shown.pose.mount) return { label: vehicle || `véhicule du CD21 (${number(shown.pose.mount, 2)} m)`, rtk: false };
    if (parallax && shown.pose.fleet) return { label: `hauteur de véhicule du CD21 la plus proche (${number(mountOf(parallax), 2)} m)`, rtk: false };
    if (parallax) {
      const n = parallaxCount(shown.sequence);
      return { label: `parallaxe : décalage entre photos${n > 1 ? `, médiane de ${n} photos de la séquence` : ""}`, rtk: false };
    }
    if (shown.sequenceHeight) return { label: `écart RTK − sol LiDAR, médiane de ${shown.sequenceHeight.count} photos de la séquence`, rtk: true };
    return source === "altitude GPS" ? { label: "écart RTK − sol LiDAR de la photo", rtk: true } : { label: "réglage", rtk: false };
  }
  /** Arguments de heightLine pour la photo affichée : hauteur retenue, origine, hauteur lue entre photos (si elle n'est pas la hauteur
   * retenue : parallaxe sans monture), écart RTK − sol de la photo (s'il n'est pas la hauteur retenue). */
  function heightInfoOf(height, parallax) {
    const origin = heightOrigin(parallax), retained = !shown.pose.mount && !shown.pose.fleet && parallax && shown.pose.height_source !== "calée";
    return [height, origin.label, parallax && !retained ? parallax : null, origin.rtk ? null : shown.pose.rtk_height ?? null];
  }
  /** Ce que la vue du dessus applique à la photo affichée, annoncé à la page (Dessus.onTilt, App.birdeye_tilt_set) pour que la
   * droite de « Largeur dans la visionneuse » mesure comme elle : inclinaison tirée de la route (groundTilt ; avec les verticales
   * de la photo, up absent : la droite lit les mêmes ; manual : tangage ou part du dévers réglés à la main), hauteur de la couche
   * (monture, parallaxe ou RTK : layerOf) et son incertitude, terrain lissé sous la caméra (maillage du LiDAR HD, en m depuis son
   * centre, lignes du sud au nord ; ref : sol sous la caméra, plan de la route) ; null sans rien de tout cela. Annoncé seulement si
   * cela a changé. */
  let tiltListener = null, tiltAnnounced = new Map();
  function announceTilt(layer) {
    if (!tiltListener) return;
    const main = layer.pose, terrain = onLidar(shown) ? shown.terrain : null;
    const ground = terrain ? {
      lon: shown.pose.lon, lat: shown.pose.lat, n: meshSide(terrain), step: STEP,
      z: Array.from(terrain, (v) => Math.round((v - terrain[(terrain.length - 1) / 2]) * 1000) / 1000),
      ref: Math.round(groundLevel(levelOf(terrain), layer.at, main.heading) * 1000) / 1000,
    } : null;
    // Route : l'inclinaison tirée de la route, annoncée AUSSI quand les verticales priment (up : null), comme témoin indépendant
    // pour l'indicateur de confiance de l'inclinaison (Calibration.tilt_confidence) ; sans effet sur les mesures ni la droite
    const route = main.groundTilt ? { up: main.up, sigma: main.sigma } : terrain && onLidar(shown) ? {
      up: groundUp(levelOf(terrain), layer.at, main.heading, rollShareOf(main), pitchFor(main.pic), (main.roll_defect || 0) + rollOffset),
      sigma: Math.hypot(GROUND_SIGMA, LEAN * (shown.lateral || 0)),
    } : null;
    // Tangage lu sur les raccords de la photo (learnPitch : voisines devant et derrière recalées), tel que la vue l'applique : annoncé pour
    // que les mesures le prennent aussi (rang 3 bis de Calibration.tilt, py/web_pose.py _seam_tilt) ; absent si réglé à la main, sans voisines
    // ou sans lecture. Relatif à la route : la pente LiDAR HD s'y ajoute, comme dans groundUp.
    const read = withNeighbours() && !pitchManual && terrain ? photoPitch(shown.sequence, main.pic) : undefined;
    const tilt = {
      up: main.groundTilt ? main.up : null, sigma: main.sigma, manual: Boolean(main.groundTilt) && (pitchManual || rollOffset !== DEFAULT_ROLL),
      height: main.height, height_sigma: main.height_sigma, ground, flat: flatGround(shown.pose), route,
      route_manual: pitchManual || rollOffset !== DEFAULT_ROLL,
      pitch_read: read === undefined ? null : Math.round(read * 20) / 20,
    };
    const text = JSON.stringify(tilt);
    if (tiltAnnounced.get(main.pic) === text) return;
    tiltAnnounced.set(main.pic, text);
    tiltListener(main.pic, text);
  }
  /** Calage de la photo (même chose que la vue Bird Eye, sans l'afficher : update(…, silent)) : { ok } une fois fait, undefined avant.
   * Fait aussi par la vue allumée ; gardé avec ce que la vue retient d'une photo (computed), la photo reprise sans rien refaire. */
  const calibrated = (pic) => (shown?.pic === pic ? shown : parked?.pic === pic ? parked : computed.get(pic))?.calage;
  let calageListener = null;  // (pic, ok, final) : photo affichée calée (Dessus.onCalibrated) ; final faux : première lecture, raffinement en cours
  const displayed = document.createElement("canvas");  // image montrée sur la carte (source « canvas »), réutilisée à chaque affichage
  let drawn = 0;  // nombre d'affichages de l'image (essais : image refaite ou non)
  function drawDisplayed(layers, size) {
    const axis = roadAxis(layers);
    const zone = zoneOn ? zoneRect(layers) : null;  // rectangle net de la zone mesurable : image affichée seulement, sans la bande de ±8 m
    const band = edgesOn || zone ? null : [...axis, 1e6, BEST.wide];
    const canvas = withNeighbours() ? renderBlended(layers, shown.terrain, layers[0].pose, band, size, zone)
      : render(layers, shown.terrain, layers[0].pose, band, size, 0, null, REACH, zone);
    // Image copiée dans le canevas d'affichage (un seul, réutilisé), source « canvas » de la carte : aucun encodage PNG
    if (displayed.width !== canvas.width || displayed.height !== canvas.height) [displayed.width, displayed.height] = [canvas.width, canvas.height];
    const g = displayed.getContext("2d");
    g.clearRect(0, 0, displayed.width, displayed.height);
    g.drawImage(canvas, 0, 0);
  }

  /** Aperçu direct du roulis et du tangage pendant le calage sur l'orthophoto (sans relancer raccords, position ni attente). */
  function previewTilt({ rollOffset: r, pitchOffset: p, manualPitch: mp, pitchForced: pf, opacity, fast }) {
    if (!shown || shown.silent) return;
    rollOffset = r;
    manualPitch = mp;
    pitchForced = pf;
    const auto = autoPitch(shown.sequence, shown.pic);
    pitchManual = manualPitch !== undefined && (pitchForced || !auto);
    pitchOffset = p !== undefined ? p : (pitchManual ? manualPitch : auto ? auto.pitch : pitchDefaultOf(shown.pose));
    showRoll();
    showPitch();
    const layers = readyLayers();
    if (!layers.length) return;
    drawDisplayed(layers, fast ? 512 : SIZE);
    const source = map.getSource(IMAGE_ID);
    if (source) {
      source.play();
      source.pause();
      map.triggerRepaint();
    }
    if (opacity !== undefined && map.getLayer(IMAGE_ID)) {
      map.setPaintProperty(IMAGE_ID, "raster-opacity", opacity);
    }
  }

  async function showImage() {
    wait(shown, shown.waitMessage);  // calcul relancé par un réglage : attente à son nom ; en cours : la même
    delete shown.waitMessage;
    placeFor(shown);
    shown.joinKeyNow = joinKey();  // recalage des raccords valable pour ces réglages seulement
    const layers = readyLayers(), pose = shown.pose;
    announceTilt(layers[0]);
    showShare(layers[0]);
    // roulis et tangage : seulement pour l'inclinaison tirée de la route (pas de verticales lues, terrain LiDAR)
    $("#dessus-devers").disabled = $("#dessus-tangage-force").disabled = !layers[0].pose.groundTilt;
    // tangage lu : il prime
    $("#dessus-tangage").disabled = !layers[0].pose.groundTilt;  // jamais grisée sinon : elle montre la valeur en usage, la toucher passe à la main
    showHand();
    $("#dessus-verticales").disabled = !(pose.up && shown.terrain);  // verticales lues, route pour les remplacer
    // découpée à ±8 m de l'axe de la route (BEST.wide, sauf « Bords gardés »), bords parallèles à la route ; fondue
    // aux raccords avec les voisines (« Véhicule masqué »)
    if (!shown.silent) {
      drawDisplayed(layers, fine ? FINE_SIZE : SHOWN_SIZE);
      // Sous les mesures de la page (source « mesures », src/carte.js) et le tracé en cours ; le reste de la carte reste dessous
      const below = map.getStyle().layers.find((l) => l.source === "mesures" || l.id === LINE_ID)?.id;
      const [de, dn] = shiftOf(), placed = (e, n) => toLonLat(e + de, n + dn, pose);
      const coordinates = [[-REACH, REACH], [REACH, REACH], [REACH, -REACH], [-REACH, -REACH]].map(([e, n]) => placed(e, n));
      shown.corners = coordinates;  // pour l'export géoréférencé (exportView), avec les pixels du canevas d'affichage
      drawn++;
      const source = map.getSource(IMAGE_ID);
      if (source) {
        source.setCoordinates(coordinates);
        source.play();  // play() puis pause() : le canevas est relu une fois dans la texture de la carte
        source.pause();
        map.triggerRepaint();
      } else {
        map.addSource(IMAGE_ID, { type: "canvas", canvas: displayed, coordinates, animate: false });
        map.addLayer({ id: IMAGE_ID, type: "raster", source: IMAGE_ID, paint: { "raster-fade-duration": 0 } }, below);
      }
    }
    if (!layers[0]?.pose?.groundTilt && CalageOrtho.active()) closeCalageForChange();
    $("#dessus-caler-ortho").disabled = !(shown?.corners && !shown.silent && layers[0]?.pose?.groundTilt);
    if (shown.relief === undefined && !flatGround(pose)) {  // diagnostic du relief, lu une fois par photo (grille déjà en mémoire)
      const mine = shown;
      mine.relief = null;
      readRelief(pose).catch(() => null).then((relief) => { if (shown === mine && relief) { mine.relief = relief; say(etat, etatResult); } });
    }
    const flat = pose.flat ? `pont à moins de ${number(pose.flat_radius, 0)} m` : flatOption ? "option" : shown.terrainFailed ? "service d'altitude injoignable"
      : "pas de LiDAR HD ici";
    const place = onLidar(shown) ? "Terrain LiDAR HD" : `Sol supposé plat (${flat})`;
    const parallax = withNeighbours() ? shown.height : null;
    const auto = pitchManual ? null : autoPitch(shown.sequence, shown.pic);
    // lignes : faute de tangage lu sur les raccords de la photo, une fois les raccords faits (ou impossibles)
    const joinsDone = !withNeighbours() || (!busy() && (layers.length < 2 || shown.joins?.key === shown.joinKeyNow));
    const linesPending = !pitchManual && !pose.pending && layers[0].pose.groundTilt && joinsDone
      && (withNeighbours() ? photoPitch(shown.sequence, shown.pic) : undefined) === undefined
      && shown.linesAt !== pitchOffset && (shown.linePasses || 0) <= PITCH_PASSES;
    // Message d'état : terrain, photos, inclinaison, hauteur de caméra, puis ce qui est encore en cours
    const tilt = pose.pending ? "inclinaison en calcul" : layers[0].pose.groundTilt ? roadTiltText(layers[0].pose, auto)
      : `${pose.up ? "inclinaison" : "sans inclinaison,"} ±${number(pose.sigma, 1)}°`;
    const others = shown.terrain || !withNeighbours() ? 0 : pose.neighbours.filter((p) => !p.up && !p.pending).length;
    // Contour et photos voisines seulement avec « Véhicule masqué » ; l'inclinaison de la photo passe avant les voisines (sans texte
    // dans le panneau : « inclinaison en calcul » y est déjà en tête)
    const step = linesPending ? "tangage" : shown.estimating ? "hauteur" : shown.joining ? "raccords" : shown.locating ? "position"
      : withNeighbours() && outlines.get(shown.sequence) === "reading" ? "contour" : pose.pending ? "inclinaison"
      : withNeighbours() && busy() ? "voisines" : "";
    const progress = PROGRESS_TEXT[step] || "";
    const head = `${place}, ${layers.length} photo${layers.length > 1 ? "s" : ""}, ${tilt}`
      + `${others ? ` (${others} voisine${others > 1 ? "s" : ""} sans inclinaison)` : ""}`
      + `, caméra à ${number(layers[0].pose.height, 2)} m`;
    shown.heightInfo = heightInfoOf(layers[0].pose.height, parallax);  // détail et comparaison : ligne « Hauteur » de l'étiquette (say)
    const joins = withNeighbours() && shown.joinText && shown.joins?.key === shown.joinKeyNow ? shown.joinText : "";
    if (!shown.silent) {
      say([head, joins, locatedText(), progress].filter(Boolean).join(" ; "),
        { progress });
    }
    // étape de l'attente : ce qui est encore en cours, avec les libellés de la pastille (WAIT_STEPS)
    if (step) shown.attente?.etape(WAIT_STEPS[step]);
    // Calage sans affichage : l'inclinaison de la première lecture des lignes suffit à « Largeur dans la visionneuse », qui affiche
    // sa largeur sans attendre le raffinement du tangage (passes suivantes) ; la page est avertie encore à la fin (final)
    if (linesPending && shown.silent && !shown.calage && (shown.linePasses || 0) >= 1 && !pose.pending
      && (layers[0].pose.groundTilt || layers[0].pose.up)) {
      shown.calage = { ok: true };
      calageListener?.(shown.pic, true, false);
    }
    if (linesPending) learnLines();
    else if (withPosition() && shown.located === undefined && !shown.locating && !pose.pending) locate();  // la principale suffit
    else if (!busy() && withNeighbours() && !shown.estimated) measureHeight();
    else if (!busy() && withNeighbours() && layers.length > 1 && shown.joins?.key !== shown.joinKeyNow) alignJoins();
    else if (!progress && !pose.pending) {  // plus rien en cours : vue finie, avec ses raffinements (coche de l'attente)
      stopWait(shown, "ok");  // coche de l'attente ; calage fait (ok : inclinaison de la photo connue, route ou verticales)
      shown.calage = { ok: Boolean(layers[0].pose.groundTilt || layers[0].pose.up) };
      calageListener?.(shown.pic, shown.calage.ok, true);
    }
  }

  /** Écart en travers de la photo principale à l'orthophoto (profils en travers, voir orthoShift), sans toucher au
   * tangage : la vue s'y pose au-delà de SHIFT_MIN (voir shiftOf). */
  async function locate() {
    const mine = shown, [main] = readyLayers();
    mine.locating = true;
    mine.locatedWith = withNeighbours();
    say("Position sur l'orthophoto en cours");
    try {
      const ortho = await readOrtho(mine.pose, abort.signal);
      if (shown !== mine) return;
      const found = orthoShift(readView(main, mine.terrain, mine.pose), ortho, roadHeading(ortho, mine.pose.heading));
      if (found) mine.shift = [-found.shift * found.us[0], -found.shift * found.us[1]];
      mine.located = found ? Math.abs(found.shift) : null;
    } catch {
      if (abort.signal.aborted) return;
      mine.located = null;  // orthophoto injoignable : position GPS gardée
    } finally {
      mine.locating = false;
    }
    if (shown !== mine) return;
    if (withPosition() && mine.located > SHIFT_MIN) cancelStart();  // départ pris sur l'image avant décalage
    await showImage();
  }
  /** Bilan de la position pour la barre d'état. */
  const locatedText = () => (!withPosition() || shown.located === undefined ? ""
    : shown.located === null ? "position GPS gardée (profil de la chaussée sans accord avec l'orthophoto)"
    : Math.hypot(...shown.shift) > SHIFT_MIN ? `position calée sur l'orthophoto (décalage ${number(Math.hypot(...shown.shift), 2)} m)`
    : `position GPS gardée (écart à l'orthophoto ${number(Math.hypot(...shown.shift), 2)} m)`);

  /** Hauteur de caméra de la séquence, lue une fois toutes les photos prêtes, puis image refaite. */
  async function measureHeight() {
    const mine = shown;
    mine.estimated = mine.estimating = true;
    say("Hauteur de caméra en calcul");
    await new Promise((resolve) => setTimeout(resolve));  // l'image déjà faite s'affiche d'abord
    if (shown !== mine) return;
    const [main, ...others] = readyLayers(), flat = (l) => ({ ...l, pose: { ...l.pose, groundTilt: false } });
    // CD21 : sans verticales, la hauteur lue avec l'inclinaison de la route suffit à choisir la monture
    const found = estimateHeight(main, others, mine.terrain)
      || (main.pose.fleet && main.pose.up ? estimateHeight(flat(main), others.map(flat), mine.terrain) : null);
    if (found?.length) {
      const all = readParallax(), kept = all[mine.sequence] || {};
      kept[main.pose.pic] = found.map((h) => Math.round(h * 1000) / 1000);
      const pics = Object.keys(kept);
      if (pics.length > 60) delete kept[pics[0]];  // les plus anciennes d'abord
      all[mine.sequence] = kept;
      try { localStorage.setItem(PARALLAX_KEY, JSON.stringify(all)); } catch { /* sans stockage : pour cette page seulement */ }
      mine.parallax = found;
    }
    mine.height = sequenceParallax(mine.sequence) ?? median(mine.parallax || []) ?? null;
    mine.estimating = false;
    await showImage();
  }

  /** Lance la lecture des photos voisines dont l'inclinaison est connue (inutile de les charger avant), à portée. */
  function loadNeighbours(signal) {
    const mine = shown;
    if (!withNeighbours()) return;
    readSequenceOutline(mine, signal);
    const candidates = [
      ...mine.pose.neighbours.map((pose) => [pose, true]),
      ...(flatGround(mine.pose) ? [] : (mine.pose.far || []).map((pose) => [pose, false])),
    ];
    for (const [pose, isNear] of candidates) {
      const feature = (mine.features || []).find((f) => f.id === pose.pic);
      if (!feature || pose.pending || mine.panos.has(pose.pic) || mine.loading.has(pose.pic)
          || Math.hypot(...toLocal(pose.lon, pose.lat, mine.pose)) > REACH) continue;
      mine.loading.add(pose.pic);
      const tiles = tilesOf(feature);
      loadPano(tiles, Math.min(NEAR_LIMIT, context().getParameter(gl.MAX_TEXTURE_SIZE)), signal).then((part) => {
        if (shown !== mine) { part.canvas.width = 0; return; }
        mine.panos.set(pose.pic, panoTexture(part));
      }).catch((error) => {
        if (!signal.aborted) console.warn("Photo voisine de la vue du dessus :", error);
      }).finally(() => {
        mine.loading.delete(pose.pic);
        if (shown === mine && mine.panos.has(mine.pic) && (isNear || !busy())) showImage();
      });
    }
  }

  const outlines = new Map();  // séquence -> contour du véhicule lu (readOutline), null s'il n'a pas pu l'être, "reading"
  /** Contour du véhicule de la séquence de mine : gardé dans ce navigateur, sinon lu (une fois), puis vue refaite. */
  function readSequenceOutline(mine, signal) {
    const sequence = mine.sequence;
    if (!mine.pose.fleet || outlines.has(sequence)) return;
    let saved;
    try { saved = JSON.parse(localStorage.getItem(OUTLINES_KEY))?.[sequence]; } catch { /* stockage absent ou illisible */ }
    if (saved) { outlines.set(sequence, saved); return; }
    outlines.set(sequence, "reading");
    readOutline(mine.photo, signal, VEHICLE_OUTLINES[mine.pose.profile?.outline]).then((outline) => {
      outlines.set(sequence, outline);
      if (outline) {
        try {
          const all = JSON.parse(localStorage.getItem(OUTLINES_KEY)) || {};
          localStorage.setItem(OUTLINES_KEY, JSON.stringify({ ...all, [sequence]: outline }));
        } catch { /* sans stockage : pour cette page seulement */ }
      }
    }).catch((error) => {
      if (signal.aborted) outlines.delete(sequence);  // repris à la prochaine vue
      else { outlines.set(sequence, null); console.warn("Contour du véhicule :", error); }
    }).finally(() => { if (shown?.sequence === sequence && shown.panos.has(shown.pic)) showImage(); });
  }

  /** Vue gardée (parked) remise : les calculs qu'elle avait en cours, interrompus, sont à refaire. */
  function resume() {
    shown = parked;
    parked = null;
    abort = new AbortController();
    if (shown.estimating) shown.estimated = shown.estimating = false;
    shown.joining = shown.locating = false;
    applySettings(shown.sequence, shown.pic);
  }

  /** Position calée faite avec l'autre état de « Véhicule masqué » (tangage, hauteur lus ou non avec les voisines) : mise de
   * côté, celle de cet état reprise, sinon refaite. */
  function placeFor(view) {
    if (view.located === undefined || view.locatedWith === withNeighbours()) return;
    view.placed = { ...view.placed, [view.locatedWith]: { located: view.located, shift: view.shift, locatedWith: view.locatedWith } };
    Object.assign(view, view.placed[withNeighbours()] || { located: undefined, shift: undefined, locatedWith: withNeighbours() });
  }

  /** Photo à montrer (fiche STAC, pose avec ses voisines et fiches des voisines, null s'il faut encore les lire ; photo null
   * pour tout retirer), à chaque changement : ne refait que ce qui a changé. */
  /** Photo à moins de 15 m d'un pont (pose.flat, par le cœur) : le MNT LiDAR HD n'y donne pas le sol vu (tablier retiré, fond de vallée). Tablier plan et horizontal (deck) : inclinaison par la route (tangage de la séquence et défaut de roulis de la
   * campagne seulement), hauteur entre photos, raccords et position refaits sur lui. Essai du 13/11/2026 : brèche du LiDAR
   * comblée au niveau de la route plutôt que tablier plat, sans gain (f2a245d0-aeea-4249-ba9c-fad83b442a23 : 0,487 m
   * contre 0,477 ; 7dcdccf9-3c52-4c54-bc5b-de72740a7967, petit pont
   * en maçonnerie : passage coupé contre 0,455 m), retiré. */
  let flatDeck = null;
  const deck = () => (flatDeck ??= new Array((2 * REACH / STEP + 1) ** 2).fill(0));  // maillage de readTerrain, à plat
  const onLidar = (view) => Boolean(view.terrain) && view.terrain !== flatDeck;
  /** Sol supposé plat pour cette pose : option « Sol plat » cochée, ou pont à moins de 15 m (pose.flat, imposé par le cœur). */
  const flatGround = (pose) => flatOption || Boolean(pose?.flat);
  /** Case « Sol plat » : cochée d'office et grisée près d'un pont (affichage forcé : le choix retenu n'est pas touché), sinon
   * selon le choix retenu ; grisée sans vue du dessus allumée (src/resultats.js). */
  function showFlatBox(pose) {
    const box = $("#dessus-plat"), bridge = Boolean(pose?.flat);
    box.checked = flatOption || bridge;
    box.closest("label").title = bridge ? `Pont à moins de ${number(pose.flat_radius, 0)} m : sol plat imposé` : FLAT_TITLE;
    if (bridge) box.disabled = true;
  }
  /** Terrain relu (LiDAR HD / RGE ALTI, grille brute en mémoire) pour une vue posée sur le sol plat qui n'a plus à l'être
   * (emprise d'un pont arrivée après le terrain, option « Sol plat » décochée) ; vue refaite dessus. */
  function rereadTerrain(mine) {
    const pose = mine.pose;
    mine.terrainFailed = false;
    readTerrain(pose, abort.signal).catch(() => null).then((terrain) => {
      if (shown !== mine || flatGround(mine.pose)) return;
      if (mine.pose !== pose && JSON.stringify(mine.pose.deck || []) !== JSON.stringify(pose.deck || [])) return rereadTerrain(mine);
      if (!terrain) mine.terrainFailed = true;
      Object.assign(mine, { terrain: terrain || deck(), estimated: false, joins: null, joinText: "", located: undefined, placed: undefined });
      mine.sigmaGround = onLidar(mine) ? LIDAR_SIGMA : FLAT_SIGMA;
      loadNeighbours(abort.signal);
      if (mine.panos.has(mine.pic)) showImage();
    });
  }
  function dropTerrain(view) {
    Object.assign(view,
      { terrain: deck(), sigmaGround: FLAT_SIGMA, estimated: false, joins: null, joinText: "", located: undefined, placed: undefined });
  }

  /**
   * GeoTIFF d'une image pour un SIG : Lambert 93 (EPSG:2154), RVB et transparence, compression deflate (prédicteur
   * horizontal), un seul bloc. image : ImageData ; corners : [lon, lat] des coins haut gauche, haut droit, bas droit, bas
   * gauche (comme une source image de MapLibre). Passage pixel -> Lambert 93 affine, exact aux trois premiers coins (sur
   * 30 m, l'écart de la projection à une transformation affine reste sous le millimètre). Promesse d'un Blob.
   */
  async function geotiff(image, corners, description = "") {
    const { width: w, height: h } = image, data = new Uint8Array(image.data);
    for (let row = 0; row < h; row++) {  // prédicteur 2 : chaque octet moins celui du pixel à sa gauche
      for (let k = (row + 1) * w * 4 - 1; k >= row * w * 4 + 4; k--) data[k] -= data[k - 4];
    }
    const strip = new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
    const [tl, tr, , bl] = corners.map(([lon, lat]) => Nuage.toL93(lon, lat));
    const transform = [(tr[0] - tl[0]) / w, (bl[0] - tl[0]) / h, 0, tl[0], (tr[1] - tl[1]) / w, (bl[1] - tl[1]) / h, 0, tl[1],
      0, 0, 0, 0, 0, 0, 0, 1];
    const text = [...`${description}\0`].map((c) => (c.charCodeAt(0) < 128 ? c.charCodeAt(0) : 63));  // ASCII seul (« ? » sinon)
    // [étiquette, type (2 ASCII, 3 SHORT, 4 LONG, 12 DOUBLE), valeurs], par étiquette croissante
    const tags = [[256, 4, [w]], [257, 4, [h]], [258, 3, [8, 8, 8, 8]], [259, 3, [8]], [262, 3, [2]], [270, 2, text],
      [273, 4, [0]], [277, 3, [4]], [278, 4, [h]], [279, 4, [strip.length]], [284, 3, [1]], [317, 3, [2]], [338, 3, [2]],
      [34264, 12, transform],
      // GeoKeys : modèle projeté, pixel = surface (le coin haut gauche du premier pixel en (0, 0)), Lambert 93
      [34735, 3, [1, 1, 0, 3, 1024, 0, 1, 1, 1025, 0, 1, 1, 3072, 0, 1, 2154]]];
    const bytes = { 2: 1, 3: 2, 4: 4, 12: 8 }, put = { 2: "setUint8", 3: "setUint16", 4: "setUint32", 12: "setFloat64" };
    let end = 8 + 2 + 12 * tags.length + 4;
    const places = tags.map(([, type, values]) => {
      const size = bytes[type] * values.length;
      if (size <= 4) return null;
      const at = end = Math.ceil(end / 8) * 8;
      end += size;
      return at;
    });
    const stripAt = Math.ceil(end / 8) * 8;
    tags.find(([tag]) => tag === 273)[2][0] = stripAt;
    const out = new Uint8Array(stripAt + strip.length), v = new DataView(out.buffer);
    out.set([73, 73, 42, 0, 8, 0, 0, 0]);  // « II », petit-boutiste, premier répertoire à l'octet 8
    v.setUint16(8, tags.length, true);
    tags.forEach(([tag, type, values], i) => {
      const entry = 10 + 12 * i, at = places[i] ?? entry + 8;
      v.setUint16(entry, tag, true);
      v.setUint16(entry + 2, type, true);
      v.setUint32(entry + 4, values.length, true);
      if (places[i] != null) v.setUint32(entry + 8, at, true);
      values.forEach((x, k) => v[put[type]](at + k * bytes[type], x, true));
    });
    out.set(strip, stripAt);  // répertoire suivant : 0 (déjà)
    return new Blob([out], { type: "image/tiff" });
  }

  /** Vue Bird Eye affichée en GeoTIFF (geotiff) : { blob, name }, ou null sans vue prête. Vue seule, telle que posée sur la
   * carte (position calée comprise), sans fond de carte ni mesures. */
  async function exportView() {
    const view = shown;
    if (!view?.corners) return null;
    const pixels = displayed.getContext("2d", { willReadFrequently: true }).getImageData(0, 0, displayed.width, displayed.height);
    const date = view.photo.properties?.datetime?.slice(0, 10) || "";
    const blob = await geotiff(pixels, view.corners,
      `Bird Eye, photo Panoramax ${view.pic}${date ? ` du ${date}` : ""}, ${2 * REACH} m de cote`);
    return { blob, name: `bird-eye-${view.pic.slice(0, 8)}.tif`, photo: view.photo };  // nom d'enregistrement : photoFileName (resultats.js)
  }

  // Lecture à l'avance (activation de « Largeur dans la visionneuse ») : terrain (readGrid, gardé) et panorama de la photo,
  // sans calcul de calage ; update() reprend le panorama s'il s'agit de la même photo, un seul gardé à la fois
  let prefetched = null;  // { pic, part (promesse de loadPano), abort }
  function dropPrefetch() {
    if (!prefetched) return;
    prefetched.abort.abort();
    prefetched.part.then((part) => { part.canvas.width = 0; }, () => {});
    prefetched = null;
  }
  function prefetch(photo, pose) {
    if (!photo || !pose || pose.pic !== photo.id || flatGround(pose) || shown?.pic === photo.id || prefetched?.pic === photo.id
      || computed.has(photo.id)) return;
    dropPrefetch();
    const controller = new AbortController();
    readGrid(pose, LINES_WIDE).catch(() => {});
    const tiles = tilesOf(photo);
    const part = loadPano(tiles, context().getParameter(gl.MAX_TEXTURE_SIZE), controller.signal);
    part.catch(() => {});
    prefetched = { pic: photo.id, part, abort: controller };
  }

  async function update(photo, pose, features, silent = false) {
    const key = pose && JSON.stringify([pose, (features || []).map((f) => f.id), features === null, silent]);
    if (key === (shown?.key ?? null)) return;
    if (noCache && photo && shown?.pic !== photo.id) clearCache();  // autre photo, ou la même remontrée : tout refait
    cancelStart();  // départ pris sur l'ancienne image
    if (!photo) {
      stopWait(shown);  // calculs interrompus : l'attente aussi
      abort?.abort();
      removeImage();
      if (shown?.panos.has(shown.pic)) {  // photo et terrain lus
        remember(parked);
        forget(parked);
        parked = shown;  // calculs en cours interrompus : repris au retour (voir resume)
      } else {
        forget(shown);  // rien de lu : rien à garder
      }
      shown = null;
      say("");
      return;
    }
    if (!shown && parked?.pic === photo.id) resume();
    if (shown?.pic === photo.id) {  // même photo : inclinaison, hauteur ou voisines arrivées, image refaite
      const vertical = (p) => [p, ...p.neighbours].filter((q) => q.up && !q.pending).length;
      // verticales arrivées : hauteur entre photos refaite
      if (vertical(pose) > vertical(shown.pose) && !shown.estimating) shown.estimated = false;
      const unveiled = shown.silent && !silent;  // Bird Eye allumée sur une photo déjà calée sans affichage : image à poser
      const deckChanged = onLidar(shown) && JSON.stringify(pose.deck || []) !== JSON.stringify(shown.pose.deck || []);
      Object.assign(shown, { key, pose, features, silent });
      if (silent) { closeCalageForChange(); stopWait(shown); }  // calage seul : plus de vue sur la carte
      if (deckChanged) rereadTerrain(shown);  // emprise d'un pont arrivée après le terrain : terrain relu, vue refaite dessus
      if (unveiled && withNeighbours()) shown.calage = undefined;  // voisines à lire : le calage d'affichage n'est plus fait
      showFlatBox(pose);
      if (flatGround(pose) && shown.terrain !== flatDeck) dropTerrain(shown);  // pont connu après le terrain
      if (!pose.pending) shown.sequenceHeight = sequenceHeight(photo.collection, pose);  // hauteur vérifiée arrivée après
      loadNeighbours(abort.signal);
      if (shown.panos.has(shown.pic)) await showImage();
      return;
    }
    abort?.abort();
    removeImage();
    for (const view of [shown, parked]) {
      remember(view);
      forget(view);
    }
    parked = null;
    const controller = abort = new AbortController(), { signal } = controller;
    shown = {
      photo, pic: photo.id, sequence: photo.collection, key, pose, features, silent,
      height: sequenceParallax(photo.collection), estimated: false, estimating: false,
      panos: new Map(), loading: new Set(), terrain: null, sigmaGround: FLAT_SIGMA, terrainFailed: false,
    };
    const known = computed.get(photo.id);
    if (known) Object.assign(shown, known);  // déjà vue : terrain, raccords, position et calage repris
    tiltAnnounced.delete(photo.id);  // inclinaison annoncée de nouveau (App.birdeye_tilt_set la garde par photo, 20 au plus)
    showFlatBox(pose);
    if (flatGround(pose) && shown.terrain !== flatDeck) dropTerrain(shown);
    else if (!flatGround(pose) && shown.terrain === flatDeck) Object.assign(shown, { terrain: null, joins: null, estimated: false });  // reprise d'une vue plate (option décochée depuis)
    applySettings(photo.collection, photo.id);
    shown.sequenceHeight = pose.pending ? null : sequenceHeight(photo.collection, pose);
    const mine = shown;
    verticalsOn = $("#dessus-verticales").checked = false;  // route d'abord ; verticales si la photo est en zone d'habitation
    Lieu.inTown(...photo.geometry.coordinates.slice(0, 2)).catch(() => false).then((town) => {
      if (shown !== mine || !town || verticalsOn) return;
      verticalsOn = $("#dessus-verticales").checked = true;
      if (mine.panos.has(mine.pic)) showImage();
    });
    if (mine.lateral === undefined) {  // virage : incertitude d'inclinaison majorée à son arrivée
      lateralOf(photo, pose, signal).catch(() => 0).then((lateral) => {
        mine.lateral = lateral;
        if (shown === mine && mine.panos.has(mine.pic) && LEAN * lateral >= 0.1) showImage();
      });
    }
    if (!silent) {
      say("Lecture de la photo et du terrain");
      wait(mine);
      mine.attente?.etape(WAIT_STEPS.lecture);
    }
    try {
      const tiles = tilesOf(photo);
      const pre = prefetched?.pic === photo.id ? prefetched : null;  // panorama lu à l'avance
      if (pre) prefetched = null;
      else dropPrefetch();  // lecture à l'avance d'une autre photo : inutile
      const [terrain, part] = await Promise.all([
        (known && shown.terrain) || flatGround(pose) ? Promise.resolve(flatGround(pose) ? deck() : shown.terrain) : readTerrain(pose, signal).catch((error) => {
          console.warn("Terrain de la vue du dessus :", error);
          mine.terrainFailed = true;
          return null;
        }),
        pre ? pre.part : loadPano(tiles, context().getParameter(gl.MAX_TEXTURE_SIZE), signal)]);
      if (shown !== mine) { part.canvas.width = 0; return; }
      mine.terrain = flatGround(mine.pose) ? deck() : terrain;  // pont signalé ou option cochée pendant la lecture
      if (!flatGround(mine.pose) && terrain === flatDeck) {  // option décochée pendant la lecture : relief à lire
        mine.terrain = await readTerrain(mine.pose, signal).catch(() => { mine.terrainFailed = true; return null; }) || deck();
        if (shown !== mine) { part.canvas.width = 0; return; }
      } else if (terrain && !known && !flatGround(mine.pose) && JSON.stringify(mine.pose.deck || []) !== JSON.stringify(pose.deck || [])) {
        mine.terrain = await readTerrain(mine.pose, signal).catch(() => terrain);  // emprise d'un pont arrivée pendant la lecture
        if (shown !== mine) { part.canvas.width = 0; return; }
      }
      mine.sigmaGround = onLidar(mine) ? LIDAR_SIGMA : FLAT_SIGMA;
      mine.panos.set(mine.pic, panoTexture(part));
      loadNeighbours(signal);
      await showImage();
    } catch (error) {
      if (!signal.aborted) {
        const message = echec("Bird Eye impossible", error, "Bird Eye :");
        say(message);
        stopWait(mine, message, true);
        mine.calage = { ok: false };
        calageListener?.(mine.pic, false, true);
      }
    }
  }

  /** Cadre la carte sur la photo et les droites de calage (±RAIL_HALF_LEN m le long de la route, ±8 m en travers) avec marge. */
  function frameCalage(pose) {
    if (!pose || !map) return;
    const h = (pose.heading || 0) * toRad, ax = [Math.sin(h), Math.cos(h)], rt = [ax[1], -ax[0]];
    const bounds = new maplibregl.LngLatBounds();
    for (const a of [-RAIL_HALF_LEN, RAIL_HALF_LEN]) {
      for (const s of [-BEST.wide, BEST.wide]) {
        bounds.extend(toLonLat(a * ax[0] + s * rt[0], a * ax[1] + s * rt[1], pose));
      }
    }
    const { width, height } = map.getContainer().getBoundingClientRect();
    const padX = Math.min(60, Math.round(width * 0.14));
    const padTop = Math.min(85, Math.round(height * 0.18));
    const padBottom = Math.min(75, Math.round(height * 0.16));
    map.fitBounds(bounds, {
      padding: { top: padTop, bottom: padBottom, left: padX, right: padX },
      bearing: map.getBearing(),
      duration: 0,
      maxZoom: 21,
    });
  }

  return {
    setup, update, prefetch, exportView, shownView: () => (shown?.corners ? { canvas: displayed, corners: shown.corners, drawn } : null), onTilt: (listener) => { tiltListener = listener; }, calibrated,
    onCalibrated: (listener) => { calageListener = listener; }, geotiff, addPoint, cancelStart, setMeasuring, frameCalage,
    hasStart: () => trace.length > 0, measuring: () => measuringOn, setTool, tool: () => tool,
    layersNow: () => shown && { layers: readyLayers(), terrain: shown.terrain, height: shown.height, joins: shown.joins,
      outline: outlines.get(shown.sequence), locatedWith: shown.locatedWith },
    view, hidden, uncertainty, zoneRect, measureError, shownError, groundUp, pitchDefaultOf, roadAxis, sourceOf, toLocal, toLonLat, estimateHeight,
    diagnoseRelief, profileLine, heightLine, HEIGHT_ALERT, render, renderBlended, panoTexture, loadPano, readOrtho, readView, roadHeading, orthoShift, linesPitch, REACH, SIZE,
    calageOrtho: CalageOrtho,
  };
})();

export { Dessus };
