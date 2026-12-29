"""Server locale (solo 127.0.0.1) che alimenta l'interfaccia dentro l'app.

Ogni indirizzo inizia con un codice casuale: le altre app del telefono non lo sanno.
"""
import json
import os
import pkgutil
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import host
import i18n
from i18n import LABELS, t
from yi_api import YiError

MIME = {".jpg": "image/jpeg", ".mp4": "video/mp4", ".ts": "video/mp2t"}


class App:
    def __init__(self, store, sync, updater=None):
        self.store, self.sync, self.updater = store, sync, updater
        self.key = secrets.token_urlsafe(24)

    def start(self):
        app = self

        class Handler(_Handler):
            pass
        Handler.app = app
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d/%s/" % (srv.server_port, self.key)

    # --- dati per l'interfaccia
    def state(self):
        s = self.store
        cams = s.q("""SELECT c.*, (SELECT COUNT(*) FROM alerts a WHERE a.uid=c.uid AND deleted=0) n,
                      (SELECT COUNT(*) FROM alerts a WHERE a.uid=c.uid AND deleted=0 AND seen=0) unseen,
                      (SELECT MAX(time) FROM alerts a WHERE a.uid=c.uid AND deleted=0) last,
                      (SELECT id FROM alerts a WHERE a.uid=c.uid AND deleted=0
                       AND photo IS NOT NULL ORDER BY time DESC LIMIT 1) shot
                      FROM cameras c ORDER BY name""")
        for c in cams:
            c["seen_live"] = s.shot_time(c["uid"])
        return {"logged_in": self.sync.logged_in(), "account": s.get("account", ""), "region": s.get("region", ""), "version": host.version(), "update": self.updater.state() if self.updater else None, "live": host.live_available(), "can_gallery": bool(host.gallery_dir()),
                "cameras": cams,
                "kinds": [r["kind"] for r in s.q("SELECT kind FROM alerts WHERE deleted=0 "
                                                 "GROUP BY kind ORDER BY COUNT(*) DESC")], "settings": s.settings(), "labels": {k: t(v) for k, v in LABELS.items()},
                "last_sync": s.get("last_sync", 0), "error": s.get("error", ""),
                "media_error": s.get("media_error", ""),
                "running": self.sync.running, "progress": self.sync.progress,
                "percent": self.sync.percent}

    @staticmethod
    def _where(p):
        w, args = ["deleted=0"], []
        for name in ("uid", "kind", "day"):
            if p.get(name):
                w.append(name + "=?")
                args.append(p[name])
        if p.get("fav"):
            w.append("fav=1")
        if p.get("unseen"):
            w.append("seen=0")
        return w, args

    def alerts(self, p):
        w, args = self._where(p)
        if p.get("before"):
            w.append("time<?")
            args.append(int(p["before"]))
        return self.store.q("SELECT id,uid,time,day,kind,note,has_video,seen,fav,tries,"
                            "photo IS NOT NULL photo, video IS NOT NULL video, "
                            "COALESCE(video LIKE '%.ts',0) ts FROM alerts WHERE "
                            + " AND ".join(w) + " ORDER BY time DESC LIMIT 80", *args)

    def queue(self, p):
        """Video da rivedere di seguito, dal piu' vecchio."""
        w, args = self._where(p)
        return [r["id"] for r in self.store.q(
            "SELECT id FROM alerts WHERE video IS NOT NULL AND " + " AND ".join(w)
            + " ORDER BY time LIMIT 500", *args)]

    def days(self, p):
        w, args = self._where({k: v for k, v in p.items() if k != "day"})
        return self.store.q("SELECT day, COUNT(*) n FROM alerts WHERE " + " AND ".join(w)
                            + " GROUP BY day ORDER BY day DESC LIMIT 400", *args)

    def post(self, what, b):
        s = self.store
        if what == "login":
            try:
                self.sync.login(b["account"].strip(), b["password"], b.get("region", ""))
            except YiError as e:
                if e.code == -1:
                    raise
                raise YiError(t("YI ha rifiutato l'accesso (codice %s). Controlla email, "
                                "password e regione.", e.code), e.code)
            self._sync_bg()
            host.reschedule()
        elif what == "logout":
            s.x("DELETE FROM kv WHERE k='secret'")
        elif what == "sync":
            if not s.q("SELECT 1 FROM cameras"):
                s.set("searched", False)
            self._sync_bg()
        elif what == "settings":
            cfg = s.settings()
            cfg.update(interval=max(1, int(b.get("interval", cfg["interval"]))),
                       keep_days=max(0, int(b.get("keep_days", cfg["keep_days"]))),
                       wifi_only=bool(b.get("wifi_only", cfg["wifi_only"])),
                       notify=bool(b.get("notify", cfg["notify"])),
                       gallery=bool(b.get("gallery", cfg["gallery"])),
                       lang=str(b.get("lang", cfg["lang"])))
            s.set("settings", cfg)
            if "lang" in b:
                i18n.use(cfg["lang"], host.device_language())
            else:
                host.reschedule()
        elif what == "camera":
            s.x("UPDATE cameras SET notify=? WHERE uid=?", int(bool(b["notify"])), b["uid"])
        elif what == "fav":
            s.x("UPDATE alerts SET fav=? WHERE id=?", int(bool(b["on"])), b["id"])
        elif what == "seen":
            s.x("UPDATE alerts SET seen=1 WHERE id=?", b["id"])
        elif what == "update":
            self.updater.start()
        elif what == "opened":
            self.updater.opened()
        elif what == "update_later":
            self.updater.later()
        elif what == "update_check":
            if not self.updater.check(force=True):
                raise YiError(t("Rete non raggiungibile"), -1)
            s.set("update_later", "")
        elif what == "seen_all":
            w, args = self._where({"uid": b.get("uid", "")})
            s.x("UPDATE alerts SET seen=1 WHERE " + " AND ".join(w), *args)
        elif what == "retry":
            s.x("UPDATE alerts SET tries=0 WHERE id=?", b["id"])
            self._sync_bg()
        elif what == "delete":
            s.delete(b["id"])
        else:
            raise KeyError(what)
        return {"ok": True}

    def _sync_bg(self):
        threading.Thread(target=self.sync.run, daemon=True).start()


class _Handler(BaseHTTPRequestHandler):
    app = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _route(self):
        u = urlsplit(self.path)
        parts = u.path.split("/")
        if len(parts) < 3 or not secrets.compare_digest(parts[1].encode(), self.app.key.encode()):
            return None, None
        return parts[2:], {k: v[0] for k, v in parse_qs(u.query).items()}

    def _send(self, code, body, mime="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, p = self._route()
        if path is None:
            return self._send(404, {"error": "?"})
        app = self.app
        if path == [""]:
            html = pkgutil.get_data("web", "index.html").decode("utf-8")
            texts = json.dumps(i18n.page(), ensure_ascii=False).replace("<", "\\u003c")
            return self._send(200, html.replace('"/*TESTI*/"', texts).encode("utf-8"),
                              "text/html; charset=utf-8")
        if path[0] == "api":
            fn = {"state": lambda: app.state(), "alerts": lambda: app.alerts(p),
                  "days": lambda: app.days(p), "queue": lambda: app.queue(p), "usage": lambda: {"bytes": app.store.usage()},
                  "alert": lambda: app.store.alert(p.get("id", ""))}.get(path[1])
            return self._send(200, fn()) if fn else self._send(404, {"error": "?"})
        if path[0] == "media" and len(path) == 3 and path[1] == "camera":
            return self._file(app.store.shot_path(path[2]))
        if path[0] == "media" and len(path) == 3 and path[1] in ("photo", "video"):
            a = app.store.alert(path[2])
            if a and a[path[1]]:
                return self._file(app.store.path(a[path[1]]))
        self._send(404, {"error": "non trovato"})

    def do_POST(self):
        path, _ = self._route()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path is None or len(path) != 2 or path[0] != "api":
            return self._send(404, {"error": "?"})
        try:
            self._send(200, self.app.post(path[1], json.loads(body or b"{}")))
        except YiError as e:
            self._send(400, {"error": str(e)})
        except (KeyError, ValueError, TypeError) as e:
            self._send(400, {"error": "Richiesta non valida: %s" % e})

    def _file(self, path):
        """Con Range, indispensabile per spostarsi avanti e indietro nel video."""
        try:
            f = open(path, "rb")
        except OSError:
            return self._send(404, {"error": "file mancante"})
        with f:
            size = os.fstat(f.fileno()).st_size
            start, end, code = 0, size - 1, 200
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2) or end), end)
                else:
                    start = max(0, size - int(m.group(2)))
                code = 206
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(code)
            self.send_header("Content-Type", MIME.get(os.path.splitext(path)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "private, max-age=86400")
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
