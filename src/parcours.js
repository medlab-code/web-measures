// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Lecteur de séquence (en arrière, pause, en avant, 1x à 16x).
// Sorti de la page (app.js) : Parcours.init s'exécute à la même place qu'avant.

import { Services } from "./services.js";
import { Bus } from "./bus.js";

const Parcours = {
  /** Branche le lecteur de séquence sur la page ; host : fonctions de la page et état courant (psv, photo, measuring :
   * lus à chaque appel). Rend les commandes du lecteur utilisées ailleurs. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { viewer, follow } = host;

    // Lecture en arrière, pause et reprise (même sens, même vitesse), lecture en avant. Chaque
    // appui sur un sens déjà en lecture passe à la vitesse suivante : 1x → 2x → 4x → 8x → 16x → 1x.
    // 1x : lecteur de la visionneuse officielle (playSequence, stopSequence). 2x à 16x : une photo
    // sur 2, 4, 8 ou 16 (image SD comme en 1x), les autres jamais chargées ; leur liste vient de l'instance de la photo, par
    // rangs dans la séquence (le méta-catalogue ignore startAfterRank). Hors de la prise de
    // mesure : on y change de photo par la carte. Si aucune adresse ne donne la liste : lecture 1x.
    const SPEEDS = [1, 2, 4, 8, 16];
    const WINDOW = 100;  // photos de la séquence lues d'un coup (environ 5 Ko chacune)
    let backward = false;  // sens de la dernière lecture, repris par « pause/reprise »
    let speed = 1;  // vitesse de la dernière lecture, reprise de même
    let fast = null;  // lecture rapide (2x à 16x) en cours : { collection, apis, rank, step, id, ids, timer }
    const { sequenceApis } = Services;

    function playing() {
      return Boolean(fast) || Boolean(host.psv?.isSequencePlaying?.());
    }

    function stopPlayer() {
      if (fast) {
        clearTimeout(fast.timer);
        fast = null;
        updatePlayer();
        Bus.refresh();  // hauteur de chute d'un pont : calculée hors lecture
      }
      if (host.psv?.isSequencePlaying?.()) host.psv.stopSequence();
    }

    function play(back, k) {
      stopPlayer();
      follow.held = false;  // nouvelle lecture : la carte suit de nouveau
      backward = back;
      speed = k;
      const rank = Number(host.photo?.properties?.["geovisio:rank_in_collection"]);
      const apis = host.photo?.collection ? sequenceApis(host.photo) : [];
      if (k === 1 || !Number.isInteger(rank) || !apis.length) {
        if (k !== 1) console.warn("Lecture rapide impossible (rang ou instance de la photo inconnus) : 1x");
        speed = 1;
        host.psv.playSequence(back);
        return;
      }
      fast = { collection: host.photo.collection, apis, rank, step: back ? -k : k, id: host.photo.id, ids: new Map(), timer: null };
      // Comme en 1x : la visionneuse se croit en lecture (shouldGoFast) et charge l'image SD sans transition, la HD
      // seulement à l'arrêt (stopSequence, appelé par stopPlayer : forceRefresh). ±2 et non ±1 : sa boucle 1x, arrêtée
      // pendant le chargement d'une photo, reste abonnée à « picture-loaded » et repartait avec ±1, en même temps que la
      // lecture rapide (pas de 1, ou lecture bloquée : essai navigateur, 16/11/2026) ; elle n'avance qu'à 1 ou -1
      host.psv._sequencePlaying = back ? -2 : 2;
      updatePlayer();
      fastStep(fast);
    }

    /** Photos de la séquence autour du rang r, dans le sens de la lecture : rang -> identifiant.
     * Adresses de run.apis essayées dans l'ordre ; celle qui répond est gardée pour la suite. */
    async function loadRanks(run, r) {
      const start = run.step > 0 ? r - 1 : Math.max(0, r - WINDOW);
      let failure = null;
      while (run.apis.length) {
        try {
          // startAfterRank : 1 au moins (0 ou moins : HTTP 400), sinon depuis la première photo de la séquence
          const response = await fetch(`${run.apis[0]}/items?limit=${WINDOW}${start >= 1 ? `&startAfterRank=${start}` : ""}`);
          if (!response.ok) {
            const detail = await response.json().then((d) => d.message).catch(() => "");
            if (response.status === 404 && /last available rank/.test(detail)) return;  // au-delà de la fin de la séquence
            throw new Error(`Panoramax, photos de la séquence ${(run.collection || "").slice(0, 8)} : `
              + `HTTP ${response.status}${detail ? ` (${detail})` : ""}`);
          }
          for (const f of (await response.json()).features || []) {
            const rank = Number(f.properties?.["geovisio:rank_in_collection"]);
            if (!Number.isInteger(rank) || !f.id) continue;
            run.ids.set(rank, f.id);
          }
          return;
        } catch (error) {
          failure = error;
          if (run.ids.size) throw error;  // adresse qui a déjà répondu : panne passagère
          console.warn(`Lecture rapide : ${run.apis[0]} :`, error);
          run.apis.shift();  // adresse refusée : la suivante
        }
      }
      throw failure || new Error("aucune adresse de la séquence");
    }

    /** Photo suivante de la lecture rapide : k rangs plus loin, ou la dernière de la séquence. */
    async function fastStep(run) {
      const sign = Math.sign(run.step);
      let target = run.rank + run.step;
      try {
        if (!run.ids.has(target)) await loadRanks(run, target);
      } catch (error) {
        console.warn("Lecture rapide :", error);
      }
      if (run !== fast) return;  // arrêtée entre-temps
      if (!run.ids.size) {  // liste de la séquence introuvable : lecture 1x de la visionneuse
        stopPlayer();
        Bus.notice("Lecture rapide impossible ici (liste de la séquence introuvable) : lecture normale.");
        play(sign < 0, 1);
        return;
      }
      while (target !== run.rank && !run.ids.has(target)) target -= sign;  // fin de la séquence
      if (target === run.rank) {
        stopPlayer();
        return;
      }
      run.rank = target;
      run.id = run.ids.get(target);
      viewer.select(run.collection, run.id, true);
    }

    function updatePlayer() {
      const seq = host.psv?.getPictureMetadata?.()?.sequence || {};
      const on = playing();
      const blocked = host.measuring || !host.photo || $("#largeur-bords")?.getAttribute("aria-pressed") === "true";  // mesure ou largeur ↔
      $("#lecture-arriere").disabled = blocked || !seq.prevPic;
      $("#lecture-avant").disabled = blocked || !seq.nextPic;
      $("#lecture-pause").disabled = blocked || !(on || (backward ? seq.prevPic : seq.nextPic));
      $("#lecture-arriere").setAttribute("aria-pressed", String(on && backward));
      $("#lecture-avant").setAttribute("aria-pressed", String(on && !backward));
      $("#lecture-pause").classList.toggle("en-lecture", on);
      $("#lecture-pause").title = on ? "Pause"
        : `Reprendre la lecture (${backward ? "en arrière" : "en avant"}, ${speed}x)`;
      // Vitesse à côté du bouton du sens en cours ; estompée à l'arrêt (celle de la reprise)
      for (const [id, back] of [["#vitesse-arriere", true], ["#vitesse-avant", false]]) {
        const label = $(id);
        label.hidden = blocked || backward !== back || (!on && speed === 1);
        label.textContent = `${speed}x`;
        label.classList.toggle("arret", !on);
      }
    }

    function attachPlayer() {
      $("#lecteur").hidden = false;
      const direction = (back) => {
        const same = playing() && backward === back;
        play(back, same ? SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length] : 1);
      };
      $("#lecture-arriere").addEventListener("click", () => direction(true));
      $("#lecture-avant").addEventListener("click", () => direction(false));
      $("#lecture-pause").addEventListener("click", () => {
        if (playing()) stopPlayer();
        else play(backward, speed);
      });
      host.psv.addEventListener("sequence-playing", (event) => {
        backward = Boolean(event.detail?.backward);
        updatePlayer();
      });
      host.psv.addEventListener("sequence-stopped", () => {
        updatePlayer();
        Bus.refresh();  // hauteur de chute d'un pont : calculée hors lecture
      });
      host.psv.addEventListener("picture-loaded", (event) => {
        // Lecture rapide : photo demandée affichée, la suivante après la durée de transition de
        // la visionneuse (comme sa lecture 1x)
        if (fast && event.detail?.picId === fast.id) {
          const run = fast;
          run.timer = setTimeout(() => {
            if (run === fast) fastStep(run);
          }, host.psv.getTransitionDuration?.() ?? 250);
        }
        updatePlayer();
      });
      host.psv.addEventListener("click", () => { if (fast) stopPlayer(); });  // comme la lecture 1x
      updatePlayer();
    }

    return { updatePlayer, stopPlayer, playing, attachPlayer, loadRanks };
  },
};

export { Parcours };
