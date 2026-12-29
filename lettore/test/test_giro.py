"""Prova il riepilogo del giro automatico con atti inventati, senza internet."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "strumenti"))
import giro as g

def atto(i, cat, **k):
    return {"provincia": "Treviso", "comune": "Esempio", "id": str(i), "data": "29/12/2026", "albo": "https://albo",
            "oggetto": f"OGGETTO {i}", "stato": "classificato", "categoria": cat, **k}

def test_riepilogo():
    g.CANDIDATI = Path(tempfile.mkdtemp()) / "c.json"
    bando = atto(2, "bando", dettagli={"riassunto": "4 posteggi", "scadenza_domande": None})
    attesa = {**atto(4, None), "stato": "da_analizzare"}
    g.CANDIDATI.write_text(json.dumps([atto(1, "avviso"), bando, atto(3, "scarta"), attesa,
                                         atto(5, "annuncio", testo="dal 10/01 esce il bando"),
                                         atto(6, "avviso", fonte="sito del Comune", scadenza_notizia="31/01/2027")]), encoding="utf-8")
    t = g.riepilogo({("Treviso", "Esempio", "1")}, [], ["Riese Pio X (Treviso)"], "x.txt")
    assert "Atti nuovi: 4 (bandi 1, annunci BUR 1" in t and "tutto bene" in t
    assert "OGGETTO 1" not in t and "OGGETTO 3" not in t      # già visto / scartato
    assert "Dalle notizie del sito, valida fino al 31/01/2027" in t
    assert "dal 10/01 esce il bando" in t and "Albo del Comune: https://albo" in t
    assert "4 posteggi" in t and "non trovata" in t and "Riese Pio X" in t
    assert "prossimo giro: 1" in t
    assert "CI SONO PROBLEMI - rete" in g.riepilogo(set(), ["rete"], [], "x.txt")

if __name__ == "__main__":
    test_riepilogo(); print("ok test_riepilogo")
