# Mercatopedia

Bandi per posteggi in mercati e fiere, raccolti dagli albi pretori dei Comuni italiani e scritti in modo chiaro, per gli ambulanti.

Si parte dal **Veneto**.

> Nome provvisorio. Fa sempre fede il bando ufficiale pubblicato dal Comune.

## Come funziona

1. Due volte a settimana (martedì e venerdì mattina) uno script su GitHub Actions legge gli albi pretori dei Comuni.
2. Le parole chiave scartano gli atti che non riguardano il commercio su aree pubbliche.
3. I PDF rimasti vengono letti con Gemini, che estrae Comune, mercato o fiera, giorno, posti, settore e scadenza.
4. I bandi vengono salvati nella cartella `dati/` e pubblicati nel canale Telegram della provincia.
5. Il sito, servito da GitHub Pages, legge i dati e li mostra.

Nessun dato personale degli utenti viene raccolto: i bandi salvati restano nel browser e gli avvisi passano da canali Telegram.

## Struttura

```
dati/
  canali_telegram.json   canali privati per provincia (link d'invito)
  comuni_pilota.json     Comuni da cui partire
scraper/                 script di raccolta (da scrivere)
sito/                    pagine del sito (da scrivere)
```

## Segreti (Settings → Secrets and variables → Actions)

| Nome | Cosa contiene |
|---|---|
| `GEMINI_API_KEY` | chiave di Google AI Studio |
| `TELEGRAM_BOT_TOKEN` | token del bot fornito da BotFather |

Le chiavi non vanno mai scritte nel codice: il repository è pubblico.

## Da fare prima del lancio

- [ ] Aggiungere il link al sito nella descrizione di ogni canale Telegram
- [ ] Pagina privacy
- [ ] Pagina "Come funziona" e fonti dei dati


## Dove gira il controllo dei bandi (decisione del 18/12/2026)

Molti siti comunali (circa 50 Comuni su 75 in provincia di Treviso) non rispondono
alle connessioni dai server di GitHub, probabilmente perché accettano solo
connessioni dall'Italia. Per questo il controllo dei bandi gira **sul PC di Manuel**
(fisso, connessione italiana):

- martedì e venerdì alle **6:30**, avviato dall'Utilità di pianificazione di Windows;
- il PC resta in **sospensione** e Windows lo sveglia da solo (nessun promemoria);
- se un controllo salta, viene recuperato alla prima accensione successiva;
- più avanti: chiedere un finanziamento o ospitalità su un server alle associazioni di categoria.

GitHub resta il posto dove stanno il codice, i dati e il sito pubblico.

## Avvisi mercati (decisione del 21/12/2026)

Il lettore trova anche atti che non sono bandi ma servono agli ambulanti:
mercati spostati, sospesi, anticipati o straordinari. Il Comune di solito
avvisa solo chi ha un posteggio fisso, quindi gli spuntisti spesso non lo sanno.

- Per ora **si salvano e basta**: Gemini classifica ogni atto in
  `bando`, `avviso` o `scarta`, e gli avvisi restano nei dati senza essere pubblicati.
- In seguito potranno andare nei canali Telegram (e sul sito), con una nota chiara:
  "copriamo solo i Comuni che leggiamo: se non c'è l'avviso non vuol dire che il mercato si fa".

## Prossimi passi (aggiornato 18/12/2026)

1. Verifica albi e richieste di permesso per le province rimaste: Padova, Vicenza, Verona, Belluno, Rovigo
   (stesso metodo di Treviso: controllo dal PC di Manuel, mail solo ai Comuni che bloccano, documento d'identità solo a chi lo chiede).
2. Dopo i mercati: cercare un calendario delle fiere del Veneto e aggiungere i Comuni che hanno solo fiere (non presenti nel calendario mercati).
