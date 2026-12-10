// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Calage de l'inclinaison, côté page : couleur de fond du bouton de calage (vert si automatique, jaune si manuel, neutre
// sinon), panneau ouvert au survol ou pendant le mode calage (inclinaison retenue, verdict de chaque verticale, retrait
// d'une verticale, « Écarter les aberrantes », « Purger la photo ») et « Purger tout » des réglages.
// Le jugement des verticales est calculé par le cœur (py/core/calibration.py, vertical_report) ; ici, seulement l'affichage.
// Sorti de la page (app.js) : Calage.init s'exécute à la même place ; la page lui rend la main à chaque rafraîchissement par
// l'événement « calage-maj » (sur document).

import { Bus } from "./bus.js";

const Calage = {
  /** Branche le bouton de calage, son panneau et la purge sur la page ; host : etat (état partagé) et fonctions de la page. */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { etat, showOverViewer } = host;
    const bouton = $("#calage-visionneuse"), panneau = $("#calage-panneau"), corps = panneau.querySelector("tbody");
    const nombre = (value, digits = 1) => value.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    const signe = (value, digits = 1) => (value > 0 ? "+" : "") + nombre(value, digits);
    const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;
    let info = null, data = null, key = null, hover = null, selected = null;  // info : calage_manuel ; data : ses verticales à la main

    const isOpen = () => !panneau.hidden;
    // Mode calage actif (bouton équerre enfoncé) : le panneau s'ouvre de lui-même, reste ouvert même vide, et se ferme à la sortie du
    // mode ; au survol, le panneau reçoit les événements souris pour cliquer ses boutons puis se ferme au retrait du pointeur
    const calibrating = () => bouton.getAttribute("aria-pressed") === "true";
    let byMode = false, byHover = false, closeTimer = null;
    const cancelClose = () => {
      if (!closeTimer) return;
      clearTimeout(closeTimer);
      closeTimer = null;
    };
    const scheduleClose = () => {
      cancelClose();
      if (byHover && !calibrating()) closeTimer = setTimeout(() => { if (byHover && !calibrating()) open(false); }, 250);
    };
    const redraw = () => {  // verticales de la photo numérotées, surbrillance de la choisie ou de la survolée
      if (etat.app && etat.photo) host.drawViewerMarks(JSON.parse(etat.app.viewer_marks()));
    };
    const tell = () => { if (etat.app) etat.app.calage_panel(isOpen(), selected ?? -1, hover ?? -1); };

    /** Panneau sous le bouton de calage, sans sortir de la vue (sans zoom --echelle-ui, coordonnées directes dans #vue). */
    function place() {
      if (!isOpen()) return;
      const vue = $("#vue").getBoundingClientRect(), bar = $("#reglage-image").getBoundingClientRect();
      const anchor = bouton.getBoundingClientRect();
      const width = panneau.getBoundingClientRect().width;
      const top = bar.bottom;  // sous la barre
      // à gauche des captures et de la version (colonne de droite du haut) tant que le panneau est à leur hauteur
      const hd = $("#haut-droite-vue").getBoundingClientRect();
      const droite = hd.width && top + 6 < hd.bottom ? hd.left - vue.left - 8 : vue.width - 8;
      const left = Math.max(8, Math.min(anchor.left - vue.left, droite - width));
      panneau.style.left = `${left}px`;
      panneau.style.top = `${top - vue.top + 6}px`;
      const bas = $(".bas-vue").getBoundingClientRect();  // le panneau s'arrête au-dessus de la consigne, de la localisation et du lecteur
      panneau.style.maxHeight = `${Math.max(120, (bas.height ? bas.top : vue.bottom) - top - 14)}px`;
    }

    const auto = () => info?.auto ?? { available: false, off: false, count: null, loose: false };
    const confidence = () => info?.confidence ?? null;
    // la pastille existe : verticales à la main, calcul automatique, ou seulement une inclinaison dont on dit la confiance (« i »)
    const present = () => Boolean(data || auto().available || confidence());

    const SOURCES = { clics: "verticales à la main", verticales: "verticales", "verticales (seuil élargi)": "verticales (seuil élargi)", lidar: "LiDAR", "terrain web": "terrain (source IGN)",
      "vue du dessus": "route (vue du dessus)", "vue du dessus (réglée à la main)": "route (vue du dessus)",
      "route (LiDAR HD) + profil": "route (LiDAR HD) + profil", "tangage lu sur les raccords": "tangage lu sur les raccords" };
    const rollLabel = () => info?.roll_label ?? "roulis par défaut";
    const nom = (source) => (source === "roulis de campagne" ? rollLabel() : (SOURCES[source] ?? source));
    /** Confiance de l'inclinaison retenue : { classe, texte, titre } (états du cœur : confirmee, desaccord, non_verifiable, pont). */
    function confidenceText() {
      const c = confidence();
      if (!c) return null;
      const degres = (v) => `${nombre(Math.abs(v))}°`;
      const pair = c.pair ? `${nom(c.pair[0])} et ${nom(c.pair[1])}` : "";
      const gap = c.d_pitch === null ? "" : `écart de tangage ${degres(c.d_pitch)} (tolérance ${degres(c.limit_pitch)}), de roulis ${degres(c.d_roll)} (tolérance ${degres(c.limit_roll)})`;
      if (c.state === "confirmee") return { classe: c.state, texte: "confirmée", titre: `${pair} s'accordent : ${gap}` };
      if (c.state === "desaccord") {
        return { classe: c.state, texte: `désaccord : tangage ${degres(c.d_pitch)} / roulis ${degres(c.d_roll)} entre ${nom(c.pair[0])} et ${nom(c.pair[1])} (retenue : ${nom(c.retained.source)})`, titre: gap };
      }
      if (c.state === "pont") return { classe: c.state, texte: "pont : inclinaison non vérifiable", titre: "Sur un pont, le LiDAR décrit le sol sous l'ouvrage : il ne confirme pas l'inclinaison" };
      const names = [...new Set(c.available.map(nom))].filter((n) => n !== rollLabel());
      const texte = names.length === 1 ? `une seule source (${names[0]})` : names.length ? `sources de même nature (${names.join(", ")})` : `seulement le ${rollLabel()}`;
      return { classe: c.state, texte: `non vérifiable : ${texte}`, titre: "Aucune source de l'autre famille (image ou terrain) pour confirmer l'inclinaison" };
    }

    /** Bouton de calage : fond vert si calcul automatique actif, jaune si verticales à la main, neutre sinon ; résumé au survol. */
    function showButton() {
      const manual = Boolean(data);
      const autoOn = !manual && auto().available && !auto().off;
      bouton.classList.toggle("calage-auto", autoOn);
      bouton.classList.toggle("calage-manuel", manual);
      bouton.setAttribute("aria-expanded", String(isOpen()));
      if (isOpen()) {
        bouton.title = "";
        return;
      }
      if (manual) {
        bouton.title = `Calage manuel : ${plural(data.count, "verticale")} (cliquer pour en ajouter, survoler pour le détail)`;
      } else if (autoOn) {
        bouton.title = "Inclinaison calculée automatiquement par les verticales de la photo (cliquer pour caler à la main, survoler pour le détail)";
      } else {
        bouton.title = "Calage de l'inclinaison sur des objets verticaux : cliquer pour poser des verticales ; survoler pour le détail";
      }
    }

    /** Ligne sur l'inclinaison retenue quand elle ne vient pas des verticales à la main : calcul automatique (seulement leur nombre) ou
     * autre source de l'ordre de Calibration.tilt, dite simplement. */
    function autoLine() {
      const got = info?.retained, a = auto();
      if (!got) return a.off ? "Calcul automatique des verticales ignoré pour cette photo : aucune autre inclinaison disponible." : "";
      const angles = `roulis ${signe(got.roll)}° ±${nombre(Math.max(got.sigma, 0.1))}°, tangage ${signe(got.pitch)}°`;
      const nb = a.count ? plural(a.count, "verticale") + (a.count > 1 ? " détectées" : " détectée") : "verticales détectées";
      const off = a.off ? "Calcul automatique des verticales ignoré pour cette photo. " : "";
      if (got.source === "clics") return a.off ? "Calcul automatique des verticales ignoré pour cette photo." : a.available ? "Verticales à la main : elles remplacent le calcul automatique." : "";
      if (got.source === "verticales" || got.source === "verticales (seuil élargi)") return "";  // dit en tête du panneau (autoText)
      if (got.source.startsWith("clics + ")) return `Verticale à la main complétée par ${got.source.endsWith("verticales") ? `le calcul automatique (${nb})` : got.source.slice(8)}.`;
      const names = { lidar: "LiDAR HD sous la caméra", "terrain web": "pente et dévers du terrain (expérimental)", "roulis de campagne": `${rollLabel()}, ${info?.pitch_label ?? "tangage inconnu"}` };
      const name = got.source.startsWith("vue du dessus") ? got.source : (names[got.source] ?? got.source);
      return `${off}Inclinaison retenue : ${name}, ${got.source === "roulis de campagne" ? `roulis ${signe(got.roll)}°` : angles}.`;
    }

    /** Calcul automatique de la photo (retenu ou non, sauf écarté) : seulement le nombre de verticales, en tête du panneau. */
    function autoText() {
      const a = auto();
      if (!a.available || a.off || a.roll === undefined) return "";
      const riche = a.edges != null && a.sigma_roll != null;  // indicateurs de qualité : absents des anciennes entrées
      const angles = riche ? `roulis ${signe(a.roll)}° ±${nombre(Math.max(a.sigma_roll, 0.1))}°, tangage ${signe(a.pitch)}° ±${nombre(Math.max(a.sigma_pitch, 0.1))}°`
        : `roulis ${signe(a.roll)}° ±${nombre(Math.max(a.sigma, 0.1))}°, tangage ${signe(a.pitch)}°`;
      const kept = info?.retained?.source;
      const used = kept === "verticales" || kept === "verticales (seuil élargi)" || kept?.startsWith("clics + verticales");
      const text = a.loose ? `Inclinaison calculée automatiquement (seuil élargi, verticales moins sûres) : ${angles}.`
        : riche ? `Inclinaison calculée automatiquement : ${plural(a.edges, "arête")} (${plural(a.segments, "segment")}), plus grand secteur sans verticale ${nombre(a.gap, 0)}°, ${angles}.`
        : `Inclinaison calculée automatiquement : ${plural(a.count, "verticale")} ${a.count > 1 ? "détectées" : "détectée"}, ${angles}.`;
      return used || !kept ? text : text + " Non retenue.";
    }

    /** Raison de fragilité du calcul automatique (cœur : autotilt.fit), ou "" : ajoutée au texte en style d'alerte. */
    function fragileText() {
      const a = auto();
      return a.available && !a.off && a.fragile && a.fragile_reason ? ` — fragile : ${a.fragile_reason}` : "";
    }

    function render() {
      bouton.setAttribute("aria-expanded", String(isOpen()));
      if (!isOpen()) return;
      // Calcul automatique fait (et pas écarté) : son information en tête, sous le titre ; écarté, le bloc (« Rétablir ») passe en bas
      const bloc = $("#calage-auto-bloc"), head = autoText(), sure = confidenceText();
      const ligne = $("#calage-confiance");
      ligne.hidden = !sure;
      ligne.className = sure?.classe ?? "";
      ligne.textContent = sure ? `Confiance de l'inclinaison : ${sure.texte}` : "";
      ligne.title = sure?.titre ?? "";
      $("#calage-titre").textContent = head ? "Calage de l'inclinaison" : data ? `Calage manuel : ${plural(data.count, "verticale")}` : "Calage manuel : aucune verticale";
      const zone = $("#calage-auto");
      zone.textContent = head || (auto().off ? "Calcul automatique des verticales ignoré pour cette photo." : "");
      if (head && fragileText()) {
        const alerte = document.createElement("span");
        alerte.className = "fragile";
        alerte.textContent = fragileText();
        zone.append(alerte);
      }
      bloc.hidden = !auto().available;
      if (head) $("#calage-confiance").after(bloc);
      else panneau.querySelector(".boutons").before(bloc);
      const profil = info?.profile;  // profil de campagne de la photo (py/web_profils.py, #70) : une ligne courte à la suite
      $("#calage-source").textContent = [autoLine(), profil ? `Profil : ${profil.label}.` : ""].filter(Boolean).join(" ");
      $("#calage-source").title = profil ? `Méthode : ${profil.method}. Provenance : ${profil.provenance}.` : "";
      $("#calage-source").hidden = !$("#calage-source").textContent;
      const off = $("#calage-auto-off");
      off.textContent = auto().off ? "Rétablir le calcul automatique" : "Réinitialiser";
      off.disabled = !auto().available;
      off.title = auto().off ? "Reprend l'inclinaison calculée automatiquement par les verticales de cette photo"
        : "Ignore l'inclinaison calculée automatiquement pour cette photo : la source suivante prend le relais (rétablissable)";
      const rows = data?.rows ?? [];
      corps.replaceChildren(...rows.map((r, i) => {
        const tr = document.createElement("tr");
        tr.dataset.index = String(i);
        tr.classList.toggle("choisie", selected === i);
        const cells = [String(i + 1), `${signe(r.angle, 2)}°`, r.deviation === null ? "—" : `${nombre(r.deviation, 2)}°`,
          r.effect === null ? "—" : `${nombre(r.effect, 2)}°`, r.verdict ?? "non jugée"];
        cells.forEach((text, c) => {
          const td = Object.assign(document.createElement("td"), { textContent: text });
          if (c === 4 && r.verdict) td.className = r.verdict;
          tr.append(td);
        });
        const del = Object.assign(document.createElement("button"), { type: "button", textContent: "🗑",
          title: `Retirer la verticale ${i + 1}`, ariaLabel: `Retirer la verticale ${i + 1}` });
        del.dataset.retirer = String(i);
        const last = document.createElement("td");
        last.append(del);
        tr.append(last);
        return tr;
      }));
      panneau.querySelector("table").hidden = !data;
      let line = calibrating() ? "Aucune verticale à la main : cliquez le pied puis le sommet d'un objet vertical dans la photo, puis « Valider l'objet vertical »."
        : "Aucune verticale à la main sur cette photo.";
      if (data) {
        const sigma = `±${nombre(Math.max(data.sigma, 0.1))}°`;
        const lead = head ? `${plural(data.count, "verticale")} à la main : ` : "";
        line = lead + (data.partial ? `inclinaison partielle : ${nombre(data.tilt, 2)}° vers le cap ${nombre(data.toward, 0)}° (un seul sens corrigé : tracez une verticale à environ 90° de la première)`
          : `${info.retained?.source.startsWith("clics") ? "inclinaison retenue" : "inclinaison de ces verticales (non retenue)"} : roulis ${signe(data.roll)}° ${sigma}, tangage ${signe(data.pitch)}° ${sigma}`);
      }
      $("#calage-retenue").textContent = line;
      let note = "";
      if (data && data.count < 3) note = "Le jugement des verticales commence à 3 (aberrante à partir de 4).";
      else if (data && data.scale === null) note = "À 3 verticales, la plus éloignée seule peut être douteuse : 4 au moins pour en juger une aberrante.";
      else if (data) note = `Écart au consensus des autres verticales : douteuse au-delà de ${nombre(2 * data.scale)}°, aberrante au-delà de ${nombre(3 * data.scale)}°.`;
      $("#calage-note").textContent = note;
      $("#calage-ecarter").disabled = !data?.outliers.length;
      $("#calage-purger").disabled = !data;
      place();
    }

    function open(on, reason = null) {
      cancelClose();
      panneau.hidden = !on;
      byMode = on && reason === "mode";
      byHover = on && reason === "hover";
      $("#calcul-inclinaison").classList.toggle("ouverte", on);
      panneau.classList.toggle("survol", on && !calibrating());
      if (!on) { selected = hover = null; }
      showButton();
      tell();
      render();
      redraw();
    }

    const SUMMARY_SOURCES = {
      verticales: "Inclinaison calculée par les verticales de l'image",
      "vue du dessus": "Inclinaison calculée par les raccords de la vue du dessus",
      "tangage lu sur les raccords": "Inclinaison calculée par les raccords de la vue du dessus",
      "vue du dessus (réglée à la main)": "Inclinaison par correction manuelle (vue du dessus)",
      clics: "Inclinaison calée par verticales manuelles",
      "verticales (seuil élargi)": "Inclinaison estimée par verticales (seuil élargi)",
      lidar: "Inclinaison estimée par le LiDAR HD et la séquence",
      "terrain web": "Inclinaison estimée par le relief LiDAR HD (option terrain)",
      "route (LiDAR HD) + profil": "Inclinaison estimée par la route (LiDAR HD) et le profil",
      "roulis de campagne": "Inclinaison non calée (roulis par défaut du véhicule)",
    };
    const SUMMARY_PARTS = {
      verticales: "verticales",
      "tangage lu sur les raccords": "raccords",
      lidar: "LiDAR HD",
      "terrain web": "relief LiDAR HD",
      "verticales (seuil élargi)": "verticales (seuil élargi)",
      "route (LiDAR HD) + profil": "profil",
      "roulis de campagne": "roulis par défaut",
    };
    function sourceSummary(source) {
      if (SUMMARY_SOURCES[source]) return SUMMARY_SOURCES[source];
      if (source.startsWith("clics + ")) {
        const rest = source.slice(8);
        return `Inclinaison par verticale manuelle + ${SUMMARY_PARTS[rest] ?? nom(rest)}`;
      }
      return `Inclinaison · ${nom(source)}`;
    }

    /** Fiche d'inclinaison de l'onglet Informations : angles et source de l'inclinaison retenue pour la photo (vide sans inclinaison). */
    function showSummary() {
      const got = info?.retained;
      $("#inclinaison-valeur").textContent = got ? `Inclinaison totale : roulis ${signe(got.roll)}° · tangage ${signe(got.pitch)}°` : "";
      $("#inclinaison-source").textContent = got ? sourceSummary(got.source) : "";
    }
    // Un clic sur la fiche ouvre le panneau du calage (comme le survol du bouton, mais sans se fermer au retrait du pointeur) ; un second le ferme
    const fiche = $("#calcul-inclinaison");
    const toggle = () => { if (isOpen() && !calibrating()) open(false); else if (!isOpen()) open(true, "clic"); };
    fiche.addEventListener("click", toggle);
    fiche.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); } });

    // Recalcul à chaque rafraîchissement de la page, mais seulement si la photo ou le calage a changé
    document.addEventListener("calage-maj", () => {
      if (!etat.app) return;
      const json = etat.app.calage_manuel(), text = `${etat.photo?.id}|${json}`;  // photo ou calage changé (verticales, calcul automatique, source retenue)
      if (text === key) return;
      key = text;
      info = JSON.parse(json);
      showSummary();
      data = info.manual;
      selected = hover = null;
      showButton();
      // plus rien à montrer hors mode calage : le panneau se ferme (en mode calage, il reste ouvert, vide)
      if (!present() && isOpen() && !calibrating()) { open(false); return; }
      if (isOpen()) tell();
      render();
      if (isOpen()) redraw();
    });

    bouton.addEventListener("mouseenter", () => {
      cancelClose();
      if (present() && !isOpen()) open(true, "hover");
    });
    bouton.addEventListener("mouseleave", scheduleClose);
    panneau.addEventListener("mouseenter", cancelClose);
    panneau.addEventListener("mouseleave", scheduleClose);
    new MutationObserver(() => {
      if (calibrating()) open(true, "mode");
      else if (byMode) open(false);
    }).observe(bouton, { attributes: true, attributeFilter: ["aria-pressed"] });
    $("#calage-fermer").addEventListener("click", () => { open(false); bouton.focus(); });
    panneau.addEventListener("keydown", (event) => { if (event.key === "Escape") { open(false); bouton.focus(); } });
    const suivi = new ResizeObserver(place);  // la vue, et les étiquettes du haut dont dépend la place du panneau (barre, captures et version)
    for (const e of [$("#vue"), $("#reglage-image"), $("#haut-droite-vue"), $(".bas-vue")]) suivi.observe(e);

    // Une ligne : survol = surbrillance de la verticale sur la photo ; clic = choisie ; 🗑 = retirée
    const rowOf = (event) => event.target.closest?.("tbody tr");
    corps.addEventListener("mouseover", (event) => {
      const tr = rowOf(event), i = tr ? Number(tr.dataset.index) : null;
      if (i === hover) return;
      hover = i;
      tell();
      redraw();
    });
    corps.addEventListener("mouseleave", () => { hover = null; tell(); redraw(); });
    corps.addEventListener("click", (event) => {
      const remove = event.target.closest?.("button[data-retirer]");
      if (remove) { Bus.refresh(etat.app.calage_remove(Number(remove.dataset.retirer))); return; }
      const tr = rowOf(event);
      if (!tr) return;
      selected = selected === Number(tr.dataset.index) ? null : Number(tr.dataset.index);
      tell();
      render();
      redraw();
    });
    $("#calage-ecarter").addEventListener("click", () => Bus.refresh(etat.app.calage_drop_outliers()));
    $("#calage-auto-off").addEventListener("click", () => Bus.refresh(etat.app.calage_auto_off(!auto().off)));
    $("#calage-purger").addEventListener("click", () => Bus.refresh(etat.app.calage_purge_photo()));

    // Clic sur le trait d'une verticale dans la photo (panneau ouvert, hors mesure) : la ligne correspondante est choisie
    etat.calagePick = (click) => {
      if (!isOpen() || !data || etat.measuring || !etat.app || click.rightclick) return false;
      const index = etat.app.calage_pick(click.yaw, click.pitch);
      if (index < 0) return false;
      selected = index;
      tell();
      render();
      redraw();
      corps.children[index]?.scrollIntoView({ block: "nearest" });
      return true;
    };

    // « Purger tout » (réglages) : toutes les photos, après confirmation
    $("#calage-purger-tout").addEventListener("click", () => {
      const dialog = $("#purger-calage"), c = JSON.parse(etat.app.calibration_json());
      const n = Object.values(c.verticals || {}).reduce((sum, v) => sum + v.length, 0);
      dialog.querySelector("p span").textContent = plural(n, "verticale");
      dialog.returnValue = "";
      dialog.addEventListener("close", () => {
        if (dialog.returnValue === "purger") Bus.refresh(etat.app.calage_purge_all());
      }, { once: true });
      showOverViewer(dialog);
    });
  },
};

export { Calage };
