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
// Calculs lourds sur les photos HD (inclinaison automatique, capture HD) : un petit groupe de Web Workers
// (src/worker-calcul.js) qui appellent le cœur Rust compilé en WebAssembly (src/wasm/), sans Pyodide, numpy
// ni Pillow ; la page reste fluide pendant ces calculs. Pyodide ne sert plus qu'à la page (mesures, rapide).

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

  // Arrière-plan : petit groupe de Web Workers de type module (src/worker-calcul.js), qui appellent le cœur Rust
  // compilé en WebAssembly (src/wasm/) : plus de second Pyodide ----------------------------------------------

  const MAX_WORKERS = Math.min(4, Math.max(1, Math.floor((navigator.hardwareConcurrency || 2) / 2)));  // 2 sur un i3
  // Un Worker inactif est arrêté : la mémoire d'un module WebAssembly ne se rend jamais (pointe d'environ 250 Mo par
  // décodage HD). Il est recréé à la demande suivante.
  const IDLE_MS = 30000;

  let workersOk = typeof Worker === "function";  // faux : Web Worker interdit ou chargement du Worker impossible
  let everAnswered = false;  // vrai dès qu'un Worker a répondu au moins une fois (les suivants tolèrent un incident transitoire)
  const pool = [];  // { worker, current : n° de la demande en cours ou null, timer }
  const waiting = new Map();  // n° de requête -> { resolve, reject }
  let nextId = 1;
  // File d'attente commune (FIFO) : une demande à la fois par Worker. Celles qui attendent encore ici peuvent être
  // retirées (cancel de la promesse rendue par request) : l'inclinaison d'une photo qu'on vient de quitter n'occupe
  // plus le processeur plusieurs secondes pour rien (py/core/autotilt.py, _abandon_others).
  const queue = [];  // { message, transfer, id }

  function rejectAll(error) {
    for (const request of waiting.values()) request.reject(error);
    waiting.clear();
    queue.length = 0;
  }

  /** Arrête le Worker et le retire du groupe ; sa demande en cours échoue (error), les autres attendent un autre Worker. */
  function drop(slot, error) {
    clearTimeout(slot.timer);
    slot.worker.terminate();
    const at = pool.indexOf(slot);
    if (at >= 0) pool.splice(at, 1);
    if (slot.current !== null) {
      const request = waiting.get(slot.current);
      waiting.delete(slot.current);
      request?.reject(new Error(String(error)));
    }
    slot.current = null;
  }

  function spawn() {
    const worker = new Worker(new URL(`src/worker-calcul.js${versionSuffix()}`, document.baseURI), { type: "module" });
    const slot = { worker, current: null, timer: 0 };
    // Chargement raté ou Worker arrêté (mémoire…) : sa demande en cours échoue au lieu d'attendre indéfiniment, et il est
    // remplacé à la demande suivante ; si aucun Worker n'a encore répondu, le chargement initial est en cause : plus de Workers
    const fail = (error) => {
      console.error("Worker de calcul :", error);
      drop(slot, error);
      if (!everAnswered) {
        workersOk = false;
        rejectAll(new Error(String(error)));
        for (const other of pool.splice(0)) {
          clearTimeout(other.timer);
          other.worker.terminate();
        }
        document.dispatchEvent(new Event("calcul-worker"));
      }
      pump();
    };
    worker.onerror = (event) => fail(event.message || "arrêt du calcul d'arrière-plan");
    worker.onmessage = (event) => {
      const { id, result, error, fatal } = event.data;
      if (id === 0) {
        fail(error);
        return;
      }
      everAnswered = true;
      const request = waiting.get(id);
      waiting.delete(id);
      slot.current = null;
      if (fatal) drop(slot, error);
      else slot.timer = setTimeout(() => drop(slot, "inactif"), IDLE_MS);
      pump();
      if (!request) return;
      if (error) request.reject(new Error(error));
      else request.resolve(result);
    };
    slot.timer = setTimeout(() => drop(slot, "inactif"), IDLE_MS);
    pool.push(slot);
    return slot;
  }

  function pump() {
    while (workersOk && queue.length) {
      let slot = pool.find((s) => s.current === null);
      if (!slot) {
        if (pool.length >= MAX_WORKERS) return;
        try {
          slot = spawn();
        } catch (error) {  // Web Worker interdit : pas d'inclinaison automatique ni de capture HD
          console.error(error);
          workersOk = false;
          rejectAll(error);
          document.dispatchEvent(new Event("calcul-worker"));
          return;
        }
      }
      const { message, transfer, id } = queue.shift();
      clearTimeout(slot.timer);
      slot.current = id;
      try {
        slot.worker.postMessage({ ...message, id }, transfer);
      } catch (error) {
        slot.current = null;
        slot.timer = setTimeout(() => drop(slot, "inactif"), IDLE_MS);
        const request = waiting.get(id);
        waiting.delete(id);
        request?.reject(error);
      }
    }
  }

  /** Demande mise en file pour les Workers : promesse du résultat, dont cancel() la retire de la file si elle n'est pas
   * encore partie (elle ne se règle alors jamais) ; partie, elle va à son terme. */
  function request(message, transfer = []) {
    if (!workersOk) return Promise.reject(new Error("calculs d'arrière-plan indisponibles"));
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

  // Un Worker démarré dès le chargement du module (le wasm se charge pendant celui de Pyodide, dont il ne dépend plus)
  if (workersOk) {
    try {
      spawn();
    } catch (error) {
      console.error(error);
      workersOk = false;
    }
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

  /** Capture HD (voir py/web_worker.capture, référence Python) : JPEG en Uint8Array (vide si la photo est illisible),
   * ou ImageBitmap RGBA transféré si raw. */
  function capture(params, bytes, { raw = false } = {}) {
    const p = params;
    return request({
      type: "capture",
      raw,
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
    document.dispatchEvent(new Event("calcul-worker"));  // « Image seule » : le bouton se recalcule (photo ouverte avant)
    install(pyodide, sources, profilesJson);
    const geoidData = await geoidPromise;
    await pyodide.pyimport("web_host").load_geoid(GEOID_FILE + versionSuffix(), geoidData ? new Uint8Array(geoidData) : null);
    const webApp = pyodide.pyimport("web_app");
    return webApp.App(notify, workersOk ? runRemote : null, apiUrl);
  }

  return { startCalcul, capture, hasWorker: () => workersOk };
})();

export { Calcul };
