// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Fiche de la photo affichée, aller à une photo par son identifiant, favoris gardés dans le navigateur (noms,
// liste, export et import).
// Sorti de la page (app.js) : Favoris.init s'exécute à la même place qu'avant.

import { Attente } from "./attente.js";
import { Carte } from "./carte.js";
import { Lieu } from "./lieu.js";
import { echec } from "./erreurs.js";

const Favoris = {
  /** Branche la fiche photo, l'accès par identifiant et les favoris sur la page ; host : etat (état partagé),
   * fonctions de la page, et noms déclarés plus bas (lus à chaque appel). Rend ce dont la page se sert ailleurs. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const {
      etat, photoProducer, openPhoto, map, store, notice, download, exportName, passesFilter, currentFilter,
    } = host;

    function showPhotoInfo(feature, message) {
      const section = $("#fiche");
      resetCopy($("#photo-copier"));
      $("#photo-copier").disabled = !feature;
      if (!feature) {
        $("#photo-titre").textContent = "Aucune photo";
        $("#photo-infos").textContent = message || "";
        section.replaceChildren(Object.assign(document.createElement("p"), { className: "aide", textContent: "—" }));
        return;
      }
      // Photo changée (quel qu'en soit le moyen) : la saisie de « Aller à une photo » et son message sont effacés
      $("#id-photo").value = "";
      $("#aller-photo button[type=submit]").disabled = true;
      $("#aller-photo .aide").hidden = true;
      const p = feature.properties || {};
      // En-tête : date de prise de vue, producteur et caméra
      const when = p.datetime ? new Date(p.datetime) : null;
      $("#photo-titre").textContent = when && !isNaN(when)
        ? when.toLocaleString("fr-FR", { dateStyle: "long", timeStyle: "short" }) : "Date inconnue";
      $("#photo-infos").textContent = [photoProducer(feature), (p["pers:interior_orientation"] || {}).camera_model]
        .filter(Boolean).join(" · ");
      $("#photo-copier").onclick = () => copyText(feature.id, $("#photo-copier"));
      const accuracy = p["quality:horizontal_accuracy"];
      const rows = [
        ["Précision GPS annoncée", accuracy != null ? `${String(accuracy).replace(".", ",")} m` : "—"],
        ["Identifiant", feature.id],
      ];
      const dl = document.createElement("dl");
      for (const [label, value] of rows) {
        const dd = Object.assign(document.createElement("dd"), { textContent: value || "—" });
        if (label === "Précision GPS annoncée") {
          // À la suite : précision calculée (vérification RTK sur le sol LiDAR HD ou RGE ALTI), mise à
          // jour par refresh quand la vérification arrive
          const computed = Object.assign(document.createElement("span"), { className: "precision-calculee" });
          dd.append(" · calculée ", computed);
        }
        if (label === "Identifiant") dd.className = "identifiant";
        dl.append(Object.assign(document.createElement("dt"), { textContent: label }), dd);
      }
      section.replaceChildren(dl);
    }

    // Aller à une photo par son identifiant (ou un lien Panoramax qui le contient)
    $("#id-photo").addEventListener("input", () => {
      $("#aller-photo button[type=submit]").disabled = !$("#id-photo").value.trim();  // champ vide : sans effet
      $("#aller-photo .aide").hidden = true;  // message périmé dès qu'on retape
    });
    $("#aller-photo").addEventListener("submit", async (event) => {
      event.preventDefault();
      const help = $("#aller-photo .aide");
      const match = $("#id-photo").value.match(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i);
      help.hidden = false;
      if (!match) {
        help.textContent = "Identifiant non reconnu : collez l'identifiant de la photo (8-4-4-4-12 caractères).";
        return;
      }
      help.textContent = "Recherche de la photo";
      try {
        const feature = await Carte.photoById(match[0].toLowerCase());
        if (!feature) {
          help.textContent = "Photo introuvable sur l'instance choisie (Filtre › Instance).";
          return;
        }
        help.hidden = true;
        $("#id-photo").value = "";
        openPhoto(feature);
        map.flyTo({ center: feature.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), speed: 1.6 });
      } catch (error) {
        help.textContent = echec("Recherche impossible", error, "Recherche d'une photo par identifiant :");
      }
    });
    // Photo aléatoire : tirée parmi celles qui passent le filtre (instance, producteur, date, type, précision GPS, séquence)
    $("#photo-aleatoire").addEventListener("click", async () => {
      const button = $("#photo-aleatoire");
      const help = $("#aller-photo .aide");
      button.disabled = true;  // grisé pendant le tirage
      help.hidden = true;
      const attente = Attente.start($("#vue"), { icone: Attente.icones.de, message: "" });  // au centre de la visionneuse
      try {
        const { since, kind, max_gps, producer } = currentFilter();
        const feature = await Carte.randomPhoto(passesFilter, {
          since, kind, maxGps: max_gps, producer: producer ? producer[0] : null,
        });
        if (!feature) {
          help.hidden = false;
          help.textContent = "Aucune photo ne correspond aux filtres (réessayez, ou élargissez le filtre).";
          attente.echec("Aucune photo ne correspond");
          return;
        }
        openPhoto(feature);
        map.flyTo({ center: feature.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), speed: 1.6 });
        attente.ok();
      } catch (error) {
        help.hidden = false;
        help.textContent = echec("Tirage impossible", error, "Photo aléatoire :");
        attente.echec("Tirage impossible");
      } finally {
        button.disabled = false;
      }
    });
    // Les touches de la boîte ne vont ni à la carte ni aux recalages au clavier
    $("#id-photo").addEventListener("keydown", (event) => event.stopPropagation());

    // Favoris : photos gardées dans le navigateur, nommées « hameau – commune – voie – PR – pont »
    function favorites() {
      try { return JSON.parse(store.get("favoris", "[]")) || []; } catch { return []; }
    }

    /** Nom d'un favori, commune et voie en gras (gardées à l'ajout ; favori plus ancien : la voie
     * reconnue à sa forme, la commune juste avant elle dans le nom « lieu-dit – commune – voie – PR – pont »). */
    const VOIE = /^(?:[ADNM]|RD|RN|VC)\s?\d|^(?:rue|route|chemin|avenue|boulevard|place|impasse|allée|quai|voie|véloroute)\b/i;
    function favoriteName(f) {
      const parts = f.name.split(" – ");
      const strong = new Set([f.commune, f.voie].filter(Boolean));
      if (!strong.size) {
        const k = parts.findIndex((p) => VOIE.test(p));
        if (k >= 0) [parts[k], parts[k - 1]].filter(Boolean).forEach((p) => strong.add(p));
      }
      return parts.flatMap((p, k) => [...(k ? [" – "] : []),
        strong.has(p) ? Object.assign(document.createElement("strong"), { textContent: p }) : p]);
    }

    /** Déplace le favori `id` à l'index d'insertion `index` (0 à n, compté dans la liste avant le retrait). */
    function moveFavorite(id, index) {
      const list = favorites();
      const from = list.findIndex((f) => f.id === id);
      if (from < 0 || index === from || index === from + 1) return;
      const [item] = list.splice(from, 1);
      list.splice(index > from ? index - 1 : index, 0, item);
      store.set("favoris", JSON.stringify(list));
      showFavorites();
    }

    let dragged = null;  // id du favori en cours de déplacement
    let repere = null;   // trait d'insertion : enfant de la section #favoris (hors de l'<ol>, que showFavorites vide)

    /** Index d'insertion (0 à n) sous le pointeur : avant la première ligne dont le milieu est au-dessous de `clientY`. */
    function insertionIndex(clientY) {
      const lis = [...$("#favoris ol").children];
      const k = lis.findIndex((li) => {
        const r = li.getBoundingClientRect();
        return clientY < r.top + r.height / 2;
      });
      return k < 0 ? lis.length : k;
    }

    /** Masque le trait d'insertion. */
    function hideMarker() { repere?.remove(); repere = null; }

    /** Dessine le trait d'insertion à l'index `index` : au milieu de l'intervalle entre deux lignes (« après i » et
     *  « avant i+1 » donnent la même position), à une demi-marge au-dessus de la première ou au-dessous de la dernière. */
    function showMarker(index) {
      const section = $("#favoris");
      const ol = $("#favoris ol");
      const lis = [...ol.children];
      if (!lis.length) return hideMarker();
      const gap = parseFloat(getComputedStyle(lis[0]).marginTop) || 6;
      const top = index > 0 ? lis[index - 1].getBoundingClientRect().bottom : lis[0].getBoundingClientRect().top - gap;
      const bottom = index < lis.length ? lis[index].getBoundingClientRect().top : lis[lis.length - 1].getBoundingClientRect().bottom + gap;
      const sectionRect = section.getBoundingClientRect();
      const olRect = ol.getBoundingClientRect();
      if (!repere) {
        repere = Object.assign(document.createElement("div"), { className: "repere-insertion" });
        repere.setAttribute("aria-hidden", "true");
        section.append(repere);
      }
      repere.style.top = `${(top + bottom) / 2 - sectionRect.top + section.scrollTop}px`;
      repere.style.left = `${olRect.left - sectionRect.left + section.scrollLeft}px`;
      repere.style.width = `${olRect.width}px`;
    }

    /** Écouteurs de glisser-déposer de la liste entière (posés une fois) : le dépôt est déduit de la position du
     *  pointeur, donc valable aussi dans l'intervalle entre deux lignes. */
    function initDragList() {
      const ol = $("#favoris ol");
      if (ol.dataset.glisser) return;
      ol.dataset.glisser = "1";
      ol.addEventListener("dragover", (event) => {
        if (!dragged) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        const index = insertionIndex(event.clientY);
        const from = favorites().findIndex((f) => f.id === dragged);
        // Juste avant ou juste après la ligne glissée : rien ne changerait, pas de trait
        if (index === from || index === from + 1) hideMarker();
        else showMarker(index);
      });
      ol.addEventListener("dragleave", (event) => {
        if (!ol.contains(event.relatedTarget)) hideMarker();  // passer sur un enfant déclenche aussi dragleave
      });
      ol.addEventListener("drop", (event) => {
        if (!dragged) return;
        event.preventDefault();
        const id = dragged;
        dragged = null;
        hideMarker();
        moveFavorite(id, insertionIndex(event.clientY));
      });
    }

    /** Vue tournée vers le cap (degrés) une fois la photo chargée dans la visionneuse (événement « picture-loaded »). */
    let cancelLook = null;
    function lookWhenLoaded(feature, heading) {
      cancelLook?.();
      const azimuth = Number(feature.properties?.["view:azimuth"]) || 0;  // cap du centre de la photo
      const yaw = (((heading - azimuth) % 360 + 540) % 360 - 180) * Math.PI / 180;
      const look = () => { if (!etat.photo || etat.photo.id === feature.id) etat.psv.rotate({ yaw, pitch: 0 }); };
      const wait = () => {
        if (etat.psv.getPictureMetadata?.()?.id === feature.id) return look();  // déjà affichée : tourner tout de suite
        const onLoaded = (event) => {
          if (event.detail?.picId !== feature.id) return;
          etat.psv.removeEventListener("picture-loaded", onLoaded);
          cancelLook = null;
          look();
        };
        etat.psv.addEventListener("picture-loaded", onLoaded);
        cancelLook = () => { etat.psv?.removeEventListener("picture-loaded", onLoaded); cancelLook = null; };
      };
      if (etat.psv) return wait();
      const t0 = Date.now();
      const timer = setInterval(() => {
        if (Date.now() - t0 > 30000 || (etat.photo && etat.photo.id !== feature.id)) {
          clearInterval(timer);
          cancelLook = null;
          return;
        }
        if (etat.psv) {
          clearInterval(timer);
          cancelLook = null;
          wait();
        }
      }, 200);  // visionneuse pas encore prête
      cancelLook = () => { clearInterval(timer); cancelLook = null; };
    }

    function showFavorites() {
      initDragList();
      $("#favoris ol").replaceChildren(...favorites().map((f) => {
        // photo affichée : entourée
        const li = Object.assign(document.createElement("li"), { className: etat.photo?.id === f.id ? "actuelle" : "" });
        const go = Object.assign(document.createElement("button"), {
          type: "button", className: "aller-favori",
          title: (etat.photo?.id === f.id ? "Photo affichée" : `Aller à la photo ${f.id}`)
            + (Number.isFinite(f.cap) ? ` · Cap : ${Math.round(f.cap)}°` : ""),
        });
        if (f.titre) {  // titre choisi dessus, lieu automatique dessous
          go.append(Object.assign(document.createElement("span"), { className: "titre-favori", textContent: f.titre }),
            Object.assign(document.createElement("small"), { className: "lieu-favori" }));
          go.lastChild.append(...favoriteName(f));
        } else go.append(...favoriteName(f));
        go.addEventListener("click", async () => {
          try {
            const feature = await Carte.photoById(f.id);
            if (!feature) return notice("Photo du favori introuvable sur l'instance choisie (Filtre › Instance).");
            openPhoto(feature);
            if (Number.isFinite(f.cap)) lookWhenLoaded(feature, f.cap);
            map.flyTo({ center: feature.geometry.coordinates, zoom: Math.max(map.getZoom(), 17), speed: 1.6 });
          } catch (error) {
            notice(echec("Favori : recherche impossible", error, "Favori :"));
          }
        });
        const remove = Object.assign(document.createElement("button"), {
          type: "button", className: "effacer-resultat", textContent: "×", title: "Retirer ce favori",
        });
        remove.setAttribute("aria-label", `Retirer le favori : ${f.name}`);
        remove.addEventListener("click", () => removeFavorite(f.id));
        const rename = Object.assign(document.createElement("button"), {
          type: "button", className: "effacer-resultat renommer-favori", textContent: "✎", title: "Renommer ce favori",
        });
        rename.setAttribute("aria-label", `Renommer le favori : ${f.name}`);
        rename.addEventListener("click", () => {
          // Le nom est remplacé par un champ : Entrée ou perte du focus enregistre, Échap annule
          const input = Object.assign(document.createElement("input"), {
            type: "text", maxLength: 200, value: f.titre || "", placeholder: f.name, title: "Titre du favori (vide : lieu automatique)",
          });
          input.setAttribute("aria-label", "Titre du favori");
          input.className = "titre-saisie";
          let done = false;  // une seule fin : le réaffichage de la liste provoque un blur
          const finish = (save) => {
            if (done) return;
            done = true;
            if (save) renameFavorite(f.id, input.value);
            else showFavorites();
          };
          input.addEventListener("keydown", (event) => {
            event.stopPropagation();  // pas de raccourcis de la page pendant la saisie
            if (event.key === "Enter") { event.preventDefault(); finish(true); }
            else if (event.key === "Escape") { event.preventDefault(); finish(false); }
          });
          input.addEventListener("blur", () => finish(true));
          go.replaceWith(input);
          input.focus();
          input.select();
        });
        // Glisser-déposer d'une ligne pour changer l'ordre ; pas de glisser pendant la saisie d'un titre
        li.draggable = true;
        li.title = "Glisser la ligne pour changer l'ordre";
        li.addEventListener("dragstart", (event) => {
          if (li.querySelector("input")) return event.preventDefault();
          dragged = f.id;
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", f.id);
          li.classList.add("deplace");
        });
        li.addEventListener("dragend", () => {
          dragged = null;
          hideMarker();
          $("#favoris ol").querySelectorAll("li").forEach((x) => x.classList.remove("deplace"));
        });
        rename.addEventListener("click", () => { li.draggable = false; });
        li.append(go, rename, remove);
        return li;
      }));
      $("#favoris-exporter").disabled = !favorites().length;
      $("#compte-favoris").textContent = favorites().length || "";
      const n = favorites().length;
      $("#favoris-infos").textContent = n ? `${n} photo${n > 1 ? "s" : ""} · gardée${n > 1 ? "s" : ""} dans ce navigateur` : "Aucune photo";
      // Bouton « Ajouter » du panneau : sans effet si la photo affichée est déjà en favori (l'étoile de la visionneuse a été retirée)
      const on = Boolean(etat.photo) && favorites().some((f) => f.id === etat.photo.id);
      $("#ajouter-favori").disabled = !etat.photo || on;  // déjà en favori : sans effet
      $("#ajouter-favori").classList.toggle("en-favori", on);  // étoile pleine
      // Étoile du titre de l'onglet Favoris : même règle que le bouton de l'onglet Photo
      const ajouter = $("#favoris-ajouter");
      ajouter.disabled = !etat.photo || on;
      ajouter.classList.toggle("en-favori", on);
      ajouter.title = !etat.photo ? "Aucune photo affichée" : on ? "Photo déjà en favori" : "Ajouter la photo affichée aux favoris";
      $("#ajouter-favori").title = on ? "Photo déjà en favori (la croix de sa ligne, dans la liste, la retire)" : "Ajouter cette photo aux favoris";
    }

    /** Titre d'un favori (200 caractères au plus) ; vide : retiré, retour au nom automatique. `name` n'est jamais modifié. */
    function renameFavorite(id, titre) {
      const clean = titre.trim().slice(0, 200);
      store.set("favoris", JSON.stringify(favorites().map((f) => {
        if (f.id !== id) return f;
        const { titre: _ancien, ...rest } = f;
        return clean ? { ...rest, titre: clean } : rest;
      })));
      showFavorites();
    }

    function removeFavorite(id) {
      store.set("favoris", JSON.stringify(favorites().filter((x) => x.id !== id)));
      showFavorites();
    }

    $("#ajouter-favori").addEventListener("click", () => addFavorite());
    $("#favoris-ajouter").addEventListener("click", () => addFavorite());
    // Export et import des favoris (autre poste, autre navigateur) : fichier JSON [{ id, name, titre, cap }]
    $("#favoris-exporter").addEventListener("click", async () => download(JSON.stringify(favorites(), null, 1),
      await exportName("favoris", "json"), "application/json"));

    $("#favoris-importer").addEventListener("click", () => $("#favoris-fichier").click());
    /** Favoris lus d'un fichier (JSON [{ id, name, titre, cap }]), ajoutés à ceux gardés. */
    function importFavorites(read) {
      if (!Array.isArray(read)) return notice("Fichier de favoris illisible.");
      const known = new Set(favorites().map((f) => f.id));
      const added = read  // fichier venu d'ailleurs : seulement des identifiants de photo et des noms courts
        .filter((f) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(f?.id) && !known.has(f.id) && known.add(f.id))
        .map((f) => ({ id: f.id.toLowerCase(), name: String(f.name || f.id).slice(0, 200),
          commune: String(f.commune || "").slice(0, 100), voie: String(f.voie || "").slice(0, 100),
          ...(typeof f.titre === "string" && f.titre.trim() ? { titre: f.titre.trim().slice(0, 200) } : {}),
          ...(typeof f.cap === "number" && Number.isFinite(f.cap) ? { cap: ((f.cap % 360) + 360) % 360 } : {}) }));
      store.set("favoris", JSON.stringify([...favorites(), ...added]));
      showFavorites();
      notice(added.length ? `${added.length} favori${added.length > 1 ? "s" : ""} importé${added.length > 1 ? "s" : ""}.`
        : "Favoris importés : rien de nouveau.");
    }

    async function addFavorite() {
      const feature = etat.photo;
      if (!feature || favorites().some((f) => f.id === feature.id)) return;
      const [lon, lat] = feature.geometry.coordinates;
      const { parts } = await Lieu.describe(lon, lat, feature);
      // Pont : son nom affiché en haut à gauche de la visionneuse, sans la route déjà nommée
      const bridge = $("#chute").hidden ? "" : ($("#chute .pont")?.textContent || "").replace(/\s*\([^)]*\)$/, "");
      const name = [parts?.lieudit, parts?.commune, parts?.voie, parts?.pr, bridge].filter(Boolean).join(" – ")
        || `Photo du ${(feature.properties?.datetime || "").slice(0, 10)}`;
      const heading = host.viewHeading();  // cap où pointe la visionneuse (null sans azimut de photo)
      store.set("favoris", JSON.stringify([...favorites().filter((f) => f.id !== feature.id),
        { id: feature.id, name, commune: parts?.commune || "", voie: parts?.voie || "",
          ...(heading == null ? {} : { cap: Math.round(heading * 10) / 10 }) }]));  // commune et voie : en gras
      showFavorites();
    }
    showFavorites();

    const copyState = new WeakMap();

    /** Annule le retour d'état en cours et rétablit immédiatement l'icône d'origine du bouton. */
    function resetCopy(button) {
      const state = copyState.get(button);
      if (!state) return;
      clearTimeout(state.timer);
      state.timer = null;
      state.seq++;
      button.innerHTML = state.html;
    }

    /** Copie text dans le presse-papiers ; le bouton affiche « ✔ Copié » un instant. Repli sur
     * une sélection copiée quand le navigateur refuse l'accès au presse-papiers (page hors contexte sécurisé, par exemple en http:// hors localhost). */
    async function copyText(text, button) {
      let state = copyState.get(button);
      if (!state) {
        state = { html: button.innerHTML, icon: Boolean(button.querySelector("svg")), timer: null, seq: 0 };
        copyState.set(button, state);
      }
      const seq = ++state.seq;
      let done = false;
      try {
        await navigator.clipboard.writeText(text);
        done = true;
      } catch {
        const area = Object.assign(document.createElement("textarea"), { value: text });
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.append(area);
        area.select();
        try { done = document.execCommand("copy"); } catch { done = false; }
        area.remove();
      }
      if (state.seq !== seq) return;
      clearTimeout(state.timer);
      button.textContent = done ? (state.icon ? "✔" : "✔ Copié") : (state.icon ? "✖" : "Copie refusée");  // bouton à icône : ✔ ou ✖ seul
      state.timer = setTimeout(() => resetCopy(button), 1500);
    }

    return {
      showPhotoInfo, showFavorites, favorites, importFavorites,
    };
  },
};

export { Favoris };
