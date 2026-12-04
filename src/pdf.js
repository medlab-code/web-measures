// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Socle des PDF produits dans la page, sans boîte d'impression : jsPDF (document) et svg2pdf.js (dessins SVG restés
// vectoriels), chargés par CDN (jsDelivr, versions épinglées, builds UMD) seulement à la première demande, avec les
// polices Inter (TTF statiques, `polices/`, licence OFL à côté) ; chaque bibliothèque et chaque police n'est lue qu'une fois.
// Les mesures de mise en page sont en millimètres ; les tailles de police, en pixels CSS (px) comme dans la page.
// L'enregistrement du fichier (boîte « Enregistrer sous » ou téléchargement) est celui de la page (saveAs d'app.js).

const Pdf = (() => {
  const CDN = "https://cdn.jsdelivr.net/npm/";
  const LIBRARIES = [`${CDN}jspdf@4.2.1/dist/jspdf.umd.min.js`, `${CDN}svg2pdf.js@2.9.0/dist/svg2pdf.umd.min.js`];
  // Polices : fichier de polices/, famille jsPDF, style jsPDF. Les graisses 500 et 600 sont des familles à part (jsPDF ne
  // connaît que normal / bold) ; family() choisit la famille d'après la graisse CSS.
  const FONTS = [
    ["Inter-Regular", "Inter", "normal"], ["Inter-Bold", "Inter", "bold"], ["Inter-Italic", "Inter", "italic"],
    ["Inter-Medium", "InterMedium", "normal"], ["Inter-SemiBold", "InterSemiBold", "normal"],
  ];
  const MM = 25.4 / 96;  // millimètres par pixel CSS
  const LIGHT_PROPS = ["fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
    "stroke-linejoin", "stroke-opacity", "opacity", "display", "visibility", "marker-start", "marker-mid", "marker-end",
    "font-size", "font-weight", "font-style", "font-family", "text-anchor", "dominant-baseline", "paint-order"];
  let loading = null;  // promesse { fonts: [{ file, family, style, data }] }, une seule fois

  /** Adresse de polices/<file>.ttf (avec ?v=<commit> en ligne, comme les fichiers Python : balise version-fichiers). */
  function fontUrl(file) {
    const version = document.querySelector('meta[name="version-fichiers"]')?.content;
    return new URL(`../polices/${file}.ttf`, import.meta.url).href + (version ? `?v=${encodeURIComponent(version)}` : "");
  }

  const addScript = (src) => new Promise((resolve, reject) => {
    const script = Object.assign(document.createElement("script"), { src });
    script.addEventListener("load", resolve, { once: true });
    script.addEventListener("error", () => {
      script.remove();
      reject(new Error(`bibliothèque introuvable : ${src}`));
    }, { once: true });
    document.head.append(script);
  });

  const toBase64 = (buffer) => {
    const bytes = new Uint8Array(buffer);
    let text = "";
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(text);
  };

  /** Charge (une fois) les bibliothèques et les polices ; refuse avec un message en français si le réseau manque
   * (un nouvel essai est alors possible). */
  function load() {
    loading ||= (async () => {
      if (!window.jspdf?.jsPDF) await addScript(LIBRARIES[0]);
      if (!window.svg2pdf) await addScript(LIBRARIES[1]);
      const fonts = await Promise.all(FONTS.map(async ([file, family, style]) => {
        const response = await fetch(fontUrl(file));
        if (!response.ok) throw new Error(`police introuvable : ${file} (HTTP ${response.status})`);
        return { file: `${file}.ttf`, family, style, data: toBase64(await response.arrayBuffer()) };
      }));
      return { fonts };
    })().catch((error) => {
      loading = null;
      throw new Error(`Bibliothèques du PDF non chargées (réseau ?) : ${error.message}`);
    });
    return loading;
  }

  /** Nouveau document jsPDF (A4 paysage par défaut, millimètres) avec les polices Inter. */
  async function create({ orientation = "landscape" } = {}) {
    const { fonts } = await load();
    const doc = new window.jspdf.jsPDF({ orientation, unit: "mm", format: "a4", compress: true });
    for (const { file, family, style, data } of fonts) {
      doc.addFileToVFS(file, data);
      doc.addFont(file, family, style);
    }
    return doc;
  }

  /** [famille, style] jsPDF d'une graisse CSS (400, 500, 600, 700) et d'un style italique. */
  function family(weight = 400, italic = false) {
    if (italic) return ["Inter", "italic"];
    const w = Number(weight) || (weight === "bold" ? 700 : 400);
    return w >= 700 ? ["Inter", "bold"] : w >= 600 ? ["InterSemiBold", "normal"] : w >= 500 ? ["InterMedium", "normal"] : ["Inter", "normal"];
  }

  /** Police et taille (px) du texte suivant. */
  function font(doc, { weight = 400, italic = false, size = 12 } = {}) {
    doc.setFont(...family(weight, italic));
    doc.setFontSize(size * 0.75);
  }

  /** [r, g, b] d'une couleur CSS calculée (« rgb(1, 2, 3) » ou « rgba(…) ») ou d'un « #rrggbb ». */
  function rgb(color) {
    const m = /rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/.exec(color);
    if (m) return [Number(m[1]), Number(m[2]), Number(m[3])];
    const h = /^#([0-9a-f]{6})$/i.exec(color);
    return h ? [0, 2, 4].map((i) => parseInt(h[1].slice(i, i + 2), 16)) : [28, 28, 28];
  }

  /** Texte sans les signes que la police n'a pas (⚠ et son espace insécable ; ≈ remplacé par ~). */
  const clean = (text) => text.replace(/⚠️? ?/g, "").replace(/≈/g, "~");

  /** Exécute fn (synchrone) la page forcée en thème clair : les couleurs calculées sont celles de la feuille blanche. */
  function inLight(fn) {
    const root = document.documentElement, saved = root.getAttribute("data-theme");
    root.setAttribute("data-theme", "light");
    try {
      return fn();
    } finally {
      if (saved === null) root.removeAttribute("data-theme");
      else root.setAttribute("data-theme", saved);
    }
  }

  /** Copie de l'élément svg source dont chaque nœud porte ses styles calculés (le CSS de la page n'entre pas dans le PDF)
   * en thème clair, Inter pour tout le texte, liseré des textes (paint-order) refait par une copie dessous, sans les
   * éléments de la liste remove (sélecteurs). Taille de la copie : celle de son viewBox. */
  function styled(source, remove = []) {
    const copy = source.cloneNode(true);
    const nodes = [source, ...source.querySelectorAll("*")], copies = [copy, ...copy.querySelectorAll("*")];
    inLight(() => nodes.forEach((node, k) => {
      const style = getComputedStyle(node), target = copies[k];
      for (const prop of LIGHT_PROPS) {
        let value = style.getPropertyValue(prop);
        if (prop === "font-family") {
          const [fam] = family(style.getPropertyValue("font-weight"), style.getPropertyValue("font-style") === "italic");
          value = fam;
        } else if (prop === "font-weight") {
          value = family(value)[1] === "bold" ? "700" : "400";  // la graisse intermédiaire est dans la famille
        } else if (prop === "font-style") {
          value = value === "italic" ? "italic" : "normal";
        } else if (prop === "stroke-dasharray" || prop === "stroke-width" || prop === "font-size") {
          value = value.replace(/px/g, "");
        }
        if (value) target.style.setProperty(prop, value);
      }
    }));
    for (const selector of remove) copy.querySelectorAll(selector).forEach((node) => node.remove());
    for (const text of [...copy.querySelectorAll("text")]) {
      for (const node of [text, ...text.querySelectorAll("*")]) {
        for (const child of node.childNodes) if (child.nodeType === 3) child.textContent = clean(child.textContent);
      }
      const stroke = text.style.getPropertyValue("stroke");
      if (!stroke || stroke === "none" || !/stroke/.test(text.style.getPropertyValue("paint-order").split(" ")[0])) continue;
      const halo = text.cloneNode(true);  // le liseré d'abord : trait seul, fond de la page, puis le texte par-dessus
      for (const node of [halo, ...halo.querySelectorAll("*")]) {
        node.style.setProperty("fill", stroke);
        node.style.setProperty("fill-opacity", node.style.getPropertyValue("stroke-opacity") || "1");
      }
      for (const node of [text, ...text.querySelectorAll("*")]) node.style.setProperty("stroke", "none");
      text.before(halo);
    }
    const box = (source.getAttribute("viewBox") || "").split(/[ ,]+/).map(Number);
    if (box.length === 4) {
      copy.setAttribute("width", box[2]);
      copy.setAttribute("height", box[3]);
    }
    return copy;
  }

  /** Dessine le svg source (vectoriel) dans le rectangle { x, y, width, height } (mm) de la page courante de doc. */
  async function svg(doc, source, { x, y, width, height, remove = [] }) {
    const copy = styled(source, remove);
    const holder = Object.assign(document.createElement("div"), { inert: true });
    holder.style.cssText = "position:fixed;left:-20000px;top:0;visibility:hidden;pointer-events:none";
    holder.append(copy);  // svg2pdf lit la géométrie du texte dans le document
    document.body.append(holder);
    try {
      await doc.svg(copy, { x, y, width, height });
    } finally {
      holder.remove();
    }
  }

  return { load, create, family, font, rgb, clean, inLight, svg, MM };
})();

export { Pdf };
