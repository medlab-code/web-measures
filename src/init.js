// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Initialisation synchrone avant les scripts différés (sans script inline pour la CSP) :
// espace CommonJS attendu par @panoramax/web-viewer, débit réputé rapide et thème posé avant l'affichage.

window.exports = {};
// Débit : sans navigator.connection (Firefox, Safari), la visionneuse mesure le débit en téléchargeant une photo de 1,2 Mo
// à chaque session, en plein chargement de la page ; réputé rapide d'avance (comme Chrome sur une bonne connexion), elle
// charge directement la HD.
try {
  sessionStorage.setItem("pnx-internet-fast", "true");
} catch { /* sans stockage : la visionneuse fait son essai */ }
try {
  const theme = localStorage.getItem("web-measures/theme");
  if (theme) document.documentElement.dataset.theme = theme;
  else if (matchMedia("(prefers-color-scheme: dark)").matches) document.documentElement.dataset.theme = "dark";
} catch { /* sans stockage */ }
