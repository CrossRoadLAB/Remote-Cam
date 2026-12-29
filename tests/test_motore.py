"""Prova il motore contro un finto server YI che controlla firme e cifratura.

    pip install cryptography pytest && python -m pytest tests
"""
import base64, hashlib, hmac, json, os, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../app/src/main/python"))
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import host, yi_api
from server import App
from store import Store
from sync import Sync

PWD = "0123456789abcdefEXTRA"
JPG = b"\xff\xd8" + os.urandom(1001)
MP4 = b"\0\0\0\x18ftypmp42" + os.urandom(5003)


def enc(data):
    pad = data + bytes(-len(data) % 16)
    e = Cipher(algorithms.AES(PWD[:16].encode()), modes.ECB()).encryptor()
    return len(data).to_bytes(4, "little") + e.update(pad) + e.finalize()


class Fake:
    def __init__(self, cams=True):
        self.cams = cams
        self.alerts, self.token, self.logins, self.fail_video, self.online = [], "t0", 0, False, True
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                u = urlsplit(self.path); p = parse_qsl(u.query, keep_blank_values=True); d = dict(p)
                if u.path == "/p.jpg": return self.out(enc(JPG))
                if u.path == "/v.mp4":
                    return self.send_error(403) if fake.fail_video else self.out(enc(MP4))
                self.out(json.dumps(fake.api(u.path, p, d)).encode())
            def out(self, b):
                self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_port

    def api(self, path, pairs, d):
        if path == "/v4/users/login":
            want = base64.b64encode(hmac.new(b"KXLiUdAsO81ycDyEJAeETC$KklXdz3AC", b"giusta+/", hashlib.sha256).digest()).decode()
            if d["password"] != want: return {"code": 20253}
            self.logins += 1; self.token = "t%d" % self.logins
            return {"code": 20000, "data": {"userid": 77, "token": self.token, "token_secret": "s"}}
        text = "&".join("%s=%s" % kv for kv in pairs if kv[0] != "hmac")
        good = base64.b64encode(hmac.new((self.token + "&s").encode(), text.encode(), hashlib.sha1).digest()).decode()
        if d["hmac"] != good: return {"code": 20202}
        if path == "/v5/devices/list" and not self.cams: return {"code": 20000, "data": []}
        if path == "/v5/devices/list":
            return {"code": 20000, "data": [{"uid": "CAM1", "name": "Ingresso", "online": True, "ipcParam": '{"ip":"192.168.1.20"}'},
                                            {"uid": "CAM2", "name": "Cortile", "online": "false", "ipcParam": {"ip": "192.168.1.21", "ssid": "Casa", "p2p_encrypt": True}}]}
        lo, hi = int(d["from"]) * 1000, int(d["to"]) * 1000 + 999
        rows = sorted((a for a in self.alerts if lo <= a["time"] <= hi), key=lambda a: -a["time"])
        return {"code": 20000, "data": rows[: int(d["limit"])]}

    def add(self, secs_ago, uid="CAM1", sub=2, video=True):
        t = int((time.time() - secs_ago) * 1000)
        self.alerts.append({"uid": uid, "time": t, "type": 0, "sub_type": sub, "pic_urls": self.url + "/p.jpg", "pic_pwd": PWD,
                            "video_urls": self.url + "/v.mp4" if video else "", "video_pwd": PWD})
        return self.alerts[-1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    f = Fake(); monkeypatch.setitem(yi_api.REGIONS, "EU", f.url); host.notifications.clear()
    st = Store(str(tmp_path)); sy = Sync(st); sy.login("io@x.it", "giusta+/", "EU")
    return f, st, sy


def test_password_sbagliata(env):
    with pytest.raises(yi_api.YiError): env[2].login("io@x.it", "no", "EU")

def test_scarica_e_decifra(env):
    f, st, sy = env; f.add(100); f.add(50, "CAM2", 1)
    assert sy.run() == 2 and st.get("error") == ""
    for a in st.q("SELECT * FROM alerts"):
        assert open(st.path(a["photo"]), "rb").read() == JPG
        assert open(st.path(a["video"]), "rb").read() == MP4
    assert host.notifications == []                     # niente raffica al primo avvio

def test_notifica_solo_nuovi_e_per_telecamera(env):
    f, st, sy = env; f.add(100); sy.run(); st.x("UPDATE cameras SET notify=0 WHERE uid='CAM2'")
    f.add(10); f.add(5, "CAM2"); assert sy.run() == 2
    assert [n[1] for n in host.notifications] == ["Persona · Ingresso"]
    assert sy.run() == 0 and len(host.notifications) == 1

def test_molte_pagine(env):
    f, st, sy = env
    for i in range(350): f.add(60 + i * 30, video=False)
    assert sy.run() == 350

def test_sessione_scaduta(env):
    f, st, sy = env; f.token = "altro"; f.add(10)
    assert sy.run() == 1 and f.logins == 2

def test_video_in_ritardo_e_errore(env):
    f, st, sy = env; a = f.add(30, video=False); sy.run()
    assert st.q("SELECT video v FROM alerts")[0]["v"] is None
    a["video_urls"] = f.url + "/v.mp4"; f.fail_video = True; sy.run()
    f.fail_video = False; st.set("cursor", int(time.time()) + 99999); sy.run()   # fuori finestra: lo recupera _retry
    assert st.q("SELECT video v FROM alerts")[0]["v"]

def test_rete_assente(env):
    f, st, sy = env; f.srv.shutdown(); f.srv.server_close()
    assert sy.run() == -1 and "Rete" in st.get("error") and sy.logged_in()

def test_pulizia_ed_eliminati(env):
    f, st, sy = env; old = f.add(6 * 86400); f.add(6 * 86400 + 60); f.add(10); sy.run()
    st.x("UPDATE alerts SET fav=1 WHERE time=?", old["time"]); st.prune(3)
    assert len(st.q("SELECT 1 FROM alerts WHERE deleted=0")) == 2
    sy.run(); assert len(st.q("SELECT 1 FROM alerts WHERE deleted=0")) == 2

def test_server_locale(env):
    f, st, sy = env; f.add(10); sy.run(); url = App(st, sy).start(); aid = st.q("SELECT id FROM alerts")[0]["id"]
    r = urllib.request.urlopen(urllib.request.Request(url + "media/video/" + aid, headers={"Range": "bytes=10-19"}))
    assert r.status == 206 and r.read() == MP4[10:20]
    assert b"giusta" not in urllib.request.urlopen(url + "api/state").read()
    with pytest.raises(urllib.error.HTTPError): urllib.request.urlopen(url.rsplit("/", 2)[0] + "/x/api/state")


@pytest.fixture
def due_server(tmp_path, monkeypatch):
    eu, us = Fake(cams=False), Fake(); host.notifications.clear()
    monkeypatch.setattr("sync.REGIONS", {"EU": eu.url, "USA": us.url})
    monkeypatch.setitem(yi_api.REGIONS, "EU", eu.url); monkeypatch.setitem(yi_api.REGIONS, "USA", us.url)
    st = Store(str(tmp_path)); us.add(3 * 86400); return us, st, Sync(st)

def test_accesso_trova_il_server_giusto(due_server):
    us, st, sy = due_server; sy.login("io@x.it", "giusta+/")
    assert st.get("region") == "USA" and sy.run() == 1

def test_chi_era_gia_entrato_nel_server_sbagliato(due_server):
    us, st, sy = due_server; sy.login("io@x.it", "giusta+/", "EU")
    st.x("DELETE FROM kv WHERE k='searched'"); st.set("cursor", int(time.time()))   # stato lasciato dalla 1.0
    assert sy.run() == 1 and st.get("region") == "USA" and len(st.q("SELECT 1 FROM cameras")) == 2

def test_password_sbagliata_ovunque(due_server):
    with pytest.raises(yi_api.YiError): due_server[2].login("io@x.it", "no")

def test_dettagli_telecamera_testo_oggetto_o_strani(env):
    c = {x["uid"]: x for x in env[1].q("SELECT * FROM cameras")}
    assert c["CAM1"]["ip"] == "192.168.1.20" and c["CAM2"]["ip"] == "192.168.1.21" and c["CAM2"]["online"] == 0
    for strano in (None, "", "non json", "[1]", 5, []): assert yi_api._obj(strano) == {}
    a = yi_api.YiApi._alert({"uid": "X", "time": "1798543878000", "type": "0", "sub_type": "2", "pic_urls": ["u"], "event_desc": {"a": 1}})
    assert a["kind"] == "persona" and a["photo_url"] == "u"

def test_da_vedere_e_coda(env):
    f, st, sy = env; f.add(100); f.add(200, "CAM2"); sy.run(); app = App(st, sy)
    assert sum(c["unseen"] for c in app.state()["cameras"]) == 0        # storico iniziale
    f.add(20); f.add(10); f.add(5, "CAM2", 1); sy.run()
    assert sum(c["unseen"] for c in app.state()["cameras"]) == 3 and app.state()["kinds"] == ["persona", "movimento"]
    q = app.queue({"uid": "CAM1", "unseen": "1"})
    assert len(q) == 2 and st.alert(q[0])["time"] < st.alert(q[1])["time"]
    app.post("seen_all", {"uid": "CAM1"}); assert len(app.queue({"unseen": "1"})) == 1

def test_video_in_galleria(env, tmp_path, monkeypatch):
    f, st, sy = env; f.add(100); sy.run()                               # prima: cartella privata
    old = st.path(st.q("SELECT video v FROM alerts")[0]["v"])
    g = tmp_path / "Movies"; monkeypatch.setattr(host, "gallery_dir", lambda: str(g))
    f.add(5); assert sy.run() == 1
    vids = [r["video"] for r in st.q("SELECT video FROM alerts")]
    assert all(v.startswith(str(g)) and open(v, "rb").read() == MP4 for v in vids) and not os.path.exists(old)
    assert "Ingresso persona.mp4" in vids[0] and st.usage() > 2 * len(MP4)
    os.remove(vids[0]); sy.run(); sy.run()                              # cancellato a mano: non torna
    assert sum(1 for r in st.q("SELECT video v FROM alerts") if r["v"]) == 1
    kept = next(r["v"] for r in st.q("SELECT video v FROM alerts") if r["v"])
    st.wipe(); assert os.path.exists(kept)

def test_galleria_non_scrivibile(env, tmp_path, monkeypatch):
    f, st, sy = env; (tmp_path / "file").write_text("x")
    monkeypatch.setattr(host, "gallery_dir", lambda: str(tmp_path / "file")); f.add(5); sy.run()
    v = st.q("SELECT video v FROM alerts")[0]["v"]; assert v and not v.startswith("/")

def test_pulizia_anche_in_galleria(env, tmp_path, monkeypatch):
    f, st, sy = env; monkeypatch.setattr(host, "gallery_dir", lambda: str(tmp_path / "M")); f.add(5 * 86400); sy.run()
    v = st.q("SELECT video v FROM alerts")[0]["v"]; st.prune(3); assert not os.path.exists(v)

def test_di_base_non_cancella_niente(env):
    f, st, sy = env; f.add(6 * 86400); sy.run()
    st.x("UPDATE alerts SET time=time-400*86400000"); sy.run()
    assert st.settings()["keep_days"] == 0 and len(st.q("SELECT 1 FROM alerts WHERE video IS NOT NULL")) >= 1


# ---------------------------------------------------------------- diretta
import queue, struct
import live

class Cam:
    """Finta telecamera: controlla la password e manda video cifrato su piu' canali."""
    PWD = "abcDEF123456789"
    def __init__(self, version=2, direct=True, new=False):
        self.v, self.direct, self.new = version, direct, new
        self.ch = {c: queue.Queue() for c in range(8)}; self.buf = {c: b"" for c in range(8)}
        self.cmds, self.closed, self.no = [], False, 65533
    def connect(self, did, flags, server, key):
        assert (did, server, key) == ("TNPUSAQ-1-X", "INIT", "LIC")
        return 0 if (flags == 73) == self.direct else -3003
    def error(self): return -3012
    def close(self, h): self.closed = True
    def read(self, h, c, n):
        while len(self.buf[c]) < n:
            if self.closed: return b""
            try: self.buf[c] += self.ch[c].get(timeout=.05)
            except queue.Empty: pass
        out, self.buf[c] = self.buf[c][:n], self.buf[c][n:]
        return out
    def put(self, c, kind, body): self.ch[c].put(struct.pack(">BB2xI", self.v, kind, len(body)) + body)
    def write(self, h, c, data):
        ver, kind, size = struct.unpack(">BB2xI", data[:8]); assert size == len(data) - 8 and kind == 3
        cmd, num, ex, n, auth = struct.unpack(">HHHH32s", data[8:48]); body = data[48:]; assert n == len(body)
        user, pwd = auth.rstrip(b"\0").decode().split(",")
        mac = hmac.new(self.PWD.encode(), ("user=xiaoyiuser&nonce=" + user).encode(), hashlib.sha1).digest()
        ok = pwd == base64.b64encode(mac).decode()[:15]
        self.cmds.append((cmd, ver, body))
        if cmd == 816 or not ok: self.put(0, 3, struct.pack(">HHHHi28x", 817, num, 0, 0, 0 if ok else 1))
        if cmd in (9029, 4881) and ok: self.gop(body[0] if cmd == 9029 else body[7])
        return len(data)
    def frame(self, no, key, use, payload):
        if key:
            e = Cipher(algorithms.AES((self.PWD + "0").encode()), modes.ECB()).encryptor()
            payload = payload[:4] + e.update(payload[4:36]) + payload[36:]
        self.put(6 if self.new else 2 if key else 3, 1, struct.pack(">HBBBBHHHI4xI", 81, int(key), 0, 0, use, no & 0xFFFF, 2304, 1296, 0, 0) + payload)
    def gop(self, use):
        n = self.no; self.no += 5
        for i in (1, 2, 4, 3): self.frame(n + i, False, use, b"P%d" % i)
        time.sleep(.05); self.frame(n, True, use, b"\0\0\0\1\x40\x01" + bytes(range(60)))

class View:
    def __init__(self): self.video, self.audio, self.end = [], [], None
    closed = False
    def isClosed(self): return self.closed
    def onStatus(self, s): pass
    def onProgress(self, a, b): assert a < b <= 100
    def onVideo(self, *f): self.video.append(f)
    def onAudio(self, b): self.audio.append(b)
    def onEnd(self, e): self.end = e

def until(f, t=5):
    end = time.time() + t
    while not f() and time.time() < end: time.sleep(.02)
    assert f()

def start(cam, pwd=Cam.PWD):
    v = View(); s = live.Live(cam, v, "u", {"did": "TNPUSAQ-1-X", "server": "INIT", "key": "LIC"}, pwd)
    threading.Thread(target=s.run, daemon=True).start(); return s, v

@pytest.mark.parametrize("kw", [{}, {"version": 1}, {"direct": False}, {"new": True}])
def test_diretta(kw):
    c = Cam(**kw)
    if c.new: c.gop = lambda use: [c.frame(65533 + i, i == 0, use, b"\0\0\0\1\x40\x01" + bytes(range(60)) if i == 0 else b"P%d" % i) for i in range(5)]
    s, v = start(c); until(lambda: len(v.video) == 5)
    assert v.video[0] == (b"\0\0\0\1\x40\x01" + bytes(range(60)), 81, 2304, 1296, True)     # decifrato
    assert [f[0] for f in v.video[1:]] == [b"P1", b"P2", b"P3", b"P4"]              # in ordine, oltre 65535
    assert c.cmds[1][:2] == (9029, c.v) and c.cmds[1][2][1] == live.HD
    s.stop(); until(lambda: v.end == "" and c.closed); assert c.cmds[-1][0] == 767

def test_diretta_qualita_e_audio():
    c = Cam(); s, v = start(c); until(lambda: len(v.video) == 5); s.set_quality(live.SD)
    until(lambda: len(v.video) == 10); assert c.cmds[-1][2] == struct.pack(">ii", 2, 2)
    s.set_sound(True); a = bytes(range(37)); e = Cipher(algorithms.AES((c.PWD + "0").encode()), modes.ECB()).encryptor()
    c.put(1, 2, bytes(24) + e.update(a[:32]) + a[32:]); until(lambda: v.audio == [a]); s.stop()

def test_diretta_password_sbagliata():
    s, v = start(Cam(), "x" * 15); until(lambda: v.end is not None); assert "password" in v.end

def test_diretta_telecamera_spenta():
    c = Cam(); c.connect = lambda *a: -3006; s, v = start(c); until(lambda: v.end is not None); assert "Internet" in v.end

def test_password_telecamera():
    uid = "TNPUSAQ-123456-ABCDE"; e = Cipher(algorithms.AES(uid[:16].encode()), modes.ECB()).encryptor()
    assert live.camera_password(uid, e.update(b"abcDEF123456789\x01").hex()) == "abcDEF123456789"


# ---------------------------------------------------------------- lingue
import i18n, re as _re

def test_lingue(env):
    f, st, sy = env; url = App(st, sy).start(); it = i18n._lines("it")
    assert len(set(it)) == len(it)
    for c in i18n.ORDER:
        x = i18n._lines(c); assert len(x) == len(it) and all(a.count("%s") == b.count("%s") and b.strip() for a, b in zip(it, x)), c
    assert [i18n.pick(x) for x in ("pt-BR", "zh_CN", "in-ID", "it-IT", "eo", "")] == ["pt", "zh", "id", "it", "en", "en"]
    # ogni testo usato nel codice deve esistere nell'elenco
    base = os.path.join(os.path.dirname(__file__), "../app/src/main/")
    html = open(base + "python/web/index.html").read(); js = html[html.index("<script>"):]
    used = set(_re.findall(r"T\('((?:[^'\\\\]|\\\\.)*)'", js)) | set(_re.findall(r'T\("([^"]*)"', js))
    for root, _, names in os.walk(base + "java"):
        for n in names: used |= set(_re.findall(r'Host\.t\("([^"]*)"', open(os.path.join(root, n)).read()))
    assert used - set(it) == set()
    try:
        urllib.request.urlopen(url + "api/settings", b'{"lang":"es"}'); assert st.settings()["lang"] == "es" and st.settings()["interval"] == 5
        assert i18n.t("Aggiornato %s min fa", 3) == "Actualizado hace 3 min" and "Cámaras" in urllib.request.urlopen(url).read().decode()
    finally: i18n.use("it")

def test_diretta_chiusa_dallo_schermo():
    c = Cam(); s, v = start(c); until(lambda: len(v.video) == 5); v.closed = True; until(lambda: c.closed)

@pytest.mark.parametrize("head,codec", [(b"\0\0\0\1\x40\x01", 81), (b"\0\0\0\1\x67\x64", 78), (b"\0\0\1\x42\x01", 81), (b"abcdef", 0)])
def test_formato_video(head, codec):
    assert live.video_format(head) == codec
    if not codec: return
    plain = (head + bytes(80))[:80]; s = live.Live(None, None, "u", {}, Cam.PWD)
    e = Cipher(algorithms.AES((Cam.PWD + "0").encode()), modes.ECB()).encryptor()
    assert s._open(plain[:4] + e.update(plain[4:36]) + plain[36:], 81) == (plain, codec)   # cifrato
    assert s._open(plain, 81) == (plain, codec)                                            # in chiaro anche se dichiarato cifrato
    s.encrypted = False; assert s._open(plain, 78) == (plain, codec)

def files(g): return sorted(n for _, _, x in os.walk(g) for n in x)

def test_niente_doppioni(env, tmp_path, monkeypatch):
    f, st, sy = env; g = str(tmp_path / "Movies"); monkeypatch.setattr(host, "gallery_dir", lambda: g)
    f.add(100); f.add(50, "CAM2"); sy.run(); sy.run(); before = files(g); assert len(before) == 2
    # app reinstallata, anche con un'altra lingua: usa i video che ci sono gia', senza riscaricarli
    f.fail_video = True; st2 = Store(str(tmp_path / "nuova")); s2 = Sync(st2); s2.login("io@x.it", "giusta+/", "EU")
    i18n.use("en")
    try: s2.run()
    finally: i18n.use("it")
    assert files(g) == before and len({r["video"] for r in st2.q("SELECT video FROM alerts")} - {None}) == 2
    # cambio di account e ritorno
    st2.wipe(); s2.login("io@x.it", "giusta+/", "EU"); s2.run(); assert files(g) == before

def test_sposta_non_copia_e_pulisce_avanzi(env, tmp_path, monkeypatch):
    f, st, sy = env; f.add(100); st.set("settings", {"gallery": False}); sy.run(); aid = st.q("SELECT id FROM alerts")[0]["id"]
    g = str(tmp_path / "Movies"); monkeypatch.setattr(host, "gallery_dir", lambda: g)
    private = st.path(st.alert(aid)["video"]); p = st.to_gallery(aid)
    assert p.startswith(g) and st.to_gallery(aid) == p and not os.path.exists(private) and len(files(g)) == 1
    half = os.path.join(g, "meta.mp4"); open(half, "wb").write(b"x"); st.set("writing", half)       # app morta a meta'
    orphan = os.path.join(st.media, "orfano.mp4"); open(orphan, "wb").write(b"x")
    sy.run(); assert not os.path.exists(half) and not os.path.exists(orphan) and os.path.exists(p) and len(files(g)) == 1

def test_anteprima_dalla_diretta(env):
    f, st, sy = env; app = App(st, sy); url = app.start(); assert app.state()["cameras"][0]["seen_live"] == 0
    open(st.shot_path("CAM1"), "wb").write(JPG); f.add(5); sy.run()                    # la pulizia non la tocca
    c = {x["uid"]: x for x in app.state()["cameras"]}; assert c["CAM1"]["seen_live"] > 0 and c["CAM2"]["seen_live"] == 0
    assert urllib.request.urlopen(url + "media/camera/CAM1").read() == JPG
    with pytest.raises(urllib.error.HTTPError): urllib.request.urlopen(url + "media/camera/..%2F..%2Farchivio.db")
    st.wipe(); assert st.shot_time("CAM1") == 0


# ---------------------------------------------------------------- aggiornamenti
import io, types, updater

@pytest.fixture
def github(tmp_path, monkeypatch):
    apk = os.urandom(200000); st = Store(str(tmp_path)); host.installed.clear()
    rel = {"tag_name": "v2.2", "body": "## Novita\n- una", "assets": [{"name": "RemoteCam-2.2.apk", "size": len(apk),
           "digest": "sha256:" + hashlib.sha256(apk).hexdigest(), "browser_download_url": updater.DOWNLOADS + "v2.2/RemoteCam-2.2.apk"}]}
    net = {"apk": apk, "rel": rel, "hits": 0}
    def fake(url):
        net["hits"] += 1
        return io.BytesIO(json.dumps(net["rel"]).encode() if url == updater.API else net["apk"])
    monkeypatch.setattr(updater, "_open", fake); return net, st, updater.Updater(st)

def test_aggiornamento(github):
    net, st, u = github; assert u.state() is None and u.check() and u.check() and net["hits"] == 1
    assert u.state()["version"] == "2.2" and not u.state()["later"]
    u.later(); assert u.state()["later"]
    u.start(); until(lambda: host.installed); assert open(u.file, "rb").read() == net["apk"] and u.state()["message"] == ""
    until(lambda: not u.busy); n = net["hits"]; u.start(); until(lambda: len(host.installed) == 2); assert net["hits"] == n   # non riscarica

def test_aggiornamento_manomesso_o_estraneo(github):
    net, st, u = github; u.check(); net["apk"] = net["apk"][:-1] + bytes([net["apk"][-1] ^ 1]); u.start(); until(lambda: u.message)
    assert not host.installed and not os.path.exists(u.file)
    net["rel"]["assets"][0]["browser_download_url"] = "https://github.com/altro/Remote-Cam/releases/download/v9/x.apk"
    net["rel"]["tag_name"] = "v9.0"; assert u.check(force=True) and u.pending()["version"] == "2.2"

def test_versioni(github, monkeypatch):
    net, st, u = github; u.check()
    for v, new in (("2.1", True), ("2.2", False), ("2.10", False), ("1.9", True)):
        monkeypatch.setattr(host, "version", lambda v=v: v); assert bool(u.pending()) == new

def test_aggiornamento_all_apertura(github, monkeypatch):
    net, st, u = github; u.check(); now = time.time(); old = {**net["rel"], "tag_name": "v2.3"}; net["rel"] = old
    u.opened(); time.sleep(.2); assert net["hits"] == 1                                   # appena controllato
    monkeypatch.setattr(updater, "time", types.SimpleNamespace(time=lambda: now + 700)); assert u.check() and net["hits"] == 1
    u.opened(); until(lambda: u.state()["version"] == "2.3"); assert net["hits"] == 2      # riaperta dopo 10 minuti
    u.later(); assert u.state()["later"]
    monkeypatch.setattr(updater, "time", types.SimpleNamespace(time=lambda: now + 700 + 25 * 3600)); assert not u.state()["later"]
