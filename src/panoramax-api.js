// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Client HTTP pur de l'API Panoramax (STAC) : instances, résolution de séquence, recherche de
// photos à proximité, fiche par identifiant (avec cache LRU et déduplication), tirage aléatoire
// filtré et distance métrique WGS 84 (zéro DOM, zéro MapLibre).

import { ErreurClaire } from "./erreurs.js";
import { lruSet } from "./lru.js";

const META_API = "https://api.panoramax.xyz/api";
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const SEARCH_LIMIT = 50, SEARCH_LIMIT_FILTERED = 1000;
const PHOTO_CACHE_MAX = 200;
const ESSAIS_PHOTO_ALEATOIRE = 10;  // tirages avant de renoncer (un tirage tombe souvent hors filtre)

let apiUrl = META_API;  // instance courante (voir setApiUrl)
const photoCache = new Map();  // `${apiUrl}|${id}` -> fiche STAC (ordre LRU)
const photoInFlight = new Map();  // requêtes photoById en cours

function metresBetween(a, b) {
  const rad = Math.PI / 180;
  const x = (b[0] - a[0]) * rad * Math.cos((a[1] + b[1]) / 2 * rad);
  const y = (b[1] - a[1]) * rad;
  return Math.hypot(x, y) * 6371008.8;
}

const PanoramaxApi = {
  META_API,
  apiUrl: () => apiUrl,
  tilesUrl: () => `${apiUrl}/map/{z}/{x}/{y}.mvt`,

  /** Bascule sur une instance (adresse de son site), ou sur le méta-catalogue (""). */
  setApiUrl(base) {
    let site = (base || "").replace(/\/+$/, "");
    if (site.endsWith("/api")) site = site.slice(0, -4);
    const nextUrl = site ? `${site}/api` : META_API;
    if (nextUrl !== apiUrl) {
      apiUrl = nextUrl;
      photoCache.clear();
      photoInFlight.clear();
    }
    return apiUrl;
  },

  /** Instances connues du méta-catalogue : [[nom, adresse du site]], triées. */
  async instances() {
    const response = await fetch(`${META_API}/instances`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    return (data.instances || []).filter((i) => i.url).map((i) => [i.name || i.url, i.url])
      .sort((a, b) => a[0].toLowerCase().localeCompare(b[0].toLowerCase()));
  },

  /**
   * Identifiant de séquence (UUID, lien Panoramax le contenant, ou UUID d'une photo : sa séquence est lue dans sa fiche)
   * et emprise de la séquence ([ouest, sud, est, nord] ou null) ; lève une ErreurClaire (message lisible) si la séquence est introuvable.
   */
  async resolveSequence(text) {
    const base = apiUrl;
    const found = String(text || "").match(UUID);
    if (!found) throw new ErreurClaire("Identifiant de séquence invalide : collez un UUID (ou un lien Panoramax qui en contient un).");
    let id = found[0].toLowerCase();
    const get = async (url) => {
      try { return await fetch(url); } catch { throw new ErreurClaire("Instance Panoramax injoignable."); }
    };
    let response = await get(`${base}/collections/${id}`);
    if (!response.ok) {  // peut-être une photo : sa fiche donne la séquence (collection)
      const search = await get(`${base}/search?ids=${id}`);
      const collection = search.ok ? (await search.json()).features?.[0]?.collection : null;
      if (!collection) throw new ErreurClaire("Séquence introuvable sur l'instance choisie (Filtre › Instance).");
      id = collection;
      response = await get(`${base}/collections/${id}`);
    }
    const bbox = response.ok ? (await response.json()).extent?.spatial?.bbox?.[0] : null;
    return { id, bbox: bbox?.length >= 4 ? bbox : null };
  },

  /** Photos qui passent le filtre `accept` autour du point, de la plus proche à la plus lointaine,
   * dans un carré de `radius` m de demi-côté ; limit : photos demandées au plus (SEARCH_LIMIT par défaut). */
  async photosNear(lng, lat, radius, accept = () => true, limit = SEARCH_LIMIT) {
    const base = apiUrl;
    const dlat = radius / 111320;
    const dlon = radius / (111320 * Math.cos(lat * Math.PI / 180));
    const bbox = [lng - dlon, lat - dlat, lng + dlon, lat + dlat].map((v) => v.toFixed(7)).join(",");
    const search = async (lim) => {
      const response = await fetch(`${base}/search?bbox=${bbox}&limit=${lim}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const features = (await response.json()).features || [];
      const found = features.filter((f) => accept(f))
        .map((feature) => ({ feature, d: metresBetween([lng, lat], feature.geometry.coordinates) }))
        .sort((a, b) => a.d - b.d).map((f) => f.feature);
      return { found, full: features.length >= lim };
    };
    // 50 photos suffisent d'ordinaire ; si le filtre les écarte toutes et qu'il y en a d'autres
    // (réponse pleine, zone dense), une seconde recherche plus large (lourde : faite seulement là)
    let { found, full } = await search(limit);
    if (!found.length && full) ({ found } = await search(SEARCH_LIMIT_FILTERED));
    return found;
  },

  /** Fiche STAC d'une photo, par son identifiant (cache LRU en mémoire et déduplication des requêtes). */
  photoById(id) {
    const base = apiUrl;
    const key = `${base}|${id}`;
    if (photoCache.has(key)) {
      const found = photoCache.get(key);
      photoCache.delete(key);
      photoCache.set(key, found);
      return Promise.resolve(found);
    }
    const pending = photoInFlight.get(key);
    if (pending) return pending;
    const req = (async () => {
      const response = await fetch(`${base}/search?ids=${encodeURIComponent(id)}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const feature = (data.features || [])[0] || null;
      if (feature && apiUrl === base) lruSet(photoCache, key, feature, PHOTO_CACHE_MAX);
      return feature;
    })().finally(() => {
      if (photoInFlight.get(key) === req) photoInFlight.delete(key);
    });
    photoInFlight.set(key, req);
    return req;
  },

  /**
   * Photo (fiche STAC) tirée au hasard sur l'instance courante, parmi celles qui passent le filtre `accept`
   * (fiche -> booléen). Respecte le filtre par séquence (`sequence`), la date minimale (`since`), le type
   * (`kind`), la précision GPS (`maxGps`) et le producteur (`producer`).
   * Par essai (`ESSAIS_PHOTO_ALEATOIRE` au plus) : sélection d'une séquence dans l'intervalle réel des dates de
   * création (ou de la séquence imposée), puis d'un instant au hasard dans sa durée, puis d'une photo parmi
   * celles retournées qui passent `accept` ; rend null si aucun essai n'aboutit.
   */
  async randomPhoto(accept, { since = null, kind = null, maxGps = null, producer = null, sequence = null } = {}) {
    const base = apiUrl;
    const get = async (path, params = {}) => {
      const qs = Object.keys(params).length ? `?${new URLSearchParams(params)}` : "";
      const response = await fetch(`${base}/${path}${qs}`);
      if (!response.ok) {
        // Détail donné par l'API (« message »), s'il y en a un
        let detail = "";
        try { detail = (await response.json()).message || ""; } catch { /* corps absent ou illisible */ }
        throw new Error(`HTTP ${response.status}${detail ? ` : ${detail}` : ""}`);
      }
      return response.json();
    };
    const parsedSince = since ? Date.parse(since) : NaN;
    const sinceMs = Number.isFinite(parsedSince) ? parsedSince : null;
    const temporalBounds = (collection) => {
      const [from, to] = ((collection?.extent?.temporal?.interval || [])[0] || []).map((d) => Date.parse(d));
      if (!(to >= from)) return null;
      if (sinceMs != null && to < sinceMs) return null;
      return [from, to];
    };
    const pickInCollection = async (collectionId, [from, to], limit = 20, atStart = false) => {
      const lo = sinceMs != null ? Math.max(from, sinceMs) : from;
      const at = atStart ? lo : lo + Math.random() * (to - lo);
      const features = (await get("search", {
        collections: collectionId, datetime: `${new Date(at).toISOString()}/..`, sortby: "+ts", limit,
      })).features || [];
      const accepted = features.filter((f) => accept(f));
      return accepted.length ? accepted[Math.floor(Math.random() * accepted.length)] : null;
    };

    // Cas 1 : filtre par séquence actif sur la carte
    if (sequence) {
      const collection = await get(`collections/${encodeURIComponent(sequence)}`);
      const bounds = temporalBounds(collection);
      if (!bounds) return null;
      for (let attempt = 0; attempt < ESSAIS_PHOTO_ALEATOIRE; attempt++) {
        const lastAttempt = attempt === ESSAIS_PHOTO_ALEATOIRE - 1;
        const feature = await pickInCollection(sequence, bounds, lastAttempt ? 100 : 20, lastAttempt);
        if (feature) return feature;
      }
      return null;
    }

    // Cas 2 : tirage sur l'instance (avec ou sans producteur)
    const listCollections = async (extra) => {
      if (producer && base !== META_API) {
        const data = await get(`users/${encodeURIComponent(producer)}/collection`, extra);
        return (data.links || []).filter((l) => l.rel === "child");
      }
      const params = { ...extra };
      if (producer) {
        const byProvider = `provider_id = '${producer}'`;
        params.filter = params.filter ? `${byProvider} AND ${params.filter}` : byProvider;
      }
      return (await get("collections", params)).collections || [];
    };
    const [first, last] = await Promise.all([
      listCollections({
        limit: 1, sortby: "+created",
        ...(sinceMs != null ? { filter: `created > '${new Date(sinceMs - 1000).toISOString()}'` } : {}),
      }),
      listCollections({ limit: 1, sortby: "-created" }),
    ]);
    if (!first[0] || !last[0]) return null;
    const start = Date.parse(first[0].created);
    const end = Date.parse(last[0].created);
    if (!(end >= start)) return null;

    const matchesKindSummary = (collection) => {
      if (!kind) return true;
      const list = collection.summaries?.["pers:interior_orientation"];
      if (!Array.isArray(list) || !list.length) return true;  // inconnu au niveau séquence : tranché photo par photo
      return list.some((o) => ((Number(o?.field_of_view) || 0) >= 360) === (kind === "360"));
    };

    for (let attempt = 0; attempt < ESSAIS_PHOTO_ALEATOIRE; attempt++) {
      const created = new Date(start - 1000 + Math.random() * (end - start + 1000)).toISOString();
      const candidates = (await listCollections({
        limit: 10, sortby: "+created", filter: `created > '${created}'`,
      })).filter((c) => temporalBounds(c) && matchesKindSummary(c));
      if (!candidates.length) continue;
      const gpsCandidates = maxGps != null
        ? candidates.filter((c) => c["quality:horizontal_accuracy"] != null && Number(c["quality:horizontal_accuracy"]) <= maxGps)
        : [];
      const pool = gpsCandidates.length ? gpsCandidates : candidates;
      const collection = pool[Math.floor(Math.random() * pool.length)];
      const feature = await pickInCollection(collection.id, temporalBounds(collection));
      if (feature) return feature;
    }
    return null;
  },
};

export { META_API, PanoramaxApi, metresBetween };
