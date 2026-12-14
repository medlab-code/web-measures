// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Tests unitaires Node rapides des modules ES purs (bus, couche, carte-styles, erreurs, lru, panoramax-api, profil-long, dessus-terrain, dessus-cv).

import assert from "node:assert/strict";
import test from "node:test";

import { Bus, createHub } from "../src/bus.js";
import {
  ADMIN_LEVELS, ADMIN_NEAR_ZOOM, BACKGROUNDS, EXPRESS_LAYERS, EXPRESS_YEARS, NAMES_SCALE,
  adminDataset, adminWidth, backgroundName, baseStyle, imageLayerShown, kind, roadColor,
  roadWidth, scaledSize, wmts,
} from "../src/carte-styles.js";
import { Couche } from "../src/couche.js";
import { ErreurClaire, echec, pourUtilisateur } from "../src/erreurs.js";
import { FichePdf } from "../src/fiche-pdf.js";
import { Lieu } from "../src/lieu.js";
import { lruGet, lruSet } from "../src/lru.js";
import { Nuage } from "../src/nuage.js";
import { metresBetween } from "../src/panoramax-api.js";
import { cassure, yAt } from "../src/profil-long.js";
import {
  BEND, REACH, SIZE, allocSums, bendField, blockShifts, boxBlur, fft, fft2, highPass,
  leastSquares, median, parallax, percentile, prepareRasterSums, roadHeading, smooth,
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

  // Relief sans plan ajusté (rms == null) : ne doit pas afficher « écart au plan 0 cm »
  const emptyZone = new Array(n * n).fill(-9999);
  const diagNull = diagnoseRelief(emptyZone, n, 0);
  assert.equal(diagNull.rms, null);
  assert.equal(diagNull.reasons.length, 1);  // grille partielle seulement, pas de faux raisons numériques
  const lineSansRms = reliefLine({ valid: 1, rms: null, reasons: [] });
  assert.equal(lineSansRms.alert, false);
  assert.equal(lineSansRms.text.includes("0 cm"), false);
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

  // boxBlur : moyenne exacte sur r=2, n=12 (> 2r+1) et stabilité sur bord
  const ramp = new Float32Array(12 * 12).fill(5);
  const bRamp = boxBlur(ramp, 2, 12, new Float32Array(12 * 12));
  assert.ok(bRamp.every((v) => Math.abs(v - 5) < 1e-5));

  // roadHeading : retrouve l'orientation de lignes longitudinales (ex. +4°)
  const thTrue = 4 * Math.PI / 180;
  const ua = [Math.sin(thTrue), Math.cos(thTrue)], us = [ua[1], -ua[0]];
  const synthOrtho = (e, n) => {
    const s = e * us[0] + n * us[1];
    return 100 + 120 * (Math.exp(-(((s + 3) / 0.12) ** 2)) + Math.exp(-(((s - 3) / 0.12) ** 2)));
  };
  const thEst = roadHeading(synthOrtho, 0);
  assert.ok(Math.abs(thEst - thTrue) <= 0.3 * Math.PI / 180);

  // bendField : déplacement nul loin des points, et proche du résidu au droit d'un point
  const field = bendField([{ p: [0, 0], dir: [1, 0], r: 0.2 }]);
  const centerCell = Math.floor(BEND / 2) * BEND + Math.floor(BEND / 2);
  assert.ok(field[4 * centerCell] > 0.15 && Math.abs(field[4 * centerCell + 1]) < 1e-4);
  assert.ok(Math.abs(field[0]) < 1e-6);

  // blockShifts : retrouve un décalage synthétique connu (dx=+3 px, dy=-2 px)
  const n = SIZE * SIZE, M = 2 * REACH / SIZE;
  const grain = (x, y) => 128 + 50 * ((Math.sin(x * 12.9898 + y * 78.233) * 43758.5453) % 1);
  const gA = new Float32Array(n), gB = new Float32Array(n), safe = new Uint8Array(n);
  for (let j = 0; j < SIZE; j++) {
    for (let i = 0; i < SIZE; i++) {
      const k = j * SIZE + i, dx = i - 512, dy = j - 512;
      safe[k] = dx * dx + dy * dy < 320 * 320 ? 1 : 0;
      gA[k] = grain(i, j);
      gB[k] = grain(i - 3, j + 2);
    }
  }
  const hA = highPass(gA), hB = highPass(gB);
  const prep = prepareRasterSums({ high: hA, safe }, allocSums());
  const obs = blockShifts({ high: hA, safe }, { high: hB, safe }, prep);
  assert.ok(obs.length > 50);
  const errs = obs.map((o) => Math.abs(o.d - (3 * o.dir[0] - 2 * o.dir[1]) * M));
  assert.ok(median(errs) < 0.005);

  // parallax : retrouve un décalage de (dx=+12 px, dy=-5 px) le long de u=[1, 0]
  const gC = new Float32Array(n);
  for (let j = 0; j < SIZE; j++) for (let i = 0; i < SIZE; i++) gC[j * SIZE + i] = grain(i - 12, j + 5);
  const fA = boxBlur(gA, 1, SIZE, new Float32Array(n)), wA = boxBlur(gA, 8, SIZE, new Float32Array(n));
  const fC = boxBlur(gC, 1, SIZE, new Float32Array(n)), wC = boxBlur(gC, 8, SIZE, new Float32Array(n));
  const grA = new Float32Array(n), grC = new Float32Array(n);
  for (let k = 0; k < n; k++) { grA[k] = fA[k] - wA[k]; grC[k] = fC[k] - wC[k]; }
  const keep = [];
  for (let j = 0; j < SIZE; j += 4) for (let i = 0; i < SIZE; i += 4) if (safe[j * SIZE + i]) keep.push(j * SIZE + i);
  const px = parallax({ grain: grA, valid: safe }, { grain: grC, valid: safe }, keep, [1, 0]);
  assert.ok(px && px.ncc > 0.95);
  assert.ok(Math.abs(px.east - 12 * M) < 0.01 && Math.abs(px.north - -5 * M) < 0.01);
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

test("couche.js : lecture GeoJSON, CRS et projection Lambert 93 -> WGS 84", () => {
  // WGS 84 explicite (CRS84), z fini conservé, z null omis, GeometryCollection ignorée
  const explicitWgs = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    crs: { type: "name", properties: { name: "urn:ogc:def:crs:OGC:1.3:CRS84" } },
    features: [
      { type: "Feature", properties: { nom: "A" }, geometry: { type: "Point", coordinates: [5.0, 47.0, 250.5] } },
      { type: "Feature", properties: { nom: "B" }, geometry: { type: "Point", coordinates: [5.1, 47.1, null] } },
      { type: "Feature", properties: { nom: "Coll" }, geometry: { type: "GeometryCollection", geometries: [] } },
      { type: "Feature", properties: { nom: "SansGeom" }, geometry: null },
    ],
  }));
  assert.equal(explicitWgs.crs, "wgs84");
  assert.equal(explicitWgs.features.length, 2);
  assert.deepEqual(explicitWgs.features[0].geometry.coordinates, [5.0, 47.0, 250.5]);
  assert.deepEqual(explicitWgs.features[1].geometry.coordinates, [5.1, 47.1]);

  // WGS 84 implicite sur un Feature isolé (EPSG::4326 aussi accepté)
  const single = Couche.read(JSON.stringify({
    type: "Feature",
    properties: { id: 7 },
    geometry: { type: "Point", coordinates: [2.5, 48.8] },
  }));
  assert.equal(single.crs, "wgs84");
  assert.equal(single.features[0].id, 0);
  const epsg4326 = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::4326" } },
    features: [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [2.5, 48.8] } }],
  }));
  assert.equal(epsg4326.crs, "wgs84");

  // Erreur si aucun objet exploitable
  assert.throws(
    () => Couche.read(JSON.stringify({ type: "FeatureCollection", features: [{ type: "Feature", geometry: null }] })),
    (e) => e instanceof ErreurClaire && /aucun objet avec une géométrie/.test(e.message),
  );

  // Lambert 93 explicite (EPSG:2154) : origine officielle [700000, 6600000] -> [3.0, 46.5]
  const l93Explicit = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::2154" } },
    features: [{ type: "Feature", properties: { nom: "Origine" }, geometry: { type: "Point", coordinates: [700000, 6600000] } }],
  }));
  assert.equal(l93Explicit.crs, "lambert93");
  const [origLon, origLat] = l93Explicit.features[0].geometry.coordinates;
  assert.ok(Math.abs(origLon - 3.0) < 1e-6 && Math.abs(origLat - 46.5) < 1e-6);

  // Lambert 93 implicite sur géométries imbriquées avec z conservé
  const l93Implicit = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    features: [{
      type: "Feature",
      properties: {},
      geometry: {
        type: "Polygon",
        coordinates: [[[648237, 6862272, 35.5], [700000, 6600000, 100], [648237, 6862272, 35.5]]],
      },
    }],
  }));
  assert.equal(l93Implicit.crs, "lambert93");
  const [pLon, pLat, pZ] = l93Implicit.features[0].geometry.coordinates[0][0];
  assert.ok(Math.abs(pLon - 2.2945) < 1e-3 && Math.abs(pLat - 48.8584) < 1e-3);
  assert.equal(pZ, 35.5);

  // Rejet d'un CRS non pris en charge (EPSG::3857) ou de coordonnées métriques inconnues sans CRS
  assert.throws(
    () => Couche.read(JSON.stringify({
      type: "FeatureCollection",
      crs: { type: "name", properties: { name: "urn:ogc:def:crs:EPSG::3857" } },
      features: [{ type: "Feature", geometry: { type: "Point", coordinates: [556597, 5942074] } }],
    })),
    (e) => e instanceof ErreurClaire && /système de coordonnées non pris en charge/.test(e.message),
  );
  assert.throws(
    () => Couche.read(JSON.stringify({
      type: "FeatureCollection",
      features: [{ type: "Feature", geometry: { type: "Point", coordinates: [500000, 5000000] } }],
    })),
    (e) => e instanceof ErreurClaire && /système de coordonnées non pris en charge/.test(e.message),
  );
});

test("couche.js : validation et filtrage des recalages", () => {
  const validId = "AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE";
  const seqId = "22222222-2222-2222-2222-222222222222";
  const idPartial = "33333333-3333-3333-3333-333333333333";

  const filtered = Couche.read(JSON.stringify({
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        geometry: { type: "Point", coordinates: [5.0, 47.0] },
        properties: {},
        recalages: {
          [validId]: { decalage: [-0.25, 0.15], position: [5.0, 47.0], sequence: seqId, extra: "ignore" },
          "pas-un-uuid": { decalage: [0.1, 0.1] },
          "44444444-4444-4444-4444-444444444444": { decalage: [10, 0] },
          "55555555-5555-5555-5555-555555555555": { decalage: ["0.1", 0] },
          [idPartial]: { decalage: [0.2, -0.1], position: [200, 47], sequence: "invalide" },
        },
      },
      {
        type: "Feature",
        geometry: { type: "Point", coordinates: [5.1, 47.1] },
        properties: {},
        recalages: { "mauvaise-cle": { decalage: [0, 0] } },
      },
    ],
  }));

  assert.deepEqual(filtered.features[0].recalages, {
    [validId]: { decalage: [-0.25, 0.15], position: [5.0, 47.0], sequence: seqId },
    [idPartial]: { decalage: [0.2, -0.1] },
  });
  assert.equal(filtered.features[1].recalages, undefined);
});

test("couche.js : format, clair, CHOICES et style (unique, catégories, dégradé)", () => {
  // format
  assert.equal(Couche.format(null), "");
  assert.equal(Couche.format(undefined), "");
  assert.equal(Couche.format(""), "");
  assert.equal(Couche.format(0), "0");
  assert.equal(Couche.format(1985), "1985");
  assert.equal(Couche.format(1.256), "1,26");
  assert.match(Couche.format(12345.678), /^12[\s\u00a0\u202f]345,68$/);
  assert.equal(Couche.format("Tilleul"), "Tilleul");

  // clair & CHOICES
  assert.equal(Couche.clair("#000000"), "#808080");
  assert.equal(Couche.clair("#ffffff"), "#ffffff");
  assert.equal(Couche.clair("#ff0000"), "#ff8080");
  assert.ok(Couche.CHOICES.length > 0);
  assert.equal(new Set(Couche.CHOICES).size, Couche.CHOICES.length);
  assert.ok(Couche.CHOICES.includes("#000000") && Couche.CHOICES.includes("#ffffff"));

  // style : couleur unique + étiquettes + surcharge custom
  const uniq = [{ properties: { essence: "Tilleul", hauteur: 12.34, code: "T1" } }];
  const legUniq = Couche.style(
    uniq,
    "",
    [
      { column: "essence", titled: true, suffix: "" },
      { column: "hauteur", titled: false, suffix: "m" },
    ],
    { tous: "#123456" },
    "code",
  );
  assert.equal(legUniq.degrade, false);
  assert.deepEqual([...legUniq], [{ cle: "tous", couleur: "#123456", texte: "tous les objets" }]);
  assert.equal(uniq[0].properties._cle, "tous");
  assert.equal(uniq[0].properties._couleur, "#123456");
  assert.equal(uniq[0].properties._etiquette, "essence : Tilleul\n12,34 m");
  assert.equal(uniq[0].properties._etiquette_carte, "T1");

  // style : catégories triées par fréquence puis ordre alphabétique, plus >16 valeurs ("autres") et "vide"
  const catFeatures = [
    { properties: { type: "b" } },
    { properties: { type: "b" } },
    { properties: { type: "b" } },
    { properties: { type: "c" } },
    { properties: { type: "c" } },
    { properties: { type: "a" } },
    { properties: { type: "a" } },
    { properties: { type: "" } },
  ];
  const legOrder = Couche.style(catFeatures, "type");
  assert.equal(legOrder.degrade, false);
  assert.deepEqual(legOrder.map((e) => e.cle), ["= b", "= a", "= c", "vide"]);

  const manyCats = [];
  for (let i = 1; i <= 16; i++) {
    const label = `V${String(i).padStart(2, "0")}`;
    manyCats.push({ properties: { cat: label } }, { properties: { cat: label } });
  }
  manyCats.push(
    { properties: { cat: "V17" } },
    { properties: { cat: "V18" } },
    { properties: { cat: null } },
  );
  const legMany = Couche.style(manyCats, "cat");
  assert.equal(legMany.degrade, false);
  assert.equal(legMany.length, 18);
  assert.deepEqual(legMany[16].cle, "autres");
  assert.equal(legMany[16].texte, "2 autres valeurs");
  assert.equal(legMany[17].cle, "vide");
  assert.equal(manyCats.at(-2).properties._cle, "autres");
  assert.equal(manyCats.at(-1).properties._cle, "vide");

  // style : dégradé (>= 11 valeurs numériques distinctes dont chaîne à virgule française + vide)
  const rampFeatures = Array.from({ length: 11 }, (_, i) => ({
    properties: { val: i === 5 ? "5,0" : i },
  }));
  rampFeatures.push({ properties: { val: null } });
  const legRamp = Couche.style(rampFeatures, "val", [], { min: "#000000", max: "#ffffff" });
  assert.equal(legRamp.degrade, true);
  assert.deepEqual(legRamp.map((e) => e.cle), ["min", "max", "vide"]);
  assert.equal(rampFeatures[0].properties._cle, "degrade");
  assert.equal(rampFeatures[0].properties._couleur, "#000000");
  assert.equal(rampFeatures[5].properties._couleur, "#808080");
  assert.equal(rampFeatures[10].properties._couleur, "#ffffff");
  assert.equal(rampFeatures[11].properties._cle, "vide");
  assert.equal(rampFeatures[11].properties._couleur, "#9e9e9e");
});

test("couche.js : readFiles (GeoJSON, CSV UTF-8/Windows-1252, WKT, Lambert 93)", async () => {
  const makeFile = (name, content) => {
    const buf = typeof content === "string" ? new TextEncoder().encode(content) : content;
    return {
      name,
      text: async () => (typeof content === "string" ? content : new TextDecoder().decode(buf)),
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
    };
  };

  // GeoJSON
  const geo = await Couche.readFiles([
    makeFile("arbres.geojson", JSON.stringify({
      type: "FeatureCollection",
      features: [{ type: "Feature", properties: { nom: "Chêne" }, geometry: { type: "Point", coordinates: [5, 47] } }],
    })),
  ]);
  assert.equal(geo.name, "arbres.geojson");
  assert.equal(geo.crs, "wgs84");
  assert.equal(geo.features[0].properties.nom, "Chêne");

  // CSV ';' avec BOM, guillemets échappés, zéros initiaux préservés, décimales à virgule et ligne invalide écartée
  const csvText = '\ufefflon;lat;code;hauteur;note;libelle\n"5,12";"47,34";012;"42,5";;"A; ""B"""\n?;?;013;10;;Ignore\n';
  const csvRes = await Couche.readFiles([makeFile("points.csv", csvText)]);
  assert.equal(csvRes.name, "points.csv");
  assert.equal(csvRes.crs, "wgs84");
  assert.equal(csvRes.features.length, 1);
  assert.deepEqual(csvRes.features[0].geometry, { type: "Point", coordinates: [5.12, 47.34] });
  assert.equal(csvRes.features[0].properties.code, "012");
  assert.equal(csvRes.features[0].properties.hauteur, 42.5);
  assert.equal(csvRes.features[0].properties.note, null);
  assert.equal(csvRes.features[0].properties.libelle, 'A; "B"');

  // CSV WKT (POINT Z, LINESTRING, MULTIPOINT, POLYGON)
  const wktCsv = [
    "wkt;nom",
    '"POINT Z (5 47 200)";P1',
    '"LINESTRING (5 47, 5.1 47.1)";L1',
    '"MULTIPOINT ((5 47), (5.2 47.2))";M1',
    '"POLYGON ((5 47, 5.1 47, 5.1 47.1, 5 47))";Pol1',
  ].join("\n");
  const wktRes = await Couche.readFiles([makeFile("formes.csv", wktCsv)]);
  assert.equal(wktRes.features.length, 4);
  assert.deepEqual(wktRes.features[0].geometry, { type: "Point", coordinates: [5, 47, 200] });
  assert.deepEqual(wktRes.features[1].geometry, { type: "LineString", coordinates: [[5, 47], [5.1, 47.1]] });
  assert.deepEqual(wktRes.features[2].geometry, { type: "MultiPoint", coordinates: [[5, 47], [5.2, 47.2]] });
  assert.equal(wktRes.features[3].geometry.type, "Polygon");

  // CSV Lambert 93
  const l93Csv = await Couche.readFiles([makeFile("l93.csv", "x_l93;y_l93;nom\n700000;6600000;Origine\n")]);
  assert.equal(l93Csv.crs, "lambert93");
  assert.ok(Math.abs(l93Csv.features[0].geometry.coordinates[0] - 3.0) < 1e-6);
  assert.ok(Math.abs(l93Csv.features[0].geometry.coordinates[1] - 46.5) < 1e-6);

  // CSV encodé en Windows-1252 (0xc9 = 'É', invalide en UTF-8)
  const winBytes = Uint8Array.from(Array.from("lon;lat;nom\n5;47;\xc9rable\n", (c) => c.charCodeAt(0)));
  const winRes = await Couche.readFiles([makeFile("excel.csv", winBytes)]);
  assert.equal(winRes.features[0].properties.nom, "Érable");

  // Erreurs CSV
  await assert.rejects(
    () => Couche.readFiles([makeFile("vide.csv", "a;b\n")]),
    (e) => e instanceof ErreurClaire && /CSV vide/.test(e.message),
  );
  await assert.rejects(
    () => Couche.readFiles([makeFile("sans_pos.csv", "nom;val\na;1\n")]),
    (e) => e instanceof ErreurClaire && /colonnes de position introuvables/.test(e.message),
  );
});

test("carte-styles.js : backgroundName et imageLayerShown", () => {
  for (const bg of BACKGROUNDS) assert.equal(backgroundName(bg), bg);
  assert.equal(backgroundName("osm"), "ofm");
  for (const unknown of ["pcrs", "", undefined, null]) assert.equal(backgroundName(unknown), "noms");

  const rasters = ["plan", "ortho", "express", "mnt", "mns", "mnh"];
  const shown = (bg, vectorPlan) => rasters.filter((id) => imageLayerShown(id, bg, vectorPlan));

  assert.deepEqual(shown("plan", false), ["plan"]);
  assert.deepEqual(shown("plan", true), []);
  assert.deepEqual(shown("noms", false), ["ortho"]);
  assert.deepEqual(shown("noms", true), ["ortho"]);
  assert.deepEqual(shown("express", false), ["ortho", "express"]);
  assert.deepEqual(shown("express", true), ["ortho", "express"]);
  assert.deepEqual(shown("ofm", false), []);
  assert.deepEqual(shown("ortho", true), ["ortho"]);
  assert.deepEqual(shown("mnt", false), ["mnt"]);
  assert.deepEqual(shown("mns", false), ["mns"]);
  assert.deepEqual(shown("mnh", false), ["mnh"]);
});

test("carte-styles.js : scaledSize sur nombres, stops et expressions MapLibre", () => {
  assert.equal(scaledSize(10, 1.5), 15);
  assert.equal(scaledSize(10), 10 * NAMES_SCALE);

  const stopsSpec = { base: 1.5, stops: [[10, 10], [16, 20]] };
  assert.deepEqual(scaledSize(stopsSpec, 1.5), { base: 1.5, stops: [[10, 15], [16, 30]] });
  assert.deepEqual(stopsSpec.stops, [[10, 10], [16, 20]]);

  assert.deepEqual(
    scaledSize(["interpolate", ["linear"], ["zoom"], 10, 12, 16, ["get", "sz"]], 1.5),
    ["interpolate", ["linear"], ["zoom"], 10, 18, 16, ["*", ["get", "sz"], 1.5]],
  );
  assert.deepEqual(
    scaledSize(["step", ["zoom"], 10, 12, 14, 15, ["get", "sz"]], 2),
    ["step", ["zoom"], 20, 12, 28, 15, ["*", ["get", "sz"], 2]],
  );
  assert.deepEqual(scaledSize(["get", "taille"], 1.5), ["*", ["get", "taille"], 1.5]);

  assert.equal(scaledSize(null, 1.5), null);
  assert.equal(scaledSize(undefined, 1.5), undefined);
  assert.equal(scaledSize("auto", 1.5), "auto");
});

test("carte-styles.js : wmts, kind, admin, routes et baseStyle", () => {
  const url = wmts("MA.COUCHE", "image/png");
  for (const part of ["SERVICE=WMTS", "LAYER=MA.COUCHE", "FORMAT=image/png", "{z}", "{y}", "{x}"]) {
    assert.ok(url.includes(part));
  }

  assert.deepEqual(kind("mesure", "visee"), ["in", ["get", "kind"], ["literal", ["mesure", "visee"]]]);

  assert.equal(adminDataset({ layer: "commune" }, ADMIN_NEAR_ZOOM - 1), "ADMINEXPRESS-COG-CARTO-PE.LATEST");
  assert.equal(adminDataset({ layer: "departement" }, ADMIN_NEAR_ZOOM - 1), "ADMINEXPRESS-COG-CARTO-PE.LATEST");
  assert.equal(adminDataset({ layer: "commune" }, ADMIN_NEAR_ZOOM), "ADMINEXPRESS-COG.LATEST");
  assert.equal(adminDataset({ layer: "epci" }, ADMIN_NEAR_ZOOM), "ADMINEXPRESS-COG-CARTO.LATEST");
  assert.equal(adminDataset({ layer: "departement" }, ADMIN_NEAR_ZOOM), "ADMINEXPRESS-COG-CARTO.LATEST");

  assert.deepEqual(
    adminWidth(ADMIN_LEVELS[0], 2),
    ["interpolate", ["linear"], ["zoom"], 5, 1.2 * 0.4 + 2 * 0.6, 10, 1.2 + 2],
  );
  assert.deepEqual(roadWidth(1.5), ["interpolate", ["linear"], ["zoom"], 8, 3, 12, 4, 19, 6]);
  assert.deepEqual(
    roadColor("cpx_numero"),
    ["match", ["slice", ["coalesce", ["get", "cpx_numero"], ""], 0, 1],
      ["A", "N"], "#e2001a", "D", "#ffd400", "M", "#00a3e0", ["C", "R"], "#ffffff", "#bdbdbd"],
  );

  const expressYear = EXPRESS_YEARS.at(-1);
  const s1 = baseStyle({
    tilesUrl: "https://ex/tiles/{z}/{x}/{y}.pbf",
    expressYear,
    background: "express",
    vectorPlan: true,
  });
  assert.deepEqual(s1.sources.panoramax.tiles, ["https://ex/tiles/{z}/{x}/{y}.pbf"]);
  assert.ok(s1.sources.express.tiles[0].includes(EXPRESS_LAYERS[expressYear]));
  for (const level of ADMIN_LEVELS) assert.ok(`admin-${level.id}` in s1.sources);
  for (const id of ["plan", "ortho", "express", "mnt", "mns", "mnh"]) {
    const layer = s1.layers.find((l) => l.id === id);
    assert.equal(layer?.layout.visibility, imageLayerShown(id, "express", true) ? "visible" : "none");
  }

  const s2 = baseStyle({
    tilesUrl: "https://ex/tiles/{z}/{x}/{y}.pbf",
    expressYear: EXPRESS_YEARS[0],
    background: "plan",
    vectorPlan: false,
  });
  assert.equal(s2.layers.find((l) => l.id === "plan")?.layout.visibility, "visible");
  assert.equal(s2.layers.find((l) => l.id === "ortho")?.layout.visibility, "none");
});

test("couche.js : validation des couleurs custom (anti-XSS)", () => {
  const payload = 'red"><img src=x onerror=alert(1)>';
  assert.equal(Couche.clair(payload), "#cfcfcf");
  assert.equal(Couche.clair(null), "#cfcfcf");
  assert.equal(Couche.clair("#123"), "#cfcfcf");

  // Unique
  const uniq = [{ properties: { nom: "A" } }];
  const legUniq = Couche.style(uniq, "", [], { tous: payload });
  assert.equal(legUniq[0].couleur, "#66cc66");
  assert.equal(uniq[0].properties._couleur, "#66cc66");
  assert.equal(Couche.style(uniq, "", [], { tous: 123 })[0].couleur, "#66cc66");
  assert.equal(Couche.style(uniq, "", [], null)[0].couleur, "#66cc66");

  // Catégories et propriétés héritées
  const cats = [{ properties: { k: "x" } }, { properties: { k: "" } }];
  const legCat = Couche.style(cats, "k", [], { "= x": "javascript:alert(1)", vide: "expression(alert(1))" });
  assert.match(legCat[0].couleur, /^#[0-9a-f]{6}$/i);
  assert.equal(legCat[0].couleur, "#e41a1c");
  assert.equal(legCat[1].couleur, "#9e9e9e");
  assert.equal(cats[0].properties._couleur, "#e41a1c");
  assert.equal(cats[1].properties._couleur, "#9e9e9e");

  // Dégradé
  const ramp = Array.from({ length: 11 }, (_, i) => ({ properties: { v: i } }));
  const legRamp = Couche.style(ramp, "v", [], { min: payload, max: "#gggggg" });
  assert.equal(legRamp[0].couleur, "#ffffb2");
  assert.equal(legRamp[1].couleur, "#bd0026");
  assert.ok(ramp.every((f) => /^#[0-9a-f]{6}$/i.test(f.properties._couleur)));
});

test("lieu : département et numéro de la route d'une section de PR", () => {
  assert.deepEqual(Lieu.routeOfSection("21-D974-U-23"), { dept: "21", numero: "D974" });
  assert.deepEqual(Lieu.routeOfSection("2A-D81-G-4"), { dept: "2A", numero: "D81" });
  assert.deepEqual(Lieu.routeOfSection("21-D103T-G-3"), { dept: "21", numero: "D103T" });
  assert.equal(Lieu.routeOfSection(""), null);
  assert.equal(Lieu.routeOfSection("D974"), null);
  assert.equal(Lieu.routeOfSection("21-D974-U"), null);
});

test("dessus-terrain.js : gardes sur listes vides, direction nulle et horizon d'incertitude", () => {
  assert.equal(zoneRect([]), null);
  assert.equal(sourceOf([0, 5], []), null);
  const pose = { heading: 90, height: 2, height_sigma: 0.05, sigma: 180 / Math.PI * (2 / 3), up: null };
  assert.deepEqual(view(0, 0, 0, pose), [90, 0]);
  const u = uncertainty([0, 3], [1, 3], pose, 0.02);
  assert.ok(Number.isFinite(u) && u >= 0);
});

test("couche.js : géométries aux coordonnées vides ignorées sans erreur", () => {
  const geo = JSON.stringify({
    type: "FeatureCollection",
    features: [
      { type: "Feature", properties: { nom: "vide" }, geometry: { type: "LineString", coordinates: [] } },
      { type: "Feature", properties: { nom: "vide2" }, geometry: { type: "Polygon", coordinates: [[]] } },
      { type: "Feature", properties: { nom: "ok" }, geometry: { type: "Point", coordinates: [5.0, 47.3] } },
    ],
  });
  const res = Couche.read(geo);
  assert.equal(res.features.length, 1);
  assert.equal(res.features[0].properties.nom, "ok");
});

test("nuage.js : separatorRuns ne fusionne pas à travers un trou sans points", () => {
  const cell = (x, kind) => ({ x, kind });
  // Trou d'une case d'enrobé contiguë : fusionné en une seule bande
  const contiguous = [cell(0.0, "autre"), cell(0.25, "enrobé"), cell(0.5, "autre")];
  assert.deepEqual(Nuage.separatorRuns(contiguous), [[-0.125, 0.625]]);

  // Trou spatial sans points (absence entre 0.0 et 0.75) : ne doit pas fusionner
  const gapped = [cell(0.0, "autre"), cell(0.75, "autre")];
  assert.deepEqual(Nuage.separatorRuns(gapped), [[-0.125, 0.125], [0.625, 0.875]]);

  // Case d'enrobé isolée suivie d'un vide spatial jusqu'à 1.0 : ne doit pas fusionner
  const gappedOverAsphalt = [cell(0.0, "autre"), cell(0.25, "enrobé"), cell(1.0, "autre")];
  assert.deepEqual(Nuage.separatorRuns(gappedOverAsphalt), [[-0.125, 0.125], [0.875, 1.125]]);
});

test("lieu.js, profil-long.js et fiche-pdf.js : boucle fermée, yAt et columnWidths", () => {
  // Lieu.lineLength sur polyligne bouclée (project().s rendait 0 au retour sur le départ)
  const loop = [[5.0, 47.0], [5.001, 47.0], [5.001, 47.001], [5.0, 47.0]];
  assert.equal(Lieu.project(loop, ...loop[loop.length - 1]).s, 0);
  assert.ok(Lieu.lineLength(loop) > 250);
  assert.equal(Lieu.lineLength([[5.0, 47.0]]), 0);

  // yAt en débordement à gauche, au milieu et à droite
  const pts = [[10, 2], [20, 6]];
  assert.equal(yAt(pts, 0), 2);
  assert.equal(yAt(pts, 15), 4);
  assert.equal(yAt(pts, 50), 6);

  // FichePdf.columnWidths sans NaN ni colonne négative
  const overFixed = FichePdf.columnWidths([40, 40, 20], [40, 40, 10], [true, true, false], 60);
  assert.ok(overFixed.every((w) => Number.isFinite(w) && w > 0));
  assert.ok(Math.abs(overFixed.reduce((a, b) => a + b, 0) - 60) < 1e-9);

  const equalNaturalMin = FichePdf.columnWidths([40, 30], [40, 30], [false, false], 65);
  assert.ok(equalNaturalMin.every((w) => Number.isFinite(w) && w > 0));

  const zeroFlex = FichePdf.columnWidths([0, 0], [0, 0], [false, false], 100);
  assert.deepEqual(zeroFlex, [50, 50]);
});
