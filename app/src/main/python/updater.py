"""Aggiornamenti dalle release di GitHub.

L'APK viene accettato solo se arriva dalla repository del progetto, ha la misura e l'impronta
dichiarate e (lo controlla Android) e' firmato con la stessa chiave dell'app installata.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.request

import host
from i18n import t

REPO = "CrossRoadLAB/Remote-Cam"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
DOWNLOADS = "https://github.com/%s/releases/download/" % REPO
EVERY = 6 * 3600          # in background
ON_OPEN = 10 * 60         # quando si apre l'app (GitHub accetta 60 richieste l'ora)
REMIND = 24 * 3600        # dopo "Piu' tardi"
MAX_SIZE = 200 * 1024 * 1024


def numbers(version):
    return [int(n) for n in re.findall(r"\d+", version)]


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={
        "User-Agent": "RemoteCam", "Accept": "application/vnd.github+json"
        if url == API else "application/octet-stream"}), timeout=30)


class Updater:
    def __init__(self, store):
        self.store = store
        self.file = os.path.join(store.root, "aggiornamento.apk")
        self.busy, self.percent, self.message = False, 0, ""
        if not self.pending() and os.path.exists(self.file):
            os.remove(self.file)            # aggiornamento gia' installato

    def pending(self):
        """La versione nuova conosciuta, se e' davvero piu' nuova di questa."""
        u = self.store.get("update")
        return u if u and numbers(u["version"]) > numbers(host.version()) else None

    def check(self, force=False, every=EVERY):
        """Ritorna True se il controllo e' riuscito (anche quando non c'e' niente di nuovo)."""
        if not force and time.time() - self.store.get("update_checked", 0) < every:
            return True
        try:
            with _open(API) as r:
                release = json.loads(r.read(1024 * 1024).decode("utf-8"))
            apk = next(a for a in release["assets"] if a["name"].endswith(".apk")
                       and a["browser_download_url"].startswith(DOWNLOADS))
            self.store.set("update", {
                "version": release["tag_name"].lstrip("v"), "url": apk["browser_download_url"],
                "size": int(apk["size"]), "sha": (apk.get("digest") or "").replace("sha256:", ""),
                "notes": (release.get("body") or "")[:1500]})
        except StopIteration:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            return False
        self.store.set("update_checked", int(time.time()))
        return True

    def opened(self):
        """L'app e' appena stata aperta: controlla senza farla aspettare."""
        threading.Thread(target=self.check, kwargs={"every": ON_OPEN}, daemon=True).start()

    def state(self):
        u = self.pending()
        if not u:
            return None
        return {"version": u["version"], "notes": u["notes"], "busy": self.busy,
                "percent": self.percent, "message": self.message,
                "later": self.store.get("update_later", "") == u["version"]
                and time.time() - self.store.get("update_later_time", 0) < REMIND}

    def later(self):
        u = self.pending()
        if u:
            self.store.set("update_later", u["version"])
            self.store.set("update_later_time", int(time.time()))

    def start(self):
        if not self.busy and self.pending():
            self.busy, self.percent, self.message = True, 0, ""
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        u = self.pending()
        try:
            if not self._ready(u):
                self._download(u)
            self.message = {"": "", "permission": t(
                "Consenti a Remote Cam di installare aggiornamenti, poi premi di nuovo Aggiorna."),
            }.get(host.install(self.file), t("Aggiornamento non riuscito"))
        except Exception as e:
            host.log("aggiornamento: %s" % e)
            self.message = t("Aggiornamento non riuscito")
        finally:
            self.busy = False

    def failed(self, detail):
        host.log("installazione: %s" % detail)
        self.message = t("Aggiornamento non riuscito")

    def _ready(self, u):
        """Gia' scaricato (per esempio prima di dare il permesso) e integro."""
        try:
            with open(self.file, "rb") as f:
                data = f.read()
        except OSError:
            return False
        return bool(u["sha"]) and hashlib.sha256(data).hexdigest() == u["sha"]

    def _download(self, u):
        if not u["url"].startswith(DOWNLOADS) or not 0 < u["size"] <= MAX_SIZE:
            raise ValueError("indirizzo o misura non validi")
        sha, done = hashlib.sha256(), 0
        with _open(u["url"]) as r, open(self.file, "wb") as f:
            while True:
                part = r.read(65536)
                if not part:
                    break
                f.write(part)
                sha.update(part)
                done += len(part)
                self.percent = min(100, 100 * done // u["size"])
        if done != u["size"] or (u["sha"] and sha.hexdigest() != u["sha"]):
            os.remove(self.file)
            raise ValueError("file incompleto o diverso da quello pubblicato")
