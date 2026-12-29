"""Prova la regola sul robots.txt ambiguo di Halley, senza internet."""
import csv
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import lettore as l
from permessi import ESITO_AMBIGUO, ammesso_ambiguo, halley_ambiguo

HALLEY = """User-agent: Googlebot
User-agent: bing

User-agent: *
#Disallow: /*/zf/*
#Disallow: /mc/

User-agent: BLEXBot
Disallow: /
"""

def test_riconosce():
    assert halley_ambiguo(HALLEY)
    assert halley_ambiguo(HALLEY.replace("\n", "\r\n"))
    assert not halley_ambiguo("User-agent: *\nDisallow: /")                      # divieto chiaro
    assert not halley_ambiguo(HALLEY.replace("#Disallow: /mc/", "Disallow: /mc/"))
    assert not halley_ambiguo(HALLEY.replace("#", ""))
    assert not halley_ambiguo(HALLEY.replace("BLEXBot", "AltroBot"))
    assert not halley_ambiguo(HALLEY + "\nUser-agent: MercatopediaBot\nDisallow: /")
    assert not halley_ambiguo(HALLEY + "\nUser-agent: *\nDisallow: /mc/")
    assert not halley_ambiguo("")

def sessione(testo):
    s = l.Sessione()
    class R:
        status_code, text, headers = 200, testo, {"content-type": "text/plain"}
    s.s.get = lambda url, **kw: R
    return s

def test_solo_albo_ammesso():
    a, b = "https://www.halleysac.it/c1/mc/mc_p_ricerca.php", "https://www.halleysac.it/c2/mc/mc_p_ricerca.php"
    s = sessione(HALLEY)
    assert not s.consentito(a)
    s.ammetti_ambiguo(a)
    assert s.consentito(a) and s.consentito("https://www.halleysac.it/c1/mc/mc_p_dettaglio.php?id=1")
    assert not s.consentito(b)          # altro Comune sullo stesso sito
    s = sessione("User-agent: *\nDisallow: /")
    s.ammetti_ambiguo(a)
    assert not s.consentito(a)          # se il divieto diventa chiaro, si salta

def test_contattati_esclusi():
    r = lambda stato: ammesso_ambiguo({"lettura_automatica": ESITO_AMBIGUO, "stato": stato})
    assert r("") and r("da leggere")
    assert not r("richiesta di consenso inviata 28/12/2026 (Halley)")
    assert not r("consultazione automatica NEGATA")

def test_elenco_vero():
    leggibili = {(a["provincia"], a["comune"]) for a in l.albi_leggibili()}
    for r in csv.DictReader(open(l.RADICE / "dati/comuni_da_verificare.csv", encoding="utf-8")):
        if r["comune"] in ("Mira", "Nervesa della Battaglia") or r["lettura_automatica"].startswith(("no", "vietata")):
            assert (r["provincia"], r["comune"]) not in leggibili, r["comune"]

if __name__ == "__main__":
    for t in (test_riconosce, test_solo_albo_ammesso, test_contattati_esclusi, test_elenco_vero):
        t(); print("ok", t.__name__)
