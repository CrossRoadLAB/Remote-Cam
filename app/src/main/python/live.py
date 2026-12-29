"""Diretta: parla con la telecamera attraverso il collegamento P2P di YI.

Qui c'e' il protocollo; il collegamento vero (`link`) e lo schermo (`view`) sono in Java,
cosi' questa parte si prova anche sul PC.
"""
import base64
import hashlib
import hmac
import random
import string
import struct
import threading
import time

import host
from i18n import t

CH_COMMAND, CH_AUDIO, CH_VIDEO_I, CH_VIDEO_P, CH_VIDEO_NEW = 0, 1, 2, 3, 6
T_VIDEO, T_AUDIO, T_COMMAND = 1, 2, 3
CMD_DEVICE_INFO, CMD_START, CMD_QUALITY, CMD_STOP = 816, 9029, 4881, 767
CMD_AUDIO_ON, CMD_AUDIO_OFF, CMD_KICK = 768, 769, 9033
HD, SD = 1, 2
MAX_SIZE = 2 * 1024 * 1024

LOST = "Collegamento interrotto (codice %s)."
ERRORS = {
    -3003: "La telecamera non risponde. Controlla che sia accesa e collegata al Wi-Fi.",
    -3006: "La telecamera non è collegata a Internet.",
    -3029: "Troppe persone stanno guardando questa telecamera.",
}


class LiveError(Exception):
    pass


def camera_password(uid, sealed):
    """La password della telecamera, che YI manda cifrata con l'inizio del suo codice."""
    if not sealed:
        return "888888"
    data = bytes.fromhex(sealed)
    plain = host.aes_ecb_decrypt(uid[:16].encode("ascii"), data)
    return plain[: -plain[-1]].decode("utf-8")


def session_password(nonce, password):
    mac = hmac.new(password.encode(), b"user=xiaoyiuser&nonce=" + nonce.encode(), hashlib.sha1)
    return base64.b64encode(mac.digest()).decode()[:15]


def _nonce(n):
    return "".join(random.choice(string.ascii_letters + string.digits) for _ in range(n))


def video_format(frame):
    """81 = H.265, 78 = H.264, 0 = non riconosciuto. Guarda il primo blocco del fotogramma."""
    at = 4 if frame[:4] == b"\0\0\0\1" else 3 if frame[:3] == b"\0\0\1" else -1
    if at < 0 or len(frame) < at + 2:
        return 0
    a, b = frame[at], frame[at + 1]
    if b == 1 and not a & 0x81 and a >> 1 in (19, 20, 21, 32, 33, 34, 35, 39):
        return 81
    return 78 if a in (0x67, 0x27, 0x47, 0x68, 0x28, 0x65, 0x25, 0x06, 0x09) else 0


class Order:
    """I fotogrammi chiave e gli altri viaggiano su canali diversi: qui tornano in fila."""

    def __init__(self, emit):
        self.emit, self.last, self.wait = emit, None, {}

    def push(self, number, key, frame):
        if key:
            self.last = number
            self.emit(frame)
        elif self.last is not None and number == (self.last + 1) & 0xFFFF:
            self.last = number
            self.emit(frame)
        else:
            self.wait[number] = frame
        while self.last is not None and (self.last + 1) & 0xFFFF in self.wait:
            self.last = (self.last + 1) & 0xFFFF
            self.emit(self.wait.pop(self.last))
        if key:  # quelli rimasti indietro non servono piu'
            self.wait = {n: f for n, f in self.wait.items() if (n - self.last) & 0xFFFF < 0x8000}
        while len(self.wait) > 150:
            del self.wait[next(iter(self.wait))]


class Live:
    def __init__(self, link, view, uid, info, password, encrypted=True, relay=False):
        """info: did, server, key (da YiApi.live_info)."""
        self.link, self.view, self.info = link, view, info
        self.password, self.encrypted, self.relay = password, encrypted, relay
        self.key = (password + "0").encode() if len(password) == 15 else None
        self.handle, self.stopping = -1, False
        self.version, self.version_known = 2, threading.Event()
        self.number, self.use, self.quality = 0, 0, HD
        self.sound, self.source, self.got_video = False, None, 0.0
        self.error, self.codec, self.warned = "", 0, False
        self.write_lock = threading.Lock()
        self.prefix = _nonce(7)
        self.order_lock = threading.Lock()
        self.orders = {"old": Order(self._emit), "new": Order(self._emit)}

    # --- comandi
    def send(self, kind, body=bytes(8)):
        with self.write_lock:
            if self.handle < 0:
                return
            user, pwd = "admin", self.password
            if self.encrypted:
                user = self.prefix + _nonce(8)
                pwd = session_password(user, self.password)
            self.number = (self.number + 1) & 0x7FFF
            head = struct.pack(">HHHH32s", kind, self.number, 0, len(body),
                               ("%s,%s" % (user, pwd)).encode()[:32])
            data = struct.pack(">BB2xI", self.version, T_COMMAND, len(head) + len(body)) + head + body
            r = self.link.write(self.handle, CH_COMMAND, data)
        if r < 0:
            self.fail(r)

    def start_video(self):
        self.use = (self.use + 1) & 0x7F
        self.send(CMD_START, bytes([self.use, self.quality, 1, 0]))

    def set_quality(self, quality):
        self.quality = quality
        self.use = (self.use + 1) & 0x7F
        self.send(CMD_QUALITY, struct.pack(">ii", quality, self.use))

    def set_sound(self, on):
        self.sound = on
        self.send(CMD_AUDIO_ON if on else CMD_AUDIO_OFF)

    # --- vita della sessione
    def run(self):
        threads = []
        try:
            self.view.onStatus(t("Mi collego alla telecamera"))
            self.view.onProgress(20, 60)
            self._connect()
            self.view.onStatus(t("Collegata, aspetto il video"))
            self.view.onProgress(70, 78)
            for ch in (CH_COMMAND, CH_AUDIO, CH_VIDEO_I, CH_VIDEO_P, CH_VIDEO_NEW):
                th = threading.Thread(target=self._reader, args=(ch,), daemon=True)
                th.start()
                threads.append(th)
            self.send(CMD_DEVICE_INFO)          # la risposta dice quale versione parla
            self.version_known.wait(2)
            self.view.onProgress(80, 95)
            self.start_video()
            self._watch()
        except LiveError as e:
            self.error = self.error or str(e)
        except Exception as e:
            self.error = "%s: %s" % (type(e).__name__, e)
        finally:
            if self.handle >= 0 and not self.error:
                self.send(CMD_STOP)
            self.stopping = True
            if self.handle >= 0:
                self.link.close(self.handle)
            for th in threads:
                th.join(3)
            self.view.onEnd(self.error)

    def _connect(self):
        # Prima il collegamento diretto (casa o P2P), poi quello attraverso i server YI.
        code = -3003
        for direct in ((False,) if self.relay else (True, False)):
            if self.stopping or self.view.isClosed():
                raise LiveError("")
            flags = 73 if direct else 95
            code = self.link.connect(self.info["did"], flags, self.info["server"], self.info["key"])
            host.log("connessione %s: %d" % ("diretta" if direct else "tramite server", code))
            if code >= 0:
                self.handle = code
                return
            if code in (-3006, -3029, -3017):
                break
        raise LiveError(t(ERRORS.get(code, LOST), code))

    def _watch(self):
        started, retried = time.time(), False
        while not self.stopping and not self.view.isClosed():
            time.sleep(0.2)
            now = time.time()
            if self.got_video:
                if now - self.got_video > 15:
                    raise LiveError(t("Collegata, ma il video non arriva."))
            elif now - started > 25:
                raise LiveError(t("Collegata, ma il video non arriva."))
            elif now - started > 8 and not retried:
                retried = True
                self.start_video()

    def stop(self):
        self.stopping = True

    def fail(self, code):
        if not self.stopping:
            host.log("errore %d" % code)
            self.error = t(ERRORS.get(code, LOST), code)
            self.stopping = True

    # --- ricezione
    def _reader(self, ch):
        while not self.stopping:
            head = self.link.read(self.handle, ch, 8)
            if len(head) != 8:
                return self.fail(self.link.error())
            version, kind, _, size = struct.unpack(">BBHI", head)
            if not 0 < size <= MAX_SIZE:
                host.log("canale %d: misura %d non valida" % (ch, size))
                return self.fail(-3025)
            data = self.link.read(self.handle, ch, size)
            if len(data) != size:
                return self.fail(self.link.error())
            if kind == T_COMMAND:
                self._command(version, data)
            elif kind == T_VIDEO and size > 24:
                self._video(ch, data)
            elif kind == T_AUDIO and size > 24 and self.sound:
                self._audio(data)

    def _command(self, version, data):
        if len(data) < 12:
            return
        kind, _, _, _, auth = struct.unpack(">HHHHi", data[:12])
        if not self.version_known.is_set():
            host.log("versione %d, comando %d, accesso %d" % (version, kind, auth))
            self.version = version
            self.version_known.set()
        if auth in (1, 2):
            self.error = t("La telecamera ha rifiutato la password.")
            self.stopping = True
        elif kind == CMD_KICK:
            self.error = t("La telecamera ha chiuso la diretta: forse la sta guardando "
                           "qualcun altro.")
            self.stopping = True

    def _video(self, ch, data):
        codec, flags, _, _, use, number, width, height = struct.unpack(">HBBBBHHH", data[:12])
        key = bool(flags & 1)
        if use != self.use and (use - self.use) & 0xFF >= 0x80:
            return                                  # coda della qualita' precedente
        frame = data[24:]
        if key:
            frame, codec = self._open(frame, codec)
            self.codec = codec
        else:
            codec = self.codec
        source = "new" if ch == CH_VIDEO_NEW else "old"
        if self.source is None and key:
            self.source = source
            host.log("video: canale %d codec %d %dx%d inizio %s" % (ch, codec, width, height, frame[:48].hex()))
        if self.source in (None, source):
            with self.order_lock:
                self.orders[source].push(number, key, (frame, codec, width, height, key))

    def _open(self, frame, codec):
        """Decifra l'inizio del fotogramma, ma solo se serve: decide guardando il risultato."""
        plain = frame
        if self.key and len(frame) >= 36:
            plain = frame[:4] + host.aes_ecb_decrypt(self.key, frame[4:36]) + frame[36:]
        for candidate in (plain, frame) if self.encrypted else (frame, plain):
            found = video_format(candidate)
            if found:
                return candidate, found
        if not self.warned:
            self.warned = True
            host.log("formato non riconosciuto: cifrato %s chiave %s, prima %s dopo %s" % (
                self.encrypted, bool(self.key), frame[:40].hex(), plain[:40].hex()))
        return (plain if self.encrypted else frame), codec

    def _emit(self, frame):
        self.got_video = time.time()
        if not self.stopping:
            self.view.onVideo(*frame)

    def _audio(self, data):
        sound = data[24:]
        n = len(sound) - len(sound) % 16
        if self.version >= 2 and self.key and n:
            sound = host.aes_ecb_decrypt(self.key, sound[:n]) + sound[n:]
        self.view.onAudio(sound)


class JavaLink:
    """Il collegamento vero, fatto dalla libreria dentro il telefono."""

    def __init__(self, p2p):
        self.p2p = p2p

    def connect(self, did, flags, server, key):
        return self.p2p.connect(did, flags, server, key)

    def read(self, handle, channel, size):
        return bytes(self.p2p.read(handle, channel, size))

    def write(self, handle, channel, data):
        return self.p2p.write(handle, channel, data)

    def error(self):
        return self.p2p.error()

    def close(self, handle):
        self.p2p.close(handle)
