"""Mercatopedia - avvisi sui posteggi nel Bollettino Ufficiale della Regione (BUR).

Uso (dalla cartella del progetto):
    python lettore/bur.py                # avvisi degli ultimi 200 giorni, solo quelli nuovi
    python lettore/bur.py --prova 700    # mostra quelli degli ultimi 700 giorni, senza salvare

Alcuni Comuni annunciano qui i bandi dei posteggi, a volte mesi prima. L'avviso
è breve: dice quando esce il bando, che poi va cercato all'albo del Comune.
Serve soprattutto per i Comuni di cui non possiamo leggere l'albo.
Non usa Gemini. Il nome di chi firma l'avviso non viene salvato.
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from lettore import RADICE, Sessione, carica  # noqa: E402

BASE = "https://bur.regione.veneto.it/BurvServices/pubblica/"
GIORNI = 200          # un avviso può precedere il bando di quattro mesi
MAX_PAGINE = 10
AVVISI, DECRETI = "3", "7"
RICERCHE = [(AVVISI, "oggetto", "posteggi"), (AVVISI, "oggetto", "posteggio"),
            (AVVISI, "oggetto", "aree pubbliche"), (AVVISI, "oggetto", "area pubblica"),
            (AVVISI, "testo", "posteggi"), (AVVISI, "testo", "commercio su aree pubbliche"),
            # l'elenco regionale dei posteggi liberi: fermo dal 2016, ma se torna lo vediamo
            (DECRETI, "oggetto", "posteggi liberi")]
UTILE = re.compile(r"posteggi|are[ae] pubblic|mercat[oi]\b|\bfier[ae]\b", re.I)
TITOLO = re.compile(r"^(.*?)\s*\(BUR n\. (\S+) del (\d{2}/\d{2}/\d{4})\)$")
FIRMA = re.compile(r"\b(?:il |la )?(?:responsabile|dirigente|segretari[oa]|sindac[oa]|funzionari[oa])\b"
                   r"|\b(?:dott|geom|arch|ing|avv|rag)(?:\.|\b)", re.I)


def pulisci(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def nome_semplice(n):
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", n)


def leggi_risultati(html):
    """(avvisi della pagina, numero di pagine). Errore se la pagina non è quella attesa."""
    b = BeautifulSoup(html, "html.parser")
    testo = pulisci(b)
    out = []
    for voce in b.select("div.body-burvet-search-result-item"):
        a = voce.find("a", href=True)
        m = TITOLO.match(pulisci(a))
        if not m:
            continue
        out.append({"id": "bur-" + parse_qs(urlparse(a["href"]).query)["id"][0],
                    "ente": m.group(1).split(" / ")[-1], "bur": m.group(2), "data": m.group(3),
                    "oggetto": pulisci(voce.find("dd")),
                    "link": urljoin(BASE, a["href"].split("&")[0])})
    if not out and "Nessun atto trovato" not in testo:
        raise ValueError("la pagina di ricerca del BUR è cambiata")
    p = re.search(r"Pagina di (\d+)", testo)
    return out, int(p.group(1)) if p else 1


def leggi_testo(html):
    """La parte utile dell'avviso, da "SI AVVISA CHE" fino alla firma esclusa."""
    # html.parser annida male i paragrafi di questa pagina: si lavora sul testo intero
    t = pulisci(BeautifulSoup(html, "html.parser"))
    m = re.search(r"si (?:avvisa|rende noto|informa)(?: che)?\b[\s:,]*", t, re.I)
    if not m:
        return ""
    t = re.split(r"Torna indietro|Menu BURVET", t[m.end():])[0]
    f = FIRMA.search(t)
    return (t[:f.start()] if f else t).strip(" .-") [:700]


def cerca(s, dal):
    trovati = {}
    for tipo, campo, parole in RICERCHE:
        n = pagine = 1
        while n <= min(pagine, MAX_PAGINE):
            q = {"index": n, "storico": "false", "tipo": tipo, "oggetto": "", "testo": "", "ente": "",
                 "materia": "", "struttura": "", "numAtto": "", "daData": dal, "aData": "",
                 "scaduti": "False", campo: parole}
            r = s.get(BASE + "SommarioRicerca.aspx?" + urlencode(q))
            if r is None:
                raise OSError("il sito del BUR non risponde")
            voci, pagine = leggi_risultati(r.text)
            for v in voci:
                comune = v["ente"].upper().startswith(("COMUNE DI ", "CITTA' DI ", "CITTÀ DI "))
                if (comune or tipo == DECRETI) and UTILE.search(v["oggetto"]):
                    trovati[v["id"]] = {**v, "regionale": tipo == DECRETI}
            n += 1
    return sorted(trovati.values(), key=lambda v: datetime.strptime(v["data"], "%d/%m/%Y"))


def scheda(s, v, comuni):
    """L'avviso nel formato di candidati.json."""
    nome = "Regione Veneto" if v["regionale"] else re.sub(r"^(COMUNE|CITT(A'|À)) DI ", "", v["ente"], flags=re.I)
    c = comuni.get(nome_semplice(nome), {})
    r = s.get(v["link"])
    return {"provincia": c.get("provincia") or "Veneto", "comune": c.get("comune") or nome.title(),
            "albo": c.get("albo_pretorio") or "", "trovato_il": datetime.now().strftime("%d/%m/%Y"),
            "stato": "classificato", "categoria": "annuncio", "fonte": f"BUR n. {v['bur']}",
            "id": v["id"], "oggetto": v["oggetto"], "data": v["data"], "link": v["link"],
            "testo": leggi_testo(r.text) if r is not None else ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prova", type=int, metavar="GIORNI")
    args = ap.parse_args()
    cartella = RADICE / "dati/bandi"
    cartella.mkdir(parents=True, exist_ok=True)
    candidati = carica(cartella / "candidati.json", [])
    gia = set() if args.prova else {c["id"] for c in candidati}
    comuni = {nome_semplice(r["comune"]): r for r in
              csv.DictReader(open(RADICE / "dati/comuni_da_verificare.csv", encoding="utf-8"))}
    s = Sessione()
    dal = (datetime.now() - timedelta(days=args.prova or GIORNI)).strftime("%d/%m/%Y")
    try:
        avvisi = cerca(s, dal)
    except (OSError, ValueError) as e:
        print(f"ERRORE: {e}")
        return 1
    nuovi = [scheda(s, v, comuni) for v in avvisi if v["id"] not in gia]
    print(f"Avvisi sul BUR dal {dal}: {len(avvisi)}, nuovi: {len(nuovi)}")
    for c in nuovi:
        print(f"- {c['comune']} ({c['provincia']}), {c['data']}, {c['fonte']}: {c['testo'] or c['oggetto']}")
    if nuovi and not args.prova:
        json.dump(candidati + nuovi, open(cartella / "candidati.json", "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
