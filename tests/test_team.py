import ast
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from team.agents import build_agents
from team.mcp import MCPError, MCPRegistry, MCPServerConfig, _redact
from team.models import ApprovalRequired, PermissionError_, Task, payload_hash
from team.quality import (blocking, check_landing_html, check_tokens,
                          contrast_ratio, find_placeholders,
                          sanitize_copy)
from team.providers import (MockProvider, OpenAICompatibleProvider,
                            TemplateProvider, detect_ollama, get_provider)
from team.runtime import Orchestrator, RunContext
from team.server import serve
from team.store import Store
from team.workflows import load_fixture, route_goal, run_acceptance, run_goal


class TeamTestCase(unittest.TestCase):
    def setUp(self):
        # Tests stay offline and deterministic by default. Live
        # research and the bundled MCP server have dedicated tests
        # that re-enable them with mocked or local endpoints.
        self._env = mock.patch.dict(os.environ, {
            "TEAM_WEB_RESEARCH_DISABLE": "1",
            "TEAM_MCP_DEFAULT_DISABLE": "1",
            "TEAM_AGENT_REACH_ENABLE": "0",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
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
        # The goal sentence itself must not leak into consumer copy.
        self.assertNotIn(title, html_text)
        self.assertIn("<h1>منتجنا، جودة واضحة من أول مرة</h1>",
                      html_text)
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

    def test_artist_brief_is_data_not_python_code(self):
        artist = self.agents["artist_3d"]
        hostile = "product\n\"\"\"\nimport os\nos.system('echo unsafe')\n\"\"\""
        script = artist.scene_script(hostile)
        tree = ast.parse(script)
        brief = next(node for node in tree.body
                     if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name)
                             and target.id == "SCENE_BRIEF"
                             for target in node.targets))
        self.assertEqual(brief.value.value, hostile[:200])
        self.assertFalse(any(
            isinstance(node, ast.Import) and
            any(alias.name == "os" for alias in node.names)
            for node in ast.walk(tree)))
        self.assertFalse(any(
            isinstance(node, ast.Call) and
            isinstance(node.func, ast.Attribute) and
            node.func.attr == "system"
            for node in ast.walk(tree)))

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
    def test_non_loopback_bind_requires_preconfigured_admin(self):
        with mock.patch.dict(os.environ, {"TEAM_ADMIN_EMAIL": "",
                                         "TEAM_ADMIN_PASSWORD": ""}):
            with self.assertRaisesRegex(RuntimeError,
                                        "TEAM_ADMIN_EMAIL and TEAM_ADMIN_PASSWORD"):
                serve("0.0.0.0", 0, self.tmp)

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
        # English model captions for an Arabic goal are rejected
        # and repaired to clean Arabic captions, labelled honestly.
        self.assertEqual(job["captions_written_by"],
                         "repaired_template")
        self.assertTrue(all(any("\u0600" <= ch <= "\u06ff"
                                for ch in caption)
                            for caption in job["captions"]))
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
        self.server_app = server.app
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return port

    def _call(self, port, method, path, body=None, cookie=None,
              origin=None, content_type="application/json"):
        import urllib.error
        headers = {"Content-Type": content_type}
        if cookie:
            headers["Cookie"] = cookie
        if origin:
            headers["Origin"] = origin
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

    def test_data_files_are_private_on_posix(self):
        if os.name != "posix":
            self.skipTest("POSIX permission bits are not available")
        self.assertEqual(stat.S_IMODE(self.store.root.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.store.artifacts_dir.stat().st_mode),
                         0o700)
        self.assertEqual(stat.S_IMODE(self.store.sandbox_dir.stat().st_mode),
                         0o700)
        self.assertEqual(stat.S_IMODE(self.store.db_path.stat().st_mode), 0o600)
        run_id = self.store.create_run("private data test")
        artifact = self.store.add_artifact(run_id, "note.txt", "private",
                                           "test")
        workdir = self.store.sandbox_path(run_id, "private")
        self.assertEqual(stat.S_IMODE(Path(artifact["path"]).parent.stat().st_mode),
                         0o700)
        self.assertEqual(stat.S_IMODE(workdir.stat().st_mode), 0o700)

    def test_first_admin_setup_is_atomic_across_store_instances(self):
        other_store = Store(self.tmp)
        barrier = threading.Barrier(2)
        outcomes = []

        def create_first(store, email):
            barrier.wait()
            outcomes.append(store.create_first_admin_if_empty(
                email, "Admin", "test-password-hash"))

        threads = [
            threading.Thread(target=create_first,
                             args=(self.store, "first@example.com")),
            threading.Thread(target=create_first,
                             args=(other_store, "second@example.com")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(sum(outcome is not None for outcome in outcomes), 1)
        self.assertEqual(self.store.user_count(), 1)

    def test_http_rejects_foreign_origin_and_non_json_bodies(self):
        port = self._server()
        status, headers, data = self._call(port, "GET", "/api/auth/me")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        body = {"email": "admin@example.com", "password": "admin-password-1"}
        status, _, _ = self._call(
            port, "POST", "/api/setup", body, origin="http://attacker.test")
        self.assertEqual(status, 403)
        status, _, data = self._call(
            port, "POST", "/api/setup", body, content_type="text/plain")
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "invalid request")
        status, _, data = self._call(port, "POST", "/api/setup", [])
        self.assertEqual(status, 400)
        status, headers, _ = self._call(
            port, "POST", "/api/setup", body,
            origin=f"http://127.0.0.1:{port}")
        self.assertEqual(status, 201)
        self.assertIn("team_session=", headers.get("Set-Cookie", ""))

    def test_secure_cookie_and_login_rate_limit(self):
        with mock.patch.dict(os.environ, {"TEAM_COOKIE_SECURE": "1"}):
            port = self._server()
            status, headers, _ = self._call(
                port, "POST", "/api/setup",
                {"email": "admin@example.com",
                 "password": "admin-password-1", "name": "Admin"})
            self.assertEqual(status, 201)
            self.assertIn("Secure", headers.get("Set-Cookie", ""))
            response = self.server_app.store.get_user_by_email("admin@example.com")
            self.assertEqual(response["role"], "admin")
            status, headers, _ = self._call(
                port, "POST", "/api/login",
                {"email": "admin@example.com", "password": "wrong-password"})
            self.assertEqual(status, 401)
            key = ("127.0.0.1", "admin@example.com")
            for _ in range(4):
                self.server_app.record_login_failure(key)
            status, _, data = self._call(
                port, "POST", "/api/login",
                {"email": "admin@example.com", "password": "admin-password-1"})
            self.assertEqual(status, 429)
            self.assertGreater(data["retry_after_seconds"], 0)

    def test_registration_rate_limit_prevents_extra_account_and_session(self):
        import team.server as server_module

        port = self._server()
        self.setup_admin(port)
        with mock.patch("team.server.REGISTER_ATTEMPT_LIMIT", 2):
            for number in range(2):
                status, _, _ = self._call(
                    port, "POST", "/api/register",
                    {"email": f"signup{number}@example.com",
                     "password": "user-password-1"})
                self.assertEqual(status, 201)

            users_before = self.server_app.store.user_count()
            with self.server_app.store._conn() as conn:
                sessions_before = conn.execute(
                    "SELECT COUNT(*) FROM sessions").fetchone()[0]
            status, headers, data = self._call(
                port, "POST", "/api/register",
                {"email": "blocked@example.com",
                 "password": "user-password-1"})
            self.assertEqual(status, 429)
            self.assertGreater(data["retry_after_seconds"], 0)
            self.assertEqual(
                headers.get("Retry-After"), str(data["retry_after_seconds"]))
            self.assertEqual(self.server_app.store.user_count(), users_before)
            self.assertIsNone(
                self.server_app.store.get_user_by_email("blocked@example.com"))
            with self.server_app.store._conn() as conn:
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM sessions").fetchone()[0],
                    sessions_before)

            self.server_app._registration_attempts["127.0.0.1"][
                "window_start"] -= server_module.REGISTER_WINDOW_SECONDS
            status, _, _ = self._call(
                port, "POST", "/api/register",
                {"email": "after-window@example.com",
                 "password": "user-password-1"})
            self.assertEqual(status, 201)

    def test_registration_limiter_is_atomic_and_bounded(self):
        port = self._server()
        app = self.server_app
        limit = 3
        workers = 24
        barrier = threading.Barrier(workers)
        results = []
        result_lock = threading.Lock()

        def reserve():
            barrier.wait()
            retry_after = app.reserve_registration_attempt("192.0.2.10")
            with result_lock:
                results.append(retry_after)

        with mock.patch("team.server.REGISTER_ATTEMPT_LIMIT", limit), \
                mock.patch("team.server.REGISTER_TRACKED_IPS", 2):
            threads = [threading.Thread(target=reserve)
                       for _ in range(workers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(results.count(0), limit)
            self.assertEqual(sum(value > 0 for value in results),
                             workers - limit)

            app.reserve_registration_attempt("192.0.2.11")
            app.reserve_registration_attempt("192.0.2.12")
            self.assertLessEqual(len(app._registration_attempts), 2)

    def test_setup_register_login_and_role_gating(self):
        port = self._server()
        # Unauthenticated API is blocked, setup is needed first.
        status, _, data = self._call(port, "GET", "/api/runs")
        self.assertEqual(status, 401)
        status, _, data = self._call(port, "GET", "/api/auth/me")
        self.assertTrue(data["setup_needed"])
        admin_cookie = self.setup_admin(port)
        # Setup cannot run twice.
        with mock.patch("team.server.hash_password",
                        side_effect=AssertionError("must not hash")):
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
        # The API starts runs in a worker thread. Let it finish before the
        # fixture removes its temporary SQLite database.
        import time
        deadline = time.monotonic() + 60
        terminal = {"done", "failed", "cancelled", "needs_changes"}
        while time.monotonic() < deadline:
            run = self.store.get_run(data["run_id"])
            if run and run["status"] in terminal:
                break
            time.sleep(0.05)
        self.assertIn(run["status"], terminal)
        # Another user cannot see this run.
        status, headers, _ = self._call(
            port, "POST", "/api/register",
            {"email": "other@example.com", "password": "user-password-1"})
        other_cookie = headers["Set-Cookie"].split(";")[0]
        status, _, _ = self._call(
            port, "GET", f"/api/runs/{data['run_id']}", cookie=other_cookie)
        self.assertEqual(status, 404)

    def test_concurrent_requests_reserve_quota_once(self):
        from concurrent.futures import ThreadPoolExecutor
        import time

        port = self._server()
        admin_cookie = self.setup_admin(port)
        status, headers, data = self._call(
            port, "POST", "/api/register",
            {"email": "quota@example.com", "password": "user-password-1"})
        self.assertEqual(status, 201)
        user_cookie = headers["Set-Cookie"].split(";")[0]
        user_id = data["user"]["id"]
        status, _, _ = self._call(
            port, "POST", f"/api/admin/users/{user_id}/plan",
            {"plan_code": "gold"}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        status, _, _ = self._call(
            port, "POST", "/api/admin/plans/gold",
            {"runs_per_month": 1}, cookie=admin_cookie)
        self.assertEqual(status, 200)

        # Both requests pass the preliminary read before the first worker
        # creates its run row. The reservation must reject the second one.
        start_goal = self.server_app.start_goal

        def delayed_start_goal(*args, **kwargs):
            time.sleep(0.2)
            return start_goal(*args, **kwargs)

        self.server_app.start_goal = delayed_start_goal
        request = (port, "POST", "/api/runs",
                   {"goal": "ابحث عن اتجاهات السوق",
                    "ai_features": False})
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self._call, *request, cookie=user_cookie)
                       for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]
        self.assertEqual(sorted(result[0] for result in results), [202, 403])
        rejected = next(result[2] for result in results if result[0] == 403)
        self.assertEqual(rejected["code"], "quota")
        started = next(result[2] for result in results if result[0] == 202)
        run_id = started["run_id"]

        terminal = {"done", "failed", "cancelled", "needs_changes"}
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            run = self.store.get_run(run_id)
            if run and run["status"] in terminal:
                break
            time.sleep(0.05)
        self.assertIn(run["status"], terminal)
        self.assertEqual(len(self.store.list_runs(user_id=user_id)), 1)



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

    def test_credential_named_mcp_secrets_are_redacted(self):
        secret = "aws-credential-value-987"
        config = MCPServerConfig("aws", {
            "command": "unused", "env": {"AWS_CREDENTIALS": secret}})
        self.assertIn(secret, config.secrets)
        self.assertEqual(_redact(f"Tool returned {secret}", config.secrets),
                         "Tool returned [redacted]")
        self.assertEqual(_redact("AWS_CREDENTIALS=aws-credential-value",
                         []),
                         "AWS_CREDENTIALS=[redacted]")

    def test_reference_fetch_pins_public_ip_and_rejects_redirects(self):
        import socket
        from team.websearch import WebSearchUnavailable, fetch_public_page

        public_info = (socket.AF_INET, socket.SOCK_STREAM, 6, "",
                       ("93.184.216.34", 80))
        response = mock.Mock(status=200)
        response.read.return_value = (
            b"<html><title>Example</title><body>public text</body></html>")
        connection = mock.Mock()
        connection.getresponse.return_value = response
        with mock.patch("team.websearch.socket.getaddrinfo",
                        return_value=[public_info]):
            with mock.patch("team.websearch._PinnedHTTPConnection",
                            return_value=connection) as factory:
                page = fetch_public_page("http://example.org/reference")
        self.assertEqual(page["title"], "Example")
        self.assertEqual(page["text"], "Example public text")
        self.assertEqual(factory.call_args.args[2], "93.184.216.34")

        response.status = 302
        with mock.patch("team.websearch.socket.getaddrinfo",
                        return_value=[public_info]):
            with mock.patch("team.websearch._PinnedHTTPConnection",
                            return_value=connection):
                with self.assertRaisesRegex(WebSearchUnavailable, "Redirects"):
                    fetch_public_page("http://example.org/redirect")

        private_info = (socket.AF_INET, socket.SOCK_STREAM, 6, "",
                        ("127.0.0.1", 80))
        with mock.patch("team.websearch.socket.getaddrinfo",
                        return_value=[private_info]):
            with mock.patch("team.websearch._PinnedHTTPConnection") as factory:
                with self.assertRaisesRegex(WebSearchUnavailable, "Private"):
                    fetch_public_page("http://example.org/private")
                factory.assert_not_called()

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
            self.assertIn("TEAM_MCP_DEFAULT_DISABLE", status["hint"])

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
            self.assertIn("disabled", out["research_detail"])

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

    def test_placeholder_copy_never_ships(self):
        # Arabic and English patterns are detected and cleaned.
        for raw in ("جرّب [أدخل اسم المنتج هنا] في دقائق",
                    "Try [Your product name] today",
                    "TODO: write the headline",
                    "Lorem ipsum dolor sit amet",
                    "Insert here your slogan"):
            self.assertTrue(find_placeholders(raw), raw)
            self.assertEqual(find_placeholders(sanitize_copy(raw)), [], raw)
        self.assertEqual(sanitize_copy("جرّب [أدخل اسم المنتج هنا] في دقائق"),
                         "جرّب منتجنا في دقائق")
        # Citations are not placeholders.
        self.assertEqual(find_placeholders("claim [S1] and [S2]"), [])

        # A model that keeps returning placeholders: regeneration runs
        # once, then the sanitizer cleans the copy before it ships.
        class PlaceholderProvider:
            name = "stub"
            model = "stub-model"
            source = "stub"
            is_real = True
            cost_per_1k_tokens = 0.0
            calls = 0

            def status(self):
                return {"mode": "model", "provider": self.name,
                        "model": self.model, "source": self.source,
                        "detail": "stub"}

            def complete(self, prompt, system=""):
                PlaceholderProvider.calls += 1
                text = json.dumps({
                    "headline": "جرّب [أدخل اسم المنتج هنا] في دقائق",
                    "body": "TODO: اكتب وصف [اسم الشركة هنا] هنا",
                    "cta": "ابدأ",
                    "benefits": ["ميزة [أدخل الميزة هنا] حقيقية",
                                 "Lorem ipsum benefit",
                                 "نتيجة واضحة من أول يوم"],
                }, ensure_ascii=False)
                return {"text": text, "provider": self.name,
                        "model": self.model, "input_tokens": 10,
                        "output_tokens": 10, "usage_estimated": False}

        ctx = RunContext(self.store, self.store.create_run("g", 200000),
                         200000, provider=PlaceholderProvider())
        hands = self.agents["hands"]
        out = hands.run(ctx, Task(
            id="build", title="Build", agent="hands",
            inputs={"goal": "اعمل صفحة هبوط لمنتج تجريبي",
                    "title": "منتج تجريبي"}))
        self.assertGreaterEqual(PlaceholderProvider.calls, 2)
        page = (Path(out["scaffold"]["path"]) / "index.html").read_text(
            encoding="utf-8")
        self.assertEqual(find_placeholders(page), [])
        self.assertNotIn("أدخل", page)
        self.assertNotIn("TODO", page)
        self.assertIn("منتجنا", page)

        # Reviewer blocks a page that still contains placeholders.
        tokens = self.agents["designer"].tokens("calm product")
        scaffold = hands.scaffold_landing(
            Path(self.tmp) / "clean", "منتج تجريبي", tokens=tokens)
        clean_html = (Path(scaffold["path"]) / "index.html").read_text(
            encoding="utf-8")
        self.assertEqual(blocking(check_landing_html(clean_html, tokens)), [])
        dirty_html = clean_html.replace(
            "</h1>", " [أدخل اسم المنتج هنا]</h1>", 1)
        findings = check_landing_html(dirty_html, tokens)
        self.assertTrue(any(f["check"] == "placeholder_copy"
                            for f in blocking(findings)))
        out = self.agents["reviewer"].run(self.ctx(), Task(
            id="review", title="Review", agent="reviewer",
            inputs={"goal": "landing", "text": "landing",
                    "checks": {"plan_present": True},
                    "landing_html": dirty_html, "tokens": tokens}))
        self.assertEqual(out["decision"], "request_changes")
        self.assertIn("landing_ui_quality", out["failing_checks"])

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
                     "hyperframes", "scene_renderer"} <= names)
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

class TestDefaultsAndAiFeatures(TeamTestCase):
    def test_builtin_research_and_default_mcp(self):
        env = {"TEAM_WEB_RESEARCH_DISABLE": "0",
               "TEAM_MCP_DEFAULT_DISABLE": "0",
               "TEAM_MCP_SERVERS": "", "TEAM_MCP_CONFIG": ""}
        wiki = json.dumps({"query": {"search": [{
            "title": "Specialty coffee",
            "snippet": "Specialty coffee scores 80 points or above.",
            "timestamp": "2026-01-01T00:00:00Z"}]}}).encode()
        rss = (b'<?xml version="1.0"?><rss version="2.0"><channel>'
               b'<item><title>Specialty coffee in Egypt</title>'
               b'<link>https://example.com/coffee</link>'
               b'<description>Specialty coffee market in Egypt grows.'
               b'</description></item></channel></rss>')

        class FakeResponse:
            def __init__(self, body):
                self.body = body

            def read(self, limit=-1):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_open(request, timeout=0):
            url = request.full_url
            return FakeResponse(wiki if "wikipedia" in url else rss)

        with mock.patch.dict(os.environ, env), \
                mock.patch("team.websearch.urllib.request.urlopen",
                           side_effect=fake_open):
            from team.research import live_research, research_status
            result = live_research("specialty coffee Egypt")
            self.assertTrue(result["sources"])
            self.assertTrue(any("wikipedia" in s["url"]
                                or "example.com" in s["url"]
                                for s in result["sources"]))
            status = MCPRegistry.from_env().status()
            self.assertTrue(status["available"], status)
            self.assertEqual(status["servers"][0]["name"], "builtin")
            self.assertEqual(status["servers"][0]["tool_count"], 2)
            self.assertTrue(research_status()["available"])

    def test_scene_video_and_ai_pack_and_tier_gate(self):
        goal = ("ابن حزمة إطلاق كاملة لقهوة دارنا المختصة: بن عربي "
                "فاخر 250 جرام بسعر 349 جنيه لعشاق القهوة في مصر، "
                "بحث بمصادر، صفحة هبوط، فيديو عمودي بترجمة، مراجعة")
        sources = [{
            "title": "Specialty coffee", "date": "2026-01-01",
            "url": "https://en.wikipedia.org/wiki/Specialty_coffee",
            "text": "Specialty coffee scores 80 points or above."}]
        result = run_goal(self.store, goal,
                          constraints={"sources": sources,
                                       "localize_to": "en"},
                          provider=MockProvider())
        self.assertEqual(result["status"], "done", result["summary"])
        contents = {}
        for art in result["artifacts"]:
            contents[art["name"]] = self.store.read_artifact(
                art["id"])["content"]
        job = json.loads(contents["video_job.json"])
        if job["available"]:
            self.assertGreaterEqual(job["scene_count"], 4)
            self.assertEqual(job["probe"]["width"], 720)
            self.assertEqual(job["probe"]["height"], 1280)
            self.assertGreaterEqual(job["probe"]["duration_s"], 10)
            self.assertIn("built-in scene renderer", job["renderer"])
        landing = contents["landing/index.html"]
        for section in ("hero", "benefits", "how", "price", "faq", "cta"):
            self.assertIn(f'data-section="{section}"', landing)
        self.assertIn("349", landing)
        from team.quality import find_placeholders
        self.assertEqual(find_placeholders(landing), [])
        pack = json.loads(contents["ai_features.json"])
        for key in ("intake", "brand_kit", "content_pack",
                    "marketing_intelligence", "variants", "quality",
                    "next_actions", "localized_content_pack"):
            self.assertIn(key, pack)
        self.assertEqual(
            len(pack["content_pack"]["calendar_7_days"]), 7)
        self.assertTrue(pack["marketing_intelligence"]["citations"])
        self.assertGreaterEqual(pack["quality"]["score"], 70)
        self.assertIn("brand_and_content_pack.md", contents)
        # Tier mapping: free locked, silver AI, gold localization.
        from team.plans import DEFAULT_PLANS, plan_allows
        by_code = {p["code"]: p for p in DEFAULT_PLANS}
        self.assertFalse(plan_allows(by_code["free"], "ai_features"))
        self.assertTrue(plan_allows(by_code["silver"], "ai_features"))
        self.assertFalse(plan_allows(by_code["silver"], "localization"))
        self.assertTrue(plan_allows(by_code["gold"], "localization"))

    def test_english_default_interface_strings(self):
        root = Path(__file__).resolve().parent.parent
        index = (root / "web" / "index.html").read_text(encoding="utf-8")
        app = (root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('<html lang="en" dir="ltr">', index)
        self.assertIn('localStorage.getItem("ten-agent-lang") || "en"', app)
        self.assertIn("Darna specialty coffee", app)
        self.assertIn("Brand kit", app)
        self.assertIn("Marketing intelligence", app)
        self.assertIn("Quality score", app)
        # English chrome in index has no Arabic except the language
        # toggle and the Arabic localization option, by design.
        arabic_lines = [line for line in index.splitlines()
                        if any("\u0600" <= ch <= "\u06ff" for ch in line)]
        self.assertTrue(all("العربية" in line for line in arabic_lines),
                        arabic_lines)

class TestElephantGoldfish(TeamTestCase):
    GOAL = ("Build a launch package for Darna specialty coffee 250g "
            "at EGP 349 for coffee lovers in Egypt")

    def test_blind_reviewer_receives_only_design_doc(self):
        # A capturing provider proves isolation: the blind review
        # prompt contains the document and never the goal or chat.
        secret_goal = "SECRETGOALXYZ launch the thing for Ahmed only"
        doc = "# Design brief\n\n## Product\nA concrete product.\n"
        prompts = []

        class CapturingProvider:
            is_real = True
            name = "capture"
            model = "capture-1"
            source = "test"
            cost_per_1k_tokens = 0.0

            def complete(self, prompt, system=""):
                prompts.append(prompt)
                return {"text": "none", "model": "capture-1",
                        "provider": "capture", "input_tokens": 10,
                        "output_tokens": 2, "usage_estimated": False}

            def status(self):
                return {"mode": "model", "provider": "capture",
                        "model": "capture-1", "source": "test",
                        "detail": ""}

        run_id = self.store.create_run(secret_goal, 200000)
        ctx = RunContext(self.store, run_id, 200000,
                         provider=CapturingProvider())
        task = Task(id="blind_review", title="Blind review",
                    agent="reviewer",
                    inputs={"blind_review": True, "blind_round": 1,
                            "_deps": {"design_brief":
                                      {"design_brief": doc}}})
        out = self.agents["reviewer"].run(ctx, task)
        self.assertEqual(out["input"], "design document only")
        self.assertTrue(prompts)
        for prompt in prompts:
            self.assertIn("A concrete product", prompt)
            self.assertNotIn("SECRETGOALXYZ", prompt)
            self.assertNotIn("Ahmed", prompt)

    def test_defective_design_blocks_and_fix_repairs(self):
        from team.elephant_goldfish import (blind_review,
                                            build_design_brief,
                                            fix_design_brief)
        defective = "# Design brief\n\n## Product\nSomething nice somehow.\n"
        review = blind_review(defective)
        self.assertEqual(review["decision"], "block")
        self.assertGreaterEqual(len(review["defects"]), 5)
        self.assertTrue(review["unanswered"])
        fixed = fix_design_brief(defective, review["defects"], self.GOAL)
        recheck = blind_review(fixed)
        self.assertEqual(recheck["decision"], "pass", recheck["defects"])
        good = build_design_brief(self.GOAL, sources=[
            {"title": "Specialty coffee", "url": "https://example.org"}])
        self.assertEqual(blind_review(good)["decision"], "pass")

    def test_pipeline_gate_before_build(self):
        # Full goal run: design brief, blind review, fix, recheck all
        # happen, makers depend on the recheck, artifacts exist.
        result = run_goal(
            self.store, self.GOAL,
            constraints={"sources": load_fixture("sources.json")},
            provider=TemplateProvider("test"))
        self.assertEqual(result["status"], "done", result["summary"])
        tasks = {t["id"]: t for t in result["summary"]["tasks"]}
        for tid in ("design_brief", "blind_review", "design_fix",
                    "blind_recheck", "build"):
            self.assertIn(tid, tasks)
            self.assertEqual(tasks[tid]["status"], "done", tasks[tid])
        self.assertIn("blind_recheck", tasks["build"]["deps"])
        names = [a["name"] for a in result["artifacts"]]
        for name in ("design_brief.md", "blind_review.json",
                     "design_brief_fixed.md",
                     "blind_review_recheck.json"):
            self.assertIn(name, names)
        recheck = tasks["blind_recheck"]["output"]
        self.assertEqual(recheck["decision"], "pass")

    def test_blocked_gate_stops_makers(self):
        # A design brief that stays defective after the fix round
        # blocks the build: maker tasks never run.
        from team.elephant_goldfish import blind_review
        ctx = self.ctx()
        bad_doc = "# Design brief\n\n## Product\n[insert product here]\n"
        gate_task = Task(
            id="blind_recheck", title="Blind recheck", agent="reviewer",
            max_retries=0,
            inputs={"blind_review": True, "blind_round": 2,
                    "blind_gate": True,
                    "_deps": {"design_fix": {"design_brief": bad_doc}}})
        build_task = Task(id="build", title="Build", agent="hands",
                          deps=["blind_recheck"],
                          inputs={"title": "x", "goal": "x"})
        summary = Orchestrator(ctx, self.agents).execute(
            [gate_task, build_task])
        self.assertEqual(gate_task.status, "failed")
        self.assertEqual(build_task.status, "blocked")
        self.assertEqual(blind_review(bad_doc)["decision"], "block")


class ReelFeaturesTests(unittest.TestCase):
    def test_docs_grounding_cites_official_sources(self):
        from team.reel_features import docs_grounding
        out = docs_grounding(
            "Build a React landing page with FastAPI backend",
            {"app.jsx": "export default function App() { return null; }"},
            live=True,
            fetcher=lambda url, max_chars=2000: {
                "title": "Official docs", "url": url, "text": "docs"})
        self.assertIn("react", out["libraries"])
        self.assertIn("fastapi", out["libraries"])
        urls = [s["url"] for s in out["sources"]]
        self.assertIn("https://react.dev/reference/react", urls)
        self.assertTrue(all(s["fetched"] for s in out["sources"]))

    def test_deprecated_api_detection(self):
        from team.reel_features import docs_grounding, scan_deprecated
        code = "class App extends React.Component {\n" \
               "  componentWillMount() {}\n}\n" \
               "ReactDOM.render(<App/>, root);\n"
        warnings = scan_deprecated(code, "app.jsx")
        self.assertGreaterEqual(len(warnings), 2)
        self.assertTrue(all(w["evidence"] for w in warnings))
        out = docs_grounding("React app", {"app.jsx": code}, live=False)
        self.assertTrue(out["deprecated_warnings"])
        self.assertEqual(out["sources"][0]["library"], "react")

    def test_component_kit_composition(self):
        from team.agents import build_agents
        from team.reel_features import COMPONENT_KIT
        import tempfile
        hands = build_agents()["hands"]
        with tempfile.TemporaryDirectory() as tmp:
            scaffold = hands.scaffold_landing(
                Path(tmp), "Darna Specialty Coffee",
                goal="Darna specialty coffee landing page")
            page = (Path(scaffold["path"]) / "index.html").read_text(
                encoding="utf-8")
        for name in ("hero", "benefits", "how", "price",
                     "testimonial", "faq", "cta"):
            self.assertIn(f'data-section="{name}"', page)
        self.assertEqual(scaffold["components_used"],
                         [c["name"] for c in COMPONENT_KIT])
        self.assertTrue(scaffold["tests_passed"])

    def test_security_scan_blocks_critical_with_evidence(self):
        from team.reel_features import security_scan
        bad = {"landing/app.js":
               "const api_key = 'sk-live-123456789';\n"
               "el.innerHTML = userInput;\n"}
        out = security_scan(bad)
        self.assertEqual(out["decision"], "block")
        self.assertGreaterEqual(out["critical"], 2)
        self.assertTrue(all(f["evidence"] for f in out["findings"]))
        good = {"landing/index.html":
                "<html><body><h1>Hi</h1></body></html>",
                "landing/app.js":
                "document.getElementById('x').textContent = 'ok';"}
        self.assertEqual(security_scan(good)["decision"], "pass")

    def test_security_scan_has_no_external_attack_paths(self):
        import inspect
        from team import reel_features
        source = inspect.getsource(reel_features.security_scan)
        for banned in ("urlopen", "socket", "requests.", "subprocess",
                       "nmap", "exploit("):
            self.assertNotIn(banned, source)
        out = reel_features.security_scan(
            {"a.html": "<p>hello</p>"})
        self.assertIn("No external site was scanned", out["scope"])

    def test_integrations_show_reel_features(self):
        from team.integrations import integrations_status
        status = integrations_status(probe_mcp=False)
        names = {e["name"]: e for e in status["integrations"]}
        for name in ("docs_grounding", "component_kit",
                     "security_check"):
            self.assertIn(name, names)
        self.assertTrue(names["component_kit"]["available"])
        self.assertTrue(names["security_check"]["available"])


class ContentStudioTests(TeamTestCase):
    def test_caption_lint_rules_and_verdicts(self):
        from team.content_studio import lint_caption, lint_content_pack
        good = lint_caption(
            "Fresh Darna coffee delivered to your door. "
            "Order now for EGP 349.",
            "instagram",
            ["#coffee", "#egypt", "#darna"])
        self.assertIn(good["verdict"], ("pass", "review"))
        self.assertTrue(all(f["evidence"] for f in good["findings"]))
        bad = lint_caption("#coffee #egypt " + "x" * 300, "x")
        self.assertEqual(bad["verdict"], "fail")
        rules = {f["rule"]: f["status"] for f in bad["findings"]}
        self.assertEqual(rules["length_limit"], "fail")
        pack = lint_content_pack(
            {"instagram": "Fresh coffee. Order now.",
             "x": "Darna coffee. Order now."},
            ["#coffee", "#egypt", "#darna"])
        self.assertIn("instagram", pack["platforms"])
        self.assertIn(pack["verdict"], ("pass", "review", "fail"))

    def test_content_skills_artifacts_in_pack(self):
        from team.ai_features import build_ai_features, pack_markdown
        pack = build_ai_features(
            None, "hands",
            "Build a launch package for Darna specialty coffee",
            [], None)
        skills = pack["content_skills"]
        for key in ("script", "hook", "title", "seo", "chapters",
                    "retention_plan", "audit", "comment_reply_draft"):
            self.assertIn(key, skills)
            self.assertTrue(skills[key])
        self.assertIn("caption_lint", pack)
        md = pack_markdown(pack)
        self.assertIn("Named content skills", md)
        self.assertIn("Caption lint", md)

    def test_motion_templates_reframing_and_word_captions(self):
        from team.content_studio import MOTION_TEMPLATES, word_caption_srt
        names = {t["name"] for t in MOTION_TEMPLATES}
        self.assertTrue({"hook_zoom", "product_reveal",
                         "benefit_cards", "price_pop",
                         "testimonial_slide", "cta_pulse"} <= names)
        srt = word_caption_srt(["Darna coffee wakes you"], 4.0)
        self.assertIn("00:00:00,000 --> 00:00:01,000", srt)
        self.assertIn("coffee", srt)
        editor = self.agents["video_editor"]
        if not editor.available():
            self.skipTest("ffmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            scenes = ["Darna Specialty Coffee",
                      "Premium Arabica roasted fresh",
                      "250g delivered to your door",
                      "Order now for EGP 349"]
            result = editor.render_scene_video(Path(tmp), scenes)
            self.assertTrue(result["available"], result.get("reason"))
            self.assertEqual(len(result["motion_templates"]), 4)
            reframes = editor.reframe_outputs(
                Path(tmp), result["output_path"])
            self.assertEqual(set(reframes), {"9:16", "1:1", "16:9"})
            self.assertEqual(reframes["1:1"]["probe"]["width"], 720)
            self.assertEqual(reframes["1:1"]["probe"]["height"], 720)
            self.assertEqual(reframes["16:9"]["probe"]["width"], 1280)
            self.assertEqual(reframes["16:9"]["probe"]["height"], 720)

    def test_pipeline_presets_and_run_summary(self):
        from team.content_studio import pipeline_preset, pipeline_presets
        presets = pipeline_presets()
        self.assertEqual(len(presets), 6)
        self.assertEqual(
            {p["code"] for p in presets},
            {"product_launch", "educational_reel", "product_ad",
             "competitor_analysis", "landing_only", "video_only"})
        for preset in presets:
            self.assertTrue(preset["goal_en"])
            self.assertTrue(preset["goal_ar"])
            self.assertTrue(preset["agents"])
            self.assertTrue(preset["quality_gates"])
        self.assertIsNone(pipeline_preset("unknown"))
        result = run_goal(
            self.store,
            pipeline_preset("video_only")["goal_en"],
            constraints={"pipeline": "video_only",
                         "ai_features": True})
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["pipeline"]["code"], "video_only")
        names = {a["name"] for a in result["artifacts"]}
        self.assertIn("ai_features.json", names)
        self.assertNotIn("landing/index.html", names)
        run = self.store.get_run(result["run_id"])
        self.assertEqual(run["summary"]["pipeline"]["code"],
                         "video_only")

    def test_reference_analysis_local_video_and_url_metadata(self):
        from team.content_studio import (analyze_reference_url,
                                         analyze_reference_video)
        editor = self.agents["video_editor"]
        if not editor.available():
            self.skipTest("ffmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            clip = editor.make_test_clip(Path(tmp), seconds=3)
            self.assertTrue(clip["available"], clip.get("reason"))
            out = analyze_reference_video(
                clip["path"], Path(tmp) / "frames")
            self.assertTrue(out["available"])
            self.assertTrue(out["frames"])
            self.assertTrue(out["shot_list"])
            self.assertIn("caption_observations", out)
            missing = analyze_reference_video(
                Path(tmp) / "missing.mp4", Path(tmp) / "frames2")
            self.assertEqual(missing["status"], "needs_file")
        meta = analyze_reference_url(
            "https://example.com/video",
            fetcher=lambda url, max_chars=4000: {
                "title": "Public video page", "url": url,
                "text": "Public description only"})
        self.assertEqual(meta["status"], "metadata_only")
        self.assertIn("No video was downloaded",
                      meta["copyright_note"])

    def test_no_platform_download_code_paths(self):
        import inspect
        from team import content_studio
        source = inspect.getsource(content_studio)
        for banned in ("yt-dlp", "youtube-dl", "instaloader",
                       "gallery-dl", "download_video",
                       "cookies.txt"):
            self.assertNotIn(banned, source)
        self.assertIn("No video was downloaded", source)

    def test_integrations_show_content_studio_optionals(self):
        from team.integrations import integrations_status
        status = integrations_status(probe_mcp=False)
        names = {e["name"]: e for e in status["integrations"]}
        for name in ("content_studio", "apify_mcp", "youtube_mcp",
                     "notebooklm", "stickman", "remotion"):
            self.assertIn(name, names)
        self.assertTrue(names["content_studio"]["available"])
        self.assertFalse(names["apify_mcp"]["available"])
        self.assertIn("No account scraping",
                      names["apify_mcp"]["detail"])


class BadModelProvider:
    """Mock real model returning the live defects on purpose."""
    is_real = True
    name = "badmock"
    model = "badmock-1"
    source = "test"
    cost_per_1k_tokens = 0.0

    def complete(self, prompt, system=""):
        if "brand and content pack" in prompt:
            text = json.dumps({
                "tagline": "طعم حلو",
                "instagram": "قهوة دارنا المختصة جميلة جدا",
                "facebook": "قهوة دارنا المختصة جميلة جدا",
                "linkedin": "قهوة دارنا المختصة جميلة جدا",
                "x": "قهوة دارنا المختصة جميلة جدا #a #b #c #d",
                "headlines": ["نفس العنوان", "نفس العنوان", "نفس العنوان"],
                "recommended": "الأول",
            }, ensure_ascii=False)
        elif "scene lines" in prompt:
            text = ("Bohemian Fazil 250g coffee\n"
                    "Order today, cash on delivery\n"
                    "Premium taste, delivered to your door\n"
                    "Darna coffee, order now")
        elif "landing page copy" in prompt:
            text = json.dumps({
                "headline": "ابن حزمة إطلاق بن عربي فاخر",
                "body": "خدمة البحث ونظام تصميم وصفحة هبوط",
                "cta": "اطلب دلوقتي",
                "benefits": ["خدمة البحث", "نظام تصميم", "صفحة هبوط"],
            }, ensure_ascii=False)
        else:
            text = "none"
        return {"text": text, "model": self.model,
                "provider": self.name, "input_tokens": 20,
                "output_tokens": 20, "usage_estimated": False}

    def status(self):
        return {"mode": "model", "provider": self.name,
                "model": self.model, "source": "test", "detail": ""}


class QualityGateDefectTests(TeamTestCase):
    GOAL_AR = ("ابن حزمة إطلاق كاملة لقهوة دارنا المختصة: بن عربي "
               "فاخر 250 جرام بسعر 349 جنيه لعشاق القهوة في مصر")

    def bad_ctx(self):
        run_id = self.store.create_run(self.GOAL_AR, 200000)
        return RunContext(self.store, run_id, 200000,
                          provider=BadModelProvider())

    def test_quality_never_100_with_blocking_failures(self):
        from team.ai_features import quality_score
        base = {"research_citations": True, "landing_sections": True,
                "no_placeholders": True, "video_scenes": True,
                "specific_copy": True, "brand_and_content": True}
        for key in ("caption_lint_pass", "reviewer_approved",
                    "variants_distinct", "meta_copy_free",
                    "video_caption_language"):
            score = quality_score({**base, key: False})
            self.assertLess(score["score"], 100, key)
            self.assertIn(key, score["blocking_failures"])

    def test_bad_model_captions_and_variants_repaired(self):
        from team.ai_features import build_ai_features
        pack = build_ai_features(
            self.bad_ctx(), "hands", self.GOAL_AR, [], None,
            quality_checks={"research_citations": True,
                            "landing_sections": True,
                            "no_placeholders": True,
                            "video_scenes": True,
                            "specific_copy": True,
                            "brand_and_content": True})
        self.assertEqual(pack["caption_lint"]["verdict"], "pass",
                         pack["caption_lint"])
        captions = pack["content_pack"]["captions"]
        self.assertEqual(len(set(captions.values())), 4)
        for platform, report in pack["caption_lint"]["platforms"].items():
            self.assertEqual(report["verdict"], "pass", platform)
        for key in ("headlines", "video_hooks", "ctas"):
            values = pack["variants"][key]
            self.assertGreaterEqual(len(set(values)), 3, key)

    def test_garbled_video_captions_repaired_to_goal_language(self):
        editor = self.agents["video_editor"]
        task = Task(id="video", title="Video", agent="video_editor",
                    inputs={"goal": self.GOAL_AR})
        scenes, mode = editor.write_scenes(self.bad_ctx(), task)
        self.assertEqual(mode, "repaired_template")
        self.assertIn("قهوة دارنا المختصة", scenes[0])
        for scene in scenes:
            self.assertTrue(any("\u0600" <= ch <= "\u06ff"
                                for ch in scene), scene)
            self.assertFalse(any("a" <= ch.lower() <= "z"
                                 for ch in scene), scene)
        self.assertNotIn("Bohemian", " ".join(scenes))

    def test_video_caption_timing_covers_full_duration(self):
        editor = self.agents["video_editor"]
        if not editor.available():
            self.skipTest("ffmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            result = editor.render_scene_video(Path(tmp), [
                "قهوة دارنا المختصة", "بن عربي فاخر، تحميص طازج",
                "عبوة 250 جرام توصل لباب بيتك",
                "اطلب دلوقتي، 349 جنيه بس"])
            self.assertTrue(result["available"], result.get("reason"))
            self.assertEqual(result["duration_target_s"], 16.0)
            self.assertEqual(
                result["caption_timing"]["last_caption_end_s"], 16.0)
            srt = Path(result["captions_path"]).read_text(
                encoding="utf-8")
            self.assertIn("00:00:12,000 --> 00:00:16,000", srt)
            self.assertGreaterEqual(result["probe"]["duration_s"], 15.4)
            self.assertLessEqual(result["probe"]["duration_s"], 16.6)

    def test_meta_landing_copy_stripped_and_testimonial_sample(self):
        hands = self.agents["hands"]
        task = Task(id="build", title="Build", agent="hands",
                    inputs={"goal": self.GOAL_AR, "title": self.GOAL_AR})
        copy, mode = hands.write_copy(self.bad_ctx(), task)
        self.assertEqual(mode, "model")
        self.assertNotIn("headline", copy)
        self.assertNotIn("benefits", copy)
        with tempfile.TemporaryDirectory() as tmp:
            scaffold = hands.scaffold_landing(
                Path(tmp), self.GOAL_AR, copy={
                    "headline": "ابن حزمة إطلاق بن عربي فاخر",
                    "body": "خدمة البحث ونظام تصميم وصفحة هبوط",
                    "benefits": ["خدمة البحث", "نظام تصميم",
                                 "صفحة هبوط"]},
                goal=self.GOAL_AR)
            page = (Path(scaffold["path"]) / "index.html").read_text(
                encoding="utf-8")
        for leaked in ("حزمة إطلاق", "خدمة البحث", "نظام تصميم",
                       "صفحة هبوط"):
            self.assertNotIn(leaked, page)
        self.assertIn("نموذج توضيحي", page)
        self.assertIn('data-testimonial-source="sample"', page)
        self.assertIn("Content-Security-Policy", page)
        self.assertIn("X-Content-Type-Options", page)
        self.assertIn('name="referrer"', page)
        findings = check_landing_html(page)
        self.assertFalse([f for f in findings if f["check"] in (
            "meta_copy_leakage", "unlabelled_testimonial")], findings)

    def test_reviewer_blocks_meta_and_unlabelled_testimonial(self):
        page = ("<html lang=\"en\" dir=\"ltr\"><head><title>x</title>"
                "<meta name=\"viewport\" content=\"width=device-width\">"
                "</head><body>"
                "<section data-section=\"hero\"><h1>Launch bundle</h1>"
                "</section><section data-section=\"benefits\"></section>"
                "<section data-section=\"how\"></section>"
                "<section data-section=\"price\"></section>"
                "<section data-section=\"testimonial\"><p>Best ever, "
                "a real customer in Cairo.</p></section>"
                "<section data-section=\"faq\"></section>"
                "<section data-section=\"cta\"></section>"
                "</body></html>")
        checks = {f["check"] for f in blocking(check_landing_html(page))}
        self.assertIn("meta_copy_leakage", checks)
        self.assertIn("unlabelled_testimonial", checks)

    def test_research_labels_dates_and_market_context_scope(self):
        from team.research import classify_sources, clean_date
        sources = classify_sources([
            {"title": "Coffee collection", "url": "https://www.noon.com/egypt/coffee",
             "text": "coffee prices", "date": "12 رمضان 1447 هـ"},
            {"title": "Coffee", "url": "https://ar.wikipedia.org/wiki/coffee",
             "text": "coffee history", "date": "2026-12-15T10:00:00Z"},
            {"title": "Abu Auf coffee", "url": "https://abuauf.com/coffee",
             "text": "specialty coffee beans", "date": ""},
        ], self.GOAL_AR)
        self.assertEqual([s["source_type"] for s in sources],
                         ["marketplace", "reference", "competitor"])
        self.assertEqual(sources[0]["date_display"], "")
        self.assertEqual(sources[1]["date_display"], "2026-12-15")
        self.assertEqual(clean_date("Wed, 15 Dec 2026 10:00:00 GMT"),
                         "2026-12-15")
        result = self.agents["researcher"].brief(
            [self.GOAL_AR], sources, retrieved_for_question=True)
        self.assertIn("market context only", result["brief"])
        self.assertIn("do not prove claims", result["brief"])

    def test_docs_grounding_not_applicable_for_product_launch(self):
        from team.reel_features import docs_grounding
        out = docs_grounding(
            self.GOAL_AR,
            {"landing/index.html": "<html><body>قهوة</body></html>"},
            live=False)
        self.assertFalse(out["applicable"])
        self.assertEqual(out["status"], "not_applicable")
        self.assertEqual(out["sources"], [])
        self.assertNotIn("python", out["libraries"])
        react = docs_grounding("Build a React app", {}, live=False)
        self.assertTrue(react["applicable"])
        self.assertEqual(react["sources"][0]["library"], "react")

    def test_account_admin_numbers_reconcile(self):
        admin = self.store.create_user(
            "admin@example.com", "Admin", "hash", role="admin",
            plan_code="platinum")
        user = self.store.create_user(
            "user@example.com", "User", "hash", role="user",
            plan_code="silver")
        for owner, tokens in ((admin, 100), (user, 50), (None, 999)):
            run_id = self.store.create_run(
                "seeded", 200000,
                user_id=owner["id"] if owner else None)
            self.store.ledger_add(run_id, "hands", "model", "mock",
                                  tokens, 0, 0.0, "seed")
            self.store.finish_run(run_id, "done", {})
        usage_admin = self.store.usage_this_period(admin["id"])
        usage_user = self.store.usage_this_period(user["id"])
        overview = self.store.admin_overview()
        self.assertEqual(overview["runs_this_month"],
                         usage_admin["runs"] + usage_user["runs"])
        self.assertEqual(overview["tokens_this_month"],
                         usage_admin["tokens"] + usage_user["tokens"])
        self.assertEqual(overview["system_runs_this_month"], 1)
        self.assertEqual(overview["system_tokens_this_month"], 999)
        self.assertEqual(overview["paid_users"], 2)
        plans = {p["code"]: p for p in self.store.list_plans()}
        self.assertEqual(
            overview["revenue_estimate_egp"],
            plans["platinum"]["price_egp"] + plans["silver"]["price_egp"])
        self.assertIn("Estimate", overview["revenue_estimate_note"])

    def test_run_status_needs_changes_when_reviewer_blocks(self):
        import team.workflows as workflows
        fake_summary = {
            "done": 2, "total": 2, "failed": 0, "blocked": 0,
            "tasks": [
                {"id": "plan", "status": "done", "output": {}},
                {"id": "review", "status": "done", "output": {
                    "decision": "request_changes",
                    "quality_gate": {
                        "decision": "request_changes",
                        "reason": "failing checks block approval: "
                                  "caption_lint_not_fail",
                        "failing_checks": ["caption_lint_not_fail"],
                        "final_quality": {"score": 60, "max": 100}}}},
            ],
        }

        class FakeOrchestrator:
            def __init__(self, ctx, agents):
                pass

            def execute(self, tasks):
                return fake_summary

        with mock.patch.object(workflows, "Orchestrator",
                               FakeOrchestrator):
            result = run_goal(self.store, self.GOAL_AR,
                              provider=TemplateProvider("test"))
        self.assertEqual(result["status"], "needs_changes")
        run = self.store.get_run(result["run_id"])
        self.assertEqual(run["status"], "needs_changes")
        self.assertEqual(
            run["summary"]["quality_gate"]["failing_checks"],
            ["caption_lint_not_fail"])

    def test_security_scan_recognizes_headers(self):
        from team.reel_features import security_scan
        page = ("<meta http-equiv=\"Content-Security-Policy\" "
                "content=\"default-src 'self'\">"
                "<meta name=\"referrer\" "
                "content=\"strict-origin-when-cross-origin\">"
                "<meta http-equiv=\"X-Content-Type-Options\" "
                "content=\"nosniff\"><h1>Hi</h1>")
        out = security_scan({"landing/index.html": page})
        self.assertFalse([f for f in out["findings"]
                          if f["check"] == "security_headers_guidance"])
        missing = security_scan({"landing/index.html": "<h1>Hi</h1>"})
        guidance = [f for f in missing["findings"]
                    if f["check"] == "security_headers_guidance"]
        self.assertEqual(len(guidance), 1)
        self.assertIn("Content-Security-Policy", guidance[0]["evidence"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
