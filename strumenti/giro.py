"""Mercatopedia - giro automatico (martedì e venerdì alle 6:30).

Fa in fila, senza bisogno di nessuno:
  1. aspetta che internet sia pronto (il PC può essersi appena svegliato);
  2. controlla se qualche robots.txt "ambiguo" di Halley è stato corretto;
  3. legge gli albi consentiti (lettore/lettore.py);
  4. cerca gli avvisi sui posteggi nel Bollettino della Regione (lettore/bur.py);
  5. cerca gli avvisi nelle notizie dei Comuni di cui non leggiamo l'albo (lettore/notizie.py);
  6. fa smistare gli atti nuovi a Gemini (lettore/classifica.py);
  7. scrive un riepilogo in registri/ULTIMO_GIRO.txt.
Il dettaglio di ogni giro resta in registri/giro_AAAA-MM-GG_HHMM.txt.
Mentre lavora impedisce al PC di riaddormentarsi.

Uso a mano:
    python strumenti/giro.py
    python strumenti/giro.py --comune Follina   # prova veloce su un Comune solo
"""
import argparse
import csv
import ctypes
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
REGISTRI = RADICE / "registri"
CANDIDATI = RADICE / "dati/bandi/candidati.json"
SENZA_FINESTRA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# (categoria, titolo nel riepilogo), dalla più importante
GRUPPI = [("bando", "BANDI"), ("annuncio", "DAL BOLLETTINO DELLA REGIONE (il bando va cercato all'albo del Comune)"),
          ("ricognizione", "RICOGNIZIONI (possono anticipare un bando)"),
          ("avviso", "AVVISI SUI MERCATI")]


def resta_sveglio(attivo):
    if os.name == "nt":  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if attivo else 0x80000000)


def ambiente():
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if os.name == "nt":  # la chiave salvata con setx, anche se il processo non la vede ancora
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            for nome in ("GEMINI_API_KEY", "GEMINI_MODEL"):
                try:
                    env[nome] = winreg.QueryValueEx(k, nome)[0]
                except OSError:
                    pass
    return env


def aspetta_internet(minuti=60):  # l'antenna Wi-Fi può metterci mezz'ora a riprendersi
    import requests
    fine = time.time() + minuti * 60
    while time.time() < fine:
        try:
            requests.head("https://github.com", timeout=10)
            return True
        except requests.RequestException:
            time.sleep(10)
    return False


def esegui(passo, args, log, env, minuti):
    log.write(f"\n===== {passo} =====\n")
    log.flush()
    exe = str(Path(sys.executable).with_name("python.exe")) if os.name == "nt" else sys.executable
    try:
        return subprocess.run([exe, "-u", *args], cwd=RADICE, stdout=log, stderr=subprocess.STDOUT,
                              env=env, timeout=minuti * 60, creationflags=SENZA_FINESTRA).returncode
    except subprocess.TimeoutExpired:
        log.write(f"\nInterrotto dopo {minuti} minuti.\n")
        return "troppo lento"


def robots_corretti():
    """Comuni segnati 'robots.txt ambiguo' che adesso permettono la lettura."""
    sys.path.insert(0, str(RADICE / "lettore"))
    from lettore import Sessione
    s, aperti, quanti = Sessione(), [], 0
    for r in csv.DictReader(open(RADICE / "dati/comuni_da_verificare.csv", encoding="utf-8")):
        lettura = r["lettura_automatica"].lower()
        if lettura.startswith("no") and "ambiguo" in lettura and r["albo_pretorio"]:
            quanti += 1
            if s.consentito(r["albo_pretorio"]):
                aperti.append(f"{r['comune']} ({r['provincia']})")
    print(f"robots.txt ambigui ricontrollati: {quanti}, ora aperti: {len(aperti)}", flush=True)
    return aperti


def carica():
    try:
        return json.load(open(CANDIDATI, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def chiave(c):
    return (c["provincia"], c["comune"], c["id"])


def riepilogo(prima, problemi, aperti, nome_log):
    """prima: atti già smistati all'inizio del giro."""
    atti = carica()
    nuovi = [c for c in atti if c.get("stato") == "classificato" and chiave(c) not in prima]
    attesa = sum(c.get("stato") == "da_analizzare" for c in atti)
    conta = Counter(c["categoria"] for c in nuovi)
    r = [f"MERCATOPEDIA - giro del {datetime.now():%d/%m/%Y, finito alle %H:%M}", ""]
    r.append("ESITO: " + ("tutto bene" if not problemi else "CI SONO PROBLEMI - " + "; ".join(problemi)))
    r.append(f"Atti nuovi: {len(nuovi)} (bandi {conta['bando']}, annunci BUR {conta['annuncio']}, ricognizioni {conta['ricognizione']}, "
             f"avvisi {conta['avviso']}, altri atti {conta['altro_commercio']}, scartati {conta['scarta']})")
    if attesa:
        r.append(f"Atti ancora da smistare, ci riprova al prossimo giro: {attesa}")
    if aperti:
        r += ["", "ROBOTS.TXT ORA APERTO, da ricontrollare prima di leggere l'albo:"]
        r += [f"  - {a}" for a in aperti]
    for cat, titolo in GRUPPI:
        gruppo = [c for c in nuovi if c["categoria"] == cat]
        if not gruppo:
            continue
        r += ["", titolo]
        for c in gruppo:
            r.append(f"  - {c['comune']} ({c['provincia']}), {c.get('data', '')}: {c['oggetto'][:200]}")
            if c.get("fonte") == "sito del Comune":
                r.append("    Dalle notizie del sito" + (f", valida fino al {c['scadenza_notizia']}" if c.get("scadenza_notizia") else ""))
            d = c.get("dettagli")
            if d:
                r.append(f"    {d['riassunto']}")
                r.append(f"    Scadenza: {d.get('scadenza_domande') or 'non trovata, guarda il bando'}")
            if cat == "annuncio":
                if c.get("testo"):
                    r.append(f"    {c['testo']}")
                if c.get("albo"):
                    r.append(f"    Albo del Comune: {c['albo']}")
            r.append(f"    {c.get('link') or c['albo']}")
    r += ["", f"Dettaglio completo: registri\\{nome_log}"]
    return "\n".join(r) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--comune")
    args = ap.parse_args()
    REGISTRI.mkdir(exist_ok=True)
    nome_log = f"giro_{datetime.now():%Y-%m-%d_%H%M}.txt"
    prima = {chiave(c) for c in carica() if c.get("stato") == "classificato"}
    problemi, aperti = [], []
    resta_sveglio(True)
    try:
        with open(REGISTRI / nome_log, "w", encoding="utf-8") as log:
            sys.stdout = sys.stderr = log
            print(f"Inizio: {datetime.now():%d/%m/%Y %H:%M:%S}", flush=True)
            if not aspetta_internet():
                problemi.append("internet non disponibile")
            else:
                env = ambiente()
                try:
                    aperti = robots_corretti()
                except Exception as e:  # non deve fermare il giro
                    problemi.append(f"controllo robots.txt non riuscito ({type(e).__name__})")
                filtro = ["--comune", args.comune] if args.comune else []
                esito = esegui("LETTURA DEGLI ALBI", ["lettore/lettore.py", *filtro], log, env, 60)
                if esito != 0:
                    problemi.append(f"lettura degli albi interrotta ({esito})")
                esito = esegui("BOLLETTINO DELLA REGIONE", ["lettore/bur.py"], log, env, 10)
                if esito != 0:
                    problemi.append(f"ricerca nel BUR non riuscita ({esito})")
                esito = esegui("NOTIZIE DEI SITI COMUNALI", ["lettore/notizie.py", *filtro], log, env, 60)
                if esito != 0:
                    problemi.append(f"lettura delle notizie non riuscita ({esito})")
                esito = esegui("SMISTAMENTO CON GEMINI", ["lettore/classifica.py"], log, env, 90)
                if esito != 0:
                    problemi.append(f"smistamento interrotto ({esito})")
            print(f"\nFine: {datetime.now():%d/%m/%Y %H:%M:%S}", flush=True)
    except Exception as e:
        problemi.append(f"errore {type(e).__name__}: {e}")
    finally:
        sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
        testo = riepilogo(prima, problemi, aperti, nome_log)
        (REGISTRI / "ULTIMO_GIRO.txt").write_text(testo, encoding="utf-8-sig")
        resta_sveglio(False)
    if sys.stdout:
        print(testo)
    return 1 if problemi else 0


if __name__ == "__main__":
    sys.exit(main())
