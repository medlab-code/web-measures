// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Export PNG et PDF A4 paysage des graphiques de profil (src/profil.js, src/profil-long.js).

import { Pdf } from "./pdf.js";

const W = 760;

/** svg sans trace du survol (réticule, mise en évidence), rendu : pour le PNG et le PDF (avant la copie, pour que les styles
 * calculés ne gardent rien du survol). */
const sansSurvol = (node) => {
  node.querySelector("g.reticule")?.remove();
  node.querySelectorAll(".survol").forEach((n) => n.classList.remove("survol"));
  return node;
};

/** Image PNG (Blob) du graphique svg affiché, avec son titre et sa légende legend (élément rendu par draw, dans
 * la page) : styles calculés recopiés (le CSS de la page n'entre pas dans une image SVG), couleurs et graisses
 * de la légende reprises, sur le fond de la fenêtre, en double résolution. */
// long : profil en long (drawLong), sous le graphique ; absent si null
async function png(svg, title, legend, long = null) {
  const w = window, scale = 2;
  const props = ["fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "paint-order",
    "opacity", "stroke-opacity", "font-size", "font-weight", "font-family"];
  const raster = async (source) => {  // image du SVG affiché, styles calculés recopiés, à sa taille (viewBox) × scale
    const copy = sansSurvol(source).cloneNode(true), [, , vw, vh] = source.getAttribute("viewBox").split(" ").map(Number);
    const nodes = [source, ...source.querySelectorAll("*")], copies = [copy, ...copy.querySelectorAll("*")];
    nodes.forEach((node, k) => {
      const style = w.getComputedStyle(node);
      copies[k].setAttribute("style", props.map((p) => `${p}:${style.getPropertyValue(p)}`).join(";"));
    });
    copy.querySelector("g.poignees-talus")?.remove();  // poignées de recalage : pas dans l'image
    copy.setAttribute("width", vw * scale);
    copy.setAttribute("height", vh * scale);
    const image = new Image();
    image.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
    await image.decode();
    return { image, height: vh * scale };
  };
  const main = await raster(svg), below = long ? await raster(long) : null;
  const box = w.getComputedStyle(svg.closest("dialog") || document.body), font = w.getComputedStyle(svg).fontFamily;
  const pad = 16 * scale, width = W * scale, head = 40 * scale;
  const top = head + main.height + (below ? 8 * scale + below.height : 0) + 6 * scale;
  // Légende : lignes (puces, paragraphes) coupées à la largeur de l'image, mot à mot, chaque mot à son style
  const g = document.createElement("canvas").getContext("2d"), placed = [];
  let y = top;
  for (const row of legend.querySelectorAll("li, p")) {
    const bullet = row.tagName === "LI", indent = pad + (bullet ? 16 * scale : 0), rowStyle = w.getComputedStyle(row);
    const size = parseFloat(rowStyle.fontSize) * scale, line = size * 1.4;
    y += line + (!bullet && row.previousElementSibling?.tagName === "UL" ? 8 * scale : 0);  // écart puces / lecture
    if (bullet) placed.push({ text: "•", x: pad + 4 * scale, y, font: `${size}px ${font}`, color: rowStyle.color });
    let x = indent;
    for (const node of row.childNodes) {
      const style = node.nodeType === 1 ? w.getComputedStyle(node) : rowStyle;
      const fontOf = `${style.fontWeight} ${size}px ${font}`;
      g.font = fontOf;
      for (const word of node.textContent.split(/( +)/)) {
        if (!word) continue;
        const width_ = g.measureText(word).width;
        if (word.trim() && x > indent && x + width_ > width - pad) { y += line; x = indent; }
        if (!word.trim() && x === indent) continue;  // pas d'espace en début de ligne
        placed.push({ text: word, x, y, font: fontOf, color: style.color });
        x += width_;
      }
    }
  }
  g.canvas.width = width;
  g.canvas.height = y + pad;
  g.fillStyle = box.backgroundColor;
  g.fillRect(0, 0, g.canvas.width, g.canvas.height);
  g.fillStyle = box.color;
  g.font = `500 ${18 * scale}px ${font}`;
  g.fillText(title, pad, 28 * scale);
  g.drawImage(main.image, 0, head);
  if (below) g.drawImage(below.image, 0, head + main.height + 8 * scale);
  for (const { text, x, y: at, font: f, color } of placed) {
    g.font = f;
    g.fillStyle = color;
    g.fillText(text, x, at);
  }
  return new Promise((resolve) => g.canvas.toBlob(resolve, "image/png"));
}

// Mise en page du PDF (A4 paysage, mm) : marges de la feuille, largeur utile, graphique et légende de la 1re page
const PDF_PAGE = { w: 297, h: 210, left: 11, top: 9, bottom: 7, column: 7, footer: 5.6 };
const PDF_QR = Pdf.QR_MM, PDF_QR_GAP = 2;  // QR code vers la photo, sous la dernière légende : côté FIXE (mm), celui des fiches (Pdf.QR_MM), et marge (au-dessus du filet du bas et sous la légende)
const PDF_TEXT = "#1c1c1c", PDF_ORANGE = "#e65100";

/** Lignes de légende du PDF (rows : éléments li et p) en éléments à poser : mots (police, couleur d'après les styles
 * calculés en thème clair) et symboles (svg). */
function legendSpecs(rows) {
  return Pdf.inLight(() => rows.map((row) => {
    const bullet = row.tagName === "LI", own = getComputedStyle(row), items = [];
    const add = (text, style) => {
      for (const word of Pdf.clean(text).split(/( +)/)) {
        if (word) items.push({ text: word, weight: style.fontWeight, italic: style.fontStyle === "italic", color: style.color });
      }
    };
    for (const node of row.childNodes) {
      if (node.nodeType === 3) add(node.textContent, own);
      else if (node.nodeName.toLowerCase() === "svg") items.push({ symbol: node });
      else if (node.nodeType === 1) add(node.textContent, getComputedStyle(node));
    }
    return { bullet, items, afterList: !bullet && row.previousElementSibling?.tagName === "UL" };
  }));
}

/** Pose des specs (legendSpecs) en colonnes de largeur width à la taille size (px) : lignes coupées mot à mot, rien dessiné.
 * Rend { rows: [{ lines, height, bullet }], height de chaque colonne si coupée en columns }. */
function legendLayout(doc, specs, { width, size, columns = 1 }) {
  const fs = size * Pdf.MM, lh = fs * 1.35, indent = 1.1 * fs, gap = columns > 1 ? 0.8 : 1;
  const rows = specs.map((spec) => {
    const lines = [[]], start = spec.bullet ? indent : 0;
    let x = start;
    for (const item of spec.items) {
      let w;
      if (item.symbol) w = 22 * (size / 14) * Pdf.MM + 0.4 * fs;
      else {
        Pdf.font(doc, { weight: item.weight, italic: item.italic, size });
        w = doc.getTextWidth(item.text);
      }
      const blank = !item.symbol && !item.text.trim();
      if (!blank && x > start && x + w > width) {
        lines.push([]);
        x = start;
      }
      if (blank && x === start) continue;  // pas d'espace en début de ligne
      lines.at(-1).push({ ...item, x, w });
      x += w;
    }
    const top = spec.afterList ? 1 : 0;  // écart entre les puces et la lecture
    return { lines, bullet: spec.bullet, top, height: lines.length * lh + (spec.bullet ? 0.8 : gap) + top };
  });
  const total = rows.reduce((s, r) => s + r.height, 0);
  let split = rows.length, best = Infinity, head = 0;
  if (columns > 1) {
    for (let i = 0; i <= rows.length; head += rows[i]?.height || 0, i++) {  // coupure qui équilibre le mieux les deux colonnes
      const worse = Math.max(head, total - head);
      if (worse < best) [best, split] = [worse, i];
    }
  }
  const first = rows.slice(0, split), second = rows.slice(split);
  const sum = (list) => list.reduce((s, r) => s + r.height, 0);
  return { columns: columns > 1 ? [first, second] : [rows], height: columns > 1 ? Math.max(sum(first), sum(second)) : total, fs, lh, indent };
}

/** Dessine la mise en page legendLayout, colonnes de largeur width à partir de (x, y) (mm). */
async function legendDraw(doc, layout, { x, y, width, column, size }) {
  const { fs, lh, indent } = layout;
  for (const [c, rows] of layout.columns.entries()) {
    let top = y;
    const left = x + c * (width + column);
    for (const row of rows) {
      top += row.top;
      for (const line of row.lines) {
        const base = top + (lh - 1.21 * fs) / 2 + 0.97 * fs;
        for (const item of line) {
          if (item.symbol) {
            const wSym = 22 * (size / 14) * Pdf.MM, hSym = 10 * (size / 14) * Pdf.MM;
            await Pdf.svg(doc, item.symbol, { x: left + item.x, y: base - 0.28 * fs - hSym / 2, width: wSym, height: hSym });
            continue;
          }
          Pdf.font(doc, { weight: item.weight, italic: item.italic, size });
          doc.setTextColor(...Pdf.rgb(item.color));
          doc.text(item.text, left + item.x, base);
        }
        if (row.bullet && line === row.lines[0]) {
          doc.setFillColor(...Pdf.rgb(PDF_TEXT));
          doc.circle(left + indent - 0.55 * fs, base - 0.3 * fs, 0.11 * fs, "F");
        }
        top += lh;
      }
      top += row.bullet ? 0.8 : row.lines.length ? 0.8 : 0;
    }
  }
}

/** PDF A4 paysage (Blob) du profil : 1re page, graphique svg en vectoriel et légende legend en petits caractères sur deux
 * colonnes ; 2e page, profil en long (long, ou null : pas de 2e page). En-tête : place (HTML du lieu, comme l'encart de la
 * visionneuse : route, PR, commune ; les <b> en demi-gras) ; pied : sources, photo, date d'édition (edited). Thème clair,
 * police Inter intégrée (Pdf). Le graphique est resserré, puis la légende, jusqu'à tenir sur la page. */
async function pdf(svg, legend, long, { photo = "", place = "", edited = "", link = "" } = {}) {
  sansSurvol(svg);  // ni réticule ni mise en évidence du survol dans le PDF (avant les styles calculés)
  if (long) sansSurvol(long);
  const doc = await Pdf.create(), P = PDF_PAGE, width = P.w - 2 * P.left, MM = Pdf.MM;
  const qr = link ? await Pdf.qr(link) : null, foot = P.footer;
  const hold = document.createElement("div");
  hold.innerHTML = place;
  const runs = [...hold.childNodes].map((n) => ({ text: Pdf.clean(n.textContent), bold: n.nodeName === "B" })).filter((r) => r.text);
  const longRows = [...legend.querySelectorAll(".legende-long")].flatMap((n) => (n.matches("li, p") ? [n] : [...n.querySelectorAll("li, p")]));
  const rows = [...legend.querySelectorAll("li, p")].filter((n) => !n.closest(".legende-long"));
  const specs = legendSpecs(rows), longSpecs = legendSpecs(longRows);
  const ruleOf = (title) => {  // en-tête : titre, lieu, date d'édition, filet orange ; rend l'ordonnée du dessous
    doc.setTextColor(...Pdf.rgb(PDF_TEXT));
    Pdf.font(doc, { weight: 700, size: 20 });
    let base = P.top + 18 * MM;
    doc.text(title, P.left, base);
    if (runs.length) {
      base += 20 * MM;
      let size = 14, total = 0;
      const dateWidth = 45;  // la date d'édition garde sa place
      for (; size >= 9; size -= 0.5) {  // lieu trop long : plus petit plutôt que coupé
        total = runs.reduce((s, r) => (Pdf.font(doc, { weight: r.bold ? 600 : 400, size }), s + doc.getTextWidth(r.text)), 0);
        if (total <= width - dateWidth) break;
      }
      let x = P.left;
      for (const r of runs) {
        Pdf.font(doc, { weight: r.bold ? 600 : 400, size });
        doc.setTextColor(...Pdf.rgb(r.bold ? PDF_TEXT : "#444444"));
        doc.text(r.text, x, base);
        x += doc.getTextWidth(r.text);
      }
    }
    Pdf.font(doc, { size: 11 });
    doc.setTextColor(...Pdf.rgb("#555555"));
    doc.text(edited, P.left + width, base, { align: "right" });
    const rule = base + 4 * MM + 2.5;
    doc.setDrawColor(...Pdf.rgb(PDF_ORANGE));
    doc.setLineWidth(2.5 * MM);
    doc.line(P.left, rule, P.left + width, rule);
    return rule + 1.25 * MM;
  };
  const footer = () => {
    const top = P.h - P.bottom - foot;
    doc.setDrawColor(...Pdf.rgb("#dddddd"));
    doc.setLineWidth(1 * MM);
    doc.line(P.left, top, P.left + width, top);
    Pdf.font(doc, { size: 8 });
    doc.setTextColor(...Pdf.rgb("#666666"));
    const base = top + 2 + 0.97 * 8 * MM + 0.1;
    doc.text(Pdf.clean("Mesures Panoramax — terrain IGN (MNT LiDAR HD ou RGE ALTI), tronçons BD TOPO"), P.left, base);
    if (photo) doc.text(`Photo Panoramax ${photo}`, P.left + width, base, { align: "right" });
    return top;
  };
  /** QR code vers la photo : carré de PDF_QR mm collé à la marge droite, posé à PDF_QR_GAP mm au-dessus du filet du bas ; à sa gauche, l'adresse
   * en texte (taille et couleur du pied des fiches), lien cliquable. */
  let qrSide = 0;
  const drawQrAbove = (footTop) => {
    if (!qr) return;
    const top = footTop - PDF_QR_GAP - PDF_QR, x = P.left + width - PDF_QR;
    Pdf.drawQr(doc, qr, x, top, PDF_QR);
    qrSide = PDF_QR;
    Pdf.font(doc, { size: 11.5 });
    doc.setTextColor(...Pdf.rgb("#1a56c4"));
    const w = doc.getTextWidth(link), lh = 11.5 * 1.21 * MM, y = top + (PDF_QR - lh) / 2;
    doc.text(link, x - 4, y + 0.969 * 11.5 * MM, { align: "right" });
    doc.link(x - 4 - w, y, w, lh, { url: link });
  };
  const qrRoom = qr ? PDF_QR + 2 * PDF_QR_GAP : 0;  // place à garder sous la dernière légende
  const fitBox = (node, maxHeight) => {  // rectangle du svg dans sa boîte (largeur utile, hauteur au plus maxHeight), centré
    const [, , vw, vh] = node.getAttribute("viewBox").split(/[ ,]+/).map(Number);
    const k = Math.min(width / vw, maxHeight / vh);
    return { width: vw * k, height: vh * k, x: P.left + (width - vw * k) / 2 };
  };
  const remove = ["g.poignees-talus", "g.reticule"];
  // 1re page
  const below = ruleOf("Profil en travers") + 2.5;
  const footTop = P.h - P.bottom - foot, colWidth = (width - P.column) / 2;
  let h = 125, size = 8.5, layout;
  const place1 = () => {
    const box = fitBox(svg, h), room = footTop - 1 - (below + box.height + 2.5) - (long ? 0 : qrRoom);  // sans 2e page, le QR est sous cette légende
    layout = legendLayout(doc, specs, { width: colWidth, size, columns: 2 });
    return { box, over: layout.height > room };
  };
  while (place1().over && h > 70) h -= 5;
  while (place1().over && size > 6) size -= 0.5;
  const { box } = place1();
  await Pdf.svg(doc, svg, { ...box, y: below, remove });
  await legendDraw(doc, layout, { x: P.left, y: below + box.height + 2.5, width: colWidth, column: P.column, size });
  if (!long) drawQrAbove(footTop);
  footer();
  // 2e page : profil en long et sa légende centrés dans la place au-dessus du QR code (en haut si elle est juste) ; graphique réduit si besoin
  if (long) {
    doc.addPage("a4", "landscape");
    const start = ruleOf("Profil en long") + 2.5, end = footTop - qrRoom;
    let longH = 150, longBox, longSize = 10, longLayout;
    const fitLong = () => {
      longBox = fitBox(long, longH);
      longLayout = legendLayout(doc, longSpecs, { width, size: longSize, columns: 1 });
      return longBox.height + 3 + longLayout.height > end - start;
    };
    while (fitLong() && longH > 60) longH -= 5;
    while (fitLong() && longSize > 6) longSize -= 0.5;
    const y0 = start + Math.max(0, (end - start - (longBox.height + 3 + longLayout.height)) / 2);
    await Pdf.svg(doc, long, { ...longBox, y: y0, remove });
    await legendDraw(doc, longLayout, { x: P.left, y: y0 + longBox.height + 3, width, column: 0, size: longSize });
    drawQrAbove(footTop);
    footer();
  }
  const blob = doc.output("blob");
  blob.qrMm = qrSide;  // côté du QR code dessiné (mm), 0 sans lui : lu par l'essai
  return blob;
}

export { pdf, png };
