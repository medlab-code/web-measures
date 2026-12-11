// SPDX-FileCopyrightText: 2026 Cédric COCHART
// SPDX-License-Identifier: GPL-2.0-or-later
//
// Cœur de calcul (py/core/, repris du plugin Visionneuse Panoramax),
// exécuté dans le navigateur par Pyodide, et piloté par py/web_app.py. Les fichiers Python
// sont lus par fetch (liste PY_FILES, vérifiée par tests/test_calculs_carte.py) pendant le chargement de
// Pyodide, puis écrits dans son système de fichiers. Après une mise en ligne (tools/construire.sh),
// leur adresse porte ?v=<commit> (balise version-fichiers d'index.html) : jamais d'anciens fichiers
// mêlés aux nouveaux dans le cache.
//
// Deux Pyodide : celui de la page (mesures, rapide) et un second en arrière-plan (Web Worker)
// pour les calculs lourds sur les photos HD (inclinaison automatique, capture HD), avec numpy
// et Pillow : la page reste fluide pendant ces calculs.

const Calcul = (() => {
  const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.7/full/";
  const PY_ROOT = "/home/pyodide/web";
  // Fichiers Python chargés dans Pyodide, chemins relatifs à py/ : tous ceux de py/ (cœur py/core/ compris)
  const PY_FILES = [
    "core/__init__.py",
    "core/autotilt.py",
    "core/calibration.py",
    "core/capture.py",
    "core/filters.py",
    "core/geometry.py",
    "core/ground.py",
    "core/host.py",
    "core/measures.py",
    "core/metadata.py",
    "core/precision.py",
    "core/relief.py",
    "core/roads.py",
    "core/session.py",
    "core/tools.py",
    "core/triangulation.py",
    "geoid.py",
    "web_app.py",
    "web_chutes.py",
    "web_host.py",
    "web_largeur.py",
    "web_ponts.py",
    "web_pose.py",
    "web_profils.py",
    "web_tilt.py",
    "web_worker.py",
  ];

  /** « ?v=<commit> » en ligne (balise version-fichiers remplie par tools/construire.sh), vide en local. */
  function versionSuffix() {
    const v = document.querySelector('meta[name="version-fichiers"]')?.content;
    return v ? `?v=${encodeURIComponent(v)}` : "";
  }

  /** Télécharge en parallèle les fichiers Python : { chemin : texte }. Échec : nom du fichier manquant. */
  async function fetchSources() {
    const suffix = versionSuffix();
    const entries = await Promise.all(PY_FILES.map(async (path) => {
      let response;
      try {
        response = await fetch(`py/${path}${suffix}`);
      } catch (error) {
        throw new Error(`fichier Python illisible : py/${path} (${error})`);
      }
      if (!response.ok) throw new Error(`fichier Python introuvable : py/${path} (HTTP ${response.status})`);
      return [path, await response.text()];
    }));
    return Object.fromEntries(entries);
  }

  // Téléchargement lancé dès le chargement du script, en parallèle de celui de Pyodide ; le rejet est
  // relevé par startCalcul (l'attente ci-dessous évite seulement un rejet « non géré » avant)
  const sourcesPromise = fetchSources();
  sourcesPromise.catch(() => {});

  // Grille du géoïde (RAF20 de l'IGN), servie avec le site : voir py/geoid.py ; préchargée en parallèle de Pyodide
  const GEOID_FILE = "donnees/fr_ign_RAF20.tif";
  const geoidPromise = fetch(GEOID_FILE + versionSuffix())
    .then((response) => (response.ok ? response.arrayBuffer() : null))
    .catch(() => null);

  // Profils de campagne datés (donnees/profils-campagnes.json), préchargés en parallèle de Pyodide : lus par py/web_profils.py
  const PROFILES_FILE = "donnees/profils-campagnes.json";
  const profilesPromise = fetch(PROFILES_FILE + versionSuffix()).then(async (response) => {
    if (!response.ok) throw new Error(`fichier des profils introuvable : ${PROFILES_FILE} (HTTP ${response.status})`);
    return response.text();
  });
  profilesPromise.catch(() => {});

  function install(pyodide, sources, profilesJson) {
    for (const [path, source] of Object.entries(sources)) {
      const target = `${PY_ROOT}/${path}`;
      pyodide.FS.mkdirTree(target.slice(0, target.lastIndexOf("/")));
      pyodide.FS.writeFile(target, source);
    }
    const baseRoot = PY_ROOT.slice(0, PY_ROOT.lastIndexOf("/"));
    const profilesTarget = `${baseRoot}/${PROFILES_FILE}`;
    pyodide.FS.mkdirTree(profilesTarget.slice(0, profilesTarget.lastIndexOf("/")));
    pyodide.FS.writeFile(profilesTarget, profilesJson);
    pyodide.runPython(`import sys\nsys.path.insert(0, "${PY_ROOT}")`);
  }

  // Arrière-plan : Web Worker de type module (src/worker-calcul.js), qui reçoit de la page les sources
  // Python déjà téléchargées ---------------------------------------------------------------------

  let worker = null;
  const waiting = new Map();  // n° de requête -> { resolve, reject }
  let nextId = 1;
  // File d'attente : une seule demande à la fois chez le worker, qui les traite de toute façon l'une après l'autre. Celles qui
  // attendent encore ici peuvent être retirées (cancel de la promesse rendue par request) : l'inclinaison d'une photo qu'on
  // vient de quitter n'occupe plus le processeur plusieurs secondes pour rien (py/core/autotilt.py, _abandon_others).
  const queue = [];  // { message, transfer, id }
  let busy = false;

  function pump() {
    if (busy || !worker || !queue.length) return;
    const { message, transfer, id } = queue.shift();
    try {
      worker.postMessage({ ...message, id }, transfer);
      busy = true;
    } catch (error) {
      const request = waiting.get(id);
      waiting.delete(id);
      request?.reject(error);
      pump();
    }
  }

  function startWorker(sources, profilesJson) {
    worker = new Worker(new URL(`src/worker-calcul.js${versionSuffix()}`, document.baseURI), { type: "module" });
    // Chargement raté ou Worker arrêté (mémoire…) : calculs d'arrière-plan indisponibles, et
    // les demandes en cours échouent au lieu d'attendre indéfiniment
    const fail = (error) => {
      console.error("Pyodide d'arrière-plan :", error);
      for (const request of waiting.values()) request.reject(new Error(String(error)));
      waiting.clear();
      queue.length = 0;
      busy = false;
      worker?.terminate();
      worker = null;
    };
    worker.onerror = (event) => fail(event.message || "arrêt du calcul d'arrière-plan");
    worker.onmessage = (event) => {
      const { id, result, error } = event.data;
      if (id === 0) {
        fail(error);
        return;
      }
      const request = waiting.get(id);
      waiting.delete(id);
      busy = false;
      pump();
      if (!request) return;
      if (error) request.reject(new Error(error));
      else request.resolve(result);
    };
    worker.postMessage({ type: "init", pyodide: PYODIDE, root: PY_ROOT, sources, profiles: profilesJson, profilesFile: PROFILES_FILE });
  }

  /** Demande mise en file pour le worker : promesse du résultat, dont cancel() la retire de la file si elle n'est pas encore
   * partie (elle ne se règle alors jamais) ; partie, elle va à son terme. */
  function request(message, transfer = []) {
    if (!worker) return Promise.reject(new Error("calculs d'arrière-plan indisponibles"));
    const id = nextId++;
    const promise = new Promise((resolve, reject) => {
      waiting.set(id, { resolve, reject });
      queue.push({ message, transfer, id });
    });
    promise.cancel = () => {
      const at = queue.findIndex((item) => item.id === id);
      if (at < 0) return;
      queue.splice(at, 1);
      waiting.delete(id);
    };
    pump();
    return promise;
  }

  /** Tampons binaires transférables sans copie vers le Worker (vues entières seules : jamais une vue partielle). */
  function transferables(values) {
    const out = [], seen = new Set();
    const visit = (value) => {
      if (ArrayBuffer.isView(value) && value.buffer instanceof ArrayBuffer) {
        if (value.byteOffset === 0 && value.byteLength === value.buffer.byteLength && !seen.has(value.buffer)) {
          seen.add(value.buffer);
          out.push(value.buffer);
        }
      } else if (Array.isArray(value)) {
        for (const item of value) visit(item);
      }
    };
    visit(values);
    return out;
  }

  /** Fonction d'un module du cœur, en arrière-plan (voir web_host.run_task) : texte JSON. */
  function runRemote(module, name, args) {
    const plain = Array.from(args, (a) => (a && a.toJs ? a.toJs() : a));
    const sent = request({ type: "call", module, name, args: plain }, transferables(plain));
    const answer = sent.catch((error) => {
      console.error(error);
      return "";
    });
    answer.cancel = sent.cancel ?? (() => {});  // web_host._run : tâche abandonnée (refusée d'emblée sans worker : rien à retirer)
    return answer;
  }

  /** Capture HD (voir web_worker.capture) : JPEG en Uint8Array (vide si la photo est illisible). */
  function capture(params, bytes) {
    const p = params;
    return request({
      type: "capture",
      args: [bytes, p.azimuth, p.is360, p.heading, p.pitch, p.vfov, p.photo_hfov, p.up],
    }, transferables([bytes]));
  }

  /**
   * Charge Pyodide, la grille du géoïde et les fichiers Python de la page, puis crée
   * l'application de mesure. notify : appelée quand une lecture réseau ou un calcul fait
   * avancer une mesure (redessiner).
   */
  async function startCalcul(notify, apiUrl) {
    const pyodide = await loadPyodide({ indexURL: PYODIDE });
    const [sources, profilesJson] = await Promise.all([sourcesPromise, profilesPromise]);
    // Arrière-plan lancé seulement maintenant : son Pyodide (et numpy, Pillow) ne dispute plus au premier le
    // processeur et le réseau ; il existe avant l'application (runRemote), ses demandes attendent qu'il soit prêt
    try {
      startWorker(sources, profilesJson);
    } catch (error) {  // Web Worker interdit : pas d'inclinaison automatique ni de capture HD
      console.error(error);
      worker = null;
    }
    document.dispatchEvent(new Event("calcul-worker"));  // « Image seule » : le bouton se recalcule (photo ouverte avant)
    install(pyodide, sources, profilesJson);
    const geoidData = await geoidPromise;
    await pyodide.pyimport("web_host").load_geoid(GEOID_FILE + versionSuffix(), geoidData ? new Uint8Array(geoidData) : null);
    const webApp = pyodide.pyimport("web_app");
    return webApp.App(notify, worker ? runRemote : null, apiUrl);
  }

  return { startCalcul, capture, hasWorker: () => worker !== null };
})();

export { Calcul };
