from __future__ import annotations

import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .mcp import MCPError, MCPRegistry
from .models import ApprovalRequired, BudgetExceeded, PermissionError_, Task, TaskStatus, now
from .providers import ProviderError, get_provider
from .research import live_research

# Environment keys that must never leak into sandbox subprocesses.
SECRET_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH", "CREDENTIAL")


def scrubbed_env() -> dict:
    return {
        k: v for k, v in os.environ.items()
        if not any(m in k.upper() for m in SECRET_ENV_MARKERS)
    }


def run_sandboxed(cmd: list, cwd: str | Path, timeout_s: float = 60.0) -> dict:
    """Run a command in a sandbox directory with scrubbed env and timeout."""
    # Absolute cwd, so relative path arguments can never be resolved
    # against a moving target. Callers should still pass absolute paths.
    cwd = Path(cwd).resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    started = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd), env=scrubbed_env(), timeout=timeout_s,
            capture_output=True, text=True,
        )
        return {
            "cmd": cmd, "returncode": proc.returncode,
            "stdout": proc.stdout[-8000:], "stderr": proc.stderr[-8000:],
            "duration_s": round(time.time() - started, 3), "timed_out": False,
        }
    except subprocess.TimeoutExpired as e:
        return {
            "cmd": cmd, "returncode": None,
            "stdout": (e.stdout or b"").decode(errors="replace")[-8000:]
            if isinstance(e.stdout, bytes) else (e.stdout or "")[-8000:],
            "stderr": "timeout", "duration_s": round(time.time() - started, 3),
            "timed_out": True,
        }
    except FileNotFoundError:
        return {
            "cmd": cmd, "returncode": None, "stdout": "",
            "stderr": f"executable not found: {cmd[0]}",
            "duration_s": round(time.time() - started, 3), "timed_out": False,
            "unavailable": True,
        }


class RunContext:
    """What an agent may touch during a run. Permission scopes enforced here."""

    def __init__(self, store, run_id: str, budget_tokens: int, provider=None):
        self.store = store
        self.run_id = run_id
        self.budget_tokens = budget_tokens
        self.provider = provider or get_provider()
        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()  # set means paused

    def check_budget(self, extra_tokens: int = 0):
        totals = self.store.ledger_totals(self.run_id)
        if totals["total_tokens"] + extra_tokens > self.budget_tokens:
            raise BudgetExceeded(
                f"budget exceeded: {totals['total_tokens']} + {extra_tokens} "
                f"> {self.budget_tokens} tokens"
            )
        return totals

    @property
    def model_status(self) -> dict:
        status = getattr(self.provider, "status", None)
        if callable(status):
            return status()
        return {"mode": "model" if getattr(self.provider, "is_real", False)
                else "template",
                "provider": getattr(self.provider, "name", "unknown"),
                "model": getattr(self.provider, "model", "unknown"),
                "source": getattr(self.provider, "source", "unknown"),
                "detail": ""}

    def model_call(self, agent: str, prompt: str, system: str = "") -> dict:
        self.check_budget()
        result = self.provider.complete(prompt, system)
        total = result["input_tokens"] + result["output_tokens"]
        cost = total / 1000.0 * getattr(self.provider, "cost_per_1k_tokens", 0.0)
        usage_kind = "estimate" if result.get("usage_estimated") else "reported"
        self.store.ledger_add(
            self.run_id, agent, "model", result["model"],
            result["input_tokens"], result["output_tokens"], cost,
            f"usage={usage_kind} source={self.model_status['source']}",
        )
        self.check_budget()
        return result

    def generate(self, agent: str, prompt: str, system: str = "",
                 fallback: str = "") -> dict:
        """Write language with the real model when one is connected.

        Returns {text, mode, model, provider, usage_estimated, error}.
        In template mode, or when a real model call fails, the caller's
        deterministic fallback text is returned with mode "template" so
        output is labelled honestly and never passed off as model work.
        Budget violations still raise: the hard stop is not optional.
        """
        if not getattr(self.provider, "is_real", False):
            # Record the template call in the ledger like any other, so
            # token accounting stays complete and reconciles.
            result = self.model_call(agent, prompt, system)
            return {"text": fallback, "mode": "template",
                    "model": result["model"], "provider": result["provider"],
                    "usage_estimated": True, "error": ""}
        try:
            result = self.model_call(agent, prompt, system)
        except BudgetExceeded:
            raise
        except Exception as e:  # noqa: BLE001, fall back honestly
            reason = str(e) if isinstance(e, ProviderError) \
                else f"{type(e).__name__}: {e}"
            self.store.ledger_add(
                self.run_id, agent, "model_error",
                getattr(self.provider, "model", "unknown"), 0, 0, 0.0,
                f"model call failed, template fallback used: {reason}"[:300])
            self.log(agent, f"Model call failed, template fallback used: {reason}")
            return {"text": fallback, "mode": "template",
                    "model": getattr(self.provider, "model", "unknown"),
                    "provider": getattr(self.provider, "name", "unknown"),
                    "usage_estimated": True, "error": reason}
        text = (result.get("text") or "").strip()
        if not text:
            self.log(agent, "Model returned empty text, template fallback used")
            return {"text": fallback, "mode": "template",
                    "model": result["model"], "provider": result["provider"],
                    "usage_estimated": bool(result.get("usage_estimated")),
                    "error": "model returned empty text"}
        return {"text": text, "mode": "model",
                "model": result["model"], "provider": result["provider"],
                "usage_estimated": bool(result.get("usage_estimated")),
                "error": ""}

    def tool_charge(self, agent: str, tool: str, detail: str = ""):
        self.store.ledger_add(self.run_id, agent, "tool", tool, 0, 0, 0.0, detail)

    @property
    def mcp(self) -> MCPRegistry:
        registry = getattr(self, "_mcp_registry", None)
        if registry is None:
            registry = MCPRegistry.from_env()
            self._mcp_registry = registry
        return registry

    def mcp_call(self, agent: str, server: str, tool: str,
                 arguments: dict | None = None,
                 approval_id: str | None = None) -> dict:
        """Call a configured MCP tool through permission and approval rules.

        Read only tools run directly. Mutating tools (including unknown
        tools, which are classified mutating) need an approval bound to
        the exact server, tool, and arguments payload. Arguments and
        configured secrets are never written to logs or the ledger.
        """
        arguments = arguments or {}
        cwd = self.store.sandbox_path(self.run_id, "mcp")
        mutating = self.mcp.tool_mutating(server, tool, cwd=cwd)
        if mutating:
            payload = {"server": server, "tool": tool,
                       "arguments": arguments}
            if not approval_id:
                raise ApprovalRequired(
                    f"mutating MCP tool '{tool}' on '{server}' refused: "
                    "no approval supplied")
            self.require_approval(approval_id, payload)
        try:
            result = self.mcp.call(server, tool, arguments, cwd=cwd)
        except MCPError as e:
            self.tool_charge(agent, f"mcp:{server}/{tool}", "failed")
            self.log(agent, f"MCP tool {server}/{tool} failed: {e}")
            raise
        self.tool_charge(
            agent, f"mcp:{server}/{tool}",
            "mutating, approved" if mutating else "read only")
        self.log(agent, f"MCP tool {server}/{tool} done "
                        f"({'mutating' if mutating else 'read only'})")
        return result

    def research_sources(self, agent: str, query: str) -> dict:
        """Live public sources, or an honest empty result for abstention."""
        cwd = self.store.sandbox_path(self.run_id, "research")
        result = live_research(query, registry=self.mcp, cwd=cwd)
        if result["sources"]:
            self.tool_charge(agent, f"research:{result['origin']}",
                             f"{len(result['sources'])} public sources")
            self.log(agent, f"Live research: {result['detail']}")
        else:
            self.log(agent, f"Live research unavailable: {result['detail']}")
        return result

    def artifact(self, agent: str, name: str, content, provenance=None) -> dict:
        prov = dict(provenance or {})
        prov["run_id"] = self.run_id
        return self.store.add_artifact(self.run_id, name, content, agent, prov)

    def require_approval(self, approval_id: str, payload: dict):
        if not self.store.check_approved(approval_id, payload):
            raise ApprovalRequired(
                f"action not approved or payload changed: {approval_id}"
            )

    def log(self, agent: str, message: str):
        self.store.event(self.run_id, agent, message)


class BaseAgent:
    contract = None  # AgentContract, set by subclass

    def use_tool(self, tool: str):
        if tool not in self.contract.allowed_tools:
            raise PermissionError_(
                f"{self.contract.name} may not use tool '{tool}'. "
                f"Allowed: {', '.join(self.contract.allowed_tools)}"
            )
        return tool

    def run(self, ctx: RunContext, task: Task) -> dict:
        raise NotImplementedError


class Orchestrator:
    """DAG executor: parallel independent tasks, retries, cancel, pause, budget."""

    def __init__(self, ctx: RunContext, agents: dict, max_workers: int = 4):
        self.ctx = ctx
        self.agents = agents
        self.max_workers = max_workers

    def validate(self, tasks: list) -> None:
        ids = {t.id for t in tasks}
        if len(ids) != len(tasks):
            raise ValueError("duplicate task ids")
        for t in tasks:
            for d in t.deps:
                if d not in ids:
                    raise ValueError(f"task {t.id} depends on unknown {d}")
            if t.agent not in self.agents:
                raise ValueError(f"task {t.id} has unknown agent {t.agent}")
        # cycle check by topological removal
        remaining = {t.id: set(t.deps) for t in tasks}
        progressed = True
        while remaining and progressed:
            progressed = False
            for tid in list(remaining):
                if not remaining[tid]:
                    del remaining[tid]
                    for deps in remaining.values():
                        deps.discard(tid)
                    progressed = True
        if remaining:
            raise ValueError(f"task graph has a cycle: {sorted(remaining)}")

    def _run_one(self, task: Task) -> Task:
        agent = self.agents[task.agent]
        while True:
            task.attempts += 1
            task.status = TaskStatus.RUNNING.value
            task.started_at = now()
            self.ctx.store.save_task(self.ctx.run_id, task)
            self.ctx.log(task.agent, f"Task started: {task.title} (attempt {task.attempts})")
            try:
                self.ctx.check_budget()
                output = agent.run(self.ctx, task) or {}
                if not isinstance(output, dict):
                    output = {"result": output}
                if output.get("acceptance_passed") is False:
                    raise RuntimeError(
                        f"acceptance check failed: {output.get('acceptance_detail', '')}"
                    )
                task.output = output
                task.status = TaskStatus.DONE.value
                task.error = ""
                task.finished_at = now()
                self.ctx.store.save_task(self.ctx.run_id, task)
                self.ctx.log(task.agent, f"Task done: {task.title}")
                return task
            except Exception as e:  # noqa: BLE001, recorded honestly
                task.error = f"{type(e).__name__}: {e}"
                if task.attempts <= task.max_retries and not self.ctx.cancel_event.is_set():
                    self.ctx.log(task.agent,
                                 f"Task failed, retrying: {task.title}: {task.error}")
                    time.sleep(min(0.2 * task.attempts, 1.0))
                    continue
                task.status = TaskStatus.FAILED.value
                task.finished_at = now()
                self.ctx.store.save_task(self.ctx.run_id, task)
                self.ctx.log(task.agent, f"Task failed: {task.title}: {task.error}")
                return task

    def execute(self, tasks: list) -> dict:
        self.validate(tasks)
        by_id = {t.id: t for t in tasks}
        for t in tasks:
            self.ctx.store.save_task(self.ctx.run_id, t)
        pending = set(by_id)
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {}
            while pending or futures:
                if self.ctx.cancel_event.is_set():
                    for tid in list(pending):
                        by_id[tid].status = TaskStatus.CANCELLED.value
                        self.ctx.store.save_task(self.ctx.run_id, by_id[tid])
                    pending.clear()
                    break
                while self.ctx.pause_event.is_set() and not self.ctx.cancel_event.is_set():
                    time.sleep(0.05)
                # block tasks whose dependency failed
                for tid in list(pending):
                    t = by_id[tid]
                    if any(by_id[d].status in (TaskStatus.FAILED.value,
                                               TaskStatus.CANCELLED.value,
                                               TaskStatus.BLOCKED.value)
                           for d in t.deps):
                        t.status = TaskStatus.BLOCKED.value
                        t.error = "dependency did not complete"
                        self.ctx.store.save_task(self.ctx.run_id, t)
                        pending.discard(tid)
                ready = [by_id[tid] for tid in list(pending)
                         if all(by_id[d].status == TaskStatus.DONE.value
                                for d in by_id[tid].deps)]
                for t in ready:
                    pending.discard(t.id)
                    # Dependency outputs travel with the task so downstream
                    # agents act on real results, not guesses.
                    t.inputs["_deps"] = {
                        d: by_id[d].output for d in t.deps}
                    futures[pool.submit(self._run_one, t)] = t
                if not futures:
                    if pending:
                        time.sleep(0.02)
                        continue
                    break
                done, _ = _wait_any(futures)
                for fut in done:
                    futures.pop(fut, None)
                    fut.result()
        summary = {
            "total": len(tasks),
            "done": sum(1 for t in tasks if t.status == TaskStatus.DONE.value),
            "failed": sum(1 for t in tasks if t.status == TaskStatus.FAILED.value),
            "blocked": sum(1 for t in tasks if t.status == TaskStatus.BLOCKED.value),
            "cancelled": sum(1 for t in tasks if t.status == TaskStatus.CANCELLED.value),
            "tasks": [t.to_dict() for t in tasks],
        }
        return summary


def _wait_any(futures: dict):
    from concurrent.futures import wait, FIRST_COMPLETED
    done, pending = wait(list(futures), timeout=0.2, return_when=FIRST_COMPLETED)
    return done, pending
