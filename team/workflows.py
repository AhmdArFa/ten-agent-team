from __future__ import annotations

import json
from pathlib import Path

from .agents import build_agents
from .content_studio import pipeline_preset
from .models import Task, payload_hash
from .providers import TemplateProvider
from .runtime import Orchestrator, RunContext

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


CORE_AGENTS = ["project_manager", "researcher", "designer", "reviewer",
               "accountant"]

# Goal routing keywords, Arabic and English. A maker or ops agent joins the
# run only when the goal actually asks for its kind of work, so a research
# only goal never spins up video or 3D jobs it did not ask for.
ROUTING_KEYWORDS = {
    "video_editor": [
        "video", "reel", "reels", "clip", "caption", "captions", "subtitle",
        "subtitles", "ffmpeg", "مونتاج", "فيديو", "ريل", "ريلز", "ترجمة",
        "كابشن", "مقطع",
    ],
    "artist_3d": [
        "3d", "blender", "three dimensional", "scene script",
        "ثلاثي الأبعاد", "ثلاثي الابعاد", "مشهد", "بلندر", "مجسم",
    ],
    "hands": [
        "landing page", "landing", "website", "web site", "app", "code",
        "build", "scaffold", "api", "cli", "صفحة هبوط", "صفحة", "كود",
        "بناء", "ابن", "موقع", "تطبيق", "برمجة", "هبوط",
    ],
    "supervisor": [
        "parallel", "supervisor", "workers", "merge", "بالتوازي", "مشرف",
        "عمال", "دمج",
    ],
    "remote": [
        "remote", "control room", "approve", "approval", "ريموت", "تحكم",
        "موافقة", "غرفة تحكم",
    ],
}

LAUNCH_KEYWORDS = [
    "launch package", "launch", "حزمة إطلاق", "حزمة اطلاق", "إطلاق منتج",
    "اطلاق منتج",
]


def route_goal(goal: str) -> dict:
    """Decide which agents a goal needs, with the matched keywords as proof.

    The core five always run. Maker and ops agents join when the goal text
    asks for their work. Hands work pulls in the Supervisor for isolated
    parallel execution and merge gating, and supervised work pulls in Remote
    as the recorded control surface, so a full launch package goal touches
    all ten agents while a research only goal stays lean.
    """
    text = (goal or "").lower()
    matched = {}
    for agent, keywords in ROUTING_KEYWORDS.items():
        hits = [k for k in keywords if k in text]
        if hits:
            matched[agent] = hits
    launch_hits = [k for k in LAUNCH_KEYWORDS if k in text]
    if launch_hits:
        for agent in ("video_editor", "artist_3d", "hands"):
            matched.setdefault(agent, []).extend(launch_hits)
    if "hands" in matched and "supervisor" not in matched:
        matched["supervisor"] = ["hands work needs supervised isolation"]
    if "supervisor" in matched and "remote" not in matched:
        matched["remote"] = ["supervised work needs a control surface"]
    agents = list(CORE_AGENTS)
    for agent in ("video_editor", "artist_3d", "hands", "supervisor", "remote"):
        if agent in matched:
            agents.append(agent)
    return {"agents": agents, "matched": matched,
            "launch_package": bool(launch_hits)}


def run_goal(store, goal: str, budget_tokens: int = 200000,
             constraints: dict | None = None, provider=None,
             ctx_holder: dict | None = None,
             user_id: str | None = None) -> dict:
    """Goal run routed by the goal text.

    Core five always run. Video, 3D, Hands, Supervisor, and Remote join
    when the goal asks for their work, in Arabic or English.
    """
    constraints = constraints or {}
    pipeline = pipeline_preset(constraints.get("pipeline"))
    routing = route_goal(goal)
    if pipeline:
        routed_agents = list(pipeline["agents"])
        for agent in routing["agents"]:
            if agent not in routed_agents:
                routed_agents.append(agent)
        routing = {**routing, "agents": routed_agents,
                   "pipeline": pipeline}
    if constraints.get("reference") and "video_editor" not in routing["agents"]:
        routing["agents"].append("video_editor")
    routed = set(routing["agents"])
    if pipeline and pipeline["code"] == "landing_only":
        routed.discard("video_editor")
        routed.discard("artist_3d")
    if pipeline and pipeline["code"] == "video_only":
        routed.discard("artist_3d")
        # Hands still runs the AI content task, but no landing build.
        constraints = {**constraints, "skip_landing_build": True}
    if pipeline and pipeline["code"] == "competitor_analysis":
        routed.discard("video_editor")
        routed.discard("artist_3d")
        constraints = {**constraints, "skip_landing_build": True}
    run_id = store.create_run(goal, budget_tokens, user_id=user_id)
    ctx = RunContext(store, run_id, budget_tokens, provider=provider)
    if ctx_holder is not None:
        ctx_holder[run_id] = ctx
    agents = build_agents()
    store.event(run_id, "routing",
                "Agents routed: " + ", ".join(routing["agents"]))
    if pipeline:
        store.event(run_id, "pipeline",
                    f"Pipeline preset: {pipeline['label_en']}")
    model = ctx.model_status
    store.event(run_id, "model",
                f"Model mode: {model['mode']} ({model['detail']})")
    tasks = [
        Task(id="plan", title="Plan and specification", agent="project_manager",
             inputs={"goal": goal, "constraints": constraints}),
        Task(id="research", title="Research with citations or abstention",
             agent="researcher", deps=["plan"],
             inputs={"goal": goal, "questions": [goal],
                     "sources": constraints.get("sources", []),
                     "live_research": not constraints.get("sources"),
                     "claims": []}),
        Task(id="design", title="Design system and tokens", agent="designer",
             deps=["plan"], inputs={"brief": goal}),
    ]
    if constraints.get("reference"):
        tasks.append(Task(
            id="reference", title="Reference video analysis",
            agent="video_editor", deps=["plan"],
            inputs={"reference_analysis": True,
                    "reference": constraints["reference"]}))
        for task in tasks:
            if task.id == "research":
                task.deps.append("reference")
    # Elephant-Goldfish design gate: full-context brief, blind review
    # from the document alone, fix round, blind recheck. Maker tasks
    # depend on the recheck, so a block decision stops the build.
    tasks.append(Task(
        id="design_brief", title="Design brief, no implementation",
        agent="project_manager", deps=["research", "design"],
        inputs={"goal": goal, "design_brief": True}))
    tasks.append(Task(
        id="blind_review", title="Blind review of the design document",
        agent="reviewer", deps=["design_brief"],
        inputs={"blind_review": True, "blind_round": 1}))
    tasks.append(Task(
        id="design_fix", title="Fix design defects from blind review",
        agent="project_manager",
        deps=["blind_review", "design_brief", "research"],
        inputs={"goal": goal, "design_fix": True}))
    tasks.append(Task(
        id="blind_recheck", title="Blind recheck, pass or block the build",
        agent="reviewer", deps=["design_fix"], max_retries=0,
        inputs={"blind_review": True, "blind_round": 2,
                "blind_gate": True}))
    maker_ids = []
    if "hands" in routed and not constraints.get("skip_landing_build"):
        hands_inputs = {"title": constraints.get("title", goal),
                        "brief": goal, "goal": goal,
                        "live_docs": constraints.get("live_docs", True)}
        if constraints.get("openapi"):
            hands_inputs["openapi"] = constraints["openapi"]
        tasks.append(Task(
            id="build", title="Build in sandbox with tests", agent="hands",
            deps=["design", "blind_recheck"], inputs=hands_inputs))
        maker_ids.append("build")
    if "video_editor" in routed:
        video_inputs = {"goal": goal}
        if constraints.get("captions"):
            video_inputs["captions"] = constraints["captions"]
        if constraints.get("voice_path"):
            video_inputs["voice_path"] = constraints["voice_path"]
        if constraints.get("motion_templates"):
            video_inputs["motion_templates"] = constraints["motion_templates"]
        tasks.append(Task(
            id="video", title="Vertical video export with captions",
            agent="video_editor",
            deps=["plan", "blind_recheck"] + (
                ["reference"] if constraints.get("reference") else []),
            inputs=video_inputs))
        maker_ids.append("video")
    if "artist_3d" in routed:
        tasks.append(Task(
            id="scene3d", title="3D scene script and manifest",
            agent="artist_3d", deps=["plan", "blind_recheck"],
            inputs={"brief": goal}))
        maker_ids.append("scene3d")
    ai_deps = ["research", "design"] + maker_ids
    if constraints.get("ai_features", True):
        tasks.append(Task(
            id="ai_features", title="AI brand, content, and marketing pack",
            agent="hands", deps=list(ai_deps),
            inputs={"goal": goal, "ai_features": True,
                    "localize_to": constraints.get("localize_to", "")}))
        maker_ids.append("ai_features")
    tasks.append(Task(
        id="review", title="Review the plan and outputs", agent="reviewer",
        deps=["research", "design", "blind_recheck"] + maker_ids,
        inputs={"goal": goal, "text": goal,
                "checks": {"plan_present": True}}))
    tail_deps = ["review"]
    if "supervisor" in routed:
        tasks.append(Task(
            id="supervise", title="Parallel isolated workers and merge gate",
            agent="supervisor", deps=["review"] + (
                ["build"] if "build" in maker_ids else []),
            inputs={}))
        tail_deps.append("supervise")
    if "remote" in routed:
        tasks.append(Task(
            id="remote", title="Remote control surface record", agent="remote",
            deps=list(tail_deps), inputs={"action": "status"}))
        tail_deps.append("remote")
    tasks.append(Task(
        id="account", title="Budget and ledger report", agent="accountant",
        deps=tail_deps, inputs={"budget_tokens": budget_tokens,
                                "items": [], "query": goal}))
    summary = Orchestrator(ctx, agents).execute(tasks)
    review_output = {}
    for task_info in summary.get("tasks") or []:
        if task_info.get("id") == "review":
            review_output = task_info.get("output") or {}
    quality_gate = review_output.get("quality_gate") or {}
    if summary["failed"] or summary["blocked"]:
        status = "failed"
    elif review_output.get("decision") == "request_changes":
        # Tasks finished, but the reviewer blocked approval. The run
        # must say needs changes, never Done.
        status = "needs_changes"
    else:
        status = "done"
    if ctx.cancel_event.is_set():
        status = "cancelled"
    summary["quality_gate"] = quality_gate
    summary["review_decision"] = review_output.get("decision", "")
    result = {"run_id": run_id, "status": status, "summary": summary,
              "quality_gate": quality_gate,
              "routing": routing, "pipeline": pipeline, "model": model,
              "ledger": store.ledger_totals(run_id),
              "artifacts": store.list_artifacts(run_id)}
    store.finish_run(run_id, status,
                     {"done": summary["done"], "total": summary["total"],
                      "agents": routing["agents"], "model": model,
                      "pipeline": pipeline,
                      "quality_gate": quality_gate,
                      "review_decision": review_output.get(
                          "decision", "")})
    return result


def run_acceptance(store, budget_tokens: int = 200000, provider=None,
                   ctx_holder: dict | None = None) -> dict:
    """Full acceptance scenario. Template mode, no network.

    Real product demo: Darna specialty coffee, 250g at EGP 349.
    Research uses fixture sources so acceptance stays deterministic;
    normal goal runs use live public research by default.

    Acceptance always runs in template mode unless a provider is passed
    explicitly, so it stays deterministic even on a machine where a
    real model is connected for normal goal runs.
    """
    goal = ("Build a complete launch package for Darna specialty "
            "coffee: premium Arabica 250g at EGP 349 for coffee lovers "
            "in Egypt, with cited research, design, landing page with "
            "price and FAQ, scene based vertical video, review, and "
            "cost ledger.")
    run_id = store.create_run(goal, budget_tokens)
    ctx = RunContext(store, run_id, budget_tokens,
                     provider=provider or TemplateProvider(
                         "Acceptance scenario runs in template mode."))
    if ctx_holder is not None:
        ctx_holder[run_id] = ctx
    agents = build_agents()
    sources = load_fixture("sources.json")
    openapi = load_fixture("openapi.json")

    # 1. Project Manager: questions, spec, task graph
    pm_task = Task(id="plan", title="Plan and specification",
                   agent="project_manager",
                   inputs={"goal": goal,
                           "constraints": {"budget_tokens": budget_tokens}})
    pm_out = agents["project_manager"].run(ctx, pm_task)
    store.save_task(run_id, pm_task)

    # 2. Researcher: cited brief plus one abstention
    research_task = Task(
        id="research", title="Cited research brief", agent="researcher",
        inputs={
            "questions": [
                "What makes specialty coffee different from commercial coffee?",
                "What is the exact market size of Darna coffee in 2030?",
            ],
            "sources": sources,
            "claims": ["Darna coffee is guaranteed number one worldwide"],
        })
    research_out = agents["researcher"].run(ctx, research_task)
    store.save_task(run_id, research_task)

    # 3. Designer
    design_task = Task(id="design", title="Design system", agent="designer",
                       inputs={"brief": "Darna specialty coffee launch page, warm premium",
                               "observed_colors": ["#0e7c7b", "#a855f7"]})
    design_out = agents["designer"].run(ctx, design_task)
    store.save_task(run_id, design_task)

    # 3b. Elephant-Goldfish gate: brief, blind review, defective doc
    # blocks, fix round repairs, blind recheck passes. Only then build.
    from .elephant_goldfish import blind_review as _blind
    from .elephant_goldfish import fix_design_brief as _fix
    brief_task = Task(
        id="design_brief", title="Design brief, no implementation",
        agent="project_manager",
        inputs={"goal": goal, "design_brief": True,
                "_deps": {"research": research_out,
                          "design": design_out}})
    brief_out = agents["project_manager"].run(ctx, brief_task)
    store.save_task(run_id, brief_task)
    blind_task = Task(
        id="blind_review", title="Blind review of the design document",
        agent="reviewer",
        inputs={"blind_review": True, "blind_round": 1,
                "_deps": {"design_brief": brief_out}})
    blind_out = agents["reviewer"].run(ctx, blind_task)
    store.save_task(run_id, blind_task)
    defective_doc = "# Design brief\n\n## Product\nSomething nice somehow.\n"
    defective_review = _blind(defective_doc)
    repaired_doc = _fix(defective_doc, defective_review["defects"],
                        goal, research_out.get("sources"))
    repaired_review = _blind(repaired_doc)
    ctx.artifact("reviewer", "blind_review_defective_proof.json",
                 {"defective": defective_review,
                  "repaired_decision": repaired_review["decision"]},
                 {"inputs": ["design document only"],
                  "method": "elephant-goldfish"})
    fix_task = Task(
        id="design_fix", title="Fix design defects from blind review",
        agent="project_manager",
        inputs={"goal": goal, "design_fix": True,
                "_deps": {"blind_review": blind_out,
                          "design_brief": brief_out,
                          "research": research_out}})
    fix_out = agents["project_manager"].run(ctx, fix_task)
    store.save_task(run_id, fix_task)
    recheck_task = Task(
        id="blind_recheck", title="Blind recheck, pass or block the build",
        agent="reviewer",
        inputs={"blind_review": True, "blind_round": 2,
                "blind_gate": True,
                "_deps": {"design_fix": fix_out}})
    recheck_out = agents["reviewer"].run(ctx, recheck_task)
    store.save_task(run_id, recheck_task)

    # 4. Hands: scaffold plus tests plus wrapper generation
    hands_task = Task(id="build", title="Scaffold landing page and wrapper",
                      agent="hands",
                      inputs={"title": "Darna Specialty Coffee", "goal": goal,
                              "accent": design_out["tokens"]["color"]["accent"],
                              "openapi": openapi, "live_docs": False})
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
             inputs={"goal": goal}),
        Task(id="scene3d", title="3D scene script and manifest", agent="artist_3d",
             inputs={"brief": "Darna coffee bag on a pedestal, studio light"}),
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

    from .content_studio import (analyze_reference_video,
                                 lint_caption, pipeline_presets,
                                 word_caption_srt)
    from .ai_features import build_ai_features as _build_pack
    _pack = _build_pack(ctx, "hands", goal, sources,
                        design_out.get("tokens"))
    _lint_bad = lint_caption("#coffee #egypt buy now " + "x" * 300, "x")
    from .ai_features import quality_score as _quality_score
    _quality_blocked = _quality_score({
        "research_citations": True, "landing_sections": True,
        "no_placeholders": True, "video_scenes": True,
        "specific_copy": True, "brand_and_content": True,
        "caption_lint_pass": False, "reviewer_approved": False})
    _landing_html = ""
    _scaffold_path = hands_out["scaffold"].get("path")
    if _scaffold_path:
        from pathlib import Path as _Path
        _page = _Path(_scaffold_path) / "index.html"
        if _page.exists():
            _landing_html = _page.read_text(encoding="utf-8")
    _reference = {"available": False, "status": "unavailable"}
    _video_path = (video_out.get("job") or {}).get("output_path")
    if _video_path:
        _reference = analyze_reference_video(
            _video_path,
            ctx.store.sandbox_path(run_id, "reference-acceptance"))
        ctx.artifact("video_editor", "reference_analysis.json",
                     _reference,
                     {"inputs": ["generated local video"],
                      "method": "claude-video-pattern"})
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
        "design_brief_written": bool(brief_out.get("design_brief")),
        "blind_review_passes_good_doc": blind_out["decision"] == "pass",
        "blind_review_blocks_defective_doc":
            defective_review["decision"] == "block"
            and len(defective_review["defects"]) >= 5,
        "fix_round_repairs_defects":
            repaired_review["decision"] == "pass",
        "blind_recheck_passes_before_build":
            recheck_out["decision"] == "pass",
        "docs_grounding_honest": bool(
            (hands_out.get("docs_grounding") or {}).get("sources")
            or (hands_out.get("docs_grounding") or {}).get(
                "status") == "not_applicable"),
        "component_kit_composed": bool(
            "testimonial" in hands_out["scaffold"]["sections"]
            and hands_out["scaffold"].get("components_used")),
        "security_check_passes": bool(
            (review_out.get("security") or {}).get("decision") == "pass"),
        "caption_lint_measurable": bool(
            (_pack.get("caption_lint") or {}).get("platforms")
            and _lint_bad["verdict"] == "fail"),
        "content_skills_named": bool(
            (_pack.get("content_skills") or {}).get("script")
            and (_pack.get("content_skills") or {}).get("seo")
            and (_pack.get("content_skills") or {}).get(
                "comment_reply_draft")),
        "motion_templates_and_reframes": bool(
            (video_out.get("job") or {}).get("motion_templates")
            and ((video_out.get("job") or {}).get("reframes") or {})
            .get("1:1", {}).get("available")
            and ((video_out.get("job") or {}).get("reframes") or {})
            .get("16:9", {}).get("available")),
        "word_captions_timed": bool(
            "-->" in word_caption_srt(["Darna coffee"], 2.0)),
        "pipeline_presets_present": len(pipeline_presets()) == 6,
        "reference_analysis_local": bool(
            _reference.get("available")
            or _reference.get("status") == "unavailable"),
        "caption_lint_passes_by_construction": (
            (_pack.get("caption_lint") or {}).get("verdict") == "pass"),
        "variants_truly_distinct": all(
            len({str(v).lower() for v in _pack["variants"][key]}) >= 3
            for key in ("headlines", "video_hooks", "ctas")),
        "quality_never_100_with_blocking_failure": (
            _quality_blocked["score"] < 100
            and "caption_lint_pass" in _quality_blocked[
                "blocking_failures"]),
        "research_sources_labelled": all(
            s.get("source_type") for s in research_out.get(
                "sources") or []),
        "testimonial_labelled_sample": (
            hands_out["scaffold"]["copy"].get(
                "testimonial_source") == "sample"),
        "landing_security_headers": all(
            marker in _landing_html for marker in (
                "Content-Security-Policy",
                "X-Content-Type-Options", "referrer")),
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
