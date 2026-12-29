"""Client per l'API cloud di YI Home (stesse chiamate dell'app ufficiale 7.0.5).

Solo libreria standard: la cifratura AES arriva da `host`.
"""
import base64
import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import host
from i18n import t

REGIONS = {
    "EU": "https://gw-eu.xiaoyi.com",
    "USA": "https://gw-us.xiaoyi.com",
    "SEA": "https://gw-sg.xiaoyi.com",
}
OK = 20000
TOKEN_EXPIRED = 20202

# Chiave fissa contenuta nell'app ufficiale: serve a "impastare" la password
# prima di spedirla, non e' un segreto dell'utente.
_PWD_KEY = b"KXLiUdAsO81ycDyEJAeETC$KklXdz3AC"

_HEADERS = {
    "x-kamihome-appType": "ANDROID",
    "x-kamihome-packageType": "RELEASE",
    "x-xiaoyi-appVersion": "android;462;7.0.5_20261223112652",
    "User-Agent": "yihome/7.0.5_20261223112652 (Android; Android 14; it-IT)",
}


class YiError(Exception):
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


def hash_password(password):
    mac = hmac.new(_PWD_KEY, password.encode("utf-8"), hashlib.sha256)
    return base64.b64encode(mac.digest()).decode()


def sign(params, token, secret):
    """HMAC-SHA1 dei parametri NELL'ORDINE in cui sono stati inseriti."""
    text = "&".join("%s=%s" % kv for kv in params.items())
    key = ("%s&%s" % (token, secret)).encode("utf-8")
    return base64.b64encode(hmac.new(key, text.encode("utf-8"), hashlib.sha1).digest()).decode()


def decrypt_media(data, password):
    """Foto e video: 4 byte di lunghezza (little endian) + AES-ECB senza padding."""
    if not password:
        return data
    size = int.from_bytes(data[:4], "little")
    body = data[4:]
    body = body[: len(body) - len(body) % 16]
    plain = host.aes_ecb_decrypt(password[:16].encode("ascii"), body)
    return plain[:size] if 0 < size < len(plain) else plain


def _http(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise YiError(t("Il server YI ha risposto con un errore (%s)", e.code), e.code)
    except OSError as e:
        raise YiError(t("Rete non raggiungibile"), -1)


def _first(value):
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").split(",")[0].strip()


def _obj(value):
    """Un campo che il server manda a volte come oggetto e a volte come testo JSON."""
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            value = {}
    return value if isinstance(value, dict) else {}


def _bool(value):
    return value.lower() in ("true", "1") if isinstance(value, str) else bool(value)


def _int(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


class YiApi:
    def __init__(self, region="EU", session=None):
        self.base = REGIONS.get(region, REGIONS["EU"])
        self.country = {"USA": "US", "SEA": "SG"}.get(region, "IT")
        self.session = session or {}

    def _get(self, path, params):
        url = self.base + path + "?" + urllib.parse.urlencode(params)
        headers = dict(_HEADERS, **{"x-xiaoyi-appCountryCode": self.country})
        try:
            data = json.loads(_http(url, headers).decode("utf-8"))
        except ValueError:
            raise YiError(t("Il server YI ha risposto con un errore (%s)", "json"))
        code = _int(data.get("code", -1))
        if code != OK:
            raise YiError(t("Il server YI ha risposto con un errore (%s)", code), code)
        return data

    def _signed(self, path, params):
        s = self.session
        params = dict(params)
        params["hmac"] = sign(params, s["token"], s["token_secret"])
        return self._get(path, params)

    def login(self, account, password_hash):
        d = self._get("/v4/users/login", {
            "seq": "1", "account": account, "password": password_hash,
            "dev_name": "Android", "dev_type": "RemoteCam", "dev_os_version": "Android 14",
        }).get("data") or {}
        if not d.get("token") or not d.get("userid"):
            raise YiError(t("Il server YI ha risposto con un errore (%s)", "token"))
        self.session = {"userid": str(d["userid"]), "token": d["token"],
                        "token_secret": d.get("token_secret", "")}
        return self.session

    def cameras(self):
        rows = self._signed("/v5/devices/list",
                            {"seq": "1", "userid": self.session["userid"]}).get("data") or []
        out = []
        for r in rows:
            ipc = _obj(r.get("ipcParam"))
            out.append({
                "uid": str(r.get("uid") or ""),
                "name": str(r.get("name") or "Telecamera"),
                "model": str(r.get("model") or ""),
                "online": _bool(r.get("online")),
                "ip": str(ipc.get("ip") or ""), "ssid": str(ipc.get("ssid") or ""),
                "firmware": str(r.get("interVersion") or ""),
            })
        return [c for c in out if c["uid"]]

    def live_info(self, uid):
        """Quello che serve per la diretta. Si chiede ogni volta e non si salva."""
        rows = self._signed("/v5/devices/list",
                            {"seq": "1", "userid": self.session["userid"]}).get("data") or []
        cam = next((r for r in rows if r.get("uid") == uid), None)
        if not cam:
            raise YiError(t("Nessuna telecamera in questo account."))
        d = self._signed("/v4/tnp/device_info", {
            "seq": "1", "userid": self.session["userid"], "uid": uid}).get("data") or {}
        if not d.get("DID") or not d.get("InitString"):
            raise YiError(t("Il server YI ha risposto con un errore (%s)", "p2p"))
        return {"did": d["DID"], "server": d["InitString"],
                "key": str(d.get("License") or "").split(":")[0],
                "password": str(cam.get("password") or ""), "pin": _bool(cam.get("hasPincode")),
                "relay": str(cam.get("relayFlag")) == "1",
                "encrypted": _bool(_obj(cam.get("ipcParam")).get("p2p_encrypt", True))}

    def alerts(self, start, end, limit=100):
        """Avvisi tra due istanti (secondi). Il server li da' dal piu' recente."""
        rows = self._signed("/v2/alert/list", {
            "seq": "0", "userid": self.session["userid"], "type": "", "sub_type": "",
            "from": str(int(start)), "to": str(int(end)), "limit": str(limit),
            "fromDB": "true", "expires": "10",
        }).get("data") or []
        return [a for a in (self._alert(r) for r in rows) if a]

    @staticmethod
    def _alert(r):
        when = _int(r.get("time"))
        if not when or not r.get("uid"):
            return None
        if when < 100000000000:  # alcuni server danno i secondi invece dei millisecondi
            when *= 1000
        kind = classify(_int(r.get("type")), _int(r.get("sub_type")))
        return {
            "id": "%s_%d_%s" % (re.sub(r"[^A-Za-z0-9-]", "", r["uid"]), when, kind),
            "uid": r["uid"], "time": when, "kind": kind,
            "photo_url": _first(r.get("pic_urls")), "photo_pwd": _first(r.get("pic_pwd")),
            "video_url": _first(r.get("video_urls")), "video_pwd": _first(r.get("video_pwd")),
            "hls": r.get("file_type") == "ts",
            "note": str(r.get("event_desc") or ""),
        }

    @staticmethod
    def download(url, password, hls=False):
        """Scarica e decifra. Ritorna (byte, estensione)."""
        if hls or urllib.parse.urlsplit(url).path.endswith(".m3u8"):
            return _hls(url), "ts"
        return decrypt_media(_http(url, timeout=60), password), "mp4"


def _hls(url):
    lines = _http(url).decode("utf-8", "replace").splitlines()
    if not lines or not lines[0].startswith("#EXTM3U"):
        raise YiError("Playlist video non valida")
    key, iv, seq, out = None, None, 0, bytearray()
    for i, line in enumerate(lines):
        line = line.strip()
        if line.startswith("#EXT-X-STREAM-INF"):
            nxt = next((x.strip() for x in lines[i + 1:] if x.strip() and not x.startswith("#")), "")
            return _hls(urllib.parse.urljoin(url, nxt))
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            seq = int(line.split(":")[1])
        elif line.startswith("#EXT-X-KEY"):
            m = re.search(r'URI="([^"]+)"', line)
            v = re.search(r"IV=0x([0-9A-Fa-f]+)", line)
            key = _http(urllib.parse.urljoin(url, m.group(1))) if m and "AES-128" in line else None
            iv = bytes.fromhex(v.group(1).zfill(32)) if v else None
        elif line and not line.startswith("#"):
            seg = _http(urllib.parse.urljoin(url, line), timeout=60)
            if key:
                seg = host.aes_cbc_decrypt(key, iv or seq.to_bytes(16, "big"), seg)
            out += seg
            seq += 1
    if not out:
        raise YiError("Playlist video vuota")
    return bytes(out)


_MAIN = {1: "movimento", 2: "persona", 3: "pianto", 4: "movimento", 5: "suono",
         6: "movimento", 7: "volto", 9: "campanello", 10: "volto", 12: "persona",
         13: "veicolo", 14: "animale", 15: "caduta", 19: "caduta", 30: "pacco"}


def classify(kind, sub):
    if kind == 0:
        return _MAIN.get(sub, "altro")
    return "altro"


def now():
    return int(time.time())
