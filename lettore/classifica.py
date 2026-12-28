"""Mercatopedia - classificazione degli atti con Gemini.

Prende gli atti "da_analizzare" in dati/bandi/candidati.json e, per ciascuno:
  1. chiede a Gemini, dal solo OGGETTO, se è un bando, un avviso sui mercati,
     una ricognizione dei posteggi, un altro atto sul commercio (regolamenti,
     tariffe, graduatorie) o da scartare;
  2. solo per i BANDI scarica il PDF dell'atto e chiede a Gemini i dettagli
     (mercato o fiera, giorno, settore, numero posteggi, scadenza, riassunto).
Le graduatorie non vengono mai mandate a Gemini come PDF, perché contengono
nomi di persone: basta l'oggetto.

La chiave NON va scritta nel codice: si legge dalla variabile d'ambiente
GEMINI_API_KEY (vedi LEGGIMI.md). Il modello si può cambiare con GEMINI_MODEL.

Uso:
    python lettore/classifica.py            # classifica gli atti nuovi
    python lettore/classifica.py --prova    # prova su esempi inventati, senza toccare i dati
    python lettore/classifica.py --pdf URL  # prova i dettagli su un PDF di bando qualsiasi
"""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from lettore import RADICE, Sessione, carica  # noqa: E402

MODELLO = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
URL_API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
PAUSA_API = 7          # secondi tra due chiamate: resta sotto i limiti del piano gratuito
ATTESA_RISPOSTA = 60   # secondi oltre i quali si considera che Gemini non risponde
MAX_PDF = 15 * 1024 * 1024

CATEGORIE = ["bando", "avviso", "ricognizione", "altro_commercio", "scarta"]

ISTRUZIONI_1 = """Sei l'assistente di Mercatopedia, un sito gratuito per i commercianti ambulanti italiani.
Ricevi l'OGGETTO di un atto pubblicato sull'albo pretorio di un Comune e devi classificarlo:
- "bando": avviso/bando pubblico per ASSEGNARE posteggi o concessioni nei mercati, nelle fiere,
  nei posteggi isolati o nei mercatini (nuovi posteggi, posteggi liberi o vacanti, riassegnazioni,
  rinnovi delle concessioni con procedura di selezione, migliorie aperte a domanda).
- "avviso": notizie utili per chi frequenta i mercati: mercato spostato, anticipato, sospeso,
  annullato, straordinario, cambio di calendario o di area. Vanno qui anche le fiere e le
  manifestazioni di vendita in cui i protagonisti sono gli ambulanti (es. "Ambulanti di via Roma").
  Vanno qui anche le ordinanze di viabilità che indicano date particolari del mercato (es. il mercato
  si tiene il 24 e il 31 dicembre), ma non quelle sulla viabilità ordinaria di tutto l'anno.
  Non vanno qui i mercatini di Natale e gli eventi senza riferimento agli ambulanti.
- "ricognizione": ricognizione o censimento, da parte del Comune, delle aree o dei posteggi per il
  commercio su aree pubbliche (es. ai sensi dell'art. 11 della legge 214/2023): può anticipare un bando.
- "altro_commercio": atti sul commercio su aree pubbliche che non sono né bandi, né avvisi, né ricognizioni:
  regolamenti, tariffe e canoni, graduatorie ed esiti, delibere di istituzione di mercati, spunta.
- "scarta": tutto il resto (lavori, forniture, viabilità non legata al mercato, eventi, personale...).
Rispondi solo in JSON."""

SCHEMA_1 = {
    "type": "OBJECT",
    "properties": {
        "categoria": {"type": "STRING", "enum": CATEGORIE},
        "motivo": {"type": "STRING", "description": "massimo 15 parole, in italiano"},
    },
    "required": ["categoria", "motivo"],
}

ISTRUZIONI_2 = """Sei l'assistente di Mercatopedia. Ricevi il testo (PDF) di un bando comunale per
l'assegnazione di posteggi su aree pubbliche. Estrai i dati richiesti, in italiano.
Regole:
- Non riportare MAI nomi, codici fiscali o altri dati di persone.
- Se un dato non c'è, usa null: non inventare.
- Le date nel formato GG/MM/AAAA.
- In posteggi_riservati metti una voce per ogni gruppo di posteggi riservati a una categoria
  (es. settore alimentare, produttori agricoli, persone con disabilità, imprese artigiane), con quanti
  sono. Se non ce ne sono, lista vuota. Se ce ne sono, dillo in breve anche nel riassunto.
- Il riassunto: massimo 300 caratteri, chiaro per un ambulante, con cosa si assegna, dove, quando
  scade e come si fa domanda (es. via PEC, SUAP, a mano)."""

SCHEMA_2 = {
    "type": "OBJECT",
    "properties": {
        "tipo": {"type": "STRING", "enum": ["nuovi_posteggi", "posteggi_liberi", "riassegnazione",
                                            "rinnovo_concessioni", "miglioria", "altro"]},
        "luogo": {"type": "STRING", "enum": ["mercato", "fiera", "posteggio_isolato", "mercatino", "piu_luoghi"]},
        "nome_mercato_o_fiera": {"type": "STRING", "nullable": True},
        "giorno_svolgimento": {"type": "STRING", "nullable": True},
        "settore": {"type": "STRING", "enum": ["alimentare", "non_alimentare", "entrambi", "non_indicato"]},
        "numero_posteggi": {"type": "INTEGER", "nullable": True},
        "riservati_produttori_agricoli": {"type": "BOOLEAN"},
        "posteggi_riservati": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {"numero": {"type": "INTEGER", "nullable": True},
                           "riservato_a": {"type": "STRING"}},
            "required": ["riservato_a"]}},
        "scadenza_domande": {"type": "STRING", "nullable": True},
        "modalita_domanda": {"type": "STRING", "nullable": True},
        "riassunto": {"type": "STRING"},
        "affidabilita": {"type": "STRING", "enum": ["alta", "media", "bassa"]},
    },
    "required": ["tipo", "luogo", "settore", "riassunto", "affidabilita", "riservati_produttori_agricoli",
                 "posteggi_riservati"],
}


class ErroreGemini(Exception):
    pass


def chiedi_gemini(chiave, istruzioni, parti, schema, tentativi=4):
    corpo = {
        "systemInstruction": {"parts": [{"text": istruzioni}]},
        "contents": [{"role": "user", "parts": parti}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                             "temperature": 0},
    }
    attesa = 20
    for n in range(tentativi):
        problema = None
        try:
            r = requests.post(URL_API.format(m=MODELLO), json=corpo, timeout=ATTESA_RISPOSTA,
                              headers={"x-goog-api-key": chiave, "Content-Type": "application/json"})
            if r.status_code == 429 or r.status_code >= 500:
                problema = f"HTTP {r.status_code}"
        except (requests.Timeout, requests.ConnectionError) as e:
            problema = type(e).__name__
        if problema:
            if n < tentativi - 1:
                print(f"   Gemini non disponibile ({problema}), riprovo tra {attesa} s")
                time.sleep(attesa)
                attesa *= 2
            continue
        if r.status_code != 200:
            raise ErroreGemini(f"HTTP {r.status_code}: {r.text[:300]}")
        dati = r.json()
        try:
            testo = dati["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(testo)
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise ErroreGemini(f"risposta non valida: {str(dati)[:300]}") from e
    raise ErroreGemini("troppi tentativi falliti (Gemini sovraccarico, internet assente o limite del piano gratuito)")


def classifica_oggetto(chiave, atto):
    testo = f"Comune: {atto.get('comune', '')}\nTipo atto: {atto.get('tipo', '')}\nOggetto: {atto['oggetto']}"
    return chiedi_gemini(chiave, ISTRUZIONI_1, [{"text": testo}], SCHEMA_1)


def scarica_pdf(s, url):
    r = s.get(url)
    if r is None:
        return None
    if not r.content.startswith(b"%PDF") or len(r.content) > MAX_PDF:
        return None   # file firmato .p7m, immagine o troppo grande: si resta sull'oggetto
    return r.content


def dettagli_bando(chiave, s, atto):
    for al in atto.get("allegati", []):
        pdf = scarica_pdf(s, al["url"])
        if pdf:
            parti = [{"inlineData": {"mimeType": "application/pdf", "data": base64.b64encode(pdf).decode()}},
                     {"text": f"Oggetto dell'atto: {atto['oggetto']}"}]
            d = chiedi_gemini(chiave, ISTRUZIONI_2, parti, SCHEMA_2)
            d["fonte"] = al["url"]
            return d
    # Nessun PDF leggibile: dettagli dal solo oggetto, con affidabilità bassa.
    d = chiedi_gemini(chiave, ISTRUZIONI_2, [{"text": f"(PDF non disponibile) Oggetto: {atto['oggetto']}"}], SCHEMA_2)
    d["affidabilita"] = "bassa"
    d["fonte"] = None
    return d


ESEMPI = [  # inventati, solo per provare: nessuno è un atto vero
    {"comune": "Esempio", "tipo": "Avvisi",
     "oggetto": "AVVISO PUBBLICO PER L'ASSEGNAZIONE IN CONCESSIONE DECENNALE DI N. 4 POSTEGGI LIBERI NEL MERCATO SETTIMANALE DEL SABATO - SETTORE NON ALIMENTARE",
     "atteso": "bando"},
    {"comune": "Esempio", "tipo": "Ordinanze",
     "oggetto": "ANTICIPAZIONE DEL MERCATO SETTIMANALE DEL VENERDI' 25/12 A GIOVEDI' 24/12",
     "atteso": "avviso"},
    {"comune": "Esempio", "tipo": "Determinazioni",
     "oggetto": "APPROVAZIONE GRADUATORIA DEFINITIVA PER L'ASSEGNAZIONE DEI POSTEGGI DELLA FIERA DI SAN MARTINO",
     "atteso": "altro_commercio"},
    {"comune": "Esempio", "tipo": "Determinazioni",
     "oggetto": "AFFIDAMENTO PER LA FORNITURA DI MATERIALI DA FERRAMENTA PER MANUTENZIONI EDIFICI ED AREE PUBBLICHE",
     "atteso": "scarta"},
    {"comune": "Esempio", "tipo": "Delibere di Giunta",
     "oggetto": "MANIFESTAZIONE LOCALE \"GLI AMBULANTI IN PIAZZA\" DI DOMENICA 14 MARZO: RICONOSCIMENTO E DIRETTIVE",
     "atteso": "avviso"},
    {"comune": "Esempio", "tipo": "Determinazioni",
     "oggetto": "RICOGNIZIONE ANNUALE DEI POSTEGGI DEL MERCATO SETTIMANALE AI SENSI DELL'ART. 11 LEGGE 214/2023",
     "atteso": "ricognizione"},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prova", action="store_true")
    ap.add_argument("--pdf")
    args = ap.parse_args()

    chiave = os.environ.get("GEMINI_API_KEY")
    if not chiave:
        print("Manca la chiave: imposta la variabile GEMINI_API_KEY (vedi lettore/LEGGIMI.md).")
        sys.exit(1)
    print(f"Modello: {MODELLO}")

    if args.prova:
        giusti = 0
        for e in ESEMPI:
            r = classifica_oggetto(chiave, e)
            ok = r["categoria"] == e["atteso"]
            giusti += ok
            print(f"{'OK ' if ok else 'NO '} {r['categoria']:16} (atteso {e['atteso']}) - {r['motivo']}")
            time.sleep(PAUSA_API)
        print(f"\nGiusti: {giusti} su {len(ESEMPI)}")
        return

    s = Sessione()
    if args.pdf:
        d = dettagli_bando(chiave, s, {"oggetto": "(prova)", "allegati": [{"url": args.pdf}]})
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return

    percorso = RADICE / "dati/bandi/candidati.json"
    candidati = carica(percorso, [])
    da_fare = [c for c in candidati if c.get("stato") == "da_analizzare"]
    print(f"Atti da classificare: {len(da_fare)}")
    conta = {k: 0 for k in CATEGORIE}
    for c in da_fare:
        try:
            r = classifica_oggetto(chiave, c)
            time.sleep(PAUSA_API)
            c["categoria"] = r["categoria"]
            c["motivo"] = r["motivo"]
            if r["categoria"] == "bando":
                c["dettagli"] = dettagli_bando(chiave, s, c)
                time.sleep(PAUSA_API)
            c["stato"] = "classificato"
            conta[r["categoria"]] += 1
            print(f"- {c['comune']}: {r['categoria'].upper()} - {c['oggetto'][:80]}")
        except ErroreGemini as e:
            print(f"- {c['comune']}: ERRORE {e} (riprovo alla prossima)")
        # salva dopo ogni atto: se si interrompe, il lavoro fatto non si perde
        json.dump(candidati, open(percorso, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\nRisultato: " + ", ".join(f"{k} {v}" for k, v in conta.items()))


if __name__ == "__main__":
    try:
        main()
    except ErroreGemini as e:
        print(f"Prova non riuscita: {e}")
        sys.exit(1)
