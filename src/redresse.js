// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
// Redresser la verticale de l'image en glissant sur la droite verte de la mesure de hauteur (#81). Seule la hauteur redresse : en
// relevé, plus de redressement à la main. La poignée est la droite verte (src/hauteur-curseur.js) : c'est elle qui détecte le survol et
// le glisser et appelle ici turnStart / turnMove / turnEnd (curseur à flèches en cercle, bulle) ; bouton gauche maintenu, glisser à
// droite tourne l'image dans le sens des aiguilles d'une montre, à gauche dans l'autre sens (0,1° pour 10 px) ; double clic sur la
// droite ou « Rétablir l'image » : retour à zéro. La droite reste fixe à l'écran pendant le glisser (c'est HauteurCurseur qui la fige) :
// l'image tourne jusqu'à ce que l'objet s'aligne dessus ; au relâchement la verticale enregistrée est la direction de la droite TELLE QU'ELLE EST
// FIGÉE À L'ÉCRAN (pas la verticale de l'écran : la photo peut avoir déjà un calage, la droite garde l'inclinaison où l'utilisateur l'a figée) et
// l'image n'est plus recalée : rien ne bouge au relâchement.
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
// Un seul réglage, la case « Forcer le calage manuel vertical » (gardée dans le stockage local), deux états :
// - décochée (par défaut, mode « calcul ») : la rotation devient la verticale vraie de la photo dans le calage Python
//   (Calibration.set_hand_tilt, source « redressée à la main (droite verte) »), devant toutes les sources mais pour la seule mesure de
//   hauteur (clics, visées, triangulation : Calibration.tilt(hand=True)) ; la vue du dessus et la largeur ne la voient pas ;
// - cochée (mode « force ») : la même verticale passe devant toutes les sources pour tous les calculs (set_hand_tilt forced, rang 0).
// Dans les deux états, la rotation est gardée par photo et reposée au retour sur la photo (après la triangulation, par exemple).
//
// Modèle : une rotation de l'image autour du point saisi de la droite (cap ψ de ce point, dans le repère de l'écran), regardant
// à l'horizontale, est une rotation de la sphère autour de l'axe horizontal de cap ψ, d'un angle ρ (positif : sens des aiguilles d'une montre vu de la caméra, le haut de l'image
// passe à droite). Plusieurs glissers se composent exactement (matrice 3 x 3 R, de la photo vers l'écran). Repère des calculs ici :
// celui de PSV (x = -cos(pitch) sin(yaw), y = sin(pitch), z = cos(pitch) cos(yaw)) ; la verticale vraie vue de la photo est R^T (0, 1, 0),
// donnée à Python en (est = sin yaw, nord = cos yaw, haut) = (-x, z, y). Avec la droite verte, la verticale enregistrée u n'est pas celle de
// l'écran : la droite a au départ la direction u0 dans la photo, donc R0 u0 à l'écran (R0 : rotation au départ) ; après le glisser (R), la
// verticale vraie voulue est cette direction d'écran, soit u = R^T R0 u0 dans la photo (R reste celle du glisser, jamais recalée).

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
  const length = Math.hypot(x, y, z);
  if (!length) return { yaw: 0, pitch: 0 };
  const i = Math.atan2(x, z), raw = i <= 0 ? -i : TWO_PI - i;
  return { yaw: raw >= TWO_PI ? 0 : raw, pitch: Math.asin(Math.max(-1, Math.min(1, y / length))) };
}

/** Rotation de PSV (sphereCorrection : pan, tilt, roll, ordre YXZ de three.js) équivalente à la matrice m. */
function euler(m) {
  const tilt = Math.asin(-Math.max(-1, Math.min(1, m[1][2])));
  if (Math.abs(m[1][2]) < 0.9999999) return { tilt, pan: Math.atan2(m[0][2], m[2][2]), roll: Math.atan2(m[1][0], m[1][1]) };
  return { tilt, pan: Math.atan2(-m[2][0], m[0][0]), roll: 0 };
}

/** Plus petite rotation qui ramène la verticale `up` (vecteur de PSV) en haut (0, 1, 0) : celle du calage de Python (untilt). */
function minimal(up) {
  const axis = [-up[2], 0, up[0]];  // up x haut
  const sin = Math.hypot(axis[0], axis[2]);
  if (sin < EPS) return IDENTITY;
  return rotation([axis[0] / sin, 0, axis[2] / sin], Math.atan2(sin, up[1]));
}

const Redresse = {
  /** Branche le redressement ; host : etat (état partagé). Rend install (visionneuse prête), convertClick, onPicture, setShown, ready, turnStart, turnMove, turnEnd, bubble, reset,
   * photo, monde, et angle, mode, matrix (lus par les essais). */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { etat, store } = host;
    let R = IDENTITY;  // photo -> écran, pour la photo affichée
    let total = 0;  // degrés : somme des glissers (lecture de la fiche)
    let photoId = null;
    let installed = null;  // visionneuse équipée
    let mode = store.get("redressement", "calcul") === "force" ? "force" : "calcul";  // « calcul » : mesure de hauteur seulement ; « force » : tous les calculs
    let drag = null, bubbleBox = null, shown = false;  // shown : la droite verte est affichée (fiche visible)
    const kept = new Map();  // photo -> { R, total, mode } : rotations données au calage
    const views = new Map();  // photo -> { R, total } : rotation de l'image, reposée au retour sur la photo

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

    const READINGS = { calcul: "mesure de hauteur seulement", force: "imposée à tous les calculs" };

    function panel() {
      const box = $("#redresse-fiche");
      if (!box) return;
      box.hidden = !shown;
      const turned = !isIdentity(R);
      const force = $("#redresse-forcer");
      force.checked = mode === "force";
      force.disabled = !turned;  // image droite : rien à forcer (l'état coché reste mémorisé)
      $("#redresse-lecture").textContent = `Rotation de l'image : ${turned ? signed(total) : text(0)}° (${READINGS[mode]})`;
      const back = $("#redresse-retablir");
      back.disabled = !turned;
      back.title = turned ? "Remet l'image dans l'état de la photo, rotation à zéro (double clic sur la droite verte : de même)"
        : "L'image n'est pas tournée : rien à rétablir";
    }

    /** La verticale de la photo redressée est donnée au calage de Python (ou retirée si l'image est droite). `vertical` : verticale vraie vue de
     * la photo (vecteur de PSV, repère de la photo), celle de la droite verte figée ; R reste alors telle quelle. Sans elle (essai sans droite)
     * ni verticale gardée pour la photo : la verticale de l'écran, et R devient exactement la rotation que Python applique (untilt). */
    function commit(vertical) {
      if (!etat.app || !etat.photo || etat.photo.id !== photoId) return;
      if (isIdentity(R)) {
        kept.delete(photoId);
        Bus.refresh(etat.app.set_hand_tilt(undefined, undefined, undefined));
        return;
      }
      let up = vertical ?? kept.get(photoId)?.up;
      if (!up) {
        up = apply(transpose(R), [0, 1, 0]);
        R = minimal(up);  // exactement la rotation que Python applique (untilt) : l'affichage et le calcul ne se quittent plus
      }
      kept.set(photoId, { R, total, mode, up });
      Bus.refresh(etat.app.set_hand_tilt(-up[0], up[2], up[1], mode === "force"));
      show();
    }

    /** Retour à zéro (double clic, bouton) ; le redressement est aussi retiré du calage. */
    function reset() {
      R = IDENTITY;
      total = 0;
      show();
      commit();
    }

    /** Une photo est chargée (picture-loaded) : la bibliothèque remet la sphère à zéro. Autre photo : la rotation de la photo quittée est
     * gardée, celle de la nouvelle reposée si elle a déjà été tournée (retour sur la photo de départ après la triangulation) ; une rotation
     * tournée sur une autre photo, ou dans l'autre état de la case, est donnée au calage. Même photo (rechargement en HD) : rotation
     * reposée. Case décochée, une photo qui a une autre inclinaison garde celle-là pour les calculs (Calibration.tilt) : la rotation n'y est
     * que visuelle. */
    function onPicture(id) {
      if (id !== photoId) {
        if (drag) {
          drag = null;
          bubble(null, "");
        }
        if (photoId) {
          if (isIdentity(R)) views.delete(photoId);
          else views.set(photoId, { R, total });
        }
        photoId = id ?? null;
        ({ R = IDENTITY, total = 0 } = views.get(photoId) || kept.get(photoId) || {});
        if (!isIdentity(R) && kept.get(photoId)?.mode !== mode) commit();
      }
      show();
    }

    /** La droite verte est affichée (ou plus) : la fiche suit (appelé par HauteurCurseur ; jamais en relevé). */
    function setShown(on) {
      if (shown === Boolean(on)) return;
      shown = Boolean(on);
      panel();
    }

    /** Visionneuse équipée et photo affichée : l'image peut tourner. */
    const ready = () => Boolean(installed && etat.psv && etat.photo);

    // Glisser (piloté par HauteurCurseur) -------------------------------------------------------------

    /** Bulle près du pointeur (event : clientX, clientY) ; texte vide : bulle cachée. */
    function bubble(event, label) {
      if (!label) {
        if (bubbleBox) {
          bubbleBox.textContent = "";
          bubbleBox.hidden = true;
        }
        return;
      }
      if (!event) return;
      const view = $("#vue").getBoundingClientRect();
      if (!bubbleBox) {
        bubbleBox = Object.assign(document.createElement("div"), { id: "redresse-bulle", className: "redresse-bulle" });
        $("#vue").append(bubbleBox);
      }
      bubbleBox.textContent = label;
      bubbleBox.hidden = false;
      bubbleBox.style.left = `${event.clientX - view.left + 24}px`;
      bubbleBox.style.top = `${event.clientY - view.top - 14}px`;
    }

    const turnText = () => (total === 0 ? "Glisser : redresser la verticale"
      : `${total > 0 ? "↻" : "↺"} ${signed(total)}° · ${total > 0 ? "sens des aiguilles d'une montre" : "sens inverse des aiguilles"}`);

    /** Début du glisser : x (px, clientX du pointeur) ; yaw (radians, repère de l'ÉCRAN) : cap de l'axe horizontal de la rotation ; up (facultatif,
     * {yaw, pitch} dans le repère de la PHOTO) : direction de la droite verte au départ (son point de fuite vers le haut), enregistrée à la fin. */
    /** Début d'un glisser. yaw : cap de l'axe horizontal de rotation (repère de l'écran) ; pivot ({yaw, pitch}, repère de l'écran,
     * facultatif) : axe passant par ce point, qui reste immobile à l'écran (le pied de la droite verte : la droite figée et celle que
     * Python retrace au relâchement coïncident, sans saut ni décalage) ; up : verticale de la droite au départ (repère de la photo). */
    function turnStart({ x, yaw, pivot, up }) {
      drag = { x, R, total, axis: toVector(pivot ?? { yaw, pitch: 0 }), u0: up ? toVector(up) : null };
    }

    /** Le pointeur est en x : rotation composée, image et traits remis à jour ; rend le texte de la bulle. */
    function turnMove(x) {
      if (!drag) return turnText();
      const angle = (x - drag.x) * DEG_PER_PX;  // degrés, positif : vers la droite
      total = drag.total + angle;
      R = mul(rotation(drag.axis, angle * Math.PI / 180), drag.R);
      show();
      return turnText();
    }

    /** Fin du glisser : la verticale est donnée au calage de Python. */
    function turnEnd() {
      if (!drag) return;
      const { R: R0, u0 } = drag, moved = R0 !== R;
      drag = null;
      if (!moved) return;
      if (!u0) {
        kept.delete(photoId);  // sans droite : verticale de l'écran, pas une verticale gardée d'un glisser précédent
        return commit();
      }
      const u = apply(transpose(R), apply(R0, u0)), length = Math.hypot(...u);
      commit(u.map((v) => v / length));  // un simple appui sans glisser ne change rien
    }

    function bind() {
      $("#redresse-retablir").addEventListener("click", reset);
      $("#redresse-forcer").addEventListener("change", (event) => {
        mode = event.target.checked ? "force" : "calcul";
        store.set("redressement", mode);
        commit();
        panel();
      });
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
    }

    bind();
    panel();
    return {
      install, convertClick, onPicture, setShown, ready, turnStart, turnMove, turnEnd, bubble, reset, photo, monde,
      get angle() { return total; },
      get mode() { return mode; },
      get matrix() { return R; },
    };
  },
};

export { Redresse };
