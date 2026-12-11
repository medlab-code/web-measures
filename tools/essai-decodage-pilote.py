#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
# Outil de mesure lancé seul, une étape après l'autre : les appels bloquants dans les fonctions async sont voulus.
# ruff: noqa: ASYNC210, ASYNC220, ASYNC221, ASYNC230, ASYNC251
"""Pilote de tests/essai-decodage.html (étape 2a de docs/COEUR-RUST.md) : un Chrome neuf par méthode, pour lire sa
mémoire de pointe (memory.peak du cgroup de Chrome, tous processus compris, base de Chrome comprise, et VmHWM
de chaque type de processus : le rendu, qui porte le Worker, est le chiffre utile),
puis un passage bridé (comme tools/profil-mesure.py --bride : taskset 0-3 et Emulation.setCPUThrottlingRate de 2 sur la
page et ses Workers ; le décodeur natif de createImageBitmap n'est ralenti que par taskset).

Lancer : python3 tools/essai-decodage-pilote.py [normal|bride]   (les deux par défaut ; ni essais.sh ni serveur-essai.py ne doivent tourner)
Écrit les lignes MESURE et les pointes dans ${TMPDIR:-/tmp}/web-measures-essais/essai-decodage-pilote.log.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

PORT = 8792
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPTIONS = os.environ.get("CHROME_OPTIONS", "--use-angle=vulkan --enable-features=Vulkan --ignore-gpu-blocklist").split()
JOURNAUX = os.path.join(os.environ.get("TMPDIR", "/tmp"), "web-measures-essais")
TAUX = 2
# (jetons de la page, bridé ?) : une méthode par Chrome en mode normal (mémoire), toutes les méthodes en mode bridé
PASSES = [(j, False) for j in ("vide", "A-pixelated", "A-low", "A-medium", "A-high", "B")] + [("bride", True)]


class Cdp:
    def __init__(self, ws):
        self.ws, self.n, self.attente, self.sortie = ws, 0, {}, None

    async def lire(self):
        async for texte in self.ws:
            m = json.loads(texte)
            if "id" in m and m["id"] in self.attente:
                self.attente.pop(m["id"]).set_result(m)
            elif m.get("method") == "Target.attachedToTarget":
                asyncio.create_task(self.ralentir(m["params"]["sessionId"]))

    async def ralentir(self, session):
        """Worker apparu, arrêté au départ : ralenti, puis lâché."""
        e = await self.appel("Emulation.setCPUThrottlingRate", {"rate": TAUX}, session)
        if self.sortie:
            self.sortie.write(f"ralentissement du Worker : {'ERREUR ' + e['error']['message'] if 'error' in e else 'ok'}\n")
        await self.appel("Runtime.runIfWaitingForDebugger", {}, session)

    async def appel(self, methode, params=None, session=None):
        self.n += 1
        envoi = {"id": self.n, "method": methode, "params": params or {}}
        if session:
            envoi["sessionId"] = session
        futur = asyncio.get_running_loop().create_future()
        self.attente[self.n] = futur
        await self.ws.send(json.dumps(envoi))
        return await futur


def processus_chrome(profil):
    """(pid du processus principal du Chrome de ce profil, pids de tous ses descendants, principal compris). Chrome se
    range lui-même dans son propre scope systemd (app-…) : le scope de systemd-run ne contient que son lanceur."""
    parents = {}
    principal = None
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                parents[int(pid)] = int(f.read().rsplit(")", 1)[1].split()[1])
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                ligne = f.read()
        except OSError:
            continue
        if f"--user-data-dir={profil}".encode() in ligne and b"--type=" not in ligne:
            principal = int(pid)
    tous = {principal} if principal else set()
    changement = True
    while changement:
        changement = False
        for pid, parent in parents.items():
            if parent in tous and pid not in tous:
                tous.add(pid)
                changement = True
    return principal, tous


def pointes_processus(pids):
    """Pointe de mémoire résidente (VmHWM, Mo) du plus gros processus de chaque type de Chrome."""
    pointes = {}
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                trouve = re.search(rb"--type=([\w-]+)", f.read())  # Chrome réécrit le titre : arguments non séparés par \0
                type_ = trouve.group(1).decode() if trouve else "navigateur"
            with open(f"/proc/{pid}/status") as f:
                hwm = next(int(ligne.split()[1]) for ligne in f if ligne.startswith("VmHWM:")) / 1024
        except (OSError, StopIteration):
            continue
        pointes[type_] = max(pointes.get(type_, 0), hwm)
    return pointes


def pointe_scope(principal):
    """memory.peak (Mo) du cgroup de Chrome (tous ses processus, cache de fichiers compris)."""
    try:
        with open(f"/proc/{principal}/cgroup") as f:
            chemin = f.read().strip().split("::")[1]
        with open(f"/sys/fs/cgroup{chemin}/memory.peak") as f:
            return int(f.read()) / 2**20
    except (OSError, IndexError, TypeError):
        return None


async def passe(jetons, bride, sortie):
    journal = os.path.join(JOURNAUX, "essai-decodage-pilote-serveur.log")
    serveur = subprocess.Popen([sys.executable, "tools/serveur-essai.py", str(PORT)], cwd=RACINE,
                               stdout=open(journal, "w"), stderr=subprocess.STDOUT)  # noqa: SIM115
    time.sleep(0.7)
    profil = tempfile.mkdtemp(prefix="decodage-")
    unite = f"essai-decodage-{os.getpid()}"
    chrome = subprocess.Popen([*(["taskset", "-c", "0-3"] if bride else []), "systemd-run", "--user", "--scope", "--quiet",
                               f"--unit={unite}", "-p", "MemoryMax=6G", "-p", "MemorySwapMax=1G", "setsid", "google-chrome",
                               "--headless=new", *OPTIONS, f"--user-data-dir={profil}", "--no-first-run",
                               "--remote-debugging-port=0", "--window-size=1400,1000", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pointe, processus = None, {}
    try:
        fichier_port = os.path.join(profil, "DevToolsActivePort")
        for _ in range(100):
            if os.path.exists(fichier_port):
                break
            time.sleep(0.2)
        with open(fichier_port) as f:
            port = f.read().split()[0]
        url = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=5))["webSocketDebuggerUrl"]
        async with websockets.connect(url, max_size=None) as ws:
            cdp = Cdp(ws)
            lecteur = asyncio.create_task(cdp.lire())
            cible = (await cdp.appel("Target.createTarget", {"url": "about:blank"}))["result"]["targetId"]
            session = (await cdp.appel("Target.attachToTarget", {"targetId": cible, "flatten": True}))["result"]["sessionId"]
            if bride:
                await cdp.appel("Emulation.setCPUThrottlingRate", {"rate": TAUX}, session)
                cdp.sortie = sortie
                await cdp.appel("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, session)
            await cdp.appel("Page.enable", {}, session)
            await cdp.appel("Page.navigate", {"url": f"http://127.0.0.1:{PORT}/tests/essai-decodage.html#{jetons}"}, session)
            debut = time.time()
            while serveur.poll() is None and time.time() - debut < 900:
                await asyncio.sleep(0.5)
            principal, pids = processus_chrome(profil)
            pointe = pointe_scope(principal)
            processus = pointes_processus(pids)
            await cdp.appel("Browser.close")
            lecteur.cancel()
    finally:
        serveur.terminate()
        subprocess.run(["systemctl", "--user", "stop", f"{unite}.scope"], stderr=subprocess.DEVNULL, check=False)
        if chrome.poll() is None:
            chrome.wait(timeout=30)
        shutil.rmtree(profil, ignore_errors=True)
    with open(journal) as f:
        for ligne in f:
            if ligne.startswith(("MESURE", "ÉCHEC", "ERREUR", "machine", "contrôles")):
                sortie.write(ligne)
    sortie.write(f"PROCESSUS {jetons} : " + ", ".join(f"{t} {v:.0f} Mo" for t, v in sorted(processus.items())) + "\n")
    sortie.write(f"POINTE {jetons} : {pointe:.0f} Mo\n" if pointe is not None else f"POINTE {jetons} : illisible\n")
    sortie.flush()


async def main():
    os.makedirs(JOURNAUX, exist_ok=True)
    with open(os.path.join(JOURNAUX, "essai-decodage-pilote.log"), "w") as sortie:
        for jetons, bride in PASSES:
            if len(sys.argv) > 1 and (sys.argv[1] == "bride") != bride:
                continue
            sortie.write(f"=== {jetons}\n")
            await passe(jetons, bride, sortie)


asyncio.run(main())
