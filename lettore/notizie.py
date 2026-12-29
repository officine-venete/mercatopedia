"""Mercatopedia - avvisi sui posteggi nelle notizie dei siti comunali.

Uso (dalla cartella del progetto):
    python lettore/notizie.py --verifica   # guarda quali siti si possono usare (dati/siti_notizie.csv)
    python lettore/notizie.py              # cerca gli avvisi nuovi su quei siti
    python lettore/notizie.py --comune Brugine --prova   # mostra anche i vecchi, senza salvare

Serve per i Comuni di cui non leggiamo l'albo. Usa la ricerca interna del sito
(come farebbe una persona) sulle pagine pubbliche delle notizie, solo se
robots.txt lo permette. L'albo e "Amministrazione trasparente" non si toccano.
Chi ha detto no e i Comuni esclusi per scelta restano fuori anche da qui.
Due tipi di sito: "standard" (ricerca interna) e "myportal", il portale della
Regione Veneto, da cui si leggono le ultime notizie (codice ISTAT in dati/codici_comuni.csv).
Si salvano solo titolo, date, link e allegati: niente testo, niente nomi.
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from lettore import ESCLUDI, PAROLE, RADICE, Sessione, carica  # noqa: E402
from piattaforme import LETTORI, riconosci  # noqa: E402

SITI = RADICE / "dati/siti_notizie.csv"
CAMPI = ["provincia", "comune", "sito", "tipo", "esito"]
CERCA = ["posteggi", "mercato"]
GIORNI = 60       # notizie senza scadenza: si tengono solo se recenti
ULTIME = 60       # notizie da leggere sui siti myportal
INSIEME = 4       # siti letti nello stesso momento (mai due richieste insieme allo stesso sito)
RIFIUTO = re.compile(r"negat|esclus|non ricontattare", re.I)
MESI = {m: i for i, m in enumerate(
    "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split(), 1)}


def pulisci(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def data(testo):
    """'31 Agosto 2024' o '31/08/2024' -> datetime, altrimenti None."""
    m = re.search(r"(\d{1,2})[/ ]+(\d{1,2}|[a-zà]+)[/ ]+(\d{4})", (testo or "").lower())
    if not m:
        return None
    mese = MESI.get(m.group(2)) or (int(m.group(2)) if m.group(2).isdigit() else 0)
    try:
        return datetime(int(m.group(3)), mese, int(m.group(1)))
    except ValueError:
        return None


def codice(comune):
    """Codice catastale del Comune: i siti myportal lo usano nei loro indirizzi."""
    def k(t):
        return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower())
    for r in csv.DictReader(open(RADICE / "dati/codici_comuni.csv", encoding="utf-8")):
        if k(r["comune"]) == k(comune):
            return r["codice"]
    return ""


def comuni_senza_albo():
    """Comuni già verificati di cui non leggiamo l'albo, tolti quelli che hanno detto no."""
    out = []
    for r in csv.DictReader(open(RADICE / "dati/comuni_da_verificare.csv", encoding="utf-8")):
        lettura = r["lettura_automatica"].lower()
        if not lettura or RIFIUTO.search(r["stato"] or "") or "escluso" in lettura:
            continue
        if lettura.startswith(("sì", "consentita")) and riconosci(r["albo_pretorio"]) in LETTORI:
            continue
        out.append(r)
    return out


def indirizzo(r):
    """Il sito del Comune; se manca nell'elenco si ricava dall'indirizzo dell'albo."""
    sito = (r["sito_comune"] or "").strip()
    if not sito:
        h = urlparse(r["albo_pretorio"]).netloc
        m = re.search(r"(comune\..+)$", h)
        sito = "www." + m.group(1) if m else ""
    if not sito:
        return ""
    p = urlparse(sito if "//" in sito else "https://" + sito)
    return f"https://{p.netloc}"


def leggi_risultati(html, base):
    """Voci trovate dalla ricerca del sito, o None se la pagina non è del tipo che conosciamo."""
    b = BeautifulSoup(html, "html.parser")
    if not re.search(r"risultati di ricerca\s*\d+", pulisci(b), re.I):
        return None
    out = []
    for h in b.select("div.cmp-card-latest-messages h3"):
        a = h.find("a", href=True)
        if not a:
            continue
        scheda = h.find_parent("div", class_="cmp-card-latest-messages")
        m = re.search(r"Scadut[oa] il\s*(\S+)", pulisci(scheda))
        out.append({"titolo": pulisci(a), "link": urljoin(base, a["href"]),
                    "scaduta": data(m.group(1)) if m else None})
    return out


def leggi_notizia(html, link):
    b = BeautifulSoup(html, "html.parser")
    d = {"data": None, "scadenza": None}
    for s in b.find_all("small"):
        t, valore = pulisci(s).lower(), s.find_next_sibling("p")
        if t.startswith("data"):
            d["data"] = data(pulisci(valore))
        elif "scad" in t:
            d["scadenza"] = data(pulisci(valore))
    if not d["data"]:
        m = b.find("meta", property="article:published_time")
        d["data"] = datetime.fromisoformat(m["content"][:10]) if m else None
    visti, d["allegati"] = set(), []
    for a in (b.find("main") or b).find_all("a", href=True):
        u = urljoin(link, a["href"])
        if re.search(r"\.pdf($|\?)", u, re.I) and u not in visti:
            visti.add(u)
            d["allegati"].append({"nome": pulisci(a)[:120], "url": u})
    # prima il bando, poi planimetrie e moduli: Gemini legge solo il primo
    d["allegati"].sort(key=lambda x: not re.search(r"band|avvis", x["nome"] + x["url"].rsplit("/", 1)[-1], re.I))
    return d


def utile(v):
    p = urlparse(v["link"])
    if not (p.path.startswith("/novita/") or re.search(r"\bband[oi]\b|\bavvis", v["titolo"], re.I)):
        return False
    return bool(PAROLE.search(v["titolo"])) and not ESCLUDI.search(v["titolo"])


def cerca(s, sito, parola):
    r = s.get(f"{sito}/?s={quote(parola)}&orderby=date&order=desc")
    return None if r is None else leggi_risultati(r.text, sito)


def giorno(iso):
    """'2026-10-27T13:31:05.354Z' -> datetime del giorno, altrimenti None."""
    return datetime.fromisoformat(iso[:10]) if iso else None


def leggi_myportal(dati, sito, cod):
    """Notizie di un sito myportal, già con date e allegati."""
    out = []
    for x in dati["page"]["entities"]:
        a = x["attributes"]
        allegati = [{"nome": f["dyn_str_autobind_allegati_name"],
                     "url": f"{sito}/myportal/C_{cod}/api/content/download?id={f['dyn_str_association_allegati_uuid']}"}
                    for f in a.get("mul_association_allegati") or []
                    if (f.get("dyn_str_autobind_allegati_name") or "").lower().endswith(".pdf")
                    and f.get("dyn_str_association_allegati_uuid")]
        allegati.sort(key=lambda f: not re.search(r"band|avvis", f["nome"], re.I))
        out.append({"titolo": re.sub(r"\s+", " ", x["name"]).strip(), "link": f"{sito}/home/dettaglio/contenuto/{x['slug']}",
                    "scaduta": None, "notizia": {
                        "data": giorno(x.get("firstPublishedAt") or x.get("createdAt")),
                        "scadenza": giorno(a.get("pnrr_news_expiration_date") or a.get("sys_end_pub_date")),
                        "allegati": allegati}})
    return out


def ultime_myportal(s, sito, comune):
    cod = codice(comune)
    if not cod:
        return None
    r = s.get(f"{sito}/myportal/C_{cod}/api/content?type=pnrr_news&pageIndex=1&onlyNotHidden=true"
              f"&includeSubFolders=true&sortBy=lastUpdated&desc=true&pageSize={ULTIME}&excludedPnrrTaxonomiesFilter=true")
    try:
        return None if r is None else leggi_myportal(r.json(), sito, cod)
    except (ValueError, KeyError, TypeError):
        return None


def verifica_sito(r):
    sito, tipo, esito = indirizzo(r), "", ""
    if not sito:
        esito = "indirizzo del sito da trovare"
    else:
        s = Sessione()
        if not s.consentito(sito + "/?s=posteggi"):
            esito = "non consentito o sito non raggiungibile"
        else:
            pagina = s.get(f"{sito}/?s=posteggi&orderby=date&order=desc")
            if pagina is None:
                esito = "la ricerca non risponde"
            elif leggi_risultati(pagina.text, sito) is not None:
                tipo, esito = "standard", "ok"
            else:
                tipo = "myportal" if "myportal" in pagina.text.lower() else "altro"
                esito = "tipo di sito non ancora gestito"
                if tipo == "myportal" and ultime_myportal(s, sito, r["comune"]):
                    esito = "ok"
    return {"provincia": r["provincia"], "comune": r["comune"], "sito": sito, "tipo": tipo, "esito": esito}


def leggi_sito(r, gia, prova):
    """(voci nuove, id da ricordare, errore)."""
    s, voci, errore = Sessione(), {}, ""
    if r["tipo"] == "myportal":
        trovate = ultime_myportal(s, r["sito"], r["comune"])
        if trovate is None:
            errore = "notizie non lette"
        for v in trovate or []:
            if PAROLE.search(v["titolo"]) and not ESCLUDI.search(v["titolo"]):
                voci[v["link"]] = v
    for parola in CERCA if r["tipo"] == "standard" else []:
        trovate = cerca(s, r["sito"], parola)
        if trovate is None:
            errore = "ricerca non riuscita"
            continue
        voci.update({v["link"]: v for v in trovate if utile(v)})
    nuove, ricorda, oggi = [], [], datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for v in voci.values():
        ident = "web-" + v["link"].replace(r["sito"], "")
        if ident in gia:
            continue
        if v["scaduta"] and v["scaduta"] < oggi and not prova:
            continue   # il sito stesso la segna scaduta: si salta senza aprirla
        n = v.get("notizia")
        if not n:
            pagina = s.get(v["link"])
            if pagina is None:
                continue
            n = leggi_notizia(pagina.text, v["link"])
        ricorda.append(ident)
        aperta = n["scadenza"] >= oggi if n["scadenza"] else bool(n["data"] and n["data"] >= oggi - timedelta(days=GIORNI))
        if not aperta and not prova:
            continue
        g = lambda x: x.strftime("%d/%m/%Y") if x else ""  # noqa: E731
        nuove.append({"provincia": r["provincia"], "comune": r["comune"], "albo": r["sito"],
                      "trovato_il": g(oggi), "stato": "da_analizzare", "fonte": "sito del Comune",
                      "id": ident, "tipo": "Notizia sul sito del Comune", "oggetto": v["titolo"],
                      "data": g(n["data"]), "scadenza_notizia": g(n["scadenza"]),
                      "link": v["link"], "allegati": n["allegati"]})
    return nuove, ricorda, errore


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verifica", action="store_true")
    ap.add_argument("--comune")
    ap.add_argument("--provincia", help="con --verifica aggiorna solo i siti di questa provincia")
    ap.add_argument("--prova", action="store_true")
    args = ap.parse_args()

    ammessi = comuni_senza_albo()
    if args.comune:
        ammessi = [r for r in ammessi if r["comune"].lower() == args.comune.lower()]
    if args.provincia:
        ammessi = [r for r in ammessi if r["provincia"].lower() == args.provincia.lower()]
    if args.verifica:
        with ThreadPoolExecutor(INSIEME) as p:
            righe = list(p.map(verifica_sito, ammessi))
        if args.comune:
            print(righe)
            return 0
        if args.provincia:   # le altre province restano com'erano
            righe = [r for r in csv.DictReader(open(SITI, encoding="utf-8"))
                     if r["provincia"].lower() != args.provincia.lower()] + righe
        with open(SITI, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, CAMPI)
            w.writeheader()
            w.writerows(righe)
        print(f"Siti controllati: {len(righe)}, utilizzabili: {sum(r['esito'] == 'ok' for r in righe)}")
        return 0

    # si riparte sempre dall'elenco dei Comuni: chi nel frattempo dice no sparisce subito
    nomi = {(r["provincia"], r["comune"]) for r in ammessi}
    siti = [r for r in csv.DictReader(open(SITI, encoding="utf-8"))
            if r["esito"] == "ok" and (r["provincia"], r["comune"]) in nomi]
    cartella = RADICE / "dati/bandi"
    cartella.mkdir(parents=True, exist_ok=True)
    visti = carica(cartella / "visti.json", {})
    chiave = lambda r: f"notizie/{r['provincia']}/{r['comune']}"  # noqa: E731
    lavoro = lambda r: leggi_sito(r, set() if args.prova else set(visti.get(chiave(r), [])), args.prova)  # noqa: E731
    with ThreadPoolExecutor(INSIEME) as p:
        esiti = list(p.map(lambda r: _sicuro(lavoro, r), siti))
    nuove, falliti = [], []
    for r, (n, ricorda, errore) in zip(siti, esiti):
        nuove += n
        if errore:
            falliti.append(r["comune"])
        visti[chiave(r)] = sorted(set(visti.get(chiave(r), [])) | set(ricorda))
    for c in nuove:
        print(f"- {c['comune']} ({c['provincia']}), {c['data']}, scade {c['scadenza_notizia'] or '?'}, "
              f"allegati {len(c['allegati'])}: {c['oggetto'][:120]}")
    print(f"Siti letti: {len(siti) - len(falliti)} su {len(siti)}, avvisi nuovi: {len(nuove)}")
    if falliti:
        print("Non riusciti: " + ", ".join(falliti))
    if not args.prova:
        candidati = carica(cartella / "candidati.json", [])
        json.dump(candidati + nuove, open(cartella / "candidati.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        json.dump(visti, open(cartella / "visti.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # qualche sito che non risponde è normale; se sono più di metà c'è un problema vero
    return 1 if siti and len(falliti) > len(siti) / 2 else 0


def _sicuro(f, r):
    try:
        return f(r)
    except Exception as e:  # un sito rotto non deve fermare gli altri
        return [], [], f"{type(e).__name__}: {e}"


if __name__ == "__main__":
    sys.exit(main())
