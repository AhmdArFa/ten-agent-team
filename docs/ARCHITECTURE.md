# Architecture

## Layers

1. **Control room** (`web/`): vanilla HTML, CSS, and JavaScript. Arabic RTL
   first, complete English second. Talks only to the HTTP API.
2. **Server** (`team/server.py`): ThreadingHTTPServer from the standard
   library. Serves the UI, the JSON API, and a server sent events stream.
   Binds to localhost by default. Optional access token.
3. **Workflows** (`team/workflows.py`): the generic goal run and the full
   acceptance scenario. Wires agents together through the orchestrator and
   direct agent calls where a strict sequence matters.
4. **Runtime** (`team/runtime.py`): run context with budget enforcement,
   sandbox execution with scrubbed environment, and the DAG orchestrator
   with parallel threads, retries, pause, and cancel.
5. **Agents** (`team/agents/`): ten modules grouped as brain, makers, and
   ops. Each declares an AgentContract and enforces its tool scope.
6. **Store** (`team/store.py`): SQLite for runs, tasks, artifacts,
   approvals, audit, ledger, events, and memory. Artifact files live on
   disk, versioned, with SHA-256 hashes and provenance.
7. **Providers** (`team/providers.py`): env configured OpenAI compatible
   endpoint first, local Ollama auto detection second, labelled template
   fallback last. Plans and quotas live in `team/plans.py`, accounts and
   sessions in `team/auth.py` plus the store.
8. **Integrations** (`team/mcp.py`, `team/research.py`,
   `team/quality.py`, `team/integrations.py`): an original MCP stdio
   JSON-RPC client and registry, a live research adapter (Agent-Reach
   when the operator installed and enabled it, else a read only MCP
   search tool, else abstention), design token and landing page UI
   quality checks, and admin integration status. External tools are
   detected and used only when configured; nothing is vendored.

## Relations

- A run owns tasks, artifacts, approvals, ledger entries, events, and
  audit records.
- A task belongs to one agent and depends on other tasks in the same run.
- An artifact is produced by one agent in one run and records its inputs
  and tools in provenance.
- An approval belongs to one run and binds to the SHA-256 hash of its
  exact payload.
- Ledger entries belong to one run and one agent. Totals are always
  recomputed from entries, so reconciliation is a real check.

## Data flow for one goal

Goal intake creates a run. The Project Manager writes the spec and task
graph. The orchestrator runs ready tasks in parallel. Agents write
artifacts and charge the ledger through the run context. Gated actions
create approvals and stop until decided. The Accountant reconciles. The
run finishes with a status, a summary, and a package manifest.

## Security model

- Localhost bind by default, optional access token, body size cap.
- Agent tool scopes enforced in code.
- Sandbox subprocesses: isolated directory, scrubbed environment, timeout,
  captured output.
- Secrets redacted before storage in audit, events, ledger detail, and
  memory. Model API keys live only in environment variables.
- Approval payloads are hash bound. Editing invalidates approval.
- MCP tools are classified read only or mutating; unknown tools count
  as mutating and need approval bound to the exact server, tool, and
  arguments. MCP server env secrets go only to that process and are
  redacted from errors, results, logs, and the admin panel.
- Live research is public sources only. LinkedIn, cookies, and logged
  in platform access are refused in code, and blocked domains are
  dropped from results.

## Decision records

- Standard library only for version one: portability and honesty over
  framework features. Contracts stay stable if frameworks arrive later.
- SQLite over a database server: one file, zero setup, right for local
  first. The store interface is the seam for a future swap.
- Directory isolation over git worktrees for Supervisor version one:
  simpler and testable everywhere. Worktrees are a roadmap item.
- Researched high star tools are adopted as patterns or optional
  external tools, never as copied code. n8n (restricted license) and
  context-mode (unclear license) are studied only. AutoGen is archived.
  CrewAI and LangGraph do not replace the in house engine. Hyperframes
  is detected and reported only until it can run as an optional
  external renderer without heavy dependencies.
- Captions are burned in through the ffmpeg subtitles filter when it is
  available, using a bare subtitle filename inside the sandbox workdir
  so Windows paths need no filtergraph escaping. The sidecar .srt is
  always kept, and an unsupported machine reports sidecar only with the
  reason in the job record.
