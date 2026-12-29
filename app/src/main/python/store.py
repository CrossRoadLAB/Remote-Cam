"""Archivio locale: SQLite per i dati, una cartella per foto e video."""
import json
import os
import re
import shutil
import sqlite3
import threading
import time

import host
from i18n import LABELS, t

DEFAULTS = {"interval": 5, "keep_days": 0, "wifi_only": False, "notify": True,
            "gallery": True, "lang": ""}


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Store:
    def __init__(self, root):
        self.root = root
        self.media = os.path.join(root, "media")
        self.shots = os.path.join(root, "anteprime")
        os.makedirs(self.media, exist_ok=True)
        os.makedirs(self.shots, exist_ok=True)
        self.lock = threading.RLock()
        self.gallery_lock = threading.RLock()
        self.db = sqlite3.connect(os.path.join(root, "archivio.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
                CREATE TABLE IF NOT EXISTS cameras(
                    uid TEXT PRIMARY KEY, name TEXT, model TEXT, online INT, ip TEXT,
                    ssid TEXT, firmware TEXT, notify INT DEFAULT 1);
                CREATE TABLE IF NOT EXISTS alerts(
                    id TEXT PRIMARY KEY, uid TEXT, time INT, day TEXT, kind TEXT, note TEXT,
                    has_photo INT, has_video INT, photo TEXT, video TEXT,
                    tries INT DEFAULT 0, seen INT DEFAULT 0, fav INT DEFAULT 0,
                    deleted INT DEFAULT 0);
                CREATE INDEX IF NOT EXISTS alerts_time ON alerts(time);
            """)

    def q(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, *args):
        with self.lock, self.db:
            return self.db.execute(sql, args).rowcount

    # --- valori singoli
    def get(self, key, default=None):
        r = self.q("SELECT v FROM kv WHERE k=?", key)
        return json.loads(r[0]["v"]) if r else default

    def set(self, key, value):
        self.x("INSERT OR REPLACE INTO kv VALUES(?,?)", key, json.dumps(value))

    def settings(self):
        return dict(DEFAULTS, **(self.get("settings") or {}))

    # --- telecamere
    def save_cameras(self, cams):
        with self.lock:
            for c in cams:
                self.x("""INSERT INTO cameras(uid,name,model,online,ip,ssid,firmware)
                    VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(uid) DO UPDATE SET name=excluded.name, model=excluded.model,
                    online=excluded.online, ip=excluded.ip, ssid=excluded.ssid,
                    firmware=excluded.firmware""", c["uid"], c["name"], c["model"],
                       int(c["online"]), c["ip"], c["ssid"], c["firmware"])
            known = {c["uid"] for c in cams}
            for r in self.q("SELECT uid FROM cameras"):
                if r["uid"] not in known:
                    self.x("DELETE FROM cameras WHERE uid=?", r["uid"])

    def shot_path(self, uid):
        """Ultima immagine vista in diretta: una sola per telecamera, sempre sovrascritta."""
        return os.path.join(self.shots, re.sub(r"[^A-Za-z0-9-]", "", uid) + ".jpg")

    def shot_time(self, uid):
        try:
            return int(os.path.getmtime(self.shot_path(uid)) * 1000)
        except OSError:
            return 0

    # --- avvisi
    def add_alert(self, a):
        """True se l'avviso e' nuovo; se c'era gia', aggiorna la presenza dei media."""
        day = time.strftime("%Y-%m-%d", time.localtime(a["time"] / 1000))
        new = self.x("INSERT OR IGNORE INTO alerts(id,uid,time,day,kind,note,has_photo,has_video)"
                     " VALUES(?,?,?,?,?,?,?,?)", a["id"], a["uid"], a["time"], day, a["kind"],
                     a["note"], int(bool(a["photo_url"])), int(bool(a["video_url"])))
        if not new:
            self.x("UPDATE alerts SET has_photo=MAX(has_photo,?), has_video=MAX(has_video,?)"
                   " WHERE id=?", int(bool(a["photo_url"])), int(bool(a["video_url"])), a["id"])
        return bool(new)

    def alert(self, alert_id):
        r = self.q("SELECT * FROM alerts WHERE id=? AND deleted=0", alert_id)
        return r[0] if r else None

    def _gallery_name(self, alert):
        """Cartella e inizio del nome: data, ora e telecamera bastano a riconoscere un video."""
        cam = self.q("SELECT name FROM cameras WHERE uid=?", alert["uid"])
        cam = re.sub(r"[^\w \-]", "", cam[0]["name"]).strip() if cam else ""
        stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(alert["time"] / 1000))
        return os.path.join(host.gallery_dir(), alert["day"]), "%s %s " % (stamp, cam or "Telecamera")

    def adopt(self, alert):
        """Se il video e' gia' in Galleria (app reinstallata, cambio di account) usa quello."""
        if not host.gallery_dir():
            return False
        folder, start = self._gallery_name(alert)
        try:
            names = sorted(n for n in os.listdir(folder) if n.startswith(start)
                           and n.endswith((".mp4", ".ts")))
        except OSError:
            return False
        for name in names:
            path = os.path.join(folder, name)
            if self.q("SELECT 1 FROM alerts WHERE video=?", path):
                continue
            try:
                with open(path, "rb") as f:
                    if not f.read(1):
                        continue
            except OSError:
                continue
            self.x("UPDATE alerts SET video=?, has_video=1 WHERE id=?", path, alert["id"])
            return True
        return False

    def _to_gallery(self, alert, data, ext):
        with self.gallery_lock:         # mai insieme alla pulizia degli avanzi
            return self._write_gallery(alert, data, ext)

    def _write_gallery(self, alert, data, ext):
        """Ritorna il percorso, o None se la Galleria non e' disponibile."""
        if not host.gallery_dir():
            return None
        folder, start = self._gallery_name(alert)
        name = start + t(LABELS[alert["kind"]]).lower()
        for n in range(1, 50):
            path = os.path.join(folder, "%s%s.%s" % (name, " (%d)" % n if n > 1 else "", ext))
            try:
                os.makedirs(folder, exist_ok=True)
                f = open(path, "xb")
            except FileExistsError:
                continue
            except OSError:
                return None
            self.set("writing", path)       # se l'app muore qui, clean_up() toglie il pezzo
            try:
                with f:
                    f.write(data)
            except OSError:
                _remove(path)
                return None
            self.x("UPDATE alerts SET video=? WHERE id=?", path, alert["id"])
            self.set("writing", "")
            host.scan(path)
            return path
        return None

    def clean_up(self):
        with self.gallery_lock:
            self._clean_up()

    def _clean_up(self):
        """Niente avanzi: file scritti a meta' e file privati che nessun avviso usa."""
        path = self.get("writing", "")
        if path:
            if not self.q("SELECT 1 FROM alerts WHERE video=?", path):
                _remove(path)
            self.set("writing", "")
        used = {self.path(v) for r in self.q("SELECT photo, video FROM alerts")
                for v in (r["photo"], r["video"]) if v}
        for base, _, files in os.walk(self.media):
            for name in files:
                if os.path.join(base, name) not in used:
                    _remove(os.path.join(base, name))

    def to_gallery(self, alert_id):
        """Sposta (non copia) un video in Galleria. Ritorna dove si trova."""
        a = self.alert(alert_id)
        if a and a["video"] and not a["video"].startswith("/"):
            self._move(a)
            a = self.alert(alert_id)
        return self.path(a["video"]) if a and a["video"] else ""

    def _move(self, a):
        old = self.path(a["video"])
        try:
            with open(old, "rb") as f:
                data = f.read()
        except OSError:
            return True
        if not self._to_gallery(a, data, old.rsplit(".", 1)[1]):
            return False
        _remove(old)
        return True

    def move_to_gallery(self):
        """Porta in Galleria i video salvati prima nella cartella privata."""
        for a in self.q("SELECT * FROM alerts WHERE deleted=0 AND video NOT LIKE '/%'"):
            if not self._move(a):
                return

    def forget_missing(self):
        """Video che l'utente ha cancellato dalla Galleria: non si riscaricano da soli."""
        for a in self.q("SELECT id, video FROM alerts WHERE video LIKE '/%'"):
            if not os.path.exists(a["video"]):
                self.x("UPDATE alerts SET video=NULL, tries=99 WHERE id=?", a["id"])

    def save_media(self, alert, column, data, ext):
        if column == "video" and self.settings()["gallery"]:
            path = self._to_gallery(alert, data, ext)
            if path:
                return path
        folder = os.path.join(self.media, alert["day"])
        os.makedirs(folder, exist_ok=True)
        rel = "%s/%s.%s" % (alert["day"], alert["id"], ext)
        path = os.path.join(self.media, rel)
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        assert column in ("photo", "video")
        self.x("UPDATE alerts SET %s=? WHERE id=?" % column, rel, alert["id"])
        return path

    def path(self, rel):
        # I video in Galleria hanno il percorso completo, che join lascia com'e'.
        return os.path.join(self.media, rel) if rel else ""

    def delete(self, alert_id):
        """Toglie i file ma tiene la riga, cosi' non viene riscaricato."""
        a = self.alert(alert_id)
        if not a:
            return
        for rel in (a["photo"], a["video"]):
            if rel:
                _remove(self.path(rel))
        self.x("UPDATE alerts SET deleted=1, photo=NULL, video=NULL WHERE id=?", alert_id)

    def prune(self, keep_days):
        if keep_days <= 0:
            return
        limit = int((time.time() - keep_days * 86400) * 1000)
        for r in self.q("SELECT id FROM alerts WHERE time<? AND fav=0 AND deleted=0", limit):
            self.delete(r["id"])
        # Oltre 60 giorni il server non li ripropone: la riga vuota non serve piu'.
        self.x("DELETE FROM alerts WHERE deleted=1 AND time<?",
               int((time.time() - (keep_days + 60) * 86400) * 1000))

    def usage(self):
        total = 0
        for a in self.q("SELECT video FROM alerts WHERE video LIKE '/%'"):
            try:
                total += os.path.getsize(a["video"])
            except OSError:
                pass
        for base, _, files in os.walk(self.media):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(base, f))
                except OSError:
                    pass
        return total

    def wipe(self):
        """Cambio di account. I video gia' in Galleria restano all'utente."""
        shutil.rmtree(self.media, ignore_errors=True)
        os.makedirs(self.media, exist_ok=True)
        for name in os.listdir(self.shots):
            _remove(os.path.join(self.shots, name))
        for table in ("alerts", "cameras", "kv"):
            self.x("DELETE FROM " + table)
