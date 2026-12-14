// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Choix de la photo sur la carte (clic, photo la plus proche, survol), photo affichée et son filaire, carte
// détachée dans une fenêtre, droite de mesure et longueur tracées sur la carte, objets de la couche recalés ou posés,
// mesures exportées revues sur leur photo. Sorti de la page (app.js) : Choix.init s'exécute à la même place.

import { Attente } from "./attente.js";
import { Bus } from "./bus.js";
import { Carte } from "./carte.js";
import { Couche } from "./couche.js";
import { Dessus } from "./dessus.js";
import { REQUETE_MOBILE } from "./disposition.js";
import { Fiche } from "./fiche.js";
import { echec } from "./erreurs.js";

const Choix = {
  /** Branche le choix de la photo sur la page ; host : etat (état partagé), fonctions de la page, et noms
   * déclarés plus bas (lus à chaque appel). Rend ce dont la page se sert ailleurs. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    // Éléments du cadre de la carte (#avis-carte, #fond, #filigrane-carte…) : cherchés dans la carte, là où elle se trouve (détachée, elle est dans le
    // document de la fenêtre à part, que `document.querySelector` ne voit pas)
    const $carte = (selector) => map.getContainer().querySelector(selector);
    const {
      map, etat, showPhotoInfo, passesFilter, filterActive, viewer, showOverViewer,
      setSwapped, mapBox, setFolded, grip, swapButton, measureButton, captureButton,
      exportButton, store, showFavorites, photoProducer, updateProducers, showPlace, largeur, showMapMeasureButton,
    } = host;

    // Choix de la photo sur la carte ---------------------------------------------------------

    map.on("click", (event) => {
      if (Dessus.calageOrtho.active()) return;  // calage sur l'orthophoto : un clic à côté d'une poignée ne change pas de photo
      if (etat.measuring && $("#mode").value === "carte") {  // mesure sur la carte : jamais d'autre photo ouverte d'un clic
        const done = Dessus.addPoint(event.lngLat);
        if (done?.kind === "surface") Bus.refresh(etat.app.add_map_area(JSON.stringify(done.ring)));
        else if (done) Bus.refresh(etat.app.add_map_length(done.a[0], done.a[1], done.b[0], done.b[1], done.length, done.error, done.photos));
        else Bus.refresh();  // Effacer : le départ se retire
        host.applyMeasureUi();
      } else if (etat.placing) placeOnMap(event.lngLat);
      else if (etat.addingObject) host.addObjectAt(event.lngLat);
      else if ($("#fenetre-profil").open) return;  // profil ouvert : un clic raté près des curseurs de bord ne change pas de photo (ni ne ferme le profil)
      else {
        // Mesure exportée de la couche sous le clic : revue sur sa photo ; sinon la photo la plus proche
        const { x, y } = event.point, layers = ["couche-traits", "couche-points"].filter((l) => map.getLayer(l));
        const hit = etat.overlay && !etat.measuring && layers.length
          ? map.queryRenderedFeatures([[x - 6, y - 6], [x + 6, y + 6]], { layers })
          .find((f) => etat.overlay.features[f.id]?.properties.photo_ref) : null;
        if (hit) reviewMeasure(hit.id);
        else openNearest(event.lngLat.lng, event.lngLat.lat);
      }
    });

    // Relevé : « Placer sur la carte », puis un clic sur la carte pose l'objet là (sans visée) ; Échap annule
    const PLACING_MSG = "Relevé : cliquez sur la mini-carte l'emplacement de l'objet (zoomez pour être précis) ; Échap pour annuler.";
    function setPlacing(on) {
      etat.placing = on;
      map.getCanvas().style.cursor = on ? "crosshair" : "";
      $("#placer-carte").textContent = on ? "Annuler (Échap)" : "📍 Placer sur la carte";
      $("#placer-carte").setAttribute("aria-pressed", String(on));
      if (on) Bus.status(PLACING_MSG, "", { tenir: true });
      else Bus.status("", "", { fin: PLACING_MSG });
    }
    function placeOnMap(lngLat) {
      setPlacing(false);
      Bus.refresh(etat.app.keep_map(lngLat.lng, lngLat.lat));
      host.editReleve(null, true);
    }
    $("#placer-carte").addEventListener("click", () => setPlacing(!etat.placing));

    function onLineEscape(event) {  // aussi dans la carte détachée (toggleMapWindow)
      if (event.key === "Escape" && Dessus.cancelStart()) host.applyMeasureUi();  // tracé d'une mesure sur la carte
      if (event.key === "Escape" && etat.placing) {
        setPlacing(false);
        Bus.refresh();
      }
      if (event.key === "Escape" && etat.addingObject) host.setAddingObject(false);
    }
    document.addEventListener("keydown", onLineEscape);

    /** Photo la plus proche du point (lng, lat), qui passe le filtre ; avec un cap `heading`
     * (degrés), celle d'un véhicule roulant dans ce sens à 90° près, à défaut la plus proche. */
    let nearestToken = 0;
    async function openNearest(lng, lat, heading = null, radius = null) {  // radius : voir Carte.photosNear
      const token = ++nearestToken;
      const attente = Attente.start($("#vue"), { icone: Attente.icones.epingle, message: "Recherche de la photo" });  // au centre de la visionneuse
      const sameWay = (feature) => {
        const azimuth = Number(feature.properties?.["view:azimuth"]);
        return Number.isFinite(azimuth) && Math.abs(((azimuth - heading) % 360 + 540) % 360 - 180) < 90;
      };
      try {
        const feature = (heading != null
          ? await Carte.nearestPhoto(map, lng, lat, (f) => passesFilter(f) && sameWay(f), radius) : null)
          || await Carte.nearestPhoto(map, lng, lat, passesFilter, radius);
        if (token !== nearestToken) { attente.fin(); return; }
        if (!feature) {
          showPhotoInfo(null, !filterActive() ? "Aucune photo près de ce point : cliquez sur le filaire orange."
            : etat.app ? `Aucune photo près de ce point avec le filtre (${etat.app.filter_text()}).`
            : "Filtre en attente du calcul, encore en chargement : cliquez à nouveau dans un instant.");
          attente.echec("Aucune photo près de ce point");
          return;
        }
        openPhoto(feature);
        attente.ok();
      } catch (error) {
        if (token !== nearestToken) { attente.fin(); return; }
        showPhotoInfo(null, echec("Recherche impossible", error, "Recherche d'une photo :"));
        attente.echec("Recherche impossible");
      }
    }

    // Hors mesure, pointeur sur un objet de la couche : ce que font ses clics (attachViewer), une bulle de
    // chaque côté du pointeur (clic gauche à gauche), au style des étiquettes du bas de la visionneuse
    const objectTip = Object.assign(document.createElement("div"), { id: "bulle-objet", hidden: true });
    objectTip.append(Object.assign(document.createElement("p"), { className: "gauche", textContent: "Clic gauche : recaler le point" }),
      Object.assign(document.createElement("p"), { className: "droite", textContent: "Clic droit : fiche de l'objet" }));
    document.body.append(objectTip);
    // Affichées après 2 s de pointeur immobile sur l'objet ; tout mouvement les retire et relance l'attente
    let tipTimer = null;
    const hideTip = () => { clearTimeout(tipTimer); objectTip.hidden = true; };
    viewer.addEventListener("pointermove", (event) => {
      hideTip();
      if (etat.measuring || !event.composedPath().some((el) => el.dataset?.objet !== undefined)) return;
      Object.assign(objectTip.style, { left: `${event.clientX}px`, top: `${event.clientY}px` });
      tipTimer = setTimeout(() => { objectTip.hidden = etat.measuring; }, 2000);
    });
    for (const type of ["pointerleave", "pointerdown", "wheel"]) viewer.addEventListener(type, hideTip);

    // Clic droit dans la visionneuse en mesure : sélection d'un point, pas de menu du navigateur
    viewer.addEventListener("contextmenu", (event) => {
      // hors mesure, sur un objet de la couche : sa fiche (attachViewer), pas de menu non plus
      if (etat.measuring || event.composedPath().some((el) => el.dataset?.objet !== undefined)) event.preventDefault();
    });

    // Point sélectionné déplacé de 1 cm par un cran de molette (voir onNudgeWheel) : largeur, le long de la droite de
    // mesure, dans le sens vu sur la photo (Maj + molette : ← →) ou en s'éloignant de la caméra (molette : ↑ ↓) ;
    // hauteur, monté ou descendu (molette). Entrée termine son calage.
    function onNudgeKey(event) {
      if (event.key !== "Enter" || !etat.app || !etat.measuring || !etat.pointSelected) return;
      if (event.target.closest?.("input, select, textarea, button")) return;  // champ ou bouton actif
      event.preventDefault();
      event.stopPropagation();
      Bus.refresh(etat.app.finish_point());  // calage terminé
    }
    document.addEventListener("keydown", onNudgeKey, true);

    // Molette : un cran = un pas (point sélectionné : 1 cm ; objet en recalage : 0,05°), le deltaY cumulé des pavés tactiles
    // ne donnant un pas qu'à chaque WHEEL_STEP ; vers le haut = ↑, vers le bas = ↓ ; Maj + molette (ou deltaX d'un pavé) : → et ←.
    // Elle ne sert ici que si un point est sélectionné (sur la visionneuse) ou un objet en recalage (partout, même sur la carte) ;
    // sinon elle garde son rôle (zoom). Sur une poignée de la largeur ↔, la loupe (largeur.js) la prend avant : l'outil est exclusif
    // d'un point sélectionné ; en recalage d'objet, la molette règle l'objet même sur une poignée.
    const WHEEL_STEP = 100, WHEEL_IDLE = 400;
    let wheelSum = { x: 0, y: 0 }, wheelTimer = null;
    function onNudgeWheel(event) {
      const picking = etat.app && etat.measuring && etat.pointSelected && event.composedPath().includes(viewer);
      const moving = host.movingId() !== null;
      if ((!picking && !moving) || event.ctrlKey) return;  // Ctrl + molette : zoom du navigateur
      event.preventDefault();
      event.stopPropagation();
      const unit = event.deltaMode === 0 ? 1 : WHEEL_STEP;  // lignes ou pages : un cran par événement
      const horizontal = event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY);
      const delta = (horizontal ? (event.deltaX || event.deltaY) : event.deltaY) * unit;
      wheelSum[horizontal ? "x" : "y"] += delta;
      wheelSum[horizontal ? "y" : "x"] = 0;
      clearTimeout(wheelTimer);
      wheelTimer = setTimeout(() => { wheelSum = { x: 0, y: 0 }; }, WHEEL_IDLE);
      const sum = horizontal ? wheelSum.x : wheelSum.y;
      const steps = Math.trunc(sum / WHEEL_STEP);
      if (!steps) return;
      wheelSum[horizontal ? "x" : "y"] -= steps * WHEEL_STEP;
      for (let i = 0; i < Math.abs(steps); i++) {
        // vers le haut (deltaY < 0) : ↑ ; vers le bas : ↓ ; horizontale : deltaX > 0 : →
        const direction = horizontal ? (steps > 0 ? "right" : "left") : (steps < 0 ? "up" : "down");
        if (moving) shiftObject(direction);
        else Bus.refresh(etat.app.nudge_point(direction));
      }
    }
    document.addEventListener("wheel", onNudgeWheel, { capture: true, passive: false });

    /** Nom de l'objet n° id de la couche dans sa fiche : sa colonne id (ou nom), sinon son rang. */
    function overlayObjectName(id) {
      const p = etat.overlay.features[id].properties;
      return String(p.id ?? p.nom ?? id + 1);
    }

    /** Données de la fiche de l'objet n° id de la couche (voir buildFiche, ficheModel) : ses attributs (sans
     * les colonnes techniques d'un relevé), sa position (premier sommet), la photo de son cadrage
     * automatique : celle de son recalage, sinon la photo affichée s'il y est dessiné, sinon la plus proche. */
    // own : sans la photo affichée (fiches de tous les objets : chacun sur sa photo, quelle que soit la photo affichée) ;
    // seq : la plus proche dans cette séquence seulement (sans recalage ni photo d'origine), à défaut la plus proche
    async function overlayFicheData(id, columns = null, own = false, seq = null) {
      const f = etat.overlay.features[id];
      let [lon, lat] = f.geometry.coordinates;
      while (Array.isArray(lon)) [lon, lat] = lon;  // ligne, polygone : premier sommet
      const inSeq = seq && (await Carte.nearestPhoto(map, lon, lat, (p) => p.collection === seq && passesFilter(p)).catch(() => null))?.id;
      const pic = inSeq || f.properties.photo_ref || Object.keys(f.recalages || {})[0]
        || (host.overlayAt.has(id) && !own ? etat.photo?.id : null)
        || (await Carte.nearestPhoto(map, lon, lat, passesFilter).catch(() => null))?.id || null;
      // Colonnes choisies, dans leur ordre (askFiche) ; texte ajouté après la valeur de l'étiquette repris ici
      const props = host.overlayProperties(f);
      const suffixes = Object.fromEntries(host.overlayLabels().filter((l) => l.column && l.suffix.trim()).reverse()
        .map((l) => [l.column, l.suffix.trim()]));  // même colonne aux deux : celui de la première
      const attributes = (columns || Object.keys(props).filter((c) => !(etat.overlay.techniques || []).includes(c))).map((c) => {
        const text = Couche.format(props[c]);
        return [c, text && suffixes[c] ? `${text} ${suffixes[c]}` : text];
      });
      return { name: overlayObjectName(id), lon, lat, attributes, rows: [], texts: [], photo: pic, kind: null,
        bounds: [[lon, lat], [lon, lat]] };
    }

    /** Mesure exportée (App._records : vue_ref) revue sur sa photo : ses repères tels que dessinés quand elle a
     * été prise ([[cap, élévation]] en radians), ou null (autre photo, autre objet). */
    function overlayView(id) {
      const p = etat.overlay.features[id]?.properties || {};
      if (!p.vue_ref || p.photo_ref !== etat.photo?.id) return null;
      try {
        const view = JSON.parse(p.vue_ref);
        return Array.isArray(view) && view.length && view.every((v) => v.length === 2 && v.every(Number.isFinite)) ? view : null;
      } catch {
        return null;
      }
    }

    /** Repères d'une partie o de la couche (App.overlay_marks) dans la photo affichée : mesure exportée revue sur
     * sa photo telle que prise, sinon recalage dans cette photo compris ; { kind, pts: [[cap, élévation]] }. */
    function overlayPoints(o) {
      const view = overlayView(o.id);
      if (view) return { kind: view.length > 1 ? "ligne" : "point", pts: view };
      const [dyaw, dpitch] = etat.overlay.features[o.id]?.recalages?.[etat.photo?.id]?.decalage || [0, 0];
      return { kind: o.kind, pts: o.points.map(([yaw, pitch]) => [yaw + dyaw, pitch + dpitch]) };
    }

    /** Mesure exportée n° id de la couche revue : sa photo ouverte, cadrée sur elle comme la fiche. */
    async function reviewMeasure(id) {
      const pic = etat.overlay.features[id]?.properties.photo_ref;
      if (!pic || etat.measuring) return;
      try {
        if (etat.photo?.id !== pic) await host.openPhotoReady(pic);
        host.frameView(overlayView(id));
      } catch (error) {
        Bus.notice(echec("Mesure : photo non ouverte", error, "Revue d'une mesure :"));
      }
    }

    /** Repère de l'objet n° id de la couche dans la photo affichée, recalage compris : [[cap, élévation]], ou []. */
    function overlayEnds(id) {
      const view = overlayView(id);
      if (view) return view;
      const at = host.overlayAt.get(id);
      if (!at) return [];
      const [dyaw, dpitch] = etat.overlay.features[id].recalages?.[etat.photo?.id]?.decalage || [0, 0];
      return [[at.yaw + dyaw, at.pitch + dpitch]];
    }

    /** Objet id de la couche choisi pour être recalé dans la photo affichée. */
    function moveOverlayObject(id) {
      etat.moving = { id, photo: etat.photo.id };
      etat.objectCurrent = id;  // ses attributs et son statut dans le parcours
      host.showObjectState();
      document.activeElement?.blur?.();  // un bouton cliqué avant (« Exporter »…) ne reçoit pas l'Entrée
      Bus.status(MOVING_MSG, "", { tenir: true });
      host.drawViewerMarks(etat.currentMarks);
    }

    /** Objet en cours de recalage posé en (yaw, pitch) : sa pastille ou son étiquette y vient. */
    function placeOverlayObject(yaw, pitch) {
      const at = host.overlayAt.get(etat.moving.id);
      if (!at) return;
      const dyaw = ((yaw - at.yaw) % (2 * Math.PI) + 3 * Math.PI) % (2 * Math.PI) - Math.PI;  // dans ]-π, π]
      setShift([dyaw, pitch - at.pitch]);
    }

    // Objets recalés sur une autre séquence de la même voie (photo recalée à moins de SAME_ROAD m), et
    // aucun sur celle-ci près d'ici : aller sur la photo recalée la plus proche ? Une fois par séquence
    // refusée. Sans photo affichée (couche importée) : la photo recalée la plus proche du centre de la carte.
    const SAME_ROAD = 30;
    const declinedSequences = new Set();
    function proposeRecaledPhoto() {
      if (!etat.overlay || etat.measuring || host.playing() || document.querySelector("dialog[open]")) return;
      const from = etat.photo ? etat.photo.geometry.coordinates : map.getCenter().toArray();
      const near = etat.overlay.features.flatMap((f) => Object.entries(f.recalages || {}))
        .filter(([, r]) => r.position).map(([id, r]) => ({ id, ...r, d: metresBetween(r.position, from) }))
        .filter((r) => !etat.photo || r.d < SAME_ROAD).sort((a, b) => a.d - b.d);
      const key = etat.photo?.collection || "";
      if (!near.length || declinedSequences.has(key)
        || (etat.photo && near.some((r) => r.id === etat.photo.id || r.sequence === etat.photo.collection))) return;
      const dialog = $("#alerte-recalage");
      dialog.querySelector("p").textContent = etat.photo
        ? "Des objets de la couche ont été recalés sur une autre séquence de cette voie, "
          + `à ${Math.round(near[0].d)} m. Aller sur cette photo ?`
        : "Des objets de la couche ont été recalés dans des photos. Ouvrir la plus proche ?";
      dialog.returnValue = "";
      dialog.addEventListener("close", async () => {
        if (dialog.returnValue !== "oui") return declinedSequences.add(key);
        try {
          const feature = await Carte.photoById(near[0].id);
          if (!feature) return Bus.notice("Photo recalée introuvable sur l'instance choisie (Filtre › Instance).");
          openPhoto(feature);
          map.flyTo({ center: feature.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), speed: 1.6 });
        } catch (error) {
          Bus.notice(echec("Photo recalée : recherche impossible", error, "Photo recalée :"));
        }
      }, { once: true });
      showOverViewer(dialog);
    }

    /** Décalage de l'objet en recalage dans la photo affichée (null : retiré), gardé avec la couche. */
    function setShift(shift) {
      const f = etat.overlay.features[etat.moving.id];
      if (shift) {
        f.recalages = { ...f.recalages, [etat.photo.id]: { decalage: shift, position: etat.photo.geometry.coordinates.slice(0, 2),
          sequence: etat.photo.collection } };
      }
      else if (f.recalages) {
        delete f.recalages[etat.photo.id];
        if (!Object.keys(f.recalages).length) delete f.recalages;
      }
      host.setOverlayChanged(true);  // à réenregistrer dans le fichier
      host.saveOverlay();
      host.showOverlayInfo();
      host.drawViewerMarks(etat.currentMarks);
    }

    // Objet en recalage : molette de 0,05° par cran (environ un pixel sans zoom ; voir onNudgeWheel), Entrée ou Échap : fini,
    // Suppr : remis à sa place calculée
    const SHIFT_STEP = 0.05 * Math.PI / 180;
    const SHIFT_DIRS = { left: [-SHIFT_STEP, 0], right: [SHIFT_STEP, 0], up: [0, SHIFT_STEP], down: [0, -SHIFT_STEP] };
    function shiftObject(direction) {
      const step = SHIFT_DIRS[direction];
      const [dyaw, dpitch] = etat.overlay.features[etat.moving.id].recalages?.[etat.photo.id]?.decalage || [0, 0];
      setShift([dyaw + step[0], dpitch + step[1]]);
    }
    function onOverlayKey(event) {
      if (host.movingId() === null || !["Enter", "Escape", "Delete"].includes(event.key)) return;
      if (event.target.closest?.("input, select, textarea")) return;  // les boutons, eux, n'y ont pas droit
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Delete") setShift(null);
      endMoving();
    }
    /** Recalage fini (Entrée, Échap, Suppr, ou clic qui pose l'objet) : objet désélectionné. */
    function endMoving() {
      etat.moving = null;
      Bus.status("", "", { fin: MOVING_MSG });
      host.drawViewerMarks(etat.currentMarks);
    }
    document.addEventListener("keydown", onOverlayKey, true);

    // Flèches du clavier, dans tous les modes (visionnage, mesure, profil, vue du dessus) : ↑ photo voisine devant dans le sens
    // du regard, ↓ derrière, ← → la vue tourne de 90° à gauche ou à droite (cap, pitch et zoom gardés). La molette, elle, règle
    // les points et objets (onNudgeWheel). Ignorées dans un champ de saisie, avec Ctrl, Alt ou Méta, ou sans photo ouverte.
    // La vue du dessus est un fond de la carte : la visionneuse reste celle de la photo, les flèches s'y appliquent telles quelles.
    const deg = (rad) => rad * 180 / Math.PI;
    /** Cap (degrés, depuis le nord) du point a vers le point b ([lon, lat]), à plat : suffit pour des photos à quelques mètres. */
    function bearingBetween(a, b) {
      const dx = (b[0] - a[0]) * Math.cos(a[1] * Math.PI / 180), dy = b[1] - a[1];
      return (deg(Math.atan2(dx, dy)) + 360) % 360;
    }
    const angleGap = (a, b) => Math.abs(((a - b) % 360 + 540) % 360 - 180);
    let navigating = false;  // photo voisine demandée, pas encore affichée : les ↑ ↓ suivants sont ignorés
    let turnTarget = null, turnAt = 0;  // dernière rotation de 90° demandée : un appui répété part de sa cible, pas du milieu du mouvement

    /** Fiche de la photo voisine de la photo affichée (rel : « next » ou « prev »), ou null. */
    async function neighbour(rel) {
      const link = (etat.photo.links || []).find((l) => l.rel === rel);
      const id = link?.href.split("?")[0].split("/").pop();
      return id ? Carte.photoById(id).catch(() => null) : null;
    }

    /** Photo voisine devant (forward) ou derrière dans le sens du regard : l'axe de la séquence est le relèvement de la photo vers la suivante
     * (à défaut, de la précédente vers elle) ; la vue regarde du côté de la suivante si elle en est à moins de 90°. */
    async function navigate(forward) {
      if (navigating || !etat.photo) return;
      navigating = true;
      const shown = etat.photo;
      let timer = null;
      try {
        const [next, prev] = await Promise.all([neighbour("next"), neighbour("prev")]);
        if (etat.photo !== shown) return;  // autre photo choisie entre-temps
        const here = shown.geometry.coordinates.slice(0, 2);
        const axis = next ? bearingBetween(here, next.geometry.coordinates) : prev ? bearingBetween(prev.geometry.coordinates, here) : null;
        if (axis === null) return;
        const heading = host.viewHeading();
        const toNext = heading === null || angleGap(heading, axis) < 90;  // sans cap (photo sans azimut) : le sens de la séquence
        const target = forward === toNext ? next : prev;
        if (!target || (etat.app && !passesFilter(target))) return;
        const pitch = etat.psv ? etat.psv.getPosition().pitch : 0;
        openPhoto(target);
        if (heading === null || !etat.psv) return;
        // Cap absolu gardé : la vue de la nouvelle photo est tournée vers le même cap, dès qu'elle est affichée
        await new Promise((resolve) => {
          const t0 = Date.now();
          timer = setInterval(() => {
            if (Date.now() - t0 > 30000 || etat.photo?.id !== target.id) return resolve();  // trop long, ou autre photo choisie
            if (etat.psv?.getPictureMetadata?.()?.id !== target.id) return;
            const azimuth = Number(target.properties?.["view:azimuth"]) || 0;
            const yaw = (((heading - azimuth) % 360 + 540) % 360 - 180) * Math.PI / 180;
            setTimeout(() => {
              etat.psv?.rotate({ yaw, pitch });
              resolve();
            }, 150);  // après la mise en place de la vue
            clearInterval(timer);
          }, 150);
        });
      } finally {
        clearInterval(timer);
        navigating = false;
      }
    }

    /** Vue tournée de 90° vers la droite (right) ou la gauche ; en PSV, le yaw qui augmente tourne vers la droite. */
    function turn(right) {
      const { yaw, pitch } = etat.psv.getPosition();
      const from = turnTarget !== null && Date.now() - turnAt < 600 ? turnTarget : yaw;
      turnTarget = from + (right ? 1 : -1) * Math.PI / 2;
      turnAt = Date.now();
      etat.psv.animate({ yaw: turnTarget, pitch, zoom: etat.psv.getZoomLevel(), speed: 600 });
    }

    function onNavKey(event) {
      if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
      if (Dessus.calageOrtho.active()) return;  // calage en cours : les flèches ne changent pas de photo
      if (event.ctrlKey || event.altKey || event.metaKey || !etat.photo || viewer.hidden) return;
      const target = event.target;
      if (target?.closest?.("input, select, textarea") || target?.isContentEditable) return;
      const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
      if (!vertical && !etat.psv) return;
      event.preventDefault();
      event.stopPropagation();  // la carte MapLibre ne se déplace pas
      if (vertical) navigate(event.key === "ArrowUp");
      else turn(event.key === "ArrowRight");
    }
    document.addEventListener("keydown", onNavKey, true);

    // Ctrl+Z (⌘Z), comme le bouton « Effacer » : dernier geste de mesure annulé (visée, clic, mesure
    // en cours, dernier point) ; dans un champ de saisie, l'annulation du texte reste celle du navigateur
    // Ctrl+Y (Ctrl+Maj+Z, ⌘⇧Z) : rétablit ce que le dernier « Effacer » a retiré
    function onUndoKey(event) {
      const key = event.key.toLowerCase();
      if (!(event.ctrlKey || event.metaKey) || event.altKey || !["z", "y"].includes(key)) return;
      if (!etat.app || !etat.measuring || event.target.closest?.("input, select, textarea")) return;
      event.preventDefault();
      if (key === "z" && !event.shiftKey && Dessus.cancelStart(false)) return host.applyMeasureUi();  // départ d'une longueur sur la carte
      Bus.refresh(key === "y" || event.shiftKey ? etat.app.redo() : etat.app.undo());
    }
    document.addEventListener("keydown", onUndoKey);

    // Carte détachable dans une fenêtre ordinaire (window.open, « popup »), à placer sur un second écran (tous les
    // navigateurs). La carte y est déplacée telle quelle : elle suit la photo, les mesures et le cadrage sans
    // synchronisation. Fermer la fenêtre, ou le bouton « ⧉ » ou « Remettre la carte ici », la remet en place ; fermer ou
    // recharger la page principale ferme la fenêtre. Sa position et sa taille sont retenues (localStorage) ; avec
    // l'autorisation « gestion des fenêtres » (Chrome), elle s'ouvre sur l'autre écran s'il y en a un.
    const CLE_POSITION = "carte-detachee-position";
    const lirePosition = () => {
      try {
        const p = JSON.parse(localStorage.getItem(CLE_POSITION) || "null");
        return p && [p.left, p.top, p.width, p.height].every(Number.isFinite) ? p : null;
      } catch { return null; }
    };

    // MapLibre redessine par window.requestAnimationFrame de la PAGE (map.triggerRepaint : « browser.frame » sans fenêtre
    // cible, le « window.requestAnimationFrame » est cherché à chaque appel, pas gardé au chargement). Page réduite ou cachée,
    // Chrome suspend ces rappels et la carte de la fenêtre détachée se figerait : tant que la carte est détachée, les appels
    // passent par la fenêtre détachée quand la page n'est pas visible, et les rappels en attente sont reportés sur la fenêtre
    // visible à chaque changement de visibilité. Le rappel reçoit l'horloge de la PAGE (origine de temps différente).
    const natifRaf = window.requestAnimationFrame, natifCancel = window.cancelAnimationFrame;
    let rafCompteur = 1e9;  // identifiants disjoints de ceux du navigateur, gardés si la fenêtre se ferme
    const rafSuites = new Map();  // id enveloppé transféré à la fermeture -> natif window.requestAnimationFrame
    function enveloppeRaf(win) {
      const entrees = new Map();  // identifiant propre -> { source, natif, rappel }
      let active = true;
      const choisirSource = () => (!win.closed && document.visibilityState !== "visible" ? win : window);
      const programmer = (source, appel) => (source === window ? natifRaf.call(window, appel) : source.requestAnimationFrame(appel));
      const annuler = (entree) => {
        if (entree.source === window) natifCancel.call(window, entree.natif);
        else if (!entree.source.closed) entree.source.cancelAnimationFrame(entree.natif);
      };
      const demander = (id, rappel) => {
        const source = choisirSource();
        const appel = () => {
          entrees.delete(id);
          rafSuites.delete(id);
          if (active || source === window) rappel(performance.now());
        };
        entrees.set(id, { source, natif: programmer(source, appel), rappel });
      };
      const migrer = () => {
        if (!active) return;
        const source = choisirSource();
        for (const [id, entree] of [...entrees]) {
          if (entree.source === source) continue;
          annuler(entree);
          demander(id, entree.rappel);
        }
      };
      const cancelBridge = (id) => {
        const suite = rafSuites.get(id);
        if (suite !== undefined) {
          rafSuites.delete(id);
          natifCancel.call(window, suite);
          if (!rafSuites.size && window.cancelAnimationFrame === cancelBridge) window.cancelAnimationFrame = natifCancel;
          return;
        }
        natifCancel.call(window, id);
      };
      window.requestAnimationFrame = (rappel) => {
        const id = ++rafCompteur;
        demander(id, rappel);
        return id;
      };
      window.cancelAnimationFrame = (id) => {
        const entree = entrees.get(id);
        if (entree) {
          entrees.delete(id);
          annuler(entree);
          return;
        }
        const suite = rafSuites.get(id);
        if (suite !== undefined) {
          rafSuites.delete(id);
          natifCancel.call(window, suite);
          return;
        }
        natifCancel.call(window, id);
      };
      document.addEventListener("visibilitychange", migrer);
      win.document.addEventListener("visibilitychange", migrer);  // disparaît avec la fenêtre
      return () => {
        active = false;
        window.requestAnimationFrame = natifRaf;
        document.removeEventListener("visibilitychange", migrer);
        // La fenêtre se ferme : ses rappels en attente repassent par la page en conservant leur identifiant d'appel
        for (const [id, entree] of [...entrees]) {
          entrees.delete(id);
          if (entree.source === window) {
            rafSuites.set(id, entree.natif);
          } else {
            annuler(entree);
            const natif = natifRaf.call(window, () => {
              rafSuites.delete(id);
              if (!rafSuites.size && window.cancelAnimationFrame === cancelBridge) window.cancelAnimationFrame = natifCancel;
              entree.rappel(performance.now());
            });
            rafSuites.set(id, natif);
          }
        }
        window.cancelAnimationFrame = rafSuites.size ? cancelBridge : natifCancel;
      };
    }

    window.addEventListener("pagehide", () => etat.mapWindow?.close());  // une fenêtre ordinaire survivrait à la page

    const detachButton = document.createElement("button");

    // --echelle-ui est posée en ligne sur le <html> de la page : à recopier sur celui de la fenêtre détachée, sinon le « zoom » des
    // étiquettes y retombe à 1. Chrome n'applique pas le zoom du navigateur de la page (80 %…) à cette fenêtre, qui reste à 100 % :
    // l'échelle est multipliée par le rapport des devicePixelRatio (page / fenêtre détachée) pour que les étiquettes aient la même taille à l'écran.
    function echelleFenetreCarte() {
      const win = etat.mapWindow;
      if (!win) return;
      const echelle = parseFloat(document.documentElement.style.getPropertyValue("--echelle-ui")) || 1;
      const rapport = (window.devicePixelRatio / win.devicePixelRatio) || 1;
      win.document.documentElement.style.setProperty("--echelle-ui", String(echelle * rapport));
    }

    async function toggleMapWindow() {
      setSwapped(false);  // carte et visionneuse échangées : remises en place d'abord
      if (etat.mapWindow) {
        etat.mapWindow.close();  // pagehide : carte remise en place
        return;
      }
      if (mapBox.hidden) setFolded(false);
      const place = { parent: mapBox.parentNode, next: mapBox.nextSibling };
      // Avant tout await : l'ouverture exige l'activation de l'utilisateur
      const memorisee = lirePosition();
      const taille = memorisee || {
        width: Math.max(640, Math.round(mapBox.clientWidth * 1.6)),
        height: Math.max(480, Math.round(mapBox.clientHeight * 1.6)),
      };
      const options = ["popup", `width=${Math.round(taille.width)}`, `height=${Math.round(taille.height)}`];
      if (memorisee) options.push(`left=${Math.round(memorisee.left)}`, `top=${Math.round(memorisee.top)}`);
      const win = window.open("", "carte-panoramax", options.join(","));
      if (!win) {
        Bus.status("Carte non détachée : fenêtre bloquée par le navigateur");
        return;
      }
      etat.mapWindow = win;
      // about:blank est en mode quirks : document complet écrit tout de suite (document.open efface les écouteurs : ils sont posés après)
      win.document.open();
      win.document.write('<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Carte · Mesures Panoramax</title></head><body></body></html>');
      win.document.close();
      const restaurerRaf = enveloppeRaf(win);
      // Styles de la page (feuilles d'un autre site reprises par leur lien avec SRI/CORS : leurs @font-face gardent
      // ainsi leurs URL relatives intactes)
      const appendLink = (sheet) => {
        const node = sheet.ownerNode;
        win.document.head.append(Object.assign(win.document.createElement("link"), {
          rel: "stylesheet", href: sheet.href,
          ...(node?.crossOrigin && { crossOrigin: node.crossOrigin }),
          ...(node?.integrity && { integrity: node.integrity }),
        }));
      };
      for (const sheet of document.styleSheets) {
        if (sheet.href && new URL(sheet.href, location.href).origin !== location.origin) {
          appendLink(sheet);
          continue;
        }
        try {
          const style = win.document.createElement("style");
          // Règles du mode mobile (@media … max-width: 900px ou max-height: 500px) laissées de côté : la fenêtre détachée est étroite (640 px au moins,
          // parfois en portrait), elle passerait en mode mobile (bouton « Ici », boutons plus gros en portrait)
          style.textContent = [...sheet.cssRules].filter((rule) => !(rule instanceof CSSMediaRule && /max-width: 900px|max-height: 500px/.test(rule.conditionText)))
            .map((rule) => rule.cssText).join("\n");
          win.document.head.append(style);
        } catch {
          if (sheet.href) appendLink(sheet);
        }
      }
      win.document.title = "Carte · Mesures Panoramax";
      const theme = document.documentElement.dataset.theme;
      if (theme) win.document.documentElement.dataset.theme = theme;
      win.document.body.classList.add("fenetre-carte");
      win.document.body.classList.toggle("profil-recalcul", document.body.classList.contains("profil-recalcul"));
      echelleFenetreCarte();
      window.addEventListener("resize", echelleFenetreCarte);  // le changement de zoom du navigateur de la page déclenche « resize »
      win.document.body.append(mapBox);
      win.document.addEventListener("keydown", onNudgeKey, true);
      win.document.addEventListener("keydown", onNavKey, true);
      win.document.addEventListener("keydown", onOverlayKey, true);
      win.document.addEventListener("wheel", onNudgeWheel, { capture: true, passive: false });
      win.document.addEventListener("keydown", onUndoKey);
      win.document.addEventListener("keydown", onLineEscape);
      win.document.addEventListener("keydown", (event) => etat.escapeProfil?.(event));  // fenêtre du profil non modale : Échap la ferme (posée à l'ouverture du profil, lue ici à chaque touche)
      // Glisser la carte : MapLibre suit la souris sur le document qui la contenait à sa création
      // (la page) ; dans la fenêtre détachée, les mouvements arrivent à son document à elle : on
      // les lui transmet (gestionnaire interne de MapLibre, le même que pour la page)
      const handlers = map.handlers;
      if (handlers?.handleWindowEvent) {
        win.document.addEventListener("mousemove", handlers.handleWindowEvent, { capture: true });
        win.document.addEventListener("mouseup", handlers.handleWindowEvent);
      }
      win.addEventListener("resize", () => { echelleFenetreCarte(); map.syncPixelRatio(true); });
      win.addEventListener("pagehide", () => {
        try {
          localStorage.setItem(CLE_POSITION, JSON.stringify({ left: win.screenX, top: win.screenY, width: win.outerWidth, height: win.outerHeight }));
        } catch { /* stockage indisponible : position non retenue */ }
        restaurerRaf();
        window.removeEventListener("resize", echelleFenetreCarte);
        place.parent.insertBefore(mapBox, place.next);
        etat.mapWindow = null;
        showDetached(false);
        map.syncPixelRatio(true);
        map.triggerRepaint();
      });
      showDetached(true);
      map.syncPixelRatio(true);
      // Autre écran : après l'ouverture (l'activation de l'utilisateur est déjà consommée). Chrome demande l'autorisation
      // « gestion des fenêtres » la première fois ; Firefox n'a pas getScreenDetails : la fenêtre reste où le navigateur la met.
      if ("getScreenDetails" in window) {
        try {
          const details = await window.getScreenDetails();
          if (win.closed) return;
          if (memorisee) {  // sans l'autorisation, Chrome ramènerait la fenêtre sur l'écran courant
            win.moveTo(memorisee.left, memorisee.top);
            win.resizeTo(memorisee.width, memorisee.height);
          } else {
            const autre = details.screens.find((ecran) => ecran !== details.currentScreen);
            if (autre) {
              win.moveTo(autre.availLeft, autre.availTop);
              win.resizeTo(autre.availWidth, autre.availHeight);
            }
          }
        } catch (error) {
          console.warn("Carte détachée : écrans non disponibles :", error);
        }
      }
    }

    function showDetached(detached) {
      $("#carte-detachee").hidden = !detached;
      document.body.classList.toggle("carte-detachee", detached);  // panneau Informations à toute la hauteur (style.css)
      grip.hidden = detached;
      swapButton.disabled = detached;  // carte déjà à part : rien à échanger
      // détachée : comme en grand
      measureButton.hidden = captureButton.hidden = exportButton.hidden = !detached && !etat.swapped;
      showMapMeasureButton();  // place du faucon
      detachButton.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>';  // fenêtre à part (dessin des boutons de la visionneuse)
      detachButton.setAttribute("aria-label", "Carte dans une fenêtre à part");
      detachButton.title = detached ? "Remettre la carte dans la page"
        : "Détacher la carte dans une fenêtre à part (second écran)";
      detachButton.classList.toggle("actif", detached);
    }

    detachButton.type = "button";
    detachButton.className = "detacher-carte";
    detachButton.addEventListener("click", toggleMapWindow);
    showDetached(false);
    map.addControl({  // même étiquette que le zoom et l'échange des vues (voir resultats.js)
      onAdd: () => {
        (map.getContainer().querySelector(".maplibregl-ctrl-top-left .maplibregl-ctrl-group") || Object.assign(document.createElement("div"),
          { className: "maplibregl-ctrl maplibregl-ctrl-group" })).append(detachButton);
        return Object.assign(document.createElement("div"), { hidden: true });
      },
      onRemove: () => {},
    }, "top-left");
    $("#rattacher-carte").addEventListener("click", toggleMapWindow);
    // Pas de carte détachée en mode mobile (bouton masqué par style.css) : si l'on y passe avec la carte détachée, elle revient dans la page
    window.matchMedia(REQUETE_MOBILE).addEventListener("change", (event) => {
      if (event.matches) etat.mapWindow?.close();  // pagehide : carte remise en place
    });

    // Bouton « Ici » (mode mobile, style.css) : centre la carte et la visionneuse sur la position du mobile
    const locateButton = Object.assign(document.createElement("button"), {
      type: "button",
      className: "localiser-carte",
      ariaLabel: "Ici",
      title: "Ici : centrer la carte et la visionneuse sur ma position",
      innerHTML: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>',
    });
    locateButton.addEventListener("click", () => {
      if (!("geolocation" in navigator)) return Bus.notice("Géolocalisation non disponible sur cet appareil.");
      locateButton.classList.add("attente");
      locateButton.disabled = true;
      locateButton.setAttribute("aria-busy", "true");
      const done = () => {
        locateButton.classList.remove("attente");
        locateButton.disabled = false;
        locateButton.removeAttribute("aria-busy");
      };
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          const { longitude: lng, latitude: lat } = pos.coords;
          map.easeTo({ center: [lng, lat], zoom: Math.max(map.getZoom(), 17), duration: 400 });
          try { await openNearest(lng, lat); } finally { done(); }
        },
        (err) => {
          done();
          const messages = {
            1: "Localisation refusée : autorisez l'accès à la position dans le navigateur.",
            2: "Position introuvable.",
            3: "Localisation trop longue : réessayez.",
          };
          console.warn("Localisation :", err);
          Bus.notice(messages[err.code] || "Localisation impossible.");
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 },
      );
    });
    map.addControl({
      onAdd: () => {
        (map.getContainer().querySelector(".maplibregl-ctrl-top-left .maplibregl-ctrl-group") || Object.assign(document.createElement("div"),
          { className: "maplibregl-ctrl maplibregl-ctrl-group" })).append(locateButton);
        return Object.assign(document.createElement("div"), { hidden: true });
      },
      onRemove: () => {},
    }, "top-left");

    function openPhoto(feature) {
      setPhoto(feature, false);
      $("#invite").hidden = true;
      viewer.hidden = false;
      // Séquence et photo ensemble : la visionneuse garde sinon la séquence de la photo précédente,
      // n'y trouve pas la nouvelle photo et se vide
      if (viewer.getAttribute("picture") !== feature.id) {
        if (viewer.select) viewer.select(feature.collection || null, feature.id, true);
        else viewer.setAttribute("picture", feature.id);
      }
      host.attachViewer();
      if (!host.playing()) {  // préchargement discret pour ↑ / ↓ immédiats
        neighbour("next");
        neighbour("prev");
      }
    }

    function clearPlace() {
      const lieu = $("#lieu");
      lieu.innerHTML = "";
      lieu.title = "";
      lieu.hidden = true;
    }

    /**
     * Ferme la photo affichée, qui n'est plus de l'instance ou ne passe plus le filtre choisis :
     * ses flèches mèneraient sinon aux photos voisines qu'ils écartent. Les résultats restent.
     */
    function closePhoto(message) {
      if (etat.measuring) $("#mesure").click();
      etat.photo = null;
      store.set("photo", "");
      store.set("photo-lieu", "");
      viewer.hidden = true;
      $("#invite").hidden = false;
      $("#producteur-photo").hidden = true;
      $("#capture-hd").disabled = true;
      $("#vignette").disabled = true;
      $("#plein-ecran").disabled = true;
      largeur.update();
      if (document.fullscreenElement) document.exitFullscreen();  // plus de photo à montrer
      clearPlace();
      Carte.setActiveSection("");
      Carte.setRoadLine(map, "");
      Carte.showView(map, null);
      showPhotoInfo(null, message);
    }

    /** Photo affichée encore de l'instance et dans le filtre choisis ? Sinon, fermée. */
    async function checkPhoto() {
      const shown = etat.photo;
      if (!shown) return;
      if (!passesFilter(shown)) {
        closePhoto(etat.app ? `Photo fermée : hors du filtre (${etat.app.filter_text()}).` : "Photo fermée : hors du filtre.");
        return;
      }
      try {
        const feature = await Carte.photoById(shown.id);  // cherchée dans l'instance choisie
        if (!feature && etat.photo === shown) closePhoto("Photo fermée : elle n'est pas dans l'instance choisie.");
      } catch (error) {
        console.warn("Instance de la photo non vérifiée :", error);
      }
    }

    // Lecture de la séquence : la carte suit le tracé des photos image par image, environ une photo
    // en retard, à une vitesse qui ne change que progressivement (une animation par photo, coupée
    // par la suivante, la faisait avancer par à-coups). Saisie à la main pendant la lecture : elle
    // n'est plus suivie jusqu'à la lecture suivante. Lieu et ortho-express attendent l'arrêt.
    const PLAYING_INTERVAL_MAX = 1500;  // ms : intervalle plus long (pause, photo lente) non compté
    const PLAYING_DETAILS_DELAY = 700;  // ms sans nouvelle photo avant de compléter ses détails
    const FOLLOW_SMOOTH = 600;  // ms : temps de réponse de la vitesse de la carte
    const FOLLOW_JUMP = 300;  // m de retard au-delà desquels la carte saute à la photo
    let lastPhotoAt = 0;
    let photoInterval = 0;  // ms : intervalle moyen entre les photos de la lecture (moyenne glissante)
    let detailsTimer = null;
    // Suivi de la lecture : path, positions [lon, lat] à parcourir (la première : centre de la
    // carte) ; speed en m/ms ; held : carte saisie à la main
    const follow = { path: [], speed: 0, last: 0, frame: 0, held: false };

    const metresBetween = Carte.metresBetween;

    function followPhoto(coords) {
      if (follow.held) return;
      if (!follow.frame) {
        follow.path = [map.getCenter().toArray()];
        follow.speed = 0;
        follow.last = 0;
        follow.frame = requestAnimationFrame(followFrame);
      }
      follow.path.push(coords);
      let behind = 0;
      for (let i = 1; i < follow.path.length; i++) behind += metresBetween(follow.path[i - 1], follow.path[i]);
      if (behind > FOLLOW_JUMP) {  // trop loin derrière (saut dans la séquence) : sur la photo
        follow.path = [coords];
        map.jumpTo({ center: coords });
      }
    }

    function followFrame(t) {
      follow.frame = 0;
      if (!host.playing() || follow.held) {
        stopFollow();
        return;
      }
      const dt = follow.last ? Math.min(t - follow.last, 100) : 0;
      follow.last = t;
      const path = follow.path;
      let remaining = 0;
      for (let i = 1; i < path.length; i++) remaining += metresBetween(path[i - 1], path[i]);
      const wanted = remaining / Math.max(photoInterval || 500, 100);  // une photo de retard
      follow.speed += (wanted - follow.speed) * Math.min(1, dt / FOLLOW_SMOOTH);
      let step = follow.speed * dt;
      while (step > 0 && path.length > 1) {
        const segment = metresBetween(path[0], path[1]);
        if (segment <= step) {
          step -= segment;
          path.shift();
        } else {
          const k = step / segment;
          path[0] = [path[0][0] + (path[1][0] - path[0][0]) * k, path[0][1] + (path[1][1] - path[0][1]) * k];
          step = 0;
        }
      }
      map.jumpTo({ center: path[0] });
      follow.frame = requestAnimationFrame(followFrame);
    }

    /** Fin du suivi (lecture arrêtée, carte saisie) : sauf saisie, la carte rejoint la photo. */
    function stopFollow() {
      cancelAnimationFrame(follow.frame);
      follow.frame = 0;
      follow.path = [];
      if (!follow.held && etat.photo && $("#centrer").checked) {
        map.easeTo({ center: etat.photo.geometry.coordinates, duration: 400 });
      }
    }

    map.on("dragstart", (event) => {  // carte saisie à la main pendant la lecture : plus suivie
      if (event.originalEvent && follow.frame) follow.held = true;
    });

    function setPhoto(feature, recenter) {
      if (etat.moving && etat.moving.photo !== feature.id) {  // recalage d'une autre photo : sans objet ici, terminé
        etat.moving = null;
        Bus.status("", "", { fin: MOVING_MSG });
      }
      etat.photo = feature;
      clearPlace();
      store.set("photo", feature.id);  // rouverte à la prochaine visite (voir reopenPhoto)
      store.set("photo-lieu", JSON.stringify(feature.geometry.coordinates.slice(0, 2)));  // carte ouverte là (app.js)
      showFavorites();  // étoile de la nouvelle photo
      // Fiche « Cette photo » (onglet Informations) : « 07/07/2025 – producteur » (date de la prise de vue)
      const producer = photoProducer(feature);
      const date = new Date(feature.properties?.datetime || "");
      const taken = Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString("fr-FR");
      $("#producteur-photo").textContent = [taken, producer].filter(Boolean).join(" – ");
      $("#producteur-photo").hidden = !producer && !taken;
      const moving = host.playing();
      clearTimeout(detailsTimer);
      if (moving) detailsTimer = setTimeout(() => { if (etat.photo === feature) photoDetails(feature); }, PLAYING_DETAILS_DELAY);
      else photoDetails(feature);
      const coords = feature.geometry.coordinates;
      Carte.showView(map, coords, host.coneHeading(), host.viewFov(), host.viewCross());
      const now = performance.now();
      if (recenter && $("#centrer").checked) {
        if (moving) {
          const interval = now - lastPhotoAt;
          if (interval < PLAYING_INTERVAL_MAX) photoInterval = photoInterval ? 0.7 * photoInterval + 0.3 * interval : interval;
          followPhoto(coords);
        } else {
          map.easeTo({ center: coords, zoom: Math.max(map.getZoom(), 17) });
        }
      }
      lastPhotoAt = now;
      showPhotoInfo(feature);
      Fiche.updateCaptureButton();  // « Avec annotations » : selon les annotations (updateAnnotationsButton)
      $("#plein-ecran").disabled = !document.fullscreenEnabled;
      if (etat.app) Bus.refresh(etat.app.set_picture(JSON.stringify(feature)));
      largeur.update();  // largeur dans la visionneuse : bouton selon la photo 360°, droite refaite
      proposeRecaledPhoto();
      updateProducers();
    }

    /** Détails de la photo tirés des services : lieu, ortho-express de son année. */
    function photoDetails(feature) {
      // Ortho-express de l'année de la photo (ou la plus proche disponible), annoncée dans la liste
      const year = Number((feature.properties?.datetime || "").slice(0, 4));
      if (year) {
        Carte.setExpressYear(map, year, ...feature.geometry.coordinates).then((used) => {
          if (etat.photo !== feature) return;  // photo déjà quittée
          $carte("#fond option[value=express]").textContent = used == null ? "Ortho-express (aucune ici)"
            : `Ortho-express ${used}` + (used === year ? "" : ` (photo de ${year})`);
        }).catch((error) => console.warn("Ortho-express :", error));
      }
      showPlace(feature);
    }

    return {
      openNearest, checkPhoto, openPhoto, overlayObjectName, overlayFicheData, overlayEnds,
      proposeRecaledPhoto, reviewMeasure, endMoving, moveOverlayObject, placeOverlayObject, setPhoto, follow, metresBetween,
      overlayPoints, setPlacing, echelleFenetreCarte,
    };
  },
};

/** Consigne tenue du recalage d'un objet de la couche (effacée par Bus.status("", "", { fin: MOVING_MSG })). */
const MOVING_MSG = "Objet de la couche : cliquez sa place dans la photo (le clic le pose et finit), ou molette pour l'ajuster "
  + "puis Entrée ; Suppr le remet à sa place calculée. La carte n'est pas modifiée.";

export { Choix, MOVING_MSG };
