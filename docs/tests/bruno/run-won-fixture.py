#!/usr/bin/env python3
"""Opt-in Bruno component test of won-run reset using a terminal fixture, not 24 battles."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[3]
BRUNO = ROOT / "docs/tests/bruno"
SERVICES = ("auth", "players", "monsters", "teams", "encounters", "history")


def command(args, **kwargs):
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, **kwargs)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(map(str, args[:8]))}\n{result.stderr[-3000:]}")
    return result.stdout.strip()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Suite:
    def __init__(self, keep=False, regressions=False):
        # No user-supplied project/reuse option: every invocation owns a new namespace.
        self.project = "tamer-bruno-won-" + uuid.uuid4().hex[:12]
        self.out = ROOT / ".test-secrets/bruno-won" / self.project
        self.out.mkdir(parents=True, mode=0o700)
        self.config = self.out / "compose.json"
        self.env = self.out / "fixture.bru"
        self.collection = self.out / "collection"
        self.dc = ["docker", "compose", "-p", self.project, "-f", str(self.config)]
        self.keep = keep
        self.regressions = regressions
        self.started = False
        self.http = []
        self.phases = []
        self.ctx = {}

    def write(self, name, data):
        (self.out / name).write_text(json.dumps(data, indent=2) + "\n")

    def prepare(self):
        require((BRUNO / "node_modules/.bin/bru").exists(), "Run npm ci in docs/tests/bruno first")
        # CLI 4.3.0 lets the collection's .env override subprocess environment variables.
        # Byte-for-byte copies isolate that local file without touching the ordinary collection.
        self.collection.mkdir()
        shutil.copy2(BRUNO / "bruno.json", self.collection / "bruno.json")
        for folder in ("services", "e2e", "access", "component-fixtures"):
            shutil.copytree(BRUNO / folder, self.collection / folder)
        require(not command(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={self.project}"]),
                "Refusing an existing project")
        require(not command(["docker", "volume", "ls", "-q", "--filter", f"name={self.project}_"]),
                "Refusing pre-existing volumes")
        config = json.loads(command(["docker", "compose", "-p", self.project,
                                    "-f", "docker-compose.yml", "-f", "docker-compose.test.yml",
                                    "config", "--format", "json"]))
        for kind in ("volumes", "networks"):
            for resource in config[kind].values():
                require(not resource.get("external") and resource.get("name", "").startswith(self.project + "_"),
                        f"Refusing shared/external {kind}")
        for name, service in config["services"].items():
            if "build" in service:
                service["image"] = f"{self.project}/{name}:test"
            service.setdefault("labels", {})["tamer.test.bruno-won"] = "isolated"
            service["restart"] = "no"
            for mount in service.get("volumes", []):
                require(mount["type"] == "volume" and mount["source"] in config["volumes"],
                        "Refusing a host/shared mount")
            for port in service.get("ports", []):
                port.update(host_ip="127.0.0.1", published="0")
        self.write("compose.json", config)

    def start(self):
        print(f"Starting NEW isolated project {self.project}; evidence: {self.out}", flush=True)
        self.started = True
        with (self.out / "startup.txt").open("w") as log:
            result = subprocess.run(self.dc + ["up", "-d", "--build", "--wait", "--wait-timeout", "240"],
                                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        require(result.returncode == 0, f"Stack startup failed; see {self.out / 'startup.txt'}")
        self.urls = {}
        for service in SERVICES:
            address = command(self.dc + ["port", service, "8443"])
            require(address.startswith("127.0.0.1:"), "Expected a loopback-only service port")
            self.urls[service] = "https://localhost:" + address.rsplit(":", 1)[1]
        ca = command(self.dc + ["exec", "-T", "encounters", "cat", "/run/secrets/ca.crt"])
        (self.out / "ca.crt").write_text(ca + "\n")
        self.tls = ssl.create_default_context(cafile=str(self.out / "ca.crt"))

    def request(self, service, method, path, body=None, token=None, expected=200, form=False):
        headers = {}
        raw = None
        if body is not None:
            raw = (urllib.parse.urlencode(body) if form else json.dumps(body)).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(self.urls[service] + path, raw, headers, method=method)
        try:
            response = urllib.request.urlopen(req, context=self.tls, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status, data = response.status, json.loads(response.read() or b"null")
        self.http.append({"service": service, "method": method, "path": path, "status": status,
                          "response": "[credentials omitted]" if service == "auth" else data})
        require(status == expected, f"{method} {path}: expected {expected}, got {status}")
        return data

    def sql(self, service, sql, variables=None):
        require(service in SERVICES and service != "auth", "Unexpected database service")
        script = ('export PGPASSWORD="$(cat /run/secrets/db-password)" '
                  'PGSSLMODE=verify-full PGSSLROOTCERT=/run/secrets/ca.crt; '
                  f'exec psql -X -qAt -v ON_ERROR_STOP=1 -h {service}-db -U {service}_app -d {service} "$@"')
        args = self.dc + ["exec", "-T", f"{service}-db", "sh", "-ec", script, "fixture-sql"]
        for key, value in (variables or {}).items():
            args += ["--set", f"{key}={uuid.UUID(value)}"]
        return command(args, input=sql)

    def rows(self, service, query):
        return json.loads(self.sql(service, f"SELECT COALESCE(jsonb_agg(to_jsonb(t)), '[]'::jsonb) FROM ({query}) t;"))

    def bootstrap(self):
        username = "won_" + uuid.uuid4().hex[:12]
        registered = self.request("auth", "POST", "/api/auth/register",
                                  {"username": username, "password": "pikachu123"}, expected=201)
        pid = str(uuid.UUID(registered["player_id"]))
        token = self.request("auth", "POST", "/api/auth/token", {"grant_type": "password",
                             "username": username, "password": "pikachu123"}, form=True)["access_token"]
        pool = self.request("players", "GET", "/api/players/me/starters", token=token)
        chosen = self.request("players", "POST", "/api/players/me/starters",
                              {"monster_ids": pool["pool"][:3]}, token, expected=201)
        rid = str(uuid.UUID(chosen["run_id"]))
        opened = self.request("encounters", "GET", "/api/runs/current", token=token)
        require(opened["run_id"] == rid and opened["status"] == "active", "Expected lazy run opening in encounters")
        owned = [str(uuid.UUID(s["owned_id"])) for s in chosen["starters"]]
        team = self.request("teams", "POST", "/api/teams", {"name": "Won fixture", "members": owned},
                            token, expected=201)
        self.ctx = {"playerId": pid, "runId": rid, "playerToken": token,
                    "ownedIds": json.dumps(owned), "teamId": str(uuid.UUID(team["team_id"]))}

    def snapshot(self):
        pid = self.ctx["playerId"]
        return {
            "runs": self.rows("encounters", f"SELECT * FROM runs WHERE player_id='{pid}' ORDER BY run_id"),
            "outbox": self.rows("encounters", f"SELECT * FROM battle_completions WHERE player_id='{pid}' ORDER BY encounter_id"),
            "player": self.rows("players", f"SELECT * FROM players WHERE player_id='{pid}'"),
            "collection": self.rows("monsters", f"SELECT * FROM owned_monsters WHERE player_id='{pid}' ORDER BY owned_id"),
            "teams": self.rows("teams", f"SELECT * FROM teams WHERE player_id='{pid}' ORDER BY team_id"),
            "slots": self.rows("teams", f"SELECT s.* FROM team_slots s JOIN teams t USING(team_id) WHERE t.player_id='{pid}' ORDER BY s.position"),
        }

    def fixture(self):
        before = self.snapshot()
        require(len(before["runs"]) == 1 and before["runs"][0]["status"] == "active", "Expected one API-created active run")
        require(not before["outbox"], "Unexpected outbox work before fixture")
        changed = self.sql("encounters", (BRUNO / "fixtures/won-run.sql").read_text(),
                           {"player_id": self.ctx["playerId"], "run_id": self.ctx["runId"]})
        require(changed == self.ctx["runId"], "Fixture must update exactly the API-created, idle, unreset run")
        prepared = self.snapshot()
        run = prepared["runs"][0]
        require(run["status"] == "won" and run["stage"] == 8 and run["wins_in_stage"] == 3
                and run["bosses_defeated"] == list(range(1, 9)), "Invalid terminal progression")
        require(not run["reset_done"] and not run["reset_pending"] and not prepared["outbox"], "Reset/outbox must be untouched")
        require(run["ended_at"] >= run["started_at"] and all(v is None for k, v in run.items() if k.startswith("active_battle_")),
                "Ended run must have no active battle")
        for key in ("outbox", "player", "collection", "teams", "slots"):
            require(prepared[key] == before[key], f"Fixture unexpectedly changed {key}")
        require(len(prepared["player"]) == 1 and prepared["player"][0]["current_run_id"] == self.ctx["runId"]
                and prepared["player"][0]["starters_chosen"], "Profile must still reference the ended run")
        require(len(prepared["collection"]) == 3 and all(m["status"] == "active" and m["run_id"] == self.ctx["runId"]
                for m in prepared["collection"]), "Expected three active API-created starters")
        require(len(prepared["teams"]) == 1 and prepared["teams"][0]["run_id"] == self.ctx["runId"]
                and len(prepared["slots"]) == 3, "Expected the API-created team and three slots")
        self.write("bootstrap.json", before)
        self.write("prepared.json", prepared)
        self.prepared = prepared

    def write_env(self, values):
        with open(self.env, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as env:
            env.write("vars {\n" + "".join(f"  {key}: {value}\n" for key, value in values.items()) + "}\n")

    def execute_bruno(self, args, label, env=None):
        with (self.out / f"{label}.txt").open("w") as log:
            result = subprocess.run(args, cwd=self.collection, stdout=log, stderr=subprocess.STDOUT, env=env)
        print((self.out / f"{label}.txt").read_text(), flush=True)
        self.phases.append({"phase": label, "exit_code": result.returncode})
        require(result.returncode == 0, f"Bruno {label} failed")

    def bruno(self, phase):
        self.write_env({**{k + "Url": v for k, v in self.urls.items()}, **self.ctx})
        args = [str(BRUNO / "node_modules/.bin/bru"), "run", f"component-fixtures/won-run/{phase}", "-r",
                "--env-file", str(self.env), "--cacert", str(self.out / "ca.crt"), "--bail"]
        self.execute_bruno(args, phase)

    def run_regressions(self):
        # Reuse the exact ordinary scripts, replacing only URLs/CA and this stack's tests secret.
        scripts = json.loads((BRUNO / "package.json").read_text())["scripts"]
        gateway = "https://localhost:" + command(self.dc + ["port", "gateway", "8443"]).rsplit(":", 1)[1]
        secret = command(self.dc + ["exec", "-T", "auth", "sed", "-n",
                                   r"s/^tamer\.service-clients\.tests=//p", "/run/secrets/secrets.properties"])
        require(bool(secret) and "\n" not in secret, "Expected this isolated stack's tests client secret")
        env = dict(os.environ, TESTS_CLIENT_SECRET=secret)
        for suite in ("component", "integration", "e2e", "access:component", "access:integration"):
            args = shlex.split(scripts["test:" + suite])
            require(args[:2] == ["bru", "run"], "Expected a direct Bruno script")
            index = args.index("--env")
            integration = args[index + 1] == "integration"
            self.write_env({s + "Url": gateway if integration else self.urls[s] for s in SERVICES})
            args[index:index + 2] = ["--env-file", str(self.env)]
            args[args.index("--cacert") + 1] = str(self.out / "ca.crt")
            args[0] = str(BRUNO / "node_modules/.bin/bru")
            self.execute_bruno(args, "regression-" + suite.replace(":", "-"), env)

    def verify_reset(self, data):
        run = data["runs"][0]
        require(len(data["runs"]) == 1 and run["run_id"] == self.ctx["runId"] and run["status"] == "won"
                and run["reset_done"] and not run["reset_pending"], "Won run reset not persisted, or next run opened too early")
        require(not data["outbox"] and not data["teams"] and not data["slots"], "Expected empty outbox and reset teams/slots")
        require(len(data["collection"]) == 3 and all(m["status"] == "archived" and m["run_id"] == self.ctx["runId"]
                for m in data["collection"]), "All original monsters must be archived")
        require(data["collection"] == [dict(m, status="archived") for m in self.prepared["collection"]],
                "Archiving must preserve original monster identities, levels, XP and other data")
        for field in ("stage", "wins_in_stage", "bosses_defeated", "started_at", "ended_at"):
            require(run[field] == self.prepared["runs"][0][field], f"Reset changed original run {field}")
        player = data["player"][0]
        require(str(uuid.UUID(player["current_run_id"])) != self.ctx["runId"] and not player["starters_chosen"],
                "Player did not rotate to a new run awaiting starters")
        require(len(player["starter_pool"]) == 10 and len(set(player["starter_pool"])) == 10, "Expected ten distinct starter IDs")

    def run(self):
        passed = False
        try:
            self.prepare()
            self.start()
            self.bootstrap()
            self.fixture()
            self.bruno("01-reset")
            reset = self.snapshot()
            self.verify_reset(reset)
            self.write("after-reset.json", reset)
            player = reset["player"][0]
            self.ctx.update(nextRunId=player["current_run_id"], nextPool=json.dumps(player["starter_pool"]))
            self.bruno("02-idempotency")
            repeated = self.snapshot()
            self.verify_reset(repeated)
            self.write("after-replay.json", repeated)
            require(repeated == reset, "Replay changed persisted run/profile/pool/collection/teams/outbox")
            if self.regressions:
                self.run_regressions()
            passed = True
            print("PASS: terminal-fixture reset and replay persisted correctly (fixture scenario plays no battles).", flush=True)
        finally:
            self.env.unlink(missing_ok=True)
            self.write("bootstrap-http.json", self.http)
            self.write("summary.json", {"project": self.project, "source_commit": command(["git", "rev-parse", "HEAD"]),
                       "passed": passed, "phases": self.phases, "fixture": "terminal won state; not 24 played battles",
                       "volumes": "New test volumes retained; no volumes removed"})
            if self.started:
                try:
                    (self.out / "services.txt").write_text(command(self.dc + ["logs", "--no-color", "encounters", "players", "monsters", "teams"]))
                finally:
                    if not self.keep:
                        # Only this invocation's containers/networks; never remove any volumes.
                        command(self.dc + ["down", "--remove-orphans"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="Keep this NEW test stack for inspection")
    parser.add_argument("--regressions", action="store_true", help="Also run all five ordinary Bruno suites on this NEW stack")
    args = parser.parse_args()
    try:
        Suite(args.keep, args.regressions).run()
        return 0
    except Exception as error:
        print(f"FAIL / SETUP INCOMPLETE: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
