from __future__ import annotations

import json
import re

from ..models import (AgentContract, BudgetExceeded, Task, estimate_tokens,
                      goal_language, language_name)
from ..elephant_goldfish import (blind_review, build_design_brief,
                                 fix_design_brief)
from ..quality import (NO_PLACEHOLDER_RULE, blocking,
                       check_landing_html, sanitize_copy)
from ..reel_features import security_scan
from ..research import classify_sources
from ..ai_features import quality_score
from ..runtime import BaseAgent


class ProjectManager(BaseAgent):
    contract = AgentContract(
        name="project_manager", role_ar="مدير المشروع", role_en="Project Manager",
        skills=["intake", "spec", "task_graph", "retrospective"],
        allowed_tools=["model", "artifact_write", "memory_write"],
        permission_scope="read and draft only, no external actions",
        input_schema={"goal": "str", "constraints": "dict"},
        output_schema={"questions": "list", "spec": "str", "tasks": "list"},
        budget_tokens=20000,
        failure_modes=["vague goal", "missing acceptance criteria"],
        inspired_by="superpowers (role inspiration only, own implementation)",
    )

    def clarifying_questions(self, goal: str, constraints: dict) -> list:
        questions = []
        text = goal.lower()
        if not constraints.get("audience") and "audience" not in text:
            questions.append("Who is the audience or user of the result?")
        if not constraints.get("deadline") and "deadline" not in text:
            questions.append("What is the deadline?")
        if not constraints.get("budget_tokens"):
            questions.append("What token and cost budget should the team stay inside?")
        if len(goal.split()) < 6:
            questions.append("What does success look like in one measurable sentence?")
        return questions

    def spec(self, goal: str, constraints: dict, questions: list) -> str:
        lines = [
            "# Specification", "",
            f"Goal: {goal}", "",
            "## Scope",
            "- Deliver the goal as versioned artifacts with provenance.",
            "- Every external or mutating action needs explicit approval.", "",
            "## Non goals",
            "- No publishing, sending, spending, or connecting real accounts.", "",
            "## Constraints",
        ]
        for k, v in (constraints or {}).items():
            lines.append(f"- {k}: {v}")
        lines += ["", "## Open questions"]
        lines += [f"- {q}" for q in questions] or ["- none"]
        lines += [
            "", "## Acceptance criteria",
            "- All planned tasks done or honestly reported as failed or blocked.",
            "- Ledger reconciles with recorded calls and stays inside budget.",
            "- Reviewer approval recorded for the exact final version.",
        ]
        return "\n".join(lines) + "\n"

    def task_graph(self, goal: str) -> list:
        return [
            {"id": "research", "title": "Research with citations", "agent": "researcher", "deps": []},
            {"id": "design", "title": "Design system and tokens", "agent": "designer", "deps": []},
            {"id": "build", "title": "Build in sandbox with tests", "agent": "hands", "deps": ["design"]},
            {"id": "video", "title": "Video export job", "agent": "video_editor", "deps": ["design"]},
            {"id": "scene3d", "title": "3D scene script and manifest", "agent": "artist_3d", "deps": ["design"]},
            {"id": "review", "title": "Review plan and outputs", "agent": "reviewer",
             "deps": ["research", "build", "video", "scene3d"]},
            {"id": "account", "title": "Budget and ledger report", "agent": "accountant",
             "deps": ["review"]},
        ]

    def retrospective(self, summary: dict) -> str:
        return (
            "# Retrospective\n\n"
            f"- Tasks total: {summary.get('total', 0)}\n"
            f"- Done: {summary.get('done', 0)}\n"
            f"- Failed: {summary.get('failed', 0)}\n"
            f"- Blocked: {summary.get('blocked', 0)}\n"
            "- Lesson recorded: acceptance checks and approval gates caught "
            "problems before any external action.\n"
        )

    def run_design_brief(self, ctx, task: Task) -> dict:
        """Elephant: full-context design brief, no implementation."""
        self.use_tool("model")
        goal = task.inputs.get("goal", "")
        deps = task.inputs.get("_deps") or {}
        sources = (deps.get("research") or {}).get("sources") or []
        tokens = (deps.get("design") or {}).get("tokens")
        template_brief = build_design_brief(goal, sources, tokens)
        lang = language_name(goal_language(goal))
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\n"
            f"Research sources: {json.dumps(sources, ensure_ascii=False)}\n"
            f"Design tokens: {json.dumps(tokens, ensure_ascii=False)}\n\n"
            "Write a design brief in Markdown, design only, no "
            "implementation code. A blind reviewer with no prior "
            "context will read only this document, so it must answer "
            "everything on its own. Required sections, exact headings: "
            "Product, Audience, Price and offer, Deliverables, Landing "
            "page sections, Video scenes, Research evidence, Acceptance "
            "criteria, Non goals, Risks and missing facts. Landing "
            "sections must name hero, benefits, how, price, faq, cta in "
            "order. Video must name 4 scenes and duration. Price must "
            "be a concrete number from the goal, or explicitly not "
            "stated with do not invent handling. Do not invent facts. "
            + NO_PLACEHOLDER_RULE,
            system=(f"You are the elephant in an Elephant-Goldfish "
                    f"design gate. Write in {lang}. Concrete, complete, "
                    "self contained."),
            fallback=template_brief)
        brief = sanitize_copy(generated["text"])
        # A model brief that drops required sections is kept as is:
        # the blind reviewer will flag the defects and the fix round
        # repairs them before building. That is the method working.
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "design_brief.md", brief,
                           {"inputs": ["goal", "research", "design"],
                            "tools": ["model"], "mode": generated["mode"],
                            "model": generated["model"],
                            "method": "elephant-goldfish"})
        return {"design_brief": brief, "brief_artifact": art["id"],
                "mode": generated["mode"], "acceptance_passed": bool(brief)}

    def run_design_fix(self, ctx, task: Task) -> dict:
        """Elephant fix round after blind review defects."""
        self.use_tool("artifact_write")
        goal = task.inputs.get("goal", "")
        deps = task.inputs.get("_deps") or {}
        blind = deps.get("blind_review") or {}
        original = (deps.get("design_brief") or {}).get("design_brief", "")
        sources = task.inputs.get("sources") or (
            (deps.get("research") or {}).get("sources") or [])
        fixed = fix_design_brief(original, blind.get("defects", []),
                                 goal, sources)
        art = ctx.artifact(self.contract.name, "design_brief_fixed.md",
                           fixed,
                           {"inputs": ["design_brief.md", "blind_review"],
                            "tools": ["artifact_write"],
                            "method": "elephant-goldfish",
                            "defects_fixed": len(blind.get("defects", []))})
        return {"design_brief": fixed, "brief_artifact": art["id"],
                "defects_fixed": len(blind.get("defects", [])),
                "acceptance_passed": bool(fixed)}

    def run(self, ctx, task: Task) -> dict:
        if task.inputs.get("design_brief"):
            return self.run_design_brief(ctx, task)
        if task.inputs.get("design_fix"):
            return self.run_design_fix(ctx, task)
        self.use_tool("model")
        goal = task.inputs.get("goal", "")
        constraints = task.inputs.get("constraints", {})
        questions = self.clarifying_questions(goal, constraints)
        template_spec = self.spec(goal, constraints, questions)
        graph = self.task_graph(goal)
        lang = language_name(goal_language(goal))
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\n"
            f"Constraints: {json.dumps(constraints, ensure_ascii=False)}\n"
            f"Open questions: {questions}\n\n"
            "Write the specification in Markdown with these sections: "
            "Goal, Scope, Non goals, Deliverables, Task breakdown "
            "(one line per task with the owning role), Acceptance "
            "criteria. Be concrete about this goal. Do not invent "
            "numbers, prices, deadlines, or facts that are not in the "
            "goal. No publishing, sending, or spending without approval. "
            + NO_PLACEHOLDER_RULE,
            system=(f"You are the project manager of a ten agent team. "
                    f"Write in {lang}. Short, concrete, no filler."),
            fallback=template_spec)
        spec = sanitize_copy(generated["text"])
        if generated["mode"] == "template":
            spec = ("<!-- Template mode: no model connected, this spec "
                    "comes from code templates. -->\n" + spec)
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "spec.md", spec,
                           {"inputs": ["goal"], "tools": ["model"],
                            "mode": generated["mode"],
                            "model": generated["model"]})
        ctx.artifact(self.contract.name, "task_graph.json", graph,
                     {"inputs": ["spec.md"]})
        return {"questions": questions, "spec_artifact": art["id"],
                "spec": spec, "mode": generated["mode"],
                "tasks": graph, "acceptance_passed": bool(spec and graph)}


class Researcher(BaseAgent):
    contract = AgentContract(
        name="researcher", role_ar="الباحث", role_en="Researcher",
        skills=["cited_brief", "trend_scan", "competitor_scan", "abstention"],
        allowed_tools=["model", "artifact_write", "source_read", "mcp"],
        permission_scope="read sources only, no external writes",
        input_schema={"questions": "list", "sources": "list"},
        output_schema={"brief": "str", "abstentions": "list", "flagged": "list"},
        budget_tokens=20000,
        failure_modes=["missing evidence", "conflicting sources"],
        inspired_by="last30days-skill and Agent-Reach patterns (role inspiration only, own implementation)",
    )

    def brief(self, questions: list, sources: list,
              retrieved_for_question: bool = False) -> dict:
        """Every claim carries a citation. No citation, no claim."""
        lines = ["# Research brief", ""]
        if sources and not any(
                s.get("source_type") == "product_evidence"
                for s in sources):
            lines += [
                "Evidence scope: market context only. These sources "
                "describe the market, competitors, marketplaces, or "
                "general reference material. They do not prove claims "
                "about this specific product.", ""]
        abstentions = []
        flagged = []
        for q in questions:
            q_words = {w for w in re.findall(r"[a-z0-9\u0600-\u06ff]+", q.lower()) if len(w) > 3}
            matches = []
            for i, s in enumerate(sources, start=1):
                text = f"{s.get('title', '')} {s.get('text', '')}".lower()
                overlap = sum(1 for w in q_words if w in text)
                if overlap >= 2:
                    matches.append((overlap, i, s))
            matches.sort(reverse=True, key=lambda x: x[0])
            if not matches and retrieved_for_question and sources:
                # Sources were retrieved for this exact question by live
                # research, so they are the evidence set even when the
                # question language differs from the source language.
                matches = [(0, i, s) for i, s in enumerate(sources, start=1)]
            lines.append(f"## {q}")
            if not matches:
                abstentions.append(q)
                lines.append(
                    "Abstention: no source in the provided set supports an answer. "
                    "Needed to resolve: a dated, attributable source on this question.")
                lines.append("")
                continue
            for _, i, s in matches[:3]:
                lines.append(
                    f"- {s.get('text', '').strip()} [S{i}] "
                    f"({s.get('title', 'untitled')}, "
                    f"{s.get('source_type', 'reference')}, "
                    f"relevance {s.get('relevance_score', 0)}, "
                    f"{s.get('date_display') or s.get('date') or 'undated'}, "
                    f"{s.get('url', 'no url')})"
                )
            lines.append("")
        lines.append("## Sources")
        for i, s in enumerate(sources, start=1):
            lines.append(
                f"- [S{i}] {s.get('title', '')} "
                f"[{s.get('source_type', 'reference')}, relevance "
                f"{s.get('relevance_score', 0)}] "
                f"({s.get('date_display') or s.get('date') or 'undated'}) "
                f"{s.get('url', '')}")
        return {"brief": "\n".join(lines) + "\n", "abstentions": abstentions,
                "flagged": flagged}

    def flag_unsupported(self, claims: list, sources: list) -> list:
        corpus = " ".join(
            f"{s.get('title', '')} {s.get('text', '')}".lower() for s in sources)
        flagged = []
        for claim in claims:
            words = [w for w in re.findall(r"[a-z0-9\u0600-\u06ff]+", claim.lower()) if len(w) > 4]
            supported = words and sum(1 for w in words if w in corpus) >= max(2, len(words) // 2)
            if not supported:
                flagged.append({"claim": claim, "reason": "no supporting source"})
        return flagged

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("source_read")
        questions = task.inputs.get("questions", [])
        sources = list(task.inputs.get("sources", []))
        claims = task.inputs.get("claims", [])
        research_origin = "provided" if sources else ""
        research_detail = ""
        retrieved = False
        if not sources and task.inputs.get("live_research"):
            # Live public research: Agent-Reach when the operator
            # installed and enabled it, else a configured read only MCP
            # search tool, else honest abstention below. No LinkedIn,
            # no cookies, no logged in access, ever.
            self.use_tool("mcp")
            query = task.inputs.get("goal", "") or " ".join(questions)
            live = ctx.research_sources(self.contract.name, query)
            sources = live["sources"]
            research_origin = live["origin"]
            research_detail = live["detail"]
            retrieved = bool(sources)
        goal_text = task.inputs.get("goal", "") or " ".join(questions)
        sources = classify_sources(sources, goal_text)
        evidence_scope = (
            "product_evidence" if any(
                s.get("source_type") == "product_evidence"
                for s in sources)
            else "market_context_only" if sources else "no_sources")
        result = self.brief(questions, sources,
                            retrieved_for_question=retrieved)
        result["evidence_scope"] = evidence_scope
        if not sources and research_detail:
            result["brief"] = (
                result["brief"].rstrip()
                + f"\n\nLive research note: {research_detail}\n")
        result["flagged"] = self.flag_unsupported(claims, sources)
        mode = "template"
        model_name = ""
        if sources:
            # Synthesis only from the provided sources. Without sources
            # the researcher abstains and the model is not even called,
            # so it can never fill the gap with invented evidence.
            self.use_tool("model")
            source_block = "\n".join(
                f"[S{i}] {s.get('title', 'untitled')} "
                f"[{s.get('source_type', 'reference')}, relevance "
                f"{s.get('relevance_score', 0)}] "
                f"({s.get('date_display') or 'undated'}, "
                f"{s.get('url', 'no url')}): "
                f"{s.get('text', '')}"
                for i, s in enumerate(sources, start=1))
            lang = language_name(goal_language(
                task.inputs.get("goal", "") or " ".join(questions)))
            generated = ctx.generate(
                self.contract.name,
                f"Questions:\n" + "\n".join(f"- {q}" for q in questions)
                + f"\n\nSources:\n{source_block}\n\n"
                "Write a short research brief in Markdown answering only "
                "what these sources support. Every factual claim must end "
                "with its citation like [S1]. If a question is not "
                "answered by the sources, write an explicit abstention "
                "for it. Never add facts, numbers, or sources that are "
                "not listed above. Competitor, marketplace, and "
                "reference sources are market context only: never "
                "claim they support this specific product. State "
                "market context only when there is no product "
                "evidence source. " + NO_PLACEHOLDER_RULE,
                system=(f"You are the researcher of a ten agent team. "
                        f"Write in {lang}. Citations or abstention, "
                        "nothing else."),
                fallback=result["brief"])
            # Only accept model text that actually cites. A synthesis
            # without citations is discarded for the deterministic brief.
            if generated["mode"] == "model" and "[S" in generated["text"]:
                sources_list = "\n".join(
                    f"- [S{i}] {s.get('title', '')} "
                    f"[{s.get('source_type', 'reference')}] "
                    f"({s.get('date_display') or 'undated'}) "
                    f"{s.get('url', '')}"
                    for i, s in enumerate(sources, start=1))
                result["brief"] = (sanitize_copy(generated["text"])
                                   + "\n\n## Sources\n" + sources_list + "\n")
                mode = "model"
                model_name = generated["model"]
            elif generated["mode"] == "model":
                ctx.log(self.contract.name,
                        "Model synthesis had no citations, kept the "
                        "deterministic cited brief")
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "research_brief.md", result["brief"],
                           {"inputs": ["sources"], "tools": ["source_read"],
                            "evidence_scope": evidence_scope,
                "abstentions": result["abstentions"],
                            "mode": mode, "model": model_name,
                            "research_origin": research_origin})
        public_sources = [
            {"title": s.get("title", ""), "url": s.get("url", ""),
             "date": s.get("date_display", ""),
             "date_display": s.get("date_display", ""),
             "source_type": s.get("source_type", "reference"),
             "relevance_score": s.get("relevance_score", 0),
             "origin": s.get("origin", research_origin)}
            for s in sources]
        sources_art = ctx.artifact(
            self.contract.name, "research_sources.json",
            {"origin": research_origin, "detail": research_detail,
             "evidence_scope": evidence_scope,
             "sources": public_sources},
            {"inputs": ["research_brief.md"], "tools": ["source_read"]})
        return {"brief_artifact": art["id"],
                "sources_artifact": sources_art["id"],
                "sources": public_sources,
                "research_origin": research_origin,
                "research_detail": research_detail,
                "evidence_scope": evidence_scope,
                "abstentions": result["abstentions"],
                "flagged": result["flagged"], "mode": mode,
                "acceptance_passed": "[S" in result["brief"] or bool(result["abstentions"])}


class Reviewer(BaseAgent):
    contract = AgentContract(
        name="reviewer", role_ar="المراجع", role_en="Reviewer",
        skills=["annotate", "checks", "approve", "request_changes"],
        allowed_tools=["artifact_read", "artifact_write", "checks_run", "model"],
        permission_scope="review and block only, never edits the reviewed version",
        input_schema={"text": "str", "checks": "dict", "version_hash": "str"},
        output_schema={"annotations": "list", "decision": "str"},
        budget_tokens=10000,
        failure_modes=["failing checks", "version mismatch"],
        inspired_by="Plannotator (role inspiration only, own implementation)",
    )

    PATTERNS = [
        (re.compile(r"\bTODO\b|\bFIXME\b"), "medium", "Unresolved TODO or FIXME."),
        (re.compile(r"(?i)(api[_-]?key|password|secret)\s*[:=]\s*\S+"),
         "critical", "Possible hardcoded secret. Remove and rotate."),
        (re.compile(r"(?i)\b(guaranteed|100%|best in the world|number one)\b"),
         "high", "Unsupported superlative claim. Add evidence or remove."),
        (re.compile(r"(?i)\b(salary|salaries|payroll)\b"),
         "high", "Sensitive pay data mention. Confirm policy before use."),
    ]

    def annotate(self, text: str) -> list:
        annotations = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            for pat, severity, message in self.PATTERNS:
                if pat.search(line):
                    annotations.append({
                        "line": lineno, "severity": severity,
                        "message": message, "excerpt": line.strip()[:160],
                        "suggested_fix": "Fix this line, then request a new review "
                                         "of the exact new version.",
                    })
        return annotations

    def review(self, text: str, checks: dict, version_hash: str,
               reviewed_hash: str | None = None) -> dict:
        annotations = self.annotate(text)
        failing = [k for k, v in (checks or {}).items() if not v]
        critical = [a for a in annotations if a["severity"] == "critical"]
        if reviewed_hash is not None and reviewed_hash != version_hash:
            decision = "request_changes"
            reason = "version mismatch: reviewed hash does not match current version"
        elif failing:
            decision = "request_changes"
            reason = f"failing checks block approval: {', '.join(failing)}"
        elif critical:
            decision = "request_changes"
            reason = "critical annotations block approval"
        else:
            decision = "approved"
            reason = "checks pass and no critical annotations"
        return {"annotations": annotations, "decision": decision,
                "reason": reason, "failing_checks": failing,
                "version_hash": version_hash}

    def run_blind_review(self, ctx, task: Task) -> dict:
        """Goldfish: blind review of the design document only.

        Isolation is structural: this branch reads only the design
        document from its dependency output. The goal, chat, and
        constraints are never passed in, and the model prompt below
        is built from the document alone.
        """
        self.use_tool("checks_run")
        deps = task.inputs.get("_deps") or {}
        doc = ""
        for dep in deps.values():
            if isinstance(dep, dict) and dep.get("design_brief"):
                doc = dep["design_brief"]
                break
        result = blind_review(doc)
        result["round"] = task.inputs.get("blind_round", 1)
        # Model enrichment, document only. The deterministic checks
        # above own the pass or block decision; the model can only add
        # questions a fresh reader would ask.
        self.use_tool("model")
        generated = ctx.generate(
            self.contract.name,
            "You have no prior context. Read only this design document "
            "and list up to 5 questions you cannot answer from it, one "
            "per line. If everything is answerable, write: none.\n\n"
            + doc,
            system="You are a blind reviewer. The document is your "
                   "only context. Never assume facts outside it.",
            fallback="none")
        extra = []
        if generated["mode"] == "model":
            for line in generated["text"].splitlines():
                line = line.strip(" -*")
                if line and line.lower() != "none" and "?" in line:
                    extra.append(line[:200])
        result["model_questions"] = extra[:5]
        result["mode"] = generated["mode"]
        self.use_tool("artifact_write")
        name = ("blind_review.json" if result["round"] == 1
                else "blind_review_recheck.json")
        art = ctx.artifact(self.contract.name, name, result,
                           {"inputs": ["design document only"],
                            "tools": ["checks_run"],
                            "method": "elephant-goldfish"})
        result["blind_artifact"] = art["id"]
        if task.inputs.get("blind_gate"):
            # Final gate before building: a block decision fails this
            # task, which blocks every dependent maker task.
            result["acceptance_passed"] = result["decision"] == "pass"
            result["acceptance_detail"] = (
                "blind review blocked the build: "
                + "; ".join(d["detail"] for d in result["defects"][:3]))
        else:
            result["acceptance_passed"] = True
        return result

    def run(self, ctx, task: Task) -> dict:
        if task.inputs.get("blind_review"):
            return self.run_blind_review(ctx, task)
        self.use_tool("checks_run")
        text = task.inputs.get("text", "")
        checks = dict(task.inputs.get("checks", {}))
        deps = task.inputs.get("_deps") or {}
        if "build" in deps:
            checks["landing_tests_passed"] = bool(
                (deps["build"].get("scaffold") or {}).get("tests_passed"))
        if "video" in deps:
            checks["video_done_or_honest"] = bool(deps["video"].get("job"))
        if "scene3d" in deps:
            checks["scene_script_and_manifest"] = bool(
                deps["scene3d"].get("manifest"))
        if "research" in deps:
            checks["research_brief_present"] = bool(
                deps["research"].get("brief_artifact"))
            if deps["research"].get("sources"):
                checks["research_citations_present"] = True
        if "video" in deps:
            job = deps["video"].get("job") or {}
            if job.get("available"):
                probe = job.get("probe") or {}
                checks["video_scenes_and_duration"] = bool(
                    job.get("scene_count", 0) >= 4
                    and probe.get("duration_s", 0) >= 10)
        if "video" in deps:
            job = deps["video"].get("job") or {}
            scenes = job.get("scenes") or job.get("captions") or []
            goal_for_lang = task.inputs.get("goal", "")
            if scenes and goal_for_lang:
                arabic_goal = goal_language(goal_for_lang) == "ar"
                checks["video_caption_language"] = all(
                    (any("\u0600" <= ch <= "\u06ff" for ch in str(sc))
                     and not re.search(r"[A-Za-z]", str(sc)))
                    if arabic_goal else
                    not any("\u0600" <= ch <= "\u06ff"
                            for ch in str(sc))
                    for sc in scenes)
                timing = job.get("caption_timing") or {}
                probe = job.get("probe") or {}
                if timing and probe.get("duration_s"):
                    checks["video_captions_cover_duration"] = bool(
                        timing.get("last_caption_end_s", 0)
                        >= min(probe["duration_s"],
                               job.get("duration_target_s", 0)) - 0.6)
        if "blind_recheck" in deps:
            checks["blind_review_passed"] = (
                deps["blind_recheck"].get("decision") == "pass")
        if "ai_features" in deps:
            pack = deps["ai_features"].get("ai_features") or {}
            if "build" in deps or "video" in deps:
                quality = pack.get("quality") or {}
                # Missing optional outputs lower the score without
                # blocking. A blocking defect always blocks.
                checks["ai_quality_score"] = bool(
                    quality.get("score", 0) >= 70
                    or not quality.get("blocking_failures"))
            checks["brand_and_content_present"] = bool(
                pack.get("brand_kit") and pack.get("content_pack"))
            lint = pack.get("caption_lint") or {}
            if lint:
                checks["caption_lint_not_fail"] = (
                    lint.get("verdict") == "pass")
            variants = pack.get("variants") or {}
            if variants:
                checks["variants_distinct"] = all(
                    len({str(v).strip().lower()
                         for v in variants.get(key) or []}) >= 3
                    for key in ("headlines", "video_hooks", "ctas"))
        # Concrete UI quality checks on the produced landing page:
        # contrast, heading hierarchy, alt text, control labels, RTL.
        # Blocking findings fail a named check and become annotations,
        # so approval cannot pass a page with a real accessibility flaw.
        ui_findings = []
        landing_html = task.inputs.get("landing_html", "")
        if not landing_html and "build" in deps:
            scaffold_path = (deps["build"].get("scaffold") or {}).get("path")
            if scaffold_path:
                from pathlib import Path
                page = Path(scaffold_path) / "index.html"
                if page.exists():
                    landing_html = page.read_text(encoding="utf-8")
        design_tokens = (deps.get("design") or {}).get("tokens") \
            or task.inputs.get("tokens")
        if landing_html:
            ui_findings = check_landing_html(landing_html, design_tokens)
            checks["landing_ui_quality"] = not blocking(ui_findings)
            checks["meta_copy_free"] = not any(
                f["check"] == "meta_copy_leakage"
                for f in ui_findings)
            checks["testimonial_labelled"] = not any(
                f["check"] == "unlabelled_testimonial"
                for f in ui_findings)
        # Safe security check, Strix pattern bounded to our own
        # generated artifacts. Critical findings block approval.
        # Nothing external is scanned, probed, or exploited.
        scan_inputs = {}
        if landing_html:
            scan_inputs["landing/index.html"] = landing_html
        if "build" in deps:
            scaffold_path = (deps["build"].get("scaffold") or {}).get("path")
            if scaffold_path:
                from pathlib import Path
                for name in ("app.js",):
                    p = Path(scaffold_path) / name
                    if p.exists():
                        scan_inputs[f"landing/{name}"] = p.read_text(
                            encoding="utf-8")
            wrapper = deps["build"].get("wrapper") or {}
            if wrapper.get("module"):
                scan_inputs["generated_wrapper.py"] = wrapper["module"]
            docs = deps["build"].get("docs_grounding") or {}
            if docs:
                checks["docs_grounding_honest"] = bool(
                    docs.get("sources")
                    or docs.get("status") == "not_applicable")
                checks["no_deprecated_apis"] = not any(
                    w.get("severity") == "high"
                    for w in docs.get("deprecated_warnings") or [])
        if task.inputs.get("security_artifacts"):
            scan_inputs.update(task.inputs["security_artifacts"])
        security = security_scan(scan_inputs) if scan_inputs else {
            "findings": [], "critical": 0, "decision": "pass",
            "scope": "No generated artifacts to scan in this run.",
            "method": "bounded artifact scan"}
        if scan_inputs:
            checks["security_no_critical"] = security["critical"] == 0
        from ..models import payload_hash
        version_hash = task.inputs.get("version_hash") or payload_hash(text)
        result = self.review(text, checks, version_hash,
                             task.inputs.get("reviewed_hash"))
        result["ui_findings"] = ui_findings
        result["security"] = security
        pack = ((deps.get("ai_features") or {}).get("ai_features") or {})
        result["caption_lint"] = pack.get("caption_lint") or {}
        final_checks = dict(pack.get("quality_checks") or {})
        final_checks["reviewer_approved"] = (
            result["decision"] == "approved")
        final_checks.setdefault(
            "caption_lint_pass",
            result["caption_lint"].get("verdict") == "pass")
        if "variants_distinct" in checks:
            final_checks["variants_distinct"] = checks[
                "variants_distinct"]
        if "meta_copy_free" in checks:
            final_checks["meta_copy_free"] = checks["meta_copy_free"]
        if "video_caption_language" in checks:
            final_checks["video_caption_language"] = checks[
                "video_caption_language"]
        # Base rubric facts from the pack quality breakdown.
        for key in ("research_citations", "landing_sections",
                    "no_placeholders", "video_scenes",
                    "specific_copy", "brand_and_content"):
            if key not in final_checks:
                earned = ((pack.get("quality") or {}).get(
                    "breakdown") or {}).get(key, {}).get("earned", 0)
                final_checks[key] = bool(earned)
        result["final_quality"] = quality_score(final_checks)
        result["quality_gate"] = {
            "decision": result["decision"],
            "reason": result["reason"],
            "failing_checks": result["failing_checks"],
            "final_quality": result["final_quality"],
        }
        for platform, report in (
                result["caption_lint"].get("platforms") or {}).items():
            for finding in report.get("findings") or []:
                if finding.get("status") == "fail":
                    result["annotations"].append({
                        "line": 0, "severity": "high",
                        "message": f"Caption lint {platform} "
                                   f"{finding.get('rule')}: "
                                   f"{finding.get('evidence')}",
                        "excerpt": "",
                        "suggested_fix": finding.get("fix", "")})
        for finding in security["findings"]:
            if finding["severity"] in ("critical", "high"):
                result["annotations"].append({
                    "line": finding["line"],
                    "severity": finding["severity"],
                    "message": f"Security check {finding['check']}: "
                               f"{finding['message']}",
                    "excerpt": finding["evidence"],
                    "suggested_fix": finding["fix"]})
        for finding in blocking(ui_findings):
            result["annotations"].append({
                "line": 0, "severity": finding["severity"],
                "message": f"UI check {finding['check']}: {finding['detail']}",
                "excerpt": "", "suggested_fix": finding["fix"]})
        # The decision above is deterministic code: checks, annotations,
        # version hash. The model only writes the human review notes
        # about what was actually produced, it cannot approve anything.
        self.use_tool("model")
        dep_lines = []
        for dep_id, out in sorted(deps.items()):
            if isinstance(out, dict):
                facts = {k: v for k, v in out.items()
                          if k in ("mode", "acceptance_passed", "abstentions",
                                   "flagged", "decision")}
                dep_lines.append(f"- {dep_id}: {facts}")
        goal = task.inputs.get("goal", "") or text
        lang = language_name(goal_language(goal))
        fallback_notes = (
            "# Review notes\n\n"
            f"Decision: {result['decision']}. {result['reason']}.\n"
            f"Checks: {checks}.\n"
            f"Annotations: {len(result['annotations'])}.\n"
            "Template mode: no model connected, these notes come from "
            "the deterministic checks only.\n")
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\n"
            f"Deterministic decision: {result['decision']} "
            f"({result['reason']})\n"
            f"Checks: {json.dumps(checks, ensure_ascii=False)}\n"
            f"Annotations: {json.dumps(result['annotations'], ensure_ascii=False)}\n"
            f"UI findings: {json.dumps(ui_findings, ensure_ascii=False)}\n"
            "Upstream task results:\n" + "\n".join(dep_lines) + "\n\n"
            "Write short review notes in Markdown: what was produced, "
            "what looks solid, what is weak or missing, and the single "
            "most important next fix. Base it only on the facts above. "
            "Do not change the decision and do not invent results. "
            + NO_PLACEHOLDER_RULE,
            system=(f"You are the reviewer of a ten agent team. "
                    f"Write in {lang}. Direct and specific."),
            fallback=fallback_notes)
        notes = sanitize_copy(generated["text"])
        result["mode"] = generated["mode"]
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "review_record.json", result,
                           {"inputs": ["reviewed_text"], "tools": ["checks_run"],
                            "mode": generated["mode"]})
        notes_art = ctx.artifact(
            self.contract.name, "review_notes.md", notes,
            {"inputs": ["review_record.json"], "tools": ["model"],
             "mode": generated["mode"], "model": generated["model"]})
        security_art = ctx.artifact(
            self.contract.name, "security_check.json", security,
            {"inputs": ["generated artifacts only"],
             "tools": ["checks_run"], "method": "bounded-strix-pattern"})
        result["security_artifact"] = security_art["id"]
        result["review_artifact"] = art["id"]
        result["review_notes_artifact"] = notes_art["id"]
        result["acceptance_passed"] = True
        return result


class Accountant(BaseAgent):
    contract = AgentContract(
        name="accountant", role_ar="المحاسب", role_en="Accountant",
        skills=["budgets", "context_packs", "ledger", "compression"],
        allowed_tools=["ledger_read", "artifact_read", "artifact_write"],
        permission_scope="measure and report only, never spends",
        input_schema={"budget_tokens": "int", "items": "list", "query": "str"},
        output_schema={"totals": "dict", "context_pack": "dict"},
        budget_tokens=5000,
        failure_modes=["budget exceeded", "ledger mismatch"],
        inspired_by="context-mode (role inspiration only, own implementation)",
    )

    def context_pack(self, items: list, query: str, budget_tokens: int) -> dict:
        """Select relevant items inside a token budget, with a drop report."""
        q_words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 3}
        scored = []
        for item in items:
            text = item.get("text", "")
            words = set(re.findall(r"[a-z0-9]+", text.lower()))
            score = len(q_words & words)
            scored.append((score, item, estimate_tokens(text)))
        scored.sort(key=lambda x: (-x[0], x[2]))
        included, dropped, used = [], [], 0
        for score, item, tokens in scored:
            if score == 0:
                dropped.append({"name": item.get("name"), "reason": "not relevant",
                                "tokens": tokens})
            elif used + tokens > budget_tokens:
                dropped.append({"name": item.get("name"), "reason": "over budget",
                                "tokens": tokens})
            else:
                included.append({"name": item.get("name"), "text": item.get("text", ""),
                                 "tokens": tokens, "score": score})
                used += tokens
        total = sum(t for _, _, t in scored)
        return {
            "query": query, "budget_tokens": budget_tokens,
            "included": included, "dropped": dropped,
            "used_tokens": used, "total_tokens": total,
            "saved_tokens": total - used,
        }

    def reconcile(self, store, run_id: str, budget_tokens: int) -> dict:
        rows = store.ledger_rows(run_id)
        totals = store.ledger_totals(run_id)
        recomputed = {
            "entries": len(rows),
            "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows),
            "cost": round(sum(r["cost"] for r in rows), 6),
        }
        reconciled = (
            recomputed["entries"] == totals["entries"]
            and recomputed["input_tokens"] == totals["input_tokens"]
            and recomputed["output_tokens"] == totals["output_tokens"]
            and recomputed["cost"] == totals["cost"]
        )
        return {
            "totals": totals, "recomputed": recomputed, "reconciled": reconciled,
            "budget_tokens": budget_tokens,
            "inside_budget": totals["total_tokens"] <= budget_tokens,
            "remaining_tokens": budget_tokens - totals["total_tokens"],
        }

    def enforce(self, store, run_id: str, budget_tokens: int):
        report = self.reconcile(store, run_id, budget_tokens)
        if not report["inside_budget"]:
            raise BudgetExceeded(
                f"run used {report['totals']['total_tokens']} of {budget_tokens} tokens")
        return report

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("ledger_read")
        budget = task.inputs.get("budget_tokens", ctx.budget_tokens)
        report = self.reconcile(ctx.store, ctx.run_id, budget)
        pack = self.context_pack(
            task.inputs.get("items", []), task.inputs.get("query", ""),
            task.inputs.get("pack_budget_tokens", 2000))
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "ledger_report.json",
                           {"report": report, "context_pack": pack},
                           {"inputs": ["ledger"], "tools": ["ledger_read"]})
        return {"report": report, "context_pack": pack,
                "ledger_artifact": art["id"],
                "acceptance_passed": report["reconciled"] and report["inside_budget"]}
