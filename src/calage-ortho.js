// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Calage visuel de la vue Bird Eye sur l'orthophoto (en deux étapes) :
// 1. Placer deux lignes guides (rail gauche rouge, rail droit jaune) sur les bords de la route de l'orthophoto.
// 2. Aligner le bord le plus éloigné de la vue Bird Eye sur son rail (roulis, puis tangage si non verrouillé).

const SOURCE_ID = "calage-ortho-guides";
const LAYER_AXIS = "calage-ortho-axe";
const LAYER_LEFT = "calage-ortho-gauche";
const LAYER_RIGHT = "calage-ortho-droite";
const IMAGE_LAYER_ID = "dessus-image";

const HEADING_HANDLE_A = 18;  // m : position longitudinale de la poignée d'orientation en étape 1 (+18 m)
const RAIL_HIT_PX = 9;  // px : marge de saisie directe autour des lignes rouge et jaune en étape 1
const PITCH_HANDLE_A = 10;  // m : position longitudinale de la poignée de tangage en étape 2 (+10 m)
const RAIL_HALF_LEN = 32;  // m : demi-longueur des rails dessinés
const RAIL_STEP = 2;  // m : pas d'échantillonnage des rails
const BEND_REF_LEN = 25;  // m : distance longitudinale des points fixes lors du cintrage des rails
const HEADING_LIMIT_RAD = Math.PI / 2;  // rad (±90°) : rotation max des rails en étape 1
const WHEEL_HEADING_STEP_RAD = (0.1 * Math.PI) / 180;  // rad (±0,1° par cran de molette sur l'orientation)
const OPACITY_STEP1 = 0.80;
const OPACITY_STEP1_BLINK = 0.45;
const OPACITY_STEP2 = 1.0;
const OPACITY_STEP2_BLINK = 0.50;
const STEP2_DRAG_GAIN = 0.25;  // démultiplication du glisser en étape 2 (4× plus fin)
const WHEEL_ANGLE_STEP = 0.05;  // degrés par cran de molette sur une poignée d'étape 2
const WHEEL_NOTCH = 100;  // px équivalents pour un cran (comme les réglettes de src/dessus.js)
const WHEEL_IDLE_MS = 250;  // ms sans cran avant le rendu net

/**
 * Ajuste la courbure quadratique s(a) ≈ 0,5 × c × a² par moindres carrés
 * à partir de points [a, s] (m le long et à droite de l'axe de la route).
 */
function fitTrajectoryCurvature(points) {
  if (!Array.isArray(points) || points.length < 3) return 0;
  let count = 0;
  let minA = Infinity;
  let maxA = -Infinity;
  let num = 0;
  let den = 0;
  for (const pt of points) {
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const [a, s] = pt;
    if (!Number.isFinite(a) || !Number.isFinite(s)) continue;
    count++;
    if (a < minA) minA = a;
    if (a > maxA) maxA = a;
    const a2 = a * a;
    num += a2 * s;
    den += a2 * a2;
  }
  if (count < 3 || maxA - minA < 10 || den <= 1e-6) return 0;
  const c = (2 * num) / den;
  return Math.max(-0.02, Math.min(0.02, c)) || 0;
}

/** Position latérale (m) d'un rail à l'abscisse longitudinale a (m). */
function railCurve(s0, curvature, a) {
  return s0 + 0.5 * curvature * a * a;
}

/** Génère les points [a, s] d'un rail de -halfLen à +halfLen par pas de step. */
function railPoints(s0, curvature, halfLen = RAIL_HALF_LEN, step = RAIL_STEP) {
  const pts = [];
  for (let a = -halfLen; a <= halfLen + 1e-9; a += step) {
    pts.push([a, railCurve(s0, curvature, a)]);
  }
  return pts;
}

/**
 * Courbe les deux rails concentriquement en décalant le centre (a = 0) de deltaS
 * tout en gardant les extrémités à a = ±refLen fixes et la largeur inchangée.
 */
function bendRails({ sLeft, sRight, curvature }, deltaS, refLen = BEND_REF_LEN) {
  const r2 = refLen * refLen;
  const raw = curvature - (2 * deltaS) / r2;
  const newCurvature = Math.max(-0.025, Math.min(0.025, raw)) || 0;
  const actualDeltaS = ((curvature - newCurvature) * r2) / 2;
  return {
    sLeft: sLeft + actualDeltaS,
    sRight: sRight + actualDeltaS,
    curvature: newCurvature,
  };
}

/**
 * Accroissement de roulis (degrés) correspondant à un glissement latéral deltaS (m)
 * du bord situé à sFar (m) pour une caméra à hauteur height (m).
 */
function rollDeltaFromDrag(deltaS, sFar, height) {
  if (!Number.isFinite(deltaS) || !Number.isFinite(sFar) || !Number.isFinite(height) || Math.abs(height) < 1e-6) {
    return 0;
  }
  const denom = height + (sFar * sFar) / height;
  if (!Number.isFinite(denom) || Math.abs(denom) < 1e-6) return 0;
  const rad = -deltaS / denom;
  return (rad * 180) / Math.PI;
}

/**
 * Accroissement de tangage (degrés) correspondant à un glissement latéral deltaS (m)
 * de la poignée située en (aHandle, sFar) pour une caméra à hauteur height (m).
 */
function pitchDeltaFromDrag(deltaS, aHandle, sFar, height) {
  if (!Number.isFinite(deltaS) || !Number.isFinite(aHandle) || !Number.isFinite(sFar) || !Number.isFinite(height)) {
    return 0;
  }
  const denom = aHandle * sFar;
  if (Math.abs(denom) < 1e-3) return 0;
  const rad = (deltaS * height) / denom;
  return (rad * 180) / Math.PI;
}

/** Borne un angle dans [-limit, limit] et l'arrondit au centième de degré. */
function clampAngle(value, limit = 3) {
  const clamped = Math.max(-limit, Math.min(limit, value));
  return Math.round(clamped * 100) / 100 || 0;
}

/** Tourne un axe unitaire [est, nord] dans le sens horaire (vers la droite) de angleRad radians. */
function rotateAxis(baseAxis, angleRad) {
  const [ae, an] = baseAxis;
  const c = Math.cos(angleRad);
  const s = Math.sin(angleRad);
  const e = ae * c + an * s;
  const n = an * c - ae * s;
  const len = Math.hypot(e, n) || 1;
  return [e / len, n / len];
}

/** Ramène un écart d'angle en radians dans ]-π, π]. */
function wrapAngleRad(rad) {
  let a = rad % (2 * Math.PI);
  if (a <= -Math.PI) a += 2 * Math.PI;
  if (a > Math.PI) a -= 2 * Math.PI;
  return a;
}

const SVG_CAP = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>';
const SVG_COURBE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 4c6 4 6 12 0 16"/><path d="M15 4c6 4 6 12 0 16"/></svg>';
const SVG_ROULIS = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M9 8l-4 4 4 4M15 8l4 4-4 4"/></svg>';
const SVG_TANGAGE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 18L10 6M20 18L14 6"/><path d="M7 12h10"/></svg>';

const fmtNumber = (v, digits = 2) => v.toFixed(digits).replace(".", ",");
const fmtSignedDeg = (v) => `${v > 0 ? "+" : ""}${fmtNumber(v, 2)}°`;

const CalageOrtho = (() => {
  let bar = null;
  let callbacks = null;
  let isActive = false;
  let step = 1;
  let ctx = null;
  let saved = null;
  let baseAxis = [0, 1];
  let axisAngle = 0;
  let axis = [0, 1];
  let right = [1, 0];
  let curvature = 0;
  let sLeft = -5.0;
  let sRight = 1.5;
  let curRoll = 0;
  let curPitch = 0;
  let curManualPitch;
  let curPitchForced = false;
  let keepAutoPitch = false;
  let blinking = false;
  let dragPanDisabled = false;
  let dragState = null;
  let hoveredRail = null;
  let rafId = 0;
  let moveRafId = 0;
  let pendingMoveEvent = null;
  let wheelTimer = 0;
  let markers = {};
  let mapCanvas = null;
  let activeDoc = null;
  let activeWin = null;
  let infoEl = null;
  let blinkBtn = null;

  const isPitchLocked = () => Boolean(ctx?.autoPitch && keepAutoPitch);
  const sFarOf = () => (Math.abs(sLeft) >= Math.abs(sRight) ? sLeft : sRight);

  function currentOpacity() {
    if (step === 1) return blinking ? OPACITY_STEP1_BLINK : OPACITY_STEP1;
    return blinking ? OPACITY_STEP2_BLINK : OPACITY_STEP2;
  }

  function applyOpacity() {
    if (ctx?.map?.getLayer(IMAGE_LAYER_ID)) {
      ctx.map.setPaintProperty(IMAGE_LAYER_ID, "raster-opacity", currentOpacity());
    }
  }

  function asToLonLat(a, s) {
    const east = ctx.shift[0] + a * axis[0] + s * right[0];
    const north = ctx.shift[1] + a * axis[1] + s * right[1];
    return ctx.toLonLat(east, north, ctx.pose);
  }

  function pointerToLocal(event) {
    const rect = ctx.map.getCanvas().getBoundingClientRect();
    const lngLat = ctx.map.unproject([event.clientX - rect.left, event.clientY - rect.top]);
    const [east, north] = ctx.toLocal(lngLat.lng, lngLat.lat, ctx.pose);
    return [east - ctx.shift[0], north - ctx.shift[1]];
  }

  function pointerToAS(event) {
    const [rx, ry] = pointerToLocal(event);
    return [rx * axis[0] + ry * axis[1], rx * right[0] + ry * right[1]];
  }

  function applyAxisAngle(rad) {
    axisAngle = Math.max(-HEADING_LIMIT_RAD, Math.min(HEADING_LIMIT_RAD, rad)) || 0;
    axis = rotateAxis(baseAxis, axisAngle);
    right = [axis[1], -axis[0]];
  }

  function guidesGeoJSON() {
    const leftCoords = railPoints(sLeft, curvature, RAIL_HALF_LEN, RAIL_STEP).map(([a, s]) => asToLonLat(a, s));
    const rightCoords = railPoints(sRight, curvature, RAIL_HALF_LEN, RAIL_STEP).map(([a, s]) => asToLonLat(a, s));
    const axisCoords = [asToLonLat(0, sLeft - 2), asToLonLat(0, sRight + 2)];
    return {
      type: "FeatureCollection",
      features: [
        { type: "Feature", properties: { role: "left" }, geometry: { type: "LineString", coordinates: leftCoords } },
        { type: "Feature", properties: { role: "right" }, geometry: { type: "LineString", coordinates: rightCoords } },
        { type: "Feature", properties: { role: "axis" }, geometry: { type: "LineString", coordinates: axisCoords } },
      ],
    };
  }

  function ensureLayers() {
    if (!ctx?.map) return;
    if (!ctx.map.getSource(SOURCE_ID)) {
      ctx.map.addSource(SOURCE_ID, { type: "geojson", data: guidesGeoJSON() });
      ctx.map.addLayer({
        id: LAYER_AXIS,
        type: "line",
        source: SOURCE_ID,
        filter: ["==", ["get", "role"], "axis"],
        paint: { "line-color": "#2979ff", "line-width": 2 },
      });
      ctx.map.addLayer({
        id: LAYER_LEFT,
        type: "line",
        source: SOURCE_ID,
        filter: ["==", ["get", "role"], "left"],
        paint: { "line-color": "#e53935", "line-width": 2.5, "line-dasharray": [4, 3] },
      });
      ctx.map.addLayer({
        id: LAYER_RIGHT,
        type: "line",
        source: SOURCE_ID,
        filter: ["==", ["get", "role"], "right"],
        paint: { "line-color": "#ffd600", "line-width": 2.5, "line-dasharray": [4, 3] },
      });
    }
  }

  function syncLayers() {
    if (!ctx?.map) return;
    const src = ctx.map.getSource(SOURCE_ID);
    if (src) src.setData(guidesGeoJSON());
    const dash = step === 1 ? [4, 3] : null;
    if (ctx.map.getLayer(LAYER_LEFT)) ctx.map.setPaintProperty(LAYER_LEFT, "line-dasharray", dash);
    if (ctx.map.getLayer(LAYER_RIGHT)) ctx.map.setPaintProperty(LAYER_RIGHT, "line-dasharray", dash);
  }

  function removeLayers() {
    if (!ctx?.map) return;
    for (const id of [LAYER_RIGHT, LAYER_LEFT, LAYER_AXIS]) {
      if (ctx.map.getLayer(id)) ctx.map.removeLayer(id);
    }
    if (ctx.map.getSource(SOURCE_ID)) ctx.map.removeSource(SOURCE_ID);
  }

  function clearMarkers() {
    for (const m of Object.values(markers)) m.remove();
    markers = {};
  }

  function makeHandleElement(className, label, svg = "") {
    const el = activeDoc.createElement("button");
    el.type = "button";
    el.className = `calage-poignee ${className}`;
    el.title = label;
    el.setAttribute("aria-label", label);
    if (svg) el.innerHTML = svg;
    return el;
  }

  function startDrag(kind, event) {
    if (event.button !== undefined && event.button !== 0) return;
    if (kind === "pitch" && isPitchLocked()) return;
    event.preventDefault();
    event.stopPropagation();
    if (!dragPanDisabled) {
      ctx.map.dragPan.disable();
      dragPanDisabled = true;
    }
    const [rx, ry] = pointerToLocal(event);
    const startS = rx * right[0] + ry * right[1];
    dragState = {
      kind,
      startS,
      startBearing: Math.atan2(rx, ry),
      startAxisAngle: axisAngle,
      startLeft: sLeft,
      startRight: sRight,
      startCurvature: curvature,
      startRoll: curRoll,
      startPitch: curPitch,
      sFar: sFarOf(),
    };
    if (kind === "pitch") {
      curPitchForced = true;
      curManualPitch = curPitch;
    }
  }

  function setHoveredRail(role) {
    if (hoveredRail === role) return;
    hoveredRail = role;
    if (mapCanvas) mapCanvas.style.cursor = role ? "ew-resize" : "";
    if (ctx?.map?.getLayer(LAYER_LEFT)) ctx.map.setPaintProperty(LAYER_LEFT, "line-width", role === "left" ? 4.5 : 2.5);
    if (ctx?.map?.getLayer(LAYER_RIGHT)) ctx.map.setPaintProperty(LAYER_RIGHT, "line-width", role === "right" ? 4.5 : 2.5);
  }

  function hitRailAt(event) {
    if (!ctx?.map || !mapCanvas || step !== 1) return null;
    const layers = [LAYER_LEFT, LAYER_RIGHT].filter((id) => ctx.map.getLayer(id));
    if (!layers.length) return null;
    const rect = mapCanvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    if (x < 0 || y < 0 || x > rect.width || y > rect.height) return null;
    const hits = ctx.map.queryRenderedFeatures(
      [[x - RAIL_HIT_PX, y - RAIL_HIT_PX], [x + RAIL_HIT_PX, y + RAIL_HIT_PX]],
      { layers },
    );
    const role = hits[0]?.properties?.role;
    return role === "left" || role === "right" ? role : null;
  }

  function onCanvasPointerDown(event) {
    if (!isActive || step !== 1 || dragState || event.button !== 0) return;
    const role = hitRailAt(event);
    if (!role) return;
    setHoveredRail(role);
    startDrag(role, event);
  }

  function rebuildHandles() {
    clearMarkers();
    if (step === 1) {
      const bendEl = makeHandleElement("calage-poignee-courbe", "Glisser pour courber les deux lignes parallèles", SVG_COURBE);
      const headingEl = makeHandleElement(
        "calage-poignee-cap",
        "Glisser (ou molette : ±0,1°) pour orienter les deux lignes parallèlement à la route",
        SVG_CAP,
      );

      bendEl.addEventListener("pointerdown", (e) => startDrag("bend", e));
      headingEl.addEventListener("pointerdown", (e) => startDrag("heading", e));
      attachHeadingWheel(headingEl);

      const sMid = (sLeft + sRight) / 2;
      markers.bend = new maplibregl.Marker({ element: bendEl }).setLngLat(asToLonLat(0, railCurve(sRight, curvature, 0))).addTo(ctx.map);
      markers.heading = new maplibregl.Marker({ element: headingEl }).setLngLat(asToLonLat(HEADING_HANDLE_A, railCurve(sMid, curvature, HEADING_HANDLE_A))).addTo(ctx.map);
      return;
    }

    const sFar = sFarOf();
    const rollEl = makeHandleElement("calage-poignee-roulis", "Glisser en travers pour ajuster le roulis (molette : ±0,05° par cran)", SVG_ROULIS);
    const pitchEl = makeHandleElement("calage-poignee-tangage", "Glisser en travers pour ajuster le tangage (molette : ±0,05° par cran)", SVG_TANGAGE);
    if (isPitchLocked()) pitchEl.classList.add("desactivee");

    rollEl.addEventListener("pointerdown", (e) => startDrag("roll", e));
    pitchEl.addEventListener("pointerdown", (e) => startDrag("pitch", e));
    attachHandleWheel(rollEl, "roll");
    attachHandleWheel(pitchEl, "pitch");

    markers.roll = new maplibregl.Marker({ element: rollEl }).setLngLat(asToLonLat(0, railCurve(sFar, curvature, 0))).addTo(ctx.map);
    markers.pitch = new maplibregl.Marker({ element: pitchEl }).setLngLat(asToLonLat(PITCH_HANDLE_A, railCurve(sFar, curvature, PITCH_HANDLE_A))).addTo(ctx.map);
  }

  /** Réglage fin de l'orientation des rails à la molette (±0,1° par cran) en étape 1. */
  function attachHeadingWheel(el) {
    let sum = 0;
    el.addEventListener("wheel", (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (!isActive || step !== 1) return;
      sum += event.deltaY * (event.deltaMode === 1 ? 100 : event.deltaMode === 2 ? 800 : 1);
      const clicks = Math.trunc(-sum / WHEEL_NOTCH);
      if (!clicks) return;
      sum += clicks * WHEEL_NOTCH;
      applyAxisAngle(axisAngle + clicks * WHEEL_HEADING_STEP_RAD);
      syncLayers();
      syncHandlePositions();
      updateBarInfo();
    }, { passive: false });
  }

  /** Réglage fin à la molette (±0,05° par cran) directement sur les poignées roulis et tangage. */
  function attachHandleWheel(el, kind) {
    let sum = 0;
    el.addEventListener("wheel", (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (!isActive || step !== 2) return;
      if (kind === "pitch" && isPitchLocked()) return;
      sum += event.deltaY * (event.deltaMode === 1 ? 100 : event.deltaMode === 2 ? 800 : 1);
      const clicks = Math.trunc(-sum / WHEEL_NOTCH);
      if (!clicks) return;
      sum += clicks * WHEEL_NOTCH;
      const delta = clicks * WHEEL_ANGLE_STEP;
      if (kind === "roll") {
        curRoll = clampAngle(curRoll + delta, ctx.limit);
      } else {
        curPitchForced = true;
        curPitch = clampAngle(curPitch + delta, ctx.limit);
        curManualPitch = curPitch;
      }
      updateBarInfo();
      schedulePreview();
      if (activeWin) {
        activeWin.clearTimeout(wheelTimer);
        wheelTimer = activeWin.setTimeout(() => {
          wheelTimer = 0;
          if (isActive) previewNow(false);
        }, WHEEL_IDLE_MS);
      }
    }, { passive: false });
  }

  function syncHandlePositions() {
    if (step === 1) {
      const sMid = (sLeft + sRight) / 2;
      markers.bend?.setLngLat(asToLonLat(0, railCurve(sRight, curvature, 0)));
      markers.heading?.setLngLat(asToLonLat(HEADING_HANDLE_A, railCurve(sMid, curvature, HEADING_HANDLE_A)));
    } else {
      const sFar = sFarOf();
      markers.roll?.setLngLat(asToLonLat(0, railCurve(sFar, curvature, 0)));
      markers.pitch?.setLngLat(asToLonLat(PITCH_HANDLE_A, railCurve(sFar, curvature, PITCH_HANDLE_A)));
      if (markers.pitch) {
        markers.pitch.getElement().classList.toggle("desactivee", isPitchLocked());
      }
    }
  }

  function updateBarInfo() {
    if (!infoEl) return;
    const width = fmtNumber(sRight - sLeft, 2);
    if (step === 1) {
      const rotDeg = (axisAngle * 180) / Math.PI;
      const rotNote = Math.abs(rotDeg) >= 0.05 ? ` · Cap ${fmtSignedDeg(rotDeg)}` : "";
      infoEl.textContent = `Largeur : ${width} m${rotNote}`;
    } else {
      const autoNote = isPitchLocked() ? " (auto)" : "";
      infoEl.textContent = `Largeur : ${width} m · Roulis ${fmtSignedDeg(curRoll)} · Tangage ${fmtSignedDeg(curPitch)}${autoNote}`;
    }
  }

  function makeButton(label, className, onClick, title = "") {
    const btn = activeDoc.createElement("button");
    btn.type = "button";
    if (className) btn.className = className;
    btn.textContent = label;
    if (title) btn.title = title;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function setBlink(on) {
    if (blinking === on) return;
    blinking = on;
    blinkBtn?.classList.toggle("actif", blinking);
    applyOpacity();
  }

  function buildBlinkButton() {
    const btn = activeDoc.createElement("button");
    btn.type = "button";
    btn.className = "calage-ortho-cligner";
    btn.textContent = "Cligner (Espace)";
    btn.title = "Maintenir appuyé (ou touche Espace) pour comparer avec la vue pleine ou transparente";
    btn.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      setBlink(true);
    });
    for (const ev of ["pointerup", "pointercancel", "pointerleave"]) {
      btn.addEventListener(ev, () => setBlink(false));
    }
    blinkBtn = btn;
    return btn;
  }

  function previewNow(fast = false) {
    callbacks.onPreview({
      rollOffset: curRoll,
      pitchOffset: curPitch,
      manualPitch: curManualPitch,
      pitchForced: curPitchForced,
      opacity: currentOpacity(),
      fast,
    });
  }

  function schedulePreview() {
    if (rafId || !activeWin) return;
    rafId = activeWin.requestAnimationFrame(() => {
      rafId = 0;
      if (!isActive) return;
      previewNow(true);
    });
  }

  function renderBar() {
    if (!bar) return;
    bar.replaceChildren();
    bar.hidden = false;

    const head = activeDoc.createElement("div");
    head.className = "calage-ortho-entete";
    const title = activeDoc.createElement("span");
    title.className = "calage-ortho-etape";
    title.textContent = step === 1
      ? "1/2 · Glissez les lignes rouge et jaune sur les bords de la route (orthophoto)"
      : "2/2 · Alignez la photo sur les deux lignes";
    infoEl = activeDoc.createElement("span");
    infoEl.className = "calage-ortho-infos";
    head.append(title, infoEl);
    bar.append(head);

    if (step === 2) {
      const centered = Math.abs(Math.abs(sLeft) - Math.abs(sRight)) < 0.8;
      if (centered || ctx.autoPitch) {
        const options = activeDoc.createElement("div");
        options.className = "calage-ortho-options";
        if (centered) {
          const note = activeDoc.createElement("span");
          note.className = "calage-ortho-note";
          note.textContent = "Véhicule centré : le roulis déplace les deux bords ensemble";
          options.append(note);
        }
        if (ctx.autoPitch) {
          const label = activeDoc.createElement("label");
          label.className = "calage-ortho-auto";
          const cb = activeDoc.createElement("input");
          cb.type = "checkbox";
          cb.className = "interrupteur";
          cb.checked = keepAutoPitch;
          cb.addEventListener("change", () => {
            keepAutoPitch = cb.checked;
            if (keepAutoPitch) {
              curPitchForced = false;
              curManualPitch = undefined;
              curPitch = ctx.autoPitch.pitch;
            } else {
              curPitchForced = true;
              curManualPitch = curPitch;
            }
            syncHandlePositions();
            updateBarInfo();
            previewNow(false);
          });
          label.append(cb, " Conserver le tangage auto");
          options.append(label);
        }
        bar.append(options);
      }
    }

    const sep = () => Object.assign(activeDoc.createElement("span"), { className: "separateur" });
    const actions = activeDoc.createElement("div");
    actions.className = "calage-ortho-actions";
    if (step === 1) {
      actions.append(
        buildBlinkButton(),
        sep(),
        makeButton("Étape suivante →", "principal", () => goToStep(2)),
        makeButton("Annuler", "", () => close(false)),
      );
    } else {
      actions.append(
        makeButton("← Lignes", "", () => goToStep(1)),
        buildBlinkButton(),
        makeButton("Réinitialiser", "", () => {
          curRoll = 0;
          curPitchForced = false;
          curManualPitch = undefined;
          keepAutoPitch = Boolean(ctx.autoPitch);
          curPitch = ctx.autoPitch ? ctx.autoPitch.pitch : (ctx.pose?.pitch_default ?? 0);
          renderBar();
          syncHandlePositions();
          previewNow(false);
        }),
        sep(),
        makeButton("Valider", "principal", () => close(true)),
        makeButton("Annuler", "", () => close(false)),
      );
    }
    bar.append(actions);
    updateBarInfo();
  }

  function goToStep(nextStep) {
    if (!isActive || step === nextStep) return;
    setHoveredRail(null);
    step = nextStep;
    blinking = false;
    syncLayers();
    rebuildHandles();
    renderBar();
    previewNow(false);
  }

  function applyPointerMove(event) {
    if (!isActive) return;
    if (!dragState) {
      if (step === 1) setHoveredRail(event.target === mapCanvas ? hitRailAt(event) : null);
      return;
    }
    const { kind } = dragState;
    if (kind === "heading") {
      const [rx, ry] = pointerToLocal(event);
      if (Math.hypot(rx, ry) < 1) return;
      const deltaAngle = wrapAngleRad(Math.atan2(rx, ry) - dragState.startBearing);
      applyAxisAngle(dragState.startAxisAngle + deltaAngle);
      syncLayers();
      syncHandlePositions();
      updateBarInfo();
      return;
    }
    const [, curS] = pointerToAS(event);
    const deltaS = curS - dragState.startS;
    if (kind === "left") {
      sLeft = Math.max(dragState.startRight - 16, Math.min(dragState.startRight - 1.5, dragState.startLeft + deltaS));
      syncLayers();
      syncHandlePositions();
      updateBarInfo();
    } else if (kind === "right") {
      sRight = Math.min(dragState.startLeft + 16, Math.max(dragState.startLeft + 1.5, dragState.startRight + deltaS));
      syncLayers();
      syncHandlePositions();
      updateBarInfo();
    } else if (kind === "bend") {
      const next = bendRails(
        { sLeft: dragState.startLeft, sRight: dragState.startRight, curvature: dragState.startCurvature },
        deltaS,
        BEND_REF_LEN,
      );
      sLeft = next.sLeft;
      sRight = next.sRight;
      curvature = next.curvature;
      syncLayers();
      syncHandlePositions();
      updateBarInfo();
    } else if (kind === "roll") {
      const scaled = deltaS * STEP2_DRAG_GAIN;
      curRoll = clampAngle(dragState.startRoll + rollDeltaFromDrag(scaled, dragState.sFar, ctx.height), ctx.limit);
      markers.roll?.setLngLat(asToLonLat(0, railCurve(dragState.sFar, curvature, 0) + scaled));
      updateBarInfo();
      schedulePreview();
    } else if (kind === "pitch") {
      const scaled = deltaS * STEP2_DRAG_GAIN;
      curPitchForced = true;
      curPitch = clampAngle(
        dragState.startPitch + pitchDeltaFromDrag(scaled, PITCH_HANDLE_A, dragState.sFar, ctx.height),
        ctx.limit,
      );
      curManualPitch = curPitch;
      markers.pitch?.setLngLat(asToLonLat(PITCH_HANDLE_A, railCurve(dragState.sFar, curvature, PITCH_HANDLE_A) + scaled));
      updateBarInfo();
      schedulePreview();
    }
  }

  function onPointerMove(event) {
    if (!isActive) return;
    pendingMoveEvent = event;
    if (moveRafId || !activeWin) return;
    moveRafId = activeWin.requestAnimationFrame(() => {
      moveRafId = 0;
      const ev = pendingMoveEvent;
      pendingMoveEvent = null;
      if (ev && isActive) applyPointerMove(ev);
    });
  }

  function onPointerUp() {
    if (!isActive || !dragState) return;
    const { kind } = dragState;
    dragState = null;
    if (dragPanDisabled) {
      ctx.map.dragPan.enable();
      dragPanDisabled = false;
    }
    if (rafId && activeWin) {
      activeWin.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (moveRafId && activeWin) {
      activeWin.cancelAnimationFrame(moveRafId);
      moveRafId = 0;
      pendingMoveEvent = null;
    }
    if (wheelTimer && activeWin) {
      activeWin.clearTimeout(wheelTimer);
      wheelTimer = 0;
    }
    if (kind === "roll" || kind === "pitch") {
      syncHandlePositions();
      previewNow(false);
    } else if (kind === "left" || kind === "right") {
      setHoveredRail(null);
    }
  }

  function onKeyDown(event) {
    if (!isActive) return;
    const target = event.target;
    const isTextInput = target && (target.tagName === "TEXTAREA" || target.isContentEditable
      || (target.tagName === "INPUT" && !["checkbox", "radio", "range", "button"].includes(target.type)));
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(false);
    } else if (!isTextInput && (event.code === "Space" || event.key === " ")) {
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) setBlink(true);
    }
  }

  function onKeyUp(event) {
    if (!isActive) return;
    if (event.code === "Space" || event.key === " ") {
      event.preventDefault();
      setBlink(false);
    }
  }

  function onBlur() {
    setBlink(false);
    onPointerUp();
  }

  function attachListeners() {
    mapCanvas?.addEventListener("pointerdown", onCanvasPointerDown, true);
    activeDoc.addEventListener("keydown", onKeyDown, true);
    activeDoc.addEventListener("keyup", onKeyUp, true);
    activeWin.addEventListener("pointermove", onPointerMove);
    activeWin.addEventListener("pointerup", onPointerUp);
    activeWin.addEventListener("pointercancel", onPointerUp);
    activeWin.addEventListener("blur", onBlur);
  }

  function detachListeners() {
    mapCanvas?.removeEventListener("pointerdown", onCanvasPointerDown, true);
    activeDoc?.removeEventListener("keydown", onKeyDown, true);
    activeDoc?.removeEventListener("keyup", onKeyUp, true);
    activeWin?.removeEventListener("pointermove", onPointerMove);
    activeWin?.removeEventListener("pointerup", onPointerUp);
    activeWin?.removeEventListener("pointercancel", onPointerUp);
    activeWin?.removeEventListener("blur", onBlur);
  }

  function setup(barElement, cbs) {
    bar = barElement;
    callbacks = cbs;
  }

  function open() {
    if (isActive || !bar || !callbacks) return;
    const context = callbacks.getContext();
    if (!context || !context.map || !context.pose) return;

    ctx = context;
    mapCanvas = ctx.map.getCanvas();
    activeDoc = bar.ownerDocument;
    activeWin = activeDoc.defaultView || window;
    saved = {
      rollOffset: ctx.rollOffset,
      pitchOffset: ctx.pitchOffset,
      manualPitch: ctx.manualPitch,
      pitchForced: ctx.pitchForced,
    };

    const [ae, an] = ctx.axis;
    baseAxis = [ae, an];
    applyAxisAngle(0);

    const traj = [[0, 0]];
    for (const p of [...(ctx.pose.neighbours || []), ...(ctx.pose.far || [])]) {
      if (p?.lon == null || p?.lat == null) continue;
      const [e, n] = ctx.toLocal(p.lon, p.lat, ctx.pose);
      traj.push([e * axis[0] + n * axis[1], e * right[0] + n * right[1]]);
    }
    curvature = fitTrajectoryCurvature(traj);
    sLeft = -5.0;
    sRight = 1.5;

    curRoll = ctx.rollOffset;
    curPitch = ctx.pitchOffset;
    curManualPitch = ctx.manualPitch;
    curPitchForced = Boolean(ctx.pitchForced);
    keepAutoPitch = Boolean(ctx.autoPitch && !ctx.pitchForced);
    blinking = false;
    dragState = null;
    dragPanDisabled = false;
    step = 1;
    isActive = true;

    ensureLayers();
    syncLayers();
    rebuildHandles();
    renderBar();
    attachListeners();
    previewNow(false);
  }

  function close(apply = false) {
    if (!isActive) return;
    isActive = false;
    dragState = null;
    blinking = false;
    if (rafId && activeWin) {
      activeWin.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (moveRafId && activeWin) {
      activeWin.cancelAnimationFrame(moveRafId);
      moveRafId = 0;
      pendingMoveEvent = null;
    }
    if (wheelTimer && activeWin) {
      activeWin.clearTimeout(wheelTimer);
      wheelTimer = 0;
    }
    if (dragPanDisabled && ctx?.map?.dragPan) {
      ctx.map.dragPan.enable();
      dragPanDisabled = false;
    }
    detachListeners();
    setHoveredRail(null);
    if (mapCanvas) mapCanvas.style.cursor = "";
    clearMarkers();
    removeLayers();
    if (bar) {
      bar.hidden = true;
      bar.replaceChildren();
    }
    infoEl = null;
    blinkBtn = null;

    const savedSnapshot = saved;
    const result = { rollOffset: curRoll, manualPitch: curManualPitch, pitchForced: curPitchForced };
    ctx = null;
    mapCanvas = null;
    saved = null;
    activeDoc = null;
    activeWin = null;

    if (apply) callbacks?.onApply(result);
    else callbacks?.onCancel(savedSnapshot);
  }

  return {
    setup,
    open,
    close,
    active: () => isActive,
  };
})();

export {
  CalageOrtho,
  RAIL_HALF_LEN,
  fitTrajectoryCurvature,
  railCurve,
  railPoints,
  bendRails,
  rollDeltaFromDrag,
  pitchDeltaFromDrag,
  clampAngle,
  rotateAxis,
};
