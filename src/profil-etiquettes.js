// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Utilitaires SVG, mesure de texte et placement automatique des étiquettes (declutter)
// pour les graphiques de profil en travers et en long (src/profil.js, src/profil-long.js).

import { lruGet, lruSet } from "./lru.js";

const NS = "http://www.w3.org/2000/svg";
const LINE = 14;  // px entre deux lignes d'une étiquette

/** Placement des étiquettes du graphique en travers et du profil en long (declutter), réglable. Mode par défaut « enveloppe »
 * (choix de l'auteur, 27/11/2026). Règles : étiquette horizontale sur une rangée régulière ; boîte entière à `marge` px au moins de toute
 * courbe de données, mesurée sur toute sa largeur ; jamais sur une autre étiquette ; connecteur fin, droit ou coudé, sans croiser une autre
 * étiquette ; dans le cadre. Les étiquettes qui touchent la chaussée
 * (plateforme et son dévers, axe, caméra, « travers à ±5 m » : attribut data-chaussee) gardent toujours leur placement « actuel ».
 *   mode        « actuel » : placement d'origine, inchangé (défaut, tant que l'auteur n'a pas choisi) ;
 *               « degagement » (P1) : même logique, mais boîte de l'étiquette tenue à `marge` px de toute courbe de
 *                  données (terrain, autres travers, végétation, herbe, eau), sur toute sa largeur, connecteurs plus longs ;
 *               « rangee » (P2) : étiquettes rangées dans une bande réservée en haut du cadre (hauteurs un peu réduites),
 *                  au-dessus de la plus haute courbe (la végétation y est coupée), sur `rangees` rangées régulières,
 *                  connecteurs verticaux ou coudés ;
 *               « enveloppe » (P3) : rangées régulières (pas de `pas` px) sur tout le cadre, sans bande réservée : chaque
 *                  étiquette prend la rangée la plus basse qui la laisse à `marge` px des courbes, au-dessus de ce qu'elle nomme.
 *   marge       px minimum entre la boîte d'une étiquette (liseré compris) et une courbe de données ;
 *   margeCout   coût par échantillon de courbe (un tous les 4 px) à moins de `marge` : plus haut, marge plus stricte ;
 *   connecteurMin  longueur minimale (px) d'un connecteur droit, mode « degagement » ;
 *   pas         px entre deux rangées (modes « rangee » et « enveloppe ») ;
 *   rangees     nombre de rangées de la bande réservée (mode « rangee ») ;
 *   rangeCout   coût par rangée montée, qui rapproche les étiquettes des courbes ;
 *   dessousCout coût d'une étiquette placée sous ce qu'elle nomme (repli du mode « enveloppe » quand plus aucune rangée
 *               au-dessus ne respecte la marge, par exemple canopée jusqu'en haut) ;
 *   ecart       px minimum entre deux étiquettes côte à côte (même rangée) : deux étiquettes bout à bout se liraient comme une seule ;
 *   decalage    coût par px de décalage horizontal d'une étiquette par rapport à ce qu'elle nomme (connecteur coudé). */
const ETIQ = { mode: "enveloppe", marge: 14, margeCout: 12, connecteurMin: 18, pas: 18, rangees: 2, rangeCout: 6, decalage: 0.35, dessousCout: 40, ecart: 10 };
/** Hauteur (px) de la bande des rangées réservée en haut du cadre, mode « rangee » : 0 dans les autres. */
const bandReserve = () => (ETIQ.mode === "rangee" ? ETIQ.marge + 3 + (ETIQ.rangees - 1) * ETIQ.pas + 13 + 4 : 0);
// Éléments du graphique que les « Options avancées » de la fenêtre peuvent masquer (toutes les clés vraies par défaut) : un élément
// masqué n'est pas créé (ni dans le SVG, ni dans l'image PNG ou le PDF, ni dans la place réservée aux étiquettes par declutter)
const SHOW = { chute: true, talus: true, devers: true, largeurs: true, plateforme: true, pentes: true, cassure: true, eau: true,
  herbe: true, vegetation: true, canopee: true, ponts: true, fond: true, peintures: true, separateur: true, bords: true, camera: true, carrefours: true, accotements: true };
// Distances (m, positives, croissantes) des coupes voisines lues dans le profil (profile.profils) : [5], [10] ou [5, 10]
const neighbours = (profile) => [...new Set(profile.profils.map((p) => Math.abs(p.le_long)).filter((a) => a > 0))].sort((a, b) => a - b);
const num = (v, digits = 1) => v.toFixed(digits).replace(".", ",").replace(/^-/, "−");

function el(name, attrs, text) {
  const node = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

// Largeur réelle d'un texte (canvas hors écran, police des étiquettes lue une fois dans la page), en cache par texte et
// taille ; repli sur l'estimation (ratio × taille par caractère) si le canvas ou la police sont indisponibles
const widths = new Map(), WIDTHS_MAX = 1000;
let measuring;  // contexte 2D, ou null s'il est indisponible
let family;
function textWidth(text, size, weight = 400, ratio = 0.56) {
  const key = `${weight}|${size}|${text}`;
  const cached = lruGet(widths, key);
  if (cached !== undefined) return cached;
  let w = text.length * size * ratio;
  try {
    if (measuring === undefined) {
      measuring = document.createElement("canvas").getContext("2d");
      // police des textes du graphique : calculée sur un texte SVG temporaire de la page
      const probe = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      probe.setAttribute("class", "profil-svg");
      probe.append(document.createElementNS("http://www.w3.org/2000/svg", "text"));
      probe.style.cssText = "position:absolute;visibility:hidden;width:0;height:0";
      document.body.append(probe);
      family = getComputedStyle(probe.firstChild).fontFamily;
      probe.remove();
    }
    if (measuring && family) {
      measuring.font = `${weight} ${size}px ${family}`;
      const m = measuring.measureText(text).width;
      if (Number.isFinite(m) && m > 0) w = m;
    }
  } catch { measuring = null; }
  return lruSet(widths, key, w, WIDTHS_MAX);
}

/** Placement des étiquettes du graphique (classe « place ») : chacune a une ancre (data-ancre = « x,y », le point qu'elle
 * désigne ; sinon son propre point de départ), une priorité (data-prio, 5 par défaut : chute 1, dévers 2, plateforme 3) et
 * une couleur de connecteur (data-couleur). Par priorité, glouton : positions candidates (sa place d'origine et ses
 * décalages verticaux, puis autour de l'ancre, de plus en plus loin, au-dessus, sur les côtés, dessous), dans le cadre
 * { top, bottom, left, right } ; la moins coûteuse l'emporte (chevauchement des étiquettes déjà posées et des obstacles
 * fixes, tracés croisés — échantillons des polylignes du terrain, des travers, de la plateforme, des bords, de la flèche…
 * —, distance à l'ancre). Déplacée loin de sa place d'origine, l'étiquette est reliée à son ancre par un connecteur (trait
 * fin et petit point). data-suite = data-cle d'une étiquette posée avant : elle la suit (plateforme, puis son dévers).
 * Largeurs mesurées sur un canvas hors écran (textWidth) : le SVG n'est pas encore dans la page.
 * Rend { textes, lignes } : étiquettes qui se recouvrent encore, et traits croisés. */
// obstacles : [gauche, haut, droite, bas] à éviter aussi (tablier d'un pont…)
const OBSTACLES = "path.sol, path.autre-travers, path.travers-mesure, path.chaussee, path.eau-surface, path.herbe, path.vegetation,"
  + " line.bord, line.accotement, line.ecart-accotement, line.chute, line.repere-chute, line.devers, line.separateur, line.raide, line.cassure, line.ouvrage";
const NO_BOXES = [];
const SAMPLE_STEP = 4, LINE_COST = 10, TEXT_COST = 5000, FAR = 28;
// courbes de données seules (marge des modes autres que « actuel ») : terrain LiDAR, autres travers, végétation, herbe, eau
const CURVES = "path.sol, path.autre-travers, path.travers-mesure, path.eau-surface, path.eau-nuage, path.herbe, path.vegetation";
// Grille de points (cellules de GRID px) : décompte des points dans une boîte (bornes comprises) ou existence d'un point à moins
// de r d'un autre, sans parcourir tous les points. Même résultat qu'un parcours complet (le test exact est refait sur chaque
// point des cellules touchées) ; ajout possible à tout moment.
const GRID = 16;
function pointGrid() {
  const cells = new Map(), odd = [];  // odd : points non finis, hors grille
  const cell = (v) => { const c = Math.floor(v / GRID); return c < -30000 ? -30000 : c > 30000 ? 30000 : c; };
  const scan = (a, b0, b1, b2, b3) => {
    let n = 0;
    for (let i = 0; i < a.length; i += 2) { const x = a[i], y = a[i + 1]; if (x >= b0 && x <= b2 && y >= b1 && y <= b3) n++; }
    return n;
  };
  return {
    add(x, y) {
      if (!Number.isFinite(x) || !Number.isFinite(y)) { odd.push(x, y); return; }
      const k = (cell(x) + 32768) * 65536 + cell(y) + 32768, a = cells.get(k);
      if (a) a.push(x, y); else cells.set(k, [x, y]);
    },
    // nombre de points p avec b0 <= x <= b2 et b1 <= y <= b3
    count(b0, b1, b2, b3) {
      const x0 = cell(b0), x1 = cell(b2), y0 = cell(b1), y1 = cell(b3);
      let n = scan(odd, b0, b1, b2, b3);
      if ((x1 - x0 + 1) * (y1 - y0 + 1) > cells.size) { for (const a of cells.values()) n += scan(a, b0, b1, b2, b3); return n; }
      for (let cx = x0; cx <= x1; cx++) for (let cy = y0; cy <= y1; cy++) {
        const a = cells.get((cx + 32768) * 65536 + cy + 32768);
        if (a) n += scan(a, b0, b1, b2, b3);
      }
      return n;
    },
    // y a-t-il un point à moins de 2,5 de (px, py) ?
    near(px, py) {
      const x1 = cell(px + 2.6), y1 = cell(py + 2.6);
      for (let cx = cell(px - 2.6); cx <= x1; cx++) for (let cy = cell(py - 2.6); cy <= y1; cy++) {
        const a = cells.get((cx + 32768) * 65536 + cy + 32768);
        if (a) for (let i = 0; i < a.length; i += 2) if (Math.hypot(a[i] - px, a[i + 1] - py) < 2.5) return true;
      }
      return false;
    },
  };
}
// opts : { mode, ceiling } ; mode : placement des étiquettes (ETIQ.mode ; « actuel » par défaut), ceiling : y du plafond des
// courbes (bas de la bande des rangées, mode « rangee »)
function declutter(svg, { top, bottom, left, right }, obstacles = [], { mode = "actuel", ceiling = top } = {}) {
  const samples = pointGrid(), curves = pointGrid();  // points le long des tracés ; le long des courbes de données seules
  // échantillons (un tous les SAMPLE_STEP px) de la ligne brisée pts, ajoutés aux tracés (et aux courbes si withCurves)
  const along = (pts, withCurves = false) => {
    for (let k = 0; k < pts.length; k++) {
      const [x0, y0] = pts[k], [x1, y1] = pts[k + 1] || pts[k], n = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / SAMPLE_STEP));
      for (let i = 0; i < n; i++) {
        const x = x0 + (x1 - x0) * i / n, y = y0 + (y1 - y0) * i / n;
        samples.add(x, y);
        if (withCurves) curves.add(x, y);
      }
    }
  };
  for (const e of svg.querySelectorAll(mode === "actuel" ? OBSTACLES : `${OBSTACLES}, path.eau-nuage`)) {
    const data = e.matches(CURVES);
    if (e.tagName === "line") along([[+e.getAttribute("x1"), +e.getAttribute("y1")], [+e.getAttribute("x2"), +e.getAttribute("y2")]], data);
    else along([...(e.getAttribute("d") || "").matchAll(/[ML](-?[\d.]+(?:e-?\d+)?),(-?[\d.]+(?:e-?\d+)?)/g)].map((m) => [+m[1], +m[2]]), data);
  }
  for (const c of svg.querySelectorAll("circle.origine")) samples.add(+c.getAttribute("cx"), +c.getAttribute("cy"));
  const read = (t) => {  // étiquette sur plusieurs lignes (tspan) : la plus longue, et LINE px par ligne de plus
    const lines = t.querySelectorAll("tspan").length ? [...t.querySelectorAll("tspan")].map((s) => s.textContent) : [t.textContent];
    const grad = t.classList.contains("graduation"), size = grad ? 12 : 13;
    return { lines, size, w: Math.max(...lines.map((s) => textWidth(s, size, grad ? 400 : 500))) };
  };
  // boîte de l'étiquette (x, y : début de la 1re ligne de base, selon l'ancrage) ; liseré compris
  const box = (m, x, y, anchor) => {
    const l = anchor === "end" ? x - m.w : anchor === "middle" ? x - m.w / 2 : x;
    return [l - 2, y - m.size, l + m.w + 2, y + 3 + (m.lines.length - 1) * LINE];
  };
  const inside = (b, x, y) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3];
  const crossed = (b) => samples.count(b[0], b[1], b[2], b[3]);
  const near = (b, ax, ay) => Math.hypot(Math.max(b[0] - ax, 0, ax - b[2]), Math.max(b[1] - ay, 0, ay - b[3]));
  const placed = [...obstacles];
  // nombre d'étiquettes posées qui recouvrent la boîte b élargie de gap de chaque côté
  const clashes = (b, gap) => {
    const l = b[0] - gap, r = b[2] + gap, u = b[1], d = b[3];
    let n = 0;
    for (let i = 0; i < placed.length; i++) { const p = placed[i]; if (p[0] < r && l < p[2] && p[1] < d && u < p[3]) n++; }
    return n;
  };
  // échantillons d'une ligne brisée (mêmes points que along), dans tx / ty (nombre : tn) et leur boîte englobante
  let tx = new Float64Array(256), ty = new Float64Array(256), tn = 0, tx0 = 0, tx1 = 0, ty0 = 0, ty1 = 0;
  const push = (x, y) => {
    if (tn === tx.length) { const nx = new Float64Array(tn * 2), ny = new Float64Array(tn * 2); nx.set(tx); ny.set(ty); tx = nx; ty = ny; }
    tx[tn] = x; ty[tn] = y; tn++;
    if (x < tx0) tx0 = x; if (x > tx1) tx1 = x; if (y < ty0) ty0 = y; if (y > ty1) ty1 = y;
  };
  const trace = (poly) => {
    tn = 0; tx0 = ty0 = Infinity; tx1 = ty1 = -Infinity;
    for (let k = 1; k < poly.length; k++) {  // un segment, puis son point d'arrivée (along d'une ligne à deux points)
      const [x0, y0] = poly[k - 1], [x1, y1] = poly[k], n = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / SAMPLE_STEP));
      for (let i = 0; i < n; i++) push(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n);
      push(x1, y1);
    }
  };
  const result = { textes: 0, lignes: 0 };
  const texts = [...svg.querySelectorAll("text.place:not([data-suite])")].map((t, k) => [t, k]);
  texts.sort(([a, i], [b, j]) => (Number(a.dataset.prio ?? 5) - Number(b.dataset.prio ?? 5)) || i - j);
  // abscisses des ancres des étiquettes en rangées (modes « rangee » et « enveloppe ») : une étiquette posée au-dessus d'une
  // autre ancre lui barrerait la montée de son connecteur (coût ETIQ_ANCRE par ancre recouverte)
  const rowed = (t) => mode !== "actuel" && mode !== "degagement" && !t.hasAttribute("data-chaussee");
  const anchors = texts.filter(([t]) => rowed(t)).map(([t]) => [t, t.dataset.ancre ? +t.dataset.ancre.split(",")[0] : +t.getAttribute("x"),
    t.classList.contains("canopee") ? ceiling : t.dataset.ancre ? +t.dataset.ancre.split(",")[1] : +t.getAttribute("y") - 4]);
  for (const [t] of texts) {
    const m = read(t), x0 = Number(t.getAttribute("x")), y0 = Number(t.getAttribute("y")), anchor0 = t.getAttribute("text-anchor") || "start";
    const [ax, ay] = t.dataset.ancre ? t.dataset.ancre.split(",").map(Number) : [x0, y0 - 4];
    const home = box(m, x0, y0, anchor0), up = t.hasAttribute("data-haut");
    // suites (data-suite = data-cle de celle-ci) : posées avec elle, au même décalage, et comptées dans le coût
    const tail = t.dataset.cle ? [...svg.querySelectorAll("text.place[data-suite]")].filter((f) => f.dataset.suite === t.dataset.cle)
      .map((f) => ({ t: f, m: read(f), x: Number(f.getAttribute("x")), y: Number(f.getAttribute("y")), anchor: f.getAttribute("text-anchor") || "start" })) : [];
    const candidates = [];  // { x, y, anchor, extra, b, tail }
    const lab = t.hasAttribute("data-chaussee") ? "actuel" : mode;  // la chaussée garde son placement
    const rows = lab === "rangee" || lab === "enveloppe", canopy = t.classList.contains("canopee");
    const ay2 = rows && canopy ? ceiling : ay;  // la canopée nomme la ligne coupée en haut : sa rangée est contre le plafond
    const add = (x, y, anchor, extra) => {
      let b = box(m, x, y, anchor);
      const shift = Math.max(0, left - b[0]) - Math.max(0, b[2] - right);  // rabattue dans le cadre
      if (b[2] - b[0] > right - left) return;
      [x, b] = [x + shift, [b[0] + shift, b[1], b[2] + shift, b[3]]];
      if (b[1] + 1 < top || b[3] > bottom) return;
      if (up && b[1] > ay + 8) return;  // au-dessus de ce qu'elle nomme seulement : ne le masque pas
      // rangées : au-dessus de ce qu'elle nomme, jamais dessus ; « enveloppe », repli sous lui (dans la terre) si plus aucune rangée libre
      if (rows && !canopy && b[3] > ay2 - 6 && !(lab === "enveloppe" && b[1] > ay2 + 6)) return;
      const rest = tail.length ? tail.map((f) => box(f.m, f.x + x - x0, f.y + y - y0, f.anchor)) : NO_BOXES;
      if (rest.some((r) => r[1] + 1 < top || r[3] > bottom || r[0] < left || r[2] > right)) return;
      candidates.push({ x, y, anchor, extra, b, rest });
    };
    if (rows) {
      // rangées régulières : « rangee », dans la bande réservée (la plus basse contre le plafond) ; « enveloppe », sur tout le cadre
      const base = lab === "rangee" ? ceiling - ETIQ.marge - 3 : top + 16;
      const count = lab === "rangee" ? ETIQ.rangees : Math.floor((bottom - top - 16) / ETIQ.pas) + 1;
      const maxRight = Math.max(0, right - m.w / 2 - ax), maxLeft = Math.max(0, ax - left - m.w / 2);
      const maxDx = Math.max(maxRight, maxLeft);
      for (let r = 0; r < count; r++) {
        const y = lab === "rangee" ? base - r * ETIQ.pas : base + (count - 1 - r) * ETIQ.pas;  // r croît en montant
        add(ax, y, "middle", r);
        for (let dx = 6; dx < maxDx; dx += 6) {
          if (dx < maxRight) add(ax + dx, y, "middle", r);
          if (dx < maxLeft) add(ax - dx, y, "middle", r);
        }
        if (maxRight > 0) add(ax + maxRight, y, "middle", r);
        if (maxLeft > 0) add(ax - maxLeft, y, "middle", r);
      }
    } else {
      for (const d of [0, 16, -16, 32, -32, 48, -48, 64, -64]) add(x0, y0 + d, anchor0, Math.abs(d) / 16);
      // autour de l'ancre : haut, côtés, bas, de plus en plus loin
      const dirs = [[0, -1], [1, -1], [-1, -1], [1, 0], [-1, 0], [0, 1], [1, 1], [-1, 1]];
      const own = [ax, ay];
      for (const d of [0, 10, 22, 36, 54, 76, 104, 140]) {
        for (const [ux, uy] of dirs) {
          const px = own[0] + ux * d * (ux && uy ? 0.75 : 1), py = own[1] + uy * d * (ux && uy ? 0.75 : 1);
          const a = ux > 0 ? "start" : ux < 0 ? "end" : "middle", gap = d ? 4 : 6;
          const y = uy < 0 ? py - gap - 4 - (m.lines.length - 1) * LINE : uy > 0 ? py + gap + m.size : py + 4 - (m.lines.length - 1) * LINE / 2;
          add(px + ux * gap, y, a, 2 + d / 20);
        }
      }
    }
    const free = Math.max(FAR, near(home, ax, ay) + 4);  // sa place d'origine n'est jamais pénalisée par la distance
    // connecteur d'une boîte à l'ancre (modes autres que « actuel ») : droit (« degagement »), vertical puis coudé (rangées)
    const leader = (b) => {
      if (lab === "degagement") return [[Math.min(Math.max(ax, b[0] + 3), b[2] - 3), Math.min(Math.max(ay, b[1] + 3), b[3] - 3)], [ax, ay]];
      const edge = b[1] > ay2 ? b[1] : b[3];  // bord de la boîte tourné vers l'ancre (dessous : le haut)
      if (ax >= b[0] + 3 && ax <= b[2] - 3) return [[ax, edge], [ax, ay2]];
      const ex = ax < b[0] ? b[0] : b[2], ey = (b[1] + b[3]) / 2;  // coude : montée verticale, puis horizontale jusqu'au côté de la boîte
      return [[ex, ey], [ax, ey], [ax, ay2]];
    };
    const marge = canopy ? 0 : ETIQ.marge;  // la canopée nomme la ligne coupée en haut : elle la longe
    let best = null;
    const gap = lab === "actuel" ? 0 : ETIQ.ecart;  // écart horizontal minimal entre étiquettes (hors « actuel »)
    const near_ = new Int32Array(placed.length);  // boîtes posées touchées par un connecteur (cut)
    for (const c of candidates) {
      let clash = clashes(c.b, gap), lines = crossed(c.b);
      for (let i = 0; i < c.rest.length; i++) { clash += clashes(c.rest[i], gap); lines += crossed(c.rest[i]); }
      c.cost = clash * TEXT_COST + lines * LINE_COST + Math.max(0, near(c.b, ax, ay) - free) * 0.8 + c.extra;
      if (lab !== "actuel") {
        c.close = curves.count(c.b[0] - marge, c.b[1] - marge, c.b[2] + marge, c.b[3] + marge);
        c.poly = leader(c.b);
        trace(c.poly);
        // connecteur sur une autre étiquette : un seul échantillon suffit (le coût ne tient qu'à « il y en a un »)
        let cut = false, touched = 0;
        for (let i = 0; i < placed.length; i++) {
          const b = placed[i];
          if (b[0] <= tx1 && b[2] >= tx0 && b[1] <= ty1 && b[3] >= ty0) near_[touched++] = i;
        }
        for (let k = 0; k < tn && touched && !cut; k++) {
          const x = tx[k], y = ty[k];
          for (let i = 0; i < touched; i++) if (inside(placed[near_[i]], x, y)) { cut = !inside(c.b, x, y); if (cut) break; }
        }
        let cross = 0;
        if (!rows) for (let k = 0; k < tn; k++) if (Math.hypot(tx[k] - ax, ty[k] - ay2) > 8 && curves.near(tx[k], ty[k])) cross++;
        const length = tn * SAMPLE_STEP;
        let covered = 0;
        if (rows) for (const [o, u, v] of anchors) if (o !== t && u > c.b[0] - 2 && u < c.b[2] + 2 && v > c.b[3]) covered++;
        c.cost += c.close * ETIQ.margeCout + (cut ? TEXT_COST : 0) + cross * 3 + covered * 300;
        if (lab === "degagement") c.cost += Math.max(0, ETIQ.connecteurMin - near(c.b, ax, ay)) * 3;
        else c.cost += (c.b[1] > ay2 ? ETIQ.dessousCout : 0) + c.extra * ETIQ.rangeCout + Math.abs((c.b[0] + c.b[2]) / 2 - ax) * ETIQ.decalage + length * 0.2;
      }
      c.clash = clash; c.lines = lines;
      if (!best || c.cost < best.cost) best = c;
    }
    if (!best) {  // aucune position dans le cadre : sa place, rabattue à l'horizontale seulement
      const b = box(m, x0, y0, anchor0);
      best = { x: x0, y: y0, anchor: anchor0, b, rest: tail.map((f) => box(f.m, f.x, f.y, f.anchor)), clash: clashes(b, 0), lines: crossed(b) };
    }
    t.setAttribute("x", best.x);
    t.setAttribute("y", best.y);
    t.setAttribute("text-anchor", best.anchor);
    for (const s of t.querySelectorAll("tspan")) s.setAttribute("x", best.x);
    result.textes += best.clash; result.lignes += best.lines > 0 ? 1 : 0;
    tail.forEach((f) => {
      f.t.setAttribute("x", f.x + best.x - x0);
      f.t.setAttribute("y", f.y + best.y - y0);
    });
    placed.push(best.b, ...best.rest);
    // loin de sa place : connecteur de la boîte à l'ancre, petit point à l'ancre ; ses échantillons gênent les suivantes
    const moved = Math.hypot((best.b[0] + best.b[2] - home[0] - home[2]) / 2, (best.b[1] + best.b[3] - home[1] - home[3]) / 2);
    const reach = near(best.b, ax, ay);
    if (lab !== "actuel" && best.poly && !t.hasAttribute("data-sans-connecteur") && reach > 10) {
      const colour = t.dataset.couleur ? { "data-couleur": t.dataset.couleur } : {};
      const segments = best.poly.slice(1).map((p, k) => el("line", { x1: best.poly[k][0], y1: best.poly[k][1], x2: p[0], y2: p[1], class: "connecteur", ...colour }));
      t.before(...segments, el("circle", { cx: ax, cy: ay2, r: 2.5, class: "connecteur-point", ...colour }));
      along(best.poly);
    } else if (lab === "actuel" && moved > 14 && reach > 10) {
      const [ex, ey] = [Math.min(Math.max(ax, best.b[0] + 3), best.b[2] - 3), Math.min(Math.max(ay, best.b[1] + 3), best.b[3] - 3)];
      const colour = t.dataset.couleur ? { "data-couleur": t.dataset.couleur } : {};
      t.before(el("line", { x1: ex, y1: ey, x2: ax, y2: ay, class: "connecteur", ...colour }),
        el("circle", { cx: ax, cy: ay, r: 2.5, class: "connecteur-point", ...colour }));
      along([[ex, ey], [ax, ay]]);
    }
  }
  return result;
}

export { CURVES, ETIQ, LINE, NS, SHOW, bandReserve, declutter, el, neighbours, num, textWidth };
