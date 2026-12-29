# Lettore degli albi pretori

Legge gli albi dei Comuni che lo consentono (colonna `lettura_automatica` di
`dati/comuni_da_verificare.csv`) e mette da parte gli atti che parlano di
posteggi, mercati, fiere e commercio su aree pubbliche.

Piattaforme gestite: ServiziOnLine (Kibernetes), Maggioli JCityGov, Halley, Hypersic.

## Regole che rispetta
- legge robots.txt di ogni sito e salta le pagine vietate;
- unica eccezione, il robots.txt standard di Halley scritto in modo ambiguo (il divieto è
  pensato per BLEXBot ma alla lettera vale per tutti): l'albo si legge solo se il Comune è
  stato aggiunto dopo il 28/12/2026 e non è mai stato contattato. Per i Comuni già
  contattati si aspetta il consenso o il file corretto (vedi `permessi.py`);
- chi ha detto no resta escluso;
- si presenta come `MercatopediaBot/0.1` con il link al progetto;
- una richiesta alla volta, almeno 2 secondi tra due richieste allo stesso sito;
- legge solo gli atti degli ultimi 10 giorni circa;
- non salva dati personali: solo oggetto, date, link e allegati dell'atto.

## Come si usa (sul PC di casa, connessione italiana)
```
pip install -r lettore/requirements.txt
python lettore/lettore.py                          # tutti gli albi leggibili
python lettore/lettore.py --comune Follina --tutti  # prova su un Comune
```
Risultati in `dati/bandi/candidati.json` (atti da analizzare) e
`dati/bandi/visti.json` (atti già visti, per non ripeterli).

## Bollettino della Regione (`bur.py`)
Cerca nel BUR del Veneto gli avvisi dei Comuni sui posteggi degli ultimi 200 giorni e li mette
nel gruppo **annuncio**. L'avviso dice quando esce il bando, che poi va cercato all'albo del Comune:
serve soprattutto per i Comuni di cui non possiamo leggere l'albo.
`python lettore/bur.py --prova 700` mostra quelli degli ultimi 700 giorni senza salvare niente.
Si pubblicano solo i dati essenziali, con parole nostre, la fonte e il link.

## Notizie dei siti comunali (`notizie.py`)
Per i Comuni di cui non leggiamo l'albo cerca "posteggi" e "mercato" nella ricerca interna del sito,
solo se robots.txt lo permette. Sui siti "myportal" (il portale della Regione) legge le ultime 60 notizie. Non tocca l'albo né Amministrazione trasparente. Restano fuori i Comuni
che hanno detto no (nella colonna `stato`: negata, escluso, non ricontattare).
Tiene solo gli avvisi non scaduti o, se la scadenza manca, degli ultimi 60 giorni.
`python lettore/notizie.py --verifica` aggiorna l'elenco dei siti utilizzabili (`dati/siti_notizie.csv`):
va rilanciato quando si aggiungono province.

## Prove
`python lettore/test/test_parser.py` prova i lettori su pagine salvate, senza internet.

## Classificazione con Gemini (`classifica.py`)

Per ogni atto trovato dal lettore, Gemini decide se è un **bando**, un **avviso** sui mercati,
una **ricognizione** dei posteggi (può anticipare un bando),
un **altro atto sul commercio** (regolamenti, tariffe, graduatorie) o da **scartare**.
Solo per i bandi scarica il PDF e ne estrae i dettagli (mercato o fiera, giorno, settore,
numero posteggi, posteggi riservati, scadenza, come fare domanda, riassunto).

Protezione dei dati: il piano gratuito di Gemini può usare i contenuti inviati per migliorare
i prodotti Google. Per questo a Gemini va solo l'oggetto degli atti; il PDF solo per i bandi,
mai per le graduatorie (che contengono nomi). Il riassunto non deve contenere nomi di persone.

### Preparazione (una volta sola)
1. Prendi la chiave da https://aistudio.google.com/apikey (accesso con il tuo account Google).
2. Nel prompt dei comandi scrivi (al posto di LA_TUA_CHIAVE la chiave vera):
   `setx GEMINI_API_KEY "LA_TUA_CHIAVE"` e poi chiudi e riapri il prompt.
   La chiave resta solo sul PC: non va scritta nei file né mandata in chat.

### Prove
```
python lettore\classifica.py --prova      # 6 esempi inventati, deve dire 6 su 6
python lettore\classifica.py --pdf URL    # dettagli da un PDF di bando qualsiasi
python lettore\classifica.py              # classifica gli atti trovati dal lettore
```
Se Google cambia nome al modello: `setx GEMINI_MODEL "nome-modello"`.
