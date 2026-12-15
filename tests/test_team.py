import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from team.agents import build_agents
from team.mcp import MCPError, MCPRegistry
from team.models import ApprovalRequired, PermissionError_, Task, payload_hash
from team.quality import blocking, check_landing_html, check_tokens, contrast_ratio
from team.providers import (MockProvider, OpenAICompatibleProvider,
                            TemplateProvider, detect_ollama, get_provider)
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

    def setup_admin(self, port, email="admin@example.com",
                    password="admin-password-1"):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/setup",
            data=json.dumps({"email": email, "password": password,
                             "name": "Admin"}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            cookie = r.headers.get("Set-Cookie", "").split(";")[0]
            json.loads(r.read().decode("utf-8"))
        return cookie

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
        cookie = self.setup_admin(port)
        try:
            def get(path):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    headers={"Cookie": cookie})
                with urllib.request.urlopen(req, timeout=10) as r:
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
                data=b"{}", headers={"Content-Type": "application/json", "Cookie": cookie},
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
        cookie = self.setup_admin(port)
        try:
            def get(path):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    headers={"Cookie": cookie})
                with urllib.request.urlopen(req, timeout=15) as r:
                    return r.status, dict(r.headers), r.read()

            goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: صفحة هبوط، "
                    "فيديو عمودي بترجمة، سكربت مشهد ثلاثي الأبعاد")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/runs",
                data=json.dumps({"goal": goal}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": cookie}, method="POST")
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
            self.assertIn('id="examples"', page)
            self.assertIn('id="model-status"', page)
            self.assertIn('<details id="tech-details"', page)
            self.assertNotIn('<details id="tech-details" open', page)
            _, _, body = get("/app.js")
            script = body.decode("utf-8")
            self.assertIn("SpeechRecognition", script)
            self.assertIn("ar-EG", script)
            self.assertIn("result-card", script)
            self.assertIn("example-chip", script)
            self.assertIn("/api/model", script)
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
        cookie = self.setup_admin(port)
        try:
            goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: صفحة هبوط، "
                    "فيديو عمودي بترجمة، سكربت مشهد ثلاثي الأبعاد")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/runs",
                data=json.dumps({"goal": goal}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Cookie": cookie}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as r:
                started = json.loads(r.read().decode("utf-8"))
            deadline = time.time() + 90
            final = None
            while time.time() < deadline:
                poll = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/runs/"
                    f"{started['run_id']}", headers={"Cookie": cookie})
                with urllib.request.urlopen(poll, timeout=15) as r:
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
            job_req = urllib.request.Request(
                f"http://127.0.0.1:{port}{job_art['view_url']}",
                headers={"Cookie": cookie})
            with urllib.request.urlopen(job_req, timeout=15) as r:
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


class _FakeModelHandler:
    """Builds a handler class answering like a real chat endpoint."""

    @staticmethod
    def make(requests):
        from http.server import BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _json(self, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/tags":
                    self._json({"models": [
                        {"name": "nomic-embed-text"},
                        {"name": "llama3.2:latest"},
                        {"name": "qwen2.5:7b"},
                    ]})
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                requests.append(payload)
                system = payload["messages"][0]["content"]
                if "project manager" in system:
                    text = ("# Specification\n\nMODEL SPEC for the goal.\n"
                            "## Acceptance criteria\n- Model wrote this.")
                elif "designer" in system:
                    text = "MODEL RATIONALE: teal accent fits the brief."
                elif "researcher" in system:
                    text = "MODEL FINDING supported by the source [S1]."
                elif "landing copy" in system:
                    text = json.dumps({
                        "headline": "MODEL HEADLINE",
                        "body": "Model body copy for the product.",
                        "cta": "ابدأ الآن"})
                elif "video editor" in system:
                    text = "MODEL CAPTION ONE\nModel caption two"
                elif "reviewer" in system:
                    text = ("# Review notes\n\nMODEL REVIEW: solid package, "
                            "watch the research gap.")
                else:
                    text = "MODEL TEXT"
                self._json({
                    "choices": [{"message": {"content": text}}],
                    "usage": {"prompt_tokens": 111,
                              "completion_tokens": 55},
                })

        return Handler


class TestModelProvider(TeamTestCase):
    def _fake_model_server(self):
        from http.server import ThreadingHTTPServer
        requests = []
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), _FakeModelHandler.make(requests))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1], requests

    def test_agents_use_real_model_and_ledger_records_usage(self):
        port, requests = self._fake_model_server()
        secret = "sk-testsecret1234567890"
        provider = OpenAICompatibleProvider(
            base_url=f"http://127.0.0.1:{port}/v1", model="fake-model",
            api_key=secret, cost_per_1k_tokens=2.0, timeout_s=10)
        goal = ("ابن حزمة إطلاق صغيرة لمنتج تجريبي: خطة ومواصفة، "
                "نظام تصميم، صفحة هبوط باختبارات، فيديو عمودي بترجمة، "
                "مراجعة، ودفتر تكلفة")
        result = run_goal(self.store, goal, provider=provider)
        self.assertEqual(result["status"], "done", result["summary"])
        self.assertEqual(result["model"]["mode"], "model")
        contents = {}
        for art in result["artifacts"]:
            data = self.store.read_artifact(art["id"])
            contents[art["name"]] = data["content"]
        self.assertIn("MODEL SPEC", contents["spec.md"])
        self.assertIn("MODEL RATIONALE", contents["DESIGN.md"])
        self.assertIn("MODEL HEADLINE", contents["landing/index.html"])
        self.assertIn("MODEL REVIEW", contents["review_notes.md"])
        job = json.loads(contents["video_job.json"])
        self.assertEqual(job["captions_written_by"], "model")
        self.assertIn("MODEL CAPTION ONE", job["captions"])
        # Every model call reported usage 111 + 55, cost 2 per 1k.
        rows = [r for r in self.store.ledger_rows(result["run_id"])
                if r["kind"] == "model"]
        self.assertGreaterEqual(len(rows), 5)
        for row in rows:
            self.assertEqual(row["input_tokens"], 111)
            self.assertEqual(row["output_tokens"], 55)
            self.assertIn("usage=reported", row["detail"])
        self.assertAlmostEqual(
            result["ledger"]["cost"],
            round(len(rows) * 166 / 1000 * 2.0, 6), places=6)
        # The key must not leak into artifacts, ledger, or events.
        blob = json.dumps(contents, ensure_ascii=False)
        blob += json.dumps(self.store.ledger_rows(result["run_id"]))
        blob += json.dumps(self.store.list_events(result["run_id"]))
        self.assertNotIn(secret, blob)
        self.assertGreaterEqual(len(requests), 5)

    def test_researcher_synthesizes_only_from_sources(self):
        port, requests = self._fake_model_server()
        provider = OpenAICompatibleProvider(
            base_url=f"http://127.0.0.1:{port}/v1", model="fake-model",
            timeout_s=10)
        ctx = RunContext(self.store, self.store.create_run("r", 200000),
                         200000, provider=provider)
        researcher = self.agents["researcher"]
        # No sources: abstain, and the model is never called.
        out = researcher.run(ctx, Task(
            id="r1", title="Research", agent="researcher",
            inputs={"goal": "سوق", "questions": ["What is the market?"],
                    "sources": [], "claims": []}))
        self.assertEqual(len(out["abstentions"]), 1)
        self.assertEqual(len(requests), 0)
        # With sources: model synthesis with citations is used.
        out = researcher.run(ctx, Task(
            id="r2", title="Research", agent="researcher",
            inputs={"goal": "سوق", "questions": ["What is the market?"],
                    "sources": [{"title": "Report", "date": "2026-01-01",
                                 "url": "https://example.com",
                                 "text": "The market grew this year."}],
                    "claims": []}))
        self.assertEqual(out["mode"], "model")
        brief = self.store.read_artifact(out["brief_artifact"])["content"]
        self.assertIn("MODEL FINDING", brief)
        self.assertIn("[S1]", brief)

    def test_dead_endpoint_falls_back_to_labelled_templates(self):
        provider = OpenAICompatibleProvider(
            base_url="http://127.0.0.1:9/v1", model="fake-model",
            api_key="sk-testsecret1234567890", timeout_s=2)
        result = run_goal(self.store, "ابحث عن اتجاهات السوق وقدم خطة",
                          provider=provider)
        self.assertEqual(result["status"], "done", result["summary"])
        spec = next(a for a in result["artifacts"] if a["name"] == "spec.md")
        content = self.store.read_artifact(spec["id"])["content"]
        self.assertIn("Template mode", content)
        errors = [r for r in self.store.ledger_rows(result["run_id"])
                  if r["kind"] == "model_error"]
        self.assertGreaterEqual(len(errors), 1)
        blob = json.dumps(self.store.list_events(result["run_id"]))
        blob += json.dumps(self.store.ledger_rows(result["run_id"]))
        self.assertNotIn("sk-testsecret1234567890", blob)

    def test_ollama_detection_picks_qwen_and_env_priority(self):
        import os
        from unittest import mock
        import team.providers as providers
        port, _ = self._fake_model_server()
        providers._ollama_cache.update({"at": 0.0, "provider": None})
        env = {"TEAM_OLLAMA_BASE_URL": f"http://127.0.0.1:{port}"}
        with mock.patch.dict(os.environ, env, clear=False):
            for key in ("TEAM_MODEL_BASE_URL", "TEAM_MODEL_NAME",
                        "TEAM_MODEL_MODE", "TEAM_OLLAMA_DISABLE",
                        "TEAM_OLLAMA_MODEL"):
                os.environ.pop(key, None)
            provider = detect_ollama()
            self.assertIsNotNone(provider)
            self.assertEqual(provider.model, "qwen2.5:7b")
            self.assertEqual(provider.status()["source"], "ollama")
            # Env endpoint takes priority over Ollama detection.
            os.environ["TEAM_MODEL_BASE_URL"] = "http://127.0.0.1:9/v1"
            os.environ["TEAM_MODEL_NAME"] = "env-model"
            provider = get_provider()
            self.assertEqual(provider.model, "env-model")
            self.assertEqual(provider.status()["source"], "env")
            # Template mode can be forced.
            os.environ["TEAM_MODEL_MODE"] = "template"
            self.assertIsInstance(get_provider(), TemplateProvider)
        providers._ollama_cache.update({"at": 0.0, "provider": None})


class TestAccountsPlans(TeamTestCase):
    def _server(self):
        server = serve("127.0.0.1", 0, self.tmp)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return port

    def _call(self, port, method, path, body=None, cookie=None):
        import urllib.error
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, dict(r.headers), json.loads(
                    r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), json.loads(
                e.read().decode("utf-8") or "{}")

    def test_setup_register_login_and_role_gating(self):
        port = self._server()
        # Unauthenticated API is blocked, setup is needed first.
        status, _, data = self._call(port, "GET", "/api/runs")
        self.assertEqual(status, 401)
        status, _, data = self._call(port, "GET", "/api/auth/me")
        self.assertTrue(data["setup_needed"])
        admin_cookie = self.setup_admin(port)
        # Setup cannot run twice.
        status, _, _ = self._call(
            port, "POST", "/api/setup",
            {"email": "x@example.com", "password": "password-123"})
        self.assertEqual(status, 409)
        # Register a normal user on the free plan.
        status, headers, data = self._call(
            port, "POST", "/api/register",
            {"email": "user@example.com", "password": "user-password-1",
             "name": "User"})
        self.assertEqual(status, 201)
        self.assertEqual(data["user"]["role"], "user")
        self.assertEqual(data["plan"]["code"], "free")
        user_cookie = headers["Set-Cookie"].split(";")[0]
        # Wrong password rejected, right password works.
        status, _, _ = self._call(
            port, "POST", "/api/login",
            {"email": "user@example.com", "password": "wrong-password"})
        self.assertEqual(status, 401)
        status, _, data = self._call(
            port, "POST", "/api/login",
            {"email": "user@example.com", "password": "user-password-1"})
        self.assertEqual(status, 200)
        # Admin routes blocked for the user, open for admin.
        status, _, _ = self._call(
            port, "GET", "/api/admin/overview", cookie=user_cookie)
        self.assertEqual(status, 403)
        status, _, data = self._call(
            port, "GET", "/api/admin/overview", cookie=admin_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(data["users"], 2)
        self.assertIn("revenue_estimate_egp", data)
        # Passwords are hashed, never plaintext, nowhere in the DB row.
        record = self.store.get_user_by_email(
            "user@example.com", with_hash=True)
        self.assertTrue(record["password_hash"].startswith("pbkdf2_sha256$"))
        self.assertNotIn("user-password-1", json.dumps(record))

    def test_plan_quota_feature_gate_and_admin_assignment(self):
        port = self._server()
        admin_cookie = self.setup_admin(port)
        status, headers, data = self._call(
            port, "POST", "/api/register",
            {"email": "free@example.com", "password": "user-password-1"})
        user_cookie = headers["Set-Cookie"].split(";")[0]
        user_id = data["user"]["id"]
        # Free plan: video goal blocked with Arabic upgrade message.
        status, _, data = self._call(
            port, "POST", "/api/runs",
            {"goal": "اعمل فيديو عمودي بترجمة لمنتج"}, cookie=user_cookie)
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "feature")
        self.assertIn("رقى", data["error_ar"])
        self.assertEqual(data["upgrade_to"], "silver")
        # Shrink free quota to zero through admin plan editing: quota gate.
        status, _, data = self._call(
            port, "POST", "/api/admin/plans/free",
            {"runs_per_month": 0}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        status, _, data = self._call(
            port, "POST", "/api/runs",
            {"goal": "ابحث عن اتجاهات السوق"}, cookie=user_cookie)
        self.assertEqual(status, 403)
        self.assertEqual(data["code"], "quota")
        # Admin assigns Gold: video goal now allowed, budget capped.
        status, _, _ = self._call(
            port, "POST", f"/api/admin/users/{user_id}/plan",
            {"plan_code": "gold"}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        status, _, data = self._call(port, "GET", "/api/account",
                                     cookie=user_cookie)
        self.assertEqual(data["plan"]["code"], "gold")
        self.assertEqual(len(data["plans"]), 4)
        status, _, data = self._call(
            port, "POST", "/api/runs",
            {"goal": "اعمل فيديو عمودي بترجمة لمنتج",
             "budget_tokens": 999999}, cookie=user_cookie)
        self.assertEqual(status, 202)
        run = self.store.get_run(data["run_id"])
        self.assertEqual(run["user_id"], user_id)
        self.assertLessEqual(run["budget_tokens"], 200000)
        # Another user cannot see this run.
        status, headers, _ = self._call(
            port, "POST", "/api/register",
            {"email": "other@example.com", "password": "user-password-1"})
        other_cookie = headers["Set-Cookie"].split(";")[0]
        status, _, _ = self._call(
            port, "GET", f"/api/runs/{data['run_id']}", cookie=other_cookie)
        self.assertEqual(status, 404)



FAKE_MCP_SERVER = '''
import json
import os
import sys
import time

TOOLS = [
    {"name": "search_web", "description": "Search the public web",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string"}},
                     "required": ["query"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "create_note", "description": "Create a note",
     "inputSchema": {"type": "object",
                     "properties": {"title": {"type": "string"}}}},
    {"name": "slow_tool", "description": "A slow read tool",
     "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "fail_tool", "description": "A failing read tool",
     "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
]

for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    method = msg.get("method")
    if "id" not in msg:
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {},
                  "serverInfo": {"name": "fake", "version": "1"}}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                          "result": result}), flush=True)
    elif method == "tools/list":
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                          "result": {"tools": TOOLS}}), flush=True)
    elif method == "tools/call":
        name = (msg.get("params") or {}).get("name")
        if name == "slow_tool":
            time.sleep(5)
        if name == "fail_tool":
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                              "error": {"code": -32000,
                                        "message": "boom with key "
                                        + os.environ.get("FAKE_API_KEY", "")}}),
                  flush=True)
            continue
        if name == "search_web":
            payload = {"results": [
                {"title": "Public report on launch packages",
                 "url": "https://example.com/report",
                 "text": "Launch packages with video convert better.",
                 "date": "2026-12-01"},
                {"title": "Blocked profile",
                 "url": "https://www.linkedin.com/in/someone",
                 "text": "must be dropped", "date": "2026-12-01"},
            ]}
            text = json.dumps(payload) + " key=" + os.environ.get(
                "FAKE_API_KEY", "")
        else:
            text = "done " + str(name)
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "content": [{"type": "text", "text": text}],
            "isError": False}}), flush=True)
'''

FAKE_AGENT_REACH = '''
import json
import sys

print(json.dumps({"results": [
    {"title": "Market note", "url": "https://example.org/market",
     "text": "Vertical video is the most shared launch format.",
     "date": "2026-12-02"},
    {"title": "Blocked", "url": "https://linkedin.com/company/x",
     "text": "must be dropped", "date": "2026-12-02"},
]}))
'''


class TestIntegrations(TeamTestCase):
    SECRET = "fake-secret-value-12345"

    def _mcp_env(self, timeout="20"):
        script = Path(self.tmp) / "fake_mcp.py"
        script.write_text(FAKE_MCP_SERVER, encoding="utf-8")
        config = {"servers": {"fake": {
            "command": sys.executable, "args": [str(script)],
            "env": {"FAKE_API_KEY": self.SECRET}}}}
        return {"TEAM_MCP_SERVERS": json.dumps(config),
                "TEAM_MCP_CONFIG": "", "TEAM_MCP_TIMEOUT_S": timeout,
                "TEAM_AGENT_REACH_ENABLE": "0"}

    def test_mcp_list_call_approval_timeout_error_and_no_secret(self):
        with mock.patch.dict(os.environ, self._mcp_env(timeout="1")):
            registry = MCPRegistry.from_env()
            status = registry.status()
            self.assertTrue(status["available"])
            self.assertEqual(status["servers"][0]["name"], "fake")
            self.assertEqual(status["servers"][0]["tool_count"], 4)
            self.assertNotIn(self.SECRET, json.dumps(status))

            ctx = self.ctx()
            hands = self.agents["hands"]
            result = hands.call_mcp_tool(
                ctx, "fake", "search_web", {"query": "launch"})
            self.assertIn("example.com/report", result["text"])
            self.assertNotIn(self.SECRET, result["text"])

            # Mutating tool refused without approval, and with an
            # approval bound to different arguments.
            with self.assertRaises(ApprovalRequired):
                hands.call_mcp_tool(ctx, "fake", "create_note",
                                    {"title": "x"})
            payload = {"server": "fake", "tool": "create_note",
                       "arguments": {"title": "approved title"}}
            approval = self.store.create_approval(
                ctx.run_id, "mcp_call", payload)
            self.store.decide_approval(approval["id"], True)
            with self.assertRaises(ApprovalRequired):
                hands.call_mcp_tool(ctx, "fake", "create_note",
                                    {"title": "edited title"},
                                    approval_id=approval["id"])
            done = hands.call_mcp_tool(ctx, "fake", "create_note",
                                       {"title": "approved title"},
                                       approval_id=approval["id"])
            self.assertIn("done create_note", done["text"])

            with self.assertRaises(MCPError) as caught:
                hands.call_mcp_tool(ctx, "fake", "fail_tool", {})
            self.assertNotIn(self.SECRET, str(caught.exception))
            with self.assertRaises(MCPError) as caught:
                hands.call_mcp_tool(ctx, "fake", "slow_tool", {})
            self.assertIn("timed out", str(caught.exception))

            events = json.dumps(self.store.list_events(ctx.run_id))
            ledger = json.dumps(self.store.ledger_rows(ctx.run_id))
            self.assertNotIn(self.SECRET, events)
            self.assertNotIn(self.SECRET, ledger)

    def test_mcp_unconfigured_status_is_honest(self):
        env = {"TEAM_MCP_SERVERS": "", "TEAM_MCP_CONFIG": ""}
        with mock.patch.dict(os.environ, env):
            status = MCPRegistry.from_env().status()
            self.assertFalse(status["configured"])
            self.assertFalse(status["available"])
            self.assertIn("TEAM_MCP_SERVERS", status["hint"])

    def test_research_via_mcp_search_filters_linkedin(self):
        with mock.patch.dict(os.environ, self._mcp_env()):
            ctx = self.ctx()
            out = self.agents["researcher"].run(ctx, Task(
                id="research", title="Research", agent="researcher",
                inputs={"goal": "launch package market",
                        "questions": ["launch package market"],
                        "sources": [], "live_research": True,
                        "claims": []}))
            self.assertEqual(len(out["sources"]), 1)
            self.assertEqual(out["sources"][0]["url"],
                             "https://example.com/report")
            self.assertIn("mcp:fake/search_web", out["research_origin"])
            self.assertEqual(out["abstentions"], [])

    def test_research_via_agent_reach_and_abstention_without_source(self):
        script = Path(self.tmp) / "fake_reach.py"
        script.write_text(FAKE_AGENT_REACH, encoding="utf-8")
        env = {"TEAM_MCP_SERVERS": "", "TEAM_MCP_CONFIG": "",
               "TEAM_AGENT_REACH_ENABLE": "1",
               "TEAM_AGENT_REACH_CMD": sys.executable,
               "TEAM_AGENT_REACH_ARGS": json.dumps(
                   [str(script), "{query}"])}
        with mock.patch.dict(os.environ, env):
            ctx = self.ctx()
            out = self.agents["researcher"].run(ctx, Task(
                id="research", title="Research", agent="researcher",
                inputs={"goal": "اتجاهات إطلاق المنتجات",
                        "questions": ["اتجاهات إطلاق المنتجات"],
                        "sources": [], "live_research": True,
                        "claims": []}))
            self.assertEqual(out["research_origin"], "agent-reach")
            self.assertEqual(len(out["sources"]), 1)
            self.assertEqual(out["sources"][0]["url"],
                             "https://example.org/market")
            self.assertEqual(out["abstentions"], [])
        env_off = {"TEAM_MCP_SERVERS": "", "TEAM_MCP_CONFIG": "",
                   "TEAM_AGENT_REACH_ENABLE": "0"}
        with mock.patch.dict(os.environ, env_off):
            ctx = self.ctx()
            out = self.agents["researcher"].run(ctx, Task(
                id="research", title="Research", agent="researcher",
                inputs={"goal": "unknown topic",
                        "questions": ["unknown topic"],
                        "sources": [], "live_research": True,
                        "claims": []}))
            self.assertEqual(out["sources"], [])
            self.assertEqual(out["abstentions"], ["unknown topic"])
            self.assertIn("No live research source", out["research_detail"])

    def test_design_and_landing_quality_checks(self):
        designer = self.agents["designer"]
        tokens = designer.tokens("calm product")
        self.assertEqual(blocking(check_tokens(tokens)), [])
        self.assertGreaterEqual(
            contrast_ratio(tokens["color"]["text"],
                           tokens["color"]["canvas"]), 4.5)
        bad_tokens = json.loads(json.dumps(tokens))
        bad_tokens["color"]["text"] = "#223349"
        bad_tokens["space"]["md"] = "15px"
        findings = check_tokens(bad_tokens)
        self.assertTrue(any(f["check"] == "contrast"
                            for f in blocking(findings)))

        hands = self.agents["hands"]
        scaffold = hands.scaffold_landing(
            Path(self.tmp) / "site", "منتج تجريبي", tokens=tokens)
        good_html = (Path(scaffold["path"]) / "index.html").read_text(
            encoding="utf-8")
        self.assertEqual(blocking(check_landing_html(good_html, tokens)), [])

        bad_html = """<!DOCTYPE html><html><head><title></title>
        <style>body { background: #0a1628; color: #223349; }
        button { background: #0e7c7b; color: #0e7c7b; }</style></head>
        <body><h1>عنوان</h1><h3>تخطي مستوى</h3>
        <img src="x.png"><button></button>
        <a href="https://example.com"></a></body></html>"""
        bad = check_landing_html(bad_html, tokens)
        checks = {f["check"] for f in blocking(bad)}
        self.assertTrue({"contrast", "img_alt", "control_label",
                         "rtl_direction"} <= checks)
        self.assertTrue(any(f["check"] == "heading_order" for f in bad))

        # Reviewer blocks a bad page through the named check.
        ctx = self.ctx()
        out = self.agents["reviewer"].run(ctx, Task(
            id="review", title="Review", agent="reviewer",
            inputs={"goal": "landing", "text": "landing",
                    "checks": {"plan_present": True},
                    "landing_html": bad_html, "tokens": tokens}))
        self.assertEqual(out["decision"], "request_changes")
        self.assertIn("landing_ui_quality", out["failing_checks"])
        self.assertTrue(out["ui_findings"])

    def test_admin_integrations_endpoint(self):
        env = {"TEAM_MCP_SERVERS": "", "TEAM_MCP_CONFIG": "",
               "TEAM_AGENT_REACH_ENABLE": "0"}
        with mock.patch.dict(os.environ, env):
            server = serve("127.0.0.1", 0, self.tmp)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                cookie = self.setup_admin(port)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/admin/integrations",
                    headers={"Cookie": cookie})
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8"))
                names = {item["name"] for item in data["integrations"]}
                self.assertTrue(
                    {"model", "mcp", "research", "ffmpeg", "blender",
                     "hyperframes"} <= names)
                mcp = next(i for i in data["integrations"]
                           if i["name"] == "mcp")
                self.assertFalse(mcp["available"])
                self.assertIn("TEAM_MCP_SERVERS", mcp["hint"])
                hyper = next(i for i in data["integrations"]
                             if i["name"] == "hyperframes")
                self.assertTrue(hyper["detected_only"])
            finally:
                server.shutdown()
                server.server_close()

if __name__ == "__main__":
    unittest.main(verbosity=2)
