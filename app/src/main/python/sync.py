"""Scarica i nuovi avvisi e li mette nell'archivio del telefono."""
import json
import threading
import time

import host
from i18n import LABELS, t
from yi_api import REGIONS, TOKEN_EXPIRED, YiApi, YiError, hash_password

FIRST_DAYS = 7        # quanto indietro andare al primo avvio
MAX_DAYS = 30         # limite del server
OVERLAP = 3600        # si rilegge l'ultima ora: il video arriva dopo l'avviso
MAX_TRIES = 6
PAGE = 100


class Sync:
    def __init__(self, store, api_class=YiApi):
        self.store = store
        self.api_class = api_class
        self.lock = threading.Lock()
        self.running = False
        self.progress = ""
        self.percent = 0

    # --- accesso
    def login(self, account, password, region=""):
        h = hash_password(password)
        region, api, cams = self._find(account, h, [region] if region else list(REGIONS))
        old = self.store.get("account")
        if old and old != account:
            self.store.wipe()
        self.store.set("account", account)
        self._use(region, api, h, cams)
        self.store.set("error", "")

    def _find(self, account, password_hash, regions):
        """Ogni regione YI ha il suo archivio, e l'accesso puo' riuscire anche in quella
        sbagliata: vale la prima che ha delle telecamere."""
        empty, error = None, None
        for region in regions:
            api = self.api_class(region)
            try:
                api.login(account, password_hash)
                cams = api.cameras()
            except YiError as e:
                error = error or e
                continue
            if cams:
                return region, api, cams
            empty = empty or (region, api, cams)
        if empty:
            return empty
        raise error

    def _use(self, region, api, password_hash, cams):
        if self.store.get("region") != region:
            self.store.x("DELETE FROM kv WHERE k='cursor'")  # altro server: si riparte da capo
        self.store.set("region", region)
        self.store.set("searched", bool(cams))
        self._save(api.session, password_hash)
        self.store.save_cameras(cams)

    def _cameras(self):
        cams = self._call(lambda api: api.cameras())
        if not cams and not self.store.get("searched"):
            self.store.set("searched", True)
            pwd = json.loads(host.unseal(self.store.get("secret")))["pwd"]
            others = [r for r in REGIONS if r != self.store.get("region")]
            try:
                region, api, cams = self._find(self.store.get("account"), pwd, others)
            except YiError:
                return []
            if cams:
                self._use(region, api, pwd, cams)
        return cams

    def _save(self, session, password_hash):
        self.store.set("secret", host.seal(json.dumps({"session": session, "pwd": password_hash})))

    def logged_in(self):
        return bool(self.store.get("secret"))

    def _call(self, fn):
        """Esegue fn(api); se la sessione e' scaduta rientra da solo una volta."""
        secret = json.loads(host.unseal(self.store.get("secret")))
        api = self.api_class(self.store.get("region", "EU"), secret["session"])
        try:
            return fn(api)
        except YiError as e:
            if e.code != TOKEN_EXPIRED:
                raise
        api.login(self.store.get("account"), secret["pwd"])
        self._save(api.session, secret["pwd"])
        return fn(api)

    def live_info(self, uid):
        return self._call(lambda api: api.live_info(uid))

    # --- sincronizzazione
    def run(self):
        """Ritorna quanti avvisi nuovi ha trovato, -1 se non ha potuto lavorare."""
        if not self.logged_in() or not self.lock.acquire(blocking=False):
            return -1
        self.running = True
        try:
            count = self._run()
            self.store.set("last_sync", int(time.time()))
            self.store.set("error", "")
            return count
        except YiError as e:
            self.store.set("error", str(e))
            return -1
        except Exception as e:  # il servizio in background non deve mai cadere
            self.store.set("error", "%s: %s" % (type(e).__name__, e))
            return -1
        finally:
            self.running = False
            self.progress = ""
            self.percent = 0
            self.lock.release()

    def _run(self):
        st = self.store
        cfg = st.settings()
        self.progress = t("Aggiorno")
        st.save_cameras(self._cameras())
        end = int(time.time()) + 60
        cursor = st.get("cursor")
        first = cursor is None
        start = end - FIRST_DAYS * 86400 if first else max(cursor - OVERLAP, end - MAX_DAYS * 86400)

        self.progress = t("Aggiorno")
        found = self._list(start, end)
        fresh = [a for a in found if st.add_alert(a)]
        if first:  # lo storico recuperato all'inizio non e' "da vedere"
            for a in fresh:
                st.x("UPDATE alerts SET seen=1 WHERE id=?", a["id"])
        cams = {c["uid"]: c for c in st.q("SELECT * FROM cameras")}

        st.clean_up()
        st.forget_missing()
        if cfg["gallery"]:
            st.move_to_gallery()

        # Prima le foto (piccole) con la notifica, poi i video.
        for n, a in enumerate(found):
            self.progress = t("Foto %s di %s", n + 1, len(found))
            self.percent = 5 + 25 * n // len(found)
            self._fetch(a, "photo")
        if cfg["notify"] and not first:
            for a in sorted(fresh, key=lambda x: x["time"]):
                cam = cams.get(a["uid"], {"name": "Telecamera", "notify": 1})
                if cam["notify"]:
                    row = st.alert(a["id"])
                    host.notify(a["id"], "%s · %s" % (t(LABELS[a["kind"]]), cam["name"]),
                                time.strftime("%H:%M:%S", time.localtime(a["time"] / 1000)),
                                st.path(row["photo"]) if row else "")
        # Gli avvisi sono salvati: da qui in poi un errore non li fa perdere.
        st.set("cursor", end)

        if not cfg["wifi_only"] or host.unmetered():
            for n, a in enumerate(found):
                self.progress = t("Video %s di %s", n + 1, len(found))
                self.percent = 30 + 70 * n // len(found)
                self._fetch(a, "video")
            self._retry({a["id"] for a in found})
        st.prune(cfg["keep_days"])
        return len(fresh)

    def _list(self, start, end):
        out, to = {}, end
        while to >= start:
            page = self._call(lambda api: api.alerts(start, to, PAGE))
            before = len(out)
            for a in page:
                out[a["id"]] = a
            if len(page) < PAGE or len(out) == before:
                break
            to = min(a["time"] for a in page) // 1000
        return sorted(out.values(), key=lambda a: -a["time"])

    def _fetch(self, a, what):
        """Scarica un media se manca. Un errore non ferma gli altri."""
        row = self.store.alert(a["id"])
        if not row or row[what] or not a[what + "_url"] or row["tries"] >= MAX_TRIES:
            return
        if what == "video" and self.store.settings()["gallery"] and self.store.adopt(row):
            return
        try:
            data, ext = self.api_class.download(a[what + "_url"], a[what + "_pwd"],
                                                a["hls"] and what == "video")
            if what == "photo":
                ext = "jpg"
                if data[:2] != b"\xff\xd8" and data[:4] != b"\x89PNG":
                    raise YiError("Foto non decifrata")
            elif ext == "mp4" and data[4:8] != b"ftyp":
                raise YiError("Video non decifrato")
            self.store.save_media(row, what, data, ext)
        except (YiError, OSError, ValueError) as e:
            self.store.x("UPDATE alerts SET tries=tries+1 WHERE id=?", a["id"])
            self.store.set("media_error", "%s: %s" % (what, e))

    def _retry(self, done):
        """Media rimasti indietro: i link scadono, quindi si richiede l'avviso."""
        rows = self.store.q("SELECT * FROM alerts WHERE deleted=0 AND tries<? AND "
                            "((has_video=1 AND video IS NULL) OR (has_photo=1 AND photo IS NULL)) "
                            "ORDER BY time DESC LIMIT 60", MAX_TRIES)
        for r in rows:
            if r["id"] in done:
                continue
            self.progress = t("Aggiorno")
            sec = r["time"] // 1000
            match = [a for a in self._call(lambda api: api.alerts(sec - 5, sec + 5, 100))
                     if a["id"] == r["id"]]
            if not match:
                self.store.x("UPDATE alerts SET tries=tries+1 WHERE id=?", r["id"])
            for a in match:
                self._fetch(a, "photo")
                self._fetch(a, "video")
