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
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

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
    rp = urllib.robotparser.RobotFileParser()
    testo = ""
    try:
        r = S.get(base + "/robots.txt", timeout=20)
        time.sleep(PAUSA)
        if r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
            testo = r.text
            rp.parse(testo.splitlines())
        elif r.status_code in (401, 403):
            rp.disallow_all = True
            testo = f"HTTP {r.status_code}"
        else:
            rp.parse([])
            testo = f"(nessun robots.txt, HTTP {r.status_code})"
    except Exception as e:  # sito irraggiungibile
        rp = None
        testo = f"ERRORE {type(e).__name__}"
    _robots[base] = (rp, testo)
    return _robots[base]


def consentito(url):
    rp, _ = robots(url)
    if rp is None:
        return None
    return rp.can_fetch(UA, url) and rp.can_fetch("*", url)


def get(url):
    if consentito(url) is not True:
        return None
    try:
        r = S.get(url, timeout=25, allow_redirects=True)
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
    return [f"https://www.comune.{s}.{sig}.it", f"https://comune.{s}.{sig}.it",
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
    soup = BeautifulSoup(html, "html.parser")
    migliori = []
    for a in soup.find_all("a", href=True):
        t = (a.get_text(" ", strip=True) + " " + a["href"]).lower()
        if "albo" in t and "pretorio" in t or "albo on" in t or "albo-on" in t or "alboonline" in t:
            migliori.append(urljoin(home, a["href"]))
    return migliori[0] if migliori else ""


def email_urp(sig):
    """Email ordinarie dalla pagina Rete degli URP della Regione Veneto."""
    prov = SIGLE[sig].lower()
    url = f"https://www.regione.veneto.it/web/rete-degli-urp-del-veneto/enti-{prov}"
    r = get(url)
    out = {}
    if not r:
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
    out = []
    for r in righe:
        nome = r["comune"]
        home = ""
        html = ""
        m, p = mail.get(slug(nome), ("", ""))
        extra = []
        for indirizzo in m.split(";"):
            if "@" in indirizzo:
                dom = indirizzo.strip().split("@")[1]
                extra += [f"https://www.{dom}", f"https://{dom}"]
        for c in candidati_sito(nome, sig) + extra:
            resp = get(c)
            if resp is not None:
                home, html = resp.url, resp.text
                break
        albo = trova_albo(home, html) if html else ""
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
        else:
            lettura, testo = "albo non trovato", ""
        out.append({"comune": nome, "n_mercati": r["n_mercati"], "sito": home, "albo": albo,
                    "piattaforma": piattaforma(albo) if albo else "", "lettura_automatica": lettura,
                    "robots_estratto": " | ".join(testo.splitlines()[:12])[:400],
                    "email": m, "pec": p})
        print(nome, "|", home, "|", albo, "|", lettura, flush=True)
    with open(f"dati/verifica_{sig}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)


if __name__ == "__main__":
    main()
