"""Prova classifica.py senza internet: Gemini e i siti sono finti."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import classifica as k

class R:
    def __init__(self, code, data): self.status_code, self._d, self.text = code, data, json.dumps(data)
    def json(self): return self._d

def risposta(obj):
    return R(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]})

def test_classifica_e_ritenta(monkey=None):
    chiamate = []
    def finto_post(url, json=None, timeout=None, headers=None):
        chiamate.append(json)
        if len(chiamate) == 1:
            return R(429, {"error": "quota"})
        return risposta({"categoria": "bando", "motivo": "assegna posteggi"})
    k.requests.post = finto_post
    k.time.sleep = lambda s: None
    r = k.classifica_oggetto("x", {"comune": "C", "oggetto": "bando posteggi"})
    assert r["categoria"] == "bando" and len(chiamate) == 2
    assert chiamate[1]["generationConfig"]["responseMimeType"] == "application/json"

def test_gemini_che_non_risponde():
    chiamate = []
    def finto_post(url, json=None, timeout=None, headers=None):
        chiamate.append(1)
        if len(chiamate) == 1:
            raise k.requests.ReadTimeout("lento")
        return risposta({"categoria": "avviso", "motivo": "m"})
    k.requests.post = finto_post
    k.time.sleep = lambda s: None
    assert k.classifica_oggetto("x", {"oggetto": "o"})["categoria"] == "avviso"
    def mai(*a, **kw): raise k.requests.ConnectionError("giu")
    k.requests.post = mai
    try:
        k.classifica_oggetto("x", {"oggetto": "o"})
    except k.ErroreGemini:
        return
    raise AssertionError("doveva dare ErroreGemini")

def test_pdf_solo_se_vero_pdf():
    class Resp: 
        def __init__(self, c): self.content = c
    class S:
        def get(self, url): return Resp(b"%PDF-1.4 ..." if url.endswith(".pdf") else b"MIME p7m")
    assert k.scarica_pdf(S(), "a.pdf") is not None
    assert k.scarica_pdf(S(), "a.p7m") is None

def test_dettagli_manda_pdf():
    inviati = []
    def finto_post(url, json=None, timeout=None, headers=None):
        inviati.append(json)
        return risposta({"tipo": "posteggi_liberi", "luogo": "mercato", "settore": "non_alimentare",
                         "riassunto": "4 posteggi", "affidabilita": "alta", "riservati_produttori_agricoli": False})
    k.requests.post = finto_post
    class Resp:
        content = b"%PDF-1.4 finto"
    class S:
        def get(self, url): return Resp()
    d = k.dettagli_bando("x", S(), {"oggetto": "o", "allegati": [{"url": "u.pdf"}]})
    assert d["fonte"] == "u.pdf"
    assert "inlineData" in inviati[0]["contents"][0]["parts"][0]

if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
