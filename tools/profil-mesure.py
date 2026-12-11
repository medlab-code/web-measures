#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
# Outil de mesure lancé seul, une étape après l'autre : les appels bloquants dans les fonctions async sont voulus.
# ruff: noqa: ASYNC210, ASYNC220, ASYNC221, ASYNC230, ASYNC251
"""Profil par fonction (CDP Profiler) de la page tests/mesure-dessus.html : fil de la page et Workers, pendant chaque
ouverture de la vue du dessus (de « PROFIL-DEBUT n » à « PROFIL-FIN n » dans la console de la page).

Lancer : python3 tools/profil-mesure.py [page] [--bride]   (--bride : passe approchant un portable lent, Core i3 à
2 cœurs et 4 fils : Chrome limité aux processeurs logiques 0-3 par taskset, soit 2 cœurs physiques avec leurs deux fils sur
cette machine, et ralentissement CDP Emulation.setCPUThrottlingRate de 2 sur la page et sur chaque Worker qui l'accepte ;
page : mesure-dessus par défaut ; un seul essai à la fois : ni essais.sh ni serveur-essai.py ne doivent tourner). Écrit le bilan dans ${TMPDIR:-/tmp}/web-measures-essais/profil-<page>[-bride].json
et en montre l'essentiel : temps propre et temps cumulé par fonction, par type de fil, par ouverture.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

PORT = 8791
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPTIONS = os.environ.get("CHROME_OPTIONS", "--use-angle=vulkan --enable-features=Vulkan --ignore-gpu-blocklist").split()
JOURNAUX = os.path.join(os.environ.get("TMPDIR", "/tmp"), "web-measures-essais")


class Cdp:
    def __init__(self, ws):
        self.ws, self.n, self.attente, self.evenements = ws, 0, {}, asyncio.Queue()

    async def lire(self):
        async for texte in self.ws:
            m = json.loads(texte)
            if "id" in m and m["id"] in self.attente:
                self.attente.pop(m["id"]).set_result(m)
            else:
                self.evenements.put_nowait(m)

    async def appel(self, methode, params=None, session=None):
        self.n += 1
        envoi = {"id": self.n, "method": methode, "params": params or {}}
        if session:
            envoi["sessionId"] = session
        futur = asyncio.get_running_loop().create_future()
        self.attente[self.n] = futur
        await self.ws.send(json.dumps(envoi))
        return await futur


def analyser(profil, intervalle_us=200):
    """Temps propre et cumulé (ms) par fonction d'un cpuprofile."""
    noeuds = {n["id"]: n for n in profil["nodes"]}
    propre = {n["id"]: 0.0 for n in profil["nodes"]}
    deltas = profil["timeDeltas"]
    for i, s in enumerate(profil["samples"]):
        propre[s] += (deltas[i + 1] if i + 1 < len(deltas) else intervalle_us) / 1000
    cle = lambda n: f'{n["callFrame"]["functionName"] or "(anonyme)"} {os.path.basename(n["callFrame"]["url"])}:{n["callFrame"]["lineNumber"] + 1}'
    self_ms, cumul_ms = {}, {}
    for i, n in noeuds.items():
        self_ms[cle(n)] = self_ms.get(cle(n), 0) + propre[i]
    def descendre(i, actives):
        n = noeuds[i]
        k = cle(n)
        total = propre[i]
        for c in n.get("children", []):
            total += descendre(c, actives | {k})
        if k not in actives:
            cumul_ms[k] = cumul_ms.get(k, 0) + total
        return total
    sys.setrecursionlimit(100000)
    racine = profil["nodes"][0]["id"]
    descendre(racine, frozenset())
    return self_ms, cumul_ms


BRIDE = "--bride" in sys.argv
TAUX = 2


async def main(page):
    os.makedirs(JOURNAUX, exist_ok=True)
    serveur = subprocess.Popen([sys.executable, "tools/serveur-essai.py", str(PORT)], cwd=RACINE,
                               stdout=open(os.path.join(JOURNAUX, f"{page}{'-bride' if BRIDE else ''}-profil.log"), "w"), stderr=subprocess.STDOUT)  # noqa: SIM115 (ouvert tant que le serveur tourne)
    time.sleep(0.7)
    profil_chrome = tempfile.mkdtemp(prefix="profil-mesure-")
    unite = f"essai-profil-{os.getpid()}"
    chrome = subprocess.Popen([*(["taskset", "-c", "0-3"] if BRIDE else []), "systemd-run", "--user", "--scope", "--quiet", f"--unit={unite}", "-p", "MemoryMax=6G", "-p", "MemorySwapMax=1G",
                               "setsid", "google-chrome", "--headless=new", *OPTIONS, f"--user-data-dir={profil_chrome}", "--no-first-run",
                               "--remote-debugging-port=0", "--window-size=1400,1000", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fichier_port = os.path.join(profil_chrome, "DevToolsActivePort")
    for _ in range(100):
        if os.path.exists(fichier_port):
            break
        time.sleep(0.2)
    with open(fichier_port) as f:
        port = f.read().split()[0]
    url = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5))["webSocketDebuggerUrl"]
    bridage, genre = {}, {}
    resultats = {}  # numéro d'ouverture -> { session : (type, profil) }
    try:
        async with websockets.connect(url, max_size=None) as ws:
            cdp = Cdp(ws)
            lecteur = asyncio.create_task(cdp.lire())
            cible = (await cdp.appel("Target.createTarget", {"url": "about:blank"}))["result"]["targetId"]
            page_session = (await cdp.appel("Target.attachToTarget", {"targetId": cible, "flatten": True}))["result"]["sessionId"]
            genre[page_session] = "page"
            actives = set()  # sessions où le profil tourne
            fenetre = {"n": None}

            async def preparer(session):
                if BRIDE:
                    r = await cdp.appel("Emulation.setCPUThrottlingRate", {"rate": TAUX}, session)
                    bridage[session] = "erreur : " + r["error"]["message"] if "error" in r else "ok"
                await cdp.appel("Profiler.enable", {}, session)
                await cdp.appel("Profiler.setSamplingInterval", {"interval": 200}, session)

            async def demarrer(session):
                await cdp.appel("Profiler.start", {}, session)
                actives.add(session)

            await cdp.appel("Runtime.enable", {}, page_session)
            await cdp.appel("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, page_session)
            await preparer(page_session)
            await cdp.appel("Page.enable", {}, page_session)
            await cdp.appel("Page.navigate", {"url": f"http://127.0.0.1:{PORT}/tests/{page}.html#profil"}, page_session)
            fini = False
            debut = time.time()
            while not fini and time.time() - debut < 900:
                try:
                    m = await asyncio.wait_for(cdp.evenements.get(), 5)
                except TimeoutError:
                    if serveur.poll() is not None:
                        fini = True
                    continue
                methode, p = m.get("method"), m.get("params", {})
                if methode == "Target.attachedToTarget":
                    info, s = p["targetInfo"], p["sessionId"]
                    nom = info["url"]
                    genre[s] = "worker-dessus" if "worker-dessus" in nom or nom.startswith("blob:") else "worker-calcul" if "worker-calcul" in nom else info["type"]
                    await preparer(s)
                    if fenetre["n"] is not None:
                        await demarrer(s)
                    await cdp.appel("Runtime.runIfWaitingForDebugger", {}, s)
                    await cdp.appel("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, s)
                elif methode == "Runtime.consoleAPICalled" and p["type"] == "log":
                    texte = " ".join(str(a.get("value", "")) for a in p["args"])
                    if texte.startswith("PROFIL-DEBUT"):
                        fenetre["n"] = int(texte.split()[1])
                        for s in list(genre):
                            await demarrer(s)
                    elif texte.startswith("PROFIL-FIN"):
                        n = fenetre["n"]
                        fenetre["n"] = None
                        resultats[n] = {}
                        for s in list(actives):
                            r = await cdp.appel("Profiler.stop", {}, s)
                            if "result" in r:
                                resultats[n][s] = (genre.get(s, "?"), r["result"]["profile"])
                        actives.clear()
                elif methode == "Inspector.targetCrashed":
                    print("Page plantée")
                    break
                if serveur.poll() is not None and fenetre["n"] is None:
                    fini = True
            await cdp.appel("Browser.close")
            lecteur.cancel()
    finally:
        serveur.terminate()
        subprocess.run(["systemctl", "--user", "stop", f"{unite}.scope"], stderr=subprocess.DEVNULL, check=False)
        chrome.wait(timeout=30) if chrome.poll() is None else None
        shutil.rmtree(profil_chrome, ignore_errors=True)

    print("ralentissement CDP par fil :", {genre.get(k, k): v for k, v in bridage.items()} if BRIDE else "aucun")
    bilan = {}
    for n, sessions in sorted(resultats.items()):
        par_genre = {}
        for s, (g, profil) in sessions.items():
            propre, cumul = analyser(profil)
            total = sum(propre.values())
            idle = sum(v for k, v in propre.items() if k.startswith("(idle)"))
            e = par_genre.setdefault(g, {"actif_ms": 0.0, "propre": {}, "cumul": {}, "fils": 0})
            e["actif_ms"] += total - idle
            e["fils"] += 1
            for k, v in propre.items():
                e["propre"][k] = e["propre"].get(k, 0) + v
            for k, v in cumul.items():
                e["cumul"][k] = e["cumul"].get(k, 0) + v
        bilan[n] = par_genre
    sortie = os.path.join(JOURNAUX, f"profil-{page}{'-bride' if BRIDE else ''}.json")
    resume = {str(n): {g: {"actif_ms": e["actif_ms"], "fils": e["fils"],
                           "propre": dict(sorted(e["propre"].items(), key=lambda x: -x[1])[:60]),
                           "cumul": dict(sorted(e["cumul"].items(), key=lambda x: -x[1])[:60])} for g, e in pg.items()} for n, pg in bilan.items()}
    with open(sortie, "w") as f:
        json.dump(resume, f, indent=1, ensure_ascii=False)
    for n, pg in bilan.items():
        print(f"=== ouverture {n}")
        for g, e in pg.items():
            print(f"  {g} ({e['fils']} fil(s)) : actif {e['actif_ms']:.0f} ms")
            for k, v in sorted(e["propre"].items(), key=lambda x: -x[1])[:12]:
                if not k.startswith(("(idle)", "(program)")) and v >= 5:
                    print(f"      propre {v:7.0f} ms  {k}")
    print("détail :", sortie)


asyncio.run(main(next((a for a in sys.argv[1:] if not a.startswith("--")), "mesure-dessus")))
