"""Verifica, per i Comuni di una provincia, sito, albo pretorio e robots.txt.

Uso: python strumenti/verifica_albi.py TV

Legge dati/comuni_da_verificare.csv e scrive dati/verifica_<PROV>.csv.
Rispetta il robots.txt di ogni sito prima di leggere qualsiasi pagina,
fa una richiesta alla volta con una pausa tra l'una e l'altra.
"""
import csv
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lettore"))
from permessi import ESITO_AMBIGUO, halley_ambiguo, permesso, regole  # noqa: E402

try:  # certificati di Windows, come nel lettore: molti siti comunali ne hanno bisogno
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

UA = "MercatopediaBot/0.1 (+https://github.com/officine-venete/mercatopedia)"
SIGLE = {"TV": "Treviso", "PD": "Padova", "VI": "Vicenza", "VR": "Verona",
         "BL": "Belluno", "RO": "Rovigo", "VE": "Venezia"}
PAUSA = 1.0
S = requests.Session()
S.headers["User-Agent"] = UA
_robots = {}


def robots(url):
    """Restituisce (parser, testo) del robots.txt dell'host, con cache."""
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base in _robots:
        return _robots[base]
    rp = regole("")
    testo = ""
    try:
        r = S.get(base + "/robots.txt", timeout=12)
        time.sleep(PAUSA)
        if r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
            testo = r.text
            rp = regole(testo)
        elif r.status_code not in (200, 404, 410):   # non si sa cosa dice: si salta
            rp[0].disallow_all = True
            testo = f"HTTP {r.status_code}"
        else:
            testo = f"(nessun robots.txt, HTTP {r.status_code})"
    except Exception as e:  # sito irraggiungibile
        rp = None
        testo = f"ERRORE {type(e).__name__}: {str(e)[:150]}"
    _robots[base] = (rp, testo)
    return _robots[base]


def consentito(url):
    rp, _ = robots(url)
    if rp is None:
        return None
    return permesso(*rp, UA, url)


def get(url):
    if consentito(url) is not True:
        return None
    try:
        r = S.get(url, timeout=15, allow_redirects=True)
        time.sleep(PAUSA)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None


def slug(nome):
    n = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", n)


def candidati_sito(nome, sig):
    s = slug(nome)
    sig = sig.lower()
    ufficiali = Path("dati/siti_comuni.csv")   # dall'Indice delle pubbliche amministrazioni
    noti = []
    if ufficiali.exists():
        noti = ["https://" + r["sito"] for r in csv.DictReader(open(ufficiali, encoding="utf-8")) if slug(r["comune"]) == s]
    return noti + [f"https://www.comune.{s}.{sig}.it", f"https://comune.{s}.{sig}.it",
            f"https://www.comune{s}.it", f"https://www.comune.{s}.it"]


def piattaforma(url):
    u = url.lower()
    for chiave, nome in [("mc_p_ricerca", "Halley"), ("halleysac", "Halley"),
                         ("trasparenza-valutazione-merito", "Maggioli"),
                         ("saturnweb", "SaturnWeb"), ("dgegovpa", "dgegovpa"),
                         ("palgpi", "PAL GPI"), ("jente", "JEnte"),
                         ("hypersic", "Hypersic"), ("municipiumapp", "Municipium"),
                         ("servizionline", "ServiziOnLine"), ("albopretorionline", "Albo online"),
                         ("albo-pretorio", "Albo (sito comune)"), ("albopretorio", "Albo (sito comune)")]:
        if chiave in u:
            return nome
    return "da identificare"


def trova_albo(home, html):
    """Cerca il link all'albo: prima quelli con "albo" nell'indirizzo, poi nel testo."""
    soup = BeautifulSoup(html, "html.parser")
    nel_link, nel_testo = [], []
    for a in soup.find_all("a", href=True):
        h = a["href"].lower()
        if h.startswith(("mailto:", "tel:", "#", "javascript")):
            continue
        t = a.get_text(" ", strip=True).lower()
        if "albo" in h and ("pretorio" in h or "online" in h or "on-line" in h or "albo" in h.split("/")[-1]):
            nel_link.append(urljoin(home, a["href"]))
        elif "albo" in t and ("pretorio" in t or "on line" in t or "online" in t):
            nel_testo.append(urljoin(home, a["href"]))
    tutti = nel_link + nel_testo
    return tutti[0] if tutti else ""


PERCORSI = ["/albo-pretorio", "/albo-pretorio-online", "/amministrazione/albo-pretorio",
            "/it/albo-pretorio", "/albo_pretorio", "/albo-online", "/pagina/albo-pretorio"]


def trova_albo_profondo(home, html):
    """Se l'home non ha il link, prova pagine interne e percorsi tipici."""
    soup = BeautifulSoup(html, "html.parser")
    interne = []
    for a in soup.find_all("a", href=True):
        t = (a.get_text(" ", strip=True) + " " + a["href"]).lower()
        if any(k in t for k in ("amministrazione", "trasparen", "servizi online", "documenti")):
            u = urljoin(home, a["href"])
            if urlparse(u).netloc == urlparse(home).netloc and u not in interne:
                interne.append(u)
    for u in interne[:4]:
        r = get(u)
        if r is not None:
            a = trova_albo(r.url, r.text)
            if a:
                return a
    base = f"{urlparse(home).scheme}://{urlparse(home).netloc}"
    for pth in PERCORSI:
        r = get(base + pth)
        if r is not None and "albo" in r.text.lower():
            a = trova_albo(r.url, r.text)
            return a or r.url
    return ""


def email_urp(sig):
    """Email ordinarie dalla pagina Rete degli URP della Regione Veneto."""
    prov = SIGLE[sig].lower()
    url = f"https://www.regione.veneto.it/web/rete-degli-urp-del-veneto/enti-{prov}"
    r = get(url)
    out = {}
    if not r:
        print("URP non letto:", robots(url)[1][:200], flush=True)
        return out
    testo = BeautifulSoup(r.text, "html.parser").get_text("\n")
    blocchi = re.split(r"\n\s*-\s*(?=[A-ZÀ-Ù'\s]{3,}\n)", testo)
    for b in blocchi:
        righe = [x.strip() for x in b.strip().splitlines() if x.strip()]
        if not righe:
            continue
        nome = righe[0]
        mail = re.findall(r"e-?mail:\s*([\w.\-+]+@[\w.\-]+)", b, re.I)
        pec = re.findall(r"pec:\s*([\w.\-+]+@[\w.\-]+)", b, re.I)
        out[slug(nome)] = ("; ".join(mail), "; ".join(pec))
    return out


def main():
    sig = sys.argv[1].upper()
    prov = SIGLE[sig]
    righe = [r for r in csv.DictReader(open("dati/comuni_da_verificare.csv", encoding="utf-8"))
             if r["provincia"] == prov]
    mail = email_urp(sig)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as ex:
        out = list(ex.map(lambda r: controlla(r, sig, mail), righe))
    with open(f"dati/verifica_{sig}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)


def controlla(r, sig, mail):
    if True:
        nome = r["comune"]
        home = ""
        html = ""
        m, p = mail.get(slug(nome), ("", ""))
        extra = []
        for indirizzo in m.split(";"):
            if "@" in indirizzo:
                dom = indirizzo.strip().split("@")[1]
                extra += [f"https://www.{dom}", f"https://{dom}"]
        err = []
        for c in candidati_sito(nome, sig) + extra:
            resp = get(c)
            if resp is not None:
                home, html = resp.url, resp.text
                break
            err.append(f"{urlparse(c).netloc}: {robots(c)[1][:60]}")
        albo = trova_albo(home, html) if html else ""
        if html and not albo:
            albo = trova_albo_profondo(home, html)
        # segue un eventuale passaggio intermedio verso la piattaforma esterna
        if albo and piattaforma(albo) in ("da identificare", "Albo (sito comune)"):
            resp = get(albo)
            if resp is not None:
                if urlparse(resp.url).netloc != urlparse(albo).netloc:
                    albo = resp.url
                else:
                    dentro = trova_albo(resp.url, resp.text)
                    if dentro and urlparse(dentro).netloc != urlparse(albo).netloc:
                        albo = dentro
        if albo:
            ok = consentito(albo)
            _, testo = robots(albo)
            lettura = {True: "consentita", False: "vietata da robots.txt", None: "sito non raggiungibile"}[ok]
            if testo.startswith("HTTP "):
                lettura = f"robots.txt non leggibile ({testo})"
            if ok is False and halley_ambiguo(testo):
                lettura = ESITO_AMBIGUO
        else:
            lettura, testo = "albo non trovato", ""
        riga = ({"comune": nome, "n_mercati": r["n_mercati"], "sito": home, "albo": albo,
                    "piattaforma": piattaforma(albo) if albo else "", "lettura_automatica": lettura,
                    "robots_estratto": " | ".join(testo.splitlines()[:12])[:400],
                    "email": m, "pec": p, "siti_provati_errori": "; ".join(err)[:300]})
        print(nome, "|", home, "|", albo, "|", lettura, flush=True)
        return riga


if __name__ == "__main__":
    main()
