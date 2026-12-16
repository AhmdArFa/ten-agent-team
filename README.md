# Ten Agent Team

A standalone multi agent system. You give one goal, and a team of ten
specialized agents plans it, researches it, designs it, builds it, reviews
it, runs tools for it, controls cost and context, supervises parallel work,
and lets you talk to the team from a simple chat page in English by
default, with full Arabic (RTL) one click away, by typing or by voice.

Built with Python 3.12 standard library only, plus vanilla HTML, CSS, and
JavaScript. No pip installs. No build step. One command to run.

> Status: working product build. Real model generation through local
> Ollama auto detection or any OpenAI compatible endpoint, with a clearly
> labelled template fallback when no model is reachable. Local accounts,
> four subscription plans with enforced quotas, a user panel, and an
> admin panel. No real payment processing yet. See
> [Honest limitations](#honest-limitations).

## Quick start

```bash
git clone https://github.com/AhmdArFa/ten-agent-team.git
cd ten-agent-team
python3 run.py
```

On Windows PowerShell, use `py run.py` instead of `python3 run.py` if
`python3` is not on your PATH. To update an existing clone: stop the
server with Ctrl+C, run `git pull`, then start it again.

Open http://127.0.0.1:8765 in your browser. The first visit asks you to
create the admin account. After that, users register on the free plan,
and the admin can assign plans from the admin panel. The interface starts in English (LTR). The language button switches
the whole interface to Arabic (RTL) and back, and the choice persists.
Generated output follows the goal language. Type your
goal or press the speak button, send, and the result cards come back in
the chat. A model status line under the composer names the connected
model, or says template mode with a setup hint.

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

Before the first Docker launch, copy `.env.example` to `.env` and set
`TEAM_ADMIN_EMAIL` and a strong `TEAM_ADMIN_PASSWORD`. Docker binds inside
the container; the published host port is loopback-only by default. For
remote access, also configure a trusted TLS reverse proxy and set
`TEAM_COOKIE_SECURE=1`.

## Product overview

Who it is for: an operator who wants to sell or run an AI agent team as a
service, and customers who want finished work packages without learning
tools. The user writes or speaks one goal in Arabic or English, for
for example the built in real product demo: a complete launch package
for Darna specialty coffee, premium Arabica 250g at EGP 349 for coffee
lovers in Egypt, with cited research, design, landing page, scene based
vertical video, review, and cost ledger. The team routes the goal to
the agents it needs, works behind the scenes, and returns grouped result
cards in the chat: summary, video player, landing preview, design,
research with source links, design brief, blind review, plan, 3D scene,
brand kit, content pack,
marketing intelligence, creative variants, quality score, next actions,
review findings, cost, and downloadable files.

What the operator gains: accounts with roles, four editable plans with
monthly run quotas, per run token budgets, and feature gates enforced on
the server before a run starts, an admin panel with users, usage, runs,
model cost, and a labelled revenue estimate, and a deterministic ledger
for every model call. Prices are placeholders the admin edits. Online
payment is not connected yet, so upgrades are requested in the product
and activated by the admin.

## Accounts, panels, and plans

First run creates the admin through the setup screen, or from
`TEAM_ADMIN_EMAIL` and `TEAM_ADMIN_PASSWORD` environment variables when
no account exists yet. Passwords are hashed with PBKDF2 and never stored
or logged in plaintext. Sessions are random tokens, stored hashed, sent
as an HttpOnly cookie. Roles are `admin` and `user`. A user only ever
sees their own runs and artifacts. The admin sees totals and run
metadata, not passwords and not private content.

User panel: the chat, plus My account with the current plan, usage this
month, remaining quota, run history, and a plan comparison with an
upgrade request button. Admin panel at `/admin`: users with plan and
usage, plan assignment, plan editing, runs and cost overview, revenue
estimate from assigned paid plan prices, admin included in the paid
plan count, labelled an estimate because no payment is collected yet.
Account usage and admin headline totals use the same source: user
owned runs created this month joined to their ledger rows. System
runs and tokens are reported separately in the admin overview,
model status, and system health.

Default plans, prices in EGP per month, all editable by the admin:

| Plan | Price | Runs per month | Token budget per run | Features | Retention |
|------|-------|----------------|----------------------|----------|-----------|
| Free | 0 | 10 | 20,000 | Research | 7 days |
| Silver | 299 | 50 | 60,000 | Video, voice, research, AI features | 30 days |
| Gold | 699 | 200 | 200,000 | Video, 3D, voice, research, priority, AI features, localization | 90 days |
| Platinum | 1,499 | Unlimited | 500,000 | Everything | 365 days |

Limits are enforced in code before a run starts. A goal that needs a
locked feature, or a user over the monthly quota, gets a clear upgrade
message in the interface language in the chat and no run starts. The token budget of a run
is capped by the plan. Retention days are the plan policy value shown to
the user; automatic deletion of old artifacts is not implemented yet.

## Quality gate honesty

A run whose reviewer requests changes finishes as `needs_changes`,
never Done, and the chat summary shows the exact failing checks.
The quality score deducts for failing caption lint, a reviewer
block, duplicate creative variants, goal wording leaked into
consumer copy, and video captions in the wrong language, so a
blocking failure can never present as 100 of 100. Captions are
repaired by construction per platform until lint passes: distinct
copy, hook first line, one clear ask before the fold, and platform
hashtag counts. Video scene captions must use the goal language and
the exact product name; garbled transliteration is rejected and
replaced with labelled clean captions covering the full video
duration. Landing copy is stripped of launch bundle, research
service, design system, and landing page wording, and the built in
testimonial is labelled a sample unless the owner supplies a real
one. Research sources are labelled competitor, marketplace,
reference, or product evidence with relevance scores and clean
Gregorian dates; generic market pages are stated as market context
only, never product proof. Docs grounding cites library docs only
when the goal or generated code names a library; a product launch
with no code library gets an honest not applicable card. Generated
landing pages carry Content-Security-Policy, Referrer-Policy, and
X-Content-Type-Options meta guidance, and the server sends the real
headers.

## The ten agents

Each agent is a first class module with a declared contract: skills,
allowed tools, permission scope, input and output schemas, budget, and
failure modes. No agent can call a tool outside its declared scope. The
roles were inspired by popular open source agent tools, but every
implementation here is original. No code was copied from those projects.

| # | Agent | Arabic | What it does |
|---|-------|--------|--------------|
| 1 | Designer | المصمم | Creates DESIGN.md design systems, design tokens in JSON and CSS variables, component specifications, token quality checks (contrast, spacing and type scales), and screenshot critiques against the tokens. |
| 2 | Video Editor | المونتير | Real ffmpeg jobs: probe, trim, vertical resize and crop, captions burned into the video when the ffmpeg subtitles filter is available (sidecar .srt kept too, honest fallback otherwise), export presets. Reports unavailable honestly if ffmpeg is missing. |
| 3 | 3D Artist | فنان 3D | Turns a brief into a Blender Python scene script and an asset manifest, then renders through a Blender adapter when Blender is installed. Reports unavailable honestly otherwise. |
| 4 | Researcher | الباحث | Cited research briefs from live public web research by default (Bing RSS and Wikipedia, no keys), the bundled MCP search server, Agent-Reach when enabled, or provided sources. Every claim carries a source, date, and citation. Abstains when evidence is missing and flags unsupported claims. |
| 5 | Project Manager | مدير المشروع | Intake questions, specification, task graph with dependencies and acceptance criteria, and a retrospective at the end of a run. |
| 6 | Reviewer | المراجع | Line level annotations with severity, automated checks first including landing page UI quality checks (contrast, headings, alt text, labels, RTL), approve or request changes. Approval binds to the exact reviewed version. |
| 7 | Accountant | المحاسب | Token and cost budgets with hard stops, context packs with a drop report, and a deterministic ledger that reconciles with recorded calls. |
| 8 | Hands | الإيدين | Sandbox execution: scaffolds projects, runs builds and tests, generates typed CLI wrappers from OpenAPI documents, calls configured MCP tools, and refuses mutating commands and mutating MCP tools without approval. |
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

The main screen is a chat, English LTR by default with a full Arabic RTL toggle that persists.
Type a goal in the chat input, or press the speak button and say it: voice
input uses the Web Speech API with English (en-US) recognition by default in English mode and Arabic (ar-EG) in Arabic mode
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
web/                 Chat, account, and admin panels (vanilla HTML, CSS, JS)
team/
  models.py          Tasks, agent contracts, deterministic token estimation
  providers.py       Ollama detection, OpenAI compatible provider, template fallback
  mcp.py             MCP stdio JSON-RPC client, registry, approval classification
  research.py        Live research: Agent-Reach, MCP search, built in web, abstention
  websearch.py       Built in public web research, no keys or accounts
  mcp_server.py      Bundled read only MCP server, default when unconfigured
  ai_features.py     Brand kit, content pack, marketing, variants, quality
  content_studio.py  Pipelines, content skills, caption lint, reference analysis
  elephant_goldfish.py  Design brief, blind review gate, fix round
  quality.py         Design token and landing page UI quality checks
  integrations.py    Admin integration status with honest setup hints
  plans.py           Plan definitions, feature gates, quota checks
  auth.py            Password hashing and session tokens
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
stored in the database, logs, or artifacts. API keys are never printed.

| Variable | Default | Purpose |
|----------|---------|---------|
| `TEAM_HOST` | `127.0.0.1` | Bind address. Local by default. |
| `TEAM_PORT` | `8765` | HTTP port. |
| `TEAM_DATA_DIR` | `data` | SQLite database, artifacts, and sandboxes. |
| `TEAM_ADMIN_EMAIL` | empty | First admin email. Required with a password before a non-loopback first launch. |
| `TEAM_ADMIN_PASSWORD` | empty | First admin password; keep it in a private environment file. |
| `TEAM_COOKIE_SECURE` | empty | Set to `1` when HTTPS terminates at a trusted reverse proxy. |
| `TEAM_ACCESS_TOKEN` | empty | Legacy operator token. If set, an `X-Team-Token` header acts as admin. |
| `TEAM_MODEL_BASE_URL` | empty | OpenAI compatible base URL. Takes priority when set with a model name. |
| `TEAM_MODEL_API_KEY` | empty | API key for the model endpoint. Never logged. |
| `TEAM_MODEL_NAME` | empty | Model name for the endpoint. |
| `TEAM_MODEL_COST_PER_1K` | `0` | Cost per 1000 tokens, used by the ledger. |
| `TEAM_MODEL_TIMEOUT_S` | `120` | Model request timeout in seconds. Ollama defaults to 300. |
| `TEAM_OLLAMA_MODEL` | empty | Force a specific installed Ollama model. |
| `TEAM_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Ollama address for auto detection. |
| `TEAM_OLLAMA_DISABLE` | empty | Set to `1` to skip Ollama auto detection. |
| `TEAM_MODEL_MODE` | empty | Set to `template` to force template mode. |
| `TEAM_MCP_SERVERS` | empty | MCP servers as JSON. See Integrations. |
| `TEAM_MCP_CONFIG` | empty | Path to a JSON file with MCP servers. |
| `TEAM_MCP_TIMEOUT_S` | `20` | MCP call timeout in seconds. |
| `TEAM_AGENT_REACH_ENABLE` | empty | Set to `1` to allow Agent-Reach live research. |
| `TEAM_AGENT_REACH_CMD` | `agent-reach` | Agent-Reach command name or path. |
| `TEAM_AGENT_REACH_ARGS` | `["search", "{query}", "--json"]` | JSON argument template with `{query}`. |
| `TEAM_RESEARCH_TIMEOUT_S` | `60` | Live research timeout in seconds. |
| `TEAM_HYPERFRAMES_CMD` | `hyperframes` | Hyperframes command to detect, reported only. |

### Connect a real model

Option 1, local Ollama, nothing to configure. Install Ollama, pull a
chat model such as Qwen, keep Ollama running, then start the app. On
Windows PowerShell:

```powershell
ollama pull qwen2.5
cd $HOME\ten-agent-team
py run.py
```

The app lists installed models, prefers Qwen, then Llama, Mistral, and
other chat models, and skips embedding models. The model status line in
the chat names the detected model. Set `$env:TEAM_OLLAMA_MODEL` before
`py run.py` to force one installed model.

Option 2, any OpenAI compatible endpoint, hosted or local. In the same
PowerShell window, before starting:

```powershell
$env:TEAM_MODEL_BASE_URL = "https://your-endpoint.example/v1"
$env:TEAM_MODEL_NAME = "your-model-name"
$env:TEAM_MODEL_API_KEY = "your-key"
py run.py
```

The env endpoint takes priority over Ollama. If no model is reachable,
the app runs in template mode and says so in the chat and in the
artifacts. It never presents template text as model output. If a model
call fails mid run, that agent falls back to its labelled template and
the ledger records the error.

### What the model writes, and what stays deterministic

The model writes language: the Project Manager spec and task breakdown,
the Designer rationale, Researcher synthesis from provided sources only,
landing page copy in the goal language, video caption lines, and
Reviewer notes about the produced artifacts. The Researcher still
abstains without sources and the model is not even called, so it cannot
invent evidence. The Reviewer decision stays deterministic from checks.

Code keeps every number and gate: goal routing, the task graph, token
and cost accounting, budgets and hard stops, plan quotas and feature
gates, approvals, file operations, design token values, and the ffmpeg
and Blender jobs. Token usage comes from the API response when reported,
and is labelled an estimate in the ledger when it is not. Local Ollama
costs 0. A hosted endpoint costs the recorded tokens times
`TEAM_MODEL_COST_PER_1K`.

## Integrations: researched tools, adopted versus studied

The ten roles came from researching high star agent tools on GitHub. A
second research pass compared the best related tools. Star counts show
spread, not quality, so each candidate was judged on fit for this
Python standard library product, license clarity, and whether it can
run as an optional external tool the operator installs. No code is
copied or vendored from any of these repositories. Patterns are
reimplemented originally, and external tools are detected and used
only when the operator installed and configured them.

Actually used now:

- **MCP tool layer** (pattern from modelcontextprotocol). An original
  stdio JSON-RPC client plus a bundled read only MCP server
  (search_web and fetch_page) that is configured by default, so MCP is
  available out of the box with no installs. Operator servers replace
  the default. Set TEAM_MCP_DEFAULT_DISABLE=1 to turn the default off.
  Hands and Researcher can call configured tools through the same
  permission and approval model as everything else. Read only tools
  run directly. Mutating tools, including unknown tools, need approval
  bound to the exact server, tool, and arguments. The admin panel
  shows each server name, tool count, and status, never commands,
  arguments, or env values.
- **Live research by default** (pattern from Agent-Reach and
  last30days). Built in public web research through Bing RSS and the
  Wikipedia search API needs no keys, cookies, or accounts, and the
  bundled MCP search server uses the same sources. Agent-Reach, when
  installed and enabled, and operator MCP search servers are optional
  upgrades that take priority. The Researcher abstains honestly only
  when the network truly fails. LinkedIn is refused, cookies and
  logged in platform access are refused, and blocked domains are
  dropped from results. Set TEAM_WEB_RESEARCH_DISABLE=1 to turn the
  built in adapter off. The research card shows source links.
- **AI features layer.** Smart goal intake with an enhanced brief and
  clarifying questions, brand kit, social content pack with a 7 day
  calendar, marketing intelligence with cited competitor angles and
  SEO fields, creative A/B variants with a recommended pick, a rubric
  quality score computed in code, next actions and risks, and optional
  Arabic or English localization of the content pack. The model writes
  when connected; deterministic goal specific templates are the honest
  labelled fallback. AI features unlock on Silver, localization on
  Gold, enforced on the server with an upgrade message.
- **Built in scene renderer.** Multi scene vertical video at 720x1280:
  hook, product, benefits, and call to action scenes with designed
  branded frames, slow zoom, crossfade transitions, and large burned
  captions per scene, around 14 seconds, ffprobe verified. This is
  ffmpeg, not Hyperframes, and it is labelled that way.
- **Placeholder defense.** Prompts forbid fill in markers, a code
  sanitizer cleans model copy in Arabic and English, one regeneration
  runs when placeholders appear, and the Reviewer blocks approval if
  placeholder text is visible on the landing page.
- **Design and review quality checks** (patterns from
  ui-ux-pro-max-skill and impeccable, plus awesome-design-md tokens).
  The Designer validates its tokens: WCAG contrast ratios for every
  text pair, spacing scale on a 4px grid, type scale with a 16px
  base floor, and the no purple rule, written to design_checks.json.
  The Reviewer runs concrete checks on the produced landing page:
  contrast, exactly one h1, heading order, image alt text, button and
  link labels, Arabic RTL direction, title, and viewport. Blocking
  findings fail a named check and block approval with specific fixes.

- **Docs grounding** (Context7 pattern). When a goal involves code or
  libraries, Hands cites current official documentation from a built
  in registry of verified official URLs (React, Next.js, Tailwind,
  Vue, Angular, FastAPI, Django, Flask, Python, Node.js, FFmpeg,
  Blender, Ollama), fetched live through the public fetch tool when
  the network allows, and flags deprecated APIs in generated code
  with evidence lines and replacements, written to
  docs_grounding.json and shown in a Docs grounding result card. A
  Context7 MCP server can be configured through TEAM_MCP_SERVERS as
  an optional upgrade; it is never required and no key is needed for
  the built in path.
- **Component kit** (21st MCP pattern). An original built in kit of
  landing components (hero, benefits, how it works, pricing,
  testimonial, FAQ, call to action, footer) that Designer tokens and
  Hands compose into every landing page, recorded in the scaffold
  output. External component libraries connect optionally through
  configured MCP tools. Component sites are never scraped and no
  components are copied.
- **Safe security check** (Strix pattern, bounded). The Reviewer
  scans only our own generated artifacts and local preview for XSS
  patterns, exposed secret patterns, unsafe HTML, form risks,
  mixed content, and dependency risks, proving each finding with an
  evidence line from the artifact, written to security_check.json
  and shown in a Security check result card. Critical findings block
  approval. No external site is ever scanned, probed, or exploited;
  scanning any external site would require explicit owner approval
  and is out of scope.
- **Content studio** (patterns from the Ikhtiar Dhaki content team
  reel, original implementation). Six named production pipelines in
  the chat UI and API: Product launch, Educational reel, Product ad,
  Competitor analysis, Landing only, and Video only. Each preset sets
  the goal template in English and Arabic, agents, outputs, and
  quality gates, and the chosen pipeline is shown in the run summary.
  The content pack gains named invocable skills: script, hook, title,
  SEO, chapters, retention plan, audit, and comment reply draft, model
  written when connected and labelled template fallback otherwise.
  The Reviewer lints captions with measurable rules: hook in the
  first line, platform length limits, call to action before the fold,
  hashtag count and placement, emoji density, and one clear ask, with
  pass, review, or fail verdicts and evidence in the content card.
  The built in scene renderer gains an original motion template kit:
  hook zoom, product reveal, benefit cards, price pop, testimonial
  slide, and CTA pulse. The same scenes are reframed to 9:16, 1:1,
  and 16:9 with ffmpeg, word by word caption timing is written to
  captions_word_by_word.srt, and silence trimming runs on a user
  supplied voice file when one is provided. Reference analysis
  follows the claude-video pattern with strict copyright limits: a
  user supplied local video file in the data workspace is analyzed
  with ffmpeg frame extraction into a shot list, thumbnail manifest,
  pacing, and caption observations. A URL gets public metadata only.
  No platform video is downloaded, no account is scraped, and no
  reference asset or motion card is copied. Apify MCP, YouTube MCP,
  and NotebookLM are documented in admin integrations as optional
  user key integrations, not connected by default. Stickman and
  Remotion are optional external renderers detected only if
  installed; the built in scene renderer remains the default.
  Reel coverage mapping: claude-video adopted as local reference
  analysis, Instagram and YouTube skills adopted as named content
  skills plus caption lint, Shotcraft, OpenMotion, Herk, and FFmpeg
  patterns adopted as original motion templates, reframing, word
  captions, and silence trimming, OpenMontage adopted as named
  pipelines, Apify MCP, YouTube MCP, NotebookLM, Stickman, and
  Remotion optional, account scraping and platform downloading
  rejected for terms and copyright reasons, Claude Shorts not
  adopted because the reel showed no verifiable behavior to copy
  as a pattern.
- **Agent Skills** from the reel is already present as the staged
  agent pipeline itself: specification, design brief, blind review,
  build, test, and review stages with specialist agents and gates,
  including the Elephant-Goldfish design gate. **Graphify** is an
  existing standing tool for codebase knowledge graphs next to this
  product; it is not vendored here.

Detected only, honestly labelled:

- **Hyperframes** (HeyGen) is detected in the admin integrations
  section and in the video job record, but rendering runs through the
  built in scene renderer (ffmpeg), never claimed as Hyperframes. A clean adapter needs a Node project
  scaffold and render dependencies, which would break the standard
  library only rule, so it stays roadmap until it can be an optional
  external renderer behind detection, like Blender.

Studied only, and why:

- **n8n** is a strong automation and integrations platform, but its
  license is restricted (fair code, not plain open source), so it is
  not embedded or depended on. It can still sit next to this system
  as the operator's own automation layer.
- **AutoGen** was archived by Microsoft and is no longer maintained,
  so new work does not start there.
- **CrewAI and LangGraph** are capable agent frameworks, and
  LlamaIndex is strong for document work, but this product already
  has its own task graph engine, approval gate, and ledger. Replacing
  the engine would add heavy dependencies without a product gain.
  Their patterns (role based agents, explicit state graphs, human in
  the loop checkpoints) informed the design.
- **context-mode** inspired the Accountant context packs, but its
  repository license is unclear on GitHub, so nothing is taken from
  it beyond the role idea, reimplemented originally.
- **browser-use, chrome-devtools-mcp, open-code-review, stitch-skills,
  and astryx** are good candidates through the MCP layer or as
  future optional adapters, each behind license and security review
  and a real trial before adoption.

### Configure MCP servers

Set `TEAM_MCP_SERVERS` to JSON, or `TEAM_MCP_CONFIG` to a JSON file
path. Shape, on Windows PowerShell:

```powershell
$env:TEAM_MCP_SERVERS = '{"servers":{"search":{"command":"npx","args":["-y","your-mcp-search-server"],"env":{"SEARCH_API_KEY":"your-key"}}}}'
py run.py
```

Per server you can also set `cwd`, `read_only_tools`, and
`mutating_tools` to classify tools explicitly. Env values may hold
secrets: they go only to that server process, are redacted from
errors and results, and never appear in logs, artifacts, the ledger,
or the admin panel. `TEAM_MCP_TIMEOUT_S` sets the call timeout
(default 20 seconds). With nothing configured, the admin panel says
so plainly and the team runs without MCP tools.

### Enable live research with Agent-Reach

Install Agent-Reach by its own instructions, then enable it
explicitly. On Windows PowerShell:

```powershell
$env:TEAM_AGENT_REACH_ENABLE = "1"
py run.py
```

Optional: `TEAM_AGENT_REACH_CMD` when the command is not
`agent-reach` on PATH, and `TEAM_AGENT_REACH_ARGS` as a JSON list
with a `{query}` placeholder when your installed version needs
different arguments, for example `'["search","{query}","--json"]'`.
Arguments asking for cookies, login, or LinkedIn are refused by the
system. Without Agent-Reach, the bundled MCP search server and the
built in public web research run by default, no keys or accounts.
The Researcher abstains honestly only when the network truly fails.


## Elephant-Goldfish design gate

Before anything is built, the pipeline runs a design gate:

1. Elephant: the Project Manager, with full context (goal, research
   sources, design tokens), writes a design brief with no
   implementation: product, audience, price and offer, deliverables,
   landing page sections, video scenes, research evidence, acceptance
   criteria, non goals, risks.
2. Goldfish: the Reviewer blind reviews the document alone. It never
   receives the goal or chat context, in code or in the model prompt.
   Every question it cannot answer from the document, every
   misunderstanding, placeholder, or vague phrase is a design defect.
3. Fix round: the Project Manager repairs exactly those defects in
   the document.
4. Blind recheck: the Reviewer reads only the fixed document and
   decides pass or block. Maker tasks depend on this gate, so a block
   stops Hands, Video, and 3D before they build the wrong thing.
5. Then the team builds step by step with tests, and the final review
   checks the blind gate passed.

Result cards show the Design brief and the Blind review with its
questions, unanswered items, defect list, fix round, and decision.
Artifacts: `design_brief.md`, `blind_review.json`,
`design_brief_fixed.md`, `blind_review_recheck.json`.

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
- Accounts are local. Passwords are PBKDF2 hashed with a per user salt.
  Session tokens are random and stored hashed. Users see only their own
  runs and artifacts, admin routes reject normal users, and the admin
  overview carries metadata and totals, not passwords or private content.
- The server binds to localhost by default and refuses a non-loopback
  first launch until an admin is configured through environment variables.
  Configure a reverse proxy with TLS before wider exposure and set
  `TEAM_COOKIE_SECURE=1`. Login attempts are throttled in memory per
  source address and email; registration is limited to five attempts per
  source address every 15 minutes. Both limits are process-local, not shared
  across multiple app processes. The app uses the socket peer address and
  ignores forwarded-IP headers; place a trusted per-client limit at a reverse
  proxy if it hides client addresses. Run-quota reservations are also
  process-local; use shared coordination before scaling across processes.
- State-changing browser requests require JSON and a same-origin `Origin`
  when the browser sends one. Local database, artifact, and sandbox paths
  use private POSIX permissions when available.
- No demo mode, no demo route, no sample accounts, and no card data
  anywhere. Test fixtures live in `fixtures/` and `tests/` only, and the
  acceptance demo uses the Darna specialty coffee product and is
  labeled as a test run.

## API guide

Base URL: `http://127.0.0.1:8765`

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Chat UI. `/account` opens the user panel, `/admin` the admin panel |
| GET | `/api/health` | Health, agent count, model status, setup state |
| GET | `/api/model` | Model status, never the key |
| GET | `/api/plans` | Plan definitions |
| GET | `/api/pipelines` | Named production pipeline presets |
| POST | `/api/setup` | Create the first admin, only when no account exists |
| POST | `/api/register` | Register a user on the free plan |
| POST | `/api/login` | Log in, sets the session cookie |
| POST | `/api/logout` | Log out |
| GET | `/api/auth/me` | Current user, plan, and setup state |
| GET | `/api/account` | Own plan, usage, remaining quota, history, plans |
| POST | `/api/upgrade-request` | Ask the admin for a plan upgrade |
| GET | `/api/admin/overview` | Admin totals, revenue estimate, recent run metadata, integrations |
| GET | `/api/admin/integrations` | Model, MCP servers, research, ffmpeg, Blender, Hyperframes status |
| GET | `/api/admin/users` | Admin user list with usage |
| POST | `/api/admin/users/{id}/plan` | Admin assigns a plan |
| POST | `/api/admin/plans/{code}` | Admin edits a plan |
| GET | `/api/agents` | The ten agent contracts |
| GET | `/api/runs` | Recent runs |
| POST | `/api/runs` | Start a goal run. Body: `{"goal": "...", "budget_tokens": 200000, "pipeline": "product_launch", "reference_url": "", "reference_path": "", "voice_path": ""}`. Reference and voice paths must stay inside the data workspace |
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
the HTTP API and chat UI markers, a mock HTTP model server proving the
agents use model output and the ledger records reported usage, fallback
to labelled templates when the endpoint is down, Ollama model selection
and env priority, no API key leakage in artifacts, ledger, or events,
account setup, registration, login, role gating, password hashing, plan
quota and feature gates with the Arabic upgrade message, admin plan
assignment, run ownership between users, a fake MCP stdio server proving
tool listing and calling, mutating tool approval with exact payload
binding, timeout and error handling, and no secret leakage, live
research through a fake Agent-Reach CLI and through an MCP search tool
with LinkedIn sources dropped, abstention when no research source is
configured, design token and landing page quality checks that flag a
failing page and pass a good one, reviewer blocking on UI findings, and
the admin integrations endpoint.

## Acceptance scenario

`python3 run.py acceptance` builds a launch package for Darna specialty
coffee, 250g at EGP 349, and verifies, with checks printed as JSON:

- Project Manager asks questions and writes the spec and task graph.
- Elephant-Goldfish gate: a full context design brief with no
  implementation, a blind review that reads only the document, a
  defective document blocks, the fix round repairs it, and the blind
  recheck passes before Hands builds anything.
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

- This is a working product build, not a hardened multi tenant platform.
  Accounts are local to one SQLite database, with no email verification,
  password reset, or two factor authentication yet. Login and registration
  throttling are process-local and do not replace a shared production rate
  limiter. Run-quota reservations are process-local as well.
- No real payment processing. Plan prices are editable placeholders,
  upgrades are requested in the product and activated by the admin, and
  the admin revenue figure is an estimate from prices and active users.
- Without a reachable model the app runs in labelled template mode.
  Template output is structured and honest, and it is not model quality.
- Live research runs by default through the bundled MCP search
  server and built in public web research (Bing RSS and Wikipedia),
  no keys, cookies, or accounts. Agent-Reach and operator MCP search
  are optional upgrades. Public sources only, no LinkedIn, no logged
  in access. Source relevance can be weak for Arabic brand queries;
  citations are real and claims stay grounded in them.
- Localization is tier gated and structured; template localization
  keeps the original caption text with a language label and note.
  Model translation quality depends on the connected model.
- The priority plan feature is a plan flag today. Runs are not queued by
  priority yet. Artifact retention days are policy values, automatic
  deletion is not implemented yet.
- The Supervisor isolates workers in directories. Git worktree isolation
  and cross machine workers are roadmap items.
- Video captions are burned into the export when the ffmpeg subtitles
  filter and a suitable font are available, with the sidecar .srt kept
  as its own artifact. If burning is not supported on the machine, the
  job reports sidecar only with the reason instead of faking it. Silence
  removal and audio normalization are roadmap items.
- Blender rendering needs Blender installed. Without it you get the scene
  script and manifest plus an honest unavailable report.

## Roadmap

1. Real payment processing with webhooks, plus email verification and
   password reset.
2. Research caching and source quality scoring on top of the live
   research adapter.
3. Git worktree isolation for Supervisor workers and diff review in the UI.
4. Silence removal, audio normalization, and more export presets.
5. Agent evaluation suite with scored golden cases in Arabic and English.
6. Optional adapters for external tools, each behind license and security
   review, with the system still running without any of them. First
   candidate: Hyperframes as an optional external video renderer
   behind detection, next to the ffmpeg pipeline.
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
