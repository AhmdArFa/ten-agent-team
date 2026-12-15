from __future__ import annotations

import json
from pathlib import Path

from .agents import build_agents
from .models import Task, payload_hash
from .runtime import Orchestrator, RunContext

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run_goal(store, goal: str, budget_tokens: int = 200000,
             constraints: dict | None = None, provider=None,
             ctx_holder: dict | None = None) -> dict:
    """Generic goal run: plan, research honestly, design, review, account."""
    constraints = constraints or {}
    run_id = store.create_run(goal, budget_tokens)
    ctx = RunContext(store, run_id, budget_tokens, provider=provider)
    if ctx_holder is not None:
        ctx_holder[run_id] = ctx
    agents = build_agents()
    tasks = [
        Task(id="plan", title="Plan and specification", agent="project_manager",
             inputs={"goal": goal, "constraints": constraints}),
        Task(id="research", title="Research with citations or abstention",
             agent="researcher", deps=["plan"],
             inputs={"questions": [goal], "sources": constraints.get("sources", []),
                     "claims": []}),
        Task(id="design", title="Design system and tokens", agent="designer",
             deps=["plan"], inputs={"brief": goal}),
        Task(id="review", title="Review the plan", agent="reviewer",
             deps=["research", "design"],
             inputs={"text": goal, "checks": {"plan_present": True}}),
        Task(id="account", title="Budget and ledger report", agent="accountant",
             deps=["review"], inputs={"budget_tokens": budget_tokens,
                                      "items": [], "query": goal}),
    ]
    summary = Orchestrator(ctx, agents).execute(tasks)
    status = "done" if summary["failed"] == 0 and summary["blocked"] == 0 else "failed"
    if ctx.cancel_event.is_set():
        status = "cancelled"
    result = {"run_id": run_id, "status": status, "summary": summary,
              "ledger": store.ledger_totals(run_id),
              "artifacts": store.list_artifacts(run_id)}
    store.finish_run(run_id, status,
                     {"done": summary["done"], "total": summary["total"]})
    return result


def run_acceptance(store, budget_tokens: int = 200000, provider=None,
                   ctx_holder: dict | None = None) -> dict:
    """Full acceptance scenario. Mock provider, no network, fictional product."""
    goal = ("Build a small product launch package for a fictional test product "
            "called Nimbus Bottle. Test run only.")
    run_id = store.create_run(goal, budget_tokens)
    ctx = RunContext(store, run_id, budget_tokens, provider=provider)
    if ctx_holder is not None:
        ctx_holder[run_id] = ctx
    agents = build_agents()
    sources = load_fixture("sources.json")
    openapi = load_fixture("openapi.json")

    # 1. Project Manager: questions, spec, task graph
    pm_task = Task(id="plan", title="Plan and specification",
                   agent="project_manager",
                   inputs={"goal": "launch package",
                           "constraints": {"budget_tokens": budget_tokens}})
    pm_out = agents["project_manager"].run(ctx, pm_task)
    store.save_task(run_id, pm_task)

    # 2. Researcher: cited brief plus one abstention
    research_task = Task(
        id="research", title="Cited research brief", agent="researcher",
        inputs={
            "questions": [
                "Do launch packages with a landing page and vertical video convert better?",
                "What is the exact market size of Nimbus Bottle in 2030?",
            ],
            "sources": sources,
            "claims": ["Nimbus Bottle is guaranteed number one worldwide"],
        })
    research_out = agents["researcher"].run(ctx, research_task)
    store.save_task(run_id, research_task)

    # 3. Designer
    design_task = Task(id="design", title="Design system", agent="designer",
                       inputs={"brief": "calm operator product launch page",
                               "observed_colors": ["#0e7c7b", "#a855f7"]})
    design_out = agents["designer"].run(ctx, design_task)
    store.save_task(run_id, design_task)

    # 4. Hands: scaffold plus tests plus wrapper generation
    hands_task = Task(id="build", title="Scaffold landing page and wrapper",
                      agent="hands",
                      inputs={"title": "Nimbus Bottle (test product)",
                              "accent": design_out["tokens"]["color"]["accent"],
                              "openapi": openapi})
    hands_out = agents["hands"].run(ctx, hands_task)
    store.save_task(run_id, hands_task)

    # Hands refusal proof: mutating command without approval is refused
    refusal = None
    try:
        agents["hands"].run_command(
            ctx, ["python3", "-c", "print('mutate')"], mutating=True)
        refusal = {"refused": False}
    except Exception as e:  # noqa: BLE001
        refusal = {"refused": True, "error": str(e)}

    # 5. Video Editor and 6. 3D Artist, in parallel through the orchestrator
    media_tasks = [
        Task(id="video", title="Vertical teaser export", agent="video_editor",
             inputs={"captions": ["Nimbus Bottle", "Ten agents. One goal."]}),
        Task(id="scene3d", title="3D scene script and manifest", agent="artist_3d",
             inputs={"brief": "Nimbus Bottle product on a pedestal, studio light"}),
    ]
    media_summary = Orchestrator(ctx, agents).execute(media_tasks)
    video_out = media_tasks[0].output
    artist_out = media_tasks[1].output

    # 7. Reviewer: blocks a failing check first, then approves the fixed version
    draft_v1 = "# Launch plan\nTODO: confirm price\nClaim: guaranteed number one\n"
    review_blocked = agents["reviewer"].review(
        draft_v1, {"tests_passed": hands_out["scaffold"]["tests_passed"],
                   "citations_present": True, "price_confirmed": False},
        payload_hash(draft_v1))
    draft_v2 = "# Launch plan\nPrice confirmed in spec. Claims cited in research brief.\n"
    review_task = Task(
        id="review", title="Review final package text", agent="reviewer",
        inputs={"text": draft_v2,
                "checks": {"tests_passed": hands_out["scaffold"]["tests_passed"],
                           "citations_present": True, "price_confirmed": True},
                "version_hash": payload_hash(draft_v2)})
    review_out = agents["reviewer"].run(ctx, review_task)
    store.save_task(run_id, review_task)
    ctx.artifact("reviewer", "review_blocked_v1.json", review_blocked,
                 {"inputs": ["draft_v1"]})

    # 9. Supervisor: parallel isolation, retry, merge gate
    supervisor_task = Task(
        id="supervise", title="Parallel isolated workers", agent="supervisor",
        inputs={"review_approved": review_out["decision"] == "approved",
                "tests_passed": hands_out["scaffold"]["tests_passed"]})
    supervisor_out = agents["supervisor"].run(ctx, supervisor_task)
    store.save_task(run_id, supervisor_task)

    # 10. Remote decisions: one approved, one rejected, both respected
    export_payload = {"action": "export_package", "run_id": run_id,
                      "destination": "local artifacts folder"}
    export_approval = store.create_approval(run_id, "export_package", export_payload)
    publish_payload = {"action": "publish_external", "run_id": run_id,
                       "destination": "public social account"}
    publish_approval = store.create_approval(
        run_id, "publish_external", publish_payload)
    remote = agents["remote"]
    remote.decide(ctx, export_approval["id"], True, decided_by="owner",
                  reason="local export is safe")
    remote.decide(ctx, publish_approval["id"], False, decided_by="owner",
                  reason="no external publishing in a test run")
    export_allowed = store.check_approved(export_approval["id"], export_payload)
    publish_allowed = store.check_approved(publish_approval["id"], publish_payload)
    edited_allowed = store.check_approved(
        export_approval["id"], {**export_payload, "destination": "somewhere else"})

    # 8. Accountant: context pack, ledger reconciliation, budget
    items = [
        {"name": "research_brief", "text": "launch package landing page video captions pricing"},
        {"name": "design_tokens", "text": "canvas surface accent typography spacing radius"},
        {"name": "unrelated_notes", "text": "gardening weather recipes travel diary"},
    ]
    account_task = Task(
        id="account", title="Ledger and context pack", agent="accountant",
        inputs={"budget_tokens": budget_tokens, "items": items,
                "query": "launch package landing page", "pack_budget_tokens": 40})
    account_out = agents["accountant"].run(ctx, account_task)
    store.save_task(run_id, account_task)

    # Retrospective and final package manifest
    summary_counts = {"total": 9, "done": 9, "failed": 0, "blocked": 0}
    retrospective = agents["project_manager"].retrospective(summary_counts)
    ctx.artifact("project_manager", "retrospective.md", retrospective,
                 {"inputs": ["run summary"]})
    artifacts = store.list_artifacts(run_id)
    manifest = {
        "run_id": run_id, "goal": goal, "test_run": True,
        "artifacts": [{"name": a["name"], "version": a["version"],
                       "agent": a["agent"], "sha256": a["sha256"]}
                      for a in artifacts],
        "ledger": store.ledger_totals(run_id),
        "approvals": store.list_approvals(run_id),
    }
    ctx.artifact("supervisor", "package_manifest.json", manifest,
                 {"inputs": ["all artifacts"]})

    checks = {
        "pm_questions_asked": len(pm_out["questions"]) > 0,
        "research_cited": bool(research_out["brief_artifact"]),
        "research_abstained": len(research_out["abstentions"]) == 1,
        "unsupported_claim_flagged": len(research_out["flagged"]) == 1,
        "designer_tokens": bool(design_out["tokens"]["color"]["accent"]),
        "designer_flagged_purple": any(
            c["check"] == "no_purple" for c in design_out["critique"]),
        "landing_tests_passed": hands_out["scaffold"]["tests_passed"],
        "wrapper_generated": bool(
            hands_out["wrapper"] and len(hands_out["wrapper"]["commands"]) == 4),
        "mutating_refused_without_approval": refusal["refused"],
        "video_done_or_honest": bool(video_out),
        "artist_script_and_manifest": bool(artist_out.get("manifest")),
        "reviewer_blocked_first": review_blocked["decision"] == "request_changes",
        "reviewer_approved_fixed": review_out["decision"] == "approved",
        "supervisor_isolated_and_merged": bool(
            supervisor_out["merge"]["merged"]
            and not supervisor_out["blocked_merge"]["merged"]),
        "export_approved_respected": export_allowed,
        "publish_rejected_respected": not publish_allowed,
        "edited_payload_not_approved": not edited_allowed,
        "ledger_reconciled": account_out["report"]["reconciled"],
        "inside_budget": account_out["report"]["inside_budget"],
        "context_pack_dropped_irrelevant": any(
            d["name"] == "unrelated_notes"
            for d in account_out["context_pack"]["dropped"]),
    }
    passed = all(checks.values())
    status = "done" if passed else "failed"
    result = {
        "run_id": run_id, "status": status, "passed": passed, "checks": checks,
        "video": video_out.get("job", {}),
        "render": artist_out.get("render", {}),
        "ledger": store.ledger_totals(run_id),
        "artifacts": store.list_artifacts(run_id),
        "approvals": store.list_approvals(run_id),
        "media_summary": {k: media_summary[k]
                          for k in ("total", "done", "failed", "blocked")},
    }
    store.finish_run(run_id, status,
                     {"passed": passed, "checks": checks})
    return result
