// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Réglages de l'affichage gardés dans le navigateur (fond de carte, filaire, inclinaison par le terrain, droite de mesure,
// filtrage anisotrope, PR, cadastre, parcelle visée) et fenêtre du profil en travers (« Profil » : loupe, légende,
// analyse fine du nuage LiDAR). Sorti de la page (app.js) : Reglages.init s'exécute à la même place qu'avant.

import { Attente } from "./attente.js";
import { Bus } from "./bus.js";
import { Carte } from "./carte.js";
import { Lieu } from "./lieu.js";
import { Nuage } from "./nuage.js";
import { Pdf } from "./pdf.js";
import { Profil } from "./profil.js";
import { echec } from "./erreurs.js";

const Reglages = {
  /** Branche les réglages et la fenêtre du profil sur la page ; host : etat (état partagé), fonctions de la page,
   * et noms déclarés plus bas (lus à chaque appel). */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const {
      store, map, etat, showOverViewer, mainZone, saveAs, photoFileName, placeMarkup, escapeHtml,
    } = host;

    // Choix du fond de carte : dans le panneau du « i » (attributions), au-dessus du texte des attributions ; visible quand il est ouvert
    const fonds = [
      ["noms", "Orthophoto +", "Orthophoto, noms des lieux et des rues, voies et numéros de route, limites des communes, toute la route départementale de la photo (dans son département) en surbrillance"],
      ["plan", "Plan IGN", ""], ["ortho", "Orthophoto", ""],
      ["express", "Ortho-express", "Orthophoto de l'année de la photo choisie"],
      ["mnt", "LiDAR MNT", "Ombrage du modèle numérique de terrain (sol nu) du LiDAR HD de l'IGN, là où il est publié"],
      ["mns", "LiDAR MNS", "Ombrage du modèle numérique de surface (sol, bâtiments, végétation) du LiDAR HD de l'IGN, là où il est publié"],
      ["mnh", "LiDAR MNH", "Estompage du modèle numérique de hauteur (IGN) : hauteur du sursol (bâtiments, arbres, haies, talus) au-dessus du sol, là où le LiDAR HD est publié"],
      ["ofm", "OpenFreeMap", "Données OpenStreetMap, tuiles vectorielles d'OpenFreeMap"],
    ];
    const fondBloc = Object.assign(document.createElement("div"), { className: "fond-carte" });
    fondBloc.innerHTML = '<label for="fond">Fond de carte</label><select id="fond">'
      + fonds.map(([v, t, d]) => `<option value="${v}"${d ? ` title="${escapeHtml(d)}"` : ""}>${t}</option>`).join("") + "</select>";
    const attribution = map.getContainer().querySelector(".maplibregl-ctrl-attrib");
    attribution.insertBefore(fondBloc, attribution.querySelector(".maplibregl-ctrl-attrib-inner"));
    for (const evt of ["click", "dblclick", "mousedown", "wheel"]) fondBloc.addEventListener(evt, (e) => e.stopPropagation());
    const fondSelect = fondBloc.querySelector("select");  // gardé : le « $ » de la page ne retrouve plus la carte une fois détachée
    fondSelect.value = store.get("fond", "noms").replace(/^osm$/, "ofm");  // OpenStreetMap France remplacé par OpenFreeMap
    if (!fondSelect.value) fondSelect.value = "noms";  // fond mémorisé qui n'existe plus
    map.on("load", () => Carte.setBackground(map, fondSelect.value));
    // Police des cartouches prête avant qu'ils ne soient dessinés
    document.fonts?.load("700 24px Inter").catch(() => {});
    Carte.showAdmin(map);  // limites des départements et des métropoles ; des communes avec « orthophoto avec noms »
    // Filaire Panoramax affiché ou non (choix mémorisé) : interrupteur dans l'étiquette verticale de la carte, avec le zoom
    // (même groupe que le bouton d'échange des vues, voir resultats.js) ; enfoncé = filaire visible
    const wire = Object.assign(document.createElement("button"), { type: "button", id: "filaire",
      innerHTML: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        + 'aria-hidden="true"><path d="M3 18l6-9 5 5 7-10"/><circle cx="3" cy="18" r="1.2"/><circle cx="9" cy="9" r="1.2"/>'
        + '<circle cx="14" cy="14" r="1.2"/><circle cx="21" cy="4" r="1.2"/></svg>' });
    const showWire = (on) => {
      wire.setAttribute("aria-pressed", String(on));
      wire.title = on ? "Masquer le filaire Panoramax (séquences et photos) sur la carte" : "Afficher le filaire Panoramax (séquences et photos) sur la carte";
      wire.ariaLabel = "Filaire Panoramax";
    };
    const wireOn = () => wire.getAttribute("aria-pressed") === "true";
    showWire(store.get("filaire", "1") === "1");
    map.addControl({
      onAdd: () => {
        (map.getContainer().querySelector(".maplibregl-ctrl-top-left .maplibregl-ctrl-group") || Object.assign(document.createElement("div"),
          { className: "maplibregl-ctrl maplibregl-ctrl-group" })).append(wire);
        return Object.assign(document.createElement("div"), { hidden: true });
      },
      onRemove: () => {},
    }, "top-left");
    map.on("load", () => Carte.setNetworkVisible(map, wireOn()));
    wire.addEventListener("click", () => {
      showWire(!wireOn());
      Carte.setNetworkVisible(map, wireOn());
      store.set("filaire", wireOn() ? "1" : "0");
    });
    fondSelect.addEventListener("change", (event) => {
      Carte.setBackground(map, event.target.value);
      store.set("fond", event.target.value);
    });
    $("#centrer").checked = store.get("centrer", "1") === "1";
    $("#centrer").addEventListener("change", (event) => store.set("centrer", event.target.checked ? "1" : "0"));
    // Inclinaison par le terrain hors agglomération (expérimental, ticket #29) : décochée par défaut
    $("#inclinaison-terrain").checked = store.get("inclinaison-terrain") === "1";
    $("#inclinaison-terrain").addEventListener("change", (event) => {
      store.set("inclinaison-terrain", event.target.checked ? "1" : "0");
      if (etat.app) Bus.refresh(etat.app.set_terrain_relay(event.target.checked));
    });
    // Bords de route (chute et dévers, ticket #31) : calculés à l'appui sur « Profil en travers » (visionneuse) ou, fenêtre du profil ouverte, aussitôt, jusqu'à la
    // distance de la réglette, gardée dans le navigateur
    const edgeZone = $("#bords-largeur");
    edgeZone.value = store.get("bords", edgeZone.value);
    const showEdgeZone = () => { $("#bords-valeur").textContent = `${edgeZone.value} m`; };
    showEdgeZone();
    edgeZone.addEventListener("input", showEdgeZone);
    edgeZone.addEventListener("change", () => {
      store.set("bords", edgeZone.value);
      if (etat.app) { etat.app.set_edge_zone(Number(edgeZone.value)); Bus.refresh(); }
    });
    // « Profil en travers » : coupe du terrain du dernier calcul pour la photo affichée
    // Case « Accotements » (traits verts du graphique, curseurs verts de la carte), de même retenue ; cochée par défaut, grisée sans bord affiché
    const shoulders = $("#profil-accotements");
    shoulders.checked = store.get("profil-accotements") !== "0";
    shoulders.addEventListener("change", () => {
      store.set("profil-accotements", shoulders.checked ? "1" : "0");
      if (etat.edgeProfile) drawProfile(true);  // redessin et curseurs de la carte (drawProfile)
    });
    // Case « Végétation » (analyse fine : ligne verte, herbe), de même retenue ; cochée par défaut, grisée sans analyse fine
    const plants = $("#profil-vegetation");
    plants.checked = store.get("profil-vegetation") !== "0";
    plants.addEventListener("change", () => {
      store.set("profil-vegetation", plants.checked ? "1" : "0");
      if (etat.edgeProfile) drawProfile(true);
    });
    // « Options avancées » du profil : une case par élément du graphique (data-option : masque d'affichage seul, Profil.draw ; data-coupe :
    // coupes voisines à ±5 ou ±10 m, retirées de l'affichage ET du calcul par Python, App.set_edge_along). Cochées par défaut, retenues
    // d'une session à l'autre ; grisée : rien de tel sur ce profil (ou, pour une coupe cochée, terrain illisible à cette distance)
    const optionBoxes = [...$("#profil-options").querySelectorAll("input[data-option]")];
    const cutBoxes = [...$("#profil-options").querySelectorAll("input[data-coupe]")];
    for (const box of [...optionBoxes, ...cutBoxes]) box.checked = store.get(`profil-opt-${box.dataset.option ?? `coupe-${box.dataset.coupe}`}`) !== "0";
    // « Autoriser le profil sur les ponts » : décochée par défaut (près d'un pont, fenêtre sans calcul) ; choix retenu, envoyé à Python (App.set_edge_bridges).
    // Jamais grisée : elle a toujours un effet possible (cochée, le bouton du profil n'est plus grisé sur un pont)
    const bridgeBox = $("#profil-pont");
    bridgeBox.checked = store.get("profil-opt-pont") === "1";
    const keptCuts = () => cutBoxes.filter((box) => box.checked).flatMap((box) => [-Number(box.dataset.coupe), Number(box.dataset.coupe)]);
    const showOptions = () => ({ ...Object.fromEntries(optionBoxes.map((box) => [box.dataset.option, box.checked])), pontAutorise: bridgeBox.checked });
    const optionPresence = (presence) => {
      const profile = etat.edgeProfile?.profile;
      for (const box of optionBoxes) {
        const grown = ["herbe", "vegetation", "canopee"].includes(box.dataset.option);  // lues par l'analyse fine, avec la case « Végétation »
        box.disabled = !profile || !presence?.[box.dataset.option] || (grown && !plants.checked);
      }
      for (const box of cutBoxes) {  // coupe cochée mais illisible (terrain absent à cette distance) : rien à retirer
        const along = Number(box.dataset.coupe);
        box.disabled = !profile || (box.checked && profile.coupes?.some((a) => Math.abs(a) === along)
          && !profile.profils.some((p) => Math.abs(p.le_long) === along));
      }
    };
    for (const box of optionBoxes) {
      box.addEventListener("change", () => {
        store.set(`profil-opt-${box.dataset.option}`, box.checked ? "1" : "0");
        if (etat.edgeProfile) drawProfile(true);  // étiquettes replacées sans l'élément masqué
      });
    }
    // Recalage des bords à la main, sans mode à activer : tant que la fenêtre du profil est ouverte, un curseur par bord du travers
    // de la photo est sur la droite de coupe de la carte (Carte.showBords), glissé le long d'elle ; au lâcher, Python relit
    // plateforme, largeurs, dévers et chute depuis les bords imposés (App.use_manual_edges, sans relire le terrain). Les bords
    // restent pour cette photo et cette coupe (repère du profil, côté Python) ; « Bords automatiques » remet ceux du calcul. À
    // l'ouverture de la fenêtre, la vue du dessus s'allume, pour voir les vrais bords sous la droite (le même
    // interrupteur que le faucon de la carte), et la carte se recentre si les curseurs sont sous la fenêtre : le premier appui
    // sur un curseur glisse aussitôt.
    const autoButton = $("#profil-bords-auto");
    const metres = (v) => v.toFixed(2).replace(".", ",");
    // Bord, accotement ou talus recalé à la main : « Bords automatiques » est actif
    const recaled = (profile) => Boolean(profile?.manuel?.length || profile?.talus_manuels?.length
      || Object.values(profile?.accotements || {}).some((a) => a.manuel));
    const showBordHandles = () => {
      const profile = etat.edgeProfile?.profile, rec = $("#fenetre-profil").open && profile ? Profil.recalage(profile) : null;
      autoButton.disabled = !recaled(profile);
      if (!rec) {
        Carte.showBords(map, null);
        return Carte.showAccotements(map, null);
      }
      const shoulderCursors = shoulders.checked && !shoulders.disabled;
      const from = profile.origine === "caméra" ? "de la caméra" : "de l'axe";
      Carte.showBords(map, {
        repere: rec.repere, x: rec.x, couleur: rec.couleur,
        // pas d'aimant : la position la plus proche permise (dans le terrain lu, deux bords à 0,10 m l'un de l'autre au moins)
        limite: (side, x) => Profil.limiteBord(rec, side, x),
        texte: (side, x) => {
          const width = rec.x.gauche !== undefined && rec.x.droit !== undefined ? Math.abs((side === "droit" ? x : rec.x.droit) - (side === "gauche" ? x : rec.x.gauche)) : null;
          return `bord ${side} : ${metres(Math.abs(x))} m à ${side === "gauche" ? "gauche" : "droite"} ${from}${width === null ? "" : ` · largeur ${metres(width)} m`}`;
        },
        deplace: (side, x) => {
          const wanted = Object.fromEntries([...rec.manuel, side].map((name) => [name, Math.abs(name === side ? x : rec.x[name])]));
          etat.app.use_manual_edges(JSON.stringify(rec.repere), JSON.stringify(wanted));
          Bus.refresh();
          drawProfile(true);
        },
      });
      // Accotements : un curseur vert plus fin par côté, à la largeur lue du calcul depuis le bord (3 m par défaut) ; la largeur
      // est gardée, pas la position : si le bord bouge, l'accotement le suit
      Carte.showAccotements(map, !shoulderCursors ? null : {
        repere: rec.repere, x: Profil.accotementsX(rec), couleur: rec.couleurAccotement,
        limite: (side, x) => Profil.limiteAccotement(rec, side, x),
        texte: (side, x) => `accotement ${side} : ${metres(Profil.largeurAccotement(rec, side, x))} m depuis le bord de chaussée`,
        deplace: (side, x) => {
          etat.app.use_manual_shoulders(JSON.stringify(rec.repere), JSON.stringify({ [side]: Profil.largeurAccotement(rec, side, x) }));
          Bus.refresh();
          drawProfile(true);
        },
      });
    };
    // À l'ouverture, les curseurs doivent être saisissables : la fenêtre du profil (non modale) ne les recouvre pas et ils sont
    // dans la carte. Sinon (carte en grand, fenêtre au centre ; carte déplacée ou zoomée avant) la carte est glissée pour amener le
    // milieu des curseurs au centre de la plus grande partie libre de la carte (bandes autour de la fenêtre), sans changer le zoom ;
    // vrai si la carte a été glissée
    const freeCursors = () => {
      const rec = etat.edgeProfile?.profile && Profil.recalage(etat.edgeProfile.profile);
      if (!rec) return false;
      const canvasEl = map.getCanvas(), dialogEl = $("#fenetre-profil");
      const sameDoc = canvasEl.ownerDocument === dialogEl.ownerDocument;
      const [o, p] = rec.repere, xs = Object.values(rec.x), mid = xs.reduce((a, b) => a + b, 0) / xs.length;
      const canvas = canvasEl.getBoundingClientRect(), dialog = dialogEl.getBoundingClientRect();
      const at = map.project([o[0] + mid * (p[0] - o[0]), o[1] + mid * (p[1] - o[1])]);
      const [x, y] = [at.x + canvas.left, at.y + canvas.top], margin = 40;
      const covered = sameDoc && dialog.width && x > dialog.left - margin && x < dialog.right + margin && y > dialog.top - margin && y < dialog.bottom + margin;
      const inside = x > canvas.left + margin && x < canvas.right - margin && y > canvas.top + margin && y < canvas.bottom - margin;
      if (inside && !covered) return false;
      const strips = [[canvas.left, canvas.top, dialog.left, canvas.bottom], [dialog.right, canvas.top, canvas.right, canvas.bottom],
        [canvas.left, canvas.top, canvas.right, dialog.top], [canvas.left, dialog.bottom, canvas.right, canvas.bottom]]
        .map(([l, t, r, b]) => [Math.max(l, canvas.left), Math.max(t, canvas.top), Math.min(r, canvas.right), Math.min(b, canvas.bottom)])
        .filter(([l, t, r, b]) => r - l >= 2 * margin && b - t >= 2 * margin)
        .sort((a, b) => (b[2] - b[0]) * (b[3] - b[1]) - (a[2] - a[0]) * (a[3] - a[1]));
      const free = covered ? strips[0] : [canvas.left, canvas.top, canvas.right, canvas.bottom];
      if (!free) return false;
      map.panBy([x - (free[0] + free[2]) / 2, y - (free[1] + free[3]) / 2], { duration: 300 });
      return true;
    };
    autoButton.addEventListener("click", () => {
      const profile = etat.edgeProfile?.profile;
      if (!recaled(profile) || !etat.app) return;
      etat.app.use_manual_edges(JSON.stringify(profile.repere), "{}");  // remet aussi les accotements à 3 m
      Bus.refresh();
      drawProfile(true);
    });
    // still : redessin par une case (accotements, végétation) : la légende, au-dessus des cases et boutons, ne raccourcit pas
    // (lignes de l'herbe et de la végétation retirées) pour qu'ils ne bougent pas ; un nouveau profil la remet à sa taille
    let frameKept = null;  // cadre du dernier dessin : { key (repère du travers), cadre }
    // Fond sous les ponts du profil en long (eau ou terrain, lu à part dans la BD TOPO : arrive après le profil) : le profil ouvert est redessiné à son arrivée
    const fondKey = () => (etat.edgeProfile?.profile?.en_long?.ouvrages || []).map((o) => o.fond ?? "").join();
    let fondDrawn = "";
    // Talus recalé sur le graphique (poignées rouges du dévers, Profil.draw) : au lâcher, Python relit pente et hauteur entre le haut
    // et le pied imposés (App.use_manual_talus, sans relire le terrain) ; la poignée gardait le focus du clavier, il lui est rendu
    const talusHandles = {
      deplace: (side, wanted, key) => {
        const profile = etat.edgeProfile?.profile;
        if (!profile || !etat.app) return;
        let refused = null;
        try {
          etat.app.use_manual_talus(JSON.stringify(profile.repere), JSON.stringify({ [side]: wanted }));
        } catch (error) {  // points hors du terrain lu : rien n'est gardé, le talus calculé revient et le dit
          console.error("Talus recalé :", error);
          refused = /ValueError: /.test(error.message) ? error.message.split("ValueError: ").pop().split("\n")[0] : "";  // texte français de nos ValueError seulement, jamais une trace Python
        }
        Bus.refresh();
        drawProfile(true);
        if (refused !== null) {
          const notice = Object.assign(document.createElement("p"), { className: "erreur-talus", role: "alert", textContent: `Recalage du talus refusé${refused ? ` : ${refused}` : ""}` });
          $("#fenetre-profil").querySelector(".legende").prepend(notice);
        }
        $("#fenetre-profil").querySelector(`[data-poignee="${key}"]`)?.focus();
      },
    };
    const drawProfile = (still = false) => {
      fondDrawn = fondKey();
      const dialog = $("#fenetre-profil"), box = dialog.querySelector(".legende");
      box.style.minHeight = still && box.offsetHeight ? `${box.offsetHeight}px` : "";
      const found = nuage.get(nuageKey(etat.edgeProfile.profile));
      // Redessin par une case : cadre du dessin précédent du même travers gardé (bornes en distance, hauteurs et échelle),
      // car changer les bords déplace le milieu de la chaussée, donc la zone lue, et le graphique glisserait (la case
      // « Accotements » ne le change pas non plus). Un nouveau dessin (ouverture, analyse fine finie) recalcule le cadre
      const key = nuageKey(etat.edgeProfile.profile), kept = still && frameKept?.key === key ? frameKept : null;
      const imposed = kept ? kept.cadre : null;
      const options = showOptions();
      const { svg, legend, long, cadre, presence } = Profil.draw(etat.edgeProfile.profile, found,
        plants.checked, etat.cameraUsed?.height || Number($("#camera").value) || 1.9, imposed,
        { ...options, accotements: shoulders.checked, recalerTalus: talusHandles });  // hauteur retenue pour la photo, le réglage en dernier recours
      optionPresence(presence);
      frameKept = { key, cadre };
      shoulders.disabled = !presence.bords || options.bords === false;  // aucun bord affiché : pas d'accotement possible
      Carte.showTravers(map, Profil.mapTrace(etat.edgeProfile.profile, cadre.x));  // travers et bords sur la carte (G5)
      showBordHandles();
      dialog.querySelector(".graphique").replaceChildren(svg, ...(long ? [long] : []));  // profil en long dessous
      $("#profil-pdf-long").disabled = !long;  // pas de 2e page sans profil en long
      dialog.querySelector(".legende").replaceChildren(legend);
    };
    // Loupe : graphique le plus grand possible (sans la légende) sans que la fenêtre dépasse de la grande zone principale
    // (que la visionneuse ou la carte y soit, comme la fenêtre elle-même) ; l'image PNG n'en dépend pas
    const fitProfile = () => {
      const dialog = $("#fenetre-profil"), chart = dialog.querySelector(".graphique");
      chart.style.width = "";
      dialog.style.maxWidth = "";
      if (!dialog.classList.contains("agrandi")) return;
      const box = mainZone().getBoundingClientRect();
      const ratio = chart.offsetWidth / (chart.offsetHeight || 1);  // les deux graphiques (en travers, en long) ensemble
      // Marges de la fenêtre en largeur ; en hauteur, place prise par le reste (titre, boutons), mesurée graphique compris
      const css = getComputedStyle(dialog), otherW = ["paddingLeft", "paddingRight", "borderLeftWidth", "borderRightWidth"]
        .reduce((sum, k) => sum + parseFloat(css[k]), 0), otherH = dialog.offsetHeight - chart.offsetHeight;
      const width = Math.max(200, Math.floor(Math.min(box.width - 16 - otherW, (box.height - 16 - otherH) * ratio)));
      chart.style.width = `${width}px`;
      dialog.style.maxWidth = `${width + otherW}px`;  // la rangée de boutons passe à la ligne au lieu d'élargir la fenêtre
    };
    // Légende pliée à chaque ouverture, le bouton la déplie : l'image PNG et le PDF la gardent ; grisé en loupe, où elle est déjà masquée
    const foldLegend = (on) => {
      const button = $("#profil-legende");
      $("#fenetre-profil").classList.toggle("legende-pliee", on);
      button.setAttribute("aria-pressed", String(on));
      button.textContent = on ? "Déplier la légende" : "Replier la légende";
      // Le bas de la fenêtre est gardé quand son contenu change (showOverViewer) : pliée ou dépliée, elle est recentrée
      $("#fenetre-profil").dispatchEvent(new Event("recentrer"));
    };
    $("#profil-legende").addEventListener("click", () => foldLegend(!$("#fenetre-profil").classList.contains("legende-pliee")));
    const zoomProfile = (on) => {
      const dialog = $("#fenetre-profil"), button = $("#profil-loupe");
      dialog.classList.toggle("agrandi", on);
      $("#profil-legende").disabled = on;
      button.setAttribute("aria-pressed", String(on));
      button.setAttribute("aria-label", on ? "Taille normale du graphique" : "Agrandir le graphique");
      fitProfile();
    };
    $("#profil-loupe").addEventListener("click", () => zoomProfile(!$("#fenetre-profil").classList.contains("agrandi")));
    window.addEventListener("resize", () => { if ($("#fenetre-profil").open) fitProfile(); });
    $("#fenetre-profil").addEventListener("close", () => zoomProfile(false));  // taille normale à la prochaine ouverture
    let openedFor = null;  // photo du profil affiché : la fenêtre n'étant pas modale, elle se ferme si la photo change
    // Profil désactivé près d'un pont : la fenêtre, ouverte sans calcul, ne montre que le message et la case (classe « bloque »)
    let blockedShown = false;
    function showBlocked(on) {
      if (on === blockedShown) return;
      blockedShown = on;
      $("#profil-pont-bloque").hidden = !on;
      $("#fenetre-profil").classList.toggle("bloque", on);
      if (on) {
        $("#fenetre-profil").querySelector("h2").textContent = "Profil en travers";
        Carte.showTravers(map, null);  // travers et curseurs des bords retirés de la carte
        showBordHandles();
      }
      $("#fenetre-profil").dispatchEvent(new Event("recentrer"));
    }
    function openBlocked() {
      if (profileDialog.open) return;
      document.dispatchEvent(new CustomEvent("outil-visionneuse", { detail: "profil" }));
      openedFor = etat.photo.id;
      showBlocked(true);
      showOverViewer(profileDialog, true, false);
    }
    /** Option cochée dans la fenêtre ouverte sur le message : le profil est arrivé, la fenêtre prend sa forme habituelle. */
    function leaveBlocked() {
      showBlocked(false);
      fillProfile(etat.photo);
    }
    function openProfile() {
      if (!etat.edgeProfile || $("#fenetre-profil").open) return;
      const feature = etat.photo;
      fillProfile(feature, () => {
        openedFor = feature.id;
        showOverViewer($("#fenetre-profil"), true, false);  // sur la grande zone, quel que soit l'échange carte / visionneuse ; non modale : la carte reste utilisable (curseurs des bords)
      });
    }
    function fillProfile(feature, beforeMap = () => {}) {
      const dialog = $("#fenetre-profil");
      const title = dialog.querySelector("h2");
      title.textContent = "Profil en travers" + (etat.edgeProfile.road ? ` · ${etat.edgeProfile.road}` : "");
      foldLegend(true);
      drawProfile();
      $("#profil-nuage-etat").textContent = "";
      nuageReady();
      beforeMap();
      // Vue du dessus allumée par son interrupteur (qui recentre la carte sur la photo, d'un saut : synchrone) si la photo en a une et
      // qu'elle n'est pas déjà allumée ; la carte est libérée de la fenêtre ensuite, pour que le premier appui glisse tout de suite
      const bird = $("#dessus");
      if (bird.disabled) Bus.status("Vue du dessus indisponible pour cette photo : les bords se recalent sur la carte sans elle.");
      else if (!bird.checked) {
        bird.checked = true;
        bird.dispatchEvent(new Event("change"));
      }
      // « Image complète » cochée d'office (par la même voie que la case : Dessus relit son état au « change ») : sans elle, la vue
      // du dessus est coupée à 8 m de part et d'autre de l'axe de la route, et les accotements, plus loin, resteraient hors vue. Elle
      // reste cochée à la fermeture (l'utilisateur garde la main). Sans vue du dessus pour cette photo, rien à garder.
      const edges = $("#dessus-bords");
      if (!bird.disabled && edges && !edges.checked) {
        edges.checked = true;
        edges.dispatchEvent(new Event("change"));
      }
      showBordHandles();  // fenêtre ouverte : curseurs des bords sur la carte (le dessin les a précédés, fenêtre encore fermée)
      requestAnimationFrame(freeCursors);  // sous la fenêtre (carte en grand), ils seraient inatteignables : la carte est glissée
      // Route, PR et commune de la photo, comme l'étiquette du lieu (déjà lus : sans requête)
      Lieu.describe(...feature.geometry.coordinates.slice(0, 2), feature).then(({ parts }) => {
        const place = [parts.voie || etat.edgeProfile.road, parts.pr, parts.commune].filter(Boolean).join(" – ");
        if (place && etat.photo === feature && dialog.open) title.textContent = `Profil en travers · ${place}`;
      }).catch(() => {});
    }
    // Bouton « Profil en travers » de la visionneuse (coupe du terrain, comme luminosité, contraste, hauteur et largeur) : un appui
    // calcule les bords de la photo affichée (App.request_edges), puis ouvre la fenêtre du profil dès que le calcul est rendu (ou tout de
    // suite s'il l'est déjà à cette largeur) ; enfoncé pendant le calcul (un second appui l'abandonne) et tant que la fenêtre est ouverte.
    // Une seule fonction à la fois parmi hauteur, profil en travers et largeur : « outil-visionneuse » annonce celle qui démarre.
    const profileButton = $("#profil-visionneuse"), profileDialog = $("#fenetre-profil");
    let waiting = null, profileCan = false;  // waiting : identifiant de la photo dont le calcul est attendu
    // Attente au centre de la visionneuse (Attente) pendant le calcul : icône du bouton ; l'étiquette #chute n'affiche plus « Calcul en cours »
    let waitingAnimation = null;
    function startWaiting(id, delai, zone = $("#vue")) {
      stopWaiting("fin");
      waiting = id;
      waitingAnimation = Attente.start(zone, { icone: profileButton.querySelector("svg")?.outerHTML, message: "", delai });
    }
    /** Fin de l'attente : « ok » (profil rendu), « fin » (abandon, photo changée), ou le texte de l'échec. */
    function stopWaiting(issue) {
      waiting = null;
      if (issue === "ok") waitingAnimation?.ok();
      else if (issue === "fin") waitingAnimation?.fin();
      else waitingAnimation?.echec(issue);
      waitingAnimation = null;
    }
    function showProfileButton() {
      const on = waiting !== null || profileDialog.open;
      profileButton.setAttribute("aria-pressed", String(on));
      profileButton.classList.toggle("actif", on);
      profileButton.disabled = !on && !profileCan;
      // Fenêtre fermée, la réglette attend le résultat du calcul du bouton ; ouverte, elle reste utilisable pendant un recalcul
      // (un nouveau lâcher remplace le calcul en cours). Pendant un recalcul, les curseurs des bords et « Bords automatiques »
      // sont grisés : ils agiraient sur le profil qui va être remplacé
      const recalculating = waiting !== null && profileDialog.open;
      $("#bords-largeur").disabled = waiting !== null && !profileDialog.open;
      document.body.classList.toggle("profil-recalcul", recalculating);
      if (etat.mapWindow && !etat.mapWindow.closed) {
        etat.mapWindow.document.body?.classList.toggle("profil-recalcul", recalculating);
      }
      autoButton.disabled = recalculating || !recaled(etat.edgeProfile?.profile);
    }
    /** Appelé à chaque rafraîchissement : fall, chute et bords de la photo (null en lecture) ; grisé comme l'ancien bouton « Profils »
     * (lecture, pont, rien à calculer ni à montrer) ; fenêtre ouverte quand le calcul attendu est rendu, attente abandonnée s'il échoue
     * ou si la photo change. */
    function updateProfile(fall, reading) {
      const ready = etat.app?.edges_ready();
      // Près d'un pont, option décochée (fall.profil_bloque) : le bouton ouvre la fenêtre sans calcul (message et case pour autoriser le profil)
      profileCan = Boolean(etat.photo) && !reading && (Boolean(fall?.profil_bloque)
        || (!(fall && !fall.edges && !fall.profil_possible) && Boolean(ready || etat.edgeProfile)));
      if (waiting !== null) {
        if (etat.photo?.id !== waiting || reading || fall?.profil_bloque) stopWaiting("fin");  // profil désactivé entre-temps : calcul abandonné
        else if (etat.edgeProfile && !ready) {
          stopWaiting("ok");
          if (profileDialog.open) { if (!blockedShown) drawProfile(); }  // distance changée fenêtre ouverte : coupe redessinée (sortie du message : ci-dessous)
          else openProfile();
        } else if (fall?.edges && !fall.profile && !/en cours/.test(fall.text || "")) {
          // calcul sans résultat : raison dans le texte de la chute (étiquette #chute) et dans la croix de l'attente
          stopWaiting((fall.text || "").split("\n").slice(1).join(" ") || "Profil impossible");
        }
      }
      if (profileDialog.open && etat.photo?.id !== openedFor) profileDialog.close();
      if (profileDialog.open && !blockedShown && waiting === null && etat.edgeProfile && fondKey() !== fondDrawn) drawProfile(true);  // fond sous un pont arrivé
      if (profileDialog.open) {
        if (fall?.profil_bloque) showBlocked(true);
        else if (blockedShown && etat.edgeProfile) leaveBlocked();
      }
      showProfileButton();
    }
    profileButton.addEventListener("click", () => {
      if (waiting !== null) {  // calcul en attente : abandonné
        stopWaiting("fin");
        return showProfileButton();
      }
      if (!etat.app || !etat.photo) return;
      if (etat.fallNow?.profil_bloque) {  // profil désactivé près d'un pont : la fenêtre s'ouvre (ou se ferme) sans calcul
        if (profileDialog.open) profileDialog.close();
        else openBlocked();
        return showProfileButton();
      }
      document.dispatchEvent(new CustomEvent("outil-visionneuse", { detail: "profil" }));
      startWaiting(etat.photo.id);
      if (etat.app.edges_ready()) {
        etat.app.request_edges();
        Bus.refresh();
      }
      updateProfile(etat.fallNow ?? null, false);
    });
    document.addEventListener("outil-visionneuse", (event) => {
      if (event.detail === "profil") return;
      stopWaiting("fin");
      if (profileDialog.open) profileDialog.close();
      showProfileButton();
    });
    profileDialog.addEventListener("close", () => {
      showBlocked(false);
      Carte.showTravers(map, null);  // travers de la photo effacé de la carte
      // les bords recalés restent, côté Python, pour cette coupe ; curseurs retirés avec la fenêtre
      showBordHandles();
      showProfileButton();
    });
    // Réglette de la fenêtre : distance changée (au lâcher : « change », pas « input ») fenêtre ouverte, calcul refait pour cette
    // photo (fermée : au prochain appui du bouton). Le calcul s'exécute sur le fil principal (Pyodide de la page) et le bloque
    // (de 0,5 à 1,5 s) : l'attente, au centre de la fenêtre du profil, est donc affichée tout de suite (sans le délai de 300 ms) et peinte avant de commencer.
    // Chaque lâcher compte : le dernier remplace le calcul en cours (jeton de génération ; côté Python, la distance demandée
    // la plus récente décide du résultat montré, et une lecture de terrain d'une distance périmée est jetée en arrivant)
    let recalc = 0;
    const recomputeProfile = async () => {
      if (!profileDialog.open || !etat.app || !etat.photo) return;
      if (!etat.app.edges_ready()) {  // revenu au calcul déjà fait (réglette ou coupes remises) : le calcul en attente est abandonné
        recalc++;
        if (waiting !== null) Bus.refresh();
        return;
      }
      const token = ++recalc, id = etat.photo.id;
      startWaiting(id, 0, profileDialog);  // dans la fenêtre : celle-ci recouvre le centre de la visionneuse, l'attente n'y serait pas vue
      showProfileButton();
      // deux images : l'attente est peinte avant que le calcul bloque le fil principal
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (token !== recalc || !etat.app || etat.photo?.id !== id || !profileDialog.open) return;  // un lâcher plus récent a repris la main
      try {
        etat.app.request_edges();
        Bus.refresh();
      } catch (error) {
        console.error("Recalcul du profil :", error);
        stopWaiting("Recalcul impossible");
        showProfileButton();
        return;
      }
      showProfileButton();
    };
    $("#bords-largeur").addEventListener("change", recomputeProfile);
    // Profil sur les ponts : Python décide (set_edge_bridges). Deux cases pour le même choix retenu : celle des options avancées et celle du message
    // de la fenêtre ouverte près d'un pont. Cochée, le calcul part aussitôt (même attente, même règle « dernier choix gagnant » que la réglette) ;
    // décochée près d'un pont, le profil disparaît et la fenêtre revient au message (updateProfile)
    const bridgeBoxes = [bridgeBox, $("#profil-pont-fenetre")];
    bridgeBoxes[1].checked = bridgeBox.checked;
    for (const box of bridgeBoxes) {
      box.addEventListener("change", async () => {
        for (const other of bridgeBoxes) other.checked = box.checked;
        store.set("profil-opt-pont", box.checked ? "1" : "0");
        if (etat.app) etat.app.set_edge_bridges(box.checked);
        Bus.refresh();
        if (!profileDialog.open) return;
        if (box.checked) await recomputeProfile();
        if (etat.edgeProfile && !blockedShown) drawProfile(true);  // avertissement posé ou retiré
      });
    }
    // Coupes voisines (Options avancées) : le choix part à Python (set_edge_along), qui refait bords, plateforme, dévers, chute et
    // talus avec les seules coupes retenues ; même attente, même règle « dernier choix gagnant » que la réglette. Les bords recalés à la
    // main restent (ils sont gardés par le repère du profil, pas par les coupes) ; seules les valeurs qui en dépendent sont refaites
    for (const box of cutBoxes) {
      box.addEventListener("change", () => {
        store.set(`profil-opt-coupe-${box.dataset.coupe}`, box.checked ? "1" : "0");
        if (etat.app) etat.app.set_edge_along(JSON.stringify(keptCuts()));
        recomputeProfile();
      });
    }
    // « Analyse fine » : nuage LiDAR HD lu pour le travers de la photo (src/nuage.js), gardé pour ce profil ; grisé pendant
    // la lecture et une fois faite
    // rangée sous le repère du travers : le calcul renvoie un nouvel objet profil à chaque rafraîchissement
    const nuage = new Map(), nuageKey = (profile) => JSON.stringify(profile?.repere);
    let nuageToken = 0, pngToken = 0, pdfToken = 0;
    // « Végétation » grisée tant que l'analyse fine n'a rien fourni pour ce profil (son choix reste retenu)
    const nuageReady = () => {
      const done = nuage.has(nuageKey(etat.edgeProfile?.profile));
      $("#profil-nuage").disabled = !etat.edgeProfile?.profile?.repere || done;
      $("#profil-vegetation").disabled = !done;
    };
    $("#profil-nuage").addEventListener("click", async () => {
      const profile = etat.edgeProfile?.profile, state = $("#profil-nuage-etat");
      if (!profile) return;
      const key = nuageKey(profile), token = ++nuageToken;
      $("#profil-nuage").disabled = true;
      const bar = $("#profil-nuage-barre");  // sans valeur, animée, tant que le nombre de blocs n'est pas connu
      bar.removeAttribute("value");
      bar.hidden = false;
      try {
        const found = await Nuage.analyse(profile, (text, part) => {
          if (token !== nuageToken || nuageKey(etat.edgeProfile?.profile) !== key) return;
          state.textContent = text;
          if (part !== undefined) bar.value = part;
        });
        nuage.set(key, found);
        if (nuageKey(etat.edgeProfile?.profile) === key) {
          state.textContent = `Nuage LiDAR HD : ${found.points} points du sol, ${found.requetes} requêtes, ${found.secondes} s.`;
          drawProfile();
        }
      } catch (error) {
        if (token === nuageToken && nuageKey(etat.edgeProfile?.profile) === key) {
          state.textContent = echec("Analyse fine impossible", error, "Analyse fine du nuage LiDAR :");
        }
      } finally {
        if (token === nuageToken) bar.hidden = true;
        nuageReady();
      }
    });
    $("#profil-png").addEventListener("click", async () => {
      const button = $("#profil-png"), dialog = $("#fenetre-profil"), title = dialog.querySelector("h2").textContent;
      const token = ++pngToken, key = nuageKey(etat.edgeProfile?.profile);
      button.disabled = true;
      try {
        const name = await photoFileName("Profil", "png", { road: etat.edgeProfile?.road });
        const save = await saveAs(name, "image/png");  // au clic
        if (!save) return;
        const svg = dialog.querySelector("svg");
        if (!svg || token !== pngToken || nuageKey(etat.edgeProfile?.profile) !== key) {
          Bus.status("Profil modifié pendant l'export.", "echec");
          return;
        }
        await save(await Profil.png(svg, title, dialog.querySelector(".legende"),
          dialog.querySelector("svg.profil-long")));
        Bus.status("Profil enregistré en PNG.");
      } catch (error) {
        Bus.status(echec("Profil PNG impossible", error, "Export PNG du profil :"), "echec");
      } finally {
        if (token === pngToken) button.disabled = false;
      }
    });
    $("#profil-pdf-long").checked = store.get("profil-pdf-long") === "1";
    $("#profil-pdf-long").addEventListener("change", (event) => store.set("profil-pdf-long", event.target.checked ? "1" : "0"));
    $("#profil-pdf").addEventListener("click", async () => {
      const button = $("#profil-pdf"), dialog = $("#fenetre-profil"), meta = etat.psv?.getPictureMetadata?.(), feature = etat.photo;
      const token = ++pdfToken, key = nuageKey(etat.edgeProfile?.profile);
      button.disabled = true;  // une seule génération à la fois
      try {
        const name = await photoFileName("Profil", "pdf", { road: etat.edgeProfile?.road });
        const save = await saveAs(name, "application/pdf");  // au clic, avant les chargements (boîte « Enregistrer sous »)
        if (!save) return;
        Bus.status("Profil en PDF : préparation");
        // Lieu de la photo comme l'encart de la visionneuse (route, PR, commune ; d'ordinaire déjà lu : sans requête)
        const coords = feature?.geometry?.coordinates;
        const { text, parts } = coords
          ? await Lieu.describe(...coords.slice(0, 2), feature).catch(() => ({ text: "", parts: {} }))
          : { text: "", parts: {} };
        const svg = dialog.querySelector("svg");
        if (!svg || token !== pdfToken || nuageKey(etat.edgeProfile?.profile) !== key) {
          Bus.status("Profil modifié pendant l'export.", "echec");
          return;
        }
        const long = $("#profil-pdf-long").checked ? dialog.querySelector("svg.profil-long") : null;
        const blob = await Profil.pdf(svg, dialog.querySelector(".legende"), long, {
          photo: meta?.id || "", place: text ? placeMarkup(text, parts) : escapeHtml(etat.edgeProfile?.road || ""),
          edited: `Édité le ${new Date().toLocaleDateString("fr-FR")}`,
          link: meta?.id ? Pdf.photoLink(Carte.apiUrl(), meta.id) : "",
        });
        await save(blob);
        Bus.status(`Profil enregistré en PDF${save.fileName ? ` : ${save.fileName}` : ""}.`);
      } catch (error) {
        Bus.status(echec("Profil en PDF impossible", error, "Profil en PDF :"), "echec");
      } finally {
        if (token === pdfToken) button.disabled = false;
      }
    });
    // Filtrage anisotrope 16x des textures du panorama (4x dans le plugin), contre le crénelage et
    // le scintillement des détails fins vus de loin. Photo Sphere Viewer crée ses textures sans
    // mipmaps, sans lesquels l'anisotropie n'a guère d'effet : on les active (trilinéaire).
    // Chaque texture n'est traitée qu'une fois ; décoché, le filtre d'origine revient.
    const THREE_LINEAR_FILTER = 1006, THREE_LINEAR_MIPMAP_LINEAR = 1008;
    function anisotropic(on) {
      const r = etat.psv?.renderer;
      if (!r?.scene?.traverse) return;
      const max = r.renderer?.capabilities?.getMaxAnisotropy?.() || 1;
      let changed = false;
      r.scene.traverse((o) => {
        for (const m of [].concat(o.material || [])) {
          const texs = [m.map];  // matériau simple, ou textures passées au shader de l'adaptateur
          for (const u of Object.values(m.uniforms || {})) if (u?.value?.isTexture) texs.push(u.value);
          for (const t of texs) {
            if (!t?.isTexture || !t.image || !!t.webAniso === on) continue;
            t.webAniso = on;
            t.anisotropy = on ? Math.min(16, max) : 1;  // limité par la carte graphique
            t.generateMipmaps = on;
            t.minFilter = on ? THREE_LINEAR_MIPMAP_LINEAR : THREE_LINEAR_FILTER;
            t.needsUpdate = true;
            changed = true;
          }
        }
      });
      if (changed) etat.psv.needsUpdate?.();
    }
    // Bornes des PR sur la mini-carte (fond « orthophoto avec noms »), affichées par défaut
    $("#bornes").checked = store.get("bornes") !== "0";
    Carte.setMilestones(map, $("#bornes").checked);
    $("#bornes").addEventListener("change", (event) => {
      store.set("bornes", event.target.checked ? "1" : "0");
      Carte.setMilestones(map, event.target.checked);
    });
    // Cadastre (#36) sur la mini-carte, décoché par défaut
    $("#cadastre").checked = store.get("cadastre") === "1";
    Carte.setCadastre(map, $("#cadastre").checked);
    // Parcelle visée dans la visionneuse (étiquette et croix), cochée par défaut ; grisée sans le cadastre
    $("#cadastre-visionneuse").checked = store.get("cadastre-visionneuse") !== "0";
    $("#cadastre-visionneuse").disabled = !$("#cadastre").checked;
    $("#cadastre").addEventListener("change", (event) => {
      store.set("cadastre", event.target.checked ? "1" : "0");
      Carte.setCadastre(map, event.target.checked);
      $("#cadastre-visionneuse").disabled = !event.target.checked;
      host.applyMeasureUi();  // croix du centre de la vue
    });
    $("#cadastre-visionneuse").addEventListener("change", (event) => {
      store.set("cadastre-visionneuse", event.target.checked ? "1" : "0");
      host.applyMeasureUi();
      host.showParcelMark();
    });
    let anisoPsv = null;
    const onAnisoUpdate = () => anisotropic(true);
    function syncAnisotropic(on = $("#anisotrope").checked) {
      if (anisoPsv && (anisoPsv !== etat.psv || !on)) {
        anisoPsv.removeEventListener?.("render", onAnisoUpdate);
        anisoPsv.removeEventListener?.("picture-loaded", onAnisoUpdate);
        anisoPsv = null;
      }
      if (!etat.psv) return;
      anisotropic(on);
      if (on && anisoPsv !== etat.psv) {
        etat.psv.addEventListener("render", onAnisoUpdate);
        etat.psv.addEventListener("picture-loaded", onAnisoUpdate);
        anisoPsv = etat.psv;
      }
    }
    $("#anisotrope").checked = store.get("anisotrope") === "1";
    $("#anisotrope").addEventListener("change", (event) => {
      store.set("anisotrope", event.target.checked ? "1" : "0");
      syncAnisotropic(event.target.checked);
    });
    return { updateProfile, syncAnisotropic };
  },
};

export { Reglages };
