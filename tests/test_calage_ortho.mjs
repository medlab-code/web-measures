// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Tests unitaires des fonctions géométriques du calage sur l'orthophoto (src/calage-ortho.js).

import assert from "node:assert/strict";
import {
  bendRails,
  clampAngle,
  fitTrajectoryCurvature,
  pitchDeltaFromDrag,
  railCurve,
  railPoints,
  rollDeltaFromDrag,
  rotateAxis,
} from "../src/calage-ortho.js";

// fitTrajectoryCurvature : trop peu de points ou étendue < 10 m -> 0
assert.equal(fitTrajectoryCurvature([]), 0);
assert.equal(fitTrajectoryCurvature([[0, 0], [12, 0.5]]), 0);
assert.equal(fitTrajectoryCurvature([[-4, 0.1], [0, 0], [4, 0.1]]), 0);

// fitTrajectoryCurvature : ligne droite -> 0
assert.equal(fitTrajectoryCurvature([[-15, 0], [-5, 0], [0, 0], [5, 0], [15, 0]]), 0);

// fitTrajectoryCurvature : parabole connue s = 0,5 * c * a²
{
  const cTrue = 0.004;
  const pts = [-15, -10, -5, 0, 5, 10, 15].map((a) => [a, 0.5 * cTrue * a * a]);
  const cFit = fitTrajectoryCurvature(pts);
  assert.ok(Math.abs(cFit - cTrue) < 1e-12, `courbure attendue ${cTrue}, obtenue ${cFit}`);
}

// fitTrajectoryCurvature : bornes ±0,02
{
  const ptsPos = [-10, 0, 10].map((a) => [a, 0.5 * 0.08 * a * a]);
  assert.equal(fitTrajectoryCurvature(ptsPos), 0.02);
  const ptsNeg = [-10, 0, 10].map((a) => [a, 0.5 * -0.08 * a * a]);
  assert.equal(fitTrajectoryCurvature(ptsNeg), -0.02);
}

// railCurve et railPoints
assert.equal(railCurve(-5, 0.002, 10), -4.9);
{
  const pts = railPoints(1.5, 0, 10, 5);
  assert.deepEqual(pts, [[-10, 1.5], [-5, 1.5], [0, 1.5], [5, 1.5], [10, 1.5]]);
}

// bendRails : largeur conservée, s(0) suit deltaS, extrémités ±25 m conservées
{
  const initial = { sLeft: -5.0, sRight: 1.5, curvature: 0.001 };
  const w0 = initial.sRight - initial.sLeft;
  const endLeft0 = railCurve(initial.sLeft, initial.curvature, 25);
  const endRight0 = railCurve(initial.sRight, initial.curvature, -25);

  const bent = bendRails(initial, 1.2, 25);
  assert.ok(Math.abs((bent.sRight - bent.sLeft) - w0) < 1e-12, "la largeur doit être strictement conservée");
  assert.ok(Math.abs((bent.sRight - initial.sRight) - 1.2) < 1e-12, "s(0) doit suivre deltaS");
  assert.ok(Math.abs(railCurve(bent.sLeft, bent.curvature, 25) - endLeft0) < 1e-12, "extrémité gauche fixe à ±25 m");
  assert.ok(Math.abs(railCurve(bent.sRight, bent.curvature, -25) - endRight0) < 1e-12, "extrémité droite fixe à ±25 m");
}

// bendRails : bornage de la courbure à ±0,025 tout en conservant largeur et extrémités
{
  const initial = { sLeft: -5.0, sRight: 1.5, curvature: 0 };
  const bentNeg = bendRails(initial, 20, 25);
  assert.equal(bentNeg.curvature, -0.025);
  assert.ok(Math.abs((bentNeg.sRight - bentNeg.sLeft) - 6.5) < 1e-12);
  assert.ok(Math.abs(railCurve(bentNeg.sRight, bentNeg.curvature, 25) - 1.5) < 1e-12);

  const bentPos = bendRails(initial, -20, 25);
  assert.equal(bentPos.curvature, 0.025);
  assert.ok(Math.abs((bentPos.sRight - bentPos.sLeft) - 6.5) < 1e-12);
  assert.ok(Math.abs(railCurve(bentPos.sLeft, bentPos.curvature, -25) - -5.0) < 1e-12);
}

// rollDeltaFromDrag : signe exact et ordre de grandeur (~+1° pour Δs = -0,25 m à s = -5 m, H = 2 m)
{
  const dRoll = rollDeltaFromDrag(-0.25, -5, 2);
  assert.ok(dRoll > 0, `roulis attendu > 0, obtenu ${dRoll}`);
  assert.ok(Math.abs(dRoll - 0.988) < 0.02, `ordre de grandeur ~+1° attendu, obtenu ${dRoll}`);
  assert.ok(rollDeltaFromDrag(0.25, 5, 2) < 0, "tirer le bord droit vers la droite doit diminuer le roulis");
}

// pitchDeltaFromDrag : signe exact et ordre de grandeur (~+1° pour Δs = -0,44 m à s = -5 m, a = 10 m, H = 2 m)
{
  const dPitch = pitchDeltaFromDrag(-0.44, 10, -5, 2);
  assert.ok(dPitch > 0, `tangage attendu > 0, obtenu ${dPitch}`);
  assert.ok(Math.abs(dPitch - 1.008) < 0.02, `ordre de grandeur ~+1° attendu, obtenu ${dPitch}`);
  assert.equal(pitchDeltaFromDrag(0.5, 0, -5, 2), 0);
  assert.equal(pitchDeltaFromDrag(0.5, 10, 0, 2), 0);
}

// clampAngle : bornes ±3° et arrondi à 0,01°
assert.equal(clampAngle(1.234), 1.23);
assert.equal(clampAngle(-1.236), -1.24);
assert.equal(clampAngle(3.8), 3);
assert.equal(clampAngle(-4.2), -3);
assert.equal(clampAngle(2.8, 2.5), 2.5);
assert.equal(clampAngle(-0.001), 0);
assert.equal(Object.is(clampAngle(-0.001), -0), false);

// rotateAxis : rotation horaire autour du nord ([0, 1] tourné de +90° -> [1, 0])
{
  const [e, n] = rotateAxis([0, 1], Math.PI / 2);
  assert.ok(Math.abs(e - 1) < 1e-12 && Math.abs(n) < 1e-12, `attendu [1, 0], obtenu [${e}, ${n}]`);
  const [e2, n2] = rotateAxis([0, 1], -Math.PI / 6);
  assert.ok(Math.abs(e2 - (-0.5)) < 1e-12 && Math.abs(n2 - Math.sqrt(3) / 2) < 1e-12);
}

console.log("Tous les tests calage-ortho ont réussi.");
