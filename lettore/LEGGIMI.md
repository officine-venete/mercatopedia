# Lettore degli albi pretori

Legge gli albi dei Comuni che lo consentono (colonna `lettura_automatica` di
`dati/comuni_da_verificare.csv`) e mette da parte gli atti che parlano di
posteggi, mercati, fiere e commercio su aree pubbliche.

Piattaforme gestite: ServiziOnLine (Kibernetes), Maggioli JCityGov, Halley, Hypersic.

## Regole che rispetta
- legge robots.txt di ogni sito e salta le pagine vietate;
- si presenta come `MercatopediaBot/0.1` con il link al progetto;
- una richiesta alla volta, almeno 2 secondi tra due richieste allo stesso sito;
- legge solo le prime pagine (gli atti più recenti);
- non salva dati personali: solo oggetto, date, link e allegati dell'atto.

## Come si usa (sul PC di casa, connessione italiana)
```
pip install -r lettore/requirements.txt
python lettore/lettore.py                          # tutti gli albi leggibili
python lettore/lettore.py --comune Follina --tutti  # prova su un Comune
```
Risultati in `dati/bandi/candidati.json` (atti da analizzare) e
`dati/bandi/visti.json` (atti già visti, per non ripeterli).

## Prove
`python lettore/test/test_parser.py` prova i lettori su pagine salvate, senza internet.
