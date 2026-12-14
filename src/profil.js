// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Profil en travers des bords de route (bouton « Graphiques », à côté de « Profils ») : la coupe du
// terrain telle que le calcul de App._compute_edges l'a lue (py/web_app.py), en SVG. Plateforme entre
// les deux bords trouvés, chute et dévers à l'endroit où ils ont été mesurés. Les hauteurs sont
// à l'échelle des distances (pas d'exagération des hauteurs).

import { CURVES, ETIQ, SHOW, bandReserve, declutter, el, neighbours, num, textWidth } from "./profil-etiquettes.js";
import { pdf, png } from "./profil-export.js";
import { DECK_SOURCES, cassure, drawLong, longLegend, segmentCutsRect } from "./profil-long.js";

const Profil = (() => {
  const W = 760, H0 = 380, LEFT = 52, RIGHT = 16, TOP0 = 56, BOTTOM = 44;  // H0, TOP0 : sans la bande des accotements (SHOULDER_BAND) ; hauteur du graphique toujours H0 + SHOULDER_BAND (frame)
  const SHOULDER_BAND = 40;  // px ajoutés au-dessus des noms des bords quand un accotement n'a pas de place sous eux : son nom, sa largeur et sa flèche
  const GROUND_BELOW = 1, GROUND_MIN = 0.3;  // m de sol dessinés sous le point le plus bas du terrain (voir draw)
  // Ouvrage dessiné sous et sur un tablier relevé par le RTK (profile.tablier) : valeurs de dessin, non mesurées
  const DECK_THICKNESS = 0.8;  // m : épaisseur du bloc sous la chaussée
  const DECK_OVERHANG = 0.3;  // m : débord du bloc de chaque côté des bords (corniches)
  const GUARDRAIL_HEIGHT = 1.0;  // m : hauteur des garde-corps au-dessus de la chaussée
  const ROAD_ROOM = 58;  // px sous la chaussée : ses deux étiquettes (largeur, dévers) et une marge au-dessus du bas du cadre
  const ACCOTEMENT_DEFAUT = 3.0, ACCOTEMENT_MIN = 0.10;  // m : largeur de l'accotement par défaut et minimale (App.SHOULDER_DEFAULT, SHOULDER_MIN)
  /** Abscisse (m) du trait d'accotement d'un côté : bord ± largeur lue du calcul (ou par défaut). */
  const shoulderX = (profile, main, side) =>
    main.bords[side].x + (side === "gauche" ? -1 : 1) * (profile.accotements?.[side]?.largeur ?? ACCOTEMENT_DEFAUT);
  /** Distance au bord : au décimètre sous 10 m, au mètre au-delà (ou whole), comme le texte du calcul (web_chutes._distance). */
  const dist = (v, whole = false) => {
    const digits = whole || v >= 9.95 ? 0 : 1;
    return num(Math.floor(v * 10 ** digits + 0.5) / 10 ** digits, digits);
  };

  /** Travers (un par position le long de la route) : points [x, z] de gauche à droite, x < 0 à gauche. */
  function crossings(profile, limits = null) {
    const out = new Map();
    for (const p of profile.profils) {
      const t = out.get(p.le_long) || { along: p.le_long, points: [], bords: {} };
      const sign = p.cote === "gauche" ? -1 : 1;
      t.points.push(...p.points.map(([o, z]) => [sign * o, z]));
      t.bords[p.cote] = { x: sign * p.bord, relief: p.relief, voisins: p.voisins, manuel: Boolean(p.manuel),
        arret: p.arret === null ? null : sign * p.arret };
      if (p.separateur) {  // chaussées séparées : trouvé dans le relief ou d'après la BD TOPO
        t.separateur = p.separateur.map((o) => sign * o).sort((a, b) => a - b);
        t.separateurRelief = p.separateur_relief;
      }
      out.set(p.le_long, t);
    }
    // Dessin : la distance de la réglette (profile.zone) de part et d'autre du milieu de la chaussée (entre ses deux bords),
    // et au moins 1 m au-delà de chaque bord ; le terrain lu plus loin pour chercher le bord n'est pas dessiné
    // (83b5556f-0cb3-44d8-a41e-843ad0cddef1, réglette à 10 m : graphique à 21 m). La chute est lue, elle, jusqu'à zone m
    // au-delà du bord (App._edge_falls) : sur une route large, elle peut tomber hors du dessin
    // limits : bornes en distance imposées (cadre d'un dessin précédent), qui remplacent cette étendue : changer les bords
    // déplace le milieu de la chaussée, donc l'étendue, et le graphique glisserait à chaque case cochée
    for (const t of out.values()) {
      if (limits) {
        t.points = t.points.filter(([x]) => x >= limits[0] - 1e-6 && x <= limits[1] + 1e-6).sort((a, b) => a[0] - b[0]);
        continue;
      }
      const [left, right] = [t.bords.gauche?.x ?? 0, t.bords.droit?.x ?? 0], mid = (left + right) / 2;
      const reach = Math.max(profile.zone, (right - left) / 2 + 1);
      t.points = t.points.filter(([x]) => Math.abs(x - mid) <= reach + 1e-6).sort((a, b) => a[0] - b[0]);
    }
    return out;
  }

  /** Valeur d'un dévers (%, positif vers la droite), arrondie au point : l'écart entre travers n'autorise pas mieux. */
  const slopeValue = (s) => (Math.abs(s) < 0.5 ? "moins de 1\u00a0%" : `${num(Math.abs(s), 0)}\u00a0%`);
  const slopeWay = (s) => (Math.abs(s) < 0.5 ? "" : s > 0 ? " vers la droite" : " vers la gauche");
  /** Dévers de la plateforme (App : platform_slope), pour la légende. */
  function platformText(p) {
    const sides = () => `à gauche ${slopeValue(p.gauche)}${slopeWay(p.gauche)}, à droite ${slopeValue(p.droite)}${slopeWay(p.droite)}`;
    if (p.type === "sens") return `dévers ${slopeValue(p.pente)}${slopeWay(p.pente)}`;
    if (p.type === "toit") return `en toit, pente moyenne ${slopeValue(p.pente)} (${sides()})`;
    if (p.type === "demi") return `dévers ${sides()}`;
    return "dévers non déterminé (travers trop différents d'un endroit à l'autre)";
  }
  /** Même dévers, en bref sur le graphique ; rien s'il n'est pas déterminé. */
  function platformLabel(p) {
    const arrow = (s) => (Math.abs(s) < 0.5 ? "" : s > 0 ? " →" : " ←");
    if (p?.type === "sens") return `dévers ${slopeValue(p.pente)}${arrow(p.pente)}`;
    if (p?.type === "toit") return `toit ${slopeValue(p.pente)}`;
    if (p?.type === "demi") return `dévers${arrow(p.gauche)} ${slopeValue(p.gauche)} | ${slopeValue(p.droite)}${arrow(p.droite)}`;
    return "";
  }

  /** Altitude du travers en x (interpolée). */
  function zAt(points, x) {
    for (let k = 1; k < points.length; k++) {
      const [x0, z0] = points[k - 1], [x1, z1] = points[k];
      if (x >= x0 && x <= x1) return x1 === x0 ? z0 : z0 + (z1 - z0) * (x - x0) / (x1 - x0);
    }
    return null;
  }

  /** Clé de lecture sous le graphique (dans le SVG : aussi dans le PNG et le PDF) : un échantillon et un mot pour chaque
   * élément réellement dessiné dans svg, sur une ou deux lignes. hidden : herbe et végétation lues mais masquées (case
   * « Végétation ») ; leur place est gardée, en fin de clé, pour que la hauteur du graphique, donc les cases et boutons
   * sous lui, ne bougent pas quand on la décoche. Rend la hauteur ajoutée au viewBox. */
  function drawKey(svg, hidden = { herbe: false, vegetation: false }, near = [5, 10], H = H0) {
    const has = (sel) => Boolean(svg.querySelector(sel));
    // [présent, classe de l'échantillon, mot, attributs] : l'échantillon reprend la classe de l'élément dessiné
    const items = [
      [true, "sol", "terrain de la photo"],
      [has(".autre-travers"), "autre-travers", `travers à ±${near.join(" et ")} m`],
      [has(".chaussee"), "chaussee", "plateforme"],
      [has('.bord[data-bord="mesure"]'), "bord", "bord mesuré", { "data-bord": "mesure" }],
      [has(".bord-suppose"), "bord bord-suppose", "bord supposé", { "data-bord": "suppose" }],
      [has(".accotement"), "accotement", "accotement"],
      [has(".separateur"), "separateur", "séparateur"],
      [has(".ligne-blanche"), "ligne-blanche", "ligne blanche"],
      [has(".chute"), "chute", "chute"],
      [has(".devers"), "devers", "dévers"],
      [has(".eau, .eau-surface, .eau-nuage"), "eau-surface", "eau"],
      [has(".herbe") || hidden.herbe, "herbe", "herbe", {}, !has(".herbe")],
      [has(".vegetation") || hidden.vegetation, "vegetation", "végétation", {}, !has(".vegetation")],
    ].filter(([present]) => present);
    const SAMPLE = 22, GAP = 14, ROW = 18, y0 = H + 6;
    let x = LEFT, row = 0;
    const nodes = [];
    for (const [, cls, word, attrs = {}, ghost = false] of items) {
      const w = SAMPLE + 5 + textWidth(word, 12);
      if (x > LEFT && x + w > W - RIGHT) { x = LEFT; row++; }
      const cy = y0 + row * ROW + 9;
      if (ghost) continue;  // place gardée seulement (masqué)
      nodes.push(cls === "ligne-blanche"
        ? el("rect", { x: x + SAMPLE / 2 - 3, y: cy - 3, width: 6, height: 6, class: cls })
        : el("line", { x1: x, x2: x + SAMPLE, y1: cy, y2: cy, class: cls, ...attrs }),
      el("text", { x: x + SAMPLE + 5, y: cy + 4, class: "graduation cle-profil" }, word));
      x += w + GAP;
    }
    svg.append(el("g", { class: "cle-lecture" }));
    svg.lastChild.append(...nodes);
    const height = (row + 1) * ROW + 12;
    svg.setAttribute("viewBox", `0 0 ${W} ${H + height}`);
    return height;
  }

  /** Cadre du graphique : altitude de référence (plateforme sous l'origine), plateforme du travers de la photo, bornes
   * en distance et en hauteur, échelle des hauteurs et des distances, et les fonctions de position X, Z et path.
   * imposed : cadre d'un dessin précédent ({ x: [min, max] du cadre, points: [min, max] des points, z: { zmin, sx } ou null }) : il remplace
   * l'étendue du cadre (x), celle des points terrain (points) et le calcul de l'échelle et du fond (z) ; rendu : cadre = ce qui le fixe. */
  function frame(profile, all, main, shoulders, camera, imposed = null, band = false) {
    // 0 : plateforme sous l'origine ; sur un tablier relevé par le RTK (profile.tablier), son altitude, non le terrain sous le pont
    const deck = profile.tablier?.z;
    const ref = deck ?? zAt(main.points, 0) ?? main.points[0][1];
    const [bl, br] = [main.bords.gauche?.x ?? 0, main.bords.droit?.x ?? 0];
    // Plateforme : du bord gauche au bord droit exactement (bords du résultat, recalés ou calculés), terrain interpolé aux bouts ;
    // sur un tablier, plate à son altitude
    const inside = main.points.filter(([x]) => x > bl && x < br), zl = zAt(main.points, bl), zr = zAt(main.points, br);
    const road = br <= bl ? [] : deck !== undefined ? [[bl, deck], [br, deck]]
      : [...(zl === null ? [] : [[bl, zl]]), ...inside, ...(zr === null ? [] : [[br, zr]])];
    const xs = [...all.values()].flatMap((t) => t.points.map((p) => p[0]));
    const zs = [...all.values()].flatMap((t) => t.points.map((p) => p[1] - ref));
    const points = imposed?.points ?? [Math.min(...xs), Math.max(...xs)];
    // Accotements (bord ± largeur) dans l'étendue, avec une marge, s'ils sont affichés (case « Accotements ») et sauf cadre imposé (alors
    // hors cadre : signalé dans la légende)
    const reach = shoulders ? ["gauche", "droit"].filter((side) => main.bords[side]).map((side) => shoulderX(profile, main, side)) : [];
    let [xmin, xmax] = imposed?.x ?? [Math.min(...xs, ...reach.map((x) => x - 0.5)), Math.max(...xs, ...reach.map((x) => x + 0.5))];
    const extent = [xmin, xmax];
    // Hauteur totale du graphique toujours H0 + SHOULDER_BAND (la fenêtre ne bouge pas quand on actionne une case) : sans la
    // bande des accotements (band faux), sa place va au cadre, plus haut ; avec elle, au-dessus des noms des bords
    const plotW = W - LEFT - RIGHT, plotH = H0 - TOP0 - BOTTOM + (band ? 0 : SHOULDER_BAND), reserve = bandReserve(), usable = plotH - reserve;  // reserve : bande des rangées d'étiquettes
    const [lowest, terrainTop] = [Math.min(...zs, deck === undefined ? Infinity : -DECK_THICKNESS), Math.max(...zs, deck === undefined ? -Infinity : GUARDRAIL_HEIGHT)];  // dessous du tablier et haut des garde-corps dans le cadre
    let zmax = terrainTop + 0.3;
    if (profile.origine === "caméra") zmax = Math.max(zmax, camera + 0.3);  // caméra à sa hauteur, dans le cadre
    // Échelle (la même pour les distances et les hauteurs) : toute la largeur, réduite (largeur centrée) si les hauteurs ne tiennent pas
    const scale = (bottom) => Math.min(plotW / (xmax - xmin), usable / (zmax - bottom));
    // Fond : GROUND_BELOW sous le point le plus bas du terrain si son haut (ni caméra ni végétation) reste dans la
    // moitié basse du cadre, sinon GROUND_MIN ; la place libre va en haut, pour la végétation
    let zmin = lowest - GROUND_BELOW, sx = scale(zmin);
    if (terrainTop - zmin > usable / sx / 2) {
      zmin = lowest - GROUND_MIN;
      sx = scale(zmin);
    }
    // Place sous la chaussée, même sans dévers affiché : l'échelle ne change pas après l'analyse fine
    if (road.length > 1) {
      const roadLow = Math.min(...road.map(([, z]) => z)) - ref - (deck === undefined ? 0 : DECK_THICKNESS);  // sur un tablier, sous le bloc
      for (let k = 0; k < 8 && (roadLow - zmin) * sx < ROAD_ROOM; k++) {
        zmin = roadLow - ROAD_ROOM / sx;
        sx = scale(zmin);
      }
    }
    if (imposed?.z) ({ zmin, sx } = imposed.z);
    const xmid = (xmin + xmax) / 2;
    [xmin, xmax] = [xmid - plotW / sx / 2, xmid + plotW / sx / 2];
    zmax = zmin + plotH / sx;
    const X = (x) => LEFT + (x - xmin) * sx;
    // Bande des accotements (au-dessus des noms des bords) : seulement si un accotement n'a pas de place sous les noms (draw)
    const TOP = TOP0 + (band ? SHOULDER_BAND : 0), H = H0 + SHOULDER_BAND;
    const Z = (z) => TOP + (zmax - (z - ref)) / (zmax - zmin) * plotH;
    const path = (points) => points.map(([x, z], k) => `${k ? "L" : "M"}${X(x).toFixed(1)},${Z(z).toFixed(1)}`).join("");
    const cadre = { x: extent, points, z: { zmin, sx } };
    return { top: TOP, height: H, ceiling: TOP + reserve, ref, bl, br, road, xs, xmin, xmax, zmin, zmax, sx, plotW, plotH, X, Z, path, extent, cadre };
  }

  /** Eau : surfaces de la BD TOPO (bande bleue posée sur le terrain), cours d'eau (repère bleu nommé), surface lue
   * dans le nuage (analyse fine). onGround(a, b) : tracé du terrain de la photo entre a et b. */
  function drawWater(svg, profile, fine, f, main, onGround) {
    const { xmin, xmax, ref, X, Z } = f;
    for (const w of (profile.eau || []).filter((v) => v.de !== undefined)) {
      const d = onGround(Math.min(w.de, w.a), Math.max(w.de, w.a));
      if (d) svg.append(el("path", { d, class: "eau-surface" }));
    }
    for (const w of (profile.eau || []).filter((v) => v.x !== undefined && v.x >= xmin && v.x <= xmax)) {
      const gy = Z(zAt(main.points, w.x) ?? ref);
      svg.append(el("path", { d: `M${X(w.x) - 6},${gy - 14}L${X(w.x) + 6},${gy - 14}L${X(w.x)},${gy - 4}Z`, class: "eau" }),
        el("text", { x: X(w.x), y: gy - 18, class: "graduation place eau-texte", "data-haut": "", "text-anchor": "middle" },
          w.nom || "cours d'eau"));
    }
    if (fine?.eau?.length) {
      let d = "", prev = null;
      for (const [x, z] of fine.eau) {
        if (x < xmin || x > xmax) { prev = null; continue; }
        d += `${prev !== null && x - prev <= 0.5 + 1e-6 ? "L" : "M"}${X(x).toFixed(1)},${Math.max(f.ceiling, Z(z)).toFixed(1)}`;
        prev = x;
      }
      svg.append(el("path", { d, class: "eau-nuage" }));
    }
  }

  /** Végétation de l'analyse fine : hauteur maximale (ligne verte, coupée en haut du graphique) ; canopée
   * hors du cadre nommée. Vrai si une canopée est nommée (légende). */
  function drawVegetation(svg, fine, { xmin, xmax, zmax, ref, X, Z, ceiling, top: TOP }, show = SHOW) {
    let canopy = false;
    let d = "", prev = null;
    const peaks = new Map();  // plus haut point de la ligne de chaque côté
    // plus haut point des cases voisines (±0,25 m) : une case où le laser n'a touché que des branches basses ne creuse pas ;
    // puis moyenne sur ±1 m : le feuillage des arbres sans dents de scie (fenêtres glissantes O(N))
    const veg = fine.vegetation, n = veg.length;
    const top = new Float64Array(n), q = [];
    for (let i = 0, hi = 0, qh = 0; i < n; i++) {
      const xi = veg[i][0];
      while (hi < n && veg[hi][0] <= xi + 0.25 + 1e-6) {
        const zv = veg[hi][1];
        while (q.length > qh && veg[q[q.length - 1]][1] <= zv) q.pop();
        q.push(hi++);
      }
      while (qh < q.length && veg[q[qh]][0] < xi - 0.25 - 1e-6) qh++;
      top[i] = veg[q[qh]][1];
    }
    for (let i = 0, lo = 0, hi = 0, sum = 0; i < n; i++) {
      const x = veg[i][0];
      while (hi < n && veg[hi][0] <= x + 1 + 1e-6) sum += top[hi++];
      while (lo < hi && veg[lo][0] < x - 1 - 1e-6) sum -= top[lo++];
      const z = sum / (hi - lo);
      if (x < xmin || x > xmax) { prev = null; continue; }
      if (!(z <= peaks.get(x < 0)?.[1])) peaks.set(x < 0, [x, z]);
      d += `${prev !== null && x - prev <= 0.5 + 1e-6 ? "L" : "M"}${X(x).toFixed(1)},${Math.max(ceiling, Z(z)).toFixed(1)}`;
      prev = x;
    }
    if (show.vegetation) svg.append(el("path", { d, class: "vegetation" }));
    // Canopée hors du cadre : sa hauteur au-dessus de la plateforme, comme les graduations
    for (const [x, z] of peaks.values()) {
      if (z - ref <= zmax) continue;
      canopy = true;
      if (show.canopee) svg.append(el("text", { x: Math.max(LEFT + 50, Math.min(W - RIGHT - 50, X(x))), y: TOP + 14,
        class: "etiquette-profil place canopee", "data-sans-connecteur": "", "text-anchor": "middle" },
        `canopée +${num(z - ref, 0)} m`));
    }
    return canopy;
  }

  /** Lecture du graphique, en clair, sous les résultats : une ligne par élément dessiné (canopy : canopée nommée). */
  function legendLines(profile, main, fine, plants, camera, canopy, show = SHOW, near = [5, 10]) {
    const from = profile.origine === "caméra" ? "la caméra" : "l'axe de la route (position GPS non vérifiée RTK)";
    return [
      `Coupe du terrain vue dans le sens de la photo, depuis ${from}\u00a0; 0 = la plateforme sous ${
        profile.origine === "caméra" ? "la caméra" : "l'axe"}.`,
      [`Trait brun\u00a0: travers de la photo${near.length ? ` · pointillés\u00a0: travers à ${near.join(" et ")} m devant et derrière` : ""}`
        + `${show.chute || show.talus ? " · trait gris\u00a0: travers où la chute ou le dévers ont été mesurés" : ""}.`,
      [...(near.length ? ["voisin"] : []), ...(show.chute || show.talus ? ["mesure"] : [])]],
      ...(profile.tablier ? [`Tablier\u00a0: la plateforme est à l'altitude du tablier sous la photo (${DECK_SOURCES[profile.tablier.source]}, `
        + `pont de ${num(Math.abs(profile.tablier.de), 0)} m derrière à ${num(Math.abs(profile.tablier.a), 0)} m devant), plate\u00a0; le trait brun est le terrain sous le pont. `
        + "Épaisseur du tablier et garde-corps dessinés (non mesurés). "
        + "Bords supposés à la largeur type de la route (à recaler à la main)\u00a0; chutes et dévers non mesurés (lus sur le terrain sous le pont)."] : []),
      ...(show.camera && profile.origine === "caméra"
        ? [`Point bleu\u00a0: la caméra, à ${num(camera, 2)} m au-dessus de la plateforme.`] : []),
      ...(show.separateur && main.separateur ? ["Petite barre verticale\u00a0: milieu du séparateur de chaussée (terre-plein central), "
        + `${main.separateurRelief
        ? main.separateurRelief === "nuage"
          ? "trouvé dans le nuage LiDAR\u00a0: bande non revêtue (herbe, gravillons, glissières) entre les deux chaussées"
          : main.separateurRelief === "bosse" ? "trouvé dans le relief\u00a0: bosse étroite (assise de glissières ou de muret)"
          : `trouvé dans le relief entre deux marches du terrain (${num(Math.abs(main.separateur[1] - main.separateur[0]))} m de large)`
        : `placé d'après les largeurs BD TOPO (pas de marche du terrain trouvée${
          fine ? ", ni de bande non revêtue dans le nuage LiDAR" : ""})`}\u00a0; la plateforme va jusqu'au bord `
        + "extérieur de l'autre chaussée."] : []),
      ...(fine ? [`Analyse fine (nuage LiDAR HD, ${fine.points} points du sol)${show.peintures ? "\u00a0: carrés blancs, lignes blanches lues à "
        + "l'intensité du retour laser." : "."}`] : []),
      ...(show.eau && ((profile.eau || []).length || fine?.eau?.length) ? [[`Bleu\u00a0: eau${(profile.eau || []).length ? ` de la BD TOPO (${profile.eau
        .map((w) => (w.x !== undefined
          ? `${w.nom || (w.nature || "cours d'eau").toLowerCase()} à ${num(Math.abs(w.x))} m ${w.x < 0 ? "à gauche" : "à droite"}`
          : `${(w.nature || "plan d'eau").toLowerCase()} de ${num(Math.min(Math.abs(w.de), Math.abs(w.a)))} `
            + `à ${num(Math.max(Math.abs(w.de), Math.abs(w.a)))} m `
            + `${w.de + w.a < 0 ? "à gauche" : "à droite"} (bande bleue sur le terrain, `
            + "au niveau de l'eau)")).join(", ")})` : ""}${fine?.eau?.length
        ? `${(profile.eau || []).length ? "\u00a0; " : " "}surface de l'eau lue dans le nuage LiDAR (ligne bleue), `
          + "au niveau du jour du relevé" : ""}.`, ["eau"]]] : []),
      ...(plants && show.herbe && fine?.herbe?.length ? [["Pointillé vert clair sur le terrain\u00a0: herbe au sol (surface non revêtue très claire au laser "
        + "infrarouge\u00a0; gravillons et béton, moins clairs, n'y sont pas)" + ["gauche", "droit"].map((side) => {
          const sign = side === "gauche" ? -1 : 1, mine = fine.herbe.filter(([a, b]) => sign * (a + b) > 0);
          return mine.length
            ? `\u00a0; ${side}\u00a0: dès ${num(Math.min(...mine.map(([a, b]) => Math.min(Math.abs(a), Math.abs(b)))))} m` : "";
        }).join("") + ".", ["herbe"]]] : []),
      ...(plants && show.vegetation && fine?.vegetation?.length
        ? [["Ligne verte\u00a0: hauteur maximale de la végétation (herbe haute, arbustes, arbres, classés par "
        + "l'IGN) sur ±1 m le long de la route, coupée en haut du graphique"
        + (canopy && show.canopee ? " (« canopée +… m »\u00a0: sa hauteur au-dessus de la plateforme)" : "") + ["gauche", "droit"].map((side) => {
          const sign = side === "gauche" ? -1 : 1, seen = fine.vegetation.filter(([x]) => sign * x > 0);
          if (!seen.length) return "";
          const above = ([x, z]) => z - (zAt(main.points, x) ?? z);
          const top = seen.reduce((a, b) => (above(b) > above(a) ? b : a));
          const first = seen.reduce((a, b) => (Math.abs(b[0]) < Math.abs(a[0]) ? b : a));
          return `\u00a0; ${side}\u00a0: dès ${num(Math.abs(first[0]))} m, jusqu'à ${num(above(top))} m au-dessus du sol`;
        }).join("") + ".", ["vegetation"]]] : []),
      ...(show.bords ? [["Traits verticaux de bord\u00a0: trait plein, bord mesuré (rupture de pente de ce travers, ou bord "
        + "recalé sur la carte)\u00a0; tirets longs, « bord supposé », hypothèse et non mesure.", ["bord-mesure", "bord-suppose"]]] : []),
      ...(show.bords && show.accotements && ["gauche", "droit"].some((side) => main.bords[side])
        ? [["Trait vert fin\u00a0: accotement, sa largeur depuis le bord de chaussée (flèche double, en haut\u00a0; "
          + `${num(ACCOTEMENT_DEFAUT, 0)}\u00a0m par défaut, à recaler à la main sur la carte avec les curseurs verts). C'est un repère\u00a0: `
          + "il ne change ni les chutes ni les dévers.", ["accotement"]]] : []),
      ...(show.bords && ["gauche", "droit"].some((side) => main.bords[side]?.voisins)
        ? ["« Travers voisins » sous un bord : pas de rupture de pente sur ce travers (ou une trop loin des "
          + "autres) ; bord supposé, placé à la médiane des travers voisins où elle a été trouvée."] : []),
      ...(show.chute || show.talus ? [`Chute et dévers lus du bord jusqu'à ce que le terrain remonte de ${num(profile.remontee, 0)} m au-dessus du bord `
        + "(talus, butte)\u00a0: derrière, ce n'est pas une chute."] : []),
      ...(show.talus && ["gauche", "droit"].some((side) => profile.resultats?.[side]?.devers)
        ? ["Droite rouge du dévers\u00a0: du haut au pied du talus. Les deux disques rouges à ses bouts se glissent le long du terrain "
          + "(ou molette, flèches\u00a0: 1 cm, Maj 10 cm) pour recaler le talus\u00a0; « recalé »\u00a0: pente et hauteur relues entre les deux "
          + "points, en une seule droite. La chute ne change pas."] : []),
      ...(show.talus && ["gauche", "droit"].some((side) => profile.resultats?.[side]?.devers?.[6]?.length > 1)
        ? ["Talus en deux droites\u00a0: deux pentes nettes se succèdent (la plus raide au moins deux fois l'autre, chacune sur 1 m de haut "
          + "et 2 m de long au moins, pas du bruit du relevé)\u00a0; « paroi » à partir de 100\u00a0% (45°). Le talus entier, du bord au pied, "
          + "est mesuré comme la chute."] : []),
      `Hauteurs à l'échelle des distances. `
        + `Terrain ${profile.source} (IGN), altitudes à ±${num(profile.erreur)} m près.`,
      ...(profile.en_long?.points?.length && longLegend(profile.en_long, show, profile) ? [longLegend(profile.en_long, show, profile)] : []),
    ];
  }

  // Avertissement d'un profil sur un pont ou à ses abords (option « Autoriser le profil sur les ponts »), dans le coin du graphique, le PNG et le PDF
  const BRIDGE_WARNING = "Pont\u00a0: relief LiDAR peut-être faux (dessous du pont ou abords)";
  // Photo sur un tablier relevé par le RTK (profile.tablier) : plateforme au niveau du tablier, relief du fond dessiné dessous
  const DECK_WARNING = "Sur le tablier\u00a0: plateforme à l'altitude du tablier, relief dessous";

  /** Chute et dévers de chaque côté, dessinés sur le travers où ils ont été mesurés (svg) ; rend leur liste pour la
   * légende (une puce par côté, et la plateforme). */
  function drawResults(svg, profile, all, main, { X, Z, path, xmin, xmax }, show = SHOW, has = {}) {
    const results = document.createElement("ul");
    if (profile.carrefour?.texte) {  // carrefour près de la photo : en tête, les bords qui suivent sont peu sûrs
      const item = document.createElement("li");
      item.append(symbol("carrefour"), html("b", "carrefour", `\u26a0\u00a0${profile.carrefour.texte}`));
      results.append(item);
    }
    if (profile.tablier) {  // photo sur un tablier relevé par le RTK : le relief sous le pont n'est plus pris pour la plateforme
      const item = document.createElement("li");
      item.append(symbol("carrefour"), html("b", "carrefour", `\u26a0\u00a0${DECK_WARNING}`));
      results.append(item);
      const note = document.createElement("li");
      note.append(html("b", "", "Sur le tablier\u00a0: "), "chutes et dévers non mesurés (voir la hauteur de chute du pont).");
      results.append(note);
      return results;
    }
    if (profile.pont && show.pontAutorise) {  // profil autorisé sur un pont ou ses abords : relief LiDAR douteux, en tête aussi
      const item = document.createElement("li");
      item.append(symbol("carrefour"), html("b", "carrefour", `\u26a0\u00a0${BRIDGE_WARNING}`));
      results.append(item);
    }
    if (profile.plateforme) {
      has.devers = true;
      if (show.devers) {
        const item = document.createElement("li");
        item.append(html("b", "", "Plateforme\u00a0: "), platformText(profile.plateforme));
        results.append(item);
      }
    }
    for (const side of ["gauche", "droit"]) {
      const r = profile.resultats[side], sign = side === "gauche" ? -1 : 1;
      const item = document.createElement("li");
      item.append(html("b", "", `Côté ${side}\u00a0: `));
      item.dataset.cote = side;  // mis en évidence avec sa flèche et sa droite au survol (survol)
      has.chute = true;  // la chute, ou la raison de son absence, à dire
      if (!r) {
        if (!show.chute) continue;
        const stop = profile.arrets[side];
        item.append(stop === undefined ? `pas de chute de 0,5 m ou plus jusqu'à ${num(profile.zone, 0)} m du milieu de la chaussée`
          : `pas de chute avant le terrain qui remonte de ${num(profile.remontee, 0)} m (talus, butte), à ${dist(stop)} m du bord`);
        results.append(item);
        continue;
      }
      if (r.devers) has.talus = true;
      const t = all.get(r.chute[3]) || main, b = t.bords[side].x;
      const where = t === main ? "" : ` (travers à ${t.along > 0 ? "+" : "−"}${Math.abs(t.along)} m)`;
      // travers de la chute et du dévers, s'ils ne sont pas celui de la photo : en trait plein, nommés à leur bout ; ceux d'un
      // élément masqué ne sont pas dessinés
      const shown = new Set();
      for (const along of [show.chute ? r.chute[3] : null, show.talus && r.devers ? r.devers[2] : null]) {
        const tr = all.get(along);
        if (!tr || tr === main || shown.has(tr)) continue;
        shown.add(tr);
        const end = sign < 0 ? tr.points[0] : tr.points.at(-1);
        // sous le terrain de la photo (dessiné avant lui), transparent : il ne le masque pas
        svg.insertBefore(el("path", { d: path(tr.points), class: "travers-mesure" }), svg.querySelector(".terre"));
        svg.append(el("text",
          { x: X(end[0]) - sign * 2, y: Z(end[1]) - 6, class: "graduation place", "data-chaussee": "", "data-prio": 4, "data-ancre": `${X(end[0])},${Z(end[1])}`,
            "text-anchor": sign < 0 ? "start" : "end" },
            `travers à ${tr.along > 0 ? "+" : "−"}${Math.abs(tr.along)} m`));
      }
      if (show.chute) {
        const top = zAt(t.points, b), xLow = b + sign * r.chute[1], low = top - r.chute[0];
        // étiquette à l'extérieur de la flèche, sauf si elle sortirait du cadre
        const out = sign < 0 ? X(xLow) - 100 > 0 : X(xLow) + 100 < W, toward = out ? sign : -sign;
        svg.append(el("line", { x1: X(b), x2: X(xLow), y1: Z(top), y2: Z(top), class: "repere-chute" }),
          el("line", { x1: X(xLow), x2: X(xLow), y1: Z(top), y2: Z(low), class: "chute", "data-cote": side, "marker-end": "url(#fleche)" }),
          el("text", { x: X(xLow) + toward * 6, y: (Z(top) + Z(low)) / 2, class: "etiquette-profil chute-texte place",
            "data-prio": 1, "data-couleur": "chute", "data-ancre": `${X(xLow)},${(Z(top) + Z(low)) / 2}`, "text-anchor": toward < 0 ? "end" : "start" }, `chute ${r.chute[2] ? "≥ " : ""}${num(r.chute[0])} m`));
        item.append(symbol("chute"), html("span", "chute", `chute ${r.chute[2] ? "d'au moins " : "de "}${num(r.chute[0])} m`),
          ` ${r.chute[2] ? "au-delà de" : "à"} ${dist(r.chute[1], r.chute[2])} m du bord${where}`);
      }
      if (r.devers && show.talus) {
        // talus : droite de son haut à son pied (pente moyenne), sur le travers où il a été mesuré ; en deux droites, deux pentes
        // nettes (App._split_talus) : « talus » puis « paroi » si elle est très raide (App.TALUS_PAROI)
        const td = all.get(r.devers[2]) || main, bd = td.bords[side].x;
        const where2 = td === main ? "" : `, travers à ${td.along > 0 ? "+" : "−"}${Math.abs(td.along)} m`;
        const split = r.devers[6]?.length > 1;
        // [pente, haut, pied, hauteur, paroi quasi verticale, nommée « paroi », altitude du haut, altitude du pied]
        const segments = split ? r.devers[6]
          : [[r.devers[0], r.devers[1], r.devers[3], r.devers[4], r.devers[5], false, r.devers[7], r.devers[8]]];
        segments.forEach(([slope, from, to, height, wall, steep, zTop, zFoot], n) => {
          // Altitudes lues par App (haut et pied du talus), non relues sur le dessin du travers : celui-ci peut ne pas couvrir
          // le pied (bord recalé, cadre imposé), et zAt rendrait null, d'où une droite verticale hors du cadre. Sans altitude
          // (résultat ancien) : celles du dessin, et pas de droite si elles manquent.
          let [x0, x1] = [bd + sign * from, bd + sign * to];
          let [z0, z1] = [zTop ?? zAt(td.points, x0), zFoot ?? zAt(td.points, x1)];
          if (![x0, x1, z0, z1].every(Number.isFinite)) return;
          // droite gardée dans le cadre du graphique : coupée à ses bords (altitude interpolée sur la droite elle-même)
          const clip = (xa, za, xb, zb, limit) => [limit, za + (zb - za) * (limit - xa) / (xb - xa)];
          if (x0 < xmin && x1 < xmin || x0 > xmax && x1 > xmax) return;
          if (x0 < xmin) [x0, z0] = clip(x0, z0, x1, z1, xmin);
          else if (x0 > xmax) [x0, z0] = clip(x0, z0, x1, z1, xmax);
          if (x1 < xmin) [x1, z1] = clip(x1, z1, x0, z0, xmin);
          else if (x1 > xmax) [x1, z1] = clip(x1, z1, x0, z0, xmax);
          const name = steep ? "paroi" : split ? "talus" : "dévers";
          // étiquette contre la droite ; sous elle si le talus est presque à plat (terrain presque plat)
          const flat = Math.abs(Z(z0) - Z(z1)) < 60;
          svg.append(el("line", { x1: X(x0), y1: Z(z0), x2: X(x1), y2: Z(z1), class: "devers", "data-cote": side }),
            el("text", { x: X((x0 + x1) / 2) - (flat ? 0 : sign * 12), y: flat ? Math.max(Z(z0), Z(z1)) + 18 : Z((z0 + z1) / 2) + 4,
              class: "etiquette-profil devers-texte place", "data-prio": 2, "data-couleur": "devers", "data-cote": side,
              "data-ancre": `${X((x0 + x1) / 2)},${Z((z0 + z1) / 2)}`, "text-anchor": flat ? "middle" : sign < 0 ? "start" : "end" },
            (wall ? "paroi" : `${name} ${num(100 * slope, 0)} %`) + (r.devers[9] ? " (recalé)" : "")));
          // paroi quasi verticale (App.WALL_SLOPE) : sans pourcentage, le MNT adoucit les murs
          const link = n || show.chute ? " · " : "";
          if (wall) {
            item.append(link, symbol("devers"), html("span", "devers", "paroi quasi verticale"),
              ` (mur, enrochement\u00a0: ${num(height)} m de haut${where2}${r.devers[9] ? ", recalé à la main" : ""})`);
          } else {
            item.append(link, symbol("devers"), html("span", "devers", `${split ? name : "dévers du talus"} ${num(100 * slope, 0)}\u00a0%`),
              ` (pente moyenne\u00a0: ${num(height)} m de haut sur ${num(Math.abs(to - from))} m${where2}${r.devers[9] ? ", recalé à la main" : ""})`);
          }
        });
      }
      if (item.childNodes.length > 1) results.append(item);
    }
    return results;
  }

  const html = (tag, className, text) => Object.assign(document.createElement(tag), { className, textContent: text });

  /** Petit symbole (svg 22 × 10) devant une ligne de la légende : le tracé du graphique, avec les mêmes classes CSS (donc
   * les mêmes couleurs, claires ou sombres). kind : voisin, mesure, herbe, vegetation, chute, devers, eau, carrefour,
   * bord-mesure ou bord-suppose. */
  function symbol(kind) {
    const svg = el("svg", { viewBox: "0 0 22 10", class: "profil-svg symbole", "aria-hidden": "true" });
    const line = (cls, attrs = {}) => svg.append(el("line", { x1: 1, x2: 21, y1: 5, y2: 5, class: cls, ...attrs }));
    if (kind === "voisin") line("autre-travers");
    else if (kind === "mesure") line("travers-mesure");
    else if (kind === "herbe") line("herbe");
    else if (kind === "vegetation") line("vegetation");
    else if (kind === "eau") line("eau-surface");
    else if (kind === "bord-mesure") line("bord", { "data-bord": "mesure" });
    else if (kind === "bord-suppose") line("bord bord-suppose", { "data-bord": "suppose" });
    else if (kind === "accotement") line("accotement");
    else if (kind === "devers") line("devers", { x1: 3, x2: 19 });
    else if (kind === "carrefour") svg.append(el("rect", { x: 1, y: 1, width: 20, height: 8, rx: 2, class: "mention-carrefour" }));
    else if (kind === "chute") {  // flèche : son propre marqueur (l'identifiant du graphique n'est pas dans cette légende)
      const marker = el("marker", { id: "fleche-legende", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto" });
      marker.append(el("path", { d: "M0,0L10,5L0,10Z", class: "fleche" }));
      svg.append(el("defs", {}), el("line", { x1: 2, x2: 19, y1: 5, y2: 5, class: "chute", "marker-end": "url(#fleche-legende)" }));
      svg.firstChild.append(marker);
    }
    return svg;
  }
  /** Ligne de légende (p) : text, précédé des symboles kinds (liste de symbol) s'il y en a. */
  const legendRow = (text, kinds = []) => {
    const p = html("p", "aide", text);
    p.prepend(...kinds.map(symbol));
    return p;
  };

  /** Graphique SVG et sa légende en clair (texte) pour profile (voir App._compute_edges).
   * imposed : cadre rendu par un dessin précédent du même profil (`cadre`), pour qu'une case (bord d'enrobé, végétation)
   * ne déplace ni ne change l'échelle du graphique : { x: [min, max], z: {...} ou null } ; sans z, seules les bornes
   * en distance sont gardées. Le terrain est alors lu sur ces bornes, non sur la zone
   * autour du milieu de la chaussée ; plus court, il laisse du blanc. Sans imposed, le cadre est recalculé.
   * Rend aussi `cadre`, à repasser au prochain dessin. */
  // fine : analyse fine (Nuage.analyse) : séparateur et bords de chaussée tirés du nuage LiDAR, lignes blanches
  // plants : végétation de l'analyse fine (ligne verte, herbe) dessinée et légendée
  // camera : hauteur de la caméra au-dessus du sol (celle retenue pour la photo, App._camera_used ; réglage « Hauteur de caméra » en dernier rang), pour le profil en long
  // options : éléments masqués par les « Options avancées » de la fenêtre (clés de SHOW, vraies par défaut) ; un élément masqué n'est pas
  // créé. Rend aussi `presence` : ce que ce profil pourrait montrer, masqué ou non (cases des options grisées sans objet).
  // Les coupes voisines (±5 et ±10 m) ne sont pas un affichage : écartées, Python ne les lit plus (App.set_edge_along)
  function draw(profile, fine = null, plants = true, camera = 1.9, imposed = null, options = {}) {
    const show = { ...SHOW, ...options }, has = {};
    const near = neighbours(profile);
    const all = crossings(profile, imposed?.points ?? imposed?.x);
    const main = all.get(0) || [...all.values()][0];
    if (fine?.separateur) [main.separateur, main.separateurRelief] = [[...fine.separateur].sort((a, b) => a - b), "nuage"];
    has.separateur = Boolean(main.separateur);
    const band = options.bande === true;  // 2e passage : un accotement est monté dans la bande au-dessus des noms des bords
    const f = frame(profile, all, main, show.accotements, camera, imposed, band);
    const { top: TOP, height: H } = f;
    const { ref, bl, br, road, xmin, xmax, zmin, zmax, plotW, plotH, X, Z, path } = f;
    // Altitude de la plateforme à x : le terrain du travers ; sur un tablier (profile.tablier), le tablier, plat, au-dessus du terrain
    const platformZ = (x) => (profile.tablier ? ref : zAt(main.points, x));
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "profil-svg", role: "img",
      "aria-label": "Coupe du terrain en travers de la route" });

    // Repères : mètres en travers, hauteurs par rapport à la plateforme
    const xStep = xmax - xmin > 30 ? 5 : 2;
    for (let x = Math.ceil(f.extent[0] / xStep) * xStep; x <= f.extent[1]; x += xStep) {
      svg.append(el("line", { x1: X(x), x2: X(x), y1: TOP, y2: TOP + plotH, class: "grille" }),
        el("text", { x: X(x), y: TOP + plotH + 16, class: "graduation", "text-anchor": "middle" }, `${Math.abs(x)} m`));
    }
    const zStep = [0.25, 0.5, 1, 2, 5].find((s) => (zmax - zmin) / s <= 7) || 10;
    for (let z = Math.ceil(zmin / zStep) * zStep; z <= zmax; z += zStep) {
      svg.append(el("line", { x1: LEFT, x2: LEFT + plotW, y1: Z(z + ref), y2: Z(z + ref), class: z ? "grille" : "grille zero" }),
        el("text", { x: LEFT - 6, y: Z(z + ref) + 4, class: "graduation", "text-anchor": "end" },
          `${z > 0 ? "+" : ""}${num(z, zStep < 1 ? 2 : 0)}`));
    }
    svg.append(el("text", { x: LEFT, y: H - 6, class: "graduation" }, "← gauche"),
      el("text", { x: LEFT + plotW, y: H - 6, class: "graduation", "text-anchor": "end" }, "droite →"),
      el("text", { x: LEFT + plotW / 2, y: H - 6, class: "graduation", "text-anchor": "middle" },
        `distance à ${profile.origine === "caméra" ? "la caméra" : "l'axe de la route"}`));

    // Terrain : les autres travers en pointillés, celui de la photo plein, la terre sous lui
    for (const t of all.values()) if (t !== main) svg.append(el("path", { d: path(t.points), class: "autre-travers" }));
    const bottom = TOP + plotH;
    // Sur un tablier : le vide franchi (de sous le tablier au terrain), plus clair, dessiné avant le terrain
    const deckBox = profile.tablier && br > bl ? [bl - DECK_OVERHANG, br + DECK_OVERHANG] : null, deckBottom = ref - DECK_THICKNESS;
    if (deckBox) {
      const [a, b] = deckBox, zA = zAt(main.points, a), zB = zAt(main.points, b);
      const edge = [...(zA === null ? [] : [[a, zA]]), ...main.points.filter(([x]) => x > a && x < b), ...(zB === null ? [] : [[b, zB]])];
      if (edge.length > 1) {  // terrain sous le pont, ramené au dessous du tablier s'il le dépasse (aucun vide là)
        const low = edge.map(([x, z]) => [x, Math.min(z, deckBottom)]);
        svg.append(el("path", { d: `${path([[a, deckBottom], ...low])}L${X(b)},${Z(deckBottom)}Z`, class: "fond-pont sec vide-tablier" }));
      }
    }
    svg.append(el("path",
      { d: `${path(main.points)}L${X(main.points.at(-1)[0])},${bottom}L${X(main.points[0][0])},${bottom}Z`, class: "terre" }),
      el("path", { d: path(main.points), class: "sol" }));
    // Sur un tablier : le bloc de béton sous la chaussée (épaisseur dessinée, non mesurée)
    if (deckBox) {
      svg.append(el("rect", { x: X(deckBox[0]), y: Z(ref), width: X(deckBox[1]) - X(deckBox[0]), height: Z(deckBottom) - Z(ref), class: "tablier-bloc" }));
    }

    // Plateforme entre les deux bords du travers de la photo
    if (road.length > 1) {
      // sous le point le plus bas (et sous le bloc d'un tablier) : pas de texte sur une chaussée en dévers
      const under = Math.max(...road.map(([, z]) => Z(z))) + (deckBox ? Z(deckBottom) - Z(ref) : 0);
      const roadAt = `${X((bl + br) / 2)},${Z(platformZ((bl + br) / 2) ?? ref)}`;
      if (show.plateforme) svg.append(el("path", { d: path(road), class: "chaussee" }));
      if (deckBox) {  // garde-corps : un trait vertical à chaque bord du tablier
        for (const x of deckBox) svg.append(el("line", { x1: X(x), x2: X(x), y1: Z(ref), y2: Z(ref + GUARDRAIL_HEIGHT), class: "garde-corps" }));
      }
      if (show.largeurs) {
        svg.append(el("text", { x: X((bl + br) / 2), y: under + 26, class: "etiquette-profil place", "data-prio": 3, "data-cle": "plateforme", "data-chaussee": "",
          "data-ancre": roadAt, "text-anchor": "middle" },
          `plateforme ${num(br - bl)} m`));
      }
      const slope = platformLabel(profile.plateforme);
      has.plateforme = true;
      has.largeurs = true;
      has.devers = Boolean(slope);
      if (slope && show.devers) {
        // sous la largeur, qu'elle suit ; seule (largeur masquée), posée comme elle l'aurait été
        svg.append(el("text", { x: X((bl + br) / 2), y: under + (show.largeurs ? 42 : 26), class: "etiquette-profil place", "data-prio": 3, "data-chaussee": "",
          ...(show.largeurs ? { "data-suite": "plateforme" } : { "data-ancre": roadAt }), "text-anchor": "middle" }, slope));
      }
    }
    // Accotements : posés plus bas (placement après tout ce qui peut les gêner), mais dessinés ici, avant les noms des bords que leur trait croise
    const accG = el("g", { class: "accotements" }), bordTexts = { gauche: [], droit: [] };
    svg.append(accG);
    for (const side of show.bords ? ["gauche", "droit"] : []) {
      const b = main.bords[side];
      if (!b) continue;
      // nom vers l'extérieur ; vers l'intérieur si l'extérieur sortirait du graphique
      const sub = b.manuel ? "" : b.relief ? "rupture de pente" : b.voisins ? "travers voisins" : "largeur type";
      const wide = Math.max(textWidth(b.relief || b.manuel ? "bord" : "bord supposé", 13, 500), textWidth(sub, 12)) + 8;
      const out = side === "gauche" ? X(b.x) - wide > 2 : X(b.x) + wide < W - 2, toward = (side === "gauche" ? -1 : 1) * (out ? 1 : -1);
      const anchor = toward < 0 ? "end" : "start", dx = 4 * toward;
      // Bord mesuré (rupture de pente de ce travers, ou recalé) : trait plein (style.css) ; bord supposé (largeur type, ou
      // médiane des travers voisins) : tirets longs et pâles, et l'étiquette le dit
      const measured = Boolean(b.relief || b.manuel);
      bordTexts[side].push(
        el("text", { x: X(b.x) + dx, y: TOP - 26, class: "etiquette-profil", "text-anchor": anchor }, measured ? "bord" : "bord supposé"),
        ...(sub ? [el("text", { x: X(b.x) + dx, y: TOP - 12, class: "graduation", "text-anchor": anchor }, sub)] : []));
      svg.append(el("line", { x1: X(b.x), x2: X(b.x), y1: TOP - 4, y2: Z(platformZ(b.x)), class: measured ? "bord" : "bord bord-suppose",
        "data-bord": measured ? "mesure" : "suppose" }), ...bordTexts[side]);
    }
    has.bords = Object.keys(main.bords).length > 0;
    // Séparateur de chaussée (chaussées séparées, ticket #34) : petite barre verticale posée sur le terrain en son milieu
    // (d'après la BD TOPO), nommée au-dessus ; autrement que les bords, qui seuls limitent la plateforme
    if (show.separateur && main.separateur) {
      const [s0, s1] = main.separateur, gx = X((s0 + s1) / 2), gy = Z(platformZ((s0 + s1) / 2));
      // d'où vient sa position : dans la légende
      const label = el("text", { x: gx, y: gy - 24, class: "graduation place", "data-haut": "", "data-ancre": `${gx},${gy - 10}`, "text-anchor": "middle" },
        "séparateur de chaussée");
      svg.append(el("line", { x1: gx, x2: gx, y1: gy - 2, y2: gy - 18, class: "separateur" }), label);
    }
    // Analyse fine : hauteur maximale de la végétation (ligne verte, coupée en haut du graphique, interrompue là où il n'y
    // en a pas), lignes blanches (petits rectangles blancs sur le terrain) et bords de chaussée (tirets courts)
    // Eau : surfaces de la BD TOPO (bande bleue posée sur le terrain : sur l'eau, le laser ne voit que la surface, le
    // terrain LiDAR y est à son niveau), cours d'eau (repère bleu nommé), surface lue dans le nuage (analyse fine)
    // tracé du terrain de la photo entre a et b, dans le cadre et sans dépasser le terrain lu (au-delà, pas d'altitude)
    const [g0, g1] = [main.points[0][0], main.points.at(-1)[0]];
    const onGround = (a, b) => {
      const [lo, hi] = [Math.max(a, xmin, g0), Math.min(b, xmax, g1)];
      const inside = main.points.map(([x]) => x).filter((x) => x > lo && x < hi);
      const at = [lo, ...inside, hi].filter((x, k, all) => k === 0 || x > all[k - 1]);
      return at.length < 2 ? null
        : at.map((x, k) => `${k ? "L" : "M"}${X(x).toFixed(1)},${(Z(zAt(main.points, x) ?? ref) - 3).toFixed(1)}`).join("");
    };
    has.eau = Boolean((profile.eau || []).length || fine?.eau?.length);
    if (show.eau) drawWater(svg, profile, fine, f, main, onGround);
    const canopy = plants && fine?.vegetation?.length ? drawVegetation(svg, fine, f, show) : false;
    has.vegetation = Boolean(fine?.vegetation?.length);
    has.canopee = canopy;
    has.herbe = Boolean(fine?.herbe?.length);
    has.peintures = Boolean(fine?.lignes?.length);
    if (fine) {
      for (const [a, b] of plants && show.herbe ? fine.herbe || [] : []) {  // herbe au sol : bande vert clair posée sur le terrain
        const d = onGround(a, b);
        if (d) svg.append(el("path", { d, class: "herbe" }));
      }
      // sur la plateforme seulement (entre les bords, à 1 m près) : ailleurs, herbe ou cailloux clairs en bande étroite
      for (const x of show.peintures ? fine.lignes : []) {
        if (x < Math.max(xmin, g0, bl - 1) || x > Math.min(xmax, g1, br + 1)) continue;
        svg.append(el("rect", { x: X(x) - 3, y: Z(platformZ(x) ?? ref) - 3, width: 6, height: 6, class: "ligne-blanche" }));
      }
    }
    // Caméra à sa hauteur au-dessus de la plateforme ; profil depuis l'axe : son repère posé sur la plateforme
    has.camera = true;
    if (show.camera && profile.origine !== "caméra") {
      svg.append(el("circle", { cx: X(0), cy: Z(ref) - 8, r: 5, class: "origine" }),
        el("text", { x: X(0), y: Z(ref) - 18, class: "graduation place", "data-haut": "", "data-chaussee": "",
          "data-ancre": `${X(0)},${Z(ref) - 8}`, "text-anchor": "middle" }, "axe"));
    } else if (show.camera && profile.origine === "caméra") {
      svg.append(el("line", { x1: X(0), x2: X(0), y1: Z(ref), y2: Z(ref + camera), class: "bord" }),
        el("circle", { cx: X(0), cy: Z(ref + camera), r: 5, class: "origine" }),
        el("text", { x: X(0) + 9, y: Z(ref + camera) + 4, class: "graduation place", "data-haut": "", "data-chaussee": "",
          "data-ancre": `${X(0)},${Z(ref + camera)}` }, "caméra"));  // à droite du point
    }

    const results = drawResults(svg, profile, all, main, f, show, has);  // chute et dévers, et leur liste pour la légende
    // droites du dévers juste au-dessus du terrain : sous la végétation, l'eau, les flèches et les textes
    const ground = svg.querySelector("path.sol");
    for (const line of [...svg.querySelectorAll("line.devers")].reverse()) ground.after(line);
    // Carrefour près de la photo (App._junction_near) : « Carrefour : bords peu sûrs » dans le coin haut droit, aussi dans
    // le PNG et le PDF ; la phrase entière en tête de la légende
    // Pont ou abords (profile.pont) avec l'option cochée : « Pont : relief LiDAR peut-être faux… », même style, à gauche du carrefour
    // s'il y en a un ; jamais masquée par les autres options
    const banners = [];
    let right = W - RIGHT - 2;
    for (const text of [profile.carrefour ? "⚠ Carrefour\u00a0: bords peu sûrs" : "", profile.tablier ? `⚠ ${DECK_WARNING}` : profile.pont && show.pontAutorise ? `⚠ ${BRIDGE_WARNING}` : ""]) {
      if (!text) continue;
      const width = textWidth(text, 13, 500, 0.6) + 18;
      banners.push({ text, width, box: [right - width, TOP + 2, right, TOP + 24] });
      right -= width + 6;
    }
    // Accotements (case « Accotements », show.accotements) : trait vert fin à la largeur lue du calcul (profile.accotements, depuis le bord, vers l'extérieur), avec son nom, sa
    // largeur et la flèche double de l'écart entre le bord et lui. Par côté, d'abord sous les noms des bords (haut du cadre) ; dans la
    // bande au-dessus d'eux (SHOULDER_BAND, 2e passage de draw) seulement si la boîte de ces étiquettes y rencontrerait une courbe, la
    // plateforme, un texte fixe, ou sortirait du cadre. Nom côté extérieur du trait ; largeur au-dessus de la flèche si
    // elle y tient, sinon accolée au nom ; ancrage retourné vers l'intérieur près du bord du cadre.
    const outside = [], shoulderBoxes = [];
    {
      const segments = [], points = [], texts = [];
      const number = "-?[\\d.]+(?:e-?\\d+)?";
      for (const e of svg.querySelectorAll(`${CURVES}, path.chaussee, line.chute, line.repere-chute, line.devers, line.separateur, line.raide, line.cassure, line.ouvrage`)) {
        const pts = e.tagName === "line" ? [[+e.getAttribute("x1"), +e.getAttribute("y1")], [+e.getAttribute("x2"), +e.getAttribute("y2")]]
          : [...(e.getAttribute("d") || "").matchAll(new RegExp(`[ML](${number}),(${number})`, "g"))].map((m) => [+m[1], +m[2]]);
        for (let k = 0; k + 1 < pts.length; k++) segments.push([...pts[k], ...pts[k + 1]]);
      }
      for (const c of svg.querySelectorAll("circle.origine")) points.push([+c.getAttribute("cx"), +c.getAttribute("cy")]);
      for (const t of svg.querySelectorAll("text")) {  // textes fixes (les étiquettes « place » sont déplacées par declutter, qui évite ces boîtes)
        if (t.classList.contains("place") && !t.hasAttribute("data-chaussee")) continue;
        const size = t.classList.contains("graduation") ? 12 : 13, w = textWidth(t.textContent, size, size === 12 ? 400 : 500), x = +t.getAttribute("x"), y = +t.getAttribute("y");
        const anchor = t.getAttribute("text-anchor"), l = anchor === "end" ? x - w : anchor === "middle" ? x - w / 2 : x;
        texts.push([l - 2, y - size, l + w + 2, y + 3]);
      }
      const hit = (box) => segments.some((s) => segmentCutsRect(...s, box)) || points.some(([x, y]) => x >= box[0] - 6 && x <= box[2] + 6 && y >= box[1] - 6 && y <= box[3] + 6)
        || [...texts, ...banners.map((b) => b.box), ...shoulderBoxes].some((t) => t[0] < box[2] && t[2] > box[0] && t[1] < box[3] && t[3] > box[1]);
      const up = [];
      for (const side of show.bords && show.accotements ? ["gauche", "droit"] : []) {
        const b = main.bords[side];
        if (!b) continue;
        const width = profile.accotements?.[side]?.largeur ?? ACCOTEMENT_DEFAUT, sign = side === "gauche" ? -1 : 1, x = b.x + sign * width;
        if (X(x) < LEFT || X(x) > LEFT + plotW) {  // hors du cadre imposé : omis, mais dit dans la légende
          outside.push(`accotement ${side} hors du cadre (${num(width, 2)}\u00a0m)`);
          continue;
        }
        const z = zAt(main.points, x), label = `${num(width, 2)}\u00a0m`;
        const gap = Math.abs(X(x) - X(b.x));
        let fits = textWidth(label, 12) + 6 <= gap;
        // Nom et largeur : sur la même ligne (largeur au milieu de la flèche, nom vers l'extérieur) quand il y a la place ; si le nom
        // retombe sur l'espace entre le bord et l'accotement (pas de place dehors), il se pose au-dessus de la flèche, centré, et la
        // largeur dessous (placement bas) ; en bande haute, nom et largeur s'écrivent l'un derrière l'autre sur la même ligne
        const plan = (alone) => {
          const name = alone ? "accotement" : `accotement ${label}`, nameW = textWidth(name, 13, 500) + 4;
          // géométrie d'un placement : bas (sous TOP, dans le cadre) ou haut (bande au-dessus des noms des bords, dans le SVG)
          const layout = (low, stack = false) => {
            const [min, max] = low ? [LEFT, LEFT + plotW] : [2, W - 2];
            const out = sign < 0 ? X(x) - nameW > min : X(x) + nameW < max, toward = sign * (out ? 1 : -1);
            // nom au-dessus de la flèche, en taille de graduation (l'espace est étroit ; Inter, dans le PDF, est plus large : 10 % de marge) : collé au bord de chaussée à 6 px du trait s'il tient dans l'espace, sinon centré dessus
            const stackW = textWidth(name, 12) * 1.1 + 4, attached = stack && stackW + 12 <= gap, middle = (X(b.x) + X(x)) / 2, centered = stack && !attached;
            const xs = attached ? [X(b.x), X(x)] : centered ? [X(b.x), X(x), middle - stackW / 2, middle + stackW / 2] : [X(b.x), X(x), X(x) + toward * (4 + nameW)];
            return { toward, stack, centered, attached, yText: low ? TOP + 14 : TOP - 50, ya: low ? TOP + 24 : TOP - 42, yTop: low ? TOP + 2 : TOP - 62,
              box: [Math.min(...xs) - 2, low ? TOP + 2 : TOP - 62, Math.max(...xs) + 2, low ? TOP + (stack ? 46 : 30) : TOP - 38],
              inside: Math.min(...xs) >= min && Math.max(...xs) <= max };
          };
          return { name, layout };
        };
        let { name, layout } = plan(fits);
        const stack = fits && layout(true).toward === -sign;
        let low = true, lay = layout(true, stack);
        if (!lay.inside || hit(lay.box)) {
          if (!band) { up.push(side); continue; }
          low = false;
          if (stack) {
            fits = false;
            ({ name, layout } = plan(false));
          }
          lay = layout(false);
        } else shoulderBoxes.push(lay.box);
        has.accotements = true;
        const halo = low ? " halo-bord" : "";  // liseré blanc : les textes du bas sont sur la grille
        const tip = el("title", {}, `accotement ${side} : ${label} depuis le bord de chaussée`);
        const line = el("line", { x1: X(x), x2: X(x), y1: lay.yTop, y2: z === null ? TOP + plotH : Z(z), class: "accotement", "data-cote": side });
        line.append(tip);
        accG.append(line,
          ...(low ? [] : [el("line", { x1: X(b.x), x2: X(b.x), y1: lay.yTop, y2: TOP - 4, class: "ecart-accotement" })]),
          el("line", { x1: X(b.x), x2: X(x), y1: lay.ya, y2: lay.ya, class: "ecart-accotement", "marker-start": "url(#fleche-accotement)", "marker-end": "url(#fleche-accotement)" }),
          ...(fits ? [el("text", { x: (X(b.x) + X(x)) / 2, y: lay.stack ? lay.ya + 14 : lay.yText, class: `graduation accotement-texte${halo}`, "text-anchor": "middle" }, label)] : []),
          lay.stack
            ? el("text", { x: lay.attached ? X(b.x) + sign * 6 : (X(b.x) + X(x)) / 2, y: lay.yText, class: `graduation accotement-texte${halo}`,
              "text-anchor": lay.attached ? (sign < 0 ? "end" : "start") : "middle" }, name)
            : el("text", { x: X(x) + lay.toward * 4, y: lay.yText, class: `etiquette-profil accotement-texte${halo}`, "text-anchor": lay.toward < 0 ? "end" : "start" }, name));
        if (!low) for (const t of bordTexts[side]) t.classList.add("halo-bord");  // le trait vert croise leurs noms
      }
      if (up.length) return draw(profile, fine, plants, camera, imposed, { ...options, bande: true });  // 2e passage, avec la bande
    }
    // Source des altitudes, en haut, centrée entre les traits des bords (au milieu du graphique sans bords) : dans l'espace vide, à la
    // place libre la plus proche du centre (ni les noms des bords, ni l'accotement, ni les mentions) ; en dernier recours, en haut à gauche.
    // L'image enregistrée la garde.
    const sourceLines = [[`Mesure ${profile.source}`, 16, "etiquette-profil", 13, 500], [`altitudes à ±${num(profile.erreur)} m`, 32, "graduation", 12, 400]];
    const sourceW = Math.max(...sourceLines.map(([t, , , size, weight]) => textWidth(t, size, weight))) + 8;
    const edges = ["gauche", "droit"].map((side) => main.bords[side]).filter(Boolean).map((b) => X(b.x));
    const middle = edges.length === 2 ? (edges[0] + edges[1]) / 2 : LEFT + plotW / 2;
    const bordBoxes = [...svg.querySelectorAll("text")].map((t) => {  // noms des bords et textes déjà posés au-dessus du cadre
      const size = t.classList.contains("graduation") ? 12 : 13, w = textWidth(t.textContent, size, size === 12 ? 400 : 500), x = +t.getAttribute("x"), y = +t.getAttribute("y");
      const anchor = t.getAttribute("text-anchor"), l = anchor === "end" ? x - w : anchor === "middle" ? x - w / 2 : x;
      return [l - 2, y - size, l + w + 2, y + 3];
    }).filter((box) => box[1] < 40);
    const obstacles = [...bordBoxes, ...banners.map((b) => b.box), ...shoulderBoxes].filter((box) => box[1] < 40);
    const clear = (c) => !obstacles.some((o) => o[0] < c + sourceW / 2 && o[2] > c - sourceW / 2 && o[1] < 38 && o[3] > 2);
    let centre = null;
    for (let d = 0; d <= W && centre === null; d += 10) {
      for (const c of d ? [middle - d, middle + d] : [middle]) if (c - sourceW / 2 >= 2 && c + sourceW / 2 <= W - 2 && clear(c)) { centre = c; break; }
    }
    for (const [text, y, cls] of sourceLines) {
      svg.append(el("text", centre === null ? { x: 4, y, class: cls } : { x: centre, y, class: cls, "text-anchor": "middle" }, text));
    }
    if (centre !== null) shoulderBoxes.push([centre - sourceW / 2, 2, centre + sourceW / 2, 38]);
    declutter(svg, { top: TOP, bottom: TOP + plotH, left: LEFT, right: LEFT + plotW }, [...banners.map((b) => b.box), ...shoulderBoxes],
      { mode: ETIQ.mode, ceiling: f.ceiling });
    for (const { text, width, box } of banners) {
      svg.append(el("rect", { x: box[0], y: box[1], width, height: 22, rx: 3, class: "mention-echelle mention-carrefour" }),
        el("text", { x: box[2] - 5, y: TOP + 18, "text-anchor": "end", class: "etiquette-profil mention-carrefour-texte" }, text));
    }
    drawKey(svg, { herbe: show.herbe && !plants && Boolean(fine?.herbe?.length), vegetation: show.vegetation && !plants && Boolean(fine?.vegetation?.length) }, near, H);  // clé de lecture sous le cadre : agrandit le viewBox, le graphique garde sa taille
    const marker = el("marker", { id: "fleche", viewBox: "0 0 10 10", refX: 10, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto" });
    marker.append(el("path", { d: "M0,0L10,5L0,10Z", class: "fleche" }));
    svg.prepend(el("defs", {}));
    svg.firstChild.append(marker);
    const tipMarker = el("marker", { id: "fleche-accotement", viewBox: "0 0 10 10", refX: 5, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse" });
    tipMarker.append(el("path", { d: "M0,0L10,5L0,10Z", class: "fleche-accotement" }));
    svg.firstChild.append(tipMarker);

    // Lecture du graphique, sous les résultats, en discret
    const legend = document.createElement("div");
    const row = (t) => (Array.isArray(t) ? legendRow(...t) : html("p", "aide", t));
    legend.append(results, ...legendLines(profile, main, fine, plants, camera, canopy, show, near).map(row));
    // PDF : avec la 2e page (avant l'ajout éventuel des mentions outside d'accotement)
    if (profile.en_long?.points?.length && longLegend(profile.en_long, show, profile)) legend.lastElementChild.classList.add("legende-long");
    legend.append(...outside.map(row));
    survol(svg, f, main, profile, legend);
    const long = drawLong(profile.en_long, camera, show, profile);
    Object.assign(has, long?.presence);
    drawTalusHandles(svg, profile, all, main, f, show, options.recalerTalus);  // posées après l'étiquetage : sans effet sur lui
    return { svg, legend, long: long?.svg ?? null, cadre: f.cadre, presence: has };
  }

  /** Survol (et toucher) du graphique en travers : réticule (trait vertical, point sur le terrain de la photo) et étiquette
   * « distance à la caméra, position par rapport au bord, hauteur par rapport à la plateforme » ; la flèche de chute ou la
   * droite de dévers à moins de NEAR unités du pointeur est mise en évidence (classe « survol »), avec son côté dans la légende.
   * Le groupe « reticule » n'existe que pendant le survol : il n'entre ni dans le PNG ni dans le PDF (voir sansSurvol). */
  const NEAR = 10;
  /** Distance d'un point (px, py) au segment [(x1, y1), (x2, y2)] (unités du viewBox). */
  const segmentDistance = (px, py, x1, y1, x2, y2) => {
    const dx = x2 - x1, dy = y2 - y1, len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2)) : 0;
    return Math.hypot(px - x1 - t * dx, py - y1 - t * dy);
  };
  /** Texte des trois lignes de l'étiquette pour l'abscisse x (m depuis l'origine) du terrain de la photo, ou null hors du terrain lu. */
  function survolTexte(x, z, ref, main, origine) {
    const away = Math.abs(x);
    const from = origine === "caméra" ? "de la caméra" : "de l'axe";
    const first = away < 0.05 ? `à la verticale ${origine === "caméra" ? "de la caméra" : "de l'axe"}` : `${num(away)} m à ${x < 0 ? "gauche" : "droite"} ${from}`;
    const [left, right] = [main.bords.gauche?.x, main.bords.droit?.x];
    let second = "";
    if (left !== undefined && x < left) second = `${num(left - x)} m au-delà du bord gauche`;
    else if (right !== undefined && x > right) second = `${num(x - right)} m au-delà du bord droit`;
    else if (left !== undefined && right !== undefined) second = "sur la chaussée";
    const dz = z - ref;
    const third = Math.abs(dz) < 0.005 ? "au niveau de la plateforme"
      : `${num(Math.abs(dz), 2)} m ${dz < 0 ? "sous" : "au-dessus de"} la plateforme`;
    return [first, ...(second ? [second] : []), third];
  }
  function survol(svg, f, main, profile, legend) {
    const { ref, xmin, plotW, plotH, sx, X, Z, top: TOP } = f;
    const targets = [...svg.querySelectorAll("line.chute, line.devers")]
      .filter((line) => !line.closest("g.cle-lecture"))
      .map((line) => ({
        line,
        x1: Number(line.getAttribute("x1")),
        y1: Number(line.getAttribute("y1")),
        x2: Number(line.getAttribute("x2")),
        y2: Number(line.getAttribute("y2")),
        side: line.dataset.cote,
        isDevers: line.classList.contains("devers"),
        item: legend.querySelector(`li[data-cote="${line.dataset.cote}"]`),
      }));
    let reticule = null, activeLine = null, activeItem = null, activeDeversSide = null, invCTM = null;
    const hideReticule = () => { reticule?.group.remove(); };
    const setHighlight = (target) => {
      const nextLine = target?.line ?? null;
      const nextItem = target?.item ?? null;
      const nextDeversSide = target?.isDevers ? target.side : null;
      if (nextLine !== activeLine) {
        activeLine?.classList.remove("survol");
        nextLine?.classList.add("survol");
        activeLine = nextLine;
      }
      if (nextItem !== activeItem) {
        activeItem?.classList.remove("survol");
        nextItem?.classList.add("survol");
        activeItem = nextItem;
      }
      if (nextDeversSide !== activeDeversSide) {
        if (activeDeversSide) {
          svg.querySelectorAll(`.poignee-talus[data-poignee^="${activeDeversSide} "]`).forEach((k) => k.classList.remove("visible"));
        }
        if (nextDeversSide) {
          svg.querySelectorAll(`.poignee-talus[data-poignee^="${nextDeversSide} "]`).forEach((k) => k.classList.add("visible"));
        }
        activeDeversSide = nextDeversSide;
      }
    };
    const clear = () => {
      hideReticule();
      setHighlight(null);
      invCTM = null;
    };
    svg.addEventListener("pointerleave", clear);
    svg.addEventListener("pointercancel", clear);
    svg.addEventListener("wheel", () => { invCTM = null; }, { passive: true });
    const show = (at, extra) => {  // at : point du pointeur, en unités du viewBox ; extra : ligne ajoutée à la bulle (pente provisoire d'un glissement)
      if (at.x < LEFT || at.x > LEFT + plotW || at.y < TOP || at.y > TOP + plotH) {
        setHighlight(null);
        hideReticule();
        return;  // hors du cadre : rien
      }
      const x = xmin + (at.x - LEFT) / sx, z = zAt(main.points, x);
      // Mise en évidence : la flèche ou la droite la plus proche, à NEAR unités au plus
      let best = null;
      for (const target of targets) {
        const d = segmentDistance(at.x, at.y, target.x1, target.y1, target.x2, target.y2);
        if (d <= NEAR && (!best || d < best.d)) best = { d, target };
      }
      setHighlight(best?.target ?? null);
      if (z === null) {
        hideReticule();
        return;  // pas de terrain lu à cette distance : pas de point
      }
      const lines = [...survolTexte(x, z, ref, main, profile.origine), ...(extra ? [extra] : [])];
      const width = Math.max(...lines.map((t) => textWidth(t, 12))) + 12, height = 6 + 14 * lines.length;
      const [px, py] = [X(x), Z(z)];
      // étiquette à droite du point, à gauche si elle sortirait du cadre ; au-dessus du point, dessous si elle sortirait en haut
      const bx = px + 10 + width <= LEFT + plotW ? px + 10 : px - 10 - width;
      const by = py - 10 - height >= TOP ? py - 10 - height : Math.min(py + 10, TOP + plotH - height);
      if (!reticule) {
        const group = el("g", { class: "reticule" });
        const line = el("line", { y1: TOP, y2: TOP + plotH, class: "reticule-trait" });
        const point = el("circle", { r: 4, class: "reticule-point" });
        const bg = el("rect", { rx: 3, class: "reticule-fond" });
        group.append(line, point, bg);
        reticule = { group, line, point, bg, texts: [] };
      }
      reticule.line.setAttribute("x1", px);
      reticule.line.setAttribute("x2", px);
      reticule.point.setAttribute("cx", px);
      reticule.point.setAttribute("cy", py);
      reticule.bg.setAttribute("x", bx);
      reticule.bg.setAttribute("y", by);
      reticule.bg.setAttribute("width", width);
      reticule.bg.setAttribute("height", height);
      while (reticule.texts.length < lines.length) {
        const node = el("text", { class: "reticule-texte" });
        reticule.group.append(node);
        reticule.texts.push(node);
      }
      while (reticule.texts.length > lines.length) reticule.texts.pop().remove();
      lines.forEach((t, k) => {
        const node = reticule.texts[k];
        node.setAttribute("x", bx + 6);
        node.setAttribute("y", by + 16 + 14 * k);
        node.setAttribute("class", k === lines.length - 1 && extra ? "reticule-texte reticule-devers" : "reticule-texte");
        node.textContent = t;
      });
      if (reticule.group.parentNode !== svg) svg.append(reticule.group);
    };
    svg.addEventListener("pointermove", (event) => {
      if (!invCTM) {
        const matrix = svg.getScreenCTM();
        if (!matrix) return;
        invCTM = matrix.inverse();
      }
      show(new DOMPoint(event.clientX, event.clientY).matrixTransform(invCTM));
    });
    // Glissement d'une poignée du talus (drawTalusHandles) : le point de survol suit la poignée, à l'abscisse x (m) et à la hauteur y (unités du viewBox)
    svg.survolEn = (x, y, { extra } = {}) => show({ x: X(x), y }, extra);
  }
  const POIGNEE_PRISE = 11;  // px (unités du viewBox) : demi-largeur de la zone de prise verticale (invisible)
  const TALUS_PAS = 0.01;  // m : un cran de molette ou une flèche du clavier (Maj : dix fois plus)

  /** Poignées du talus recalable sur le graphique (groupe « poignees-talus », dernier du svg ; ni dans le PNG ni dans le PDF) :
   * deux curseurs par côté qui a un dévers, au haut et au pied de sa droite, sur le terrain du travers où il a été mesuré : un
   * trait vertical rouge, du haut du cadre à l'extrémité de la droite (zone de prise sur toute sa hauteur), invisible au repos, visible au survol de la droite ou de la poignée, pendant le glissement et
   * au focus du clavier (style.css), avec une zone de prise invisible plus large. Glissées, ou réglées à la molette et aux flèches (1 cm, Maj 10 cm), seulement le long du travers ; la droite rouge est
   * redessinée en direct (aperçu, pente provisoire), contrainte comme côté Python : 0 ≤ haut < pied − TALUS_ECART m depuis le bord,
   * dans le terrain dessiné. talus : { deplace(côté, { haut, pied }, clé) } appelé au lâcher (ou 300 ms après le dernier cran). */
  function drawTalusHandles(svg, profile, all, main, f, show, talus) {
    if (!talus || !show.talus || profile.tablier) return;
    const { X, Z, xmin, xmax, sx, top: TOP } = f, group = el("g", { class: "poignees-talus" });
    for (const side of ["gauche", "droit"]) {
      const d = profile.resultats?.[side]?.devers;
      const td = d && (all.get(d[2]) || main), bd = td?.bords[side]?.x;
      if (bd === undefined) continue;
      const sign = side === "gauche" ? -1 : 1, state = { haut: d[1], pied: d[3] }, z = { haut: d[7], pied: d[8] };
      const xs = td.points.map(([x]) => x), reach = Math.max(d[3], sign * ((sign < 0 ? Math.min(...xs) : Math.max(...xs)) - bd));
      const xOf = (m) => bd + sign * m, mOf = (x) => sign * (x - bd);
      const [x0Init, x1Init] = [xOf(state.haut), xOf(state.pied)];
      if ((x0Init < xmin && x1Init < xmin) || (x0Init > xmax && x1Init > xmax)) continue;
      const clipAt = (xa, za, xb, zb, lim) => [lim, za + (zb - za) * (lim - xa) / (xb - xa)];
      const clippedSegment = () => {
        let [x0, z0] = [xOf(state.haut), z.haut];
        let [x1, z1] = [xOf(state.pied), z.pied];
        if (x0 < xmin) [x0, z0] = clipAt(x0, z0, x1, z1, xmin);
        else if (x0 > xmax) [x0, z0] = clipAt(x0, z0, x1, z1, xmax);
        if (x1 < xmin) [x1, z1] = clipAt(x1, z1, x0, z0, xmin);
        else if (x1 > xmax) [x1, z1] = clipAt(x1, z1, x0, z0, xmax);
        return { haut: { x: x0, z: z0 }, pied: { x: x1, z: z1 } };
      };
      const limit = (end, m) => {  // distance permise la plus proche, au centimètre
        const lo = end === "haut" ? 0 : state.haut + TALUS_ECART;
        const hi = Math.min(end === "haut" ? state.pied - TALUS_ECART : reach, Math.max(mOf(xmin), mOf(xmax), lo));  // dans le cadre aussi
        return Math.round(Math.max(lo, Math.min(hi, m)) * 100) / 100;
      };
      let preview = null, hidden = [];
      const slopeText = () => `dévers ${num(100 * (z.haut - z.pied) / (state.pied - state.haut), 0)} %`;
      const draw = () => {  // aperçu : droite et pente provisoires, celles du calcul masquées
        if (!preview) {
          hidden = [...svg.querySelectorAll(`[data-cote="${side}"].devers, text.devers-texte[data-cote="${side}"], [data-couleur="devers"].connecteur, [data-couleur="devers"].connecteur-point`)];
          hidden.forEach((n) => { n.style.display = "none"; });
          preview = el("line", { class: "devers apercu" });
          group.before(preview);
        }
        const seg = clippedSegment();
        preview.setAttribute("x1", X(seg.haut.x)); preview.setAttribute("x2", X(seg.pied.x));
        preview.setAttribute("y1", Z(seg.haut.z)); preview.setAttribute("y2", Z(seg.pied.z));
      };
      const stop = () => { preview?.remove(); preview = null; hidden.forEach((n) => { n.style.display = ""; }); hidden = []; };
      for (const end of ["haut", "pied"]) {
        const visible = () => clippedSegment()[end];
        const key = `${side} ${end}`, cx0 = () => X(visible().x), cy0 = () => Z(visible().z);
        const knob = el("g", { class: "poignee-talus", role: "slider", tabindex: 0, "data-poignee": key, "aria-label": `${end} du talus ${side}`,
          "aria-valuemin": 0, "aria-valuemax": reach });
        const tip = el("title", {}, `Glisser le ${end} du talus ${side} le long du terrain (molette ou flèches : 1 cm, Maj 10 cm)`);
        const hit = el("rect", { class: "prise", width: 2 * POIGNEE_PRISE });
        const halo = el("line", { class: "trait-liseré" }), dash = el("line", { class: "trait" });  // trait vertical fin, visible au survol seulement
        knob.append(tip, hit, halo, dash);
        const place = () => {
          // du haut du cadre à l'extrémité de la droite : saisi n'importe où sur sa hauteur, au-dessus du terrain aussi
          hit.setAttribute("x", cx0() - POIGNEE_PRISE); hit.setAttribute("y", TOP);
          hit.setAttribute("height", Math.max(0, cy0() + POIGNEE_PRISE - TOP));
          for (const l of [halo, dash]) {
            l.setAttribute("x1", cx0()); l.setAttribute("x2", cx0());
            l.setAttribute("y1", TOP); l.setAttribute("y2", cy0());
          }
          knob.setAttribute("aria-valuenow", state[end]);
          knob.setAttribute("aria-valuetext", `${num(state[end], 2)} m du bord`);
        };
        place();
        const move = (m) => {  // pose la poignée à m du bord (contraint) ; altitude lue sur le travers
          state[end] = limit(end, m);
          z[end] = zAt(td.points, xOf(state[end])) ?? z[end];
          for (const other of group.querySelectorAll(`[data-poignee^="${side} "]`)) other.update?.();
          draw();
        };
        knob.update = place;
        const commit = () => { stop(); talus.deplace(side, { haut: state.haut, pied: state.pied }, key); };
        let drag = null;
        const pointer = (event) => {
          const at = svg.createSVGPoint();
          [at.x, at.y] = [event.clientX, event.clientY];
          return xmin + (at.matrixTransform(svg.getScreenCTM().inverse()).x - LEFT) / sx;
        };
        knob.addEventListener("pointerdown", (event) => {
          if (event.button || document.body.classList.contains("profil-recalcul")) return;
          event.preventDefault();
          event.stopPropagation();
          try { knob.setPointerCapture(event.pointerId); } catch { /* pointeur synthétique (essais) : sans capture */ }
          drag = { grab: pointer(event) - visible().x, moved: false };
          knob.classList.add("saisi");
        });
        knob.addEventListener("pointermove", (event) => {
          if (!drag) return;
          event.stopPropagation();  // le survol du graphique ne lit pas le pointeur : il suit la poignée (ci-dessous)
          drag.moved = true;
          move(mOf(pointer(event) - drag.grab));
          svg.survolEn?.(visible().x, cy0(), { extra: slopeText() });
        });
        const release = () => {
          if (!drag) return;
          const done = drag;
          drag = null;
          knob.classList.remove("saisi");
          if (done.moved) commit(); else stop();
        };
        knob.addEventListener("pointerup", release);
        knob.addEventListener("pointercancel", release);
        // Molette et flèches : pas de 1 cm (Maj 10 cm), un seul recalcul 300 ms après le dernier ; sens de l'écran (vers la droite
        // du graphique : molette vers le bas, flèche droite)
        let timer = null, accumulated = 0;
        const nudge = (screen, big) => {
          move(mOf(visible().x) + sign * screen * (big ? 10 : 1) * TALUS_PAS);
          svg.survolEn?.(visible().x, cy0(), { extra: slopeText() });
          clearTimeout(timer);
          timer = setTimeout(() => { if (knob.isConnected) commit(); else stop(); }, 300);
        };
        knob.addEventListener("wheel", (event) => {
          event.preventDefault();
          event.stopPropagation();
          if (drag || document.body.classList.contains("profil-recalcul")) return;
          const raw = event.deltaY || event.deltaX;
          accumulated += event.deltaMode === 1 ? raw * 100 / 3 : event.deltaMode === 2 ? raw * 100 : raw;
          const notches = Math.trunc(accumulated / 100);
          accumulated -= notches * 100;
          if (notches) nudge(notches, event.shiftKey);
        }, { passive: false });
        knob.addEventListener("keydown", (event) => {
          if (!["ArrowLeft", "ArrowRight"].includes(event.key) || document.body.classList.contains("profil-recalcul")) return;
          event.preventDefault();
          nudge(event.key === "ArrowRight" ? 1 : -1, event.shiftKey);
        });
        group.append(knob);
      }
    }
    if (group.childNodes.length) svg.append(group);
  }

  /** Travers de la photo sur la carte (piste G5) : GeoJSON (voir Carte.showTravers) de la ligne du travers (de son bout gauche à son
   * bout droit), des deux bords (mesuré : rond plein ; supposé : rond creux), du pied de la chute (rond orange) et du talus (trait rouge), avec en gris le travers voisin qui les porte s'il n'est pas celui de la photo, et, dans le même style, tous les autres travers du profil,
   * dans les couleurs du graphique (variables de thème du CSS). limits : bornes en distance du dessin ([min, max], `cadre.x` de draw), qui
   * donnent au trait la même étendue que le graphique. */
  function mapTrace(profile, limits = null) {
    const all = crossings(profile, limits), main = all.get(0) || [...all.values()][0];
    const [o, p] = profile.repere, css = getComputedStyle(document.documentElement);
    const color = (name) => css.getPropertyValue(name).trim() || "#888888";
    const at = (x) => [o[0] + x * (p[0] - o[0]), o[1] + x * (p[1] - o[1])];  // lon, lat à x m à droite de l'origine
    const feature = (geometry, properties) => ({ type: "Feature", properties, geometry });
    // Sens « le long » (le_long > 0) : le quart de tour de la droite du travers, dans le sens de la photo (avant) ou le contraire
    const k = 111320, c = Math.cos(o[1] * Math.PI / 180), [ux, uy] = [(p[0] - o[0]) * c * k, (p[1] - o[1]) * k];
    const sens = profile.avant === false ? -1 : 1;
    const shift = (x, along) => {  // lon, lat à x m à droite de l'origine, sur le travers à along m
      const [lon, lat] = at(x);
      return [lon + sens * along * -uy / (c * k * Math.hypot(ux, uy)), lat + sens * along * ux / (k * Math.hypot(ux, uy))];
    };
    const out = [], seen = new Set();
    const [x0, x1] = [main.points[0][0], main.points.at(-1)[0]];
    out.push(feature({ type: "LineString", coordinates: [at(x0), at(x1)] }, { role: "travers", couleur: color("--sol"), fond: color("--fond") }));
    for (const side of ["gauche", "droit"]) {
      const b = main.bords[side], sign = side === "gauche" ? -1 : 1, r = profile.resultats?.[side];
      if (!b || !r) continue;
      // chute et talus : sur le travers où ils ont été mesurés (celui de la photo, ou un voisin à along m, tracé en gris comme sur le graphique)
      const onto = (along, x) => (along === 0 ? at(x) : shift(x, along));
      for (const along of [r.chute[3], r.devers?.[2]]) {
        const tr = all.get(along);
        if (!tr || tr === main || seen.has(along)) continue;
        seen.add(along);
        out.push(feature({ type: "LineString", coordinates: [onto(along, tr.points[0][0]), onto(along, tr.points.at(-1)[0])] },
          { role: "voisin", couleur: color("--discret"), fond: color("--fond") }));
      }
      const t = all.get(r.chute[3]) || main, bc = t.bords[side].x;
      out.push(feature({ type: "Point", coordinates: onto(t.along, bc + sign * r.chute[1]) }, { role: "chute", couleur: color("--chute"), fond: color("--fond") }));
      if (r.devers) {
        const td = all.get(r.devers[2]) || main, bd = td.bords[side].x;
        out.push(feature({ type: "LineString", coordinates: [onto(td.along, bd + sign * r.devers[1]), onto(td.along, bd + sign * r.devers[3])] },
          { role: "devers", couleur: color("--devers"), fond: color("--fond") }));  // le talus entier, même en deux parties
      }
    }
    // Les autres travers du profil (sans chute ni dévers retenus) : tous sur la carte, dans le même style que le voisin (rôle « voisin », trait plein gris)
    for (const [along, tr] of all) {
      if (tr === main || seen.has(along)) continue;
      const [a0, a1] = [tr.points[0][0], tr.points.at(-1)[0]];
      out.push(feature({ type: "LineString", coordinates: [shift(a0, along), shift(a1, along)] },
        { role: "voisin", couleur: color("--discret"), fond: color("--fond") }));
    }
    return { type: "FeatureCollection", features: out };
  }

  /** Bords du travers de la photo pour les recaler sur la carte (src/reglages.js) : repère du profil (origine et point à 1 m à droite,
   * [lon, lat]), position x de chaque bord (m, < 0 à gauche), distance maximale lue de chaque côté (m depuis l'origine), côtés
   * déjà recalés, et couleur du curseur. null sans bord. */
  function recalage(profile) {
    const main = crossings(profile).get(0) || [...crossings(profile).values()][0];
    if (!main || !profile.repere || !Object.keys(main.bords).length) return null;
    const reach = {};
    for (const p of profile.profils) {
      if (p.le_long === main.along && p.points.length) reach[p.cote] = Math.max(...p.points.map(([o]) => o));
    }
    return { repere: profile.repere, x: Object.fromEntries(Object.entries(main.bords).map(([side, b]) => [side, b.x])), portee: reach,
      manuel: Object.entries(main.bords).filter(([, b]) => b.manuel).map(([side]) => side), couleur: getComputedStyle(document.documentElement)
        .getPropertyValue("--bord-main").trim() || "#00b8d4",
      // accotements : largeur depuis le bord (m), côtés recalés à la main, couleur du curseur
      largeur: Object.fromEntries(Object.keys(main.bords).map((side) => [side, profile.accotements?.[side]?.largeur ?? ACCOTEMENT_DEFAUT])),
      accotementManuel: Object.keys(main.bords).filter((side) => profile.accotements?.[side]?.manuel),
      couleurAccotement: getComputedStyle(document.documentElement).getPropertyValue("--accotement").trim() || "#1e8e3e" };
  }

  const TALUS_ECART = 0.10;  // m : écart minimal entre le haut et le pied d'un talus recalé (App.TALUS_MANUAL_MIN)

  /** Position (m, < 0 à gauche) de l'accotement de chaque côté de rec (Profil.recalage) : le bord, plus sa largeur vers l'extérieur. */
  function accotementsX(rec) {
    return Object.fromEntries(Object.keys(rec.x).map((side) => [side, Math.round((rec.x[side] + (side === "gauche" ? -1 : 1) * rec.largeur[side]) * 100) / 100]));
  }

  /** Largeur (m, au centimètre) de l'accotement `side` s'il est lâché en x : du bord vers l'extérieur, d'au moins ACCOTEMENT_MIN m,
   * et dans le terrain lu (rec.portee). Pas d'aimant. */
  function largeurAccotement(rec, side, x) {
    const left = side === "gauche", reach = rec.portee[side] ?? 50, room = Math.max(ACCOTEMENT_MIN, reach - Math.abs(rec.x[side]));
    const raw = left ? rec.x[side] - x : x - rec.x[side];
    return Math.round(Math.min(room, Math.max(ACCOTEMENT_MIN, raw)) * 100) / 100;
  }

  /** Position permise la plus proche de x pour l'accotement `side` (voir largeurAccotement). */
  function limiteAccotement(rec, side, x) {
    return Math.round((rec.x[side] + (side === "gauche" ? -1 : 1) * largeurAccotement(rec, side, x)) * 100) / 100;
  }

  const BORDS_ECART = 0.10;  // m : écart minimal entre les deux bords (même valeur que App.MANUAL_GAP)

  /** Position permise la plus proche de x (m, < 0 à gauche) pour le bord `side` de rec (Profil.recalage), au centimètre : dans le
   * terrain lu (jusqu'à rec.portee), de son côté de l'origine, et à BORDS_ECART m au moins de l'autre bord. Pas d'aimant :
   * rien d'autre ne la déplace. */
  function limiteBord(rec, side, x) {
    const left = side === "gauche", otherX = rec.x[left ? "droit" : "gauche"], dist = left ? -x : x;
    const least = otherX === undefined ? 0 : Math.max(0, BORDS_ECART - Math.abs(otherX));
    const kept = Math.min(rec.portee[left ? "gauche" : "droit"] ?? 50, Math.max(dist, least));
    return Math.round((left ? -kept : kept) * 100) / 100;
  }

  return { draw, png, pdf, mapTrace, recalage, limiteBord, accotementsX, largeurAccotement, limiteAccotement, etiquettes: ETIQ, cassure };
})();

export { Profil };
