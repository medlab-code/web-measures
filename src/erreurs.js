// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Échecs vus par l'utilisateur : jamais un texte technique (exception du navigateur ou d'une bibliothèque, « HTTP 503 »,
// trace Python…). Le détail part dans la console ; à l'écran, un texte fixe, suivi d'une cause seulement quand elle est
// claire pour l'utilisateur : message d'une ErreurClaire (levée par notre code, en français), ou panne de réseau reconnue.
//
//   throw new ErreurClaire("aucune table de géométries dans ce GeoPackage");
//   setStatus(echec("Couche non importée", error, "Import de la couche :"));   // « Couche non importée : aucune table… »

/** Erreur dont le message, en français, est destiné à l'utilisateur. */
class ErreurClaire extends Error {
  constructor(message, options) {
    super(message, options);
    this.name = "ErreurClaire";
  }
}

/** Cause à montrer à l'utilisateur, sans point final ni majuscule imposée (« » si rien de clair) ; le détail va dans la console.
 * Reconnus : ErreurClaire (son message) ; échec réseau d'un fetch (TypeError « Failed to fetch » de Chrome, « NetworkError… » de
 * Firefox, « Load failed » de Safari) ; délai dépassé (AbortError ou TimeoutError). Tout le reste : « ». */
function pourUtilisateur(error, contexte) {
  console.warn(contexte, error);
  if (error instanceof ErreurClaire) return error.message;
  if (error?.name === "AbortError" || error?.name === "TimeoutError") return "le service ne répond pas";
  if (error?.name === "TypeError" && /^(Failed to fetch|NetworkError|Load failed)/i.test(error.message || "")) return "service injoignable (réseau ?)";
  return "";
}

/** « base » suivi de « : cause » seulement si la cause est claire (voir pourUtilisateur). */
function echec(base, error, contexte = `${base} :`) {
  const cause = pourUtilisateur(error, contexte);
  return cause ? `${base} : ${cause}` : base;
}

export { ErreurClaire, pourUtilisateur, echec };
