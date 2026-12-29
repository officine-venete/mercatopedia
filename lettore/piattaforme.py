"""Lettori degli albi pretori, uno per piattaforma.

Ogni lettore riceve una sessione HTTP (che rispetta già robots.txt e le pause)
e l'indirizzo dell'albo, e restituisce una lista di atti:
    {"id", "oggetto", "tipo", "data", "fine", "link"}
Legge gli atti più recenti, fino a GIORNI giorni fa: il controllo gira due volte
a settimana, quindi non serve scorrere tutto l'archivio.
"""
import re
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse, parse_qs

from bs4 import BeautifulSoup


def _testo(el):
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


# I Comuni grandi pubblicano anche 40 atti al giorno: un numero fisso di pagine
# farebbe perdere dei bandi tra un giro e l'altro (o se un giro salta).
GIORNI = 10
MAX_PAGINE = 40


def _basta(atti_pagina, letti_prima, pagine, n):
    """Ci si può fermare dopo la pagina n (la prima è 1)?"""
    nuovi = [a for a in atti_pagina if a["id"] not in letti_prima]
    if not nuovi or n >= (pagine or MAX_PAGINE):
        return True
    if pagine:
        return False
    try:
        ultima = datetime.strptime(nuovi[-1]["data"], "%d/%m/%Y")
    except ValueError:
        return n >= 3
    return n >= 2 and ultima < datetime.now() - timedelta(days=GIORNI)


def riconosci(url):
    u = url.lower()
    if "/servizionline/albopretorio/" in u:
        return "serviziononline"
    if "trasparenza-valutazione-merito.it" in u or "-online.altovicentino.it" in u or u.endswith("/web/trasparenza/albo-pretorio"):
        return "maggioli"
    if "mc_p_ricerca.php" in u:
        return "halley"
    if "albopretorioconsultazione.aspx" in u:
        return "hypersic"
    return None


# ---------------------------------------------------------------- ServiziOnLine
# servizi.comune.X/ServiziOnLine/AlboPretorio/AlboPretorio (Kibernetes ComuneWeb)
# La pagina elenca gli atti in pubblicazione; ogni atto ha un link permanente
# ?anno=AAAA&numero=N. Il dettaglio con gli allegati si chiede a
# /Gestore.ashx/getDettaglioPubblicazione con il gettone anti-CSRF della pagina.

RIGA_SOL = re.compile(r"^(\d+)/(\d{4}) del (\d{2}/\d{2}/\d{4})\s*-\s*(.*)$")


def leggi_serviziononline(s, url, pagine=1):
    r = s.get(url)
    if r is None:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    atti = []
    for li in soup.select("#tableAlboPretorio li"):
        span = li.select_one("span.text")
        if not span:
            continue
        em = span.find("em")
        oggetto = _testo(em)
        if em:
            em.extract()
        testa = _testo(span)
        m = RIGA_SOL.match(testa)
        if not m:
            continue
        numero, anno, data, tipo = m.groups()
        coll = li.select_one("[id^=collapse]")
        atti.append({
            "id": f"{anno}/{numero}",
            "oggetto": oggetto,
            "tipo": tipo.split(" - ")[0].strip(),
            "data": data,
            "fine": "",
            "link": f"{url.split('?')[0]}?anno={anno}&numero={numero}",
            "_urlkey": coll.get("urlkey") if coll else "",
            "_divid": coll.get("id") if coll else "",
        })
    return atti


def allegati_serviziononline(s, url, atto):
    """Scarica il dettaglio di un atto (date e allegati). Solo per gli atti utili."""
    pag = s.get(atto["link"])
    if pag is None or not atto.get("_urlkey"):
        return []
    soup = BeautifulSoup(pag.text, "html.parser")
    tok = soup.select_one("#hfAntiCSRF")
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    r = s.post(base + "/Gestore.ashx/getDettaglioPubblicazione",
               data='{"Id":"%s","urlKey":"%s"}' % (atto["_divid"], atto["_urlkey"]),
               headers={"X-CSRF-Token": tok.get("value") if tok else "",
                        "X-Requested-With": "XMLHttpRequest",
                        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                        "Accept": "text/plain, */*; q=0.01",
                        "Referer": atto["link"]})
    if r is None:
        return []
    d = BeautifulSoup(r.text, "html.parser")
    testo = _testo(d)
    m = re.search(r"Fine pubblicazione (\d{2}/\d{2}/\d{4})", testo)
    if m:
        atto["fine"] = m.group(1)
    out = []
    for a in d.select("a[href*='FileDownload.aspx']"):
        if "eliminaFirma" in a["href"]:
            continue
        nome = _testo(a) or _testo(a.find_parent(["tr", "li", "div"]))
        parole = nome.split()
        if len(parole) % 2 == 0 and parole[:len(parole)//2] == parole[len(parole)//2:]:
            nome = " ".join(parole[:len(parole)//2])
        out.append({"nome": nome[:150],
                    "url": urljoin(base + "/", a["href"])})
    return out


# ---------------------------------------------------------------- Maggioli
# xxx.trasparenza-valutazione-merito.it: la pagina "albo-pretorio" rimanda a
# "dettaglio-albo-pretorio", che contiene un iframe .../papca/igrid/N/M con la
# tabella degli atti (righe tr[data-id], colonne annonumeroregistrazione,
# categoria, oggetto, periodo-pubblicazione). Si va avanti con "Avanti".

def _trova_igrid(s, url):
    """Trova la pagina con l'elenco degli atti. Tre casi visti:
    - la pagina contiene già l'elenco (Spinea);
    - il menu ha un elemento data-resource="Albo pretorio" con data-mainurl
      (.../papca/igrid/N) e data-parentid (M): l'elenco è .../igrid/N/M
      (Mogliano, Mirano, Este...). L'iframe lo crea il JavaScript, quindi
      nel sorgente non c'è;
    - in mancanza, un link diretto a .../papca/igrid/..."""
    r = s.get(url)
    if r is None:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    if soup.select("tr[data-id]"):
        return r
    for el in soup.select("[data-mainurl*='/papca/igrid/']"):
        nome = (el.get("data-resource") or "").strip().lower()
        pid = el.get("data-parentid")
        if not pid or pid == "null":
            pid = el.get("data-idmenuitem")  # Eraclea: parentid vuoto, si usa l'id della voce di menu
        if nome == "albo pretorio" and pid and pid != "null":
            return s.get(urljoin(r.url, f"{el['data-mainurl'].rstrip('/')}/{pid}"))
    fr = soup.select_one("iframe[src*='papca']")
    if fr:
        return s.get(urljoin(r.url, fr["src"]))
    for a in soup.find_all("a", href=True):
        if "/papca/igrid/" in a["href"]:
            return s.get(urljoin(r.url, a["href"]))
    return None


def _sezioni(s, url):
    """Albo diviso in sezioni ("Albo Pretorio - Determinazioni"...: Verona città)."""
    r = s.get(url)
    out = []
    for el in BeautifulSoup(r.text, "html.parser").select("[data-mainurl*='/papca/igrid/']") if r is not None else []:
        nome = (el.get("data-resource") or "").strip().lower()
        pid = el.get("data-parentid")
        if nome.startswith("albo pretorio - ") and "matrimoni" not in nome and pid and pid != "null":
            u = urljoin(r.url, f"{el['data-mainurl'].rstrip('/')}/{pid}")
            if u not in out:
                out.append(u)
    return out


def leggi_maggioli(s, url, pagine=None):
    r = _trova_igrid(s, url)
    if r is not None:
        return _leggi_griglia(s, r, pagine)
    atti = {}
    for u in _sezioni(s, url):
        for a in _leggi_griglia(s, s.get(u), pagine):
            atti.setdefault(a["id"], a)
    return list(atti.values())


def _sicuro(pagina, href):
    """Come urljoin, ma resta su https: Villafranca scrive http:// e lì non risponde."""
    u = urljoin(pagina, href)
    return re.sub(r"^http://", "https://", u) if pagina.startswith("https://") else u


def _leggi_griglia(s, r, pagine):
    atti = []
    for n in range(1, MAX_PAGINE + 1):
        if r is None:
            break
        prima = len(atti)
        soup = BeautifulSoup(r.text, "html.parser")
        for tr in soup.select("tr[data-id]"):
            per = _testo(tr.select_one("td.periodo-pubblicazione")).split()
            link = tr.select_one("a[title='Apri Dettaglio']") or tr.select_one("a.master-detail-list-link-a")
            atti.append({
                "id": tr["data-id"],
                "oggetto": _testo(tr.select_one("td.oggetto")),
                "tipo": _testo(tr.select_one("td.categoria")),
                "data": per[0] if per else "",
                "fine": per[1] if len(per) > 1 else "",
                "link": _sicuro(r.url, link["href"]) if link else r.url,
            })
        if _basta(atti[prima:], {a["id"] for a in atti[:prima]}, pagine, n):
            break
        avanti = next((a for a in soup.find_all("a", href=True)
                       if _testo(a) == "Avanti" and "paginationAction=NEXT" in a["href"]), None)
        if not avanti:
            break
        r = s.get(_sicuro(r.url, avanti["href"]))
    return atti


def allegati_maggioli(s, url, atto):
    """Nel dettaglio gli allegati sono in una tabella; l'indirizzo di ciascuno
    è scritto in base64 dentro onclick="window.open(atob('...'))".
    Si tiene la versione non firmata (PDF leggibile), se c'è."""
    import base64
    r = s.get(atto["link"])
    if r is None:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    out, visti = [], set()
    for tr in soup.select("tr[data-chiave-allegato]"):
        celle = tr.find_all("td")
        nome = _testo(celle[0]) if celle else "Allegato"
        scelto = None
        for a in tr.select("a[onclick*='atob']"):
            m = re.search(r"atob\('([^']+)'\)", a["onclick"])
            if not m:
                continue
            u = base64.b64decode(m.group(1)).decode("utf-8", "replace")
            if scelto is None or "downloadSigned=false" in u:
                scelto = u
        if scelto and scelto not in visti:
            visti.add(scelto)
            out.append({"nome": nome[:150], "url": scelto})
    return out


# ---------------------------------------------------------------- Halley
# .../mc/mc_p_ricerca.php: 8 atti per pagina, i più recenti per primi,
# pagine successive con ?pag=1, ?pag=2 ... Dettaglio: mc_p_dettaglio.php?id_pubbl=N

def leggi_halley(s, url, pagine=None):
    base = url.split("?")[0]
    atti = []
    for p in range(MAX_PAGINE):
        prima = len(atti)
        r = s.get(base if p == 0 else f"{base}?&pag={p}")
        if r is None:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.select("a[href*='mc_p_dettaglio.php?id_pubbl=']"):
            tr = a.find_parent("tr")
            if tr is None:
                continue
            celle = {}
            for st in tr.find_all("strong"):
                div = st.find_next_sibling("div")
                if div is not None:
                    celle[_testo(st).lower()] = _testo(div)
            pid = parse_qs(urlparse(a["href"]).query).get("id_pubbl", [""])[0]
            doc = []
            for el in tr.select("[onclick*='mc_attachment']"):
                m = re.search(r"'(mc_attachment\.php[^']*)'", el["onclick"])
                if m:
                    doc.append({"nome": "Documento", "url": urljoin(r.url, m.group(1).replace("&amp;", "&"))})
            atti.append({
                "id": pid,
                "oggetto": _testo(a),
                "tipo": celle.get("tipo", ""),
                "data": celle.get("data inizio", ""),
                "fine": celle.get("data fine", ""),
                "link": urljoin(r.url, a["href"]),
                "_doc": doc,
            })
        if _basta(atti[prima:], {a["id"] for a in atti[:prima]}, pagine, p + 1):
            break
    # la stessa riga può comparire due volte (vista desktop e mobile)
    visti, unici = set(), []
    for x in atti:
        if x["id"] not in visti:
            visti.add(x["id"])
            unici.append(x)
    return unici


def allegati_halley(s, url, atto):
    out = list(atto.get("_doc", []))
    r = s.get(atto["link"])
    if r is None:
        return out
    soup = BeautifulSoup(r.text, "html.parser")
    for el in soup.select("[onclick*='mc_attachment']"):
        m = re.search(r"'(mc_attachment\.php[^']*)'", el["onclick"])
        if m:
            u = urljoin(r.url, m.group(1).replace("&amp;", "&"))
            if all(x["url"] != u for x in out):
                out.append({"nome": _testo(el)[:150] or "Allegato", "url": u})
    for a in soup.find_all("a", href=True):
        h = a["href"]
        if "mc_attachment" in h or "download" in h.lower() or h.lower().endswith(".pdf"):
            out.append({"nome": _testo(a)[:150], "url": urljoin(r.url, h)})
    return out


# ---------------------------------------------------------------- Hypersic
# .../portale/albopretorio/albopretorioconsultazione.aspx: tabella con
# id, data, numero atto, numero registro, oggetto, categoria, ufficio, inizio, fine.

def leggi_hypersic(s, url, pagine=1):
    r = s.get(url)
    if r is None:
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    atti = []
    # Nel sorgente ci sono tutti gli atti in pubblicazione (la divisione in
    # pagine la fa il browser); aria-rowindex invece lo aggiunge il JavaScript.
    righe = soup.select("[data-name=tab_risultati_table] tbody tr") or soup.select("tr[aria-rowindex]")
    for tr in righe:
        td = [_testo(c) for c in tr.find_all("td")]
        if len(td) < 10:
            continue
        atti.append({
            "id": td[1],
            "oggetto": td[5],
            "tipo": td[6],
            "data": td[8],
            "fine": td[9],
            "link": url,
        })
    return atti


def allegati_hypersic(s, url, atto):
    return []  # il dettaglio si apre con un postback: per ora si rimanda all'elenco


LETTORI = {
    "serviziononline": (leggi_serviziononline, allegati_serviziononline),
    "maggioli": (leggi_maggioli, allegati_maggioli),
    "halley": (leggi_halley, allegati_halley),
    "hypersic": (leggi_hypersic, allegati_hypersic),
}
