"""Ponte verso Android. Fuori dal telefono usa sostituti, cosi' si prova sul PC."""
try:
    from java import jclass
    _H = jclass("lab.remote.cam.Host")
    P2P = jclass("lab.remote.cam.P2p")
except ImportError:
    _H = P2P = None

if _H:
    def aes_ecb_decrypt(key, data):
        return bytes(_H.aes("AES/ECB/NoPadding", key, None, data))

    def aes_cbc_decrypt(key, iv, data):
        return bytes(_H.aes("AES/CBC/PKCS5Padding", key, iv, data))

    def seal(text):
        return str(_H.seal(text))

    def unseal(text):
        return str(_H.unseal(text))

    def unmetered():
        return bool(_H.unmetered())

    def notify(alert_id, title, text, photo):
        _H.notifyAlert(alert_id, title, text, photo or "")

    def reschedule():
        _H.reschedule()

    def gallery_dir():
        """Cartella dei video visibile in Galleria, "" se Android non lo permette (< 11)."""
        return str(_H.galleryDir())

    def scan(path):
        _H.scan(path)

    def version():
        return str(_H.version())

    def install(path):
        """"" se Android ha preso in carico l'APK, "permission" se manca il permesso."""
        return str(_H.install(path))

    def log(text):
        _H.log(text)

    def live_available():
        return bool(_H.liveAvailable())

    def device_language():
        return str(_H.language())
else:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    notifications = []
    installed = []

    def aes_ecb_decrypt(key, data):
        d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        return d.update(data) + d.finalize()

    def aes_cbc_decrypt(key, iv, data):
        d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        out = d.update(data) + d.finalize()
        return out[:-out[-1]]

    def seal(text):
        return text

    def unseal(text):
        return text

    def unmetered():
        return True

    def notify(alert_id, title, text, photo):
        notifications.append((alert_id, title, text, photo))

    def reschedule():
        pass

    def gallery_dir():
        return ""

    def scan(path):
        pass

    def version():
        return "2.1"

    def install(path):
        installed.append(path)
        return ""

    def log(text):
        pass

    def live_available():
        return True

    def device_language():
        return "it-IT"
