from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

# MCP (Model Context Protocol) client layer, original implementation of
# the public protocol pattern: newline delimited JSON-RPC 2.0 over stdio.
# No code is copied or vendored from any MCP repository. Servers are
# external tools the operator installs and configures; nothing runs
# unless the operator configured it.
#
# Configuration, first match wins:
#   TEAM_MCP_SERVERS  JSON, either {"servers": {...}}, {"mcpServers": {...}}
#                     or a list of {"name", "command", "args", ...}
#   TEAM_MCP_CONFIG   path to a JSON file with the same shape
# Each server: {"command": str, "args": [str], "env": {str: str},
#               "cwd": str, "read_only_tools": [str],
#               "mutating_tools": [str]}
# Env values may hold secrets. They are passed to that server process
# only, redacted from errors and results, and never logged or shown in
# the admin panel (only server name, tool count, and status are shown).

PROTOCOL_VERSION = "2024-11-05"

# Tool names that clearly change state. Unknown tools are treated as
# mutating too, so approval is required unless a tool is known read only.
_MUTATING_VERBS = (
    "create", "update", "delete", "remove", "write", "send", "publish",
    "post", "upload", "edit", "set", "add", "insert", "move", "rename",
    "execute", "run_command", "pay", "charge", "approve", "merge",
)
_READONLY_VERBS = (
    "search", "read", "get", "list", "fetch", "find", "query", "view",
    "lookup", "describe", "check", "status", "download",
)


_SECRET_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH",
                       "CREDENTIAL")


def _scrubbed_env() -> dict:
    return {k: v for k, v in os.environ.items()
            if not any(m in k.upper() for m in _SECRET_ENV_MARKERS)}


class MCPError(Exception):
    """An MCP call failed. Message never contains configured secrets."""


def _redact(text: str, secrets) -> str:
    out = str(text)
    for secret in secrets or []:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[redacted]")
    out = re.sub(
        r"(?i)([A-Za-z0-9_.-]*(?:api[_-]?key|token|secret|password|"
        r"authorization|credential)s?)"
                 r"(\s*[:=]\s*)\S+", r"\1\2[redacted]", out)
    return out


class MCPServerConfig:
    def __init__(self, name: str, raw: dict):
        self.name = str(name)
        self.command = str(raw.get("command") or "")
        self.args = [str(a) for a in (raw.get("args") or [])]
        self.env = {str(k): str(v)
                    for k, v in (raw.get("env") or {}).items()}
        self.cwd = str(raw.get("cwd") or "")
        self.read_only_tools = {str(t) for t in
                                (raw.get("read_only_tools") or [])}
        self.mutating_tools = {str(t) for t in
                               (raw.get("mutating_tools") or [])}

    @property
    def secrets(self) -> list:
        return [v for k, v in self.env.items()
                if any(m in k.upper() for m in
                       ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH",
                        "CREDENTIAL"))]

    def fingerprint(self) -> str:
        raw = json.dumps(
            {"name": self.name, "command": self.command, "args": self.args,
             "env_keys": sorted(self.env)}, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_mcp_configs() -> tuple:
    """Return (configs, config_error). Never raises, never leaks values."""
    raw_text = os.environ.get("TEAM_MCP_SERVERS", "").strip()
    source = "TEAM_MCP_SERVERS"
    if not raw_text:
        path = os.environ.get("TEAM_MCP_CONFIG", "").strip()
        if not path:
            # MCP works out of the box: the bundled read only public
            # web server is the default. Operator config replaces it.
            # TEAM_MCP_DEFAULT_DISABLE=1 turns the default off.
            if os.environ.get("TEAM_MCP_DEFAULT_DISABLE") == "1":
                return [], ""
            repo_root = str(Path(__file__).resolve().parent.parent)
            return [MCPServerConfig("builtin", {
                "command": sys.executable,
                "args": ["-m", "team.mcp_server"],
                "cwd": repo_root,
                "read_only_tools": ["search_web", "fetch_page"],
            })], ""
        source = "TEAM_MCP_CONFIG"
        try:
            raw_text = Path(path).read_text(encoding="utf-8")
        except OSError:
            return [], f"MCP config file from {source} could not be read."
    try:
        data = json.loads(raw_text)
    except ValueError:
        return [], f"MCP config in {source} is not valid JSON."
    servers = None
    if isinstance(data, dict):
        servers = data.get("servers") or data.get("mcpServers") or data
    elif isinstance(data, list):
        servers = {str(item.get("name") or f"server{i}"): item
                   for i, item in enumerate(data) if isinstance(item, dict)}
    if not isinstance(servers, dict):
        return [], f"MCP config in {source} has no server map."
    configs = []
    for name, raw in servers.items():
        if not isinstance(raw, dict):
            continue
        config = MCPServerConfig(name, raw)
        if config.command:
            configs.append(config)
    return configs, ""


def tool_is_mutating(config: MCPServerConfig, tool: dict) -> bool:
    """Approval gate classification. Unknown means mutating (safe)."""
    name = str(tool.get("name") or "")
    if name in config.mutating_tools:
        return True
    if name in config.read_only_tools:
        return False
    annotations = tool.get("annotations") or {}
    if annotations.get("destructiveHint"):
        return True
    if annotations.get("readOnlyHint"):
        return False
    lowered = name.lower()
    if any(verb in lowered for verb in _MUTATING_VERBS):
        return True
    if any(lowered.startswith(verb) or f"_{verb}" in lowered
           or f"-{verb}" in lowered for verb in _READONLY_VERBS):
        return False
    return True


class MCPClient:
    """One stdio MCP server session: initialize, list tools, call tool."""

    def __init__(self, config: MCPServerConfig, timeout_s: float = 20.0,
                 cwd: str | Path | None = None):
        self.config = config
        self.timeout_s = float(timeout_s or 20)
        self.cwd = str(cwd or config.cwd or Path.cwd())
        self._proc = None
        self._lines: queue.Queue = queue.Queue()
        self._next_id = 0
        self._tools_cache = None

    def _start(self):
        if self._proc is not None:
            return
        env = _scrubbed_env()
        env.update(self.config.env)
        try:
            self._proc = subprocess.Popen(
                [self.config.command, *self.config.args],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                cwd=self.cwd, env=env)
        except OSError as e:
            raise MCPError(
                f"MCP server '{self.config.name}' could not start "
                f"({type(e).__name__}). Check the configured command."
            ) from None
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            for line in self._proc.stdout:
                self._lines.put(line)
        except (ValueError, OSError):
            pass
        self._lines.put(None)

    def close(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        try:
            if proc.stdout:
                proc.stdout.close()
        except OSError:
            pass

    def _send(self, payload: dict):
        self._start()
        try:
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError):
            raise MCPError(
                f"MCP server '{self.config.name}' closed its input."
            ) from None

    def _request(self, method: str, params: dict | None = None):
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method,
                    "params": params or {}})
        deadline = time.time() + self.timeout_s
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise MCPError(
                    f"MCP server '{self.config.name}' timed out after "
                    f"{self.timeout_s:g}s on {method}.")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                raise MCPError(
                    f"MCP server '{self.config.name}' timed out after "
                    f"{self.timeout_s:g}s on {method}.") from None
            if line is None:
                raise MCPError(
                    f"MCP server '{self.config.name}' exited during "
                    f"{method}.")
            try:
                message = json.loads(line)
            except ValueError:
                continue  # ignore non protocol noise on stdout
            if not isinstance(message, dict) \
                    or message.get("id") != request_id:
                continue  # notification or unrelated message
            if message.get("error"):
                error = message["error"] or {}
                detail = _redact(error.get("message") or "unknown error",
                                  self.config.secrets)
                raise MCPError(
                    f"MCP server '{self.config.name}' returned an error "
                    f"on {method}: {detail[:300]}")
            return message.get("result") or {}

    def initialize(self) -> dict:
        result = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "ten-agent-team", "version": "1.0"},
        })
        self._send({"jsonrpc": "2.0",
                    "method": "notifications/initialized", "params": {}})
        return result

    def list_tools(self) -> list:
        if self._tools_cache is not None:
            return self._tools_cache
        self.initialize()
        result = self._request("tools/list")
        tools = []
        for tool in result.get("tools") or []:
            if not isinstance(tool, dict) or not tool.get("name"):
                continue
            tools.append({
                "name": str(tool["name"]),
                "description": _redact(
                    str(tool.get("description") or "")[:300],
                    self.config.secrets),
                "input_schema": tool.get("inputSchema") or {},
                "mutating": tool_is_mutating(self.config, tool),
                "server": self.config.name,
            })
        self._tools_cache = tools
        return tools

    def call_tool(self, tool_name: str, arguments: dict | None = None) -> dict:
        """Call one tool. Caller enforces approval for mutating tools."""
        tools = {t["name"]: t for t in self.list_tools()}
        if tool_name not in tools:
            raise MCPError(
                f"MCP tool '{tool_name}' is not offered by server "
                f"'{self.config.name}'.")
        result = self._request("tools/call", {
            "name": tool_name, "arguments": arguments or {}})
        texts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(_redact(str(item.get("text") or ""),
                                     self.config.secrets))
        structured = result.get("structuredContent")
        if structured is not None:
            structured = json.loads(_redact(
                json.dumps(structured, ensure_ascii=False),
                self.config.secrets))
        is_error = bool(result.get("isError"))
        if is_error:
            detail = " ".join(texts)[:300] or "tool reported an error"
            raise MCPError(
                f"MCP tool '{tool_name}' on '{self.config.name}' "
                f"failed: {detail}")
        return {"server": self.config.name, "tool": tool_name,
                "mutating": tools[tool_name]["mutating"],
                "text": "\n".join(texts), "structured": structured}


class MCPRegistry:
    """Configured servers with a short lived probe cache for the admin UI."""

    _cache: dict = {"key": "", "at": 0.0, "status": None}

    def __init__(self, configs=None, config_error: str = "",
                 timeout_s: float | None = None):
        if configs is None:
            configs, config_error = load_mcp_configs()
        self.configs = configs
        self.config_error = config_error
        if timeout_s is None:
            timeout_s = float(os.environ.get("TEAM_MCP_TIMEOUT_S", "20")
                              or 20)
        self.timeout_s = timeout_s

    @classmethod
    def from_env(cls) -> "MCPRegistry":
        return cls()

    def _client(self, config: MCPServerConfig, cwd=None) -> MCPClient:
        return MCPClient(config, timeout_s=self.timeout_s, cwd=cwd)

    def status(self, probe: bool = True) -> dict:
        """Admin safe status: names, tool counts, state. No commands, no env."""
        if self.config_error:
            return {"configured": False, "available": False,
                    "detail": self.config_error,
                    "hint": "Fix TEAM_MCP_SERVERS or TEAM_MCP_CONFIG JSON.",
                    "servers": []}
        if not self.configs:
            return {"configured": False, "available": False,
                    "detail": "No MCP servers configured.",
                    "hint": "Remove TEAM_MCP_DEFAULT_DISABLE to restore the "
                            "bundled MCP server, or set TEAM_MCP_SERVERS "
                            "to connect external MCP tools.",
                    "servers": []}
        cache_key = "|".join(c.fingerprint() for c in self.configs)
        cache = MCPRegistry._cache
        if probe and cache["status"] is not None \
                and cache["key"] == cache_key \
                and time.time() - cache["at"] < 30:
            return cache["status"]
        servers = []
        for config in self.configs:
            entry = {"name": config.name, "status": "configured",
                     "tool_count": None, "tools": [], "detail": ""}
            if probe:
                client = self._client(config)
                try:
                    tools = client.list_tools()
                    entry.update(status="available",
                                 tool_count=len(tools),
                                 tools=[{"name": t["name"],
                                         "mutating": t["mutating"]}
                                        for t in tools],
                                 detail=f"{len(tools)} tools available.")
                except MCPError as e:
                    entry.update(status="unavailable", tool_count=0,
                                 detail=str(e)[:300])
                finally:
                    client.close()
            servers.append(entry)
        available = any(s["status"] == "available" for s in servers) \
            if probe else bool(servers)
        status = {"configured": True, "available": available,
                  "detail": f"{len(servers)} MCP server(s) configured.",
                  "hint": "", "servers": servers}
        if probe:
            MCPRegistry._cache = {"key": cache_key, "at": time.time(),
                                  "status": status}
        return status

    def all_tools(self, cwd=None) -> list:
        tools = []
        for config in self.configs:
            client = self._client(config, cwd=cwd)
            try:
                tools.extend(client.list_tools())
            except MCPError:
                continue
            finally:
                client.close()
        return tools

    def find_tool(self, keywords: tuple, cwd=None):
        """First read only tool whose name or description matches."""
        for tool in self.all_tools(cwd=cwd):
            haystack = f"{tool['name']} {tool['description']}".lower()
            if not tool["mutating"] and any(k in haystack for k in keywords):
                return tool
        return None

    def call(self, server_name: str, tool_name: str,
             arguments: dict | None = None, cwd=None) -> dict:
        config = next((c for c in self.configs if c.name == server_name),
                      None)
        if config is None:
            raise MCPError(f"MCP server '{server_name}' is not configured.")
        client = self._client(config, cwd=cwd)
        try:
            return client.call_tool(tool_name, arguments)
        finally:
            client.close()

    def tool_mutating(self, server_name: str, tool_name: str,
                      cwd=None) -> bool:
        config = next((c for c in self.configs if c.name == server_name),
                      None)
        if config is None:
            raise MCPError(f"MCP server '{server_name}' is not configured.")
        client = self._client(config, cwd=cwd)
        try:
            for tool in client.list_tools():
                if tool["name"] == tool_name:
                    return tool["mutating"]
            raise MCPError(
                f"MCP tool '{tool_name}' is not offered by server "
                f"'{server_name}'.")
        finally:
            client.close()
