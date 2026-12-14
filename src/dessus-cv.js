// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Calculs purs de vision par ordinateur de la vue du dessus (corrélation, passe-haut,
// FFT 2D, moindres carrés, recalage des raccords et détection des lignes/bords) :
// aucune dépendance DOM, WebGL ou réseau.

const toRad = Math.PI / 180;
const REACH = 15;  // m : portée de la vue
const SIZE = 1024;  // px : côté de l'image des calculs (hauteur, raccords, position), soit 3 cm par pixel
const GRID = 0.05, ALONG = 12, SIDE = 8, CAR_GAP = 3.2, ROAD = 6;  // m : pas, demi-longueur et demi-largeur du repère, véhicule, chaussée

// grain de la chaussée le montre, sans donnée extérieure. L'inclinaison commune aux deux photos s'y annule.
const MIN_NCC = 0.2, MIN_HEIGHT = 1.5, MAX_HEIGHT = 2.6;  // corrélation exigée d'une mesure et hauteurs plausibles (m)
const median = (list) => {
  if (!list.length) return undefined;
  const sorted = [...list].sort((a, b) => a - b), k = sorted.length >> 1;
  return sorted.length % 2 ? sorted[k] : (sorted[k - 1] + sorted[k]) / 2;
};

/** Flou en boîte (2r + 1 px de côté, bords prolongés), en deux passes à somme glissante (coût indépendant de r) : lignes,
 * puis colonnes, toutes les colonnes ensemble (une somme par colonne, lecture ligne par ligne). Mêmes opérations dans le
 * même ordre que la version à fermetures : résultat identique au bit près. out : tampon de sortie (à fournir, ne doit pas
 * être source), sinon un tableau neuf. */
let blurMiddle = new Float32Array(0), blurSums = new Float64Array(0);
function boxBlur(source, r, n = SIZE, out = new Float32Array(source.length)) {
  if (blurMiddle.length < source.length) blurMiddle = new Float32Array(source.length);
  if (blurSums.length < n) blurSums = new Float64Array(n);
  const middle = blurMiddle, sums = blurSums, width = 2 * r + 1, invWidth = 1 / width, last = n - 1;
  const interior = n > width;
  for (let l = 0; l < n; l++) {  // lignes
    const base = l * n;
    let sum = 0;
    for (let k = -r; k <= r; k++) sum += source[base + (k < 0 ? 0 : k > last ? last : k)];
    if (interior) {
      for (let k = 0; k < r; k++) {
        middle[base + k] = sum * invWidth;
        sum += source[base + k + r + 1] - source[base];
      }
      for (let k = r; k < n - r - 1; k++) {
        middle[base + k] = sum * invWidth;
        sum += source[base + k + r + 1] - source[base + k - r];
      }
      for (let k = n - r - 1; k < n; k++) {
        middle[base + k] = sum * invWidth;
        sum += source[base + last] - source[base + k - r];
      }
    } else {
      for (let k = 0; k < n; k++) {
        middle[base + k] = sum * invWidth;
        const hi = k + r + 1, lo = k - r;
        sum += source[base + (hi > last ? last : hi)] - source[base + (lo < 0 ? 0 : lo)];
      }
    }
  }
  sums.fill(0, 0, n);  // colonnes
  for (let k = -r; k <= r; k++) {
    const row = (k < 0 ? 0 : k > last ? last : k) * n;
    for (let c = 0; c < n; c++) sums[c] += middle[row + c];
  }
  if (interior) {
    for (let k = 0; k < r; k++) {
      const hi = (k + r + 1) * n, row = k * n;
      for (let c = 0; c < n; c++) {
        out[row + c] = sums[c] * invWidth;
        sums[c] += middle[hi + c] - middle[c];
      }
    }
    for (let k = r; k < n - r - 1; k++) {
      const hi = (k + r + 1) * n, lo = (k - r) * n, row = k * n;
      for (let c = 0; c < n; c++) {
        out[row + c] = sums[c] * invWidth;
        sums[c] += middle[hi + c] - middle[lo + c];
      }
    }
    const lastRow = last * n;
    for (let k = n - r - 1; k < n; k++) {
      const lo = (k - r) * n, row = k * n;
      for (let c = 0; c < n; c++) {
        out[row + c] = sums[c] * invWidth;
        sums[c] += middle[lastRow + c] - middle[lo + c];
      }
    }
  } else {
    for (let k = 0; k < n; k++) {
      const hi = (k + r + 1 > last ? last : k + r + 1) * n, lo = (k - r < 0 ? 0 : k - r) * n, row = k * n;
      for (let c = 0; c < n; c++) {
        out[row + c] = sums[c] * invWidth;
        sums[c] += middle[hi + c] - middle[lo + c];
      }
    }
  }
  return out;
}

/** Passe-haut d'une image de gris (SIZE x SIZE) : gris moins trois flous de 8 px (presque une gaussienne). Tampons des
 * flous gardés d'un appel à l'autre ; seul le résultat est un tableau neuf. */
let highA = new Float32Array(0), highB = new Float32Array(0);
function highPass(gray) {
  if (highA.length < gray.length) { highA = new Float32Array(gray.length); highB = new Float32Array(gray.length); }
  boxBlur(gray, 8, SIZE, highA);
  boxBlur(highA, 8, SIZE, highB);
  boxBlur(highB, 8, SIZE, highA);
  const high = new Float32Array(gray.length);
  for (let k = 0; k < high.length; k++) high[k] = gray[k] - highA[k];
  return high;
}

let parallaxIdx = new Int32Array(0), parallaxAg = new Float32Array(0), parallaxAg2 = new Float32Array(0);
let parallaxRe = new Float32Array(0), parallaxIm = new Float32Array(0), parallaxQr = new Float32Array(0), parallaxQi = new Float32Array(0);
/** Décalage (m, est et nord) du grain de b par rapport à a, cherché le long de u (±2 m, ±0,5 m en travers), sur les pixels
 * keep : { east, north, ncc }, ou null. Passe grossière par corrélation croisée 2D (FFT à demi-résolution) puis passe fine
 * pleine résolution sur les 3 meilleurs pics séparés. */
function parallax(a, b, keep, u) {
  const M = 2 * REACH / SIZE, reach = Math.round(2 / M), side = 2 * reach + 1, scores = new Float32Array(side * side).fill(NaN);
  const n = keep.length;
  if (!n) return null;
  if (parallaxIdx.length < n) {
    parallaxIdx = new Int32Array(n);
    parallaxAg = new Float32Array(n);
    parallaxAg2 = new Float32Array(n);
  }
  const S = SIZE >> 1, S2 = S * S;
  if (parallaxRe.length < S2) {
    parallaxRe = new Float32Array(S2);
    parallaxIm = new Float32Array(S2);
    parallaxQr = new Float32Array(S2);
    parallaxQi = new Float32Array(S2);
  }
  const idx = parallaxIdx, ag = parallaxAg, ag2 = parallaxAg2, grainA = a.grain, bg = b.grain, bv = b.valid, blen = bv.length;
  const re = parallaxRe, im = parallaxIm, qr = parallaxQr, qi = parallaxQi;
  im.fill(0);
  let minIdx = blen, maxIdx = 0;
  for (let m = 0; m < n; m++) {
    const k = keep[m], v = grainA[k];
    idx[m] = k;
    ag[m] = v;
    ag2[m] = v * v;
    if (k < minIdx) minIdx = k;
    if (k > maxIdx) maxIdx = k;
    im[((k >> 11) * S) + ((k & (SIZE - 1)) >> 1)] += v;
  }
  for (let y = 0; y < S; y++) {
    const y0 = y << 1, r0 = y0 * SIZE, r1 = r0 + SIZE, dst = y * S;
    for (let x = 0; x < S; x++) {
      const x0 = x << 1;
      let sb = 0;
      if (bv[r0 + x0]) sb += bg[r0 + x0];
      if (bv[r0 + x0 + 1]) sb += bg[r0 + x0 + 1];
      if (bv[r1 + x0]) sb += bg[r1 + x0];
      if (bv[r1 + x0 + 1]) sb += bg[r1 + x0 + 1];
      re[dst + x] = sb;
    }
  }
  fft2(re, im, S, false);
  const mask = S - 1;
  for (let ky = 0; ky < S; ky++) {
    const row = ky * S, my = ((S - ky) & mask) * S;
    for (let kx = 0; kx < S; kx++) {
      const k = row + kx, m = my + ((S - kx) & mask);
      const p = re[k], q = im[k], r = re[m], t = im[m];
      const gr = (q + t) * 0.5, gi = (r - p) * 0.5, fr = (p + r) * 0.5, fi = (q - t) * 0.5;
      qr[k] = gr * fr + gi * fi;
      qi[k] = fi * gr - fr * gi;
    }
  }
  fft2(qr, qi, S, true);
  const reachC = (reach + 1) >> 1, tops = [];
  for (let qy = -reachC; qy <= reachC; qy++) {
    const ry = (qy & mask) * S;
    for (let qx = -reachC; qx <= reachC; qx++) {
      if (Math.abs(qx * 2 * M * u[1] - qy * 2 * M * u[0]) > 0.5 + 2 * M) continue;
      const s = qr[ry + (qx & mask)];
      const near = tops.findIndex((t) => Math.max(Math.abs(t.qx - qx), Math.abs(t.qy - qy)) <= 2);
      if (near >= 0) {
        if (s <= tops[near].s) continue;
        tops[near] = { qx, qy, s };
        tops.sort((x, y) => y.s - x.s);
      } else if (tops.length < 3 || s > tops[2].s) {
        tops.push({ qx, qy, s });
        tops.sort((x, y) => y.s - x.s);
        if (tops.length > 3) tops.pop();
      }
    }
  }
  const scoreAt = (qx, qy) => {
    const off = qy * SIZE + qx;
    let ab = 0, aa = 0, bb = 0;
    if (minIdx + off >= 0 && maxIdx + off < blen) {
      for (let m = 0; m < n; m++) {
        const i = idx[m] + off;
        if (!bv[i]) continue;
        const bval = bg[i];
        ab += ag[m] * bval;
        aa += ag2[m];
        bb += bval * bval;
      }
    } else {
      for (let m = 0; m < n; m++) {
        const i = idx[m] + off;
        if (i < 0 || i >= blen || !bv[i]) continue;
        const bval = bg[i];
        ab += ag[m] * bval;
        aa += ag2[m];
        bb += bval * bval;
      }
    }
    return aa && bb ? ab / Math.sqrt(aa * bb) : 0;
  };
  const evalFull = (qx, qy) => {
    if (Math.abs(qx) > reach || Math.abs(qy) > reach || Math.abs(qx * M * u[1] - qy * M * u[0]) > 0.5) return NaN;
    const cell = (qy + reach) * side + qx + reach;
    let score = scores[cell];
    if (Number.isNaN(score)) score = scores[cell] = scoreAt(qx, qy);
    return score;
  };
  let best = -Infinity, bx = 0, by = 0;
  for (const { qx: cx, qy: cy } of tops) {
    const fx = cx << 1, fy = cy << 1;
    for (let dy = -2; dy <= 2; dy++) {
      for (let dx = -2; dx <= 2; dx++) {
        const score = evalFull(fx + dx, fy + dy);
        if (score > best) { best = score; bx = fx + dx; by = fy + dy; }
      }
    }
  }
  if (best === -Infinity) return null;
  const fit = (l, c, r) => {
    const denom = l - 2 * c + r;
    if (Number.isNaN(l) || Number.isNaN(r) || denom >= 0) return 0;  // parabole non concave : pas de maximum réel
    return Math.max(-0.5, Math.min(0.5, (l - r) / (2 * denom)));
  };
  const inside = Math.abs(bx) < reach && Math.abs(by) < reach;
  const dx = inside ? fit(evalFull(bx - 1, by), best, evalFull(bx + 1, by)) : 0;
  const dy = inside ? fit(evalFull(bx, by - 1), best, evalFull(bx, by + 1)) : 0;
  return { east: (bx + dx) * M, north: (by + dy) * M, ncc: best };
}

const percentile = (values, q) => {
  const v = values.filter((x) => !Number.isNaN(x)).sort((a, b) => a - b);
  return v.length ? v[Math.min(v.length - 1, Math.floor(q * v.length))] : NaN;
};
const smooth = (p, r) => {
  const n = p.length, out = new Array(n);
  let sum = 0, count = 0;
  for (let k = 0; k <= Math.min(n - 1, r); k++) {
    const v = p[k];
    if (!Number.isNaN(v)) { sum += v; count++; }
  }
  for (let i = 0; i < n; i++) {
    out[i] = count ? sum / count : NaN;
    const add = i + r + 1, rem = i - r;
    if (add < n) { const va = p[add]; if (!Number.isNaN(va)) { sum += va; count++; } }
    if (rem >= 0) { const vr = p[rem]; if (!Number.isNaN(vr)) { sum -= vr; count--; if (!count) sum = 0; } }
  }
  return out;
};

/** Passe-haut en travers sur une rangée (moyenne glissante sur 2r + 1 colonnes en O(cols)), rend un Float32Array. */
function highPassRow(row, r) {
  const cols = row.length, out = new Float32Array(cols);
  let sum = 0, count = 0;
  for (let k = 0; k <= Math.min(cols - 1, r); k++) {
    const v = row[k];
    if (!Number.isNaN(v)) { sum += v; count++; }
  }
  for (let c = 0; c < cols; c++) {
    const v = row[c];
    out[c] = count && !Number.isNaN(v) ? v - sum / count : NaN;
    const add = c + r + 1, rem = c - r;
    if (add < cols) { const va = row[add]; if (!Number.isNaN(va)) { sum += va; count++; } }
    if (rem >= 0) { const vr = row[rem]; if (!Number.isNaN(vr)) { sum -= vr; count--; if (!count) sum = 0; } }
  }
  return out;
}

/** Images brute et passe-haut dans le repère de la route (cap theta, rad) en une seule lecture : [hp, raw]. */
function roadFrames(sample, theta, along = ALONG, skip = null) {
  const ua = [Math.sin(theta), Math.cos(theta)], us = [ua[1], -ua[0]], cols = Math.round(2 * SIDE / 0.02);
  const rows = Math.round(2 * along / GRID), raw = new Array(rows), hp = new Array(rows);
  for (let r = 0; r < rows; r++) {
    const a = -along + (r + 0.5) * GRID;
    if (skip && skip(a)) continue;
    const row = new Float32Array(cols), ax = a * ua[0], ay = a * ua[1];
    for (let c = 0; c < cols; c++) {
      const s = -SIDE + (c + 0.5) * 0.02;
      row[c] = sample(ax + s * us[0], ay + s * us[1]);
    }
    raw[r] = row;
    hp[r] = highPassRow(row, 15);
  }
  return [hp, raw];
}

/** Image dans le repère de la route (cap theta, rad) : rangées le long (a), colonnes en travers (s, vers la droite), sans le
 * fond (moyenne glissante sur 0,6 m en travers). */
function roadFrame(sample, theta, raw = false, along = ALONG) {  // raw : sans retirer le fond (bords de chaussée)
  const ua = [Math.sin(theta), Math.cos(theta)], us = [ua[1], -ua[0]], cols = Math.round(2 * SIDE / 0.02);
  const rows = Math.round(2 * along / GRID);
  const out = new Array(rows);
  for (let r = 0; r < rows; r++) {
    const a = -along + (r + 0.5) * GRID, row = new Float32Array(cols), ax = a * ua[0], ay = a * ua[1];
    for (let c = 0; c < cols; c++) {
      const s = -SIDE + (c + 0.5) * 0.02;
      row[c] = sample(ax + s * us[0], ay + s * us[1]);
    }
    out[r] = raw ? row : highPassRow(row, 15);
  }
  return out;
}
const sideOf = (c) => -SIDE + (c + 0.5) * 0.02, alongOf = (r) => -ALONG + (r + 0.5) * GRID;

/** Cap de la route (rad) : l'orientation où le profil en travers de l'orthophoto est le plus contrasté (±12° du cap). */
function roadHeading(ortho, heading) {
  const nCols = Math.floor(2 * SIDE / 0.04) + 1, profile = new Float32Array(nCols), vBuf = new Float32Array(50);
  const evalAngle = (d) => {
    const theta = (heading + d) * toRad, ua = [Math.sin(theta), Math.cos(theta)], us = [ua[1], -ua[0]];
    for (let c = 0; c < nCols; c++) {
      const s = -SIDE + c * 0.04, sx = s * us[0], sy = s * us[1];
      let cnt = 0;
      for (let a = -ALONG; a <= ALONG; a += 0.5) {
        const val = ortho(a * ua[0] + sx, a * ua[1] + sy);
        if (!Number.isNaN(val)) vBuf[cnt++] = val;
      }
      if (!cnt) { profile[c] = NaN; continue; }
      const sub = vBuf.subarray(0, cnt);
      sub.sort();
      profile[c] = sub[Math.min(cnt - 1, Math.floor(0.5 * cnt))];
    }
    let sum = 0, count = 0, dSum = 0, d2Sum = 0, dCount = 0;
    const r = 15;
    for (let k = 0; k <= Math.min(nCols - 1, r); k++) {
      const v = profile[k];
      if (!Number.isNaN(v)) { sum += v; count++; }
    }
    for (let i = 0; i < nCols; i++) {
      const v = profile[i];
      if (count && !Number.isNaN(v)) {
        const diff = v - sum / count;
        dSum += diff;
        d2Sum += diff * diff;
        dCount++;
      }
      const add = i + r + 1, rem = i - r;
      if (add < nCols) { const va = profile[add]; if (!Number.isNaN(va)) { sum += va; count++; } }
      if (rem >= 0) { const vr = profile[rem]; if (!Number.isNaN(vr)) { sum -= vr; count--; if (!count) sum = 0; } }
    }
    if (!dCount) return -1;
    const mean = dSum / dCount;
    return d2Sum / dCount - mean * mean;
  };
  let best = heading * toRad, top = -1;
  const peaks = [];
  for (let d = -12; d <= 12; d += 1) {
    const variance = evalAngle(d);
    if (variance > top) { top = variance; best = (heading + d) * toRad; }
    const near = peaks.findIndex((p) => Math.abs(p.d - d) <= 2);
    if (near >= 0) {
      if (variance > peaks[near].v) { peaks[near] = { d, v: variance }; peaks.sort((x, y) => y.v - x.v); }
    } else if (peaks.length < 2 || variance > peaks[1].v) {
      peaks.push({ d, v: variance });
      peaks.sort((x, y) => y.v - x.v);
      if (peaks.length > 2) peaks.pop();
    }
  }
  for (const { d: center } of peaks) {
    for (let d = Math.max(-12, center - 0.75); d <= Math.min(12, center + 0.75); d += 0.25) {
      if (Number.isInteger(d)) continue;
      const variance = evalAngle(d);
      if (variance > top) { top = variance; best = (heading + d) * toRad; }
    }
  }
  return best;
}

/** Décalage en travers de la vue sur l'orthophoto (m, vue moins orthophoto, selon us), par corrélation des profils en
 * travers de la chaussée (ROAD de part et d'autre, hors véhicule) : { shift, us, score } ou null (corrélation sous 0,3).
 * Un appariement ligne à ligne se trompe dès que herbe et bordures donnent des pics. shortcut: recherche sur
 * ±1,2 m, moins qu'un écart entre lignes (2,5 m et plus) ; au-delà, le décalage trouvé serait celui d'une autre ligne. */
function orthoShift(view, ortho, theta) {
  const seen = (a) => Math.abs(a) > CAR_GAP && Math.abs(a) < 11, cols = Math.round(2 * SIDE / 0.02);
  const profile = (frame) => {
    const rows = frame.filter((_, r) => seen(alongOf(r)));
    return smooth(Array.from({ length: cols }, (_, c) => percentile(rows.map((row) => row[c]), 0.9)), 2);
  };
  const pv = profile(roadFrame(view, theta)), po = profile(roadFrame(ortho, theta)), MAX = 60;
  const inside = (c) => Math.abs(sideOf(c)) <= ROAD;
  const score = (lag) => {  // corrélation normée de pv(s) et po(s - lag)
    let n = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0;
    for (let c = Math.max(0, lag); c < Math.min(cols, cols + lag); c++) {
      if (!inside(c)) continue;
      const va = pv[c], vb = po[c - lag];
      if (Number.isNaN(va) || Number.isNaN(vb)) continue;
      n++; sa += va; sb += vb; saa += va * va; sbb += vb * vb; sab += va * vb;
    }
    if (n < 200) return -1;
    const ma = sa / n, mb = sb / n;
    const aa = saa - n * ma * ma, bb = sbb - n * mb * mb, ab = sab - n * ma * mb;
    return aa > 0 && bb > 0 ? ab / Math.sqrt(aa * bb) : -1;
  };
  const scores = Array.from({ length: 2 * MAX + 1 }, (_, k) => score(k - MAX)), best = scores.indexOf(Math.max(...scores));
  if (scores[best] < 0.3 || best === 0 || best === 2 * MAX) return null;  // au bord : le vrai maximum est plus loin
  const [a, b, c] = [scores[best - 1], scores[best], scores[best + 1]], dk = (a - c) / (2 * (a - 2 * b + c)) || 0;
  const ua = [Math.sin(theta), Math.cos(theta)];
  return { shift: (best - MAX + dk) * 0.02, us: [ua[1], -ua[0]], score: scores[best] };
}

// en travers sans la faire varier le long : il ne se confond pas avec le tangage.
// m : tranche, portée, écart de suivi ; tranches par ligne au moins ; écart admis à l'ajustement (m)
const LINE_BIN = 1, LINE_FAR = 10, LINE_GAP = 0.25, LINE_MIN = 3, LINE_FIT = 0.04;
// Balayage de la courbure κ (±3° pour 2 m de hauteur) : pas initial puis affinage autour du minimum
const LINE_KAPPA_MAX = 0.026, LINE_KAPPA_STEP = 0.0005, LINE_KAPPA_FINE = 0.00005;
/** Lignes claires d'un profil en travers (passe-haut, pas de 2 cm) : { s (m en travers, centre de gravité du pic), w (largeur à
 * mi-hauteur, m) }. */
function linePeaks(profile) {
  const top = percentile(profile, 0.98), out = [];
  if (!(top > 60)) return out;  // pas de marquage net
  const floor = Math.max(60, 0.4 * top);
  for (let c = 2; c < profile.length - 2; c++) {
    const v = profile[c];
    if (!(v > floor) || !(v >= profile[c - 1]) || !(v > profile[c + 1])) continue;
    let i = c, j = c;
    while (i > 0 && profile[i - 1] > v / 2) i--;
    while (j < profile.length - 1 && profile[j + 1] > v / 2) j++;
    // largeur à mi-hauteur, bords interpolés entre colonnes
    const left = i > 0 ? i - 1 + (v / 2 - profile[i - 1]) / (profile[i] - profile[i - 1]) : i;
    const right = j < profile.length - 1 ? j + (profile[j] - v / 2) / (profile[j] - profile[j + 1]) : j;
    const width = (right - left) * 0.02;
    if (width < 0.06 || width > 0.45) continue;  // ni grain ni zone claire (bande de passage, tache)
    let sum = 0, weight = 0;
    for (let k = i; k <= j; k++) { sum += profile[k] * k; weight += profile[k]; }
    out.push({ s: sideOf(sum / weight), w: width });
    c = j;
  }
  return out;
}
// Bords de chaussée (enrobé contre accotement, herbe, gravillons), sans peinture : marche de teinte du profil brut, médiane
// de la tranche, pente sur ±EDGE_HALF ; flous, mais nombreux le long d'une route (demande de l'auteur, 13/11/2026)
const EDGE_HALF = 5, EDGE_MIN = 40, EDGE_FIT = 0.06;  // colonnes de 2 cm ; marche minimale (somme RVB) ; écart admis (m)
/** Bords (m en travers, signe de la marche) d'un profil brut, loin des lignes peintes (paint : leurs positions). */
function lineEdges(profile, paint) {
  const n = profile.length, p = smooth(profile, 3);
  const g = p.map((_, c) => (c >= EDGE_HALF && c < n - EDGE_HALF ? p[c + EDGE_HALF] - p[c - EDGE_HALF] : NaN));
  const strength = g.map(Math.abs), top = percentile(strength, 0.99), floor = Math.max(EDGE_MIN, 0.5 * top), out = [];
  for (let c = EDGE_HALF + 1; c < n - EDGE_HALF - 1; c++) {
    const v = strength[c];
    if (!(v > floor) || !(v >= strength[c - 1]) || !(v > strength[c + 1])) continue;
    const d = (strength[c - 1] - strength[c + 1]) / (2 * (strength[c - 1] - 2 * v + strength[c + 1])) || 0, s = sideOf(c + d);
    if (!paint.some((x) => Math.abs(x.s - s) < 0.3)) out.push({ s, kind: Math.sign(g[c]) });
    c += EDGE_HALF;
  }
  return out.sort((x, y) => strength[Math.round((y.s + SIDE) / 0.02)] - strength[Math.round((x.s + SIDE) / 0.02)]).slice(0, 4);
}
/** Tangage à ajouter à celui de la vue (degrés), lu sur ses lignes en long (sample : readView, theta : cap de la route en
 * rad, height : hauteur de caméra) : { pitch, lines, spread (m entre les lignes extrêmes), rms (m) } ou null (moins de
 * deux lignes vues devant et derrière). */
function linesPitch(sample, theta, height, far = LINE_FAR) {
  const along = Math.max(ALONG, far + 1);
  const [frame, rawFrame] = roadFrames(sample, theta, along, (a) => Math.abs(a) < CAR_GAP - LINE_BIN || Math.abs(a) > far + LINE_BIN);
  const per = Math.round(LINE_BIN / GRID), cols = Math.round(2 * SIDE / 0.02), colBuf = new Float32Array(per), bins = [];
  const hpProf = new Float32Array(cols), rawProf = new Float32Array(cols);
  const colPercentile = (rows, r0, c, q) => {
    let n = 0;
    for (let k = 0; k < per; k++) { const v = rows[r0 + k][c]; if (!Number.isNaN(v)) colBuf[n++] = v; }
    if (!n) return NaN;
    const view = colBuf.subarray(0, n);
    view.sort();
    return view[Math.min(n - 1, Math.floor(q * n))];
  };
  for (let r0 = 0; r0 + per <= frame.length; r0 += per) {
    const a = -along + (r0 + per / 2) * GRID;
    if (Math.abs(a) - LINE_BIN / 2 < CAR_GAP || Math.abs(a) > far) continue;
    for (let c = 0; c < cols; c++) {
      hpProf[c] = colPercentile(frame, r0, c, 0.75);
      rawProf[c] = colPercentile(rawFrame, r0, c, 0.5);
    }
    const paint = linePeaks(smooth(hpProf, 1));
    const edges = lineEdges(rawProf, paint);
    bins.push({ a, peaks: [...paint.map(({ s, w }) => ({ s, w, kind: 0 })), ...edges] });
  }
  // suivi de chaque côté du véhicule, du plus près au plus loin (une ligne peut n'être vue que d'un côté)
  const follow = (side) => {
    const tracks = [];
    for (const { a, peaks } of side) {
      for (const { s, w, kind } of peaks) {  // kind : 0 ligne peinte, ±1 bord (sens de la marche) ; suivis chacun avec les siens
        const guess = (t) => { const [p0, p1] = t.slice(-2); return p1 ? p1.s + (p1.s - p0.s) / (p1.a - p0.a) * (a - p1.a) : p0.s; };
        const best = tracks.map((t) => ({ t, d: Math.abs(guess(t) - s) })).filter(({ t, d }) => t.kind === kind
          && d < LINE_GAP && t.at(-1).a !== a)
          .sort((x, y) => x.d - y.d)[0];
        if (best) best.t.push({ a, s, w }); else tracks.push(Object.assign([{ a, s, w }], { kind }));
      }
    }
    return tracks.filter((t) => t.length >= LINE_MIN);
  };
  const lines = [...follow(bins.filter((b) => b.a > 0)), ...follow(bins.filter((b) => b.a < 0).reverse())];
  // s_i(a) = p_i (1 + κ a) + q a + c a² : à κ donné, linéaire en p_i, q, c ; chaque piste ne dépend des autres
  // que par (q, c) : élimination analytique des p_i (complément de Schur) -> système 2×2 en (q, c), sans matrice dense
  let stats = lines.map((t) => {
    let s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, y0 = 0, y1 = 0, y2 = 0, yy = 0;
    for (const { a, s } of t) {
      const a2 = a * a;
      s0 += 1; s1 += a; s2 += a2; s3 += a2 * a; s4 += a2 * a2;
      y0 += s; y1 += a * s; y2 += a2 * s; yy += s * s;
    }
    return { t, s0, s1, s2, s3, s4, y0, y1, y2, yy };
  });
  const evalSse = (set, kappa) => {
    let m11 = 0, m12 = 0, m22 = 0, r1 = 0, r2 = 0, baseSse = 0;
    for (let i = 0; i < set.length; i++) {
      const st = set[i], d = st.s0 + kappa * (2 * st.s1 + kappa * st.s2);
      if (d < 1e-12) return null;
      const g1 = st.s1 + kappa * st.s2, g2 = st.s2 + kappa * st.s3, b = st.y0 + kappa * st.y1, inv = 1 / d;
      m11 += st.s2 - g1 * g1 * inv;
      m12 += st.s3 - g1 * g2 * inv;
      m22 += st.s4 - g2 * g2 * inv;
      r1 += st.y1 - g1 * b * inv;
      r2 += st.y2 - g2 * b * inv;
      baseSse += st.yy - b * b * inv;
    }
    const det = m11 * m22 - m12 * m12;
    if (Math.abs(det) < 1e-12) return null;
    const q = (m22 * r1 - m12 * r2) / det, c = (m11 * r2 - m12 * r1) / det;
    return { sse: baseSse - (q * r1 + c * r2), q, c };
  };
  const search = (set) => {
    let best = null;
    for (let kappa = -LINE_KAPPA_MAX; kappa <= LINE_KAPPA_MAX; kappa += LINE_KAPPA_STEP) {
      const f = evalSse(set, kappa);
      if (f && (!best || f.sse < best.sse)) best = { ...f, kappa };
    }
    if (!best) return null;
    for (let kappa = best.kappa - LINE_KAPPA_STEP; kappa <= best.kappa + LINE_KAPPA_STEP; kappa += LINE_KAPPA_FINE) {
      const f = evalSse(set, kappa);
      if (f && f.sse < best.sse) best = { ...f, kappa };
    }
    const { kappa, q, c } = best;
    const p = set.map((st) => (st.y0 + kappa * st.y1 - (st.s1 + kappa * st.s2) * q - (st.s2 + kappa * st.s3) * c)
      / (st.s0 + kappa * (2 * st.s1 + kappa * st.s2)));
    let sse = 0, count = 0;
    const rms = set.map((st, i) => {
      let e = 0;
      for (const { a, s } of st.t) {
        const r = p[i] * (1 + kappa * a) + q * a + c * a * a - s;
        e += r * r;
      }
      sse += e; count += st.t.length;
      return Math.sqrt(e / st.t.length);
    });
    return { p, sse, rms, count, kappa };
  };
  let best = null;
  // lignes qui ne s'accordent pas (bord flou, ombre) écartées une à une : 4 au plus sur 10 m, 20 sur 25 m (A38 : 22 pistes)
  for (let pass = 0; pass < (far > LINE_FAR ? 20 : 4) && stats.length >= 2; pass++) {
    best = search(stats);
    if (!best) break;
    const ratio = best.rms.map((v, i) => v / (stats[i].t.kind ? EDGE_FIT : LINE_FIT)), worst = ratio.indexOf(Math.max(...ratio));
    if (ratio[worst] < 1) break;
    stats = stats.filter((_, i) => i !== worst);
    best = null;
  }
  if (!best || stats.length < 2) return null;
  const spread = Math.max(...best.p) - Math.min(...best.p);
  if (spread < 1.5) return null;  // lignes trop proches (ligne double) : κ mal déterminé
  return { pitch: -Math.atan(best.kappa * height) / toRad, lines: stats.length, edges: stats.filter((st) => st.t.kind).length,
    spread, rms: Math.sqrt(best.sse / best.count) };
}

const SEAM = 1.5;  // m : demi-zone du raccord, où l'ajustement est vérifié
const BLOCK = 48, SEARCH = 40, BLOCK_STEP = 20;  // px (3 cm) : côté d'un bloc, recherche de part et d'autre, pas des blocs
const JOIN_REACH = 11;  // m : au-delà, photo trop floue pour s'y fier
// m : écart au raccord après recalage au-delà duquel il n'est pas appliqué (route et ville : 2 à 4 cm ; courbe serrée du
// 15/07/2025, 9d92052e : 19,7 → 7,4 cm, lignes de l'axe déformées, mieux sans recalage, constat de l'utilisateur 09/11/2026)
const JOIN_GOOD = 0.05;
// Écarts restants après le recalage, lissés en un champ de déplacement de la voisine (bendField) : la pose ajustée est
// juste en moyenne, pas partout (bc400f2b, 09/11/2026 : axe rompu de quelques cm au bord du masque). BEND cases sur la vue,
// portée BEND_SIGMA m, BEND_PRIOR : poids d'un déplacement nul (loin des mesures, le champ s'éteint)
const BEND = 60, BEND_SIGMA = 1.2, BEND_PRIOR = 0.02;  // a priori faible : sous le masque, les écarts du bord sont repris

/** Champ de déplacement (est, nord, m ; BEND x BEND cases, lignes du sud au nord, RGBA) qui annule au mieux les écarts
 * restants points ([{ p, dir, r }] : r, écart le long de dir) : moindres carrés pondérés par case, a priori nul. */
function bendField(points) {
  const cells = BEND * BEND, field = new Float32Array(4 * cells), cell = 2 * REACH / BEND, reach = 3 * BEND_SIGMA;
  const far = reach * reach, inv2s2 = 1 / (2 * BEND_SIGMA * BEND_SIGMA);
  const a11 = new Float32Array(cells).fill(BEND_PRIOR), a12 = new Float32Array(cells), a22 = new Float32Array(cells).fill(BEND_PRIOR);
  const b1 = new Float32Array(cells), b2 = new Float32Array(cells);
  for (const { p, dir, r } of points) {
    const px = p[0], py = p[1], d0 = dir[0], d1 = dir[1], d00 = d0 * d0, d01 = d0 * d1, d11 = d1 * d1, dr0 = d0 * r, dr1 = d1 * r;
    const j0 = Math.max(0, Math.floor((py - reach + REACH) / cell)), j1 = Math.min(BEND - 1, Math.floor((py + reach + REACH) / cell));
    const i0 = Math.max(0, Math.floor((px - reach + REACH) / cell)), i1 = Math.min(BEND - 1, Math.floor((px + reach + REACH) / cell));
    for (let j = j0; j <= j1; j++) {
      const dy = py - (-REACH + (j + 0.5) * cell), dy2 = dy * dy, row = j * BEND;
      for (let i = i0; i <= i1; i++) {
        const dx = px - (-REACH + (i + 0.5) * cell), d2 = dx * dx + dy2;
        if (d2 > far) continue;
        const w = Math.exp(-d2 * inv2s2), idx = row + i;
        a11[idx] += w * d00; a12[idx] += w * d01; a22[idx] += w * d11;
        b1[idx] += w * dr0; b2[idx] += w * dr1;
      }
    }
  }
  for (let idx = 0; idx < cells; idx++) {
    const det = a11[idx] * a22[idx] - a12[idx] * a12[idx], k = 4 * idx;
    field[k] = (a22[idx] * b1[idx] - a12[idx] * b2[idx]) / det;
    field[k + 1] = (a11[idx] * b2[idx] - a12[idx] * b1[idx]) / det;
  }
  return field;
}
// A priori sur la pose relative (écarts types : décalage 0,3 m, angles 1°, échelle 0,5 % ; mesures à 2 cm) : un terme mal
// déterminé par une zone commune étroite reste près de 0. Échelle tenue serrée : même caméra, même hauteur ; le long de
// la route, elle se confond presque avec le décalage (a9fd217d, 08/11/2026 : 85 cm et 11 % d'un côté, 3 cm et 2 % dans
// l'autre sens pour le même raccord, l'image tordue au-delà). Au-delà de JOIN_LIMIT, correction refusée (décalage jusqu'à
// 1,2 m, la portée de la recherche : GPS décalé de 1 m le long entre deux photos sur la D33 du 04/07/2025). Même ordre que
// les termes de alignJoin : décalages, tangage, lacet, échelle, roulis
const JOIN_PRIOR = [0.3, 0.3, toRad, toRad, 0.005, toRad].map((s) => (0.02 / s) ** 2);
const JOIN_LIMIT = [1.2, 1.2, 3 * toRad, 3 * toRad, 0.06, 3 * toRad];
const JOIN_SHIFT_ONLY = JOIN_PRIOR.map((v, i) => (i < 2 ? v : 1e12));  // décalage seul : les autres termes tenus à 0

/** Plan de FFT de taille n (puissance de 2), gardé par taille : paires à échanger (inversion de bits) et rotations de
 * chaque étage, calculées par la même récurrence qu'une rotation recalculée à chaque paquet (mêmes valeurs au bit près),
 * pour le sens direct (cos, sin) et inverse (cos, -sin) ; l'étage de longueur len commence à len / 2 - 1. */
const fftPlans = new Map();
function fftPlan(n) {
  let plan = fftPlans.get(n);
  if (plan) return plan;
  const swaps = [];
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) swaps.push(i, j);
  }
  const table = (sign) => {
    const cs = new Float64Array(n), sn = new Float64Array(n);
    for (let len = 2; len <= n; len <<= 1) {
      const a = sign * 2 * Math.PI / len, wr = Math.cos(a), wi = Math.sin(a), o = len / 2 - 1;
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        cs[o + k] = cr; sn[o + k] = ci;
        const t = cr * wr - ci * wi;
        ci = cr * wi + ci * wr; cr = t;
      }
    }
    return [cs, sn];
  };
  plan = { swaps: Int32Array.from(swaps), forward: table(-1), inverse: table(1) };
  fftPlans.set(n, plan);
  return plan;
}
/** Transformée de Fourier 1D en place sur re, im à partir de off avec un plan déjà chargé. */
function fftWithPlan(re, im, invert, off, n, swaps, cs, sn) {
  for (let s = 0; s < swaps.length; s += 2) {
    const i = off + swaps[s], j = off + swaps[s + 1], tr = re[i], ti = im[i];
    re[i] = re[j]; im[i] = im[j]; re[j] = tr; im[j] = ti;
  }
  if (n >= 2) {
    for (let p = off; p < off + n; p += 2) {
      const q = p + 1, tr = re[q], ti = im[q];
      re[q] = re[p] - tr; im[q] = im[p] - ti; re[p] += tr; im[p] += ti;
    }
  }
  if (n >= 4) {
    const sign = invert ? 1 : -1;
    for (let p = off; p < off + n; p += 4) {
      const q0 = p + 2, tr0 = re[q0], ti0 = im[q0];
      re[q0] = re[p] - tr0; im[q0] = im[p] - ti0; re[p] += tr0; im[p] += ti0;
      const p1 = p + 1, q1 = p + 3, tr1 = -sign * im[q1], ti1 = sign * re[q1];
      re[q1] = re[p1] - tr1; im[q1] = im[p1] - ti1; re[p1] += tr1; im[p1] += ti1;
    }
  }
  for (let len = 8; len <= n; len <<= 1) {
    const half = len >> 1, o = half - 1;
    for (let i = off; i < off + n; i += len) {
      for (let k = 0; k < half; k++) {
        const p = i + k, q = p + half, cr = cs[o + k], ci = sn[o + k];
        const tr = re[q] * cr - im[q] * ci, ti = re[q] * ci + im[q] * cr;
        re[q] = re[p] - tr; im[q] = im[p] - ti; re[p] += tr; im[p] += ti;
      }
    }
  }
  if (invert) for (let i = off; i < off + n; i++) { re[i] /= n; im[i] /= n; }
}
/** Transformée de Fourier en place des n valeurs de re, im (Float64Array) à partir de off, inverse si invert. */
function fft(re, im, invert, off = 0, n = re.length) {
  const { swaps, forward, inverse } = fftPlan(n), [cs, sn] = invert ? inverse : forward;
  fftWithPlan(re, im, invert, off, n, swaps, cs, sn);
}
/** En 2D (côté size, puissance de 2), lignes puis colonnes. rows, cols : seules les rows premières lignes (les autres sont
 * nulles) puis les cols premières colonnes sont transformées ; le reste n'est alors pas à lire. Les colonnes sont
 * transformées toutes ensemble, ligne par ligne (même rotation pour toute une ligne) : mêmes opérations par colonne que
 * la FFT d'une colonne copiée, sans copie. */
function fft2(re, im, size, invert, rows = size, cols = size) {
  const { swaps, forward, inverse } = fftPlan(size), [cs, sn] = invert ? inverse : forward;
  for (let l = 0; l < rows; l++) fftWithPlan(re, im, invert, l * size, size, swaps, cs, sn);
  for (let s = 0; s < swaps.length; s += 2) {
    const i = swaps[s] * size, j = swaps[s + 1] * size;
    for (let c = 0; c < cols; c++) {
      const tr = re[i + c], ti = im[i + c];
      re[i + c] = re[j + c]; im[i + c] = im[j + c]; re[j + c] = tr; im[j + c] = ti;
    }
  }
  if (size >= 2) {
    for (let i = 0; i < size; i += 2) {
      const p = i * size, q = p + size;
      for (let c = 0; c < cols; c++) {
        const tr = re[q + c], ti = im[q + c];
        re[q + c] = re[p + c] - tr; im[q + c] = im[p + c] - ti; re[p + c] += tr; im[p + c] += ti;
      }
    }
  }
  if (size >= 4) {
    const sign = invert ? 1 : -1;
    for (let i = 0; i < size; i += 4) {
      const p0 = i * size, q0 = p0 + 2 * size, p1 = p0 + size, q1 = p0 + 3 * size;
      for (let c = 0; c < cols; c++) {
        const tr0 = re[q0 + c], ti0 = im[q0 + c];
        re[q0 + c] = re[p0 + c] - tr0; im[q0 + c] = im[p0 + c] - ti0; re[p0 + c] += tr0; im[p0 + c] += ti0;
        const tr1 = -sign * im[q1 + c], ti1 = sign * re[q1 + c];
        re[q1 + c] = re[p1 + c] - tr1; im[q1 + c] = im[p1 + c] - ti1; re[p1 + c] += tr1; im[p1 + c] += ti1;
      }
    }
  }
  for (let len = 8; len <= size; len <<= 1) {
    const half = len >> 1, o = half - 1;
    for (let i = 0; i < size; i += len) {
      for (let k = 0; k < half; k++) {
        const p = (i + k) * size, q = p + half * size, cr = cs[o + k], ci = sn[o + k];
        for (let c = 0; c < cols; c++) {
          const tr = re[q + c] * cr - im[q + c] * ci, ti = re[q + c] * ci + im[q + c] * cr;
          re[q + c] = re[p + c] - tr; im[q + c] = im[p + c] - ti; re[p + c] += tr; im[p + c] += ti;
        }
      }
    }
  }
  if (invert) {
    const invSize = 1 / size;
    for (let k = 0; k < size; k++) for (let c = 0; c < cols; c++) { re[k * size + c] *= invSize; im[k * size + c] *= invSize; }
  }
}

// Quadrique ajustée sur 5 x 5 autour d'un pic : [c, gx, gy, hxx/2, hxy, hyy/2] et sa pseudo-inverse constante (6 x 25)
const QUAD = [];
for (let y = -2; y <= 2; y++) for (let x = -2; x <= 2; x++) QUAD.push([1, x, y, x * x, x * y, y * y]);
const QUAD_PINV = new Float64Array(6 * 25);
for (let k = 0; k < 25; k++) {
  const e = new Float64Array(25);
  e[k] = 1;
  const col = leastSquares(QUAD, e);
  for (let i = 0; i < 6; i++) QUAD_PINV[i * 25 + k] = col[i];
}

const allocSums = () => [
  new Float64Array((SIZE + 1) * (SIZE + 1)),
  new Float64Array((SIZE + 1) * (SIZE + 1)),
  new Int32Array((SIZE + 1) * (SIZE + 1)),
];
let mainSums = null, blockSums = null, blockBuffers = null, blockDenom = null;
const blockQ = new Float64Array(6);
function blockFields(W) {  // tampons de blockShifts (fenêtre, gabarit, corrélations), gardés d'un appel à l'autre
  if (blockBuffers?.[0].length !== W * W) {
    blockBuffers = [...[0, 1, 2, 3].map(() => new Float32Array(W * W)), new Float64Array(25)];
  }
  return blockBuffers;
}
/** Sommes cumulées d'un raster (high, high², safe) pour normaliser et vérifier les zones sûres en temps constant. */
function prepareRasterSums(raster, into) {
  const [S1, S2, Ssafe] = into, { high, safe } = raster;
  for (let j = 0; j < SIZE; j++) {
    for (let i = 0; i < SIZE; i++) {
      const q = j * SIZE + i, v = high[q], k = (j + 1) * (SIZE + 1) + i + 1;
      S1[k] = v + S1[k - 1] + S1[k - SIZE - 1] - S1[k - SIZE - 2];
      S2[k] = v * v + S2[k - 1] + S2[k - SIZE - 1] - S2[k - SIZE - 2];
      Ssafe[k] = safe[q] + Ssafe[k - 1] + Ssafe[k - SIZE - 1] - Ssafe[k - SIZE - 2];
    }
  }
  return into;
}

/** Décalages de blocs de la principale (a) dans la voisine (b) : [{ p (est, nord, m), dir, d (m) }].
 * Corrélation croisée par FFT, deux astuces pour les signaux réels : la fenêtre (b) et le gabarit (a) passent ensemble
 * dans une seule FFT complexe (fenêtre + i gabarit, spectres séparés par symétrie), et les corrélations de deux blocs
 * reviennent par une seule FFT inverse (la première en partie réelle, la seconde en partie imaginaire). Par bloc : 1,5 FFT 2D
 * au lieu de 3 ; valeurs égales à celles de trois FFT séparées à quelques 1e-13 près (arrondis). */
function blockShifts(a, b, mainPrep = null) {
  const M = 2 * REACH / SIZE, W = BLOCK + 2 * SEARCH, half = BLOCK / 2, out = [], side = 2 * SEARCH + 1;  // W = 128 : puissance de 2
  // Sommes cumulées (principale réutilisée d'une voisine à l'autre si fournie ; voisine calculée ici)
  // (tampons gardés : première ligne et première colonne restent nulles, le reste est réécrit)
  mainSums ??= allocSums();
  blockSums ??= allocSums();
  const [A1, A2, Asafe] = mainPrep || prepareRasterSums(a, mainSums);
  const [B1, B2, Bsafe] = prepareRasterSums(b, blockSums);
  const [zr, zi, qr, qi, patch] = blockFields(W);
  const stride = SIZE + 1, rowOff = BLOCK * stride, invArea = 1 / (BLOCK * BLOCK);
  const rect = (S, x, y, n) => S[(y + n) * stride + x + n] - S[y * stride + x + n]
    - S[(y + n) * stride + x] + S[y * stride + x];
  // Blocs retenus (assez sûrs, avec de la texture), dans l'ordre de lecture
  const blocks = [], safeBlock = 0.95 * BLOCK * BLOCK, safeWin = 0.95 * W * W, minNorm = 16 * BLOCK * BLOCK;
  let pxMin = SIZE, pxMax = -1, pyMin = SIZE, pyMax = -1;
  for (let cy = SEARCH + half; cy < SIZE - SEARCH - half; cy += BLOCK_STEP) {
    for (let cx = SEARCH + half; cx < SIZE - SEARCH - half; cx += BLOCK_STEP) {
      const x0 = cx - half, y0 = cy - half;
      if (rect(Asafe, x0, y0, BLOCK) < safeBlock || rect(Bsafe, x0 - SEARCH, y0 - SEARCH, W) < safeWin) continue;
      const a1 = rect(A1, x0, y0, BLOCK), a2 = rect(A2, x0, y0, BLOCK);
      const mean = a1 * invArea, norm = Math.max(a2 - a1 * mean, 0);
      if (norm < minNorm) continue;  // sans texture
      blocks.push({ cx, cy, x0, y0, mean, norm });
      pxMin = Math.min(pxMin, x0 - SEARCH); pxMax = Math.max(pxMax, x0 + SEARCH);
      pyMin = Math.min(pyMin, y0 - SEARCH); pyMax = Math.max(pyMax, y0 + SEARCH);
    }
  }
  if (!blocks.length) return out;
  const dSide = SIZE - BLOCK + 1;
  if (!blockDenom || blockDenom.length !== dSide * dSide) blockDenom = new Float64Array(dSide * dSide);
  const denom = blockDenom;
  for (let py = pyMin; py <= pyMax; py++) {
    const r0 = py * stride, r1 = r0 + rowOff, dRow = py * dSide;
    for (let px = pxMin; px <= pxMax; px++) {
      const s1 = B1[r1 + px + BLOCK] - B1[r0 + px + BLOCK] - B1[r1 + px] + B1[r0 + px];
      const s2 = B2[r1 + px + BLOCK] - B2[r0 + px + BLOCK] - B2[r1 + px] + B2[r0 + px];
      denom[dRow + px] = Math.max(s2 - s1 * s1 * invArea, 1e-9);
    }
  }
  const load = (blk) => {  // fenêtre (réelle) et gabarit (imaginaire) du bloc
    const { x0, y0, mean } = blk;
    zi.fill(0);
    for (let y = 0; y < W; y++) {
      const src = (y0 - SEARCH + y) * SIZE + x0 - SEARCH;
      zr.set(b.high.subarray(src, src + W), y * W);
    }
    for (let y = 0; y < BLOCK; y++) {
      const src = (y0 + y) * SIZE + x0, dst = y * W;
      for (let x = 0; x < BLOCK; x++) zi[dst + x] = a.high[src + x] - mean;
    }
  };
  // Pic de corrélation d'un bloc (src : tableau des corrélations, une ligne par W) puis décalage le long des directions plates
  const peaks = (blk, src) => {
    const { cx, cy, x0, y0, norm } = blk;
    let top2 = 0.16 * norm, ky = -1, kx = -1;
    for (let y = 0; y < side; y++) {
      const py = y0 - SEARCH + y, dRow = py * dSide, sRow = y * W;
      for (let x = 0; x < side; x++) {
        const corr = src[sRow + x];
        if (corr <= 0) continue;
        const px = x0 - SEARCH + x, d = denom[dRow + px];
        if (corr * corr > top2 * d) { top2 = corr * corr / d; ky = y; kx = x; }
      }
    }
    if (kx < 2 || ky < 2 || kx > side - 3 || ky > side - 3) return;
    for (let dy = -2, n = 0; dy <= 2; dy++) {
      const py = y0 - SEARCH + ky + dy, dRow = py * dSide, sRow = (ky + dy) * W;
      for (let dx = -2; dx <= 2; dx++, n++) {
        const px = x0 - SEARCH + kx + dx;
        patch[n] = src[sRow + kx + dx] / Math.sqrt(denom[dRow + px] * norm);
      }
    }
    const q = blockQ;
    q.fill(0);
    for (let n = 0; n < 25; n++) {
      const v = patch[n];
      for (let i = 0; i < 6; i++) q[i] += QUAD_PINV[i * 25 + n] * v;
    }
    const hxx = 2 * q[3], hxy = q[4], hyy = 2 * q[5], tr2 = (hxx + hyy) / 2, dt = Math.sqrt(((hxx - hyy) / 2) ** 2 + hxy * hxy);
    for (const lam of [tr2 - dt, tr2 + dt]) {
      if (lam > -0.02) continue;  // pic plat dans cette direction
      let e = Math.abs(hxy) > 1e-12 ? [lam - hyy, hxy] : (hxx <= hyy) === (lam === tr2 - dt) ? [1, 0] : [0, 1];  // vecteur propre
      const len = Math.hypot(...e);
      e = [e[0] / len, e[1] / len];
      const ds = -(q[1] * e[0] + q[2] * e[1]) / lam;
      if (Math.abs(ds) > 1.5) continue;
      const shift = (kx - SEARCH) * e[0] + (ky - SEARCH) * e[1] + ds;  // px, colonnes vers l'est, lignes vers le nord
      out.push({ p: [(cx + 0.5) * M - REACH, (cy + 0.5) * M - REACH], dir: e, d: shift * M });
    }
  };
  const mask = W - 1;
  for (let n = 0; n < blocks.length; n += 2) {
    load(blocks[n]);
    fft2(zr, zi, W, false);
    for (let ky = 0; ky < W; ky++) {
      const row = ky * W, my = ((W - ky) & mask) * W;
      for (let kx = 0; kx < W; kx++) {
        const k = row + kx, m = my + ((W - kx) & mask);
        const p = zr[k], q = zi[k], r = zr[m], t = zi[m];
        const gr = (q + t) * 0.5, gi = (r - p) * 0.5, fr = (p + r) * 0.5, fi = (q - t) * 0.5;
        qr[k] = gr * fr + gi * fi;
        qi[k] = fi * gr - fr * gi;
      }
    }
    if (n + 1 < blocks.length) {
      load(blocks[n + 1]);
      fft2(zr, zi, W, false);
      for (let ky = 0; ky < W; ky++) {
        const row = ky * W, my = ((W - ky) & mask) * W;
        for (let kx = 0; kx < W; kx++) {
          const k = row + kx, m = my + ((W - kx) & mask);
          const p = zr[k], q = zi[k], r = zr[m], t = zi[m];
          const gr = (q + t) * 0.5, gi = (r - p) * 0.5, fr = (p + r) * 0.5, fi = (q - t) * 0.5;
          qr[k] -= fi * gr - fr * gi;
          qi[k] += gr * fr + gi * fi;
        }
      }
    }
    fft2(qr, qi, W, true, W, side);  // seules les side premières colonnes sont lues
    peaks(blocks[n], qr);
    if (n + 1 < blocks.length) peaks(blocks[n + 1], qi);
  }
  return out;
}

/** Moindres carrés (lignes X, valeurs y, a priori ridge ajouté à la diagonale), par les équations normales, ou null.
 * Équations accumulées dans un Float64Array (matrice augmentée [XᵀX + ridge | Xᵀy], triangle supérieur puis symétrie),
 * résolues par élimination de Gauss-Jordan à pivot partiel ; pivot < 1e-12 : matrice singulière, null. Appelée des
 * milliers de fois par affichage (tangage lu sur les lignes) : pas de tableaux intermédiaires. */
function leastSquares(X, y, ridge = null) {
  const n = X[0].length, N = X.length, W = n + 1, A = new Float64Array(n * W);
  for (let k = 0; k < N; k++) {
    const r = X[k], yk = y[k];
    for (let i = 0; i < n; i++) {
      const ri = r[i];
      if (ri === 0) continue;
      const o = i * W;
      for (let j = i; j < n; j++) A[o + j] += ri * r[j];
      A[o + n] += ri * yk;
    }
  }
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < i; j++) A[i * W + j] = A[j * W + i];
    if (ridge) A[i * W + i] += ridge[i];
  }
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(A[r * W + c]) > Math.abs(A[p * W + c])) p = r;
    if (p !== c) for (let k = 0; k < W; k++) { const t = A[c * W + k]; A[c * W + k] = A[p * W + k]; A[p * W + k] = t; }
    if (Math.abs(A[c * W + c]) < 1e-12) return null;
    for (let r = 0; r < n; r++) {
      if (r === c) continue;
      const f = A[r * W + c] / A[c * W + c];
      if (f !== 0) for (let k = c; k < W; k++) A[r * W + k] -= f * A[c * W + k];
    }
  }
  return Array.from({ length: n }, (_, i) => A[i * W + n] / A[i * W + i]);
}

/** Pose relative de la voisine other sur la principale main (rasters : readRaster des deux ; ax : axe de la route) :
 * { fix ([décalage avant, gauche (m), tangage, lacet (rad), échelle, roulis (rad)]) ou null, before, after (écart médian
 * au raccord, m), n (mesures) }, ou null sans assez de mesures. */
function alignJoin(main, other, rasters, ax, mainPrep = null) {
  const obs = blockShifts(...rasters, mainPrep), [ce, cn] = other.at, seam = (ce * ax[0] + cn * ax[1]) / 2;
  // Déplacement d'un point dû à une erreur de pose de la voisine (petits angles, sol plan, voir docs/CALCULS.md)
  const h = other.pose.heading * toRad, f = [Math.sin(h), Math.cos(h)], side = [-f[1], f[0]], H = other.pose.height;
  const row = ({ p, dir }) => {
    const de = p[0] - ce, dn = p[1] - cn, u = de * f[0] + dn * f[1], v = de * side[0] + dn * side[1];
    const pu = dir[0] * f[0] + dir[1] * f[1], pv = dir[0] * side[0] + dir[1] * side[1];
    return [pu, pv, (H * H + u * u) / H * pu + u * v / H * pv, v * pu - u * pv, u * pu + v * pv,
      u * v / H * pu + (H * H + v * v) / H * pv];
  };
  const X = obs.map(row), y = obs.map((o) => o.d), test = obs.map((o) => Math.abs(o.p[0] * ax[0] + o.p[1] * ax[1] - seam) < SEAM);
  // Pose complète, sinon décalage seul (JOIN_SHIFT_ONLY) : peu de mesures ou zone commune étroite tiennent mal les angles
  // (bc400f2b, 09/11/2026 : 37 mesures, pose complète à 78 cm et 3° de lacet, voisine brute à 2,4 cm du raccord)
  let found = null;
  for (const prior of [JOIN_PRIOR, JOIN_SHIFT_ONLY]) {
    let keep = test.map((t) => !t), w = null, sd = 0;
    for (let pass = 0; pass < 4 && w !== undefined; pass++) {
      if (keep.filter(Boolean).length < 16) {
        w = undefined;
        break;
      }
      w = leastSquares(X.filter((_, k) => keep[k]), y.filter((_, k) => keep[k]), prior) ?? undefined;
      if (!w) break;
      const r = y.map((v, k) => v - X[k].reduce((t, x, i) => t + x * w[i], 0));
      sd = 1.4826 * median(r.filter((_, k) => keep[k]).map(Math.abs)) + 0.005;
      keep = keep.map((on, k) => on && Math.abs(r[k]) < 3 * sd);  // mauvaises correspondances écartées
    }
    if (!w) continue;
    const checked = obs.map((o, k) => [Math.abs(o.d),
      Math.abs(o.d - X[k].reduce((t, x, i) => t + x * w[i], 0))]).filter((_, k) => test[k]);
    if (checked.length < 3) continue;
    const before = median(checked.map((c) => c[0])), after = median(checked.map((c) => c[1]));
    const sane = w.every((v, i) => Math.abs(v) <= JOIN_LIMIT[i]);
    const fix = after < before && after <= JOIN_GOOD && sane ? w : null;
    const rest = obs.map((o, k) => ({ ...o, r: o.d - X[k].reduce((t, x, i) => t + x * w[i], 0) })).filter((o) => Math.abs(o.r) < 3 * sd);
    found = found || { before, after, n: obs.length, w, fix: null, bend: null };  // bilan de la pose complète, si rien n'est gardé
    if (fix) return { fix, bend: null, rest, before, after, n: obs.length, w, shiftOnly: prior === JOIN_SHIFT_ONLY };
  }
  return found;
}

// Peintures et bords calés au bord du masque (09/11/2026, idée de l'auteur) : le morceau de voisine sous le véhicule de la
// photo affichée est déformé en travers pour que chaque ligne en long y arrive sur celle de la photo affichée. Écart lu dans
// une bande de LINE_BAND m juste hors du masque, où les deux photos voient le sol ; lignes : pics du passe-haut de la photo
// affichée (LINE_PEAK fois l'écart médian), écart cherché à ±LINE_SEARCH m sur ±LINE_WINDOW m ; entre deux lignes,
// interpolé ; au-delà, celui de la plus proche.
// LINE_REACH : le bord du masque d'un côté n'est vu que par la voisine de l'autre côté, à 10 m environ (bc400f2b)
const LINE_BAND = 0.5, LINE_SEARCH = 0.15, LINE_WINDOW = 0.4, LINE_PEAK = 4, LINE_REACH = 13;

/** Champ de déplacement (comme bendField) qui cale les lignes en long de la voisine other sur celles de la principale au bord
 * du masque, ou null sans ligne. a, b : readRaster de la principale et de la voisine (recalée) ; ax : axe de la route. */
function lineField(main, other, a, b, ax, isHidden) {
  const M = 2 * REACH / SIZE, side = [-ax[1], ax[0]], T = Math.round(8 / M);
  const W = Math.round(LINE_WINDOW / M), S = Math.round(LINE_SEARCH / M);
  const field = new Float32Array(4 * BEND * BEND), cell = 2 * REACH / BEND, found = [];
  // Devant et derrière la caméra : le bord avant du masque est souvent comblé par la voisine arrière (la voisine avant a le
  // sien juste là, bc400f2b) ; chaque côté où la voisine voit le sol hors du masque est calé à part
  for (const ahead of [1, -1]) {
    const at = (u, t) => {  // pixel du point à u m le long de la route (côté ahead), t m en travers
      const e = ahead * u * ax[0] + t * side[0], n = ahead * u * ax[1] + t * side[1];
      const i = Math.floor((e + REACH) / M), j = Math.floor((n + REACH) / M);
      return i >= 0 && j >= 0 && i < SIZE && j < SIZE ? j * SIZE + i : -1;
    };
    const profileA = new Float32Array(2 * T), profileB = new Float32Array(2 * T), seen = new Uint8Array(2 * T);
    const edges = new Float32Array(2 * T);
    for (let k = 0; k < 2 * T; k++) {
      const t = (k - T + 0.5) * M;
      let edge = 0;  // bord du masque : premier point vu en partant de la caméra
      while (edge < 8 && isHidden(ahead * edge * ax[0] + t * side[0], ahead * edge * ax[1] + t * side[1], main.pose)) edge += 0.05;
      if (edge === 0 || edge >= 8) continue;  // pas de masque à cette distance de l'axe
      edges[k] = edge;
      let sa = 0, sb = 0, n = 0;
      for (let u = edge + 0.05; u < edge + LINE_BAND; u += M) {
        const q = at(u, t);
        if (q < 0 || !a.safe[q] || !b.safe[q]) continue;
        sa += a.high[q]; sb += b.high[q]; n++;
      }
      if (n > 3) { profileA[k] = sa / n; profileB[k] = sb / n; seen[k] = 1; }
    }
    const strong = LINE_PEAK * (median([...profileA].filter((_, k) => seen[k]).map(Math.abs)) || Infinity), lines = [];
    for (let k = W + S; k < 2 * T - W - S; k++) {
      if (!seen[k] || profileA[k] < strong || profileA[k] < profileA[k - 1] || profileA[k] < profileA[k + 1]) continue;
      const score = (d) => {  // ressemblance des deux profils autour de k, B décalé de d
        let v = 0;
        for (let i = -W; i <= W; i++) if (seen[k + i] && seen[k + i + d]) v += profileA[k + i] * profileB[k + i + d];
        return v;
      };
      let best = 0, bestScore = score(0);
      for (let d = -S; d <= S; d++) { const v = score(d); if (v > bestScore) { best = d; bestScore = v; } }
      if (Math.abs(best) === S) continue;  // au bout de la recherche : pas la même ligne
      const l = score(best - 1), c = score(best), r = score(best + 1), sub = (l - r) / (2 * (l - 2 * c + r) || 1);
      lines.push({ t: (k - T + 0.5) * M, d: (best + Math.max(-0.5, Math.min(0.5, sub))) * M, ahead, edge: edges[k] });
    }
    if (!lines.length) continue;
    found.push(...lines);
    // déformation entière au bord du masque, nulle sous la caméra : les deux voisines s'y raccordent déjà entre elles
    const edge = lines.reduce((t, l) => t + l.edge, 0) / lines.length;
    const shiftAt = (t) => {  // écart en travers à t : interpolé entre les lignes, celui de la plus proche au-delà
      if (t <= lines[0].t) return lines[0].d;
      for (let i = 1; i < lines.length; i++) {
        const [a, b] = [lines[i - 1], lines[i]];
        if (t <= b.t) return a.d + (b.d - a.d) * (t - a.t) / (b.t - a.t);
      }
      return lines[lines.length - 1].d;
    };
    for (let j = 0; j < BEND; j++) {
      for (let i = 0; i < BEND; i++) {
        const e = -REACH + (i + 0.5) * cell, n = -REACH + (j + 0.5) * cell;
        const along = ahead * (e * ax[0] + n * ax[1]);
        if (along <= 0) continue;  // l'autre côté de la caméra
        const d = shiftAt(e * side[0] + n * side[1]) * Math.min(1, along / edge), k = 4 * (j * BEND + i);
        field[k] = d * side[0];
        field[k + 1] = d * side[1];
      }
    }
  }
  if (!found.length) return null;
  field.lines = found;  // pour le bilan et les essais
  return field;
}

let grainFine = new Float32Array(0), grainWide = new Float32Array(0), grainGray = new Float32Array(0);
/** Grain du sol d'une vue RGBA (SIZE x SIZE, lignes du sud au nord) : détail fin (gris R + V + B, flou de 1 moins flou de 8)
 * et pixels valides (alpha > 50). Tampons de travail réutilisés ; grain et valid sont neufs. */
function grainOf(rgba) {
  const n = SIZE * SIZE;
  if (grainGray.length < n) { grainGray = new Float32Array(n); grainFine = new Float32Array(n); grainWide = new Float32Array(n); }
  const gray = grainGray, valid = new Uint8Array(n);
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

export {
  ALONG, BEND, CAR_GAP, GRID, JOIN_REACH, LINE_FAR, LINE_REACH,
  MAX_HEIGHT, MIN_HEIGHT, MIN_NCC, REACH, ROAD, SIDE, SIZE,
  alignJoin, allocSums, bendField, boxBlur, fft, fft2, fftPlan,
  grainOf, highPass, highPassRow, leastSquares, lineEdges, lineField, linePeaks,
  linesPitch, median, orthoShift, parallax, percentile, prepareRasterSums,
  roadFrame, roadFrames, roadHeading, smooth, blockShifts,
};
