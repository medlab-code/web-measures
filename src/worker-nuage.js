// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Web Worker de décompression LAZ (COPC) via laz-perf : décode et filtre les points d'un nœud en arrière-plan pour
// garder l'interface fluide pendant la lecture du nuage LiDAR HD (analyse fine du profil et hauteur des ponts). Worker
// classique (non module) afin de charger laz-perf par importScripts, appelé par src/nuage.js ; renvoie un Float64Array
// plat de pas PT_STRIDE (coordonnées Lambert 93 en double précision).

const LAZ_BASE = "https://cdn.jsdelivr.net/npm/laz-perf@0.0.7/lib/web/";
const LAZ = `${LAZ_BASE}laz-perf.js`;
const LAS_PT_INTENSITY_OFF = 12, LAS_PT_FLAGS_OFF = 14, LAS_PT_CLASS_LEGACY_OFF = 15, LAS_PT_CLASS_EXT_OFF = 16;
const PT_STRIDE = 6;  // x, y, z, intensité, classe, nombre de retours

let ready = null;

function ensureLaz() {
  if (!ready) {
    ready = (async () => {
      try {
        if (typeof self.createLazPerf === "undefined") self.importScripts(LAZ);
        return await self.createLazPerf({ locateFile: (path) => LAZ_BASE + path });
      } catch {
        const err = new Error("nuage LiDAR : décodeur injoignable (réseau ?)");
        err.claire = true;
        throw err;
      }
    })().catch((error) => { ready = null; throw error; });
  }
  return ready;
}

self.onmessage = async (event) => {
  const msg = event.data;
  try {
    const lib = await ensureLaz();
    if (!(msg.count > 0) || !msg.buffer?.byteLength || !(msg.length > 0)) {
      const points = new Float64Array(0);
      self.postMessage({ id: msg.id, points }, [points.buffer]);
      return;
    }
    const keep = new Uint8Array(256);
    for (const cls of msg.classes) keep[cls] = 1;
    const bytes = new Uint8Array(msg.buffer);
    let input = 0, output = 0, decoder = null;
    let cap = 0, out = null, n = 0;
    try {
      input = lib._malloc(bytes.byteLength);
      output = lib._malloc(msg.length);
      if (!input || !output) throw new Error("mémoire WASM insuffisante");
      decoder = new lib.ChunkDecoder();
      cap = Math.min(msg.count, 4096);
      out = new Float64Array(cap * PT_STRIDE);
      lib.HEAPU8.set(bytes, input);
      decoder.open(msg.format, msg.length, input);
      const [sx, sy, sz] = msg.scale, [ox, oy, oz] = msg.offset;
      const ext = msg.format >= 6;
      let heapBuf = lib.HEAPU8.buffer, v = new DataView(heapBuf, output, msg.length);
      for (let i = 0; i < msg.count; i++) {
        decoder.getPoint(output);
        if (lib.HEAPU8.buffer !== heapBuf) {  // HEAPU8 peut changer en grandissant
          heapBuf = lib.HEAPU8.buffer;
          v = new DataView(heapBuf, output, msg.length);
        }
        const cls = ext ? v.getUint8(LAS_PT_CLASS_EXT_OFF) : v.getUint8(LAS_PT_CLASS_LEGACY_OFF) & 31;
        if (!keep[cls]) continue;
        // nombre de retours du pulse : octet 14, bits 4-7 (formats 6 et plus) ou 3-5 (formats 0 à 5)
        const flags = v.getUint8(LAS_PT_FLAGS_OFF);
        const returns = ext ? flags >> 4 : (flags >> 3) & 7;
        if (n === cap) {
          cap = Math.min(msg.count, cap * 2);
          const grown = new Float64Array(cap * PT_STRIDE);
          grown.set(out);
          out = grown;
        }
        const k = n * PT_STRIDE;
        out[k] = v.getInt32(0, true) * sx + ox;
        out[k + 1] = v.getInt32(4, true) * sy + oy;
        out[k + 2] = v.getInt32(8, true) * sz + oz;
        out[k + 3] = v.getUint16(LAS_PT_INTENSITY_OFF, true);
        out[k + 4] = cls;
        out[k + 5] = returns;
        n++;
      }
    } finally {
      try {
        if (decoder) decoder.delete();
        if (input) lib._free(input);
        if (output) lib._free(output);
      } catch (cleanupError) {
        console.warn("Libération WASM LiDAR :", cleanupError);
      }
    }
    const points = n === cap ? out : out.slice(0, n * PT_STRIDE);
    self.postMessage({ id: msg.id, points }, [points.buffer]);
  } catch (error) {
    const fatal = error instanceof WebAssembly.RuntimeError;
    if (fatal) ready = null;
    self.postMessage({ id: msg.id, error: error?.message || String(error), claire: Boolean(error?.claire), fatal });
  }
};
