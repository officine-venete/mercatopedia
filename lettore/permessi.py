"""Riconosce il robots.txt standard di Halley scritto in modo ambiguo.

Nel file le regole per tutti i programmi ("User-agent: *") sono disattivate con
il #, e alla fine c'è un divieto pensato solo per BLEXBot. Alla lettera però quel
divieto vale per tutti, perché in mezzo non c'è nessuna regola attiva.

Decisione del 28/12/2026:
- Comuni a cui abbiamo già scritto: si aspetta il consenso o il file corretto;
- Comuni aggiunti dopo, mai contattati: l'albo si legge (ESITO_AMBIGUO);
- chi ha detto no e chi ha un divieto chiaro: mai.
"""
import re
from urllib.robotparser import RobotFileParser

ESITO_AMBIGUO = "sì (robots.txt Halley ambiguo: divieto pensato solo per BLEXBot)"
# parole nella colonna "stato" che dicono che il Comune è già stato contattato
CONTATTATO = re.compile(r"inviat|telefon|rispost|negat|esclus|consenso", re.I)


def regole(testo):
    """Regole di robots.txt lette due volte: com'è scritto e tutto in minuscolo.

    Su molti server /Servizi/ e /servizi/ sono la stessa cartella, ma per
    robots.txt sono diverse: il divieto deve valere per tutte e due.
    """
    out = []
    for t in (testo, testo.lower()):
        rp = RobotFileParser()
        rp.parse(t.splitlines())
        out.append(rp)
    return out


def permesso(rp_normale, rp_minuscolo, ua, url):
    return (all(rp_normale.can_fetch(a, u) for a in (ua, "*") for u in (url, url.lower()))
            and all(rp_minuscolo.can_fetch(a, url.lower()) for a in (ua.lower(), "*")))


def halley_ambiguo(testo):
    """True solo se il file ha esattamente quella forma; nel dubbio False."""
    gruppi, agenti, regole = [], [], []   # gruppi: (programmi, regole attive)
    disattivate = False                   # "#Disallow" subito dopo "User-agent: *"
    for riga in testo.splitlines():
        riga = riga.strip().lstrip("\ufeff")
        if riga.startswith("#"):
            if agenti and agenti[-1] == "*" and not regole and re.match(r"#\s*disallow\s*:", riga, re.I):
                disattivate = True
            continue
        campo, due_punti, valore = riga.split("#")[0].partition(":")
        campo, valore = campo.strip().lower(), valore.strip()
        if not due_punti:
            continue
        if campo == "user-agent":
            if regole:
                gruppi.append((agenti, regole))
                agenti, regole = [], []
            agenti.append(valore.lower())
        elif campo in ("allow", "disallow"):
            regole.append((campo, valore))
    gruppi.append((agenti, regole))
    generali = [g for g in gruppi if "*" in g[0]]
    if any("mercatopedia" in a for g in gruppi for a in g[0]) or len(generali) != 1:
        return False
    agenti, regole = generali[0]
    return disattivate and agenti[-2:] == ["*", "blexbot"] and regole == [("disallow", "/")]


def ammesso_ambiguo(riga):
    """Il Comune è segnato come leggibile per questa regola e mai contattato?"""
    return riga["lettura_automatica"] == ESITO_AMBIGUO and not CONTATTATO.search(riga["stato"] or "")
