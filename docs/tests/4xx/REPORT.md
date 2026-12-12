# Monster Tamers — Verifica E2E degli errori 4xx

Verifica dell'11 dicembre 2026 sul commit `60ccbb166c54845879c2929b64734e5dcd25b9fe`.
Nessuna correzione applicata. Il report finale del progetto in `engineering/report-source`
non è stato modificato: questo è un rapporto diagnostico separato.

## Esiti per scenario

| Scenario | Esito | Evidenza persistente dopo rimozione del fault e recovery |
|---|---|---|
| A — ricompensa, 403 | **BUG CONFERMATO** | Nessun mostro premio; `reward_done=true`, `reward_owned_id=null`; nessun retry |
| B — XP, 400 | **BUG CONFERMATO** | Tutti e tre gli starter a 0 XP; nessuna riga `xp_grants`; `xp_done=true`; nessun retry |
| C — cronologia, 403 | **BUG CONFERMATO** | Nessuna riga `encounter_records`; `history_done=true`; nessun retry |
| D — archiviazione, 403 | **BUG CONFERMATO** | Tre mostri ancora `active`, ma reset concluso e profilo già ruotato |
| D — pulizia squadre, 403 | **BUG CONFERMATO** | La squadra del vecchio run esiste ancora, ma reset concluso e profilo ruotato |
| D — nuovo pool/run, 403 | **BUG CONFERMATO** | Profilo sul vecchio run, `starters_chosen=true`, ma reset concluso |

Altri tre casi A con **401, 404 e 429** confermano la stessa perdita del premio.
Sono nove violazioni complessive delle invarianti, oltre a sei controlli riusciti.
Il test di regressione restituisce correttamente **exit code 1** sulla versione corrente.
Questo risultato non costituisce un test del prodotto superato.
Le due esecuzioni complete hanno entrambe restituito 1; la seconda ha verificato
anche gli effetti estranei al fault e la conclusione dei controlli tramite sweep.

## Ambiente, isolamento e determinismo

È stato usato lo stack Compose reale, compilato dai sorgenti: gateway Nginx, sei servizi
Quarkus in profilo `prod` e sei database PostgreSQL separati. Tutte le operazioni del
giocatore passano da `https://localhost:18443`, con verifica della CA. Le comunicazioni
proxy→servizi, encounters→proxy e le query di verifica PostgreSQL usano TLS verificato.

Il progetto dedicato è `tamer-4xx-verifica-20261211`: immagini, segreti, volumi e reti
dedicati. Gli altri stack presenti non sono stati usati. L'overlay non pubblica le
porte dei microservizi e cambia solo URL downstream di encounters, periodicità dello
sweep e rate limit del gateway. Il proxy inoltra normalmente agli upstream reali;
il fault riguarda solo POST, servizio, percorso e identificativo del singolo caso.
Ogni risposta 4xx iniettata ha `forwarded=false`: l'effetto non viene applicato.

Le fixture SQL sono limitate ai database nuovi: pool valido e fisso di dieci specie,
scelta via API degli starter 2/4/6, livello 30 e XP zero, run con due vittorie già
presenti nello stato. Il boss 14 originale è la specie 31 al livello 5. La squadra
viene validata e creata via gateway, poi la battaglia viene realmente giocata con
azioni `attack`. Non sono alterati catalogo, template, seed generator o motore.
Il seed varia; la vittoria è garantita dai limiti del danno: primo starter con
266 HP, almeno 21 danni per colpo, boss con 128 HP e al massimo 15 danni per colpo.
Entro sette round il boss perde e nessuno starter può essere sconfitto. XP attesi: 75
per ciascun membro, sotto la soglia di livello 450.

Questo è un E2E con fixture persistenti controllate e fault di comunicazione,
non una simulazione con mock unitari. Non verifica il percorso di progressione
necessario per guadagnare inizialmente i livelli e le due vittorie delle fixture.
D usa l'abbandono di una battaglia attiva, che invoca lo stesso orchestratore del
reset usato da sconfitta e fine run; non include una sconfitta combattuta.

## Analisi preliminare: contratti e causa

Tutti i percorsi seguenti sono POST interni autenticati con identità di servizio.

| Passo | Endpoint | Successo / idempotenza del contratto reale |
|---|---|---|
| Reward | `/internal/collections/{pid}/monsters` | 201 nuovo; 200 restituisce la stessa istanza per `encounter_id` |
| XP | `/internal/collections/{pid}/xp` | 200; `xp_grants.encounter_id` impedisce un secondo incremento |
| History | `/internal/history` | 201 nuovo; 200 stesso record per stesso giocatore e `encounter_id` |
| Archive | `/internal/collections/{pid}/archive` | 200 con conteggio, zero se già archiviato |
| Teams reset | `/internal/teams/{pid}/reset` | 200 con conteggio, zero se già rimosse |
| Players new-run | `/internal/players/{pid}/new-run` | 200; se il profilo è già ruotato restituisce il run corrente |

Riferimenti di codice, con righe sulla versione verificata:

- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/client/RemoteErrorMapper.java:19–37`:
  ogni stato da 400 a 499 diventa `RemoteClientError`, preservando status e codice.
- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/service/Remote.java:14–20`:
  `permanent()` considera sufficiente trovare quell'eccezione nella catena; non
  distingue endpoint, status o codice applicativo.
- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/client/MonstersClient.java:46–69`
  e gli analoghi client History/Teams/Players: timeout 2 s, due retry con delay
  200 ms; `abortOn=RemoteClientError` e `skipOn=RemoteClientError` nel circuit breaker.
- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/service/BattleCompletionService.java:127–172,206–222`:
  `close()` aggiorna la run, azzera la battaglia attiva e scrive l'outbox in una
  transazione locale; `persist()` inizializza i flag in base ai passi necessari.
- Nello stesso file, `process():274–315` assegna i flag anche in base al risultato
  di `giveUpIfPermanent():321–328`. Quest'ultimo restituisce **true** su ogni 4xx.
  Il passo saltato viene quindi persistito come eseguito. `Processed():317–318`
  e `finish():108–118` espongono `pending=false` anche senza premio.
- Nello stesso file, `pendingForPlayer():227–231`, `allPending():238–241` e
  `pendingForRun():244–248` selezionano solo righe con almeno un flag false.
  Le righe completamente marcate non sono più candidate al recupero.
- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/service/RunResetService.java:87–106,109–120`:
  `resume()` chiama archive → teams.reset → players.newRun; `runRemoteStep()`
  assorbe il 4xx e ritorna normalmente. Gli altri passi proseguono e vengono
  impostati `reset_pending=false`, `reset_done=true`.
- `backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/service/RecoveryService.java:47–69`:
  recovery lazy di outbox pendenti e run con reset pendente all'inizio delle
  richieste run/battle. `EncounterSweepScheduler.java:45–83` esegue il medesimo
  recupero in background (60 s normali, 2 s nell'overlay).

I contratti di idempotenza sono verificabili in
`backend/monsters/src/main/java/it/unipi/ase/tamer/monsters/api/CollectionsInternalResource.java:78–122`,
`backend/monsters/src/main/java/it/unipi/ase/tamer/monsters/service/CollectionService.java:130–206`,
`backend/history/src/main/java/it/unipi/ase/tamer/history/api/HistoryInternalResource.java:29–41`,
`backend/teams/src/main/java/it/unipi/ase/tamer/teams/service/TeamsService.java:157–165` e
`backend/players/src/main/java/it/unipi/ase/tamer/players/service/PlayersService.java:172–184`.
Quest'ultimo prepara identificativo e starter pool: la prossima run viene aperta in
encounters solo quando si scelgono i nuovi starter.

## Osservazioni effettive A, B e C

In tutti i casi A/B/C l'ultima azione riceve **HTTP 200**, `status=finished`,
`outcome=victory`, `xp_gained=75`; la run è `active`, stage 2, `wins_in_stage=0`,
boss 1 sconfitto e `active_battle_id=null`. I tre flag dell'unica riga outbox sono
true e la query delle operazioni pendenti restituisce zero righe.

### Scenario A — Ricompensa non assegnata

Tre starter, nessuna quarta istanza e nessuna riga premio per `encounter_id`.
Il client riceve `reward={owned_id:null, monster_id:31, level:5, pending:false}`.
Gli starter hanno realmente 75 XP ciascuno; history contiene la vittoria e il premio
previsto, ma senza `owned_id`. Una sola chiamata reward riceve il 403; resta una sola
chiamata dopo sweep e due richieste di recupero lazy. Lo stesso avviene con 401,
404 e 429.

### Scenario B — XP non assegnati

La quarta istanza è presente e history contiene la vittoria con `xp_gained=75`.
I tre starter restano invece al livello 30 con **0 XP** e `xp_grants` non contiene
il relativo incontro. `xp_done=true`. La singola chiamata XP 400 non viene ripetuta
dopo la rimozione del fault: nessun recupero e nessun incremento, nemmeno duplicato.

### Scenario C — Cronologia mancante

Quarta istanza e 75 XP per ciascuno starter sono presenti, mentre history ha
zero righe per l'incontro e il GET pubblico del dettaglio risponde **404**.
`history_done=true`; l'unica chiamata store 403 non viene ripetuta.

La perdita è definitiva **per i meccanismi automatici correnti**. L'outbox fisica
non viene cancellata: conserva richieste e payload, quindi una riparazione manuale
dei flag o un replay amministrativo potrebbe ancora applicare gli effetti.
Nessuna riparazione di questo tipo è stata effettuata durante le prove.

## Scenario D — Reset della partita

Il client invoca `POST /api/runs/current/abandon` e riceve **HTTP 200**. La run
diventa `abandoned`, senza battaglia attiva, con `reset_pending=false` e
`reset_done=true`. History contiene una vera registrazione `abandoned`. Reward e XP
non sono dovuti: in questi casi i rispettivi flag true sono corretti.

| Fault 403 non inoltrato | Effetto mancante | Altri passi realmente eseguiti |
|---|---|---|
| `monsters.archive` | I tre starter del run terminato restano `active` | Squadra rimossa, profilo ruotato e starter non scelti |
| `teams.reset` | Una squadra del vecchio run rimane nel DB | Starter archiviati, profilo ruotato |
| `players.newRun` | `current_run_id` resta quello terminato, `starters_chosen=true`, pool invariato | Starter archiviati e squadre eliminate |

Ciascun passo rifiutato ha una sola chiamata prima e dopo recovery. La run non è più
selezionata dai recuperi del reset perché `reset_pending=false`. Il caso teams
dimostra dati residui del vecchio run nel database, anche se il profilo già ruotato
può renderli invisibili nella lista pubblica delle squadre correnti.

Estratti reali della seconda esecuzione (timestamp dei container):

```text
17:51:10,396 ERROR Battle completion 363ca9ee-4fd4-49d7-97f6-2bdaea955f2a: reward rejected permanently (Controlled E2E fault); step skipped
17:51:19,628 ERROR Battle completion 1ebe3a9b-f3f3-482f-8331-42ba0fc4d47d: xp rejected permanently (Controlled E2E fault); step skipped
17:51:28,787 ERROR Battle completion 487305ae-8a6e-42b5-9d60-9a4f43675651: history rejected permanently (Controlled E2E fault); step skipped
17:51:55,356 WARN  Run reset 691282f7-70ef-48fe-bfb7-5c9fcc66ca5f: players.newRun rejected permanently (Controlled E2E fault); step skipped
```

Per il primo identificativo lo snapshot finale contiene `reward_owned_id=null`,
tre soli starter, `reward_done=xp_done=history_done=true` e zero righe pendenti.
Per il secondo: zero righe `xp_grants` e `[0,0,0]` XP; per il terzo: zero righe
history. Gli snapshot e le richieste del proxy sono conservati nelle evidenze.

## Controlli del recupero e delle duplicazioni

Sono stati effettivamente eseguiti:

1. Nessun fault: premio presente, 75 XP per ognuno dei tre starter, una history,
   outbox completata, avanzamento al secondo stage.
2. 503 reward senza inoltro: il flag resta pendente durante il fault; dopo la
   rimozione, premio e history vengono realmente applicati.
3. 503 XP senza inoltro: dopo la rimozione si osservano una riga `xp_grants` e
   75 XP esatti per ciascuno starter.
4. 503 history senza inoltro: la registrazione viene salvata dopo la rimozione.
5. 503 archive senza inoltro: il reset resta pendente; dopo la rimozione vengono
   archiviati i mostri, eliminate le squadre e ruotato il profilo.
6. XP realmente applicati e prima risposta sostituita da 503: il proxy osserva
   `503 / forwarded=true / upstream_status=200`, seguito da un secondo 200 reale.
   Una sola riga `xp_grants`, tre incrementi di 75 XP e nessuna duplicazione.

La suite osserva prima lo sweep senza richieste giocatore, poi esercita due volte il
recupero lazy. I controlli positivi attendono in modo limitato la conclusione dello
sweep, anche in presenza del cooldown del circuit breaker. Gli snapshot tra database
sono letture sequenziali, non una transazione distribuita: quelli durante il recovery
possono cogliere stati intermedi; le asserzioni finali vengono eseguite dopo il suo
completamento.

## Quali 4xx sono legittimamente definitivi?

- 400 per payload immutabilmente invalido, 403 per autorizzazione negata e 409
  history per collisione con un altro giocatore possono essere **rifiuti definitivi
  della richiesta**. Evitare retry immediati ciechi può essere corretto. Non
  attestano però l'esecuzione dell'effetto e non giustificano flag di successo.
- 401 può richiedere rinnovo/correzione delle credenziali; 429 indica una condizione
  da trattare con attesa/backoff. La prova 429 mostra che il codice attuale perde il
  premio anche dopo che il rifiuto viene tolto.
- Il 404 di `players.newRun` significa profilo inesistente. Il 404 di una specie
  reward inesistente è un errore, non un premio già assegnato. Per archive e reset
  squadre la ripetizione riuscita è **200 con conteggio zero**, non 404. Nei passi
  verificati non esiste un contratto che attribuisca a 404 il significato di
  completamento idempotente.
- Un esempio legittimo di 404 definitivo, fuori dai passi di completamento, è la
  squadra inesistente/non posseduta: `BattleService.team():216–236` restituisce un
  rifiuto al client. Non marca una mutazione ineseguita come applicata.
- I flag reward/XP true sono legittimi anche quando quel passo **non è richiesto**,
  come negli abbandoni D: `persist()` li inizializza in base al payload null.

La gestione osservata è intenzionale nei commenti di BattleCompletionService e
RunResetService: evitare di bloccare il reset. È comunque un bug rispetto
all'invariante richiesta, perché confonde rifiuto definitivo e successo persistente
e consente il reset parziale senza un distinto stato di errore.

## Proposta minima, non applicata

In `BattleCompletionService.giveUpIfPermanent()` un errore non deve mai produrre
`done=true` se l'effetto non è stato applicato. Conservare il passo pendente e il
payload; `reward.pending` deve restare true finché manca il premio. Nel reset,
`runRemoteStep()` deve interrompere l'orchestrazione sull'errore senza assorbirlo:
`reset_pending` resta true e non si raggiunge la scrittura di `reset_done=true`.
Le operazioni già idempotenti consentono il recupero dei passi precedenti.

Questo è il cambiamento minimo per preservare la recuperabilità. Non impone di
ritentare indefinitamente ogni 400: una soluzione successiva può distinguere errori
ritentabili da errori terminali durabili, con codice e causa espliciti, ma uno stato
terminale di fallimento deve restare distinto da un effetto applicato. Nessuna
eccezione 404 va introdotta senza uno specifico contratto di postcondizione.

## Riproduzione, file e conservazione delle prove

Dalla radice del progetto:

```bash
python3 docs/tests/4xx/run.py
# Atteso sulla versione corrente: exit 1, nove scenari falliti, sei controlli riusciti.
```

Per la procedura, le opzioni e la pulizia vedere [README.md](README.md).
Le esecuzioni sperimentali hanno usato prima:

```bash
python3 docs/tests/4xx/run.py --project tamer-4xx-verifica-20261211 --mode regression --keep
```

e poi, dopo l'aggiunta delle asserzioni finali sui controlli:

```bash
python3 docs/tests/4xx/run.py --project tamer-4xx-verifica-20261211 --mode regression --reuse
```

File nuovi: `compose.yml` (solo overlay di test), `proxy.py`, `run.py`, `README.md`,
questo `REPORT.md` e le evidenze compatte in `evidence/`. Nessun file esistente
del prodotto, della CI o della relazione finale è stato modificato.

Le prove integrali locali sono in
`.test-secrets/4xx/tamer-4xx-verifica-20261211/`: un JSON per scenario con snapshot
prima/durante/dopo sweep/dopo lazy, `http.json`, `results.json`, `summary.json`,
`services.txt`, configurazione risolta e startup. `first-run/` conserva la prima
esecuzione. Identificativi, stato SQL e log selezionati sono riportati anche in
[`evidence/observations.json`](evidence/observations.json) e
[`evidence/log-excerpts.txt`](evidence/log-excerpts.txt), senza credenziali.

Non sono stati eseguiti commit, push o merge, né inseriti test fallenti nella CI.
Al termine sono stati rimossi container, volumi e reti del solo progetto di test;
gli stack preesistenti sono ancora presenti. Le evidenze locali e le immagini in
cache sono conservate. L'hash SHA-256 dei file in backend, gateway, infra e sorgenti
della relazione finale è identico prima e dopo la suite:
`582c00ee6b10a97fe5c321eb5029f51faaf886f9a623136e06551218617eaee5`.
