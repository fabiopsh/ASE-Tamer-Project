# Monster Tamers — API tests (Bruno)

Component, integration, end-to-end (controlled victory and defeat), and access-security API suites.
The exported JSON (Bruno/Postman v2.1 compatible — 11 files including the opt-in won-run fixture suite)
is in [`../json/`](../json/).

## Running the API tests

```bash
# from the repository root
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait
scripts/test-env.sh                 # writes .test-secrets/ca.crt and docs/tests/bruno/.env (both gitignored)

cd docs/tests/bruno
npm ci                              # Bruno CLI 4.3.0, pinned in package.json
npm run test:component              # every service on its own port (9001…9006), public + internal
npm run test:integration            # the public requests again, through the gateway (8443)
npm run test:e2e                    # core loop through the gateway
npm run test:access:component       # access-security & refresh/logout regression against services
npm run test:access:integration     # access-security & refresh/logout regression through the gateway
npm test                            # all five runs above, in this order
npm run export                      # re-export ../json/ (11 Postman v2.1 files)
```

The runs need a fresh-enough stack, not an empty one: every folder registers its own random users.

| Run | Environment | Folders | Current request definitions | Attested pre-refactor executions (12/12/2026) |
|---|---|---|---:|---:|
| component | `component` (`authUrl=https://localhost:9001`, …) | `services/**` | 196 | **205 / 205** (202 defs) |
| integration | `integration` (every `*Url=https://localhost:8443`) | `services/<svc>/00-setup` + `services/<svc>/public` | 126 | **129 / 129** |
| e2e | `integration` | `e2e/` | 30 | **73 / 73** |
| access:component | `component` | `access/` | 17 | **17 / 17** |
| access:integration | `integration` | `access/` | 17 | **17 / 17** |
| **Total (the five runs in `npm test`)** | — | all suites | **386** | **441 / 441** (392 defs) |

The ordinary suites currently contain 243 distinct request files (386 request definitions across
the five `npm test` runs after replacing `services/encounters/internal/` [9 files] with
`services/players/internal/07..09` [3 files] for acyclic lazy run opening), each with one `test(...)` block. The
separate won-run fixture suite adds 18 requests (261 distinct request files in total) and is
not included in `npm test`. Public requests run in
both component and integration, and access requests run in both environments. Executed requests
and test blocks include loop repetitions (team fill, flee and E2E battles), so their totals vary
between runs; the verified totals above are a pre-refactor observation, not a fixed expected count.
Each suite exited 0. No request or test failed.

This table records the latest ordinary-suite regression run via
`npm run test:component:won-run -- --regressions`, using fresh project
`tamer-bruno-won-7e7f21deb97d`. The runner maps the existing component/integration environments
to that stack's dynamic ports and CA. The standard npm commands above still use their usual
ports. No ordinary command, request file or assertion was changed.

`internal/` folders run only in the component run: the gateway answers 404 for `/internal/*`
(checked in `e2e/15-internal-not-exposed.bru`).

## Layout

```
bruno.json  package.json  export-json.js  .env.example
environments/component.bru  environments/integration.bru
services/<svc>/
  00-setup/            public endpoints only, so it also works through the gateway
  public/              /api/* requests (valid + invalid), use only variables from 00-setup
  internal/
    00-setup/          a separate fresh player + service token (tests client)
    *.bru              /internal/* requests (valid + invalid)
e2e/                   01..14 controlled victory + XP/reward, 15..17 negative checks, 18..30 controlled defeat + archive/reset/new-run pool
access/                01-setup-register … 17-refresh-after-logout-400 (access-security, refresh rotation & logout suite)
component-fixtures/won-run/  opt-in terminal fixture: 01-reset (14 requests), 02-idempotency (4 requests)
fixtures/won-run.sql    scoped terminal-run preparation; invoked only by run-won-fixture.py
```

Folder order is fixed by `folder.bru` (`seq`): `00-setup` → `public` → `internal`. `internal/`
uses its own player because internal requests change state (archive, reset, new run) that the
public requests must not see. Requests inside a folder run by `meta.seq`.

## Shared setup snippets

**Player token** (every `00-setup`):

```
POST {{authUrl}}/api/auth/register     {"username":"{{setupUsername}}","password":"pikachu123"}
  pre-request: bru.setVar("setupUsername", "t_" + Math.random().toString(16).slice(2, 12));
  tests:       bru.setVar("playerId", res.getBody().player_id);
POST {{authUrl}}/api/auth/token        grant_type=password&username={{setupUsername}}&password=pikachu123
  tests:       bru.setVar("playerToken", res.getBody().access_token);
```

**Run with starters** (monsters, teams, encounters, history):

```
GET  {{playersUrl}}/api/players/me/starters      → starter1..3 (first three of the pool), starterPool
POST {{playersUrl}}/api/players/me/starters      {"monster_ids":[starter1, starter2, starter3]}
  tests: runId, owned1..3
POST {{teamsUrl}}/api/teams                      {"name":"Main","members":[owned1, …]} → teamId
```

**Service token** (`internal/00-setup` only, needs `TESTS_CLIENT_SECRET` from `.env`):

```
POST {{authUrl}}/internal/auth/token   grant_type=client_credentials&client_id=tests&client_secret={{process.env.TESTS_CLIENT_SECRET}}
  tests: bru.setVar("serviceToken", res.getBody().access_token);
```

**Other player** (monsters, teams): a second player with its own starters (`otherOwned1..3`) and,
in teams, a team (`foreignTeamId`). Used to check that foreign resources return 404 (P-11).

**Loops** use `bru.setNextRequest("<request name>")` with a guard: the history setup flees until
the battle ends (< 50 rounds), e2e runs both a controlled **victory** scenario (3-starter team: verifies reward capture and persisted XP on all 3 starters) and a controlled **defeat** scenario (1-monster team `e2e/18..30`: verifies active collection emptied, prior run collection `archived`, teams reset, run `lost` with `reset_pending=false`, new `current_run_id` and fresh 10-starter pool), and teams fills up to five teams.

## Writing requests

- Name: `<METHOD> <path> - <valid|invalid: reason>`.
- URL with the per-service variable (`{{monstersUrl}}/api/monsters`), never a fixed host.
- Assert the status **and** the body shape; for errors also `error` (the error code).
- Battles: assert invariants (HP in range, allowed outcomes), never exact damage.
- No dependence on other service folders: each folder creates its own data.

## Coverage matrix (one valid + one invalid per endpoint)

| Service | Endpoint | Valid | Invalid |
|---|---|---|---|
| auth | `POST /api/auth/register` | 01 | 02 duplicate, 03 short password |
| auth | `POST /api/auth/token` | 04 password, 08 refresh, `access/10`, `13` | 05 wrong password, 06 unknown user (same error), 07 unsupported grant, `access/11` reuse, `12` revoked descendant, `17` after logout |
| auth | `POST /api/auth/logout` | 09, `access/14`, `15` idempotent | 10 missing param, `access/16` missing param |
| auth | `POST /internal/auth/token` | internal 01 | internal 02 wrong secret |
| auth | `GET /internal/auth/authorize` | internal 03 | internal 04 invalid token, internal 05 wrong role |
| players | `GET /api/players/me` | 01, `access/09` | 02 no token, `access/04` no token |
| players | `PATCH /api/players/me` | 10 | 11 invalid avatar |
| players | `GET /api/players/me/starters` | 03 | 04 no token |
| players | `POST /api/players/me/starters` | 08 | 05 duplicate, 06 two starters, 07 outside pool, 09 second choice |
| players | `POST /internal/players` | internal 01 (idempotent) | internal 02 player token |
| players | `GET /internal/players/{pid}` | internal 07 (pre-run state) | internal 08 unknown UUID (404), internal 09 player token (403) |
| players | `POST /internal/players/{pid}/new-run` | internal 03, 04 retried | internal 05 player token |
| monsters | `GET /api/monsters` | 01 | 02 bad filter, `access/05` alg:none |
| monsters | `GET /api/monsters/{id}` | 03 | 04 unknown id |
| monsters | `GET /api/abilities`, `/{id}` | 05, 07 | 06 no token, 08 unknown id |
| monsters | `GET /api/elements` | 09 | 10 no token |
| monsters | `GET /images/monsters/{file}` | 11 | 12 missing |
| monsters | `HEAD /images/monsters/{file}` | 11b headers only (200) | 12b missing (404, no body assertion) |
| monsters | `GET /api/collection` | 13 | 14 bad page |
| monsters | `GET /api/collection/{owned_id}` | 15 | 16 unknown, 17 foreign |
| monsters | `PATCH /api/collection/{owned_id}` | 18 | 19 invalid nickname |
| monsters | `GET /internal/monsters` | internal 01 | internal 02 player token |
| monsters | `GET /internal/monsters/{id}/stats` | internal 03 | internal 04 level 51 |
| monsters | `POST /internal/collections/{pid}/starters` | internal 05, 06 retried | internal 15 two ids |
| monsters | `POST /internal/collections/{pid}/monsters` | internal 07, 08 retried (one instance) | internal 16 bad source |
| monsters | `POST /internal/collections/{pid}/xp` | internal 09, 10 retried + 10b stored XP check on all monsters | internal 17 negative xp |
| monsters | `GET /internal/collections/{pid}/instances` | internal 11 | internal 12 player token |
| monsters | `POST /internal/collections/{pid}/archive` | internal 13, 14 retried | internal 18 player token |
| teams | `GET /api/teams` | 01 | 02 no token, `access/06` bad signature |
| teams | `POST /api/teams/validate` | 03 (200, `valid: true`) | 04 duplicate member (200, `valid: false`), 04b malformed member UUID (400 `VALIDATION_ERROR`) |
| teams | `POST /api/teams` | 05, 15 up to five | 06 four members, 13 foreign monster, 16 sixth team |
| teams | `GET /api/teams/{id}` | 07 | 08 unknown, 14 foreign |
| teams | `PUT /api/teams/{id}` | 09 | 10 foreign |
| teams | `DELETE /api/teams/{id}` | 11 | 12 unknown |
| teams | `GET /internal/teams/{id}` | internal 01 | internal 02 player token |
| teams | `POST /internal/teams/{pid}/reset` | internal 03 | internal 04 player token |
| encounters | `GET /api/runs/current` | 01 | 22 no active run |
| encounters | `GET /api/runs` | 02 | 03 bad size |
| encounters | `GET /api/runs/{run_id}` | 04 | 05 unknown |
| encounters | `GET /api/encounters` | 06 | 09 no token, `access/07` tampered payload |
| encounters | `GET /api/encounters/{id}` | 07 | 08 boss locked |
| encounters | `POST /api/battles` | 13 | 11 unavailable template, 12 unknown team, 14 start twice |
| encounters | `GET /api/battles/current` | 15 | 20 no battle |
| encounters | `POST /api/battles/current/actions` | 18 attack | 10 no battle, 16 unknown field, 17 switch to active |
| encounters | `POST /api/runs/current/abandon` | 19 | 21 no run |
| encounters | `POST /api/runs` (new run) | `component-fixtures/won-run/01-reset/05` (202, coherent terminal fixture), `02-idempotency/01` (replay before starter choice) | 23 run not won (409 `NEW_RUN_NOT_ALLOWED`) |
| history | `GET /api/history` | 01, 03 outcome filter | 02 no token, 04 bad outcome, 05 bad size, `access/08` garbage token |
| history | `GET /api/history/{id}` | 06 | 07 unknown, 08 no token, internal 11 foreign |
| history | `GET /api/history/verify` | 09 | 10 no token |
| history | `POST /internal/history` | internal 01, 02 duplicate (idempotent) | internal 03 bad outcome, 04 missing wild, 05 unknown field, 06 player token, 07 no token |

Not covered by Bruno: switching to a KO'd slot (needs a battle in a precise state; covered by
`BattleTest` in the engine unit tests).

### Opt-in component test: reset after a simulated won run

With Docker Compose available, Python 3.10+ and the pinned npm dependencies installed, run
from this directory:

```bash
npm run test:component:won-run
npm run test:component:won-run -- --regressions  # also all five ordinary suites, on the same NEW stack
```

`run-won-fixture.py` reuses `docker-compose.yml` and `docker-compose.test.yml`, resolves them
under a new random `tamer-bruno-won-*` project, gives built images dedicated tags and publishes
services only on dynamic loopback ports. It rejects existing project containers/volumes,
external/shared volumes or networks, and host mounts. It does not reuse any development stack
or change the ordinary `.env` or CA files. TLS is verified using the new stack's CA.

Registration, login, starter selection and team creation use real public APIs. The only SQL
write is `fixtures/won-run.sql`, scoped to the freshly created player/run UUIDs. It requires
an idle, unreset stage-1 run with no outbox entries and prepares the terminal state reachable
after the stage-8 boss: `status=won`, stage 8, three wins in that stage, bosses `[1..8]`, an end
time and no active battle. It preserves `reset_pending=false` and `reset_done=false`.
No monster levels, XP, rewards, catalogue, templates, history or production code are changed
by the fixture. The starter monsters and squad remain the real API-created resources.

Before the POST, SQL reads verify the private reset flag, empty outbox and coherent state
across services; Bruno checks the won run, active starters, saved squad and unrotated profile.
The first POST must return exactly `202 {"status":"choose_starters"}`. Subsequent requests
verify the preserved won run, archived original monsters, empty active collection and teams,
rotated profile and a distinct ten-monster pool awaiting starter selection. The prepared
profile run ID must still return 404 from encounters; no new encounter run is created yet.

The replay is deliberately **before** choosing the new starters: the latest encounter run
is still `won`, so `RunService.newRun` returns 202 again even with `reset_done=true`.
It does not assume this status after a new starter selection. The second Bruno phase checks
the exact same run ID/pool, and SQL snapshots before/after replay must be identical for runs,
profile (including version), collection, teams/slots and outbox. SQL also verifies the reset
really completed and archiving preserved monster identities, levels, XP and other data.

The optional regression flag reuses the five ordinary commands from `package.json`, replacing
only URLs, CA and the tests client secret with those belonging to the new stack. Assertions
and request files are unchanged. The runner executes byte-for-byte copies of the request
folders in a temporary collection without the ordinary `.env`: CLI 4.3.0 otherwise lets that
file override even a subprocess's tests secret. This fixture scenario remains outside ordinary
`npm test`.

Verified on 12/12/2026 with `npm run test:component:won-run -- --regressions`:

| Group | Passed requests/test blocks | Exit |
|---|---:|---:|
| Fixture: preconditions, 202 and persisted reset (`01-reset`) | 14 / 14 | 0 |
| Fixture: replay before starter selection (`02-idempotency`) | 4 / 4 | 0 |
| All five ordinary suites (table above) | 441 / 441 | 0 |
| **Total for this invocation** | **459 / 459** | **0** |

The runner's SQL checks also passed: reset completed, original monsters archived without other
changes, teams/slots cleared, profile rotated, no new encounter run, and identical snapshots
after replay. The ordinary suite total differs from the earlier 520-execution observation
because battle/flee loops ran a different number of times; the assertions are unchanged.

Evidence is saved in `.test-secrets/bruno-won/<project>/`: resolved Compose, startup/service
logs, credential-free bootstrap transcript, SQL snapshots, Bruno output and `summary.json`.
The temporary environment containing the player token is mode 0600 and deleted on exit.
By default only this invocation's containers/networks are removed. **All volumes are retained**;
the runner never removes volumes or uses `down -v`. `--keep` also keeps its new containers.

**Coverage limit:** this tests reset after a victory simulated by a coherent terminal fixture,
not the actual progression through 24 battles. No battle is played and no corresponding battle
history is fabricated. The ordinary E2E still covers a real single-battle victory and the
defeat/reset path; `BattleApiTest.stageEightBossWinsTheRunAndANewRunCanStart` separately checks
the final boss transition with mocked dependencies.
