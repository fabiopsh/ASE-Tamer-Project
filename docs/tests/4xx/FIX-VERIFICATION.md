# Correzione minima e verifica E2E

Verifica dell'11 dicembre 2026. **18/18 scenari E2E superati, exit 0**;
**103 test del modulo encounters superati**, zero fallimenti, errori o test saltati
da Surefire. Nessun commit. Relazione finale PDF, sorgenti LaTeX e figure invariati;
anche il precedente rapporto diagnostico [REPORT.md](REPORT.md) è conservato intatto.

## Modifiche di produzione

Solo due file applicativi, nel package
`backend/encounters/src/main/java/it/unipi/ase/tamer/encounters/service/`:

- `BattleCompletionService.java:274–327`: i catch di reward, XP e history registrano
  l'errore tramite `postpone()` e lasciano false le rispettive variabili e flag.
  Un 4xx non può più diventare conferma dell'effetto. La ricompensa mancante è
  restituita al client con `pending=true`.
- `RunResetService.java:108–118`: `runRemoteStep()` propaga anche i 4xx come errore
  di dipendenza. Il passo fallito interrompe la sequenza; non si raggiunge la scrittura
  di `reset_pending=false` e `reset_done=true` finché i passi non sono riusciti.

I retry immediati continuano a escludere i 4xx. Il recupero utilizza outbox, sweep e
richieste lazy già esistenti, con le chiavi idempotenti già previste dai servizi.
La consegna asincrona della cronologia rimane separata dai passi che modificano la
collezione: può restare pendente anche dopo un reset, conservando il payload.

## Scenario A — Ricompensa

Con 403: durante il fault il premio è assente, `reward_done=false`,
`reward_owned_id=null`, `history_done=false`; la risposta dell'ultima azione è
HTTP 200 con vittoria e `reward.pending=true`.

Tolto il fault, lo sweep assegna **una sola istanza**, aggiorna `reward_owned_id`
e salva la cronologia con lo stesso owned ID. Chiamate reward: **1 → 2**.
I casi aggiuntivi 401, 404 e 429 recuperano anch'essi una sola ricompensa.

## Scenario B — XP

Con 400: `xp_done=false`, nessun `xp_grants` e tre starter con XP zero. Dopo
la rimozione: una riga grant, **75 XP per ciascuno dei tre starter**, livello 30
invariato e `xp_done=true`. Chiamate: **2 → 3**, includendo lo sweep durante il fault.

## Scenario C — Cronologia

Con 403: `history_done=false` e nessun record permanente. Dopo la rimozione:
un record, `history_done=true`, catena del giocatore con **seq=1**.
Chiamate store: **2 → 3**. Premio e XP rimangono correttamente applicati una volta.

## Scenario D — Reset

Tutte e tre le varianti hanno `reset_pending=true`, `reset_done=false` mentre il
passo è rifiutato con 403. I passi successivi non sono eseguiti anticipatamente.

| Fault | Stato durante il rifiuto | Stato dopo il recupero | Chiamate del passo |
|---|---|---|---|
| archive | Starter attivi; squadra e profilo ancora sul vecchio run | Tre starter archiviati, nessuna squadra, profilo ruotato | 1 → 2 |
| teams.reset | Starter già archiviati; squadra presente, profilo non ruotato | Squadra eliminata e profilo ruotato | 2 → 3 |
| players.newRun | Starter archiviati e squadra rimossa; profilo non ruotato | Nuovo ID/pool e `starters_chosen=false` | 1 → 2 |

In tutti i casi, solo alla fine `reset_pending=false`, `reset_done=true`.
L'incontro abbandonato è presente una volta nella cronologia. D utilizza l'abbandono
di una battaglia attiva, come la riproduzione iniziale; il percorso di sconfitta è
coperto anche dai test API del modulo.

## Assenza di duplicazioni e controlli

Le 18 prove comprendono i nove casi 4xx precedentemente falliti e nove controlli:
nessun fault, 503 su reward/XP/history/archive e quattro risposte perse dopo una
vera applicazione downstream. Per ciascuno di questi ultimi, la prima risposta
è sostituita da 503 e viene osservato un vero retry:

| Effetto già applicato | Risposte upstream reali | Verifica persistente |
|---|---|---|
| Premio | 201, poi 200 | Stesso `owned_id` e una sola istanza |
| XP | 200, poi 200 | Una riga grant; 75 XP, mai 150, per starter |
| Cronologia | 201, poi 200 | Stesso `encounter_id`, un record e `seq=1` |
| Nuovo pool | 200, poi 200 | Stesso `current_run_id`, nessuna seconda rotazione |

Tutti gli effetti risultano recuperati tramite sweep **prima** delle richieste lazy.
Due ulteriori richieste via gateway non cambiano collezione, XP, record, catena history,
squadre o profilo. L'outbox non ha righe pendenti al termine di ciascun caso.

## Esecuzione e prove conservate

Comandi effettivamente eseguiti dalla radice:

```bash
JAVA_HOME=/Library/Java/JavaVirtualMachines/temurin-21.jdk/Contents/Home \
  mvn -B -f backend/pom.xml -pl encounters verify

python3 docs/tests/4xx/run.py --project tamer-4xx-fix-20261211 --mode regression
```

Entrambi hanno restituito **0**. Il gate Maven usa PostgreSQL Dev Services reale e
client downstream simulati; la prova E2E separata usa gateway HTTPS, sei microservizi
e sei database PostgreSQL reali. I task Failsafe rimangono disabilitati dalla
configurazione standard del progetto; non sono dichiarati come eseguiti.

Per rieseguire la suite con un nuovo progetto isolato:

```bash
python3 docs/tests/4xx/run.py
```

Evidenze compatte: [riepilogo](evidence/fix/summary.json),
[snapshot e osservazioni](evidence/fix/observations.json),
[log selezionati](evidence/fix/log-excerpts.txt).
Le prove integrali rimangono in `.test-secrets/4xx/tamer-4xx-fix-20261211/`;
il log Maven è `.test-secrets/4xx/encounters-fix-verify.txt`.
Il riepilogo include hash dei file eseguiti e dei documenti preservati. La base Git
è ancora `60ccbb166c54845879c2929b64734e5dcd25b9fe`, con correzione non committata.
L'hash dei sorgenti al momento della suite è
`b2ec87346d90c7db83a969b9d12365dc17309f292ef216bef88b1067ff074aa8`.

Oltre ai due servizi sono stati aggiornati:

- `EncounterSweepSchedulerTest.java`: cinque nuove prove e correzione del test
  che interpretava erroneamente un 404 di archive come operazione già applicata.
- `run.py`: verifica dei flag durante il fault, arresto del reset, recupero schedulato,
  stabilità dopo lazy recovery, unicità della cronologia e tre nuovi replay.
- `proxy.py`: cattura dei soli identificativi delle risposte upstream per confrontare
  i replay; nessuna credenziale registrata.
- `README.md`, questo documento e le nuove evidenze sotto `evidence/fix/`.

Container, reti e volumi del progetto dedicato sono stati rimossi; le immagini
restano nella cache. Gli stack preesistenti sono ancora presenti. Nessuna modifica
alla CI ordinaria, alla relazione finale o alle evidenze della riproduzione iniziale.

La correzione preserva i passi ancora pendenti; **non ripara retroattivamente** le
righe già marcate completate dalla versione precedente. Un rifiuto persistentemente
invalido resta pendente e richiede la risoluzione della causa prima del recupero.
