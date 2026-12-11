// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Worker module de tests/essai-decodage.html (étape 2a de docs/COEUR-RUST.md) : décode la photo HD en bande de gris
// par createImageBitmap (A) ou par le wasm (B), compare à la bande de Pillow et lance l'inclinaison du wasm dessus.
import init, { decode_band, estimate_band } from "../src/wasm/mesures_wasm.js";

const LARGEUR = 6144;
const HAUTEUR = 3072;
const ELEV_MIN = 3.0;
const ELEV_MAX = 45.0;
const REPETITIONS = 3;

// A : décodeur natif du navigateur. Bande seule dessinée sur un canevas logiciel (willReadFrequently : pas de lecture
// GPU), luminance BT.601 en virgule fixe comme le fait le Rust.
async function methodeA(octets, qualite, row0, rows) {
  const bmp = await createImageBitmap(new Blob([octets], { type: "image/jpeg" }), {
    resizeWidth: LARGEUR,
    resizeHeight: HAUTEUR,
    resizeQuality: qualite,
  });
  const canevas = new OffscreenCanvas(LARGEUR, rows);
  const ctx = canevas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(bmp, 0, -row0);
  bmp.close();
  const rgba = ctx.getImageData(0, 0, LARGEUR, rows).data;
  const bande = new Float32Array(LARGEUR * rows);
  for (let i = 0, j = 0; i < bande.length; i++, j += 4) {
    bande[i] = (rgba[j] * 19595 + rgba[j + 1] * 38470 + rgba[j + 2] * 7471 + 0x8000) >> 16;
  }
  return bande;
}

// B : décodage Rust (jpeg-decoder, IDCT réduite) dans le wasm.
function methodeB(octets) {
  const b = decode_band(new Uint8Array(octets), LARGEUR, ELEV_MIN, ELEV_MAX);
  if (!b) return null;
  const donnees = b.data;
  const r = { donnees, row0: b.row0, h: b.h, w: b.w };
  b.free();
  return r;
}

function famille(r) {
  if (r.reason) return `échec : ${r.reason}`;
  return r.fragile ? `fragile : ${r.fragile_reason}` : "ok";
}

function angle(a, b) {
  const c = a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  return (Math.acos(Math.min(1, Math.max(-1, c))) * 180) / Math.PI;
}

function ecart(bande, pillow) {
  let max = 0;
  let somme = 0;
  let autres = 0;
  for (let i = 0; i < pillow.length; i++) {
    const d = Math.abs(bande[i] - pillow[i]);
    if (d > max) max = d;
    somme += d;
    if (d > 0.5) autres++;
  }
  return { max, moy: somme / pillow.length, pct: (100 * autres) / pillow.length };
}

self.onmessage = async ({ data }) => {
  try {
    await init();
    const { uuid, octets, pillow, meta, methodes } = data;
    const lignes = [];
    for (const methode of methodes) {
      let temps = [];
      let bande = null;
      let row0 = meta.row0;
      let h = meta.height;
      let w = meta.width;
      for (let k = 0; k < REPETITIONS; k++) {
        const t0 = performance.now();
        if (methode === "B") {
          const r = methodeB(octets);
          ({ donnees: bande, row0, h, w } = r);
        } else {
          bande = await methodeA(octets, methode.slice(2), meta.row0, meta.rows);
        }
        temps.push(performance.now() - t0);
      }
      const e = ecart(bande, pillow);
      const est = JSON.parse(estimate_band(bande, row0, h, w, meta.azimuth));
      const ref = meta.resultat;
      const upEst = est.up ?? est.loose?.up;
      const upRef = ref.up ?? ref.loose?.up;
      lignes.push({
        uuid,
        methode,
        tailles: bande.length === pillow.length && w === meta.width && h === meta.height && row0 === meta.row0,
        temps: Math.min(...temps),
        tousTemps: temps,
        ...e,
        famille: famille(est),
        familleRef: famille(ref),
        ecartAngle: upEst && upRef ? angle(upEst, upRef) : null,
        sigma: est.sigma ?? est.loose?.sigma ?? null,
        sigmaRef: ref.sigma ?? ref.loose?.sigma ?? null,
        count: est.count ?? est.loose?.count ?? null,
        countRef: ref.count ?? ref.loose?.count ?? null,
      });
    }
    self.postMessage({ lignes });
  } catch (e) {
    self.postMessage({ erreur: `${e?.message ?? e}\n${e?.stack ?? ""}` });
  }
};
