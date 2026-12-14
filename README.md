# Monster Tamers

[![CI](https://github.com/fabiopsh/ASE-Tamer-Project/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/fabiopsh/ASE-Tamer-Project/actions/workflows/ci.yml)

Roguelike monster-taming game built on six Quarkus microservices, an Nginx HTTPS API gateway, isolated PostgreSQL 17 databases, and a separate React web client.
Advanced Software Engineering (Lab), University of Pisa, A.Y. 2026/27.

## Group — Fantastic 4

| Name | Surname | Email | Role |
|---|---|---|---|
| Giacomo | Cesaretti | `g.cesaretti1@studenti.unipi.it` | Full-stack |
| Federico | Lombardi | `f.lombardi26@studenti.unipi.it` | Full-stack |
| Fabio | Piscitelli | `f.piscitelli4@studenti.unipi.it` | Full-stack |
| Francesco | Polperio | `f.polperio@studenti.unipi.it` | Full-stack |

---

## 1. Prerequisites & Clean-Clone Setup

All dependencies are pinned in `backend/pom.xml`, `frontend/package-lock.json`, `docs/tests/bruno/package-lock.json`, `docs/locust/requirements.txt`, Dockerfiles, and `.github/workflows/ci.yml`.

| Tool | Version | Purpose |
|---|---|---|
| Docker Engine + Docker Compose | Engine ≥ 26, Compose ≥ 2.30 | Required to build and run the backend, databases, gateway, and frontend |
| Node.js + npm | Node 22.20.0 LTS (`≥ 22`) | Bruno CLI (`4.3.0`), frontend Vite dev/tests, OpenAPI merge script |
| Java + Maven | Java 21, Maven 3.9.16 | Local backend JUnit runs (optional: Docker builds inside `maven:3.9.16-eclipse-temurin-21`) |
| Python + pip | Python 3.12+ | Locust (`2.46.0`, optional: can also run via Docker) |

### Initial Data & Generated Secrets

No secrets or certificates are committed to Git. On first start, the one-shot `init-secrets` container (`network_mode: none`) populates a private Docker volume with:
- A local CA and per-service TLS certificates (`gateway`, 6 services, 6 PostgreSQL instances).
- RS256 JWT signing/verification keys, AES-256-GCM username encryption key, HMAC blind-index key, per-database passwords, and service OAuth2 client secrets.

Seed data (100 monster species, 28 abilities, 7 elements, sprites, and 32 encounter templates across 8 stages) is loaded automatically on startup via Flyway migrations and service seeders.

---

## 2. Get Started

### Start Backend (Docker Compose)

```bash
git clone https://github.com/fabiopsh/ASE-Tamer-Project.git
cd ASE-Tamer-Project

# Build and start the headless backend (gateway on https://localhost:8443, 6 services, 6 PostgreSQL DBs)
docker compose up -d --build --wait
```

`docker compose up` starts the entire backend independently without requiring the frontend. First build takes a few minutes; subsequent starts take ~30 seconds.

### Build and Run the Frontend (Standalone Docker Container)

The frontend runs **outside Docker Compose**, is **not** attached to the backend Docker network, and communicates exclusively with the HTTPS API Gateway on `https://localhost:8443` from the browser:

```bash
# Build the standalone frontend image (default VITE_GATEWAY_URL=https://localhost:8443)
docker build --build-arg VITE_GATEWAY_URL=https://localhost:8443 -t tamer-frontend ./frontend

# Run as a standalone non-root container on http://localhost:8080
docker run -d --name tamer-frontend -p 127.0.0.1:8080:8080 \
  --read-only --tmpfs /tmp --tmpfs /var/cache/nginx:uid=101,gid=101,mode=0755 \
  --cap-drop=ALL --security-opt=no-new-privileges:true \
  tamer-frontend
```

*(Optional shortcut: `docker compose -f docker-compose.frontend.yml up -d --build --wait` starts the same isolated container in a separate Compose project.)*

### Verify Health & Certificates

```bash
# Check backend services and the standalone frontend container
docker compose ps
docker ps --filter name=tamer-frontend

# Export the generated local CA and verify the gateway over HTTPS
scripts/export-ca.sh
curl --cacert tamer-ca.crt https://localhost:8443/health
# Expected: {"status":"UP"}
```

To play in a browser:
1. Open **https://localhost:8443/health** once and accept the local certificate (*Advanced → Proceed*), or import `tamer-ca.crt` into your OS/browser trust store.
2. Open **http://localhost:8080**, register an account, pick 3 starters, build a team, and play.

### Local Frontend Development & Non-Default CORS

```bash
cd frontend && npm ci && npm run dev   # http://localhost:5173 -> https://localhost:8443
```

For headless browsers without OS trust for `tamer-ca.crt`, proxy `/api` and `/images` over verified HTTPS through Vite:

```bash
scripts/export-ca.sh
cd frontend && NODE_EXTRA_CA_CERTS=../tamer-ca.crt VITE_GATEWAY_URL="" VITE_PROXY_TARGET=https://localhost:8443 npm run dev
```

**Non-default CORS configuration:** The Nginx gateway echoes `Access-Control-Allow-Origin` only when `Origin` matches the anchored PCRE regex `CORS_ALLOWED_ORIGINS` (never `*`). Default in [`gateway/Dockerfile`](gateway/Dockerfile):

```text
CORS_ALLOWED_ORIGINS=^http://localhost:(8080|5173|4173)$
```

For matching origins, `OPTIONS` preflights return `204` with `Access-Control-Allow-Methods: GET, POST, PUT, PATCH, DELETE, OPTIONS`, `Access-Control-Allow-Headers: Authorization, Content-Type, X-Request-Id`, `Access-Control-Expose-Headers: X-Request-Id`, `Access-Control-Max-Age: 600`, and `Vary: Origin`. Upstream CORS headers are always stripped.

To permit another origin (e.g. `http://localhost:8081` or `http://127.0.0.1:8080`), override `CORS_ALLOWED_ORIGINS` (in Compose YAML escape `$` as `$$`; in shell keep single `$`):

```yaml
# docker-compose.cors.yml
services:
  gateway:
    environment:
      CORS_ALLOWED_ORIGINS: "^http://(localhost|127\\.0\\.0\\.1):(8080|8081|5173|4173)$$"
```

```bash
docker compose -f docker-compose.yml -f docker-compose.cors.yml up -d --wait
docker build --build-arg VITE_GATEWAY_URL=https://localhost:8443 -t tamer-frontend ./frontend
docker run -d --name tamer-frontend -p 127.0.0.1:8081:8080 \
  --read-only --tmpfs /tmp --tmpfs /var/cache/nginx:uid=101,gid=101,mode=0755 \
  --cap-drop=ALL --security-opt=no-new-privileges:true \
  tamer-frontend
```

---

## 3. Architecture Overview

![Architecture diagram](docs/architecture.svg)

| Component | Technology | Responsibility |
|---|---|---|
| `gateway` | Nginx `1.31.7` unprivileged | HTTPS termination & upstream TLS, CORS, per-IP rate limits, `auth_request` authorization, JSON request audit log |
| `auth` | Quarkus 3.39.5 / Java 21 / Postgres 17 | Accounts (AES-256-GCM usernames, HMAC blind index, bcrypt-12), OAuth2 `password`/`refresh_token`/`client_credentials`, logout, `GET /internal/auth/authorize`, auth JSON audit log |
| `players` | Quarkus 3.39.5 / Java 21 / Postgres 17 | Profile (`GET`/`PATCH /api/players/me`), persistent 10-starter pool, pre-run state |
| `monsters` | Quarkus 3.39.5 / Java 21 / Postgres 17 | 100-species catalogue, 28 abilities, 7 elements, public PNG sprites, active/archived collection, XP/leveling, nicknames |
| `teams` | Quarkus 3.39.5 / Java 21 / Postgres 17 | Teams of 1–3 active owned monsters (max 5 per run), server-side validation, run reset |
| `encounters` | Quarkus 3.39.5 / Java 21 / Postgres 17 | 8-stage roguelike runs (32 templates, lazy run opening from `players`), server-side Battle Engine (28 abilities), transactional outbox, 60 s sweep scheduler, decoupled run reset |
| `history` | Quarkus 3.39.5 / Java 21 / Postgres 17 | Append-only battle log (`BEFORE UPDATE/DELETE/TRUNCATE` triggers), per-player SHA-256 hash chain, `GET /api/history/verify` |
| `frontend` | React 19 / TypeScript / Vite 8 / Nginx `1.31.7` | Standalone SPA outside the backend network; zero business logic |

| | |
|---|---|
| ![Camp](docs/screenshots/dashboard.png) | ![Encounters](docs/screenshots/encounters.png) |
| ![Battle](docs/screenshots/battle.png) | ![Team editor](docs/screenshots/team-editor.png) |

---

## 4. Testing & Verification

### 4.1 Bruno API Suites

Start the backend with `docker-compose.test.yml` (publishes services on `127.0.0.1:9001–9006` for isolated component tests and raises gateway rate limits for automated suites):

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait
scripts/test-env.sh                      # writes gitignored .test-secrets/ca.crt and docs/tests/bruno/.env (0600)

cd docs/tests/bruno
npm ci                                   # installs pinned Bruno CLI 4.3.0
npm run test:component                   # all 6 services directly (9001..9006), public + internal: 196 request definitions
npm run test:integration                 # public endpoints via gateway (8443): 126 request definitions
npm run test:e2e                         # gateway end-to-end: victory + XP + controlled defeat/reset: 30 request definitions
npm run test:access                      # access-security & refresh/logout matrix (component + gateway) -> 34/34
npm run test:component:won-run            # separate NEW isolated stack: 18 requests, won-run terminal fixture
```

- `npm test` executes all five ordinary runs sequentially (386 request definitions across the runs; loop repetitions add executions). The opt-in won-run scenario adds 18 requests and tests reset after a victory simulated by a coherent terminal fixture, not progression through the 24 battles. Add `-- --regressions` to its command to also run all five ordinary suites on its new stack. See the [Bruno README](docs/tests/bruno/README.md) for isolation and observed results.
- `npm run export` regenerates the 11 Bruno/Postman-compatible JSON files in [`docs/tests/json/`](docs/tests/json/).
- **Environments:** `component` targets `https://localhost:9001–9006`; `integration` targets `https://localhost:8443` for every service. Both verify TLS against `.test-secrets/ca.crt`.

### 4.2 Backend & Frontend Unit/Service Tests

```bash
# Policy verbatim sync check (expected: 52 unambiguous rules, 4 synced classes)
scripts/check-policy-sync.sh

# Backend JUnit / @QuarkusTest via Quarkus Dev Services Postgres (expected: 288/288 passed)
mvn -B -f backend/pom.xml verify

# Frontend static checks, Vitest, production build, dependency audit (expected: 16/16 passed, 0 errors/vulns)
cd frontend && npm ci && npm run typecheck && npm run lint && npm test && npm run build && npm audit --omit=dev
```

### 4.3 Performance Tests with Locust

Targets the **gateway only** (`https://localhost:8443`) with the test override active:

```bash
python3 -m venv .venv && .venv/bin/pip install -r docs/locust/requirements.txt
CA_PATH=.test-secrets/ca.crt .venv/bin/locust -f docs/locust/locustfile.py \
  --host https://localhost:8443 --headless -u 30 -r 5 -t 60s --csv docs/locust/results/run
```

**Expected outcome:** 0.00% failures and 0 exceptions across realistic player sessions (observed: 3,719 CSV / 3,723 total requests in 60 s, 62.6 req/s, median 16 ms, p95 170 ms). Full results: [`docs/locust/README.md`](docs/locust/README.md).

### 4.4 Security Scans, Audit Log, Self-Attack & CI

```bash
# Audit log correlation & zero-secret leakage (expected: 18/18 passed)
scripts/check-audit-log.sh https://localhost:8443 .test-secrets/ca.crt

# Self-attack checklist: SQLi, JWT attacks, IDOR, /internal blocking, races, CSP, TLS (expected: 47/47 passed)
scripts/security-check.sh https://localhost:8443 .test-secrets/ca.crt

# Trivy image scan across all 15 built images (expected: 0 CRITICAL, 0 HIGH, 0 exceptions)
scripts/scan-images.sh

# Semgrep SAST, Trivy fs, Trivy config (same commands as .github/workflows/ci.yml)
docker run --rm -v "$PWD:/src" -w /src semgrep/semgrep:1.182.0 semgrep scan --metrics=off \
  --config p/java --config p/typescript --config p/react --config p/dockerfile \
  --config p/secrets --config p/owasp-top-ten
docker run --rm -v "$PWD:/src" -w /src aquasec/trivy:0.76.0 config --severity CRITICAL,HIGH .
```

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml), mirrored at [`docs/ci/ci.yml`](docs/ci/ci.yml)) runs all 8 jobs automatically on every push/PR: policy/CI sync, backend Maven verify, frontend checks, live Compose Bruno + audit + self-attack, Semgrep SAST, Trivy `fs`, Trivy `image`, and Trivy `config`.

---

## 5. Stop, Reset, Backup & Troubleshooting

```bash
docker rm -f tamer-frontend                          # stop and remove standalone frontend container
docker compose down                                  # stop backend, preserve databases and secrets
docker compose down -v                               # full reset: delete all data, volumes, and CA/secrets
```

**PostgreSQL backup & restore:**

```bash
mkdir -p backups
for svc in auth players monsters teams encounters history; do
  docker compose exec -T "${svc}-db" pg_dump -U "${svc}_app" -d "$svc" > "backups/${svc}.sql"
done
# Restore example:
docker compose exec -T history-db psql -U history_app -d history < backups/history.sql
```

**Common issues:**
- **Port `8443` or `8080` already in use:** stop the conflicting process, or override `FRONTEND_PORT=8081` (and add the origin to `CORS_ALLOWED_ORIGINS`).
- **Frontend shows *Cannot reach the game server*:** verify `docker compose ps` is healthy and accept `https://localhost:8443/health` in the same browser.
- **Certificate errors after `docker compose down -v`:** the local CA is regenerated on fresh start; re-run `scripts/export-ca.sh` or `scripts/test-env.sh`.
- **`429 Too Many Requests` during automated tests:** production Compose enforces `10r/m` on `/api/auth/*` and `120r/m` on `/api/*`; include `-f docker-compose.test.yml` for Bruno and Locust.
- **`volume subpath` unsupported:** upgrade to Docker Engine ≥ 26 and Compose ≥ 2.30.
- **Windows `curl` error 60 (`CRYPT_E_NO_REVOCATION_CHECK`):** pass `--ssl-no-revoke`.
- **Windows `init-secrets` exit 255:** ensure LF line endings (`.gitattributes` enforces LF; run `git add --renormalize .`).

---

## 6. Deliverables & Documentation Index

| Deliverable | Path |
|---|---|
| Final project report (PDF) | [`docs/Monster_Tamers_Final_Report.pdf`](docs/Monster_Tamers_Final_Report.pdf) |
| Completed backlog & acceptance criteria | [`docs/backlog/Monster_Tamers_Backlog_completed.xlsx`](docs/backlog/Monster_Tamers_Backlog_completed.xlsx), [`docs/backlog/acceptance_criteria.md`](docs/backlog/acceptance_criteria.md) |
| OpenAPI specifications (gateway + 6 services) | [`docs/openapi/`](docs/openapi/) |
| Bruno API suites & JSON exports | [`docs/tests/bruno/`](docs/tests/bruno/), [`docs/tests/json/`](docs/tests/json/) |
| Locust performance suite & results | [`docs/locust/`](docs/locust/) |
| GitHub Actions CI workflow copy | [`docs/ci/ci.yml`](docs/ci/ci.yml) |
| Threat model (DFD, STRIDE, audit log) | [`THREAT_MODEL.md`](THREAT_MODEL.md) |
| Security analysis summary | [`docs/security/README.md`](docs/security/README.md) |
| Engineering reference, report `.tex` & course materials | [`engineering/`](engineering/) |
| Frontend development guide | [`frontend/README.md`](frontend/README.md) |
