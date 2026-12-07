// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Tests unitaires Node rapides des modules ES purs (src/bus.js, src/dessus-terrain.js, src/dessus-cv.js).

import assert from "node:assert/strict";
import test from "node:test";

import { Bus, createHub } from "../src/bus.js";
import { Couche } from "../src/couche.js";
import { ErreurClaire, echec, pourUtilisateur } from "../src/erreurs.js";
import { lruGet, lruSet } from "../src/lru.js";
import { metresBetween } from "../src/panoramax-api.js";
import { cassure } from "../src/profil-long.js";
import {
  REACH, boxBlur, fft, fft2, leastSquares, median, percentile, smooth,
} from "../src/dessus-cv.js";
import {
  OUTLINES, STEP, diagnoseRelief, fillUnderDeck, frenchDate, groundLevel,
  groundSlopes, groundUp, heightLine, hidden, inCar, inDeck, inZone,
  measureError, meshSide, number, outlineAt, profileLine, radii, reliefLine,
  roadAxis, rotation, shownError, smoothTerrain, sourceOf, terrainAt, toLocal,
  toLonLat, uncertainty, underDeck, view, zoneRect,
} from "../src/dessus-terrain.js";

test("bus.js : abonnements, émission unique, reset et hub dynamique", () => {
  Bus.reset();
  const events = [];
  const off = Bus.on("ping", (detail) => events.push(detail));
  Bus.emit("ping", 1);
  off();
  Bus.emit("ping", 2);
  Bus.once("once", (detail) => events.push(detail));
  Bus.emit("once", 3);
  Bus.emit("once", 4);
  assert.deepEqual(events, [1, 3]);

  const busCalls = [];
  Bus.on("notice", (d) => busCalls.push(["notice", d]));
  Bus.on("status", (d) => busCalls.push(["status", d]));
  Bus.on("refresh", (d) => busCalls.push(["refresh", d]));
  Bus.notice("info", { duree: 2000 });
  Bus.status("ok", "echec", { tenir: true });
  Bus.refresh("etat");
  assert.deepEqual(busCalls, [
    ["notice", { text: "info", options: { duree: 2000 } }],
    ["status", { text: "ok", kind: "echec", options: { tenir: true } }],
    ["refresh", "etat"],
  ]);

  let dynamic = 10;
  const hub = createHub({ base: "ok" });
  const ext = hub.extend({ get dyn() { return dynamic; } });
  assert.equal(ext.base, "ok");
  assert.equal(ext.dyn, 10);
  dynamic = 42;
  assert.equal(ext.dyn, 42);
  hub.provide({ added: 99 });
  assert.equal(ext.added, 99);
  assert.equal(hub.bus, Bus);
  Bus.reset();
});

test("dessus-terrain.js : projections locales, rotation et vue", () => {
  const pose = { lon: 5.04, lat: 47.32, offset: 0, heading: 0, height: 2.0, sigma: 0.5, height_sigma: 0.05, up: [0, 0, 1] };
  const [re, rn] = radii(pose.lat);
  assert.ok(re > 70000 && re < 80000);
  assert.ok(rn > 110000 && rn < 112000);

  const [e, n] = toLocal(5.041, 47.321, pose);
  const [lon, lat] = toLonLat(e, n, pose);
  assert.ok(Math.abs(lon - 5.041) < 1e-10);
  assert.ok(Math.abs(lat - 47.321) < 1e-10);

  const rot = rotation(pose);
  assert.deepEqual(rot.map((row) => row.map((v) => v + 0)), [[1, 0, 0], [0, 1, 0], [0, 0, 1]]);
  const [az, el] = view(0, 10, 0, pose);
  assert.ok(Math.abs(az) < 1e-9);
  assert.ok(Math.abs(el) < 1e-9);
});

test("dessus-terrain.js : masques, zone mesurable, sourceOf et incertitudes", () => {
  const mainPose = {
    pic: "p1", lon: 5.0, lat: 47.0, offset: 0, heading: 0, height: 2.0,
    sigma: 0.5, height_sigma: 0.05, relative_sigma: 0.03, up: [0, 0, 1],
    outline: OUTLINES[2.07], width_depth: 10, width_reach: 6,
  };
  const nextPose = { ...mainPose, pic: "p2", sigma: 0.4 };
  const layers = [{ pose: mainPose, at: [0, 0] }, { pose: nextPose, at: [0, 5] }];

  assert.ok(inCar(0, 0, mainPose) < 1);
  assert.ok(inCar(0, 10, mainPose) > 1);
  assert.equal(outlineAt(OUTLINES[2.07], 0), OUTLINES[2.07][0]);
  assert.equal(hidden(0, 0.5, mainPose), true);
  assert.equal(hidden(0, 8, mainPose), false);

  assert.deepEqual(roadAxis(layers), [0, 1]);
  const zone = zoneRect(layers);
  assert.ok(inZone([0, 5], zone));
  assert.equal(inZone([12, 5], zone), false);

  assert.equal(sourceOf([0, 8], layers, zone), layers[0]);
  assert.equal(sourceOf([0, 0.5], layers, zone), layers[1]);
  assert.equal(sourceOf([12, 0], layers, zone), null);

  const uSame = uncertainty([-3, 6], [3, 6], mainPose, 0.02);
  const uCross = measureError([-3, 0.5], [3, 8], layers, 0.02, zone);
  const uShown = shownError([-3, 6], [3, 6], layers, 0.02, zone);
  assert.ok(uSame > 0 && uCross > 0);
  assert.ok(uShown >= 0.05 * 6 - 1e-12);
});

test("dessus-terrain.js : terrain, ponts, lissage et diagnostic relief", () => {
  const n = 2 * REACH / STEP + 1;
  assert.equal(meshSide(new Array(n * n).fill(0)), n);

  // Plan incliné z = 100 + 0.04 * north + 0.02 * east
  const plane = [];
  for (let j = 0; j < n; j++) {
    for (let i = 0; i < n; i++) {
      const e = (i - (n - 1) / 2) * STEP, nr = (j - (n - 1) / 2) * STEP;
      plane.push(100 + 0.04 * nr + 0.02 * e);
    }
  }
  assert.ok(Math.abs(terrainAt(plane, 3.5, -2.5) - (0.04 * -2.5 + 0.02 * 3.5)) < 1e-9);
  const [along, side] = groundSlopes(plane, [0, 0], 0);
  assert.ok(Math.abs(along - 0.04) < 1e-9);
  assert.ok(Math.abs(side - 0.02) < 1e-9);
  assert.ok(Math.abs(groundLevel(plane, [0, 0], 0)) < 1e-9);

  const up = groundUp(plane, [0, 0], 0, 1, 0, 0);
  assert.ok(Math.abs(Math.hypot(...up) - 1) < 1e-12);
  assert.ok(up[0] > 0 && up[1] > 0);

  // Lissage : un plan exact reste inchangé, un pic local est atténué
  const smoothedPlane = smoothTerrain(plane, 0);
  assert.ok(smoothedPlane.every((v, k) => Math.abs(v - plane[k]) < 1e-9));
  const spiky = [...plane];
  const center = (n * n - 1) / 2;
  spiky[center] += 1.0;
  const smoothedSpiky = smoothTerrain(spiky, 0);
  assert.ok(smoothedSpiky[center] < spiky[center] - 0.3);

  // Emprise de pont : inDeck, underDeck et fillUnderDeck
  const deck = [[[0, -4], [0, 4]]];
  assert.equal(inDeck(deck, 0, 0, 2), 0);
  assert.equal(inDeck(deck, 5, 0, 2), -1);
  const under = underDeck({ deck, deck_half: 2 }, n, REACH);
  assert.ok(under && under.some((v) => v >= 0));
  const zBridge = new Array(n * n).fill(50);
  assert.equal(fillUnderDeck(zBridge, under, n, REACH, deck), true);

  // Diagnostic du relief : plan sain, pente forte, grille partielle
  const ok = diagnoseRelief(plane, n, 0);
  assert.equal(ok.reasons.length, 0);
  assert.ok(ok.valid === 1 && ok.rms < 1e-9);

  const steep = plane.map((_, k) => {
    const j = Math.floor(k / n);
    return 100 + 0.12 * (j - (n - 1) / 2);
  });
  assert.ok(diagnoseRelief(steep, n, 0).reasons.some((r) => r.startsWith("pente forte")));

  const partial = [...plane];
  for (let k = 0; k < Math.ceil(partial.length * 0.25); k++) partial[k] = -9999;
  assert.ok(diagnoseRelief(partial, n, 0).reasons.some((r) => r.startsWith("grille partielle")));
});

test("dessus-terrain.js : formatage des étiquettes", () => {
  assert.equal(number(1.256, 2), "1,26");
  assert.equal(frenchDate("2025-07-10", -1), "09/07/2025");
  assert.equal(reliefLine(null), null);
  assert.equal(reliefLine({ valid: 1, rms: 0.02, reasons: ["pente forte (10 %)"] }).alert, true);
  assert.equal(profileLine({ label: "Captur bleu", first: "2025-07-10", end: "2025-08-01", method: "auto", provenance: "CD21" }).text,
    "Profil : Captur bleu (du 10/07/2025 au 31/07/2025)");
  assert.equal(heightLine(2.07, "Captur bleu", 2.05, 2.25).alert, true);
  assert.equal(heightLine(2.07, "Captur bleu", 2.05, 2.10).alert, false);
});

test("dessus-cv.js : statistiques, boxBlur, leastSquares et FFT", () => {
  assert.equal(median([10, 2, 6]), 6);
  assert.equal(median([10, 2, 6, 4]), 5);
  assert.equal(median([]), undefined);
  assert.equal(percentile([1, 2, 3, 4, NaN], 0.5), 3);
  assert.deepEqual(smooth([1, 1, 1, 1], 1), [1, 1, 1, 1]);

  const src = new Float32Array(16).fill(7);
  const blurred = boxBlur(src, 1, 4, new Float32Array(16));
  assert.ok(blurred.every((v) => Math.abs(v - 7) < 1e-5));

  const X = [[1, 0, 0], [1, 1, 0], [1, 0, 1], [1, 2, 3]];
  const y = X.map(([, a, b]) => 2 + 3 * a - 4 * b);
  const w = leastSquares(X, y);
  assert.ok(Math.abs(w[0] - 2) < 1e-9 && Math.abs(w[1] - 3) < 1e-9 && Math.abs(w[2] + 4) < 1e-9);

  // Aller-retour FFT 1D et 2D
  const re = new Float64Array([1, 2, 3, 4, 0, -1, 2, 1]);
  const im = new Float64Array(8);
  const orig = [...re];
  fft(re, im, false);
  fft(re, im, true);
  for (let k = 0; k < 8; k++) assert.ok(Math.abs(re[k] - orig[k]) < 1e-9 && Math.abs(im[k]) < 1e-9);

  const re2 = new Float64Array(16).map((_, k) => k % 5);
  const im2 = new Float64Array(16);
  const orig2 = [...re2];
  fft2(re2, im2, 4, false);
  fft2(re2, im2, 4, true);
  for (let k = 0; k < 16; k++) assert.ok(Math.abs(re2[k] - orig2[k]) < 1e-9 && Math.abs(im2[k]) < 1e-9);
});

test("lru.js : lruSet et lruGet éviction et récence", () => {
  const m = new Map();
  lruSet(m, "a", 1, 2);
  lruSet(m, "b", 2, 2);
  assert.equal(lruGet(m, "a"), 1);  // "a" devient le plus récent, "b" le plus ancien
  assert.equal(lruGet(m, "absent"), undefined);
  lruSet(m, "c", 3, 2);  // évince "b"
  assert.deepEqual([...m.entries()], [["a", 1], ["c", 3]]);
  lruSet(m, "a", 10, 2);  // mise à jour sans dépasser max
  assert.deepEqual([...m.entries()], [["c", 3], ["a", 10]]);
});

test("profil-long.js : cassure sur pente uniforme et double pente", () => {
  assert.equal(cassure([[0, 0], [1, 1]]), null);

  const uniform = [];
  for (let d = -50; d <= 50; d += 2) uniform.push([d, 0.03 * d]);
  const resUniform = cassure(uniform);
  assert.equal(resUniform.cassure, false);
  assert.equal(resUniform.parties.length, 1);
  assert.ok(Math.abs(resUniform.parties[0].pente - 3) < 1e-6);

  const broken = [];
  for (let d = -50; d <= 50; d += 2) broken.push([d, d <= 0 ? 0.02 * d : 0.08 * d]);
  const resBroken = cassure(broken);
  assert.equal(resBroken.cassure, true);
  assert.equal(resBroken.parties.length, 2);
  assert.ok(Math.abs(resBroken.parties[0].pente - 2) < 0.1);
  assert.ok(Math.abs(resBroken.parties[1].pente - 8) < 0.1);
  assert.ok(Math.abs(resBroken.parties[0].a) <= 2);
});

test("panoramax-api.js : metresBetween", () => {
  const a = [5.0, 47.3];
  const b = [5.0, 47.301];
  assert.equal(metresBetween(a, a), 0);
  const d = metresBetween(a, b);
  assert.ok(d > 110 && d < 113);
  assert.equal(metresBetween(a, b), metresBetween(b, a));
});

test("erreurs.js : ErreurClaire, pourUtilisateur et echec", () => {
  const origWarn = console.warn;
  console.warn = () => {};
  try {
    const claire = new ErreurClaire("cause claire");
    assert.equal(claire.name, "ErreurClaire");
    assert.equal(pourUtilisateur(claire, "ctx"), "cause claire");
    assert.equal(echec("Action", claire, "ctx"), "Action : cause claire");

    const aborted = Object.assign(new Error("aborted"), { name: "AbortError" });
    assert.equal(pourUtilisateur(aborted, "ctx"), "le service ne répond pas");
    const timedOut = Object.assign(new Error("timeout"), { name: "TimeoutError" });
    assert.equal(pourUtilisateur(timedOut, "ctx"), "le service ne répond pas");

    assert.equal(pourUtilisateur(new TypeError("Failed to fetch"), "ctx"), "service injoignable (réseau ?)");

    const tech = new Error("erreur technique interne");
    assert.equal(pourUtilisateur(tech, "ctx"), "");
    assert.equal(echec("Action", tech, "ctx"), "Action");
  } finally {
    console.warn = origWarn;
  }
});

test("couche.js : restauration wm_recalages après passage dans QGIS", () => {
  const picId = "11111111-1111-1111-1111-111111111111";
  const seqId = "22222222-2222-2222-2222-222222222222";
  const rec = { [picId]: { decalage: [0.1, -0.05], position: [5.0, 47.0], sequence: seqId } };

  // 1. GeoJSON réenregistré par QGIS (recalages racine supprimé, wm_recalages gardé dans properties)
  const qgis = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    features: [{
      type: "Feature",
      geometry: { type: "Point", coordinates: [5.0, 47.0] },
      properties: { nom: "Panneau", verif: "vérifié", wm_recalages: JSON.stringify(rec) },
    }],
  }));
  assert.deepEqual(qgis.features[0].recalages, rec);
  assert.equal("wm_recalages" in qgis.features[0].properties, false);
  assert.deepEqual(qgis.columns, ["nom", "verif"]);

  // 2. Présence simultanée de recalages racine et wm_recalages : racine prioritaire, attribut masqué retiré
  const both = Couche.read(JSON.stringify({
    type: "Feature",
    geometry: { type: "Point", coordinates: [5.0, 47.0] },
    recalages: rec,
    properties: { wm_recalages: JSON.stringify({ [picId]: { decalage: [0.9, 0.9] } }) },
  }));
  assert.deepEqual(both.features[0].recalages, rec);
  assert.equal("wm_recalages" in both.features[0].properties, false);

  // 3. Attribut wm_recalages corrompu : ignoré sans exception et supprimé
  const bad = Couche.read(JSON.stringify({
    type: "Feature",
    geometry: { type: "Point", coordinates: [5.0, 47.0] },
    properties: { nom: "Borne", wm_recalages: "{invalide" },
  }));
  assert.equal(bad.features[0].recalages, undefined);
  assert.deepEqual(bad.columns, ["nom"]);
});
