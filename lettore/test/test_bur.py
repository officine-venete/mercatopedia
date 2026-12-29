"""Prova la lettura del BUR su pagine salvate, senza internet."""
import sys
from pathlib import Path
D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent))
import bur

def test_risultati():
    voci, pagine = bur.leggi_risultati((D / "bur_ricerca.html").read_text(encoding="utf-8"))
    assert pagine == 1 and len(voci) >= 2
    c = next(v for v in voci if v["ente"] == "COMUNE DI CURTAROLO")
    assert c["id"] == "bur-564006" and c["data"] == "12/09/2025" and c["bur"] == "121"
    assert c["link"].endswith("DettaglioAvviso.aspx?id=564006") and "posteggi liberi" in c["oggetto"]

def test_pagina_cambiata():
    assert bur.leggi_risultati("<p>Nessun atto trovato in base ai criteri</p>") == ([], 1)
    try:
        bur.leggi_risultati("<p>Servizio non disponibile</p>")
    except ValueError:
        return
    raise AssertionError("doveva segnalare il problema")

def test_testo():
    t = bur.leggi_testo((D / "bur_avviso.html").read_text(encoding="utf-8"))
    assert t.startswith("A partire dal prossimo 10/01/2026") and t.endswith("Curtarolo")
    t = bur.leggi_testo("<p>SI AVVISA CHE</p><p>in data 16/06/2025 esce il bando.</p><p>Il Responsabile del Servizio Nome Cognome</p>")
    assert t == "in data 16/06/2025 esce il bando"

if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
