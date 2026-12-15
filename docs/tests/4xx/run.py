#!/usr/bin/env python3
"""Opt-in regression/characterization against a fresh, real Docker Compose stack."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[3]


def command(args, **kwargs):
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, **kwargs)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args[:8])}\n{result.stderr[-4000:]}")
    return result.stdout.strip()


def source_hash():
    digest = hashlib.sha256()
    paths = sorted(p for folder in ["backend", "gateway", "infra", "engineering/report-source"]
                   for p in (ROOT / folder).rglob("*") if p.is_file()
                   and "target" not in p.parts and "node_modules" not in p.parts)
    for path in paths:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


class Suite:
    def __init__(self, args):
        self.args = args
        self.project = args.project
        if not self.project.startswith("tamer-4xx-") or not all(c.isalnum() or c == '-' for c in self.project):
            raise ValueError("An isolated tamer-4xx-* project name is required")
        self.out = ROOT / ".test-secrets" / "4xx" / self.project
        self.out.mkdir(parents=True, exist_ok=True)
        self.config = self.out / "compose.json"
        self.dc = ["docker", "compose", "-p", self.project, "-f", str(self.config)]
        self.base = f"https://localhost:{args.gateway_port}"
        self.admin = f"http://127.0.0.1:{args.control_port}"
        self.transcript = []
        self.results = []
        self.start_hash = source_hash()
        self.tls = None

    def write(self, name, data):
        (self.out / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def prepare(self):
        if self.args.reuse:
            if not self.config.exists():
                raise ValueError("--reuse requires this suite's existing compose.json")
            return
        existing = command(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={self.project}"])
        if existing or self.config.exists():
            raise ValueError("Project already exists; choose a fresh name or explicitly use --reuse")
        for port in [self.args.gateway_port, self.args.control_port]:
            with socket.socket() as test_socket:
                test_socket.bind(("127.0.0.1", port))
        env = dict(os.environ, FAULT_GATEWAY_PORT=str(self.args.gateway_port),
                   FAULT_CONTROL_PORT=str(self.args.control_port))
        config = json.loads(command(["docker", "compose", "-p", self.project, "-f", "docker-compose.yml",
                                     "-f", "docs/tests/4xx/compose.yml", "config", "--format", "json"], env=env))
        for name, service in config["services"].items():
            if "build" in service:
                service["image"] = f"{self.project}/{name}:test"
            service.setdefault("labels", {})["tamer.test.4xx"] = "isolated"
            service["restart"] = "no"
        config["services"]["fault-cert"]["image"] = config["services"]["init-secrets"]["image"]
        for volume in config["volumes"].values():
            if volume.get("external") or not volume.get("name", "").startswith(self.project + "_"):
                raise ValueError("Refusing a shared/external volume")
        self.write("compose.json", config)

    def start(self):
        print(f"Starting isolated project {self.project}; evidence: {self.out}", flush=True)
        with (self.out / "startup.txt").open("w") as log:
            result = subprocess.run(self.dc + ["--progress", "plain", "up", "-d", "--build", "--wait",
                                              "--wait-timeout", "240"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"Stack startup failed; see {self.out / 'startup.txt'}")
        ca = command(self.dc + ["exec", "-T", "gateway", "cat", "/run/secrets/ca.crt"])
        (self.out / "ca.crt").write_text(ca + "\n")
        self.tls = ssl.create_default_context(cafile=str(self.out / "ca.crt"))
        self.write("containers.json", [json.loads(line) for line in command(self.dc + ["ps", "--format", "json"]).splitlines()])

    def request(self, method, path, body=None, token=None, expected=200, control=False, form=False):
        headers = {}
        raw = None
        if body is not None:
            raw = (urllib.parse.urlencode(body) if form else json.dumps(body)).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request((self.admin if control else self.base) + path, raw, headers, method=method)
        try:
            response = urllib.request.urlopen(req, context=None if control else self.tls, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = json.loads(response.read() or b"null")
            status = response.status
        if not control:
            secret = path.startswith("/api/auth/")
            self.transcript.append({"method": method, "path": path, "status": status,
                                    "request": "[credentials omitted]" if secret else body,
                                    "response": "[token omitted]" if path == "/api/auth/token" else data})
        if expected is not None and status != expected:
            raise AssertionError(f"{method} {path}: expected {expected}, got {status}: {data}")
        return data

    def sql(self, service, sql):
        # No passwords leave the database container; psql verifies the real DB server certificate.
        script = ('export PGPASSWORD="$(cat /run/secrets/db-password)" '
                  'PGSSLMODE=verify-full PGSSLROOTCERT=/run/secrets/ca.crt; '
                  f'exec psql -X -At -v ON_ERROR_STOP=1 -h {service}-db -U {service}_app -d {service}')
        return command(self.dc + ["exec", "-T", f"{service}-db", "sh", "-ec", script], input=sql)

    def rows(self, service, query):
        return json.loads(self.sql(service, f"SELECT COALESCE(jsonb_agg(to_jsonb(t)), '[]'::jsonb) FROM ({query}) t;"))

    def setup(self):
        name = "fault_" + uuid.uuid4().hex[:12]
        player = self.request("POST", "/api/auth/register", {"username": name, "password": "faultTest123"}, expected=201)
        pid = str(uuid.UUID(player["player_id"]))
        token = self.request("POST", "/api/auth/token", {"grant_type": "password", "username": name,
                                                      "password": "faultTest123"}, form=True)["access_token"]
        # Valid, controlled preconditions only in this suite's fresh databases. Catalogue is unchanged.
        self.sql("players", f"UPDATE players SET starter_pool=ARRAY[2,4,6,1,3,5,7,8,9,10] WHERE player_id='{pid}';")
        pool = self.request("GET", "/api/players/me/starters", token=token)["pool"]
        chosen = self.request("POST", "/api/players/me/starters", {"monster_ids": pool[:3]}, token, expected=201)
        rid = str(uuid.UUID(chosen["run_id"]))
        owned = [s["owned_id"] for s in chosen["starters"]]
        opened = self.request("GET", "/api/runs/current", token=token)
        assert opened["run_id"] == rid and opened["status"] == "active", opened
        self.sql("monsters", f"UPDATE owned_monsters SET level=30, xp=0 WHERE player_id='{pid}' AND run_id='{rid}';")
        updated = json.loads(self.sql(
            "encounters",
            f"WITH u AS (UPDATE runs SET wins_in_stage=2 WHERE run_id='{rid}' RETURNING run_id) "
            f"SELECT COALESCE(jsonb_agg(run_id), '[]'::jsonb) FROM u;"
        ))
        assert updated == [rid], f"Expected 1 updated run row for {rid}, got {updated!r}"
        valid = self.request("POST", "/api/teams/validate", {"members": owned}, token)
        assert valid["valid"], valid
        team = self.request("POST", "/api/teams", {"name": "4xx test", "members": owned}, token, expected=201)
        templates = self.request("GET", "/api/encounters", token=token)
        boss = next(t for t in templates if t["template_id"] == 14 and t["is_boss"])
        battle = self.request("POST", "/api/battles", {"template_id": boss["template_id"], "team_id": team["team_id"]},
                              token, expected=201)
        assert battle["wild"]["monster_id"] == 31
        return {"player_id": pid, "run_id": rid, "encounter_id": battle["encounter_id"], "token": token}

    def rule(self, ctx, op, status, remaining=-1, after_forward=False):
        target, path, match = self.operation(ctx, op)
        return self.request("PUT", "/rule", {"target": target, "method": "POST", "path": path,
                            "match": match, "status": status, "remaining": remaining,
                            "after_forward": after_forward}, control=True)

    @staticmethod
    def operation(ctx, op):
        pid = ctx["player_id"]
        if op in ["reward", "xp", "archive"]:
            return "monsters", f"/internal/collections/{pid}/" + {"reward": "monsters"}.get(op, op), {
                "run_id" if op == "archive" else "encounter_id": ctx["run_id" if op == "archive" else "encounter_id"]}
        if op == "history":
            return "history", "/internal/history", {"encounter_id": ctx["encounter_id"]}
        if op == "teams":
            return "teams", f"/internal/teams/{pid}/reset", {"run_id": ctx["run_id"]}
        return "players", f"/internal/players/{pid}/new-run", {"ended_run_id": ctx["run_id"]}

    def events(self, ctx, op):
        target, path, match = self.operation(ctx, op)
        return [e for e in self.request("GET", "/state", control=True)["events"] if e["target"] == target
                and e["method"] == "POST" and e["path"] == path
                and all(e["body"].get(k) == v for k, v in match.items())]

    def finish(self, ctx, reset):
        if reset:
            return self.request("POST", "/api/runs/current/abandon", token=ctx["token"])
        for _ in range(50):
            result = self.request("POST", "/api/battles/current/actions", {"type": "attack"}, ctx["token"])
            if result["status"] == "finished":
                assert result["result"]["outcome"] == "victory", result
                assert result["result"]["xp_gained"] == 75
                return result
        raise AssertionError("Controlled battle did not finish in 50 rounds")

    def snapshot(self, ctx):
        pid, rid, eid = (ctx[k] for k in ["player_id", "run_id", "encounter_id"])
        return {
            "run": self.rows("encounters", f"SELECT * FROM runs WHERE run_id='{rid}'"),
            "outbox": self.rows("encounters", f"SELECT * FROM battle_completions WHERE encounter_id='{eid}'"),
            "pending_outbox": self.rows("encounters", f"SELECT encounter_id FROM battle_completions WHERE player_id='{pid}' AND NOT(reward_done AND xp_done AND history_done)"),
            "collection": self.rows("monsters", f"SELECT * FROM owned_monsters WHERE player_id='{pid}' ORDER BY source,monster_id"),
            "xp_grants": self.rows("monsters", f"SELECT * FROM xp_grants WHERE encounter_id='{eid}'"),
            "history": self.rows("history", f"SELECT * FROM encounter_records WHERE encounter_id='{eid}'"),
            "history_chain": self.rows("history", f"SELECT * FROM chain_heads WHERE player_id='{pid}'"),
            "teams": self.rows("teams", f"SELECT * FROM teams WHERE player_id='{pid}'"),
            "player": self.rows("players", f"SELECT player_id,current_run_id,starter_pool,starters_chosen FROM players WHERE player_id='{pid}'"),
        }

    @staticmethod
    def applied(snapshot, ctx, op):
        if op == "reward":
            return len([m for m in snapshot["collection"] if m["encounter_id"] == ctx["encounter_id"]]) == 1
        if op == "xp":
            starters = [m for m in snapshot["collection"] if m["source"] == "starter"]
            return len(snapshot["xp_grants"]) == 1 and len(starters) == 3 and all(m["xp"] == 75 and m["level"] == 30 for m in starters)
        if op == "history":
            return len(snapshot["history"]) == 1
        if op == "archive":
            return len(snapshot["collection"]) == 3 and all(m["status"] == "archived" for m in snapshot["collection"])
        if op == "teams":
            return not snapshot["teams"]
        player = snapshot["player"][0]
        return player["current_run_id"] != ctx["run_id"] and not player["starters_chosen"]

    def protected_during_fault(self, snapshot, ctx, op):
        if self.applied(snapshot, ctx, op):
            return False
        flag = {"reward": "reward_done", "xp": "xp_done", "history": "history_done"}.get(op)
        if flag:
            return not snapshot["outbox"][0][flag] and bool(snapshot["pending_outbox"])
        run = snapshot["run"][0]
        if not run["reset_pending"] or run["reset_done"]:
            return False
        # A rejected reset step must stop the later steps, rather than skipping ahead.
        later = {"archive": ["teams", "new_run"], "teams": ["new_run"], "new_run": []}[op]
        return all(not self.applied(snapshot, ctx, step) for step in later)

    def scenario(self, name, op, status=None, after_forward=False):
        print(f"Running {name}", flush=True)
        ctx = self.setup()
        before = self.snapshot(ctx)
        if status:
            self.rule(ctx, op, status, remaining=1 if after_forward else -1, after_forward=after_forward)
        client = self.finish(ctx, reset=op in ["archive", "teams", "new_run"])
        during = self.snapshot(ctx)
        fault_events = self.events(ctx, op)
        if status:
            assert any(e["injected"] and e["status"] == status for e in fault_events), "Fault did not match"
            assert all(e["forwarded"] == after_forward for e in fault_events if e["injected"])
        protected = self.protected_during_fault(during, ctx, op) if status and not after_forward else True
        self.request("PUT", "/rule", control=True)  # null removes the fault; never repairs state by hand.
        # Observe scheduled recovery without a player request (two or more configured sweep intervals).
        time.sleep(5)
        after_sweep = self.snapshot(ctx)
        permanent = status is not None and 400 <= status < 500
        if not permanent or self.args.mode == "regression":
            deadline = time.monotonic() + 15
            while (not self.applied(after_sweep, ctx, op) or after_sweep["pending_outbox"]) and time.monotonic() < deadline:
                time.sleep(1)
                after_sweep = self.snapshot(ctx)
            if not permanent:
                assert self.applied(after_sweep, ctx, op), "Scheduled recovery did not restore the control operation"
                assert not after_sweep["pending_outbox"], "Scheduled recovery left the control outbox pending"
        # Then explicitly exercise the existing lazy recovery through the HTTPS gateway.
        for _ in range(2):
            self.request("GET", "/api/runs", token=ctx["token"])
        after_lazy = self.snapshot(ctx)
        self.request("GET", "/api/collection?run_id=" + ctx["run_id"], token=ctx["token"])
        self.request("GET", "/api/history/" + ctx["encounter_id"], token=ctx["token"], expected=None)
        self.request("GET", "/api/players/me", token=ctx["token"])
        after_events = self.events(ctx, op)
        complete = self.applied(after_lazy, ctx, op)
        recovered_by_sweep = self.applied(after_sweep, ctx, op) and not after_sweep["pending_outbox"]
        # Repeated player recovery must leave all applied effects stable, including the new-run ID.
        stable = all(after_sweep[k] == after_lazy[k] for k in
                     ["collection", "xp_grants", "history", "history_chain", "teams", "player"])
        chain = after_lazy["history_chain"]
        no_duplicates = stable and len(after_lazy["history"]) == 1 and len(chain) == 1 and chain[0]["seq"] == 1
        if after_forward:
            successful = [e for e in after_events if e["forwarded"] and e["upstream_status"] in [200, 201]]
            assert len(successful) >= 2, "Expected a real retry after a successful upstream application"
            assert all(e["upstream_identity"] == successful[0]["upstream_identity"] for e in successful)
        passed = complete and protected and recovered_by_sweep and no_duplicates
        if permanent:
            flag = {"reward": "reward_done", "xp": "xp_done", "history": "history_done"}.get(op)
            marked_done = after_lazy["outbox"][0][flag] if flag else after_lazy["run"][0]["reset_done"]
            violation = not complete and marked_done and not after_lazy["pending_outbox"]
            verdict = "BUG CONFERMATO" if violation else "NON RIPRODOTTO" if complete else "TEST INCONCLUDENTE"
        else:
            violation = False
            verdict = "CONTROLLO SUPERATO" if complete else "CONTROLLO FALLITO"
        data = {"name": name, "operation": op, "fault_status": status, "after_forward": after_forward,
                "context": {k: v for k, v in ctx.items() if k != "token"}, "client": client,
                "before": before, "during_fault": during, "after_sweep": after_sweep, "after_lazy": after_lazy,
                "events_before_removal": fault_events, "events_after_recovery": after_events,
                "operation_applied": complete, "invariant_violated": violation,
                "protected_during_fault": protected, "recovered_by_sweep": recovered_by_sweep,
                "no_duplicates": no_duplicates, "regression_passed": passed, "verdict": verdict}
        self.results.append(data)
        self.write(name + ".json", data)
        print(f"{name}: {verdict}; applied={complete}; calls={len(fault_events)}->{len(after_events)}", flush=True)
        # Verify the fault was isolated: every OTHER operation must still have its real effect.
        reset = op in ["archive", "teams", "new_run"]
        for step in (["archive", "teams", "new_run", "history"] if reset else ["reward", "xp", "history"]):
            if permanent and step == op:
                continue
            assert self.applied(after_lazy, ctx, step), f"Unexpected missing effect: {step}"
        run = after_lazy["run"][0]
        assert run["active_battle_id"] is None
        if not reset:
            assert run["stage"] == 2 and run["status"] == "active"
        elif complete:
            assert run["reset_done"] and not run["reset_pending"]
        if complete:
            assert not after_lazy["pending_outbox"]
        return data

    def run(self):
        self.prepare()
        try:
            self.start()
            self.scenario("control-no-fault", "reward")
            for name, op, status in [("A-reward-403", "reward", 403), ("B-xp-400", "xp", 400),
                                     ("C-history-403", "history", 403), ("D-archive-403", "archive", 403),
                                     ("D-teams-403", "teams", 403), ("D-new-run-403", "new_run", 403)]:
                self.scenario(name, op, status)
            self.scenario("control-reward-503", "reward", 503)
            self.scenario("control-xp-503", "xp", 503)
            self.scenario("control-history-503", "history", 503)
            self.scenario("control-reset-503", "archive", 503)
            self.scenario("control-xp-response-lost", "xp", 503, after_forward=True)
            self.scenario("control-reward-response-lost", "reward", 503, after_forward=True)
            self.scenario("control-history-response-lost", "history", 503, after_forward=True)
            self.scenario("control-new-run-response-lost", "new_run", 503, after_forward=True)
            for name, status in [("A-reward-401", 401), ("A-reward-404", 404), ("A-reward-429", 429)]:
                self.scenario(name, "reward", status)
            self.write("summary.json", {"project": self.project, "source_commit": command(["git", "rev-parse", "HEAD"]),
                       "production_source_hash_before": self.start_hash, "production_source_hash_after": source_hash(),
                       "results": [{k: r[k] for k in ["name", "operation", "fault_status", "verdict", "operation_applied", "invariant_violated", "protected_during_fault", "recovered_by_sweep", "no_duplicates", "regression_passed"]} for r in self.results]})
            assert source_hash() == self.start_hash, "Production/report files changed during the suite"
            bugs = [r for r in self.results if r["invariant_violated"]]
            if self.args.mode == "characterize":
                assert len(bugs) == 9, f"Expected 9 reproduced violations, observed {len(bugs)}"
                print("Characterization matched the current bug; product invariants are FAILED.", flush=True)
                return 0
            failures = [r for r in self.results if not r["regression_passed"]]
            print(f"Regression: {len(failures)} failed scenarios, {len(bugs)} violated invariants", flush=True)
            return 1 if failures else 0
        finally:
            self.write("http.json", self.transcript)
            self.write("results.json", self.results)
            if self.config.exists():
                (self.out / "services.txt").write_text(command(self.dc + ["logs", "--no-color", "encounters", "fault-proxy"]))
                if not self.args.keep:
                    command(self.dc + ["down", "--volumes", "--remove-orphans"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="tamer-4xx-" + uuid.uuid4().hex[:8])
    parser.add_argument("--gateway-port", type=int, default=18443)
    parser.add_argument("--control-port", type=int, default=18080)
    parser.add_argument("--mode", choices=["regression", "characterize"], default="regression")
    parser.add_argument("--keep", action="store_true", help="Keep ONLY this isolated test stack for inspection")
    parser.add_argument("--reuse", action="store_true", help="Reuse an explicitly named stack created by this suite")
    args = parser.parse_args()
    try:
        return Suite(args).run()
    except Exception as error:
        print(f"TEST INCONCLUDENTE: {error}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
