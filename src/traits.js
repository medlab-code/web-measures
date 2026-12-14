// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Surcouche des mesures dans la visionneuse, en WebGL : traits (visées des autres photos, droite de mesure,
// verticale, traits des mesures, lignes de la couche importée), croix des points, réticule glissant et
// étiquettes des mesures (valeurs, noms des points). Une toile transparente posée sur la photo, sous les repères
// HTML de la couche importée, redessinée à chaque image de la visionneuse (événement « render »). Les repères
// HTML de la visionneuse étaient replacés un à un à chaque image, et les traits SVG redessinés en entier, même
// hors de l'écran : lent en visée zoomée. Ici, chaque segment est coupé au plan de la caméra puis au cadre de la
// vue avant d'être dessiné : coût indépendant du zoom. Les étiquettes sont des images de texte (toile 2D),
// faites une fois par texte, puis posées comme des rectangles.

const Traits = (() => {
  const NEAR = 0.05;  // devant la caméra (sphère de la photo : rayon 10)
  const MARGIN = 20;  // px hors du cadre gardés (bouts des traits épais)
  const FLOATS = 9;   // par sommet : x, y (px), r, g, b, a, distance le long du trait (px), tiret, blanc
  const FONT = "Inter, system-ui, sans-serif", SIZE = 15;  // étiquettes (comme sur la carte, 25 % plus grandes)
  const GAP = 2;  // px entre deux étiquettes écartées
  const EDGE = 4;  // px entre une étiquette rabattue et le bord de la vue

  const VERTEX = `
    attribute vec2 position; attribute vec4 color; attribute float dist; attribute vec2 dash;
    uniform vec2 size;
    varying vec4 vColor; varying float vDist; varying vec2 vDash;
    void main() {
      vColor = color; vDist = dist; vDash = dash;
      gl_Position = vec4(position.x / size.x * 2.0 - 1.0, 1.0 - position.y / size.y * 2.0, 0.0, 1.0);
    }`;
  const FRAGMENT = `
    precision mediump float;
    varying vec4 vColor; varying float vDist; varying vec2 vDash;
    void main() {
      if (vDash.x > 0.0 && mod(vDist, vDash.x + vDash.y) > vDash.x) discard;
      gl_FragColor = vec4(vColor.rgb * vColor.a, vColor.a);
    }`;
  // Étiquettes : image de texte (alpha prémultiplié) posée sur un rectangle
  const TEX_VERTEX = `
    attribute vec2 position; attribute vec2 uv; uniform vec2 size; varying vec2 vUv;
    void main() {
      vUv = uv;
      gl_Position = vec4(position.x / size.x * 2.0 - 1.0, 1.0 - position.y / size.y * 2.0, 0.0, 1.0);
    }`;
  const TEX_FRAGMENT = `
    precision mediump float;
    uniform sampler2D image; varying vec2 vUv;
    void main() { gl_FragColor = texture2D(image, vUv); }`;

  const BLACK = [0, 0, 0, 0.7], WHITE = [1, 1, 1, 0.85];
  const MAX_IMAGES = 300;
  let psv = null, canvas = null, gl = null, flat = null, textured = null, lastRatio = 0, labelCtx = null;
  let lines = [], crosses = [], ticks = [], labels = [], rects = [];  // ticks : curseurs des hauteurs faites (src/mesure.js)
  let extra = { lines: [], crosses: [], ticks: [], labels: [] };  // secondes couches (setExtra), réunies, indépendantes des mesures
  const layers = new Map();  // nom de couche (« largeur » par défaut ; « hauteur ») -> { lines, crosses, ticks, labels } : chacun écrit sa couche sans effacer celle de l'autre
  const images = new Map();  // texte et style d'une étiquette -> { texture, w, h, pw, ph } (px)
  const enabledAttribs = new Set();
  const quadBuf = new Float32Array(24);
  let flatBuf = new Float32Array(4096), flatLen = 0;

  function pushVertex(x, y, c, d = 0, on = 0, off = 0) {
    if (flatLen + FLOATS > flatBuf.length) {
      const grown = new Float32Array(flatBuf.length * 2);
      grown.set(flatBuf);
      flatBuf = grown;
    }
    flatBuf[flatLen++] = x;
    flatBuf[flatLen++] = y;
    flatBuf[flatLen++] = c[0];
    flatBuf[flatLen++] = c[1];
    flatBuf[flatLen++] = c[2];
    flatBuf[flatLen++] = c[3];
    flatBuf[flatLen++] = d;
    flatBuf[flatLen++] = on;
    flatBuf[flatLen++] = off;
  }

  function clearImages() {
    for (const old of images.values()) gl.deleteTexture(old.texture);
    images.clear();
  }

  const rgba = (color, alpha = 1) => [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255).concat(alpha);

  function compile(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
  }

  /** Programme WebGL : ses attributs [[nom, nombre de flottants]] dans un tampon à lui. */
  function program(vertex, fragment, attributes) {
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl.VERTEX_SHADER, vertex));
    gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fragment));
    gl.linkProgram(p);
    const stride = attributes.reduce((n, [, k]) => n + k, 0);
    return { p, buffer: gl.createBuffer(), size: gl.getUniformLocation(p, "size"), stride,
      attributes: attributes.map(([name, n]) => [gl.getAttribLocation(p, name), n]) };
  }

  function use(prog, data, width, height) {
    gl.useProgram(prog.p);
    gl.bindBuffer(gl.ARRAY_BUFFER, prog.buffer);
    const active = new Set();
    let offset = 0;
    for (const [loc, n] of prog.attributes) {
      active.add(loc);
      if (!enabledAttribs.has(loc)) {
        gl.enableVertexAttribArray(loc);
        enabledAttribs.add(loc);
      }
      gl.vertexAttribPointer(loc, n, gl.FLOAT, false, prog.stride * 4, offset * 4);
      offset += n;
    }
    for (const loc of enabledAttribs) {
      if (!active.has(loc)) {
        gl.disableVertexAttribArray(loc);
        enabledAttribs.delete(loc);
      }
    }
    gl.uniform2f(prog.size, width, height);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
  }

  /** Toile posée sur la photo de la visionneuse viewer (Photo Sphere Viewer), une fois. */
  function attach(viewer) {
    if (psv) return true;
    const photo = viewer.renderer?.renderer?.domElement;
    canvas = document.createElement("canvas");
    canvas.className = "traits";
    gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: true });
    if (!photo || !gl) return false;
    flat = program(VERTEX, FRAGMENT, [["position", 2], ["color", 4], ["dist", 1], ["dash", 2]]);
    textured = program(TEX_VERTEX, TEX_FRAGMENT, [["position", 2], ["uv", 2]]);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    photo.after(canvas);
    psv = viewer;
    psv.addEventListener("render", () => draw());
    // Étiquettes faites avant le chargement de la police : refaites avec elle
    document.fonts?.ready.then(() => { clearImages(); psv.needsUpdate(); });
    return true;
  }

  // Image redressée à l'affichage (src/redresse.js) : les points sont toujours donnés dans le repère de la photo ; frame les
  // ramène dans celui de l'écran (null : aucune rotation), et reframe refait les vecteurs déjà calculés quand la rotation change.
  let frame = null;
  const vector = ([yaw, pitch]) => psv.dataHelper.sphericalCoordsToVector3(frame ? frame({ yaw, pitch }) : { yaw, pitch });

  /** Fonction photo -> écran de la rotation de l'image (voir src/redresse.js), ou null ; les traits déjà posés sont redessinés avec. */
  function setFrame(convert) {
    frame = convert;
    if (!psv) return;
    for (const line of [...lines, ...extra.lines]) line.vectors = line.points.map(vector);
    for (const list of [crosses, ticks, labels, extra.crosses, extra.ticks, extra.labels]) for (const item of list) item.vector = vector(item.at);
    for (const tick of [...ticks, ...extra.ticks]) if (tick.across) tick.acrossVector = vector(tick.across);
    psv.needsUpdate();
  }

  /**
   * Surcouche à dessiner. list : traits [{points: [[yaw, pitch]] (radians, repère de la photo), color: "#rrggbb",
   * width: px, dash: [trait, blanc] en px ou null, couche : ligne de la couche importée}]. marks.crosses : croix [{at:
   * [yaw, pitch], color, ring (cercle de la croix choisie, couleur ou null), visee}] ; marks.labels :
   * étiquettes [{at, type ("mesure", "fin" : au point d'arrivée, ouverte par le nom du point, ou "nom"), place
   * ("dessus", "cote", "dessous", "left", "right", "above", "below"), text, chip (nom du point, étiquette « fin »),
   * provisional}] ; marks.ticks : curseurs, comme ceux de setExtra (hauteurs faites, dans le style de la droite à curseurs).
   * Redessinés à l'image suivante.
   */
  const prepCross = (c) => ({ ...c, vector: vector(c.at), colorRgba: rgba(c.color), ringRgba: c.ring ? rgba(c.ring) : null });
  const prepTick = (c) => ({
    ...c, vector: vector(c.at), acrossVector: c.across ? vector(c.across) : null,
    colorRgba: rgba(c.color), edgeRgba: c.edge ? rgba(c.edge) : null,
    dotRgba: c.dot ? rgba(c.dotColor || "#ffffff") : null,
  });

  function set(list, marks = {}) {
    if (!psv) return;
    lines = list.map((line) => ({ ...line, rgba: rgba(line.color), vectors: line.points.map(vector) }));
    crosses = (marks.crosses || []).map(prepCross);
    ticks = (marks.ticks || []).map(prepTick);
    labels = (marks.labels || []).map((l) => ({ ...l, vector: vector(l.at) }));
    psv.needsUpdate();
  }

  /**
   * Secondes couches, que les mesures (set) n'écrasent pas : « Largeur dans la visionneuse » (src/largeur.js, couche « largeur » par défaut) et
   * le curseur de la hauteur (src/hauteur-curseur.js, couche « hauteur » : name en second argument ; sans effet sur l'autre couche). Mêmes formes que set :
   * lines [{points, color, width}], crosses [{at, color}], labels [{at, type, place, text, lift (px : étiquette
   * remontée ; flip : si elle sortirait de la vue, elle passe de l'autre côté du point (place inversée), à flipLift px (signé comme lift, par défaut -lift))}] ; ticks : petits traits verticaux d'écran, de longueur constante en px, centrés sur le point
   * [{at, color, width (px), length (px), edge (couleur du liseré, facultatif : sans lui, pas de liseré), up (facultatif : seule la moitié haute, length / 2 au-dessus du point), dot (facultatif : rayon en px d'un point blanc posé sur le point, dessiné après tous les traits), across (facultatif : [yaw, pitch] d'un second point ; le trait est alors horizontal à l'écran par rapport à la droite point -> across, c'est-à-dire perpendiculaire à elle, centré sur le point, quel que soit son sens à l'écran)}] ; une ligne peut avoir alpha (0 à 1) et
   * dash [trait, blanc] (tirets fixes). Dans les captures (largeur dans la visionneuse comprise). Sans argument : couche vidée. Prévient la page
   * (événement « annotations-changed » sur document) : le bouton « Avec annotations » se recalcule.
   */
  function setExtra(layer = {}, name = "largeur") {
    if (!psv) return;
    layers.set(name, {
      lines: (layer.lines || []).map((line) => ({ ...line, extra: true, rgba: rgba(line.color, line.alpha ?? 1), vectors: line.points.map(vector) })),
      crosses: (layer.crosses || []).map(prepCross),
      ticks: (layer.ticks || []).map(prepTick),
      labels: (layer.labels || []).map((l) => ({ ...l, vector: vector(l.at) })),
    });
    extra = { lines: [], crosses: [], ticks: [], labels: [] };
    for (const part of layers.values()) for (const key of Object.keys(extra)) extra[key].push(...part[key]);
    psv.needsUpdate();
    document.dispatchEvent(new Event("annotations-changed"));
  }

  /** Quelque chose dans la seconde couche (droite et étiquette de la largeur dans la visionneuse) : une capture annotée a de quoi montrer. */
  const hasExtra = () => Boolean(extra.lines.length || extra.crosses.length || extra.labels.length);

  /** Segment (a, b) en px coupé au cadre élargi [lo, hi] (Liang-Barsky) : [t0, t1] gardés, ou null. */
  function clip(ax, ay, bx, by, lo, hiX, hiY) {
    let t0 = 0, t1 = 1;
    const dx = bx - ax, dy = by - ay;
    for (const [p, q] of [[-dx, ax - lo], [dx, hiX - ax], [-dy, ay - lo], [dy, hiY - ay]]) {
      if (p === 0) {
        if (q < 0) return null;
      } else {
        const r = q / p;
        if (p < 0) t0 = Math.max(t0, r);
        else t1 = Math.min(t1, r);
        if (t0 > t1) return null;
      }
    }
    return [t0, t1];
  }

  /** Image d'une étiquette (pilule, nom du point en pastille ronde pour une « fin ») : { texture, w, h, pw, ph } en px. */
  function image(label) {
    const key = `${label.type}|${label.chip || ""}|${label.provisional ? 1 : 0}|${label.text}`;
    let found = images.get(key);
    if (found) {
      // Ordre d'usage récent (LRU) : la purge en fin de dessin n'efface que les anciennes étiquettes
      images.delete(key);
      images.set(key, found);
      return found;
    }
    const ratio = window.devicePixelRatio || 1, font = `600 ${SIZE}px ${FONT}`;
    const g = (labelCtx ||= document.createElement("canvas").getContext("2d"));
    g.font = font;
    const textW = g.measureText(label.text).width, rawH = SIZE * 1.4 + 4.8;
    const chipW = label.chip ? Math.max(SIZE * 1.35, g.measureText(label.chip).width + 0.6 * SIZE) : 0;
    const padLeft = label.chip ? 4 : 0.7 * SIZE, padRight = 0.7 * SIZE;
    const rawW = padLeft + (chipW ? chipW + 0.45 * SIZE : 0) + textW + padRight;
    // Taille entière en pixels physiques, et taille CSS exacte correspondante : un texel = un pixel écran
    const pw = Math.ceil(rawW * ratio), ph = Math.ceil(rawH * ratio);
    const w = pw / ratio, h = ph / ratio;
    g.canvas.width = pw;
    g.canvas.height = ph;
    g.scale(ratio, ratio);
    const pill = (x, y, width, height, color) => {
      g.fillStyle = color;
      g.beginPath();
      g.roundRect(x, y, width, height, height / 2);
      g.fill();
    };
    const grey = "rgba(95, 99, 104, 0.92)";
    pill(0, 0, w, h, label.type === "nom" ? (label.provisional ? grey : "rgba(142, 27, 27, 0.92)") : "rgba(24, 25, 28, 0.82)");
    g.font = font;
    g.textBaseline = "middle";
    g.fillStyle = "#ffffff";
    let x = padLeft;
    if (chipW) {
      pill(x, 3, chipW, h - 6, label.provisional ? "rgba(95, 99, 104, 0.95)" : "rgba(142, 27, 27, 0.95)");
      g.fillStyle = "#ffffff";
      g.textAlign = "center";
      g.fillText(label.chip, x + chipW / 2, h / 2 + 0.5);
      g.textAlign = "left";
      x += chipW + 0.45 * SIZE;
    }
    g.fillText(label.text, x, h / 2 + 0.5);
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, g.canvas);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
      [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    found = { texture, w, h, pw, ph };
    images.set(key, found);
    return found;
  }

  /** Trait d'écran (px), plein : deux triangles (6 sommets x, y, couleur, 0, 0, 0) ajoutés au tampon. */
  function segment(ax, ay, bx, by, width_, color) {
    const length = Math.hypot(bx - ax, by - ay);
    if (length < 1e-6) return;
    const half = width_ / 2, ux = (bx - ax) / length * half, uy = (by - ay) / length * half, nx = -uy, ny = ux;
    pushVertex(ax - ux + nx, ay - uy + ny, color);
    pushVertex(ax - ux - nx, ay - uy - ny, color);
    pushVertex(bx + ux + nx, by + uy + ny, color);
    pushVertex(bx + ux + nx, by + uy + ny, color);
    pushVertex(ax - ux - nx, ay - uy - ny, color);
    pushVertex(bx + ux - nx, by + uy - ny, color);
  }

  /** Cercle d'écran de rayon r (px), en 32 traits ajoutés au tampon. */
  function circle(x, y, r, width_, color) {
    for (let k = 0; k < 32; k++) {
      const a = k / 32 * 2 * Math.PI, b = (k + 1) / 32 * 2 * Math.PI;
      segment(x + r * Math.cos(a), y + r * Math.sin(a), x + r * Math.cos(b), y + r * Math.sin(b), width_, color);
    }
  }

  /** Étiquettes placées à l'écran (at : position d'écran d'un point, ou null ; pxX, pxY : pas d'un pixel physique en px CSS) :
   * les autres d'abord, puis celles des points d'arrivée écartées vers le bas, de la plus haute à la plus basse, avec un trait
   * de renvoi blanc vers leur croix. Rectangles calés sur les pixels physiques et gardés dans rects (labelRects) ;
   * rend [[étiquette, rectangle, texture]]. */
  function placeLabels(at, labels, pxX, pxY) {
    const placed = [], quads = [];
    const align = (r, tex) => {  // origine et taille exactes en pixels physiques : texte net sans flou de rééchantillonnage
      const left = Math.round(r.left / pxX) * pxX, top = Math.round(r.top / pxY) * pxY;
      return { left, top, right: left + tex.pw * pxX, bottom: top + tex.ph * pxY };
    };
    const put = (label, r, texture) => {
      quads.push([label, r, texture]);
      placed.push(r);
      rects.push(r);
    };
    const ends = [];
    for (const label of labels) {
      const s = at(label.vector);
      if (!s) continue;
      const tex = image(label), { w, h } = tex;
      let r = box(label, s[0], s[1] - (label.lift || 0), w, h);
      if (label.flip && ((label.lift || 0) < 0 ? r.bottom > canvas.clientHeight - 2 : r.top < 2)) {  // sortirait de la vue : de l'autre côté du point
        r = box({ ...label, place: label.place === "dessous" ? "dessus" : "dessous" }, s[0], s[1] - (label.flipLift ?? -(label.lift || 0)), w, h);
      }
      if (!["cote", "left", "right"].includes(label.place)) {  // centrée sur le point : rabattue contre le bord gauche ou droit si elle en sortirait
        const dx = r.left < EDGE ? EDGE - r.left : r.right > canvas.clientWidth - EDGE ? canvas.clientWidth - EDGE - r.right : 0;
        if (dx) r = { ...r, left: r.left + dx, right: r.right + dx };
      }
      r = align(r, tex);
      if (label.type === "fin") ends.push({ label, s, r, tex });
      else put(label, r, tex.texture);
    }
    const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom + GAP && a.bottom + GAP > b.top;
    ends.sort((a, b) => a.r.top - b.r.top);
    for (const { label, s, r: start, tex } of ends) {
      let r = start, shift = 0;
      for (let k = 0; k < 20; k++) {
        const other = placed.find((q) => hit(r, q));
        if (!other) break;
        shift += Math.ceil((other.bottom + GAP - r.top) / pxY) * pxY;
        r = { ...start, top: start.top + shift, bottom: start.bottom + shift };
      }
      if (shift > 0) {  // renvoi : trait blanc de la croix à l'étiquette écartée
        const x = label.place === "cote" ? s[0] + (label.gap ?? 10) - 4 : s[0], y0 = label.place === "cote" ? s[1] : s[1] + 10;
        segment(x, y0, x, y0 + shift, 1.5, WHITE);
      }
      put(label, r, tex.texture);
    }
    return quads;
  }

  /** Rectangle {left, top, right, bottom} (px) de l'étiquette de taille w × h placée à (x, y) selon sa place ; label.gap (px, facultatif) :
   * écart au point, à la place de l'écart par défaut (étiquette de la hauteur décollée des curseurs de la droite verte). */
  function box(label, x, y, w, h) {
    const d = label.gap ?? (label.type === "mesure" ? (label.place === "cote" ? 9 : 7) : 10);
    const [left, top] = {
      dessus: [x - w / 2, y - d - h], cote: [x + d, y - h / 2], dessous: [x - w / 2, y + d],
      left: [x - d - w, y - h / 2], right: [x + d, y - h / 2], above: [x - w / 2, y - d - h], below: [x - w / 2, y + d],
    }[label.place] || [x - w / 2, y - d - h];
    return { left, top, right: left + w, bottom: top + h };
  }

  // capture : sans les lignes de la couche importée (la capture les dessine sous ses pastilles) ni le réticule ; la seconde couche
  // (droite, repères et étiquette de la largeur dans la visionneuse) y est, comme à l'écran
  function draw(capture = false) {
    const width = canvas.clientWidth, height = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
    if (ratio !== lastRatio) {
      clearImages();
      lastRatio = ratio;
    }
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    rects = [];
    const drawnLines = (capture ? lines.filter((l) => !l.couche) : lines).concat(extra.lines);
    const drawnCrosses = crosses.concat(extra.crosses), drawnTicks = ticks.concat(extra.ticks);
    // Visionneuse à la petite place (carte en grand) : étiquettes des mesures omises, mais celle de la largeur en cours (extra) reste visible (ticket #87 ; captures : toutes).
    const small = document.body.classList.contains("carte-en-grand");
    const drawnLabels = capture || !small ? labels.concat(extra.labels) : extra.labels;
    if (!width || !height || !canvas.width || !canvas.height
      || !(drawnLines.length || drawnCrosses.length || drawnTicks.length || drawnLabels.length)) return;
    const camera = psv.renderer.camera;
    const m = camera.matrixWorldInverse.elements, p = camera.projectionMatrix.elements;
    const view = (v) => [m[0] * v.x + m[4] * v.y + m[8] * v.z + m[12],
      m[1] * v.x + m[5] * v.y + m[9] * v.z + m[13], m[2] * v.x + m[6] * v.y + m[10] * v.z + m[14]];
    const screen = ([x, y, z]) => [((p[0] * x + p[8] * z) / -z + 1) / 2 * width,
      (1 - (p[5] * y + p[9] * z) / -z) / 2 * height];
    const at = (v) => {  // point à l'écran, ou null derrière la caméra ou loin hors du cadre
      const c = view(v);
      if (c[2] > -NEAR) return null;
      const s = screen(c);
      return s[0] < -MARGIN * 5 || s[0] > width + MARGIN * 5 || s[1] < -MARGIN * 5 || s[1] > height + MARGIN * 5 ? null : s;
    };
    flatLen = 0;

    for (const line of drawnLines) {
      const half = line.width / 2, [on, off] = line.dash || [0, 0];
      let along = 0;  // distance parcourue à l'écran, pour les tirets
      let a = view(line.vectors[0]);
      for (let i = 1; i < line.vectors.length; i++) {
        let b = view(line.vectors[i]), from = a, to = b;
        a = b;
        if (from[2] > -NEAR && to[2] > -NEAR) continue;  // derrière la caméra
        if (from[2] > -NEAR || to[2] > -NEAR) {  // coupé au plan de la caméra
          const t = (-NEAR - from[2]) / (to[2] - from[2]), cut = from.map((c, k) => c + t * (to[k] - c));
          if (from[2] > -NEAR) from = cut;
          else to = cut;
        }
        const [ax, ay] = screen(from), [bx, by] = screen(to);
        const length = Math.hypot(bx - ax, by - ay), kept = clip(ax, ay, bx, by, -MARGIN, width + MARGIN, height + MARGIN);
        const start = along;
        along += length;
        if (!kept || length < 1e-6) continue;
        const ux = (bx - ax) / length, uy = (by - ay) / length, nx = -uy * half, ny = ux * half;
        // bouts prolongés d'une demi-épaisseur : jointures sans trou
        const x0 = ax + (bx - ax) * kept[0] - ux * half, y0 = ay + (by - ay) * kept[0] - uy * half;
        const x1 = ax + (bx - ax) * kept[1] + ux * half, y1 = ay + (by - ay) * kept[1] + uy * half;
        const d0 = start + length * kept[0] - half, d1 = start + length * kept[1] + half;
        pushVertex(x0 + nx, y0 + ny, line.rgba, d0, on, off);
        pushVertex(x0 - nx, y0 - ny, line.rgba, d0, on, off);
        pushVertex(x1 + nx, y1 + ny, line.rgba, d1, on, off);
        pushVertex(x1 + nx, y1 + ny, line.rgba, d1, on, off);
        pushVertex(x0 - nx, y0 - ny, line.rgba, d0, on, off);
        pushVertex(x1 - nx, y1 - ny, line.rgba, d1, on, off);
      }
    }

    // Croix : branches de 18 px cernées de noir ; la croix choisie dans un cercle
    for (const c of drawnCrosses) {
      const s = at(c.vector);
      if (!s) continue;
      const [x, y] = s, color = c.colorRgba || rgba(c.color);
      for (const [w, clr] of [[4, BLACK], [2, color]]) {
        segment(x - 9, y, x + 9, y, w, clr);
        segment(x, y - 9, x, y + 9, w, clr);
      }
      if (c.ring) circle(x, y, 10, 2, c.ringRgba || rgba(c.ring));
    }

    for (const c of drawnTicks) {  // poignées : trait vertical d'écran, avec un liseré si edge est donné
      const s = at(c.vector);
      if (!s) continue;
      const color = c.colorRgba || rgba(c.color), edge = c.edge ? (c.edgeRgba || rgba(c.edge)) : null;
      const t = c.acrossVector ? at(c.acrossVector) : null;
      if (t) {  // across : trait perpendiculaire à la droite point -> across, à l'écran, centré sur le point
        const dx = t[0] - s[0], dy = t[1] - s[1], n = Math.hypot(dx, dy);
        if (n > 1e-6) {
          const px = -dy / n * c.length / 2, py = dx / n * c.length / 2;
          if (edge) segment(s[0] - px, s[1] - py, s[0] + px, s[1] + py, c.width + 3, edge);
          segment(s[0] - px, s[1] - py, s[0] + px, s[1] + py, c.width, color);
        }
        continue;
      }
      // up : seule la moitié haute (length / 2 au-dessus du point, le trait s'arrête au point) ; sinon centré sur le point
      const top = s[1] - c.length / 2, bottom = c.up ? s[1] - c.width / 2 : s[1] + c.length / 2;
      if (edge) segment(s[0], top, s[0], bottom, c.width + 3, edge);  // liseré seulement si demandé
      segment(s[0], top, s[0], bottom, c.width, color);
    }
    // points de visée (dot : rayon en px, carré de 2 r de côté, couleur dotColor), dessinés après tous les traits pour rester visibles dessus
    for (const c of drawnTicks) {
      const s = c.dot && at(c.vector);
      if (s) segment(s[0], s[1] - 1e-3, s[0], s[1] + 1e-3, 2 * c.dot, c.dotRgba || rgba(c.dotColor || "#ffffff"));
    }

    const quads = placeLabels(at, drawnLabels, width / canvas.width, height / canvas.height);  // étiquettes : [étiquette, rectangle, texture]

    if (flatLen) {
      use(flat, flatBuf.subarray(0, flatLen), width, height);
      gl.drawArrays(gl.TRIANGLES, 0, flatLen / FLOATS);
    }
    if (quads.length) {
      let bound = false;
      for (const [, r, texture] of quads) {
        const { left: x0, top: y0, right: x1, bottom: y1 } = r;
        quadBuf[0] = x0; quadBuf[1] = y0; quadBuf[2] = 0; quadBuf[3] = 0;
        quadBuf[4] = x1; quadBuf[5] = y0; quadBuf[6] = 1; quadBuf[7] = 0;
        quadBuf[8] = x0; quadBuf[9] = y1; quadBuf[10] = 0; quadBuf[11] = 1;
        quadBuf[12] = x0; quadBuf[13] = y1; quadBuf[14] = 0; quadBuf[15] = 1;
        quadBuf[16] = x1; quadBuf[17] = y0; quadBuf[18] = 1; quadBuf[19] = 0;
        quadBuf[20] = x1; quadBuf[21] = y1; quadBuf[22] = 1; quadBuf[23] = 1;
        if (!bound) {
          use(textured, quadBuf, width, height);
          bound = true;
        } else {
          gl.bufferData(gl.ARRAY_BUFFER, quadBuf, gl.DYNAMIC_DRAW);
        }
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.drawArrays(gl.TRIANGLES, 0, 6);
      }
    }
    while (images.size > MAX_IMAGES) {  // textes d'anciennes photos (les moins récents, supprimés après le dessin)
      const [oldestKey, oldest] = images.entries().next().value;
      gl.deleteTexture(oldest.texture);
      images.delete(oldestKey);
    }
  }

  /** Toile de la surcouche dessinée tout de suite pour une capture (vignette), à lire aussitôt : sans les lignes de
   * la couche importée ni le réticule ; la visionneuse la redessine en entier à l'image suivante. null sans toile. */
  function snapshot() {
    if (!psv) return null;
    draw(true);
    psv.needsUpdate();
    return canvas;
  }

  /** Repères demandés, à l'écran ou non (essais) : { crosses, labels (texte, nom du point compris) }. */
  // extra : seconde couche (setExtra), lue par les essais (redressement de l'image, largeur)
  const items = () => ({ crosses, labels: labels.map((l) => ({ ...l, text: `${l.chip || ""}${l.text}` })), extra: { lines: extra.lines, labels: extra.labels } });

  /** Étiquettes des mesures à l'écran (coordonnées de la fenêtre) : les étiquettes HTML de la couche les évitent. */
  function labelRects() {
    if (!canvas) return [];
    const b = canvas.getBoundingClientRect();
    return rects.map((r) => ({ left: r.left + b.left, right: r.right + b.left, top: r.top + b.top, bottom: r.bottom + b.top }));
  }

  return { attach, set, setExtra, hasExtra, setFrame, snapshot, items, labelRects };
})();

export { Traits };
