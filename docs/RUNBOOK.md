# Operator runbook

## Start and stop

```bash
python3 run.py            # control room on http://127.0.0.1:8765
python3 run.py acceptance # acceptance scenario, exits with a status code
```

Stop with Ctrl+C. State survives in the data directory.

## Configuration checks

- Health: `curl http://127.0.0.1:8765/api/health`
- Model status: `curl http://127.0.0.1:8765/api/model`
- First visit creates the admin account on the setup screen. Users then
  register on the free plan, and the admin assigns plans at `/admin`.
- Bind to localhost for browser-based first-time setup. A non-loopback
  bind is refused until both `TEAM_ADMIN_EMAIL` and `TEAM_ADMIN_PASSWORD`
  create the first admin account. Keep the password in a private
  environment file; do not commit it.
- Before wider exposure, terminate HTTPS at a trusted reverse proxy and
  set `TEAM_COOKIE_SECURE=1`. The app itself serves HTTP, not TLS.
- Login attempts are throttled per source address and email, and public
  registration allows up to five attempts per source address every 15 minutes.
  Both limits use process memory; multi-process deployments need a shared
  rate limiter. The app uses the socket peer address and ignores forwarded-IP
  headers; if all clients arrive through one reverse proxy, configure a
  trusted per-client limit at that proxy.
- Run quotas reserve slots atomically within one app process. Multi-process
  hosting needs a shared reservation store/coordinator.
- Model provider: local Ollama is auto detected. Or set
  TEAM_MODEL_BASE_URL and TEAM_MODEL_NAME for any OpenAI compatible
  endpoint. Without a reachable model, labelled template mode is used.

## Budgets and approvals

- Every run has a token budget. The Accountant enforces hard stops and
  the ledger reconciles with recorded calls.
- Pending approvals appear in the control room and at `/api/approvals`.
  Approve only the exact payload shown. Edited payloads need new approval.

## Failures

- Task failed: read the task error in the run detail. Dependents are
  blocked, not silently skipped.
- ffmpeg or Blender unavailable: the job artifact says so honestly.
  Install the tool and rerun. No output was faked in the meantime.
- Budget exceeded: raise the run budget or narrow the goal. Partial
  artifacts remain available with provenance.
- Server unreachable: check the bind address and port, and whether
  TEAM_ACCESS_TOKEN is set and the client sends X-Team-Token.

## Backup and restore

Back up the whole data directory: it holds team.db, artifacts, and
sandboxes. Restore by copying it back and starting the server with the
same TEAM_DATA_DIR. Verify with `/api/runs` and one artifact download.

## Incident handling

- Suspected secret exposure: rotate the secret at its provider first, then
  search audit and events for the run. Secrets are redacted before storage,
  but rotation is still the safe move.
- Runaway run: pause or cancel from the control room, then read the
  ledger and audit before resuming anything.
