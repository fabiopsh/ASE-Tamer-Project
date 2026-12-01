# Monster Tamers — Implementation Plan

This folder is the single reference for implementing the backend, the frontend, the tests and the delivery material. It builds on:

- [`docs/architettura/architettura_backend.md`](../architettura/architettura_backend.md) — architecture and game rules (15/10/2026)
- [`docs/design/area_giocatori_mostri.md`](../design/area_giocatori_mostri.md) — players and monsters data
- [`docs/Monster_Tamer_Functional_Requirements.pdf`](../Monster_Tamer_Functional_Requirements.pdf) — official requirements
- `docs/consegna/Monster_Tamers_Backlog.xlsx` — user stories
- Access Security lab slides, 17/11/2026 — access-control follow-up tracked below (slides 23, 28–30 and 34)
- Security Assessment lab slides, 18/11/2026 — threat model and audit log follow-up tracked below

Where this plan and older documents disagree, **this plan wins** (see [Changes to the architecture](#changes-to-the-architecture)). The architecture document must be updated accordingly (task DOC-1).

## Files

| File | Content | Issues |
|---|---|---|
| [01-conventions.md](01-conventions.md) | Repository layout, code structure, API/error/pagination format, security and resilience conventions | — |
| [02-infrastructure.md](02-infrastructure.md) | Maven, Dockerfiles, secrets and certificates, Postgres, Nginx, compose, gateway authentication and access policy | INFRA-1…8 (P1), INFRA-9, INFRA-10 (P2) |
| [03-auth.md](03-auth.md) | Accounts, OAuth2 token endpoint, JWT, service tokens | AUTH-1…8 |
| [04-players.md](04-players.md) | Profile, starter pool, current run | PL-1 (+ US-04 in P2) |
| [05-monsters.md](05-monsters.md) | Catalogue, images, collection, levels and XP | MO-1, MO-2 (+ US-13 in P2) |
| [06-teams.md](06-teams.md) | Teams and validation | TE-1 |
| [07-encounters.md](07-encounters.md) | Stage data, runs, battle engine, battle API, run reset | EN-1, EN-2, EN-3 (P1); EN-4…7 (P2) |
| [08-history.md](08-history.md) | Encounter history, integrity | HI-1 (P1), HI-2 (P2) |
| [09-frontend.md](09-frontend.md) | React UI | FE-1, FE-2 (P1), FE-3 (P2) |
| [10-testing.md](10-testing.md) | Unit, component (Bruno), integration, e2e, Locust, access-security regression and mutation checks | TEST-1, TEST-2 (P1), TEST-3…5 (P2) |
| [11-ci-security.md](11-ci-security.md) | GitHub Actions, Semgrep, Trivy, access-security gate, dependency updates, hardening | CI-1 (P1), CI-2…4, SEC-1 (P2) |
| [12-docs-delivery.md](12-docs-delivery.md) | Backlog, OpenAPI, report, delivery checklists | DOC-1, DOC-2 |
| [13-threat-model.md](13-threat-model.md) | Threat model (DFD, assets, boundaries, STRIDE, ratings) and audit log | SEC-2, SEC-3, SEC-4 (P2) |

## Phases

| Phase | Deadline | Scope |
|---|---|---|
| **P1 — Prototype** | 10/11/2026 (optional, feedback only) | All red user stories + green US-07, US-21, US-22. Internal HTTPS. All 8 stages. Simple abilities. CI build + test. Bruno collections for all 6 services |
| **P2 — Final** | 15/12/2026 (mandatory) | Yellow US-05 (complete) and US-25. Access Security follow-up: gateway authentication, shared access policy, 300 s access tokens, refresh rotation and server logout, API attack tests in CI, automatic dependency updates. Security Assessment follow-up: threat model and audit log. Encryption at rest. Complex abilities. Robust reset saga and battle expiry sweep. Semgrep + Trivy. Locust. Report. Optional green stories (US-04, US-13) |

Every task in the area files is tagged **P1** or **P2**.

### Access Security follow-up (17/11/2026)

**Status (27/11/2026):** **All completed and verified** (`INFRA-10`, `INFRA-9`, `AUTH-7`, `FE-3`, `TEST-5`, `CI-3`, `CI-4`).

| Gap or requested behavior | Task | Acceptance condition |
|---|---|---|
| Validate tokens at the gateway as well as in each service | [INFRA-9](02-infrastructure.md#infra-9--gateway-authentication-and-authorization--p2) | The gateway rejects invalid tokens and wrong roles before forwarding; direct service calls remain protected |
| One executable role/operation policy | [INFRA-10](02-infrastructure.md#infra-10--single-access-policy--p2) | One committed policy table supplies both the gateway authorization adapter and the service checks |
| Short access tokens, refresh tokens and server logout | [AUTH-7](03-auth.md#auth-7--refresh-tokens-and-logout--p2), [FE-3](09-frontend.md#fe-3--final-polish--p2) | Access tokens last 300 s; refresh rotation, reuse detection and family revocation work through the API and UI |
| Attack tests on real endpoints, including proof that disabled verification is detected | [TEST-5](10-testing.md#test-5--access-security-regression-and-mutation-checks--p2), [CI-3](11-ci-security.md#ci-3--access-security-pipeline-gate--p2) | Positive, 401 and 403 cases run against the gateway and services; controlled verification mutations are detected |
| Automatic dependency updates, including auth | [CI-4](11-ci-security.md#ci-4--automated-dependency-updates--p2) | Scheduled dependency-update PRs are configured for the repository's package ecosystems and images |

Implement INFRA-10 first, then INFRA-9 and AUTH-7, followed by FE-3, TEST-5 and CI-3. CI-4 is independent after CI-1/CI-2. Update OpenAPI, Bruno JSON exports, acceptance-criteria references and the final report when implementing these tasks.

Keep the project's OAuth2 form-urlencoded endpoints and `400 invalid_grant` for wrong login credentials. The lab's endpoint names and example roles are adapted to this project; OpenID Connect, an external identity server and the AI-review bonus are outside this follow-up.

### Security Assessment follow-up (18/11/2026)

**Status (27/11/2026):** **All completed and verified** (`SEC-2`, `SEC-3`, `SEC-4` with verified `user == player_id` from `INFRA-9` `X-Auth-Subject`; `scripts/check-audit-log.sh` 18/18 passed; Threat #22 `/api/` rate limit mitigated).

| Gap or requested behavior | Task | Acceptance condition |
|---|---|---|
| Model of the system: Mermaid DFD with numbered arrows, trust boundaries as `subgraph`, assets and attack surfaces with IDs | [SEC-2](13-threat-model.md#sec-2--threat-model-document--p2) | `THREAT_MODEL.md` in the repository root; a reader who never saw the system can tell where data goes and where trust changes |
| STRIDE threats, each with a control and a real test, or GAP | [SEC-2](13-threat-model.md#sec-2--threat-model-document--p2) | ≥ 10 threats, all six letters, no empty cell and no "n/a" |
| Rated gaps with a written decision | [SEC-2](13-threat-model.md#sec-2--threat-model-document--p2) | Every Gap/Partial row has likelihood, impact, a one-line reason and Mitigate/Accept/Transfer/Avoid |
| Close the top gap (repudiation) with an audit log and its test | [SEC-3](13-threat-model.md#sec-3--audit-log-in-auth--p2), [SEC-4](13-threat-model.md#sec-4--request-audit-at-the-gateway--p2) | One JSON line per login and per gateway request (who, what, when, outcome), never a secret; tests green, red when the log call is removed; residual risk written |

Implement SEC-2 first (it selects the gap), then SEC-3. SEC-4 follows INFRA-9, because the gateway may log only a user taken from a verified token. Update `THREAT_MODEL.md` whenever INFRA-9, INFRA-10, AUTH-7, AUTH-8, TEST-5 or CI-3 change a control. The lab's Python `audit.py` and pytest `caplog` are adapted to Java (JBoss Logging + an in-memory JUL handler in tests) and to an Nginx `log_format`.

### P1 cut line

P1 is large for four days. If time runs out, finish in this order and move the rest to the days after 10/11 (the prototype is not graded):

1. **Must:** INFRA-1…7, AUTH-1…5, PL-1, MO-1, MO-2, TE-1, EN-1, EN-2 (no abilities), EN-3, HI-1, FE-1, FE-2, README quick start.
2. **Should:** simple abilities in the engine, Bruno collections for the remaining services, e2e collection, CI-1.
3. **Could:** OpenAPI polish, gateway OpenAPI merge.

## Decision log

Initial decisions were taken on 06/11/2026 while preparing this plan; P-22…24 were added after the Access Security review on 17/11/2026, P-25…28 after the Security Assessment lab on 18/11/2026. They complement decisions A1–A9 and R1–R20 of the architecture document.

| # | Topic | Decision |
|---|---|---|
| P-01 | Plan scope | P1 prototype + P2 final, in one coherent plan |
| P-02 | Language | **Everything in English**: code, comments, API messages, OpenAPI, this plan. Older Italian documents stay as they are |
| P-03 | Frontend | **Vite + React** (TypeScript, see FE-1), outside docker compose |
| P-04 | Secrets | **Generated at first start** by a one-shot `init-secrets` container: DB passwords, TLS certificates, JWT keys, service client secrets. Nothing secret is committed |
| P-05 | Login API | **OAuth2 token endpoint** `POST /api/auth/token` (form-urlencoded, `grant_type=password` in P1, `refresh_token` in P2). Services use `grant_type=client_credentials` on `POST /internal/auth/token` |
| P-06 | TLS | **HTTPS everywhere from P1**: client→gateway, gateway→service, service→service, service→Postgres. One local CA, one certificate per container |
| P-07 | Gateway port | `https://localhost:8443` |
| P-08 | Stages | **All 8 stages** defined in P1 |
| P-09 | Abilities | **Simple effects in P1**, complex effects in P2 (list in [07-encounters.md](07-encounters.md#abilities)) |
| P-10 | Flee / abandon | **Both in P1**: flee is a battle action; abandon reuses the defeat reset |
| P-11 | Foreign resources | A resource owned by another player returns **404**, never 403 |
| P-12 | Bruno | Component collections for **all 6 services** + integration + e2e |
| P-13 | Test access | `docker-compose.test.yml` override exposes the services on localhost only for tests |
| P-14 | Encryption at rest (P2) | Username encrypted (AES-GCM) with HMAC blind index; refresh tokens stored only as SHA-256 hash |
| P-15 | Security tools (P2) | **Semgrep** (SAST) + **Trivy** (dependencies and images) |
| P-16 | Images | Monster sprites are **public** (no token): `<img src>` cannot send a bearer token |
| P-17 | Frontend token storage | **localStorage** (mitigated by CSP and no raw HTML rendering, see FE-1) |
| P-18 | CI in P1 | GitHub Actions with build + tests from P1; security scans added in P2 |
| P-19 | Default display name | `Tamer-<first 6 hex of player_id>`; the username is never copied into `players` (keeps P-14 meaningful) |
| P-20 | Battle robustness in P1 | Lazy recovery: a battle missing from memory is closed as `interrupted`, an idle one as `expired`, when the player next touches the run. Scheduled sweep in P2 |
| P-21 | Bosses | Stage bosses are excluded from wild encounters, so each boss is obtainable only by beating it |
| P-22 | Access Security alignment (17/11/2026) | In P2, player and service access tokens last **300 s**. Player sessions use rotating opaque refresh tokens with a **7-day absolute family lifetime** and server-side logout (AUTH-7) |
| P-23 | Gateway authorization (P2) | Nginx uses a private HTTPS `auth_request` adapter in `auth`; protected requests are authorized before forwarding. Each backend service also verifies JWTs locally. If the adapter is unavailable, the gateway fails closed with 503 |
| P-24 | Access policy (P2) | One canonical `backend/security/access-policy.json` table is packaged into the services. The adapter and service checks read it; the existing no-shared-Maven-module convention remains in force (INFRA-10) |
| P-25 | Threat model (P2) | `THREAT_MODEL.md` in the repository root (next to the code, as the lab asks), linked from the README and `docs/security/`. It models the system as it is, and every P2 security task that changes a control updates it (SEC-2) |
| P-26 | Audit log (P2) | One JSON line per event (`ts` UTC, `event`, `user`, `outcome` = success/denied/failure) on the `audit` log category. Written only at the entry points: the gateway (every request) and auth (login, service token, register, refresh/logout). Business services behind the gateway do not write audit lines. Never a password, token, secret or request body (SEC-3, SEC-4) |
| P-27 | User in a denied login (P2) | The username's HMAC blind index (same key and normalizer as AUTH-8), `?` if the username is malformed; `player_id` on success. Keeps P-14 meaningful: no plain username in the logs, but failed attempts on one account can still be counted |
| P-28 | User at the gateway (P2) | Taken only from the verified `sub` returned by the INFRA-9 adapter; Nginx never decodes an unverified JWT for logging. Hence SEC-4 depends on INFRA-9 |

## Changes to the architecture

| Architecture document | This plan |
|---|---|
| `POST /api/auth/login` (JSON) | `POST /api/auth/token` (OAuth2, form-urlencoded) |
| `POST /internal/auth/service-token` | `POST /internal/auth/token` with `grant_type=client_credentials` |
| Nginx serves the static frontend on `/` | Frontend runs in its own compose stack (`docker-compose.frontend.yml`), separate from the headless backend; Nginx only proxies the API, with CORS |
| HTTPS terminated at Nginx | HTTPS on every hop, including Postgres |
| Monster earned at level 1 (old US-12 AC) | Earned at the wild monster's level (already in architecture §8) |
| Ownership violation → 403 (US-05 AC) | → 404 |
| `POST /internal/players` body not specified | `{player_id}`; default display name generated by `players` |
| No endpoint to list monsters by rarity/element internally | `GET /internal/monsters?rarity=&element=` |
| US-20 not mapped to an endpoint | Final response of the battle action + `GET /api/history/{id}` |
| Outcomes: victory, defeat, fled, expired, interrupted | + `abandoned` (battle closed by a run abandon) |
| Catalogue requires authentication (D11) | Still true for JSON endpoints; images are public (P-16) |

## Work order and critical path

```mermaid
flowchart LR
    I1[INFRA-1 Maven] --> I2[INFRA-2 Dockerfiles]
    I4[INFRA-4 Secrets] --> I5[INFRA-5 Nginx]
    I1 --> I3[INFRA-3 Postgres+Flyway]
    I1 --> I7[INFRA-7 Security commons]
    I2 & I3 & I5 --> I6[INFRA-6 Compose]
    I7 --> A[AUTH]
    I7 --> MO1[MO-1] --> MO2[MO-2]
    MO2 --> TE[TE-1]
    MO2 --> PL[PL-1]
    EN2[EN-2 Engine] --> EN3[EN-3 Battle API]
    MO2 --> EN1[EN-1 Stages+Runs] --> EN3
    TE --> EN3
    HI[HI-1] --> EN3
    EN3 --> FE2[FE-2]
    PL --> FE1[FE-1] --> FE2
```

**Critical path:** INFRA-1 → INFRA-7 → MO-2 → TE-1 → EN-3 → FE-2. **EN-2 has no dependencies: start it on day one.**

### Suggested split (4 people)

| Person | Day 1 | Day 2 | Day 3 | Day 4 |
|---|---|---|---|---|
| A | INFRA-1, INFRA-7 | AUTH-1…4 | PL-1 | AUTH-5, TEST-1 (auth, players) |
| B | INFRA-4, INFRA-5, INFRA-2, INFRA-3 | INFRA-6, CI-1 | HI-1 | INFRA-8, DOC-1 |
| C | EN-2 (engine) | EN-1 | EN-3 | EN-3, TEST-1 (encounters) |
| D | MO-1 | MO-2 | TE-1, FE-1 | FE-2, TEST-2 |

With 3 people, merge B and D: infrastructure first, then monsters/teams.

## Implementation status

| Date | Done | Notes |
|---|---|---|
| 06/11/2026 | INFRA-1…8, AUTH-1…6 | Implementation notes at the end of [02-infrastructure.md](02-infrastructure.md#implementation-notes-06112026) and [03-auth.md](03-auth.md#implementation-notes-06112026). Registration works end to end only after PL-1 (and MO-2). Shared Bruno setup of TEST-1 (`bruno.json`, environments, `scripts/test-env.sh`) also done |
| 09/11/2026 | EN-1…3, HI-1, FE-1, FE-2 | Engine, encounters service, history service and the React UI. Verified end to end through the gateway with `docker compose up` (register → starters → team → battles → boss → stage 2/3 → defeat → reset → history). Notes in [07-encounters.md](07-encounters.md#tuned-constants) (boss HP ×1.5; late bosses still hard for a commons-only team) |
| 09/11/2026 | TEST-1, TEST-2, TEST-3 (first run) | `00-setup` folders now use public endpoints only, so the integration run works through the gateway; internal requests use their own player. New requests for the missing matrix cases, `e2e/` core loop, JSON export (`npm run export`), Locust. Green: component 189, integration 117, e2e. Details in [`docs/tests/bruno/README.md`](../tests/bruno/README.md) and [`docs/locust/README.md`](../locust/README.md) |
| 09/11/2026 | CI-1, CI-2 (first triage), DOC-1 (docs part) | Workflow `.github/workflows/ci.yml` (+ copy in `docs/ci/`), Semgrep/Trivy fixes in [`docs/security/`](../security/README.md); AC for every story in scope, completed backlog xlsx, OpenAPI in `docs/openapi/`, architecture section 10. Not yet run on GitHub; SEC-1 script written but not executed |
| 18/11/2026 | SEC-2, SEC-3, SEC-4 (user field after INFRA-9) | [`THREAT_MODEL.md`](../../THREAT_MODEL.md) in the root: DFD, 10 assets, 7 attack surfaces, 4 trust boundaries, 25 STRIDE threats (6 Covered, 12 Partial, 5 Gap, 2 fixed), ratings and decisions. JSON audit log in auth (`AuditLog`, `UsernameBlindIndex`, 23 new tests, mutation-checked) and at the gateway (`log_format audit`); `scripts/check-audit-log.sh` added to the CI `compose-smoke` job. Next gap by rating: a per-IP rate limit on `/api/` (threat 22) |
| 27/11/2026 | Full P2 completion (`INFRA-3/4/9/10`, `AUTH-7/8`, `HI-2`, `EN-4/5/6`, `FE-3`, `US-04`, `US-13`, `TEST-3/5`, `SEC-1/4`, `CI-3/4`, Threat #22) | **Backend JUnit** 273/273 (`auth`: 93, `players`: 24, `monsters`: 15, `teams`: 17, `encounters`: 96, `history`: 28); **Frontend** `tsc -b` 0, `eslint .` 0, Vitest 16/16, `vite build` clean, `npm audit --omit=dev` 0; **Bruno** 399/399 (`component` 201, `integration` 128, `e2e` 36, `access:component` 17, `access:integration` 17; 10 Postman JSON files exported); **Audit log** 18/18 (`user == player_id` via `INFRA-9`); **Self-attack** 47/47 (`scripts/security-check.sh`); **Locust P2** 0% failures across 3,334 requests in `run_stats.csv` (p50 20 ms, p95 230 ms); **Browser E2E playtest** Stage 1 → Stage 8 Final Boss (`Omnivoid`, Lv 26, Turn 23), 30 battles verified with `HI-2` hash chain |
| 01/12/2026 | Post-review refinements (decoupled `RunResetService` from `history_done`, mid-saga recovery tests, `SpriteResource` binary OpenAPI schema + gameplay flow guide + non-default CORS docs, per-monster XP retry assertions, controlled E2E victory & defeat Bruno scenarios, proactive Locust refresh with honest 401 failure accounting) | **Backend JUnit** 276/276 (`auth`: 93, `players`: 25, `monsters`: 15, `teams`: 17, `encounters`: 98, `history`: 28); **OpenAPI** `gateway.yaml` 28 paths, 67 schemas, 0 `schema: {}`; **Frontend** `tsc -b` 0, `eslint .` 0, Vitest 16/16, `vite build` clean, `npm audit --omit=dev` 0; **Bruno** 416/416 (`component` 203, `integration` 126, `e2e` 53, `access:component` 17, `access:integration` 17; 10 Postman JSON files re-exported); **Audit log** 18/18; **Self-attack** 47/47; **Locust P2** 0% failures across 3,719 CSV / 3,723 total requests (62.61 req/s, p50 16 ms, p95 170 ms) |

## Definition of done (every task)

- Code builds with `mvn -f backend/pom.xml verify` (backend) or `npm run build` (frontend).
- Tests listed in the task exist and pass.
- Every new endpoint has OpenAPI annotations and at least one valid and one invalid Bruno request.
- Acceptance criteria of the covered user stories are written in Given/When/Then in [`docs/backlog/acceptance_criteria.md`](../backlog/acceptance_criteria.md) (created by DOC-1).
- No secret, key or certificate committed.
- Conventions in [01-conventions.md](01-conventions.md) respected.

## Implementation handoff (09/11/2026)

The P1 implementation of `04-players`, `05-monsters` and `06-teams` has been added (PL-1, MO-1/2, TE-1), including API code, Flyway migrations, unit tests, Bruno source collections and acceptance criteria. See [IMPLEMENTATION_HANDOFF_04_06.md](IMPLEMENTATION_HANDOFF_04_06.md) for contracts expected by `07-encounters`, validation performed, and the pending full Maven/Docker verification.
