"""Locust performance tests against the gateway only (TEST-3, requirements §5).

Every simulated user registers its own account, chooses starters and saves a team, then
repeats the core functionalities: catalogue, collection, encounters, battles (wild + boss,
attack/switch/flee), team editing/validation, and history + integrity verification.

    pip install -r docs/locust/requirements.txt
    docker compose -f docker-compose.yml -f docker-compose.test.yml up -d --build --wait
    scripts/test-env.sh
    CA_PATH=.test-secrets/ca.crt locust -f docs/locust/locustfile.py --host https://localhost:8443 \
        --headless -u 30 -r 5 -t 60s --csv docs/locust/results/run

Token expiry is handled proactively (refreshing 30 s before the 300 s access TTL elapses).
If an unexpected 401 still occurs, it is recorded honestly as a failure (never marked as
success), followed by a token refresh and one retry of the original request so both the
401 and the retried operation are accounted for in Locust metrics.
"""
import os
import random
import time
import uuid
from pathlib import Path

from locust import HttpUser, between, task
from locust.exception import StopUser

ROOT = Path(__file__).resolve().parents[2]
CA_PATH = os.environ.get("CA_PATH", str(ROOT / ".test-secrets" / "ca.crt"))
PASSWORD = "locust-pass-123"
MAX_ROUNDS = 100
REFRESH_MARGIN_SECONDS = 30


class Tamer(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.client.verify = CA_PATH
        self.username = "locust_" + uuid.uuid4().hex[:12]
        self.token = None
        self.refresh_token = None
        self.token_expires_at = 0.0
        self.owned = []
        self.team_id = None
        self.monster_ids = []
        with self.client.post("/api/auth/register", json={"username": self.username, "password": PASSWORD},
                              name="/api/auth/register", catch_response=True) as res:
            if res.status_code != 201:
                res.failure(f"register: {res.status_code} {res.text[:200]}")
                raise StopUser()
        self.login()
        if not self.token:
            raise StopUser()
        self.start_run()

    # ---- auth helpers ---------------------------------------------------------------------

    def _store_tokens(self, data):
        self.token = data["access_token"]
        self.refresh_token = data.get("refresh_token")
        ttl = int(data.get("expires_in", 300))
        self.token_expires_at = time.monotonic() + ttl

    def login(self):
        with self.client.post("/api/auth/token", name="/api/auth/token [password]", catch_response=True,
                              data={"grant_type": "password", "username": self.username, "password": PASSWORD}) as res:
            if res.status_code != 200:
                res.failure(f"token: {res.status_code}")
                return False
            self._store_tokens(res.json())
            return True

    def refresh(self):
        if not self.refresh_token:
            return self.login()
        with self.client.post("/api/auth/token", name="/api/auth/token [refresh]", catch_response=True,
                              data={"grant_type": "refresh_token", "refresh_token": self.refresh_token}) as res:
            if res.status_code != 200:
                res.failure(f"refresh: {res.status_code}")
                return self.login()
            self._store_tokens(res.json())
            return True

    def ensure_fresh_token(self):
        """Proactively refresh before the 300 s access TTL expires to avoid avoidable 401s."""
        if not self.token or time.monotonic() >= self.token_expires_at - REFRESH_MARGIN_SECONDS:
            return self.refresh()
        return True

    @property
    def auth(self):
        return {"Authorization": f"Bearer {self.token}"}

    def authed_request(self, method, path, name=None, ok=(200,), json=None, retry_auth=True):
        """Authenticated request helper: proactively refreshes before expiry; never hides a 401 as success."""
        self.ensure_fresh_token()
        req_name = name or path
        with self.client.request(method, path, headers=self.auth, json=json, name=req_name,
                                 catch_response=True) as res:
            status = res.status_code
            body = res.json() if status in ok and res.content else None
            if status == 401:
                res.failure(f"unexpected 401 on {req_name}")
            elif status not in ok:
                res.failure(f"{status} {res.text[:200]}")
                return status, None
            else:
                res.success()
                return status, body
        # Outside the context manager (so the 401 stays recorded as a failure): refresh and retry once.
        if retry_auth and self.refresh():
            return self.authed_request(method, path, name=name, ok=ok, json=json, retry_auth=False)
        return 401, None

    def get(self, path, name=None, ok=(200,)):
        _, body = self.authed_request("GET", path, name=name, ok=ok)
        return body

    # ---- setup helpers --------------------------------------------------------------------

    def start_run(self):
        """Choose three starters from the pool and save a team (also after a defeat resets the run)."""
        pool = self.get("/api/players/me/starters")
        if not pool:
            return False
        status, chosen = self.authed_request(
            "POST", "/api/players/me/starters",
            name="/api/players/me/starters [choose]",
            ok=(201, 409),
            json={"monster_ids": pool["pool"][:3]},
        )
        if status == 409:
            return self.load_team()
        if status != 201 or not chosen:
            return False
        self.owned = [s["owned_id"] for s in chosen["starters"]]

        status, team = self.authed_request(
            "POST", "/api/teams",
            name="/api/teams [create]",
            ok=(201,),
            json={"name": "Locust", "members": self.owned},
        )
        if status != 201 or not team:
            return False
        self.team_id = team["team_id"]
        return True

    def load_team(self):
        teams = self.get("/api/teams")
        if teams:
            self.team_id = teams[0]["team_id"]
            self.owned = [m["owned_id"] for m in teams[0]["members"]]
            return True
        return False

    # ---- tasks ----------------------------------------------------------------------------

    @task(5)
    def browse_catalogue(self):
        page = self.get(f"/api/monsters?page={random.randint(0, 3)}&size=20", name="/api/monsters")
        if page and page.get("items"):
            self.monster_ids = [m["monster_id"] for m in page["items"]]
        if self.monster_ids:
            monster_id = random.choice(self.monster_ids)
            self.get(f"/api/monsters/{monster_id}", name="/api/monsters/[id]")
            self.client.get(f"/images/monsters/{monster_id:03d}.png", name="/images/monsters/[file]")
        if random.random() < 0.3:
            self.get("/api/elements")
        if random.random() < 0.3:
            self.get("/api/abilities")

    @task(3)
    def view_collection(self):
        page = self.get("/api/collection")
        if page and page.get("items"):
            owned_id = random.choice(page["items"])["owned_id"]
            self.get(f"/api/collection/{owned_id}", name="/api/collection/[owned_id]")

    @task(2)
    def list_encounters(self):
        self.get("/api/encounters", ok=(200, 409))
        self.get("/api/runs/current", ok=(200, 404))

    @task(2)
    def full_battle(self):
        if not self.team_id and not self.start_run():
            return
        templates = self.get("/api/encounters", ok=(200, 409))
        if not templates:
            self.team_id = None
            return
        boss = next((t for t in templates if t["is_boss"]), None)
        template = boss if boss else random.choice(templates)
        status, battle = self.authed_request(
            "POST", "/api/battles",
            name="/api/battles [start]",
            ok=(201, 409),
            json={"template_id": template["template_id"], "team_id": self.team_id},
        )
        if status == 409:
            code = (battle or {}).get("error")
            if code == "NO_ACTIVE_RUN":
                self.team_id = None
                self.start_run()
                return
            if code != "BATTLE_IN_PROGRESS":
                return
            battle = self.get("/api/battles/current", ok=(200, 404))
            if not battle:
                return
        elif status != 201 or not battle:
            return

        switched = False
        for round_idx in range(MAX_ROUNDS):
            payload = {"type": "attack"}
            if not switched and round_idx == 1 and random.random() < 0.15:
                bench = next((m["position"] for m in battle.get("team", [])
                              if not m["active"] and not m["knocked_out"]), None)
                if bench is not None:
                    payload = {"type": "switch", "slot": bench}
                    switched = True
            elif round_idx == 2 and not template["is_boss"] and random.random() < 0.05:
                payload = {"type": "flee"}

            status, battle = self.authed_request(
                "POST", "/api/battles/current/actions",
                name="/api/battles/current/actions",
                ok=(200,),
                json=payload,
            )
            if status != 200 or not battle:
                return
            if battle["status"] == "finished":
                if battle["result"]["outcome"] == "defeat":
                    self.team_id = None
                return

    @task(2)
    def history(self):
        page = self.get("/api/history")
        if page and page.get("items"):
            encounter_id = random.choice(page["items"])["encounter_id"]
            self.get(f"/api/history/{encounter_id}", name="/api/history/[encounter_id]")
        if random.random() < 0.25:
            self.get("/api/history/verify")

    @task(1)
    def validate_and_update_team(self):
        if not self.owned:
            return
        status, validation = self.authed_request(
            "POST", "/api/teams/validate",
            name="/api/teams/validate",
            ok=(200,),
            json={"members": self.owned},
        )
        if status != 200 or not validation or not validation.get("valid"):
            return
        if self.team_id and random.random() < 0.2:
            self.authed_request(
                "PUT", f"/api/teams/{self.team_id}",
                name="/api/teams/[id] [update]",
                ok=(200, 404, 409),
                json={"name": "Locust Squad", "members": list(reversed(self.owned))},
            )
