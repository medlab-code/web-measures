// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Étude du calage d'un panorama équirectangulaire mono par ses marquages (essai de niveau 1, synthétique, réponse connue).
// Code d'étude : il vit dans tests/ tant qu'il n'est pas validé (rien dans src/). Utilisé par essai-calage-marquages.html.
//
// Géométrie. Une droite de l'espace (ligne de peinture) vue d'une caméra à l'origine est dans un plan qui passe par
// l'origine : sur la sphère des directions, c'est un GRAND CERCLE, de normale n. Les lignes parallèles ont des plans qui
// se coupent selon une droite commune, la direction de fuite d (n_i × n_j). Le tangage est l'élévation de d changée de
// signe (caméra relevée vers l'avant : la route descend dans l'image), le cap est son azimut.
// Une fois d connue, chaque plan est repéré par un seul angle φ autour de d : n = cos φ · a2 + sin φ · a1, où a1 est la
// verticale de la caméra projetée perpendiculairement à d, et a2 = d × a1 (la droite). Une ligne à la distance latérale
// w de la caméra (route de hauteur H sous elle, route penchée de ρ autour de d) a φ = ρ + atan(w / H) : les écarts
// connus entre lignes (largeur de voie, bandes de 0,50 m) donnent ρ, le roulis (positif : penché à droite), et le
// décalage latéral de la caméra ; avec assez de lignes, aussi H.
//
// Conventions (comme src/dessus.js) : x vers l'est, y vers le nord, z vers le haut dans le repère « brut » de la caméra ;
// le vecteur up de la pose est la verticale vraie vue de la caméra (Dessus.groundUp) ; tangage positif : caméra relevée
// vers l'avant ; roulis positif : penchée à droite.

const toRad = Math.PI / 180, toDeg = 180 / Math.PI;

// ---------------------------------------------------------------------------------------------------------------
// Petits outils
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norme = (a) => Math.hypot(a[0], a[1], a[2]);
const unitaire = (a) => { const n = norme(a); return [a[0] / n, a[1] / n, a[2] / n]; };
const prng = (graine) => {  // mulberry32
  let s = graine >>> 0;
  return () => {
    s = (s + 0x6D2B79F5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};
const gauss = (rnd) => Math.sqrt(-2 * Math.log(rnd() || 1e-12)) * Math.cos(2 * Math.PI * rnd());

/** Valeurs et vecteurs propres d'une matrice 3×3 symétrique (Jacobi) : valeurs croissantes, vecteurs en lignes. */
function propres3(M) {
  const A = M.map((r) => r.slice()), V = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  for (let sweep = 0; sweep < 30; sweep++) {
    const off = Math.abs(A[0][1]) + Math.abs(A[0][2]) + Math.abs(A[1][2]);
    if (off < 1e-15) break;
    for (const [p, q] of [[0, 1], [0, 2], [1, 2]]) {
      if (Math.abs(A[p][q]) < 1e-300) continue;
      const theta = (A[q][q] - A[p][p]) / (2 * A[p][q]), t = Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
      const c = 1 / Math.sqrt(t * t + 1), s = t * c;
      for (let k = 0; k < 3; k++) {
        const akp = A[k][p], akq = A[k][q];
        A[k][p] = c * akp - s * akq; A[k][q] = s * akp + c * akq;
      }
      for (let k = 0; k < 3; k++) {
        const apk = A[p][k], aqk = A[q][k];
        A[p][k] = c * apk - s * aqk; A[q][k] = s * apk + c * aqk;
      }
      for (let k = 0; k < 3; k++) {
        const vkp = V[k][p], vkq = V[k][q];
        V[k][p] = c * vkp - s * vkq; V[k][q] = s * vkp + c * vkq;
      }
    }
  }
  const order = [0, 1, 2].sort((i, j) => A[i][i] - A[j][j]);
  return { valeurs: order.map((i) => A[i][i]), vecteurs: order.map((i) => [V[0][i], V[1][i], V[2][i]]) };
}

/** Résolution d'un système linéaire n×n (Gauss avec pivot) ; null si singulier. */
function resoudre(A, b) {
  const n = b.length, M = A.map((r, i) => [...r, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-14) return null;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  return M.map((r, i) => r[n] / r[i]);
}
function inverse(A) {
  const n = A.length, cols = [];
  for (let j = 0; j < n; j++) {
    const x = resoudre(A, Array.from({ length: n }, (_, i) => (i === j ? 1 : 0)));
    if (!x) return null;
    cols.push(x);
  }
  return A.map((_, i) => cols.map((c) => c[i]));
}

/** Verticale vraie vue de la caméra (vecteur up des poses de Dessus) pour un tangage et un roulis donnés (degrés), le véhicule
 * ayant le cap donné : même construction que Dessus.groundUp sur un sol plat. */
function upDepuis(tangage, roulis, cap) {
  const ga = Math.tan(tangage * toRad), gs = -Math.tan(roulis * toRad), h = cap * toRad;
  const est = ga * Math.sin(h) + gs * Math.cos(h), nord = ga * Math.cos(h) - gs * Math.sin(h), n = Math.hypot(est, nord, 1);
  return [est / n, nord / n, 1 / n];
}

/** Rotation caméra → monde (même formule que truth() de essai-dessus.html) : matrice par lignes. */
function matriceCamera(up) {
  const s = Math.hypot(up[0], up[1]), c = up[2];
  if (s < 1e-12) return [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  const k = [up[1] / s, -up[0] / s, 0];
  const colonne = (v) => {
    const kv = cross(k, v), kd = dot(k, v) * (1 - c);
    return [v[0] * c + kv[0] * s + k[0] * kd, v[1] * c + kv[1] * s + k[1] * kd, v[2] * c + kv[2] * s + k[2] * kd];
  };
  const cx = colonne([1, 0, 0]), cy = colonne([0, 1, 0]), cz = colonne([0, 0, 1]);
  return [[cx[0], cy[0], cz[0]], [cx[1], cy[1], cz[1]], [cx[2], cy[2], cz[2]]];
}

// ---------------------------------------------------------------------------------------------------------------
// Scènes : marquages d'une route, dans le repère de la route (x vers la droite, y vers l'avant, la caméra en y = 0)

/** Tirets : longueur du trait, du vide, et position (m) du début d'un trait. */
const tirets = (longueur, vide, phase = 1) => ({ longueur, vide, phase });
const T1 = tirets(3, 10), T3 = tirets(3, 4 / 3);

/** Scène : lignes (x : axe de la ligne, demi : demi-largeur, tirets, trous : [y0, y1] sans peinture), bandes d'un passage piéton
 * (centres, demi-largeur, y0, y1), courbure du tracé (1/rayon, positif : vers la droite) et du profil en long (1/rayon,
 * positif : convexe), pente plane (m/m). */
function scene(options = {}) {
  return { lignes: [], bandes: null, courbe: 0, courbeV: 0, pente: 0, ...options };
}
/** Route à deux voies de 3,50 m : rive gauche (x = −3,5), axe (0, T1 ou continu ou absent), rive droite (+3,5) ; passage piéton
 * de 6 bandes de 0,50 m espacées de 0,50 m, de 6 à 10 m devant la caméra (les lignes y sont interrompues). */
function sceneRoute({ axe = T1, passage = false, ...reste } = {}) {
  const trous = passage ? [[5, 11]] : [];
  const lignes = [{ x: -3.5, demi: 0.075, tirets: null, trous }, { x: 3.5, demi: 0.075, tirets: null, trous }];
  if (axe !== null) lignes.splice(1, 0, { x: 0, demi: 0.075, tirets: axe === "continu" ? null : axe, trous });
  const bandes = passage ? { centres: [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5], demi: 0.25, y0: 6, y1: 10 } : null;
  return scene({ lignes, bandes, ...reste });
}
/** Scène de l'essai (B) : voie de 3,50 m (deux lignes continues à ±1,75), passage piéton de 6 bandes, tirets T3 en rive (x = 3,5). */
function sceneEchelle() {
  const trous = [[5, 11]];
  return scene({
    lignes: [{ x: -1.75, demi: 0.075, tirets: null, trous }, { x: 1.75, demi: 0.075, tirets: null, trous },
      { x: 3.5, demi: 0.075, tirets: T3, trous: [] }],
    bandes: { centres: [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5], demi: 0.25, y0: 6, y1: 10 },
  });
}

/** Vrai si le point de la route (x latéral, y le long) est peint. */
function peint(sc, x, y) {
  for (const l of sc.lignes) {
    if (Math.abs(x - l.x) >= l.demi) continue;
    if (l.trous.some(([a, b]) => y >= a && y <= b)) continue;
    if (l.tirets) {
      const periode = l.tirets.longueur + l.tirets.vide, r = (((y - l.tirets.phase) % periode) + periode) % periode;
      if (r >= l.tirets.longueur) continue;
    }
    return true;
  }
  const b = sc.bandes;
  return !!b && y >= b.y0 && y <= b.y1 && b.centres.some((c) => Math.abs(x - c) < b.demi);
}

// ---------------------------------------------------------------------------------------------------------------
// Générateur de panorama équirectangulaire (moitié basse, niveaux de gris)

/**
 * Panorama de synthèse. Options (pose connue) : W (largeur, px), hauteurCam (m), tangage et roulis (degrés, par rapport à la
 * route), cap (cap du véhicule, degrés), ecartRoute (angle route − véhicule, degrés), xCam (position latérale de la caméra sur
 * la route, m), scene, grain (texture du bitume), bruit (écart-type du bruit de pixel, niveaux), graine.
 * Défauts d'image : kv (champ vertical ×kv), kh (champ horizontal ×kh), hImage (hauteur de l'image en px, pixels carrés : champ
 * vertical = 180° × hImage / (W/2)), horizon (décalage en px de l'horizon vers le bas).
 * Rend { W, H, bas (rangées H/2 à H−1, octets), degRang, verite : { tangage, roulis, cap } exacts }.
 */
function genererPanorama(o = {}) {
  const p = { W: 3072, hauteurCam: 2.05, tangage: 0, roulis: 0, cap: 20, ecartRoute: 0, xCam: 0, scene: sceneRoute(), grain: true,
    bruit: 0, graine: 1, kv: 1, kh: 1, hImage: null, horizon: 0, elevMin: -50, ...o };
  const W = p.W, H = p.hImage ? 2 * Math.round(p.hImage / 2) : W / 2, degPx = 360 / W, sc = p.scene;
  const cap = p.cap * toRad, route = (p.cap + p.ecartRoute) * toRad, sinR = Math.sin(route), cosR = Math.cos(route);
  const pente = sc.pente, penteAngle = Math.atan(pente);
  // le sol monte devant : la caméra est inclinée du tangage relatif à la route plus la pente
  const up = upDepuis(p.tangage + penteAngle * toDeg, p.roulis, p.cap), M = matriceCamera(up);
  const rnd = prng(p.graine * 7919 + 13), dedans = H / 2;
  const bas = new Uint8ClampedArray(W * (H - dedans));
  // vérité exacte : direction de la route (avec la pente) vue de la caméra, verticale vraie
  const dMonde = [sinR * Math.cos(penteAngle), cosR * Math.cos(penteAngle), Math.sin(penteAngle)];
  const dCam = [0, 1, 2].map((k) => M[0][k] * dMonde[0] + M[1][k] * dMonde[1] + M[2][k] * dMonde[2]);  // Mᵗ · d
  const a1 = unitaire([-dCam[2] * dCam[0], -dCam[2] * dCam[1], 1 - dCam[2] * dCam[2]]), a2 = cross(dCam, a1);
  const verite = { tangage: -Math.asin(dCam[2]) * toDeg, cap: (Math.atan2(dCam[0], dCam[1]) - cap) * toDeg, roulis: -Math.atan2(dot(up, a2), dot(up, a1)) * toDeg };
  // décalages d'échantillons : centre, quatre coins (détection des bords), 4×4 (sur-échantillonnage)
  const coins = [[-0.4, -0.4], [0.4, -0.4], [-0.4, 0.4], [0.4, 0.4]], ss = [-0.375, -0.125, 0.125, 0.375];
  const colTrig = (dx) => {
    const s = new Float64Array(W), c = new Float64Array(W);
    for (let i = 0; i < W; i++) { const a = ((i + 0.5 + dx) / W - 0.5) * 2 * Math.PI * p.kh + cap; s[i] = Math.sin(a); c[i] = Math.cos(a); }
    return [s, c];
  };
  const trig = new Map();
  for (const dx of [0, -0.4, 0.4, ...ss]) trig.set(dx, colTrig(dx));
  // lancer de rayon : renvoie [x latéral route, y le long, est, nord] du sol touché, ou null (ciel)
  const sol = (sinA, cosA, sinE, cosE) => {
    const vx = sinA * cosE, vy = cosA * cosE, vz = sinE;
    const wE = M[0][0] * vx + M[0][1] * vy + M[0][2] * vz, wN = M[1][0] * vx + M[1][1] * vy + M[1][2] * vz, wZ = M[2][0] * vx + M[2][1] * vy + M[2][2] * vz;
    const wy = wE * sinR + wN * cosR;  // le long de la route
    let t = -p.hauteurCam / (wZ - pente * wy);
    if (!(t > 0) || t > 400) return null;
    if (sc.courbeV) {  // profil en long convexe : z = pente·y − κv·y²/2, quelques itérations
      for (let it = 0; it < 8; it++) {
        const y = t * wy, zg = pente * y - sc.courbeV * y * y / 2;
        const f = t * wZ + p.hauteurCam - zg, df = wZ - pente * wy + sc.courbeV * y * wy;
        t -= f / df;
        if (!(t > 0)) return null;
      }
    }
    const E = t * wE, N = t * wN, y = E * sinR + N * cosR, xr = E * cosR - N * sinR;
    return [xr + p.xCam - sc.courbe * y * y / 2, y, E, N];
  };
  const texture = (e, n) => { const v = Math.sin(Math.floor(e / 0.15) * 12.9898 + Math.floor(n / 0.15) * 78.233) * 43758.5453; return v - Math.floor(v); };
  const CIEL = 130, SOL = 55;
  for (let j = dedans; j < H; j++) {
    const row = j - dedans, elev = (dy) => -((j + 0.5 + dy) - H / 2 - p.horizon) * degPx * p.kv * toRad;
    if (elev(0) * toDeg < p.elevMin) { bas.fill(SOL, row * W, (row + 1) * W); continue; }  // nadir : voiture, hors étude
    const eC = elev(0), sE = Math.sin(eC), cE = Math.cos(eC);
    const eCoins = coins.map(([, dy]) => { const e = elev(dy); return [Math.sin(e), Math.cos(e)]; });
    const eSs = ss.map((dy) => { const e = elev(dy); return [Math.sin(e), Math.cos(e)]; });
    const [sC, cC] = trig.get(0);
    for (let i = 0; i < W; i++) {
      const g0 = sol(sC[i], cC[i], sE, cE);
      let valeur;
      if (!g0) valeur = CIEL;
      else {
        const base = p.grain ? 40 + 30 * texture(g0[2], g0[3]) : SOL;
        const centre = peint(sc, g0[0], g0[1]);
        let melange = false;
        for (let k = 0; k < 4 && !melange; k++) {
          const [s, c] = trig.get(coins[k][0]);
          const g = sol(s[i], c[i], eCoins[k][0], eCoins[k][1]);
          if (!g || peint(sc, g[0], g[1]) !== centre) melange = true;
        }
        if (!melange) valeur = centre ? 255 : base;
        else {
          let n = 0, tot = 0;
          for (let a = 0; a < 4; a++) {
            const [s, c] = trig.get(ss[a]);
            for (let b = 0; b < 4; b++) {
              const g = sol(s[i], c[i], eSs[b][0], eSs[b][1]);
              tot++;
              if (g && peint(sc, g[0], g[1])) n++;
            }
          }
          valeur = (n / tot) * 255 + (1 - n / tot) * base;
        }
      }
      bas[row * W + i] = valeur + (p.bruit ? gauss(rnd) * p.bruit : 0);
    }
  }
  return { W, H, bas, degRang: 180 / H, degCol: 360 / W, verite, up, parametres: p };
}

/** PNG du panorama entier (moitié haute noire) pour Dessus.loadPano. */
function enBlob(pano) {
  const { W, H, bas } = pano, canvas = new OffscreenCanvas(W, H), context = canvas.getContext("2d");
  const image = context.createImageData(W, H), { data } = image, d = H / 2;
  for (let k = 0; k < W * d; k++) { const v = bas[k], q = 4 * (W * d + k); data[q] = data[q + 1] = data[q + 2] = v; data[q + 3] = 255; }
  for (let k = 0; k < W * d; k++) data[4 * k + 3] = 255;
  context.putImageData(image, 0, 0);
  return canvas.convertToBlob({ type: "image/png" });
}

// ---------------------------------------------------------------------------------------------------------------
// Détection des marquages dans le panorama, ajustement de grands cercles, point de fuite

/**
 * Points de marquage de la moitié basse, entre deux élévations. Seuil de clarté local : fond (moyenne des pixels sous le seuil
 * grossier, fenêtre glissante) et niveau de peinture (percentile 99,7). Sur chaque rangée, chaque trace claire est franchie
 * au demi-niveau, à une fraction de pixel : une trace étroite (≤ 0,30 m au sol) donne son centre (kind 0), une trace large
 * (bande de passage piéton, 0,35 à 1 m) ses deux bords (kind −1 gauche, +1 droit). Chaque point est une direction unitaire
 * dans le repère de l'image (x à droite, y vers l'avant au centre de l'image, z en haut).
 */
function extrairePoints(pano, o = {}) {
  const { elevMin = -22, elevMax = -2.5, hauteur = 2.05, azMax = 181, largeurEtroite = 0.30, largeurLarge = [0.35, 1.0] } = o;
  const { W, H, bas, degRang, degCol } = pano, d0 = H / 2;
  const jMin = Math.max(d0, Math.ceil(-elevMax / degRang - 0.5 + H / 2)), jMax = Math.min(H - 1, Math.floor(-elevMin / degRang - 0.5 + H / 2));
  const R = jMax - jMin + 1;
  if (R < 5) return { points: [], note: "plage d'élévations vide" };
  const g = (j, i) => bas[(j - d0) * W + i];
  // seuil grossier : médiane + max(35, 8 MAD) sur un échantillon
  const echantillon = [];
  for (let j = jMin; j <= jMax; j += 2) for (let i = 0; i < W; i += 7) echantillon.push(g(j, i));
  echantillon.sort((a, b) => a - b);
  const mediane = echantillon[echantillon.length >> 1], mad = echantillon.map((v) => Math.abs(v - mediane)).sort((a, b) => a - b)[echantillon.length >> 1];
  const seuil0 = mediane + Math.max(35, 8 * 1.4826 * mad), peinture = echantillon[Math.floor(0.997 * (echantillon.length - 1))];
  if (peinture - mediane < 60) return { points: [], note: "pas de marquage assez clair" };
  // fond local : intégrales des pixels sous le seuil grossier (fenêtre ±48 colonnes, ±10 rangées)
  const S = new Float64Array((R + 1) * (W + 1)), N = new Float64Array((R + 1) * (W + 1));
  for (let r = 0; r < R; r++) {
    let sr = 0, nr = 0;
    for (let i = 0; i < W; i++) {
      const v = g(jMin + r, i);
      if (v < seuil0) { sr += v; nr++; }
      S[(r + 1) * (W + 1) + i + 1] = S[r * (W + 1) + i + 1] + sr;
      N[(r + 1) * (W + 1) + i + 1] = N[r * (W + 1) + i + 1] + nr;
    }
  }
  const fond = (r, i) => {
    const r0 = Math.max(0, r - 10), r1 = Math.min(R, r + 11), i0 = Math.max(0, i - 48), i1 = Math.min(W, i + 49);
    const a = (r1) * (W + 1), b = (r0) * (W + 1);
    const s = S[a + i1] - S[a + i0] - S[b + i1] + S[b + i0], n = N[a + i1] - N[a + i0] - N[b + i1] + N[b + i0];
    return n > 0 ? s / n : mediane;
  };
  const points = [];
  for (let j = jMin; j <= jMax; j++) {
    const r = j - jMin, elev = -((j + 0.5) - H / 2) * degRang, distance = hauteur / Math.tan(-elev * toRad);
    const sE = Math.sin(elev * toRad), cE = Math.cos(elev * toRad);
    let i = 0;
    while (i < W) {
      const fd = fond(r, i), seuil = fd + Math.max(30, 0.4 * (peinture - fd));
      if (!(g(j, i) > seuil)) { i++; continue; }
      let a = i, pic = g(j, i);
      while (i < W && g(j, i) > fond(r, i) + Math.max(30, 0.4 * (peinture - fond(r, i)))) { pic = Math.max(pic, g(j, i)); i++; }
      const b = i - 1;
      if (a === 0 || b === W - 1) continue;
      if (pic < fd + 0.8 * (peinture - fd)) continue;  // bout de tiret, rangée partielle
      const niveau = (fd + pic) / 2;
      while (g(j, a) < niveau) a++;  // le franchissement du demi-niveau est à l'intérieur de la trace
      let c = b;
      while (g(j, c) < niveau) c--;
      if (a === 0 || c === W - 1) continue;
      const xg = (a - 1) + (niveau - g(j, a - 1)) / (g(j, a) - g(j, a - 1)), xd = c + (g(j, c) - niveau) / (g(j, c) - g(j, c + 1));
      const azCentre = (((xg + xd) / 2 + 0.5) / W - 0.5) * 2 * Math.PI;
      if (Math.abs(Math.cos(azCentre)) < 0.25) { continue; }
      // largeur perpendiculaire à une ligne qui va vers l'avant : écart d'azimut × distance × cos(azimut)
      const largeur = (xd - xg) * degCol * toRad * distance * Math.abs(Math.cos(azCentre));
      const vecteur = (x) => {
        const az = ((x + 0.5) / W - 0.5) * 360;
        if (Math.abs(az) > azMax) return null;
        return [Math.sin(az * toRad) * cE, Math.cos(az * toRad) * cE, sE];
      };
      if (largeur <= largeurEtroite) { const v = vecteur((xg + xd) / 2); if (v) points.push({ p: v, kind: 0, j }); }
      else if (largeur >= largeurLarge[0] && largeur <= largeurLarge[1]) {
        const v1 = vecteur(xg), v2 = vecteur(xd);
        if (v1) points.push({ p: v1, kind: -1, j });
        if (v2) points.push({ p: v2, kind: 1, j });
      }
    }
  }
  return { points, seuil0, peinture, mediane };
}

/** Normale du plan (grand cercle) ajustée aux points par moindres carrés : vecteur propre de plus petite valeur propre. */
function ajusterCercle(pts) {
  const C = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (const { p } of pts) for (let a = 0; a < 3; a++) for (let b = 0; b < 3; b++) C[a][b] += p[a] * p[b];
  const { valeurs, vecteurs } = propres3(C);
  return { n: vecteurs[0], rms: Math.sqrt(Math.max(0, valeurs[0]) / pts.length) };
}
/** Étendue angulaire (degrés) de points sur leur grand cercle : 360° moins le plus grand vide. */
function etendue(pts, n) {
  const b1 = unitaire(cross(n, Math.abs(n[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0])), b2 = cross(n, b1);
  const angles = pts.map(({ p }) => Math.atan2(dot(p, b2), dot(p, b1))).sort((x, y) => x - y);
  let trou = angles[0] + 2 * Math.PI - angles[angles.length - 1];
  for (let k = 1; k < angles.length; k++) trou = Math.max(trou, angles[k] - angles[k - 1]);
  return (2 * Math.PI - trou) * toDeg;
}

/** RANSAC de grands cercles sur les points de centre : { cercles : [{ n, nb, arc, rms }] }, du mieux garni au moins garni. */
function cerclesRansac(pts, o = {}) {
  const { tolDeg = 0.15, minPts = 25, minArc = 6, essais = 500, max = 8, graine = 3 } = o;
  const tol = Math.sin(tolDeg * toRad), rnd = prng(graine), cercles = [];
  let reste = pts.slice();
  while (cercles.length < max && reste.length >= minPts) {
    let meilleur = null;
    for (let t = 0; t < essais; t++) {
      const i = Math.floor(rnd() * reste.length), j = Math.floor(rnd() * reste.length);
      if (i === j) continue;
      const c = cross(reste[i].p, reste[j].p), s = norme(c);
      if (s < Math.sin(4 * toRad)) continue;
      const n = [c[0] / s, c[1] / s, c[2] / s];
      let nb = 0;
      for (const { p } of reste) if (Math.abs(dot(n, p)) < tol) nb++;
      if (!meilleur || nb > meilleur.nb) meilleur = { n, nb };
    }
    if (!meilleur || meilleur.nb < minPts) break;
    let n = meilleur.n, inliers = [];
    for (let it = 0; it < 4; it++) {
      inliers = reste.filter(({ p }) => Math.abs(dot(n, p)) < tol);
      if (inliers.length < 3) break;
      n = ajusterCercle(inliers).n;
    }
    const arc = inliers.length >= 3 ? etendue(inliers, n) : 0;
    const marque = new Set(inliers);
    if (inliers.length >= minPts && arc >= minArc) cercles.push({ n, nb: inliers.length, arc, rms: ajusterCercle(inliers).rms });
    reste = reste.filter((q) => !marque.has(q));
  }
  return cercles;
}

/**
 * Direction de fuite : intersection des grands cercles deux à deux (n_i × n_j), moyenne pondérée par sin² de l'angle entre
 * les cercles (deux cercles presque confondus ne donnent rien) et par leur étendue ; en repli, moindres carrés sur tous les
 * cercles. Rend { d (vers l'avant), dMC, angleMin (degrés, plus petit angle entre deux cercles), paires }.
 */
function fuite(cercles) {
  if (cercles.length < 2) return null;
  let somme = [0, 0, 0], angleMin = 180, paires = 0;
  for (let i = 0; i < cercles.length; i++) {
    for (let j = i + 1; j < cercles.length; j++) {
      const c = cross(cercles[i].n, cercles[j].n), s = norme(c);
      if (s < 1e-4) continue;
      let d = [c[0] / s, c[1] / s, c[2] / s];
      if (d[1] < 0) d = d.map((v) => -v);
      const w = s * s * cercles[i].arc * cercles[j].arc;
      somme = somme.map((v, k) => v + w * d[k]);
      angleMin = Math.min(angleMin, Math.asin(Math.min(1, s)) * toDeg);
      paires++;
    }
  }
  if (!paires) return null;
  const d = unitaire(somme), C = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (const { n, arc } of cercles) for (let a = 0; a < 3; a++) for (let b = 0; b < 3; b++) C[a][b] += arc * n[a] * n[b];
  let dMC = propres3(C).vecteurs[0];
  if (dMC[1] < 0) dMC = dMC.map((v) => -v);
  return { d, dMC, angleMin, paires };
}

/** Repère de roulis autour d'une direction de fuite d : a1 = verticale de la caméra perpendiculaire à d, a2 = d × a1. */
function reperePlan(d) {
  const a1 = unitaire([-d[2] * d[0], -d[2] * d[1], 1 - d[2] * d[2]]);
  return { a1, a2: cross(d, a1) };
}

/**
 * Lignes parallèles à d : chaque point donne l'angle φ de son plan (n = cos φ a2 + sin φ a1) ; les points sont groupés par
 * écart (gap, degrés) entre angles voisins, hors du voisinage de d (gammaMin) où φ est mal défini. Une ligne : { phi (rad),
 * sigma (rad, erreur de sa moyenne), nb, kind }.
 */
function lignesParAngle(points, d, o = {}) {
  const { gammaMin = 4, ecartDeg = 0.6, minPts = 12 } = o, { a1, a2 } = reperePlan(d), lignes = [];
  for (const kinds of [[0], [-1, 1]]) {
    const liste = [];
    for (const { p, kind } of points) {
      if (!kinds.includes(kind)) continue;
      const gamma = Math.asin(Math.min(1, norme(cross(p, d)))) * toDeg;
      if (gamma < gammaMin || dot(p, d) < 0) continue;  // devant seulement : derrière, p·d < 0 (même plan, autre moitié)
      let phi = Math.atan2(-dot(p, a2), dot(p, a1));
      if (phi > Math.PI / 2) phi -= Math.PI;
      if (phi < -Math.PI / 2) phi += Math.PI;
      liste.push({ phi, w: Math.sin(gamma * toRad) ** 2, kind });
    }
    liste.sort((x, y) => x.phi - y.phi);
    let groupe = [];
    const clore = () => {
      if (groupe.length >= minPts) {
        const w = groupe.reduce((t, q) => t + q.w, 0), phi = groupe.reduce((t, q) => t + q.w * q.phi, 0) / w;
        const v = groupe.reduce((t, q) => t + q.w * (q.phi - phi) ** 2, 0) / w;
        lignes.push({ phi, sigma: Math.sqrt(v / groupe.length), ecart: Math.sqrt(v), nb: groupe.length, kind: kinds[0] === 0 ? 0 : groupe[0].kind });
      }
      groupe = [];
    };
    for (const q of liste) {
      if (groupe.length && (q.phi - groupe[groupe.length - 1].phi) * toDeg > ecartDeg) clore();
      groupe.push(q);
    }
    clore();
  }
  return lignes.sort((x, y) => x.phi - y.phi);
}

/**
 * (A1) Tangage et cap par point de fuite des marquages, calculés sur l'équirectangulaire. Rend { tangage, cap (par rapport au
 * centre de l'image), d, angleMin, cercles, lignes, nbPoints } ou { echec }.
 */
function pointDeFuite(pano, o = {}) {
  const { points, note } = extrairePoints(pano, o);
  if (!points || points.length < 40) return { echec: note || `${points?.length ?? 0} points` };
  const cercles = cerclesRansac(points.filter((q) => q.kind === 0), o);
  const f = fuite(cercles);
  if (!f) return { echec: `${cercles.length} cercle(s)`, cercles };
  const d = o.moindresCarres ? f.dMC : f.d;
  const lignes = lignesParAngle(points, d, o);
  return { tangage: -Math.asin(d[2]) * toDeg, cap: Math.atan2(d[0], d[1]) * toDeg, d, angleMin: f.angleMin, cercles, lignes, nbPoints: points.length,
    ecartMC: Math.hypot(...[0, 1, 2].map((k) => f.d[k] - f.dMC[k])) * toDeg };
}

// ---------------------------------------------------------------------------------------------------------------
// (A2) Roulis (et hauteur) par des largeurs de référence

/**
 * Roulis par les écarts connus entre lignes : φ_i = ρ + atan((s_g + W_i) / H), ρ roulis (positif : penché à droite), s_g
 * position latérale de la caméra par rapport à la première ligne du groupe g, W_i écart connu de la ligne dans son groupe (m),
 * H hauteur de la caméra (connue, ou inconnue avec ajusterH). groupes : [{ kind (0 : centre, 1 : bords), offsets (m, de la gauche
 * à la droite), choix (indices à garder parmi les lignes de ce type triées, facultatif) }]. Les groupes ont chacun leur
 * décalage s_g (la position du passage piéton par rapport aux lignes de rive n'est pas connue).
 * Rend { roulis (°), hauteur, decalages, sigmaRoulis (°, pour sigmaAng degrés par ligne), sigmaHauteur, residu (°),
 * sensibilite (m par degré de roulis : variation de l'écart apparent entre les deux lignes extrêmes), conditionnement } ou { echec }.
 */
function roulisParLargeurs(lignes, H, groupes, o = {}) {
  const { ajusterH = false, sigmaAng = 0.03 } = o, obs = [];
  groupes.forEach((gr, g) => {
    let l = lignes.filter((q) => (gr.kind === 0 ? q.kind === 0 : q.kind !== 0));
    if (gr.choix) l = gr.choix.map((k) => l[k < 0 ? l.length + k : k]).filter(Boolean);
    if (l.length !== gr.offsets.length) obs.push({ echec: `groupe ${g} : ${l.length} ligne(s) au lieu de ${gr.offsets.length}` });
    else l.forEach((q, k) => obs.push({ phi: q.phi, W: gr.offsets[k], g, sigma: Math.max(q.sigma, sigmaAng * toRad) }));
  });
  const mauvais = obs.find((q) => q.echec);
  if (mauvais) return { echec: mauvais.echec };
  const G = groupes.length, n = obs.length, np = 1 + G + (ajusterH ? 1 : 0);
  if (n < np) return { echec: `${n} équation(s) pour ${np} inconnues` };
  const modele = (v, q) => v[0] + Math.atan((v[1 + q.g] + q.W) / (ajusterH ? v[1 + G] : H));
  const residus = (v) => obs.map((q) => (q.phi - modele(v, q)) / q.sigma);
  const jacobienne = (v, poids) => obs.map((q) => v.map((_, k) => {
    const h = 1e-7, y = v.slice();
    y[k] += h;
    return (modele(y, q) - modele(v, q)) / h / (poids ? q.sigma : 1);
  }));
  let x = [0, ...groupes.map((_, g) => {
    const l = obs.filter((q) => q.g === g);
    return l.reduce((t, q) => t + H * Math.tan(q.phi) - q.W, 0) / l.length;
  })];
  if (ajusterH) x.push(H);
  let lambda = 1e-3, e = residus(x), sse = e.reduce((t, v) => t + v * v, 0);
  for (let it = 0; it < 80; it++) {
    const J = jacobienne(x, true);
    const A = x.map((_, a) => x.map((__, b) => J.reduce((t, row) => t + row[a] * row[b], 0) * (a === b ? 1 + lambda : 1)));
    const b = x.map((_, a) => J.reduce((t, row, i) => t + row[a] * e[i], 0));
    const dx = resoudre(A, b);
    if (!dx) return { echec: "système singulier" };
    const y = x.map((v, k) => v + dx[k]), ey = residus(y), sy = ey.reduce((t, v) => t + v * v, 0);
    if (sy < sse) { x = y; e = ey; const fini = Math.abs(sse - sy) < 1e-14 * (1 + sse); sse = sy; lambda = Math.max(1e-9, lambda / 5); if (fini) break; }
    else lambda *= 8;
  }
  // incertitude pour sigmaAng par ligne : cov = σ² (JᵗJ)⁻¹
  const Ju = jacobienne(x, false), F = x.map((_, a) => x.map((__, b) => Ju.reduce((t, row) => t + row[a] * row[b], 0)));
  const cov = inverse(F), s2 = (sigmaAng * toRad) ** 2;
  const hauteur = ajusterH ? x[1 + G] : H;
  // écart apparent entre les deux lignes extrêmes du premier groupe : w = H tan(φ − ρ) ; ∂w/∂ρ = −H (1 + (w/H)²)
  const q0 = obs.filter((q) => q.g === 0), premier = q0[0], dernier = q0[q0.length - 1];
  const wDe = (q) => x[1] + q.W, sens = hauteur * ((1 + (wDe(dernier) / hauteur) ** 2) - (1 + (wDe(premier) / hauteur) ** 2)) * toRad;
  const rms = Math.sqrt(obs.reduce((t, q, i) => t + (e[i] * q.sigma) ** 2, 0) / n) * toDeg;
  return { roulis: x[0] * toDeg, hauteur, decalages: x.slice(1, 1 + G), rmsLignes: rms,
    sigmaRoulis: cov ? Math.sqrt(Math.max(0, cov[0][0] * s2)) * toDeg : NaN, sigmaHauteur: cov && ajusterH ? Math.sqrt(Math.max(0, cov[1 + G][1 + G] * s2)) : NaN,
    sensibilite: sens, nbLignes: n };
}

// ---------------------------------------------------------------------------------------------------------------
// (B) Échelles de la vue du dessus en travers et en long

/** Image de la route de la vue du dessus : brillance (0-765) rééchantillonnée dans le repère de la route (cap en degrés). */
function rasterRoute(sample, cap, { lat = [-6, 6], long = [-14, 14], pas = 0.015 } = {}) {
  const th = cap * toRad, ua = [Math.sin(th), Math.cos(th)], us = [ua[1], -ua[0]];
  const nx = Math.round((lat[1] - lat[0]) / pas), ny = Math.round((long[1] - long[0]) / pas), v = new Float32Array(nx * ny);
  for (let r = 0; r < ny; r++) {
    const a = long[0] + (r + 0.5) * pas;
    for (let c = 0; c < nx; c++) {
      const l = lat[0] + (c + 0.5) * pas;
      v[r * nx + c] = sample(a * ua[0] + l * us[0], a * ua[1] + l * us[1]);
    }
  }
  return { v, nx, ny, lat, long, pas };
}
/** Composantes connexes (4-voisinage) des pixels clairs : { n, l (centroïde en travers), a (en long), minL, maxL, minA, maxA }. */
function composantes(raster, seuil = 480, minPixels = 150) {
  const { v, nx, ny, lat, long, pas } = raster, vu = new Uint8Array(nx * ny), pile = new Int32Array(nx * ny), res = [];
  for (let s = 0; s < nx * ny; s++) {
    if (vu[s] || !(v[s] > seuil)) continue;
    let top = 0, n = 0, sl = 0, sa = 0, minL = Infinity, maxL = -Infinity, minA = Infinity, maxA = -Infinity;
    pile[top++] = s; vu[s] = 1;
    while (top) {
      const k = pile[--top], c = k % nx, r = (k - c) / nx, l = lat[0] + (c + 0.5) * pas, a = long[0] + (r + 0.5) * pas;
      n++; sl += l; sa += a;
      if (l < minL) minL = l; if (l > maxL) maxL = l; if (a < minA) minA = a; if (a > maxA) maxA = a;
      for (const t of [k - 1, k + 1, k - nx, k + nx]) {
        if (t < 0 || t >= nx * ny || vu[t] || !(v[t] > seuil)) continue;
        if ((t === k - 1 && c === 0) || (t === k + 1 && c === nx - 1)) continue;
        vu[t] = 1; pile[top++] = t;
      }
    }
    if (n >= minPixels) res.push({ n, l: sl / n, a: sa / n, minL: minL - pas / 2, maxL: maxL + pas / 2, minA: minA - pas / 2, maxA: maxA + pas / 2 });
  }
  return res;
}
/** Pente de la droite des moindres carrés y = s x + c. */
function pente(xs, ys) {
  const n = xs.length, mx = xs.reduce((t, v) => t + v, 0) / n, my = ys.reduce((t, v) => t + v, 0) / n;
  let sxy = 0, sxx = 0;
  for (let i = 0; i < n; i++) { sxy += (xs[i] - mx) * (ys[i] - my); sxx += (xs[i] - mx) ** 2; }
  return sxy / sxx;
}
/**
 * Échelles mesurées sur la vue du dessus de la scène sceneEchelle (caméra au centre de la voie, route au cap de la photo) :
 * travers (bandes de 0,50 m à 8 m : pente des centres apparents / vrais ; largeur de voie de 3,50 m à 8 m derrière et à 13 m
 * devant) et long (tirets de 3 m : longueur apparente / 3 m, devant de 3,5 à 13 m, derrière ; la longueur des bandes, 4 m, à 8 m).
 * Chaque échelle vaut 1 si la vue est juste, > 1 si elle étire. NaN si l'objet n'est pas retrouvé.
 */
function mesurerEchelles(sample, cap) {
  const comp = composantes(rasterRoute(sample, cap)), raster = rasterRoute(sample, cap);
  const bandes = comp.filter((c) => c.maxA - c.minA > 2 && c.maxA - c.minA < 6 && c.maxL - c.minL > 0.25 && c.maxL - c.minL < 0.9 && c.a > 3 && c.a < 13 && Math.abs(c.l) < 3.2)
    .sort((x, y) => x.l - y.l);
  const vrais = [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5];
  const res = { bandes: NaN, bandesLong: NaN, voieArriere: NaN, voieAvant: NaN, longAvant: NaN, longArriere: NaN, notes: [] };
  if (bandes.length === 6) {
    res.bandes = pente(vrais, bandes.map((c) => c.l));
    res.bandesLong = bandes.reduce((t, c) => t + (c.maxA - c.minA), 0) / 6 / 4;
  } else res.notes.push(`${bandes.length} bandes`);
  const voie = (a0, a1) => {  // centres des deux lignes continues dans la bande a0..a1 (m, apparents)
    const r0 = Math.round((a0 - raster.long[0]) / raster.pas), r1 = Math.round((a1 - raster.long[0]) / raster.pas);
    const centre = (l0, l1) => {
      let s = 0, n = 0;
      for (let r = r0; r < r1; r++) {
        for (let c = Math.round((l0 - raster.lat[0]) / raster.pas); c < Math.round((l1 - raster.lat[0]) / raster.pas); c++) {
          if (raster.v[r * raster.nx + c] > 480) { s += raster.lat[0] + (c + 0.5) * raster.pas; n++; }
        }
      }
      return n > 20 ? s / n : NaN;
    };
    return (centre(0.7, 3.0) - centre(-3.0, -0.7)) / 3.5;
  };
  res.voieArriere = voie(-10, -6);
  res.voieAvant = voie(12, 13.9);
  const tir = comp.filter((c) => c.l > 3.2 && c.l < 4.8 && c.maxA - c.minA > 1.2 && c.maxA - c.minA < 4.8 && c.minA > -13.9 && c.maxA < 13.9);
  const avant = tir.filter((c) => c.a > 3.5), arriere = tir.filter((c) => c.a < -3.5);
  const moyenne = (l) => (l.length ? l.reduce((t, c) => t + (c.maxA - c.minA) / 3, 0) / l.length : NaN);
  res.longAvant = moyenne(avant);
  res.longArriere = moyenne(arriere);
  res.nbTirets = [avant.length, arriere.length];
  return res;
}

export { toRad, toDeg, T1, T3, tirets, scene, sceneRoute, sceneEchelle, upDepuis, genererPanorama, enBlob, extrairePoints, cerclesRansac, fuite,
  lignesParAngle, pointDeFuite, roulisParLargeurs, rasterRoute, composantes, mesurerEchelles, reperePlan };
