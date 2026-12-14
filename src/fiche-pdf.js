// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Mise en page des fiches PDF (point de référence, objet de la couche) : A4 portrait, dessinée avec jsPDF (src/pdf.js),
// sans fenêtre ni boîte d'impression. Un seul document contient une ou plusieurs fiches (celles de tous les objets).
// Les mesures de mise en page sont en pixels CSS (comme la feuille de style de l'ancienne page d'impression : tailles,
// marges, couleurs et graisses reprises telles quelles), converties en millimètres au dessin.
//
// Une fiche (modèle, rendu par buildFiche de src/fiche.js) :
//   { titre, sousTitre, date, lieu: [{ text, bold }], position, photo (data: JPEG), carte (data: JPEG ou null), fond,
//     sections: [{ titre, tableau: { colonnes, lignes } | liste: [texte] }], pied: { photo, legende, instance, lien },
//     qr: matrice de modules (tableau de tableaux de booléens) ou null }
// Tableau : colonnes [{ titre, droite, sansCoupure, gras }], lignes [{ type: "point" | "mesure" | "", cellules: [texte] }].
// Une fiche trop haute continue sur la page suivante sous le même en-tête (« (suite) »), tableau compris avec ses
// en-têtes de colonnes, jamais une ligne seule d'un côté de la coupure.

import { Pdf } from "./pdf.js";

const FichePdf = (() => {
  const U = Pdf.MM;  // millimètres par pixel
  const PAGE = { width: 210 / U, height: 297 / U, left: 12.7 / U, top: 11.6 / U };
  PAGE.right = PAGE.width - PAGE.left;
  PAGE.bottom = PAGE.height - PAGE.top;
  PAGE.inner = PAGE.right - PAGE.left;
  const INK = "#1c1c1c", GREY = "#444444", MUTED = "#555555", ORANGE = "#e65100", RULE = "#c8c8c8", SHADE = "#f5f5f3", BLUE = "#1a56c4";
  const LINE = 1.21;  // interligne normal d'Inter
  const MAP = { width: 230, height: 300 }, GAP = 18, QR = Pdf.QR_PX, MAX_PAGES = 10;

  const clean = (s) => Pdf.clean(String(s ?? ""));
  const baseline = (top, size, lineHeight = size * LINE) => top + (lineHeight - size * LINE) / 2 + size * 0.969;
  const width = (doc, s) => doc.getTextWidth(s) / U;

  function setFont(doc, size, weight = 400, color = INK) {
    Pdf.font(doc, { weight, size });
    doc.setTextColor(...Pdf.rgb(color));
  }

  /** Texte d'une ligne dont le haut est à top (px), aligné à gauche à x, ou à droite, ou centré sur x. */
  function text(doc, s, x, top, size, { weight = 400, color = INK, align = "left", lineHeight = size * LINE } = {}) {
    setFont(doc, size, weight, color);
    const w = align === "left" ? 0 : width(doc, s) / (align === "center" ? 2 : 1);
    doc.text(s, (x - w) * U, baseline(top, size, lineHeight) * U);
  }

  function fill(doc, x, y, w, h, color) {
    doc.setFillColor(...Pdf.rgb(color));
    doc.rect(x * U, y * U, w * U, h * U, "F");
  }

  /** Lignes d'un texte de largeur maxWidth au plus (retours à la ligne gardés, mot trop long coupé ; breakAll : coupé n'importe où). */
  function wrap(doc, s, maxWidth, { size, weight = 400, breakAll = false }) {
    setFont(doc, size, weight);
    const lines = [];
    for (const paragraph of clean(s).split("\n")) {
      let line = "";
      const flush = () => { lines.push(line.trimEnd()); line = ""; };
      for (const word of breakAll ? [...paragraph] : paragraph.match(/\S+\s*|\s+/g) || [""]) {
        if (line && width(doc, (line + word).trimEnd()) > maxWidth) flush();
        if (!breakAll && width(doc, word.trimEnd()) > maxWidth) {
          for (const ch of word) {
            if (line && width(doc, line + ch) > maxWidth) flush();
            line += ch;
          }
        } else line += word;
      }
      lines.push(line.trimEnd());
    }
    return lines;
  }

  /** Lignes de segments [{ text, weight, color }] de largeur maxWidth au plus : [[{ text, weight, color, w }]]. */
  function wrapRuns(doc, runs, maxWidth, size) {
    const lines = [[]];
    let used = 0;
    for (const run of runs) {
      setFont(doc, size, run.weight);
      for (const word of clean(run.text).match(/\S+\s*|\s+/g) || []) {
        const w = width(doc, word), visible = width(doc, word.trimEnd());
        if (used + visible > maxWidth && lines.at(-1).length) {
          lines.push([]);
          used = 0;
        }
        lines.at(-1).push({ text: word, weight: run.weight, color: run.color, w });
        used += w;
      }
    }
    return lines;
  }

  function drawRuns(doc, line, x, top, size, lineHeight) {
    for (const piece of line) {
      text(doc, piece.text, x, top, size, { weight: piece.weight, color: piece.color, lineHeight });
      x += piece.w;
    }
  }

  /** Image JPEG aux coins arrondis (4 px) dans le rectangle donné. */
  function image(doc, data, x, y, w, h) {
    doc.saveGraphicsState();
    doc.roundedRect(x * U, y * U, w * U, h * U, 4 * U, 4 * U, null);
    doc.clip();
    doc.discardPath();
    doc.addImage(data, "JPEG", x * U, y * U, w * U, h * U);
    doc.restoreGraphicsState();
  }

  // En-tête ------------------------------------------------------------------------------------

  /** En-tête (titre, sous-titre, date, filet orange) ; rend l'ordonnée du dessous, intervalle compris. */
  function header(doc, m, suite) {
    const top = PAGE.top, h1 = 26 * LINE, sub = 15 * LINE, inner = h1 + 4 + sub;
    text(doc, "Mesures Panoramax", PAGE.left, top, 26, { weight: 700 });
    text(doc, clean(m.sousTitre) + (suite ? " (suite)" : ""), PAGE.left, top + h1 + 4, 15, { weight: 500, color: GREY });
    text(doc, clean(m.date), PAGE.right, top + (inner - 14 * LINE) / 2, 14, { weight: 500, align: "right" });
    fill(doc, PAGE.left, top + inner + 12, PAGE.inner, 3, ORANGE);
    return top + inner + 12 + 3 + GAP;
  }

  // Tableaux et listes ---------------------------------------------------------------------------

  const TABLE = { size: 12.5, padX: 6, padY: 6, headY: 5 };
  const TITLE_H = 14 * LINE + 8;  // « Résultats » : ligne et marge dessous

  const cellWeight = (column, row) => (column.gras || row.type === "mesure" ? 700 : 400);

  /** Répartition des largeurs de colonnes dans total, sans largeur négative ni division par zéro. */
  function columnWidths(natural, longest, fixed, total) {
    const fixedSum = natural.reduce((s, w, i) => s + (fixed[i] ? w : 0), 0);
    const flex = natural.map((_, i) => i).filter((i) => !fixed[i]);
    const flexNatural = flex.reduce((s, i) => s + natural[i], 0), flexMin = flex.reduce((s, i) => s + longest[i], 0);
    if (fixedSum > total) {
      const need = fixedSum + flexMin;
      const scale = need > 0 ? total / need : 0;
      return natural.map((w, i) => (fixed[i] ? w * scale : longest[i] * scale));
    }
    const free = Math.max(0, total - fixedSum);
    return natural.map((w, i) => {
      if (fixed[i]) return w;
      if (!flex.length || !free) return 0;
      if (flexNatural <= free) return flexNatural > 0 ? w * free / flexNatural : free / flex.length;
      if (free >= flexMin) {
        return flexNatural > flexMin
          ? longest[i] + (free - flexMin) * (w - longest[i]) / (flexNatural - flexMin)
          : longest[i];
      }
      return flexMin > 0 ? longest[i] * free / flexMin : free / flex.length;
    });
  }

  /** Largeurs des colonnes d'un tableau de largeur total (colonnes sans coupure à leur largeur naturelle, les autres
   * se partagent le reste), puis lignes de texte et hauteur de chaque ligne. */
  function layoutTable(doc, table, rows, total) {
    const { size, padX, padY, headY } = TABLE, pad = 2 * padX, columns = table.colonnes;
    const natural = columns.map((column, i) => {
      setFont(doc, size, 500);
      let w = width(doc, clean(column.titre));
      for (const row of rows) {
        setFont(doc, size, cellWeight(column, row));
        for (const part of clean(row.cellules[i]).split("\n")) w = Math.max(w, width(doc, part));
      }
      return w + pad;
    });
    const fixed = columns.map((column, i) => column.sansCoupure && natural[i] <= 0.45 * total);
    const longest = columns.map((column, i) => {  // mot le plus long (coupe minimale d'une colonne qui s'enroule)
      let w = 0;
      for (const row of rows) {
        setFont(doc, size, cellWeight(column, row));
        for (const word of clean(row.cellules[i]).split(/\s+/)) w = Math.max(w, width(doc, word));
      }
      return Math.min(natural[i], w + pad);
    });
    const widths = columnWidths(natural, longest, fixed, total);
    const lineHeight = size * LINE;
    return {
      widths, headHeight: headY + lineHeight + headY + 1.5,
      rows: rows.map((row) => {
        const cells = columns.map((column, i) => wrap(doc, row.cellules[i], widths[i] - pad,
          { size, weight: cellWeight(column, row) }));
        return { cells, type: row.type, height: 2 * padY + Math.max(...cells.map((c) => c.length)) * lineHeight + 1 };
      }),
    };
  }

  function drawTable(doc, table, layout, from, to, x, y) {
    const { size, padX, padY, headY } = TABLE, lineHeight = size * LINE, total = layout.widths.reduce((s, w) => s + w, 0);
    let left = x;
    table.colonnes.forEach((column, i) => {
      const w = layout.widths[i];
      text(doc, clean(column.titre), column.droite ? left + w - padX : left + padX, y + headY, size,
        { weight: 500, align: column.droite ? "right" : "left" });
      left += w;
    });
    y += layout.headHeight;
    fill(doc, x, y - 1.5, total, 1.5, INK);
    for (const row of layout.rows.slice(from, to)) {
      if (row.type === "point") fill(doc, x, y, total, row.height - 1, SHADE);
      left = x;
      table.colonnes.forEach((column, i) => {
        const w = layout.widths[i], weight = cellWeight(column, row);
        row.cells[i].forEach((line, k) => text(doc, line, column.droite ? left + w - padX : left + padX, y + padY + k * lineHeight, size,
          { weight, color: column.gris ? GREY : INK, align: column.droite ? "right" : "left" }));
        left += w;
      });
      fill(doc, x, y + row.height - 1, total, 1, RULE);
      y += row.height;
    }
    return y;
  }

  /** Mesure d'une section (titre, tableau ou liste) de largeur inner : hauteur de l'en-tête et de chaque ligne. */
  function measure(doc, section, inner) {
    if (section.tableau) {
      const layout = layoutTable(doc, section.tableau, section.tableau.lignes, inner);
      return { head: TITLE_H + layout.headHeight, heights: layout.rows.map((r) => r.height), layout };
    }
    const lines = section.liste.map((item) => wrap(doc, item, inner - 18, { size: 12 }));
    return { head: TITLE_H, heights: lines.map((l) => l.length * 18), lines };
  }

  /** Dessin des lignes from…to d'une section à (x, y) ; rend l'ordonnée du dessous. */
  function drawSection(doc, section, measured, from, to, x, y) {
    text(doc, clean(section.titre + (section.suite ? " (suite)" : "")).toUpperCase(), x, y, 14, { weight: 700, color: ORANGE });
    y += TITLE_H;
    if (section.tableau) return drawTable(doc, section.tableau, measured.layout, from, to, x, y);
    measured.lines.slice(from, to).forEach((lines) => {
      doc.setFillColor(...Pdf.rgb(INK));
      doc.circle((x + 8) * U, (y + 9) * U, 1.6 * U, "F");
      lines.forEach((line, k) => text(doc, line, x + 18, y + k * 18, 12, { lineHeight: 18 }));
      y += lines.length * 18;
    });
    return y;
  }

  /** Répartit les sections sur une page de hauteur available : [{ section, from, to }] et ce qui reste pour la page suivante
   * (sections entières ou fin d'une section coupée, marquée « suite »). */
  function split(doc, sections, inner, available) {
    const placed = [], rest = [];
    let used = 0;
    for (const [i, section] of sections.entries()) {
      const m = measure(doc, section, inner), gap = placed.length ? 16 : 0, n = m.heights.length;
      const total = m.head + m.heights.reduce((s, h) => s + h, 0);
      if (used + gap + total <= available) {
        placed.push({ section, from: 0, to: n });
        used += gap + total;
        continue;
      }
      let kept = 0, h = used + gap + m.head;
      while (kept < n && h + m.heights[kept] <= available) h += m.heights[kept++];
      if (n - kept === 1) kept--;  // jamais une ligne seule de l'autre côté
      if (kept < 2) kept = placed.length ? 0 : Math.min(n, 2);  // page vide : au moins de quoi avancer
      if (kept === n) {
        placed.push({ section, from: 0, to: n });
        used += gap + total;
        continue;
      }
      if (kept) {
        placed.push({ section, from: 0, to: kept });
        rest.push({ ...section, suite: true, ...(section.tableau ? { tableau: { ...section.tableau, lignes: section.tableau.lignes.slice(kept) } }
          : { liste: section.liste.slice(kept) }) });
      } else rest.push(section);
      rest.push(...sections.slice(i + 1));
      break;
    }
    return { placed, rest };
  }

  // Page ---------------------------------------------------------------------------------------

  /** Pied de page (filet, photo, légende, instance, lien, QR code) : hauteur, puis dessin à l'ordonnée donnée. */
  function footer(doc, m) {
    const inner = PAGE.inner - (m.qr ? QR + 16 : 0), size = 11.5, lineHeight = size * LINE;
    const first = wrapRuns(doc, [{ text: "Photo ", color: GREY }, { text: m.pied.photo, weight: 500, color: INK },
      { text: ` · ${m.pied.legende} · instance ${m.pied.instance}`, color: GREY }], inner, size);
    const link = wrap(doc, m.pied.lien, inner, { size, breakAll: true });
    const textHeight = (first.length + link.length) * lineHeight + 3, content = Math.max(m.qr ? QR : 0, textHeight);
    return {
      height: 1 + 10 + content,
      draw(top) {
        fill(doc, PAGE.left, top, PAGE.inner, 1, RULE);
        let y = top + 11 + (content - textHeight) / 2;
        for (const line of first) {
          drawRuns(doc, line, PAGE.left, y, size, lineHeight);
          y += lineHeight;
        }
        y += 3;
        for (const line of link) {
          text(doc, line, PAGE.left, y, size, { color: BLUE });
          if (line) {
            setFont(doc, size);
            doc.link(PAGE.left * U, y * U, width(doc, line) * U, lineHeight * U, { url: m.pied.lien });
          }
          y += lineHeight;
        }
        if (m.qr) Pdf.drawQr(doc, m.qr, (PAGE.right - QR) * U, (top + 11 + (content - QR) / 2) * U, QR * U);
      },
    };
  }

  /** Mini-carte (ou son cadre vide) et nom du fond, centrés dans la hauteur donnée à partir de top. */
  function drawMap(doc, m, top, available) {
    const x = PAGE.right - MAP.width;
    setFont(doc, 12, 400, MUTED);
    const caption = wrap(doc, `Fond de carte ${m.fond}`, MAP.width, { size: 12, weight: 400 }), captionHeight = 5 + caption.length * 12 * LINE;
    const y = top + Math.max(0, (available - MAP.height - captionHeight) / 2);
    if (m.carte) image(doc, m.carte, x, y, MAP.width, MAP.height);
    else {
      doc.setDrawColor(...Pdf.rgb("#888888"));
      doc.setLineWidth(1.5 * U);
      doc.setLineDashPattern([3 * U, 3 * U], 0);
      doc.roundedRect(x * U, y * U, MAP.width * U, MAP.height * U, 4 * U, 4 * U, "S");
      doc.setLineDashPattern([], 0);
      const lines = wrap(doc, "Mini-carte indisponible (carte repliée, ou fond illisible)", MAP.width - 16, { size: 12 });
      lines.forEach((line, k) => text(doc, line, x + MAP.width / 2, y + (MAP.height - lines.length * 12 * LINE) / 2 + k * 12 * LINE, 12,
        { color: MUTED, align: "center" }));
    }
    caption.forEach((line, k) => text(doc, line, x + MAP.width / 2, y + MAP.height + 5 + k * 12 * LINE, 12, { color: MUTED, align: "center" }));
  }

  /** Ajoute au document la fiche m (une page, ou plusieurs si elle est trop haute) ; rend le nombre de pages. */
  function drawFiche(doc, m, first) {
    if (!first) doc.addPage();
    let y = header(doc, m, false);
    // Lieu et position
    const placeLines = wrapRuns(doc, m.lieu.map((r) => ({ text: r.text, weight: r.bold ? 700 : 400, color: INK })), PAGE.inner, 16);
    placeLines.forEach((line, k) => drawRuns(doc, line, PAGE.left, y + k * 16 * LINE, 16, 16 * LINE));
    y += placeLines.length * 16 * LINE + 3;
    text(doc, clean(m.position), PAGE.left, y, 13, { color: GREY });
    y += 13 * LINE + GAP;
    // Photo de la mesure
    const photoHeight = PAGE.inner * 356 / 698;
    image(doc, m.photo, PAGE.left, y, PAGE.inner, photoHeight);
    y += photoHeight + GAP;
    // Tableau et méthode à gauche de la mini-carte, jusqu'au pied
    const foot = footer(doc, m), bottom = PAGE.bottom - foot.height - GAP, innerLeft = PAGE.inner - MAP.width - 24;
    let { placed, rest } = split(doc, m.sections, innerLeft, bottom - y);
    drawMap(doc, m, y, bottom - y);
    const draw = (parts, x, top, inner) => {
      let at = top;
      for (const part of parts) {
        const measured = measure(doc, part.section, inner);
        at = drawSection(doc, part.section, measured, part.from, part.to, x, at) + 16;
      }
    };
    draw(placed, PAGE.left, y, innerLeft);
    foot.draw(PAGE.bottom - foot.height);
    let pages = 1;
    while (rest.length && pages < MAX_PAGES) {  // suite : même en-tête, sections seules
      doc.addPage();
      pages++;
      const top = header(doc, m, true);
      ({ placed, rest } = split(doc, rest, PAGE.inner, PAGE.bottom - top));
      draw(placed, PAGE.left, top, PAGE.inner);
    }
    return pages;
  }

  /** Document PDF (Blob) de fiches (modèles décrits en tête de fichier) : une ou plusieurs, à la suite ; titre : celui du document. */
  async function make(fiches, { titre = "Fiche — Mesures Panoramax" } = {}) {
    const doc = await Pdf.create({ orientation: "portrait" });
    doc.setProperties({ title: clean(titre), creator: "Mesures Panoramax" });
    const pages = fiches.map((m, i) => drawFiche(doc, m, i === 0));
    return { blob: doc.output("blob"), pages };
  }

  return { make, columnWidths };
})();

export { FichePdf };
