"""Narrow HTTP fault injection; real upstream HTTPS, no tokens or headers in evidence."""
import http.client
import json
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
STATE = {"rule": None, "events": []}
TARGETS = {8443: "monsters", 8446: "history", 8444: "teams", 8442: "players"}
TRUST = ssl.create_default_context(cafile="/certs/ca.crt")
HOP_HEADERS = {"host", "connection", "content-length", "transfer-encoding", "keep-alive"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, body, headers=None):
        self.send_response(status)
        for key, value in (headers or {"Content-Type": "application/json"}).items():
            if key.lower() not in HOP_HEADERS:
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.server.server_port == 8080:
            with LOCK:
                if self.command == "PUT" and self.path == "/rule":
                    rule = json.loads(raw or b"null")
                    if rule is not None:
                        assert set(rule) <= {"target", "method", "path", "match", "status", "remaining", "after_forward"}
                        assert rule["method"] == "POST" and rule["path"].startswith("/internal/")
                        assert rule["match"] and 400 <= rule["status"] < 600
                    STATE["rule"] = rule
                elif self.command != "GET" or self.path != "/state":
                    self.respond(404, b'{}')
                    return
                result = json.dumps(STATE).encode()
            self.respond(200, result)
            return
        target = TARGETS[self.server.server_port]
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {}
        fault = None
        with LOCK:
            rule = STATE["rule"]
            if (rule and rule["remaining"] != 0 and rule["target"] == target
                    and rule["method"] == self.command and rule["path"] == self.path
                    and all(body.get(k) == v for k, v in rule["match"].items())):
                fault = dict(rule)
                if rule["remaining"] > 0:
                    rule["remaining"] -= 1
        forwarded = fault is None or fault.get("after_forward", False)
        upstream_status = None
        upstream_identity = {}
        if forwarded:
            conn = http.client.HTTPSConnection(target, 8443, context=TRUST, timeout=10)
            try:
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
                conn.request(self.command, self.path, raw, headers)
                response = conn.getresponse()
                upstream_status = status = response.status
                data = response.read()
                result_headers = dict(response.getheaders())
                try:
                    result = json.loads(data)
                    if isinstance(result, dict):
                        upstream_identity = {k: result[k] for k in ["owned_id", "encounter_id", "current_run_id"] if k in result}
                except ValueError:
                    pass
            except Exception as exc:
                status, data, result_headers = 502, json.dumps({"error": type(exc).__name__}).encode(), None
            finally:
                conn.close()
        if fault:
            status = fault["status"]
            codes = {400: "VALIDATION_ERROR", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 429: "RATE_LIMITED"}
            data = json.dumps({"error": codes.get(status, "DEPENDENCY_UNAVAILABLE"),
                               "message": "Controlled E2E fault", "details": []}).encode()
            result_headers = None
        event = {"time": time.time(), "target": target, "method": self.command, "path": self.path,
                 "body": body, "status": status, "injected": fault is not None,
                 "forwarded": forwarded, "upstream_status": upstream_status,
                 "upstream_identity": upstream_identity}
        with LOCK:
            STATE["events"].append(event)
        print(json.dumps(event), flush=True)
        self.respond(status, data, result_headers)

    do_GET = handle_request
    do_POST = handle_request
    do_PUT = handle_request


if __name__ == "__main__":
    for port in [8080, *TARGETS]:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        if port != 8080:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain("/certs/proxy/server.crt", "/certs/proxy/server.key")
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Event().wait()
