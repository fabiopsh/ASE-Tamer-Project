# Performance Tests (Locust)

Locust performance test suite driving the **gateway only** (`https://localhost:8443`).

## Running

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait
scripts/test-env.sh                                # writes .test-secrets/ca.crt
python3 -m venv .venv && .venv/bin/pip install -r docs/locust/requirements.txt
CA_PATH=.test-secrets/ca.crt .venv/bin/locust -f docs/locust/locustfile.py --host https://localhost:8443 \
    --headless -u 30 -r 5 -t 60s --csv docs/locust/results/run
```

Include `docker-compose.test.yml`: it raises the gateway per-IP rate limits on both `/api/auth/*` and `/api/*` (`6000r/m`, burst `1000`), otherwise concurrent virtual users from localhost receive `429`. Run against a warm stack (discarding the first cold-JVM run if started immediately after `docker compose up`). Without `--headless`, the Locust web UI listens on <http://localhost:8089>.

## Workload Design

`on_start`: register a unique account, log in with `grant_type=password` (storing access token, refresh token, and expiry; proactively refreshing 30 s before the 300 s TTL elapses, while recording any unexpected `401` honestly as a failure before refreshing and retrying the original request once), choose three starters, and save a team.

Then, with 1–3 s think time between tasks:

| Task | Weight | Requests |
|---|---:|---|
| Browse catalogue | 5 | `GET /api/monsters`, `/api/monsters/{id}`, sprite, occasionally `/api/elements`, `/api/abilities` |
| View collection | 3 | `GET /api/collection`, `/api/collection/{owned_id}` |
| List encounters | 2 | `GET /api/encounters`, `/api/runs/current` |
| Full battle | 2 | `POST /api/battles` (prefers unlocked boss), then `attack`/`switch`/`flee` until finished (max 100 rounds) |
| History & integrity | 2 | `GET /api/history`, `/api/history/{encounter_id}`, and (25%) `GET /api/history/verify` |
| Validate & update team | 1 | `POST /api/teams/validate` and (20%) `PUT /api/teams/{id}` |

After a defeat, the run resets automatically and the virtual user picks fresh starters and creates a new team.

## Results (01/12/2026)

30 virtual users, spawn rate 5/s, 60 s against the HTTPS gateway (`https://localhost:8443`) with all security controls active (Nginx `auth_request`, canonical access policy, 300 s RS256 tokens + refresh rotation, AES-256-GCM username encryption + HMAC blind index, append-only SHA-256 history hash chain + `/api/history/verify`, all 28 Battle Engine abilities, decoupled run reset, `pg_hba.conf` `hostssl`, per-service DB networks, and `read_only: true` containers).

Raw data: [`results/run_stats.csv`](results/run_stats.csv),
[`results/run_failures.csv`](results/run_failures.csv),
[`results/run_exceptions.csv`](results/run_exceptions.csv),
[`results/run_stats_history.csv`](results/run_stats_history.csv).

| Request | Count | Fail | Avg ms | p50 ms | p95 ms | p99 ms | Max ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /api/auth/register` | 30 | 0 | 1921 | 2000 | 3100 | 3200 | 3164 |
| `POST /api/auth/token [password]` | 30 | 0 | 1990 | 2000 | 3100 | 3100 | 3135 |
| `GET /api/players/me/starters` | 38 | 0 | 133 | 94 | 420 | 540 | 535 |
| `POST /api/players/me/starters [choose]` | 38 | 0 | 244 | 200 | 650 | 1000 | 1040 |
| `POST /api/teams [create]` | 38 | 0 | 199 | 140 | 820 | 850 | 853 |
| `PUT /api/teams/[id] [update]` | 9 | 0 | 72 | 55 | 190 | 190 | 187 |
| `POST /api/teams/validate` | 48 | 0 | 50 | 29 | 180 | 250 | 251 |
| `POST /api/battles [start]` | 103 | 0 | 88 | 52 | 260 | 450 | 491 |
| `POST /api/battles/current/actions` | 1684 | 0 | 31 | 15 | 97 | 260 | 1736 |
| `GET /api/monsters` | 240 | 0 | 36 | 16 | 150 | 310 | 590 |
| `GET /api/monsters/[id]` | 240 | 0 | 28 | 14 | 100 | 240 | 310 |
| `GET /images/monsters/[file]` | 240 | 0 | 14 | 8 | 59 | 120 | 139 |
| `GET /api/elements` | 79 | 0 | 28 | 15 | 110 | 240 | 237 |
| `GET /api/abilities` | 82 | 0 | 30 | 14 | 110 | 180 | 175 |
| `GET /api/collection` | 163 | 0 | 44 | 20 | 130 | 650 | 703 |
| `GET /api/collection/[owned_id]` | 147 | 0 | 34 | 15 | 140 | 300 | 508 |
| `GET /api/encounters` | 213 | 0 | 35 | 18 | 120 | 150 | 166 |
| `GET /api/runs/current` | 110 | 0 | 32 | 16 | 110 | 170 | 255 |
| `GET /api/history` | 95 | 0 | 34 | 22 | 130 | 230 | 228 |
| `GET /api/history/[encounter_id]` | 72 | 0 | 20 | 16 | 37 | 91 | 91 |
| `GET /api/history/verify` | 20 | 0 | 24 | 18 | 82 | 82 | 82 |
| **Aggregated** | **3719** | **0 (0.00%)** | **69** | **16** | **170** | **1800** | **3164** |

### Observations

- **Reliability:** **0 failures (0.00%)** and **0 exceptions** across 3,719 aggregated requests in `run_stats.csv` (3,723 total including shutdown flush; throughput **62.61 req/s**, 28.35 battle rounds/s).
- **Low gameplay latency:** Battle actions—the primary hot path—resolve in **15 ms median** (`p95` 97 ms) thanks to the in-memory Battle Engine, 256-stripe locking, and batched queries in `monsters` and `teams`.
- **Negligible security overhead:** With Nginx `auth_request`, local RS256 verification, AES-256-GCM encryption, and SHA-256 hash-chain verification (`GET /api/history/verify`, p50 18 ms, p95 82 ms) active, overall median latency stayed at **16 ms** (`p95` 170 ms).
- **Auth startup burst:** Only `POST /api/auth/register` and `POST /api/auth/token` exhibit ~2 s latency under simultaneous startup bursts, reflecting intentional bcrypt cost-12 password hashing (executed once per session).
