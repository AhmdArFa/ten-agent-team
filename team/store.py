from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from pathlib import Path

from .models import new_id, now, payload_hash

SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]\s*\S+"),
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
]


def redact(text: str) -> str:
    out = text or ""
    for pat in SECRET_PATTERNS:
        out = pat.sub(lambda m: m.group(0).split("=")[0].split(":")[0] + "=[redacted]", out)
    return out


class Store:
    """SQLite state plus on-disk versioned artifacts with provenance."""

    @staticmethod
    def _restrict_permissions(path: Path, mode: int):
        if os.name == "posix":
            os.chmod(path, mode)

    def __init__(self, root: str | Path):
        # Resolve to an absolute path. The server default data dir is the
        # relative "data", and sandbox subprocesses run with cwd set to a
        # workdir under this root. Relative paths passed to those
        # subprocesses would then resolve against the workdir instead of
        # the server directory and point at nested paths that do not exist
        # (this broke the ffmpeg video export on Windows).
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._restrict_permissions(self.root, 0o700)
        self.artifacts_dir = self.root / "artifacts"
        self.sandbox_dir = self.root / "sandbox"
        self.artifacts_dir.mkdir(exist_ok=True, mode=0o700)
        self.sandbox_dir.mkdir(exist_ok=True, mode=0o700)
        self._restrict_permissions(self.artifacts_dir, 0o700)
        self._restrict_permissions(self.sandbox_dir, 0o700)
        self.db_path = self.root / "team.db"
        if os.name == "posix":
            fd = os.open(self.db_path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
            self._restrict_permissions(self.db_path, 0o600)
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._lock, self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs(
                    id TEXT PRIMARY KEY, goal TEXT, status TEXT, budget_tokens INTEGER,
                    created_at REAL, finished_at REAL, summary TEXT);
                CREATE TABLE IF NOT EXISTS tasks(
                    id TEXT, run_id TEXT, title TEXT, agent TEXT, deps TEXT, status TEXT,
                    attempts INTEGER, output TEXT, error TEXT,
                    PRIMARY KEY(run_id, id));
                CREATE TABLE IF NOT EXISTS artifacts(
                    id TEXT PRIMARY KEY, run_id TEXT, name TEXT, version INTEGER,
                    agent TEXT, path TEXT, sha256 TEXT, provenance TEXT, created_at REAL);
                CREATE TABLE IF NOT EXISTS approvals(
                    id TEXT PRIMARY KEY, run_id TEXT, action TEXT, payload TEXT,
                    payload_hash TEXT, status TEXT, decided_by TEXT, reason TEXT,
                    created_at REAL, decided_at REAL);
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, actor TEXT,
                    event TEXT, detail TEXT, created_at REAL);
                CREATE TABLE IF NOT EXISTS ledger(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, agent TEXT,
                    kind TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
                    cost REAL, detail TEXT, created_at REAL);
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, kind TEXT,
                    message TEXT, created_at REAL);
                CREATE TABLE IF NOT EXISTS memory(
                    id TEXT PRIMARY KEY, scope TEXT, key TEXT, value TEXT, created_at REAL);
                CREATE TABLE IF NOT EXISTS users(
                    id TEXT PRIMARY KEY, email TEXT UNIQUE, name TEXT,
                    password_hash TEXT, role TEXT, plan_code TEXT,
                    active INTEGER, created_at REAL);
                CREATE TABLE IF NOT EXISTS sessions(
                    token_hash TEXT PRIMARY KEY, user_id TEXT,
                    created_at REAL, expires_at REAL);
                CREATE TABLE IF NOT EXISTS plans(
                    code TEXT PRIMARY KEY, name_ar TEXT, name_en TEXT,
                    price_egp REAL, runs_per_month INTEGER,
                    token_budget_per_run INTEGER, retention_days INTEGER,
                    features TEXT);
                """
            )
            cols = [r["name"] for r in
                    c.execute("PRAGMA table_info(runs)").fetchall()]
            if "user_id" not in cols:
                c.execute("ALTER TABLE runs ADD COLUMN user_id TEXT")
        self._seed_plans()

    def _seed_plans(self):
        from .plans import DEFAULT_PLANS
        with self._lock, self._conn() as c:
            for plan in DEFAULT_PLANS:
                c.execute(
                    "INSERT OR IGNORE INTO plans VALUES (?,?,?,?,?,?,?,?)",
                    (plan["code"], plan["name_ar"], plan["name_en"],
                     plan["price_egp"], plan["runs_per_month"],
                     plan["token_budget_per_run"], plan["retention_days"],
                     json.dumps(plan["features"])))

    # runs
    def create_run(self, goal: str, budget_tokens: int = 200000,
                   user_id: str | None = None) -> str:
        run_id = new_id("run")
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO runs(id,goal,status,budget_tokens,created_at,"
                "finished_at,summary,user_id) VALUES (?,?,?,?,?,?,?,?)",
                (run_id, goal, "running", budget_tokens, now(), 0, "",
                 user_id),
            )
        self.audit(run_id, "system", "run_created", goal[:200])
        self.event(run_id, "run", f"Run created: {goal[:120]}")
        return run_id

    def finish_run(self, run_id: str, status: str, summary: dict):
        with self._lock, self._conn() as c:
            c.execute(
                "UPDATE runs SET status=?, finished_at=?, summary=? WHERE id=?",
                (status, now(), json.dumps(summary, ensure_ascii=False), run_id),
            )
        self.event(run_id, "run", f"Run {status}")

    def set_run_status(self, run_id: str, status: str):
        with self._lock, self._conn() as c:
            c.execute("UPDATE runs SET status=? WHERE id=?", (status, run_id))
        self.event(run_id, "run", f"Run status: {status}")

    def get_run(self, run_id: str):
        with self._conn() as c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["summary"] = json.loads(d["summary"]) if d["summary"] else {}
        return d

    def list_runs(self, limit: int = 50, user_id: str | None = None):
        with self._conn() as c:
            if user_id:
                rows = c.execute(
                    "SELECT * FROM runs WHERE user_id=? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit)).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?",
                    (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["summary"] = json.loads(d["summary"]) if d["summary"] else {}
            out.append(d)
        return out

    # tasks
    def save_task(self, run_id: str, task):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO tasks VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    task.id, run_id, task.title, task.agent,
                    json.dumps(task.deps), task.status, task.attempts,
                    json.dumps(task.output, ensure_ascii=False, default=str),
                    task.error,
                ),
            )

    def list_tasks(self, run_id: str):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM tasks WHERE run_id=? ORDER BY rowid", (run_id,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["deps"] = json.loads(d["deps"])
            d["output"] = json.loads(d["output"]) if d["output"] else {}
            out.append(d)
        return out

    # artifacts
    def add_artifact(self, run_id: str, name: str, content, agent: str,
                     provenance: dict | None = None) -> dict:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)
        run_dir = self.artifacts_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._restrict_permissions(run_dir, 0o700)
        with self._conn() as c:
            row = c.execute(
                "SELECT MAX(version) v FROM artifacts WHERE run_id=? AND name=?",
                (run_id, name),
            ).fetchone()
        version = (row["v"] or 0) + 1
        path = run_dir / f"{safe}.v{version}"
        if isinstance(content, bytes):
            path.write_bytes(content)
            raw = content
        else:
            text = content if isinstance(content, str) else json.dumps(
                content, ensure_ascii=False, indent=2)
            path.write_text(text, encoding="utf-8")
            raw = text.encode("utf-8")
        sha = hashlib.sha256(raw).hexdigest()
        art_id = new_id("art")
        prov = dict(provenance or {})
        prov.setdefault("agent", agent)
        prov.setdefault("created_at", now())
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?)",
                (art_id, run_id, name, version, agent, str(path), sha,
                 json.dumps(prov, ensure_ascii=False, default=str), now()),
            )
        self.event(run_id, "artifact", f"{agent} produced {name} v{version}")
        return {"id": art_id, "name": name, "version": version, "agent": agent,
                "path": str(path), "sha256": sha, "provenance": prov}

    def list_artifacts(self, run_id: str):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM artifacts WHERE run_id=? ORDER BY created_at", (run_id,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["provenance"] = json.loads(d["provenance"])
            p = Path(d["path"])
            d["size"] = p.stat().st_size if p.exists() else 0
            d["view_url"] = f"/api/artifacts/{d['id']}/view"
            d["download_url"] = f"/api/artifacts/{d['id']}/download"
            out.append(d)
        return out

    def artifact_file(self, artifact_id: str):
        """Artifact row plus its on-disk path, for view and download."""
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["provenance"] = json.loads(d["provenance"])
        p = Path(d["path"])
        d["exists"] = p.exists()
        d["size"] = p.stat().st_size if p.exists() else 0
        return d

    def run_output_dir(self, run_id: str) -> str:
        return str(self.artifacts_dir / run_id)

    def read_artifact(self, artifact_id: str):
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["provenance"] = json.loads(d["provenance"])
        p = Path(d["path"])
        d["content"] = p.read_text(encoding="utf-8", errors="replace")[:200000] \
            if p.exists() else ""
        return d

    # approvals
    def create_approval(self, run_id: str, action: str, payload: dict) -> dict:
        appr_id = new_id("appr")
        ph = payload_hash(payload)
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?)",
                (appr_id, run_id, action,
                 json.dumps(payload, ensure_ascii=False, default=str), ph,
                 "pending", "", "", now(), 0),
            )
        self.audit(run_id, "system", "approval_requested", f"{action} {appr_id}")
        self.event(run_id, "approval", f"Approval requested: {action}")
        return {"id": appr_id, "action": action, "payload": payload,
                "payload_hash": ph, "status": "pending"}

    def decide_approval(self, approval_id: str, approve: bool,
                        decided_by: str = "owner", reason: str = "") -> dict:
        status = "approved" if approve else "rejected"
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if not row:
                raise KeyError(f"unknown approval {approval_id}")
            if row["status"] != "pending":
                raise ValueError(f"approval already {row['status']}")
            c.execute(
                "UPDATE approvals SET status=?, decided_by=?, reason=?, decided_at=? WHERE id=?",
                (status, decided_by, reason, now(), approval_id),
            )
            run_id, action = row["run_id"], row["action"]
        self.audit(run_id, decided_by, f"approval_{status}", f"{action} {approval_id}")
        self.event(run_id, "approval", f"{action}: {status}")
        return {"id": approval_id, "status": status, "action": action}

    def get_approval(self, approval_id: str):
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d["payload"])
        return d

    def list_approvals(self, run_id: str | None = None):
        with self._conn() as c:
            if run_id:
                rows = c.execute(
                    "SELECT * FROM approvals WHERE run_id=? ORDER BY created_at",
                    (run_id,)).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM approvals ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out

    def check_approved(self, approval_id: str, payload: dict) -> bool:
        """Exact action approval. Editing the payload invalidates approval."""
        appr = self.get_approval(approval_id)
        if not appr:
            return False
        return appr["status"] == "approved" and appr["payload_hash"] == payload_hash(payload)

    # ledger, audit, events, memory
    def ledger_add(self, run_id, agent, kind, model, in_tok, out_tok, cost, detail=""):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO ledger(run_id,agent,kind,model,input_tokens,output_tokens,cost,detail,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, agent, kind, model, int(in_tok), int(out_tok),
                 float(cost), redact(detail)[:500], now()),
            )

    def ledger_rows(self, run_id: str):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM ledger WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
        return [dict(r) for r in rows]

    def ledger_totals(self, run_id: str) -> dict:
        rows = self.ledger_rows(run_id)
        return {
            "entries": len(rows),
            "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows),
            "total_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in rows),
            "cost": round(sum(r["cost"] for r in rows), 6),
        }

    def audit(self, run_id, actor, event, detail=""):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO audit(run_id,actor,event,detail,created_at) VALUES (?,?,?,?,?)",
                (run_id, actor, event, redact(str(detail))[:1000], now()),
            )

    def list_audit(self, run_id: str, limit: int = 200):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM audit WHERE run_id=? ORDER BY id DESC LIMIT ?",
                (run_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def event(self, run_id, kind, message):
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO events(run_id,kind,message,created_at) VALUES (?,?,?,?)",
                (run_id, kind, redact(str(message))[:1000], now()),
            )

    def list_events(self, run_id: str, after_id: int = 0):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM events WHERE run_id=? AND id>? ORDER BY id",
                (run_id, after_id)).fetchall()
        return [dict(r) for r in rows]

    def memory_set(self, scope: str, key: str, value: str):
        mid = new_id("mem")
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM memory WHERE scope=? AND key=?", (scope, key))
            c.execute("INSERT INTO memory VALUES (?,?,?,?,?)",
                      (mid, scope, key, redact(value), now()))
        return mid

    def memory_list(self, scope: str | None = None):
        with self._conn() as c:
            if scope:
                rows = c.execute(
                    "SELECT * FROM memory WHERE scope=? ORDER BY created_at",
                    (scope,)).fetchall()
            else:
                rows = c.execute(
                    "SELECT * FROM memory ORDER BY created_at DESC LIMIT 200").fetchall()
        return [dict(r) for r in rows]

    def memory_delete(self, memory_id: str):
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM memory WHERE id=?", (memory_id,))

    def sandbox_path(self, run_id: str, name: str) -> Path:
        run_dir = self.sandbox_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._restrict_permissions(run_dir, 0o700)
        p = run_dir / re.sub(r"[^A-Za-z0-9._-]+", "_", name)
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._restrict_permissions(p, 0o700)
        return p

    # accounts, sessions, plans
    @staticmethod
    def _public_user(row) -> dict | None:
        if not row:
            return None
        d = dict(row)
        d.pop("password_hash", None)
        d["active"] = bool(d.get("active"))
        return d

    def user_count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]

    def create_user(self, email: str, name: str, password_hash: str,
                    role: str = "user", plan_code: str = "free") -> dict:
        user_id = new_id("user")
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)",
                (user_id, email.strip().lower(), name, password_hash,
                 role, plan_code, 1, now()))
        return self.get_user(user_id)

    def create_first_admin_if_empty(self, email: str, name: str,
                                    password_hash: str) -> dict | None:
        """Atomically create the first admin; return None if setup already ran."""
        user_id = new_id("user")
        with self._lock, self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            count = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            if count:
                return None
            c.execute(
                "INSERT INTO users VALUES (?,?,?,?,?,?,?,?)",
                (user_id, email.strip().lower(), name, password_hash,
                 "admin", "platinum", 1, now()))
        return self.get_user(user_id)

    def get_user(self, user_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM users WHERE id=?",
                            (user_id,)).fetchone()
        return self._public_user(row)

    def get_user_by_email(self, email: str, with_hash: bool = False):
        with self._conn() as c:
            row = c.execute("SELECT * FROM users WHERE email=?",
                            (email.strip().lower(),)).fetchone()
        if not row:
            return None
        if with_hash:
            return dict(row)
        return self._public_user(row)

    def list_users(self) -> list:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM users ORDER BY created_at").fetchall()
        return [self._public_user(r) for r in rows]

    def set_user_plan(self, user_id: str, plan_code: str) -> dict | None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE users SET plan_code=? WHERE id=?",
                      (plan_code, user_id))
        return self.get_user(user_id)

    def create_session(self, user_id: str, token_hash: str,
                       expires_at: float):
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                      (token_hash, user_id, now(), expires_at))

    def user_for_session(self, token_hash: str) -> dict | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
                (token_hash, now())).fetchone()
        return self._public_user(row)

    def delete_session(self, token_hash: str):
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?",
                      (token_hash,))

    @staticmethod
    def _plan_dict(row) -> dict:
        d = dict(row)
        d["features"] = json.loads(d["features"] or "{}")
        return d

    def list_plans(self) -> list:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM plans ORDER BY price_egp").fetchall()
        return [self._plan_dict(r) for r in rows]

    def get_plan(self, code: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM plans WHERE code=?",
                            (code,)).fetchone()
        return self._plan_dict(row) if row else None

    def update_plan(self, code: str, fields: dict) -> dict | None:
        allowed = {"name_ar", "name_en", "price_egp", "runs_per_month",
                   "token_budget_per_run", "retention_days", "features"}
        sets, values = [], []
        for key, value in (fields or {}).items():
            if key not in allowed:
                continue
            if key == "features":
                value = json.dumps(value)
            sets.append(f"{key}=?")
            values.append(value)
        if sets:
            with self._lock, self._conn() as c:
                c.execute(f"UPDATE plans SET {', '.join(sets)} WHERE code=?",
                          (*values, code))
        return self.get_plan(code)

    def usage_this_period(self, user_id: str) -> dict:
        """Runs and tokens for the current calendar month, from records."""
        import datetime
        start = datetime.datetime.now().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self._conn() as c:
            runs = c.execute(
                "SELECT COUNT(*) n FROM runs WHERE user_id=? "
                "AND created_at>=?", (user_id, start)).fetchone()["n"]
            row = c.execute(
                "SELECT COALESCE(SUM(l.input_tokens+l.output_tokens),0) tok, "
                "COALESCE(SUM(l.cost),0) cost FROM ledger l "
                "JOIN runs r ON r.id=l.run_id "
                "WHERE r.user_id=? AND r.created_at>=?",
                (user_id, start)).fetchone()
        return {"runs": runs, "tokens": int(row["tok"]),
                "cost": round(float(row["cost"]), 6),
                "period": datetime.datetime.now().strftime("%Y-%m")}

    def admin_overview(self) -> dict:
        import datetime
        start = datetime.datetime.now().replace(
            day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        plans = {p["code"]: p for p in self.list_plans()}
        users = self.list_users()
        # Paid means assigned to a paid plan, admin included. The
        # revenue figure is an estimate from assigned plan prices,
        # never collected money, and uses the same user set.
        paid = [u for u in users if u["active"]
                and plans.get(u["plan_code"], {}).get("price_egp", 0) > 0]
        revenue = sum(plans[u["plan_code"]]["price_egp"] for u in paid)
        with self._conn() as c:
            # Same source as account usage: runs created this month
            # joined to their ledger rows. Headline totals cover
            # user owned runs so they reconcile with account pages;
            # system runs are reported separately, never mixed in.
            runs_month = c.execute(
                "SELECT COUNT(*) n FROM runs WHERE created_at>=? "
                "AND user_id IS NOT NULL", (start,)).fetchone()["n"]
            system_runs = c.execute(
                "SELECT COUNT(*) n FROM runs WHERE created_at>=? "
                "AND user_id IS NULL", (start,)).fetchone()["n"]
            row = c.execute(
                "SELECT COALESCE(SUM(l.input_tokens+l.output_tokens),0) tok, "
                "COALESCE(SUM(l.cost),0) cost FROM ledger l "
                "JOIN runs r ON r.id=l.run_id "
                "WHERE r.created_at>=? AND r.user_id IS NOT NULL",
                (start,)).fetchone()
            system_row = c.execute(
                "SELECT COALESCE(SUM(l.input_tokens+l.output_tokens),0) tok "
                "FROM ledger l JOIN runs r ON r.id=l.run_id "
                "WHERE r.created_at>=? AND r.user_id IS NULL",
                (start,)).fetchone()
            run_rows = c.execute(
                "SELECT r.id, r.status, r.created_at, r.user_id, "
                "u.email, u.plan_code FROM runs r "
                "LEFT JOIN users u ON u.id=r.user_id "
                "ORDER BY r.created_at DESC LIMIT 50").fetchall()
        runs = []
        for r in run_rows:
            totals = self.ledger_totals(r["id"])
            runs.append({
                "id": r["id"], "status": r["status"],
                "created_at": r["created_at"], "user_email": r["email"],
                "plan_code": r["plan_code"],
                "tokens": totals["total_tokens"], "cost": totals["cost"],
            })
        return {
            "users": len(users),
            "paid_users": len(paid),
            "paid_users_definition": (
                "Active users assigned to a paid plan, admin included."),
            "revenue_estimate_egp": revenue,
            "revenue_estimate_note": (
                "Estimate from assigned paid plan prices. No payment "
                "is collected by this system yet."),
            "runs_this_month": runs_month,
            "tokens_this_month": int(row["tok"]),
            "model_cost_this_month": round(float(row["cost"]), 6),
            "system_runs_this_month": system_runs,
            "system_tokens_this_month": int(system_row["tok"]),
            "usage_source": (
                "User owned runs created this month joined to ledger, "
                "same source as account usage. System runs separate."),
            "recent_runs": runs,
        }
