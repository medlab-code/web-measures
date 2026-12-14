// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Visionneuse Panoramax de la page : cap et champ de la vue, branchement de chaque nouvelle visionneuse
// (chargement des photos, flèches, clics dans la photo, recalage des objets de la couche).
// Sorti de la page (app.js) : Visionneuse.init s'exécute à la même place qu'avant.

import { Bus } from "./bus.js";
import { Carte } from "./carte.js";

const Visionneuse = {
  /** Branche la visionneuse sur la page ; host : etat (état partagé), fonctions de la page, et noms déclarés plus
   * bas dans la page (lus à chaque appel). Rend ce dont la page se sert ailleurs. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const {
      etat, map, viewer, largeur, redresse, askFiche, movingId, endMoving, moveOverlayObject, placeOverlayObject, remindZoom,
      passesFilter, setPhoto,
    } = host;

    // Visionneuse ----------------------------------------------------------------------------

    /** Cap (degrés) du centre de la vue affichée, ou null. La visionneuse s'oriente sur view:azimuth. */
    function viewHeading() {
      if (!etat.photo) return null;
      const azimuth = etat.photo.properties?.["view:azimuth"];
      if (azimuth == null) return null;
      const yaw = etat.psv ? etat.psv.getPosition().yaw : 0;
      return (yaw * 180 / Math.PI + Number(azimuth) + 360) % 360;
    }

    /** Champs de vision de la vue (degrés) : horizontal (fov) ou vertical. */
    function viewFov(vertical = false) {
      const state = etat.psv?.state || {};
      const value = vertical ? state.vFov : state.hFov;
      if (typeof value === "number" && value > 0) return value;
      return vertical ? 60 : 90;
    }

    /** Cap du cône de la vue sur la carte ; null (croix seule) avec la vue du dessus, qui la couvrirait. */
    function coneHeading() { return $("#dessus").checked ? null : viewHeading(); }

    /** Croix de la caméra sur la carte : retirée quand la vue du dessus est allumée avec « Véhicule masqué » (la vue du dessus montre alors le
     * sol sans véhicule : la croix bleue le recouvrirait) ; remise dès que l'une des deux cases est décochée. */
    function viewCross() { return !($("#dessus").checked && document.querySelector("#dessus-voisines").checked); }

    let guideHeading = null;
    function updateCursor() {
      if (etat.photo) Carte.showView(map, etat.photo.geometry.coordinates, coneHeading(), viewFov(), viewCross());
      // Flèches des photos proposées : refaites quand la vue a tourné de plus de 5°
      const heading = viewHeading();
      if (etat.guideShown && heading != null
        && (guideHeading == null || Math.abs(((heading - guideHeading) % 360 + 540) % 360 - 180) > 5)) {
        guideHeading = heading;
        host.showGuide(etat.guideShown);
      }
    }

    /** Croix sélectionnable (App.pick_points : celles du mode en cours) à CROSS_PX pixels au plus du point (x, y) de la
     * visionneuse : un clic là la sélectionne (App.click, on_cross). En pixels, quel que soit le zoom ; le calcul ne
     * connaît que des degrés. */
    const CROSS_PX = 8;  // 99 % des clics à la souris tombent à moins de 4,5 px (mesure à la souris, ticket #43)
    function nearCross(x, y) {
      const view = etat.psv?.getPosition?.();
      if (!view) return false;
      return etat.crossAt.some(([yaw, pitch]) => {
        const cos = Math.sin(pitch) * Math.sin(view.pitch) + Math.cos(pitch) * Math.cos(view.pitch) * Math.cos(yaw - view.yaw);
        if (cos <= 0.05) return false;  // derrière la vue
        const p = etat.psv.dataHelper.sphericalCoordsToViewerCoords({ yaw, pitch });
        return Math.hypot(p.x - x, p.y - y) <= CROSS_PX;
      });
    }

    let attachTimer = null;
    let loadedSeq = 0;

    /** Branche les clics, la vue et les changements de photo, une fois la visionneuse prête. */
    function attachViewer() {
      if (etat.psv || attachTimer) return;
      attachTimer = setInterval(() => {
        if (!viewer.psv) return;
        clearInterval(attachTimer);
        attachTimer = null;
        if (etat.psv) return;
        etat.psv = viewer.psv;
        // Flèches de navigation au sol de la visite virtuelle (ellipse violette, triangle blanc) et curseur « aller ici » : masqués pendant les mesures et
        // la largeur dans la visionneuse seulement (classe « sans-fleches » sur le conteneur, posée par applyMeasureUi), visibles sinon.
        // Aucune option de la bibliothèque ne les retire sans couper aussi le lecteur de séquence (« pictures-navigation »
        // = « pic » grise suivant/précédent) : règle CSS dans la racine de la visionneuse ; le calque, recréé à chaque photo, la suit.
        const tourRoot = etat.psv.container.getRootNode();
        if (!tourRoot.getElementById?.("fleches-masquees")) {
          const hide = Object.assign(document.createElement("style"), { id: "fleches-masquees" });
          // Même classe pour le curseur « aller ici » (image ronde violette à triangle, enfant direct du conteneur, sans souris, recréée par
          // le composant) : masqué par règle CSS, donc aussi s'il est créé ou réaffiché après le changement d'outil (largeur ↔ comprise).
          hide.textContent = ".sans-fleches .psv-virtual-tour-arrows { visibility: hidden !important; }\n"
            + ".sans-fleches > img[style*='pointer-events: none'][style*='position: absolute'] { visibility: hidden !important; }";
          (tourRoot === document ? document.head : tourRoot).append(hide);
        }
        // Pendant une mesure, le clic ne va pas à la visionneuse (elle irait à la photo voisine
        // dans la direction cliquée, ou suivrait une flèche) : il devient un point de mesure.
        redresse.install(etat.psv);  // image redressée : repère de la photo pour tout ce qui suit (src/redresse.js)
        const dispatch = etat.psv.dispatchEvent;
        etat.psv.dispatchEvent = function (event) {
          if (event?.type === "click" || event?.type === "dblclick") redresse.convertClick(event.data);  // clic de l'écran -> repère de la photo
          // Hors mesure, clic sur un objet de la couche : à recaler ; puis clic : sa nouvelle place
          if (event?.type === "click" && !etat.measuring && etat.overlay && etat.photo) {
            const id = event.data?.target?.closest?.("[data-objet]")?.dataset.objet;
            if (id !== undefined) {  // clic droit : sa fiche PDF ; clic : à recaler
              if (event.data.rightclick) askFiche({ objet: Number(id) });
              else if (movingId() === Number(id)) endMoving();  // déjà choisi : second clic, désélectionné
              else moveOverlayObject(Number(id));
              return true;
            }
            if (movingId() !== null && !event.data?.rightclick) {  // posé : recalage fini, le clic suivant ne le bouge plus
              placeOverlayObject(event.data.yaw, event.data.pitch);
              endMoving();
              return true;
            }
          }
          if (event?.type === "click" && etat.measuring && $("#mode").value !== "carte" && !host.onArrow(event)) {
            // croix sous le clic, en pixels (voir CROSS_PX) ; sans position dans la vue (clic simulé) : le calcul en juge
            const box = etat.psv.container.getBoundingClientRect(), d = event.data;
            const [x, y] = [d.viewerX ?? d.clientX - box.left, d.viewerY ?? d.clientY - box.top];
            const inside = Number.isFinite(x) && Number.isFinite(y) && x >= 0 && y >= 0 && x <= box.width && y <= box.height;
            const onCross = inside ? nearCross(x, y) : undefined;  // undefined : None en Python (null y serait jsnull)
            if (etat.app && event.data?.rightclick) {  // clic droit : sélection d'un point à recaler
              Bus.refresh(host.photoReady() ? etat.app.select_point(event.data.yaw, event.data.pitch, onCross) : host.LOADING);
            } else if (etat.app) {
              if (host.photoReady()) remindZoom();
              Bus.refresh(host.photoReady() ? etat.app.click(event.data.yaw, event.data.pitch, onCross) : host.LOADING);
              const refus = host.photoReady() ? etat.app.take_refusal() : "";  // clic refusé : sa raison dans la bulle de la visionneuse
              if (refus) Bus.status(refus, "echec");
            }
            return true;
          }
          // Largeur ↔ : la photo ne change pas (clic au sol, flèche, double clic) ; la rotation de la vue et le zoom restent permis
          if (event?.type === "click" && $("#largeur-bords")?.getAttribute("aria-pressed") === "true") return true;
          return dispatch.call(this, event);
        };
        // Appui dans la photo : le bouton ou la liste qui avait le focus le perd (sinon les flèches et Entrée, destinées
        // au point sélectionné, changeraient le mode ou relanceraient le bouton : onNudgeKey les lui laisse)
        etat.psv.container.addEventListener("pointerdown", (event) => {
          const active = document.activeElement;
          if (event.target.closest?.(".psv-canvas-container, .psv-markers") && active?.matches?.("input, select, textarea, button"))
            active.blur();
        });
        host.attachPlayer();
        etat.psv.addEventListener("position-updated", updateCursor);
        etat.psv.addEventListener("zoom-updated", updateCursor);
        // Écartement des étiquettes : au zoom, et à l'arrêt d'une rotation (pendant, elles
        // tournent ensemble) ; pas à chaque image, qui forcerait une mise en page
        etat.psv.addEventListener("position-updated", () => {
          clearTimeout(etat.declutterTimer);
          etat.declutterTimer = setTimeout(host.scheduleDeclutter, 150);
        });
        etat.psv.addEventListener("zoom-updated", host.scheduleDeclutter);
        etat.psv.addEventListener("picture-loading", host.waitParcelTiles);  // étiquette de parcelle : après la HD
        // Déplacement dans la séquence (flèches de la visionneuse) : nouvelle fiche de photo
        etat.psv.addEventListener("picture-loaded", async (event) => {
          host.applyMeasureUi();  // flèches de la nouvelle photo
          const id = event.detail?.picId;
          redresse.onPicture(id);  // la bibliothèque a remis la sphère à zéro : rotation reposée ou oubliée
          if (!id || id === etat.photo?.id) {
            Bus.refresh();
            return;
          }
          const seq = ++loadedSeq;
          const startedPhoto = etat.photo;
          try {
            const feature = await Carte.photoById(id);  // null : photo d'une autre instance
            const psvId = etat.psv?.getPictureMetadata?.()?.id;
            if (seq !== loadedSeq || etat.photo !== startedPhoto || (psvId && psvId !== id)) return;
            if (feature && passesFilter(feature)) {
              setPhoto(feature, true);
            } else if (etat.photo) {  // photo voisine écartée : retour à la précédente
              host.stopPlayer();  // la lecture y reviendrait sans fin
              viewer.select(etat.photo.collection || null, etat.photo.id, true);
              Bus.notice(feature ? `Photo voisine hors du filtre (${etat.app ? etat.app.filter_text() : "calcul en chargement"}).`
                : "Photo voisine hors de l'instance choisie.");
            }
          } catch (error) {
            console.error(error);
          }
        });
        host.applyMeasureUi();
        host.syncAnisotropic?.();
        Bus.refresh();
        updateCursor();
        largeur.update();  // visionneuse prête : bouton « Largeur dans la visionneuse »
      }, 200);
    }

    return {
      coneHeading, viewCross, viewFov, attachViewer, viewHeading,
    };
  },
};

export { Visionneuse };
