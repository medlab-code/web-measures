// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Profil en long de la route : calcul de cassure de pente, légende et tracé SVG (src/profil.js).

import { ETIQ, LINE, SHOW, declutter, el, neighbours, num, textWidth } from "./profil-etiquettes.js";

// Profil en long : exagération verticale FIXE (hauteurs ×2 par rapport aux distances), choisie pour faire tenir des pentes jusqu'à
// environ 9 % sur 100 m dans 160 px (9 % × 2 × 692 px / 100 m ≈ 125 px) et garder lisibles une pente de 2 % (28 px sur 100 m) et un creux de
// 50 cm (7 px). Le graphique grandit (jusqu'à LONG_PH_MAX) si le relief ne tient pas dans 160 px, jamais le facteur.
const LONG_EXAGERATION = 2, LONG_PH_MIN = 160, LONG_PH_MAX = 480;
let longCount = 0;  // numéro du cadre de découpe (identifiant unique par graphique, plusieurs dans une page)

// Cassure du profil en long (calcul seulement, rien n'est dessiné) : deux droites ajustées par moindres carrés, point de cassure choisi au mieux (somme des carrés des écarts
// minimale). « Nette » = deux profils distincts, pas du bruit ou des ondulations qu'une seule droite lisse ; toutes ces conditions à la fois
// (seuils provisoires) ; sinon, une seule pente.
const CASSURE_MIN_PCT = 2;  // écart de pente (points de %) entre les deux parties : au moins
const CASSURE_MIN_LONG = 20;  // longueur (m) de chaque partie : au moins
const CASSURE_MIN_PART = 0.25;  // et au moins cette part de la longueur totale du profil
const CASSURE_GAIN = 0.5;  // écart RMS à deux droites au plus cette part de celui d'une seule droite
const CASSURE_DROIT = 0.25;  // écart RMS de chaque partie au plus cette part de la hauteur apportée par la cassure (écart de pente × la plus courte partie)
const CASSURE_SIGMAS = 3;  // écart de pente au moins ce nombre de fois l'incertitude des deux pentes (issue des résidus)
/** Droite des moindres carrés de pts [d, z] : pente (m/m), altitude à d, somme des carrés des écarts, écart RMS, incertitude de la pente. */
function lineFit(pts) {
  const n = pts.length, md = pts.reduce((a, [d]) => a + d, 0) / n, mz = pts.reduce((a, [, z]) => a + z, 0) / n;
  const sxx = pts.reduce((a, [d]) => a + (d - md) ** 2, 0), slope = sxx ? pts.reduce((a, [d, z]) => a + (d - md) * (z - mz), 0) / sxx : 0;
  const at = (d) => mz + slope * (d - md), sse = pts.reduce((a, [d, z]) => a + (z - at(d)) ** 2, 0), rms = Math.sqrt(sse / n);
  return { slope, at, sse, rms, sigma: sxx ? rms / Math.sqrt(sxx) : Infinity };
}
/** Parties du profil en long (points [d, z], d croissant dans le sens de la photo) : avec cassure nette, deux parties
 * { de, a, pente (%), z0, z1, rms } ; sinon une seule sur tout le profil (cassure: false). null sans assez de points. */
function cassure(points) {
  const pts = [...points].sort((p, q) => p[0] - q[0]);
  if (pts.length < 6 || pts.at(-1)[0] - pts[0][0] < 1e-6) return null;
  const part = (list) => { const f = lineFit(list), [de, a] = [list[0][0], list.at(-1)[0]];
    return { de, a, pente: 100 * f.slope, z0: f.at(de), z1: f.at(a), rms: f.rms, sigma: f.sigma, sse: f.sse }; };
  const whole = part(pts), total = whole.a - whole.de, minLong = Math.max(CASSURE_MIN_LONG, CASSURE_MIN_PART * total);
  let best = null;
  for (let k = 2; k < pts.length - 2; k++) {  // point de cassure sur un point mesuré, commun aux deux parties
    const [left, right] = [pts.slice(0, k + 1), pts.slice(k)];
    if (left.at(-1)[0] - left[0][0] < minLong || right.at(-1)[0] - right[0][0] < minLong) continue;
    const [a, b] = [part(left), part(right)];
    if (!best || a.sse + b.sse < best[0].sse + best[1].sse) best = [a, b];
  }
  if (best) {
    const [a, b] = best, jump = Math.abs(b.pente - a.pente) / 100, high = jump * Math.min(a.a - a.de, b.a - b.de);
    const rms2 = Math.sqrt((a.sse + b.sse) / pts.length);
    const sharp = 100 * jump >= CASSURE_MIN_PCT && rms2 <= CASSURE_GAIN * whole.rms && Math.max(a.rms, b.rms) <= CASSURE_DROIT * high
      && jump >= CASSURE_SIGMAS * Math.hypot(a.sigma, b.sigma);
    if (sharp) return { cassure: true, parties: best };
  }
  return { cassure: false, parties: [whole] };
}

const DECK_SOURCES = { rtk: "altitude RTK des photos", droite: "droite entre les culées", pente: "pente de l'approche prolongée" };
const BOTTOM_NAMES = { eau: "surface de l'eau (LiDAR)", sec: "terrain naturel (LiDAR)" };  // eau de la BD TOPO sous le pont, ou non
/** Ponts du profil en long (ouvrages avec leur fond LiDAR « relief », App._long_profile) : le tablier en trait plein, le fond brut dessous en
 * remplissage plus clair (si « Terrain sous les ponts » est cochée), et d'où vient le tablier (discret). */
const deckBridges = (long) => (long.ouvrages || []).filter((o) => o.type === "pont" && o.relief?.length);
/** Vrai si le segment (x1, y1)-(x2, y2) touche le rectangle [x0, y0, x1, y1] (découpage de Liang-Barsky). */
function segmentCutsRect(ax, ay, bx, by, [rx0, ry0, rx1, ry1]) {
  let t0 = 0, t1 = 1;
  const [dx, dy] = [bx - ax, by - ay];
  for (const [p, q] of [[-dx, ax - rx0], [dx, rx1 - ax], [-dy, ay - ry0], [dy, ry1 - ay]]) {
    if (p === 0) {
      if (q < 0) return false;  // parallèle au bord, en dehors
    } else if (p < 0) {
      if (q / p > t1) return false;
      t0 = Math.max(t0, q / p);
    } else {
      if (q / p < t0) return false;
      t1 = Math.min(t1, q / p);
    }
  }
  return true;
}

const bottomName = (o) => BOTTOM_NAMES[o.fond] || "fond (LiDAR)";  // fond inconnu : BD TOPO pas encore lue
function bridgeLegend(long, show) {
  const deck = deckBridges(long), sources = [...new Set(deck.map((o) => DECK_SOURCES[o.tablier]).filter(Boolean))];
  const names = [...new Set(deck.map(bottomName))];
  return "pont : tablier en trait plein" + (show.fond && deck.length ? `, ${names.join(" ou ")} en remplissage plus clair` : "")
    + (sources.length ? ` (tablier : ${sources.join(", ")})` : "");
}

/** Lecture du profil en long (drawLong), pour la légende : une ligne courte (pente moyenne, trait violet, bande des
 * travers, repères pointillés), puis les ponts, creux comblés et tunnels s'il y en a. "" sans profil en long. */
function longLegend(long, show = SHOW, profile = null) {
  if (!long?.points?.length) return "";
  const kinds = new Set((long.ouvrages || []).map((o) => o.type)), parts = show.ponts ? [
    ...(kinds.has("pont") ? [bridgeLegend(long, show)] : []),
    ...(kinds.has("creux") ? ["creux comblé : creux du terrain sous la route, sans doute un pont absent de la BD TOPO"] : []),
    ...(kinds.has("tunnel") ? ["tunnel : route tracée de bout en bout (tirets)"] : [])] : [];
  const reach = Math.max(0, ...(profile ? neighbours(profile) : [10]));
  const marks = [...(show.carrefours ? ["carrefours", "fins de route"] : []), ...(show.ponts ? ["ponts"] : [])];
  return `Profil en long${show.pentes ? ` : pente moyenne de ${num(Math.abs(long.pente))} % (${long.pente >= 0 ? "montée" : "descente"}). `
    + "Pente en violet : une seule valeur ajustée par moindres carrés sur tout le profil (rien si elle est inférieure à 0,5 %), ou une par "
    + `partie${show.cassure ? ", avec un petit trait à leur limite," : ""} si deux profils nets se dessinent (écart de pente d'au moins ${CASSURE_MIN_PCT} points, parties d'au moins ${CASSURE_MIN_LONG} m, pas du bruit). ` : ". "}`
    + (reach ? `Bande grise : les ${profile ? neighbours(profile).length * 2 + 1 : 5} travers du graphique du dessus (−${reach} à +${reach} m, la photo à 0). ` : "")
    + (marks.length ? `Repères pointillés : ${marks.join(", ")}.` : "")
    + (parts.length ? ` ${parts.join(" · ")}.` : "");
}

/** Profil en long (App._compute_edges : en_long, points [d, z], d > 0 dans le sens de la photo) : graphique de 160 px
 * de haut au moins (hauteurs ×LONG_EXAGERATION, plus haut si le relief ne tient pas) sous le profil en travers, 0 = le sol sous la caméra, la caméra flottant à camera m au-dessus ; null
 * sans données. Pour le lire avec le profil en travers : bande pâle de −10 à +10 m autour de la photo, graduée aux 5
 * travers (−10, −5, 0, +5, +10 m ; la photo en trait plus marqué). Les parties du profil (une, ou deux si cassure nette : voir cassure) ont leur pente calculée, en étiquette violette
 * (le rouge est réservé au dévers), étiquetés avec leur pente ; l'étiquette se place sous le trait, côté bas de la
 * pente, donc aussi en descente. Fins de route, carrefours et ponts sont nommés dans une zone au-dessus du cadre,
 * étagés sans chevauchement (textWidth) et reliés par un pointillé à un point du terrain ; la zone n'a que la hauteur
 * des rangs utilisés. Un repère hors de la bande des travers n'a jamais son nom au-dessus de la bande : le nom se
 * place du côté extérieur et se coupe en lignes plus courtes si la place manque, pour ne pas sembler être à la photo. */
function drawLong(long, camera = 1.9, show = SHOW, profile = null) {
  if (!long?.points?.length) return null;
  const LW = 760, L = 52, R = 26, B = 56, pw = LW - L - R;
  const [d0, d1] = [-50, 50];  // axe fixe (App.LONG_REACH) ; au-delà du bout du tronçon, pas de terrain : vide
  const pxm = LONG_EXAGERATION * pw / (d1 - d0);  // échelle verticale en px/m : toujours la même (jamais ajustée au relief)
  // Travers du graphique du dessus (profile.profils : coupes retenues, App.set_edge_along), à leur distance dans le sens de la photo
  const cuts = profile
    ? [...new Set(profile.profils.map((p) => (profile.avant === false ? -p.le_long : p.le_long)))].sort((a, b) => a - b) : [-10, -5, 0, 5, 10];
  const BAND = Math.max(0, ...cuts.map(Math.abs));  // demi-largeur de la bande des travers, en m
  const has = {};
  const X = (d) => L + (d - d0) / ((d1 - d0) || 1) * pw;
  const ds = long.points.map(([d]) => d), zs = long.points.map(([, z]) => z);
  const at = (d) => {  // altitude interpolée à la distance d
    const k = ds.findIndex((v) => v >= d);
    if (k < 0) return zs[zs.length - 1];
    return k === 0 ? zs[0] : zs[k - 1] + (zs[k] - zs[k - 1]) * (d - ds[k - 1]) / (ds[k] - ds[k - 1]);
  };
  // Coupe une ligne en morceaux d'au plus max px (mot à mot, un mot trop long reste entier)
  const wrap = (text, max) => {
    const out = [];
    for (const word of text.split(" ")) {
      const last = out.length - 1;
      if (last >= 0 && textWidth(`${out[last]} ${word}`, 13, 500) <= max) out[last] += ` ${word}`;
      else out.push(word);
    }
    return out;
  };
  // Repères (fins de route, carrefours, ponts) : un nom chacun, étagé s'il en recouvre un autre
  const marks = [];
  has.carrefours = (long.fins || []).some((e) => e.d >= d0 && e.d <= d1);
  has.ponts = (long.ouvrages || []).some((o) => Math.min(o.a, d1) > Math.max(o.de, d0));
  has.fond = deckBridges(long).some((o) => Math.min(o.a, d1) > Math.max(o.de, d0));
  for (const e of show.carrefours ? long.fins || [] : []) {
    if (e.d < d0 || e.d > d1) continue;
    // « fin de la D16 » (la route s'arrête : le profil aussi), puis le carrefour ; sinon le carrefour seul
    const road = e.voie ? (/^[A-Z]+\d/.test(e.voie) ? `la ${e.voie}` : e.voie) : "la route";
    const lines = [...(e.type === "fin" ? [`fin de ${road}`] : []), ...(e.avec?.length ? [`carrefour avec ${e.avec.join(", ")}`] : [])];
    marks.push({ d: e.d, lines, kind: e.type, target: at(e.d) });
  }
  for (const o of show.ponts ? long.ouvrages || [] : []) {
    const [a, b] = [Math.max(o.de, d0), Math.min(o.a, d1)];
    if (b <= a) continue;
    const mid = (a + b) / 2;
    marks.push({ d: mid, lines: [o.type === "pont" ? "pont" : o.type === "creux" ? "creux comblé" : "tunnel"], kind: o.type, target: at(mid) });
  }
  marks.sort((p, q) => p.d - q.d);
  for (const m of marks) {
    const outside = Math.abs(m.d) > BAND, wide = (lines) => Math.max(...lines.map((t) => textWidth(t, 13, 500))) + 4;
    // places à droite et à gauche du trait ; hors de la bande, le nom ne doit pas arriver jusqu'à elle
    const room = { right: (m.d < -BAND ? X(-BAND) - 2 : LW - 4) - X(m.d) - 4, left: m.d > BAND ? 0 : X(m.d) - 8 };
    if (outside && wide(m.lines) > Math.max(room.right, room.left)) {  // trop long : coupé en lignes plus courtes
      m.lines = m.lines.flatMap((t) => wrap(t, Math.max(room.right, room.left) - 4));
    }
    m.right = m.d > BAND || wide(m.lines) <= room.right;  // à droite s'il y tient, sinon à gauche (jamais à gauche au-delà de +10 m)
    const width = wide(m.lines);
    [m.from, m.to] = m.right ? [X(m.d), X(m.d) + 4 + width] : [X(m.d) - 4 - width, X(m.d)];
  }
  const placed = [];
  for (const m of marks) {
    let row = 0;
    const clash = () => placed.some((p) =>
      (m.from < p.to && p.from < m.to && row < p.row + p.lines.length && p.row < row + m.lines.length)  // textes
      || (p.row < row && X(p.d) > m.from - 1 && X(p.d) < m.to + 1)  // trait d'un repère plus haut sous ce nom
      || (row < p.row && X(m.d) > p.from - 1 && X(m.d) < p.to + 1));  // trait de ce repère sous un nom plus bas
    while (clash() && row < 8) row++;
    m.row = row;
    placed.push(m);
  }
  // zone des repères : la hauteur des rangs réellement utilisés (rien : juste le titre)
  const T = 30 + Math.max(0, ...marks.map((m) => m.row + m.lines.length)) * LINE + 6;
  const ground = zs[ds.indexOf(0)], top = ground !== undefined ? ground + camera : null;  // caméra dans le cadre aussi
  const bottoms = show.fond ? deckBridges(long).filter((o) => Math.min(o.a, d1) > Math.max(o.de, d0)) : [];  // fond LiDAR sous les ponts affichés
  const all = [...zs, ...(top !== null ? [top] : []), ...bottoms.flatMap((o) => o.relief.filter(([d]) => d >= d0 && d <= d1).map(([, z]) => z))];
  // Facteur fixe : c'est la hauteur du graphique qui s'adapte (160 px au moins, LONG_PH_MAX au plus), jamais l'échelle. Marge de 25 %,
  // 2 m au moins : une route plate reste plate. Au plafond, la fenêtre est centrée sur le terrain le long de la route (pas sur un
  // fond de vallée sous un pont) et ce qui dépasse est coupé au cadre (clipPath).
  const ph = Math.round(Math.min(LONG_PH_MAX, Math.max(LONG_PH_MIN, Math.max(2, (Math.max(...all) - Math.min(...all)) * 1.25) * pxm)));
  const span = ph / pxm, LH = T + ph + B;
  const fits = Math.max(...all) - Math.min(...all) <= span / 1.25 + 1e-9;
  const centre = fits ? all : [...zs, ...(top !== null ? [top] : [])];
  const zmid = (Math.min(...centre) + Math.max(...centre)) / 2;
  const Z = (z) => T + (zmid + span / 2 - z) * pxm;
  const svg = el("svg",
    { viewBox: `0 0 ${LW} ${LH}`, class: "profil-svg profil-long", role: "img", "aria-label": "Profil en long de la route" });
  const clip = `profil-long-cadre-${++longCount}`;  // cadre du graphique : ce qui dépasse (plafond de hauteur) est coupé
  const cadre = el("clipPath", { id: clip });
  cadre.append(el("rect", { x: L, y: T, width: pw, height: ph }));
  const defs = el("defs", {});
  defs.append(cadre);
  svg.append(defs);
  const coupe = { "clip-path": `url(#${clip})` };
  // bande des travers, sous tout le reste
  if (BAND > 0) svg.append(el("rect", { x: X(Math.min(...cuts)), y: T, width: X(Math.max(...cuts)) - X(Math.min(...cuts)), height: ph, class: "bande-travers" }));
  // graduations des hauteurs par rapport au sol sous la caméra (0), sinon au milieu
  const zStep = [0.25, 0.5, 1, 2, 5, 10].find((s) => span / s <= 5) || 20, base = zs[ds.indexOf(0)] ?? zmid;
  for (let r = Math.ceil((zmid - span / 2 - base) / zStep) * zStep; base + r <= zmid + span / 2; r += zStep) {
    svg.append(el("line", { x1: L, x2: L + pw, y1: Z(base + r), y2: Z(base + r), class: r ? "grille" : "grille zero" }),
      el("text", { x: L - 6, y: Z(base + r) + 4, class: "graduation", "text-anchor": "end" },
        `${r > 0 ? "+" : ""}${num(r, zStep < 1 ? 2 : 0)}`));
  }
  for (let d = Math.ceil(d0 / 10) * 10; d <= d1; d += 10) {
    svg.append(el("line", { x1: X(d), x2: X(d), y1: T, y2: T + ph, class: d ? "grille" : "grille zero" }),
      el("text", { x: X(d), y: T + ph + 19, class: "graduation", "text-anchor": "middle" },
        `${d > 0 ? "+" : d < 0 ? "−" : ""}${Math.abs(d)} m`));
  }
  // les travers (5 au plus) : graduations sur l'axe (la photo, plus marquée), mot discret dessous
  for (const d of cuts) {
    svg.append(el("line", { x1: X(d), x2: X(d), y1: T + ph, y2: T + ph + (d ? 5 : 8), class: d ? "graduation-travers" : "graduation-travers photo" }));
  }
  svg.append(el("line", { x1: X(Math.min(...cuts)), x2: X(Math.max(...cuts)), y1: T + ph, y2: T + ph, class: "axe-travers" }),
    el("text", { x: X(0), y: T + ph + 33, class: "graduation travers-mot", "text-anchor": "middle" }, "travers"));
  const path = long.points.map(([d, z], k) => `${k ? "L" : "M"}${X(d).toFixed(1)},${Z(z).toFixed(1)}`).join("");
  const [first, last] = [Math.min(...ds), Math.max(...ds)];
  // Terre sous le profil, sauf sous le tablier d'un pont dont le fond est affiché : là, rien (l'air) entre le tablier et le fond LiDAR brut,
  // en remplissage plus clair (bleu si une eau de la BD TOPO passe dessous), nommé au milieu s'il y a la place
  const gaps = bottoms.map((o) => [Math.max(o.de, d0, first), Math.min(o.a, d1, last)]).filter(([a, b]) => b > a).sort((p, q) => p[0] - q[0]);
  let from = first;
  for (const [a, b] of [...gaps, [last, last]]) {
    const part = long.points.filter(([d]) => d >= from && d <= a);
    if (part.length > 1) {
      const line = part.map(([d, z], k) => `${k ? "L" : "M"}${X(d).toFixed(1)},${Z(z).toFixed(1)}`).join("");
      svg.append(el("path", { d: `${line}L${X(part.at(-1)[0])},${T + ph}L${X(part[0][0])},${T + ph}Z`, class: "terre", ...coupe }));
    }
    from = b;
  }
  const names = [];  // noms des fonds à poser (voir placeNames)
  for (const o of bottoms) {
    const rel = o.relief.filter(([d]) => d >= d0 && d <= d1);
    if (rel.length < 2) continue;
    const line = rel.map(([d, z], k) => `${k ? "L" : "M"}${X(d).toFixed(1)},${Z(z).toFixed(1)}`).join("");
    svg.append(el("path", { d: `${line}L${X(rel.at(-1)[0])},${T + ph}L${X(rel[0][0])},${T + ph}Z`, class: `fond-pont ${o.fond === "eau" ? "eau" : "sec"}`, ...coupe }),
      el("path", { d: line, class: "fond-pont-trait", ...coupe }));
    // nom du fond : posé plus bas (placeNames), une fois tous les traits connus
    const [a, b] = [Math.max(o.de, d0), Math.min(o.a, d1)], name = bottomName(o), nw = textWidth(name, 12, 400);
    const under = rel.filter(([d]) => d >= a && d <= b), low = (under.length ? under : rel).reduce((m, p) => (p[1] < m[1] ? p : m));
    if (X(b) - X(a) > nw + 12) names.push({ name, nw, a: X(a), b: X(b), lowX: X(low[0]), rel: rel.map(([d, z]) => [X(d), Z(z)]) });
  }
  svg.append(el("path", { d: path, class: "sol", ...coupe }));
  for (const o of show.ponts ? long.ouvrages || [] : []) {  // creux comblés, tunnels (et ponts sans fond) : le tablier (droite d'un bord à l'autre) en tirets
    if (o.type === "pont" && o.relief?.length) continue;  // pont à tablier : le profil lui-même, en trait plein
    const [a, b] = [Math.max(o.de, d0, first), Math.min(o.a, d1, last)];
    if (b > a) svg.append(el("line", { x1: X(a), y1: Z(at(a)) - 4, x2: X(b), y2: Z(at(b)) - 4, class: "ouvrage", ...coupe }));
  }
  // pente : un calcul, affiché en étiquette seulement (la courbe du terrain reste celle du LiDAR) : une valeur sur toute la longueur du profil,
  // ou une par partie si deux profils nets se dessinent (voir cassure), au-dessus de sa partie, avec un petit trait à la limite des parties
  const fit = cassure(long.points);
  has.cassure = Boolean(fit?.cassure);
  for (const p of fit?.parties || []) {
    const [a, b] = [Math.max(p.de, d0), Math.min(p.a, d1)];
    if (b <= a) continue;
    if (!fit.cassure && Math.abs(p.pente) < 0.5) continue;  // sans cassure, pente quasi nulle : rien à dire
    has.pentes = true;
    if (!show.pentes) continue;
    const mid = (a + b) / 2;
    svg.append(el("text", { x: X(mid), y: Z(at(mid)) - 8, class: "etiquette-raide place", "data-prio": 1, "data-couleur": "raide",
      "data-ancre": `${X(mid)},${Z(at(mid))}`, "text-anchor": "middle" }, `${p.pente < 0 ? "−" : ""}${num(Math.abs(p.pente))}\u00a0%`));
  }
  if (show.cassure && fit?.cassure) {
    const x = X(fit.parties[0].a), y = Z(at(fit.parties[0].a));
    svg.append(el("line", { x1: x, y1: y - 9, x2: x, y2: y + 9, class: "cassure" }));
  }
  // pointillé vertical du point 0 (sol sous la caméra, jusqu'à sa hauteur) ; la caméra elle-même n'est pas dessinée (pas à l'échelle)
  has.camera = top !== null;
  if (show.camera && top !== null) svg.append(el("line", { x1: X(0), x2: X(0), y1: Z(ground), y2: Z(top), class: "bord", ...coupe }));
  const baseline = (m) => 30 + m.row * LINE + 10;  // ligne de base de la 1re ligne du nom
  placeNames();
  declutter(svg, { top: T, bottom: T + ph, left: L, right: L + pw }, [], { mode: ETIQ.mode });
  // repères : pointillé de leur nom jusqu'à un point du terrain, puis les noms (liserés), par-dessus les traits
  for (const m of marks) {
    const y2 = Z(m.target) - (m.kind === "pont" ? 4 : 0);
    svg.append(el("line", { x1: X(m.d), x2: X(m.d), y1: baseline(m) + 3 + (m.lines.length - 1) * LINE, y2, class: "repere" }),
      el("circle", { cx: X(m.d), cy: y2, r: 2.5, class: "repere-point" }));
  }
  for (const m of marks) {
    // comme « bord » du profil en travers : la 1re ligne en étiquette, la suite en graduation
    const x = X(m.d) + (m.right ? 4 : -4);
    const label = el("text", { x, y: baseline(m), class: "etiquette-profil place", "text-anchor": m.right ? "start" : "end" });
    m.lines.forEach((t, i) => label.append(el("tspan", { x, ...(i ? { dy: LINE, class: "graduation" } : {}) }, t)));
    svg.append(label);
  }
  const g = long.pente;
  // titre : la pente moyenne, ou les deux pentes et la limite si une cassure nette se dessine (comme les étiquettes)
  const cutTitle = (cut, mean) => {
    const way = (v) => (v >= 0 ? "montée" : "descente");
    if (!show.pentes) return "Profil en long";
    if (!cut?.cassure) return `Profil en long\u00a0: ${way(mean)} de ${num(Math.abs(mean))}\u00a0%`;
    const [p, q] = cut.parties, at0 = Math.round(p.a);
    const slopes = (p.pente >= 0) === (q.pente >= 0) ? `${way(p.pente)} de ${num(Math.abs(p.pente))}\u00a0% puis ${num(Math.abs(q.pente))}\u00a0%`
      : `${way(p.pente)} de ${num(Math.abs(p.pente))}\u00a0% puis ${way(q.pente)} de ${num(Math.abs(q.pente))}\u00a0%`;
    return `Profil en long\u00a0: ${slopes}${show.cassure ? ` (cassure à ${at0 > 0 ? "+" : at0 < 0 ? "−" : ""}${Math.abs(at0)} m)` : ""}`;
  };
  svg.append(el("text", { x: L, y: 18, class: "etiquette-profil" },
    cutTitle(fit, g)),
    el("text", { x: L + pw, y: LH - 4, class: "graduation", "text-anchor": "end" }, "sens de la photo →"),
    el("text", { x: L, y: LH - 4, class: "graduation" },
      `hauteurs ×${LONG_EXAGERATION}, 0 = le sol sous la caméra${long.suivi
        ? ` · le long de ${long.suivi === "axe BD TOPO" ? "l'axe BD TOPO de la route" : `la ${long.suivi}`}` : ""}`));
  return { svg, presence: has };

  // Nom du fond LiDAR sous chaque pont : posé là où sa boîte ne coupe aucun trait. Jamais la courbe du terrain (candidat exclu ; si aucun
  // n'est libre, pas de nom). Autres traits pris en compte : le profil (sol, tablier), la courbe
  // de chaque fond, les ouvrages en tirets, la cassure, les pointillés des repères, les autres noms et les pentes. Les graduations (grille,
  // lignes 0 horizontale et verticale du travers, caméra) peuvent être coupées (liseré du texte). Recherche : abscisses balayées entre les culées en partant du point le plus bas, puis, pour chacune,
  // hauteurs par paliers de 6 px au-dessus de la courbe (sous elle en dernier recours) ; coût = traits coupés (pondérés) puis éloignement.
  function placeNames() {
    if (!names.length) return;
    const terrain = [], hard = [], boxes = [];  // terrain : courbes LiDAR, jamais coupées ; segments [x1, y1, x2, y2] ; rectangles [x0, y0, x1, y1]
    const poly = (pts) => pts.slice(1).forEach(([x, y], k) => hard.push([pts[k][0], pts[k][1], x, y]));
    poly(long.points.map(([d, z]) => [X(d), Z(z)]));
    for (const n of names) n.rel.slice(1).forEach(([x, y], k) => terrain.push([n.rel[k][0], n.rel[k][1], x, y]));
    for (const m of marks) hard.push([X(m.d), baseline(m) + 3 + (m.lines.length - 1) * LINE, X(m.d), Z(m.target) - (m.kind === "pont" ? 4 : 0)]);
    for (const o of show.ponts ? long.ouvrages || [] : []) {
      if (o.type === "pont" && o.relief?.length) continue;
      const [a, b] = [Math.max(o.de, d0, first), Math.min(o.a, d1, last)];
      if (b > a) hard.push([X(a), Z(at(a)) - 4, X(b), Z(at(b)) - 4]);
    }
    for (const p of fit?.parties || []) {  // pentes (étiquettes centrées au-dessus de leur partie) et cassure
      const [a, b] = [Math.max(p.de, d0), Math.min(p.a, d1)];
      if (b <= a || (!fit.cassure && Math.abs(p.pente) < 0.5) || !show.pentes) continue;
      const [mx, my] = [X((a + b) / 2), Z(at((a + b) / 2)) - 8], w = textWidth(`${num(Math.abs(p.pente))}\u00a0%`, 12, 600) / 2 + 8;
      boxes.push([mx - w - 4, my - 16, mx + w + 4, my + 4]);
    }
    if (show.cassure && fit?.cassure) hard.push([X(fit.parties[0].a), Z(at(fit.parties[0].a)) - 9, X(fit.parties[0].a), Z(at(fit.parties[0].a)) + 9]);
    const H = 16, STEP = 6;  // hauteur de la boîte (texte 12 px, marge comprise), pas des abscisses et des hauteurs
    for (const n of names) {
      const lo = Math.max(n.a, L) + n.nw / 2 + 4, hi = Math.min(n.b, L + pw) - n.nw / 2 - 4;
      const start = Math.min(Math.max(n.lowX, lo), hi);
      let best = null;
      for (let k = 0; start - k * STEP >= lo || start + k * STEP <= hi; k++) {
        for (const cx of k ? [start - k * STEP, start + k * STEP] : [start]) {
          if (cx < lo || cx > hi) continue;
          const x0 = cx - n.nw / 2 - 2, x1 = cx + n.nw / 2 + 2;
          const ys = [x0, x1, ...n.rel.map(([x]) => x).filter((x) => x > x0 && x < x1)].map((x) => yAt(n.rel, x));
          const [high, deep] = [Math.min(...ys), Math.max(...ys)];  // courbe : point le plus haut et le plus bas sous la boîte
          for (let lift = -3 * STEP; lift <= 15 * STEP; lift += STEP) {
            const y1 = lift < 0 ? deep + 3 + H + (-lift - STEP) : high - 3 - lift;  // lift < 0 : sous la courbe
            const box = [x0, y1 - H, x1, y1];
            if (box[1] < T + 2 || box[3] > T + ph - 2) continue;
            if (terrain.some((s) => segmentCutsRect(...s, box))) continue;  // contrainte absolue : jamais la courbe du terrain
            const cost = 1e6 * hard.filter((s) => segmentCutsRect(...s, box)).length
              + 1e7 * boxes.filter((r) => box[0] < r[2] && r[0] < box[2] && box[1] < r[3] && r[1] < box[3]).length
              + 0.2 * Math.abs(cx - n.lowX) + 0.5 * Math.abs(lift) + (lift < 0 ? 50 : 0);
            if (!best || cost < best.cost) best = { cost, box, cx };
          }
        }
      }
      if (!best) continue;  // aucune place sans couper la courbe du terrain (ou hors cadre) : pas de nom
      boxes.push(best.box);
      svg.append(el("text", { x: best.cx, y: best.box[3] - 4, class: "graduation fond-pont-nom", "text-anchor": "middle" }, n.name));
    }
  }
}

/** Ordonnée interpolée sur pts [[x, y]…] triée par x ; en dehors, bout le plus proche. */
function yAt(pts, x) {
  const k = pts.findIndex(([px]) => px >= x);
  if (k === 0) return pts[0][1];
  if (k < 0) return pts[pts.length - 1][1];
  return pts[k - 1][1] + (pts[k][1] - pts[k - 1][1]) * (x - pts[k - 1][0]) / ((pts[k][0] - pts[k - 1][0]) || 1);
}

export { DECK_SOURCES, cassure, drawLong, longLegend, segmentCutsRect, yAt };
