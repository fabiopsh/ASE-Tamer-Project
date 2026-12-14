# Monster Tamers — Engineering Reference & Decision Log

Consolidated engineering reference for the delivered Phase 2 system (`main`). Public API contracts live in [`docs/openapi/`](../docs/openapi/), the threat model in [`THREAT_MODEL.md`](../THREAT_MODEL.md), and the formal overview in [`docs/Monster_Tamers_Final_Report.pdf`](../docs/Monster_Tamers_Final_Report.pdf).

## 1. Service Boundaries & Ownership

| Service | Owned Data (PostgreSQL 17, isolated `<svc>-db-net`) | Core Responsibility |
|---|---|---|
| `auth` | `accounts` (AES-256-GCM username, HMAC blind index, bcrypt password), `refresh_tokens` (SHA-256 hash, family expiry), `login_failures` (per-account backoff) | Registration, OAuth2 `password` / `refresh_token` / `client_credentials`, logout, gateway `auth_request` authorization adapter (`GET /internal/auth/authorize`), JSON auth audit log |
| `players` | `players` (`player_id`, `display_name`, `avatar`, `current_run_id`, `starter_pool`, `starters_chosen`) | Player profile (`GET`/`PATCH /api/players/me`), persistent 10-species starter pool, pre-run state |
| `monsters` | `monsters` (100 species), `abilities` (28), `elements` (7), `owned_monsters` (collection, level, XP, nickname, `archived_at`, `ux_owned_encounter`), `xp_grants` | Catalogue, public PNG sprites (`/images/monsters/{filename}`), per-run active & archived collection, idempotent reward/XP grants |
| `teams` | `teams` (max 5 per player), `team_slots` (1–3 distinct active owned monsters, ordered positions 1–3) | Team CRUD and server-side ownership/active-status validation via batched calls to `monsters` |
| `encounters` | `encounter_templates` (32 across 8 stages), `runs`, `battle_completions` (transactional outbox), in-memory `BattleRegistry` | Roguelike run progression, deterministic server-side Battle Engine, outbox delivery, `EncounterSweepScheduler`, end-of-run reset orchestration |
| `history` | `encounter_records` (append-only `BEFORE UPDATE OR DELETE` + `BEFORE TRUNCATE` triggers), `chain_heads` | Permanent battle records, per-player SHA-256 hash chain, `GET /api/history/verify` |

### Run Transition Ownership & History Decoupling

- `encounters` owns the full active run lifecycle: lazy run opening on first access (pulling pre-run state from `GET /internal/players/{pid}`), progression, and end-of-run reset (`monsters.archive`, `teams.reset`, `players.newRun`).
- `players` owns pre-run state (`current_run_id`, `starter_pool`, `starters_chosen`) and makes domain calls only to `monsters`, making the inter-service domain call graph an acyclic DAG (`auth → players → monsters`, `teams → monsters`, `encounters → {players, teams, monsters, history}`). Separately, `players`, `teams`, and `encounters` call `auth`'s OAuth2 `client_credentials` token endpoint (`POST /internal/auth/token`, cached for 300 s) as a cross-cutting identity-provider flow.
- In `RunResetService.resume()`, run reset waits only for collection-affecting work (`reward_done && xp_done`) before archiving and rotating `current_run_id`. Any pending `history` write continues asynchronously via the `battle_completions` outbox and `EncounterSweepScheduler`, so a temporary `history` outage never blocks the player from starting the next run.

## 2. API & Error Conventions

- **Transport:** HTTPS (TLS 1.2+) on every hop, including service-to-PostgreSQL (`pg_hba.conf` enforces `hostssl`, rejecting non-TLS connections).
- **JSON style:** `snake_case` field names, ISO-8601 UTC timestamps, UUID v4 identifiers, strict deserialization (`fail-on-unknown-properties=true`).
- **Error envelope:** `{"error": "<CODE>", "message": "<human-readable>", "details": {...}}` with `X-Request-Id` echoed on every response.
- **Anti-enumeration (IDOR):** Accessing or mutating a resource owned by another player always returns `404 NOT_FOUND`, never `403`.
- **Pagination:** `page` (default `0`), `size` (default `20`, max `50`), envelope `{items, page, size, total_items, total_pages}`.
- **Authorization policy:** Single canonical [`backend/security/access-policy.json`](../backend/security/access-policy.json) (52 rules) packaged into all 6 services (verified verbatim by `scripts/check-policy-sync.sh`), enforced at both the Nginx gateway (`auth_request`) and each service's `AccessPolicyFilter`.

## 3. Battle Engine Constants & Formulas

- **Stat scaling (`StatCalculator` in `monsters`):** `effective(stat, level) = floor(base + growth * (level - 1))` for `level` in `1..50`.
- **Battle HP (`HpCalculator`):** player monsters have `teamMaxHp = 2 * hp + 10`; wild monsters have `round(teamMaxHp * 1.5)`; stage bosses use `BOSS_HP_MULTIPLIER = 1.25` (`round(teamMaxHp * 1.25)`).
- **Damage (`DamageCalculator`):** `max(1, round(atk^2 / (atk + def) * 0.6 * elem * var * boost * reduction))`, where `elem` is `1.5` (strong), `1.0` (neutral), or `0.67` (weak) across the 7-element cycle (`silence -> echo -> memory -> time -> chaos -> gravity -> dream -> silence`), and `var` is sampled in `[0.9, 1.1)` from `SplittableRandom` using the persisted battle seed.
- **Turn order & flee (`FleeCalculator`):** `switch` resolves first; `flee` succeeds with probability `min(0.95, spd_active / (spd_active + spd_wild) + 0.25)`; attacks order by effective speed.
- **XP & leveling (`XpCalculator`, `Leveling`):** victory grants `round(10 * wild_level * rarity_mult)` XP (`common: 1.0`, `rare: 1.5`, `legendary: 2.0`) to every team member; XP required for next level is `15 * level` (cap level 50).
- **Abilities (28 total):** all P1 modifiers (`damage_boost`, `damage_reduction`, `speed_boost`, `dodge`, `weaken`, `ignore_disadvantage`) plus all 7 P2 complex abilities (`heal`, `reflect`, `stun`, `revive`, `random_boost`, `copy_ability`, `invert_advantage`).
- **Idle expiry & sweep:** active battles live in memory inside `BattleRegistry` (256-stripe lock table) and expire after 30 minutes of inactivity. `EncounterSweepScheduler` runs every 60 seconds to expire idle battles, flush pending outbox completions, and resume pending run resets.

## 4. Architectural Decision Log (`P-01`–`P-28`)

| ID | Topic | Decision |
|---|---|---|
| P-01 | Scope | Single coherent architecture covering Phase 1 prototype and Phase 2 final delivery. |
| P-02 | Language | English across code, API contracts, OpenAPI, tests, CI, and deliverables. |
| P-03 | Frontend | Standalone React 19 + TypeScript + Vite 8 Docker container (`docker build`/`docker run`, optional `docker-compose.frontend.yml` wrapper) outside the backend network, zero business logic. |
| P-04 | Secrets | Generated at first start by one-shot `init-secrets` (`network_mode: none`); zero secrets committed. |
| P-05 | OAuth2 | `POST /api/auth/token` (`password`, `refresh_token`) and `POST /internal/auth/token` (`client_credentials`), form-urlencoded. |
| P-06 | TLS | HTTPS/TLS 1.2+ on every hop (client, gateway, inter-service, PostgreSQL) using a local CA. |
| P-07 | Gateway port | `https://localhost:8443` bound to `127.0.0.1`. |
| P-08 | Stages | All 8 stages (24 normal encounters + 8 bosses, 32 templates total). |
| P-09 | Abilities | Full Battle Engine implementing all 28 abilities server-side. |
| P-10 | Flee & abandon | `flee` action in normal battles; `POST /api/runs/current/abandon` triggers full run reset. |
| P-11 | Foreign resources | Cross-player resource lookups return `404 NOT_FOUND`, never `403`. |
| P-12 | API test coverage | Bruno component suites for all 6 services + integration + controlled victory/defeat E2E + access-security matrix. |
| P-13 | Test override | `docker-compose.test.yml` publishes services on `127.0.0.1:9001-9006` and raises rate limits for automated tests only. |
| P-14 | Data at rest | AES-256-GCM encrypted usernames with HMAC-SHA256 blind index; bcrypt-12 passwords; SHA-256 refresh token hashes. |
| P-15 | Security scanners | Semgrep (SAST) + Trivy (`fs`, `image`, `config`) + Dependabot in GitHub Actions. |
| P-16 | Sprites | Monster sprites (`/images/monsters/{file}`) are public so browser `<img>` tags load without bearer tokens. |
| P-17 | Frontend tokens | Stored in `localStorage` with private-mode memory fallback, strict HTTP CSP, and zero raw HTML injection. |
| P-18 | CI pipeline | GitHub Actions runs backend JUnit, frontend Vitest/lint/build, live Compose Bruno/audit/self-attack, Semgrep, and Trivy. |
| P-19 | Display name | Default `Tamer-<6 hex chars of player_id>`; usernames are never copied into `players`. |
| P-20 | Battle recovery | Lazy recovery on player requests plus 60 s `EncounterSweepScheduler`; restarts close in-memory battles as `interrupted`. |
| P-21 | Boss exclusivity | Stage boss species are excluded from wild pools and obtainable only by defeating the stage boss. |
| P-22 | Token lifetime | 300 s RS256 access tokens; rotating opaque refresh tokens (7-day absolute family lifetime), reuse family revocation, server logout. |
| P-23 | Gateway auth | Nginx `auth_request` (`GET /internal/auth/authorize`) fails closed with `503`; backend services also verify JWTs locally. |
| P-24 | Shared policy | Canonical `backend/security/access-policy.json` copied at build time; no shared Maven library module. |
| P-25 | Threat model | Maintained in [`THREAT_MODEL.md`](../THREAT_MODEL.md) with Mermaid DFD, 25 STRIDE threats, and rated mitigations. |
| P-26 | Audit logs | Entry-point structured JSON audit logs (`ts`, `event`, `user`, `outcome`, `request_id`) at `gateway` and `auth` only; zero secrets logged. |
| P-27 | Denied login user | Logged as username HMAC blind index (`?` if malformed); `player_id` logged on success. |
| P-28 | Gateway audit user | Populated exclusively from verified `X-Auth-Subject` returned by `auth`'s authorize adapter; stripped before proxying upstream. |
