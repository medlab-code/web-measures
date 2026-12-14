// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Géométrie pure de la vue du dessus : projection caméra, contours du véhicule, incertitudes de mesure,
// interpolation et lissage du MNT LiDAR HD, masquage sous tablier de pont, diagnostic du relief et formatage
// des étiquettes (zéro DOM, zéro WebGL, zéro fetch, zéro état mutable).

import { REACH, leastSquares, median } from "./dessus-cv.js";

const WGS84_A = 6378137, WGS84_E2 = 0.00669437999014;  // ellipsoïde des positions GPS, comme py/core/triangulation.py
const MARGE_ZONE = 0.5;  // m : marge au-delà de la zone mesurable par « Largeur dans la visionneuse » (option « Limiter à la zone mesurable »)
const STEP = 1;  // m : maille du terrain (LiDAR HD à 50 cm, toit de la chaussée compris)
// Contour du véhicule dans le panorama, par hauteur de caméra (hauteurs de py/web_profils.py), repli hors profil de véhicule connu : élévation (degrés) sous laquelle le véhicule cache le sol,
// tous les 2,8° depuis l'arrière (bord du panorama), avant au milieu ; marge de 1,5° comprise (environ 10 cm au sol ; à 1°, des bords de
// carrosserie des voisines restaient visibles). Relevé le
// 09/11/2026 sur la médiane de 16 photos d'une séquence (1,93 m, Renault Clio 5 blanche : 67e2ef09, 10/06/2025 ; 2,07 m, Renault Captur bleu : 5bab4dc2, 03/07/2025).
// shortcut: relevé à la main sur deux séquences, à refaire si le véhicule change
const OUTLINES = {
  1.93: [
    -26.7, -26.8, -26.8, -26.8, -26.9, -27.1, -27.2, -27.5, -27.8, -28.3, -28.8, -29.7, -30.6, -31.5, -32.3, -33.1, -33.9,
    -34.7, -35.5, -36.4, -37.3, -38.1, -38.8, -39.5, -40.2, -41.0, -41.8, -42.5, -43.2, -43.9, -44.6, -45.1, -45.5, -45.7,
    -45.9, -45.8, -45.7, -45.5, -45.3, -45.0, -44.6, -44.1, -43.6, -42.8, -42.0, -41.3, -40.6, -36.2, -33.7, -33.0, -33.0,
    -33.0, -32.3, -31.5, -30.6, -28.3, -26.0, -25.7, -25.3, -25.2, -25.1, -25.1, -25.1, -25.1, -25.1, -25.3, -25.5, -25.7,
    -25.8, -26.2, -26.5, -27.2, -27.8, -28.7, -29.7, -30.8, -32.0, -32.5, -32.9, -33.0, -33.6, -35.0, -37.3, -38.3, -39.4,
    -40.2, -41.1, -41.9, -42.7, -43.2, -43.8, -44.2, -44.6, -45.0, -45.3, -45.5, -45.7, -45.7, -45.7, -45.5, -45.3, -44.9,
    -44.5, -44.0, -43.6, -43.0, -42.4, -41.6, -40.8, -39.9, -39.0, -38.1, -37.1, -36.0, -35.0, -33.8, -32.7, -31.4, -30.1,
    -29.0, -27.9, -27.4, -26.9, -26.8, -26.7, -26.7, -26.7, -26.7],
  2.07: [
    -24.3, -24.3, -24.3, -24.4, -24.4, -24.5, -24.5, -25.2, -25.8, -26.9, -27.9, -29.5, -31.1, -32.4, -33.7, -34.8, -35.9,
    -36.7, -37.6, -38.5, -39.4, -40.2, -41.1, -41.9, -42.7, -43.2, -43.8, -44.5, -45.2, -45.4, -45.7, -45.8, -45.9, -45.8,
    -45.7, -45.4, -45.2, -44.8, -44.5, -43.9, -43.4, -42.7, -42.0, -41.3, -40.6, -35.3, -34.6, -33.2, -33.2, -33.2, -33.4,
    -32.8, -32.3, -31.3, -30.2, -27.9, -25.7, -25.4, -25.1, -25.0, -25.0, -24.9, -24.8, -24.8, -24.8, -24.8, -24.8, -24.9,
    -25.0, -25.1, -25.3, -26.4, -27.6, -29.3, -31.1, -32.0, -32.9, -33.2, -33.6, -33.7, -34.1, -36.2, -40.2, -40.9, -41.5,
    -42.1, -42.7, -43.2, -43.8, -44.2, -44.6, -45.0, -45.3, -45.5, -45.7, -45.8, -45.9, -45.8, -45.7, -45.5, -45.3, -44.9,
    -44.5, -43.9, -43.4, -42.7, -42.0, -41.4, -40.8, -40.0, -39.2, -38.2, -37.3, -36.3, -35.3, -34.1, -32.9, -30.7, -28.5,
    -26.7, -25.0, -24.6, -24.3, -24.3, -24.3, -24.3, -24.3, -24.3],
};
// Contour par véhicule (clé « outline » du profil de campagne, py/web_profils.py) : choisi d'abord, la hauteur ne sert plus qu'hors
// profil connu (#76). Renault Captur bicolore (dès le 10/07/2025) : relevé du 04/12/2026 sur la médiane de 16 photos de
// 394a9e52-79b9-4b9f-af09-1ab0e2bd4007 (08/10/2025), contrôlé le 10/07/2025 (6f7e55ef-307c-48c3-b169-18749e1f6bf7) et le 15/07/2025
// (3e222d68-94fe-48d4-af2d-8d08a1746332, 1a3978ea-cce7-437c-bb3d-0dcbca8a166f) : même contour que le Captur bleu à moins de 1° près
// sur les flancs, aucun écart au-delà du bruit du relevé (environ 1,5°), rétroviseurs à 1 colonne (2,8°) près : mêmes valeurs.
const VEHICLE_OUTLINES = { "clio5-blanche": OUTLINES[1.93], "captur-bleu": OUTLINES[2.07], "captur-bicolore": OUTLINES[2.07] };
const EITHER = OUTLINES[1.93].map((e, k) => Math.max(e, OUTLINES[2.07][k]));  // hauteur pas encore connue : les deux
const LOWEST = OUTLINES[1.93].map((e, k) => Math.min(e, OUTLINES[2.07][k]));
/** Contour d'après la hauteur de caméra seule (repli hors profil de véhicule) : celui de la monture la plus basse (Clio 5, 1,90 m ; anciennement
 * 1,93 m) ou la plus haute (Captur, 2,04 m ; anciennement 2,07 m), coupure à mi-chemin. */
const outlineOfHeight = (h) => OUTLINES[h < 1.97 ? 1.93 : 2.07];
const CAR = { ahead: 0, long: 5.8, wide: 2.9 };  // m : ellipse au sol, hors CD21 (véhicule inconnu) : toit, capot et leurs reflets
// Ombre et reflets du véhicule sur le sol, autour de lui (ellipse CAR) : une voisine y compte son erreur attendue SHADE fois,
// pour combler le sol caché par le véhicule de la photo affichée (ville d946f2cf-cddc-4476-a414-35aee429c05a,
// 09/11/2026 : taches sombres sinon)
const SHADE = 3;
const MEASURED = 0.05;  // part de la longueur : incertitude affichée au moins égale à l'écart à l'orthophoto (voir docs/CALCULS.md)
// m : écart de la hauteur lue entre photos, ou de l'écart RTK − sol, à la hauteur retenue au-delà duquel l'étiquette alerte (heightLine).
// Provisoire : environ 2 σ d'une photo (la hauteur lue entre photos disperse de 8 à 9 cm par photo, l'écart RTK − sol de 10 cm : études
// du 27/11/2026, #59) ; à resserrer quand la dispersion d'une campagne sera mieux connue
const HEIGHT_ALERT = 0.15;
const GROUND_CORRELATION = 2;  // m : portée de la corrélation de cet écart entre deux points (gaussienne : terrain lissé sur 2 m)
const toRad = Math.PI / 180;

const number = (v, digits) => v.toFixed(digits).replace(".", ",");

/** Rotation (matrice par lignes) d'une direction vraie (est, nord, haut) vers celle vue par la caméra :
 * inverse de Calibration.correct (cap de la séquence, puis inclinaison, voir calibration.untilt). */
function rotation(pose) {
  const o = pose.offset * toRad, co = Math.cos(o), so = Math.sin(o);
  const heading = [[co, -so, 0], [so, co, 0], [0, 0, 1]];
  const up = pose.up || [0, 0, 1], s = Math.hypot(up[0], up[1]);
  if (s < 1e-12) return heading;
  const kx = up[1] / s, ky = -up[0] / s, c = up[2], t = 1 - c;
  const tilt = [[c + t * kx * kx, t * kx * ky, -s * ky],
                [t * kx * ky, c + t * ky * ky, s * kx],
                [s * ky, -s * kx, c]];
  return tilt.map((row) => heading[0].map((_, j) => row[0] * heading[0][j] + row[1] * heading[1][j] + row[2] * heading[2][j]));
}

/** Direction brute (cap absolu, élévation, degrés) vue dans la photo d'une direction vraie. */
function view(east, north, up, pose) {
  const n = Math.hypot(east, north, up);
  if (!n) return [((pose.heading || 0) % 360 + 360) % 360, 0];
  const m = rotation(pose);
  const [x, y, z] = m.map((row) => (row[0] * east + row[1] * north + row[2] * up) / n);
  return [((Math.atan2(x, y) / toRad) % 360 + 360) % 360, Math.asin(Math.max(-1, Math.min(1, z))) / toRad];
}

/** Incertitude (m, un écart-type) de la distance au sol entre deux points (est, nord en m depuis la caméra) :
 * inclinaison sur ses deux axes, hauteur de caméra, écart du sol au terrain utilisé (sigmaGround, m). */
function uncertainty(a, b, pose, sigmaGround) {
  const H = pose.height, length = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
  const d = pose.sigma * toRad, L = length(a, b);
  const moved = (p, nx, ny) => {  // point au sol vu après une petite rotation d'axe horizontal (nx, ny)
    const vx = p[0] + d * ny * -H, vy = p[1] - d * nx * -H, vz = -H + d * (nx * p[1] - ny * p[0]);
    const denom = Math.max(-vz, 1e-6);  // évite division par zéro et inversion sous l'horizon si d * dist >= H
    return [vx * H / denom, vy * H / denom];
  };
  const east = length(moved(a, 1, 0), moved(b, 1, 0)) - L, north = length(moved(a, 0, 1), moved(b, 0, 1)) - L;
  const scale = L * pose.height_sigma / H;
  // écart du sol Δz : un point vu à p s'écarte de p Δz / H. Écarts des deux bouts corrélés à courte distance (terrain lissé
  // sur 2 m, GROUND_CORRELATION) : deux points proches bougent ensemble, la distance change de L Δz / H seulement (l'écart
  // compté indépendamment à chaque bout donnait 9 cm sur une bande de passage piéton de 0,50 m à 5 m, 13/11/2026)
  const u = L ? [(b[0] - a[0]) / L, (b[1] - a[1]) / L] : [0, 0], ua = u[0] * a[0] + u[1] * a[1], ub = u[0] * b[0] + u[1] * b[1];
  const rho = Math.exp(-0.5 * (L / GROUND_CORRELATION) ** 2);
  const ground = Math.sqrt(Math.max(0, ua * ua + ub * ub - 2 * rho * ua * ub)) * sigmaGround / H;
  return Math.hypot(east, north, scale, ground);
}

/** Place du point (est, nord, m depuis la caméra) dans l'ellipse du véhicule (CAR), dans l'axe de la photo : sous 1, il est
 * caché. */
function inCar(east, north, pose) {
  const h = pose.heading * toRad, along = east * Math.sin(h) + north * Math.cos(h), across = east * Math.cos(h) - north * Math.sin(h);
  return ((along - CAR.ahead) / CAR.long) ** 2 + (across / CAR.wide) ** 2;
}
/** Élévation du contour du véhicule (OUTLINES) à la place u (0 à 1) dans la largeur du panorama. */
function outlineAt(outline, u) {
  const x = u * outline.length, k = Math.floor(x) % outline.length;
  return outline[k] + (outline[(k + 1) % outline.length] - outline[k]) * (x - Math.floor(x));
}
/** Le point au sol (est, nord, m depuis la caméra) est-il caché par le véhicule ? Contour de la hauteur de caméra (pose.outline), sinon
 * ellipse. Même calcul dans le dessin (FRAGMENT). */
function hidden(east, north, pose) {
  if (!pose.outline) return inCar(east, north, pose) < 1;
  const [azimuth, elevation] = view(east, north, -pose.height, pose);
  return elevation < outlineAt(pose.outline, (((azimuth - pose.heading) / 360 + 0.5) % 1 + 1) % 1);
}

/** Erreur attendue (m) d'un point au sol à la distance d, due à l'inclinaison : sous le véhicule de la photo affichée, c'est
 * la voisine où elle est la plus faible qui fournit le point. Même calcul dans le dessin (FRAGMENT). */
const tiltError = (d, pose) => (pose.height * pose.height + d * d) / pose.height * pose.sigma * toRad;

/** Couche qui fournit le point (est, nord, m depuis la caméra principale), comme render : la principale partout où son
 * véhicule ne cache pas le sol (sa photo n'est pas retouchée) ; dessous, la voisine de plus faible erreur attendue (tiltError,
 * SHADE fois près de son véhicule) qui le voit ; à défaut la principale ; null hors de la vue. layers[].at : position de sa caméra. */
function sourceOf(point, layers, zone = null) {
  if (!layers?.length || Math.hypot(...point) > REACH || (zone && !inZone(point, zone))) return null;
  const [main, ...others] = layers;
  if (!others.length || !hidden(point[0], point[1], main.pose)) return main;
  let best = main, bestError = Infinity;
  for (const layer of others) {
    const e = point[0] - layer.at[0], n = point[1] - layer.at[1], d = Math.hypot(e, n);
    const error = tiltError(d, layer.pose) * (inCar(e, n, layer.pose) < 1 ? SHADE : 1);
    if (d <= REACH && !hidden(e, n, layer.pose) && error < bestError) [best, bestError] = [layer, error];
  }
  return best;
}
/** Rectangle gardé par « Limiter à la zone mesurable », centré sur la caméra de la photo principale (layers[0]) : { axis (axe de la
 * route, roadAxis), along, across } demi-longueur et demi-largeur en m. along : butée lointaine de la droite de « Largeur dans la
 * visionneuse » (pose.width_depth, py/web_largeur.py _nose_range) plus MARGE_ZONE, devant comme derrière ; across : portée latérale de
 * la droite (pose.width_reach, NOSE_REACH) plus MARGE_ZONE. null si la pose ne les donne pas. */
function zoneRect(layers) {
  if (!layers?.length) return null;
  const { width_depth: along, width_reach: across } = layers[0].pose || {};
  return along > 0 && across > 0 ? { axis: roadAxis(layers), along: along + MARGE_ZONE, across: across + MARGE_ZONE } : null;
}
/** Le point (est, nord, m depuis la caméra principale) est-il dans le rectangle zone ? Même coupure dans le dessin (FRAGMENT, uniform zone). */
const inZone = (point, zone) => Math.abs(point[0] * zone.axis[0] + point[1] * zone.axis[1]) <= zone.along
  && Math.abs(point[0] * zone.axis[1] - point[1] * zone.axis[0]) <= zone.across;

/** Axe de la route (vecteur unitaire est, nord) : la trajectoire entre les photos voisines, à défaut le cap de la photo,
 * qui peut s'en écarter de quelques degrés (caméra montée de biais). */
function roadAxis(layers) {
  const near = layers.slice(1).map((l) => l.at);
  const [e, n] = near.length > 1 ? [near[1][0] - near[0][0], near[1][1] - near[0][1]] : near[0] || [0, 0];
  const length = Math.hypot(e, n), h = layers[0].pose.heading * toRad;
  return length >= 1 ? [e / length, n / length] : [Math.sin(h), Math.cos(h)];
}

/** Incertitude d'une distance entre deux points : même photo (uncertainty, les erreurs d'inclinaison se compensent en
 * partie), sinon celle de chaque point dans sa photo et la position relative des deux photos. */
function measureError(a, b, layers, sigmaGround, zone = null) {
  const la = sourceOf(a, layers, zone), lb = sourceOf(b, layers, zone);
  const local = (p, l) => [p[0] - l.at[0], p[1] - l.at[1]];
  if (la === lb) return uncertainty(local(a, la), local(b, la), la.pose, sigmaGround);
  const single = (p, { pose }) => {
    const H = pose.height, d = Math.hypot(...p);
    return Math.hypot((H * H + d * d) / H * pose.sigma * toRad, d * pose.height_sigma / H, d * sigmaGround / H);
  };
  // position relative des deux photos : au moins l'écart mesuré à leurs raccords (recalé, sinon d'origine)
  const seam = (l) => (l.seam ? (l.seam.fix ? l.seam.after : l.seam.before) : 0);
  return Math.hypot(single(local(a, la), la), single(local(b, lb), lb), Math.max(la.pose.relative_sigma, Math.hypot(seam(la), seam(lb))));
}

/** Incertitude affichée pour une longueur entre a et b : measureError, sans descendre sous l'écart mesuré (MEASURED).
 * (Les 3,5 % comptés en travers jusqu'au 13/11/2026 venaient du roulis de la caméra, désormais corrigé : défaut de roulis du profil de campagne.) */
const shownError = (a, b, layers, sigmaGround, zone = null) =>
  Math.max(measureError(a, b, layers, sigmaGround, zone), MEASURED * Math.hypot(b[0] - a[0], b[1] - a[1]));

/** Mètres par degré vers l'est et vers le nord à la latitude lat, sur l'ellipsoïde WGS 84 (rayon du parallèle, rayon de
 * courbure du méridien ; voir triangulation._radii). Une sphère de 6 371 km étirait la vue de 0,3 % en est-ouest sur la carte. */
function radii(lat) {
  const w = 1 - WGS84_E2 * Math.sin(lat * toRad) ** 2;
  return [WGS84_A / Math.sqrt(w) * Math.cos(lat * toRad) * toRad, WGS84_A * (1 - WGS84_E2) / (w * Math.sqrt(w)) * toRad];
}
const toLocal = (lon, lat, pose) => { const [e, n] = radii(pose.lat); return [e * (lon - pose.lon), n * (lat - pose.lat)]; };
const toLonLat = (east, north, pose) => { const [e, n] = radii(pose.lat); return [pose.lon + east / e, pose.lat + north / n]; };

/** Côté (points) d'un maillage de terrain carré (readTerrain : ±REACH m, ou davantage). */
const meshSide = (terrain) => Math.round(Math.sqrt(terrain.length));
/** Altitude du terrain (voir readTerrain) à (est, nord, m depuis le centre du maillage), depuis le sol au centre. */
function terrainAt(terrain, east, north) {
  const n = meshSide(terrain), R = (n - 1) * STEP / 2;
  const x = Math.min(n - 1.001, Math.max(0, (east + R) / STEP)), y = Math.min(n - 1.001, Math.max(0, (north + R) / STEP));
  const i = Math.floor(x), j = Math.floor(y), u = x - i, v = y - j, z = (a, b) => terrain[b * n + a] - terrain[(n * n - 1) / 2];
  return (z(i, j) * (1 - u) + z(i + 1, j) * u) * (1 - v) + (z(i, j + 1) * (1 - u) + z(i + 1, j + 1) * u) * v;
}

/** Pentes du plan de la route sous une caméra, ajusté sur ±2,5 m en long et ±1,5 m en travers : [montée devant, montée vers la droite],
 * en pente (tangente, m/m). Une route qui monte vers la droite penche le véhicule à gauche (roulis négatif, voir groundUp). */
function groundSlopes(terrain, at, heading) {
  const h = heading * toRad, hu = [Math.sin(h), Math.cos(h)];
  let along = 0, side = 0, aa = 0, ss = 0;
  for (let a = -2.5; a <= 2.5; a += 0.5) {
    for (let s = -1.5; s <= 1.5; s += 0.5) {
      const z = terrainAt(terrain, at[0] + a * hu[0] + s * hu[1], at[1] + a * hu[1] - s * hu[0]);
      along += a * z; side += s * z; aa += a * a; ss += s * s;
    }
  }
  return [along / aa, side / ss];
}

/** Inclinaison d'une caméra sans verticales à lire, le véhicule étant posé sur la route : verticale vraie vue depuis la caméra
 * (voir rotation), la route sous le véhicule étant un plan ajusté sur ±2,5 m en long et ±1,5 m en travers (groundSlopes). La
 * route monte devant : la caméra regarde vers le haut et voit la verticale penchée vers l'avant. at : position de la caméra
 * (est, nord, m), heading : cap (degrés), rollShare : part du dévers prise en roulis (rollShareOf ; le tangage suit la pente
 * entière, voir docs/CALCULS.md), pitch : tangage ajouté (degrés, positif : caméra relevée vers l'avant), défaut de fixation de
 * la caméra ; roll : roulis ajouté (degrés ; convention du véhicule, en tête de dessus.js : positif = penché à droite), défaut
 * de la caméra par rapport à la route, propre au producteur et à la campagne (pose.roll_defect, profil de campagne, CAMPAIGN_PROFILES dans
 * py/web_pose.py), plus le réglage à la main (rollOffset). Le véhicule posé sur une route qui monte vers la droite est penché à
 * gauche : son roulis dû au dévers est négatif. */
function groundUp(terrain, at, heading, rollShare = 1, pitch = 0, roll = 0) {
  const h = heading * toRad, hu = [Math.sin(h), Math.cos(h)];
  const [slope, cross] = groundSlopes(terrain, at, heading);
  // tangente du roulis vers la droite : celui du défaut et du réglage, moins la part du dévers (route qui monte à droite : penché à gauche)
  const ga = slope + Math.tan(pitch * toRad), gs = -(Math.tan(roll * toRad) - rollShare * cross);  // gs : montée vers la droite de la verticale vraie
  const east = ga * hu[0] + gs * hu[1], north = ga * hu[1] - gs * hu[0], length = Math.hypot(east, north, 1);
  return [east / length, north / length, 1 / length];
}

/** Altitude de la route sous une caméra (depuis le sol au centre du maillage) : moyenne du terrain sur ±2,5 m en long et
 * ±1,5 m en travers, la valeur au centre du plan de groundUp. Moins bruitée qu'un seul point du maillage : 2 à 3 cm de trop
 * sous une photo changent son échelle d'environ 1 %, de quoi décaler les lignes aux raccords. */
function groundLevel(terrain, at, heading) {
  const h = heading * toRad, hu = [Math.sin(h), Math.cos(h)];
  let sum = 0, n = 0;
  for (let a = -2.5; a <= 2.5; a += 0.5) {
    for (let s = -1.5; s <= 1.5; s += 0.5) {
      sum += terrainAt(terrain, at[0] + a * hu[0] + s * hu[1], at[1] + a * hu[1] - s * hu[0]);
      n++;
    }
  }
  return sum / n;
}

// Photo non marquée « sur un pont » (remblai, approche) près d'un ouvrage : le MNT LiDAR HD sous l'emprise du tablier (pose.deck,
// axes du tronçon en pont en mètres autour de la photo, demi-largeur pose.deck_half, voir py/web_pose.py) décrit le sol sous
// l'ouvrage, pas la route : ces points sont écartés et remplacés par un tablier HORIZONTAL à l'altitude du terrain LiDAR à la
// culée (bord de l'emprise, le long de l'axe, côté photo) : le remblai garde sa pente, le tablier est un palier (le plan ajusté
// sur le remblai, prolongé sur le tablier, le relevait de 3 à 4° : vue très déformée, 7dcdccf9-3c52-4c54-bc5b-de72740a7967).
// Si moins de DECK_KEEP des points restent, le terrain est indisponible (null) plutôt que faux.
const DECK_KEEP = 0.6;
/** Indice de l'axe sous l'emprise duquel est le point (x, y) (axes lines, demi-largeur half), -1 sinon : entre les extrémités du
 * tronçon seulement. */
function inDeck(lines, x, y, half) {
  for (let n = 0; n < lines.length; n++) {
    const line = lines[n];
    for (let k = 1; k < line.length; k++) {
      const [ax, ay] = line[k - 1], [bx, by] = line[k], length2 = (bx - ax) ** 2 + (by - ay) ** 2;
      if (length2 === 0) continue;
      const t = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length2;
      if (t >= 0 && t <= 1 && Math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)) <= half) return n;
    }
  }
  return -1;
}
/** Pour chaque point du maillage de côté m (±reach m autour de la photo) : indice de l'axe de pont dont il est sous l'emprise,
 * -1 sinon ; null s'il n'y en a aucun. */
function underDeck(pose, m, reach) {
  if (!pose.deck?.length) return null;
  const out = [];
  for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) out.push(inDeck(pose.deck, -reach + i * STEP, -reach + j * STEP, pose.deck_half));
  return out.some((n) => n >= 0) ? out : null;
}
/** Altitude du terrain (maillage z de côté m, hors emprise) à la culée de l'axe line : extrémité la plus proche de la photo,
 * lue sur l'axe prolongé de 1 à 3 m vers le remblai ; à défaut, les 3 points hors emprise les plus proches de cette extrémité
 * (ou de l'entrée de l'axe dans la zone lue s'il la dépasse). null si rien de valide. */
function abutmentLevel(z, under, m, reach, line) {
  const first = Math.hypot(...line[0]) <= Math.hypot(...line[line.length - 1]);
  const pts = first ? line : [...line].reverse();
  const [ex, ey] = pts[0], [nx, ny] = pts[1] || pts[0], len = Math.hypot(ex - nx, ey - ny) || 1;
  const at = (x, y) => {  // point hors emprise et valide du maillage le plus proche de (x, y), à moins de 0,7 maille
    const i = Math.round((x + reach) / STEP), j = Math.round((y + reach) / STEP);
    if (i < 0 || j < 0 || i >= m || j >= m) return null;
    const k = j * m + i;
    return under[k] < 0 && z[k] > -1000 ? z[k] : null;
  };
  const along = [1, 2, 3].map((d) => at(ex + (ex - nx) / len * d, ey + (ey - ny) / len * d)).filter((v) => v !== null);
  if (along.length) return along.reduce((a, v) => a + v, 0) / along.length;
  let [qx, qy] = [ex, ey];
  for (const [x, y] of pts) if (Math.abs(x) <= reach && Math.abs(y) <= reach) { [qx, qy] = [x, y]; break; }
  const near = [];
  z.forEach((v, k) => { if (under[k] < 0 && v > -1000) near.push([Math.hypot(-reach + (k % m) * STEP - qx, -reach + Math.floor(k / m) * STEP - qy), v]); });
  near.sort((a, b) => a[0] - b[0]);
  return near.length ? near.slice(0, 3).reduce((a, [, v]) => a + v, 0) / Math.min(3, near.length) : null;
}
/** Remplace les points sous l'emprise par le palier horizontal à l'altitude de la culée de leur axe ; faux s'il en reste trop
 * peu hors emprise (DECK_KEEP) ou si une culée n'a pas d'altitude. */
function fillUnderDeck(z, under, m, reach, lines) {
  if (under.filter((n) => n < 0).length < DECK_KEEP * z.length) return false;
  const levels = lines.map((line) => abutmentLevel(z, under, m, reach, line));
  if (under.some((n) => n >= 0 && levels[n] === null)) return false;
  under.forEach((n, k) => { if (n >= 0) z[k] = levels[n]; });
  return true;
}

// Diagnostic du relief LiDAR HD (ticket #67), sans effet sur la projection ni sur les incertitudes : lu sur la grille brute,
// avant lissage, dans la zone utile (la chaussée devant la caméra : RELIEF_ALONG m en long dans le sens du cap, ± RELIEF_ACROSS m
// en travers). « Écart au plan » : résidus d'un plan ajusté sur cette zone, pas une précision du MNT. Seuils provisoires, à caler.
const RELIEF_ALONG = 12, RELIEF_ACROSS = 3;  // m : zone utile
const RELIEF_MIN_VALID = 0.9;  // part des points de la grille reçus (grille partielle en deçà) ; provisoire, à caler
const RELIEF_MAX_RMS = 0.10;  // m : écart quadratique au plan (relief irrégulier au-delà) ; provisoire, à caler
const RELIEF_MAX_SLOPE = 8;  // % : pente du plan (pente forte au-delà) ; provisoire, à caler
const RELIEF_MAX_BREAK = 2;  // degrés : écart entre les pentes de la moitié proche et de la moitié lointaine (rupture au-delà) ; provisoire, à caler
/** Diagnostic d'un maillage brut z (côté m, maille STEP, centre sur la caméra, cap heading en degrés, -1000 et moins : point
 * sans altitude ; under : points sous l'emprise d'un pont, écartés, voir underDeck) : { valid (part reçue), rms, median (m,
 * écart au plan de la zone utile), slope (%), rupture (degrés), reasons (liste de textes, vide si rien d'anormal) }. */
function diagnoseRelief(z, m, heading, under = null) {
  const h = heading * toRad, f = [Math.sin(h), Math.cos(h)], c = (m - 1) / 2;
  let asked = 0, got = 0;
  const zone = [[], []];  // moitié proche, moitié lointaine : [x, y, z] avec x en travers, y en long (m)
  for (let j = 0; j < m; j++) {
    for (let i = 0; i < m; i++) {
      const k = j * m + i;
      if (under && under[k] >= 0) continue;
      asked++;
      if (!(z[k] > -1000)) continue;
      got++;
      const e = (i - c) * STEP, n = (j - c) * STEP, along = e * f[0] + n * f[1], across = e * f[1] - n * f[0];
      if (along >= 0 && along <= RELIEF_ALONG && Math.abs(across) <= RELIEF_ACROSS) zone[along < RELIEF_ALONG / 2 ? 0 : 1].push([across, along, z[k]]);
    }
  }
  const out = { valid: asked ? got / asked : 0, rms: null, median: null, slope: null, rupture: null, reasons: [] };
  const fit = (points) => (points.length >= 6 ? leastSquares(points.map(([x, y]) => [1, x, y]), points.map((p) => p[2])) : null);
  const all = [...zone[0], ...zone[1]], plane = fit(all);
  if (plane) {
    const res = all.map(([x, y, v]) => v - plane[0] - plane[1] * x - plane[2] * y);
    out.rms = Math.sqrt(res.reduce((t, r) => t + r * r, 0) / res.length);
    out.median = median(res.map(Math.abs));
    out.slope = 100 * Math.hypot(plane[1], plane[2]);
    const near = fit(zone[0]), far = fit(zone[1]);
    if (near && far) out.rupture = Math.abs(Math.atan(far[2]) - Math.atan(near[2])) / toRad;
  }
  const pct = (v) => number(100 * v, 0);
  if (out.valid < RELIEF_MIN_VALID) out.reasons.push(`grille partielle (${pct(out.valid)} %)`);
  if (out.rms != null && out.rms > RELIEF_MAX_RMS) out.reasons.push(`relief irrégulier (${number(100 * out.rms, 0)} cm)`);
  if (out.slope != null && out.slope > RELIEF_MAX_SLOPE) out.reasons.push(`pente forte (${number(out.slope, 0)} %)`);
  if (out.rupture != null && out.rupture > RELIEF_MAX_BREAK) out.reasons.push(`rupture de pente (${number(out.rupture, 1)}°)`);
  return out;
}
/** Ligne du diagnostic pour l'étiquette : { text, alert }, ou null. */
function reliefLine(relief) {
  if (!relief) return null;
  if (relief.reasons.length) return { text: `Relief douteux : ${relief.reasons.join(", ")}`, alert: true };
  const rms = relief.rms != null ? `, écart au plan ${number(100 * relief.rms, 0)} cm` : "";
  return { text: `Relief LiDAR HD : ${number(100 * relief.valid, 0)} % des points${rms}`, alert: false };
}

/** Date AAAA-MM-JJ en JJ/MM/AAAA, décalée de `days` jours. */
const frenchDate = (iso, days = 0) => {
  const d = new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86400000);
  return `${String(d.getUTCDate()).padStart(2, "0")}/${String(d.getUTCMonth() + 1).padStart(2, "0")}/${d.getUTCFullYear()}`;
};
/** Ligne du profil de campagne appliqué (pose.profile, py/web_profils.py) : { text, title }, ou null sans profil. La fin du profil
 * est un jour exclu : la ligne donne la veille. */
function profileLine(profile) {
  if (!profile) return null;
  return { text: `Profil : ${profile.label} (du ${frenchDate(profile.first)} au ${frenchDate(profile.end, -1)})`,
    title: `Méthode : ${profile.method}. Provenance : ${profile.provenance}.` };
}

/** Ligne des hauteurs de caméra côte à côte pour l'étiquette (#59) : { text, title, alert }. height : hauteur retenue (m) ; origin :
 * son origine (« Renault Captur bleu », « calée pour la séquence »…) ; read : hauteur lue entre photos, ou null (absente, ou déjà celle
 * retenue) ; rtk : écart RTK − sol LiDAR de la photo (une borne), ou null (absent, ou déjà celui retenu). Chaque terme seulement s'il
 * est connu ; alerte quand read ou rtk s'écarte de la hauteur retenue de plus de HEIGHT_ALERT. */
function heightLine(height, origin, read = null, rtk = null) {
  const parts = [`Hauteur : ${number(height, 2)} m (${origin})`];
  if (read !== null) parts.push(`lue entre photos ${number(read, 2)} m`);
  if (rtk !== null) parts.push(`écart RTK − sol ${number(rtk, 2)} m (borne)`);
  const far = [read, rtk].some((v) => v !== null && Math.abs(v - height) > HEIGHT_ALERT);
  if (far) parts.push(`écart de plus de ${number(100 * HEIGHT_ALERT, 0)} cm à la hauteur retenue`);
  return { text: parts.join(" ; "), alert: far,
    title: "La hauteur lue entre photos disperse de 8 à 9 cm d'une photo à l'autre, l'écart RTK − sol LiDAR de 10 cm ; ce dernier est une borne : "
      + "il surestime d'environ 5 cm la hauteur de caméra après le 24/06/2025 (étude du 27/11/2026)." };
}

/** Terrain de l'inclinaison et de la hauteur de la route sous une caméra (groundUp, groundLevel) : lissé aussi en travers.
 * Le bombement gardé y penchait le plan sous le véhicule (une moitié de chaussée) : roulis restant de -1,4 à 0,05° au lieu
 * de 0,08 à 0,9°, bandes de passage piéton à 0,513 m (essai-passages, calage par la route, 14/11/2026). */
const levelOf = (terrain) => terrain.level || terrain;

// Le MNT s'écarte d'une surface lisse de 1 à 3 cm d'un mètre à l'autre (5 cm au plus sous la chaussée de l'A38) : une bosse
// Δz sous un point à d de la caméra le déplace de d Δz / H, soit 8 cm à 5 m, et les lignes ondulent. Lissé sur
// TERRAIN_SMOOTH (gaussienne) le long de la route, la pente reste. Essai du 07/11/2026 (A38, f9f83571) : écart de la rive
// à une courbe douce de 3,5 cm (13,7 au plus) à 0,4 cm (0,8 au plus). En travers, TERRAIN_SMOOTH_ACROSS seulement : le
// bombement et les caniveaux (1 m de large, 15 à 19 cm de creux) se répètent d'un mètre à l'autre ; lissés sur 2 m, ils
// laissaient le milieu de la chaussée 3 à 5 cm trop bas et les caniveaux 7 à 9 cm trop haut, et les bouts des bandes d'un
// passage piéton à 5 m dérivaient de 30 cm (57c93b75-964f-4645-9a9f-5a9000d549ca, ville, 14/11/2026 : écart au LiDAR
// brut 4,5 → 2,6 cm, écart
// milieu-caniveau 11 → 2,5 cm). Tangage lu sur les lignes (learnLines, ±25 m) : lissage isotrope gardé, à 20 m le bruit du
// MNT laissé en travers déplace les lignes de 10 cm par cm et la lecture échoue (A38, essai du 14/11/2026)
const TERRAIN_SMOOTH = 2, TERRAIN_SMOOTH_ACROSS = 0.5;  // m
/** Maillage lissé : plan moyen gardé tel quel, écarts au plan lissés (pas de biais au bord du maillage), gaussienne allongée
 * dans le sens du cap (degrés) : TERRAIN_SMOOTH le long, acrossSmooth en travers. */
function smoothTerrain(z, heading, acrossSmooth = TERRAIN_SMOOTH_ACROSS) {
  const n = meshSide(z), xs = [], ys = [], h = heading * toRad, f = [Math.sin(h), Math.cos(h)];
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) { xs.push(i - (n - 1) / 2); ys.push(j - (n - 1) / 2); }
  const plane = leastSquares(xs.map((x, k) => [1, x, ys[k]]), z), at = (k) => plane[0] + plane[1] * xs[k] + plane[2] * ys[k];
  const r = Math.ceil(2.5 * TERRAIN_SMOOTH / STEP), kernel = [];
  for (let dj = -r; dj <= r; dj++) {
    for (let di = -r; di <= r; di++) {
      const along = (di * f[0] + dj * f[1]) * STEP, across = (di * f[1] - dj * f[0]) * STEP;
      const w = Math.exp(-0.5 * ((along / TERRAIN_SMOOTH) ** 2 + (across / acrossSmooth) ** 2));
      if (w > 1e-4) kernel.push([di, dj, w]);
    }
  }
  const d = z.map((v, k) => v - at(k));
  return d.map((_, q) => {
    const i = q % n, j = Math.floor(q / n);
    let sum = 0, weight = 0;
    for (const [di, dj, w] of kernel) {
      const ii = i + di, jj = j + dj;
      if (ii >= 0 && jj >= 0 && ii < n && jj < n) { sum += d[jj * n + ii] * w; weight += w; }
    }
    return sum / weight + at(q);
  });
}

export {
  CAR, DECK_KEEP, EITHER, outlineOfHeight, GROUND_CORRELATION, HEIGHT_ALERT, LOWEST, MARGE_ZONE, MEASURED,
  OUTLINES, RELIEF_ACROSS, RELIEF_ALONG, RELIEF_MAX_BREAK, RELIEF_MAX_RMS, RELIEF_MAX_SLOPE,
  RELIEF_MIN_VALID, SHADE, STEP, TERRAIN_SMOOTH, TERRAIN_SMOOTH_ACROSS, VEHICLE_OUTLINES,
  WGS84_A, WGS84_E2, abutmentLevel, diagnoseRelief, fillUnderDeck, frenchDate, groundLevel,
  groundSlopes, groundUp, heightLine, hidden, inCar, inDeck, inZone, levelOf, measureError,
  meshSide, number, outlineAt, profileLine, radii, reliefLine, roadAxis, rotation, shownError,
  smoothTerrain, sourceOf, terrainAt, tiltError, toLocal, toLonLat, toRad, uncertainty,
  underDeck, view, zoneRect,
};
