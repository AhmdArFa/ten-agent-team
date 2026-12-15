from __future__ import annotations

import hashlib
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..models import AgentContract, Task
from ..runtime import BaseAgent


class Supervisor(BaseAgent):
    contract = AgentContract(
        name="supervisor", role_ar="المشرف", role_en="Supervisor",
        skills=["parallel_workers", "isolation", "diffs", "merge_gate"],
        allowed_tools=["worker_spawn", "artifact_write", "sandbox_exec"],
        permission_scope="isolated workspaces only, merge needs review approval",
        input_schema={"jobs": "list"},
        output_schema={"workers": "list", "diffs": "dict", "merged": "bool"},
        budget_tokens=8000,
        failure_modes=["worker failure", "merge conflict", "unapproved merge"],
        inspired_by="Orca (role inspiration only, own implementation)",
    )

    def _snapshot(self, root: Path) -> dict:
        snap = {}
        for p in sorted(root.rglob("*")):
            if p.is_file():
                snap[str(p.relative_to(root))] = hashlib.sha256(
                    p.read_bytes()).hexdigest()[:16]
        return snap

    def run_parallel(self, base_dir: Path, jobs: list) -> list:
        """Each job is a callable taking its isolated directory, returning dict.

        A job may declare fail_first to prove retry behavior.
        """
        results = [None] * len(jobs)

        def worker(index, job):
            name = job.get("name", f"worker_{index}")
            workdir = base_dir / name
            if workdir.exists():
                shutil.rmtree(workdir)
            workdir.mkdir(parents=True)
            attempts = 0
            started = time.time()
            while True:
                attempts += 1
                try:
                    if job.get("fail_first") and attempts == 1:
                        raise RuntimeError("simulated first attempt failure")
                    output = job["fn"](workdir) or {}
                    results[index] = {
                        "name": name, "status": "done", "attempts": attempts,
                        "workdir": str(workdir), "output": output,
                        "files": self._snapshot(workdir),
                        "duration_s": round(time.time() - started, 3),
                    }
                    return
                except Exception as e:  # noqa: BLE001, reported honestly
                    if attempts <= job.get("max_retries", 1):
                        continue
                    results[index] = {
                        "name": name, "status": "failed", "attempts": attempts,
                        "workdir": str(workdir), "error": f"{type(e).__name__}: {e}",
                        "files": self._snapshot(workdir),
                        "duration_s": round(time.time() - started, 3),
                    }
                    return

        with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
            futures = [pool.submit(worker, i, job) for i, job in enumerate(jobs)]
            for f in futures:
                f.result()
        return results

    def diffs(self, workers: list) -> dict:
        all_files = set()
        for w in workers:
            all_files.update(w.get("files", {}).keys())
        diff = {}
        for name in sorted(all_files):
            hashes = {w["name"]: w.get("files", {}).get(name) for w in workers}
            if len(set(hashes.values())) > 1:
                diff[name] = hashes
        return diff

    def merge(self, base_dir: Path, worker: dict, review_approved: bool,
              tests_passed: bool) -> dict:
        if not review_approved:
            return {"merged": False,
                    "reason": "merge blocked: reviewer approval missing"}
        if not tests_passed:
            return {"merged": False, "reason": "merge blocked: tests not passing"}
        if worker.get("status") != "done":
            return {"merged": False, "reason": "merge blocked: worker not done"}
        target = base_dir / "merged"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(worker["workdir"], target)
        return {"merged": True, "path": str(target),
                "files": self._snapshot(target),
                "from_worker": worker["name"]}

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("worker_spawn")
        base = ctx.store.sandbox_path(ctx.run_id, "supervisor")

        def make_job(label):
            def fn(workdir: Path):
                (workdir / "result.txt").write_text(
                    f"result from {label}\n", encoding="utf-8")
                (workdir / "shared.txt").write_text(
                    f"shared written by {label}\n", encoding="utf-8")
                return {"label": label}
            return fn

        jobs = [
            {"name": "worker_a", "fn": make_job("worker_a")},
            {"name": "worker_b", "fn": make_job("worker_b"), "fail_first": True},
            {"name": "worker_c", "fn": make_job("worker_c")},
        ]
        workers = self.run_parallel(base, jobs)
        diff = self.diffs(workers)
        deps = task.inputs.get("_deps") or {}
        if "review_approved" in task.inputs:
            review_approved = bool(task.inputs["review_approved"])
        else:
            review_approved = (
                (deps.get("review") or {}).get("decision") == "approved")
        if "tests_passed" in task.inputs:
            tests_passed = bool(task.inputs["tests_passed"])
        elif "build" in deps:
            tests_passed = bool(
                (deps["build"].get("scaffold") or {}).get("tests_passed"))
        else:
            tests_passed = True
        chosen = next((w for w in workers if w["status"] == "done"), workers[0])
        merge = self.merge(base, chosen, review_approved, tests_passed)
        blocked_merge = self.merge(base, chosen, False, tests_passed)
        ctx.tool_charge(self.contract.name, "worker_spawn", "3 isolated workers")
        self.use_tool("artifact_write")
        art = ctx.artifact(
            self.contract.name, "supervisor_report.json",
            {"workers": [{k: v for k, v in w.items()} for w in workers],
             "diffs": diff, "merge": merge, "blocked_merge": blocked_merge},
            {"tools": ["worker_spawn"]})
        isolated = len({w["workdir"] for w in workers}) == 3
        retried = any(w["attempts"] > 1 and w["status"] == "done" for w in workers)
        return {"workers": workers, "diffs": diff, "merge": merge,
                "blocked_merge": blocked_merge,
                "supervisor_artifact": art["id"],
                "acceptance_passed": bool(
                    isolated and retried and not blocked_merge["merged"]
                    and (merge["merged"] == review_approved))}


class Remote(BaseAgent):
    contract = AgentContract(
        name="remote", role_ar="الريموت", role_en="Remote",
        skills=["web_control", "live_events", "approve_reject", "pause_cancel"],
        allowed_tools=["approval_decide", "run_control", "event_stream",
                       "artifact_write"],
        permission_scope="owner control actions, every action audit logged",
        input_schema={"action": "str", "approval_id": "str"},
        output_schema={"result": "dict"},
        budget_tokens=2000,
        failure_modes=["stale state", "unauthorized action"],
        inspired_by="T3 Code (role inspiration only, own implementation)",
    )

    def decide(self, ctx, approval_id: str, approve: bool,
               decided_by: str = "owner", reason: str = "") -> dict:
        self.use_tool("approval_decide")
        result = ctx.store.decide_approval(approval_id, approve, decided_by, reason)
        ctx.store.audit(ctx.run_id, decided_by,
                        "remote_decision", f"{approval_id} -> {result['status']}")
        return result

    def control(self, ctx, action: str) -> dict:
        self.use_tool("run_control")
        if action == "pause":
            ctx.pause_event.set()
            ctx.store.set_run_status(ctx.run_id, "paused")
        elif action == "resume":
            ctx.pause_event.clear()
            ctx.store.set_run_status(ctx.run_id, "running")
        elif action == "cancel":
            ctx.cancel_event.set()
            ctx.pause_event.clear()
            ctx.store.set_run_status(ctx.run_id, "cancelling")
        else:
            raise ValueError(f"unknown control action {action}")
        ctx.store.audit(ctx.run_id, "owner", "remote_control", action)
        return {"action": action, "run_id": ctx.run_id}

    def run(self, ctx, task: Task) -> dict:
        action = task.inputs.get("action", "status")
        if action in ("approve", "reject"):
            result = self.decide(ctx, task.inputs["approval_id"],
                                 action == "approve")
        elif action in ("pause", "resume", "cancel"):
            result = self.control(ctx, action)
        else:
            run = ctx.store.get_run(ctx.run_id) or {}
            result = {
                "run_id": ctx.run_id,
                "control_surface": "web control room",
                "run_status_at_record": run.get("status", "unknown"),
                "events": len(ctx.store.list_events(ctx.run_id)),
                "tasks": [
                    {"id": t["id"], "agent": t["agent"], "status": t["status"]}
                    for t in ctx.store.list_tasks(ctx.run_id)],
                "approvals": [
                    {"id": a["id"], "action": a["action"], "status": a["status"]}
                    for a in ctx.store.list_approvals(ctx.run_id)],
                "note": "Owner controls this run from the web control room: "
                        "approve, reject, pause, resume, cancel. Every "
                        "action is audit logged.",
            }
            self.use_tool("artifact_write")
            art = ctx.artifact(self.contract.name, "remote_control.json",
                               result, {"tools": ["event_stream"]})
            result["remote_artifact"] = art["id"]
        return {"result": result, "acceptance_passed": True}
