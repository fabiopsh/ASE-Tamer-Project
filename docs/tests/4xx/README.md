# Verifica E2E degli errori 4xx

Suite opt-in: gateway HTTPS, sei microservizi reali in profilo `prod`, sei PostgreSQL reali,
TLS verificato anche verso proxy e database. Riusa `docker-compose.yml` e la sequenza
registrazione → starter → squadra → battaglia delle prove Bruno in `../bruno/e2e`.
Non modifica la logica di produzione e non viene richiamata dalla CI o da `npm test`.

## Esecuzione

Dalla radice del repository, con Docker Desktop attivo e Python 3.10+:

```bash
python3 docs/tests/4xx/run.py
```

Il runner crea un progetto `tamer-4xx-<id>` nuovo, immagini con tag dedicati, reti,
segreti e volumi nuovi. Usa solo `127.0.0.1:18443` (gateway) e `127.0.0.1:18080`
(controllo del proxy). Le porte sono modificabili con `--gateway-port` e `--control-port`.
Non avviare questa suite contro uno stack o un database esistente.

La modalità predefinita è un **test di regressione**: sulla versione difettosa restituisce
**1**, conservando tutti gli scenari senza fermarsi alla prima violazione attesa.
Dopo una correzione deve restituire 0 e dimostrare gli effetti effettivi nei database.
Un problema di setup, una fixture non valida o un controllo fallito restituisce **2**
(`TEST INCONCLUDENTE`); non equivale a una riproduzione riuscita.

Per riconoscere esplicitamente il comportamento della versione precedente alla correzione:

```bash
python3 docs/tests/4xx/run.py --mode characterize
```

Questa seconda modalità restituisce 0 soltanto se osserva le nove violazioni previste
e tutti i controlli riescono. Un suo successo descrive la riproduzione del bug;
**non dichiara superate le invarianti del prodotto**.

## Scenari e prove

| Caso | Fault selettivo | Verifica |
|---|---|---|
| A | reward 403; inoltre 401, 404, 429 | istanza premio, `reward_done`, `reward_owned_id`, retry |
| B | XP 400 | XP di ciascuno starter, `xp_grants`, `xp_done`, retry |
| C | history 403 | `encounter_records`, `history_done`, retry |
| D | archive / teams.reset / players.newRun 403 | archiviazione, squadre, profilo, flag reset, retry |
| Controlli | nessun fault; 503 su reward, XP, history, archive | effetti realmente applicati e recupero automatico |
| Idempotenza | applicazione reale degli XP, prima risposta sostituita da 503 | retry reale e incremento esattamente una volta |
| Altri replay | risposte perse dopo premio, history e nuovo pool realmente applicati | stesse identità, singolo premio/record/rotazione |

Ogni fault richiede metodo POST, servizio, percorso esatto e `encounter_id`, `run_id`
o `ended_run_id` esatto. Le risposte 4xx/503 ordinarie non vengono inoltrate al downstream.
Solo i controlli con risposta persa inoltrano prima la richiesta reale e poi sostituiscono la risposta.
Nessun token o password viene scritto nelle evidenze.

La vittoria usa fixture persistenti **esclusivamente nello stack nuovo**: pool valido
`[2,4,6,1,3,5,7,8,9,10]`, starter 2/4/6 al livello 30 con XP zero, due vittorie già
presenti nello stato della run. Il boss reale 14 è la specie 31 al livello 5. Catalogo,
template e codice del motore restano quelli originali. Le abilità coinvolte non hanno
effetti casuali di dodge/stun/revive. La varianza del danno non può cambiare l'esito:
il primo starter ha 266 HP, infligge almeno 21 danni per attacco, il boss ha 128 HP
e infligge al massimo 15 danni per attacco. La vittoria arriva entro sette round,
con 75 XP a ciascun membro; il seed viene comunque generato dal motore reale.

D usa l'abbandono di una battaglia attiva: percorre lo stesso `RunResetService.resume`
usato dalla sconfitta e produce una vera cronologia `abandoned`. Non pretende di
verificare in questo scenario anche il percorso di combattimento fino alla sconfitta.
`players.newRun` prepara il nuovo identificativo e pool; l'apertura della prossima run
in `encounters` avviene solo alla successiva scelta degli starter.

La periodicità del recovery è configurata a 2 secondi soltanto nell'overlay di test.
Dopo aver tolto il fault si osservano almeno cinque secondi senza richieste giocatore,
poi due `GET /api/runs` via gateway attivano anche il recovery lazy. Snapshot SQL
prima, durante il fault, dopo lo sweep e dopo il recovery lazy verificano ogni effetto.
La regressione verifica anche che i flag rimangano pendenti durante il fault,
che i passi successivi del reset attendano il recupero del passo fallito, e che gli effetti recuperati
restino stabili dopo ripetute richieste lazy. I controlli positivi e gli scenari 4xx
in modalità regressione attendono fino a ulteriori 15 secondi lo sweep; i replay
controllano inoltre l'identità delle risposte upstream e la catena history (`seq=1`).
La suite comprende ora 18 scenari. `characterize` resta disponibile per riconoscere
le nove violazioni della versione precedente; sulla versione corretta deve fallire.

## Evidenze e pulizia

Il percorso delle evidenze è stampato all'avvio:
`.test-secrets/4xx/<progetto>/`. Contiene configurazione risolta, build/startup,
container, CA pubblica, transazioni HTTP senza credenziali, snapshot di ciascuno
scenario, riepilogo e log dei servizi. Non rimuovere questa directory se vuoi
conservare le evidenze. I segreti privati rimangono nei volumi Docker di test.

Per impostazione predefinita il runner elimina soltanto container, reti e volumi
del proprio progetto. Le immagini costruite restano nella cache locale.
`--keep` conserva lo stack per ispezionarlo; `--reuse --project tamer-4xx-...`
permette un'altra esecuzione su quello stack, con nuovi utenti e ricompilazione.

Pulizia di uno stack conservato, usando **l'esatto progetto stampato dal runner**:

```bash
docker compose -p tamer-4xx-<id> \
  -f .test-secrets/4xx/tamer-4xx-<id>/compose.json down --volumes --remove-orphans
```

Il report sperimentale di questa verifica è in [REPORT.md](REPORT.md).
La verifica della correzione è documentata separatamente in
[FIX-VERIFICATION.md](FIX-VERIFICATION.md); le evidenze iniziali restano conservate.
