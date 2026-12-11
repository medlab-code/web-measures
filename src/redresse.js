// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
// Redresser la verticale de l'image en glissant sur la ligne bleue de la visionneuse (#81). Mesure de hauteur et relevé, là où
// #axe-vue est montré (src/mesure.js, applyMeasureUi) : la ligne devient une poignée (zone de saisie de 10 px, curseur à flèches en
// cercle, bulle) ; bouton gauche maintenu, glisser à droite tourne l'image dans le sens des aiguilles d'une montre, à gauche dans
// l'autre sens (0,1° pour 10 px) ; double clic sur la ligne ou « Rétablir l'image » : retour à zéro.
//
// Mécanisme : option sphereCorrection de Photo Sphere Viewer (la sphère entière tourne autour du centre de la vue). Lu dans la
// bibliothèque (@panoramax/web-viewer 5.3.1, PSV 5.15.1) :
// - setSphereCorrection tourne seulement le maillage de la photo (Euler YXZ : tilt, pan, roll) ;
// - sphericalCoordsToVector3 et la caméra n'en tiennent pas compte, et les clics (event.data.yaw / pitch, intersection du maillage
//   en coordonnées du monde) non plus : ils sortent dans le repère de l'ÉCRAN, pas celui de la photo.
// UNE frontière de conversion, ici : « photo » (le repère de la photo, celui de tout le reste de l'application et du calcul) et
// « monde » (le repère de l'écran, celui de PSV). Posée aux trois seuls endroits où l'application passe de l'un à l'autre :
// - dataHelper.sphericalCoordsToViewerCoords / viewerCoordsToSphericalCoords de la visionneuse (remplacés ici, une fois) : tous les
//   appelants (fiche, largeur, croix, visionneuse) reçoivent et rendent des angles de la photo ;
// - les clics (dispatchEvent de src/visionneuse.js appelle convertClick) ;
// - les traits, croix et étiquettes (src/traits.js : setFrame).
//
// Deux modes (réglage « Redressement », gardé dans le stockage local) :
// - « affichage » (par défaut) : seule l'image tourne, les calculs ne voient aucune différence (même yaw / pitch pour un même point de
//   la photo) ;
// - « calcul » : la même rotation devient la verticale vraie de la photo dans le calage Python (Calibration.set_hand_tilt, source
//   « redressée à la main (ligne bleue) », rang 0 de Calibration.tilt) ; l'image affichée reste redressée. Une photo calée dans la vue
//   du dessus garde ce calage pour les calculs (rang 1, devant) : la rotation n'y est que visuelle.
// Dans les deux modes, la rotation est gardée par photo et reposée au retour sur la photo (après la triangulation, par exemple).
//
// Modèle : une rotation de l'image autour du centre de la vue, regardant à l'horizontale au cap ψ, est une rotation de la sphère
// autour de l'axe horizontal de cap ψ, d'un angle ρ (positif : sens des aiguilles d'une montre vu de la caméra, le haut de l'image
// passe à droite). Plusieurs glissers se composent exactement (matrice 3 x 3 R, de la photo vers l'écran). Repère des calculs ici :
// celui de PSV (x = -cos(pitch) sin(yaw), y = sin(pitch), z = cos(pitch) cos(yaw)) ; la verticale vraie vue de la photo est R^T (0, 1, 0),
// donnée à Python en (est = sin yaw, nord = cos yaw, haut) = (-x, z, y).

import { Bus } from "./bus.js";
import { Traits } from "./traits.js";

const DEG_PER_PX = 0.01;  // 0,1° pour 10 px de glissement
const EPS = 1e-12;
const TWO_PI = 2 * Math.PI;
const IDENTITY = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
const text = (value) => value.toFixed(1).replace(".", ",").replace("-", "−");
const signed = (deg) => (deg > 0 ? "+" : "") + text(deg);

// Algèbre 3 x 3 (lignes) --------------------------------------------------------------------------

const mul = (a, b) => a.map((row) => [0, 1, 2].map((j) => row[0] * b[0][j] + row[1] * b[1][j] + row[2] * b[2][j]));
const transpose = (m) => [0, 1, 2].map((i) => [m[0][i], m[1][i], m[2][i]]);
const apply = (m, v) => m.map((row) => row[0] * v[0] + row[1] * v[1] + row[2] * v[2]);
const isIdentity = (m) => m.every((row, i) => row.every((v, j) => Math.abs(v - (i === j ? 1 : 0)) < EPS));

/** Rotation d'angle `angle` (rad) autour de l'axe unitaire `a` (Rodrigues). */
function rotation(a, angle) {
  const [x, y, z] = a, c = Math.cos(angle), s = Math.sin(angle), t = 1 - c;
  return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
    [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
    [t * x * z - s * y, t * y * z + s * x, t * z * z + c]];
}

/** Angles de la sphère -> vecteur de PSV, et retour (même convention que dataHelper : yaw dans [0, 2π[). */
const toVector = ({ yaw, pitch }) => [-Math.cos(pitch) * Math.sin(yaw), Math.sin(pitch), Math.cos(pitch) * Math.cos(yaw)];
function toAngles([x, y, z]) {
  const length = Math.hypot(x, y, z), i = Math.atan2(x, z);
  return { yaw: i < 0 ? -i : TWO_PI - i, pitch: Math.PI / 2 - Math.acos(y / length) };
}

/** Rotation de PSV (sphereCorrection : pan, tilt, roll, ordre YXZ de three.js) équivalente à la matrice m. */
function euler(m) {
  const tilt = Math.asin(-Math.max(-1, Math.min(1, m[1][2])));
  if (Math.abs(m[1][2]) < 0.9999999) return { tilt, pan: Math.atan2(m[0][2], m[2][2]), roll: Math.atan2(m[1][0], m[1][1]) };
  return { tilt, pan: Math.atan2(-m[2][0], m[0][0]), roll: 0 };
}

/** Plus petite rotation qui ramène la verticale `up` (vecteur de PSV) en haut (0, 1, 0) : celle du calage de Python (untilt). */
function minimal(up) {
  const axis = [up[2], 0, -up[0]];  // up x haut
  const sin = Math.hypot(axis[0], axis[2]);
  if (sin < EPS) return IDENTITY;
  return rotation([axis[0] / sin, 0, axis[2] / sin], Math.atan2(sin, up[1]));
}

const Redresse = {
  /** Branche le redressement ; host : etat (état partagé). Rend install (visionneuse prête), convertClick, onPicture, sync, reset,
   * photo, monde, et angle, mode, matrix (lus par les essais). */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { etat, store } = host;
    let R = IDENTITY;  // photo -> écran, pour la photo affichée
    let total = 0;  // degrés : somme des glissers (lecture de la fiche)
    let photoId = null;
    let installed = null;  // visionneuse équipée
    let mode = store.get("redressement", "affichage") === "calcul" ? "calcul" : "affichage";
    let drag = null, bubble = null;
    const kept = new Map();  // photo -> { R, total } : rotations appliquées au calage (mode calcul)
    const views = new Map();  // photo -> { R, total } : rotation de l'image, reposée au retour sur la photo (les deux modes)

    // Conversion -----------------------------------------------------------------------------------

    const monde = (sph) => (isIdentity(R) ? sph : toAngles(apply(R, toVector(sph))));
    const photo = (sph) => (isIdentity(R) ? sph : toAngles(apply(transpose(R), toVector(sph))));

    /** Clic de PSV (repère de l'écran) ramené dans le repère de la photo, une fois : data.yaw et data.pitch en radians, comme avant. */
    function convertClick(data) {
      if (!data || data.redresse || !Number.isFinite(data.yaw) || !Number.isFinite(data.pitch)) return;
      data.redresse = true;
      if (isIdentity(R)) return;
      Object.assign(data, photo(data));
    }

    // Affichage ------------------------------------------------------------------------------------

    /** Rotation de la sphère de PSV, traits et lecture de la fiche remis à jour. */
    function show() {
      if (installed) {
        installed.renderer.setSphereCorrection(isIdentity(R) ? undefined : euler(R));
        Traits.setFrame(isIdentity(R) ? null : monde);
        installed.needsUpdate();
      }
      panel();
    }

    function panel() {
      const box = $("#redresse-fiche");
      if (!box) return;
      box.hidden = $("#axe-vue").hidden;
      for (const radio of box.querySelectorAll("input[name=redressement]")) radio.checked = radio.value === mode;
      const turned = !isIdentity(R);
      $("#redresse-lecture").textContent = `Rotation de l'image : ${turned ? signed(total) : text(0)}° (${mode === "calcul" ? "appliquée aux calculs, sauf photo calée dans la vue du dessus" : "à l'affichage"})`;
      const back = $("#redresse-retablir");
      back.disabled = !turned;
      back.title = turned ? "Remet l'image dans l'état de la photo, rotation à zéro (double clic sur la ligne bleue : de même)"
        : "L'image n'est pas tournée : rien à rétablir";
    }

    /** Mode calcul : la verticale de la photo redressée est donnée au calage de Python (ou retirée si l'image est droite). */
    function commit() {
      if (mode !== "calcul" || !etat.app || !etat.photo || etat.photo.id !== photoId) return;
      if (isIdentity(R)) {
        kept.delete(photoId);
        Bus.refresh(etat.app.set_hand_tilt(undefined, undefined, undefined));
        return;
      }
      const up = apply(transpose(R), [0, 1, 0]);
      R = minimal(up);  // exactement la rotation que Python applique (untilt) : l'affichage et le calcul ne se quittent plus
      kept.set(photoId, { R, total });
      Bus.refresh(etat.app.set_hand_tilt(-up[0], up[2], up[1]));
      show();
    }

    /** Retour à zéro (double clic, bouton) ; en mode calcul, le redressement est aussi retiré du calage. */
    function reset() {
      R = IDENTITY;
      total = 0;
      show();
      commit();
    }

    /** Une photo est chargée (picture-loaded) : la bibliothèque remet la sphère à zéro. Autre photo : la rotation de la photo quittée est
     * gardée, celle de la nouvelle reposée si elle a déjà été tournée (retour sur la photo de départ après la triangulation), dans les deux
     * modes ; en mode calcul, une rotation tournée à l'affichage seul est donnée au calage. Même photo (rechargement en HD) : rotation
     * reposée. Une photo calée dans la vue du dessus garde ce calage pour les calculs (Calibration.tilt) : la rotation n'y est que visuelle. */
    function onPicture(id) {
      if (id !== photoId) {
        const shown = mode === "calcul" || !$("#axe-vue").hidden;  // hors hauteur et relevé, l'affichage seul n'est ni gardé ni reposé (sync)
        if (photoId && shown) {
          if (isIdentity(R)) views.delete(photoId);
          else views.set(photoId, { R, total });
        }
        photoId = id ?? null;
        ({ R = IDENTITY, total = 0 } = (shown && (views.get(photoId) || kept.get(photoId))) || {});
        if (mode === "calcul" && !isIdentity(R) && !kept.has(photoId)) commit();
      }
      show();
    }

    /** Fiche et poignée selon l'état de la mesure (appelé par applyMeasureUi). */
    function sync() {
      const handle = $("#axe-vue");
      handle.classList.toggle("redressable", Boolean(installed && etat.photo && !handle.hidden));
      if (handle.hidden && mode === "affichage" && !isIdentity(R)) {  // hors hauteur et relevé : l'affichage seul est rendu
        R = IDENTITY;
        total = 0;
        show();
      } else {
        panel();
      }
    }

    // Glisser --------------------------------------------------------------------------------------

    function bubbleAt(event, label) {
      const view = $("#vue").getBoundingClientRect();
      if (!bubble) {
        bubble = Object.assign(document.createElement("div"), { id: "redresse-bulle", className: "redresse-bulle" });
        $("#vue").append(bubble);
      }
      bubble.textContent = label;
      bubble.hidden = !label;
      bubble.style.left = `${event.clientX - view.left + 24}px`;
      bubble.style.top = `${event.clientY - view.top - 14}px`;
    }

    const turnText = () => (total === 0 ? "Glisser : redresser la verticale"
      : `${total > 0 ? "↻" : "↺"} ${signed(total)}° · ${total > 0 ? "sens des aiguilles d'une montre" : "sens inverse des aiguilles"}`);

    function bind() {
      const handle = $("#axe-vue");
      handle.addEventListener("pointerenter", (event) => { if (handle.classList.contains("redressable") && !drag) bubbleAt(event, "Glisser : redresser la verticale"); });
      handle.addEventListener("pointermove", (event) => {
        if (!handle.classList.contains("redressable")) return;
        if (drag) {
          const angle = (event.clientX - drag.x) * DEG_PER_PX;  // degrés, positif : vers la droite
          total = drag.total + angle;
          R = mul(rotation(drag.axis, angle * Math.PI / 180), drag.R);
          show();
          bubbleAt(event, turnText());
        } else {
          bubbleAt(event, "Glisser : redresser la verticale");
        }
      });
      handle.addEventListener("pointerleave", () => { if (!drag) bubbleAt({ clientX: 0, clientY: 0 }, ""); });
      handle.addEventListener("pointerdown", (event) => {
        if (event.button !== 0 || !handle.classList.contains("redressable") || !etat.psv) return;
        event.preventDefault();
        event.stopPropagation();  // rien n'arrive à la visionneuse : ni clic de mesure, ni visée
        try { handle.setPointerCapture(event.pointerId); } catch { /* pointeur inconnu (événement simulé) : le glisser se suit sans capture */ }
        const yaw = etat.psv.getPosition().yaw;  // axe : horizontale au cap de la vue
        drag = { x: event.clientX, R, total, axis: toVector({ yaw, pitch: 0 }) };
        handle.classList.add("glisse");
      });
      const end = (event) => {
        if (!drag) return;
        drag = null;
        handle.classList.remove("glisse");
        try { handle.releasePointerCapture(event.pointerId); } catch { /* idem */ }
        bubbleAt(event, "");
        commit();
      };
      handle.addEventListener("pointerup", end);
      handle.addEventListener("pointercancel", end);
      handle.addEventListener("click", (event) => { event.preventDefault(); event.stopPropagation(); });  // jamais un clic de mesure
      handle.addEventListener("contextmenu", (event) => { if (handle.classList.contains("redressable")) event.preventDefault(); });
      handle.addEventListener("dblclick", (event) => {
        if (!handle.classList.contains("redressable")) return;
        event.preventDefault();
        reset();
      });
      // La molette zoome même au-dessus de la ligne : elle est rendue à la visionneuse
      handle.addEventListener("wheel", (event) => {
        if (!etat.psv) return;
        event.preventDefault();
        etat.psv.container.dispatchEvent(new WheelEvent("wheel", event));
      }, { passive: false });
      $("#redresse-retablir").addEventListener("click", reset);
      for (const radio of document.querySelectorAll("#redresse-fiche input[name=redressement]")) {
        radio.addEventListener("change", () => {
          mode = radio.value === "calcul" ? "calcul" : "affichage";
          store.set("redressement", mode);
          if (mode === "calcul") {
            commit();
          } else if (etat.app && photoId && kept.delete(photoId)) {  // le calage redevient celui des calculs, l'image reste tournée
            Bus.refresh(etat.app.set_hand_tilt(undefined, undefined, undefined));
          }
          panel();
        });
      }
    }

    /** Visionneuse prête : conversion de ses appels, une fois. */
    function install(psv) {
      if (installed === psv) return;
      installed = psv;
      const helper = psv.dataHelper, toScreen = helper.sphericalCoordsToViewerCoords.bind(helper);
      const fromScreen = helper.viewerCoordsToSphericalCoords.bind(helper);
      helper.sphericalCoordsToViewerCoords = (sph) => toScreen(monde(sph));
      helper.viewerCoordsToSphericalCoords = (point) => {
        const sph = fromScreen(point);
        return sph && photo(sph);
      };
      sync();
    }

    bind();
    panel();
    return {
      install, convertClick, onPicture, sync, reset, photo, monde,
      get angle() { return total; },
      get mode() { return mode; },
      get matrix() { return R; },
    };
  },
};

export { Redresse };
