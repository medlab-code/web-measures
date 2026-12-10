// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Code commun des essais sur photos réelles de la vue du dessus (essai-passages.html, essai-calage-reel.html) : ouverture
// d'une photo, vue de la photo seule à 4096 px (bigView), détection et mesure des bandes de passage piéton (findStripes,
// measure), détection d'une flèche de rabattement (findArrow). Global : Marquages. Nécessite Essai (commun.js).
// État partagé : Marquages.state = { tag, lastImage, times, captures } (tag : début de l'identifiant, pour les noms de capture).
const Marquages = (() => {
const { log, sleep, soon } = Essai;
const S = { tag: "", lastImage: null, times: {}, captures: false };
const WAIT = 90000, PX = 4096, RAD = Math.PI / 180, SIGMA_GROUND = 0.02;
const f3 = (v) => (v == null || Number.isNaN(v) ? "-" : v.toFixed(3));
const pct = (values, q) => { const v = values.filter((x) => !Number.isNaN(x)).sort((a, b) => a - b); return v.length ? v[Math.min(v.length - 1, Math.floor(q * v.length))] : NaN; };
const med = (v) => pct(v, 0.5);

const busy = (w) => { const state = w.document.querySelector("#dessus-etat").textContent; return !/caméra à/.test(state) || /en calcul|en cours|Lecture/.test(state); };
// Clés du navigateur qui font varier le tangage, la hauteur ou le roulis d'une photo à l'autre (mémoire par séquence)
const KEYS = ["web-measures/dessus-tangages", "web-measures/dessus-tangages-lignes", "web-measures/dessus-reglages",
  "web-measures/dessus-hauteurs", "web-measures/dessus-parallaxes"];
/** Ouvre la photo dans l'iframe et sa vue du dessus ; renvoie la fenêtre, ou null. options : voisines (défaut vrai : « Véhicule
 * masqué », raccords), vider (vide d'abord les clés ci-dessus) (la case Position, retirée en d9e27de, n'existe plus). */
async function open(frame, id, { voisines = true, vider = false } = {}) {
  const store = frame.contentWindow.localStorage;
  if (vider) for (const k of KEYS) store?.removeItem(k);
  store?.setItem("web-measures/photo", id);
  store?.setItem("web-measures/defauts", "1");  // sinon « première utilisation » (profil Chrome neuf) : l'application rouvre sa photo par défaut, pas la demandée
  const start = Date.now();
  log(`  ouverture de ${id} : chargement de la page`);
  const loaded = await Promise.race([new Promise((resolve) => { frame.onload = () => resolve(true); frame.src = `../index.html?essai=${Date.now()}`; }),
    sleep(WAIT).then(() => false)]);
  if (!loaded) { log(`  ouverture de ${id} : page non chargée après ${WAIT / 1000} s`); return null; }
  const w = frame.contentWindow, doc = w.document, $ = (s) => doc.querySelector(s);
  log(`  ouverture de ${id} : page chargée en ${((Date.now() - start) / 1000).toFixed(1)} s, attente de la photo`);
  while (Date.now() - start < WAIT && $("#dessus").disabled) {
    [...doc.querySelectorAll("dialog[open] button.oui, dialog[open] button.non")].forEach((b) => b.click());
    await sleep(250);
  }
  if ($("#dessus").disabled) { log(`  ouverture de ${id} : photo non prête après ${WAIT / 1000} s`); return null; }
  S.times.page = Date.now() - start;
  $("#dessus").click();
  if (voisines) $("#dessus-voisines").click();
  log(`  ouverture de ${id} : vue du dessus demandée (${((Date.now() - start) / 1000).toFixed(1)} s)`);
  const ok = await soon(() => !busy(w), WAIT);
  if (!ok) log(`  ouverture de ${id} : vue du dessus non prête après ${WAIT / 1000} s : ${$("#dessus-etat").textContent.replace(/\s+/g, " ")}`);
  S.times.dessus = Date.now() - start - S.times.page;
  return ok ? w : null;
}

/** Fiches des profils de campagne, lues dans le même fichier que l'application (donnees/profils-campagnes.json, py/web_profils.py) :
 * plus de valeurs recopiées ici, qui ne suivaient pas la table (1,93 / 2,07 m jusqu'au 10/12/2026, contre 1,90 / 2,04 m). */
let profiles = null;
async function profileTable() {
  if (!profiles) {
    const data = await (await fetch(new URL("../donnees/profils-campagnes.json", location.href))).json();
    profiles = Array.isArray(data) ? data : data.profiles;
  }
  return profiles;
}
/** Fiche appliquée par l'application (pose.profile.id) si elle couvre la date STAC (fiche par date ou par séquence, période [first, end[) :
 * { height, pitch } attendus, ou null (pas de fiche, fiche inconnue ou hors de la date). */
function expectedOf(table, pose, date) {
  const fiche = table.find((f) => f.id === pose?.profile?.id);
  return fiche && fiche.first <= date && date < fiche.end ? { id: fiche.id, height: fiche.height, pitch: fiche.pitch ?? 0 } : null;
}
/** Attend que la vue du dessus affiche la photo demandée (pose.pic = id : sinon la capture part sur la photo précédente ou par défaut
 * de la page, première image de chaque page) avec un profil de campagne couvrant la date et ses valeurs (hauteur et tangage par défaut
 * de la pose) : la première photo d'une page part sinon avant le chargement des profils. Renvoie { ok, height, pitch, expected }. */
async function awaitProfile(w, date, id) {
  const table = await profileTable(), now = () => w.modules.Dessus.layersNow()?.layers[0]?.pose;
  const same = (p) => {
    const e = p?.pic === id ? expectedOf(table, p, date) : null;
    return Boolean(e) && Math.abs(p.height - e.height) < 1e-6 && Math.abs((p.pitch_default ?? NaN) - e.pitch) < 1e-6;
  };
  const ok = await soon(() => same(now()) && !busy(w), WAIT);
  const p = now();
  return { ok, height: p?.height, pitch: p?.pitch_default, shown: p?.pic, expected: expectedOf(table, p, date) ?? { height: null, pitch: null } };
}

// Vue de la photo seule à PX px (0,73 cm par pixel), lue en (est, nord) depuis la caméra par interpolation bilinéaire
function bigView(Dessus, layer, terrain) {
  const canvas = Dessus.render([layer], terrain, layer.pose, null, PX), g = canvas.getContext("webgl2");
  const rgba = new Uint8Array(4 * PX * PX);
  g.readPixels(0, 0, PX, PX, g.RGBA, g.UNSIGNED_BYTE, rgba);
  const M = 2 * Dessus.REACH / PX;
  return (east, north) => {
    const x = (east + Dessus.REACH) / M - 0.5, y = (north + Dessus.REACH) / M - 0.5, i = Math.floor(x), j = Math.floor(y);
    if (i < 0 || j < 0 || i >= PX - 1 || j >= PX - 1) return NaN;
    const v = (a, b) => { const k = 4 * (b * PX + a); return rgba[k + 3] > 100 ? (rgba[k] + rgba[k + 1] + rgba[k + 2]) / 3 : NaN; };
    const u = x - i, t = y - j;
    return (v(i, j) * (1 - u) + v(i + 1, j) * u) * (1 - t) + (v(i, j + 1) * (1 - u) + v(i + 1, j + 1) * u) * t;
  };
}

// Bandes : image dans leur repère (travers -8..8 m, le long 12..-12 m, 2 cm par pixel), rangées qui en traversent au moins 4
const RW = 800, RR = 1200, RPX = 0.02, along = (r) => 12 - r * RPX, across = (q) => -8 + q * RPX;
// passage à moins de NEAR m de la caméra (6 à 8 m devant elle d'ordinaire) : pas un autre passage du carrefour, plus loin
const NEAR = 9.5, close = ({ r, run }) => Math.hypot(along(r), across((run[0][0] + run.at(-1)[1]) / 2)) < NEAR;
const axes = (theta) => { const ua = [Math.sin(theta), Math.cos(theta)]; return { ua, us: [ua[1], -ua[0]] }; };
function raster(sample, theta, r0 = 0, r1 = RR - 1, step = 1, cols = [0, RW]) {  // rangées r0 à r1 tous les step pixels, colonnes cols[0] à cols[1] (les autres vides)
  const { ua, us } = axes(theta), img = new Float32Array(RW * RR).fill(NaN);
  for (let r = Math.max(0, r0); r <= Math.min(RR - 1, r1); r += step) for (let q = Math.max(0, cols[0]); q < Math.min(RW, cols[1]); q++) {
    const a = along(r), s = across(q);
    img[r * RW + q] = sample(a * ua[0] + s * us[0], a * ua[1] + s * us[1]);
  }
  return img;
}
function segments(row, q0, q1, mid) {  // bandes claires : bords à mi-chemin entre enrobé et peinture, interpolés
  const out = [];
  let s0 = null;
  for (let q = q0 + 1; q < q1; q++) {
    const p = row[q - 1], c = row[q];
    if (Number.isNaN(p) || Number.isNaN(c)) { s0 = null; continue; }
    const x = c !== p ? q - 1 + (mid - p) / (c - p) : q;
    if (p < mid && c >= mid) s0 = x;
    else if (p >= mid && c < mid && s0 !== null) { out.push([s0, x]); s0 = null; }
  }
  return out;
}
function regular(segs) {  // plus longue suite de bandes de 0,3 à 0,7 m, centres à 0,8 à 1,5 m les uns des autres
  let run = [], best = [];
  for (const g of segs) {
    if (!((g[1] - g[0]) * RPX > 0.3 && (g[1] - g[0]) * RPX < 0.7)) continue;
    const c = (g[0] + g[1]) / 2, prev = run.at(-1), gap = prev ? (c - (prev[0] + prev[1]) / 2) * RPX : 0;
    run = prev && gap >= 0.8 && gap <= 1.5 ? [...run, g] : [g];
    if (run.length > best.length) best = run;
  }
  return best;
}
function detect(img, step = 1, r0 = 0, r1 = RR - 1) {  // seuil repris sur l'étendue du passage, tant qu'il s'étend
  const rows = [];
  for (let r = Math.max(0, r0); r <= Math.min(RR - 1, r1); r += step) {
    const row = img.subarray(r * RW, (r + 1) * RW);
    let run = regular(segments(row, 0, RW, (pct(row, 0.2) + pct(row, 0.9)) / 2));
    if (run.length < 3) continue;
    for (let i = 0; i < 3; i++) {
      const q0 = Math.max(0, Math.floor(run[0][0] - 60)), q1 = Math.min(RW, Math.ceil(run.at(-1)[1] + 60)), part = row.slice(q0, q1);
      const again = regular(segments(row, q0, q1, (pct(part, 0.25) + pct(part, 0.75)) / 2));
      const grew = again.length > run.length;
      if (again.length >= run.length) run = again;
      if (!grew) break;
    }
    if (run.length >= 4) rows.push({ r, run });
  }
  return rows;
}
function sharpness(img, rows, step) {  // variance du profil moyen des colonnes, sur le cadre du passage (rangées lues)
  if (rows.length < 5) return -1;
  const r0 = Math.min(...rows.map((x) => x.r)), r1 = Math.max(...rows.map((x) => x.r)), cols = [];
  const q0 = Math.max(0, Math.floor(Math.min(...rows.map((x) => x.run[0][0]))) - 10), q1 = Math.min(RW, Math.ceil(Math.max(...rows.map((x) => x.run.at(-1)[1]))) + 10);
  for (let q = q0; q < q1; q++) { let s = 0, n = 0; for (let r = r0; r <= r1; r += step) { const v = img[r * RW + q]; if (!Number.isNaN(v)) { s += v; n++; } } if (n) cols.push(s / n); }
  const m = cols.reduce((t, v) => t + v, 0) / cols.length;
  return cols.reduce((t, v) => t + (v - m) ** 2, 0) / cols.length;
}
const span = (rows, margin) => [Math.min(...rows.map((x) => x.r)) - margin, Math.max(...rows.map((x) => x.r)) + margin];

async function capture(img, name) {  // #captures : image dans le repère des bandes, déposée dans tests/captures/
  const c = new OffscreenCanvas(RW, RR), x = c.getContext("2d"), data = x.createImageData(RW, RR);
  img.forEach((v, i) => { data.data.fill(Number.isNaN(v) ? 0 : v, 4 * i, 4 * i + 3); data.data[4 * i + 3] = 255; });
  x.putImageData(data, 0, 0);
  await fetch(`/capture/${name}`, { method: "POST", body: await c.convertToBlob({ type: "image/png" }) });
}
/** zone (facultatif) : { e, n, radius } en m depuis la caméra, repère (est, nord) ; remplace le filtre « à moins de NEAR m de la caméra » par
 * « rangée dont le milieu est à moins de radius m de (e, n) » (passage visé hors de NEAR, jusqu'à la portée de la vue). */
function findStripes(sample, headingDeg, roadDeg, zone = null) {
  // Bandes parallèles à l'axe de la route (passages droits ; en biais : angle donné dans tests/passages-pietons.js).
  // Orientation affinée à ±4° par la netteté du profil des colonnes, toujours sur le même cadre (celui trouvé dans l'axe) :
  // une erreur de 2° ne change la largeur que de 0,06 %. Chercher sur ±45° trouvait parfois une direction à 20-30° des
  // bandes (rangées en biais qui les traversent aussi), d'où des largeurs fausses de 6 à 15 %.
  const keep = (th) => {
    if (!zone) return close;
    const { ua, us } = axes(th);
    return ({ r, run }) => {
      const a = along(r), s = across((run[0][0] + run.at(-1)[1]) / 2);
      return Math.hypot(a * ua[0] + s * us[0] - zone.e, a * ua[1] + s * us[1] - zone.n) < zone.radius;
    };
  };
  // Avec une zone, la vue n'est lue que dans une fenêtre (zone élargie de 1,5 m) : les seuils de détection ne dépendent plus de ce qui est
  // hors de la zone (trottoirs clairs, véhicule)
  const win = (th) => {
    if (!zone) return [0, RR - 1, [0, RW]];
    const { ua, us } = axes(th), a = zone.e * ua[0] + zone.n * ua[1], s = zone.e * us[0] + zone.n * us[1], m = zone.radius + 1.5;
    return [Math.floor((12 - a - m) / RPX), Math.ceil((12 - a + m) / RPX), [Math.floor((s - m + 8) / RPX), Math.ceil((s + m + 8) / RPX)]];
  };
  const rast = (th, r0, r1, step) => { const [w0, w1, cols] = win(th); return raster(sample, th, Math.max(r0, w0), Math.min(r1, w1), step, cols); };
  const base = roadDeg * RAD, all0 = detect(rast(base, 0, RR - 1, 3), 3), rows0 = all0.filter(keep(base));
  if (S.captures && zone) log(`  détail ${S.tag} : zone (${zone.e.toFixed(1)}, ${zone.n.toFixed(1)}) rayon ${zone.radius}, route ${roadDeg.toFixed(1)}°, rangées ${all0.length} dont ${rows0.length} dans la zone`);
  if (rows0.length < 3) return null;
  const sharp = (phi) => sharpness(rast(base + phi * RAD, Math.min(...rows0.map((x) => x.r)), Math.max(...rows0.map((x) => x.r)), 3), rows0, 3);
  const values = [], steps = [];
  for (let d = -4; d <= 4; d += 0.5) { steps.push(d); values.push(sharp(d)); }
  const k = values.indexOf(Math.max(...values));
  let phi = steps[k];
  if (k > 0 && k < values.length - 1) {
    const [l, m, r] = values.slice(k - 1, k + 2), curve = l - 2 * m + r;
    if (curve < 0) phi += 0.25 * (l - r) / curve;
  }
  const theta = base + phi * RAD, [f0, f1] = span(detect(rast(theta, 0, RR - 1, 3), 3).filter(keep(theta)), 6);
  const final = rast(theta, f0, f1, 1), rows = detect(final, 1, f0, f1).filter(keep(theta)), { ua, us } = axes(theta);
  S.lastImage = { img: final, name: `passage-${S.tag}.png` };
  const hr = headingDeg * RAD, car = (s, a) => {  // empreinte du véhicule (3,2 m le long, 1,1 m en travers du cap)
    const e = a * ua[0] + s * us[0], n = a * ua[1] + s * us[1];
    return Math.abs(e * Math.sin(hr) + n * Math.cos(hr)) < 3.2 && Math.abs(e * Math.cos(hr) - n * Math.sin(hr)) < 1.1;
  };
  const groups = [];
  for (const { r, run } of rows) {
    const a = along(r);
    for (const [s0, s1] of run) {
      const c = (s0 + s1) / 2;
      if (car(-8 + c * RPX, a)) continue;
      let g = groups.find((g) => Math.abs(g.c - c) * RPX < 0.25);
      if (!g) groups.push(g = { c, cs: [], left: [], right: [], a: [] });
      g.cs.push(c); g.c = g.cs.reduce((t, v) => t + v, 0) / g.cs.length;
      g.left.push(-8 + s0 * RPX); g.right.push(-8 + s1 * RPX); g.a.push(a);
    }
  }
  const most = Math.max(0, ...groups.map((g) => g.a.length));
  if (S.captures) log(`  détail ${S.tag} : angle ${phi.toFixed(2)}° de la route, rangées ${rows.length}, groupes ${groups.map((g) => `${(-8 + g.c * RPX).toFixed(2)}:${g.a.length}:${(pct(g.right.map((r, i) => r - g.left[i]), 0.75) - pct(g.right.map((r, i) => r - g.left[i]), 0.25)).toFixed(3)}`).join(" ")}`);
  let stripes = groups.filter((g) => g.a.length >= Math.max(10, most / 2)).map((g) => {
    const widths = g.left.map((l, i) => g.right[i] - l);
    return { left: med(g.left), right: med(g.right), a: med(g.a), width: med(widths), a0: Math.min(...g.a), a1: Math.max(...g.a), iqr: pct(widths, 0.75) - pct(widths, 0.25) };
  }).filter((s) => s.iqr < 0.03);
  if (stripes.length >= 4) {  // largeur aberrante (bande usée, cachée) : à plus de 3 écarts médians de la médiane
    const m = med(stripes.map((s) => s.width)), mad = med(stripes.map((s) => Math.abs(s.width - m))) || 0.005;
    stripes = stripes.filter((s) => Math.abs(s.width - m) <= 3 * mad);
  }
  return { theta, stripes: stripes.sort((x, y) => x.left - y.left) };
}

/** Mesure de la vue affichée : bandes, roulis restant, incertitude affichée de chaque bande. */
function measure(Dessus, site) {
  const now = Dessus.layersNow(), main = now.layers[0], pose = main.pose, H = pose.height;
  const t0 = Date.now(), view = bigView(Dessus, main, now.terrain);
  S.times.rendu = (S.times.rendu || 0) + Date.now() - t0;
  S.lastImage = null;
  const found = findStripes(view, pose.heading, site.angle != null ? pose.heading + site.angle : Dessus.roadHeading(view, pose.heading) / RAD);
  if (!found && S.captures) S.lastImage = { img: raster(view, pose.heading * RAD), name: `passage-${S.tag}-rien.png` };
  if (!found || found.stripes.length < 3) return { pose, n: found?.stripes.length || 0 };
  const { ua, us } = axes(found.theta), hr = pose.heading * RAD, across = [Math.cos(hr), -Math.sin(hr)];
  const phi = found.theta - hr, k = Math.cos(phi) ** 2;
  const at = (s, a) => [a * ua[0] + s * us[0], a * ua[1] + s * us[1]];
  const stripes = found.stripes.map((s) => {
    const p = at(s.left, s.a), q = at(s.right, s.a), c = at((s.left + s.right) / 2, s.a);
    return { ...s, x: 2 * (c[0] * across[0] + c[1] * across[1]) * k / H, shown: Dessus.shownError(p, q, [main], SIGMA_GROUND),
      model: Dessus.measureError(p, q, [main], SIGMA_GROUND) };
  });
  // largeur = w0 (1 + x δ) : droite des largeurs selon x, roulis restant δ = pente / w0
  const n = stripes.length, mx = stripes.reduce((t, s) => t + s.x, 0) / n, mw = stripes.reduce((t, s) => t + s.width, 0) / n;
  const sxx = stripes.reduce((t, s) => t + (s.x - mx) ** 2, 0), b = stripes.reduce((t, s) => t + (s.x - mx) * (s.width - mw), 0) / sxx;
  const w0 = mw - b * mx;
  return { pose, n, stripes, median: med(stripes.map((s) => s.width)), roll: b / w0 / RAD, phi: phi / RAD };
}

/** Position du passage dans la vue affichée, en (est, nord) m depuis la caméra : moyenne des centres des bandes (milieu de leur étendue le
 * long de la route). zone : voir findStripes (sans zone : passage à moins de NEAR m). Renvoie { pose, n, theta, centre, edges (milieux des deux extrémités des bandes), cut (bande au bord de la vue), stripes, length } ; centre
 * absent sans trois bandes au moins. Sert à essai-profondeur.html. */
function locate(Dessus, site, zone = null) {
  const now = Dessus.layersNow(), main = now.layers[0], pose = main.pose;
  const view = bigView(Dessus, main, now.terrain);
  S.lastImage = null;
  const road = site?.angle != null ? pose.heading + site.angle : Dessus.roadHeading(view, pose.heading) / RAD;
  const found = findStripes(view, pose.heading, road, zone);
  if ((!found || found.stripes.length < 3) && S.captures) S.lastImage = { img: raster(view, road * RAD), name: `passage-${S.tag}-rien.png` };
  if (!found || found.stripes.length < 3) return { pose, n: found?.stripes.length || 0 };
  const { ua, us } = axes(found.theta), at = (s, a) => [a * ua[0] + s * us[0], a * ua[1] + s * us[1]];
  const centres = found.stripes.map((s) => at((s.left + s.right) / 2, (s.a0 + s.a1) / 2));
  const mean = (i) => centres.reduce((t, c) => t + c[i], 0) / centres.length;
  const sMid = med(found.stripes.map((s) => (s.left + s.right) / 2)), edges = [at(sMid, med(found.stripes.map((s) => s.a0))), at(sMid, med(found.stripes.map((s) => s.a1)))];
  const cut = found.stripes.some((s) => s.a1 > along(0) - 0.3 || s.a0 < along(RR - 1) + 0.3 || Math.abs((s.left + s.right) / 2) > 7.7);  // bande touchant le bord de la vue
  return { pose, n: found.stripes.length, theta: found.theta, centre: [mean(0), mean(1)], edges, cut, stripes: found.stripes,
    length: med(found.stripes.map((s) => s.a1 - s.a0)) };
}

// ---------------------------------------------------------------------------------------------------------------
// Flèche de rabattement : vue de 30 m de côté dans le repère de la route (2 cm par pixel, le long 15..-15 m, en travers
// -15..15 m, positif à droite du cap), peinture blanche par seuil local, composantes connexes (une fermeture de 12 cm en travers et de 48 cm
// le long de l'axe relie le fût (mince, usé, par morceaux) et la pointe), véhicule exclu. Garde la composante dont l'étendue le long de l'axe est de 4 à 8 m et la largeur de
// 0,3 à 2,5 m ; plusieurs candidates : celle qui a le plus de peinture. Bornes robustes : première et dernière tranche de
// 2 cm (le long, ou en travers) qui contient au moins 6 pixels de peinture (12 cm : écarte les filets isolés).
const AN = 1500, AM = 0.02, AHALF = AN * AM / 2;
const aAlong = (r) => AHALF - (r + 0.5) * AM, aAcross = (q) => -AHALF + (q + 0.5) * AM;
function boxMean(img, n, rad) {  // moyenne glissante carrée (image intégrale), NaN comptés comme la moyenne globale
  const I = new Float64Array((n + 1) * (n + 1));
  for (let y = 0; y < n; y++) { let s = 0; for (let x = 0; x < n; x++) { s += img[y * n + x]; I[(y + 1) * (n + 1) + x + 1] = I[y * (n + 1) + x + 1] + s; } }
  const out = new Float32Array(n * n);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const y0 = Math.max(0, y - rad), y1 = Math.min(n, y + rad + 1), x0 = Math.max(0, x - rad), x1 = Math.min(n, x + rad + 1);
    out[y * n + x] = (I[y1 * (n + 1) + x1] - I[y0 * (n + 1) + x1] - I[y1 * (n + 1) + x0] + I[y0 * (n + 1) + x0]) / ((y1 - y0) * (x1 - x0));
  }
  return out;
}
function dilate(mask, n, rad, radY = rad) {  // fermeture sans érosion : maximum glissant séparable
  const tmp = new Uint8Array(n * n), out = new Uint8Array(n * n);
  for (let y = 0; y < n; y++) { let last = -1e9; const row = y * n;  // distance au dernier pixel allumé, de chaque côté
    const near = new Int32Array(n).fill(1e9);
    for (let x = 0; x < n; x++) { if (mask[row + x]) last = x; near[x] = x - last; }
    last = 1e9; for (let x = n - 1; x >= 0; x--) { if (mask[row + x]) last = x; near[x] = Math.min(near[x], last - x); tmp[row + x] = near[x] <= rad ? 1 : 0; } }
  for (let x = 0; x < n; x++) { const near = new Int32Array(n).fill(1e9); let last = -1e9;
    for (let y = 0; y < n; y++) { if (tmp[y * n + x]) last = y; near[y] = y - last; }
    last = 1e9; for (let y = n - 1; y >= 0; y--) { if (tmp[y * n + x]) last = y; near[y] = Math.min(near[y], last - y); out[y * n + x] = near[y] <= radY ? 1 : 0; } }
  return out;
}
/** Efface de la peinture les lignes longitudinales (continues, ou en tirets réguliers), qui touchent souvent la flèche et fusionnent avec
 * elle à l'étiquetage : (A) composante mince et longue (plus de 9 m le long, largeur moyenne d'au plus 35 cm : ligne continue,
 * même un peu en biais ou courbe) ; (B) colonne (fenêtre de 14 cm) où la peinture couvre au moins 9 m cumulés, en un tronçon d'au
 * moins 8 m ou en au moins 3 tronçons séparés (tirets) : ni le fût ni la pointe d'une flèche (au plus 7 m) n'y satisfont ; dans
 * une telle colonne, seuls les tronçons de moins de 4,5 m (tirets) ou de plus de 8 m sont effacés (flèche posée sur l'axe).
 * Bande effacée : l'étendue de la ligne plus 3 cm de chaque côté. Renvoie le masque des pixels effacés. */
function eraseLines(paint, n) {
  const erase = new Uint8Array(n * n), near = dilate(paint, n, 1), seen = new Uint8Array(n * n), stack = new Int32Array(n * n);
  for (let start = 0; start < n * n; start++) {  // (A)
    if (!near[start] || seen[start]) continue;
    const pix = [];
    let top = 0; stack[top++] = start; seen[start] = 1;
    while (top) {
      const i = stack[--top], r = (i / n) | 0, q = i - r * n;
      if (paint[i]) pix.push(i);
      for (let dr = -1; dr <= 1; dr++) for (let dq = -1; dq <= 1; dq++) {
        const r2 = r + dr, q2 = q + dq;
        if (r2 < 0 || q2 < 0 || r2 >= n || q2 >= n) continue;
        const j = r2 * n + q2;
        if (near[j] && !seen[j]) { seen[j] = 1; stack[top++] = j; }
      }
    }
    if (pix.length < 100) continue;
    const rows = new Set(pix.map((i) => (i / n) | 0));
    const r0 = Math.min(...rows), r1 = Math.max(...rows);
    if ((r1 - r0 + 1) * AM > 9 && pix.length / rows.size * AM <= 0.35) for (const i of pix) erase[i] = 1;
  }
  const pre = new Uint16Array(n * (n + 1)), HALF = 3;  // (B)
  for (let r = 0; r < n; r++) for (let q = 0; q < n; q++) pre[r * (n + 1) + q + 1] = pre[r * (n + 1) + q] + paint[r * n + q];
  const line = new Uint8Array(n);
  for (let q = 0; q < n; q++) {
    const q0 = Math.max(0, q - HALF), q1 = Math.min(n, q + HALF + 1);
    let total = 0, longest = 0, runs = 0, gap = 1e9, runStart = 0;
    for (let r = 0; r < n; r++) {
      if (pre[r * (n + 1) + q1] - pre[r * (n + 1) + q0] > 0) {
        total++;
        if (gap > 12) { runStart = r; runs += gap > 40 ? 1 : 0; if (gap >= 1e9) runs = 1; }
        longest = Math.max(longest, r - runStart + 1); gap = 0;
      } else gap++;
    }
    line[q] = total >= 450 && (longest >= 400 || runs >= 3) ? 1 : 0;
  }
  for (let q = 0; q < n; q++) {  // dans une colonne de ligne, les tronçons de peinture de 4,5 à 8 m (une flèche posée sur l'axe) sont gardés
    if (!line[q]) continue;
    const q0 = Math.max(0, q - HALF), q1 = Math.min(n, q + HALF + 1), runs = [];
    for (let r = 0; r < n; r++) {
      if (pre[r * (n + 1) + q1] - pre[r * (n + 1) + q0] === 0) continue;
      const last = runs.at(-1);
      if (last && r - last[1] <= 12) last[1] = r; else runs.push([r, r]);
    }
    for (const [a, b] of runs) {
      const length = (b - a + 1) * AM;
      if (length < 4.5 || length > 8) for (let r = a; r <= b; r++) erase[r * n + q] = 1;
    }
  }
  // (C) tiret ou filet isolé : peinture dont la largeur en travers est de moins de 22 cm (la pointe d'une flèche est vite plus large),
  // en morceau de plus de 2 m le long
  const thin = new Uint8Array(n * n);
  for (let r = 0; r < n; r++) for (let q = 0; q < n;) {
    if (!paint[r * n + q] || erase[r * n + q]) { q++; continue; }
    let q1 = q;
    while (q1 < n && paint[r * n + q1]) q1++;
    if (q1 - q < 11) for (let k = q; k < q1; k++) thin[r * n + k] = 1;
    q = q1;
  }
  const seenT = new Uint8Array(n * n);
  for (let start = 0; start < n * n; start++) {
    if (!thin[start] || seenT[start]) continue;
    const pix = [];
    let top = 0; stack[top++] = start; seenT[start] = 1;
    while (top) {
      const i = stack[--top], r = (i / n) | 0, q = i - r * n;
      pix.push(i);
      for (let dr = -1; dr <= 1; dr++) for (let dq = -1; dq <= 1; dq++) {
        const r2 = r + dr, q2 = q + dq;
        if (r2 < 0 || q2 < 0 || r2 >= n || q2 >= n) continue;
        const j = r2 * n + q2;
        if (thin[j] && !seenT[j]) { seenT[j] = 1; stack[top++] = j; }
      }
    }
    let r0 = n, r1 = 0;
    for (const i of pix) { const r = (i / n) | 0; if (r < r0) r0 = r; if (r > r1) r1 = r; }
    if ((r1 - r0 + 1) * AM > 2 && pix.length > 60) for (const i of pix) erase[i] = 1;
  }
  const wide = dilate(erase, n, 2);  // 3 cm de marge
  for (let i = 0; i < n * n; i++) if (wide[i] && paint[i]) { erase[i] = 1; paint[i] = 0; } else erase[i] = 0;
  return erase;
}
/** Flèche dans la vue : { found, theta, length, a0, a1, along (centre), across (centre), width, cut, candidates, img, mask, box }.
 * view : échantillonneur (est, nord) de bigView ; heading : cap de la photo (degrés). */
function findArrow(Dessus, view, heading) {
  const theta = Dessus.roadHeading(view, heading), { ua, us } = axes(theta), n = AN;
  const img = new Float32Array(n * n);
  for (let r = 0; r < n; r++) for (let q = 0; q < n; q++) {
    const a = aAlong(r), s = aAcross(q);
    img[r * n + q] = view(a * ua[0] + s * us[0], a * ua[1] + s * us[1]);
  }
  const hr = heading * RAD, filled = Float32Array.from(img);
  const known = [...img].filter((v) => !Number.isNaN(v)).sort((x, y) => x - y);
  const p = (f) => known[Math.floor(f * (known.length - 1))], lo = p(0.5), hi = p(0.97);
  for (let i = 0; i < filled.length; i++) if (Number.isNaN(filled[i])) filled[i] = lo;
  const mean = boxMean(filled, n, 75), contrast = Math.max(20, 0.3 * (hi - lo)), paint = new Uint8Array(n * n);
  for (let r = 0; r < n; r++) for (let q = 0; q < n; q++) {
    const i = r * n + q, v = img[i];
    if (Number.isNaN(v) || v < lo + 0.25 * (hi - lo) || v - mean[i] < contrast) continue;
    const a = aAlong(r), s = aAcross(q), e = a * ua[0] + s * us[0], no = a * ua[1] + s * us[1];
    if (Math.abs(e * Math.sin(hr) + no * Math.cos(hr)) < 4.6 && Math.abs(e * Math.cos(hr) - no * Math.sin(hr)) < 2.2) continue;  // véhicule : son toit, projeté sur la route, s'étale sur 8 m x 4 m
    paint[i] = 1;
  }
  const erased = eraseLines(paint, n);  // lignes voisines retirées avant l'étiquetage
  // grain isolé (reflets près du véhicule, herbe) : relie à la flèche des pixels épars ; on ne garde que la peinture dense (5 voisins sur 9)
  const density = boxMean(Float32Array.from(paint), n, 1);
  for (let i = 0; i < n * n; i++) if (paint[i] && density[i] < 0.5) paint[i] = 0;
  const label_ = (radX, radY) => {
  const closed = dilate(paint, n, radX, radY), label = new Int32Array(n * n), stack = new Int32Array(n * n), comps = [];
  for (let start = 0; start < n * n; start++) {
    if (!closed[start] || label[start]) continue;
    const id = comps.length + 1, pix = [];
    let top = 0; stack[top++] = start; label[start] = id;
    while (top) {
      const i = stack[--top], r = (i / n) | 0, q = i - r * n;
      if (paint[i]) pix.push(i);
      for (let dr = -1; dr <= 1; dr++) for (let dq = -1; dq <= 1; dq++) {
        const r2 = r + dr, q2 = q + dq;
        if (r2 < 0 || q2 < 0 || r2 >= n || q2 >= n) continue;
        const j = r2 * n + q2;
        if (closed[j] && !label[j]) { label[j] = id; stack[top++] = j; }
      }
    }
    if (pix.length < 150) continue;
    const rows = new Int32Array(n), cols = new Int32Array(n);
    for (const i of pix) { rows[(i / n) | 0]++; cols[i % n]++; }
    const first = (h) => h.findIndex((c) => c >= 6), last = (h) => h.length - 1 - [...h].reverse().findIndex((c) => c >= 6);
    const r0 = first(rows), r1 = last(rows), q0 = first(cols), q1 = last(cols);
    if (r0 < 0 || q0 < 0) continue;
    const a0 = aAlong(r1) - AM / 2, a1 = aAlong(r0) + AM / 2, s0 = aAcross(q0) - AM / 2, s1 = aAcross(q1) + AM / 2;
    comps.push({ id, pix, length: a1 - a0, a0, a1, width: s1 - s0, s0, s1, along: (a0 + a1) / 2, across: (s0 + s1) / 2,
      cut: (a0 < 4.9 && a1 > -4.9 && s0 < 2.4 && s1 > -2.4) /* masquée par le véhicule */ || a1 > AHALF - 0.15 || a0 < -AHALF + 0.15 || s0 < -AHALF + 0.15 || s1 > AHALF - 0.15 });
  }
  return comps;
  };
  const sizeOk = (c) => c.length >= 4 && c.length <= 8 && c.width >= 0.3 && c.width <= 1.5 && c.fill <= 0.55 && Math.abs(c.across) <= 5;  // dans la voie du véhicule ou la voisine, pas sur un bas-côté
  // remplissage : peinture / cadre ; une flèche (fût mince, pointe) en remplit environ le tiers, une bande de rive tronçonnée presque tout
  // d'abord une fermeture courte (6 cm en travers, 12 cm le long) : la flèche entière, séparée des blobs et lignes proches ;
  // à défaut la fermeture longue (12 cm, 48 cm), pour un fût usé, par morceaux
  let comps = label_(3, 6), ok = [];
  for (const c of comps) c.fill = c.pix.length * AM * AM / (c.length * c.width);
  ok = comps.filter(sizeOk);
  if (!ok.length) {
    comps = label_(6, 24);
    for (const c of comps) c.fill = c.pix.length * AM * AM / (c.length * c.width);
    ok = comps.filter(sizeOk);
  }
  ok.sort((x, y) => y.pix.length - x.pix.length);
  const best = ok[0] || null;
  return { found: Boolean(best), theta, ...(best || {}), candidates: comps.filter((c) => c.length >= 2).map((c) => ({ length: c.length, width: c.width,
    along: c.along, across: c.across, pixels: c.pix.length })), img, comps, best, erased };
}
/** Capture PNG de la vue de la flèche : peinture candidate en jaune, flèche retenue en rouge et son cadre en vert, caméra en bleu. */
async function captureArrow(found, name) {
  const n = AN, c = new OffscreenCanvas(n, n), x = c.getContext("2d"), data = x.createImageData(n, n);
  for (let i = 0; i < n * n; i++) { const v = found.img[i], g = Number.isNaN(v) ? 0 : v; data.data[4 * i] = data.data[4 * i + 1] = data.data[4 * i + 2] = g; data.data[4 * i + 3] = 255; }
  if (found.erased) for (let i = 0; i < n * n; i++) if (found.erased[i]) { const k = 4 * i; data.data[k] = 0; data.data[k + 1] = 160; data.data[k + 2] = 255; }
  for (const comp of found.comps || []) {
    const mine = comp === found.best;
    for (const i of comp.pix) { const k = 4 * i; if (mine) { data.data[k] = 255; data.data[k + 1] = 40; data.data[k + 2] = 40; } else { data.data[k] = 255; data.data[k + 1] = 220; data.data[k + 2] = 0; } }
  }
  x.putImageData(data, 0, 0);
  x.font = "16px monospace"; x.fillStyle = "#f0f";
  for (const comp of found.comps || []) if (comp.length >= 2) x.fillText(`${comp.length.toFixed(1)}x${comp.width.toFixed(2)} r${(comp.fill ?? 0).toFixed(2)}`, (comp.s0 + AHALF) / AM, (AHALF - comp.a1) / AM - 4);
  const px = (s) => (s + AHALF) / AM, py = (a) => (AHALF - a) / AM;
  x.strokeStyle = "#0f0"; x.lineWidth = 2;
  if (found.best) x.strokeRect(px(found.s0), py(found.a1), px(found.s1) - px(found.s0), py(found.a0) - py(found.a1));
  x.fillStyle = "#08f"; x.fillRect(px(0) - 5, py(0) - 5, 10, 10);
  x.strokeStyle = "#08f"; x.beginPath(); x.moveTo(px(0), py(0)); x.lineTo(px(0), py(2)); x.stroke();  // cap de la route
  x.fillStyle = "#fff"; x.font = "20px monospace";
  x.fillText(found.found ? `flèche ${found.length.toFixed(3)} m (largeur ${found.width.toFixed(2)} m)${found.cut ? " COUPÉE" : ""}` : "flèche non trouvée", 10, 24);
  x.fillText("vue ±15 m, devant en haut ; rouge : flèche retenue, jaune : autres marquages, cyan : lignes effacées, bleu : caméra", 10, n - 12);
  await fetch(`/capture/${name}`, { method: "POST", body: await c.convertToBlob({ type: "image/png" }) });
}

return { state: S, busy, open, awaitProfile, bigView, findStripes, measure, locate, findArrow, captureArrow, capture, KEYS, f3, pct, med, PX, RAD };
})();
