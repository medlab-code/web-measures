// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Initialisation synchrone avant les scripts différés (sans script inline pour la CSP) :
// espace CommonJS attendu par @panoramax/web-viewer et thème posé avant l'affichage.

window.exports = {};
try {
  const theme = localStorage.getItem("web-measures/theme");
  if (theme) document.documentElement.dataset.theme = theme;
  else if (matchMedia("(prefers-color-scheme: dark)").matches) document.documentElement.dataset.theme = "dark";
} catch { /* sans stockage */ }
