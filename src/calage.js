// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Inclinaison de la photo, côté page : fiche de l'onglet Informations (angles et source de l'inclinaison retenue) et panneau
// d'information qu'un clic sur la fiche ouvre (confiance, calcul automatique par les verticales, source, profil de campagne).
// Le calage à la main sur des verticales cliquées (bouton, panneau « Écarter / Purger ») a été retiré le 10/12/2026.
// Tout est calculé par le cœur (py/web_app.py, calage_info) ; ici, seulement l'affichage. Sorti de la page (app.js) :
// Calage.init s'exécute à la même place ; la page lui rend la main à chaque rafraîchissement par l'événement « calage-maj »
// (sur document).

const Calage = {
  /** Branche la fiche d'inclinaison et son panneau d'information sur la page ; host : etat (état partagé). */
  init(host) {
    const $ = (selector) => document.querySelector(selector);
    const { etat } = host;
    const panneau = $("#calage-panneau");
    const nombre = (value, digits = 1) => value.toLocaleString("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    const signe = (value, digits = 1) => (value > 0 ? "+" : "") + nombre(value, digits);
    const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;
    let info = null, key = null;  // info : calage_info

    const isOpen = () => !panneau.hidden;
    /** Panneau sous la barre de réglage de l'image, sans sortir de la vue (sans zoom --echelle-ui, coordonnées directes dans #vue). */
    function place() {
      if (!isOpen()) return;
      const vue = $("#vue").getBoundingClientRect(), bar = $("#reglage-image").getBoundingClientRect();
      const width = panneau.getBoundingClientRect().width;
      const top = bar.bottom;  // sous la barre
      // à gauche des captures et de la version (colonne de droite du haut) tant que le panneau est à leur hauteur
      const hd = $("#haut-droite-vue").getBoundingClientRect();
      const droite = hd.width && top + 6 < hd.bottom ? hd.left - vue.left - 8 : vue.width - 8;
      const left = Math.max(8, Math.min(bar.left - vue.left + 8, droite - width));
      panneau.style.left = `${left}px`;
      panneau.style.top = `${top - vue.top + 6}px`;
      const bas = $(".bas-vue").getBoundingClientRect();  // le panneau s'arrête au-dessus de la consigne, de la localisation et du lecteur
      panneau.style.maxHeight = `${Math.max(120, (bas.height ? bas.top : vue.bottom) - top - 14)}px`;
    }

    const auto = () => info?.auto ?? { available: false, count: null, loose: false };
    const confidence = () => info?.confidence ?? null;
    // le panneau a quelque chose à dire : calcul automatique, ou une inclinaison dont on dit la confiance
    const present = () => Boolean(auto().available || confidence() || info?.retained);

    const SOURCES = { verticales: "verticales", "verticales (seuil élargi)": "verticales (seuil élargi)", lidar: "LiDAR", "terrain web": "terrain (source IGN)",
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

    /** Ligne sur l'inclinaison retenue quand elle ne vient pas des verticales de la photo : source de l'ordre de Calibration.tilt, dite
     * simplement. */
    function autoLine() {
      const got = info?.retained;
      if (!got) return "";
      const angles = `roulis ${signe(got.roll)}° ±${nombre(Math.max(got.sigma, 0.1))}°, tangage ${signe(got.pitch)}°`;
      if (got.source === "verticales" || got.source === "verticales (seuil élargi)") return "";  // dit en tête du panneau (autoText)
      const names = { lidar: "LiDAR HD sous la caméra", "terrain web": "pente et dévers du terrain (expérimental)", "roulis de campagne": `${rollLabel()}, ${info?.pitch_label ?? "tangage inconnu"}` };
      const name = got.source.startsWith("vue du dessus") ? got.source : (names[got.source] ?? got.source);
      return `Inclinaison retenue : ${name}, ${got.source === "roulis de campagne" ? `roulis ${signe(got.roll)}°` : angles}.`;
    }

    /** Calcul automatique de la photo (retenu ou non) : ses indicateurs, en tête du panneau. */
    function autoText() {
      const a = auto();
      if (!a.available || a.roll === undefined) return "";
      const riche = a.edges != null && a.sigma_roll != null;  // indicateurs de qualité : absents des anciennes entrées
      const angles = riche ? `roulis ${signe(a.roll)}° ±${nombre(Math.max(a.sigma_roll, 0.1))}°, tangage ${signe(a.pitch)}° ±${nombre(Math.max(a.sigma_pitch, 0.1))}°`
        : `roulis ${signe(a.roll)}° ±${nombre(Math.max(a.sigma, 0.1))}°, tangage ${signe(a.pitch)}°`;
      const kept = info?.retained?.source;
      const used = kept === "verticales" || kept === "verticales (seuil élargi)";
      const text = a.loose ? `Inclinaison calculée automatiquement (seuil élargi, verticales moins sûres) : ${angles}.`
        : riche ? `Inclinaison calculée automatiquement : ${plural(a.edges, "arête")} (${plural(a.segments, "segment")}), plus grand secteur sans verticale ${nombre(a.gap, 0)}°, ${angles}.`
        : `Inclinaison calculée automatiquement : ${plural(a.count, "verticale")} ${a.count > 1 ? "détectées" : "détectée"}, ${angles}.`;
      return used || !kept ? text : text + " Non retenue.";
    }

    /** Raison de fragilité du calcul automatique (cœur : autotilt.fit), ou "" : ajoutée au texte en style d'alerte. */
    function fragileText() {
      const a = auto();
      return a.available && a.fragile && a.fragile_reason ? ` — fragile : ${a.fragile_reason}` : "";
    }

    function render() {
      if (!isOpen()) return;
      const bloc = $("#calage-auto-bloc"), head = autoText(), sure = confidenceText();
      const ligne = $("#calage-confiance");
      ligne.hidden = !sure;
      ligne.className = sure?.classe ?? "";
      ligne.textContent = sure ? `Confiance de l'inclinaison : ${sure.texte}` : "";
      ligne.title = sure?.titre ?? "";
      const zone = $("#calage-auto");
      zone.textContent = head;
      if (head && fragileText()) {
        const alerte = document.createElement("span");
        alerte.className = "fragile";
        alerte.textContent = fragileText();
        zone.append(alerte);
      }
      bloc.hidden = !head;
      const profil = info?.profile;  // profil de campagne de la photo (py/web_profils.py, #70) : une ligne courte à la suite
      $("#calage-source").textContent = [autoLine(), profil ? `Profil : ${profil.label}.` : ""].filter(Boolean).join(" ");
      $("#calage-source").title = profil ? `Méthode : ${profil.method}. Provenance : ${profil.provenance}.` : "";
      $("#calage-source").hidden = !$("#calage-source").textContent;
      place();
    }

    function open(on) {
      panneau.hidden = !on;
      $("#calcul-inclinaison").classList.toggle("ouverte", on);
      render();
    }

    const SUMMARY_SOURCES = {
      verticales: "Inclinaison calculée par les verticales de l'image",
      "vue du dessus": "Inclinaison calculée par les raccords de la vue du dessus",
      "tangage lu sur les raccords": "Inclinaison calculée par les raccords de la vue du dessus",
      "vue du dessus (réglée à la main)": "Inclinaison par correction manuelle (vue du dessus)",
      "verticales (seuil élargi)": "Inclinaison estimée par verticales (seuil élargi)",
      lidar: "Inclinaison estimée par le LiDAR HD et la séquence",
      "terrain web": "Inclinaison estimée par le relief LiDAR HD (option terrain)",
      "route (LiDAR HD) + profil": "Inclinaison estimée par la route (LiDAR HD) et le profil",
      "roulis de campagne": "Inclinaison non calée (roulis par défaut du véhicule)",
    };
    function sourceSummary(source) {
      if (SUMMARY_SOURCES[source]) return SUMMARY_SOURCES[source];
      return `Inclinaison · ${nom(source)}`;
    }

    /** Fiche d'inclinaison de l'onglet Informations : angles et source de l'inclinaison retenue pour la photo (vide sans inclinaison). */
    function showSummary() {
      const got = info?.retained;
      $("#inclinaison-valeur").textContent = got ? `Inclinaison totale : roulis ${signe(got.roll)}° · tangage ${signe(got.pitch)}°` : "";
      $("#inclinaison-source").textContent = got ? sourceSummary(got.source) : "";
    }
    // Un clic sur la fiche ouvre le panneau d'information ; un second le ferme
    const fiche = $("#calcul-inclinaison");
    const toggle = () => open(!isOpen());
    fiche.addEventListener("click", toggle);
    fiche.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); } });

    // Recalcul à chaque rafraîchissement de la page, mais seulement si la photo ou son inclinaison a changé
    document.addEventListener("calage-maj", () => {
      if (!etat.app) return;
      const json = etat.app.calage_info(), text = `${etat.photo?.id}|${json}`;  // photo ou inclinaison changée (calcul automatique, source retenue)
      if (text === key) return;
      key = text;
      info = JSON.parse(json);
      showSummary();
      if (!present() && isOpen()) { open(false); return; }  // plus rien à montrer : le panneau se ferme
      render();
    });

    $("#calage-fermer").addEventListener("click", () => { open(false); fiche.focus(); });
    panneau.addEventListener("keydown", (event) => { if (event.key === "Escape") { open(false); fiche.focus(); } });
    const suivi = new ResizeObserver(place);  // la vue, et les étiquettes du haut dont dépend la place du panneau (barre, captures et version)
    for (const e of [$("#vue"), $("#reglage-image"), $("#haut-droite-vue"), $(".bas-vue")]) suivi.observe(e);
  },
};

export { Calage };
