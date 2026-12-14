// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Mesure de hauteur dans la visionneuse : la verticale vraie du pied (droite verte en trait plein) et deux curseurs horizontaux, qui dépassent
// de chaque côté de la droite, comme les poignées de la mesure en largeur (src/largeur.js) : celui du PIED (h = 0, le point de référence) et celui du
// SOMMET se règlent en les GLISSANT le long de la droite (un simple clic ne pose plus le sommet : Python le refuse). Géométrie : Session.height_cursor
// (py/core/session.py, texte JSON ou « null » hors mesure de hauteur) : points [yaw, pitch] de h = start (−2 m, sous le pied) à 12 m par pas de 0,1 m
// (h = start + indice × pas), hauteur du sommet, distance, editable (faux pendant les visées : hauteur verrouillée). Le pied glissé de h m (set_foot_height)
// recale le pied du point de référence sur cette photo : le sommet garde sa place dans l'image, la hauteur change ; le curseur et la droite suivent en direct. Relue à chaque rafraîchissement de l'état (Bus « refresh »).
// Gestes (même mécanisme que la largeur : événements Pointer captés avant la visionneuse, qui ne mesure ni ne tourne pendant le geste, et le clic
// qui suit le relâchement est avalé) : saisie à ±8 px (±22 px au doigt) du trait du sommet ; le pointeur est projeté sur la droite à l'écran (segment le
// plus proche, interpolation), la hauteur s'affiche en direct, et seul le RELÂCHEMENT l'envoie à Python (set_top_height, ou set_foot_height pour le pied). Molette : un cran = un pixel de
// la photo affichée le long de la droite (vers le haut de l'écran en roulant vers le haut), envoyé après WHEEL_DELAY ms sans nouveau cran.
// Corps de la droite (à GRAB_PX de la polyligne visible, hors portée des curseurs, qui restent prioritaires) : glisser = redresser la verticale de
// l'image (src/redresse.js : turnStart, turnMove, turnEnd), même pendant les visées. L'écran de la droite est FIGÉ pendant le glisser : la position à
// l'écran de chaque point de la droite est mémorisée au départ et tracée avec la rotation courante (redresse.photo), la droite et les curseurs ne bougent
// pas pendant que l'image tourne ; au relâchement la verticale est enregistrée et la géométrie relue (droite redevenue la verticale vraie). Double clic
// sur la droite : image remise à zéro ; molette : zoom de la visionneuse.
// Loupe ronde partagée (src/loupe.js, #hauteur-loupe) ouverte pendant le glisser et la molette. Tracé dans une couche de Traits qui lui est propre
// (setExtra, couche « hauteur ») : elle n'écrase pas celle de la largeur.

import { Bus } from "./bus.js";
import { Loupe } from "./loupe.js";
import { Traits } from "./traits.js";

const GREEN = "#39ff14", RED = "#ff1f3d";  // couleurs de la largeur (src/largeur.js) : droite verte, curseurs rouges
const LINE_WIDTH = 2.5;  // px : épaisseur de la droite (celle de la largeur)
const DOT_PX = 1;  // px : rayon du point blanc au milieu de chaque curseur (comme les poignées de la largeur)
const CURSOR_PX = 28;  // px : longueur totale d'un curseur (trait horizontal à l'écran, centré sur la droite, qui dépasse de chaque côté)
const CURSOR_WIDTH = 3, CURSOR_WIDTH_HOVER = 5;  // px : épaisseur d'un curseur au repos, et du sommet survolé ou glissé
const GRAB_PX = 8, GRAB_PX_TOUCH = 22;  // px : portée de la saisie d'un curseur (pied ou sommet) (distance du pointeur à son trait), à la souris et au doigt
const DEFAULT_TOP = 2;  // m : hauteur où le curseur du sommet attend tant qu'aucun sommet n'est posé et qu'aucun autre n'est fait
const MIN_TOP = 0.05, MAX_TOP = 12;  // m : bornes de la hauteur du sommet (la droite va de −2 à 12 m)
const FOOT_GAP = 0.05;  // m : le pied reste au moins à cet écart sous le sommet
const STEP = 0.1;  // m : pas des points de la droite (height_cursor)
const WHEEL_DELAY = 300;  // ms : délai sans nouveau cran de molette avant l'envoi de la hauteur à Python (au plus un envoi par série)
const WHEEL_NOTCH = 40;  // deltaY au-delà duquel un événement de molette vaut un cran entier ; en deçà : pavé tactile, fractions
const WHEEL_PX = 1;  // px de la photo affichée par cran de molette
const LABEL_LIFT = 0;  // px : étiquette de la hauteur à côté du curseur du sommet (place « cote »), sans décollement
const LABEL_GAP = 40;  // px : étiquette décollée de la droite, au-delà de la moitié d'un curseur (14 px) et de son liseré (comme src/mesure.js)
const LOUPE_TICK_PX = 56;  // px : longueur (deux fois celle du curseur de la visionneuse) à l'écran du curseur agrandi de la loupe (quel que soit le zoom)
const LOUPE_GAP_PX = 9;  // px (dans la loupe) : rayon du vide autour du point visé
const LOUPE_DOT_PX = 1.5;  // px (dans la loupe) : rayon du point blanc de visée
const LOUPE_TOLERANCE = 10;  // px de plus que la portée de saisie avant que la loupe gardée après un geste se ferme

const HauteurCurseur = {
  GREEN, RED, CURSOR_PX, GRAB_PX, GRAB_PX_TOUCH, DEFAULT_TOP, MIN_TOP, MAX_TOP, FOOT_GAP, WHEEL_DELAY, WHEEL_PX,

  /** Hauteur faite hors de la droite à curseurs (autre point de référence, choix d'un nouveau, mesure finie) : même style, droite
   * verte du pied au sommet et curseurs rouges fixes à ses bouts ([yaw, pitch], radians, repère de la photo). Tracée par src/mesure.js. */
  fixed(foot, top) {
    const tick = (at, across) => ({ at, across, color: RED, length: CURSOR_PX, width: CURSOR_WIDTH, dot: DOT_PX });
    return { line: { points: [foot, top], color: GREEN, width: LINE_WIDTH, dash: null }, ticks: [tick(foot, top), tick(top, foot)] };
  },

  /** Branche les curseurs ; host : { etat, redresse } (redresse : src/redresse.js). Rend { read, geometry, top, loupe } (lus par les essais : géométrie relue, hauteur affichée, loupe). */
  init(host) {
    const { etat, redresse } = host;
    let geo = null;  // dernière géométrie lue (height_cursor), null hors mesure de hauteur
    let live = null;  // m : hauteur du sommet affichée en direct pendant le glisser ou la molette (pas encore envoyée à Python), sinon null
    let liveFoot = null;  // m : décalage du pied (par rapport à h = 0) affiché en direct, sinon null
    let drag = null;  // { id, which, dx, dy } : glisser en cours, du « pied » ou du « sommet » (dx, dy : décalage pointeur -> trait, au doigt)
    let wheelTimer = null, wheelWhich = null, engaged = false;  // minuterie d'envoi de la molette et curseur qu'elle règle ; curseur engagé (loupe gardée à sa place tant qu'il est survolé)
    let focus = "sommet";  // curseur que la loupe montre : « pied » ou « sommet »
    let turn = null, frozen = null, shownPoints = null;  // glisser sur la droite : { id } ; points de la droite à l'écran au départ (repère de l'écran) ; leur tracé dans le repère de la photo pendant le glisser
    let lineHover = false;  // pointeur sur le corps de la droite (hors curseurs)
    let touch = false, hover = null, bound = null;  // hover : curseur survolé (« pied », « sommet ») ou null
    const loupe = Loupe.create({ etat, id: "hauteur-loupe", source: loupeSource, onHide() { engaged = false; } });

    const fmt = (h) => `${h.toFixed(2).replace(".", ",")} m`;
    const grabPx = () => (touch ? GRAB_PX_TOUCH : GRAB_PX);
    const editable = () => Boolean(geo?.editable);
    /** Hauteur du curseur du sommet : en direct, posée, ou celle d'attente (2 m) ; null s'il n'y en a pas (hauteur verrouillée). */
    const others = () => geo?.others ?? [];  // sommets déjà faits depuis ce point sur cette photo : curseurs fixes
    const waiting = () => (others().length ? Math.max(MIN_TOP, Math.min(...others()) / 2) : DEFAULT_TOP);  // nouveau curseur (« Nouvelle mesure depuis A ») : à mi-chemin entre le pied (h = 0) et le sommet déjà fait le plus bas
    const topHeight = () => (!geo?.editable ? (geo?.top ?? null) : (live ?? geo.top ?? waiting()));
    const start = () => geo?.start ?? 0;  // h (m) du premier point de la droite
    const footHeight = () => liveFoot ?? 0;  // h (m) du curseur du pied : 0 au repos (le pied est l'origine de la droite), décalé pendant son réglage
    const heightOf = (which) => (which === "pied" ? footHeight() : topHeight());
    const ready = () => Boolean(geo && etat.psv && etat.photo);
    const pts = () => shownPoints ?? geo.points;  // points de la droite tracés : ceux de height_cursor, ou figés à l'écran pendant le glisser de redressement

    /** Écran (px dans la visionneuse) d'une direction de la photo, ou null derrière la vue (comme src/largeur.js). */
    function screenOf(yaw, pitch) {
      const view = etat.psv.getPosition();
      const at = redresse.monde({ yaw, pitch });
      const cos = Math.sin(at.pitch) * Math.sin(view.pitch) + Math.cos(at.pitch) * Math.cos(view.pitch) * Math.cos(at.yaw - view.yaw);
      if (cos <= 0.05) return null;
      return etat.psv.dataHelper.sphericalCoordsToViewerCoords({ yaw, pitch });
    }

    const local = (event) => {
      const box = etat.psv.container.getBoundingClientRect();
      return [event.clientX - box.left, event.clientY - box.top];
    };

    function segmentDistance(x, y, ax, ay, bx, by) {
      const dx = bx - ax, dy = by - ay, t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
      return Math.hypot(x - ax - t * dx, y - ay - t * dy);
    }

    /** Direction [yaw, pitch] de la droite à la hauteur h (m), interpolée entre deux points consécutifs (le lacet est ramené dans ±π du premier). */
    function pointAt(h) {
      const points = pts(), f = Math.max(0, Math.min(points.length - 1, (h - start()) / STEP)), i = Math.min(points.length - 2, Math.floor(f)), t = f - i;
      const a = points[i], b = points[i + 1];
      let dyaw = b.yaw - a.yaw;
      dyaw -= 2 * Math.PI * Math.round(dyaw / (2 * Math.PI));
      return [a.yaw + t * dyaw, a.pitch + t * (b.pitch - a.pitch)];
    }

    const screenAt = (h) => screenOf(...pointAt(h));

    /** Hauteur (m, continue) du point de la droite le plus proche de (x, y) à l'écran : projection sur les segments consécutifs (ceux devant la
     * caméra), hauteur interpolée au point projeté ; bornée à [low, high] ; null si aucun segment n'est visible. */
    function heightAt(x, y, low, high) {
      let best = null, bestD = Infinity, previous = null;
      pts().forEach(({ yaw, pitch }, i) => {
        const s = screenOf(yaw, pitch), current = s ? [start() + i * STEP, s.x, s.y] : null;
        if (previous && current) {
          const [h0, x0, y0] = previous, dx = current[1] - x0, dy = current[2] - y0;
          const t = Math.max(0, Math.min(1, ((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy || 1)));
          const d = Math.hypot(x - x0 - t * dx, y - y0 - t * dy);
          if (d < bestD) [best, bestD] = [h0 + t * (current[0] - h0), d];
        }
        previous = current;
      });
      return best === null ? null : Math.max(low, Math.min(high, best));
    }

    /** Extrémités à l'écran du trait horizontal du curseur à la hauteur h, longueur `length` : perpendiculaire à la droite à l'écran. */
    function cursorSegment(h, length = CURSOR_PX) {
      const c = screenAt(h), n = screenAt(h + STEP <= MAX_TOP ? h + STEP : h - STEP);
      if (!c || !n) return null;
      const dx = n.x - c.x, dy = n.y - c.y, len = Math.hypot(dx, dy);
      if (len < 1e-6) return null;
      const px = -dy / len * length / 2, py = dx / len * length / 2;
      return { c, a: { x: c.x - px, y: c.y - py }, b: { x: c.x + px, y: c.y + py }, ux: dx / len, uy: dy / len };
    }

    /** Bornes (m) de la hauteur d'un curseur : le sommet de MIN_TOP à MAX_TOP, le pied du début de la droite (−2 m) à +2 m, sous le sommet. */
    function limits(which) {
      if (which === "sommet") return [MIN_TOP, MAX_TOP];
      const top = topHeight();
      return [start(), Math.min(-start(), top === null ? Infinity : top - FOOT_GAP)];
    }

    /** Curseur (« pied » ou « sommet ») dont le trait est à portée de saisie (grabPx() de plus tolerance) de (x, y), le plus proche s'ils le sont tous deux ; null sinon. */
    function pick(x, y, tolerance = 0) {
      if (!ready() || !editable()) return null;
      let best = null, bestD = grabPx() + tolerance;
      for (const which of ["sommet", "pied"]) {
        const h = heightOf(which), s = h === null ? null : cursorSegment(h);
        const d = s ? segmentDistance(x, y, s.a.x, s.a.y, s.b.x, s.b.y) : Infinity;
        if (d <= bestD) [best, bestD] = [which, d];
      }
      return best;
    }

    /** Point de la droite visible le plus proche de (x, y) à l'écran : { d (px), at: [yaw, pitch] de la photo } ; null si aucun segment n'est visible. */
    function nearLine(x, y) {
      let best = null, previous = null;
      for (const [yaw, pitch] of linePoints()) {
        const s = screenOf(yaw, pitch), current = s ? { x: s.x, y: s.y, yaw, pitch } : null;
        if (previous && current) {
          const dx = current.x - previous.x, dy = current.y - previous.y;
          const t = Math.max(0, Math.min(1, ((x - previous.x) * dx + (y - previous.y) * dy) / (dx * dx + dy * dy || 1)));
          const d = Math.hypot(x - previous.x - t * dx, y - previous.y - t * dy);
          if (!best || d < best.d) {
            let dyaw = current.yaw - previous.yaw;
            dyaw -= 2 * Math.PI * Math.round(dyaw / (2 * Math.PI));
            best = { d, at: [previous.yaw + t * dyaw, previous.pitch + t * (current.pitch - previous.pitch)] };
          }
        }
        previous = current;
      }
      return best;
    }

    /** Corps de la droite à portée de saisie de (x, y) (hors curseurs, prioritaires) : le point visé, sinon null. Pas entre le pied et le plus
     * haut des sommets (curseurs de mesure) : le redressement s'y désactive, pour ne pas tourner l'image en réglant une hauteur ; il se
     * fait au-dessus. */
    function pickLine(x, y) {
      if (!ready() || !redresse.ready() || pick(x, y)) return null;
      const near = nearLine(x, y);
      if (!near || near.d > grabPx()) return null;
      const tops = [topHeight(), ...others()].filter((v) => v !== null && v !== undefined);
      const h = tops.length ? heightAt(x, y, -Infinity, Infinity) : null;
      return h !== null && h >= footHeight() && h <= Math.max(...tops) ? null : near;
    }

    /** Texte du curseur en direct : hauteur résultante (sommet − pied) si un sommet est réglable, sinon décalage du pied. */
    function liveText(which) {
      if (which === "sommet" || geo?.top != null) return fmt(topHeight() - footHeight());
      return `pied ${footHeight() >= 0 ? "+" : "−"}${Math.abs(footHeight()).toFixed(2).replace(".", ",")} m`;
    }

    /** Points [yaw, pitch] de la droite visible : du pied (décalé en direct s'il l'est) au haut ; au repos, de h = 0. */
    function linePoints() {
      const low = footHeight(), first = start();
      return [pointAt(low), ...pts().filter((_, i) => first + i * STEP > low + 1e-9).map(({ yaw, pitch }) => [yaw, pitch])];
    }

    // Tracé ------------------------------------------------------------------------------------

    function draw() {
      redresse.setShown(ready());  // fiche du redressement : visible quand la droite l'est
      if (!ready()) {
        if (hasLayer) Traits.setExtra({}, "hauteur");
        hasLayer = false;
        return;
      }
      Traits.attach(etat.psv);
      const top = topHeight(), grabbed = drag?.which ?? hover;
      const foot = footHeight();
      const ticks = [...others(), foot].map((h) => ({ at: pointAt(h), across: pointAt(h + STEP <= MAX_TOP ? h + STEP : h - STEP), color: RED,
        length: CURSOR_PX, width: CURSOR_WIDTH, dot: DOT_PX }));  // sommets déjà faits : curseurs fixes ; pied : mobile (le dernier)
      ticks[ticks.length - 1].width = grabbed === "pied" ? CURSOR_WIDTH_HOVER : CURSOR_WIDTH;
      const labels = [];
      if (liveFoot !== null) labels.push({ at: pointAt(foot), type: "mesure", place: "cote", gap: LABEL_GAP, lift: LABEL_LIFT, text: liveText("pied") });
      if (top !== null) {
        ticks.push({ at: pointAt(top), across: pointAt(top + STEP <= MAX_TOP ? top + STEP : top - STEP), color: RED,
          length: CURSOR_PX, width: grabbed === "sommet" ? CURSOR_WIDTH_HOVER : CURSOR_WIDTH, dot: DOT_PX });
        if (live !== null) labels.push({ at: pointAt(top), type: "mesure", place: "cote", gap: LABEL_GAP, lift: LABEL_LIFT, text: liveText("sommet") });
      }
      Traits.setExtra({ lines: [{ points: linePoints(), color: GREEN, width: LINE_WIDTH }], ticks, labels }, "hauteur");
      hasLayer = true;
    }
    let hasLayer = false;

    /** Relit la géométrie (height_cursor) et redessine ; appelée à chaque rafraîchissement de l'état. */
    function read() {
      let next = null;
      try {
        next = etat.app ? JSON.parse(etat.app.height_cursor()) : null;
      } catch { /* pas de géométrie */ }
      if (!next) {
        const hadTurn = Boolean(turn);
        cancelWheel();
        live = liveFoot = null;
        drag = null;
        frozen = shownPoints = turn = null;
        lineHover = false;
        hover = null;
        loupe.hide();
        if (hadTurn) {
          redresse.bubble(null, "");
          redresse.turnEnd();
        }
      } else if (!drag && !wheelTimer) {
        live = liveFoot = null;
      }
      geo = next;
      bind();
      setCursor();
      draw();
      loupe.repaint();
      return geo;
    }

    // Gestes ------------------------------------------------------------------------------------

    function setCursor(grabbing = Boolean(drag)) {
      const classes = etat.psv?.container.classList;
      if (!classes) return;
      classes.toggle("hauteur-curseurs", editable());  // curseurs réglables : plus de réticule de mesure (le clic ne pose pas de sommet) ; gardé pendant les visées
      classes.toggle("hauteur-sommet", Boolean(hover) && !grabbing);
      classes.toggle("hauteur-glisse", grabbing);
      classes.toggle("redresse-tourne", lineHover || Boolean(turn));  // flèches en cercle : survol et glisser de redressement
    }

    function setHover(which) {
      if (which === hover) return;
      hover = which;
      setCursor();
      if (ready()) draw();
    }

    function setLineHover(on, event) {
      if (on && event) redresse.bubble(event, "Glisser : redresser la verticale");
      if (on === lineHover) return;
      lineHover = on;
      if (!on) redresse.bubble({ clientX: 0, clientY: 0 }, "");
      setCursor();
    }

    /** Hauteur du sommet (ou décalage du pied) envoyée à Python (relâchement, ou fin d'une série de crans) ; la géométrie est relue ensuite. */
    function commit(which, h) {
      live = liveFoot = null;
      Bus.refresh(which === "pied" ? etat.app.set_foot_height(h) : etat.app.set_top_height(h));
      read();
    }

    function cancelWheel() {
      clearTimeout(wheelTimer);
      wheelTimer = null;
    }

    /** Série de crans en attente : envoyée tout de suite. */
    function flushWheel() {
      if (!wheelTimer) return;
      cancelWheel();
      const which = wheelWhich, h = which === "pied" ? liveFoot : live;
      if (h !== null) commit(which, h);
    }

    function onDown(event) {
      touch = event.pointerType === "touch";
      const mouse = event.pointerType === "mouse";
      if (!ready() || (mouse && event.button !== 0)) return;
      const [x, y] = local(event);
      const which = editable() ? pick(x, y) : null;
      if (!which) {
        const line = pickLine(x, y);
        if (line) startTurn(event, line);
        return;
      }
      event.stopImmediatePropagation();  // la visionneuse ne tourne pas, ne mesure pas
      event.preventDefault();
      flushWheel();  // série de crans en attente : envoyée avant de saisir
      const s = cursorSegment(heightOf(which));
      focus = which;
      drag = { id: event.pointerId, which, dx: touch && s ? s.c.x - x : 0, dy: touch && s ? s.c.y - y : 0 };  // au doigt, le curseur garde son décalage sous le doigt
      try {
        etat.psv.container.setPointerCapture(event.pointerId);
      } catch { /* pointeur déjà relâché : le glisser s'arrêtera au pointerup */ }
      engaged = false;  // glissement : la loupe suit le point (elle n'est plus figée)
      loupe.cancelHide();
      loupe.show();
      setCursor(true);
      draw();
    }

    /** Début du redressement : rotation autour de la direction du pied (repère de l'écran), qui reste immobile ; droite et curseurs figés à l'écran. */
    function startTurn(event, line) {
      event.stopImmediatePropagation();  // ni rotation de la visionneuse, ni mesure
      event.preventDefault();
      flushWheel();
      frozen = geo.points.map(redresse.monde);
      shownPoints = geo.points;
      turn = { id: event.pointerId };
      const [footYaw, footPitch] = pointAt(0);  // pivot : le pied reste immobile à l'écran, l'objet tourne autour de lui
      redresse.turnStart({ x: event.clientX, pivot: redresse.monde({ yaw: footYaw, pitch: footPitch }), up: geo.up });
      try {
        etat.psv.container.setPointerCapture(event.pointerId);
      } catch { /* pointeur inconnu (événement simulé) : le glisser se suit sans capture */ }
      lineHover = true;
      setCursor();
      redresse.bubble(event, "Glisser : redresser la verticale");
    }

    function onMove(event) {
      touch = event.pointerType === "touch";
      if (!ready()) return;
      const [x, y] = local(event);
      if (turn) {
        if (event.pointerId !== turn.id) return;
        event.stopImmediatePropagation();
        const label = redresse.turnMove(event.clientX);
        shownPoints = frozen.map(redresse.photo);  // la droite reste où elle était à l'écran
        draw();
        redresse.bubble(event, label);
        return;
      }
      if (!drag) {
        const which = pick(x, y);
        setHover(which);
        setLineHover(!which && Boolean(pickLine(x, y)), event);
        if (loupe.isOpen) {
          if (pick(x, y, LOUPE_TOLERANCE)) loupe.cancelHide();
          else loupe.hideSoon();
        }
        return;
      }
      if (event.pointerId !== drag.id) return;
      event.stopImmediatePropagation();
      const h = heightAt(x + drag.dx, y + drag.dy, ...limits(drag.which));
      if (h === null) return;
      if (drag.which === "pied") liveFoot = h;
      else live = h;
      draw();
      loupe.repaint();
    }

    /** Fin du redressement : verticale enregistrée (redresse.turnEnd), géométrie relue ; le clic qui suit n'atteint pas la visionneuse. */
    function endTurn(event) {
      event.stopImmediatePropagation();
      try {
        etat.psv.container.releasePointerCapture(event.pointerId);
      } catch { /* déjà relâché */ }
      turn = frozen = shownPoints = null;
      redresse.bubble(event, "");
      redresse.turnEnd();
      lineHover = false;
      read();
      const [x, y] = local(event);
      setLineHover(Boolean(pickLine(x, y)), event);
      swallowClick();
    }

    function swallowClick() {
      const container = etat.psv.container, stop = (e) => e.stopImmediatePropagation();
      container.addEventListener("click", stop, { capture: true, once: true });
      setTimeout(() => container.removeEventListener("click", stop, { capture: true }), 100);
    }

    function onUp(event) {
      if (turn && event.pointerId === turn.id) return endTurn(event);
      if (!drag || event.pointerId !== drag.id) return;
      event.stopImmediatePropagation();
      try {
        etat.psv.container.releasePointerCapture(event.pointerId);
      } catch { /* déjà relâché */ }
      const which = drag.which, h = which === "pied" ? liveFoot : live;
      drag = null;
      const [x, y] = local(event);
      if (h !== null) commit(which, h);
      engaged = true;  // loupe gardée, figée, tant que le curseur est survolé (fermée à la sortie)
      setHover(pick(x, y));
      setCursor(false);
      swallowClick();  // le clic qui suit le relâchement ne doit pas atteindre la visionneuse (mesure, photo voisine)
    }

    /** mousedown et touchstart sur un curseur : la visionneuse ne les voit pas (elle y verrait le début d'une rotation). */
    function onLegacyDown(event) {
      const t = event.touches ? event.touches[0] : event;
      if (event.touches) touch = true;
      if (!t || !ready()) return;
      const at = local(t);
      if ((editable() && pick(...at)) || pickLine(...at)) event.stopImmediatePropagation();
    }

    /** Double clic sur le corps de la droite : image remise à zéro (la visionneuse ne zoome pas). */
    function onDblClick(event) {
      if (!pickLine(...local(event))) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      redresse.reset();
      read();
    }

    // appui long au doigt : pas de menu contextuel sur le curseur ni pendant un glissement
    const onMenu = (event) => {
      if (drag || turn || (touch && ready() && ((editable() && pick(...local(event))) || pickLine(...local(event))))) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
    };

    /** Cran(s) de molette d'un événement, sans accélération (un événement de souris = un cran entier, un pavé tactile = des fractions) ; positif = vers le haut. */
    function wheelNotches(event) {
      if (event.deltaMode !== 0) return -Math.sign(event.deltaY);
      return -Math.max(-1, Math.min(1, event.deltaY / WHEEL_NOTCH));
    }

    /** Curseur (« pied » ou « sommet ») déplacé de `notches` pixels de la photo affichée le long de la droite, vers le HAUT de l'écran si notches > 0 : pas fixé à l'écran. */
    function nudge(which, notches) {
      const h = heightOf(which), eps = 0.05;
      const a = screenAt(h - eps), b = screenAt(h + eps);
      if (!a || !b) return false;
      const len = Math.hypot(b.x - a.x, b.y - a.y);
      if (len < 1e-6) return false;
      const up = Math.sign(a.y - b.y) || 1;  // sens de h croissant : vers le haut de l'écran (1) ou vers le bas (-1)
      const [low, high] = limits(which);
      const next = Math.max(low, Math.min(high, h + up * notches * WHEEL_PX * 2 * eps / len));
      if (next === h) return false;
      if (which === "pied") liveFoot = next;
      else live = next;
      return true;
    }

    /** Molette sur un curseur (ou loupe ouverte : le dernier curseur saisi, sauf si l'autre est plus près) : réglage fin, la visionneuse ne zoome pas ;
     * la hauteur part à Python WHEEL_DELAY ms après le dernier cran. */
    function onWheel(event) {
      if (!ready() || !editable() || drag) return;
      const near = pick(...local(event));
      if (!engaged && !near) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const which = near ?? focus;
      if (wheelWhich !== which) flushWheel();  // l'autre curseur : la série en attente part d'abord
      wheelWhich = focus = which;
      engaged = true;
      loupe.show();
      loupe.cancelHide();
      const notches = wheelNotches(event);
      if (notches && nudge(which, notches)) {
        clearTimeout(wheelTimer);
        wheelTimer = setTimeout(() => {
          wheelTimer = null;
          const h = which === "pied" ? liveFoot : live;
          if (h !== null) commit(which, h);
        }, WHEEL_DELAY);
        draw();
      }
      loupe.repaint();
    }

    function onLeave() {
      setHover(null);
      if (!turn) setLineHover(false);
      if (loupe.isOpen && !drag) loupe.hideSoon();
    }

    function bind() {
      const container = etat.psv?.container;
      if (!container || bound?.container === container) return;
      unbind();
      container.style.touchAction = "none";  // au doigt, le navigateur ne prend jamais le geste
      const listeners = [["pointerdown", onDown, true], ["pointermove", onMove, true], ["pointerup", onUp, true], ["pointercancel", onUp, true],
        ["dblclick", onDblClick, true], ["mousedown", onLegacyDown, true], ["touchstart", onLegacyDown, true], ["contextmenu", onMenu, true],
        ["wheel", onWheel, { capture: true, passive: false }], ["pointerleave", onLeave, false]];
      for (const [type, fn, options] of listeners) container.addEventListener(type, fn, options);
      bound = { container, listeners };
    }

    function unbind() {
      if (!bound) return;
      const { container, listeners } = bound;
      for (const [type, fn, options] of listeners) container.removeEventListener(type, fn, options);
      container.style.touchAction = "";
      container.classList.remove("hauteur-curseurs", "hauteur-sommet", "hauteur-glisse", "redresse-tourne");
      bound = null;
    }

    // Loupe -------------------------------------------------------------------------------------

    /** Calque de la loupe : droite verte et curseurs agrandis (vide autour du point visé, point blanc au centre), l'autre curseur s'il est dans le champ. */
    function drawLoupeOverlay(ctx, project, Z, px) {
      const top = topHeight(), aimed = heightOf(focus);
      const target = aimed !== null ? screenAt(aimed) : null;
      ctx.save();  // la droite s'arrête au bord de la mire autour du point visé
      ctx.beginPath();
      ctx.rect(0, 0, px, px);
      if (target) {
        const [x, y] = project(target);
        ctx.moveTo(x + LOUPE_GAP_PX, y);
        ctx.arc(x, y, LOUPE_GAP_PX, 0, 2 * Math.PI);
      }
      ctx.clip("evenodd");
      ctx.beginPath();
      let pen = false;
      for (const [yaw, pitch] of linePoints()) {
        const s = screenOf(yaw, pitch);
        if (!s) { pen = false; continue; }
        const [x, y] = project(s);
        if (pen) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
        pen = true;
      }
      ctx.strokeStyle = GREEN;
      ctx.lineWidth = LINE_WIDTH;
      ctx.stroke();
      ctx.restore();
      const cursors = [footHeight(), ...others()];  // curseurs agrandis, rouges, vides au milieu avec le point blanc (comme les poignées de la largeur) : le pied et le sommet
      if (top !== null) cursors.push(top);
      for (const h of cursors) {
        const s = cursorSegment(h, LOUPE_TICK_PX);
        if (!s) continue;
        const [cx, cy] = project(s.c), [ax, ay] = project(s.a), [bx, by] = project(s.b);
        const k = LOUPE_GAP_PX / (Math.hypot(bx - ax, by - ay) / 2 || 1), mx = (bx - ax) / 2, my = (by - ay) / 2;
        for (const [width, color] of [[5, "rgba(0,0,0,0.45)"], [3, RED]]) {
          ctx.strokeStyle = color;
          ctx.lineWidth = width;
          ctx.beginPath();
          ctx.moveTo(ax, ay); ctx.lineTo(cx - mx * k, cy - my * k);
          ctx.moveTo(cx + mx * k, cy + my * k); ctx.lineTo(bx, by);
          ctx.stroke();
        }
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(cx, cy, LOUPE_DOT_PX, 0, 2 * Math.PI);
        ctx.fill();
      }
    }

    /** Pièces de la visionneuse à ne pas recouvrir (px de la visionneuse) : barre d'outils, bandeaux, étiquettes de la photo. */
    function loupeObstacles(box) {
      const rel = (r) => ({ left: r.left - box.left, top: r.top - box.top, right: r.right - box.left, bottom: r.bottom - box.top });
      const list = [];
      for (const element of document.querySelectorAll("#reglage-image, #haut-droite-vue, .bas-vue")) {
        const r = element.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) list.push(rel(r));
      }
      for (const r of Traits.labelRects()) list.push(rel(r));
      return list;
    }

    /** Ce que la loupe montre à chaque « render » (voir src/loupe.js) : le point visé du curseur saisi en dernier, null (loupe cachée) s'il n'y en a pas ou s'il est derrière la vue. */
    function loupeSource() {
      const top = ready() && editable() ? heightOf(focus) : null;
      const point = top !== null ? screenAt(top) : null;
      if (!point) return null;
      const lo = Math.max(start(), top - 0.05), hi = Math.min(MAX_TOP, top + 0.05);
      const a = screenAt(lo), b = screenAt(hi);  // échelle locale : écart à l'écran de deux points à ±5 cm
      return {
        target: point,
        trace: linePoints().map(([yaw, pitch]) => screenOf(yaw, pitch)).filter(Boolean),  // la droite à l'écran : la loupe reste de son côté
        obstacles: (box) => loupeObstacles(box),
        ppm: a && b ? Math.hypot(b.x - a.x, b.y - a.y) / (hi - lo) : 0,
        legend: focus === "pied" ? (geo.top != null ? `pied · hauteur ${liveText("pied")}` : liveText("pied")) : `hauteur ${fmt(top - footHeight())}`,
        drawOverlay: drawLoupeOverlay,
        touch,
        frozen: engaged,
      };
    }

    return { read, loupe, get geometry() { return geo; }, get top() { return topHeight(); }, get live() { return live; }, get liveFoot() { return liveFoot; }, get pending() { return wheelTimer !== null; } };
  },
};

export { HauteurCurseur };
