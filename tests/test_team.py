import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from team.agents import build_agents
from team.models import ApprovalRequired, PermissionError_, Task, payload_hash
from team.providers import MockProvider
from team.runtime import Orchestrator, RunContext
from team.server import serve
from team.store import Store
from team.workflows import load_fixture, route_goal, run_acceptance, run_goal


class TeamTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ten-agent-test-")
        self.store = Store(self.tmp)
        self.agents = build_agents()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ctx(self, budget=200000):
        run_id = self.store.create_run("test goal", budget)
        return RunContext(self.store, run_id, budget, provider=MockProvider())


class TestContracts(TeamTestCase):
    def test_ten_agents_registered(self):
        self.assertEqual(len(self.agents), 10)
        for name in ("designer", "video_editor", "artist_3d", "researcher",
                     "project_manager", "reviewer", "accountant", "hands",
                     "supervisor", "remote"):
            self.assertIn(name, self.agents)
            self.assertTrue(self.agents[name].contract.allowed_tools)

    def test_permission_scope_enforced(self):
        designer = self.agents["designer"]
        with self.assertRaises(PermissionError_):
            designer.use_tool("ffmpeg")
        self.assertEqual(designer.use_tool("artifact_write"), "artifact_write")


class TestTaskGraph(TeamTestCase):
    def test_parallel_dag_and_dependencies(self):
        ctx = self.ctx()
        tasks = [
            Task(id="a", title="A", agent="designer",
                 inputs={"brief": "calm page"}),
            Task(id="b", title="B", agent="artist_3d",
                 inputs={"brief": "product"}),
            Task(id="c", title="C", agent="accountant", deps=["a", "b"],
                 inputs={"items": [], "query": "x"}),
        ]
        summary = Orchestrator(ctx, self.agents).execute(tasks)
        self.assertEqual(summary["done"], 3)
        self.assertEqual(summary["failed"], 0)

    def test_cycle_rejected(self):
        ctx = self.ctx()
        tasks = [
            Task(id="a", title="A", agent="designer", deps=["b"]),
            Task(id="b", title="B", agent="designer", deps=["a"]),
        ]
        with self.assertRaises(ValueError):
            Orchestrator(ctx, self.agents).execute(tasks)

    def test_failed_dependency_blocks_dependent(self):
        ctx = self.ctx()
        tasks = [
            Task(id="a", title="A", agent="researcher", max_retries=0,
                 inputs={"questions": None, "sources": []}),
            Task(id="b", title="B", agent="designer", deps=["a"],
                 inputs={"brief": "x"}),
        ]
        summary = Orchestrator(ctx, self.agents).execute(tasks)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["blocked"], 1)

    def test_cancel(self):
        ctx = self.ctx()
        ctx.cancel_event.set()
        tasks = [Task(id="a", title="A", agent="designer",
                      inputs={"brief": "x"})]
        summary = Orchestrator(ctx, self.agents).execute(tasks)
        self.assertEqual(summary["cancelled"], 1)


class TestApprovals(TeamTestCase):
    def test_exact_payload_approval(self):
        run_id = self.store.create_run("approval test")
        payload = {"action": "export", "destination": "local"}
        appr = self.store.create_approval(run_id, "export", payload)
        self.assertFalse(self.store.check_approved(appr["id"], payload))
        self.store.decide_approval(appr["id"], True)
        self.assertTrue(self.store.check_approved(appr["id"], payload))
        edited = {**payload, "destination": "elsewhere"}
        self.assertFalse(self.store.check_approved(appr["id"], edited))

    def test_rejected_and_double_decide(self):
        run_id = self.store.create_run("approval test")
        appr = self.store.create_approval(run_id, "publish", {"x": 1})
        self.store.decide_approval(appr["id"], False)
        self.assertFalse(self.store.check_approved(appr["id"], {"x": 1}))
        with self.assertRaises(ValueError):
            self.store.decide_approval(appr["id"], True)


class TestBrainAgents(TeamTestCase):
    def test_pm_questions_and_graph(self):
        pm = self.agents["project_manager"]
        questions = pm.clarifying_questions("launch", {})
        self.assertGreaterEqual(len(questions), 3)
        graph = pm.task_graph("launch")
        ids = {t["id"] for t in graph}
        for t in graph:
            for dep in t["deps"]:
                self.assertIn(dep, ids)

    def test_researcher_cites_and_abstains(self):
        researcher = self.agents["researcher"]
        sources = load_fixture("sources.json")
        result = researcher.brief(
            ["Do launch packages with landing page and vertical video convert?",
             "What is the population of Mars in 2030?"], sources)
        self.assertIn("[S1]", result["brief"])
        self.assertEqual(len(result["abstentions"]), 1)
        flagged = researcher.flag_unsupported(
            ["Guaranteed number one worldwide forever"], sources)
        self.assertEqual(len(flagged), 1)

    def test_reviewer_blocks_and_approves_exact_version(self):
        reviewer = self.agents["reviewer"]
        bad = "# Plan\nTODO later\npassword = hunter2\n"
        result = reviewer.review(bad, {"tests": False}, payload_hash(bad))
        self.assertEqual(result["decision"], "request_changes")
        self.assertTrue(any(a["severity"] == "critical"
                            for a in result["annotations"]))
        good = "# Plan\nAll confirmed.\n"
        ok = reviewer.review(good, {"tests": True}, payload_hash(good))
        self.assertEqual(ok["decision"], "approved")
        mismatch = reviewer.review(good, {"tests": True}, payload_hash(good),
                                   reviewed_hash="different")
        self.assertEqual(mismatch["decision"], "request_changes")

    def test_accountant_pack_and_ledger(self):
        ctx = self.ctx()
        ctx.model_call("project_manager", "plan the launch package")
        accountant = self.agents["accountant"]
        report = accountant.reconcile(self.store, ctx.run_id, 200000)
        self.assertTrue(report["reconciled"])
        self.assertTrue(report["inside_budget"])
        pack = accountant.context_pack(
            [{"name": "relevant", "text": "launch package landing page video"},
             {"name": "noise", "text": "gardening weather recipes"}],
            "launch package", budget_tokens=100)
        self.assertEqual([i["name"] for i in pack["included"]], ["relevant"])
        self.assertEqual(pack["dropped"][0]["name"], "noise")
        self.assertGreater(pack["saved_tokens"], 0)

    def test_budget_hard_stop(self):
        ctx = self.ctx(budget=5)
        with self.assertRaises(Exception):
            ctx.model_call("project_manager", "a long prompt " * 50)


class TestMakerAgents(TeamTestCase):
    def test_designer_tokens_and_critique(self):
        designer = self.agents["designer"]
        tokens = designer.tokens("calm operator page")
        self.assertEqual(tokens["color"]["accent"], "#0e7c7b")
        css = designer.css_variables(tokens)
        self.assertIn("--color-accent: #0e7c7b", css)
        critique = designer.critique(["#a855f7"], tokens)
        self.assertTrue(any(c["check"] == "no_purple" for c in critique))

    def test_hands_scaffold_wrapper_and_refusal(self):
        ctx = self.ctx()
        hands = self.agents["hands"]
        workdir = self.store.sandbox_path(ctx.run_id, "hands-test")
        scaffold = hands.scaffold_landing(workdir, "Test Product")
        self.assertTrue(scaffold["tests_passed"])
        wrapper = hands.generate_wrapper(load_fixture("openapi.json"))
        self.assertEqual(len(wrapper["commands"]), 4)
        mutating = [c for c in wrapper["commands"] if c["mutating"]]
        self.assertTrue(all(c["requires_approval"] for c in mutating))
        with self.assertRaises(ApprovalRequired):
            hands.run_command(ctx, [sys.executable, "-c", "print(1)"],
                              mutating=True)
        payload = {"cmd": [sys.executable, "-c", "print(1)"]}
        appr = self.store.create_approval(ctx.run_id, "mutating_command", payload)
        self.store.decide_approval(appr["id"], True)
        result = hands.run_command(
            ctx, payload["cmd"], mutating=True,
            approval_id=appr["id"], payload=payload)
        self.assertEqual(result["returncode"], 0)

    def test_landing_contrast_rtl_and_wrapping_heading(self):
        def luminance(hex_color):
            channels = [int(hex_color[i:i + 2], 16) / 255
                        for i in (1, 3, 5)]
            linear = [c / 12.92 if c <= 0.04045
                      else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        def contrast(fg, bg):
            hi, lo = sorted((luminance(fg), luminance(bg)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        designer = self.agents["designer"]
        tokens = designer.tokens("حزمة إطلاق")
        hands = self.agents["hands"]
        ctx = self.ctx()
        workdir = self.store.sandbox_path(ctx.run_id, "landing-contrast")
        title = "ابن حزمة إطلاق صغيرة لمنتج تجريبي مع صفحة هبوط وفيديو عمودي بترجمة"
        scaffold = hands.scaffold_landing(workdir, title, tokens=tokens)
        self.assertTrue(scaffold["tests_passed"])
        self.assertEqual(scaffold["lang"], "ar")
        self.assertEqual(scaffold["dir"], "rtl")
        colors = scaffold["colors"]
        self.assertEqual(colors["canvas"], tokens["color"]["canvas"])
        self.assertEqual(colors["text"], tokens["color"]["text"])
        # WCAG AA for body text on both backgrounds it sits on.
        self.assertGreaterEqual(contrast(colors["text"], colors["canvas"]), 4.5)
        self.assertGreaterEqual(contrast(colors["text"], colors["surface"]), 4.5)
        self.assertGreaterEqual(contrast(colors["muted"], colors["surface"]), 4.5)
        self.assertGreaterEqual(
            contrast(colors["on_accent"], colors["accent"]), 4.5)
        site = Path(scaffold["path"])
        html_text = (site / "index.html").read_text(encoding="utf-8")
        css = (site / "style.css").read_text(encoding="utf-8")
        # Inline styles so the standalone preview is readable, full
        # heading present and wrapping, no truncation.
        self.assertIn(f"background: {colors['canvas']}", html_text)
        self.assertIn(f"color: {colors['text']}", html_text)
        self.assertIn(f"<h1>{title}</h1>", html_text)
        self.assertIn('lang="ar" dir="rtl"', html_text)
        self.assertIn("overflow-wrap: break-word", css)
        self.assertNotIn("text-overflow: ellipsis", css)
        self.assertNotIn("white-space: nowrap", css)

    def test_artist_script_manifest_and_honest_render(self):
        artist = self.agents["artist_3d"]
        script = artist.scene_script("bottle on pedestal")
        self.assertIn("bpy.ops.render.render", script)
        manifest = artist.manifest("bottle")
        self.assertEqual(manifest["render"]["resolution"], [1080, 1080])
        workdir = self.store.sandbox_path("run_x", "scene")
        script_path = workdir / "scene.py"
        script_path.write_text(script, encoding="utf-8")
        render = artist.render(workdir, script_path)
        if shutil.which("blender") is None:
            self.assertFalse(render["available"])
            self.assertEqual(render["status"], "unavailable")

    def test_video_editor_job(self):
        ctx = self.ctx()
        editor = self.agents["video_editor"]
        task = Task(id="video", title="Video", agent="video_editor",
                    inputs={"captions": ["حزمة إطلاق", "Ten agents. One goal."]})
        out = editor.run(ctx, task)
        self.assertTrue(out["acceptance_passed"])
        if shutil.which("ffmpeg"):
            self.assertTrue(out["job"]["available"])
            self.assertEqual(out["job"]["probe"]["width"], 720)
            self.assertEqual(out["job"]["probe"]["height"], 1280)
            self.assertTrue(Path(out["job"]["captions_path"]).exists())
            self.assertTrue(Path(out["job"]["output_path"]).exists())
            if editor.subtitles_filter_available():
                self.assertTrue(out["job"]["captions_burned"])
                self.assertEqual(out["job"]["captions_mode"], "burned")
            else:
                self.assertFalse(out["job"]["captions_burned"])
                self.assertEqual(out["job"]["captions_mode"], "sidecar")
                self.assertIn("captions_note", out["job"])
        else:
            self.assertFalse(out["job"]["available"])
            self.assertFalse(out["job"]["captions_burned"])


class TestSupervisor(TeamTestCase):
    def test_isolation_retry_diffs_merge_gate(self):
        ctx = self.ctx()
        supervisor = self.agents["supervisor"]
        task = Task(id="sup", title="Supervise", agent="supervisor",
                    inputs={"review_approved": True, "tests_passed": True})
        out = supervisor.run(ctx, task)
        self.assertTrue(out["acceptance_passed"])
        self.assertEqual(len(out["workers"]), 3)
        self.assertTrue(any(w["attempts"] > 1 for w in out["workers"]))
        self.assertIn("shared.txt", out["diffs"])
        self.assertTrue(out["merge"]["merged"])
        self.assertFalse(out["blocked_merge"]["merged"])


class TestWorkflows(TeamTestCase):
    def test_generic_goal_run(self):
        result = run_goal(self.store, "Prepare a launch plan for a test product",
                          provider=MockProvider())
        self.assertEqual(result["status"], "done")
        names = {a["name"] for a in result["artifacts"]}
        self.assertIn("spec.md", names)
        self.assertIn("research_brief.md", names)
        self.assertIn("DESIGN.md", names)
        self.assertGreater(result["ledger"]["total_tokens"], 0)

    def test_arabic_launch_goal_routes_to_all_ten(self):
        goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: خطة ومواصفة، بحث بمصادر، "
                "نظام تصميم، صفحة هبوط باختبارات، فيديو عمودي بترجمة، "
                "سكربت مشهد ثلاثي الأبعاد، ومراجعة وتكلفة")
        routing = route_goal(goal)
        self.assertEqual(len(routing["agents"]), 10, routing)
        result = run_goal(self.store, goal, provider=MockProvider())
        self.assertEqual(result["status"], "done", result["summary"])
        tasks = self.store.list_tasks(result["run_id"])
        self.assertEqual({t["agent"] for t in tasks},
                         set(self.agents.keys()))
        self.assertTrue(all(t["status"] == "done" for t in tasks))
        by_agent = {}
        for art in result["artifacts"]:
            by_agent.setdefault(art["agent"], set()).add(art["name"])
        self.assertIn("video_job.json", by_agent["video_editor"])
        self.assertIn("scene.py", by_agent["artist_3d"])
        self.assertIn("scene_manifest.json", by_agent["artist_3d"])
        self.assertIn("landing/index.html", by_agent["hands"])
        self.assertIn("supervisor_report.json", by_agent["supervisor"])
        self.assertIn("remote_control.json", by_agent["remote"])
        for art in result["artifacts"]:
            self.assertTrue(art["view_url"].endswith("/view"))
            self.assertTrue(art["download_url"].endswith("/download"))
            self.assertGreater(art["size"], 0)

    def test_research_only_goal_skips_makers(self):
        goal = "ابحث فقط عن اتجاهات السوق وقدم بحث بمصادر موثقة"
        routing = route_goal(goal)
        for agent in ("video_editor", "artist_3d", "hands", "supervisor",
                      "remote"):
            self.assertNotIn(agent, routing["agents"])
        result = run_goal(self.store, goal, provider=MockProvider())
        self.assertEqual(result["status"], "done")
        ran = {t["agent"] for t in self.store.list_tasks(result["run_id"])}
        self.assertNotIn("video_editor", ran)
        self.assertNotIn("artist_3d", ran)

    def test_acceptance_scenario(self):
        result = run_acceptance(self.store, provider=MockProvider())
        self.assertTrue(result["passed"], json.dumps(result["checks"], indent=2))
        names = {a["name"] for a in result["artifacts"]}
        for expected in ("spec.md", "research_brief.md", "DESIGN.md",
                         "tokens.json", "landing_package.json",
                         "generated_wrapper.py", "video_job.json",
                         "scene.py", "scene_manifest.json",
                         "review_record.json", "supervisor_report.json",
                         "ledger_report.json", "retrospective.md",
                         "package_manifest.json"):
            self.assertIn(expected, names)
        for art in result["artifacts"]:
            self.assertIn("agent", art["provenance"])
            self.assertTrue(art["sha256"])


class TestServer(TeamTestCase):
    def test_api_and_ui(self):
        server = serve("127.0.0.1", 0, self.tmp)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def get(path):
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}{path}", timeout=10) as r:
                    return r.status, r.read().decode("utf-8")

            status, body = get("/")
            self.assertEqual(status, 200)
            self.assertIn("Ten Agent Team", body)
            status, body = get("/api/health")
            self.assertEqual(json.loads(body)["agents"], 10)
            status, body = get("/api/agents")
            self.assertEqual(len(json.loads(body)), 10)

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/acceptance",
                data=b"{}", headers={"Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=10) as r:
                started = json.loads(r.read().decode("utf-8"))
            self.assertIn("run_id", started)

            import time
            deadline = time.time() + 60
            final = None
            while time.time() < deadline:
                _, body = get(f"/api/runs/{started['run_id']}")
                data = json.loads(body)
                if data["run"]["status"] in ("done", "failed", "cancelled"):
                    final = data
                    break
                time.sleep(0.3)
            self.assertIsNotNone(final, "acceptance run did not finish")
            self.assertEqual(final["run"]["status"], "done")
            self.assertGreater(len(final["artifacts"]), 10)
            self.assertEqual(len(final["approvals"]), 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_goal_run_output_and_artifact_download(self):
        server = serve("127.0.0.1", 0, self.tmp)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def get(path):
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}{path}", timeout=15) as r:
                    return r.status, dict(r.headers), r.read()

            goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: صفحة هبوط، "
                    "فيديو عمودي بترجمة، سكربت مشهد ثلاثي الأبعاد")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/runs",
                data=json.dumps({"goal": goal}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as r:
                started = json.loads(r.read().decode("utf-8"))
            import time
            deadline = time.time() + 90
            final = None
            while time.time() < deadline:
                _, _, body = get(f"/api/runs/{started['run_id']}")
                data = json.loads(body.decode("utf-8"))
                if data["run"]["status"] in ("done", "failed", "cancelled"):
                    final = data
                    break
                time.sleep(0.3)
            self.assertIsNotNone(final, "goal run did not finish")
            self.assertEqual(final["run"]["status"], "done")
            output = final["output"]
            self.assertTrue(output["folder"])
            self.assertEqual(len(output["agents_ran"]), 10)
            self.assertGreater(len(output["summary"]), 10)
            spec = next(a for a in final["artifacts"]
                        if a["name"] == "spec.md")
            status, headers, body = get(spec["view_url"])
            self.assertEqual(status, 200)
            self.assertIn(b"Specification", body)
            self.assertIn("inline", headers.get("Content-Disposition", ""))
            status, headers, body = get(spec["download_url"])
            self.assertEqual(status, 200)
            self.assertGreater(len(body), 0)
            self.assertIn("attachment",
                          headers.get("Content-Disposition", ""))
            landing = next(a for a in final["artifacts"]
                           if a["name"] == "landing/index.html")
            status, headers, body = get(landing["view_url"])
            self.assertEqual(status, 200)
            self.assertIn("text/html", headers.get("Content-Type", ""))
            self.assertIn(b"<h1>", body)
            _, _, body = get("/")
            page = body.decode("utf-8")
            self.assertIn('id="output"', page)
            # Chat first UI: conversation, composer, voice button, and
            # technical detail collapsed by default.
            self.assertIn('id="chat"', page)
            self.assertIn('id="composer"', page)
            self.assertIn('id="voice-btn"', page)
            self.assertIn('id="send-btn"', page)
            self.assertIn('<details id="tech-details"', page)
            self.assertNotIn('<details id="tech-details" open', page)
            _, _, body = get("/app.js")
            script = body.decode("utf-8")
            self.assertIn("SpeechRecognition", script)
            self.assertIn("ar-EG", script)
            self.assertIn("result-card", script)
        finally:
            server.shutdown()
            server.server_close()

    def test_relative_data_dir_video_export(self):
        # Regression: the server default data dir is the relative "data".
        # Sandbox subprocesses run with cwd inside that tree, so relative
        # output paths used to resolve against the workdir and ffmpeg
        # wrote to a nested path that does not exist. The run still
        # reported done with no playable video.
        import os
        import time
        old_cwd = os.getcwd()
        os.chdir(self.tmp)
        server = serve("127.0.0.1", 0, "data")
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: صفحة هبوط، "
                    "فيديو عمودي بترجمة، سكربت مشهد ثلاثي الأبعاد")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/runs",
                data=json.dumps({"goal": goal}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as r:
                started = json.loads(r.read().decode("utf-8"))
            deadline = time.time() + 90
            final = None
            while time.time() < deadline:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/runs/"
                        f"{started['run_id']}", timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8"))
                if data["run"]["status"] in ("done", "failed", "cancelled"):
                    final = data
                    break
                time.sleep(0.3)
            self.assertIsNotNone(final, "goal run did not finish")
            self.assertEqual(final["run"]["status"], "done", final["tasks"])
            names = {a["name"] for a in final["artifacts"]}
            job_art = next(a for a in final["artifacts"]
                           if a["name"] == "video_job.json")
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}{job_art['view_url']}",
                    timeout=15) as r:
                job = json.loads(r.read().decode("utf-8"))
            if shutil.which("ffmpeg"):
                self.assertIn("teaser_vertical.mp4", names)
                self.assertTrue(job["available"], job)
                self.assertEqual(job["status"], "done")
            else:
                self.assertFalse(job["available"])
                self.assertEqual(job["status"], "unavailable")
                self.assertIn("ffmpeg", job["reason"])
            # Stored paths must be absolute so subprocesses and the
            # artifact endpoints agree on where files live.
            for art in final["artifacts"]:
                self.assertTrue(Path(art["path"]).is_absolute(), art["path"])
        finally:
            server.shutdown()
            server.server_close()
            os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
