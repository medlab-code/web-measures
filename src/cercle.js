// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
// Pied d'une hauteur posé sur une seule photo RTK (#81) : cercle vert tracé au sol, centré sur la caméra (calcul : App.circle_line,
// py/web_largeur.py ; pose : App.circle_height, py/core/session.py). Le choix « Pied : triangulé / sur cette photo (RTK) » est dans la fiche
// de la hauteur (#pied-choix), tant qu'aucun pied n'est posé. Option RTK choisie :
// - cercle de 8 m au départ, réglé à la molette sur la visionneuse (0,1 m par cran, Maj : 0,01 m ; Ctrl : zoom habituel) et aux flèches ↑↓
//   (Maj : 0,01 m), étiquette « ◯ 9,2 m » près du centre de la vue, poignée double flèche (indication de la molette) ; rouge au-delà du
//   rayon maximal (12 m : profondeur pas assez sûre, consigne dans la fiche) ;
// - photo assombrie au-delà du cercle (voile SVG posé sous les traits : 50 % au réglage, 25 % pendant la visée du sommet) ;
// - souris au-dessus du cercle : verticale verte en tirets du point du cercle au même cap jusqu'au curseur, losange vert sur ce point ;
// - clic au-dessus du cercle : App.circle_height (rayon, sommet, élévation du cercle à ce cap) à la place du clic habituel ; le cercle reste
//   alors, atténué (alpha 0,4), et les clics suivants suivent le chemin normal (nouvelles hauteurs depuis le même pied).
// Le relief du cercle est lu comme celui de la droite de la largeur (attente la première fois, puis relu une fois la molette arrêtée).
// Tracé dans la seconde couche de Traits (setExtra), que la largeur (outil exclusif de la hauteur) n'utilise pas en même temps.

import { Attente } from "./attente.js";
import { Bus } from "./bus.js";
import { Traits } from "./traits.js";

const GREEN = "#39ff14", RED = "#e53935";
const START = 8;  // m : rayon de départ
const STEP = 0.1, FINE = 0.01;  // m par cran de molette ou appui de flèche ; avec Maj
const MIN = 0.5, MAX = 30;  // m : bornes du réglage (le calcul refuse au-delà de 12 m)
const VEIL = 0.5, VEIL_AIM = 0.25;  // opacité du voile : réglage, visée du sommet
const POSED_ALPHA = 0.4;  // cercle atténué une fois le pied posé
const READ_DELAY = 250, READ_RETRY = 300, READ_MAX = 8000;  // ms : relief relu après la molette ; nouvel essai ; attente au plus
const FAR_TEXT = "Au-delà de 12 m, la profondeur n'est pas assez sûre : triangulez le pied ou recalez-le sur la carte.";
const TWO_PI = 2 * Math.PI;
const wrap = (a) => ((a + Math.PI) % TWO_PI + TWO_PI) % TWO_PI - Math.PI;
const text = (value) => String(value).replace(".", ",");
const metres = (r) => text(Math.abs(r * 10 - Math.round(r * 10)) < 1e-6 ? r.toFixed(1) : r.toFixed(2));

const Cercle = {
  /** Branche le cercle ; host : etat (état partagé). Rend refresh (état du calcul relu), onClick (clic dans la photo : vrai s'il est pris),
   * radius et mode (lus par les essais). */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { etat } = host;
    let choice = "tri";  // choix de l'utilisateur ; l'option RTK n'est effective que si le calcul l'accepte (circle.ok)
    let radius = START;  // rayon réglé (m)
    let line = null, raw = null, ring = [];  // dernière réponse de circle_line, son texte, ses points [yaw (-π..π), pitch] triés par yaw
    let lineFor = null;  // « photo|rayon » de la dernière réponse
    let photoId = null, readyPhoto = null, since = 0;  // photo du cercle ; photo dont le relief est arrivé ; début de l'attente du relief
    let cursor = null, aim = false;  // position de la souris dans la visionneuse ; souris au-dessus du cercle
    let readTimer = null, retryTimer = null, bound = false, drawn = false, wait = null;
    let veil = null, handle = null, diamond = null, labelYaw = null;

    // État ----------------------------------------------------------------------------------------

    const circle = () => etat.circle ?? null;
    const photoHere = () => Boolean(etat.psv && etat.photo && etat.measuring && $("#mode").value === "height");
    const posedHere = () => photoHere() && circle()?.pose?.photo === etat.photo.id && !etat.aiming;
    const setupOn = () => photoHere() && etat.aiming && choice === "rtk" && Boolean(circle()?.ok);
    /** « reglage » (cercle à régler), « pose » (pied posé, cercle atténué) ou null (rien). */
    const mode = () => (posedHere() ? "pose" : setupOn() ? "reglage" : null);
    const used = () => (mode() === "pose" ? circle().pose.r : radius);  // rayon tracé

    // Calcul --------------------------------------------------------------------------------------

    /** Cercle de la photo affichée (circle_line) ; vrai si la réponse a changé. */
    function load(relief = true) {
      const r = used();
      const answer = etat.app ? etat.app.circle_line(r, relief) : JSON.stringify({ error: "Calcul en chargement" });
      if (answer === raw) return false;
      raw = answer;
      line = JSON.parse(answer);
      lineFor = `${etat.photo?.id}|${r}`;
      ring = line.error ? [] : line.points.map(([, yaw, pitch]) => [wrap(yaw), pitch]).sort((a, b) => a[0] - b[0]);
      if (!line.error && !line.sol_en_lecture) readyPhoto = etat.photo?.id;
      return true;
    }

    /** Élévation du cercle (radians) au lacet donné, interpolée entre ses deux points voisins (passage de ±π compris). */
    function pitchAt(yaw) {
      const n = ring.length;
      if (!n) return null;
      const y = wrap(yaw);
      let hi = 0;
      while (hi < n && ring[hi][0] < y) hi++;
      const prev = ring[(hi - 1 + n) % n], next = ring[hi % n];
      const from = hi === 0 ? prev[0] - TWO_PI : prev[0], to = hi === n ? next[0] + TWO_PI : next[0];
      const t = Math.max(0, Math.min(1, (y - from) / (to - from || 1)));
      return prev[1] + t * (next[1] - prev[1]);
    }

    const waiting = () => mode() === "reglage" && Boolean(line) && !line.error && line.sol_en_lecture && readyPhoto !== etat.photo?.id && Date.now() - since < READ_MAX;

    /** Relief du cercle pas encore arrivé : nouvel essai toutes les READ_RETRY ms, au plus READ_MAX ms. */
    function pollRelief() {
      clearTimeout(retryTimer);
      retryTimer = null;
      if (!mode() || !line || line.error || !line.sol_en_lecture || Date.now() - since > READ_MAX) return;
      retryTimer = setTimeout(() => {
        retryTimer = null;
        if (!mode()) return;
        if (load(true)) draw();
        pollRelief();
      }, READ_RETRY);
    }

    // Rayon ---------------------------------------------------------------------------------------

    function setRadius(value) {
      const next = Math.round(Math.max(MIN, Math.min(MAX, value)) * 100) / 100;
      if (mode() !== "reglage" || next === radius) return;
      radius = next;
      load(false);  // aperçu : le relief déjà lu sert en attendant
      draw();
      showPanel();
      clearTimeout(readTimer);
      readTimer = setTimeout(() => {  // molette arrêtée : relief lu pour ce rayon
        if (mode() !== "reglage") return;
        since = Date.now();
        if (load(true)) draw();
        pollRelief();
      }, READ_DELAY);
    }

    function onWheel(event) {
      if (mode() !== "reglage" || event.ctrlKey || event.target.closest?.(".psv-navbar, .psv-panel, .psv-notification")) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const delta = event.deltaY || event.deltaX;
      if (!delta) return;
      const notches = event.deltaMode !== 0 ? -Math.sign(delta) : -Math.max(-1, Math.min(1, delta / 100));
      setRadius(radius + notches * (event.shiftKey ? FINE : STEP));
    }

    function onKey(event) {
      if (mode() !== "reglage" || !["ArrowUp", "ArrowDown"].includes(event.key) || event.ctrlKey || event.altKey || event.metaKey || etat.pointSelected) return;
      if (document.activeElement?.matches?.("input:not([type=radio]), select, textarea")) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      setRadius(radius + (event.key === "ArrowUp" ? 1 : -1) * (event.shiftKey ? FINE : STEP));
    }

    // Souris ----------------------------------------------------------------------------------------

    /** Direction (yaw, pitch) sous le pointeur, ou null. */
    const spherical = (point) => etat.psv.dataHelper.viewerCoordsToSphericalCoords(point);

    function onMove(event) {
      if (!mode()) return;
      const box = etat.psv.container.getBoundingClientRect();
      cursor = { x: event.clientX - box.left, y: event.clientY - box.top };
      syncAim();
    }

    function onLeave() {
      cursor = null;
      syncAim();
    }

    /** Souris au-dessus du cercle (visée du sommet) : verticale et losange, voile plus clair. */
    function syncAim() {
      let above = false;
      if (mode() === "reglage" && cursor && ring.length) {
        const here = spherical(cursor);
        const pitch = pitchAt(here.yaw);
        above = pitch !== null && here.pitch > pitch;
      }
      if (above || aim) {
        aim = above;
        draw();
      }
    }

    /** Clic dans la photo (visionneuse.js) : au-dessus du cercle, le pied est posé (circle_height) ; vrai si le clic est pris. */
    function onClick(data) {
      if (mode() !== "reglage" || data.rightclick) return false;
      if (waiting()) return true;
      const foot = pitchAt(data.yaw);
      if (foot === null) return false;
      if (data.pitch <= foot) {
        Bus.status("Cliquez le sommet au-dessus du cercle (ou choisissez « triangulé »).", "echec");
        return true;
      }
      Bus.refresh(etat.app.circle_height(radius, data.yaw, data.pitch, foot));
      return true;
    }

    // Dessin ----------------------------------------------------------------------------------------

    /** Écran (px dans la visionneuse) d'une direction, ou null derrière la vue. */
    function screenOf(yaw, pitch) {
      const view = etat.psv.getPosition();
      const cos = Math.sin(pitch) * Math.sin(view.pitch) + Math.cos(pitch) * Math.cos(view.pitch) * Math.cos(yaw - view.yaw);
      return cos <= 0.05 ? null : etat.psv.dataHelper.sphericalCoordsToViewerCoords({ yaw, pitch });
    }

    function overlay(kind, html) {
      const element = Object.assign(document.createElement("div"), { className: kind, innerHTML: html });
      element.setAttribute("aria-hidden", "true");
      etat.psv.container.append(element);
      return element;
    }

    function put(element, point) {
      element.hidden = !point;
      if (point) Object.assign(element.style, { left: `${point.x}px`, top: `${point.y}px` });
    }

    /** Voile au-dessus du tracé du cercle : polygone du bord haut de l'image jusqu'à la courbe du cercle projetée à l'écran. */
    function drawVeil(alpha) {
      if (!veil) {
        veil = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        veil.setAttribute("class", "cercle-voile");
        veil.innerHTML = "<path></path>";
        etat.psv.renderer.renderer.domElement.after(veil);  // sous la toile des traits, qui suit la photo
      }
      const path = veil.firstChild;
      if (!alpha || !ring.length || waiting()) {
        path.setAttribute("d", "");
        return;
      }
      const view = etat.psv.getPosition(), top = -5000;
      const points = ring.map(([yaw, pitch]) => [wrap(yaw - view.yaw), yaw, pitch]).sort((a, b) => a[0] - b[0])
        .map(([, yaw, pitch]) => screenOf(yaw, pitch)).filter(Boolean);
      let shape = "";
      if (points.length) {
        shape = `M${points[0].x} ${top}${points.map((p) => `L${p.x} ${p.y}`).join("")}L${points.at(-1).x} ${top}Z`;
      } else if (view.pitch > ring.reduce((sum, p) => sum + p[1], 0) / ring.length) {
        shape = "M-5000 -5000H5000V5000H-5000Z";  // cercle hors de la vue, vue au-dessus de lui : tout est au-delà
      }
      path.setAttribute("d", shape);
      path.setAttribute("fill", `rgba(0,0,0,${alpha})`);
    }

    /** Éléments HTML liés à la vue (voile, poignée, losange) : suivent chaque image. */
    function follow() {
      const on = mode();
      if (!on) {
        if (veil) veil.firstChild.setAttribute("d", "");
        if (handle) handle.hidden = true;
        if (diamond) diamond.hidden = true;
        return;
      }
      drawVeil(on === "reglage" ? (aim ? VEIL_AIM : VEIL) : 0);
      if (on !== "reglage" || waiting() || !ring.length) {
        if (handle) handle.hidden = true;
        if (diamond) diamond.hidden = true;
        return;
      }
      const view = etat.psv.getPosition(), fov = (etat.psv.state?.hFov || 90) * Math.PI / 180;
      handle ??= overlay("cercle-poignee", "<svg viewBox=\"0 0 40 40\" width=\"52\" height=\"52\"><g fill=\"#fff\" stroke=\"rgba(0,0,0,.35)\" stroke-width=\"1\" stroke-linejoin=\"round\"><path d=\"M20 3 31 15H9z\"/><path d=\"M20 37 9 25H31z\"/></g></svg>");
      const yaw = view.yaw + 0.19 * fov;
      put(handle, screenOf(yaw, pitchAt(yaw)));
      diamond ??= overlay("cercle-losange", "<svg viewBox=\"0 0 16 16\" width=\"16\" height=\"16\"><path d=\"M8 1 15 8 8 15 1 8z\" fill=\"#39ff14\" stroke=\"#000\" stroke-width=\"1.6\"/></svg>");
      if (aim && cursor) {
        const here = spherical(cursor);
        put(diamond, screenOf(here.yaw, pitchAt(here.yaw)));
      } else {
        diamond.hidden = true;
      }
    }

    /** Tracé du cercle, de son étiquette et de la visée dans la seconde couche de Traits. */
    function draw() {
      const on = mode();
      if (!on || !line || line.error || waiting() || !ring.length) {
        if (drawn) Traits.setExtra();
        drawn = false;
        follow();
        syncWaiting();
        return;
      }
      Traits.attach(etat.psv);
      const view = etat.psv.getPosition();
      const color = line.far ? RED : GREEN;
      const closed = [...line.points, line.points[0]].map(([, yaw, pitch]) => [yaw, pitch]);
      const layer = { lines: [{ points: closed, color, width: 2.5, alpha: on === "pose" ? POSED_ALPHA : 1 }], labels: [] };
      if (on === "reglage") {
        labelYaw = view.yaw;
        layer.labels.push({ at: [labelYaw, pitchAt(labelYaw)], type: "mesure", place: "dessus", lift: 22, flip: true, flipLift: -22,
          text: `◯ ${metres(line.r)} m` });
        if (aim && cursor) {
          const here = spherical(cursor);
          layer.lines.push({ points: [[here.yaw, pitchAt(here.yaw)], [here.yaw, here.pitch]], color: GREEN, width: 2.5, dash: [8, 6] });
        }
      }
      Traits.setExtra(layer);
      drawn = true;
      follow();
      syncWaiting();
    }

    function syncWaiting() {
      if (waiting()) {
        wait ??= Attente.start($("#vue"), { message: "" });
        wait.etape("Relief du sol");
      } else if (wait) {
        if (mode()) wait.ok();
        else wait.fin();
        wait = null;
      }
    }

    // Fiche ---------------------------------------------------------------------------------------

    const radios = () => document.querySelectorAll("#pied-choix input[name=pied-choix]");

    /** Choix du pied et lecture du cercle dans la fiche de la hauteur. */
    function showPanel() {
      const box = $("#pied-choix");
      if (!box) return;
      const state = circle();
      box.hidden = !(etat.measuring && $("#mode").value === "height" && etat.aiming && state && !$("#vue").hidden);
      const rtk = $("#pied-rtk");
      rtk.disabled = !state?.ok;
      rtk.parentElement.classList.toggle("grise", rtk.disabled);
      rtk.parentElement.title = state?.ok ? "" : state?.reason ?? "";
      const effective = choice === "rtk" && !rtk.disabled ? "rtk" : "tri";
      for (const radio of radios()) radio.checked = radio.value === effective;
      const on = mode() === "reglage";
      const reading = $("#cercle-lecture"), advice = $("#cercle-consigne");
      reading.hidden = !on || !line || Boolean(line.error);
      if (!reading.hidden) {
        reading.querySelector("strong").textContent = `Cercle : ${metres(line.r)} m`;
        reading.querySelector("span").textContent = line.sol_en_lecture ? "Relief en lecture" : `Sol ${line.sol}`;
      }
      advice.hidden = !on || !line?.far;  // la consigne ordinaire est celle de la fiche (src/mesure.js) ; ici, l'alerte au-delà de 12 m
      advice.classList.toggle("alerte", Boolean(on && line && line.far));
      advice.textContent = FAR_TEXT;
    }

    // Liens ---------------------------------------------------------------------------------------

    function bind() {
      if (bound || !etat.psv) return;
      bound = true;
      const container = etat.psv.container;
      container.addEventListener("pointermove", onMove, true);
      container.addEventListener("pointerleave", onLeave);
      container.addEventListener("wheel", onWheel, { capture: true, passive: false });
      document.addEventListener("keydown", onKey, true);
      etat.psv.addEventListener("render", follow);
      const moved = () => {
        const yaw = etat.psv.getPosition().yaw;
        if (mode() === "reglage" && (labelYaw === null || Math.abs(wrap(yaw - labelYaw)) > 0.004)) draw();
      };
      etat.psv.addEventListener("position-updated", moved);
      etat.psv.addEventListener("zoom-updated", moved);
    }

    /** Calcul relu (après chaque mesure, changement de photo ou de mode) : fiche, cercle et voile remis à jour. */
    function refresh() {
      const on = mode();
      if (on) bind();
      const id = etat.photo?.id ?? null;
      if (id !== photoId) {  // nouvelle photo : cercle retracé pour elle
        photoId = id;
        raw = null;
        line = null;
        ring = [];
        readyPhoto = null;
        since = Date.now();
      }
      if (on && (raw === null || lineFor !== `${id}|${used()}`)) {
        since = Date.now();
        load(true);
      }
      if (!on) {
        aim = false;
        clearTimeout(readTimer);
        clearTimeout(retryTimer);
      }
      draw();
      showPanel();
      if (on) pollRelief();
    }

    document.addEventListener("change", (event) => {
      if (event.target.name !== "pied-choix") return;
      choice = event.target.value;
      etat.footChoice = choice;  // lu par src/mesure.js : en-tête, consigne et pastille de la hauteur
      event.target.blur();  // les flèches ↑↓ règlent alors le cercle, pas le choix
      refresh();
      host.applyMeasureUi?.();
    });

    return { refresh, onClick, get radius() { return radius; }, get mode() { return mode(); } };
  },
};

export { Cercle };
