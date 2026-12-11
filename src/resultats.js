// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Résultats des mesures (liste, fiches, ligne d'état de la carte), échange de la carte et de la visionneuse,
// boutons posés sur la carte : mesure de longueur, vue du dessus, capture et export géoréférencé.
// Sorti de la page (app.js) : Resultats.init s'exécute à la même place qu'avant.

import { Attente } from "./attente.js";
import { Bus } from "./bus.js";
import { Carte } from "./carte.js";
import { Dessus } from "./dessus.js";
import { REQUETE_MOBILE, REQUETE_PAYSAGE } from "./disposition.js";
import { echec } from "./erreurs.js";

const Resultats = {
  /** Branche les résultats et les boutons de la carte sur la page ; host : etat (état partagé), fonctions de la
   * page, et noms déclarés plus bas (lus à chaque appel). Rend ce dont la page se sert ailleurs. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const $carte = (selector) => map.getContainer().querySelector(selector);  // cadre de la carte, là où elle se trouve (détachée : autre document)
    const {
      etat, askFiche, map, mapBox, setColumnFolded, setFolded, syncSwap, largeur, saveAs, photoFileName,
    } = host;

    // Résultats ------------------------------------------------------------------------------

    let resultsKey = "";  // résultats affichés (sans les commentaires, que l'on est peut-être en train d'écrire)

    function showResults(list) {
      const key = JSON.stringify(list.map((r) => [r.kind, r.id, r.text, r.confiance]));
      if (key === resultsKey) return;
      resultsKey = key;
      const ol = $("#resultats > ol");
      $("#compte-resultats").textContent = list.filter((r) => !r.sous).length || "";
      const focused = document.activeElement?.closest?.("#resultats > ol") ? document.activeElement.dataset.key : null;
      ol.replaceChildren(...list.map((r) => {
        const li = Object.assign(document.createElement("li"), { className: r.sous ? "sous" : "" });  // mesure d'un point de référence
        const text = resultLabel(r);
        const comment = Object.assign(document.createElement("input"), {
          type: "text", value: r.comment, placeholder: "Commentaire", title: "Commentaire exporté avec le résultat",
          hidden: !r.comment && focused !== `${r.kind}-${r.id}`,  // ouvert par ✎ ; montré s'il existe
        });
        comment.dataset.key = `${r.kind}-${r.id}`;
        comment.addEventListener("input", () => {
          etat.app.set_comment(r.kind, r.id, comment.value);
          clearTimeout(etat.saveTimer);
          etat.saveTimer = setTimeout(host.saveResults, 1000);
        });
        const remove = Object.assign(document.createElement("button"), {
          type: "button", className: "effacer-resultat", textContent: "×", title: "Effacer ce résultat",
        });
        remove.setAttribute("aria-label", `Effacer : ${r.text}`);
        remove.addEventListener("click", () => {
          Bus.refresh(etat.app.delete_result(r.kind, r.id));
        });
        const line = document.createElement("div");
        line.className = "ligne";
        line.append(text);
        if (r.kind === "point" && !r.releve) {  // point de référence : sa fiche PDF, avec ses mesures
          const sheet = Object.assign(document.createElement("button"), {
            type: "button", className: "fiche", title: "Fiche PDF de ce point et de ses mesures (enregistrée directement)", disabled: "ficheEnCours" in document.body.dataset,
            innerHTML: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
              + 'aria-hidden="true"><path d="M7 3h7l5 5v13H7z M14 3v5h5" stroke-linejoin="round"/></svg>',
          });
          sheet.setAttribute("aria-label", `Fiche PDF : ${r.text}`);
          sheet.addEventListener("click", () => askFiche(r.id, r.text));
          line.append(sheet);
        }
        const edit = Object.assign(document.createElement("button"), {
          type: "button", className: "effacer-resultat", textContent: "✎", title: "Commentaire exporté avec le résultat",
        });
        edit.setAttribute("aria-label", `Commentaire : ${r.text}`);
        if (r.releve) edit.title = "Champs de l'objet";
        edit.addEventListener("click", () => {
          if (r.releve) return host.editReleve(r.id);
          comment.hidden = false;
          comment.focus();
        });
        line.append(edit, remove);
        li.append(line, comment);
        return li;
      }));
      if (focused) ol.querySelector(`[data-key="${focused}"]`)?.focus();
      showResultsInfo(list);
    }

    /** Libellé d'un résultat : point de référence (pastille, incertitude) ou mesure (symbole, point
     * d'arrivée, valeur, incertitude) ; autre forme : le texte tel quel. */
    function resultLabel(r) {
      const span = (className, textContent) => Object.assign(document.createElement("span"), { className, textContent });
      const label = span("libelle", "");
      const point = r.kind === "point" && r.text.match(/^Point (\S+) (±.+)$/);
      const measure = r.kind === "mesure" && r.text.match(/^(\S+) ([A-Za-z]\S*) (\d.*?) (± .+)$/);
      if (point) label.append(span("puce-point", point[1]), span("valeur", "Point de référence"), span("incert", point[2]));
      else if (measure) label.append(span("symbole", measure[1]), span("puce-point fin", measure[2]), span("valeur", measure[3]),
        span("incert", measure[4]));
      else label.textContent = r.text;
      if (r.confiance) {  // inclinaison de la photo : confirmée, en désaccord ou non vérifiable (cœur : Calibration.confidence)
        const etat = r.confiance.includes("désaccord") ? "desaccord" : r.confiance.includes("confirmée") ? "confirmee" : "non-verifiable";
        label.append(span(`confiance ${etat}`, r.confiance));
      }
      label.title = r.text;
      return label;
    }

    /** En-tête des résultats : points et mesures, exportés ou non ; accueil s'il n'y en a pas. */
    let shownResults = [];
    function showResultsInfo(list = shownResults) {
      shownResults = list;
      const measured = list.filter((r) => !r.releve);  // objets relevés : leur propre en-tête (saveReleve)
      const points = measured.filter((r) => r.kind === "point").length, others = measured.length - points;
      const parts = [points && `${points} point${points > 1 ? "s" : ""}`, others && `${others} mesure${others > 1 ? "s" : ""}`]
        .filter(Boolean);
      const done = Boolean(measured.length) && etat.exported !== null && etat.exported === etat.app.export_geojson();
      $("#resultats-infos").textContent = parts.length ? `${parts.join(" · ")} · ${done ? "exportés" : "non exportés"}` : "Aucune mesure";
      $("#resultats-infos").classList.toggle("a-exporter", Boolean(measured.length) && !done);
      $("#resultats-vide").hidden = Boolean(list.length);
    }

    // Vue du dessus (src/dessus.js) : photo reprojetée au sol sur la mini-carte
    // photo dont l'inclinaison, les voisines ont été demandées ; fiches de ses voisines (null : en lecture)
    let birdeyeAsked = null, birdeyeNearAsked = null, birdeyeNearChecked = null, birdeyeNearRaw = null, birdeyeNear = null;
    /** Fiches des photos voisines : { near (précédente, suivante), far (avant la précédente, après la suivante : raccords pour
     * le tangage seulement, voir Dessus.learnPitch) }. */
    async function birdeyeNeighbours(feature) {
      const read = (item, rel) => {
        const link = (item.links || []).find((l) => l.rel === rel);
        return link ? fetch(link.href).then((r) => (r.ok ? r.json() : null)).catch(() => null) : Promise.resolve(null);
      };
      const [prev, next] = await Promise.all([read(feature, "prev"), read(feature, "next")]);
      const far = await Promise.all([prev && read(prev, "prev"), next && read(next, "next")]);
      return { near: [prev, next].filter(Boolean), far: far.filter(Boolean) };
    }
    let birdeyeFor = null;  // photo pour laquelle la vue du dessus a été allumée : une autre photo l'éteint, rien n'est calculé sans clic
    let calageFor = null;  // photo dont « Largeur dans la visionneuse » demande le calage de la vue du dessus, sans affichage (jusqu'à ce qu'il soit fait)
    function updateBirdeye() {
      if ($("#dessus").checked && etat.photo && birdeyeFor && birdeyeFor !== etat.photo.id) $("#dessus").checked = false;
      if (calageFor && calageFor !== etat.photo?.id) calageFor = null;  // autre photo : calage interrompu avec la vue
      if (calageFor && etat.app?.birdeye_impossible(calageFor)) {  // pose arrivée impossible : pas d'attente jusqu'à « trop long »
        const pic = calageFor;
        calageFor = null;
        largeur.calibrated(pic, false);
      }
      const pose = etat.app && etat.photo ? JSON.parse(etat.app.birdeye_pose()) : null, shown = pose && pose.pic === etat.photo.id;
      $("#dessus").disabled = !shown;
      const on = shown && $("#dessus").checked;
      const silent = Boolean(shown && !on && calageFor);  // calage seul : les calculs de la vue, sans elle sur la carte
      if (etat.photo) Carte.showView(map, etat.photo.geometry.coordinates, host.coneHeading(), host.viewFov(), host.viewCross());  // cône retiré ou remis
      const inMap = (selector) => document.querySelector(selector);  // réglages de la vue du dessus : onglet Informations de la page (la carte peut être détachée)
      for (const id of ["#dessus-fine", "#dessus-voisines", "#dessus-bords", "#dessus-zone", "#dessus-sans-cache"])
        inMap(id).disabled = !on;
      inMap("#dessus-plat").disabled = !on || Boolean(pose?.flat);  // près d'un pont : sol plat imposé, case grisée (src/dessus.js)
      if (!on) {  // allumée : selon la vue (Dessus)
        for (const id of ["#dessus-verticales", "#dessus-caler-ortho", "#dessus-devers", "#dessus-tangage", "#dessus-tangage-force", "#dessus-raz"]) inMap(id).disabled = true;
      }
      inMap("#dessus-reglages").hidden = !on;  // vue du dessus allumée seulement
      showMapMeasureButton();
      if ((on || silent) && birdeyeAsked !== etat.photo.id) {
        birdeyeAsked = etat.photo.id;
        birdeyeNearAsked = null;
        birdeyeNearChecked = null;
        birdeyeNearRaw = null;
        birdeyeNear = null;
        etat.app.birdeye_neighbours("[]");
        etat.app.birdeye_far("[]");
        etat.app.birdeye_request();  // peut répondre tout de suite (déjà calée) : la pose est relue ensuite
      }
      // Voisines : fiches lues dès l'affichage (pour le tangage sur les raccords), inclinaison Python lancée seulement avec « Véhicule masqué »
      if (on && birdeyeNearAsked !== etat.photo.id) {
        birdeyeNearAsked = etat.photo.id;
        const feature = etat.photo;
        birdeyeNeighbours(feature).then(({ near, far }) => {
          if (etat.photo !== feature) return;
          const masked = inMap("#dessus-voisines").checked;
          birdeyeNearRaw = { near, far };
          birdeyeNear = [...near, ...far];
          etat.app.birdeye_far(JSON.stringify(far));
          etat.app.birdeye_neighbours(JSON.stringify(near), masked);
          if (masked) birdeyeNearChecked = feature.id;
          updateBirdeye();
        }).catch((error) => console.warn("Voisines vue du dessus :", error));
      } else if (on && inMap("#dessus-voisines").checked && birdeyeNearRaw && birdeyeNearChecked !== etat.photo.id) {
        birdeyeNearChecked = etat.photo.id;
        etat.app.birdeye_neighbours(JSON.stringify(birdeyeNearRaw.near), true);
      }
      Dessus.update(on || silent ? etat.photo : null, on || silent ? JSON.parse(etat.app.birdeye_pose()) : null, birdeyeNear, silent);
    }
    // Calage de la vue du dessus demandé par « Largeur dans la visionneuse » (src/largeur.js) : voir Largeur.init (setCalage)
    largeur.setCalage({
      /** { ok } si la photo est déjà calée (par la vue allumée ou par une demande précédente), undefined sinon. */
      state: (pic) => Dessus.calibrated(pic),
      /** Lance le calage ; faux si la photo affichée n'est plus celle demandée. Pose de la vue du dessus pas encore prête (photo tout juste
       * affichée, calcul en chargement) : le calage est gardé en attente et part dès que la pose arrive (refresh, updateBirdeye),
       * « Calage de la vue du dessus en cours… » restant affiché ; une photo dont la pose est impossible (pas 360°, ni cap, ni position :
       * App.birdeye_impossible) est refusée aussitôt (« impossible »), « trop long » restant le filet de src/largeur.js. */
      start(pic) {
        if (!etat.app || etat.photo?.id !== pic || etat.app.birdeye_impossible(pic)) return false;
        calageFor = pic;
        updateBirdeye();  // sans pose prête : rien de lancé, repris à son arrivée
        return true;
      },
    });
    // Activation de la largeur ↔ : terrain et panorama de la photo lus à l'avance (en cache), sans lancer le calage, qui ne part
    // qu'au déplacement d'une poignée latérale
    document.addEventListener("outil-visionneuse", (event) => {
      if (event.detail !== "largeur" || !etat.app || !etat.photo) return;
      const pose = JSON.parse(etat.app.birdeye_pose());
      if (pose && pose.pic === etat.photo.id) Dessus.prefetch(etat.photo, pose);
    });
    Dessus.onCalibrated((pic, ok, final) => {
      if (final && calageFor === pic) {  // premier signal (final faux) : la largeur s'affiche, le raffinement du tangage continue
        calageFor = null;
        updateBirdeye();  // calage seul fini : la vue est mise de côté, rallumée plus tard sans rien refaire
      }
      largeur.calibrated(pic, ok);
    });
    // Carte et visionneuse échangées (bouton ⇄ de la carte, ou longueur sur la carte) : la carte prend la place et la taille de
    // la visionneuse, et inversement. Deux gabarits vides gardent la mise en page, #vue et #carte se posent dessus. Carte
    // détachée : déjà à part, rien à échanger.
    const viewerSlot = $("#place-vue"), mapSlot = $("#place-carte");
    function placeSwapped() {
      const ratio = window.devicePixelRatio || 1;
      const snap = (v) => Math.round(v * ratio) / ratio;
      const set = (name, rect) => {
        const left = snap(rect.left), top = snap(rect.top);
        const width = snap(rect.right) - left, height = snap(rect.bottom) - top;
        for (const [side, val] of [["left", left], ["top", top], ["width", width], ["height", height]]) {
          document.body.style.setProperty(`--${name}-${side}`, `${val}px`);
        }
      };
      set("place-vue", viewerSlot.getBoundingClientRect());
      set("place-carte", mapSlot.getBoundingClientRect());
      map.syncPixelRatio(true);
      window.dispatchEvent(new Event("resize"));  // visionneuse à la nouvelle taille
    }
    // Gabarits redimensionnés : positions relues à l'image suivante (relues dans l'observateur même, elles redimensionnent la carte observée par
    // MapLibre : « ResizeObserver loop completed with undelivered notifications »)
    let swapFrame = 0;
    const swapWatch = new ResizeObserver(() => {
      cancelAnimationFrame(swapFrame);
      swapFrame = requestAnimationFrame(placeSwapped);
    });
    let userSwap = false, measureSwap = false;  // échange en cours ; demandé par le bouton ; par la mesure
    function setSwapped(on) {
      if (on === etat.swapped || (on && etat.mapWindow)) return;
      // Échange dans un sens ou l'autre : rien ne s'arrête (outils, mesures, la vue du dessus, tracés) ; la photo et la carte se redessinent à leur
      // nouvelle taille (resize de la fenêtre, ResizeObserver de la carte).
      etat.swapped = on;
      swapButton.setAttribute("aria-pressed", String(on));
      // carte en grand ou détachée : mesure et la vue du dessus d'un clic
      measureButton.hidden = exportButton.hidden = !on && !etat.mapWindow;  // faucon et capture : toujours là (showMapMeasureButton)
      showMapMeasureButton();  // outil de la mesure : avec le bouton
      swapLabel();
      if (on) {
        setColumnFolded(false);
        setFolded(false);
        mapSlot.style.height = `${mapBox.getBoundingClientRect().height}px`;
      }
      viewerSlot.hidden = mapSlot.hidden = !on;
      document.body.classList.toggle("carte-en-grand", on);
      syncSwap();  // boutons de repli : la carte en grand les garde (colonne, petite visionneuse)
      if (on) {
        placeSwapped();
        swapWatch.observe(viewerSlot);
        swapWatch.observe(mapSlot);
      } else {
        swapWatch.disconnect();
        cancelAnimationFrame(swapFrame);
        map.resize();
        window.dispatchEvent(new Event("resize"));
      }
    }
    // Téléphone en portrait ou en paysage (mêmes conditions que style.css) : pas de carte en grand ; le bouton ne fait que permuter haut et
    // bas (portrait) ou gauche et droite (paysage) (une seule classe « vues-permutees », gardée à la rotation ; mise en page dans
    // style.css), la carte et la visionneuse gardent leurs outils
    const portraitSwap = window.matchMedia(REQUETE_MOBILE);
    const paysageSwap = window.matchMedia(REQUETE_PAYSAGE);
    const wantSwap = () => setSwapped(!document.fullscreenElement && !portraitSwap.matches && (userSwap || measureSwap));
    const swapButton = Object.assign(document.createElement("button"), { type: "button", className: "echanger-vues",
      innerHTML: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4"/></svg>', ariaLabel: "Échanger la carte et la visionneuse" });
    swapButton.setAttribute("aria-pressed", "false");
    // Mode mobile : infobulle et aria-label disent l'action
    const permuted = () => document.body.classList.contains("vues-permutees");
    function swapLabel() {
      const on = portraitSwap.matches ? permuted() : etat.swapped;
      const [premier, second] = paysageSwap.matches ? ["à gauche", "à droite"] : ["en haut", "en bas"];
      swapButton.title = portraitSwap.matches ? (on ? `Visionneuse ${premier}, carte ${second}` : `Carte ${premier}, visionneuse ${second}`)
        : on ? "Remettre la carte et la visionneuse à leur place" : "Échanger la carte et la visionneuse (place et taille)";
      swapButton.setAttribute("aria-label", portraitSwap.matches ? swapButton.title : "Échanger la carte et la visionneuse");
    }
    for (const mq of [portraitSwap, paysageSwap]) mq.addEventListener("change", () => {  // paysage ↔ portrait : libellé à refaire
      if (portraitSwap.matches) userSwap = false;  // carte en grand quittée en entrant dans le mode mobile
      wantSwap();
      swapButton.setAttribute("aria-pressed", String(portraitSwap.matches ? permuted() : etat.swapped));
      swapLabel();
    });
    swapLabel();
    swapButton.addEventListener("click", () => {
      if (portraitSwap.matches) {
        document.body.classList.toggle("vues-permutees");
        swapButton.setAttribute("aria-pressed", String(permuted()));
        swapLabel();
        map.resize();
        window.dispatchEvent(new Event("resize"));  // visionneuse à sa nouvelle place
        return;
      }
      userSwap = !etat.swapped;
      if (!userSwap) measureSwap = false;  // remis en place à la main, même pendant la mesure
      wantSwap();
    });
    // Colonne de la carte en une seule étiquette : le bouton rejoint le groupe de MapLibre (sans boutons de zoom) (créé avant, par Carte.createMap) ;
    // le contrôle ajouté ne garde qu'un conteneur vide
    map.addControl({
      onAdd: () => {
        (map.getContainer().querySelector(".maplibregl-ctrl-top-left .maplibregl-ctrl-group") || Object.assign(document.createElement("div"),
          { className: "maplibregl-ctrl maplibregl-ctrl-group" })).append(swapButton);
        return Object.assign(document.createElement("div"), { hidden: true });
      },
      onRemove: () => {},
    }, "top-left");
    // Règle du bouton de mesure : même dessin que les boutons de la visionneuse (viewBox 24, trait 2, extrémités rondes), partagé avec l'attente (Attente)
    const RULER = Attente.icones.regle;
    // Carte en grand ou détachée : « Mesurer une longueur », sans passer par le mode du bandeau (même mesure que le mode « carte »)
    const measureButton = Object.assign(document.createElement("button"), { type: "button", className: "mesurer-carte", hidden: true,
      innerHTML: RULER + "<span>Mesurer sur la carte</span>" });
    // Outil du bouton : longueur ou surface (Dessus.setTool)
    const toolSelect = Object.assign(document.createElement("select"), { className: "outil-carte", hidden: true,
      title: "Outil de mesure sur la carte : longueur (deux clics) ou surface (contour, refermé en recliquant le dernier sommet)" });
    toolSelect.append(new Option("Longueur", "longueur"), new Option("Surface", "surface"));
    toolSelect.addEventListener("change", () => {
      Dessus.setTool(toolSelect.value);
      host.applyMeasureUi();
    });
    measureButton.setAttribute("aria-pressed", "false");
    measureButton.addEventListener("click", () => {
      const on = etat.measuring && $("#mode").value === "carte";
      if (on) return $("#mesure").click();  // arrêt, comme le bouton « Mesure »
      if ($("#mode").value !== "carte") {
        $("#mode").value = "carte";
        $("#mode").dispatchEvent(new Event("change"));
      }
      if (!etat.measuring) $("#mesure").click();
    });
    // Faucon : la vue du dessus de la photo affichée, d'un clic (le même que l'interrupteur caché « #dessus ») ; une autre photo l'éteint (updateBirdeye)
    for (const icon of document.querySelectorAll(".icone-dessus")) icon.innerHTML = Attente.icones.faucon;  // fiches « Vue du dessus » (onglet Informations) : le dessin du bouton de la carte, partagé
    const birdeyeButton = Object.assign(document.createElement("button"), { type: "button", className: "birdeye-carte", hidden: true,
      ariaLabel: "Vue du dessus" });
    birdeyeButton.innerHTML = Attente.icones.faucon;  // même dessin que l'attente de la vue du dessus (Attente)
    birdeyeButton.setAttribute("aria-pressed", "false");
    birdeyeButton.addEventListener("click", () => {
      $("#dessus").checked = !$("#dessus").checked;
      $("#dessus").dispatchEvent(new Event("change"));
    });
    const SIZED = (svg) => svg.replace("<svg ", '<svg width="24" height="24" ');  // taille des boutons de la carte
    // Capture de la carte entière telle qu'affichée (fond, filaire, mesures, vue du dessus si elle est allumée), sans les contrôles, téléchargée en PNG
    const captureButton = Object.assign(document.createElement("button"), { type: "button", className: "capture-carte", hidden: true,
      innerHTML: SIZED(Attente.icones.appareil),  // appareil photo, dessin partagé avec l'attente (Attente)
      title: "Capture de la carte entière en image PNG : fond, tracés, mesures et vue du dessus si elle est allumée, sans les boutons ni l'échelle", ariaLabel: "Capture de la carte" });
    // Attente au centre de la carte (petite, en grand ou détachée : son conteneur, Attente) tant que le fichier se prépare ; coche à la fin,
    // croix et message visible en cas d'échec
    captureButton.addEventListener("click", async () => {
      captureButton.disabled = true;
      let attente = null;
      try {
        const save = await saveAs(await photoFileName("Carte", "png"), "image/png");  // au clic
        if (!save) return;
        attente = Attente.start(map.getContainer(), { icone: Attente.icones.appareil, message: "" });
        const blob = await Carte.capture(map, { nue: true });
        await save(blob);
        attente.ok();
      } catch (error) {
        Bus.notice(echec("Capture de la carte impossible", error, "Capture de la carte :"));
        attente?.echec("Capture impossible");
      } finally {
        captureButton.disabled = false;
        showMapMeasureButton();
      }
    });
    // Export géoréférencé de la vue du dessus pour un SIG (GeoTIFF en Lambert 93) ; grisé quand la vue du dessus est éteinte
    const exportButton = Object.assign(document.createElement("button"), { type: "button", hidden: true, className: "capture-carte",
      // fichier dont le coin est replié, marqué « TIF » ; dessin partagé avec l'attente (Attente)
      innerHTML: SIZED(Attente.icones.tif),
      title: "Vue du dessus géoréférencée pour un SIG (QGIS…) : GeoTIFF en Lambert 93, la vue seule, sans fond de carte ni mesures",
      ariaLabel: "Export géoréférencé de la vue du dessus" });
    // Comme la capture : boîte « Enregistrer sous » demandée au clic (avant le calcul, pour garder le geste de l'utilisateur), annulation silencieuse ;
    // grisé pendant l'export, son état revient avec showMapMeasureButton
    exportButton.addEventListener("click", async () => {
      exportButton.disabled = true;
      let attente = null;
      try {
        const save = await saveAs(await photoFileName("Dessus", "tif"), "image/tiff");  // au clic
        if (!save) return;
        attente = Attente.start(map.getContainer(), { icone: Attente.icones.tif, message: "" });
        const file = await Dessus.exportView();
        if (!file) {
          Bus.notice("Vue du dessus pas encore prête : export géoréférencé impossible pour l'instant.");
          attente.echec("Vue pas encore prête");
          return;
        }
        await save(file.blob);
        attente.ok();
      } catch (error) {
        Bus.notice(echec("Export géoréférencé impossible", error, "Export géoréférencé :"));
        attente?.echec("Export impossible");
      } finally {
        showMapMeasureButton();
      }
    });
    const placeBar = Object.assign(document.createElement("div"), { className: "maplibregl-ctrl place-mesurer" });
    // Annuler, refaire, tout effacer sur la carte en grand ou détachée (les mêmes fonctions que les boutons de la barre de la visionneuse, qui
    // ne sont plus sous la main) : les boutons de la barre sont cliqués, leur état grisé recopié. Dans l'étiquette de la mesure.
    const undoGroup = Object.assign(document.createElement("div"), { className: "mesure-annuler" });
    const undoButtons = [["#effacer", "Annuler le dernier geste de mesure (Ctrl+Z)"], ["#refaire", "Refaire (Ctrl+Y)"],
      ["#tout-effacer", "Tout effacer : mesures et points de la session"]].map(([id, title]) => {
      const source = $(id);
      const button = Object.assign(document.createElement("button"), { type: "button", hidden: true,
        innerHTML: source.innerHTML, title, ariaLabel: source.getAttribute("aria-label") });
      button.addEventListener("click", () => source.click());
      new MutationObserver(() => { button.disabled = source.disabled; }).observe(source, { attributes: true, attributeFilter: ["disabled"] });
      button.disabled = source.disabled;
      undoGroup.append(button);
      return button;
    });
    // Étiquette unique (carte en grand ou détachée) : Mesure, outil (quand la mesure est en cours), séparateur, annuler / rétablir / supprimer,
    // séparateur, vue du dessus, séparateur, capture et export TIF. Deux rangées, côte à côte ; l'une sous l'autre (« deux-lignes ») si la place manque :
    // 1) Mesure et annulation ; 2) vue du dessus, capture et export.
    const separateur = () => Object.assign(document.createElement("span"), { className: "separateur" });
    const measureLabel = Object.assign(document.createElement("div"), { className: "etiquette-mesure" });
    const toolGroup = document.createElement("div");  // outil, séparateur, annulation
    toolGroup.append(toolSelect, separateur(), undoGroup);
    const rowMeasure = document.createElement("div");
    rowMeasure.append(measureButton, toolGroup);
    const rowExports = document.createElement("div");  // vue du dessus (placée par showMapMeasureButton), séparateur, capture et export
    const birdeyeSlot = Object.assign(document.createElement("div"), { className: "emplacement-dessus" });
    const exportsGroup = document.createElement("div");
    exportsGroup.append(captureButton, exportButton);
    rowExports.append(birdeyeSlot, separateur(), exportsGroup);
    measureLabel.append(rowMeasure, Object.assign(separateur(), { className: "separateur separateur-rangees" }), rowExports);
    placeBar.append(measureLabel);
    map.addControl({
      onAdd: () => placeBar,
      onRemove: () => {},
    }, "top-left");
    /** Place de l'étiquette de la mesure (carte en grand ou détachée), d'après les largeurs mesurées, sans seuil en dur. Dans l'ordre, le
     * premier qui tient : 1) rangée du haut, à gauche du filigrane de la carte (collé à la recherche), sur une ligne puis sur deux ;
     * 2) idem, le filigrane passé sous le requêteur (classe « filigrane-dessous » sur la carte) ; 3) rangée sous le requêteur (et le filigrane),
     * toute la largeur de la carte. Vue du dessus, capture et export sont dans la même étiquette (sur la même ligne, ou la seconde ligne de l'étiquette). Tout est recalculé à partir des largeurs naturelles (classes retirées d'abord) :
     * pas d'oscillation. */
    function placeMesure() {
      const container = map.getContainer(), search = container.querySelector(".recherche");
      const markNode = $carte("#filigrane-carte"), mark = markNode?.getClientRects().length ? markNode : null;  // masqué (carte détachée) : rien à contourner
      const request = container.querySelector(".requeteur");
      if (!search || !request || !measureLabel.getClientRects().length) return;  // carte à sa place, ou étiquette masquée : rien à placer
      container.classList.remove("filigrane-dessous");
      measureLabel.classList.remove("deux-lignes");
      placeBar.style.maxWidth = placeBar.style.top = "";
      const box = placeBar.getBoundingClientRect(), left = box.left, scale = box.width / (placeBar.offsetWidth || 1) || 1;
      const containerRect = container.getBoundingClientRect();
      const searchLeft = search.getBoundingClientRect().left, margin = 8 * scale;
      const markRect = mark ? mark.getBoundingClientRect() : null;
      const markLeft = searchLeft - (markRect ? markRect.width + 6 * scale : 0);
      const one = measureLabel.getBoundingClientRect().width;
      // [filigrane dessous, largeur libre, ligne sous le requêteur] par configuration, dans l'ordre de préférence
      const configs = [[false, markLeft - left - margin, false], [true, searchLeft - left - margin, false],
        [true, containerRect.right - left - 10 * scale, true]];
      let choice = configs.find(([, width]) => one <= width);
      if (!choice) {
        measureLabel.classList.add("deux-lignes");
        const two = measureLabel.getBoundingClientRect().width;
        measureLabel.classList.remove("deux-lignes");
        choice = configs.find(([, width]) => two <= width) || configs[2];
      }
      const [below, width, under] = choice;
      container.classList.toggle("filigrane-dessous", below);
      measureLabel.classList.toggle("deux-lignes", one > width);
      if (under) {
        const bottom = Math.max(request.getBoundingClientRect().bottom, markRect ? markRect.bottom : 0);
        placeBar.style.top = `${(bottom + 4 * scale - box.top) / scale}px`;
      }
      placeBar.style.maxWidth = `${Math.max(width, 0) / scale}px`;
    }
    let placeRaf = 0;
    const schedulePlaceMesure = () => {
      if (!placeRaf) placeRaf = requestAnimationFrame(() => { placeRaf = 0; placeMesure(); });
    };
    new ResizeObserver(schedulePlaceMesure).observe(map.getContainer());
    new ResizeObserver(schedulePlaceMesure).observe(measureLabel);
    new ResizeObserver(schedulePlaceMesure).observe(birdeyeButton);
    window.addEventListener("resize", schedulePlaceMesure);

    /** Bouton de la carte en grand : enfoncé pendant la mesure, grisé sans photo 360° (pas de vue du dessus). */
    function showMapMeasureButton() {
      // Faucon : carte à sa place (à droite), au sommet de l'étiquette verticale (sans capture) ; carte en grand (à gauche) ou détachée, dans la
      // rangée de la mesure, entre l'outil et la capture, comme avant. Il change de place à chaque échange des vues.
      const column = map.getContainer().querySelector(".maplibregl-ctrl-top-left .maplibregl-ctrl-group");
      if (etat.swapped || etat.mapWindow) {
        if (birdeyeButton.parentNode !== birdeyeSlot) birdeyeSlot.append(birdeyeButton);  // un seul nœud, déplacé : écouteurs gardés
      } else if (column) {
        if (birdeyeButton.parentNode !== column || column.firstChild !== birdeyeButton) column.prepend(birdeyeButton);  // au sommet de la pile
      }
      captureButton.hidden = !(etat.swapped || etat.mapWindow);
      for (const button of undoButtons) button.hidden = !(etat.swapped || etat.mapWindow);  // carte à sa place : la barre de la visionneuse les a
      birdeyeButton.hidden = !(etat.swapped || etat.mapWindow) && !column;
      const on = etat.measuring && $("#mode").value === "carte";
      measureButton.setAttribute("aria-pressed", String(on));
      measureButton.classList.toggle("mesure-en-cours", on);  // pulse tant que la longueur ou la surface est en cours
      measureButton.innerHTML = `${RULER}<span>${on ? "Arrêter la mesure" : "Mesurer sur la carte"}</span>`;
      measureButton.title = on ? "Arrêter la mesure sur la carte"
        : "Mesurer sur la carte (longueur ou surface), sur la vue du dessus si elle est allumée, sinon sur le fond de carte";
      measureButton.disabled = !on && $("#mode").disabled;
      toolSelect.hidden = !on || measureButton.hidden;
      placeMesure();
      const bird = $("#dessus").checked;
      birdeyeButton.setAttribute("aria-pressed", String(bird));
      birdeyeButton.disabled = $("#dessus").disabled;
      exportButton.disabled = !bird || $("#dessus").disabled;  // rien de la vue du dessus à exporter ; la capture, elle, marche toujours
      birdeyeButton.title = bird ? "Éteindre la vue du dessus"
        : "Vue du dessus de cette photo (calculée pour elle seule : une autre photo l'éteint)";
    }
    Dessus.setup(map, (on) => {
      measureSwap = on;
      wantSwap();
    });
    // Inclinaison de la photo tirée de la route par la vue du dessus (calage, curseurs) : reprise par la droite de « Largeur dans
    // la visionneuse », refaite si elle change (gardée par photo : une autre photo ne la reçoit pas)
    Dessus.onTilt((pic, tilt) => {
      if (etat.app?.birdeye_tilt_set(pic, tilt)) largeur.changed();
    });

    /** Mode « Mesure sur la carte » : clics sur la carte en grand, tant que « Mesure » est enfoncé (la vue du dessus s'allume à part). */
    function syncMapMeasure() {
      Dessus.setMeasuring(etat.measuring && $("#mode").value === "carte");
    }
    $("#dessus").addEventListener("change", (event) => {
      if (event.target.checked && etat.photo) {
        const pose = etat.app ? JSON.parse(etat.app.birdeye_pose()) : null;
        if (pose && pose.pic === etat.photo.id) Dessus.frameCalage(pose);
        else map.jumpTo({ center: etat.photo.geometry.coordinates });
      }
      birdeyeFor = event.target.checked && etat.photo ? etat.photo.id : null;
      updateBirdeye();
    });
    document.querySelector("#dessus-voisines").addEventListener("change", updateBirdeye);  // voisines à lire

    showMapMeasureButton();  // faucon à sa place de départ
    return {
      setSwapped, wantSwap, updateBirdeye, showResults, swapButton, measureButton, birdeyeButton,
      captureButton, exportButton, showMapMeasureButton, syncMapMeasure, showResultsInfo,
    };
  },
};

export { Resultats };
