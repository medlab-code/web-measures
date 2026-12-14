// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Web Worker des calculs lourds sur les photos HD (inclinaison automatique, capture HD), lancé par src/calcul.js
// (un petit groupe de Workers). Le calcul est fait par le cœur Rust compilé en WebAssembly (src/wasm/, voir
// docs/COEUR-RUST.md) : ni Pyodide, ni numpy, ni Pillow. Worker de type module, sans import map : le wasm est donc
// importé en reprenant le « ?v=<commit> » de l'adresse du Worker (cache, voir tools/construire.sh), et rien en local.
//
// Messages reçus : { id, type: "call", module, name, args } (fonction distante de py/web_host.run_task, même
// aiguillage que py/web_worker.call : réponse en texte JSON) et { id, type: "capture", args } (même arguments que
// py/web_worker.capture : réponse en JPEG, Uint8Array vide si la photo est illisible). Réponses : { id, result } ou
// { id, error } (avec fatal si l'instance WebAssembly n'est plus sûre : le Worker est alors remplacé) ; { id: 0, error }
// si le wasm ne se charge pas.

const version = new URL(import.meta.url).search;  // « ?v=<commit> » en ligne, vide en local

const ready = (async () => {
  const wasm = await import(`./wasm/mesures_wasm.js${version}`);
  await wasm.default({ module_or_path: new URL(`./wasm/mesures_wasm_bg.wasm${version}`, import.meta.url) });
  chauffer(wasm);
  return wasm;
})();

/** Inclinaison sur une petite bande factice (60 lignes, ≈ 55 ms) dès le démarrage : Chrome exécute d'abord le
 * WebAssembly par son compilateur de base, et n'utilise le code optimisé qu'aux appels suivants d'une fonction ; sans
 * cela, la première photo prend 1,4 s au lieu de 0,6 s (mesure du 11/12/2026, docs/COEUR-RUST.md, 2d). */
function chauffer(wasm) {
  const largeur = 6144, lignes = 60;
  const bande = new Float32Array(lignes * largeur);
  for (let i = 0; i < bande.length; i++) bande[i] = (i % largeur) % 97 < 3 ? 200 : 90 + ((i * 7919) % 7);
  wasm.estimate_band(bande, 768, largeur / 2, largeur, 0);
}
ready.catch((error) => self.postMessage({ id: 0, error: String(error) }));

const CAPTURE_WIDTH = 1920;
const CAPTURE_HEIGHT = 1080;

function bytes(value) {
  return value instanceof Uint8Array ? value : new Uint8Array(value);
}

/** Fonction distante demandée par py/web_host.run_task : texte JSON (même résultat que py/web_worker.call). */
function call(wasm, module, name, args) {
  if (module === "web_tilt" && name === "estimate") return wasm.web_tilt_estimate(bytes(args[0]), Number(args[1]));
  if (module === "core.autotilt" && name === "estimate") return wasm.autotilt_estimate(bytes(args[0]), Number(args[1]));
  throw new Error(`fonction distante inconnue : ${module}.${name}`);
}

/** Capture HD (même arguments que py/web_worker.capture) : JPEG ou ImageBitmap RGBA si raw (null/vide si illisible). */
async function capture(wasm, [data, azimuth, is360, heading, pitch, vfov, photoHfov, up], raw = false) {
  const rgba = wasm.capture(bytes(data), azimuth, Boolean(is360), heading, pitch, vfov, photoHfov ?? undefined,
    up ? Array.from(up) : undefined);
  if (!rgba) return raw ? null : new Uint8Array(0);
  const image = new ImageData(new Uint8ClampedArray(rgba.buffer, rgba.byteOffset, rgba.byteLength),
    CAPTURE_WIDTH, CAPTURE_HEIGHT);
  if (raw) return createImageBitmap(image);
  const canvas = new OffscreenCanvas(CAPTURE_WIDTH, CAPTURE_HEIGHT);
  canvas.getContext("2d").putImageData(image, 0, 0);
  const blob = await canvas.convertToBlob({ type: "image/jpeg", quality: 0.92 });
  return new Uint8Array(await blob.arrayBuffer());
}

self.onmessage = async ({ data: msg }) => {
  try {
    const wasm = await ready;
    const result = msg.type === "call" ? call(wasm, msg.module, msg.name, msg.args) : await capture(wasm, msg.args, msg.raw);
    const transfer = result instanceof Uint8Array && result.byteLength ? [result.buffer]
      : result instanceof ImageBitmap ? [result] : [];
    self.postMessage({ id: msg.id, result }, transfer);
  } catch (error) {
    self.postMessage({ id: msg.id, error: String(error), fatal: error instanceof WebAssembly.RuntimeError });
  }
};
