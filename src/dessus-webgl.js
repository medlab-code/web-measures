// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Rendu WebGL 2 de la vue du dessus (reprojection des panoramas sur le terrain, masquage du véhicule,
// fondu des raccords entre photos voisines) et export GeoTIFF (Lambert 93).

import { BEND, REACH, SIZE, boxBlur } from "./dessus-cv.js";
import { CAR, SHADE, STEP, groundLevel, levelOf, meshSide, rotation, toLocal, toRad } from "./dessus-terrain.js";
import { Nuage } from "./nuage.js";

const SURE = 10;  // m : grisé au-delà (0,6° d'inclinaison y déplacent déjà un point de 45 cm)
// m : zone idéale d'une largeur, en face de la caméra (essai du 08/11 : écart à l'orthophoto ≤ 1,5 % jusqu'à 4 m en long, 2 % au-delà)
const BEST = { along: 4, wide: 8 };

const VERTEX = `#version 300 es
  in vec3 ground;
  out vec3 world;
  uniform float reach;
  void main() { world = ground; gl_Position = vec4(ground.xy / reach, 0.0, 1.0); }`;
// Chaque photo est dessinée à son tour ; la profondeur (erreur attendue, voir tiltError) garde la plus précise
const FRAGMENT = `#version 300 es
  precision highp float;
  in vec3 world;
  layout(location = 0) out vec4 color;
  layout(location = 1) out vec4 picked;
  uniform sampler2D pano;
  uniform mat3 turn;
  uniform vec3 camera;
  const vec2 frameCentre = vec2(0.0);
  uniform vec4 car;  // sin et cos du cap, centre et demi-longueur du véhicule ; demi-largeur à part
  uniform vec4 band;  // axe de la route (est, nord), demi-longueur et demi-largeur de la bande gardée
  uniform vec4 zone;  // « Limiter à la zone mesurable » : axe de la route (est, nord), demi-longueur et demi-largeur du rectangle gardé autour de la photo affichée (zone.z = 0 : sans limite, avec fondu)
  uniform float wide, masked, heading, top, reach, sure, height, sigma, shade;
  uniform float outline[128];  // contour du véhicule dans le panorama (OUTLINES), si hasOutline ; sinon ellipse (car, wide)
  uniform int hasOutline;
  uniform vec4 fix;  // recalage sur la principale (voir alignJoin) : décalage le long et en travers, tangage, lacet
  uniform vec2 fixMore;  // et échelle, roulis
  uniform sampler2D bend;  // écarts restants (est, nord, m) sur ±reach, si hasBend (voir bendField)
  uniform int hasBend;
  // 2 : photo seule sans son véhicule ni son grisé, opaque (voir renderBlended) ; 3 : numéro de la photo gagnante ; 4 : gris et
  // sol sûr pour les raccords (voir readRaster)
  uniform int stage;
  uniform float index, joinReach;
  const float PI = 3.14159265358979;
  void main() {
    vec2 rel = world.xy - camera.xy, f = car.xy, side = vec2(-car.y, car.x);  // repère de la photo : avant, gauche
    float u0 = dot(rel, f), v0 = dot(rel, side);
    vec2 moved = rel
      + (fix.x + fix.z * (height * height + u0 * u0) / height + fix.w * v0 + fixMore.x * u0 + fixMore.y * u0 * v0 / height) * f
      + (fix.y + fix.z * u0 * v0 / height - fix.w * u0 + fixMore.x * v0 + fixMore.y * (height * height + v0 * v0) / height) * side;
    if (hasBend == 1) moved += texture(bend, world.xy / (2.0 * reach) + 0.5).xy;
    vec3 ray = vec3(moved, world.z - camera.z);  // shortcut: altitude du point non déplacée (quelques cm de déplacement)
    float dist = length(ray.xy);
    if (dist > reach || length(world.xy - frameCentre) > reach) discard;  // une voisine ne déborde pas du cercle de la vue
    if (abs(dot(world.xy, band.xy)) > band.z || abs(world.x * band.y - world.y * band.x) > band.w) discard;
    if (zone.z > 0.0 && (abs(dot(world.xy, zone.xy)) > zone.z || abs(world.x * zone.y - world.y * zone.x) > zone.w)) discard;  // hors du rectangle : net, quelle que soit la photo
    vec3 v = normalize(turn * ray);
    float u = (atan(v.x, v.y) - heading) / (2.0 * PI) + 0.5;
    float along = (ray.x * car.x + ray.y * car.y - car.z) / car.w, across = (ray.x * car.y - ray.y * car.x) / wide;
    bool hidden, near = along * along + across * across < 1.0;  // sol caché par le véhicule (voir hidden) ; près de lui (CAR)
    float buried = index < 1.5 ? 1.0 : 0.5;
    if (hasOutline == 1) {
      float x = fract(u) * 128.0;
      int k = int(x) % 128;
      float elev = degrees(asin(clamp(v.z, -1.0, 1.0)));
      float lim = mix(outline[k], outline[(k + 1) % 128], fract(x));
      hidden = elev < lim;
      buried = clamp((lim - elev) / 90.0, 0.0, 1.0);
    } else {
      hidden = near;
    }
    // photo affichée (index 1) devant tout hors de son véhicule : elle n'est pas retouchée ; voisines sous ce véhicule
    // seulement, la plus précise (erreur attendue, voir sourceOf) ; sol caché partout : en dernier recours, la photo la moins
    // enfoncée dans son masque (bord de marge d'une voisine plutôt que nadir/logo de la photo affichée)
    float error = (height * height + dist * dist) / height * sigma / 50.0 * (near ? shade : 1.0);
    gl_FragDepth = masked > 0.5 && hidden ? 0.80 + 0.19 * buried : index < 1.5 ? 0.0 : 0.01 + 0.49 * min(error, 1.0);
    float a = fract(u), b = fract(u + 0.5) - 0.5;  // la coupure du panorama ne doit pas faire choisir un niveau flou
    float w = ((0.5 - asin(clamp(v.z, -1.0, 1.0)) / PI) - top) / (1.0 - top);
    vec3 c = texture(pano, vec2(fwidth(a) < fwidth(b) ? a : b, w)).rgb;
    // grisé au-delà de sure m de la photo affichée (centre de la vue) : une voisine plus précise peut fournir un point proche
    // d'elle mais à plus de sure m de sa propre caméra (14f7bc5a : taches transparentes à 7 m) ; photo seule : sa caméra
    float far = zone.z > 0.0 ? 0.0 : smoothstep(sure, reach, masked > 0.5 ? length(world.xy - frameCentre) : dist);  // rectangle net : ni grisé ni transparence
    color = vec4(mix(c, vec3(dot(c, vec3(0.3, 0.59, 0.11))), far), 1.0 - 0.5 * far);
    picked = vec4(index / 255.0, 0.0, 0.0, 1.0);
    if (stage == 2) { if (hidden || far > 0.02) discard; color.a = 1.0; }
    if (stage == 3) color = picked;
    if (stage == 4) color.a = !hidden && dist < joinReach ? 1.0 : 0.0;  // couleur gardée, alpha : sol sûr
  }`;

let gl = null, program = null, programLocs = null, meshCache = null;
const readTargets = new Map(), blendBothCache = new Map();
function resetContext() {
  gl = program = programLocs = meshCache = null;
  blend = blendLocs = blendCorners = null;
  blendReadFb = blendAlone = null;
  readTargets.clear();
  blendBothCache.clear();
  blendShiftTex.length = 0;
  blendShiftKey = "";
  bendTextures.clear();
}
function context() {
  if (gl) {
    if (!gl.isContextLost()) return gl;
    resetContext();
  }
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = SIZE;
  const g = canvas.getContext("webgl2", { preserveDrawingBuffer: true, premultipliedAlpha: false });
  if (!g) throw new Error("WebGL 2 indisponible");
  canvas.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    resetContext();
  });
  const prog = g.createProgram();
  for (const [type, source] of [[g.VERTEX_SHADER, VERTEX], [g.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = g.createShader(type);
    g.shaderSource(shader, source);
    g.compileShader(shader);
    if (!g.getShaderParameter(shader, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(shader));
    g.attachShader(prog, shader);
  }
  g.linkProgram(prog);
  if (!g.getProgramParameter(prog, g.LINK_STATUS)) throw new Error(g.getProgramInfoLog(prog));
  const u = (name) => g.getUniformLocation(prog, name);
  const locs = {
    ground: g.getAttribLocation(prog, "ground"),
    reach: u("reach"), sure: u("sure"), wide: u("wide"), shade: u("shade"), joinReach: u("joinReach"),
    masked: u("masked"), stage: u("stage"), band: u("band"), bend: u("bend"), zone: u("zone"),
    hasBend: u("hasBend"), index: u("index"), fix: u("fix"), fixMore: u("fixMore"), turn: u("turn"),
    camera: u("camera"), car: u("car"), hasOutline: u("hasOutline"), outline: u("outline"),
    height: u("height"), sigma: u("sigma"), heading: u("heading"), top: u("top"),
  };
  gl = g;
  program = prog;
  programLocs = locs;
  return gl;
}

const maxTextureSize = () => {
  const g = context();
  return g.getParameter(g.MAX_TEXTURE_SIZE);
};

/** Texture du panorama (le canevas intermédiaire est libéré) : { texture, top }. */
function panoTexture({ canvas, top }) {
  const g = context(), texture = g.createTexture();
  g.bindTexture(g.TEXTURE_2D, texture);
  g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, canvas);
  g.generateMipmap(g.TEXTURE_2D);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.REPEAT);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE);
  const anisotropy = g.getExtension("EXT_texture_filter_anisotropic");  // le sol lointain est très comprimé en long
  if (anisotropy) {
    const max = g.getParameter(anisotropy.MAX_TEXTURE_MAX_ANISOTROPY_EXT) || 1;
    g.texParameterf(g.TEXTURE_2D, anisotropy.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(16, max));
  }
  canvas.width = canvas.height = 0;
  return { texture, top };
}

/** Dessine la vue : canevas de size px (SIZE par défaut), nord en haut, ±REACH m autour de la caméra de layers[0].
 * layers : [{ pano, pose }] (photo principale d'abord) ; terrain : altitudes du maillage (voir readTerrain), ou null pour
 * un plan horizontal ; frame : pose de la photo qui centre l'image et le maillage (par défaut, la principale) ; band : axe
 * de la route (vecteur unitaire est, nord) pour ne garder que la bande de la zone idéale (BEST), ou null ; zone : rectangle de
 * zoneRect pour ne garder que lui, net (sans grisé ni transparence), toutes photos confondues, ou null (image affichée seulement,
 * pas les rendus de calcul des raccords, qui gardent leur fondu et leurs zones communes). */
function render(layers, terrain, frame = layers[0].pose, band = null, size = SIZE, stage = 0, into = null, reach = REACH, zone = null, joinReach = 11) {
  const g = context(), L = programLocs;
  if (!into && g.canvas.width !== size) g.canvas.width = g.canvas.height = size;
  g.bindFramebuffer(g.FRAMEBUFFER, into ? into.frame : null);  // into : cible (voir target), sinon le canevas
  // maillage du terrain, sinon plan (mis en cache tant que le terrain et la portée ne changent pas)
  const n = terrain ? meshSide(terrain) : 2 * reach / STEP + 1;
  if (!meshCache) meshCache = { vertexBuffer: g.createBuffer(), indexBuffer: g.createBuffer(), terrain: undefined, reach: undefined, n: 0, count: 0 };
  if (meshCache.terrain !== terrain || meshCache.reach !== reach || meshCache.n !== n) {
    const R = (n - 1) * STEP / 2, base = terrain ? terrain[(n * n - 1) / 2] : 0;
    const vertices = new Float32Array(3 * n * n);
    for (let j = 0, k = 0; j < n; j++) {
      for (let i = 0; i < n; i++, k++) {
        vertices[3 * k] = -R + i * STEP;
        vertices[3 * k + 1] = -R + j * STEP;
        vertices[3 * k + 2] = terrain ? terrain[k] - base : 0;
      }
    }
    g.bindBuffer(g.ARRAY_BUFFER, meshCache.vertexBuffer);
    g.bufferData(g.ARRAY_BUFFER, vertices, g.STATIC_DRAW);
    if (meshCache.n !== n) {
      const indices = new Uint16Array(6 * (n - 1) * (n - 1));
      for (let j = 0, k = 0; j < n - 1; j++) {
        for (let i = 0; i < n - 1; i++, k += 6) {
          const c = j * n + i;
          indices[k] = c; indices[k + 1] = c + 1; indices[k + 2] = c + n;
          indices[k + 3] = c + 1; indices[k + 4] = c + n + 1; indices[k + 5] = c + n;
        }
      }
      g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, meshCache.indexBuffer);
      g.bufferData(g.ELEMENT_ARRAY_BUFFER, indices, g.STATIC_DRAW);
      meshCache.n = n;
      meshCache.count = indices.length;
    }
    meshCache.terrain = terrain;
    meshCache.reach = reach;
  }
  g.useProgram(program);
  g.viewport(0, 0, size, size);
  g.clearColor(0, 0, 0, 0);
  g.clearDepth(1);
  g.enable(g.DEPTH_TEST);
  g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
  g.bindBuffer(g.ARRAY_BUFFER, meshCache.vertexBuffer);
  g.enableVertexAttribArray(L.ground);
  g.vertexAttribPointer(L.ground, 3, g.FLOAT, false, 0, 0);
  g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, meshCache.indexBuffer);
  const main = frame;
  g.uniform1f(L.reach, reach);
  g.uniform1f(L.sure, SURE);
  g.uniform1f(L.wide, CAR.wide);
  g.uniform1f(L.shade, SHADE);
  g.uniform1f(L.joinReach, joinReach);
  g.uniform1f(L.masked, layers.length > 1 ? 1 : 0);  // photo seule : son véhicule plutôt qu'un trou
  g.uniform1i(L.stage, stage);
  // band : axe de la route [est, nord], et demi-longueur, demi-largeur gardées (par défaut la zone idéale, BEST)
  g.uniform4f(L.band, band ? band[0] : 0, band ? band[1] : 1, band ? band[2] ?? BEST.along : 1e6,
    band ? band[3] ?? BEST.wide : 1e6);
  g.uniform1i(L.bend, 1);
  g.uniform4f(L.zone, zone ? zone.axis[0] : 0, zone ? zone.axis[1] : 0, zone ? zone.along : 0, zone ? zone.across : 0);
  g.activeTexture(g.TEXTURE0);
  for (const [k, { pano, pose, fix, bend }] of layers.entries()) {
    g.uniform1i(L.hasBend, bend ? 1 : 0);
    if (bend) {
      g.activeTexture(g.TEXTURE1);
      g.bindTexture(g.TEXTURE_2D, bendTexture(bend));
      g.activeTexture(g.TEXTURE0);
    }
    g.uniform1f(L.index, k + 1);
    const [tu, tv, pitch, yaw, scale, roll] = fix || [0, 0, 0, 0, 0, 0];
    g.uniform4f(L.fix, tu, tv, pitch, yaw);
    g.uniform2f(L.fixMore, scale, roll);
    const m = rotation(pose), [east, north] = toLocal(pose.lon, pose.lat, main), h = pose.heading * toRad;
    g.uniformMatrix3fv(L.turn, false, [0, 1, 2].flatMap((c) => m.map((row) => row[c])));
    g.uniform3f(L.camera, east, north, (terrain ? groundLevel(levelOf(terrain), [east, north], pose.heading) : 0) + pose.height);
    g.uniform4f(L.car, Math.sin(h), Math.cos(h), CAR.ahead, CAR.long);
    g.uniform1i(L.hasOutline, pose.outline ? 1 : 0);
    if (pose.outline) g.uniform1fv(L.outline, pose.outline);
    g.uniform1f(L.height, pose.height);
    g.uniform1f(L.sigma, pose.sigma * toRad);
    g.uniform1f(L.heading, pose.heading * toRad);
    g.uniform1f(L.top, pano.top);
    g.bindTexture(g.TEXTURE_2D, pano.texture);
    g.drawElements(g.TRIANGLES, meshCache.count, g.UNSIGNED_SHORT, 0);
  }
  g.bindFramebuffer(g.FRAMEBUFFER, null);
  return g.canvas;
}

const bendTextures = new Map(), BEND_TEXTURES_MAX = 32;  // champ (bendField) -> texture, cache LRU borné
function bendTexture(field) {
  const g = context();
  if (bendTextures.has(field)) {
    const texture = bendTextures.get(field);
    bendTextures.delete(field);
    bendTextures.set(field, texture);
    return texture;
  }
  const texture = g.createTexture();
  g.bindTexture(g.TEXTURE_2D, texture);
  g.texImage2D(g.TEXTURE_2D, 0, g.RGBA16F, BEND, BEND, 0, g.RGBA, g.FLOAT, field);  // filtrable : bilinéaire
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE);
  bendTextures.set(field, texture);
  if (bendTextures.size > BEND_TEXTURES_MAX) {
    const oldest = bendTextures.keys().next().value;
    g.deleteTexture(bendTextures.get(oldest));
    bendTextures.delete(oldest);
  }
  return texture;
}

/** Libère les textures WebGL des panoramas et des champs de déformation d'une vue jetée. */
function freeViewTextures(panos, results) {
  if (!gl || gl.isContextLost()) return;
  panos.forEach((pano) => gl.deleteTexture(pano.texture));
  for (const r of results || []) {
    if (r?.bend && bendTextures.has(r.bend)) {
      gl.deleteTexture(bendTextures.get(r.bend));
      bendTextures.delete(r.bend);
    }
  }
}

/** Cible de dessin hors du canevas : texture RGBA de size px (avec ses niveaux réduits si levels), profondeur. */
function target(size, levels = 1) {
  const g = context(), texture = g.createTexture(), frame = g.createFramebuffer(), depth = g.createRenderbuffer();
  g.bindTexture(g.TEXTURE_2D, texture);
  g.texStorage2D(g.TEXTURE_2D, levels, g.RGBA8, size, size);
  g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);  // lue pixel à pixel (texelFetch)
  g.bindRenderbuffer(g.RENDERBUFFER, depth);
  g.renderbufferStorage(g.RENDERBUFFER, g.DEPTH_COMPONENT24, size, size);
  g.bindFramebuffer(g.FRAMEBUFFER, frame);
  g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, texture, 0);
  g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, depth);
  g.bindFramebuffer(g.FRAMEBUFFER, null);
  const free = () => { g.deleteTexture(texture); g.deleteFramebuffer(frame); g.deleteRenderbuffer(depth); };
  return { texture, frame, free };
}

/** Cible double (rendu et numéro de photo gagnante en une passe, MRT). */
function dualTarget(size) {
  const g = context(), texture = g.createTexture(), winner = g.createTexture(), frame = g.createFramebuffer(), depth = g.createRenderbuffer();
  for (const tex of [texture, winner]) {
    g.bindTexture(g.TEXTURE_2D, tex);
    g.texStorage2D(g.TEXTURE_2D, 1, g.RGBA8, size, size);
    g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);
  }
  g.bindRenderbuffer(g.RENDERBUFFER, depth);
  g.renderbufferStorage(g.RENDERBUFFER, g.DEPTH_COMPONENT24, size, size);
  g.bindFramebuffer(g.FRAMEBUFFER, frame);
  g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, texture, 0);
  g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT1, g.TEXTURE_2D, winner, 0);
  g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, depth);
  g.drawBuffers([g.COLOR_ATTACHMENT0, g.COLOR_ATTACHMENT1]);
  g.bindFramebuffer(g.FRAMEBUFFER, null);
  const free = () => { g.deleteTexture(texture); g.deleteTexture(winner); g.deleteFramebuffer(frame); g.deleteRenderbuffer(depth); };
  return { texture, winner, frame, free };
}

/** Obtient ou crée une cible LRU (2 tailles au plus) via build(size). */
function cachedTarget(cache, key, build) {
  if (cache.has(key)) {
    const entry = cache.get(key);
    cache.delete(key);
    cache.set(key, entry);
    return entry;
  }
  const entry = build(key);
  cache.set(key, entry);
  if (cache.size > 2) {
    const oldest = cache.keys().next().value;
    cache.get(oldest).free();
    cache.delete(oldest);
  }
  return entry;
}

/** Dessine hors-écran (cible FBO mise en cache par taille) et relit les pixels RGBA sans redimensionner le canevas principal. */
function renderToPixels(layers, terrain, frame, size = SIZE, stage = 0, reach = REACH, joinReach = 11,
  out = new Uint8Array(4 * size * size)) {
  const g = context(), into = cachedTarget(readTargets, size, target);
  render(layers, terrain, frame, null, size, stage, into, reach, null, joinReach);
  g.bindFramebuffer(g.FRAMEBUFFER, into.frame);
  g.readPixels(0, 0, size, size, g.RGBA, g.UNSIGNED_BYTE, out);
  g.bindFramebuffer(g.FRAMEBUFFER, null);
  return out;
}

// Fondu des raccords : la luminosité lente d'une photo dépend de l'angle du soleil, le même sol paraît plus clair sur l'une que
// sur l'autre. Les voisines, sous le véhicule de la photo affichée, prennent sa bande basse (LOW px, flou de LOW_SIGMA m) :
// écart de teinte lu là où les deux voient le sol, étendu dessous (FILL_SIGMA m) ; détail fin gardé. La photo affichée n'est
// pas retouchée.
const LOW = 256, LOW_SIGMA = 1, FILL_SIGMA = 3;
let faithful = null;
/** Relecture des pixels fidèle : Firefox (resistFingerprinting) la remplace par du bruit, d'où des taches de couleur. */
function readsBack() {
  if (faithful !== null) return faithful;
  const g = context(), px = new Uint8Array(4 * 16 * 16);
  g.clearColor(1 / 255, 120 / 255, 200 / 255, 1);
  g.clear(g.COLOR_BUFFER_BIT);
  g.readPixels(0, 0, 16, 16, g.RGBA, g.UNSIGNED_BYTE, px);
  faithful = px.every((v, k) => v === [1, 120, 200, 255][k % 4]);
  if (!faithful) console.warn("Vue du dessus : relecture des pixels faussée par le navigateur, raccords non fondus");
  return faithful;
}

// Mélange final (renderBlended) : image dessinée plus l'écart de teinte de la photo gagnante, si c'est une voisine
const BLEND_VERTEX = `#version 300 es
  in vec2 corner;
  void main() { gl_Position = vec4(corner, 0.0, 1.0); }`;
const BLEND = `#version 300 es
  precision highp float;
  out vec4 color;
  uniform sampler2D shown, winner, shift1, shift2;  // shift : écart de teinte de chaque voisine (LOW x LOW, 0-255)
  uniform float scale;  // px de l'image par case basse
  vec3 at(sampler2D grid, vec2 p) {  // bilinéaire entre les centres des cases basses
    vec2 f = clamp(p / scale - 0.5, 0.0, ${LOW - 1}.0), t = f - floor(f);
    ivec2 a = ivec2(floor(f)), b = min(a + 1, ivec2(${LOW - 1}));
    return mix(mix(texelFetch(grid, a, 0).rgb, texelFetch(grid, ivec2(b.x, a.y), 0).rgb, t.x),
               mix(texelFetch(grid, ivec2(a.x, b.y), 0).rgb, texelFetch(grid, b, 0).rgb, t.x), t.y);
  }
  void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec4 c = texelFetch(shown, p, 0);
    int l = int(texelFetch(winner, p, 0).r * 255.0 + 0.5);
    vec3 s = l == 2 ? at(shift1, gl_FragCoord.xy) : l == 3 ? at(shift2, gl_FragCoord.xy) : vec3(0.0);
    color = vec4(c.rgb + s / 255.0, c.a);
  }`;
let blend = null, blendLocs = null, blendCorners = null;
function blendProgram() {
  const g = context();
  if (blend) return blend;
  const prog = g.createProgram();
  for (const [type, source] of [[g.VERTEX_SHADER, BLEND_VERTEX], [g.FRAGMENT_SHADER, BLEND]]) {
    const shader = g.createShader(type);
    g.shaderSource(shader, source);
    g.compileShader(shader);
    if (!g.getShaderParameter(shader, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(shader));
    g.attachShader(prog, shader);
  }
  g.linkProgram(prog);
  if (!g.getProgramParameter(prog, g.LINK_STATUS)) throw new Error(g.getProgramInfoLog(prog));
  const locs = {
    corner: g.getAttribLocation(prog, "corner"),
    shown: g.getUniformLocation(prog, "shown"),
    winner: g.getUniformLocation(prog, "winner"),
    shift1: g.getUniformLocation(prog, "shift1"),
    shift2: g.getUniformLocation(prog, "shift2"),
    scale: g.getUniformLocation(prog, "scale"),
  };
  const corners = g.createBuffer();
  g.bindBuffer(g.ARRAY_BUFFER, corners);
  g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
  blend = prog;
  blendLocs = locs;
  blendCorners = corners;
  return blend;
}

let blendPx = null, blendIn = null, blendTmpA = null, blendTmpB = null, blendMask = null, blendW = null, blendV = null, blendGrid = null, blendLow = null;
let blendReadFb = null, blendAlone = null;
const blendShiftTex = [];
let blendShiftKey = "";  // photos (identifiants) dont blendShiftTex garde les écarts de teinte
/** Comme render, raccords fondus : tout par la carte graphique, sauf les bandes basses (LOW x LOW), lues et floutées ici.
 * shortcut: deux voisines au plus (précédente et suivante), à étendre si la vue en prend davantage */
function renderBlended(layers, terrain, frame = layers[0].pose, band = null, size = SIZE, zone = null, fast = false) {
  if (layers.length < 2 || layers.length > 3 || !readsBack()) return render(layers, terrain, frame, band, size, 0, null, REACH, zone);
  const g = context(), lowRender = Math.min(size, LOW * 2), lowLevel = Math.log2(lowRender / LOW), k = size / LOW, L2 = LOW * LOW;
  blendPx ??= new Uint8Array(4 * L2);
  blendIn ??= new Float32Array(L2);
  blendTmpA ??= new Float32Array(L2);
  blendTmpB ??= new Float32Array(L2);
  blendMask ??= new Float32Array(L2);
  blendW ??= new Float32Array(L2);
  blendV ??= new Float32Array(L2);
  blendGrid ??= new Float32Array(4 * L2);
  const radius = (sigma) => Math.max(1, Math.round(sigma * LOW / (2 * REACH) / 1.7));  // 3 boîtes : σ ≈ 1,7 r
  const blur = (a, r, out) => {
    boxBlur(a, r, LOW, blendTmpA);
    boxBlur(blendTmpA, r, LOW, blendTmpB);
    return boxBlur(blendTmpB, r, LOW, out);
  };
  const px = blendPx, inp = blendIn, mask = blendMask;
  // Écarts de teinte : relectures synchrones de la carte graphique et une soixantaine de flous en JavaScript, le plus gros du coût.
  // Aperçu rapide (glissement du calage, `fast`) : ceux du dernier rendu complet des mêmes photos, repris tels quels (écarts lents,
  // flous de plusieurs mètres : le léger décalage dû au roulis ou au tangage en cours ne se voit pas) ; refaits au rendu complet.
  const key = layers.map((layer) => layer.pose.pic).join(" ");
  const reuse = fast && key === blendShiftKey;
  const shifts = reuse ? blendShiftTex.slice(0, layers.length - 1) : measureShifts();
  blendShiftKey = key;
  function measureShifts() {
    // Bande basse de chaque photo seule (hors de son véhicule) : rendue à 512 px puis réduite à LOW px par mipmap
    blendReadFb ??= g.createFramebuffer();
    if (!blendAlone || blendAlone.size !== lowRender || blendAlone.levels !== lowLevel + 1) {
      blendAlone?.target.free();
      blendAlone = { size: lowRender, levels: lowLevel + 1, target: target(lowRender, lowLevel + 1) };
    }
    const read = blendReadFb, alone = blendAlone.target, rLow = radius(LOW_SIGMA), rFill = radius(FILL_SIGMA);
    const low = layers.map((layer, idx) => {
      render([layer], terrain, frame, band, lowRender, 2, alone);
      if (lowLevel > 0) {
        g.bindTexture(g.TEXTURE_2D, alone.texture);
        g.generateMipmap(g.TEXTURE_2D);
        g.bindTexture(g.TEXTURE_2D, null);
      }
      g.bindFramebuffer(g.FRAMEBUFFER, read);
      g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, alone.texture, lowLevel);
      g.readPixels(0, 0, LOW, LOW, g.RGBA, g.UNSIGNED_BYTE, px);  // lignes du sud au nord
      for (let q = 0; q < L2; q++) inp[q] = px[4 * q + 3] / 255;
      blur(inp, rLow, mask);
      blendLow ??= [0, 1, 2].map(() => [0, 1, 2].map(() => new Float32Array(L2)));
      return [0, 1, 2].map((c) => {
        for (let q = 0; q < L2; q++) inp[q] = px[4 * q + c];
        const v = blur(inp, rLow, blendLow[idx][c]);
        for (let q = 0; q < L2; q++) v[q] = mask[q] > 0.05 ? v[q] / mask[q] : NaN;
        return v;
      });
    });
    g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, null, 0);
    g.bindFramebuffer(g.FRAMEBUFFER, null);
    // Écart de chaque voisine à la photo affichée, étendu sous le véhicule (un seul flou du masque par voisine : identique sur R, V, B)
    return low.slice(1).map((color, idx) => {
      const grid = blendGrid;
      grid.fill(0);
      for (let q = 0; q < L2; q++) inp[q] = !Number.isNaN(low[0][0][q]) && !Number.isNaN(color[0][q]) ? 1 : 0;
      const w = blur(inp, rFill, blendW);
      for (let c = 0; c < 3; c++) {
        for (let q = 0; q < L2; q++) {
          const d = low[0][c][q] - color[c][q];
          inp[q] = Number.isNaN(d) ? 0 : d;
        }
        const v = blur(inp, rFill, blendV);
        for (let q = 0; q < L2; q++) grid[4 * q + c] = w[q] > 1e-3 ? v[q] / w[q] : 0;
      }
      if (!blendShiftTex[idx]) {
        const texture = g.createTexture();
        g.bindTexture(g.TEXTURE_2D, texture);
        g.texImage2D(g.TEXTURE_2D, 0, g.RGBA32F, LOW, LOW, 0, g.RGBA, g.FLOAT, grid);
        g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.NEAREST);
        g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MAG_FILTER, g.NEAREST);
        blendShiftTex[idx] = texture;
      } else {
        g.bindTexture(g.TEXTURE_2D, blendShiftTex[idx]);
        g.texSubImage2D(g.TEXTURE_2D, 0, 0, 0, LOW, LOW, g.RGBA, g.FLOAT, grid);
      }
      return blendShiftTex[idx];
    });
  }
  const both = cachedTarget(blendBothCache, size, dualTarget);
  render(layers, terrain, frame, band, size, 0, both, REACH, zone);
  // Mélange sur le canevas
  if (g.canvas.width !== size) g.canvas.width = g.canvas.height = size;
  const prog = blendProgram(), BL = blendLocs;
  g.useProgram(prog);
  g.viewport(0, 0, size, size);
  g.disable(g.DEPTH_TEST);
  g.bindBuffer(g.ARRAY_BUFFER, blendCorners);
  g.enableVertexAttribArray(BL.corner);
  g.vertexAttribPointer(BL.corner, 2, g.FLOAT, false, 0, 0);
  [both.texture, both.winner, ...shifts, shifts[0]].slice(0, 4).forEach((texture, unit) => {
    g.activeTexture(g.TEXTURE0 + unit);
    g.bindTexture(g.TEXTURE_2D, texture);
  });
  g.uniform1i(BL.shown, 0);
  g.uniform1i(BL.winner, 1);
  g.uniform1i(BL.shift1, 2);
  g.uniform1i(BL.shift2, 3);
  g.uniform1f(BL.scale, k);
  g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
  for (let unit = 0; unit < 4; unit++) {
    g.activeTexture(g.TEXTURE0 + unit);
    g.bindTexture(g.TEXTURE_2D, null);
  }
  g.activeTexture(g.TEXTURE0);
  return g.canvas;
}

/**
 * GeoTIFF d'une image pour un SIG : Lambert 93 (EPSG:2154), RVB et transparence, compression deflate (prédicteur
 * horizontal), un seul bloc. image : ImageData ; corners : [lon, lat] des coins haut gauche, haut droit, bas droit, bas
 * gauche (comme une source image de MapLibre). Passage pixel -> Lambert 93 affine, exact aux trois premiers coins (sur
 * 30 m, l'écart de la projection à une transformation affine reste sous le millimètre). Promesse d'un Blob.
 */
async function geotiff(image, corners, description = "") {
  const { width: w, height: h } = image, data = new Uint8Array(image.data);
  for (let row = 0; row < h; row++) {  // prédicteur 2 : chaque octet moins celui du pixel à sa gauche
    for (let k = (row + 1) * w * 4 - 1; k >= row * w * 4 + 4; k--) data[k] -= data[k - 4];
  }
  const strip = new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
  const [tl, tr, , bl] = corners.map(([lon, lat]) => Nuage.toL93(lon, lat));
  const transform = [(tr[0] - tl[0]) / w, (bl[0] - tl[0]) / h, 0, tl[0], (tr[1] - tl[1]) / w, (bl[1] - tl[1]) / h, 0, tl[1],
    0, 0, 0, 0, 0, 0, 0, 1];
  const text = [...`${description}\0`].map((c) => (c.charCodeAt(0) < 128 ? c.charCodeAt(0) : 63));  // ASCII seul (« ? » sinon)
  // [étiquette, type (2 ASCII, 3 SHORT, 4 LONG, 12 DOUBLE), valeurs], par étiquette croissante
  const tags = [[256, 4, [w]], [257, 4, [h]], [258, 3, [8, 8, 8, 8]], [259, 3, [8]], [262, 3, [2]], [270, 2, text],
    [273, 4, [0]], [277, 3, [4]], [278, 4, [h]], [279, 4, [strip.length]], [284, 3, [1]], [317, 3, [2]], [338, 3, [2]],
    [34264, 12, transform],
    // GeoKeys : modèle projeté, pixel = surface (le coin haut gauche du premier pixel en (0, 0)), Lambert 93
    [34735, 3, [1, 1, 0, 3, 1024, 0, 1, 1, 1025, 0, 1, 1, 3072, 0, 1, 2154]]];
  const bytes = { 2: 1, 3: 2, 4: 4, 12: 8 }, put = { 2: "setUint8", 3: "setUint16", 4: "setUint32", 12: "setFloat64" };
  let end = 8 + 2 + 12 * tags.length + 4;
  const places = tags.map(([, type, values]) => {
    const size = bytes[type] * values.length;
    if (size <= 4) return null;
    const at = end = Math.ceil(end / 8) * 8;
    end += size;
    return at;
  });
  const stripAt = Math.ceil(end / 8) * 8;
  tags.find(([tag]) => tag === 273)[2][0] = stripAt;
  const out = new Uint8Array(stripAt + strip.length), v = new DataView(out.buffer);
  out.set([73, 73, 42, 0, 8, 0, 0, 0]);  // « II », petit-boutiste, premier répertoire à l'octet 8
  v.setUint16(8, tags.length, true);
  tags.forEach(([tag, type, values], i) => {
    const entry = 10 + 12 * i, at = places[i] ?? entry + 8;
    v.setUint16(entry, tag, true);
    v.setUint16(entry + 2, type, true);
    v.setUint32(entry + 4, values.length, true);
    if (places[i] != null) v.setUint32(entry + 8, at, true);
    values.forEach((x, k) => v[put[type]](at + k * bytes[type], x, true));
  });
  out.set(strip, stripAt);  // répertoire suivant : 0 (déjà)
  return new Blob([out], { type: "image/tiff" });
}

export { BEST, SURE, context, freeViewTextures, geotiff, maxTextureSize, panoTexture, render, renderBlended, renderToPixels };
