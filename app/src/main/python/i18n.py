"""Lingue. Il testo italiano fa da chiave: la riga N di lang/xx.txt traduce la riga N di it.txt.

Per aggiungere una lingua: copiare en.txt, tradurlo riga per riga e metterne il codice in ORDER.
"""
import pkgutil

ORDER = ["it", "en", "es", "fr", "de", "pt", "nl", "pl", "ro", "ru", "uk", "tr", "ar", "hi",
         "id", "zh", "ja", "ko"]
LABELS = {"movimento": "Movimento", "persona": "Persona", "volto": "Volto", "pianto": "Pianto",
          "suono": "Suono anomalo", "veicolo": "Veicolo", "animale": "Animale",
          "campanello": "Campanello", "caduta": "Caduta", "pacco": "Pacco", "altro": "Avviso"}


def _lines(code):
    return pkgutil.get_data("lang", code + ".txt").decode("utf-8").splitlines()


_keys = _lines("it")
_current = {"code": "it", "map": {}}


def pick(device):
    """Dalla lingua del telefono (es. "pt-BR") a una di quelle disponibili, altrimenti inglese."""
    code = (device or "").replace("_", "-").split("-")[0].lower()
    code = {"in": "id"}.get(code, code)
    return code if code in ORDER else "en"


def use(code, device=""):
    """code vuoto = automatica, segue il telefono."""
    code = code if code in ORDER else pick(device)
    _current.update(code=code, map=dict(zip(_keys, _lines(code))))


def t(text, *args):
    parts = _current["map"].get(text, text).split("%s")
    out = parts[0]
    for i, part in enumerate(parts[1:]):
        out += (str(args[i]) if i < len(args) else "") + part
    return out


def page():
    """Tutto quello che serve all'interfaccia."""
    return {"lang": _current["code"], "map": _current["map"],
            "langs": [[c, _lines(c)[0]] for c in ORDER]}
