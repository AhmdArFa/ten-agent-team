from __future__ import annotations

import json
import ipaddress
import mimetypes
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse

from .agents import build_agents
from .auth import (SESSION_DAYS, hash_password, new_session_token,
                   session_token_hash, verify_password)
from .content_studio import pipeline_preset, pipeline_presets
from .integrations import integrations_status
from .plans import check_run_allowed
from .providers import model_status
from .store import Store
from .workflows import route_goal, run_acceptance, run_goal

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/account": ("index.html", "text/html; charset=utf-8"),
    "/admin": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
SESSION_COOKIE = "team_session"
LOGIN_FAILURE_LIMIT = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LOCK_SECONDS = 15 * 60
LOGIN_TRACKED_KEYS = 10_000
REGISTER_ATTEMPT_LIMIT = 5
REGISTER_WINDOW_SECONDS = 15 * 60
REGISTER_TRACKED_IPS = 10_000


class App:
    def __init__(self, data_dir: str):
        self.store = Store(data_dir)
        self.contexts: dict = {}
        self.agents = build_agents()
        self.access_token = os.environ.get("TEAM_ACCESS_TOKEN", "")
        self.cookie_secure = os.environ.get(
            "TEAM_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
        self._login_lock = threading.Lock()
        self._login_failures: dict = {}
        self._registration_lock = threading.Lock()
        self._registration_attempts: dict[str, dict] = {}
        self._quota_lock = threading.Lock()
        self._quota_pending: dict[str, int] = {}
        self._bootstrap_admin()

    def _bootstrap_admin(self):
        """First admin from env, only when no account exists yet."""
        email = os.environ.get("TEAM_ADMIN_EMAIL", "").strip()
        password = os.environ.get("TEAM_ADMIN_PASSWORD", "")
        if email and password and self.store.user_count() == 0:
            self.store.create_first_admin_if_empty(
                email, os.environ.get("TEAM_ADMIN_NAME", "Admin"),
                hash_password(password))

    def login_retry_after(self, key: tuple[str, str]) -> int:
        now = time.monotonic()
        with self._login_lock:
            entry = self._login_failures.get(key)
            if not entry:
                return 0
            if entry["locked_until"] > now:
                return max(1, int(entry["locked_until"] - now + 0.999))
            if now - entry["window_start"] >= LOGIN_WINDOW_SECONDS:
                del self._login_failures[key]
            return 0

    def record_login_failure(self, key: tuple[str, str]):
        now = time.monotonic()
        with self._login_lock:
            entry = self._login_failures.get(key)
            if not entry or now - entry["window_start"] >= LOGIN_WINDOW_SECONDS:
                entry = {"attempts": 0, "window_start": now,
                         "locked_until": 0.0}
            entry["attempts"] += 1
            if entry["attempts"] >= LOGIN_FAILURE_LIMIT:
                entry["locked_until"] = now + LOGIN_LOCK_SECONDS
            self._login_failures[key] = entry
            while len(self._login_failures) > LOGIN_TRACKED_KEYS:
                del self._login_failures[next(iter(self._login_failures))]

    def clear_login_failures(self, key: tuple[str, str]):
        with self._login_lock:
            self._login_failures.pop(key, None)

    def reserve_registration_attempt(self, source_address: str) -> int:
        """Reserve a signup slot; limits are bounded and process-local."""
        now = time.monotonic()
        with self._registration_lock:
            entry = self._registration_attempts.get(source_address)
            if entry and now - entry["window_start"] < REGISTER_WINDOW_SECONDS:
                if entry["attempts"] >= REGISTER_ATTEMPT_LIMIT:
                    remaining = REGISTER_WINDOW_SECONDS - (
                        now - entry["window_start"])
                    return max(1, int(remaining + 0.999))
                entry["attempts"] += 1
                return 0

            if (source_address not in self._registration_attempts and
                    len(self._registration_attempts) >= REGISTER_TRACKED_IPS):
                expired = [address for address, item
                           in self._registration_attempts.items()
                           if now - item["window_start"] >=
                           REGISTER_WINDOW_SECONDS]
                for address in expired:
                    del self._registration_attempts[address]
                while len(self._registration_attempts) >= REGISTER_TRACKED_IPS:
                    del self._registration_attempts[
                        next(iter(self._registration_attempts))]

            self._registration_attempts[source_address] = {
                "attempts": 1, "window_start": now}
            return 0

    def reserve_run_quota(self, user_id: str, plan: dict,
                          routed_agents: list, plans: list) -> dict:
        """Atomically gate and reserve a run slot within this process."""
        with self._quota_lock:
            used = self.store.usage_this_period(user_id)["runs"]
            pending = self._quota_pending.get(user_id, 0)
            gate = check_run_allowed(plan, routed_agents, used + pending, plans)
            if gate["allowed"]:
                self._quota_pending[user_id] = pending + 1
            return gate

    def _quota_release_callback(self, user_id: str):
        released = False
        release_lock = threading.Lock()

        def release():
            nonlocal released
            with release_lock:
                if released:
                    return
                released = True
            with self._quota_lock:
                pending = self._quota_pending.get(user_id, 0)
                if pending <= 1:
                    self._quota_pending.pop(user_id, None)
                else:
                    self._quota_pending[user_id] = pending - 1

        return release

    def _start(self, fn, on_run_created=None, on_done=None) -> dict:
        holder: dict = {}
        before = {r["id"] for r in self.store.list_runs(200)}

        def target():
            try:
                fn(holder)
            except Exception as e:  # noqa: BLE001
                self.store.event("system", "error",
                                 f"run failed ({type(e).__name__})")
            finally:
                if on_done:
                    on_done()

        worker = threading.Thread(target=target, daemon=True)
        try:
            worker.start()
        except Exception:
            if on_done:
                on_done()
            raise
        # Wait briefly for the new run row so the client gets its id.
        for _ in range(250):
            for run_id, context in list(holder.items()):
                if run_id not in before:
                    self.contexts[run_id] = context
                    if on_run_created:
                        on_run_created()
                    return {"run_id": run_id, "status": "running"}
            time.sleep(0.02)
        return {"status": "starting"}

    def start_goal(self, goal: str, budget: int,
                   user_id: str | None = None,
                   constraints: dict | None = None,
                   quota_user_id: str | None = None) -> dict:
        release = (self._quota_release_callback(quota_user_id)
                   if quota_user_id else None)
        try:
            return self._start(
                lambda holder: run_goal(self.store, goal, budget,
                                        constraints=constraints,
                                        ctx_holder=holder, user_id=user_id),
                on_run_created=release, on_done=release)
        except Exception:
            if release:
                release()
            raise

    def start_acceptance(self, budget: int) -> dict:
        return self._start(
            lambda holder: run_acceptance(self.store, budget, ctx_holder=holder))


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass  # keep logs clean, audit lives in the store

        def _session_token(self) -> str:
            for part in self.headers.get("Cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == SESSION_COOKIE:
                    return value
            return ""

        def _current_user(self) -> dict | None:
            # Legacy operator token still works and acts as admin.
            if app.access_token and \
                    self.headers.get("X-Team-Token", "") == app.access_token:
                return {"id": "operator", "email": "operator",
                        "name": "Operator", "role": "admin",
                        "plan_code": "platinum", "active": True}
            token = self._session_token()
            if not token:
                return None
            return app.store.user_for_session(session_token_hash(token))

        def _require_user(self) -> dict | None:
            user = self._current_user()
            if not user:
                self._json(401, {"error": "login required",
                                 "error_ar": "سجل دخولك الأول."})
            return user

        def _require_admin(self) -> dict | None:
            user = self._require_user()
            if user and user["role"] != "admin":
                self._json(403, {"error": "admin only",
                                 "error_ar": "الصفحة دي للإدارة بس."})
                return None
            return user

        def _owns_run(self, user: dict, run: dict) -> bool:
            return user["role"] == "admin" or run.get("user_id") == user["id"]

        def _origin_allowed(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True
            parsed = urlparse(origin)
            return (parsed.scheme in ("http", "https")
                    and parsed.netloc.lower() ==
                    self.headers.get("Host", "").lower()
                    and parsed.path in ("", "/")
                    and not parsed.params and not parsed.query
                    and not parsed.fragment)

        def _send(self, code: int, body: bytes, content_type: str,
                  disposition: str | None = None,
                  cookie: str | None = None,
                  extra_headers: dict[str, str] | None = None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy",
                             "strict-origin-when-cross-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; media-src 'self' blob:; "
                "frame-src 'self'; connect-src 'self'; "
                "base-uri 'self'; form-action 'self'")
            if disposition:
                self.send_header("Content-Disposition", disposition)
            if cookie:
                self.send_header("Set-Cookie", cookie)
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _session_cookie(self, token: str) -> str:
            secure = "; Secure" if app.cookie_secure else ""
            return (f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; "
                    f"SameSite=Lax; Max-Age={SESSION_DAYS * 86400}{secure}")

        def _login_response(self, user: dict, code: int = 200):
            token = new_session_token()
            app.store.create_session(
                user["id"], session_token_hash(token),
                time.time() + SESSION_DAYS * 86400)
            body = json.dumps(
                {"user": user, "plan": app.store.get_plan(user["plan_code"])},
                ensure_ascii=False).encode("utf-8")
            self._send(code, body, "application/json; charset=utf-8",
                       cookie=self._session_cookie(token))

        def _send_artifact_file(self, artifact_id: str, download: bool,
                                user: dict):
            art = app.store.artifact_file(artifact_id)
            if not art or not art["exists"]:
                self._json(404, {"error": "artifact not found"})
                return
            run = app.store.get_run(art["run_id"])
            if not run or not self._owns_run(user, run):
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

        def _json(self, code: int, data,
                  extra_headers: dict[str, str] | None = None):
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8",
                       extra_headers=extra_headers)

        def _body(self) -> dict:
            content_type = self.headers.get("Content-Type", "")
            if content_type.split(";", 1)[0].strip().lower() != "application/json":
                raise ValueError("JSON content type required")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ValueError("invalid content length") from None
            if length < 0 or length > 1_000_000:
                raise ValueError("invalid request size")
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("JSON object required")
            return body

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
            try:
                self._route_get(path)
            except Exception:  # noqa: BLE001
                self._json(500, {"error": "internal server error"})

        def _route_get(self, path: str):
            store = app.store
            if path == "/api/health":
                self._json(200, {"ok": True, "agents": len(app.agents),
                                 "model": model_status(),
                                 "setup_needed": store.user_count() == 0})
                return
            if path == "/api/model":
                self._json(200, model_status())
                return
            if path == "/api/plans":
                self._json(200, store.list_plans())
                return
            if path == "/api/pipelines":
                self._json(200, pipeline_presets())
                return
            if path == "/api/auth/me":
                user = self._current_user()
                self._json(200, {
                    "setup_needed": store.user_count() == 0,
                    "user": user,
                    "plan": store.get_plan(user["plan_code"]) if user else None,
                })
                return
            if path.startswith("/api/admin/"):
                if not self._require_admin():
                    return
                if path == "/api/admin/overview":
                    self._json(200, {**store.admin_overview(),
                                     "model": model_status(),
                                     "agents": len(app.agents),
                                     "integrations":
                                         integrations_status()})
                elif path == "/api/admin/integrations":
                    self._json(200, integrations_status())
                elif path == "/api/admin/users":
                    users = []
                    for u in store.list_users():
                        users.append({**u,
                                      "usage": store.usage_this_period(u["id"])})
                    self._json(200, users)
                elif path == "/api/admin/plans":
                    self._json(200, store.list_plans())
                else:
                    self._json(404, {"error": "not found"})
                return
            user = self._require_user()
            if not user:
                return
            if path == "/api/account":
                plan = store.get_plan(user["plan_code"])
                usage = store.usage_this_period(user["id"])
                quota = plan["runs_per_month"] if plan else 0
                self._json(200, {
                    "user": user, "plan": plan, "usage": usage,
                    "remaining_runs": None if quota < 0
                    else max(0, quota - usage["runs"]),
                    "plans": store.list_plans(),
                    # Account history is always the signed in user,
                    # so it reconciles with account usage even for
                    # admin. Admin overview shows all recent runs.
                    "history": store.list_runs(20, user_id=user["id"]),
                })
            elif path == "/api/agents":
                self._json(200, [a.contract.to_dict()
                                 for a in app.agents.values()])
            elif path == "/api/runs":
                self._json(200, store.list_runs(
                    user_id=None if user["role"] == "admin" else user["id"]))
            elif path == "/api/approvals":
                approvals = store.list_approvals()
                if user["role"] != "admin":
                    own = {r["id"] for r in
                           store.list_runs(200, user_id=user["id"])}
                    approvals = [a for a in approvals
                                 if a["run_id"] in own]
                self._json(200, approvals)
            elif path == "/api/memory":
                if user["role"] != "admin":
                    self._json(403, {"error": "admin only"})
                    return
                self._json(200, store.memory_list())
            elif path.startswith("/api/runs/"):
                parts = path.strip("/").split("/")
                run_id = parts[2]
                run = store.get_run(run_id)
                if not run or not self._owns_run(user, run):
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
                        artifact_id, download=parts[3] == "download",
                        user=user)
                    return
                art = store.read_artifact(artifact_id)
                run = store.get_run(art["run_id"]) if art else None
                if not art or not run or not self._owns_run(user, run):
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
            self.send_header("Cache-Control", "no-cache, no-store")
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
                    if run and run["status"] in (
                            "done", "failed", "cancelled",
                            "needs_changes"):
                        break
                    time.sleep(0.4)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            if not self._origin_allowed():
                self._json(403, {"error": "request origin not allowed"})
                return
            path = urlparse(self.path).path
            try:
                body = self._body()
                self._route_post(path, body)
            except ValueError:
                self._json(400, {"error": "invalid request"})
            except Exception:  # noqa: BLE001
                self._json(500, {"error": "internal server error"})

        def _credentials(self, body: dict):
            email = str(body.get("email", "")).strip().lower()
            password = str(body.get("password", ""))
            name = str(body.get("name", "")).strip()
            if ("@" not in email or len(email) > 254
                    or len(password) < 8 or len(password) > 1024
                    or len(name) > 120):
                self._json(400, {
                    "error": "valid email, password (8-1024 chars), and name required",
                    "error_ar": "اكتب بريد صحيح وكلمة سر من 8 إلى 1024 حرفًا واسمًا أقصر من 120 حرفًا."})
                return None
            return email, password, name

        def _route_post(self, path: str, body: dict):
            store = app.store
            # Public account routes.
            if path in ("/api/setup", "/api/register"):
                creds = self._credentials(body)
                if not creds:
                    return
                email, password, name = creds
                if path == "/api/setup":
                    if store.user_count() > 0:
                        self._json(409, {"error": "setup already done",
                                         "error_ar": "الإعداد اتعمل قبل كده."})
                        return
                    user = store.create_first_admin_if_empty(
                        email, name or "Admin", hash_password(password))
                    if not user:
                        self._json(409, {"error": "setup already done",
                                         "error_ar": "الإعداد اتعمل قبل كده."})
                        return
                else:
                    if store.user_count() == 0:
                        self._json(409, {
                            "error": "setup required first",
                            "error_ar": "لازم إعداد حساب الإدارة الأول."})
                        return
                    retry_after = app.reserve_registration_attempt(
                        self.client_address[0])
                    if retry_after:
                        self._json(429, {
                            "error": "too many registration attempts",
                            "error_ar": "محاولات التسجيل كتير. حاول بعد شوية.",
                            "retry_after_seconds": retry_after},
                            extra_headers={"Retry-After": str(retry_after)})
                        return
                    if store.get_user_by_email(email):
                        self._json(409, {"error": "email already registered",
                                         "error_ar": "البريد ده مسجل قبل كده."})
                        return
                    try:
                        user = store.create_user(
                            email, name or email.split("@")[0],
                            hash_password(password), role="user",
                            plan_code="free")
                    except sqlite3.IntegrityError:
                        self._json(409, {"error": "email already registered",
                                         "error_ar": "البريد ده مسجل قبل كده."})
                        return
                self._login_response(user, code=201)
                return
            if path == "/api/login":
                email = str(body.get("email", "")).strip().lower()
                password = str(body.get("password", ""))
                if len(email) > 254 or len(password) > 1024:
                    self._json(401, {"error": "invalid credentials",
                                     "error_ar": "البريد أو كلمة السر غلط."})
                    return
                rate_key = (self.client_address[0], email)
                retry_after = app.login_retry_after(rate_key)
                if retry_after:
                    self._json(429, {
                        "error": "too many login attempts",
                        "error_ar": "محاولات الدخول كتير. حاول بعد شوية.",
                        "retry_after_seconds": retry_after})
                    return
                record = store.get_user_by_email(email, with_hash=True)
                if not record or not verify_password(
                        password, record["password_hash"]):
                    app.record_login_failure(rate_key)
                    self._json(401, {"error": "invalid credentials",
                                     "error_ar": "البريد أو كلمة السر غلط."})
                    return
                app.clear_login_failures(rate_key)
                self._login_response(store.get_user(record["id"]))
                return
            if path == "/api/logout":
                token = self._session_token()
                if token:
                    store.delete_session(session_token_hash(token))
                body_bytes = json.dumps({"ok": True}).encode("utf-8")
                self._send(200, body_bytes,
                           "application/json; charset=utf-8",
                           cookie=f"{SESSION_COOKIE}=; Path=/; HttpOnly; "
                                  "SameSite=Lax; Max-Age=0")
                return
            # Admin routes.
            if path.startswith("/api/admin/"):
                if not self._require_admin():
                    return
                parts = path.strip("/").split("/")
                if len(parts) == 5 and parts[2] == "users" \
                        and parts[4] == "plan":
                    plan_code = str(body.get("plan_code", ""))
                    if not store.get_plan(plan_code):
                        self._json(400, {"error": "unknown plan"})
                        return
                    updated = store.set_user_plan(parts[3], plan_code)
                    if not updated:
                        self._json(404, {"error": "user not found"})
                        return
                    store.audit("system", "admin", "plan_assigned",
                                f"{updated['email']} -> {plan_code}")
                    self._json(200, updated)
                elif len(parts) == 4 and parts[2] == "plans":
                    updated = store.update_plan(parts[3], body)
                    if not updated:
                        self._json(404, {"error": "plan not found"})
                        return
                    store.audit("system", "admin", "plan_edited", parts[3])
                    self._json(200, updated)
                else:
                    self._json(404, {"error": "not found"})
                return
            user = self._require_user()
            if not user:
                return
            if path == "/api/upgrade-request":
                plan_code = str(body.get("plan_code", ""))
                store.audit("system", user["email"], "upgrade_request",
                            f"wants plan {plan_code}")
                self._json(200, {
                    "ok": True,
                    "message_ar": "وصل طلب الترقية للإدارة. الدفع الإلكتروني "
                                  "لسه مش موصول، الإدارة هتفعلك الباقة.",
                    "message_en": "Upgrade request sent to the admin. "
                                  "Online payment is not connected yet, "
                                  "the admin will activate your plan."})
            elif path == "/api/runs":
                goal = str(body.get("goal", "")).strip()
                if not goal:
                    self._json(400, {"error": "goal is required",
                                     "error_ar": "اكتب الهدف الأول."})
                    return
                plan = store.get_plan(user["plan_code"]) or {}
                budget = int(body.get("budget_tokens", 200000))
                want_ai = body.get("ai_features", True) is not False
                localize_to = str(body.get("localize_to", "") or "")
                if localize_to not in ("", "ar", "en"):
                    localize_to = ""
                pipeline = pipeline_preset(body.get("pipeline"))
                if body.get("pipeline") and not pipeline:
                    self._json(400, {"error": "unknown pipeline",
                                     "error_ar": "خط الإنتاج ده مش معروف."})
                    return
                reference = {}
                reference_url = str(body.get("reference_url", "") or "").strip()
                reference_path = str(body.get("reference_path", "") or "").strip()
                voice_path = str(body.get("voice_path", "") or "").strip()
                for label, value in (("reference_path", reference_path),
                                     ("voice_path", voice_path)):
                    if value:
                        candidate = Path(value)
                        if not candidate.is_absolute():
                            candidate = store.root / candidate
                        candidate = candidate.resolve()
                        if store.root not in candidate.parents:
                            self._json(400, {
                                "error": f"{label} must be inside the data workspace",
                                "error_ar": "الملف لازم يكون جوه مساحة بيانات المشروع."})
                            return
                        if label == "reference_path":
                            reference_path = str(candidate)
                        else:
                            voice_path = str(candidate)
                if reference_path:
                    reference = {"path": reference_path}
                elif reference_url:
                    reference = {"url": reference_url}
                if user["role"] != "admin":
                    usage = store.usage_this_period(user["id"])
                    routed_agents = route_goal(goal)["agents"]
                    gate = check_run_allowed(
                        plan, routed_agents, usage["runs"],
                        store.list_plans())
                    features = plan.get("features") or {}
                    if gate["allowed"] and want_ai and not features.get("ai_features"):
                        gate = {"allowed": False, "code": "feature",
                                "reason_ar": "مزايا الذكاء الاصطناعي "
                                             "متاحة من الباقة الفضية. "
                                             "رقى باقتك أو شيل علامة "
                                             "مزايا الذكاء الاصطناعي.",
                                "reason_en": "AI features unlock on "
                                             "the Silver plan. Upgrade "
                                             "your plan or untick AI "
                                             "features.",
                                "upgrade_to": "silver"}
                    elif gate["allowed"] and localize_to and not features.get("localization"):
                        gate = {"allowed": False, "code": "feature",
                                "reason_ar": "ترجمة المحتوى متاحة من "
                                             "الباقة الذهبية. رقى باقتك.",
                                "reason_en": "Localization unlocks on "
                                             "the Gold plan. Upgrade "
                                             "your plan.",
                                "upgrade_to": "gold"}
                    if gate["allowed"]:
                        gate = app.reserve_run_quota(
                            user["id"], plan, routed_agents,
                            store.list_plans())
                    if not gate["allowed"]:
                        self._json(403, {
                            "error": gate.get("reason_en", "plan limit"),
                            "code": gate["code"],
                            "error_ar": gate["reason_ar"],
                            "error_en": gate.get("reason_en", ""),
                            "upgrade_to": gate.get("upgrade_to"),
                            "plan": plan})
                        return
                    budget = min(budget,
                                 plan.get("token_budget_per_run", budget))
                self._json(202, app.start_goal(
                    goal, budget,
                    user_id=None if user["id"] == "operator" else user["id"],
                    quota_user_id=(user["id"] if user["role"] != "admin"
                                   else None),
                    constraints={"ai_features": want_ai,
                                 "localize_to": localize_to,
                                 "pipeline": pipeline["code"] if pipeline else "",
                                 "reference": reference,
                                 "voice_path": voice_path}))
            elif path == "/api/acceptance":
                if user["role"] != "admin":
                    self._json(403, {"error": "admin only",
                                     "error_ar": "اختبار القبول للإدارة بس."})
                    return
                budget = int(body.get("budget_tokens", 200000))
                self._json(202, app.start_acceptance(budget))
            elif path.startswith("/api/approvals/"):
                parts = path.strip("/").split("/")
                approval_id, action = parts[2], parts[3]
                if action not in ("approve", "reject"):
                    self._json(404, {"error": "not found"})
                    return
                approval = next(
                    (a for a in store.list_approvals()
                     if a["id"] == approval_id), None)
                run = store.get_run(approval["run_id"]) if approval else None
                if not approval or not run or not self._owns_run(user, run):
                    self._json(404, {"error": "approval not found"})
                    return
                result = store.decide_approval(
                    approval_id, action == "approve",
                    decided_by=user["email"],
                    reason=str(body.get("reason", "")))
                self._json(200, result)
            elif path.startswith("/api/runs/"):
                parts = path.strip("/").split("/")
                run_id, action = parts[2], parts[3]
                run = store.get_run(run_id)
                if not run or not self._owns_run(user, run):
                    self._json(404, {"error": "run not found"})
                    return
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
                if user["role"] != "admin":
                    self._json(403, {"error": "admin only"})
                    return
                mid = store.memory_set(
                    str(body.get("scope", "user")),
                    str(body.get("key", "")),
                    str(body.get("value", "")))
                self._json(201, {"id": mid})
            else:
                self._json(404, {"error": "not found"})

        def do_DELETE(self):
            if not self._origin_allowed():
                self._json(403, {"error": "request origin not allowed"})
                return
            path = urlparse(self.path).path
            if not self._require_admin():
                return
            if path.startswith("/api/memory/"):
                app.store.memory_delete(path.strip("/").split("/")[2])
                self._json(200, {"deleted": True})
            else:
                self._json(404, {"error": "not found"})

    return Handler


def _is_loopback_bind(host: str) -> bool:
    if host.strip().lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
        return address.is_loopback
    except ValueError:
        return False


def serve(host: str = "127.0.0.1", port: int = 8765,
          data_dir: str = "data") -> ThreadingHTTPServer:
    app = App(data_dir)
    if not _is_loopback_bind(host) and app.store.user_count() == 0:
        raise RuntimeError(
            "Refusing a non-loopback bind before admin setup. Set "
            "TEAM_ADMIN_EMAIL and TEAM_ADMIN_PASSWORD before starting "
            "the server, or bind to localhost for initial setup.")
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.app = app  # for tests
    return server


if __name__ == "__main__":
    host = os.environ.get("TEAM_HOST", "127.0.0.1")
    port = int(os.environ.get("TEAM_PORT", "8765"))
    data = os.environ.get("TEAM_DATA_DIR", "data")
    srv = serve(host, port, data)
    print(f"Ten Agent Team control room: http://{host}:{port}")
    print("For remote access, terminate TLS at a trusted reverse proxy "
          "and set TEAM_COOKIE_SECURE=1.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
