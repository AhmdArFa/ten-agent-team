from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse

from .agents import build_agents
from .store import Store
from .workflows import run_acceptance, run_goal

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class App:
    def __init__(self, data_dir: str):
        self.store = Store(data_dir)
        self.contexts: dict = {}
        self.agents = build_agents()
        self.access_token = os.environ.get("TEAM_ACCESS_TOKEN", "")

    def _start(self, fn) -> dict:
        holder: dict = {}
        before = {r["id"] for r in self.store.list_runs(200)}

        def target():
            try:
                fn(holder)
            except Exception as e:  # noqa: BLE001
                self.store.event("system", "error", f"run failed: {e}")

        threading.Thread(target=target, daemon=True).start()
        # Wait briefly for the new run row so the client gets its id.
        for _ in range(250):
            for run in self.store.list_runs(5):
                if run["id"] not in before:
                    if run["id"] in holder:
                        self.contexts[run["id"]] = holder[run["id"]]
                    return {"run_id": run["id"], "status": "running"}
            time.sleep(0.02)
        return {"status": "starting"}

    def start_goal(self, goal: str, budget: int) -> dict:
        return self._start(
            lambda holder: run_goal(self.store, goal, budget, ctx_holder=holder))

    def start_acceptance(self, budget: int) -> dict:
        return self._start(
            lambda holder: run_acceptance(self.store, budget, ctx_holder=holder))


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass  # keep logs clean, audit lives in the store

        def _authorized(self) -> bool:
            if not app.access_token:
                return True
            header = self.headers.get("X-Team-Token", "")
            cookie = self.headers.get("Cookie", "")
            return header == app.access_token or f"team_token={app.access_token}" in cookie

        def _send(self, code: int, body: bytes, content_type: str,
                  disposition: str | None = None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self.end_headers()
            self.wfile.write(body)

        def _send_artifact_file(self, artifact_id: str, download: bool):
            art = app.store.artifact_file(artifact_id)
            if not art or not art["exists"]:
                self._json(404, {"error": "artifact not found"})
                return
            name = art["name"]
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if name.endswith((".md", ".srt", ".py", ".css", ".js")):
                ctype = "text/plain; charset=utf-8"
            if name.endswith(".html"):
                ctype = "text/html; charset=utf-8"
            filename = Path(name).name or "artifact"
            mode = "attachment" if download else "inline"
            disposition = (
                f"{mode}; filename=\"{filename}\"; "
                f"filename*=UTF-8''{quote(filename)}")
            self._send(200, Path(art["path"]).read_bytes(), ctype, disposition)

        def _json(self, code: int, data):
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                raise ValueError("body too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def do_GET(self):
            path = urlparse(self.path).path
            if path in STATIC:
                name, ctype = STATIC[path]
                file_path = WEB_DIR / name
                if file_path.exists():
                    self._send(200, file_path.read_bytes(), ctype)
                else:
                    self._json(404, {"error": "ui not built"})
                return
            if not self._authorized():
                self._json(401, {"error": "unauthorized: set X-Team-Token header"})
                return
            try:
                self._route_get(path)
            except Exception as e:  # noqa: BLE001
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def _route_get(self, path: str):
            store = app.store
            if path == "/api/health":
                self._json(200, {"ok": True, "agents": len(app.agents)})
            elif path == "/api/agents":
                self._json(200, [a.contract.to_dict()
                                 for a in app.agents.values()])
            elif path == "/api/runs":
                self._json(200, store.list_runs())
            elif path == "/api/approvals":
                self._json(200, store.list_approvals())
            elif path == "/api/memory":
                self._json(200, store.memory_list())
            elif path.startswith("/api/runs/"):
                parts = path.strip("/").split("/")
                run_id = parts[2]
                run = store.get_run(run_id)
                if not run:
                    self._json(404, {"error": "run not found"})
                    return
                if len(parts) == 3:
                    artifacts = store.list_artifacts(run_id)
                    tasks = store.list_tasks(run_id)
                    self._json(200, {
                        "run": run,
                        "tasks": tasks,
                        "artifacts": artifacts,
                        "output": {
                            "folder": store.run_output_dir(run_id),
                            "summary": [
                                {"name": a["name"], "agent": a["agent"],
                                 "version": a["version"], "size": a["size"],
                                 "view_url": a["view_url"],
                                 "download_url": a["download_url"]}
                                for a in artifacts],
                            "agents_ran": sorted(
                                {t["agent"] for t in tasks}),
                            "tasks_done": sum(
                                1 for t in tasks if t["status"] == "done"),
                            "tasks_total": len(tasks),
                        },
                        "approvals": store.list_approvals(run_id),
                        "ledger": store.ledger_totals(run_id),
                        "ledger_rows": store.ledger_rows(run_id),
                        "events": store.list_events(run_id),
                        "audit": store.list_audit(run_id),
                    })
                elif parts[3] == "events":
                    self._sse(run_id)
                else:
                    self._json(404, {"error": "not found"})
            elif path.startswith("/api/artifacts/"):
                parts = path.strip("/").split("/")
                artifact_id = parts[2]
                if len(parts) == 4 and parts[3] in ("view", "download"):
                    self._send_artifact_file(
                        artifact_id, download=parts[3] == "download")
                    return
                art = store.read_artifact(artifact_id)
                if not art:
                    self._json(404, {"error": "artifact not found"})
                else:
                    art["view_url"] = f"/api/artifacts/{artifact_id}/view"
                    art["download_url"] = (
                        f"/api/artifacts/{artifact_id}/download")
                    self._json(200, art)
            else:
                self._json(404, {"error": "not found"})

        def _sse(self, run_id: str):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            last_id = 0
            deadline = time.time() + 25
            try:
                while time.time() < deadline:
                    events = app.store.list_events(run_id, after_id=last_id)
                    for ev in events:
                        last_id = ev["id"]
                        payload = json.dumps(ev, ensure_ascii=False)
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    run = app.store.get_run(run_id)
                    if run and run["status"] in ("done", "failed", "cancelled"):
                        break
                    time.sleep(0.4)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            path = urlparse(self.path).path
            if not self._authorized():
                self._json(401, {"error": "unauthorized: set X-Team-Token header"})
                return
            try:
                body = self._body()
                self._route_post(path, body)
            except Exception as e:  # noqa: BLE001
                self._json(400, {"error": f"{type(e).__name__}: {e}"})

        def _route_post(self, path: str, body: dict):
            store = app.store
            if path == "/api/runs":
                goal = str(body.get("goal", "")).strip()
                if not goal:
                    self._json(400, {"error": "goal is required"})
                    return
                budget = int(body.get("budget_tokens", 200000))
                self._json(202, app.start_goal(goal, budget))
            elif path == "/api/acceptance":
                budget = int(body.get("budget_tokens", 200000))
                self._json(202, app.start_acceptance(budget))
            elif path.startswith("/api/approvals/"):
                parts = path.strip("/").split("/")
                approval_id, action = parts[2], parts[3]
                if action not in ("approve", "reject"):
                    self._json(404, {"error": "not found"})
                    return
                result = store.decide_approval(
                    approval_id, action == "approve",
                    decided_by=str(body.get("decided_by", "owner")),
                    reason=str(body.get("reason", "")))
                self._json(200, result)
            elif path.startswith("/api/runs/"):
                parts = path.strip("/").split("/")
                run_id, action = parts[2], parts[3]
                ctx = app.contexts.get(run_id)
                if action == "pause":
                    if ctx:
                        ctx.pause_event.set()
                    store.set_run_status(run_id, "paused")
                elif action == "resume":
                    if ctx:
                        ctx.pause_event.clear()
                    store.set_run_status(run_id, "running")
                elif action == "cancel":
                    if ctx:
                        ctx.cancel_event.set()
                        ctx.pause_event.clear()
                    store.set_run_status(run_id, "cancelling")
                else:
                    self._json(404, {"error": "not found"})
                    return
                store.audit(run_id, "owner", "remote_control", action)
                self._json(200, {"run_id": run_id, "action": action})
            elif path == "/api/memory":
                mid = store.memory_set(
                    str(body.get("scope", "user")),
                    str(body.get("key", "")),
                    str(body.get("value", "")))
                self._json(201, {"id": mid})
            else:
                self._json(404, {"error": "not found"})

        def do_DELETE(self):
            path = urlparse(self.path).path
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            if path.startswith("/api/memory/"):
                app.store.memory_delete(path.strip("/").split("/")[2])
                self._json(200, {"deleted": True})
            else:
                self._json(404, {"error": "not found"})

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8765,
          data_dir: str = "data") -> ThreadingHTTPServer:
    app = App(data_dir)
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.app = app  # for tests
    return server


if __name__ == "__main__":
    host = os.environ.get("TEAM_HOST", "127.0.0.1")
    port = int(os.environ.get("TEAM_PORT", "8765"))
    data = os.environ.get("TEAM_DATA_DIR", "data")
    srv = serve(host, port, data)
    print(f"Ten Agent Team control room: http://{host}:{port}")
    print("Bind is local by default. Set TEAM_ACCESS_TOKEN before exposing it.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
