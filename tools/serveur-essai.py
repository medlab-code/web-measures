#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Serveur des essais dans un vrai navigateur : sert le dossier du site et écrit sur la
sortie standard les lignes que la page d'essai envoie (POST /journal), en temps réel. La
page envoie « FIN » à la fin : le serveur s'arrête alors (le navigateur peut être fermé).
Une page peut aussi déposer une image (POST /capture/<nom>), écrite dans tests/captures/.

    tools/serveur-essai.py [port]   # puis ouvrir http://127.0.0.1:<port>/tests/navigateur.html
"""

import http.server
import os
import sys
import threading
import urllib.parse


def _load_security_headers():
    """Lit les en-têtes du bloc /* de _headers (sans upgrade-insecure-requests sur HTTP local)."""
    headers, in_root = [], False
    try:
        with open("_headers", encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip("\r\n")
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if not line[0].isspace():
                    in_root = stripped == "/*"
                    continue
                if in_root and ":" in stripped:
                    name, value = (part.strip() for part in stripped.split(":", 1))
                    if name.lower() == "content-security-policy":
                        value = "; ".join(d for d in value.split("; ") if d != "upgrade-insecure-requests")
                    headers.append((name, value))
    except FileNotFoundError:
        pass
    return headers


_SECURITY_HEADERS = []


# Cas du cœur Rust gardés hors du dépôt (tools/cas-decodage.py, tools/cas-autotilt.py) : servis sous /cas-rust/ depuis
# ${XDG_CACHE_HOME:-~/.cache}/web-measures/cas-rust/, sans copie ni lien dans le dépôt.
CAS_RUST = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "web-measures", "cas-rust")


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        chemin = urllib.parse.unquote(urllib.parse.urlsplit(path).path)
        if chemin.startswith("/cas-rust/"):
            relatif = os.path.normpath(chemin[len("/cas-rust/"):])
            if relatif.startswith("..") or os.path.isabs(relatif):
                return os.devnull
            return os.path.join(CAS_RUST, relatif)
        return super().translate_path(path)

    def do_POST(self):
        if self.path.startswith("/capture/"):  # image d'une page d'essai, gardée dans tests/captures/ (hors dépôt)
            name = os.path.basename(self.path[len("/capture/"):])
            os.makedirs(os.path.join("tests", "captures"), exist_ok=True)
            with open(os.path.join("tests", "captures", name), "wb") as f:
                f.write(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self.send_response(204)
            self.end_headers()
            return
        if self.path != "/journal":
            self.send_error(404)
            return
        text = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
        print(text, flush=True)
        self.send_response(204)
        self.end_headers()
        if text.strip() == "FIN" or text.startswith("ERREUR"):
            threading.Thread(target=self.server.shutdown).start()

    def end_headers(self):
        # Fichiers du site jamais repris du cache : un profil de navigateur réutilisé garde les tuiles, pas le code
        self.send_header("Cache-Control", "no-store")
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/index.html") or path.startswith("/src/worker-"):
            for name, value in _SECURITY_HEADERS:
                self.send_header(name, value)
        super().end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    _SECURITY_HEADERS = _load_security_headers()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
