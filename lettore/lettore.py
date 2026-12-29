"""Mercatopedia - lettore degli albi pretori.

Uso (dalla cartella del progetto):
    python lettore/lettore.py                 # tutti gli albi leggibili
    python lettore/lettore.py --comune Follina --tutti   # prova su un Comune, mostra tutti gli atti
    python lettore/lettore.py --provincia Treviso

Per ogni albo leggibile in dati/comuni_da_verificare.csv:
  1. controlla robots.txt (se vieta o non si riesce a leggerlo, salta);
  2. legge gli atti più recenti;
  3. tiene quelli che parlano di commercio su aree pubbliche / posteggi / mercati / fiere;
  4. per quelli nuovi scarica il dettaglio con gli allegati;
  5. salva in dati/bandi/candidati.json e ricorda gli atti già visti in dati/bandi/visti.json.
Una richiesta alla volta per sito, con pausa. Nessun dato personale salvato.
"""
import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

# Molti siti comunali non mandano il certificato "intermedio": il browser lo
# recupera da solo, Python no (SSLError). truststore usa i certificati di
# Windows, che si comporta come il browser.
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

# Scrive ogni riga subito (anche se l'uscita va in un file) e in UTF-8.
try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
except AttributeError:
    pass

sys.path.insert(0, str(Path(__file__).parent))
from permessi import ESITO_AMBIGUO, ammesso_ambiguo, halley_ambiguo, permesso, regole  # noqa: E402
from piattaforme import LETTORI, riconosci  # noqa: E402

RADICE = Path(__file__).resolve().parent.parent
UA = "MercatopediaBot/0.1 (+https://github.com/officine-venete/mercatopedia)"
PAUSA = 2.0

# Parole che indicano un atto sul commercio ambulante. Volutamente larghe:
# il filtro fine (bando vero o no) lo farà Gemini.
PAROLE = re.compile(
    r"posteggi|posteggio|commercio su a|ambulant|"
    r"mercat[oi] settimanal|mercat[oi] (?:del|di|in|comunal|rional|agricol)|"
    r"\bfier[ae]\b|spunta|concession[ei].{0,40}(?:posteggi|mercat|aree pubbl)|"
    r"commercio itinerante|hobbisti|mercatin",
    re.I)
# "aree pubbliche" da sola è troppo generica ("manutenzione edifici ed aree
# pubbliche"): si tiene solo "commercio su aree pubbliche".
# Parole che escludono falsi positivi frequenti.
ESCLUDI = re.compile(r"\bliste? di leva\b|matrimoni|elettoral", re.I)


class Sessione:
    """requests.Session che rispetta robots.txt e fa una pausa tra le richieste."""

    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self.robots = {}
        self.ambigui = set()    # siti con il robots.txt ambiguo di Halley
        self.ammessi = set()    # cartelle degli albi leggibili anche se ambigui
        self.ultimo = {}

    def _rp(self, url):
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            rp = regole("")
            # Strada prudente: se non si riesce a sapere cosa dice robots.txt
            # (sito giù, errore del server, accesso negato), il sito si salta.
            problema = None
            for prova in range(2):
                if prova:
                    time.sleep(5)
                try:
                    r = self.s.get(base + "/robots.txt", timeout=20)
                except requests.RequestException as e:
                    problema = type(e).__name__
                    continue
                problema = None if r.status_code in (200, 404, 410) else f"HTTP {r.status_code}"
                if not problema:
                    break
            if problema:
                print(f"   robots.txt non leggibile ({problema}): salto {base} per prudenza")
                rp[0].disallow_all = True
            elif r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
                rp = regole(r.text)
                if halley_ambiguo(r.text):
                    self.ambigui.add(base)
            # altrimenti il file non esiste: nessun divieto
            self.robots[base] = rp
        return self.robots[base]

    def ammetti_ambiguo(self, albo):
        """Permette la sola cartella di questo albo (più Comuni possono stare sullo stesso sito)."""
        self.ammessi.add(albo.rsplit("/", 1)[0] + "/")

    def consentito(self, url):
        rp = self._rp(url)
        p = urlparse(url)
        if f"{p.scheme}://{p.netloc}" in self.ambigui and url.startswith(tuple(self.ammessi)):
            return True
        return permesso(*rp, UA, url)

    def _attendi(self, url):
        h = urlparse(url).netloc
        dt = time.time() - self.ultimo.get(h, 0)
        if dt < PAUSA:
            time.sleep(PAUSA - dt)
        self.ultimo[h] = time.time()

    def get(self, url, **kw):
        return self._richiesta("get", url, **kw)

    def post(self, url, **kw):
        return self._richiesta("post", url, **kw)

    def _richiesta(self, metodo, url, riprova=False, **kw):
        if not self.consentito(url):
            print(f"   robots.txt vieta {url}")
            return None
        self._attendi(url)
        try:
            r = getattr(self.s, metodo)(url, timeout=30, **kw)
        except requests.ConnectionError as e:
            # alcuni server chiudono la connessione dopo qualche pagina: si
            # riprova una volta sola, con calma, su una connessione nuova
            if metodo == "get" and not riprova:
                time.sleep(5)
                return self._richiesta(metodo, url, riprova=True, **kw)
            print(f"   errore {type(e).__name__} su {url}")
            return None
        except requests.RequestException as e:
            print(f"   errore {type(e).__name__} su {url}")
            return None
        if r.status_code != 200:
            print(f"   HTTP {r.status_code} su {url}")
            return None
        return r


def albi_leggibili(provincia=None, comune=None):
    out = []
    for r in csv.DictReader(open(RADICE / "dati/comuni_da_verificare.csv", encoding="utf-8")):
        lettura = r["lettura_automatica"].lower()
        if not (lettura.startswith("consentita") or lettura.startswith("sì")):
            continue
        if lettura == ESITO_AMBIGUO.lower() and not ammesso_ambiguo(r):
            continue   # Comune già contattato: si aspetta la risposta
        if provincia and r["provincia"] != provincia:
            continue
        if comune and r["comune"].lower() != comune.lower():
            continue
        tipo = riconosci(r["albo_pretorio"])
        out.append({**r, "tipo": tipo})
    return out


def carica(p, vuoto):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return vuoto


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provincia")
    ap.add_argument("--comune")
    ap.add_argument("--tutti", action="store_true", help="mostra tutti gli atti letti, non solo quelli utili")
    args = ap.parse_args()

    cartella = RADICE / "dati/bandi"
    cartella.mkdir(parents=True, exist_ok=True)
    visti = carica(cartella / "visti.json", {})
    candidati = carica(cartella / "candidati.json", [])

    s = Sessione()
    albi = albi_leggibili(args.provincia, args.comune)
    senza = [a["comune"] for a in albi if a["tipo"] not in LETTORI]
    print(f"Albi leggibili: {len(albi)} (senza lettore per ora: {len(senza)})")
    nuovi = 0
    for a in albi:
        if a["tipo"] not in LETTORI:
            continue
        leggi, allegati = LETTORI[a["tipo"]]
        print(f"- {a['comune']} ({a['provincia']}, {a['tipo']})")
        if ammesso_ambiguo(a):
            s.ammetti_ambiguo(a["albo_pretorio"])
        try:
            atti = leggi(s, a["albo_pretorio"])
        except Exception as e:  # un albo rotto non deve fermare gli altri
            print(f"   ERRORE {type(e).__name__}: {e}")
            continue
        print(f"   atti letti: {len(atti)}")
        chiave_c = f"{a['provincia']}/{a['comune']}"
        gia = set(visti.get(chiave_c, []))
        for atto in atti:
            utile = bool(PAROLE.search(atto["oggetto"])) and not ESCLUDI.search(atto["oggetto"])
            if args.tutti:
                print(f"   {'*' if utile else ' '} {atto['data']} {atto['oggetto'][:110]}")
            if not utile or atto["id"] in gia:
                continue
            try:
                atto["allegati"] = allegati(s, a["albo_pretorio"], atto)
            except Exception as e:
                atto["allegati"] = []
                print(f"   (allegati non letti: {type(e).__name__})")
            atto = {k: v for k, v in atto.items() if not k.startswith("_")}
            candidati.append({
                "provincia": a["provincia"], "comune": a["comune"],
                "albo": a["albo_pretorio"], "trovato_il": datetime.now().strftime("%d/%m/%Y"),
                "stato": "da_analizzare", **atto,
            })
            gia.add(atto["id"])
            nuovi += 1
            print(f"   NUOVO: {atto['oggetto'][:100]}")
        visti[chiave_c] = sorted(gia)

    json.dump(candidati, open(cartella / "candidati.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(visti, open(cartella / "visti.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nAtti nuovi sul commercio ambulante: {nuovi}")


if __name__ == "__main__":
    main()
