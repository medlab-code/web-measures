// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Web Worker des calculs CV de la vue du dessus (src/dessus-cv.js) : recalage des raccords entre photos voisines,
// déformation sur les lignes, tangage sur les lignes, calage sur l'orthophoto et passe de parallaxe de la hauteur de
// caméra (grain de deux vues, décalage par corrélation), en arrière-plan pour
// garder l'interface fluide. Worker module ES appelé par src/dessus.js.

import {
  alignJoin, allocSums, bendField, highPass, lineField, linesPitch,
  grainOf, orthoShift, parallax, prepareRasterSums, roadHeading,
} from "./dessus-cv.js";
import { hidden } from "./dessus-terrain.js";

let mainSums = null, mainRaster = null, mainPrep = null;

/** Échantillonneur de la vue rendue (rgba, size px, ±reach m), même convention que Dessus.readView. */
function viewSampler(rgba, size, reach) {
  const M = 2 * reach / size;
  return (east, north) => {
    const x = (east + reach) / M - 0.5, y = (north + reach) / M - 0.5;
    if (x < 0 || y < 0 || x >= size - 1 || y >= size - 1) return NaN;
    const i = Math.round(x), j = Math.round(y), k = 4 * (j * size + i);
    return rgba[k + 3] > 100 ? rgba[k] + rgba[k + 1] + rgba[k + 2] : NaN;
  };
}

/** Échantillonneur bilinéaire de l'orthophoto (data RGBA, px, emprise locale [x0, y0, x1, y1]), même convention que Dessus.readOrtho. */
function orthoSampler(data, px, x0, y0, x1, y1) {
  return (east, north) => {
    const x = (east - x0) / (x1 - x0) * px - 0.5, y = (y1 - north) / (y1 - y0) * px - 0.5;
    if (x < 0 || y < 0 || x >= px - 1 || y >= px - 1) return NaN;
    const i = Math.floor(x), j = Math.floor(y), u = x - i, v = y - j;
    const g = (a, b) => data[4 * (b * px + a)] + data[4 * (b * px + a) + 1] + data[4 * (b * px + a) + 2];
    return (g(i, j) * (1 - u) + g(i + 1, j) * u) * (1 - v) + (g(i, j + 1) * (1 - u) + g(i + 1, j + 1) * u) * v;
  };
}

self.onmessage = (event) => {
  const msg = event.data;
  try {
    switch (msg.op) {
      case "setMain": {
        const nextRaster = { high: msg.high || highPass(msg.gray), safe: msg.safe };
        const sums = mainSums ?? allocSums();
        const nextPrep = prepareRasterSums(nextRaster, sums);
        mainSums = sums;
        mainRaster = nextRaster;
        mainPrep = nextPrep;
        self.postMessage({ id: msg.id, result: true });
        break;
      }
      case "alignJoin": {
        if (!mainRaster || !mainPrep) {
          self.postMessage({ id: msg.id, result: null });
          break;
        }
        const otherRaster = { high: highPass(msg.gray), safe: msg.safe };
        const found = alignJoin(null, msg.other, [mainRaster, otherRaster], msg.ax, mainPrep);
        self.postMessage({ id: msg.id, result: found });
        break;
      }
      case "lineOrBend": {
        if (!mainRaster || !mainPrep) {
          self.postMessage({ id: msg.id, result: { bend: null, lines: null } });
          break;
        }
        const otherRaster = { high: highPass(msg.gray), safe: msg.safe };
        const lines = lineField(msg.main, msg.other, mainRaster, otherRaster, msg.ax, hidden);
        const bend = lines || (msg.rest ? bendField(msg.rest) : null);
        const transfers = bend ? [bend.buffer] : [];
        self.postMessage({ id: msg.id, result: { bend, lines: lines?.lines || null } }, transfers);
        break;
      }
      case "locate": {
        const view = viewSampler(msg.viewRgba, msg.viewSize, msg.viewReach);
        const ortho = orthoSampler(msg.orthoData, msg.px, msg.x0, msg.y0, msg.x1, msg.y1);
        const found = orthoShift(view, ortho, roadHeading(ortho, msg.heading));
        self.postMessage({ id: msg.id, result: found });
        break;
      }
      case "linesPitch": {
        const view = viewSampler(msg.rgba, msg.size, msg.reach);
        const theta = roadHeading(view, msg.heading);
        const found = msg.far != null ? linesPitch(view, theta, msg.height, msg.far) : linesPitch(view, theta, msg.height);
        self.postMessage({ id: msg.id, result: found });
        break;
      }
      case "parallaxPass": {
        const a = grainOf(msg.rgbaA), b = grainOf(msg.rgbaB);
        const seen = msg.keep.filter((k) => a.valid[k]);
        self.postMessage({ id: msg.id, result: parallax(a, b, seen, msg.u) });
        break;
      }
      default:
        throw new Error(`Opération CV inconnue : ${msg.op}`);
    }
  } catch (error) {
    self.postMessage({ id: msg.id, error: error?.message || String(error) });
  }
};
