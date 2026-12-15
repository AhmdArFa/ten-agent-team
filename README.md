# Ten Agent Team

A standalone multi agent system. You give one goal, and a team of ten
specialized agents plans it, researches it, designs it, builds it, reviews
it, runs tools for it, controls cost and context, supervises parallel work,
and lets you talk to the team from a simple chat page in Arabic (RTL) and
English, by typing or by voice.

Built with Python 3.12 standard library only, plus vanilla HTML, CSS, and
JavaScript. No pip installs. No build step. One command to run.

> Status: first complete working version. The acceptance scenario runs end
> to end with a deterministic mock model provider, no network and no API
> key. A real model can be connected through any OpenAI compatible
> endpoint. See [Honest limitations](#honest-limitations).

## Quick start

```bash
git clone https://github.com/AhmdArFa/ten-agent-team.git
cd ten-agent-team
python3 run.py
```

On Windows PowerShell, use `py run.py` instead of `python3 run.py` if
`python3` is not on your PATH. To update an existing clone: stop the
server with Ctrl+C, run `git pull`, then start it again.

Open http://127.0.0.1:8765 in your browser. The chat starts in Arabic
with full RTL, and one button switches it to English. Type your goal or
press the speak button, send, and the result cards come back in the chat.

Run the full acceptance scenario from the command line:

```bash
python3 run.py acceptance
```

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```

Optional Docker:

```bash
docker compose up --build
```

## The ten agents

Each agent is a first class module with a declared contract: skills,
allowed tools, permission scope, input and output schemas, budget, and
failure modes. No agent can call a tool outside its declared scope. The
roles were inspired by popular open source agent tools, but every
implementation here is original. No code was copied from those projects.

| # | Agent | Arabic | What it does |
|---|-------|--------|--------------|
| 1 | Designer | المصمم | Creates DESIGN.md design systems, design tokens in JSON and CSS variables, component specifications, and screenshot critiques against the tokens. |
| 2 | Video Editor | المونتير | Real ffmpeg jobs: probe, trim, vertical resize and crop, captions burned into the video when the ffmpeg subtitles filter is available (sidecar .srt kept too, honest fallback otherwise), export presets. Reports unavailable honestly if ffmpeg is missing. |
| 3 | 3D Artist | فنان 3D | Turns a brief into a Blender Python scene script and an asset manifest, then renders through a Blender adapter when Blender is installed. Reports unavailable honestly otherwise. |
| 4 | Researcher | الباحث | Cited research briefs. Every claim carries a source, date, and citation. Abstains when evidence is missing and flags unsupported claims. |
| 5 | Project Manager | مدير المشروع | Intake questions, specification, task graph with dependencies and acceptance criteria, and a retrospective at the end of a run. |
| 6 | Reviewer | المراجع | Line level annotations with severity, automated checks first, approve or request changes. Approval binds to the exact reviewed version. |
| 7 | Accountant | المحاسب | Token and cost budgets with hard stops, context packs with a drop report, and a deterministic ledger that reconciles with recorded calls. |
| 8 | Hands | الإيدين | Sandbox execution: scaffolds projects, runs builds and tests, generates typed CLI wrappers from OpenAPI documents, and refuses mutating commands without approval. |
| 9 | Supervisor | المشرف | Runs workers in parallel, each in an isolated directory, with retries, file diffs, and a merge gate that requires reviewer approval and passing tests. |
| 10 | Remote | الريموت | The web control room: start goals, watch live status and logs, inspect artifacts, approve or reject exact actions, pause, resume, cancel, and see cost. |

## How a run flows

1. You submit a goal and a token budget from the control room or the API.
2. The Project Manager asks clarifying questions, writes the specification,
   and produces a task graph.
3. The Orchestrator executes the graph: independent tasks run in parallel
   threads, dependencies are enforced, failures retry, and dependents of a
   failed task are blocked honestly instead of running on bad inputs.
4. The Researcher, Designer, Hands, Video Editor, and 3D Artist produce
   versioned artifacts. Every artifact records provenance: which agent made
   it, from which inputs, with which tools, and its SHA-256 hash.
5. The Reviewer annotates and checks the outputs. Failing checks block
   approval.
6. The Supervisor proves parallel isolation and merges only approved,
   test passing work.
7. Any mutating or external action stops at the approval gate. You approve
   or reject the exact payload. Editing an approved payload invalidates
   the approval.
8. The Accountant reconciles the ledger and reports budget use. The run
   closes with a retrospective and a package manifest.

## Goal routing

The goal box routes by the goal text itself, in Arabic and English. The
core five always run: Project Manager, Researcher, Designer, Reviewer,
and Accountant. The maker and ops agents join only when the goal asks for
their work:

| Agent | Joins when the goal mentions |
|-------|------------------------------|
| Video Editor | video, reel, clip, captions, subtitles, ffmpeg, مونتاج, فيديو, ريل, ترجمة |
| 3D Artist | 3D, Blender, scene script, ثلاثي الأبعاد, مشهد, مجسم |
| Hands | landing page, website, app, code, build, صفحة هبوط, كود, بناء, موقع, تطبيق |
| Supervisor | parallel work, workers, merge, or automatically when Hands runs |
| Remote | remote control or approval wording, or automatically when the Supervisor runs |

A launch package goal (حزمة إطلاق or launch package) pulls in video, 3D,
and build work, so with the Supervisor and Remote it touches all ten
agents in one normal goal run. A research only goal stays lean and never
spins up video or 3D jobs it did not ask for. Routing is keyword based
and recorded in the run log with the agents selected. It is a routing
heuristic, not a model decision, so wording matters: name the outputs
you want in the goal.

## Chat interface and result cards

The main screen is a chat, Arabic RTL by default with an English toggle.
Type a goal in the chat input, or press the speak button and say it: voice
input uses the Web Speech API with Arabic (ar-EG) recognition by default
and English when the interface is in English. Browsers without speech
recognition show a clear message and typing keeps working. Sending starts
the run. While the team works, the chat shows simple progress in plain
language, naming the current stage, not raw logs. Pending approvals
surface in the chat with approve and reject buttons.

When the run finishes, the result comes back in the chat as cards grouped
by kind: a summary card with the local output folder path, a video player
card (or the honest reason no video was produced, with the ffmpeg error
tail), a landing page preview card, design, research, plan, 3D scene,
review, and cost cards written in plain language, and a files card with
Open and Download for every artifact. Raw JSON is not the main view.

Everything technical (agent grid, task list, approvals internals, cost
JSON, live log, token budget, acceptance test button, pause, resume,
cancel) lives in a collapsed technical details section at the bottom,
closed by default. The same data is available through the API: run detail
carries an `output` object with the folder, per artifact summary, view
and download URLs, and the agents that ran.

## Architecture

```
web/                 Control room UI (vanilla HTML, CSS, JS, Arabic RTL + English)
team/
  models.py          Tasks, agent contracts, deterministic token estimation
  providers.py       Mock provider + OpenAI compatible provider adapter
  store.py           SQLite state, versioned artifacts, approvals, ledger, audit
  runtime.py         Run context, sandbox execution, DAG orchestrator
  workflows.py       Generic goal run + full acceptance scenario
  server.py          HTTP API, server sent events, static UI
  agents/
    brain.py         Project Manager, Researcher, Reviewer, Accountant
    makers.py        Designer, Video Editor, 3D Artist, Hands
    ops.py           Supervisor, Remote
fixtures/            Offline research sources and an OpenAPI fixture
tests/               unittest suite, no network, no API key
docs/                Architecture, agent guide, runbook, license decision
run.py               One command entry point
```

Key design decisions:

- **Standard library only.** The whole system runs anywhere Python 3.12
  runs, with nothing to install. This keeps the first version honest and
  portable. Heavier frameworks can be adopted later behind the same
  contracts.
- **Numbers are deterministic.** Budgets, token counts, costs, and report
  figures come from code and stored records, never from a model. The model
  writes language and proposes plans.
- **Approval binds to the exact payload.** Approvals store a SHA-256 hash
  of the action payload. A changed payload is a new action and needs a new
  approval.
- **Honest unavailable states.** Missing ffmpeg, missing Blender, missing
  evidence, and failing tests are reported as they are. Nothing is faked.
- **Sandbox by default.** Commands run in per run directories with a
  scrubbed environment (secret looking variables removed), timeouts, and
  captured output.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Configuration

All configuration is through environment variables. Nothing secret is
stored in the database, logs, or artifacts.

| Variable | Default | Purpose |
|----------|---------|---------|
| `TEAM_HOST` | `127.0.0.1` | Bind address. Local by default. |
| `TEAM_PORT` | `8765` | HTTP port. |
| `TEAM_DATA_DIR` | `data` | SQLite database, artifacts, and sandboxes. |
| `TEAM_ACCESS_TOKEN` | empty | If set, API calls need the `X-Team-Token` header. Set this before exposing the server beyond localhost. |
| `TEAM_MODEL_BASE_URL` | empty | OpenAI compatible base URL, for example a local model server. Empty means the deterministic mock provider. |
| `TEAM_MODEL_API_KEY` | empty | API key for the model endpoint. Never logged. |
| `TEAM_MODEL_NAME` | empty | Model name for the endpoint. |
| `TEAM_MODEL_COST_PER_1K` | `0` | Cost per 1000 tokens, used by the ledger. |

Example with a local OpenAI compatible model server:

```bash
TEAM_MODEL_BASE_URL=http://127.0.0.1:11434/v1 \
TEAM_MODEL_NAME=qwen2.5 \
python3 run.py
```

## Approval and security model

- Read only and sandbox actions run under policy. Mutating, external,
  destructive, publishing, sending, spending, or credential using actions
  require explicit approval of the exact action.
- The Hands agent refuses mutating commands without an approval, and the
  generated CLI wrappers mark every mutating command as approval required.
- Agent permission scopes are enforced in code. A Designer calling ffmpeg
  raises a permission error, and the test suite proves it.
- Sandbox subprocesses get a scrubbed environment. Variables whose names
  contain KEY, TOKEN, SECRET, PASSWORD, AUTH, or CREDENTIAL are removed.
- Audit log records run creation, approval requests and decisions, remote
  control actions, and exports. Secrets are redacted before storage.
- The server binds to localhost by default. Set `TEAM_ACCESS_TOKEN`
  before any wider exposure, and put it behind your own reverse proxy and
  TLS if you expose it at all.
- No demo mode, no demo route, no sample accounts. Test fixtures live in
  `fixtures/` and `tests/` only, and the acceptance product is fictional
  and labeled as a test run.

## API guide

Base URL: `http://127.0.0.1:8765`

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Control room UI |
| GET | `/api/health` | Health and agent count |
| GET | `/api/agents` | The ten agent contracts |
| GET | `/api/runs` | Recent runs |
| POST | `/api/runs` | Start a goal run. Body: `{"goal": "...", "budget_tokens": 200000}` |
| POST | `/api/acceptance` | Start the full acceptance scenario |
| GET | `/api/runs/{id}` | Run detail: tasks, artifacts, approvals, ledger, events, audit |
| GET | `/api/runs/{id}/events` | Server sent events stream for live updates |
| POST | `/api/runs/{id}/pause` | Pause a run |
| POST | `/api/runs/{id}/resume` | Resume a run |
| POST | `/api/runs/{id}/cancel` | Cancel a run |
| GET | `/api/approvals` | Recent approvals |
| POST | `/api/approvals/{id}/approve` | Approve the exact action |
| POST | `/api/approvals/{id}/reject` | Reject the exact action |
| GET | `/api/artifacts/{id}` | Artifact metadata, provenance, and content |
| GET | `/api/artifacts/{id}/view` | Artifact file inline, for preview and players |
| GET | `/api/artifacts/{id}/download` | Artifact file as a download |
| GET | `/api/memory` | Stored memory entries |
| POST | `/api/memory` | Store a memory entry, redacted before storage |
| DELETE | `/api/memory/{id}` | Delete a memory entry |

## Testing

```bash
python3 -m unittest discover -s tests -v
```

The suite covers the task graph (parallel execution, cycles, blocked
dependents, cancellation), approval rules (exact payload binding,
rejection, double decision), permission scopes, researcher citations and
abstention, reviewer blocking, accountant context packs and ledger
reconciliation, budget hard stops, designer tokens and critique, Hands
scaffolding, wrapper generation and mutating command refusal, the 3D scene
script and honest render state, the ffmpeg vertical export with probe
verification, supervisor isolation, retry, diffs and merge gate, the
generic goal run, Arabic goal routing to all ten agents, research only
routing that skips maker agents, artifact view and download endpoints
with non-empty output content, a regression test that runs a goal through
the server with a relative data directory and asserts a real playable
video artifact when ffmpeg is present, the full acceptance scenario, and
the HTTP API and chat UI markers.

## Acceptance scenario

`python3 run.py acceptance` builds a launch package for a fictional test
product and verifies, with checks printed as JSON:

- Project Manager asks questions and writes the spec and task graph.
- Researcher produces a cited brief, abstains on one unsupported question,
  and flags one unsupported claim.
- Designer produces DESIGN.md and tokens, and flags a purple violation.
- Hands scaffolds a landing page whose tests pass, generates a CLI wrapper
  from an OpenAPI fixture, and refuses a mutating command without approval.
- Video Editor produces a 720x1280 teaser with captions, verified by
  ffprobe, or reports ffmpeg unavailable honestly.
- 3D Artist produces a Blender scene script and manifest, plus a render
  preview or an honest unavailable report.
- Reviewer blocks the first draft on a failing check, then approves the
  fixed exact version.
- Supervisor runs three isolated workers, one fails and retries, diffs are
  computed, and only the approved result merges.
- One gated action is approved and one is rejected through the Remote
  agent, and both decisions are respected. An edited payload is not
  approved.
- Accountant reconciles the ledger, stays inside budget, and drops an
  irrelevant item from the context pack with a reason.
- Final artifacts include the spec, research brief, design system, landing
  page, wrapper, video job, 3D script and manifest, review record,
  supervisor report, ledger report, retrospective, and package manifest,
  each with provenance and a SHA-256 hash.

## Honest limitations

- This is a first complete vertical slice, not a hardened production
  platform. Authentication is a single optional access token, not user
  accounts with roles.
- The mock provider is deterministic and does not write creative content.
  Agent outputs are produced by code, templates, and tools. Connect a real
  OpenAI compatible model for language generation.
- Research works from provided sources and fixtures. A live web research
  adapter with allowlisted fetching is on the roadmap, not in this version.
- The Supervisor isolates workers in directories. Git worktree isolation
  and cross machine workers are roadmap items.
- Video captions are burned into the export when the ffmpeg subtitles
  filter and a suitable font are available, with the sidecar .srt kept
  as its own artifact. If burning is not supported on the machine, the
  job reports sidecar only with the reason instead of faking it. Silence
  removal and audio normalization are roadmap items.
- Blender rendering needs Blender installed. Without it you get the scene
  script and manifest plus an honest unavailable report.
- State lives in one SQLite database. That is right for a local first
  version and wrong for multi user hosting.

## Roadmap

1. User accounts, roles, and per user approval rights.
2. Live research adapter with allowlisted fetching, caching, and robots
   respect.
3. Git worktree isolation for Supervisor workers and diff review in the UI.
4. Silence removal, audio normalization, and more export presets.
5. Agent evaluation suite with scored golden cases in Arabic and English.
6. Optional adapters for external tools, each behind license and security
   review, with the system still running without any of them.
7. Packaging: signed releases and a one line installer.

## License

License choice is intentionally left open for the owner to decide before
the repository goes public. Options and trade offs are documented in
[docs/LICENSE_DECISION.md](docs/LICENSE_DECISION.md). Until a license file
is added, all rights are reserved by default.

## Contributing

Issues and pull requests are welcome once the repository is public. Please
run the full test suite and the acceptance scenario before opening a pull
request, and keep the honest unavailable rule: never fake an output.
