"""Prova il rispetto di robots.txt senza internet: i siti sono finti."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lettore as l

class R:
    def __init__(self, code, text="", tipo="text/plain"):
        self.status_code, self.text, self.headers = code, text, {"content-type": tipo}

def esito(*risposte):
    s, coda = l.Sessione(), list(risposte)
    def finto_get(url, **kw):
        x = coda.pop(0) if len(coda) > 1 else coda[0]
        if isinstance(x, Exception):
            raise x
        return x
    s.s.get = finto_get
    l.time.sleep = lambda n: None
    return s.consentito("https://esempio.it/albo")

def test_robots():
    giu = l.requests.ConnectionError("giu")
    assert esito(R(200, "User-agent: *\nDisallow: /privato")) is True
    assert esito(R(200, "User-agent: *\nDisallow: /")) is False
    assert esito(R(200, "User-agent: *\nDisallow: /ALBO")) is False   # stessa cartella, maiuscole diverse
    assert esito(R(404)) is True          # file inesistente: nessun divieto
    assert esito(R(403)) is False
    assert esito(R(503)) is False         # non si sa cosa dice: si salta
    assert esito(giu) is False
    assert esito(giu, R(200, "")) is True  # al secondo tentativo risponde

if __name__ == "__main__":
    test_robots(); print("ok test_robots")
