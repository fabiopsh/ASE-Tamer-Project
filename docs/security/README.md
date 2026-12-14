# Security Analysis & Verification Summary

Automated security gates run on every push and pull request in [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) (copied to [`docs/ci/ci.yml`](../ci/ci.yml)), alongside weekly grouped dependency updates via [`.github/dependabot.yml`](../../.github/dependabot.yml).

- **Threat model (STRIDE, DFD, trust boundaries, rated risks):** [`THREAT_MODEL.md`](../../THREAT_MODEL.md)
- **Canonical access policy (52 rules, enforced at gateway and services):** [`backend/security/access-policy.json`](../../backend/security/access-policy.json)
- **Active Trivy exceptions:** **0** ([`.trivyignore`](../../.trivyignore) is empty)

---

## Attested CI Baseline (14/12/2026 — GitHub Actions Run `49318674495`, commit `0d46e64`)

All 8 CI jobs passed on branch `main` in run `49318674495` (commit `0d46e64`, 14/12/2026), confirming the earlier `02/12/2026` baseline (`46863746014`, commit `ca75fa1`, captured in `engineering/report-source/figures/ci-security-overview.png`) after adding downstream-4xx recovery unit tests (`EncounterSweepSchedulerTest`; complemented by the standalone E2E fault-injection suite in [`docs/tests/4xx/`](../tests/4xx/)), per-route `aud` enforcement in `AccessPolicyFilter`, the `history` `BEFORE TRUNCATE` trigger and paginated chain verification, and CI anti-flake hardening. Values below reflect what each scanner and suite reported on run `49318674495` rather than an absolute guarantee of zero vulnerabilities:

| Job | Tool / Command | Attested Result (run `49318674495`) |
|---|---|---|
| `SAST (Semgrep)` | `semgrep/semgrep:1.182.0` (`p/java`, `p/typescript`, `p/react`, `p/dockerfile`, `p/secrets`, `p/owasp-top-ten`) | **0 findings** reported (0 ERROR, 0 WARNING; 367 rules / 499 files; 3 documented inline false-positive suppressions) |
| `Dependencies (Trivy fs)` | `aquasec/trivy:0.76.0 fs --offline-scan --severity CRITICAL,HIGH --ignore-unfixed` | **0 fixable CRITICAL, 0 HIGH** detected |
| `Images (Trivy image)` | `aquasec/trivy:0.76.0 image --severity CRITICAL,HIGH --ignore-unfixed` across all 15 built images | **0 fixable CRITICAL, 0 HIGH** detected (0 exceptions) |
| `Misconfigurations (Trivy config)` | `aquasec/trivy:0.76.0 config --severity CRITICAL,HIGH .` | **0 CRITICAL, 0 HIGH** detected |
| `Workflow copy & policy sync` | `diff -u .github/workflows/ci.yml docs/ci/ci.yml` + `scripts/check-policy-sync.sh` | **52 rules verified** |
| `Backend build and tests` | `mvn -B -s backend/maven-settings.xml -f backend/pom.xml verify` | **286 / 286 JUnit** |
| `Frontend lint, tests and build` | `tsc -b`, `eslint .`, `vitest run`, `vite build` | **16 / 16 Vitest**, 0 TS/ESLint errors (local `npm audit --omit=dev`: 0 vulns) |
| `Compose smoke, API & security` | Bruno (`component`, `integration`, `e2e`, `access`), `check-audit-log.sh`, `security-check.sh` | **431 / 431 Bruno** (392 defs), **18 / 18 audit**, **47 / 47 self-attack** |

Executed Bruno totals include variable battle-turn loop repetitions (431 on CI run `49318674495`; 441 in the local full-regression verification in [Bruno README](../tests/bruno/README.md), plus standalone downstream-4xx recovery evidence in [`docs/tests/4xx/FIX-VERIFICATION.md`](../tests/4xx/FIX-VERIFICATION.md)). On branch `feature/cyclic-dependency` (`25f1b8c`), removing the `players <-> encounters` cycle increased backend JUnit tests to **288** (`encounters`: 105) and streamlined Bruno to **386** ordinary definitions (`196` component, replacing `encounters/internal/` with `players/internal/07..09`, plus `18` opt-in `won-run` requests); the table above retains the attested `main` CI run `49318674495` until the post-merge CI run completes.

---

## Reproducing Security Checks Locally

```bash
# 1. Policy & CI sync
scripts/check-policy-sync.sh
diff -u .github/workflows/ci.yml docs/ci/ci.yml

# 2. SAST (Semgrep)
docker run --rm -v "$PWD:/src" -w /src semgrep/semgrep:1.182.0 semgrep scan --metrics=off \
  --config p/java --config p/typescript --config p/react --config p/dockerfile \
  --config p/secrets --config p/owasp-top-ten

# 3. Dependency vulnerabilities (Trivy fs, offline after resolving Maven deps)
mvn -B -q -f backend/pom.xml dependency:resolve
docker run --rm -v "$HOME/.m2:/root/.m2:ro" -v "$PWD:/src" -w /src aquasec/trivy:0.76.0 \
  fs --offline-scan --scanners vuln --severity CRITICAL,HIGH --ignore-unfixed --ignorefile .trivyignore .

# 4. Container images (Trivy image, after docker compose build)
scripts/scan-images.sh

# 5. Infrastructure misconfigurations (Trivy config)
docker run --rm -v "$PWD:/src" -w /src aquasec/trivy:0.76.0 config --severity CRITICAL,HIGH .

# 6. Audit log & self-attack against the running stack
#    (use plain docker-compose.yml without test override to also trigger real 429 rate limits)
docker compose up -d --build --wait && scripts/export-ca.sh
scripts/check-audit-log.sh https://localhost:8443 tamer-ca.crt
scripts/security-check.sh https://localhost:8443 tamer-ca.crt
```

---

## Vulnerability & Static Analysis Triage History

### Semgrep SAST

| Finding | Location | Resolution |
|---|---|---|
| `request-host-used` (WARNING) | `gateway/snippets/proxy.conf` | **Fixed:** gateway sends explicit `Host: $upstream_host` instead of client `Host`. |
| `github-actions-mutable-action-tag` (WARNING ×16) | `.github/workflows/ci.yml` | **Fixed:** every GitHub Action pinned to an immutable commit SHA. |
| `dynamic-proxy-host` (WARNING) | `gateway/snippets/proxy.conf` | **Documented false positive (`# nosemgrep`):** `$upstream_host` is a static literal per `location`, never user input. |
| `dynamic-proxy-host` (WARNING) | `gateway/templates/default.conf.template` | **Documented false positive (`# nosemgrep`):** `$auth_host` is a static literal (`auth`) for the internal `auth_request` subrequest, never user input. |
| `cors-misconfiguration` (WARNING) | `frontend/mock/server.mjs` | **Documented false positive (`// nosemgrep`):** local dev mock only; echoes `Origin` strictly after allow-list check. |

### Trivy (Dependencies, Images, Config)

| Finding | Scope | Resolution |
|---|---|---|
| Jackson `2.22.2` CVEs (`CVE-2026-89407`, `-89425`, `-91776`, `-91777`, HIGH) | All 6 backend services | **Fixed:** imported `jackson-bom:2.22.4` before `quarkus-bom` in `backend/pom.xml`. |
| Go stdlib CVEs in `/usr/local/bin/gosu` (1 CRITICAL, 25 HIGH) | `postgres:17.11-alpine3.24` | **Fixed:** custom `infra/postgres/Dockerfile` removes `gosu` (containers start directly as uid/gid `70:70`) and applies `apk upgrade --no-cache`. |
| `DS-0002` missing `USER` (HIGH), `DS-0031` env name false positive (CRITICAL) | `gateway/Dockerfile` | **Fixed:** explicit `USER 101` and renamed rate-limit variables to `LOGIN_RATE_LIMIT` / `LOGIN_RATE_BURST`. |
| UBI9 runtime OS packages (`expat`, `libxml2`, `python3`, `util-linux`, 13 HIGH) | All 6 backend images | **Fixed:** `microdnf -y update --nodocs && microdnf clean all` in runtime stage. |
| UBI9 `krb5-libs 1.21.1-10.el9_8.1` (14 HIGH, unreachable KDC/kadmind) | All 6 backend images | **Resolved upstream:** temporarily ignored until `2026-11-30`; upstream UBI9 shipped the fix, verified clean in CI (`01/12/2026`), and `.trivyignore` cleared to **0 entries**. |
| `nginx 1.30.6-r1` (`CVE-2026-113425`, `-121810`, `-123007`, `-123633`, `-118899`, `-123634`, 4 CRITICAL / 2 HIGH) | `gateway/Dockerfile`, `frontend/Dockerfile` | **Fixed (`02/12/2026`):** upgraded base image to `nginxinc/nginx-unprivileged:1.31.7-alpine3.24` + `apk upgrade --no-cache`; verified **0 fixable CRITICAL, 0 HIGH** detected by Trivy in CI run `46861951783` (`50c45b4`) and confirmed in run `46863746014` (`ca75fa1`). |

---

## Runtime Security Verification

- **Self-attack (`scripts/security-check.sh`):** **47 / 47 passed, 0 failed** — SQL injection rejection (`400`/`404`, no leak), JWT forgery (`alg:none`, bad signature, modified `sub`, garbage, missing → `401`), cross-player IDOR (`404`), `/internal/*` and `/q/*` unrouted (`404`), forged battle payloads (`400`), concurrent action/starter races, oversized body (`413`), XSS escaping + `nosniff` + HTTP CSP headers, TLS 1.2+ enforcement, and per-IP rate limiting (`429` on production compose).
- **Audit logs (`scripts/check-audit-log.sh`):** **18 / 18 passed, 0 failed** — structured JSON lines at `gateway` (`user == player_id` from verified `X-Auth-Subject`) and `auth` (`register`, `login`, `refresh`, `logout`, blind-indexed denied login), with zero passwords, tokens, plain usernames, or `Authorization` headers leaked.
- **Access-security regression (`docs/tests/bruno/access/`):** **17 / 17 component** + **17 / 17 integration** passed, verifying 300 s JWT expiry, refresh rotation, reuse family revocation, independent session isolation, and idempotent logout.
