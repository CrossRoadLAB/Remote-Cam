"""Funzioni chiamate dal lato Android."""
import threading

import host
import i18n
import live
from server import App
from store import Store
from i18n import t
from sync import Sync
from updater import Updater

_lock = threading.Lock()
_ctx = {}
_live_lock = threading.Lock()


def start(root):
    """Prepara tutto una volta sola e ritorna l'indirizzo dell'interfaccia."""
    with _lock:
        if not _ctx:
            store = Store(root)
            sync = Sync(store)
            i18n.use(store.settings()["lang"], host.device_language())
            up = Updater(store)
            _ctx.update(store=store, sync=sync, updater=up, url=App(store, sync, up).start())
            threading.Thread(target=up.check, daemon=True).start()
    return _ctx["url"]


def to_gallery(alert_id):
    return _ctx["store"].to_gallery(alert_id)


def sync_once():
    _ctx["updater"].check()
    return _ctx["sync"].run()


def logged_in():
    return _ctx["sync"].logged_in()


def interval_minutes():
    return int(_ctx["store"].settings()["interval"])


def media_path(alert_id, what):
    a = _ctx["store"].alert(alert_id)
    return _ctx["store"].path(a[what]) if a and a.get(what) else ""


def test_notify():
    """Notifica di prova, con l'ultima foto salvata se c'e'."""
    st = _ctx["store"]
    r = st.q("SELECT id, photo FROM alerts WHERE deleted=0 AND photo IS NOT NULL "
             "ORDER BY time DESC LIMIT 1")
    host.notify(r[0]["id"] if r else "prova", t("Notifica di prova"),
                t("Gli avvisi delle telecamere arriveranno così."),
                st.path(r[0]["photo"]) if r else "")


# --- diretta

def live_start(uid, view):
    """Apre la diretta in un thread. `view` e' LiveActivity.Viewer."""
    live_stop()
    threading.Thread(target=_live, args=(uid, live.JavaLink(host.P2P), view), daemon=True).start()


def _live(uid, link, view):
    with _live_lock:                       # una alla volta: si aspetta che chiuda la precedente
        try:
            view.onProgress(3, 18)
            info = _ctx["sync"].live_info(uid)
            if info["pin"]:
                raise live.LiveError(t("Questa telecamera ha un PIN: toglilo dall'app YI per "
                                       "guardarla qui."))
            session = live.Live(link, view, uid, info, live.camera_password(uid, info["password"]),
                                info["encrypted"], info["relay"])
        except Exception as e:
            host.log("preparazione: %s" % type(e).__name__)
            view.onEnd(str(e) or type(e).__name__)
            return
        if not view.isClosed():
            _ctx["live"] = session
            session.run()


def live_stop():
    if _ctx.get("live"):
        _ctx["live"].stop()


def live_quality(quality):
    _ctx["live"].set_quality(quality)


def live_sound(on):
    _ctx["live"].set_sound(on)


def camera_shot_path(uid):
    return _ctx["store"].shot_path(uid)


def camera_name(uid):
    r = _ctx["store"].q("SELECT name FROM cameras WHERE uid=?", uid)
    return r[0]["name"] if r else "Telecamera"


def text(key):
    return t(key)


def update_failed(detail):
    _ctx["updater"].failed(detail)
