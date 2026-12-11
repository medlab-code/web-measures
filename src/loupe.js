// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Loupe ronde (×3) des outils de mesure de la visionneuse, partagée : mesure de largeur (src/largeur.js, poignées des bords), curseur de
// sommet de la hauteur. Elle suit un point visé, montre la photo agrandie autour de lui, le dessin propre à l'outil, un réticule, la barre
// d'échelle au sol et une légende. Image : la scène de la visionneuse (three.js) est redessinée en plein format sur le seul carré de la
// loupe, au milieu de l'événement « render » de la visionneuse (sans cela, le tampon WebGL est vidé et illisible), puis la vue normale est
// redessinée aussitôt. Éléments : #<id> (par défaut « largeur-loupe », style.css) avec .disque (canvas .photo et .calque) et .legende.
//
// API (tous les points en px de la visionneuse, relatifs à son conteneur etat.psv.container, sauf mention) :
//   const loupe = Loupe.create({ etat, container?, id?, source, onHide? })
//     etat       : état partagé (etat.psv, etat.photo) ; container : élément qui reçoit la loupe (défaut « #vue ») ; id : identifiant de l'élément
//     source()   : appelée à chaque « render » tant que la loupe est ouverte ; rend null (loupe cachée : point derrière la vue, outil inactif…)
//                  ou { target {x, y}      : point visé ;
//                       trace [{x, y}]     : tracé à l'écran que la loupe doit rester au-dessus (défaut : aucun) ;
//                       obstacles          : [{left, top, right, bottom}] ou fonction qui les rend (appelée seulement au choix du côté) ;
//                       ppm                : px d'écran par mètre au sol autour du point visé (barre d'échelle ; 0 ou absent : pas de barre) ;
//                       legend             : texte sous la pastille ;
//                       drawOverlay(ctx, project, zoom, px) : dessin propre à l'outil sur le calque (ctx en px de la loupe, origine en haut à gauche
//                                            du carré de côté px ; project({x, y} d'écran) → [x, y] de la loupe ; zoom : agrandissement effectif) ;
//                       touch              : doigt (loupe plus haute, écart LOUPE_GAP_TOUCH) ;
//                       frozen             : loupe gardée à sa place tant que le point visé reste hors d'elle (molette) }
//     onHide     : appelée à la fermeture (réinitialiser l'état de l'outil)
//   loupe.show()        ouvre (éléments créés, cachés jusqu'au premier dessin) et demande un « render » ; sans effet de plus si déjà ouverte
//   loupe.hide(delay?)  ferme tout de suite, ou après delay ms (rentrer avant : cancelHide) ; sans delay : minuterie en cours annulée
//   loupe.hideSoon()    ferme après LEAVE ms si aucune fermeture n'est déjà en attente (pointeur sorti de la zone de l'outil)
//   loupe.cancelHide()  annule la fermeture différée
//   loupe.repaint()     redessine tout de suite (demande un « render »)
//   loupe.isOpen, loupe.pending (fermeture différée en attente)
// Loupe.place : placement, fonction pure (voir plus bas) ; constantes : PX, ZOOM, TEXEL_MAX, GAP_TOUCH, LEAVE.

const SCALE_LENGTHS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10];  // m : longueurs rondes possibles de la barre d'échelle de la loupe
const PX = 180, ZOOM = 3;  // px : diamètre de la pastille de la loupe (les autres tailles en dérivent) ; agrandissement maximal de la photo (plafond)
const TEXEL_MAX = 1.5;  // agrandissement d'un texel natif de la photo au plus dans la loupe : au-delà, l'image serait pixellisée (la photo n'a pas plus de détail), l'agrandissement est réduit (plancher ×1)
const WAIT = "chargement";  // pastille tant que la tuile pleine résolution de la zone n'est pas arrivée (sinon, l'aperçu flou de la base)
const W = PX + 30, H = PX + 26;  // px : encombrement de la loupe, légende comprise (marge de 15 px de part et d'autre ; légende de 22 px sous la pastille, écart de 4 px)
const GAP = 30, GAP_TOUCH = 64;  // px : écart de la loupe au point visé à la souris ; au doigt : la pastille reste au-dessus du doigt, pas dessous
const MARGIN = 14;  // px : marge autour de la loupe dans laquelle le point visé ne doit pas entrer
const LEAVE = 300;  // ms : délai après que le pointeur a quitté la zone de l'outil avant que la loupe se ferme (pas de clignotement au bord)
const SCALE_MAX_PX = PX / 2;  // px (dans la loupe) : longueur maximale de la barre d'échelle, la moitié de la pastille (visée : 45 à 90 px, selon les longueurs rondes disponibles)

/** Longueur ronde (m) de la barre d'échelle : la plus grande de SCALE_LENGTHS qui tient dans SCALE_MAX_PX px de la loupe (la plus petite sinon) ;
 * ppm : px de la loupe par mètre au sol. */
function scaleLength(ppm) {
  let best = SCALE_LENGTHS[0];
  for (const length of SCALE_LENGTHS) if (length * ppm <= SCALE_MAX_PX) best = length;
  return best;
}

const lengthText = (m) => m < 1 ? `${Math.round(m * 100)} cm` : `${String(m).replace(".", ",")} m`;

const Loupe = {
  PX, ZOOM, TEXEL_MAX, GAP, GAP_TOUCH, LEAVE, scaleLength, lengthText,

  /** Place de la loupe, fonction pure (essais : Loupe.place, Largeur.placeLoupe). target {x, y} : point visé (px de la visionneuse) ; size {w, h} : encombrement de
   * la loupe (pastille et légende) ; bounds {w, h} : visionneuse ; obstacles [{left, top, right, bottom}] : poignée de l'autre bord, étiquette de largeur,
   * barre d'outils, bandeaux ; line [{x, y}] : tracé de la droite à l'écran (entre les poignées, droite éventuellement inclinée).
   * Règle : la loupe reste AU-DESSUS DE LA DROITE tant qu'elle le peut. Candidats : dessus, dessus-droite, dessus-gauche, droite, gauche (ceux-ci
   * remontés au besoin pour que toute la loupe passe au-dessus du tracé, sur sa largeur : segment visible, pas seulement le point visé), puis dessous,
   * dessous-droite, dessous-gauche ; chacun décalé au besoin pour rentrer dans la visionneuse (si ce décalage la ramène sur la droite, il n'est plus « au-dessus »).
   * Deux niveaux : tout candidat au-dessus de la droite passe avant tout candidat qui la chevauche ou est dessous, même s'il recouvre des obstacles souples
   * (étiquettes, encart, barre d'outils : on les recouvre plutôt que de passer sous la droite). Dans un niveau, score (le plus bas gagne) = surface recouverte
   * d'obstacles + 30 par pixel de décalage pour rentrer + 5 par pixel de remontée + 50 par rang de préférence. Un candidat qui couvre le point visé (marge `margin`)
   * est écarté. Rend { left, top, name }.
   * keep : côté déjà retenu au début du geste (le nom rendu auparavant). Tant qu'il reste possible (au-dessus de la droite s'il l'était, sans couvrir le point
   * visé, sans se décaler de plus de la moitié de sa taille), il est gardé tel quel, sans regarder les obstacles : la loupe suit le point sans sauter. Sinon le
   * choix complet est refait, sans ce côté (d'abord un autre candidat au-dessus de la droite) ; le nouveau est gardé à son tour (l'appelant le repasse en keep). */
  place(target, size, bounds, obstacles = [], gap = 30, margin = 14, keep = null, line = []) {
    const { w, h } = size, { x, y } = target;
    const candidates = [
      ["dessus", x - w / 2, y - gap - h, true], ["dessus-droite", x + gap / 2, y - gap - h, true], ["dessus-gauche", x - gap / 2 - w, y - gap - h, true],
      ["droite", x + gap, y - h / 2, true], ["gauche", x - gap - w, y - h / 2, true],
      ["dessous", x - w / 2, y + gap, false], ["dessous-droite", x + gap / 2, y + gap, false], ["dessous-gauche", x - gap / 2 - w, y + gap, false],
    ];
    const overlap = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left))
      * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
    // ordonnée la plus haute du tracé sur la largeur [left, right] (segments coupés à cette largeur) ; null si le tracé n'y passe pas
    const lineTop = (left, right) => {
      let top = null;
      for (let i = 1; i < line.length; i++) {
        const [p, q] = line[i - 1].x <= line[i].x ? [line[i - 1], line[i]] : [line[i], line[i - 1]];
        const from = Math.max(left, p.x), to = Math.min(right, q.x);
        if (from > to) continue;
        const at = (px) => (q.x === p.x ? Math.min(p.y, q.y) : p.y + (q.y - p.y) * (px - p.x) / (q.x - p.x));
        top = Math.min(top ?? Infinity, at(from), at(to));
      }
      return top;
    };
    const LIFT_COST = 5, CLEAR = 4;  // px : coût d'un pixel de remontée ; jeu entre la loupe et le tracé
    let best = null, fallback = null, kept = null;
    candidates.forEach(([name, left0, top0, upper], rank) => {
      // au-dessus : remontée jusqu'à passer au-dessus du tracé sur toute la largeur de la loupe
      const left1 = Math.max(0, Math.min(bounds.w - w, left0));  // la largeur de la loupe vue ne change pas avec la remontée : tracé lu sur [left1, left1 + w]
      const trace = upper ? lineTop(left1, left1 + w) : null;
      const top1 = trace === null ? top0 : Math.min(top0, trace - CLEAR - h);
      // rentrer dans la visionneuse : décalage horizontal et vertical minimal (la loupe plus grande que la vue reste collée en haut à gauche)
      const left = left1, top = Math.max(0, Math.min(bounds.h - h, top1));
      const rect = { left, top, right: left + w, bottom: top + h };
      const shift = Math.abs(left - left0) + Math.abs(top - top1), lift = top0 - top1;
      const above = upper && (trace === null || rect.bottom <= trace - CLEAR + 1e-6) || (!upper && lineTop(left, left + w) === null);
      const score = (above ? 0 : 1e9) + obstacles.reduce((sum, o) => sum + overlap(rect, o), 0) + 30 * shift + LIFT_COST * Math.max(0, lift) + 50 * rank;
      const covers = x > left - margin && x < rect.right + margin && y > top - margin && y < rect.bottom + margin;
      const item = { left, top, name, score };
      if (name === keep) {
        if (!covers && shift <= Math.max(w, h) / 2 && (above || !upper)) kept = item;
        return;  // le côté retenu qui n'est plus possible n'est pas rechoisi
      }
      if (!covers && (!best || score < best.score)) best = item;
      if (!fallback || score < fallback.score) fallback = item;
    });
    if (kept) return kept;
    return best || fallback;  // jamais sur le point visé, sauf si la visionneuse est trop petite pour l'éviter
  },

  /** Crée une loupe (fermée) ; options : voir en tête. */
  create({ etat, container = null, id = "largeur-loupe", source, onHide = null }) {
    let el = null;  // éléments : { root, photo, over, legend }, ou null (fermée)
    let sharp = null;  // dernière image nette : { x, y (point visé), half (demi-côté du carré source, px d'écran) }, ou null
    let placed = null, placeTimer = null;  // place retenue : { name (côté), left, top } ; minuterie de la transition d'un changement de côté
    let hideTimer = null;  // minuterie de fermeture différée

    /** Photo agrandie : la scène de la visionneuse redessinée en plein format sur le seul carré (PX / agrandissement effectif px de l'écran) autour du
     * point, par un décalage de vue de la caméra et un cadre réduit, puis relue ; à appeler pendant l'événement « render » (le tampon WebGL est vidé ensuite).
     * Repli (texture moins fine) : le carré de la vue déjà dessinée, agrandi. La vue normale est redessinée dans tous les cas. */
    function paintPhoto(point, box, zoom, view = null) {
      const rend = etat.psv.renderer, renderer = rend.renderer, camera = rend.camera, element = renderer.domElement;
      const ratio = renderer.getPixelRatio(), size = PX;
      view ??= element.getBoundingClientRect();
      const cx = point.x - (view.left - box.left), cy = point.y - (view.top - box.top), half = size / zoom / 2;
      const target = el.photo, pixels = target.canvas.width;
      const saved = { copy(v) { Object.assign(this, { x: v.x, y: v.y, z: v.z, w: v.w }); return this; } };
      let touched = false;
      target.imageSmoothingQuality = "high";
      target.clearRect(0, 0, pixels, pixels);
      try {
        if (rend.customRenderer) throw new Error("rendu personnalisé");
        renderer.getViewport(saved);
        touched = true;
        camera.setViewOffset(element.clientWidth, element.clientHeight, cx - half, cy - half, 2 * half, 2 * half);
        renderer.setViewport(0, 0, size, size);
        renderer.render(rend.scene, camera);
        target.drawImage(element, 0, element.height - size * ratio, size * ratio, size * ratio, 0, 0, pixels, pixels);
      } catch {
        const s = 2 * half * ratio;
        target.drawImage(element, cx * ratio - s / 2, cy * ratio - s / 2, s, s, 0, 0, pixels, pixels);
      } finally {
        if (touched) {
          if (camera.view) camera.clearViewOffset();
          if ("x" in saved) renderer.setViewport(saved.x, saved.y, saved.z, saved.w);
          (rend.customRenderer || renderer).render(rend.scene, camera);
        }
      }
    }

    /** Agrandissement effectif de la loupe : au plus ZOOM, et tel qu'un texel natif de la photo ne soit pas agrandi de plus de TEXEL_MAX
     * (texels par radian de la photo chargée : largeur de son panorama / 2π ; pixels d'écran par radian au centre de la vue : demi-hauteur × cotangente
     * du demi-champ vertical) ; jamais moins de ×1. */
    function effectiveZoom() {
      const width = etat.psv.config.panorama?.width || etat.photo?.properties?.["pers:interior_orientation"]?.sensor_array_dimensions?.[0];
      const pxPerRad = etat.psv.renderer.camera.projectionMatrix.elements[5] * etat.psv.container.clientHeight / 2;
      if (!width || !(pxPerRad > 0)) return ZOOM;
      return Math.max(1, Math.min(ZOOM, TEXEL_MAX * (width / (2 * Math.PI)) / pxPerRad));
    }

    /** La tuile pleine résolution est-elle arrivée sous chaque point (écran) ? Rayon de la caméra vers la direction du point, lancé sur le maillage des
     * tuiles de l'adaptateur de la visionneuse : la face touchée a un matériau avec texture une fois sa tuile chargée (sinon seule la base sd.jpg, floue,
     * apparaît dessous). Vrai si on ne sait pas le dire (adaptateur sans tuiles). */
    function tilesReady(points) {
      const rend = etat.psv.renderer;
      let mesh = null;
      rend.scene.traverse((o) => { if (Array.isArray(o.material) && o.geometry?.groups?.length) mesh = o; });
      if (!mesh || !rend.raycaster) return true;
      return points.every((p) => {
        const hit = etat.psv.dataHelper.viewerCoordsToVector3(p);  // point du monde (repère de l'écran, image redressée comprise : src/redresse.js)
        if (!hit) return true;
        const vector = hit.clone().normalize();
        rend.raycaster.set(vector.clone().set(0, 0, 0), vector);
        const found = rend.raycaster.intersectObject(mesh, false)[0];
        if (!found) return true;
        const group = mesh.geometry.groups.find((g) => found.faceIndex * 3 >= g.start && found.faceIndex * 3 < g.start + g.count);
        return group ? Boolean(mesh.material[group.materialIndex]?.map) : true;
      });
    }

    /** Pastille sombre « chargement… » (photo et calque effacés) en attendant la tuile. */
    function paintWaiting() {
      const { photo, over } = el, n = photo.canvas.width;
      photo.setTransform(1, 0, 0, 1, 0, 0);
      photo.fillStyle = "#222";
      photo.fillRect(0, 0, n, n);
      over.setTransform(1, 0, 0, 1, 0, 0);
      over.clearRect(0, 0, n, n);
      over.setTransform(n / PX, 0, 0, n / PX, 0, 0);
      over.font = "bold 13px system-ui, sans-serif";
      over.textAlign = "center";
      over.fillStyle = "#fff";
      over.fillText(WAIT, PX / 2, PX / 2 + 4);
    }

    /** Calque : dessin de l'outil (drawOverlay), réticule, barre d'échelle (px de la loupe : écran × agrandissement effectif Z autour du point visé).
     * ppm : px de la loupe par mètre au sol. */
    function paintOverlay(point, ppm, Z, drawOverlay) {
      const ctx = el.over, pixels = ctx.canvas.width, ratio = pixels / PX, c = PX / 2;
      const project = (s) => [c + (s.x - point.x) * Z, c + (s.y - point.y) * Z];
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, PX, PX);
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      drawOverlay?.(ctx, project, Z, PX);
      for (const [width, color] of [[3, "rgba(0,0,0,0.55)"], [1, "#fff"]]) {  // réticule fin, centre ouvert
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.beginPath();
        ctx.moveTo(c - 14, c); ctx.lineTo(c - 4, c); ctx.moveTo(c + 4, c); ctx.lineTo(c + 14, c);
        ctx.moveTo(c, c - 14); ctx.lineTo(c, c - 4); ctx.moveTo(c, c + 4); ctx.lineTo(c, c + 14);
        ctx.stroke();
      }
      if (ppm > 0) {  // barre d'échelle au bas de la pastille : longueur au sol ronde, mesurée le long de la droite
        const length = scaleLength(ppm), half = length * ppm / 2, y = PX - 18;
        for (const [width, color] of [[5, "rgba(0,0,0,0.6)"], [2, "#fff"]]) {
          ctx.strokeStyle = color;
          ctx.lineWidth = width;
          ctx.beginPath();
          ctx.moveTo(c - half, y); ctx.lineTo(c + half, y);
          ctx.moveTo(c - half, y - 4); ctx.lineTo(c - half, y + 4);
          ctx.moveTo(c + half, y - 4); ctx.lineTo(c + half, y + 4);
          ctx.stroke();
        }
        ctx.font = "bold 11px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.lineWidth = 3;
        ctx.strokeStyle = "rgba(0,0,0,0.7)";
        ctx.strokeText(lengthText(length), c, y - 8);
        ctx.fillStyle = "#fff";
        ctx.fillText(lengthText(length), c, y - 8);
      }
    }

    /** Loupe dessinée à l'événement « render » de la visionneuse (photo, calque, légende, place). Cachée si source() rend null. */
    function paint() {
      if (!el) return;
      const want = source();
      if (!want) { el.root.hidden = true; return; }
      const point = want.target;
      const box = etat.psv.container.getBoundingClientRect();
      const zoom = effectiveZoom(), half = PX / zoom / 2;
      // tuile pleine résolution sous le carré agrandi (centre et quatre coins) : sinon, dernière image nette si le point est encore dans sa zone, sinon « chargement… »
      const view = etat.psv.renderer.renderer.domElement.getBoundingClientRect();
      const [ox, oy] = [point.x - (view.left - box.left), point.y - (view.top - box.top)];
      const ready = tilesReady([[0, 0], [-1, -1], [1, -1], [-1, 1], [1, 1]].map(([dx, dy]) => ({ x: ox + dx * half, y: oy + dy * half })));
      if (ready) {
        paintPhoto(point, box, zoom, view);
        paintOverlay(point, (want.ppm || 0) * zoom, zoom, want.drawOverlay);
        sharp = { x: point.x, y: point.y, half };
      } else if (!(sharp && Math.abs(point.x - sharp.x) < sharp.half / 2 && Math.abs(point.y - sharp.y) < sharp.half / 2)) {
        sharp = null;
        paintWaiting();
      }
      el.legend.textContent = want.legend ?? "";
      const size = { w: W, h: H }, bounds = { w: box.width, h: box.height };
      // Molette : loupe figée à sa place tant que le point visé reste hors d'elle (marge comprise) ; glissement : même côté, qui suit le point
      let at = null;
      const frozen = want.frozen && placed;
      if (frozen && !(point.x > placed.left - MARGIN && point.x < placed.left + size.w + MARGIN
        && point.y > placed.top - MARGIN && point.y < placed.top + size.h + MARGIN)) at = placed;
      const obstacles = placed ? [] : typeof want.obstacles === "function" ? want.obstacles(box) : want.obstacles ?? [];
      at ??= Loupe.place(point, size, bounds, obstacles, want.touch ? GAP_TOUCH : GAP, MARGIN, placed?.name, want.trace ?? []);
      if (placed && at.name !== placed.name) {  // changement forcé de côté : la loupe glisse vers sa nouvelle place (pas de transition au simple suivi)
        el.root.classList.add("saute");
        clearTimeout(placeTimer);
        placeTimer = setTimeout(() => el?.root.classList.remove("saute"), 200);
      }
      placed = { name: at.name, left: at.left, top: at.top };
      const vue = parent().getBoundingClientRect();
      el.root.style.left = `${box.left - vue.left + at.left}px`;
      el.root.style.top = `${box.top - vue.top + at.top}px`;
      el.root.hidden = false;
    }

    const parent = () => container ?? document.querySelector("#vue");

    const api = {
      get isOpen() { return Boolean(el); },
      get pending() { return hideTimer !== null; },

      /** Ouvre la loupe (créée cachée : montrée à l'image suivante, une fois dessinée et placée) et la branche sur l'événement « render ». */
      show() {
        if (!el) {
          const root = document.createElement("div");
          root.id = id;
          root.setAttribute("aria-hidden", "true");
          root.style.setProperty("--loupe-w", `${W}px`);  // tailles lues par style.css : une seule constante, PX
          root.style.setProperty("--loupe-px", `${PX}px`);
          root.innerHTML = "<div class=\"disque\"><canvas class=\"photo\"></canvas><canvas class=\"calque\"></canvas></div><div class=\"legende\"></div>";
          const ratio = window.devicePixelRatio || 1;
          for (const canvas of root.querySelectorAll("canvas")) canvas.width = canvas.height = Math.round(PX * ratio);
          parent().append(root);
          el = { root, photo: root.querySelector(".photo").getContext("2d"), over: root.querySelector(".calque").getContext("2d"),
            legend: root.querySelector(".legende") };
          etat.psv.addEventListener("render", paint);
        }
        if (!placed) el.root.hidden = true;  // à l'ouverture : montrée à l'image suivante, une fois dessinée et placée
        etat.psv.needsUpdate();
      },

      /** Ferme la loupe, tout de suite ou après delay ms (rentrer avant : cancelHide). */
      hide(delay = 0) {
        clearTimeout(hideTimer);
        hideTimer = null;
        if (delay > 0) {
          hideTimer = setTimeout(() => api.hide(), delay);
          return;
        }
        sharp = null;
        placed = null;  // le prochain geste refait le choix du côté
        clearTimeout(placeTimer);
        if (el) {
          etat.psv.removeEventListener("render", paint);
          el.root.remove();
          el = null;
        }
        onHide?.();
      },

      /** Ferme après LEAVE ms, sauf si une fermeture est déjà en attente. */
      hideSoon() {
        if (!hideTimer) api.hide(LEAVE);
      },

      /** Annule la fermeture différée. */
      cancelHide() {
        clearTimeout(hideTimer);
        hideTimer = null;
      },

      /** Redessine (au prochain « render »). */
      repaint() {
        if (el) etat.psv.needsUpdate();
      },
    };
    return api;
  },
};

export { Loupe };
