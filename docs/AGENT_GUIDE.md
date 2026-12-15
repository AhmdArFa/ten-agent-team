# Agent guide

How to add an agent, a skill, and a tool.

## Add an agent

1. Create a class extending `BaseAgent` in `team/agents/`.
2. Declare its `AgentContract`: name, Arabic and English role names,
   skills, allowed tools, permission scope, input and output schemas,
   token budget, failure modes, and inspiration note.
3. Implement `run(ctx, task)` returning a dict. Set
   `acceptance_passed` to False to fail the task honestly when its own
   acceptance check does not hold.
4. Call `self.use_tool(name)` before using any tool. Tools outside the
   contract raise a permission error.
5. Write outputs through `ctx.artifact(...)` so provenance and versioning
   are recorded. Charge model calls through `ctx.model_call(...)` and tool
   use through `ctx.tool_charge(...)` so the ledger stays complete.
6. Register the class in `team/agents/__init__.py`.
7. Add tests: contract registration, permission refusal, the happy path,
   and the honest failure path.

## Add a skill

A skill is a method on an agent with declared inputs and outputs in the
contract. Keep numbers deterministic: compute figures in code, let the
model write language only. If evidence can be missing, the skill must
abstain honestly instead of inventing output.

## Add a tool

1. Name it in the owning agent contract allowed tools.
2. Classify it: read only, sandbox write, or mutating external.
3. Mutating external tools require the approval gate: create an approval
   with the exact payload, wait for the decision, and verify with
   `ctx.require_approval(approval_id, payload)` before acting.
4. Run subprocesses through `run_sandboxed` so environment scrubbing,
   timeouts, and output capture apply.
5. If the tool wraps an external program, check availability first and
   report unavailable honestly. Never fake its output.

## Rules that never bend

- No publishing, sending, spending, or connecting real accounts without
  explicit approval of the exact action.
- No copied code from inspiration projects. Implement our own versions.
- No fake outputs. Missing runtime, missing evidence, failed tests, and
  blocked approvals are reported as they are.
- Secrets never appear in logs, artifacts, or screenshots.
